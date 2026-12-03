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

from bid.belief_state import AuctionBeliefState, SUIT_NAMES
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
    if hcp >= 22 or (hcp >= 20 and (not is_bal) and ltc <= 4 and qt >= 4.0):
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
    third_seat_light = (
        seat_pos == 2
        and hcp >= 10
        and longest >= 5
        and int(hand_feats.get(_TOP3_KEYS[longest_idx], 0)) >= 2
    )
    if hcp >= 12 or is_r21 or third_seat_light:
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
            if hcp >= 10:
                return _ret(Call(CallType.BID, 3, op_strain), "BS_1M_LIMIT_3M_3", f"3-card limit raise 3{op_strain} ({hcp} HCP)")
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
    tr = my_side.agreed_suit

    def _ret(call_obj: Call, rid: str, reason: str) -> Optional[Tuple[Call, str, str]]:
        c = _legal(call_obj, last_bid, x_ok, xx_ok)
        return (c, rid, reason) if c is not None else None

    # Find seat of last BID
    last_bid_seat: Optional[Seat] = None
    for idx in range(len(history) - 1, -1, -1):
        if history[idx].type == CallType.BID:
            last_bid_seat = Seat((dealer.value + idx) % 4)
            break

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
        if tot_kc >= 5 and have_q and comb_lo >= 36:
            r7 = _ret(
                Call(CallType.BID, 7, tr_strain),
                "BS_RKCB_DECIDE",
                f"Grand slam: {tot_kc}/5 KC + trump Q (comb>={comb_lo})",
            )
            if r7 is not None:
                return r7
        if tot_kc >= 5 or (tot_kc == 4 and have_q):
            r6 = _ret(
                Call(CallType.BID, 6, tr_strain),
                "BS_RKCB_DECIDE",
                f"Small slam 6{tr_strain}: {tot_kc}/5 KC (Q={have_q})",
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

    # 4. Slam probe 4NT when uncontested + agreed suit + 31+ combined HCP & base stops in game
    if (
        tr is not None
        and view["opp_side"].bid_count == 0
        and len(history) >= 3
        and my_side.bid_count >= 2
        and last_bid is not None
        and last_bid.level <= 4
        and base_call in (Call(CallType.PASS), Call(CallType.BID, 4, Strain(tr)))
        and int(hand.hcp) + int(partner.hcp_lo) >= 31
        and int(hand.controls) >= 4
    ):
        return _ret(
            Call(CallType.BID, 4, Strain.NT),
            "BS_SLAM_RKCB_ASK",
            f"Uncontested slam probe 4NT (trump={SUIT_NAMES[tr]}, comb_lo>={int(hand.hcp) + int(partner.hcp_lo)}, ctrl={hand.controls})",
        )

    return None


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
    """Invite or bid game after simple 2M/2m raise or partner's weak two when base passes."""
    if base_call.type != CallType.PASS or last_bid is None:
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

    # 1. Opener after 1x - P - 2x - P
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




