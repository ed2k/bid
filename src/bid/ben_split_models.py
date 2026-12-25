"""BEN-style split non-Transformer neural models for Bridge.

Implements a compact, low-latency (<0.3 ms/call) split architecture inspired by
`../ben/src/nn/`, eliminating Transformer sequence latency and multi-task
interference between bidding, beliefs, declarer play, and defense:

  1. `BENBidderLSTM` (~0.8M): 3-layer LSTM over 32-card (`AKQJT98x`) hand +
     auction steps -> 38-class legal bid logits. Enables single-pass batched
     Bayes auction-likelihood world reweighting (`score_worlds_bayes_bid`)
     across 48-64 worlds in <1 ms.
  2. `BENBidInfoLSTM` (~0.4M): 2-layer LSTM over the same auction encoding ->
     20 continuous HCP + 4-suit-length targets for all 4 relative seats.
  3. `BENPlayMLP` x4 (`decl_suit`, `decl_nt`, `def_suit`, `def_nt`, ~0.95M each):
     4x512 LayerNorm ResMLP over explicit 380-dim play-state tensors -> 52-card
     masked play logits (trained with soft multi-optimal DD targets).
  4. `BENMidSDMLP` x2 (`sd_mid_suit`, `sd_mid_nt`, ~0.92M each):
     4x512 LayerNorm ResMLP over 242-dim 4-hand remaining-deal + current-trick
     tensors -> 14-class declarer trick distribution `P(tricks = 0..13)` at any
     trick `0..12`.

All 8 models bundle into one checkpoint (`data/ben_split_v1.pt`) loaded via
`BENSplitEngine.from_checkpoint(path)`.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

from bid.bridge_tokenizer import (
    NUM_CALL_ACTIONS,
    action_id_to_call,
    call_to_action_id,
    card_to_id52,
    legal_bidding_mask,
    legal_play_mask,
)
from bid.models import Call, Card, Hand, Rank, Seat, Strain, Suit
from bid.play_hybrid import PlayContext, completed_tricks
from bid.scoring import Vulnerability

# --------------------------------------------------------------------------- #
# Constants & compact 32-card AKQJT98x encoding
# --------------------------------------------------------------------------- #

BID_STEP_DIM = 78   # 32 hand + 2 vul + 4 rel_actor + 39 prev_call (38 + BOS) + 1 is_my_turn
BID_INFO_DIM = 20   # 4 relative seats x [hcp/40, S/13, H/13, D/13, C/13]
PLAY_STATE_DIM = 380
SD_MID_DIM = 242

# Suit order in BEN32: S, H, D, C; card_to_id52 uses Suit.value (C=0, D=1, H=2, S=3)
_SUIT_TO_BEN_IDX = {3: 0, 2: 1, 1: 2, 0: 3}  # id52 suit -> S=0, H=1, D=2, C=3
_STRAIN_TO_IDX = {
    Strain.CLUBS: 0,
    Strain.DIAMONDS: 1,
    Strain.HEARTS: 2,
    Strain.SPADES: 3,
    Strain.NT: 4,
}


def id52_to_ben32_slot(cid: int) -> int:
    """Map canonical `0..51` card id (`suit*13 + (rank-2)`) to `0..31` `AKQJT98x` slot."""
    suit_i = cid // 13
    rank_idx = cid % 13  # 0='2' .. 12='A'
    ben_suit = _SUIT_TO_BEN_IDX[suit_i]
    # A(12)->0, K(11)->1, Q(10)->2, J(9)->3, T(8)->4, 9(7)->5, 8(6)->6, 2..7->7
    slot = (12 - rank_idx) if rank_idx >= 6 else 7
    return ben_suit * 8 + slot


_ID52_TO_BEN32: Tuple[int, ...] = tuple(id52_to_ben32_slot(c) for c in range(52))
_ID52_HCP: Tuple[float, ...] = tuple(
    4.0 if (c % 13) == 12 else
    3.0 if (c % 13) == 11 else
    2.0 if (c % 13) == 10 else
    1.0 if (c % 13) == 9 else 0.0
    for c in range(52)
)


def id52_list_to_ben32(cids: Sequence[int]) -> torch.Tensor:
    vec = torch.zeros(32, dtype=torch.float32)
    for cid in cids:
        vec[_ID52_TO_BEN32[cid]] += 1.0
    return vec


def cards_to_ben32(cards: Sequence[Card]) -> torch.Tensor:
    vec = torch.zeros(32, dtype=torch.float32)
    for card in cards:
        vec[_ID52_TO_BEN32[card_to_id52(card)]] += 1.0
    return vec


def vuln_we_they(vuln: int, seat: Seat) -> Tuple[float, float]:
    ns_vul = 1.0 if Vulnerability.is_vulnerable(vuln, Seat.NORTH) else 0.0
    ew_vul = 1.0 if Vulnerability.is_vulnerable(vuln, Seat.EAST) else 0.0
    if seat in (Seat.NORTH, Seat.SOUTH):
        return ns_vul, ew_vul
    return ew_vul, ns_vul


def encode_bid_sequence(
    hand_32: torch.Tensor,
    vuln_we: float,
    vuln_they: float,
    call_ids: Sequence[int],
    dealer_val: int,
    viewer_val: int,
    max_steps: int = 32,
) -> torch.Tensor:
    """Encode an auction prefix into `[T, 78]` features for `BENBidderLSTM` / `BENBidInfoLSTM`.

    Step `0` is pre-bid (before call `0`, with `prev_call = BOS (38)`).
    Step `t` (`1..L`) sees `prev_call = call_ids[t-1]` and predicts `call_ids[t]`
    when the actor at turn `t` is `viewer_val`.
    """
    n_calls = min(len(call_ids), max_steps - 1)
    steps = n_calls + 1
    x = torch.zeros((steps, BID_STEP_DIM), dtype=torch.float32)
    x[:, :32] = hand_32.view(1, 32)
    x[:, 32] = float(vuln_we)
    x[:, 33] = float(vuln_they)
    for t in range(steps):
        actor_val = (dealer_val + t) % 4
        rel = (actor_val - viewer_val) % 4
        x[t, 34 + rel] = 1.0
        prev_cid = 38 if t == 0 else int(call_ids[t - 1])
        if 0 <= prev_cid <= 38:
            x[t, 38 + prev_cid] = 1.0
        if rel == 0:
            x[t, 77] = 1.0
    return x


def belief_targets_to_bid_info(bt_52: torch.Tensor) -> torch.Tensor:
    """Convert `[52]` relative-seat belief target (`0=ME,1=LHO,2=PART,3=RHO`) to `[20]` bid_info."""
    out = torch.zeros(BID_INFO_DIM, dtype=torch.float32)
    for cid in range(52):
        rel = int(bt_52[cid].item())
        if 0 <= rel < 4:
            base = rel * 5
            out[base] += _ID52_HCP[cid] / 40.0
            ben_suit = _SUIT_TO_BEN_IDX[cid // 13]
            out[base + 1 + ben_suit] += 1.0 / 13.0
    return out


# --------------------------------------------------------------------------- #
# Neural Modules
# --------------------------------------------------------------------------- #

class _ResBlock(nn.Module):
    def __init__(self, dim: int, dropout: float = 0.05):
        super().__init__()
        self.norm = nn.LayerNorm(dim)
        self.fc1 = nn.Linear(dim, dim)
        self.fc2 = nn.Linear(dim, dim)
        self.drop = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = F.gelu(self.fc1(self.norm(x)))
        h = self.drop(h)
        h = self.fc2(h)
        return x + h


class BENBidderLSTM(nn.Module):
    """3-layer LSTM bidder over `[B, T, 78]` -> `[B, T, 38]` call logits."""

    def __init__(
        self,
        in_dim: int = BID_STEP_DIM,
        hidden_dim: int = 192,
        num_layers: int = 3,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.in_dim = in_dim
        self.hidden_dim = hidden_dim
        self.num_layers = num_layers
        self.in_proj = nn.Sequential(
            nn.Linear(in_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
        )
        self.lstm = nn.LSTM(
            input_size=hidden_dim,
            hidden_size=hidden_dim,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )
        self.norm = nn.LayerNorm(hidden_dim)
        self.head = nn.Linear(hidden_dim, NUM_CALL_ACTIONS)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.in_proj(x)
        out, _ = self.lstm(h)
        return self.head(self.norm(out))


class BENBidInfoLSTM(nn.Module):
    """2-layer LSTM predicting 20-dim `[hcp/40, S/13, H/13, D/13, C/13]` x4 seats."""

    def __init__(
        self,
        in_dim: int = BID_STEP_DIM,
        hidden_dim: int = 128,
        num_layers: int = 2,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.in_dim = in_dim
        self.hidden_dim = hidden_dim
        self.num_layers = num_layers
        self.in_proj = nn.Sequential(
            nn.Linear(in_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
        )
        self.lstm = nn.LSTM(
            input_size=hidden_dim,
            hidden_size=hidden_dim,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )
        self.norm = nn.LayerNorm(hidden_dim)
        self.head = nn.Linear(hidden_dim, BID_INFO_DIM)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.in_proj(x)
        out, _ = self.lstm(h)
        return torch.sigmoid(self.head(self.norm(out)))


class BENPlayMLP(nn.Module):
    """Structured 4x512 ResMLP for one `(role, strain)` card-play specialist."""

    def __init__(
        self,
        in_dim: int = PLAY_STATE_DIM,
        hidden_dim: int = 512,
        num_blocks: int = 3,
        dropout: float = 0.05,
    ):
        super().__init__()
        self.in_dim = in_dim
        self.hidden_dim = hidden_dim
        self.num_blocks = num_blocks
        self.in_proj = nn.Sequential(
            nn.Linear(in_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
        )
        self.blocks = nn.ModuleList(
            [_ResBlock(hidden_dim, dropout=dropout) for _ in range(num_blocks)]
        )
        self.norm = nn.LayerNorm(hidden_dim)
        self.head = nn.Linear(hidden_dim, 52)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.in_proj(x)
        for blk in self.blocks:
            h = blk(h)
        return self.head(self.norm(h))


class BENMidSDMLP(nn.Module):
    """Mid-game Single-Dummy trick distribution ResMLP (`P(decl_tricks = 0..13)`)."""

    def __init__(
        self,
        in_dim: int = SD_MID_DIM,
        hidden_dim: int = 512,
        num_blocks: int = 3,
        dropout: float = 0.05,
    ):
        super().__init__()
        self.in_dim = in_dim
        self.hidden_dim = hidden_dim
        self.num_blocks = num_blocks
        self.in_proj = nn.Sequential(
            nn.Linear(in_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
        )
        self.blocks = nn.ModuleList(
            [_ResBlock(hidden_dim, dropout=dropout) for _ in range(num_blocks)]
        )
        self.norm = nn.LayerNorm(hidden_dim)
        self.head = nn.Linear(hidden_dim, 14)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.in_proj(x)
        for blk in self.blocks:
            h = blk(h)
        return self.head(self.norm(h))


# --------------------------------------------------------------------------- #
# Live PlayContext Feature Builders
# --------------------------------------------------------------------------- #

def encode_play_context(
    ctx: PlayContext,
    bid_info_20: Optional[torch.Tensor] = None,
) -> torch.Tensor:
    """Encode a live `PlayContext` into `[380]` features for `BENPlayMLP`."""
    from bid.play_hybrid import infer_shown_voids

    vec = torch.zeros(PLAY_STATE_DIM, dtype=torch.float32)
    viewer = ctx.to_play
    v_val = int(viewer.value)
    played_by_seat: Dict[Seat, List[Card]] = {s: [] for s in Seat}
    for s, c in ctx.played:
        played_by_seat[s].append(c)

    # 1. Remaining cards of to_play (0..52)
    played_me = set(played_by_seat[viewer])
    for c in ctx.known_hands.get(viewer, ()):
        if c not in played_me:
            vec[card_to_id52(c)] = 1.0

    # 2. Remaining cards of visible other hand (52..104)
    dummy_seat = ctx.declarer.partner
    vis_seat = ctx.declarer if viewer == dummy_seat else dummy_seat
    if vis_seat in ctx.known_hands and vis_seat != viewer:
        played_vis = set(played_by_seat[vis_seat])
        for c in ctx.known_hands[vis_seat]:
            if c not in played_vis:
                vec[52 + card_to_id52(c)] = 1.0

    # 3. Played cards by relative seat (104..232)
    for s in Seat:
        rel = (int(s.value) - v_val) % 4
        base = 104 + rel * 32
        for c in played_by_seat[s]:
            vec[base + _ID52_TO_BEN32[card_to_id52(c)]] += 1.0

    # 4. Current trick cards (232..328) + leader (328..332)
    if ctx.trick:
        lead_seat = ctx.trick[0][0]
        lead_rel = (int(lead_seat.value) - v_val) % 4
        vec[328 + lead_rel] = 1.0
        for idx, (_, c) in enumerate(ctx.trick[:3]):
            vec[232 + idx * 32 + _ID52_TO_BEN32[card_to_id52(c)]] = 1.0
    else:
        vec[328] = 1.0  # ME leads

    # 5. Strain (332..337) + Role (337..340)
    vec[332 + _STRAIN_TO_IDX[ctx.strain]] = 1.0
    if viewer == ctx.declarer:
        vec[337] = 1.0
    elif viewer == dummy_seat:
        vec[338] = 1.0
    else:
        vec[339] = 1.0

    # 6. Shown voids for LHO, PART, RHO (340..352)
    voids = infer_shown_voids(ctx.played)
    for rel in (1, 2, 3):
        s = Seat((v_val + rel) % 4)
        for su in voids.get(s, ()):
            vec[340 + (rel - 1) * 4 + _SUIT_TO_BEN_IDX[int(su.value)]] = 1.0

    # 7. Scalars (352..360)
    decl_trks = completed_tricks(ctx.played, ctx.strain, ctx.declarer)
    done_trks = len(ctx.played) // 4
    def_trks = max(0, done_trks - decl_trks)
    vw, vt = vuln_we_they(ctx.vuln, viewer)
    vec[352] = decl_trks / 13.0
    vec[353] = def_trks / 13.0
    vec[354] = float(ctx.level) / 7.0
    vec[355] = float(ctx.doubled) / 2.0
    vec[356] = vw
    vec[357] = vt
    vec[358] = max(0, 13 - done_trks) / 13.0
    vec[359] = 1.0 if len(ctx.played) == 0 else 0.0

    # 8. Bid info (360..380)
    if bid_info_20 is not None:
        vec[360:380] = bid_info_20.detach().float().cpu().view(20)
    return vec


def encode_mid_sd_worlds(
    ctx: PlayContext,
    worlds: Sequence[Dict[Seat, List[Card]]],
) -> torch.Tensor:
    """Encode `M` candidate worlds + live `PlayContext` into `[M, 242]` for `BENMidSDMLP`."""
    m = len(worlds)
    out = torch.zeros((m, SD_MID_DIM), dtype=torch.float32)
    decl_val = int(ctx.declarer.value)
    played_by_seat: Dict[Seat, set] = {s: set() for s in Seat}
    for s, c in ctx.played:
        played_by_seat[s].add(c)

    # Trick & scalar tail is shared across all worlds
    tail = torch.zeros(SD_MID_DIM - 128, dtype=torch.float32)
    if ctx.trick:
        lead_rel = (int(ctx.trick[0][0].value) - decl_val) % 4
        tail[96 + lead_rel] = 1.0
        for idx, (_, c) in enumerate(ctx.trick[:3]):
            tail[idx * 32 + _ID52_TO_BEN32[card_to_id52(c)]] = 1.0
    else:
        lead_rel = (int(ctx.to_play.value) - decl_val) % 4
        tail[96 + lead_rel] = 1.0
    to_play_rel = (int(ctx.to_play.value) - decl_val) % 4
    tail[100 + to_play_rel] = 1.0
    tail[104 + _STRAIN_TO_IDX[ctx.strain]] = 1.0

    decl_trks = completed_tricks(ctx.played, ctx.strain, ctx.declarer)
    done_trks = len(ctx.played) // 4
    def_trks = max(0, done_trks - decl_trks)
    tail[109] = decl_trks / 13.0
    tail[110] = def_trks / 13.0
    tail[111] = float(ctx.level) / 7.0
    tail[112] = float(ctx.doubled) / 2.0
    tail[113] = float(len(ctx.played)) / 52.0
    out[:, 128:] = tail.unsqueeze(0)

    for w_i, w_map in enumerate(worlds):
        for s in Seat:
            rel = (int(s.value) - decl_val) % 4
            base = rel * 32
            ps = played_by_seat[s]
            for c in w_map.get(s, ()):
                if c not in ps:
                    out[w_i, base + _ID52_TO_BEN32[card_to_id52(c)]] += 1.0
    return out


# --------------------------------------------------------------------------- #
# Unified Runtime Bundle (`BENSplitEngine`)
# --------------------------------------------------------------------------- #

class BENSplitEngine:
    """Loads and runs the bundled BEN-style split models (`data/ben_split_v1.pt`)."""

    def __init__(
        self,
        bidder: Optional[BENBidderLSTM] = None,
        bid_info: Optional[BENBidInfoLSTM] = None,
        play_models: Optional[Dict[str, BENPlayMLP]] = None,
        sd_models: Optional[Dict[str, BENMidSDMLP]] = None,
        device: str | torch.device = "cpu",
        meta: Optional[Dict[str, Any]] = None,
    ):
        self.device = torch.device(device)
        self.bidder = bidder.to(self.device).eval() if bidder is not None else None
        self.bid_info = bid_info.to(self.device).eval() if bid_info is not None else None
        self.play_models: Dict[str, BENPlayMLP] = {
            k: m.to(self.device).eval() for k, m in (play_models or {}).items()
        }
        self.sd_models: Dict[str, BENMidSDMLP] = {
            k: m.to(self.device).eval() for k, m in (sd_models or {}).items()
        }
        self.meta = dict(meta or {})

    def save_checkpoint(self, path: str, extra: Optional[Dict[str, Any]] = None) -> None:
        payload: Dict[str, Any] = {"meta": {**self.meta, **(extra or {})}, "models": {}}
        if self.bidder is not None:
            payload["models"]["bidder"] = {
                "cfg": {
                    "in_dim": self.bidder.in_dim,
                    "hidden_dim": self.bidder.hidden_dim,
                    "num_layers": self.bidder.num_layers,
                },
                "state_dict": self.bidder.state_dict(),
            }
        if self.bid_info is not None:
            payload["models"]["bid_info"] = {
                "cfg": {
                    "in_dim": self.bid_info.in_dim,
                    "hidden_dim": self.bid_info.hidden_dim,
                    "num_layers": self.bid_info.num_layers,
                },
                "state_dict": self.bid_info.state_dict(),
            }
        for k, m in self.play_models.items():
            payload["models"][f"play_{k}"] = {
                "cfg": {
                    "in_dim": m.in_dim,
                    "hidden_dim": m.hidden_dim,
                    "num_blocks": m.num_blocks,
                },
                "state_dict": m.state_dict(),
            }
        for k, m in self.sd_models.items():
            payload["models"][f"sd_{k}"] = {
                "cfg": {
                    "in_dim": m.in_dim,
                    "hidden_dim": m.hidden_dim,
                    "num_blocks": m.num_blocks,
                },
                "state_dict": m.state_dict(),
            }
        torch.save(payload, path)

    @classmethod
    def from_checkpoint(
        cls,
        path: str,
        device: str | torch.device = "cpu",
    ) -> "BENSplitEngine":
        ckpt = torch.load(path, map_location="cpu", weights_only=False)
        models = ckpt.get("models", {})
        bidder = None
        if "bidder" in models:
            m = BENBidderLSTM(**models["bidder"]["cfg"])
            m.load_state_dict(models["bidder"]["state_dict"])
            bidder = m
        bid_info = None
        if "bid_info" in models:
            m = BENBidInfoLSTM(**models["bid_info"]["cfg"])
            m.load_state_dict(models["bid_info"]["state_dict"])
            bid_info = m
        play_models: Dict[str, BENPlayMLP] = {}
        sd_models: Dict[str, BENMidSDMLP] = {}
        for name, entry in models.items():
            if name.startswith("play_"):
                key = name[len("play_"):]
                m = BENPlayMLP(**entry["cfg"])
                m.load_state_dict(entry["state_dict"])
                play_models[key] = m
            elif name.startswith("sd_"):
                key = name[len("sd_"):]
                m = BENMidSDMLP(**entry["cfg"])
                m.load_state_dict(entry["state_dict"])
                sd_models[key] = m
        return cls(
            bidder=bidder,
            bid_info=bid_info,
            play_models=play_models,
            sd_models=sd_models,
            device=device,
            meta=ckpt.get("meta", {}),
        )

    @torch.no_grad()
    def predict_bid_info(
        self,
        hand: Hand | Sequence[Card],
        calls: Sequence[Call],
        seat: Seat,
        dealer: Seat,
        vuln: int = 0,
    ) -> torch.Tensor:
        if self.bid_info is None:
            return torch.zeros(BID_INFO_DIM, dtype=torch.float32)
        cards = hand.cards if hasattr(hand, "cards") else hand
        h32 = cards_to_ben32(cards)
        vw, vt = vuln_we_they(vuln, seat)
        cids = [call_to_action_id(c) for c in calls]
        x = encode_bid_sequence(h32, vw, vt, cids, int(dealer.value), int(seat.value))
        out = self.bid_info(x.unsqueeze(0).to(self.device))
        return out[0, -1].float().cpu()

    @torch.no_grad()
    def choose_bid(
        self,
        hand: Hand | Sequence[Card],
        calls: Sequence[Call],
        seat: Seat,
        dealer: Seat,
        vuln: int = 0,
    ) -> Tuple[Call, Dict[str, Any]]:
        if self.bidder is None:
            raise RuntimeError("BENSplitEngine has no bidder model loaded")
        cards = hand.cards if hasattr(hand, "cards") else hand
        h32 = cards_to_ben32(cards)
        vw, vt = vuln_we_they(vuln, seat)
        cids = [call_to_action_id(c) for c in calls]
        x = encode_bid_sequence(h32, vw, vt, cids, int(dealer.value), int(seat.value))
        logits = self.bidder(x.unsqueeze(0).to(self.device))[0, -1].float().cpu()
        mask = legal_bidding_mask(calls, my_seat=seat, dealer=dealer)[:NUM_CALL_ACTIONS]
        masked = logits.masked_fill(~mask, -1e9)
        probs = F.softmax(masked, dim=-1)
        aid = int(torch.argmax(probs).item())
        return action_id_to_call(aid), {"prob": float(probs[aid].item()), "source": "ben_bidder_lstm"}

    @torch.no_grad()
    def score_worlds_bayes_bid(
        self,
        ctx: PlayContext,
        weighted_worlds: Sequence[Tuple[Dict[Seat, List[Card]], float]],
        num_worlds: int,
        bayes_bid_beta: float = 0.5,
        min_prob: float = 0.02,
        partner_only: bool = False,
    ) -> List[Tuple[Dict[Seat, List[Card]], float]]:
        """Single-pass batched LSTM Bayes bid-likelihood world reweighting (<1 ms).

        For each hidden seat `s` that made >= 1 call in `ctx.calls`, builds ONE
        auction sequence `[L, 78]` per candidate world and evaluates
        `sum_t log P(call_t | hand_s, calls[:t])` across all worlds in one GPU/CPU
        LSTM batch.

        When ``partner_only=True``, scores only ``ctx.to_play.partner`` (matching
        MicroBridge Team Match mode where partner's bidding system is trusted
        tightly while opponents may deviate).
        """
        if (
            self.bidder is None
            or bayes_bid_beta <= 0.0
            or not ctx.calls
            or not weighted_worlds
            or num_worlds <= 0
        ):
            return list(weighted_worlds[:num_worlds])

        hidden_seats = [s for s in Seat if s not in ctx.known_hands]
        if partner_only:
            hidden_seats = [s for s in hidden_seats if s == ctx.to_play.partner]
        if not hidden_seats:
            return list(weighted_worlds[:num_worlds])

        call_ids = [call_to_action_id(c) for c in ctx.calls]
        dealer_val = int(ctx.dealer.value)
        # Precompute legal masks for each turn t in ctx.calls
        turn_masks = [
            legal_bidding_mask(
                ctx.calls[:t],
                my_seat=Seat((dealer_val + t) % 4),
                dealer=ctx.dealer,
            )[:NUM_CALL_ACTIONS]
            for t in range(len(ctx.calls))
        ]
        # Map each hidden seat to its call turn indices
        seat_turns: Dict[Seat, List[int]] = {}
        for s in hidden_seats:
            s_val = int(s.value)
            turns = [t for t in range(len(ctx.calls)) if (dealer_val + t) % 4 == s_val]
            if turns:
                seat_turns[s] = turns
        if not seat_turns:
            return list(weighted_worlds[:num_worlds])

        n_w = len(weighted_worlds)
        batch_seqs: List[torch.Tensor] = []
        meta: List[Tuple[int, Seat]] = []
        # Sequence length is len(call_ids) (steps 0..L-1 predict call_ids[0..L-1])
        prefix_cids = call_ids[:-1]
        for s, turns in seat_turns.items():
            vw, vt = vuln_we_they(ctx.vuln, s)
            s_val = int(s.value)
            for w_idx, (w_map, _) in enumerate(weighted_worlds):
                h32 = cards_to_ben32(w_map[s])
                seq = encode_bid_sequence(
                    h32, vw, vt, prefix_cids, dealer_val, s_val, max_steps=len(call_ids)
                )
                batch_seqs.append(seq)
                meta.append((w_idx, s))

        x_batch = torch.stack(batch_seqs, dim=0).to(self.device)  # [N_seq, L, 78]
        logits = self.bidder(x_batch).float().cpu()  # [N_seq, L, 38]

        ll_worlds = [0.0] * n_w
        for row, (w_idx, s) in enumerate(meta):
            for t in seat_turns[s]:
                if t >= logits.size(1):
                    continue
                m = turn_masks[t]
                probs = F.softmax(logits[row, t].masked_fill(~m, -1e9), dim=-1)
                p = float(probs[call_ids[t]].item())
                ll_worlds[w_idx] += math.log(max(min_prob, p))

        # Z-score normalize log-likelihoods across candidate worlds so beta is scale-calibrated
        if n_w >= 2:
            mu = sum(ll_worlds) / n_w
            var = sum((v - mu) ** 2 for v in ll_worlds) / n_w
            sd = math.sqrt(var)
            if sd > 1e-6:
                ll_z = [max(-3.0, min(3.0, (v - mu) / sd)) for v in ll_worlds]
            else:
                ll_z = [0.0] * n_w
        else:
            ll_z = [0.0] * n_w

        scored: List[Tuple[float, Dict[Seat, List[Card]]]] = []
        for w_idx, (w_map, w_raw) in enumerate(weighted_worlds):
            comb = math.log(max(1e-6, float(w_raw))) + float(bayes_bid_beta) * ll_z[w_idx]
            scored.append((comb, w_map))
        scored.sort(key=lambda item: item[0], reverse=True)
        top = scored[:num_worlds]
        best = top[0][0]
        return [
            (w_map, math.exp(max(-6.0, min(0.0, comb - best))))
            for comb, w_map in top
        ]

    @torch.no_grad()
    def predict_play_probs(
        self,
        ctx: PlayContext,
        legal: Sequence[Card],
        bid_info_20: Optional[torch.Tensor] = None,
    ) -> Dict[Card, float]:
        is_decl = ctx.to_play in (ctx.declarer, ctx.declarer.partner)
        is_nt = ctx.strain == Strain.NT
        key = f"{'decl' if is_decl else 'def'}_{'nt' if is_nt else 'suit'}"
        model = self.play_models.get(key)
        if model is None or not legal:
            u = 1.0 / max(1, len(legal))
            return {c: u for c in legal}
        if bid_info_20 is None and self.bid_info is not None and ctx.to_play in ctx.known_hands:
            bid_info_20 = self.predict_bid_info(
                ctx.known_hands[ctx.to_play], ctx.calls, ctx.to_play, ctx.dealer, ctx.vuln
            )
        x = encode_play_context(ctx, bid_info_20=bid_info_20)
        logits = model(x.unsqueeze(0).to(self.device))[0].float().cpu()
        mask = torch.zeros(52, dtype=torch.bool)
        for c in legal:
            mask[card_to_id52(c)] = True
        probs = F.softmax(logits.masked_fill(~mask, -1e9), dim=-1)
        return {c: float(probs[card_to_id52(c)].item()) for c in legal}

    @torch.no_grad()
    def predict_mid_sd_tricks(
        self,
        ctx: PlayContext,
        worlds: Sequence[Dict[Seat, List[Card]]],
    ) -> Optional[torch.Tensor]:
        """Predict `[M, 14]` softmax trick distribution for declarer across `M` worlds."""
        key = "mid_nt" if ctx.strain == Strain.NT else "mid_suit"
        model = self.sd_models.get(key)
        if model is None or not worlds:
            return None
        x = encode_mid_sd_worlds(ctx, worlds).to(self.device)
        return F.softmax(model(x).float().cpu(), dim=-1)

    @torch.no_grad()
    def evaluate_moves_sd_2ply(
        self,
        ctx: PlayContext,
        candidates: Sequence[Card],
        weighted_worlds: Sequence[Tuple[Dict[Seat, List[Card]], float]],
    ) -> Dict[Card, Dict[str, float]]:
        """2-ply imperfect-information Single-Dummy move evaluation (`<2 ms`).

        For each candidate card `c` and each weighted world `w`:
          1. Advances the state by playing `c` (ply 1).
          2. Simulates the next seat's realistic single-dummy reply using
             `BENPlayMLP` (ply 2, seeing only that seat's own hand + dummy +
             played cards, NOT omniscient 4-hand DD).
          3. Scores all `(candidate, world)` leaves in ONE batched `BENMidSDMLP`
             forward pass to get `P(decl_tricks = 0..13)` and exact nonlinear
             expected duplicate score / make probability.
        """
        from bid.play_hybrid import trick_winner
        from bid.scoring import calculate_contract_score
        from bid.seat_api import legal_cards

        sd_key = "mid_nt" if ctx.strain == Strain.NT else "mid_suit"
        sd_model = self.sd_models.get(sd_key)
        if sd_model is None or not candidates or not weighted_worlds:
            return {}

        is_nt = ctx.strain == Strain.NT
        dummy_seat = ctx.declarer.partner
        is_decl_side = ctx.to_play in (ctx.declarer, dummy_seat)
        needed = ctx.level + 6
        is_vul = Vulnerability.is_vulnerable(ctx.vuln, ctx.declarer)
        # Precompute duplicate score lookup for declarer tricks 0..13
        score_bins = torch.tensor(
            [
                float(
                    calculate_contract_score(
                        level=ctx.level,
                        strain=ctx.strain,
                        doubled=ctx.doubled,
                        is_vulnerable=is_vul,
                        tricks_taken=t,
                    )
                )
                for t in range(14)
            ],
            dtype=torch.float32,
        )
        if not is_decl_side:
            score_bins = -score_bins
        trick_bins = torch.arange(14, dtype=torch.float32)

        # Normalize world weights
        raw_ws = [max(1e-6, float(w)) for _, w in weighted_worlds]
        w_sum = sum(raw_ws)
        norm_ws = [w / w_sum for w in raw_ws]
        worlds_only = [wm for wm, _ in weighted_worlds]
        n_w = len(worlds_only)
        n_c = len(candidates)

        # Precompute base played set & trick state
        base_played = list(ctx.played)
        base_trick = list(ctx.trick)
        base_decl_trks = completed_tricks(base_played, ctx.strain, ctx.declarer)
        base_done_trks = len(base_played) // 4
        base_played_by_seat: Dict[Seat, set] = {s: set() for s in Seat}
        for s, c in base_played:
            base_played_by_seat[s].add(c)

        # Step 1: advance ply 1 for each candidate c
        ply1_states: List[Tuple[int, int, PlayContext]] = []
        # Group ply-2 states by play_model key so we batch BENPlayMLP replies!
        reply_batches: Dict[str, List[Tuple[int, torch.Tensor, torch.Tensor, List[Card]]]] = {}
        leaf_ctx_worlds: List[Tuple[int, int, PlayContext, Dict[Seat, List[Card]]]] = []

        # Helper to advance one card in a world
        def _advance_one(
            played_in: List[Tuple[Seat, Card]],
            trick_in: List[Tuple[Seat, Card]],
            actor: Seat,
            card: Card,
            decl_trks_in: int,
        ) -> Tuple[List[Tuple[Seat, Card]], List[Tuple[Seat, Card]], Seat, int]:
            p_new = played_in + [(actor, card)]
            t_new = trick_in + [(actor, card)]
            d_trks = decl_trks_in
            if len(t_new) == 4:
                win_seat = trick_winner(t_new, ctx.strain)
                if win_seat in (ctx.declarer, dummy_seat):
                    d_trks += 1
                return p_new, [], win_seat, d_trks
            return p_new, t_new, Seat((int(actor.value) + 1) % 4), d_trks

        # Cache bid_info per (seat, world) if bid_info model exists (fast!)
        bid_info_cache: Dict[Tuple[Seat, int], torch.Tensor] = {}

        def _get_bi(seat: Seat, w_i: int, w_map: Dict[Seat, List[Card]]) -> torch.Tensor:
            key = (seat, w_i)
            if key not in bid_info_cache:
                if self.bid_info is not None:
                    bid_info_cache[key] = self.predict_bid_info(
                        w_map[seat], ctx.calls, seat, ctx.dealer, ctx.vuln
                    )
                else:
                    bid_info_cache[key] = torch.zeros(BID_INFO_DIM, dtype=torch.float32)
            return bid_info_cache[key]

        # Build ply-1 -> ply-2 transitions
        pending_ply2: List[
            Tuple[int, int, List[Tuple[Seat, Card]], List[Tuple[Seat, Card]], Seat, int, Dict[Seat, List[Card]], List[Card]]
        ] = []
        for c_i, cand in enumerate(candidates):
            p1, t1, next_seat, d1 = _advance_one(
                base_played, base_trick, ctx.to_play, cand, base_decl_trks
            )
            for w_i, w_map in enumerate(worlds_only):
                if len(p1) >= 52:
                    # Terminal board
                    leaf_ctx = PlayContext(
                        known_hands=w_map,
                        to_play=next_seat,
                        level=ctx.level,
                        strain=ctx.strain,
                        declarer=ctx.declarer,
                        doubled=ctx.doubled,
                        vuln=ctx.vuln,
                        calls=ctx.calls,
                        dealer=ctx.dealer,
                        played=p1,
                        trick=t1,
                        past_declarer_tricks=d1,
                    )
                    leaf_ctx_worlds.append((c_i, w_i, leaf_ctx, w_map))
                    continue

                # Compute legal replies for next_seat in world w_map
                p1_by_next = set(base_played_by_seat[next_seat])
                if ctx.to_play == next_seat:
                    p1_by_next.add(cand)
                rem_next = [x for x in w_map[next_seat] if x not in p1_by_next]
                leg_next = legal_cards(rem_next, t1)
                if len(leg_next) <= 1:
                    # Forced reply — advance immediately without MLP
                    if leg_next:
                        p2, t2, s2, d2 = _advance_one(p1, t1, next_seat, leg_next[0], d1)
                    else:
                        p2, t2, s2, d2 = p1, t1, next_seat, d1
                    leaf_ctx = PlayContext(
                        known_hands=w_map,
                        to_play=s2,
                        level=ctx.level,
                        strain=ctx.strain,
                        declarer=ctx.declarer,
                        doubled=ctx.doubled,
                        vuln=ctx.vuln,
                        calls=ctx.calls,
                        dealer=ctx.dealer,
                        played=p2,
                        trick=t2,
                        past_declarer_tricks=d2,
                    )
                    leaf_ctx_worlds.append((c_i, w_i, leaf_ctx, w_map))
                    continue

                # Build single-dummy PlayContext for next_seat (only own hand + dummy!)
                vis_hands: Dict[Seat, List[Card]] = {next_seat: w_map[next_seat]}
                vis_other = ctx.declarer if next_seat == dummy_seat else dummy_seat
                if vis_other != next_seat:
                    vis_hands[vis_other] = w_map[vis_other]
                sd_ctx_next = PlayContext(
                    known_hands=vis_hands,
                    to_play=next_seat,
                    level=ctx.level,
                    strain=ctx.strain,
                    declarer=ctx.declarer,
                    doubled=ctx.doubled,
                    vuln=ctx.vuln,
                    calls=ctx.calls,
                    dealer=ctx.dealer,
                    played=p1,
                    trick=t1,
                    past_declarer_tricks=d1,
                )
                next_is_decl = next_seat in (ctx.declarer, dummy_seat)
                pm_key = f"{'decl' if next_is_decl else 'def'}_{'nt' if is_nt else 'suit'}"
                if pm_key in self.play_models:
                    bi = _get_bi(next_seat, w_i, w_map)
                    x_feat = encode_play_context(sd_ctx_next, bid_info_20=bi)
                    lmask = torch.zeros(52, dtype=torch.bool)
                    for lc in leg_next:
                        lmask[card_to_id52(lc)] = True
                    p_idx = len(pending_ply2)
                    pending_ply2.append((c_i, w_i, p1, t1, next_seat, d1, w_map, leg_next))
                    reply_batches.setdefault(pm_key, []).append((p_idx, x_feat, lmask, leg_next))
                else:
                    # Fallback: evaluate at ply 1 directly
                    leaf_ctx_worlds.append((c_i, w_i, sd_ctx_next, w_map))

        # Step 2: batched BENPlayMLP replies for all pending ply-2 states
        for pm_key, items in reply_batches.items():
            pm = self.play_models[pm_key]
            bx = torch.stack([it[1] for it in items], dim=0).to(self.device)
            bm = torch.stack([it[2] for it in items], dim=0)
            logits = pm(bx).float().cpu().masked_fill(~bm, -1e9)
            chosen_ids = logits.argmax(dim=-1).tolist()
            for (p_idx, _, _, leg_next), cid52 in zip(items, chosen_ids):
                c_i, w_i, p1, t1, next_seat, d1, w_map, _ = pending_ply2[p_idx]
                reply_card = next((lc for lc in leg_next if card_to_id52(lc) == cid52), leg_next[0])
                p2, t2, s2, d2 = _advance_one(p1, t1, next_seat, reply_card, d1)
                leaf_ctx = PlayContext(
                    known_hands=w_map,
                    to_play=s2,
                    level=ctx.level,
                    strain=ctx.strain,
                    declarer=ctx.declarer,
                    doubled=ctx.doubled,
                    vuln=ctx.vuln,
                    calls=ctx.calls,
                    dealer=ctx.dealer,
                    played=p2,
                    trick=t2,
                    past_declarer_tricks=d2,
                )
                leaf_ctx_worlds.append((c_i, w_i, leaf_ctx, w_map))

        if not leaf_ctx_worlds:
            return {}

        # Step 3: single batched BENMidSDMLP forward pass across all (candidate, world) leaves!
        sd_feats = torch.cat(
            [encode_mid_sd_worlds(lctx, [wm]) for _, _, lctx, wm in leaf_ctx_worlds],
            dim=0,
        ).to(self.device)
        sd_probs = F.softmax(sd_model(sd_feats).float().cpu(), dim=-1)  # [N_leaf, 14]
        exp_scores = (sd_probs * score_bins.unsqueeze(0)).sum(dim=-1)
        exp_trks = (sd_probs * trick_bins.unsqueeze(0)).sum(dim=-1)
        make_probs = sd_probs[:, needed:].sum(dim=-1)

        agg_score = [0.0] * n_c
        agg_trk = [0.0] * n_c
        agg_make = [0.0] * n_c
        for row, (c_i, w_i, _, _) in enumerate(leaf_ctx_worlds):
            wt = norm_ws[w_i]
            agg_score[c_i] += wt * float(exp_scores[row].item())
            agg_trk[c_i] += wt * float(exp_trks[row].item())
            agg_make[c_i] += wt * float(make_probs[row].item())

        out: Dict[Card, Dict[str, float]] = {}
        for c_i, cand in enumerate(candidates):
            out[cand] = {
                "sd_expected_score": agg_score[c_i],
                "sd_expected_declarer_tricks": agg_trk[c_i],
                "sd_make_probability": agg_make[c_i],
            }
        return out
