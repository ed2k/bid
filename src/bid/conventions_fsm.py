"""Table-driven Convention & Competitive Auction State Machine (`conv_state 0..15`).

Provides exact CPU/GPU parity across Python feature extraction (`features.py`) and
batched tensor simulation (`tensor_arena.py`) without duplicating convention logic.

Also hosts the auction-level slam helpers that need the *whole* history rather
than the last two calls: 4NT intent (RKCB vs quantitative vs minors), RKCB
interference detection, and forcing-pass detection.  These are intentionally
history-only (they never look at a hand) so both the feature extractor and the
belief-state interpreter can share one implementation.
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import torch

from bid.models import Call, CallType, Seat, Strain

CONV_NONE = 0
CONV_1NT_RESP = 1
CONV_STAYMAN = 2
CONV_JACOBY_TRANSFER = 3
CONV_JACOBY_2NT = 4
CONV_RKCB_ASK = 5
CONV_RKCB_RESP = 6
CONV_KING_ASK = 7
CONV_KING_ASK_RESP = 8
CONV_2C_STRONG = 9
CONV_COMP_ADVANCER = 10
CONV_LEBENSOHL_2NT = 11
CONV_PREEMPT_X_RESP = 12
CONV_TWO_SUITED_ADV = 13
CONV_CONTROL_CUEBID = 14
CONV_RKCB_INTERFERED = 15

CONV_STATE_NAMES: Dict[int, str] = {
    CONV_NONE: "NONE",
    CONV_1NT_RESP: "1NT_RESP",
    CONV_STAYMAN: "STAYMAN",
    CONV_JACOBY_TRANSFER: "JACOBY_TRANSFER",
    CONV_JACOBY_2NT: "JACOBY_2NT",
    CONV_RKCB_ASK: "RKCB_ASK",
    CONV_RKCB_RESP: "RKCB_RESP",
    CONV_KING_ASK: "KING_ASK",
    CONV_KING_ASK_RESP: "KING_ASK_RESP",
    CONV_2C_STRONG: "2C_STRONG",
    CONV_COMP_ADVANCER: "COMP_ADVANCER",
    CONV_LEBENSOHL_2NT: "LEBENSOHL_2NT",
    CONV_PREEMPT_X_RESP: "PREEMPT_X_RESP",
    CONV_TWO_SUITED_ADV: "TWO_SUITED_ADV",
    CONV_CONTROL_CUEBID: "CONTROL_CUEBID",
    CONV_RKCB_INTERFERED: "RKCB_INTERFERED",
}

_SUIT_STRAINS = (Strain.CLUBS, Strain.DIAMONDS, Strain.HEARTS, Strain.SPADES)


def _caller(index: int, dealer: Seat) -> Seat:
    return Seat((dealer.value + index) % 4)


def _first_bid(history) -> Optional[Call]:
    for call in history:
        if call.type == CallType.BID:
            return call
    return None


def _last_4nt_index(history) -> Optional[int]:
    found = None
    for i, call in enumerate(history):
        if call.type == CallType.BID and call.level == 4 and call.strain == Strain.NT:
            found = i
    return found


def _partnership_suit_agreement(history, dealer: Seat, side: int,
                                end_index: int) -> set:
    """Return suits both partners on ``side`` have bid before ``end_index``."""
    by_seat = {}
    for i, call in enumerate(history[:end_index]):
        if (call.type == CallType.BID and call.strain is not None
                and call.strain != Strain.NT):
            seat = _caller(i, dealer)
            if seat.value % 2 == side:
                by_seat.setdefault(seat, set()).add(int(call.strain.value))
    partners = [s for s in Seat if s.value % 2 == side]
    if len(partners) != 2:
        return set()
    return by_seat.get(partners[0], set()) & by_seat.get(partners[1], set())


def classify_4nt_intent_at(history, index: int,
                           dealer: Seat = Seat.NORTH) -> str:
    """Classify the 4NT at ``history[index]`` as RKCB / QUANTITATIVE / MINORS."""
    if index < 0 or index >= len(history):
        return "NONE"
    call = history[index]
    if call.type != CallType.BID or call.level != 4 or call.strain != Strain.NT:
        return "NONE"

    bidder = _caller(index, dealer)
    side = bidder.value % 2
    opp_last = None
    our_last = None
    our_bid_before = False
    for i in range(index):
        prev = history[i]
        if prev.type != CallType.BID:
            continue
        if _caller(i, dealer).value % 2 == side:
            our_bid_before = True
            our_last = prev
        else:
            opp_last = prev

    # Unusual 4NT: the side that has not bid uses it as a two-suiter over 4M.
    if (not our_bid_before and opp_last is not None
            and opp_last.level == 4
            and opp_last.strain in (Strain.HEARTS, Strain.SPADES)):
        return "MINORS"

    if _partnership_suit_agreement(history, dealer, side, index):
        return "RKCB"

    # Quantitative when our last call before 4NT was notrump (1NT/2NT/3NT)
    # and no suit has been agreed.  This keeps 2C-2D-2NT-4NT and
    # 1H-1S-2NT-4NT out of the RKCB response table.
    if our_last is not None and our_last.strain == Strain.NT:
        return "QUANTITATIVE"

    opening = _first_bid(history)
    if opening is not None and opening.strain == Strain.NT:
        return "QUANTITATIVE"
    return "RKCB"


def classify_4nt_intent(history, dealer: Seat = Seat.NORTH) -> str:
    """Classify the most recent 4NT in ``history``."""
    index = _last_4nt_index(history)
    if index is None:
        return "NONE"
    return classify_4nt_intent_at(history, index, dealer)


def rkcb_interference(history, dealer: Seat = Seat.NORTH) -> Tuple[bool, Optional[Call]]:
    """Return ``(interfered, call)`` when opponents bid over a RKCB 4NT."""
    index = _last_4nt_index(history)
    if index is None or classify_4nt_intent_at(history, index, dealer) != "RKCB":
        return False, None
    side = _caller(index, dealer).value % 2
    interference = None
    for i in range(index + 1, len(history)):
        call = history[i]
        if (_caller(i, dealer).value % 2 != side
                and call.type == CallType.BID and call.level >= 5):
            interference = call
    return interference is not None, interference


def detect_rkcb_interference(history, dealer: Seat = Seat.NORTH) -> bool:
    return rkcb_interference(history, dealer)[0]


def _next_contract(level: int, strain: Strain) -> Tuple[int, Strain]:
    if strain == Strain.NT:
        return level + 1, Strain.CLUBS
    return level, Strain(strain + 1)


def _is_dopi_interference(interference: Optional[Call]) -> bool:
    return (
        interference is not None
        and interference.type == CallType.BID
        and interference.level == 5
        and interference.strain in _SUIT_STRAINS
    )


def dopi_step_calls(interference: Optional[Call]) -> Tuple[Optional[Call], Optional[Call]]:
    """Return the two DOPI steps (2/5 without Q, 2/5 with Q) above interference.

    DOPI is defined only for a 5-level *suit* overcall of our RKCB 4NT.
    """
    if not _is_dopi_interference(interference):
        return None, None
    l1, s1 = _next_contract(interference.level, interference.strain)
    l2, s2 = _next_contract(l1, s1)
    return Call(CallType.BID, l1, s1), Call(CallType.BID, l2, s2)


def dopi_response(interference: Optional[Call], keycards: int,
                  has_trump_q: bool) -> Optional[Call]:
    """DOPI answer to partner's RKCB when opponents overcalled.

    ``X`` = 0 or 3 keycards, ``P`` = 1 or 4, then the two cheapest steps above
    the overcall show 2 or 5 without / with the trump queen.
    """
    if not _is_dopi_interference(interference):
        return None
    if keycards in (0, 3):
        return Call(CallType.DOUBLE)
    if keycards in (1, 4):
        return Call(CallType.PASS)
    step_no_q, step_q = dopi_step_calls(interference)
    if step_no_q is None:
        return None
    return step_q if has_trump_q else step_no_q


def decode_dopi_response(interference: Optional[Call],
                         call: Optional[Call]) -> Optional[Tuple[int, Optional[bool]]]:
    """Inverse of :func:`dopi_response`.

    Returns ``(keycards, has_trump_q)``.  The queen flag is ``None`` for the
    ambiguous 0/3 and 1/4 answers, and concrete for the 2/5 steps.
    """
    if not _is_dopi_interference(interference) or call is None:
        return None
    if call.type == CallType.DOUBLE:
        return 0, None
    if call.type == CallType.PASS:
        return 1, None
    step_no_q, step_q = dopi_step_calls(interference)
    if step_no_q is not None and call == step_no_q:
        return 2, False
    if step_q is not None and call == step_q:
        return 2, True
    return None


def detect_forcing_pass(history, my_seat: Seat,
                        dealer: Seat = Seat.NORTH) -> bool:
    """True when our side has shown a slam try and opponents bid 5+ at our turn."""
    if not history:
        return False
    # Only meaningful at the seat that is actually on turn.
    if _caller(len(history), dealer) != my_seat:
        return False
    my_side = my_seat.value % 2
    slam_try = None
    for i, call in enumerate(history):
        if _caller(i, dealer).value % 2 != my_side:
            continue
        if call.type != CallType.BID:
            continue
        if (call.level == 4 and call.strain == Strain.NT
                and classify_4nt_intent_at(history, i, dealer) == "RKCB"):
            slam_try = i
        elif call.level in (3, 4) and call.strain in _SUIT_STRAINS:
            agreement = _partnership_suit_agreement(history, dealer, my_side, i)
            if agreement and int(call.strain.value) not in agreement:
                slam_try = i
    if slam_try is None:
        return False
    last = history[-1]
    if _caller(len(history) - 1, dealer).value % 2 == my_side:
        return False
    return last.type == CallType.BID and last.level >= 5


def eval_conv_state_cpu(
    *,
    opps_bid: bool,
    partner_is_opener: bool,
    i_am_opener: bool,
    they_opened: bool,
    opp_preempted: bool,
    partner_made_last_bid: bool,
    p_first_str: str,
    p_last_str: str,
    my_first_str: str,
    my_last_str: str,
    p_last_suit_str: str,
    my_last_suit_str: str,
    agreed_trump_str: str,
    opening_bid_str: str,
    last_bid_level: int,
    last_bid_strain_str: str,
) -> int:
    """Evaluate `conv_state` (0..14) for a single Python auction state."""
    # States 1..10 retain strict historical precedence for existing `.dsl` rules
    if my_last_str == "5NT" and p_last_str in ("6C", "6D", "6H", "6S"):
        return CONV_KING_ASK_RESP
    if p_last_str == "5NT" and my_last_str in ("5C", "5D", "5H", "5S"):
        return CONV_KING_ASK
    if my_last_str == "4NT" and p_last_str in ("5C", "5D", "5H", "5S"):
        return CONV_RKCB_RESP
    # Partner's RKCB was overcalled before we could answer (DOPI/ROPI spot).
    if (
        p_last_str == "4NT"
        and last_bid_level >= 5
        and last_bid_strain_str in ("C", "D", "H", "S", "NT")
        and agreed_trump_str in ("C", "D", "H", "S")
    ):
        return CONV_RKCB_INTERFERED
    if p_last_str == "4NT" and (p_last_suit_str != "NONE" or my_last_suit_str != "NONE"):
        return CONV_RKCB_ASK
    if (not opps_bid) and (
        (i_am_opener and my_first_str in ("1H", "1S") and p_first_str == "2NT" and my_last_str == my_first_str)
        or (partner_is_opener and p_first_str in ("1H", "1S") and my_first_str == "2NT" and my_last_str == "2NT")
    ):
        return CONV_JACOBY_2NT
    if (not opps_bid) and i_am_opener and my_first_str == "1NT" and my_last_str == "1NT" and p_last_str in ("2D", "2H"):
        return CONV_JACOBY_TRANSFER
    if (not opps_bid) and (
        (i_am_opener and my_first_str == "1NT" and my_last_str == "1NT" and p_last_str == "2C")
        or (partner_is_opener and p_first_str == "1NT" and my_last_str == "2C" and p_last_str in ("2D", "2H", "2S"))
    ):
        return CONV_STAYMAN
    if (not opps_bid) and partner_is_opener and p_first_str == "1NT" and my_last_str == "NONE":
        return CONV_1NT_RESP
    if (partner_is_opener and p_first_str == "2C" and my_last_str == "NONE") or (
        i_am_opener and my_first_str == "2C" and my_last_str == "2C"
    ):
        return CONV_2C_STRONG
    if opps_bid and (not partner_is_opener) and (not i_am_opener) and (p_last_suit_str != "NONE") and (my_last_suit_str == "NONE"):
        return CONV_COMP_ADVANCER

    is_weak_preempt_open = opp_preempted or (
        they_opened
        and len(opening_bid_str) >= 2
        and (opening_bid_str in ("2D", "2H", "2S") or (opening_bid_str[0] in ("3", "4", "5", "6", "7") and not opening_bid_str.endswith("NT")))
    )

    # Extended competitive & cuebid convention states (11..14)
    if (
        agreed_trump_str != "NONE"
        and last_bid_level in (3, 4)
        and p_last_suit_str != "NONE"
        and p_last_suit_str != agreed_trump_str
        and partner_made_last_bid
    ):
        return CONV_CONTROL_CUEBID
    if is_weak_preempt_open and p_last_str == "X" and my_last_str in ("NONE", "PASS"):
        return CONV_PREEMPT_X_RESP
    if is_weak_preempt_open and p_last_str == "2NT" and last_bid_level == 2 and last_bid_strain_str == "NT":
        return CONV_LEBENSOHL_2NT
    if (
        they_opened
        and opening_bid_str in ("1C", "1D", "1H", "1S")
        and my_last_str in ("NONE", "PASS")
        and (
            (p_last_str == "2NT" and last_bid_level == 2 and last_bid_strain_str == "NT")
            or (p_last_str in ("2C", "2D", "2H", "2S") and p_last_str[1:] == opening_bid_str[1:])
        )
    ):
        return CONV_TWO_SUITED_ADV

    return CONV_NONE


def eval_conv_state_gpu(
    *,
    opps_bid: torch.Tensor,
    partner_is_opener: torch.Tensor,
    i_am_opener: torch.Tensor,
    they_opened: torch.Tensor,
    opp_preempted: torch.Tensor,
    partner_made_last_bid: torch.Tensor,
    p_first: torch.Tensor,
    p_last: torch.Tensor,
    my_first: torch.Tensor,
    my_last: torch.Tensor,
    p_last_st: torch.Tensor,
    my_last_st: torch.Tensor,
    agreed: torch.Tensor,
    opening_bid: torch.Tensor,
    last_lvl: torch.Tensor,
    last_st: torch.Tensor,
) -> torch.Tensor:
    """Vectorized PyTorch counterpart to `eval_conv_state_cpu`."""
    # Extended states 11..14 evaluated first (lowest precedence, overwritten by 1..10)
    c_s13 = (
        they_opened
        & (opening_bid >= 1)
        & (opening_bid <= 4)
        & (my_last <= 0)
        & (
            ((p_last == 10) & (last_lvl == 2) & (last_st == 4))
            | ((p_last >= 6) & (p_last <= 9) & (((p_last - 1) % 5) == ((opening_bid - 1) % 5)))
        )
    )
    ob_lvl = (opening_bid - 1) // 5 + 1
    ob_st = (opening_bid - 1) % 5
    is_weak_preempt_open = opp_preempted | (
        they_opened
        & (opening_bid >= 1)
        & (((opening_bid >= 7) & (opening_bid <= 9)) | ((ob_lvl >= 3) & (ob_st != 4)))
    )
    c_s11 = is_weak_preempt_open & (p_last == 10) & (last_lvl == 2) & (last_st == 4)
    c_s12 = is_weak_preempt_open & (p_last == 36) & (my_last <= 0)
    c_s14 = (
        (agreed >= 0)
        & ((last_lvl == 3) | (last_lvl == 4))
        & (p_last_st >= 0)
        & (p_last_st != agreed)
        & partner_made_last_bid
    )

    # Historical states 1..10 (strict precedence: 8 > 7 > 6 > 5 > 4 > 3 > 2 > 1 > 9 > 10)
    c_s10 = opps_bid & (~partner_is_opener) & (~i_am_opener) & (p_last_st >= 0) & (my_last_st < 0)
    c_s9 = (partner_is_opener & (p_first == 6) & (my_last < 0)) | (i_am_opener & (my_first == 6) & (my_last == 6))
    c_s1 = (~opps_bid) & partner_is_opener & (p_first == 5) & (my_last < 0)
    c_s2 = (~opps_bid) & (
        (i_am_opener & (my_first == 5) & (my_last == 5) & (p_last == 6))
        | (partner_is_opener & (p_first == 5) & (my_last == 6) & (p_last >= 7) & (p_last <= 9))
    )
    c_s3 = (~opps_bid) & i_am_opener & (my_first == 5) & (my_last == 5) & ((p_last == 7) | (p_last == 8))
    c_s4 = (~opps_bid) & (
        (i_am_opener & ((my_first == 3) | (my_first == 4)) & (p_first == 10) & (my_last == my_first))
        | (partner_is_opener & ((p_first == 3) | (p_first == 4)) & (my_first == 10) & (my_last == 10))
    )
    c_s5 = (p_last == 20) & ((p_last_st >= 0) | (my_last_st >= 0))
    c_s6 = (my_last == 20) & (p_last >= 21) & (p_last <= 24)
    c_s7 = (p_last == 25) & (my_last >= 21) & (my_last <= 24)
    c_s8 = (my_last == 25) & (p_last >= 26) & (p_last <= 29)
    # Partner's RKCB 4NT was overcalled before our answer (DOPI/ROPI).
    c_s15 = (p_last == 20) & (last_lvl >= 5) & (agreed >= 0)

    conv_state = torch.zeros_like(p_last)
    ordered_rules = (
        (c_s13, CONV_TWO_SUITED_ADV),
        (c_s11, CONV_LEBENSOHL_2NT),
        (c_s12, CONV_PREEMPT_X_RESP),
        (c_s14, CONV_CONTROL_CUEBID),
        (c_s10, CONV_COMP_ADVANCER),
        (c_s9, CONV_2C_STRONG),
        (c_s1, CONV_1NT_RESP),
        (c_s2, CONV_STAYMAN),
        (c_s3, CONV_JACOBY_TRANSFER),
        (c_s4, CONV_JACOBY_2NT),
        (c_s5, CONV_RKCB_ASK),
        (c_s6, CONV_RKCB_RESP),
        (c_s7, CONV_KING_ASK),
        (c_s8, CONV_KING_ASK_RESP),
        (c_s15, CONV_RKCB_INTERFERED),
    )
    for cond, code in ordered_rules:
        conv_state = torch.where(cond, torch.full_like(conv_state, code), conv_state)
    return conv_state
