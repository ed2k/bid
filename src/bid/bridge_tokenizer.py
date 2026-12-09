"""Unified semantic-atom tokenizer & deterministic state encoder for full-game Bridge.

Covers BOTH bidding (38 standard calls) and card play (52 cards) in one
OOV-free vocabulary, paired with:
  - Canonical 90-action space (`0..37` calls, `38..89` cards)
  - Exact legal-move boolean masks (`legal_bidding_mask`, `legal_play_mask`)
  - Code-computed hand/trick stats (HCP, controls, LTC, suit lengths, voids)
    so the Transformer never relies on autoregressive arithmetic
  - Relative-seat 52-card belief targets (`encode_belief_targets`) for
    continuous hidden-hand calibration across both auction and play.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import torch

from bid.models import (
    ALL_STANDARD_CALLS,
    Call,
    CallType,
    Card,
    Hand,
    Rank,
    Seat,
    Strain,
    Suit,
    auction_legality_flags,
    is_call_legal,
)
from bid.play_hybrid import trick_winner

# --------------------------------------------------------------------------- #
# Special tokens & canonical 90-action space
# --------------------------------------------------------------------------- #

PAD_TOKEN = "<pad>"
BOS_TOKEN = "<bos>"
SEP_TOKEN = "<sep>"
THINK_START = "<think>"
THINK_END = "</think>"
ALERT_START = "<alert>"
ALERT_END = "</alert>"
EOS_TOKEN = "<eos>"

SPECIAL_TOKENS: Tuple[str, ...] = (
    PAD_TOKEN,
    BOS_TOKEN,
    SEP_TOKEN,
    THINK_START,
    THINK_END,
    ALERT_START,
    ALERT_END,
    EOS_TOKEN,
)

PAD_ID = 0
BOS_ID = 1
SEP_ID = 2
THINK_START_ID = 3
THINK_END_ID = 4
ALERT_START_ID = 5
ALERT_END_ID = 6
EOS_ID = 7

NUM_CALL_ACTIONS = len(ALL_STANDARD_CALLS)  # 38
NUM_CARD_ACTIONS = 52
NUM_ACTIONS = NUM_CALL_ACTIONS + NUM_CARD_ACTIONS  # 90

_CALL_TO_ACTION: Dict[Call, int] = {call: idx for idx, call in enumerate(ALL_STANDARD_CALLS)}
_SEAT_CHAR = {Seat.NORTH: "N", Seat.EAST: "E", Seat.SOUTH: "S", Seat.WEST: "W"}
_SUIT_CHAR = {Suit.CLUBS: "C", Suit.DIAMONDS: "D", Suit.HEARTS: "H", Suit.SPADES: "S"}


def call_to_token(call: Call) -> str:
    return str(call)


def card_to_token(card: Card) -> str:
    return f"{card.rank}{card.suit}"


def card_to_id52(card: Card) -> int:
    """Canonical `0..51` card index (`suit * 13 + (rank - 2)`)."""
    return int(card.suit.value) * 13 + (int(card.rank.value) - 2)


def id52_to_card(cid: int) -> Card:
    if not (0 <= cid < 52):
        raise ValueError(f"card id52 out of range: {cid}")
    return Card(Suit(cid // 13), Rank((cid % 13) + 2))


def call_to_action_id(call: Call) -> int:
    if call not in _CALL_TO_ACTION:
        raise ValueError(f"Unsupported call for 90-action space: {call}")
    return _CALL_TO_ACTION[call]


def action_id_to_call(aid: int) -> Call:
    if not (0 <= aid < NUM_CALL_ACTIONS):
        raise ValueError(f"Call action id out of range [0..37]: {aid}")
    return ALL_STANDARD_CALLS[aid]


def card_to_action_id(card: Card) -> int:
    return NUM_CALL_ACTIONS + card_to_id52(card)


def action_id_to_card(aid: int) -> Card:
    if not (NUM_CALL_ACTIONS <= aid < NUM_ACTIONS):
        raise ValueError(f"Card action id out of range [38..89]: {aid}")
    return id52_to_card(aid - NUM_CALL_ACTIONS)


# --------------------------------------------------------------------------- #
# Fixed OOV-free vocabulary
# --------------------------------------------------------------------------- #

def _build_vocab() -> Tuple[Tuple[str, ...], Dict[str, int]]:
    tokens: List[str] = list(SPECIAL_TOKENS)
    seen = set(tokens)

    def add(tok: str) -> None:
        if tok not in seen:
            seen.add(tok)
            tokens.append(tok)

    # Structural tags
    for tok in (
        "<phase:bid>", "<phase:play>", "<meta>", "<hand>", "<dummy>",
        "<auction>", "<tricks>", "<trick>", "<contract>", "<voids>", "VOID",
    ):
        add(tok)

    # Seat, dealer, declarer, relative seat & role tokens
    for sc in ("N", "E", "S", "W"):
        add(f"ME:{sc}")
        add(f"DLR:{sc}")
        add(f"DECL:{sc}")
    for tok in (
        "ROLE:BID", "ROLE:DECL", "ROLE:DUMMY", "ROLE:DEF",
        "REL:ME", "REL:LHO", "REL:PART", "REL:RHO",
    ):
        add(tok)

    # Vulnerability, scoring mode, doubled status, agreements
    for tok in (
        "VUL:NONE", "VUL:NS", "VUL:EW", "VUL:BOTH",
        "MODE:IMP", "MODE:MP",
        "DBL:0", "DBL:1", "DBL:2",
        "SYS:DEFAULT", "SYS:21GF", "SYS:PRECISION", "SYS:BRILL_TDSL",
        "OPP:DEFAULT", "OPP:BRILL", "OPP:BEN",
        "CARDING:STD", "CARDING:UDCA",
        "LEAD:4TH", "LEAD:3RD5TH", "LEAD:MUD",
    ):
        add(tok)

    # All 38 calls & all 52 cards
    for call in ALL_STANDARD_CALLS:
        add(call_to_token(call))
    for s in Suit:
        for r in Rank:
            add(card_to_token(Card(s, r)))

    # Alert / semantic meaning tags
    for tok in (
        "ALERT:NONE", "ALERT:NAT", "ALERT:ART", "ALERT:FORCING", "ALERT:GF",
        "ALERT:NF", "ALERT:SIGN_OFF", "ALERT:INV", "ALERT:SLAM",
        "ALERT:PREEMPT", "ALERT:TKO", "ALERT:NEG_X", "ALERT:PEN_X",
        "ALERT:MICH", "ALERT:U2NT", "ALERT:STAYMAN", "ALERT:XFER",
        "ALERT:JAC2N", "ALERT:RKCB", "ALERT:CONTROL",
    ):
        add(tok)

    # Deterministic hand/trick/void atoms
    for k in range(38):
        add(f"HCP:{k}")
    for k in range(13):
        add(f"CTRL:{k}")
        add(f"LTC:{k}")
    for k in range(14):
        for suit_c in ("S", "H", "D", "C"):
            add(f"LEN_{suit_c}:{k}")
        add(f"TRICKS_NS:{k}")
        add(f"TRICKS_EW:{k}")
        add(f"REMAIN_LHO:{k}")
        add(f"REMAIN_PART:{k}")
        add(f"REMAIN_RHO:{k}")
    for k in range(7, 14):
        add(f"NEEDED:{k}")
    for rel_tag in ("LHO", "PART", "RHO"):
        for suit_c in ("S", "H", "D", "C"):
            add(f"VOID_{rel_tag}:{suit_c}")
    for k in range(53):
        add(f"N:{k}")

    # CoT strategic concept atoms
    for tok in (
        "THINK:SAFETY", "THINK:FINESSE", "THINK:DROP", "THINK:DISCOVER",
        "THINK:SQUEEZE", "THINK:ENDPLAY", "THINK:HOLD_UP", "THINK:RUFF",
        "THINK:TRUMP_DRAW", "THINK:SIGNAL_ATT", "THINK:SIGNAL_CNT",
        "THINK:SIGNAL_SP", "THINK:FIT", "THINK:STOPPER", "THINK:SACRIFICE",
        "THINK:PENALTY", "THINK:SLAM_TRY", "THINK:ROUTINE",
    ):
        add(tok)

    return tuple(tokens), {tok: idx for idx, tok in enumerate(tokens)}


VOCAB: Tuple[str, ...]
TOKEN_TO_ID: Dict[str, int]
VOCAB, TOKEN_TO_ID = _build_vocab()
VOCAB_SIZE: int = len(VOCAB)


# --------------------------------------------------------------------------- #
# Code-computed bridge stat helpers
# --------------------------------------------------------------------------- #

def _as_hand(hand_or_cards: Hand | Sequence[Card]) -> Hand:
    return hand_or_cards if isinstance(hand_or_cards, Hand) else Hand(list(hand_or_cards))


def compute_ltc(hand: Hand) -> int:
    """Exact Losing Trick Count matching `BridgeFeatures` (max 12)."""
    ltc = 0
    for suit in Suit:
        cards = hand.by_suit[suit]
        slen = len(cards)
        if slen == 0:
            continue
        ranks = {c.rank for c in cards}
        checks = (Rank.ACE,) if slen == 1 else (
            (Rank.ACE, Rank.KING) if slen == 2 else (Rank.ACE, Rank.KING, Rank.QUEEN)
        )
        for rk in checks:
            if rk not in ranks:
                ltc += 1
    return min(12, ltc)


def _vuln_token(vuln: int) -> str:
    return {0: "VUL:NONE", 1: "VUL:NS", 2: "VUL:EW", 3: "VUL:BOTH"}.get(int(vuln) & 3, "VUL:NONE")


def _encode_cards_tokens(cards: Sequence[Card]) -> List[str]:
    ordered = sorted(cards, key=lambda c: (c.suit.value, c.rank.value), reverse=True)
    return [card_to_token(c) for c in ordered]


def infer_auction_alerts(
    calls: Sequence[Call],
    dealer: Seat = Seat.NORTH,
    vuln: int = 0,
) -> List[Optional[str]]:
    """Map each call in ``calls`` to an optional ``ALERT:*`` token via ``AuctionBeliefState``."""
    if not calls:
        return []
    from bid.belief_state import (
        AuctionBeliefState,
        FORCING_GAME,
        FORCING_ONE_ROUND,
    )

    state = AuctionBeliefState.from_auction(list(calls), dealer=dealer, vuln=vuln)
    cat_to_alert = {
        "STAYMAN": "ALERT:STAYMAN",
        "STAYMAN_DENY_MAJORS": "ALERT:STAYMAN",
        "STAYMAN_SHOW_MAJOR": "ALERT:STAYMAN",
        "JACOBY_TRANSFER": "ALERT:XFER",
        "MINOR_TRANSFER_OR_SIZE": "ALERT:XFER",
        "TEXAS_TRANSFER": "ALERT:XFER",
        "TRANSFER_ACCEPT": "ALERT:XFER",
        "JACOBY_2NT": "ALERT:JAC2N",
        "MICHAELS": "ALERT:MICH",
        "UNUSUAL_2NT": "ALERT:U2NT",
        "RKCB_ASK": "ALERT:RKCB",
        "RKCB_RESP": "ALERT:RKCB",
        "WEAK_TWO_OPEN": "ALERT:PREEMPT",
        "PREEMPT_OPEN": "ALERT:PREEMPT",
        "OVERCALL_VS_PREEMPT": "ALERT:PREEMPT",
        "ADVANCER_PREEMPT_OR_LIMIT_RAISE": "ALERT:INV",
        "LIMIT_OR_PREEMPT_RAISE": "ALERT:INV",
        "RESP_2NT_INV": "ALERT:INV",
        "JORDAN_2NT": "ALERT:INV",
        "TAKEOUT_X": "ALERT:TKO",
        "COMP_X": "ALERT:TKO",
        "NEGATIVE_X": "ALERT:NEG_X",
        "RESPONSIVE_X": "ALERT:NEG_X",
        "PENALTY_X": "ALERT:PEN_X",
        "POWER_X": "ALERT:PEN_X",
        "SIGN_OFF": "ALERT:SIGN_OFF",
        "RESP_2_1_GF": "ALERT:GF",
        "OPEN_2C_STRONG": "ALERT:FORCING",
        "RESP_CUEBID_OPP_SUIT": "ALERT:FORCING",
        "CUEBID_OPP_SUIT": "ALERT:FORCING",
    }
    alerts: List[Optional[str]] = []
    for m in state.sequence_log:
        tok = cat_to_alert.get(m.category)
        if tok is None:
            if m.is_artificial:
                tok = "ALERT:ART"
            elif m.call.type == CallType.BID and m.call.level >= 6:
                tok = "ALERT:SLAM"
            elif m.forcing == FORCING_GAME:
                tok = "ALERT:GF"
            elif m.forcing == FORCING_ONE_ROUND:
                tok = "ALERT:FORCING"
        alerts.append(tok if (tok and tok in TOKEN_TO_ID) else None)
    return alerts


def _encode_auction_tokens(
    history: Sequence[Call],
    alerts: Optional[Sequence[Optional[str]]] = None,
) -> List[str]:
    out: List[str] = []
    for i, call in enumerate(history):
        out.append(call_to_token(call))
        if alerts and i < len(alerts) and alerts[i]:
            a_tok = alerts[i] if alerts[i].startswith("ALERT:") else f"ALERT:{alerts[i]}"
            if a_tok in TOKEN_TO_ID:
                out.append(a_tok)
    return out


def _infer_play_progress(
    played: Sequence[Tuple[Seat, Card]],
    strain: Strain,
    declarer: Seat,
) -> Tuple[int, int, Dict[Seat, int], Dict[Seat, Set[Suit]]]:
    """Compute `(ns_tricks, ew_tricks, played_counts, inferred_voids)` from played cards."""
    ns_tricks = 0
    ew_tricks = 0
    played_counts: Dict[Seat, int] = {s: 0 for s in Seat}
    voids: Dict[Seat, Set[Suit]] = {s: set() for s in Seat}

    for s, _ in played:
        played_counts[s] += 1

    # Complete tricks + partial current trick
    for i in range(0, len(played), 4):
        trick = list(played[i:i + 4])
        if not trick:
            continue
        led_suit = trick[0][1].suit
        for seat, card in trick[1:]:
            if card.suit != led_suit:
                voids[seat].add(led_suit)
        if len(trick) == 4:
            winner = trick_winner(trick, strain)
            if winner in (Seat.NORTH, Seat.SOUTH):
                ns_tricks += 1
            else:
                ew_tricks += 1

    return ns_tricks, ew_tricks, played_counts, voids


def encode_tokens_to_ids(tokens: Sequence[str]) -> List[int]:
    ids: List[int] = []
    for tok in tokens:
        if tok not in TOKEN_TO_ID:
            raise KeyError(f"Unknown bridge vocabulary token: {tok!r}")
        ids.append(TOKEN_TO_ID[tok])
    return ids


def decode_ids_to_tokens(ids: Sequence[int]) -> List[str]:
    return [VOCAB[i] for i in ids if 0 <= i < VOCAB_SIZE]


# --------------------------------------------------------------------------- #
# Deterministic State Encoders (Bidding & Card Play)
# --------------------------------------------------------------------------- #

def encode_bidding_state(
    hand: Hand | Sequence[Card],
    history: Sequence[Call],
    seat: Seat,
    dealer: Seat,
    vuln: int = 0,
    scoring_mode: str = "IMP",
    system_tag: str = "SYS:BRILL_TDSL",
    opp_tag: str = "OPP:DEFAULT",
    alerts: Optional[Sequence[Optional[str]]] = None,
    auto_alerts: bool = False,
    max_seq_len: int = 256,
) -> List[int]:
    """Encode a bidding decision state into token IDs (ends with `<sep>`)."""
    h = _as_hand(hand)
    if alerts is None and auto_alerts and history:
        alerts = infer_auction_alerts(list(history), dealer=dealer, vuln=vuln)
    hcp = min(37, max(0, int(h.hcp)))
    ctrl = min(12, max(0, int(h.controls)))
    ltc = compute_ltc(h)

    header: List[str] = [
        BOS_TOKEN,
        "<phase:bid>",
        f"ME:{_SEAT_CHAR[seat]}",
        f"DLR:{_SEAT_CHAR[dealer]}",
        "ROLE:BID",
        _vuln_token(vuln),
        f"MODE:{scoring_mode.upper()}" if f"MODE:{scoring_mode.upper()}" in TOKEN_TO_ID else "MODE:IMP",
        system_tag if system_tag in TOKEN_TO_ID else "SYS:DEFAULT",
        opp_tag if opp_tag in TOKEN_TO_ID else "OPP:DEFAULT",
        f"HCP:{hcp}",
        f"CTRL:{ctrl}",
        f"LTC:{ltc}",
        f"LEN_S:{h.length(Suit.SPADES)}",
        f"LEN_H:{h.length(Suit.HEARTS)}",
        f"LEN_D:{h.length(Suit.DIAMONDS)}",
        f"LEN_C:{h.length(Suit.CLUBS)}",
        "<hand>",
    ]
    header.extend(_encode_cards_tokens(h.cards))
    header.append("<auction>")

    auc = _encode_auction_tokens(history, alerts=alerts)
    budget = max_seq_len - len(header) - 1  # reserve 1 slot for <sep>
    if budget < len(auc):
        auc = auc[-max(0, budget):]

    return encode_tokens_to_ids(header + auc + [SEP_TOKEN])


def encode_play_state(
    hand: Hand | Sequence[Card],
    played: Sequence[Tuple[Seat, Card]],
    calls: Sequence[Call],
    to_play: Seat,
    dealer: Seat,
    declarer: Seat,
    level: int,
    strain: Strain,
    doubled: int = 0,
    vuln: int = 0,
    dummy_cards: Optional[Sequence[Card]] = None,
    viewer: Optional[Seat] = None,
    scoring_mode: str = "IMP",
    carding_tag: str = "CARDING:STD",
    lead_tag: str = "LEAD:4TH",
    alerts: Optional[Sequence[Optional[str]]] = None,
    auto_alerts: bool = False,
    max_seq_len: int = 320,
) -> List[int]:
    """Encode a card-play decision state into token IDs (ends with `<sep>`).

    Note: ``hand`` is the acting hand's *remaining* cards (or full initial hand;
    any cards already present in ``played`` for ``to_play`` are filtered out
    automatically). When ``to_play`` is Dummy, ``viewer`` can identify Declarer
    or Dummy and ``dummy_cards`` holds visible dummy cards.
    """
    view_seat = viewer if viewer is not None else to_play
    played_by_seat: Dict[Seat, Set[Card]] = {s: set() for s in Seat}
    for s, c in played:
        played_by_seat[s].add(c)

    raw_cards = hand.cards if isinstance(hand, Hand) else list(hand)
    rem_hand = Hand([c for c in raw_cards if c not in played_by_seat[to_play]])

    ns_tricks, ew_tricks, played_counts, voids = _infer_play_progress(played, strain, declarer)
    dummy_seat = declarer.partner

    if to_play == declarer:
        role_tok = "ROLE:DECL"
    elif to_play == dummy_seat:
        role_tok = "ROLE:DUMMY"
    else:
        role_tok = "ROLE:DEF"

    rel_lho = Seat((to_play.value + 1) % 4)
    rel_part = Seat((to_play.value + 2) % 4)
    rel_rho = Seat((to_play.value + 3) % 4)

    contract_call = Call(CallType.BID, int(level), strain)
    header: List[str] = [
        BOS_TOKEN,
        "<phase:play>",
        f"ME:{_SEAT_CHAR[to_play]}",
        f"DLR:{_SEAT_CHAR[dealer]}",
        f"DECL:{_SEAT_CHAR[declarer]}",
        role_tok,
        _vuln_token(vuln),
        f"MODE:{scoring_mode.upper()}" if f"MODE:{scoring_mode.upper()}" in TOKEN_TO_ID else "MODE:IMP",
        carding_tag if carding_tag in TOKEN_TO_ID else "CARDING:STD",
        lead_tag if lead_tag in TOKEN_TO_ID else "LEAD:4TH",
        "<contract>",
        call_to_token(contract_call),
        f"DBL:{min(2, max(0, int(doubled)))}",
        f"NEEDED:{min(13, max(7, int(level) + 6))}",
        f"TRICKS_NS:{min(13, ns_tricks)}",
        f"TRICKS_EW:{min(13, ew_tricks)}",
        f"HCP:{min(37, max(0, int(rem_hand.hcp)))}",
        f"LEN_S:{rem_hand.length(Suit.SPADES)}",
        f"LEN_H:{rem_hand.length(Suit.HEARTS)}",
        f"LEN_D:{rem_hand.length(Suit.DIAMONDS)}",
        f"LEN_C:{rem_hand.length(Suit.CLUBS)}",
        f"REMAIN_LHO:{max(0, 13 - played_counts[rel_lho])}",
        f"REMAIN_PART:{max(0, 13 - played_counts[rel_part])}",
        f"REMAIN_RHO:{max(0, 13 - played_counts[rel_rho])}",
    ]

    # Observed voids relative to acting seat
    void_toks: List[str] = []
    for rel_tag, abs_seat in (("LHO", rel_lho), ("PART", rel_part), ("RHO", rel_rho)):
        for suit in sorted(voids[abs_seat], key=lambda s: s.value, reverse=True):
            void_toks.append(f"VOID_{rel_tag}:{_SUIT_CHAR[suit]}")
    if void_toks:
        header.append("<voids>")
        header.extend(void_toks)

    header.append("<hand>")
    header.extend(_encode_cards_tokens(rem_hand.cards))

    if dummy_cards is not None and len(played) > 0:
        rem_dummy = [c for c in dummy_cards if c not in played_by_seat[dummy_seat]]
        header.append("<dummy>")
        if rem_dummy:
            header.extend(_encode_cards_tokens(rem_dummy))
        else:
            header.append("VOID")

    # Auction + tricks history (trimmed from the left of tricks if needed)
    if alerts is None and auto_alerts and calls:
        alerts = infer_auction_alerts(list(calls), dealer=dealer, vuln=vuln)
    auc_section = ["<auction>"] + _encode_auction_tokens(calls, alerts=alerts)
    trick_tokens: List[str] = []
    complete_len = (len(played) // 4) * 4
    if complete_len > 0:
        trick_tokens.append("<tricks>")
        for i in range(0, complete_len, 4):
            leader = played[i][0]
            rel_idx = (leader.value - to_play.value) % 4
            rel_lbl = ("REL:ME", "REL:LHO", "REL:PART", "REL:RHO")[rel_idx]
            trick_tokens.append(rel_lbl)
            for _, c in played[i:i + 4]:
                trick_tokens.append(card_to_token(c))

    cur_trick = list(played[complete_len:])
    if cur_trick:
        leader = cur_trick[0][0]
        rel_idx = (leader.value - to_play.value) % 4
        rel_lbl = ("REL:ME", "REL:LHO", "REL:PART", "REL:RHO")[rel_idx]
        trick_tokens.append("<trick>")
        trick_tokens.append(rel_lbl)
        for _, c in cur_trick:
            trick_tokens.append(card_to_token(c))

    tail = auc_section + trick_tokens
    budget = max_seq_len - len(header) - 1
    if budget < len(tail):
        # Preserve the auction summary + header first, then most recent trick tokens
        rem_for_tricks = max(0, budget - len(auc_section))
        if rem_for_tricks > 0:
            tail = auc_section + trick_tokens[-rem_for_tricks:]
        else:
            tail = tail[-max(0, budget):]

    return encode_tokens_to_ids(header + tail + [SEP_TOKEN])


# --------------------------------------------------------------------------- #
# Strict 90-Action Legal Masks & Belief Targets
# --------------------------------------------------------------------------- #

def legal_bidding_mask(
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat = Seat.NORTH,
) -> torch.Tensor:
    """Return bool tensor `[90]` marking strictly legal calls (`0..37`)."""
    mask = torch.zeros(NUM_ACTIONS, dtype=torch.bool)
    last_bid, x_ok, xx_ok = auction_legality_flags(list(history), my_seat, dealer)
    for idx, call in enumerate(ALL_STANDARD_CALLS):
        if is_call_legal(call, last_bid, x_ok, xx_ok):
            mask[idx] = True
    return mask


def legal_play_mask(
    remaining_hand: Hand | Sequence[Card],
    trick: Sequence[Tuple[Seat, Card]] = (),
) -> torch.Tensor:
    """Return bool tensor `[90]` marking strictly legal cards (`38..89`)."""
    mask = torch.zeros(NUM_ACTIONS, dtype=torch.bool)
    cards = remaining_hand.cards if isinstance(remaining_hand, Hand) else list(remaining_hand)
    if not cards:
        return mask
    if trick:
        led_suit = trick[0][1].suit
        follow = [c for c in cards if c.suit == led_suit]
        legal = follow if follow else cards
    else:
        legal = cards
    for card in legal:
        mask[card_to_action_id(card)] = True
    return mask


def encode_belief_targets(
    hands_by_seat: Dict[Seat, Hand | Sequence[Card]],
    viewer: Seat,
    dummy_seat: Optional[Seat] = None,
    played_cards: Iterable[Card] = (),
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Build relative-seat targets `[52]` (`0=self, 1=LHO, 2=partner, 3=RHO`)
    and `hidden_mask` `[52]` (`True` only for cards whose owner is hidden).
    """
    played_set = set(played_cards)
    targets = torch.zeros(52, dtype=torch.long)
    hidden_mask = torch.ones(52, dtype=torch.bool)

    for seat in Seat:
        rel_seat = (seat.value - viewer.value) % 4
        raw = hands_by_seat[seat]
        cards = raw.cards if isinstance(raw, Hand) else list(raw)
        for card in cards:
            cid = card_to_id52(card)
            targets[cid] = rel_seat
            if seat == viewer or (dummy_seat is not None and seat == dummy_seat) or card in played_set:
                hidden_mask[cid] = False
    return targets, hidden_mask


def pad_token_batch(
    sequences: Sequence[Sequence[int]],
    pad_id: int = PAD_ID,
    device: Optional[torch.device | str] = None,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Right-pad variable-length token sequences to `(input_ids [B, T], seq_lens [B])`."""
    batch_size = len(sequences)
    max_len = max((len(s) for s in sequences), default=1)
    input_ids = torch.full((batch_size, max_len), pad_id, dtype=torch.long)
    seq_lens = torch.zeros(batch_size, dtype=torch.long)
    for b, seq in enumerate(sequences):
        n = len(seq)
        if n > 0:
            input_ids[b, :n] = torch.tensor(seq, dtype=torch.long)
        seq_lens[b] = max(1, n)
    if device is not None:
        input_ids = input_ids.to(device)
        seq_lens = seq_lens.to(device)
    return input_ids, seq_lens
