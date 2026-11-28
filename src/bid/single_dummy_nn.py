"""Pure-PyTorch Single-Dummy & Opening-Lead Evaluators ported from `../ben`.

Replaces or blends omniscient Double-Dummy (`DDSolver`) rollout leaf evaluation
inside `BayesianSingleDummyBidder` with BEN's learned Single-Dummy pipeline:
  1. `BENLeadMLP` (`Lead-Suit` / `Lead-NT`): predicts the defender's opening
     lead card across `32` `AKQJT98x` buckets (`S, H, D, C`) strictly from
     single-dummy information (leader hand + auction contract/belief).
  2. `BENSingleDummyMLP` (`SD_2024-07-08-E20`): predicts a `14`-class softmax
     distribution `P(tricks = 0..13)` given the 4 hands, strain, and chosen lead.
  3. `SingleDummyContractEvaluator`: vectorized batch evaluator over terminal
     `BatchedAuctionEnv` contracts using `SCORE_LUT` for nonlinear expected EV.
"""
from __future__ import annotations

import os
from typing import Dict, Optional, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

from bid import tensor_arena as ga
from bid.models import Hand, Rank, Seat, Strain, Suit
from bid.sampling import Deal
from bid.scoring import Vulnerability

# Suit order inside BEN's 32-card and shape vectors: S, H, D, C
_BEN_SUIT_ORDER: Tuple[Suit, ...] = (Suit.SPADES, Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS)
_RANK32_SLOT: Dict[Rank, int] = {
    Rank.ACE: 0,
    Rank.KING: 1,
    Rank.QUEEN: 2,
    Rank.JACK: 3,
    Rank.TEN: 4,
    Rank.NINE: 5,
    Rank.EIGHT: 6,
}


def hand_to_ben32(hand: Hand) -> torch.Tensor:
    """Encode `Hand` into BEN's 32-dim `AKQJT98x` vector in `[S, H, D, C]` order."""
    vec = torch.zeros(32, dtype=torch.float32)
    for s_i, su in enumerate(_BEN_SUIT_ORDER):
        base = s_i * 8
        for card in hand.by_suit[su]:
            slot = _RANK32_SLOT.get(card.rank, 7)
            vec[base + slot] += 1.0
    return vec


class BENLeadMLP(nn.Module):
    """Pure-PyTorch clone of BEN's `Lead-Suit` / `Lead-NT` 32-class opening-lead network."""

    def __init__(self):
        super().__init__()
        self.fc0 = nn.Linear(57, 512)
        self.fc1 = nn.Linear(512, 512)
        self.fc2 = nn.Linear(512, 512)
        self.head = nn.Linear(512, 32)
        self.eval()

    def forward(self, x_42: torch.Tensor, b_15: torch.Tensor) -> torch.Tensor:
        h = torch.cat([x_42, b_15], dim=-1)
        h = F.relu(self.fc0(h))
        h = F.relu(self.fc1(h))
        h = F.relu(self.fc2(h))
        return F.softmax(self.head(h), dim=-1)


class BENSingleDummyMLP(nn.Module):
    """Pure-PyTorch clone of BEN's `SD_2024-07-08-E20` 14-trick distribution network."""

    def __init__(self):
        super().__init__()
        self.fc0 = nn.Linear(165, 512)
        self.fc1 = nn.Linear(512, 512)
        self.fc2 = nn.Linear(512, 512)
        self.fc3 = nn.Linear(512, 512)
        self.head = nn.Linear(512, 14)
        self.eval()

    def forward(self, x_165: torch.Tensor) -> torch.Tensor:
        h = F.relu(self.fc0(x_165))
        h = F.relu(self.fc1(h))
        h = F.relu(self.fc2(h))
        h = F.relu(self.fc3(h))
        return F.softmax(self.head(h), dim=-1)


class SingleDummyContractEvaluator(nn.Module):
    """Evaluates terminal contracts under predicted opening leads + 14-bin trick softmax."""

    def __init__(self):
        super().__init__()
        self.lead_suit = BENLeadMLP()
        self.lead_nt = BENLeadMLP()
        self.sd_net = BENSingleDummyMLP()
        self.eval()

    @classmethod
    def from_checkpoint(
        cls,
        pt_path: str,
        device: str | torch.device = "cpu",
    ) -> "SingleDummyContractEvaluator":
        model = cls().to(device)
        try:
            sd = torch.load(pt_path, map_location=device, weights_only=True)
        except TypeError:
            sd = torch.load(pt_path, map_location=device)
        model.load_state_dict(sd, strict=True)
        model.eval()
        return model

    @torch.no_grad()
    def predict_lead_and_tricks(
        self,
        deals: Sequence[Deal],
        levels: Sequence[int],
        strains: Sequence[Strain],
        declarers: Sequence[Seat],
        doubled_states: Sequence[int],
        seat_hcp_est: Optional[Dict[Seat, float]] = None,
        seat_shp_est: Optional[Dict[Seat, Sequence[float]]] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """Return `(lead_card_idx: (N,), trick_probs: (N, 14))` for N active contracts."""
        n = len(deals)
        if n == 0:
            dev = next(self.parameters()).device
            return torch.empty(0, dtype=torch.long, device=dev), torch.empty((0, 14), dtype=torch.float32, device=dev)

        dev = next(self.parameters()).device
        x_lead = torch.zeros((n, 42), dtype=torch.float32, device=dev)
        b_lead = torch.zeros((n, 15), dtype=torch.float32, device=dev)
        hands32_cache: Dict[Tuple[int, Seat], torch.Tensor] = {}

        def _h32(w_i: int, s: Seat) -> torch.Tensor:
            key = (w_i, s)
            t = hands32_cache.get(key)
            if t is None:
                t = hand_to_ben32(deals[w_i].hands[s]).to(dev)
                hands32_cache[key] = t
            return t

        is_nt_mask = torch.zeros(n, dtype=torch.bool, device=dev)
        leader_legal = torch.zeros((n, 32), dtype=torch.bool, device=dev)

        for i in range(n):
            d = deals[i]
            lvl = int(levels[i])
            st = strains[i]
            decl = declarers[i]
            dbl = int(doubled_states[i])
            lead_seat = Seat((decl.value + 1) % 4)
            # BEN NSHDC index: NT=0, S=1, H=2, D=3, C=4
            st_nshdc = 4 - st.value
            if st == Strain.NT:
                is_nt_mask[i] = True

            lead_ns = (lead_seat.value % 2) == 0
            decl_ns = (decl.value % 2) == 0
            v = d.vuln
            v_lead = 1.0 if ((v == Vulnerability.BOTH) or ((v == Vulnerability.NS) and lead_ns) or ((v == Vulnerability.EW) and (not lead_ns))) else 0.0
            v_decl = 1.0 if ((v == Vulnerability.BOTH) or ((v == Vulnerability.NS) and decl_ns) or ((v == Vulnerability.EW) and (not decl_ns))) else 0.0

            x_lead[i, 0] = float(lvl)
            x_lead[i, 1 + st_nshdc] = 1.0
            x_lead[i, 6] = 1.0 if dbl >= 1 else 0.0
            x_lead[i, 7] = 1.0 if dbl == 2 else 0.0
            x_lead[i, 8] = v_lead
            x_lead[i, 9] = v_decl
            lh32 = _h32(i, lead_seat)
            x_lead[i, 10:42] = lh32
            leader_legal[i] = lh32 > 0.5

            # Strict single-dummy belief vector from leader's seat + optional prior estimates
            rem_hcp = max(0.0, 40.0 - float(d.hands[lead_seat].hcp)) / 3.0
            for rel_i, off in enumerate((1, 2, 3)):  # dummy, righty, declarer relative to leader
                other_s = Seat((lead_seat.value + off) % 4)
                h_est = seat_hcp_est.get(other_s, rem_hcp) if seat_hcp_est else rem_hcp
                b_lead[i, rel_i] = (float(h_est) - 10.0) / 4.0
                if seat_shp_est and other_s in seat_shp_est:
                    # seat_shp_est is expected in [C, D, H, S] -> convert to BEN [S, H, D, C]
                    shp_cdhs = seat_shp_est[other_s]
                    for sh_idx, src_idx in enumerate((3, 2, 1, 0)):
                        b_lead[i, 3 + rel_i * 4 + sh_idx] = (float(shp_cdhs[src_idx]) - 3.25) / 1.75

        lead_probs = torch.zeros((n, 32), dtype=torch.float32, device=dev)
        if bool(is_nt_mask.any().item()):
            lead_probs[is_nt_mask] = self.lead_nt(x_lead[is_nt_mask], b_lead[is_nt_mask])
        suit_mask = ~is_nt_mask
        if bool(suit_mask.any().item()):
            lead_probs[suit_mask] = self.lead_suit(x_lead[suit_mask], b_lead[suit_mask])

        masked_lead = torch.where(leader_legal, lead_probs, torch.full_like(lead_probs, -1.0))
        lead_cards = masked_lead.argmax(dim=1)  # (n,)

        x_sd = torch.zeros((n, 165), dtype=torch.float32, device=dev)
        idx_ar = torch.arange(n, device=dev)
        x_sd[idx_ar, lead_cards] = 1.0
        for i in range(n):
            decl = declarers[i]
            st_nshdc = 4 - strains[i].value
            x_sd[i, 32 + st_nshdc] = 1.0
            x_sd[i, 37:69] = _h32(i, Seat((decl.value + 1) % 4))
            x_sd[i, 69:101] = _h32(i, Seat((decl.value + 2) % 4))
            x_sd[i, 101:133] = _h32(i, Seat((decl.value + 3) % 4))
            x_sd[i, 133:165] = _h32(i, decl)

        trick_probs = self.sd_net(x_sd)
        return lead_cards, trick_probs

    @torch.no_grad()
    def evaluate_env_terminals(
        self,
        deals: Sequence[Deal],
        env: ga.BatchedAuctionEnv,
        seat_hcp_est: Optional[Dict[Seat, float]] = None,
        seat_shp_est: Optional[Dict[Seat, Sequence[float]]] = None,
    ) -> torch.Tensor:
        """Compute expected NS duplicate score `(K,)` across `env` terminal contracts."""
        K = env.B
        dev = env.device
        out = torch.zeros(K, dtype=torch.float32, device=dev)
        has_contract = env.last_bid > 0
        if not bool(has_contract.any().item()):
            return out

        act_indices = torch.where(has_contract)[0].tolist()
        act_deals: list[Deal] = []
        levels: list[int] = []
        strains: list[Strain] = []
        declarers: list[Seat] = []
        dbl_states: list[int] = []
        c_indices: list[int] = []
        is_vuls: list[int] = []
        decl_is_ns_list: list[bool] = []

        for k in act_indices:
            c_idx = int(env.last_bid[k].item())
            lvl = (c_idx - 1) // 5 + 1
            st_val = (c_idx - 1) % 5
            st = Strain(st_val)
            win_side = int(env.last_bid_seat[k].item()) % 2
            decl = Seat(int(env.first_bidder[k, win_side, st_val].item()))
            dbl = int(env.doubled[k].clamp(0, 2).item())
            decl_ns = (decl.value % 2) == 0
            v = int(env.bundle.vulns[k].item())
            is_vul = int(
                (v == Vulnerability.BOTH)
                or ((v == Vulnerability.NS) and decl_ns)
                or ((v == Vulnerability.EW) and (not decl_ns))
            )
            act_deals.append(deals[k])
            levels.append(lvl)
            strains.append(st)
            declarers.append(decl)
            dbl_states.append(dbl)
            c_indices.append(c_idx)
            is_vuls.append(is_vul)
            decl_is_ns_list.append(decl_ns)

        _, trick_probs = self.predict_lead_and_tricks(
            act_deals,
            levels,
            strains,
            declarers,
            dbl_states,
            seat_hcp_est=seat_hcp_est,
            seat_shp_est=seat_shp_est,
        )
        c_t = torch.tensor(c_indices, dtype=torch.long, device=dev)
        d_t = torch.tensor(dbl_states, dtype=torch.long, device=dev)
        v_t = torch.tensor(is_vuls, dtype=torch.long, device=dev)
        lut_14 = env.score_lut[c_t, d_t, v_t, :].to(torch.float32)  # (N_act, 14)
        exp_decl = (trick_probs.to(dev) * lut_14).sum(dim=-1)
        decl_ns_t = torch.tensor(decl_is_ns_list, dtype=torch.bool, device=dev)
        exp_ns = torch.where(decl_ns_t, exp_decl, -exp_decl)
        out[torch.tensor(act_indices, dtype=torch.long, device=dev)] = exp_ns
        return out
