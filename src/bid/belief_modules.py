"""Modular, explainable core bidding subtrees driven by `AuctionBeliefState`.

Each module handles a clean, high-leverage bridge subtree without relying on
mutated flat-feature DSL leaves:
  1. `decide_opening`       (`core_openings`):   Standard/Brill opening ladder.
  2. `decide_nt_system`     (`core_nt_system`):  Uncontested 1NT & 2NT Stayman/Jacoby/Texas/Slam.
  3. `decide_suit_1_response` (`core_suit_1_resp`): Uncontested 1x responder 1st call (2/1 GF, raises, 1NT).
  4. `decide_strong_2c`     (`core_strong_2c`):  Uncontested strong 2C opener/responder sequences.

All modules verify call legality (`is_call_legal`) and return `(Call, rule_id, reason)`.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from bid.belief_state import AuctionBeliefState, FORCING_GAME, SUIT_NAMES
from bid.conventions_fsm import (
    classify_4nt_intent,
    decode_dopi_response,
    dopi_response,
)
from bid.models import (
    Call,
    CallType,
    Hand,
    Seat,
    Strain,
    Suit,
    is_call_legal,
)
from bid.scoring import Vulnerability

_STOPPER_KEYS = ("c_stopper", "d_stopper", "h_stopper", "s_stopper")
_TOP3_KEYS = (
    "c_top3_honors",
    "d_top3_honors",
    "h_top3_honors",
    "s_top3_honors",
)
_SUIT_HCP_KEYS = ("club_hcp", "diamond_hcp", "heart_hcp", "spade_hcp")
_LEN_KEYS = ("club_len", "diamond_len", "heart_len", "spade_len")


def _suit_len(hand: Hand, suit_idx: int) -> int:
    return int(hand.length(Suit(suit_idx)))


def _legal(
    call: Call,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Call]:
    return call if is_call_legal(call, last_bid, x_ok, xx_ok) else None


def _is_true_balanced(hand_feats: Dict[str, Any]) -> bool:
    return bool(hand_feats.get("is_balanced", False)) and int(hand_feats.get("longest_suit_len", 0)) <= 5


# ---------------------------------------------------------------------------
# 1. Core Openings (`core_openings`)
# ---------------------------------------------------------------------------

def decide_opening(
    hand: Hand,
    hand_feats: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    vuln: int,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Tuple[Call, str, str]]:
    """Open cleanly on uncontested 1st-4th seat opening turns."""
    if last_bid is not None:
        return None

    hcp = int(hand.hcp)
    is_bal = _is_true_balanced(hand_feats)
    ltc = int(hand_feats.get("losing_trick_count", 12))
    qt = float(hand_feats.get("quick_tricks", 0.0))
    longest = int(hand_feats.get("longest_suit_len", 0))
    second = int(hand_feats.get("second_longest_len", 0))
    c_len, d_len, h_len, s_len = (int(hand_feats[k]) for k in _LEN_KEYS)
    seat_pos = len(history)  # 0=1st, 1=2nd, 2=3rd, 3=4th
    is_vul = Vulnerability.is_vulnerable(vuln, my_seat)

    # Strong 2C opening
    if hcp >= 22 or (hcp >= 20 and (not is_bal) and ltc <= 3 and qt >= 4.0):
        c = _legal(Call(CallType.BID, 2, Strain.CLUBS), last_bid, x_ok, xx_ok)
        if c is not None:
            return c, "BS_OPEN_2C", f"Strong 2C opening ({hcp} HCP, LTC={ltc}, QT={qt:.1f})"

    # 2NT opening (20-21 balanced, or balish with single Ace/King & no voids)
    is_balish_2nt = is_bal or (
        int(hand_feats.get("void_count", 0)) == 0
        and int(hand_feats.get("singleton_count", 0)) == 1
        and longest <= 5
        and any(
            _suit_len(hand, si) == 1 and bool(hand.suit_masks[Suit(si)] & ((1 << 12) | (1 << 11)))
            for si in range(4)
        )
    )
    if 20 <= hcp <= 21 and is_balish_2nt:
        c = _legal(Call(CallType.BID, 2, Strain.NT), last_bid, x_ok, xx_ok)
        if c is not None:
            return c, "BS_OPEN_2NT", f"Balanced/balish 2NT opening ({hcp} HCP)"

    # 1NT opening (15-17 balanced)
    if 15 <= hcp <= 17 and is_bal:
        c = _legal(Call(CallType.BID, 1, Strain.NT), last_bid, x_ok, xx_ok)
        if c is not None:
            return c, "BS_OPEN_1NT", f"Balanced 1NT opening ({hcp} HCP)"

    # 1-level suit opening: 12+ HCP, Rule of 21, or 3rd-seat light 5-card decent suit
    r21_total = hcp + longest + second
    need_qt = 1.5 if seat_pos >= 2 else 2.0
    is_r21 = (r21_total >= 21) and (qt >= need_qt)
    longest_idx = max((3, 2, 1, 0), key=lambda i: (hand_feats[_LEN_KEYS[i]], i))
    r20_major = (
        r21_total >= 20
        and hcp >= 11
        and longest >= 5
        and longest_idx in (2, 3)
        and qt >= 2.0
        and int(hand_feats.get(_TOP3_KEYS[longest_idx], 0)) >= 2
    )
    third_seat_light = (
        seat_pos == 2
        and hcp >= 10
        and longest >= 5
        and int(hand_feats.get(_TOP3_KEYS[longest_idx], 0)) >= 2
    )
    if hcp >= 12 or is_r21 or r20_major or third_seat_light:
        if s_len >= 5 or h_len >= 5:
            st = Strain.SPADES if s_len >= h_len else Strain.HEARTS
        elif d_len >= 4 and d_len >= c_len:
            st = Strain.DIAMONDS
        elif c_len >= 3 and c_len >= d_len:
            st = Strain.CLUBS
        elif d_len > c_len:
            st = Strain.DIAMONDS
        else:
            st = Strain.CLUBS
        c = _legal(Call(CallType.BID, 1, st), last_bid, x_ok, xx_ok)
        if c is not None:
            return c, f"BS_OPEN_1{st}", f"1{st} opening ({hcp} HCP, R21={r21_total}, QT={qt:.1f})"

    # Preempts (only 1st-3rd seat; 4th seat avoids weak preempts)
    if seat_pos < 3 and 5 <= hcp <= 10:
        best_su = max((3, 2, 1, 0), key=lambda i: (hand_feats[_LEN_KEYS[i]], i))
        b_len = int(hand_feats[_LEN_KEYS[best_su]])
        b_top3 = int(hand_feats.get(_TOP3_KEYS[best_su], 0))
        b_hcp = int(hand_feats.get(_SUIT_HCP_KEYS[best_su], 0))

        # 3-level preempt with 7+ cards
        if b_len >= 7 and (b_top3 >= 1 or b_hcp >= 2):
            c = _legal(Call(CallType.BID, 3, Strain(best_su)), last_bid, x_ok, xx_ok)
            if c is not None:
                return c, f"BS_OPEN_3{SUIT_NAMES[best_su]}", f"Preemptive 3{SUIT_NAMES[best_su]} ({hcp} HCP, {b_len} cards)"

        # Weak two (2D/2H/2S) with 6 cards (Brill allows 2H with <=4 spades & totalpoints>=7)
        if best_su in (1, 2, 3) and b_len == 6:
            tot_pts = int(hand.total_points)
            if best_su == 2:
                ok_quality = (b_hcp >= 3) if is_vul else (b_top3 >= 1 or (b_hcp >= 3 and tot_pts >= 7))
                side_ok = (s_len <= 4)
            else:
                ok_quality = (b_hcp >= 3) if is_vul else (b_top3 >= 1)
                side_ok = True
            if ok_quality and side_ok:
                c = _legal(Call(CallType.BID, 2, Strain(best_su)), last_bid, x_ok, xx_ok)
                if c is not None:
                    return c, f"BS_OPEN_2{SUIT_NAMES[best_su]}", f"Weak 2{SUIT_NAMES[best_su]} ({hcp} HCP, 6 cards, suit_hcp={b_hcp})"

    return Call(CallType.PASS), "BS_OPEN_PASS", f"No opening bid ({hcp} HCP, R21={r21_total})"


# ---------------------------------------------------------------------------
# 2. Uncontested 1NT / 2NT System (`core_nt_system`)
# ---------------------------------------------------------------------------

def decide_nt_system(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Tuple[Call, str, str]]:
    """Handle uncontested 1NT (15-17) and 2NT (20-21) responder & opener continuations."""
    opening = state.opening_bid
    if opening is None or state.opening_seat is None:
        return None
    if opening not in (Call(CallType.BID, 1, Strain.NT), Call(CallType.BID, 2, Strain.NT)):
        return None
    if (state.opening_seat.value % 2) != (my_seat.value % 2):
        return None
    if view["opp_side"].bid_count > 0 or state.last_double_seat is not None:
        return None

    hcp = int(hand.hcp)
    h_len = _suit_len(hand, 2)
    s_len = _suit_len(hand, 3)
    me = view["me"]
    partner = view["partner"]
    i_am_opener = (my_seat == state.opening_seat)
    my_bids = [m.call for m in me.meanings if m.call.type == CallType.BID]
    p_bids = [m.call for m in partner.meanings if m.call.type == CallType.BID]
    is_1nt = (opening.level == 1)

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # ---- Responder's 1st call over 1NT ----
    if is_1nt and (not i_am_opener) and len(my_bids) == 0:
        if (s_len >= 6 or h_len >= 6) and hcp >= 9:
            t_call = Call(CallType.BID, 4, Strain.HEARTS if s_len >= h_len else Strain.DIAMONDS)
            return _ret(t_call, "BS_NT_TEXAS", f"Texas transfer {t_call} with 6+ major and {hcp} HCP")
        if s_len >= 5 and h_len >= 4 and hcp >= 8:
            return _ret(Call(CallType.BID, 2, Strain.CLUBS), "BS_NT_STAYMAN", f"Stayman 2C with 5-4 majors ({hcp} HCP)")
        if h_len >= 5 and s_len >= 4 and hcp >= 8:
            return _ret(Call(CallType.BID, 2, Strain.CLUBS), "BS_NT_STAYMAN", f"Stayman 2C with 5-4 majors ({hcp} HCP)")
        if s_len >= 5:
            return _ret(Call(CallType.BID, 2, Strain.HEARTS), "BS_NT_TRANSFER", f"Jacoby transfer 2H (5+ spades, {hcp} HCP)")
        if h_len >= 5:
            return _ret(Call(CallType.BID, 2, Strain.DIAMONDS), "BS_NT_TRANSFER", f"Jacoby transfer 2D (5+ hearts, {hcp} HCP)")
        if (h_len == 4 or s_len == 4) and hcp >= 8:
            return _ret(Call(CallType.BID, 2, Strain.CLUBS), "BS_NT_STAYMAN", f"Stayman 2C (4M, {hcp} HCP)")
        if hcp <= 7:
            return _ret(Call(CallType.PASS), "BS_NT_PASS", f"Passing 1NT with {hcp} HCP, no 5M")
        if 8 <= hcp <= 9:
            return _ret(Call(CallType.BID, 2, Strain.NT), "BS_NT_INV_2NT", f"Invitational 2NT over 1NT ({hcp} HCP)")
        if 10 <= hcp <= 15:
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_NT_3NT", f"3NT over 1NT ({hcp} HCP)")
        if 16 <= hcp <= 17:
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_NT_QUANT_4NT", f"Quantitative 4NT over 1NT ({hcp} HCP)")
        return _ret(Call(CallType.BID, 6, Strain.NT), "BS_NT_SLAM_6NT", f"Direct 6NT slam over 1NT ({hcp} HCP)")

    # ---- Opener's 2nd call over 1NT ----
    if is_1nt and i_am_opener and len(my_bids) == 1 and len(p_bids) == 1:
        p1 = p_bids[0]
        if p1 == Call(CallType.BID, 2, Strain.CLUBS):
            if h_len >= 4:
                return _ret(Call(CallType.BID, 2, Strain.HEARTS), "BS_1NT_STAY_2H", "Showing 4+ hearts to Stayman")
            if s_len >= 4:
                return _ret(Call(CallType.BID, 2, Strain.SPADES), "BS_1NT_STAY_2S", "Showing 4+ spades to Stayman")
            return _ret(Call(CallType.BID, 2, Strain.DIAMONDS), "BS_1NT_STAY_2D", "2D denying 4-card major")
        if p1 == Call(CallType.BID, 2, Strain.DIAMONDS):
            if h_len >= 4 and hcp >= 17:
                return _ret(Call(CallType.BID, 3, Strain.HEARTS), "BS_1NT_SUPER_ACCEPT", "Super-accepting 2D transfer with 4H & 17 HCP")
            return _ret(Call(CallType.BID, 2, Strain.HEARTS), "BS_1NT_XFER_ACCEPT", "Completing Jacoby transfer 2D->2H")
        if p1 == Call(CallType.BID, 2, Strain.HEARTS):
            if s_len >= 4 and hcp >= 17:
                return _ret(Call(CallType.BID, 3, Strain.SPADES), "BS_1NT_SUPER_ACCEPT", "Super-accepting 2H transfer with 4S & 17 HCP")
            return _ret(Call(CallType.BID, 2, Strain.SPADES), "BS_1NT_XFER_ACCEPT", "Completing Jacoby transfer 2H->2S")
        if p1 == Call(CallType.BID, 4, Strain.DIAMONDS):
            return _ret(Call(CallType.BID, 4, Strain.HEARTS), "BS_1NT_TEXAS_ACCEPT", "Completing Texas 4D->4H")
        if p1 == Call(CallType.BID, 4, Strain.HEARTS):
            return _ret(Call(CallType.BID, 4, Strain.SPADES), "BS_1NT_TEXAS_ACCEPT", "Completing Texas 4H->4S")
        if p1 == Call(CallType.BID, 2, Strain.NT):
            if hcp >= 16:
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1NT_ACCEPT_INV", f"Accepting 2NT invite with {hcp} HCP")
            return _ret(Call(CallType.PASS), "BS_1NT_DECLINE_INV", f"Declining 2NT invite with {hcp} HCP")
        if p1 == Call(CallType.BID, 4, Strain.NT):
            if hcp >= 16:
                return _ret(Call(CallType.BID, 6, Strain.NT), "BS_1NT_ACCEPT_QUANT", f"Accepting 4NT quant with {hcp} HCP")
            return _ret(Call(CallType.PASS), "BS_1NT_DECLINE_QUANT", f"Declining 4NT quant with {hcp} HCP")

    # ---- Responder's 2nd call over 1NT ----
    if is_1nt and (not i_am_opener) and len(my_bids) == 1 and len(p_bids) == 2:
        my1 = my_bids[0]
        op2 = p_bids[1]
        if my1 == Call(CallType.BID, 2, Strain.CLUBS):
            if op2 in (Call(CallType.BID, 2, Strain.HEARTS), Call(CallType.BID, 2, Strain.SPADES)):
                maj = 2 if op2.strain == Strain.HEARTS else 3
                if _suit_len(hand, maj) >= 4:
                    st = Strain(maj)
                    if hcp <= 9:
                        return _ret(Call(CallType.BID, 3, st), "BS_1NT_STAY_INV_M", f"Inviting 3{st} with 4-card fit ({hcp} HCP)")
                    if hcp <= 15:
                        return _ret(Call(CallType.BID, 4, st), "BS_1NT_STAY_GAME_M", f"Bidding 4{st} with 4-card fit ({hcp} HCP)")
                    return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1NT_STAY_RKCB", f"RKCB 4NT with {st} fit ({hcp} HCP)")
            if hcp <= 7:
                return _ret(Call(CallType.PASS), "BS_1NT_GARBAGE_PASS", f"Passing Stayman rebid {op2} with {hcp} HCP")
            if hcp <= 9:
                return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1NT_STAY_2NT", f"Inviting 2NT after Stayman ({hcp} HCP)")
            if hcp <= 15:
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1NT_STAY_3NT", f"Bidding 3NT after Stayman ({hcp} HCP)")
            if hcp <= 17:
                return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1NT_STAY_4NT", f"Quantitative 4NT after Stayman ({hcp} HCP)")
            return _ret(Call(CallType.BID, 6, Strain.NT), "BS_1NT_STAY_6NT", f"Bidding 6NT after Stayman ({hcp} HCP)")

        if my1 in (Call(CallType.BID, 2, Strain.DIAMONDS), Call(CallType.BID, 2, Strain.HEARTS)):
            t_maj = 2 if my1.strain == Strain.DIAMONDS else 3
            t_len = _suit_len(hand, t_maj)
            t_st = Strain(t_maj)
            if op2 == Call(CallType.BID, 3, t_st):
                if hcp >= 7:
                    return _ret(Call(CallType.BID, 4, t_st), "BS_1NT_SUPER_GAME", "Bidding game after super-accept")
                return _ret(Call(CallType.PASS), "BS_1NT_SUPER_PASS", "Passing super-accept with bust")
            if hcp <= 7:
                return _ret(Call(CallType.PASS), "BS_1NT_XFER_PASS", f"Signing off in {op2} ({hcp} HCP)")
            if hcp <= 9:
                if t_len >= 6:
                    return _ret(Call(CallType.BID, 3, t_st), "BS_1NT_XFER_INV_M", f"Inviting 3{t_st} with 6+ cards ({hcp} HCP)")
                return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1NT_XFER_INV_2NT", f"Inviting 2NT with 5{t_st} ({hcp} HCP)")
            if hcp <= 15:
                if t_len >= 6:
                    return _ret(Call(CallType.BID, 4, t_st), "BS_1NT_XFER_4M", f"Bidding 4{t_st} with 6+ cards ({hcp} HCP)")
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1NT_XFER_3NT", f"Choice of games 3NT with 5{t_st} ({hcp} HCP)")
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1NT_XFER_SLAM", f"Slam try 4NT after transfer ({hcp} HCP)")

    # ---- Responder's 1st call over 2NT (20-21) ----
    if (not is_1nt) and (not i_am_opener) and len(my_bids) == 0:
        if s_len >= 5:
            return _ret(Call(CallType.BID, 3, Strain.HEARTS), "BS_2NT_TRANSFER", f"Transfer 3H (5+ spades over 2NT, {hcp} HCP)")
        if h_len >= 5:
            return _ret(Call(CallType.BID, 3, Strain.DIAMONDS), "BS_2NT_TRANSFER", f"Transfer 3D (5+ hearts over 2NT, {hcp} HCP)")
        if (h_len == 4 or s_len == 4) and hcp >= 4:
            return _ret(Call(CallType.BID, 3, Strain.CLUBS), "BS_2NT_STAYMAN", f"Stayman 3C over 2NT (4M, {hcp} HCP)")
        if hcp <= 3:
            return _ret(Call(CallType.PASS), "BS_2NT_PASS", f"Passing 2NT with {hcp} HCP")
        if hcp <= 10:
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_2NT_3NT", f"3NT over 2NT ({hcp} HCP)")
        if hcp <= 12:
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_2NT_QUANT_4NT", f"Quantitative 4NT over 2NT ({hcp} HCP)")
        return _ret(Call(CallType.BID, 6, Strain.NT), "BS_2NT_6NT", f"6NT slam over 2NT ({hcp} HCP)")

    # ---- Opener's 2nd call over 2NT ----
    if (not is_1nt) and i_am_opener and len(my_bids) == 1 and len(p_bids) == 1:
        p1 = p_bids[0]
        if p1 == Call(CallType.BID, 3, Strain.CLUBS):
            if h_len >= 4:
                return _ret(Call(CallType.BID, 3, Strain.HEARTS), "BS_2NT_STAY_3H", "Showing 4H over 3C Stayman")
            if s_len >= 4:
                return _ret(Call(CallType.BID, 3, Strain.SPADES), "BS_2NT_STAY_3S", "Showing 4S over 3C Stayman")
            return _ret(Call(CallType.BID, 3, Strain.DIAMONDS), "BS_2NT_STAY_3D", "3D denying 4-card major")
        if p1 == Call(CallType.BID, 3, Strain.DIAMONDS):
            return _ret(Call(CallType.BID, 3, Strain.HEARTS), "BS_2NT_XFER_ACCEPT", "Completing 3D->3H transfer")
        if p1 == Call(CallType.BID, 3, Strain.HEARTS):
            return _ret(Call(CallType.BID, 3, Strain.SPADES), "BS_2NT_XFER_ACCEPT", "Completing 3H->3S transfer")
        if p1 == Call(CallType.BID, 4, Strain.NT):
            if hcp >= 21:
                return _ret(Call(CallType.BID, 6, Strain.NT), "BS_2NT_ACCEPT_QUANT", "Accepting 4NT quant with 21 HCP")
            return _ret(Call(CallType.PASS), "BS_2NT_DECLINE_QUANT", "Declining 4NT quant with 20 HCP")

    # ---- Responder's 2nd call over 2NT ----
    if (not is_1nt) and (not i_am_opener) and len(my_bids) == 1 and len(p_bids) == 2:
        my1 = my_bids[0]
        op2 = p_bids[1]
        if my1 == Call(CallType.BID, 3, Strain.CLUBS):
            if op2 in (Call(CallType.BID, 3, Strain.HEARTS), Call(CallType.BID, 3, Strain.SPADES)):
                maj = 2 if op2.strain == Strain.HEARTS else 3
                if _suit_len(hand, maj) >= 4:
                    st = Strain(maj)
                    if hcp <= 10:
                        return _ret(Call(CallType.BID, 4, st), "BS_2NT_STAY_4M", f"Bidding 4{st} with 4-card fit ({hcp} HCP)")
                    return _ret(Call(CallType.BID, 4, Strain.NT), "BS_2NT_STAY_RKCB", f"RKCB 4NT with {st} slam interest ({hcp} HCP)")
            if hcp <= 10:
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_2NT_STAY_3NT", f"3NT after Stayman ({hcp} HCP)")
            if hcp <= 12:
                return _ret(Call(CallType.BID, 4, Strain.NT), "BS_2NT_STAY_4NT", f"Quantitative 4NT after Stayman ({hcp} HCP)")
            return _ret(Call(CallType.BID, 6, Strain.NT), "BS_2NT_STAY_6NT", f"6NT after Stayman ({hcp} HCP)")

        if my1 in (Call(CallType.BID, 3, Strain.DIAMONDS), Call(CallType.BID, 3, Strain.HEARTS)):
            t_maj = 2 if my1.strain == Strain.DIAMONDS else 3
            t_len = _suit_len(hand, t_maj)
            t_st = Strain(t_maj)
            if hcp <= 3:
                return _ret(Call(CallType.PASS), "BS_2NT_XFER_PASS", f"Passing {op2} with {hcp} HCP")
            if hcp <= 10:
                if (
                    9 <= hcp <= 10
                    and t_len >= 5
                    and (hand_feats.get("has_singleton") or hand_feats.get("has_void"))
                ):
                    side_4 = [si for si in range(t_maj) if _suit_len(hand, si) >= 4]
                    if side_4:
                        best_side = max(side_4, key=lambda i: (_suit_len(hand, i), i))
                        return _ret(
                            Call(CallType.BID, 4, Strain(best_side)),
                            "BS_2NT_XFER_4SUIT",
                            f"Natural 4{SUIT_NAMES[best_side]} slam try after transfer ({hcp} HCP, shortness)",
                        )
                if t_len >= 6:
                    return _ret(Call(CallType.BID, 4, t_st), "BS_2NT_XFER_4M", f"4{t_st} with 6+ cards ({hcp} HCP)")
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_2NT_XFER_3NT", f"Choice of games 3NT with 5{t_st} ({hcp} HCP)")
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_2NT_XFER_SLAM", f"Slam try 4NT over 2NT ({hcp} HCP)")

    return None


# ---------------------------------------------------------------------------
# 3. Uncontested 1-Suit Responder 1st Call (`core_suit_1_resp`)
# ---------------------------------------------------------------------------

def decide_suit_1_response(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Tuple[Call, str, str]]:
    """Responder's 1st call in an uncontested 1C/1D/1H/1S opening auction."""
    opening = state.opening_bid
    if opening is None or state.opening_seat is None:
        return None
    if opening.level != 1 or opening.strain in (None, Strain.NT):
        return None
    if my_seat != state.opening_seat.partner:
        return None
    if len(view["me"].meanings) > 0 or view["my_side"].bid_count != 1:
        return None
    if view["opp_side"].bid_count > 0 or state.last_double_seat is not None:
        return None

    hcp = int(hand.hcp)
    tot_pts = int(hand.total_points)
    op_st = int(opening.strain.value)  # 0..3
    op_strain = Strain(op_st)
    c_len, d_len, h_len, s_len = (int(hand_feats[k]) for k in _LEN_KEYS)
    sup_len = _suit_len(hand, op_st)
    passed_hand = bool(view["me"].passed_hand)

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # Bust hand (< 6 HCP, or not enough distribution for raise)
    if hcp < 6 and not (op_st in (2, 3) and sup_len >= 4 and tot_pts >= 6):
        return _ret(Call(CallType.PASS), "BS_1X_RESP_PASS", f"Passing 1{op_strain} with {hcp} HCP")

    # Over 1H / 1S opening
    if op_st in (2, 3):
        if sup_len >= 4:
            if hcp >= 13 and not passed_hand:
                return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1M_JACOBY_2NT", f"Jacoby 2NT GF raise ({sup_len} trumps, {hcp} HCP)")
            if sup_len >= 5 and hcp <= 9 and (hand_feats.get("has_singleton") or hand_feats.get("has_void")):
                return _ret(Call(CallType.BID, 4, op_strain), "BS_1M_PREEMPT_4M", f"Preemptive 4{op_strain} ({sup_len} trumps, {hcp} HCP, shortness)")
            if 10 <= hcp <= 12 or (10 <= tot_pts <= 12 and sup_len >= 4):
                return _ret(Call(CallType.BID, 3, op_strain), "BS_1M_LIMIT_3M", f"Limit raise 3{op_strain} ({sup_len} trumps, {hcp} HCP)")
            if 6 <= tot_pts <= 9:
                return _ret(Call(CallType.BID, 2, op_strain), "BS_1M_RAISE_2M", f"Single raise 2{op_strain} ({sup_len} trumps, {hcp} HCP)")

        if op_st == 2 and s_len >= 5:
            return _ret(Call(CallType.BID, 1, Strain.SPADES), "BS_1H_1S", f"1S response over 1H ({s_len}S, {hcp} HCP)")

        # A strong balanced hand with no real fit should describe its strength
        # with 2NT/3NT, not force a 2/1 minor that buries it.  The 1m path
        # already defers 18+ balanced hands to the base system (see below), so
        # mirror that here; this keeps the notrump anchor the slam machinery
        # needs.  With 4+ trumps the Jacoby branch above still wins.
        if hcp >= 18 and sup_len <= 3 and _is_true_balanced(hand_feats):
            return None

        # 2/1 GF in lower suit (if 12+ and unpassed) — prefer 2/1 with 12+ & 3 trumps so we establish GF
        if hcp >= 12 and not passed_hand:
            cands_21: List[int] = []
            for su_i in (2, 1, 0):
                if su_i >= op_st:
                    continue
                min_l = 5 if su_i == 2 else 4
                if _suit_len(hand, su_i) >= min_l:
                    cands_21.append(su_i)
            if cands_21:
                best_21 = max(cands_21, key=lambda i: (_suit_len(hand, i), i))
                return _ret(
                    Call(CallType.BID, 2, Strain(best_21)),
                    "BS_1M_2_1_GF",
                    f"2/1 GF response 2{SUIT_NAMES[best_21]} ({_suit_len(hand, best_21)} cards, {hcp} HCP)",
                )

        if op_st == 2 and s_len >= 4:
            return _ret(Call(CallType.BID, 1, Strain.SPADES), "BS_1H_1S", f"1S response over 1H ({s_len}S, {hcp} HCP)")

        if sup_len == 3:
            # A limit raise promises four trumps.  With only three, show the
            # fit at the two level and let opener invite.
            return _ret(Call(CallType.BID, 2, op_strain), "BS_1M_RAISE_2M_3", f"3-card raise 2{op_strain} ({hcp} HCP)")

        if hcp >= 13 and _is_true_balanced(hand_feats):
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1M_3NT", f"13+ balanced without fit; bidding 3NT ({hcp} HCP)")

        return _ret(Call(CallType.BID, 1, Strain.NT), "BS_1M_1NT", f"1NT response to 1{op_strain} ({hcp} HCP)")

    # Over 1C / 1D opening
    if h_len >= 4 or s_len >= 4:
        if h_len >= 5 and s_len >= 5:
            maj = Strain.SPADES
        elif h_len > s_len:
            maj = Strain.HEARTS
        elif s_len > h_len:
            maj = Strain.SPADES
        else:
            maj = Strain.HEARTS  # up-the-line 4-4 majors
        return _ret(Call(CallType.BID, 1, maj), "BS_1m_1M", f"1{maj} response over 1{op_strain} ({hcp} HCP)")

    if op_st == 0 and d_len >= 4 and (hcp < 10 or d_len >= c_len):
        return _ret(Call(CallType.BID, 1, Strain.DIAMONDS), "BS_1C_1D", f"1D response over 1C ({d_len}D, {hcp} HCP)")

    # No 4-card major
    if _is_true_balanced(hand_feats):
        if 6 <= hcp <= 10:
            return _ret(Call(CallType.BID, 1, Strain.NT), "BS_1m_1NT", f"1NT over 1{op_strain} ({hcp} HCP)")
        if 11 <= hcp <= 12:
            return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1m_2NT", f"Invitational 2NT over 1{op_strain} ({hcp} HCP)")
        if 13 <= hcp <= 17:
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1m_3NT", f"3NT over 1{op_strain} ({hcp} HCP)")
        if hcp >= 18:
            return None  # Let DSL/slam logic handle 18+ balanced opposite 1m

    if hcp >= 12 and not passed_hand and op_st == 1 and c_len >= 5:
        return _ret(Call(CallType.BID, 2, Strain.CLUBS), "BS_1D_2C_GF", f"2/1 GF 2C over 1D ({c_len}C, {hcp} HCP)")

    min_sup_req = 4 if op_st == 1 else 5
    if sup_len >= min_sup_req:
        if 10 <= hcp <= 12:
            return _ret(Call(CallType.BID, 3, op_strain), "BS_1m_3m", f"Limit raise 3{op_strain} ({sup_len} cards, {hcp} HCP)")
        return _ret(Call(CallType.BID, 2, op_strain), "BS_1m_2m", f"Raise 2{op_strain} ({sup_len} cards, {hcp} HCP)")

    return _ret(Call(CallType.BID, 1, Strain.NT), "BS_1m_1NT_FALLBACK", f"1NT fallback over 1{op_strain} ({hcp} HCP)")


# ---------------------------------------------------------------------------
# 3b. Coherent Full-Subtree Uncontested 1-Suit System (`core_1suit_system`)
# ---------------------------------------------------------------------------

def _all_unbid_stopped(
    hand_feats: Dict[str, Any],
    partner: Any,
    skip_suits: Sequence[int],
) -> bool:
    for si in range(4):
        if si in skip_suits:
            continue
        if int(hand_feats.get(_STOPPER_KEYS[si], 0)) <= 0 and not partner.stopper_shown[si]:
            return False
    return True


def _decide_1suit_round1(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Tuple[Call, str, str]]:
    """Round 1 (responder 1st call) in `core_1suit_system`."""
    opening = state.opening_bid
    if opening is None or opening.strain is None:
        return None
    hcp = int(hand.hcp)
    tot_pts = int(hand.total_points)
    op_st = int(opening.strain.value)
    op_strain = Strain(op_st)
    c_len, d_len, h_len, s_len = (int(hand_feats[k]) for k in _LEN_KEYS)
    sup_len = _suit_len(hand, op_st)
    passed_hand = bool(view["me"].passed_hand)
    has_short = bool(hand_feats.get("has_singleton") or hand_feats.get("has_void"))

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # Allow 5 HCP over 1M with 3+ support & singleton/void (tot_pts >= 6)
    shape_raise_1m = (op_st in (2, 3) and tot_pts >= 6 and (sup_len >= 4 or (sup_len == 3 and has_short)))
    if hcp < 6 and not shape_raise_1m:
        return _ret(Call(CallType.PASS), "BS_1X_RESP_PASS", f"Passing 1{op_strain} with {hcp} HCP")

    if op_st in (2, 3):
        if sup_len >= 4:
            if hcp >= 13 and not passed_hand:
                return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1M_JACOBY_2NT", f"Jacoby 2NT GF raise ({sup_len} trumps, {hcp} HCP)")
            if sup_len >= 5 and hcp <= 9 and has_short:
                return _ret(Call(CallType.BID, 4, op_strain), "BS_1M_PREEMPT_4M", f"Preemptive 4{op_strain} ({sup_len} trumps, {hcp} HCP, shortness)")
            if (10 <= hcp <= 12) or (10 <= tot_pts <= 12 and sup_len >= 4):
                return _ret(Call(CallType.BID, 3, op_strain), "BS_1M_LIMIT_3M", f"Limit raise 3{op_strain} ({sup_len} trumps, {hcp} HCP)")
            if 6 <= tot_pts <= 9:
                return _ret(Call(CallType.BID, 2, op_strain), "BS_1M_RAISE_2M", f"Single raise 2{op_strain} ({sup_len} trumps, {hcp} HCP)")

        # Over 1S with 12+ HCP & 5+H unpassed -> prioritize 2H (2/1 GF) ahead of 2D/2C
        if op_st == 3 and h_len >= 5 and hcp >= 12 and not passed_hand:
            return _ret(Call(CallType.BID, 2, Strain.HEARTS), "BS_1S_2H_GF", f"2/1 GF 2H over 1S ({h_len}H, {hcp} HCP)")

        if op_st == 2 and s_len >= 5:
            return _ret(Call(CallType.BID, 1, Strain.SPADES), "BS_1H_1S", f"1S response over 1H ({s_len}S, {hcp} HCP)")

        # Strong balanced, no fit: keep the notrump anchor (see the identical
        # guard in decide_suit_1_response).
        if hcp >= 18 and sup_len <= 3 and _is_true_balanced(hand_feats):
            return None

        if hcp >= 12 and not passed_hand:
            cands_21 = [
                su_i
                for su_i in (2, 1, 0)
                if su_i < op_st and _suit_len(hand, su_i) >= (5 if su_i == 2 else 4)
            ]
            if cands_21:
                best_21 = max(cands_21, key=lambda i: (_suit_len(hand, i), i))
                return _ret(
                    Call(CallType.BID, 2, Strain(best_21)),
                    "BS_1M_2_1_GF",
                    f"2/1 GF response 2{SUIT_NAMES[best_21]} ({_suit_len(hand, best_21)} cards, {hcp} HCP)",
                )

        if op_st == 2 and s_len >= 4:
            return _ret(Call(CallType.BID, 1, Strain.SPADES), "BS_1H_1S", f"1S response over 1H ({s_len}S, {hcp} HCP)")

        if sup_len == 3:
            # A limit raise promises four trumps.  With only three, show the
            # fit at the two level and let opener invite.
            if hcp >= 6 or (hcp == 5 and has_short and tot_pts >= 6):
                return _ret(Call(CallType.BID, 2, op_strain), "BS_1M_RAISE_2M_3", f"3-card raise 2{op_strain} ({hcp} HCP, tot={tot_pts})")

        if hcp >= 13 and _is_true_balanced(hand_feats):
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1M_3NT", f"13+ balanced without fit; bidding 3NT ({hcp} HCP)")

        return _ret(Call(CallType.BID, 1, Strain.NT), "BS_1M_1NT", f"1NT response to 1{op_strain} ({hcp} HCP)")

    # Over 1C / 1D opening
    if h_len >= 8 and hcp <= 10:
        return _ret(Call(CallType.BID, 4, Strain.HEARTS), "BS_1m_4H_PREEMPT", f"Preemptive 4H with {h_len} hearts ({hcp} HCP)")
    if s_len >= 8 and hcp <= 10:
        return _ret(Call(CallType.BID, 4, Strain.SPADES), "BS_1m_4S_PREEMPT", f"Preemptive 4S with {s_len} spades ({hcp} HCP)")
    if h_len >= 7 and hcp <= 9 and s_len < 4:
        return _ret(Call(CallType.BID, 3, Strain.HEARTS), "BS_1m_3H_PREEMPT", f"Preemptive 3H with {h_len} hearts ({hcp} HCP)")
    if s_len >= 7 and hcp <= 9 and h_len < 4:
        return _ret(Call(CallType.BID, 3, Strain.SPADES), "BS_1m_3S_PREEMPT", f"Preemptive 3S with {s_len} spades ({hcp} HCP)")

    if h_len >= 4 or s_len >= 4:
        if h_len >= 5 and s_len >= 5:
            maj = Strain.SPADES
        elif h_len > s_len:
            maj = Strain.HEARTS
        elif s_len > h_len:
            maj = Strain.SPADES
        else:
            maj = Strain.HEARTS
        return _ret(Call(CallType.BID, 1, maj), "BS_1m_1M", f"1{maj} response over 1{op_strain} ({hcp} HCP)")

    if op_st == 0 and d_len >= 4 and (hcp < 10 or d_len >= c_len):
        return _ret(Call(CallType.BID, 1, Strain.DIAMONDS), "BS_1C_1D", f"1D response over 1C ({d_len}D, {hcp} HCP)")

    if _is_true_balanced(hand_feats):
        if 6 <= hcp <= 10:
            return _ret(Call(CallType.BID, 1, Strain.NT), "BS_1m_1NT", f"1NT over 1{op_strain} ({hcp} HCP)")
        if 11 <= hcp <= 12:
            return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1m_2NT", f"Invitational 2NT over 1{op_strain} ({hcp} HCP)")
        if 13 <= hcp <= 17:
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1m_3NT", f"3NT over 1{op_strain} ({hcp} HCP)")
        if hcp >= 18:
            return None

    if hcp >= 12 and not passed_hand and op_st == 1 and c_len >= 5:
        return _ret(Call(CallType.BID, 2, Strain.CLUBS), "BS_1D_2C_GF", f"2/1 GF 2C over 1D ({c_len}C, {hcp} HCP)")

    min_sup_req = 4 if op_st == 1 else 5
    if sup_len >= min_sup_req:
        if 10 <= hcp <= 12:
            return _ret(Call(CallType.BID, 3, op_strain), "BS_1m_3m", f"Limit raise 3{op_strain} ({sup_len} cards, {hcp} HCP)")
        return _ret(Call(CallType.BID, 2, op_strain), "BS_1m_2m", f"Raise 2{op_strain} ({sup_len} cards, {hcp} HCP)")

    return _ret(Call(CallType.BID, 1, Strain.NT), "BS_1m_1NT_FALLBACK", f"1NT fallback over 1{op_strain} ({hcp} HCP)")


def _decide_1suit_round2(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    p_bid: Call,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Tuple[Call, str, str]]:
    """Round 2 (opener rebid) in `core_1suit_system`."""
    opening = state.opening_bid
    if opening is None or opening.strain is None or p_bid.strain is None:
        return None
    op_st = int(opening.strain.value)
    op_strain = Strain(op_st)
    p_lvl = p_bid.level
    p_st = int(p_bid.strain.value)
    hcp = int(hand.hcp)
    tot_pts = int(hand.total_points)
    ltc = int(hand_feats.get("losing_trick_count", 12))
    is_bal = _is_true_balanced(hand_feats)
    is_semi = bool(hand_feats.get("is_semi_balanced", False))

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # A. Direct raise of opener's suit (1x - 2x/3x/4x)
    if p_st == op_st:
        if op_st in (2, 3):
            if p_lvl == 2:
                if tot_pts >= 18 or (hcp >= 17 and ltc <= 5):
                    return _ret(Call(CallType.BID, 4, op_strain), "BS_1M_R2_ACCEPT_4M", f"Accepting 2{op_strain} to 4{op_strain} ({hcp} HCP, tot={tot_pts})")
                if 16 <= tot_pts <= 17:
                    return _ret(Call(CallType.BID, 3, op_strain), "BS_1M_R2_INV_3M", f"Game try 3{op_strain} over 2{op_strain} ({hcp} HCP, tot={tot_pts})")
                return _ret(Call(CallType.PASS), "BS_1M_R2_PASS_2M", f"Passing 2{op_strain} raise ({hcp} HCP, tot={tot_pts})")
            if p_lvl == 3:
                if hcp >= 14 or tot_pts >= 15:
                    return _ret(Call(CallType.BID, 4, op_strain), "BS_1M_R2_ACCEPT_3M", f"Accepting limit 3{op_strain} ({hcp} HCP, tot={tot_pts})")
                return _ret(Call(CallType.PASS), "BS_1M_R2_PASS_3M", f"Declining limit 3{op_strain} ({hcp} HCP)")
            if hcp >= 18 and int(hand.controls) >= 6:
                return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1M_R2_RKCB", f"Slam try 4NT over 4{op_strain} ({hcp} HCP)")
            return _ret(Call(CallType.PASS), "BS_1M_R2_PASS_4M", f"Passing 4{op_strain} raise ({hcp} HCP)")
        # 1m - 2m / 3m
        if p_lvl == 2:
            if hcp >= 18 and is_bal:
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1m_R2_3NT", f"Balanced 18+ over 2{op_strain} -> 3NT ({hcp} HCP)")
            if 16 <= hcp <= 17 and is_bal:
                return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1m_R2_2NT", f"Balanced 16-17 over 2{op_strain} -> 2NT ({hcp} HCP)")
            return _ret(Call(CallType.PASS), "BS_1m_R2_PASS_2m", f"Passing 2{op_strain} raise ({hcp} HCP)")
        if p_lvl == 3:
            if hcp >= 12 and is_bal:
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1m_R2_3M_3NT", f"Balanced over limit 3{op_strain} -> 3NT ({hcp} HCP)")
            if hcp >= 15 and ltc <= 5:
                return _ret(Call(CallType.BID, 5, op_strain), "BS_1m_R2_5m", f"Accepting 3{op_strain} to 5{op_strain} ({hcp} HCP)")
            return _ret(Call(CallType.PASS), "BS_1m_R2_PASS_3m", f"Passing 3{op_strain} limit raise ({hcp} HCP)")
        return _ret(Call(CallType.PASS), "BS_1m_R2_PASS_HIGH", f"Passing high raise {p_bid}")

    # B. Jacoby 2NT over 1M (uncontested GF)
    if op_st in (2, 3) and p_bid == Call(CallType.BID, 2, Strain.NT):
        shorts = [si for si in range(4) if si != op_st and _suit_len(hand, si) <= 1]
        if shorts and hcp <= 16:
            best_sh = min(shorts, key=lambda i: (_suit_len(hand, i), -i))
            return _ret(
                Call(CallType.BID, 3, Strain(best_sh)),
                "BS_1M_J2NT_SHORT",
                f"Jacoby 2NT rebid showing {SUIT_NAMES[best_sh]} shortness ({hcp} HCP)",
            )
        if hcp >= 17:
            return _ret(Call(CallType.BID, 3, op_strain), "BS_1M_J2NT_STRONG", f"Jacoby 2NT extra strength 3{op_strain} ({hcp} HCP)")
        if 15 <= hcp <= 16:
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1M_J2NT_MED", f"Jacoby 2NT medium 3NT ({hcp} HCP, no shortness)")
        return _ret(Call(CallType.BID, 4, op_strain), "BS_1M_J2NT_MIN", f"Jacoby 2NT minimum 4{op_strain} ({hcp} HCP)")

    # C. 1x - 1NT
    if p_bid == Call(CallType.BID, 1, Strain.NT):
        if is_bal:
            if hcp <= 14:
                return _ret(Call(CallType.PASS), "BS_1X_1NT_PASS", f"Passing 1NT balanced minimum ({hcp} HCP)")
            if 18 <= hcp <= 19:
                return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1X_1NT_2NT", f"Inviting 2NT over 1NT ({hcp} HCP)")
            if hcp >= 20:
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_1NT_3NT", f"Bidding 3NT over 1NT ({hcp} HCP)")
        if _suit_len(hand, op_st) >= 6:
            lvl_r = 3 if (hcp >= 16 or tot_pts >= 17) else 2
            return _ret(Call(CallType.BID, lvl_r, op_strain), "BS_1X_1NT_REBID6", f"Rebidding 6+ {op_strain} over 1NT ({hcp} HCP)")
        # Show non-reverse 4+ lower suit if distributional (not 4432/5332)
        if not is_bal:
            lower_4 = [si for si in range(op_st) if _suit_len(hand, si) >= 4]
            if lower_4:
                best_l = max(lower_4, key=lambda i: (_suit_len(hand, i), i))
                return _ret(Call(CallType.BID, 2, Strain(best_l)), "BS_1X_1NT_LOWER", f"Showing 4+ {SUIT_NAMES[best_l]} over 1NT ({hcp} HCP)")
            if hcp >= 16:
                rev_4 = [si for si in range(op_st + 1, 4) if _suit_len(hand, si) >= 4]
                # Over 1H-1NT partner denied 4S, so skip spades when op_st == 2
                if op_st == 2:
                    rev_4 = [si for si in rev_4 if si != 3]
                if rev_4:
                    best_r = max(rev_4, key=lambda i: (_suit_len(hand, i), i))
                    return _ret(Call(CallType.BID, 2, Strain(best_r)), "BS_1X_1NT_REV", f"Reverse 2{SUIT_NAMES[best_r]} over 1NT ({hcp} HCP)")
        if 18 <= hcp <= 19 and is_semi:
            return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1X_1NT_2NT", f"Strong 2NT over 1NT ({hcp} HCP)")
        return _ret(Call(CallType.PASS), "BS_1X_1NT_PASS", f"Passing 1NT minimum ({hcp} HCP)")

    # D. 1m - 2NT / 1x - 3NT
    if op_st in (0, 1) and p_bid == Call(CallType.BID, 2, Strain.NT):
        if hcp >= 14 or tot_pts >= 15:
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1m_2NT_3NT", f"Accepting 2NT invite to 3NT ({hcp} HCP)")
        return _ret(Call(CallType.PASS), "BS_1m_2NT_PASS", f"Declining 2NT invite ({hcp} HCP)")
    if p_bid == Call(CallType.BID, 3, Strain.NT):
        if hcp >= 19:
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_3NT_4NT", f"Quantitative 4NT over 3NT ({hcp} HCP)")
        return _ret(Call(CallType.PASS), "BS_1X_3NT_PASS", f"Passing 3NT ({hcp} HCP)")

    # E. 1-over-1 (`1x - 1y`, 1RF — NEVER pass)
    if p_lvl == 1 and 0 <= p_st <= 3:
        # Raise 4-card major immediately
        if p_st in (2, 3) and _suit_len(hand, p_st) >= 4:
            r_st = Strain(p_st)
            if tot_pts >= 19 or (hcp >= 18 and ltc <= 5):
                return _ret(Call(CallType.BID, 4, r_st), "BS_1X_1M_4M", f"Double-jump raise 4{r_st} ({hcp} HCP, tot={tot_pts})")
            if 16 <= tot_pts <= 18:
                return _ret(Call(CallType.BID, 3, r_st), "BS_1X_1M_3M", f"Jump raise 3{r_st} ({hcp} HCP, tot={tot_pts})")
            return _ret(Call(CallType.BID, 2, r_st), "BS_1X_1M_2M", f"Simple raise 2{r_st} with 4-card support ({hcp} HCP)")

        # Bid unbid 4-card major at 1-level (1H over 1C-1D, 1S over 1m-1H or 1C-1D)
        unbid_1m = [mi for mi in (2, 3) if mi > p_st and mi != op_st and _suit_len(hand, mi) >= 4]
        if unbid_1m:
            # 1C-1D with both 4H & 4S bids 1H up-the-line
            best_m = unbid_1m[0] if (p_st == 1 and 2 in unbid_1m and 3 in unbid_1m and _suit_len(hand, 2) == _suit_len(hand, 3)) else max(unbid_1m, key=lambda i: (_suit_len(hand, i), i))
            return _ret(Call(CallType.BID, 1, Strain(best_m)), "BS_1X_1Y_1M", f"Showing 4+ {SUIT_NAMES[best_m]} at 1-level ({hcp} HCP)")

        # Balanced NT rebids (12-14 -> 1NT, 18-19 -> 2NT, 20+ -> 3NT)
        if is_bal or (is_semi and p_st in (2, 3) and _suit_len(hand, op_st) <= 5 and _suit_len(hand, p_st) <= 3):
            if hcp <= 14:
                return _ret(Call(CallType.BID, 1, Strain.NT), "BS_1X_1Y_1NT", f"Balanced/semi-bal 1NT rebid ({hcp} HCP)")
            if 18 <= hcp <= 19:
                return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1X_1Y_2NT", f"Strong balanced 2NT rebid ({hcp} HCP)")
            if hcp >= 20:
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_1Y_3NT", f"Balanced 20+ 3NT rebid ({hcp} HCP)")

        # 6+ opener suit
        if _suit_len(hand, op_st) >= 6:
            if op_st in (2, 3) and (tot_pts >= 19 or hcp >= 18):
                return _ret(Call(CallType.BID, 4, op_strain), "BS_1M_1Y_4M", f"Self-sufficient 4{op_strain} ({hcp} HCP)")
            lvl_o = 3 if (tot_pts >= 16 or hcp >= 16) else 2
            return _ret(Call(CallType.BID, lvl_o, op_strain), "BS_1X_1Y_REBID_X", f"Rebidding 6+ {op_strain} at {lvl_o}-level ({hcp} HCP)")

        # Lower 4+ side suit (non-reverse at 2-level, or strong jump shift at 3-level with 17+ HCP)
        lower_side = [si for si in range(op_st) if si != p_st and _suit_len(hand, si) >= 4]
        if lower_side:
            best_ls = max(lower_side, key=lambda i: (_suit_len(hand, i), i))
            if hcp >= 17 or (tot_pts >= 18 and hcp >= 16):
                return _ret(Call(CallType.BID, 3, Strain(best_ls)), "BS_1X_1Y_3SIDE", f"Jump shift 3{SUIT_NAMES[best_ls]} ({hcp} HCP, tot={tot_pts})")
            return _ret(Call(CallType.BID, 2, Strain(best_ls)), "BS_1X_1Y_2SIDE", f"Natural non-reverse 2{SUIT_NAMES[best_ls]} ({hcp} HCP)")

        # Reverse into higher 4+ suit (16+ HCP)
        if hcp >= 16:
            rev_side = [si for si in range(op_st + 1, 4) if si != p_st and _suit_len(hand, si) >= 4]
            if rev_side:
                best_rv = max(rev_side, key=lambda i: (_suit_len(hand, i), i))
                return _ret(Call(CallType.BID, 2, Strain(best_rv)), "BS_1X_1Y_REVERSE", f"Reverse 2{SUIT_NAMES[best_rv]} ({hcp} HCP)")

        # Support responder's major with 3 cards or minor with 4 cards
        if p_st in (2, 3) and _suit_len(hand, p_st) >= 3:
            lvl_sup = 3 if tot_pts >= 17 else 2
            return _ret(Call(CallType.BID, lvl_sup, Strain(p_st)), "BS_1X_1M_3CARD_RAISE", f"3-card raise {lvl_sup}{SUIT_NAMES[p_st]} ({hcp} HCP)")
        if p_st == 1 and _suit_len(hand, 1) >= 4:
            lvl_d = 3 if hcp >= 16 else 2
            return _ret(Call(CallType.BID, lvl_d, Strain.DIAMONDS), "BS_1C_1D_RAISE_D", f"4+ diamond support {lvl_d}D ({hcp} HCP)")

        # Safe fallback in 1RF: prefer 1NT if balancedish <=14, else 2{op_st}
        if hcp <= 14 and not hand_feats.get("has_void"):
            return _ret(Call(CallType.BID, 1, Strain.NT), "BS_1X_1Y_1NT_FB", f"Fallback 1NT rebid over {p_bid} ({hcp} HCP)")
        return _ret(Call(CallType.BID, 2, op_strain), "BS_1X_1Y_REBID_FB", f"Fallback 2{op_strain} over {p_bid} ({hcp} HCP)")

    # F. 2-over-1 GF (`1x - 2y`, y < x — NEVER pass)
    if p_lvl == 2 and 0 <= p_st < op_st:
        if op_st == 3 and p_st == 2 and _suit_len(hand, 2) >= 3:
            return _ret(Call(CallType.BID, 3, Strain.HEARTS), "BS_21_SUPPORT_2H", f"3+ H support 3H over 2/1 2H ({hcp} HCP)")
        if op_st == 3 and _suit_len(hand, 2) >= 4 and p_st != 2:
            return _ret(Call(CallType.BID, 2, Strain.HEARTS), "BS_21_SHOW_4H", f"Showing 4+ H over 1S-2{SUIT_NAMES[p_st]} ({hcp} HCP)")
        if op_st == 2 and p_st == 0 and _suit_len(hand, 3) >= 4:
            return _ret(Call(CallType.BID, 2, Strain.SPADES), "BS_21_SHOW_4S", f"Showing 4+ S over 1H-2C ({hcp} HCP)")
        if _suit_len(hand, op_st) >= 6:
            return _ret(Call(CallType.BID, 2, op_strain), "BS_21_REBID_6", f"Rebidding 6+ {op_strain} in 2/1 GF ({hcp} HCP)")
        if is_bal or is_semi:
            return _ret(Call(CallType.BID, 2, Strain.NT), "BS_21_2NT", f"Balanced 2NT rebid in 2/1 GF ({hcp} HCP)")
        if _suit_len(hand, p_st) >= 4:
            return _ret(Call(CallType.BID, 3, Strain(p_st)), "BS_21_SUPPORT_2m", f"Supporting partner's {SUIT_NAMES[p_st]} at 3-level ({hcp} HCP)")
        unbid_m = [si for si in (0, 1) if si != op_st and si != p_st and _suit_len(hand, si) >= 4]
        if unbid_m:
            best_um = max(unbid_m, key=lambda i: (_suit_len(hand, i), i))
            lvl_um = 2 if best_um > p_st else 3
            return _ret(Call(CallType.BID, lvl_um, Strain(best_um)), "BS_21_UNBID_SUIT", f"Showing 4+ {SUIT_NAMES[best_um]} in 2/1 GF ({hcp} HCP)")
        return _ret(Call(CallType.BID, 2, op_strain), "BS_21_REBID_WAIT", f"Waiting rebid 2{op_strain} in 2/1 GF ({hcp} HCP)")

    return None


def _decide_1suit_round3(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    my1: Call,
    op2: Call,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Tuple[Call, str, str]]:
    """Round 3 (responder 2nd call) in `core_1suit_system`."""
    opening = state.opening_bid
    if opening is None or opening.strain is None or my1.strain is None or op2.strain is None:
        return None
    op_st = int(opening.strain.value)
    op_strain = Strain(op_st)
    my1_st = int(my1.strain.value)
    op2_st = int(op2.strain.value)
    partner = view["partner"]
    my_side = view["my_side"]
    hcp = int(hand.hcp)
    ctrls = int(hand.controls)
    comb_lo = hcp + int(partner.hcp_lo)
    is_gf = (my_side.forcing_level == FORCING_GAME)

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # A. Opener already reached game (3NT / 4M / 5m)
    is_game_op2 = (op2_st == 4 and op2.level >= 3) or (op2_st in (2, 3) and op2.level >= 4) or (op2_st in (0, 1) and op2.level >= 5)
    if is_game_op2:
        fit_maj = None
        if my_side.agreed_suit in (2, 3):
            fit_maj = int(my_side.agreed_suit)
        elif op2_st in (2, 3) and _suit_len(hand, op2_st) + int(partner.min_len[op2_st]) >= 8:
            fit_maj = op2_st
        elif op_st in (2, 3) and _suit_len(hand, op_st) + int(partner.min_len[op_st]) >= 8:
            fit_maj = op_st
        if fit_maj is not None and comb_lo >= 31 and ctrls >= 5:
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_RKCB", f"Slam try 4NT over {op2} ({SUIT_NAMES[fit_maj]} fit, comb>={comb_lo})")
        if op2 == Call(CallType.BID, 3, Strain.NT) and comb_lo >= 32:
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_QUANT_4NT", f"Quantitative 4NT over 3NT (comb>={comb_lo})")
        return _ret(Call(CallType.PASS), "BS_1X_R3_PASS_GAME", f"Passing game {op2} (comb>={comb_lo})")

    # B. Responder bid Jacoby 2NT (`my1 == 2NT` over 1M) and opener described (3x / 3M / 3NT)
    if op_st in (2, 3) and my1 == Call(CallType.BID, 2, Strain.NT):
        if hcp >= 16 or (comb_lo >= 31 and ctrls >= 5):
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1M_R3_J2NT_RKCB", f"RKCB 4NT after Jacoby 2NT-{op2} (comb>={comb_lo})")
        return _ret(Call(CallType.BID, 4, op_strain), "BS_1M_R3_J2NT_4M", f"Signing off 4{op_strain} after Jacoby 2NT-{op2} ({hcp} HCP)")

    # C. Opener rebid 1NT (12-14 balanced)
    if op2 == Call(CallType.BID, 1, Strain.NT):
        if my1_st in (2, 3) and _suit_len(hand, my1_st) >= 6:
            my1_str = Strain(my1_st)
            if hcp <= 9:
                return _ret(Call(CallType.BID, 2, my1_str), "BS_1X_R3_1NT_SIGNOFF_M", f"Signoff 2{my1_str} with 6+ cards ({hcp} HCP)")
            if hcp <= 12:
                return _ret(Call(CallType.BID, 3, my1_str), "BS_1X_R3_1NT_INV_M", f"Invitational 3{my1_str} with 6+ cards ({hcp} HCP)")
            return _ret(Call(CallType.BID, 4, my1_str), "BS_1X_R3_1NT_4M", f"Bidding 4{my1_str} with 6+ cards ({hcp} HCP)")
        has_pref_m = (op_st in (2, 3) and _suit_len(hand, op_st) >= 3)
        if hcp <= 9:
            if has_pref_m:
                return _ret(Call(CallType.BID, 2, op_strain), "BS_1X_R3_1NT_PREF", f"Preference 2{op_strain} over 1NT ({hcp} HCP)")
            return _ret(Call(CallType.PASS), "BS_1X_R3_1NT_PASS", f"Passing 1NT rebid ({hcp} HCP)")
        if hcp <= 12:
            if has_pref_m:
                return _ret(Call(CallType.BID, 3, op_strain), "BS_1X_R3_1NT_INV_PREF", f"Inviting 3{op_strain} over 1NT ({hcp} HCP)")
            return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1X_R3_1NT_2NT", f"Inviting 2NT over 1NT rebid ({hcp} HCP)")
        if hcp <= 17:
            if has_pref_m:
                return _ret(Call(CallType.BID, 4, op_strain), "BS_1X_R3_1NT_GAME_M", f"Bidding 4{op_strain} over 1NT ({hcp} HCP)")
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_1NT_3NT", f"Bidding 3NT over 1NT rebid ({hcp} HCP)")
        if has_pref_m:
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_1NT_RKCB", f"Slam try 4NT over 1NT ({hcp} HCP)")
        return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_1NT_QUANT", f"Quantitative 4NT over 1NT ({hcp} HCP)")

    # D. Opener rebid 2NT (18-19 balanced non-GF OR 12+ GF in 2/1)
    if op2 == Call(CallType.BID, 2, Strain.NT):
        if op_st in (2, 3) and _suit_len(hand, op_st) >= 3:
            if comb_lo >= 31 and ctrls >= 5:
                return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_2NT_RKCB", f"RKCB 4NT with {op_strain} fit (comb>={comb_lo})")
            return _ret(Call(CallType.BID, 4, op_strain), "BS_1X_R3_2NT_4M", f"Bidding 4{op_strain} over 2NT ({hcp} HCP)")
        if my1_st in (2, 3) and _suit_len(hand, my1_st) >= 6:
            if comb_lo >= 31 and ctrls >= 5:
                return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_2NT_RKCB", f"RKCB 4NT with {SUIT_NAMES[my1_st]} fit (comb>={comb_lo})")
            return _ret(Call(CallType.BID, 4, Strain(my1_st)), "BS_1X_R3_2NT_4M_OWN", f"Bidding 4{SUIT_NAMES[my1_st]} over 2NT ({hcp} HCP)")
        if (not is_gf) and hcp <= 5:
            return _ret(Call(CallType.PASS), "BS_1X_R3_2NT_PASS", f"Passing 2NT jump rebid ({hcp} HCP)")
        if comb_lo >= 32:
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_2NT_QUANT", f"Quantitative 4NT over 2NT (comb>={comb_lo})")
        return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_2NT_3NT", f"Bidding 3NT over 2NT ({hcp} HCP)")

    # E. Opener raised responder's 1st suit (2y / 3y)
    if op2_st == my1_st and 0 <= my1_st <= 3:
        my1_str = Strain(my1_st)
        if is_gf:
            if comb_lo >= 31 and ctrls >= 5 and my1_st in (2, 3):
                return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_RAISE_RKCB", f"RKCB 4NT after {op2} raise (comb>={comb_lo})")
            if my1_st in (2, 3):
                return _ret(Call(CallType.BID, 4, my1_str), "BS_1X_R3_GF_4M", f"Bidding 4{my1_str} game after GF raise ({hcp} HCP)")
            if _all_unbid_stopped(hand_feats, partner, [op_st, my1_st]):
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_GF_3NT", f"Bidding 3NT after GF minor raise ({hcp} HCP)")
            return _ret(Call(CallType.BID, 5, my1_str), "BS_1X_R3_GF_5m", f"Bidding 5{my1_str} after GF raise ({hcp} HCP)")
        if my1_st in (2, 3):
            if op2.level == 3:
                if hcp >= 7:
                    return _ret(Call(CallType.BID, 4, my1_str), "BS_1X_R3_3M_4M", f"Accepting 3{my1_str} jump raise to 4{my1_str} ({hcp} HCP)")
                return _ret(Call(CallType.PASS), "BS_1X_R3_3M_PASS", f"Passing 3{my1_str} raise ({hcp} HCP)")
            if hcp <= 9:
                return _ret(Call(CallType.PASS), "BS_1X_R3_2M_PASS", f"Passing 2{my1_str} raise ({hcp} HCP)")
            if hcp <= 12:
                return _ret(Call(CallType.BID, 3, my1_str), "BS_1X_R3_2M_INV", f"Inviting 3{my1_str} after 2{my1_str} raise ({hcp} HCP)")
            return _ret(Call(CallType.BID, 4, my1_str), "BS_1X_R3_2M_4M", f"Bidding 4{my1_str} after 2{my1_str} raise ({hcp} HCP)")
        # Minor raise (1C - 1D - 2D/3D)
        if op2.level == 3:
            if hcp >= 8:
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_3D_3NT", f"Bidding 3NT over 3{my1_str} ({hcp} HCP)")
            return _ret(Call(CallType.PASS), "BS_1X_R3_3D_PASS", f"Passing 3{my1_str} ({hcp} HCP)")
        if hcp <= 10:
            return _ret(Call(CallType.PASS), "BS_1X_R3_2D_PASS", f"Passing 2{my1_str} ({hcp} HCP)")
        if hcp <= 12:
            return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1X_R3_2D_2NT", f"Inviting 2NT over 2{my1_str} ({hcp} HCP)")
        return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_2D_3NT", f"Bidding 3NT over 2{my1_str} ({hcp} HCP)")

    # F. Opener rebid opener's own suit (2x / 3x)
    if op2_st == op_st:
        if is_gf:
            if op_st in (2, 3) and _suit_len(hand, op_st) >= 3:
                if comb_lo >= 31 and ctrls >= 5:
                    return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_REBID_RKCB", f"RKCB 4NT with {op_strain} fit (comb>={comb_lo})")
                return _ret(Call(CallType.BID, 4, op_strain), "BS_1X_R3_GF_PREF_4M", f"Bidding 4{op_strain} over {op2} ({_suit_len(hand, op_st)} trumps)")
            if my1_st in (2, 3) and _suit_len(hand, my1_st) >= 6:
                return _ret(Call(CallType.BID, 4, Strain(my1_st)), "BS_1X_R3_GF_OWN_4M", f"Bidding 4{SUIT_NAMES[my1_st]} over {op2}")
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_GF_REBID_3NT", f"Bidding 3NT in GF after {op2} ({hcp} HCP)")
        if op2.level == 3:
            if hcp <= 6:
                return _ret(Call(CallType.PASS), "BS_1X_R3_3X_PASS", f"Passing 3{op_strain} jump rebid ({hcp} HCP)")
            if op_st in (2, 3) and _suit_len(hand, op_st) >= 2:
                return _ret(Call(CallType.BID, 4, op_strain), "BS_1X_R3_3X_4M", f"Bidding 4{op_strain} over 3{op_strain} ({hcp} HCP)")
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_3X_3NT", f"Bidding 3NT over 3{op_strain} ({hcp} HCP)")
        # 2x rebid
        if op_st in (2, 3) and _suit_len(hand, op_st) >= 2:
            if hcp <= 9:
                return _ret(Call(CallType.PASS), "BS_1X_R3_2M_SIGNOFF", f"Passing 2{op_strain} 6+ suit ({hcp} HCP)")
            if hcp <= 12:
                return _ret(Call(CallType.BID, 3, op_strain), "BS_1X_R3_2M_INV_O", f"Inviting 3{op_strain} ({hcp} HCP)")
            return _ret(Call(CallType.BID, 4, op_strain), "BS_1X_R3_2M_4M_O", f"Bidding 4{op_strain} ({hcp} HCP)")
        if hcp <= 9:
            return _ret(Call(CallType.PASS), "BS_1X_R3_2X_PASS", f"Passing 2{op_strain} ({hcp} HCP)")
        if hcp <= 12:
            return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1X_R3_2X_2NT", f"Inviting 2NT over 2{op_strain} ({hcp} HCP)")
        if my1_st in (2, 3) and _suit_len(hand, my1_st) >= 6:
            return _ret(Call(CallType.BID, 4, Strain(my1_st)), "BS_1X_R3_2X_OWN4M", f"Bidding 4{SUIT_NAMES[my1_st]} ({hcp} HCP)")
        return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_2X_3NT", f"Bidding 3NT over 2{op_strain} ({hcp} HCP)")

    # G. Opener bid a new suit (`op2_st not in (op_st, my1_st, 4)`)
    is_rev = (op2.level == 2 and 0 <= op2_st <= 3 and op2_st > op_st)
    if op2_st in (2, 3) and _suit_len(hand, op2_st) >= 4:
        op2_str = Strain(op2_st)
        if is_gf:
            if comb_lo >= 31 and ctrls >= 5:
                return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_NEW_RKCB", f"RKCB 4NT with {op2_str} fit (comb>={comb_lo})")
            return _ret(Call(CallType.BID, 4, op2_str), "BS_1X_R3_NEW_4M", f"Bidding 4{op2_str} game fit ({hcp} HCP)")
        if is_rev:
            if hcp >= 8:
                return _ret(Call(CallType.BID, 4, op2_str), "BS_1X_R3_REV_4M", f"Game 4{op2_str} over reverse ({hcp} HCP)")
            return _ret(Call(CallType.BID, 3, op2_str), "BS_1X_R3_REV_3M", f"Minimum 3{op2_str} raise over reverse ({hcp} HCP)")
        if hcp <= 9:
            return _ret(Call(CallType.BID, 2, op2_str), "BS_1X_R3_NEW_2M", f"Raising new suit 2{op2_str} ({hcp} HCP)")
        if hcp <= 12:
            return _ret(Call(CallType.BID, 3, op2_str), "BS_1X_R3_NEW_3M", f"Inviting 3{op2_str} ({hcp} HCP)")
        return _ret(Call(CallType.BID, 4, op2_str), "BS_1X_R3_NEW_4M", f"Bidding 4{op2_str} ({hcp} HCP)")

    # Forcing response over any 16+ reverse (e.g. 1C - 1H - 2D)
    if is_rev and not is_gf:
        if my1_st in (2, 3) and _suit_len(hand, my1_st) >= 6:
            if hcp >= 9:
                return _ret(Call(CallType.BID, 4, Strain(my1_st)), "BS_1X_R3_REV_OWN_4M", f"Game 4{SUIT_NAMES[my1_st]} over reverse ({hcp} HCP)")
            return _ret(Call(CallType.BID, 2, Strain(my1_st)), "BS_1X_R3_REV_OWN_2M", f"Rebidding 6+ {SUIT_NAMES[my1_st]} over reverse ({hcp} HCP)")
        if op_st in (2, 3) and _suit_len(hand, op_st) >= 3 and hcp >= 9:
            return _ret(Call(CallType.BID, 4, op_strain), "BS_1X_R3_REV_PREF_4M", f"Game 4{op_strain} over reverse ({hcp} HCP)")
        if hcp >= 9:
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_REV_3NT", f"Game 3NT over 16+ reverse ({hcp} HCP)")
        if my1_st in (2, 3) and _suit_len(hand, my1_st) >= 5:
            return _ret(Call(CallType.BID, 2, Strain(my1_st)), "BS_1X_R3_REV_2M", f"Natural 2{SUIT_NAMES[my1_st]} over reverse ({hcp} HCP)")
        return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1X_R3_REV_2NT", f"Minimum 2NT over forcing reverse ({hcp} HCP)")

    if op_st in (2, 3) and _suit_len(hand, op_st) >= 3:
        if is_gf:
            if comb_lo >= 31 and ctrls >= 5:
                return _ret(Call(CallType.BID, 4, Strain.NT), "BS_1X_R3_PREF_RKCB", f"RKCB 4NT with {op_strain} fit (comb>={comb_lo})")
            return _ret(Call(CallType.BID, 4, op_strain), "BS_1X_R3_GF_PREF_4M", f"Bidding 4{op_strain} 3-card fit ({hcp} HCP)")
        if hcp <= 9:
            if op2.level == 2 and op2_st < op_st:
                return _ret(Call(CallType.BID, 2, op_strain), "BS_1X_R3_PREF", f"Preference 2{op_strain} over {op2} ({hcp} HCP)")
        elif hcp <= 12:
            return _ret(Call(CallType.BID, 3, op_strain), "BS_1X_R3_INV_PREF", f"Invitational 3{op_strain} preference ({hcp} HCP)")
        else:
            return _ret(Call(CallType.BID, 4, op_strain), "BS_1X_R3_4M_PREF", f"Game 4{op_strain} preference ({hcp} HCP)")

    if my1_st in (2, 3) and _suit_len(hand, my1_st) >= 6:
        my1_str = Strain(my1_st)
        if is_gf or hcp >= 13:
            return _ret(Call(CallType.BID, 4, my1_str), "BS_1X_R3_OWN6_4M", f"Bidding 4{my1_str} with 6+ cards ({hcp} HCP)")
        if hcp >= 10:
            return _ret(Call(CallType.BID, 3, my1_str), "BS_1X_R3_OWN6_3M", f"Inviting 3{my1_str} with 6+ cards ({hcp} HCP)")
        return _ret(Call(CallType.BID, 2, my1_str), "BS_1X_R3_OWN6_2M", f"Rebidding 2{my1_str} with 6+ cards ({hcp} HCP)")

    if is_gf or hcp >= 13:
        return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1X_R3_3NT", f"Bidding 3NT after {op2} ({hcp} HCP)")
    if hcp >= 10:
        return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1X_R3_2NT", f"Inviting 2NT after {op2} ({hcp} HCP)")
    if op2.level == 1 and hcp >= 6:
        return _ret(Call(CallType.BID, 1, Strain.NT), "BS_1X_R3_1NT", f"1NT over 1-level {op2} ({hcp} HCP)")
    if op2_st < op_st and _suit_len(hand, op_st) >= 3 and _suit_len(hand, op2_st) <= 2:
        return _ret(Call(CallType.BID, 2, op_strain), "BS_1X_R3_PREF", f"False/true preference 2{op_strain} over {op2} ({hcp} HCP)")
    return _ret(Call(CallType.PASS), "BS_1X_R3_PASS_NEW", f"Passing {op2} ({hcp} HCP)")


def decide_1suit_system(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Tuple[Call, str, str]]:
    """Coherent 3-round constructive subtree for uncontested 1C/1D/1H/1S auctions."""
    opening = state.opening_bid
    if opening is None or state.opening_seat is None:
        return None
    if opening.level != 1 or opening.strain in (None, Strain.NT):
        return None
    if (state.opening_seat.value % 2) != (my_seat.value % 2):
        return None
    if view["opp_side"].bid_count > 0 or state.last_double_seat is not None:
        return None

    me = view["me"]
    partner = view["partner"]
    i_am_opener = (my_seat == state.opening_seat)
    my_bids = [m.call for m in me.meanings if m.call.type == CallType.BID]
    p_bids = [m.call for m in partner.meanings if m.call.type == CallType.BID]

    if (not i_am_opener) and len(my_bids) == 0 and len(p_bids) == 1:
        return _decide_1suit_round1(hand, hand_feats, state, view, last_bid, x_ok, xx_ok)
    if i_am_opener and len(my_bids) == 1 and len(p_bids) == 1:
        return _decide_1suit_round2(hand, hand_feats, state, p_bids[0], last_bid, x_ok, xx_ok)
    if (not i_am_opener) and len(my_bids) == 1 and len(p_bids) == 2:
        return _decide_1suit_round3(hand, hand_feats, state, view, my_bids[0], p_bids[1], last_bid, x_ok, xx_ok)
    return None


# ---------------------------------------------------------------------------
# 4. Strong 2C System (`core_strong_2c`)
# ---------------------------------------------------------------------------

def decide_strong_2c(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Tuple[Call, str, str]]:
    """Handle uncontested strong 2C opener/responder first 2 turns."""
    opening = state.opening_bid
    if opening != Call(CallType.BID, 2, Strain.CLUBS) or state.opening_seat is None:
        return None
    if (state.opening_seat.value % 2) != (my_seat.value % 2):
        return None
    if view["opp_side"].bid_count > 0 or state.last_double_seat is not None:
        return None

    hcp = int(hand.hcp)
    me = view["me"]
    partner = view["partner"]
    i_am_opener = (my_seat == state.opening_seat)
    my_bids = [m.call for m in me.meanings if m.call.type == CallType.BID]
    p_bids = [m.call for m in partner.meanings if m.call.type == CallType.BID]

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # Responder's 1st call over 2C: positive 5+ good suit with 8+ HCP, else 2D waiting
    if (not i_am_opener) and len(my_bids) == 0:
        if hcp >= 8:
            pos_suits = [
                su_i
                for su_i in (3, 2, 1, 0)
                if _suit_len(hand, su_i) >= 5 and int(hand_feats.get(_TOP3_KEYS[su_i], 0)) >= 2
            ]
            if pos_suits:
                best_su = max(pos_suits, key=lambda i: (_suit_len(hand, i), i))
                lvl = 2 if best_su in (2, 3) else 3
                return _ret(
                    Call(CallType.BID, lvl, Strain(best_su)),
                    "BS_2C_POSITIVE",
                    f"Positive {lvl}{SUIT_NAMES[best_su]} over 2C ({hcp} HCP, 5+ good suit)",
                )
            if hand_feats.get("is_semi_balanced", False):
                return _ret(
                    Call(CallType.BID, 2, Strain.NT),
                    "BS_2C_2NT_POS",
                    f"Positive balanced/semibalanced 2NT over 2C ({hcp} HCP)",
                )
        return _ret(Call(CallType.BID, 2, Strain.DIAMONDS), "BS_2C_2D_WAIT", f"2D waiting response to strong 2C ({hcp} HCP)")

    # Responder's 3rd call: over 2C-2NT-3NT, invite 6NT with a maximum
    # positive.  The base DSL passes 3NT, so a 32-HCP pair stops in game.
    if (
        (not i_am_opener)
        and my_bids == [Call(CallType.BID, 2, Strain.NT)]
        and p_bids == [Call(CallType.BID, 2, Strain.CLUBS), Call(CallType.BID, 3, Strain.NT)]
        and hcp >= 10
    ):
        return _ret(
            Call(CallType.BID, 4, Strain.NT),
            "BS_2C_2NT_3NT_4NT",
            f"Quantitative 4NT over 2C-2NT-3NT ({hcp} HCP maximum positive)",
        )

    # Opener's 2nd call over 2C - 2D
    if i_am_opener and len(my_bids) == 1 and p_bids == [Call(CallType.BID, 2, Strain.DIAMONDS)]:
        if _is_true_balanced(hand_feats):
            if 22 <= hcp <= 24:
                return _ret(Call(CallType.BID, 2, Strain.NT), "BS_2C_2D_2NT", f"Opener 2NT rebid over 2D waiting ({hcp} HCP)")
            if hcp >= 25:
                return _ret(Call(CallType.BID, 3, Strain.NT), "BS_2C_2D_3NT", f"Opener 3NT rebid over 2D waiting ({hcp} HCP)")
        best_su = max((3, 2, 1, 0), key=lambda i: (_suit_len(hand, i), i))
        lvl = 2 if best_su in (2, 3) else 3
        return _ret(
            Call(CallType.BID, lvl, Strain(best_su)),
            "BS_2C_2D_SUIT",
            f"Opener showing {SUIT_NAMES[best_su]} after 2C-2D ({_suit_len(hand, best_su)} cards, {hcp} HCP)",
        )

    return None


# ---------------------------------------------------------------------------
# 5. Phase 4 — Slam / RKCB (`core_slam_rkcb`)
# ---------------------------------------------------------------------------

def _infer_slam_trump(
    view: Dict[str, Any],
    history: Sequence[Call],
    dealer: Seat,
    state: AuctionBeliefState,
) -> Optional[int]:
    """Best available trump for a slam decision.

    ``my_side.agreed_suit`` is authoritative when the belief state has found an
    explicit fit.  Otherwise a RKCB ``4NT`` implies the last suit our side bid
    before it (e.g. ``1H - (2H) - 2S - P - 3H - P - 4NT`` asks in hearts, not
    in the last natural suit spades).  This keeps the slam modules usable on
    auctions where the fit is implicit rather than announced by a raise.
    """
    agreed = view["my_side"].agreed_suit
    if agreed is not None:
        return agreed
    if state.four_nt_intent != "RKCB":
        return None
    four_idx = None
    for idx in range(len(history) - 1, -1, -1):
        c = history[idx]
        if c.type == CallType.BID and c.level == 4 and c.strain == Strain.NT:
            four_idx = idx
            break
    if four_idx is None:
        return None
    side = Seat((dealer.value + four_idx) % 4).value % 2
    last_suit = None
    for idx in range(four_idx):
        c = history[idx]
        if c.type != CallType.BID or c.strain in (None, Strain.NT):
            continue
        if Seat((dealer.value + idx) % 4).value % 2 == side:
            last_suit = int(c.strain.value)
    return last_suit


def decide_slam_rkcb(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    base_call: Call,
) -> Optional[Tuple[Call, str, str]]:
    """Exact 0314 RKCB response/decision, 31+ slam probe, and 2NT-xfer 4M correction."""
    me = view["me"]
    partner = view["partner"]
    my_side = view["my_side"]
    tr = _infer_slam_trump(view, history, dealer, state)

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # Find seat of last BID
    last_bid_seat: Optional[Seat] = None
    for idx in range(len(history) - 1, -1, -1):
        if history[idx].type == CallType.BID:
            last_bid_seat = Seat((dealer.value + idx) % 4)
            break

    # Find the most recent 4NT (the RKCB ask) and who made it.
    four_seat: Optional[Seat] = None
    four_idx: Optional[int] = None
    for idx in range(len(history) - 1, -1, -1):
        c = history[idx]
        if c.type == CallType.BID and c.level == 4 and c.strain == Strain.NT:
            four_seat = Seat((dealer.value + idx) % 4)
            four_idx = idx
            break

    def _keycards(tr_suit: Suit) -> Tuple[int, bool]:
        kc = int(hand.ace_count) + (
            1 if (hand.suit_masks[tr_suit] & (1 << 11)) else 0
        )
        return kc, bool(hand.suit_masks[tr_suit] & (1 << 10))

    # 1a. DOPI answer to partner's RKCB 4NT when the next opponent overcalled 5x.
    if (
        tr is not None
        and state.four_nt_intent == "RKCB"
        and state.rkcb_interfered
        and four_seat == my_seat.partner
        and four_idx is not None
        and len(history) == four_idx + 2
        and last_bid is not None
        and last_bid == state.rkcb_interference_call
        and last_bid.type == CallType.BID
        and last_bid.strain != Strain.NT
    ):
        my_kc, has_q = _keycards(Suit(tr))
        resp = dopi_response(last_bid, my_kc, has_q)
        if resp is not None:
            return _ret(
                resp,
                "BS_RKCB_DOPI",
                f"DOPI over ({last_bid}) after partner's 4NT: {my_kc} keycards"
                f"{' + trump Q' if has_q else ''}",
            )

    # 1. Exact 0314 RKCB response when partner asked 4NT
    if (
        tr is not None
        and last_bid == Call(CallType.BID, 4, Strain.NT)
        and last_bid_seat == my_seat.partner
    ):
        tr_suit = Suit(tr)
        my_kc = int(hand.ace_count) + (1 if (hand.suit_masks[tr_suit] & (1 << 11)) else 0)
        has_q = bool(hand.suit_masks[tr_suit] & (1 << 10))
        if my_kc in (0, 3):
            step_st, desc = Strain.CLUBS, f"{my_kc} keycards"
        elif my_kc in (1, 4):
            step_st, desc = Strain.DIAMONDS, f"{my_kc} keycards"
        elif has_q:
            step_st, desc = Strain.SPADES, "2 keycards + trump Q"
        else:
            step_st, desc = Strain.HEARTS, "2 keycards without trump Q"
        return _ret(
            Call(CallType.BID, 5, step_st),
            "BS_RKCB_RESP",
            f"0314 RKCB over 4NT (trump={SUIT_NAMES[tr]}): {desc}",
        )

    # 2. Exact RKCB follow-up decision after partner responded 5C/5D/5H/5S
    my_bids = [m.call for m in me.meanings if m.call.type == CallType.BID]
    if (
        tr is not None
        and not state.rkcb_interfered
        and my_bids
        and my_bids[-1] == Call(CallType.BID, 4, Strain.NT)
        and last_bid_seat == my_seat.partner
        and last_bid is not None
        and last_bid.level == 5
        and last_bid.strain in (Strain.CLUBS, Strain.DIAMONDS, Strain.HEARTS, Strain.SPADES)
    ):
        tr_suit = Suit(tr)
        tr_strain = Strain(tr)
        my_kc = int(hand.ace_count) + (1 if (hand.suit_masks[tr_suit] & (1 << 11)) else 0)
        my_has_q = bool(hand.suit_masks[tr_suit] & (1 << 10))
        p_st = last_bid.strain
        if p_st == Strain.CLUBS:
            p_kc = 3 if (my_kc <= 2 and partner.hcp_lo >= 11) else 0
            p_has_q = False
        elif p_st == Strain.DIAMONDS:
            p_kc = 4 if (my_kc <= 1 and partner.hcp_lo >= 15) else 1
            p_has_q = False
        elif p_st == Strain.HEARTS:
            p_kc, p_has_q = 2, False
        else:
            p_kc, p_has_q = 2, True

        tot_kc = my_kc + p_kc
        have_q = my_has_q or p_has_q
        comb_lo = int(hand.hcp) + int(partner.hcp_lo)
        fit_len = _suit_len(hand, tr) + int(partner.min_len[tr])
        if tot_kc >= 5 and have_q and comb_lo >= 36:
            r7 = _ret(
                Call(CallType.BID, 7, tr_strain),
                "BS_RKCB_DECIDE",
                f"Grand slam: {tot_kc}/5 KC + trump Q (comb>={comb_lo})",
            )
            if r7 is not None:
                return r7
        if tot_kc >= 5 or (tot_kc >= 4 and (have_q or fit_len >= 9)):
            r6 = _ret(
                Call(CallType.BID, 6, tr_strain),
                "BS_RKCB_DECIDE",
                f"Small slam 6{tr_strain}: {tot_kc}/5 KC (Q={have_q}, fit={fit_len})",
            )
            if r6 is not None:
                return r6
        r5 = _ret(
            Call(CallType.BID, 5, tr_strain),
            "BS_RKCB_DECIDE",
            f"Signing off 5{tr_strain}: only {tot_kc}/5 KC (Q={have_q})",
        )
        if r5 is not None:
            return r5
        if last_bid == Call(CallType.BID, 5, tr_strain):
            return Call(CallType.PASS), "BS_RKCB_DECIDE", f"Passing 5{tr_strain}: {tot_kc}/5 KC"

    # 2b. Asker's decision after partner answered with DOPI over interference.
    if (
        tr is not None
        and my_bids
        and my_bids[-1] == Call(CallType.BID, 4, Strain.NT)
        and state.four_nt_intent == "RKCB"
        and state.rkcb_interfered
        and four_idx is not None
        and len(history) == four_idx + 3
        and state.rkcb_interference_call is not None
        and history[-2] == state.rkcb_interference_call
        and Seat((dealer.value + len(history) - 1) % 4) == my_seat.partner
    ):
        decoded = decode_dopi_response(state.rkcb_interference_call, history[-1])
        if decoded is not None:
            p_raw, p_q_raw = decoded
            my_kc, my_has_q = _keycards(Suit(tr))
            if p_raw == 0:
                p_kc = 3 if (my_kc <= 2 and partner.hcp_lo >= 11) else 0
                p_has_q = False
            elif p_raw == 1:
                p_kc = 4 if (my_kc <= 1 and partner.hcp_lo >= 15) else 1
                p_has_q = False
            else:
                p_kc, p_has_q = 2, bool(p_q_raw)
            tr_strain = Strain(tr)
            tot_kc = my_kc + p_kc
            have_q = my_has_q or p_has_q
            comb_lo = int(hand.hcp) + int(partner.hcp_lo)
            fit_len = _suit_len(hand, tr) + int(partner.min_len[tr])
            if tot_kc >= 5 and have_q and comb_lo >= 36:
                r7 = _ret(
                    Call(CallType.BID, 7, tr_strain),
                    "BS_RKCB_DOPI_DECIDE",
                    f"Grand slam after DOPI: {tot_kc}/5 KC + trump Q (comb>={comb_lo})",
                )
                if r7 is not None:
                    return r7
            if tot_kc >= 5 or (tot_kc >= 4 and (have_q or fit_len >= 9)):
                r6 = _ret(
                    Call(CallType.BID, 6, tr_strain),
                    "BS_RKCB_DOPI_DECIDE",
                    f"Small slam 6{tr_strain} after DOPI: {tot_kc}/5 KC (Q={have_q}, fit={fit_len})",
                )
                if r6 is not None:
                    return r6
            r5 = _ret(
                Call(CallType.BID, 5, tr_strain),
                "BS_RKCB_DOPI_DECIDE",
                f"Signing off 5{tr_strain} after DOPI: only {tot_kc}/5 KC",
            )
            if r5 is not None:
                return r5

    # 3. 2NT transfer choice-of-games correction: 2NT - P - 3D/3H - P - 3H/3S - P - 3NT -> 4M
    p_bids = [m.call for m in partner.meanings if m.call.type == CallType.BID]
    if (
        state.opening_bid == Call(CallType.BID, 2, Strain.NT)
        and my_seat == state.opening_seat
        and base_call.type == CallType.PASS
        and last_bid == Call(CallType.BID, 3, Strain.NT)
        and len(my_bids) == 2
        and len(p_bids) == 2
        and p_bids[0] in (Call(CallType.BID, 3, Strain.DIAMONDS), Call(CallType.BID, 3, Strain.HEARTS))
        and p_bids[1] == Call(CallType.BID, 3, Strain.NT)
    ):
        t_maj = 2 if p_bids[0].strain == Strain.DIAMONDS else 3
        t_len = _suit_len(hand, t_maj)
        t_st = Strain(t_maj)
        if t_len >= 4 and int(hand.hcp) >= 21 and int(hand.controls) >= 6:
            r4nt = _ret(
                Call(CallType.BID, 4, Strain.NT),
                "BS_2NT_XFER_FIT_4M",
                f"Super-fit slam try 4NT after 2NT-xfer-3NT ({t_len} {t_st}, {hand.hcp} HCP)",
            )
            if r4nt is not None:
                return r4nt
        if t_len >= 3:
            return _ret(
                Call(CallType.BID, 4, t_st),
                "BS_2NT_XFER_FIT_4M",
                f"Correcting 3NT to 4{t_st} with {t_len}-card fit after transfer",
            )

    # 4. Slam probe 4NT when uncontested + agreed suit and either 31+ combined
    # HCP or a strong hand with a known 9+ card fit and a good trump suit.
    # The old flat 31+ gate never fired: a 1M-3M limit raise leaves comb_lo at
    # 27, yet 6M/7M can be cold with 9 trumps and four controls.
    comb_lo = int(hand.hcp) + int(partner.hcp_lo)
    fit_len = _suit_len(hand, tr) + int(partner.min_len[tr]) if tr is not None else 0
    my_kc = _keycards(Suit(tr))[0] if tr is not None else 0
    slam_worthy = comb_lo >= 31 or (
        fit_len >= 9
        and int(hand.hcp) >= 16
        and int(hand.controls) >= 4
        and my_kc >= 3
        and _suit_len(hand, tr) >= 5
        and int(partner.hcp_lo) >= 10
    )
    if (
        tr is not None
        and view["opp_side"].bid_count == 0
        and len(history) >= 3
        and my_side.bid_count >= 2
        and last_bid is not None
        and last_bid.level <= 4
        and base_call in (Call(CallType.PASS), Call(CallType.BID, 4, Strain(tr)))
        and slam_worthy
    ):
        return _ret(
            Call(CallType.BID, 4, Strain.NT),
            "BS_SLAM_RKCB_ASK",
            f"Uncontested slam probe 4NT (trump={SUIT_NAMES[tr]}, comb_lo>={comb_lo}, fit={fit_len}, ctrl={hand.controls})",
        )

    return None


def decide_quantitative_4nt(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    base_call: Call,
) -> Optional[Tuple[Call, str, str]]:
    """Answer partner's quantitative 4NT with 6NT (maximum) or pass (minimum).

    ``classify_4nt_intent`` already separates a quantitative 4NT from RKCB
    (our side's last call was notrump and no suit is agreed), but the base DSL
    still carries prefix-scoped ``P1_RKCB_*`` responses that match auctions
    such as ``1S-3NT-4NT`` and answer in a suit the partnership never agreed.
    This module intercepts only the responder's turn, so an RKCB ask keeps
    going through :func:`decide_slam_rkcb`.
    """
    if state.four_nt_intent != "QUANTITATIVE":
        return None
    if last_bid != Call(CallType.BID, 4, Strain.NT):
        return None

    four_seat: Optional[Seat] = None
    for idx in range(len(history) - 1, -1, -1):
        c = history[idx]
        if c.type == CallType.BID and c.level == 4 and c.strain == Strain.NT:
            four_seat = Seat((dealer.value + idx) % 4)
            break
    if four_seat != my_seat.partner:
        return None

    def _ret(call_obj: Call, rid: str, reason: str):
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # A quantitative 4NT shows 16-17 HCP, so 15 + 16 = 31 is already the
    # 6NT threshold.  Accept a good 15 (four controls: two aces or an ace and
    # two kings) and decline a quack-heavy 15.
    accept = int(hand.hcp) >= 16 or (
        int(hand.hcp) == 15 and int(hand.controls) >= 4
    )
    if accept:
        return _ret(
            Call(CallType.BID, 6, Strain.NT),
            "BS_QUANT_4NT_6NT",
            f"Accepting quantitative 4NT: {hand.hcp} HCP, "
            f"{hand.controls} controls",
        )
    return _ret(
        Call(CallType.PASS),
        "BS_QUANT_4NT_PASS",
        f"Declining quantitative 4NT: {hand.hcp} HCP, "
        f"{hand.controls} controls",
    )


# ---------------------------------------------------------------------------
# 5b. Slam Corridor + Control Cuebids
#     (`core_slam_corridor`, `core_control_cuebid`)
# ---------------------------------------------------------------------------

def _last_bid_seat_of(history: Sequence[Call], dealer: Seat) -> Optional[Seat]:
    for idx in range(len(history) - 1, -1, -1):
        if history[idx].type == CallType.BID:
            return Seat((dealer.value + idx) % 4)
    return None


def _has_control_in_suit(hand: Hand, suit_idx: int) -> bool:
    """First- or second-round control: ace, void, or singleton."""
    if hand.suit_masks[Suit(suit_idx)] & (1 << 12):  # ace
        return True
    return _suit_len(hand, suit_idx) <= 1


def _cheapest_control_cuebid(
    hand: Hand,
    last_bid: Optional[Call],
    tr: int,
    x_ok: bool,
    xx_ok: bool,
    first_level: int = 3,
    max_level: int = 4,
) -> Optional[Call]:
    """Cheapest legal cuebid in a side suit where we hold a control."""
    start = first_level if last_bid is None else max(first_level, int(last_bid.level))
    for level in range(start, max_level + 1):
        for s in range(4):
            if s == tr:
                continue
            call = Call(CallType.BID, level, Strain(s))
            if not is_call_legal(call, last_bid, x_ok, xx_ok):
                continue
            if _has_control_in_suit(hand, s):
                return call
    return None


def _side_has_slam_try(history: Sequence[Call], dealer: Seat, side: int) -> bool:
    for idx, c in enumerate(history):
        if c.type != CallType.BID:
            continue
        if (dealer.value + idx) % 2 != side:
            continue
        if c.strain == Strain.NT and c.level >= 4:
            return True
        if c.level >= 6:
            return True
    return False


def _cheapest_forcing_call(
    hand: Hand,
    history: Sequence[Call],
    dealer: Seat,
    last_bid: Optional[Call],
    tr: int,
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Call]:
    """4NT RKCB or a cheaper control cuebid, whichever comes first."""
    candidates = []
    rkcb = Call(CallType.BID, 4, Strain.NT)
    if is_call_legal(rkcb, last_bid, x_ok, xx_ok):
        if classify_4nt_intent(list(history) + [rkcb], dealer) == "RKCB":
            candidates.append(rkcb)
    cue = _cheapest_control_cuebid(hand, last_bid, tr, x_ok, xx_ok)
    if cue is not None:
        candidates.append(cue)
    if not candidates:
        return None
    return min(candidates, key=lambda c: (c.level, int(c.strain)))


def decide_control_cuebid(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    base_call: Call,
) -> Optional[Tuple[Call, str, str]]:
    """Respond to partner's control cuebid after a fit.

    Priority: show the cheapest side-suit control, then 4NT RKCB, then sign
    off in the agreed strain.  Never overrides an existing slam try.
    """
    my_side = view["my_side"]
    partner = view["partner"]
    tr = my_side.agreed_suit
    if tr is None:
        return None
    if _last_bid_seat_of(history, dealer) != my_seat.partner:
        return None
    if (
        last_bid is None
        or last_bid.type != CallType.BID
        or last_bid.level not in (3, 4)
        or last_bid.strain in (None, Strain.NT, Strain(tr))
    ):
        return None
    if base_call.type == CallType.BID and (
        base_call.level >= 5
        or (base_call.level == 4 and base_call.strain == Strain.NT)
    ):
        return None
    # If the base engine already chose a cuebid, leave it alone.
    if (
        base_call.type == CallType.BID
        and base_call.level in (3, 4)
        and base_call.strain not in (None, Strain.NT, Strain(tr))
    ):
        return None

    comb_lo = int(hand.hcp) + int(partner.hcp_lo)
    if comb_lo < 28:
        return None

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    choice = _cheapest_forcing_call(hand, history, dealer, last_bid, tr, x_ok, xx_ok)
    if (
        choice is not None
        and choice.strain == Strain.NT
        and int(hand.controls) < 4
        and comb_lo < 31
    ):
        choice = None
    if choice is not None and choice != base_call:
        kind = "4NT RKCB" if choice.strain == Strain.NT else f"control cuebid {choice}"
        return _ret(choice, "BS_CONTROL_CUEBID", f"{kind} after partner's cuebid (trump={SUIT_NAMES[tr]}, comb_lo={comb_lo})")

    signoff = Call(CallType.BID, 4 if tr in (2, 3) else 5, Strain(tr))
    if signoff != base_call:
        r = _ret(signoff, "BS_CONTROL_CUEBID_SIGNOFF", f"No side control; signing off in {signoff}")
        if r is not None:
            return r
    return None


def decide_slam_corridor(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    base_call: Call,
) -> Optional[Tuple[Call, str, str]]:
    """Reach a slam try from any agreed fit in the slam zone.

    Overrides only a non-forcing signoff (pass or game below slam).  Picks the
    cheapest of 4NT RKCB and a control cuebid, so the ask/answer corridor stays
    reachable regardless of the prefix that produced the fit.
    """
    my_side = view["my_side"]
    partner = view["partner"]
    tr = my_side.agreed_suit
    if tr is None:
        return None
    # Leave late auctions to RKCB / forcing-pass / penalty logic.
    if last_bid is not None and last_bid.level >= 5:
        return None
    if base_call.type == CallType.BID and (
        base_call.level >= 5
        or (base_call.level == 4 and base_call.strain == Strain.NT)
    ):
        return None
    if (
        base_call.type == CallType.BID
        and base_call.level in (3, 4)
        and base_call.strain not in (None, Strain.NT, Strain(tr))
    ):
        return None
    if view.get("forcing_pass") or view.get("rkcb_interfered"):
        return None
    if _side_has_slam_try(history, dealer, my_seat.value % 2):
        return None

    comb_lo = int(hand.hcp) + int(partner.hcp_lo)
    if comb_lo < 31 or int(hand.controls) < 4:
        return None
    fit_len = _suit_len(hand, tr) + int(partner.min_len[tr])
    if fit_len < 9:
        return None

    # Require the same 3-keycard floor as the direct slam probe.  A 31+ HCP
    # corridor with only two keycards cannot make a slam and turns a making
    # game into a failing five-level contract.
    my_kc = int(hand.ace_count) + (
        1 if (hand.suit_masks[Suit(tr)] & (1 << 11)) else 0
    )
    if my_kc < 3:
        return None

    choice = _cheapest_forcing_call(hand, history, dealer, last_bid, tr, x_ok, xx_ok)
    if choice is None or choice == base_call:
        return None
    kind = "4NT RKCB" if choice.strain == Strain.NT else f"control cuebid {choice}"
    c = _legal(choice, last_bid, x_ok, xx_ok)
    if c is None:
        return None
    return (
        c,
        "BS_SLAM_CORRIDOR",
        f"{kind} from agreed {SUIT_NAMES[tr]} fit (comb_lo={comb_lo}, ctrl={hand.controls}, fit={fit_len})",
    )


# ---------------------------------------------------------------------------
# 6. Phase 4 — Never Pass Uncontested 1x With 6+ HCP (`core_resp1_no_pass`)
# ---------------------------------------------------------------------------

def decide_resp1_no_pass(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    base_call: Call,
) -> Optional[Tuple[Call, str, str]]:
    """Guard against base DSL passing partner's uncontested 1-level suit opening with 6+ HCP."""
    if base_call.type != CallType.PASS:
        return None
    opening = state.opening_bid
    if opening is None or opening.level != 1 or opening.strain in (None, Strain.NT):
        return None
    if int(hand.hcp) < 6:
        return None
    res = decide_suit_1_response(hand, hand_feats, state, view, history, my_seat, last_bid, x_ok, xx_ok)
    if res is not None and res[0].type != CallType.PASS:
        c, rid, rsn = res
        return c, f"BS_NOPASS_{rid}", rsn
    return None


# ---------------------------------------------------------------------------
# 7. Phase 4 — Competitive Entry & Advancer Responses (`core_comp_entry`)
# ---------------------------------------------------------------------------

def decide_comp_entry(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    base_call: Call,
) -> Optional[Tuple[Call, str, str]]:
    """Handle Michaels/Unusual advancer, 4NT two-suited over 4M, and Takeout X guard."""
    if last_bid is None:
        return None
    hcp = int(hand.hcp)
    me = view["me"]
    partner = view["partner"]
    my_side = view["my_side"]
    opp_side = view["opp_side"]

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # 1. Michaels Advancer
    p_michaels = [m for m in partner.meanings if m.category == "MICHAELS"]
    if p_michaels and len(me.meanings) == 0 and last_bid.level <= 3:
        m_open = p_michaels[0].call
        op_st = int(m_open.strain.value) if m_open.strain is not None else -1
        cands: List[int] = []
        if op_st in (0, 1):
            cands = [3, 2]
        elif op_st == 2:
            cands = [3]
        elif op_st == 3:
            cands = [2]
        if cands:
            best_m = max(cands, key=lambda i: (_suit_len(hand, i), i))
            m_len = _suit_len(hand, best_m)
            if len(cands) == 2 or m_len >= 3:
                st = Strain(best_m)
                if m_len >= 4 and hcp >= 10:
                    r4 = _ret(Call(CallType.BID, 4, st), "BS_MICHAELS_ADV", f"Game jump 4{st} opposite Michaels ({m_len} cards, {hcp} HCP)")
                    if r4 is not None:
                        return r4
                for lvl in (2, 3, 4):
                    c = _legal(Call(CallType.BID, lvl, st), last_bid, x_ok, xx_ok)
                    if c is not None and (lvl <= 3 or (m_len >= 4 and hcp >= 8)):
                        return c, "BS_MICHAELS_ADV", f"Preference {c} opposite Michaels ({m_len} {st}, {hcp} HCP)"

    # 2. Unusual 2NT Advancer when base DSL passes
    p_unusual = [m for m in partner.meanings if m.category == "UNUSUAL_2NT"]
    if p_unusual and len(me.meanings) == 0 and base_call.type == CallType.PASS:
        op_st = int(state.opening_bid.strain.value) if (state.opening_bid and state.opening_bid.strain is not None) else -1
        lowest_two = [s_i for s_i in range(4) if s_i != op_st][:2]
        if len(lowest_two) == 2:
            best_u = max(lowest_two, key=lambda i: (_suit_len(hand, i), i))
            u_len = _suit_len(hand, best_u)
            st = Strain(best_u)
            for lvl in (3, 4):
                c = _legal(Call(CallType.BID, lvl, st), last_bid, x_ok, xx_ok)
                if c is not None and (lvl == 3 or (u_len >= 4 and hcp >= 12)):
                    return c, "BS_UNUSUAL_2NT_ADV", f"Preference {c} opposite Unusual 2NT ({u_len} {st}, {hcp} HCP)"

    # 3. 4NT Two-Suited Takeout over enemy 4H/4S
    if (
        last_bid in (Call(CallType.BID, 4, Strain.HEARTS), Call(CallType.BID, 4, Strain.SPADES))
        and my_side.bid_count == 0
        and my_seat.value % 2 != opp_side.side
        and opp_side.bid_count >= 1
    ):
        opp_m = int(last_bid.strain.value)
        other_suits = [s_i for s_i in (0, 1, 2, 3) if s_i != opp_m]
        five_plus = [s_i for s_i in other_suits if _suit_len(hand, s_i) >= 5]
        if (
            len(five_plus) >= 2
            and _suit_len(hand, opp_m) <= 1
            and hcp >= 13
            and (base_call.type == CallType.PASS or base_call.type == CallType.DOUBLE)
        ):
            r4nt = _ret(
                Call(CallType.BID, 4, Strain.NT),
                "BS_4M_UNUSUAL_4NT",
                f"Two-suited 4NT takeout over {last_bid} (5-5+ in unbid suits, {hcp} HCP)",
            )
            if r4nt is not None:
                return r4nt

    # 4. Takeout Double Guard over enemy 1x / 2x / 3x opening when base passes
    if (
        base_call.type == CallType.PASS
        and my_side.bid_count == 0
        and state.opening_seat is not None
        and (state.opening_seat.value % 2) != (my_seat.value % 2)
        and last_bid.level <= 3
        and last_bid.strain not in (None, Strain.NT)
        and x_ok
    ):
        opp_s = opp_side.last_natural_suit
        opp_len = _suit_len(hand, opp_s) if opp_s is not None else 4
        unbid_majors = [m for m in (2, 3) if m != opp_s]
        has_all_maj3 = all(_suit_len(hand, m) >= 3 for m in unbid_majors)
        if opp_len <= 2 and ((hcp >= 13 and has_all_maj3) or (hcp >= 16 and int(hand.controls) >= 4)):
            return _ret(
                Call(CallType.DOUBLE),
                "BS_TAKEOUT_X_GUARD",
                f"Takeout X over {last_bid} ({hcp} HCP, {opp_len} cards in opp suit)",
            )

    return None


# ---------------------------------------------------------------------------
# 8. Phase 4 — Opener & Weak-Two Game Rebid (`core_opener_rebid_game`)
# ---------------------------------------------------------------------------

def decide_opener_rebid_game(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    base_call: Call,
) -> Optional[Tuple[Call, str, str]]:
    """Invite or bid game after a simple raise, weak two, or `1M - 1NT`."""
    if last_bid is None:
        return None
    if view["opp_side"].bid_count > 0 or state.last_double_seat is not None:
        return None

    opening = state.opening_bid
    if opening is None or state.opening_seat is None:
        return None
    if (state.opening_seat.value % 2) != (my_seat.value % 2):
        return None

    hcp = int(hand.hcp)
    tot_pts = int(hand.total_points)
    me = view["me"]
    partner = view["partner"]
    my_bids = [m.call for m in me.meanings if m.call.type == CallType.BID]
    p_bids = [m.call for m in partner.meanings if m.call.type == CallType.BID]

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # 1. Opener after `1M - P - 1NT - P` (semi-forcing 1NT).
    #    The base system can pass or overjump here; rebid the major soundly:
    #    5+ trumps / 12-14 -> 2M, 6+ trumps / 16-17 total -> 3M,
    #    7+ trumps or 18+ total -> 4M, 15-17 balanced -> 2NT, 18+ balanced -> 3NT.
    if (
        my_seat == state.opening_seat
        and opening.level == 1
        and opening.strain in (Strain.HEARTS, Strain.SPADES)
        and len(my_bids) == 1
        and p_bids == [Call(CallType.BID, 1, Strain.NT)]
    ):
        op_st = opening.strain
        op_len = _suit_len(hand, int(op_st.value))
        is_bal = _is_true_balanced(hand_feats)
        if is_bal and 15 <= hcp <= 17:
            return _ret(Call(CallType.BID, 2, Strain.NT), "BS_1M_1NT_2NT", f"Balanced 15-17 over 1NT ({hcp} HCP)")
        if is_bal and hcp >= 18:
            return _ret(Call(CallType.BID, 3, Strain.NT), "BS_1M_1NT_3NT", f"Balanced 18+ over 1NT ({hcp} HCP)")
        if op_len >= 7 or (op_len >= 5 and tot_pts >= 18):
            return _ret(Call(CallType.BID, 4, op_st), "BS_1M_1NT_4M", f"Rebid 4{op_st} over 1NT ({op_len} trumps, {tot_pts} total)")
        if op_len >= 6 and 16 <= tot_pts <= 17:
            return _ret(Call(CallType.BID, 3, op_st), "BS_1M_1NT_3M", f"Rebid 3{op_st} over 1NT ({op_len} trumps, {tot_pts} total)")
        if op_len >= 5 and hcp >= 12:
            return _ret(Call(CallType.BID, 2, op_st), "BS_1M_1NT_2M", f"Rebid 2{op_st} over 1NT ({op_len} trumps, {hcp} HCP)")
        if op_len >= 6:
            return _ret(Call(CallType.BID, 2, op_st), "BS_1M_1NT_2M", f"Rebid 2{op_st} over 1NT ({op_len} trumps, {hcp} HCP)")

    # The remaining sections only rescue a base pass.
    if base_call.type != CallType.PASS:
        return None

    # 2. Opener after 1x - P - 2x - P
    if (
        my_seat == state.opening_seat
        and opening.level == 1
        and opening.strain not in (None, Strain.NT)
        and len(my_bids) == 1
        and p_bids == [Call(CallType.BID, 2, opening.strain)]
    ):
        op_st = opening.strain
        if op_st in (Strain.HEARTS, Strain.SPADES):
            if tot_pts >= 19:
                return _ret(Call(CallType.BID, 4, op_st), "BS_REBID_1M_2M_4M", f"Bidding 4{op_st} over 2{op_st} ({tot_pts} total pts)")
            if 16 <= tot_pts <= 18:
                return _ret(Call(CallType.BID, 3, op_st), "BS_REBID_1M_2M_3M", f"Inviting 3{op_st} over 2{op_st} ({tot_pts} total pts)")
        else:
            if _is_true_balanced(hand_feats):
                if hcp >= 19:
                    return _ret(Call(CallType.BID, 3, Strain.NT), "BS_REBID_1m_2m_3NT", f"Bidding 3NT over 2{op_st} ({hcp} HCP bal)")
                if hcp == 18:
                    return _ret(Call(CallType.BID, 2, Strain.NT), "BS_REBID_1m_2m_2NT", f"Inviting 2NT over 2{op_st} ({hcp} HCP bal)")

    # 2. Responder over partner's Weak Two (2H/2S)
    if (
        my_seat == state.opening_seat.partner
        and opening in (Call(CallType.BID, 2, Strain.HEARTS), Call(CallType.BID, 2, Strain.SPADES))
        and len(my_bids) == 0
    ):
        maj_idx = int(opening.strain.value)
        m_len = _suit_len(hand, maj_idx)
        m_st = opening.strain
        if (m_len >= 3 and hcp >= 15) or (m_len >= 4 and hcp >= 12):
            return _ret(Call(CallType.BID, 4, m_st), "BS_WEAK2_4M", f"Bidding 4{m_st} over weak 2{m_st} ({m_len} trumps, {hcp} HCP)")
        if m_len >= 3 and 12 <= hcp <= 14:
            return _ret(Call(CallType.BID, 3, m_st), "BS_WEAK2_3M", f"Inviting 3{m_st} over weak 2{m_st} ({m_len} trumps, {hcp} HCP)")

    return None


# ---------------------------------------------------------------------------
# 9. Phase 5 Track 1 — Direct-Seat Competitive Entry (`core_direct_comp`)
# ---------------------------------------------------------------------------

def decide_direct_comp(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    vuln: int,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
) -> Optional[Tuple[Call, str, str]]:
    """Own direct-seat entry immediately over RHO's 1C/1D/1H/1S opening."""
    opening = state.opening_bid
    if opening is None or state.opening_seat is None:
        return None
    if opening.level != 1 or opening.strain in (None, Strain.NT):
        return None
    rho_seat = Seat((my_seat.value + 3) % 4)
    if state.opening_seat != rho_seat:
        return None
    if not history or history[-1] != opening or view["my_side"].bid_count != 0:
        return None

    op_st = int(opening.strain.value)
    hcp = int(hand.hcp)
    opp_len = _suit_len(hand, op_st)
    is_vul = Vulnerability.is_vulnerable(vuln, my_seat)

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # 1. 1NT overcall (15-18 balanced + stopper in RHO's suit)
    if 15 <= hcp <= 18 and _is_true_balanced(hand_feats) and int(hand_feats.get(_STOPPER_KEYS[op_st], 0)) > 0:
        return _ret(
            Call(CallType.BID, 1, Strain.NT),
            "BS_DCOMP_1NT",
            f"Direct 1NT overcall over {opening} ({hcp} HCP, bal, stopper in {SUIT_NAMES[op_st]})",
        )

    # 2. Unusual 2NT (5-5 in two lowest unbid suits, 7-15 HCP)
    lowest_two = [s_i for s_i in range(4) if s_i != op_st][:2]
    if (
        7 <= hcp <= 15
        and len(lowest_two) == 2
        and all(_suit_len(hand, u) >= 5 for u in lowest_two)
        and (not is_vul or hcp >= 9)
    ):
        u_names = "+".join(SUIT_NAMES[u] for u in lowest_two)
        return _ret(
            Call(CallType.BID, 2, Strain.NT),
            "BS_DCOMP_UNUSUAL_2NT",
            f"Direct Unusual 2NT over {opening} ({hcp} HCP, 5-5 {u_names})",
        )

    # 3. Michaels cuebid (2{op} over 1{op}, 8-15 HCP, 5-5)
    if 8 <= hcp <= 15 and (not is_vul or hcp >= 10):
        is_mich = False
        if op_st in (0, 1):
            is_mich = (_suit_len(hand, 2) >= 5 and _suit_len(hand, 3) >= 5)
        elif op_st == 2:
            is_mich = (_suit_len(hand, 3) >= 5 and max(_suit_len(hand, 0), _suit_len(hand, 1)) >= 5)
        else:
            is_mich = (_suit_len(hand, 2) >= 5 and max(_suit_len(hand, 0), _suit_len(hand, 1)) >= 5)
        if is_mich:
            return _ret(
                Call(CallType.BID, 2, Strain(op_st)),
                "BS_DCOMP_MICHAELS",
                f"Direct Michaels cuebid 2{SUIT_NAMES[op_st]} over {opening} ({hcp} HCP)",
            )

    # 4. Takeout double
    unbid_majors = [m for m in (2, 3) if m != op_st]
    has_unbid_maj3 = all(_suit_len(hand, m) >= 3 for m in unbid_majors)
    if x_ok and ((hcp >= 12 and opp_len <= 2 and has_unbid_maj3) or (hcp >= 17 and opp_len <= 3)):
        return _ret(
            Call(CallType.DOUBLE),
            "BS_DCOMP_TAKEOUT_X",
            f"Direct takeout X over {opening} ({hcp} HCP, {opp_len} {SUIT_NAMES[op_st]})",
        )

    # 5. Simple 1-level overcall (5+ suit, 8-16 HCP, decent quality)
    for su_i in (3, 2, 1):
        if su_i <= op_st:
            continue
        s_len = _suit_len(hand, su_i)
        s_top3 = int(hand_feats.get(_TOP3_KEYS[su_i], 0))
        s_hcp = int(hand_feats.get(_SUIT_HCP_KEYS[su_i], 0))
        if 8 <= hcp <= 16 and s_len >= 5 and (s_top3 >= 1 or s_hcp >= 3):
            return _ret(
                Call(CallType.BID, 1, Strain(su_i)),
                "BS_DCOMP_OVERCALL_1",
                f"Direct 1{SUIT_NAMES[su_i]} overcall over {opening} ({hcp} HCP, {s_len} cards)",
            )

    # 6. Simple 2-level overcall (non-jump: su_i < op_st, 10-16 HCP, 5+ good or 6+)
    for su_i in (2, 1, 0):
        if su_i >= op_st:
            continue
        s_len = _suit_len(hand, su_i)
        s_top3 = int(hand_feats.get(_TOP3_KEYS[su_i], 0))
        s_hcp = int(hand_feats.get(_SUIT_HCP_KEYS[su_i], 0))
        ok_len_q = (s_len >= 6 and (s_top3 >= 1 or s_hcp >= 3)) or (s_len >= 5 and s_top3 >= 2 and (not is_vul or hcp >= 11))
        if 10 <= hcp <= 16 and ok_len_q:
            return _ret(
                Call(CallType.BID, 2, Strain(su_i)),
                "BS_DCOMP_OVERCALL_2",
                f"Direct 2{SUIT_NAMES[su_i]} overcall over {opening} ({hcp} HCP, {s_len} cards)",
            )

    # 7. Weak jump overcall (5-10 HCP, 6+ jump-2 or 7+ 3-level)
    if 5 <= hcp <= 10:
        for su_i in (3, 2, 1, 0):
            if su_i == op_st:
                continue
            s_len = _suit_len(hand, su_i)
            s_top3 = int(hand_feats.get(_TOP3_KEYS[su_i], 0))
            s_hcp = int(hand_feats.get(_SUIT_HCP_KEYS[su_i], 0))
            ok_q = (s_hcp >= 3) if is_vul else (s_top3 >= 1)
            if not ok_q:
                continue
            if su_i > op_st and s_len == 6 and su_i in (1, 2, 3):
                return _ret(
                    Call(CallType.BID, 2, Strain(su_i)),
                    "BS_DCOMP_WEAK_JUMP",
                    f"Weak jump overcall 2{SUIT_NAMES[su_i]} over {opening} ({hcp} HCP, 6 cards)",
                )
            if s_len >= 7:
                return _ret(
                    Call(CallType.BID, 3, Strain(su_i)),
                    "BS_DCOMP_WEAK_JUMP",
                    f"Weak jump overcall 3{SUIT_NAMES[su_i]} over {opening} ({hcp} HCP, {s_len} cards)",
                )

    return Call(CallType.PASS), "BS_DCOMP_PASS", f"Passing {opening} in direct seat ({hcp} HCP)"


# ---------------------------------------------------------------------------
# 10. Phase 5 Track 1 — Slam / 4NT Blast Veto (`slam_veto`)
# ---------------------------------------------------------------------------

def decide_slam_veto(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    base_call: Call,
) -> Optional[Tuple[Call, str, str]]:
    """Prevent unsupported/under-strength 4NT or 6+ slam blasts using AuctionBeliefState."""
    if base_call != Call(CallType.BID, 4, Strain.NT) and base_call.level < 6:
        return None
    if last_bid == Call(CallType.BID, 4, Strain.NT) and state.active_convention == "RKCB":
        return None

    partner = view["partner"]
    my_side = view["my_side"]
    tr = my_side.agreed_suit
    hcp = int(hand.hcp)
    comb_hi = hcp + int(partner.hcp_hi)
    comb_lo = hcp + int(partner.hcp_lo)
    max_fit = max(_suit_len(hand, s_i) + int(partner.min_len[s_i]) for s_i in range(4))

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # Contested slam tries are protected: once our side has shown a slam try and
    # the opponents jammed us, do not convert a legitimate 6+ bid into a pass.
    # (`forcing_pass` / `rkcb_interfered` come from the history-level FSM, so a
    # DOPI answer or a forcing pass keeps the slam corridor alive.)
    if (
        base_call.level >= 6
        and tr is not None
        and (view.get("forcing_pass") or view.get("rkcb_interfered"))
        and int(hand.controls) >= 4
    ):
        return None

    # Distributional major-fit slam tries (<=4 losers, 5+ controls, shortness, 9+ fit)
    # do not need 31+ raw HCP (e.g. 26 HCP with a void in the opponents' suit).
    if (
        tr in (2, 3)
        and max_fit >= 9
        and int(hand_feats.get("losing_trick_count", 12)) <= 4
        and int(hand.controls) >= 5
        and (hand_feats.get("has_void", False) or hand_feats.get("has_singleton", False))
        and (
            base_call == Call(CallType.BID, 4, Strain.NT)
            or base_call == Call(CallType.BID, 6, Strain(tr))
        )
    ):
        return None

    # Allow genuine 5-5 two-suited 4NT over enemy 4H/4S
    if (
        base_call == Call(CallType.BID, 4, Strain.NT)
        and my_side.bid_count == 0
        and last_bid in (Call(CallType.BID, 4, Strain.HEARTS), Call(CallType.BID, 4, Strain.SPADES))
    ):
        opp_m = int(last_bid.strain.value)
        five_cnt = sum(1 for s_i in range(4) if s_i != opp_m and _suit_len(hand, s_i) >= 5)
        if five_cnt >= 2 and hcp >= 13 and _suit_len(hand, opp_m) <= 1:
            return None

    veto_reason: Optional[str] = None
    if base_call == Call(CallType.BID, 4, Strain.NT):
        if tr is None and max_fit < 8:
            veto_reason = f"no agreed suit / <8-card fit (max_fit={max_fit})"
        elif partner.hcp_hi < 37 and comb_hi < 31:
            veto_reason = f"combined max HCP {comb_hi} < 31"
        elif comb_lo < 26 and int(hand.controls) < 4:
            veto_reason = f"combined min HCP {comb_lo} < 26 with only {hand.controls} controls"
    elif base_call.level >= 6:
        if partner.hcp_hi < 37 and comb_hi < 31:
            veto_reason = f"6+ slam bid with combined max HCP {comb_hi} < 31"
        elif int(hand.controls) < 3 and hcp < 10:
            veto_reason = f"6+ slam bid with only {hand.controls} controls and {hcp} HCP"

    if veto_reason is None:
        return None

    if tr in (2, 3):
        r4m = _ret(Call(CallType.BID, 4, Strain(tr)), "BS_SLAM_VETO", f"Vetoed {base_call} ({veto_reason}); settling in 4{SUIT_NAMES[tr]}")
        if r4m is not None:
            return r4m
    opp_nat = view["opp_natural_suits"]
    all_stopped = all(int(hand_feats.get(_STOPPER_KEYS[s], 0)) > 0 or partner.stopper_shown[s] for s in opp_nat)
    if all_stopped:
        r3nt = _ret(Call(CallType.BID, 3, Strain.NT), "BS_SLAM_VETO", f"Vetoed {base_call} ({veto_reason}); settling in 3NT")
        if r3nt is not None:
            return r3nt
    if tr in (0, 1) and comb_lo >= 25:
        r5m = _ret(Call(CallType.BID, 5, Strain(tr)), "BS_SLAM_VETO", f"Vetoed {base_call} ({veto_reason}); settling in 5{SUIT_NAMES[tr]}")
        if r5m is not None:
            return r5m
    if (
        tr in (2, 3)
        and last_bid is not None
        and last_bid.level == 5
        and last_bid.strain != Strain(tr)
    ):
        r5maj = _ret(
            Call(CallType.BID, 5, Strain(tr)),
            "BS_SLAM_VETO",
            f"Vetoed {base_call} ({veto_reason}); settling in 5{SUIT_NAMES[tr]} over RKCB step",
        )
        if r5maj is not None:
            return r5maj
    return Call(CallType.PASS), "BS_SLAM_VETO", f"Vetoed {base_call} ({veto_reason}); passing"


# ---------------------------------------------------------------------------
# 11. Phase 5 Track 3 — Prefix-Conditioned Mined Rules (`core_prefix_rules`)
# ---------------------------------------------------------------------------

PREFIX_FEATURE_NAMES: Tuple[str, ...] = (
    "hcp",
    "total_points",
    "c_len",
    "d_len",
    "h_len",
    "s_len",
    "longest_len",
    "is_balanced",
    "controls",
    "quick_tricks",
    "partner_hcp_lo",
    "partner_hcp_hi",
    "comb_hcp_lo",
    "my_len_p_suit",
    "opp_unstopped_cnt",
    "vuln_me",
)

_PREFIX_RULES_CACHE: Optional[Dict[str, Any]] = None


def _default_prefix_rules_path() -> str:
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(repo_root, "data", "belief_prefix_rules.json")


def clear_prefix_rules_cache() -> None:
    """Reset the module-level prefix rules cache (useful after re-mining or in tests)."""
    global _PREFIX_RULES_CACHE
    _PREFIX_RULES_CACHE = None


def load_prefix_rules(path: Optional[str] = None) -> Dict[str, Any]:
    """Load `data/belief_prefix_rules.json` if present, caching per-process."""
    global _PREFIX_RULES_CACHE
    if _PREFIX_RULES_CACHE is not None and path is None:
        return _PREFIX_RULES_CACHE
    target = path or _default_prefix_rules_path()
    if not os.path.exists(target):
        data: Dict[str, Any] = {}
    else:
        with open(target, "r") as fh:
            raw = json.load(fh)
        data = raw.get("prefixes", {}) if isinstance(raw, dict) else {}
    if path is None:
        _PREFIX_RULES_CACHE = data
    return data


def trim_auction_prefix(history: Sequence[Call]) -> List[str]:
    """Convert `history` to tokens and strip leading initial `PASS` calls."""
    toks = [str(c) for c in history]
    while toks and toks[0] == "PASS":
        toks.pop(0)
    return toks


def extract_prefix_rule_features(
    hand: Hand,
    hand_feats: Dict[str, Any],
    view: Dict[str, Any],
    my_seat: Seat,
    vuln: int,
) -> List[float]:
    """Extract the 16 canonical numeric features for prefix-tree rule matching."""
    partner = view["partner"]
    p_nat = [m.natural_suit for m in partner.meanings if m.natural_suit is not None]
    my_len_p = float(_suit_len(hand, p_nat[-1])) if p_nat else 0.0
    opp_unstopped = float(
        sum(
            1
            for s_i in view["opp_natural_suits"]
            if int(hand_feats.get(_STOPPER_KEYS[s_i], 0)) == 0 and not partner.stopper_shown[s_i]
        )
    )
    hcp = float(hand.hcp)
    p_lo = float(partner.hcp_lo)
    return [
        hcp,
        float(hand.total_points),
        float(_suit_len(hand, 0)),
        float(_suit_len(hand, 1)),
        float(_suit_len(hand, 2)),
        float(_suit_len(hand, 3)),
        float(hand_feats.get("longest_suit_len", 0)),
        1.0 if _is_true_balanced(hand_feats) else 0.0,
        float(hand.controls),
        float(hand_feats.get("quick_tricks", 0.0)),
        p_lo,
        float(partner.hcp_hi),
        hcp + p_lo,
        my_len_p,
        opp_unstopped,
        1.0 if Vulnerability.is_vulnerable(vuln, my_seat) else 0.0,
    ]


def _parse_call_token(tok: str) -> Optional[Call]:
    if tok == "PASS":
        return Call(CallType.PASS)
    if tok == "X":
        return Call(CallType.DOUBLE)
    if tok == "XX":
        return Call(CallType.REDOUBLE)
    if len(tok) >= 2 and tok[0].isdigit():
        lvl = int(tok[0])
        st_map = {"C": Strain.CLUBS, "D": Strain.DIAMONDS, "H": Strain.HEARTS, "S": Strain.SPADES, "NT": Strain.NT}
        st = st_map.get(tok[1:])
        if st is not None:
            return Call(CallType.BID, lvl, st)
    return None


def decide_prefix_rules(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    vuln: int,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    rules_path: Optional[str] = None,
) -> Optional[Tuple[Call, str, str]]:
    """Match an auction prefix against validated CART leaf rules from live Brill data."""
    trimmed = trim_auction_prefix(history)
    if not trimmed:
        return None
    if trimmed[0] in ("1NT", "2NT", "2C"):
        return None

    prefixes = load_prefix_rules(rules_path)
    pfx_key = "-".join(trimmed)
    entry = prefixes.get(pfx_key)
    if not entry:
        return None

    x_vec = extract_prefix_rule_features(hand, hand_feats, view, my_seat, vuln)
    cv_acc = float(entry.get("cv_acc", 0.0))
    for leaf in entry.get("rules", []):
        matched = True
        cond_strs: List[str] = []
        for f_idx, op, thresh in leaf.get("conditions", []):
            val = x_vec[int(f_idx)]
            t_val = float(thresh)
            if op == "<=" and not (val <= t_val):
                matched = False
                break
            if op == ">" and not (val > t_val):
                matched = False
                break
            f_name = PREFIX_FEATURE_NAMES[int(f_idx)]
            cond_strs.append(f"{f_name}{op}{t_val:.2f}")
        if not matched:
            continue
        call_str = str(leaf.get("call", "PASS"))
        call_obj = _parse_call_token(call_str)
        if call_obj is None or not is_call_legal(call_obj, last_bid, x_ok, xx_ok):
            continue
        pur = float(leaf.get("purity", 0.0))
        sup = int(leaf.get("support", 0))
        cond_desc = " & ".join(cond_strs) if cond_strs else "default"
        return (
            call_obj,
            f"BS_PFX_{pfx_key}",
            f"Prefix '{pfx_key}' [{cond_desc}] (CV={cv_acc:.0%}, pur={pur:.0%}, n={sup}) -> {call_str}",
        )
    return None


# ---------------------------------------------------------------------------
# 12. Phase 6 Group B — Targeted Brill Mimicry (`brill_mimic_targeted`)
# ---------------------------------------------------------------------------

def decide_brill_mimic(
    hand: Hand,
    hand_feats: Dict[str, Any],
    state: AuctionBeliefState,
    view: Dict[str, Any],
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    vuln: int,
    last_bid: Optional[Call],
    x_ok: bool,
    xx_ok: bool,
    base_call: Call,
) -> Optional[Tuple[Call, str, str]]:
    """Surgical overrides matching Brill's `requires` on observed divergence patterns."""
    if last_bid is None or not history:
        return None

    hcp = int(hand.hcp)
    tot_pts = int(hand.total_points)
    c_len, d_len, h_len, s_len = (int(hand_feats[k]) for k in _LEN_KEYS)
    my_side = view["my_side"]
    opening = state.opening_bid
    rho_seat = Seat((my_seat.value + 3) % 4)
    in_direct_over_open = (
        opening is not None
        and opening.level == 1
        and opening.strain not in (None, Strain.NT)
        and state.opening_seat == rho_seat
        and history[-1] == opening
        and my_side.bid_count == 0
    )

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    if in_direct_over_open and opening is not None and opening.strain is not None:
        op_st = int(opening.strain.value)

        # 1. Michaels cuebid upgrade: 1S-(2H->2S) or 1H-(2S->2H) with 5-card M + 5-card minor & 10+ total pts
        if opening == Call(CallType.BID, 1, Strain.SPADES) and base_call == Call(CallType.BID, 2, Strain.HEARTS):
            if 5 <= h_len <= 6 and max(c_len, d_len) >= 5 and tot_pts >= 10:
                return _ret(Call(CallType.BID, 2, Strain.SPADES), "BS_MIMIC_MICHAELS", f"Michaels 2S over 1S (5-6H + 5+m, tot={tot_pts})")
        if opening == Call(CallType.BID, 1, Strain.HEARTS) and base_call == Call(CallType.BID, 2, Strain.SPADES):
            if 5 <= s_len <= 6 and max(c_len, d_len) >= 5 and tot_pts >= 10:
                return _ret(Call(CallType.BID, 2, Strain.HEARTS), "BS_MIMIC_MICHAELS", f"Michaels 2H over 1H (5-6S + 5+m, tot={tot_pts})")

        # 2. 7-card Preemptive Jump Overcalls (2S->3S, 2NT->4C/4D)
        if base_call.type == CallType.BID and base_call.level == 2 and base_call.strain not in (None, Strain.NT):
            b_su = int(base_call.strain.value)
            if b_su != op_st and _suit_len(hand, b_su) >= 7 and 4 <= hcp <= 11 and int(hand_feats.get(_TOP3_KEYS[b_su], 0)) >= 1:
                return _ret(
                    Call(CallType.BID, 3, Strain(b_su)),
                    "BS_MIMIC_PREEMPT_JUMP",
                    f"Preemptive 3{SUIT_NAMES[b_su]} with {_suit_len(hand, b_su)} cards ({hcp} HCP)",
                )
        if base_call == Call(CallType.BID, 2, Strain.NT):
            for m_i in (0, 1):
                if m_i != op_st and _suit_len(hand, m_i) >= 7 and 5 <= hcp <= 11 and int(hand_feats.get(_TOP3_KEYS[m_i], 0)) >= 1 and max(h_len, s_len) < 5:
                    return _ret(
                        Call(CallType.BID, 4, Strain(m_i)),
                        "BS_MIMIC_PREEMPT_JUMP",
                        f"Preemptive 4{SUIT_NAMES[m_i]} over {opening} ({_suit_len(hand, m_i)} cards, {hcp} HCP)",
                    )

        # 5. Garbage 4-card 1D overcall veto over 1C (<= 4 HCP & <= 4 D)
        if opening == Call(CallType.BID, 1, Strain.CLUBS) and base_call == Call(CallType.BID, 1, Strain.DIAMONDS):
            if hcp <= 4 and d_len <= 4:
                return Call(CallType.PASS), "BS_MIMIC_VETO_1D", f"Vetoing weak 1D overcall over 1C ({hcp} HCP, {d_len}D)"

    # 3. 4NT two-suited takeout over opponent 4H/4S when base DSL passes
    if (
        base_call.type == CallType.PASS
        and my_side.bid_count == 0
        and view["opp_side"].bid_count >= 1
        and last_bid in (Call(CallType.BID, 4, Strain.HEARTS), Call(CallType.BID, 4, Strain.SPADES))
    ):
        opp_m = int(last_bid.strain.value)
        five_plus = sum(1 for si in range(4) if si != opp_m and _suit_len(hand, si) >= 5)
        if five_plus >= 2 and _suit_len(hand, opp_m) <= 1 and hcp >= 11:
            return _ret(Call(CallType.BID, 4, Strain.NT), "BS_MIMIC_4M_4NT", f"Two-suited 4NT over {last_bid} ({hcp} HCP)")

    # 4. Uncontested 1S - P - ? major-over-minor 2/1 priority (2D -> 2H with 5+ H >= D & 12+ HCP)
    if (
        opening == Call(CallType.BID, 1, Strain.SPADES)
        and state.opening_seat == my_seat.partner
        and len(view["me"].meanings) == 0
        and view["opp_side"].bid_count == 0
        and state.last_double_seat is None
        and base_call == Call(CallType.BID, 2, Strain.DIAMONDS)
        and h_len >= 5
        and h_len >= d_len
        and hcp >= 12
    ):
        return _ret(Call(CallType.BID, 2, Strain.HEARTS), "BS_MIMIC_2H_OVER_2D", f"2/1 2H over 2D with {h_len} hearts ({hcp} HCP)")

    return None




