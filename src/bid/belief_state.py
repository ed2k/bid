"""Explainable 4-Seat Sequential Auction Belief-State Engine (Option 2).

Interprets a bridge auction call-by-call from index 0 to `len(history) - 1`,
tracking exact contextual bid meanings for **both** our partnership and our
opponents symmetrically:
  - `BidMeaning`: semantic category, HCP range, suit-length constraints, forcing
    status, natural vs. artificial flag, and stopper promises for each call.
  - `SeatBelief`: accumulated HCP bounds, suit length bounds, stoppers shown,
    denied suits, and role for each seat `(N, E, S, W)`.
  - `SideState`: partnership-level state (`NS` vs. `EW`) tracking forcing level,
    agreed trump suit, natural suits shown, preempt status, and threat level.
  - `AuctionBeliefState`: full 4-seat belief state with `for_seat()`,
    `to_seat_constraints()`, and human-readable `explain_sequence()`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from bid.models import Call, CallType, Seat, Strain, Suit
from bid.scoring import Vulnerability
from bid.conventions_fsm import (
    classify_4nt_intent,
    detect_forcing_pass,
    rkcb_interference,
)

SUIT_NAMES: Dict[int, str] = {0: "C", 1: "D", 2: "H", 3: "S"}
STRAIN_NAMES: Dict[int, str] = {0: "C", 1: "D", 2: "H", 3: "S", 4: "NT"}

FORCING_NONE = "NONE"
FORCING_ONE_ROUND = "ONE_ROUND"
FORCING_GAME = "GAME_FORCING"

_FORCING_RANK = {
    FORCING_NONE: 0,
    FORCING_ONE_ROUND: 1,
    FORCING_GAME: 2,
}


def _strain_idx(call: Optional[Call]) -> Optional[int]:
    if call is None or call.type != CallType.BID or call.strain is None:
        return None
    return int(call.strain.value)


def _is_major_idx(st_idx: Optional[int]) -> bool:
    return st_idx in (2, 3)


def _is_minor_idx(st_idx: Optional[int]) -> bool:
    return st_idx in (0, 1)


def _is_suit_idx(st_idx: Optional[int]) -> bool:
    return st_idx is not None and 0 <= st_idx <= 3


def _is_game_bid(call: Call) -> bool:
    if call.type != CallType.BID or call.strain is None:
        return False
    lvl = call.level
    st = call.strain
    if st == Strain.NT:
        return lvl >= 3
    if st in (Strain.HEARTS, Strain.SPADES):
        return lvl >= 4
    return lvl >= 5


def _narrow_interval(lo: int, hi: int, new_lo: int, new_hi: int) -> Tuple[int, int]:
    """Intersect `[lo, hi]` with `[new_lo, new_hi]`, preserving validity on conflict."""
    cand_lo = max(lo, new_lo)
    cand_hi = min(hi, new_hi)
    if cand_lo <= cand_hi:
        return cand_lo, cand_hi
    return lo, hi


@dataclass
class BidMeaning:
    """Semantic interpretation of a single call within its exact auction context."""

    idx: int
    seat: Seat
    call: Call
    category: str
    summary: str
    hcp_range: Tuple[int, int] = (0, 37)
    suit_lens: Dict[int, Tuple[int, int]] = field(default_factory=dict)
    forcing: str = FORCING_NONE
    natural_suit: Optional[int] = None
    is_artificial: bool = False
    stopper_suit: Optional[int] = None
    agreed_suit: Optional[int] = None
    double_meaning: str = "NONE"

    def format_line(self) -> str:
        """Render a concise, human-readable line describing this call's meaning."""
        s_str = str(self.seat)
        c_str = str(self.call)
        art_tag = " [art]" if self.is_artificial else ""
        frc_tag = f" [{self.forcing}]" if self.forcing != FORCING_NONE else ""
        return f"#{self.idx + 1} {s_str}: {c_str:<4} -> {self.category}{art_tag}{frc_tag} ({self.summary})"


@dataclass
class SeatBelief:
    """Accumulated belief distribution bounds for one table seat."""

    seat: Seat
    hcp_lo: int = 0
    hcp_hi: int = 37
    min_len: Dict[int, int] = field(default_factory=lambda: {0: 0, 1: 0, 2: 0, 3: 0})
    max_len: Dict[int, int] = field(default_factory=lambda: {0: 13, 1: 13, 2: 13, 3: 13})
    balanced: Optional[bool] = None
    stopper_shown: Dict[int, bool] = field(
        default_factory=lambda: {0: False, 1: False, 2: False, 3: False}
    )
    denied_suits: Set[int] = field(default_factory=set)
    role: str = "NONE"
    passed_hand: bool = False
    meanings: List[BidMeaning] = field(default_factory=list)

    def apply_hcp(self, lo: int, hi: int) -> None:
        self.hcp_lo, self.hcp_hi = _narrow_interval(self.hcp_lo, self.hcp_hi, lo, hi)

    def apply_suit_len(self, suit_idx: int, lo: int, hi: int) -> None:
        cur_lo = self.min_len[suit_idx]
        cur_hi = self.max_len[suit_idx]
        n_lo, n_hi = _narrow_interval(cur_lo, cur_hi, lo, hi)
        self.min_len[suit_idx] = n_lo
        self.max_len[suit_idx] = n_hi


@dataclass
class SideState:
    """Accumulated partnership-level belief state (`0=NS`, `1=EW`)."""

    side: int
    forcing_level: str = FORCING_NONE
    agreed_suit: Optional[int] = None
    natural_suits: Set[int] = field(default_factory=set)
    artificial_suits: Set[int] = field(default_factory=set)
    bid_count: int = 0
    preempted: bool = False
    highest_level: int = 0
    last_natural_suit: Optional[int] = None
    last_bid_call: Optional[Call] = None

    def set_forcing(self, level: str, relax_only_if_explicit: bool = False) -> None:
        if relax_only_if_explicit:
            self.forcing_level = level
        elif _FORCING_RANK.get(level, 0) > _FORCING_RANK.get(self.forcing_level, 0):
            self.forcing_level = level

    def threat_level(self, s1: SeatBelief, s2: SeatBelief) -> str:
        comb_lo = s1.hcp_lo + s2.hcp_lo
        if self.preempted and self.bid_count <= 2 and comb_lo < 18:
            return "PREEMPT"
        if comb_lo >= 32 or self.highest_level >= 6:
            return "SLAM"
        if comb_lo >= 25 or self.forcing_level == FORCING_GAME or (
            self.last_bid_call is not None and _is_game_bid(self.last_bid_call)
        ):
            return "GAME"
        if comb_lo >= 22 or self.highest_level == 3:
            return "INVITATIONAL"
        if self.bid_count > 0:
            return "PARTSCORE"
        return "NONE"


@dataclass
class AuctionBeliefState:
    """Complete sequential 4-seat belief state for both partnership and opponents."""

    dealer: Seat
    vuln: int
    history: List[Call]
    seats: Dict[Seat, SeatBelief]
    sides: Dict[int, SideState]
    opening_seat: Optional[Seat] = None
    opening_bid: Optional[Call] = None
    active_convention: str = "NONE"
    last_double_meaning: str = "NONE"
    last_double_seat: Optional[Seat] = None
    sequence_log: List[BidMeaning] = field(default_factory=list)
    # History-only slam state (see `bid.conventions_fsm`).
    four_nt_intent: str = "NONE"
    rkcb_interfered: bool = False
    rkcb_interference_call: Optional[Call] = None

    @classmethod
    def from_auction(
        cls,
        history: Sequence[Call],
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> "AuctionBeliefState":
        """Interpret `history` call-by-call into a consistent 4-seat `AuctionBeliefState`."""
        seats = {s: SeatBelief(seat=s) for s in Seat}
        sides = {0: SideState(side=0), 1: SideState(side=1)}
        state = cls(
            dealer=dealer,
            vuln=vuln,
            history=list(history),
            seats=seats,
            sides=sides,
        )
        state._interpret_all()
        state.four_nt_intent = classify_4nt_intent(state.history, state.dealer)
        state.rkcb_interfered, state.rkcb_interference_call = rkcb_interference(
            state.history, state.dealer
        )
        return state

    def _interpret_all(self) -> None:
        last_bid: Optional[Call] = None
        last_bid_seat: Optional[Seat] = None
        last_non_pass: Optional[Tuple[Seat, Call]] = None
        last_x_seat: Optional[Seat] = None
        stayman_asked_side: Optional[int] = None
        transfer_target_by_side: Dict[int, Optional[int]] = {0: None, 1: None}
        rkcb_asker_by_side: Dict[int, Optional[Seat]] = {0: None, 1: None}

        for idx, call in enumerate(self.history):
            seat = Seat((self.dealer.value + idx) % 4)
            side = seat.value % 2
            opp_side = 1 - side
            sb = self.seats[seat]
            pb = self.seats[seat.partner]
            my_side = self.sides[side]
            op_side = self.sides[opp_side]

            meaning = self._interpret_single_call(
                idx=idx,
                seat=seat,
                call=call,
                sb=sb,
                pb=pb,
                my_side=my_side,
                op_side=op_side,
                last_bid=last_bid,
                last_bid_seat=last_bid_seat,
                last_non_pass=last_non_pass,
                last_x_seat=last_x_seat,
                stayman_asked_side=stayman_asked_side,
                transfer_target_by_side=transfer_target_by_side,
                rkcb_asker_by_side=rkcb_asker_by_side,
            )

            self.sequence_log.append(meaning)
            sb.meanings.append(meaning)

            # Update seat HCP and suit constraints
            sb.apply_hcp(meaning.hcp_range[0], meaning.hcp_range[1])
            for su_i, (lo_l, hi_l) in meaning.suit_lens.items():
                sb.apply_suit_len(su_i, lo_l, hi_l)
            if meaning.stopper_suit is not None:
                sb.stopper_shown[meaning.stopper_suit] = True

            # Update side state
            if call.type == CallType.PASS:
                if self.opening_bid is None:
                    sb.passed_hand = True
                # Only a pass by THIS side relaxes a forcing state (and only if
                # partner's previous forcing bid was already responded to or signoff).
                if my_side.forcing_level == FORCING_ONE_ROUND and my_side.bid_count >= 2:
                    my_side.forcing_level = FORCING_NONE
            elif call.type == CallType.DOUBLE:
                self.last_double_meaning = meaning.double_meaning
                self.last_double_seat = seat
                last_x_seat = seat
                last_non_pass = (seat, call)
                if sb.role == "NONE":
                    sb.role = "BALANCER" if (
                        last_bid is not None
                        and idx >= 2
                        and self.history[idx - 1].type == CallType.PASS
                        and self.history[idx - 2].type == CallType.PASS
                    ) else ("RESPONDER" if self.opening_seat == seat.partner else "OVERCALLER")
                if meaning.forcing != FORCING_NONE:
                    my_side.set_forcing(meaning.forcing)
            elif call.type == CallType.REDOUBLE:
                last_non_pass = (seat, call)
                if meaning.forcing != FORCING_NONE:
                    my_side.set_forcing(meaning.forcing)
            elif call.type == CallType.BID and call.strain is not None:
                st_idx = int(call.strain.value)
                if self.opening_bid is None:
                    self.opening_bid = call
                    self.opening_seat = seat
                my_side.bid_count += 1
                my_side.highest_level = max(my_side.highest_level, call.level)
                my_side.last_bid_call = call

                if meaning.natural_suit is not None:
                    my_side.natural_suits.add(meaning.natural_suit)
                    my_side.last_natural_suit = meaning.natural_suit
                elif meaning.is_artificial and st_idx < 4:
                    my_side.artificial_suits.add(st_idx)

                if meaning.agreed_suit is not None:
                    my_side.agreed_suit = meaning.agreed_suit

                if meaning.category in (
                    "PREEMPT_OPEN",
                    "WEAK_TWO_OPEN",
                    "WEAK_JUMP_OVERCALL",
                ):
                    my_side.preempted = True

                if _is_game_bid(call):
                    # Game reached: one-round forcing is fulfilled; GF above 3NT/4M only remains if RKCB/slam
                    if meaning.category in ("RKCB_ASK",):
                        my_side.set_forcing(FORCING_GAME)
                    else:
                        my_side.forcing_level = FORCING_NONE
                elif meaning.forcing != FORCING_NONE:
                    my_side.set_forcing(meaning.forcing)
                elif my_side.forcing_level == FORCING_ONE_ROUND:
                    my_side.forcing_level = FORCING_NONE

                # Track conventions
                if meaning.category == "STAYMAN":
                    self.active_convention = "STAYMAN"
                    stayman_asked_side = side
                elif meaning.category == "STAYMAN_DENY_MAJORS":
                    stayman_asked_side = None
                    sb.denied_suits.update({2, 3})
                    sb.apply_suit_len(2, 2, 3)
                    sb.apply_suit_len(3, 2, 3)
                elif meaning.category == "STAYMAN_SHOW_MAJOR":
                    stayman_asked_side = None
                elif meaning.category == "JACOBY_TRANSFER":
                    self.active_convention = "JACOBY_TRANSFER"
                    transfer_target_by_side[side] = 2 if st_idx == 1 else 3
                elif meaning.category == "TRANSFER_ACCEPT":
                    transfer_target_by_side[side] = None
                elif meaning.category == "JACOBY_2NT":
                    self.active_convention = "JACOBY_2NT"
                elif meaning.category == "MICHAELS":
                    self.active_convention = "MICHAELS"
                elif meaning.category == "UNUSUAL_2NT":
                    self.active_convention = "UNUSUAL_2NT"
                elif meaning.category == "RKCB_ASK":
                    self.active_convention = "RKCB"
                    rkcb_asker_by_side[side] = seat
                elif meaning.category == "RKCB_RESP":
                    rkcb_asker_by_side[side] = None
                elif meaning.category == "OPEN_2C_STRONG":
                    self.active_convention = "2C_STRONG"

                last_bid = call
                last_bid_seat = seat
                last_non_pass = (seat, call)

    def _interpret_single_call(
        self,
        *,
        idx: int,
        seat: Seat,
        call: Call,
        sb: SeatBelief,
        pb: SeatBelief,
        my_side: SideState,
        op_side: SideState,
        last_bid: Optional[Call],
        last_bid_seat: Optional[Seat],
        last_non_pass: Optional[Tuple[Seat, Call]],
        last_x_seat: Optional[Seat],
        stayman_asked_side: Optional[int],
        transfer_target_by_side: Dict[int, Optional[int]],
        rkcb_asker_by_side: Dict[int, Optional[Seat]],
    ) -> BidMeaning:
        side = seat.value % 2
        opp_side = 1 - side
        opening = self.opening_bid
        opening_side = (self.opening_seat.value % 2) if self.opening_seat is not None else None
        is_balancing = (
            last_bid is not None
            and idx >= 2
            and self.history[idx - 1].type == CallType.PASS
            and self.history[idx - 2].type == CallType.PASS
            and my_side.bid_count == 0
        )

        # ------------------------------------------------------------------
        # 1. PASS
        # ------------------------------------------------------------------
        if call.type == CallType.PASS:
            if opening is None:
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="PASSED_HAND",
                    summary="Passed initially (0-11 HCP, no opening bid)",
                    hcp_range=(0, 11),
                )
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="PASS",
                summary="Pass",
                hcp_range=(0, 37),
            )

        # ------------------------------------------------------------------
        # 2. REDOUBLE
        # ------------------------------------------------------------------
        if call.type == CallType.REDOUBLE:
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="REDOUBLE",
                summary="Redouble showing 10+ HCP (or SOS/penalty interest)",
                hcp_range=(10, 37),
                forcing=FORCING_ONE_ROUND if my_side.bid_count >= 1 else FORCING_NONE,
            )

        # ------------------------------------------------------------------
        # 3. DOUBLE (Takeout / Negative / Power / Responsive / Penalty)
        # ------------------------------------------------------------------
        if call.type == CallType.DOUBLE:
            lb_st = _strain_idx(last_bid)
            lb_lvl = last_bid.level if last_bid else 0
            x_suit_lens: Dict[int, Tuple[int, int]] = {}

            # Case 3a: Opponent opened/bid a preempt -> Power / Takeout X
            if op_side.preempted and my_side.bid_count == 0 and last_bid_seat is not None and (last_bid_seat.value % 2) == opp_side:
                if _is_suit_idx(lb_st):
                    x_suit_lens[lb_st] = (0, 3)
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="POWER_X",
                    summary=f"Takeout/Power double of preempt {last_bid} (13+ HCP, short {STRAIN_NAMES.get(lb_st, '?')})",
                    hcp_range=(13, 37),
                    suit_lens=x_suit_lens,
                    forcing=FORCING_ONE_ROUND,
                    double_meaning="POWER",
                )

            # Case 3b: Partner opened/overcalled and RHO bid a suit -> Negative X
            if my_side.bid_count >= 1 and sb.role == "NONE" and op_side.bid_count >= 1 and lb_lvl <= 3 and _is_suit_idx(lb_st):
                sb.role = "RESPONDER" if opening_side == side else "ADVANCER"
                unbid_majors = [m for m in (2, 3) if m not in my_side.natural_suits and m not in op_side.natural_suits]
                for um in unbid_majors[:1]:
                    x_suit_lens[um] = (4, 13)
                lo_hcp = 6 if lb_lvl == 1 else (8 if lb_lvl == 2 else 10)
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="NEGATIVE_X",
                    summary=f"Negative double over {last_bid} ({lo_hcp}+ HCP, unbid major support)",
                    hcp_range=(lo_hcp, 37),
                    suit_lens=x_suit_lens,
                    forcing=FORCING_ONE_ROUND,
                    double_meaning="NEGATIVE",
                )

            # Case 3c: Partner previously doubled/overcalled and opponents raised -> Responsive X
            if my_side.bid_count == 0 and last_x_seat == seat.partner and lb_lvl <= 3:
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="RESPONSIVE_X",
                    summary=f"Responsive double over {last_bid} (8-12 HCP, unbid suits)",
                    hcp_range=(8, 37),
                    double_meaning="RESPONSIVE",
                )

            # Case 3d: Double of NT or high-level (4+) -> Penalty X
            if lb_st == 4 or lb_lvl >= 4 or (my_side.bid_count >= 2 and pb.hcp_lo >= 11):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="PENALTY_X",
                    summary=f"Penalty double of {last_bid}",
                    hcp_range=(12 if lb_st == 4 and lb_lvl == 1 else 10, 37),
                    double_meaning="PENALTY",
                )

            # Case 3e: Classic Takeout X (direct or balancing over 1-level / 2-level suit)
            if _is_suit_idx(lb_st) and lb_lvl <= 2:
                if sb.role == "NONE":
                    sb.role = "BALANCER" if is_balancing else "OVERCALLER"
                x_suit_lens[lb_st] = (0, 3)
                for um in (2, 3):
                    if um != lb_st and um not in op_side.natural_suits:
                        x_suit_lens[um] = (3, 13)
                lo_hcp = 10 if is_balancing else 12
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="TAKEOUT_X",
                    summary=f"{'Balancing ' if is_balancing else ''}Takeout double of {last_bid} ({lo_hcp}+ HCP, short {SUIT_NAMES[lb_st]})",
                    hcp_range=(lo_hcp, 37),
                    suit_lens=x_suit_lens,
                    forcing=FORCING_ONE_ROUND,
                    double_meaning="TAKEOUT",
                )

            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="COMP_X",
                summary=f"Competitive double of {last_bid}",
                hcp_range=(10, 37),
                double_meaning="COMPETITIVE",
            )

        # ------------------------------------------------------------------
        # 4. BID CALLS
        # ------------------------------------------------------------------
        lvl = call.level
        st_idx = int(call.strain.value)  # 0=C, 1=D, 2=H, 3=S, 4=NT
        st_name = STRAIN_NAMES[st_idx]

        # 4a. OPENING BID (opening is None)
        if opening is None:
            sb.role = "OPENER"
            if st_idx == 4:
                if lvl == 1:
                    sb.balanced = True
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="OPEN_1NT",
                        summary="1NT opening (15-17 HCP, balanced)",
                        hcp_range=(15, 17),
                        suit_lens={0: (2, 5), 1: (2, 5), 2: (2, 5), 3: (2, 5)},
                    )
                if lvl == 2:
                    sb.balanced = True
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="OPEN_2NT",
                        summary="2NT opening (20-21 HCP, balanced)",
                        hcp_range=(20, 21),
                        suit_lens={0: (2, 5), 1: (2, 5), 2: (2, 5), 3: (2, 5)},
                    )
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="OPEN_HIGH_NT",
                    summary=f"{call} opening",
                    hcp_range=(25, 37),
                )
            if lvl == 1:
                min_l = 5 if _is_major_idx(st_idx) else 3
                lo_h = 10 if sb.passed_hand else 11
                hi_h = 11 if sb.passed_hand else 21
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="OPEN_1M" if _is_major_idx(st_idx) else "OPEN_1m",
                    summary=f"1{st_name} opening ({lo_h}-{hi_h} HCP, {min_l}+ {st_name})",
                    hcp_range=(lo_h, hi_h),
                    suit_lens={st_idx: (min_l, 13)},
                    natural_suit=st_idx,
                )
            if lvl == 2 and st_idx == 0:
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="OPEN_2C_STRONG",
                    summary="Strong 2C artificial opening (20+ HCP, GF)",
                    hcp_range=(20, 37),
                    forcing=FORCING_GAME,
                    is_artificial=True,
                )
            if lvl == 2 and st_idx in (1, 2, 3):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="WEAK_TWO_OPEN",
                    summary=f"Weak {call} opening (5-10 HCP, 6+ {st_name})",
                    hcp_range=(5, 10),
                    suit_lens={st_idx: (6, 13)},
                    natural_suit=st_idx,
                )
            min_pre_l = 7 if lvl == 3 else (8 if lvl >= 4 else 6)
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="PREEMPT_OPEN",
                summary=f"Preemptive {call} opening (5-11 HCP, {min_pre_l}+ {st_name})",
                hcp_range=(5, 11),
                suit_lens={st_idx: (min_pre_l, 13)},
                natural_suit=st_idx,
            )

        # ------------------------------------------------------------------
        # 4b. RKCB (4NT ask & 5-level step response)
        # ------------------------------------------------------------------
        if rkcb_asker_by_side.get(side) == seat.partner and lvl == 5 and st_idx < 4 and my_side.agreed_suit is not None:
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="RKCB_RESP",
                summary=f"RKCB 0314 response {call} (keycard step)",
                hcp_range=(8, 37),
                is_artificial=True,
                forcing=FORCING_GAME,
            )
        if call == Call(CallType.BID, 4, Strain.NT) and my_side.bid_count >= 2 and (my_side.agreed_suit is not None or my_side.natural_suits):
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="RKCB_ASK",
                summary="RKCB 4NT keycard ask",
                hcp_range=(15, 37),
                is_artificial=True,
                forcing=FORCING_GAME,
            )

        # ------------------------------------------------------------------
        # 4c. COMPETITIVE INTERVENTION BY NON-OPENING SIDE
        # ------------------------------------------------------------------
        if opening_side != side:
            op_st = _strain_idx(opening)
            # First time this side bids (OVERCALLER, BALANCER, or FORCED_X_ADVANCE)
            if my_side.bid_count == 0:
                # Forced suit advance in response to partner's Takeout / Power X
                if (
                    last_x_seat == seat.partner
                    and self.last_double_meaning in ("TAKEOUT", "POWER")
                    and _is_suit_idx(st_idx)
                    and last_bid is not None
                ):
                    sb.role = "ADVANCER"
                    lb_st = _strain_idx(last_bid)
                    is_simple_advance = (
                        lvl == last_bid.level
                        or (lvl == last_bid.level + 1 and lb_st is not None and st_idx < lb_st)
                    )
                    if is_simple_advance:
                        return BidMeaning(
                            idx=idx,
                            seat=seat,
                            call=call,
                            category="FORCED_X_ADVANCE",
                            summary=f"Forced advance {call} to partner's {self.last_double_meaning} X (0-8 HCP, 4+ {st_name})",
                            hcp_range=(0, 8),
                            suit_lens={st_idx: (4, 13)},
                            natural_suit=st_idx,
                        )
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="JUMP_X_ADVANCE",
                        summary=f"Jump advance {call} to partner's {self.last_double_meaning} X (9-12 HCP, 4+ {st_name})",
                        hcp_range=(9, 12),
                        suit_lens={st_idx: (4, 13)},
                        natural_suit=st_idx,
                    )

                sb.role = "BALANCER" if is_balancing else "OVERCALLER"

                # Michaels cuebid: 2x directly over 1x
                if opening.level == 1 and _is_suit_idx(op_st) and lvl == 2 and st_idx == op_st:
                    s_lens: Dict[int, Tuple[int, int]] = {}
                    if op_st in (0, 1):
                        s_lens[2] = (5, 13)
                        s_lens[3] = (5, 13)
                        desc = "5+ H & 5+ S"
                    elif op_st == 2:
                        s_lens[3] = (5, 13)
                        desc = "5+ S & 5+ minor"
                    else:
                        s_lens[2] = (5, 13)
                        desc = "5+ H & 5+ minor"
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="MICHAELS",
                        summary=f"Michaels cuebid {call} over {opening} (8-16 HCP, {desc})",
                        hcp_range=(8, 16),
                        suit_lens=s_lens,
                        forcing=FORCING_ONE_ROUND,
                        is_artificial=True,
                    )

                # Unusual 2NT over 1-level suit opening
                if opening.level == 1 and _is_suit_idx(op_st) and lvl == 2 and st_idx == 4:
                    lowest_two = [s_i for s_i in range(4) if s_i != op_st][:2]
                    u_lens = {u: (5, 13) for u in lowest_two}
                    u_names = "+".join(SUIT_NAMES[u] for u in lowest_two)
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="UNUSUAL_2NT",
                        summary=f"Unusual 2NT over {opening} (7-15 HCP, 5-5 {u_names})",
                        hcp_range=(7, 15),
                        suit_lens=u_lens,
                        forcing=FORCING_ONE_ROUND,
                        is_artificial=True,
                    )

                # 1NT overcall (direct 15-18 vs balancing 11-14)
                if lvl == 1 and st_idx == 4:
                    sb.balanced = True
                    lo_nt, hi_nt = (11, 14) if is_balancing else (15, 18)
                    stop_s = op_st if _is_suit_idx(op_st) else None
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="OVERCALL_1NT",
                        summary=f"{'Balancing ' if is_balancing else ''}1NT overcall ({lo_nt}-{hi_nt} HCP, balanced, stopper in {opening})",
                        hcp_range=(lo_nt, hi_nt),
                        suit_lens={0: (2, 5), 1: (2, 5), 2: (2, 5), 3: (2, 5)},
                        stopper_suit=stop_s,
                    )

                # Suit overcall: simple vs weak jump overcall
                if _is_suit_idx(st_idx):
                    prev_bid = last_bid or opening
                    prev_lvl = int(prev_bid.level)
                    prev_st = _strain_idx(prev_bid)
                    cheapest_lvl = (
                        prev_lvl if (_is_suit_idx(prev_st) and st_idx > prev_st) else prev_lvl + 1
                    )
                    is_simple_1 = (not op_side.preempted and lvl == 1 and lvl == cheapest_lvl)
                    is_simple_2_or_3 = (not op_side.preempted and lvl in (2, 3) and lvl == cheapest_lvl)
                    if is_simple_1:
                        lo_o = 8 if not sb.passed_hand else 8
                        return BidMeaning(
                            idx=idx,
                            seat=seat,
                            call=call,
                            category="OVERCALL_1_SUIT",
                            summary=f"Natural 1-level overcall {call} ({lo_o}-17 HCP, 5+ {st_name})",
                            hcp_range=(lo_o, 17),
                            suit_lens={st_idx: (5, 13)},
                            natural_suit=st_idx,
                        )
                    if is_simple_2_or_3:
                        lo_o = 11 if lvl == 3 else (10 if not sb.passed_hand else 9)
                        return BidMeaning(
                            idx=idx,
                            seat=seat,
                            call=call,
                            category="OVERCALL_2_SUIT",
                            summary=f"Natural {lvl}-level overcall {call} ({lo_o}-17 HCP, 5+ {st_name})",
                            hcp_range=(lo_o, 17),
                            suit_lens={st_idx: (5, 13)},
                            natural_suit=st_idx,
                        )
                    # Over a preempt (e.g. 2H/2S/3C): simple overcall in 2/3/4 level is constructive, NOT weak!
                    if op_side.preempted and (lvl - opening.level) <= 1 and lvl <= 4:
                        return BidMeaning(
                            idx=idx,
                            seat=seat,
                            call=call,
                            category="OVERCALL_VS_PREEMPT",
                            summary=f"Constructive overcall {call} over preempt {opening} (11-18 HCP, 5+ {st_name})",
                            hcp_range=(11, 18),
                            suit_lens={st_idx: (5, 13)},
                            natural_suit=st_idx,
                        )
                    # True jump overcall over a non-preemptive opening/contract bid
                    if not op_side.preempted and lvl > cheapest_lvl:
                        min_j = 6 if lvl == 2 else 7
                        return BidMeaning(
                            idx=idx,
                            seat=seat,
                            call=call,
                            category="WEAK_JUMP_OVERCALL",
                            summary=f"Weak jump overcall {call} (5-10 HCP, {min_j}+ {st_name})",
                            hcp_range=(5, 10),
                            suit_lens={st_idx: (min_j, 13)},
                            natural_suit=st_idx,
                        )

            # Advancer / overcaller subsequent competitive bids
            if sb.role == "NONE":
                sb.role = "ADVANCER"
            # Raising partner's natural overcall suit
            if _is_suit_idx(st_idx) and st_idx in my_side.natural_suits and pb.role in ("OVERCALLER", "BALANCER"):
                agree = st_idx
                if lvl <= 2:
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="ADVANCER_RAISE",
                        summary=f"Advancer raise {call} (6-10 HCP, 3+ {st_name})",
                        hcp_range=(6, 11),
                        suit_lens={st_idx: (3, 13)},
                        natural_suit=st_idx,
                        agreed_suit=agree,
                    )
                if lvl == 3:
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="ADVANCER_PREEMPT_OR_LIMIT_RAISE",
                        summary=f"Advancer raise to 3-level {call} (7-12 HCP, 4+ {st_name})",
                        hcp_range=(7, 13),
                        suit_lens={st_idx: (4, 13)},
                        natural_suit=st_idx,
                        agreed_suit=agree,
                    )
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="ADVANCER_GAME_RAISE",
                    summary=f"Advancer game raise {call} (10+ HCP, 3+ {st_name})",
                    hcp_range=(10, 37),
                    suit_lens={st_idx: (3, 13)},
                    natural_suit=st_idx,
                    agreed_suit=agree,
                )

            # Cuebid of opponent's natural suit by advancer = limit+ raise of overcaller
            if _is_suit_idx(st_idx) and st_idx in op_side.natural_suits and my_side.last_natural_suit is not None:
                agree = my_side.last_natural_suit
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="ADVANCER_CUEBID_RAISE",
                    summary=f"Advancer cuebid {call} showing 10+ HCP and fit for {SUIT_NAMES[agree]}",
                    hcp_range=(10, 37),
                    suit_lens={agree: (3, 13)},
                    forcing=FORCING_ONE_ROUND,
                    is_artificial=True,
                    agreed_suit=agree,
                )

            # NT bid over opponent natural suit shows stopper
            if st_idx == 4:
                opp_s = next(iter(op_side.natural_suits), None)
                lo_nt = 7 if lvl == 1 else (10 if lvl == 2 else 12)
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="COMP_NT",
                    summary=f"Competitive {call} showing balanced hand + stopper",
                    hcp_range=(lo_nt, 37),
                    stopper_suit=opp_s,
                )

            # New suit by advancer / overcaller rebid
            if _is_suit_idx(st_idx):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="COMP_SUIT_BID",
                    summary=f"Competitive suit bid {call} (4+/5+ {st_name})",
                    hcp_range=(7 if lvl == 1 else 10, 37),
                    suit_lens={st_idx: (5 if lvl >= 2 else 4, 13)},
                    natural_suit=st_idx,
                )

        # ------------------------------------------------------------------
        # 4d. OPENING SIDE RESPONSES & CONTINUATIONS (UNCONTESTED OR CONTESTED)
        # ------------------------------------------------------------------
        is_responder_first = (seat == self.opening_seat.partner) and (my_side.bid_count == 1)
        if sb.role == "NONE":
            sb.role = "RESPONDER" if seat != self.opening_seat else "OPENER"

        opp_intervened = (op_side.bid_count > 0) or (last_x_seat is not None and (last_x_seat.value % 2) == opp_side)
        op_st = _strain_idx(opening)

        # --- Over 1NT opening ---
        if opening == Call(CallType.BID, 1, Strain.NT) and is_responder_first and not opp_intervened:
            if call == Call(CallType.BID, 2, Strain.CLUBS):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="STAYMAN",
                    summary="Stayman 2C asking opener for 4-card major (8+ HCP, artificial)",
                    hcp_range=(8, 37),
                    forcing=FORCING_ONE_ROUND,
                    is_artificial=True,
                )
            if call in (Call(CallType.BID, 2, Strain.DIAMONDS), Call(CallType.BID, 2, Strain.HEARTS)):
                t_suit = 2 if st_idx == 1 else 3
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="JACOBY_TRANSFER",
                    summary=f"Jacoby transfer {call} showing 5+ {SUIT_NAMES[t_suit]} (artificial)",
                    hcp_range=(0, 37),
                    suit_lens={t_suit: (5, 13)},
                    forcing=FORCING_ONE_ROUND,
                    is_artificial=True,
                )
            if call == Call(CallType.BID, 2, Strain.SPADES):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="MINOR_TRANSFER_OR_SIZE",
                    summary="2S transfer/size-ask over 1NT",
                    hcp_range=(8, 37),
                    forcing=FORCING_ONE_ROUND,
                    is_artificial=True,
                )
            if call == Call(CallType.BID, 2, Strain.NT):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="RESP_2NT_INV",
                    summary="Invitational 2NT over 1NT (8-9 HCP)",
                    hcp_range=(8, 9),
                )
            if call == Call(CallType.BID, 3, Strain.NT):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="SIGN_OFF",
                    summary="3NT to play over 1NT (10-15 HCP)",
                    hcp_range=(10, 15),
                )
            if call in (Call(CallType.BID, 4, Strain.DIAMONDS), Call(CallType.BID, 4, Strain.HEARTS)):
                t_suit = 2 if st_idx == 1 else 3
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="TEXAS_TRANSFER",
                    summary=f"Texas transfer {call} showing 6+ {SUIT_NAMES[t_suit]}",
                    hcp_range=(9, 37),
                    suit_lens={t_suit: (6, 13)},
                    forcing=FORCING_ONE_ROUND,
                    is_artificial=True,
                    agreed_suit=t_suit,
                )

        # Opener answering Stayman
        if stayman_asked_side == side and seat == self.opening_seat:
            if call == Call(CallType.BID, 2, Strain.DIAMONDS):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="STAYMAN_DENY_MAJORS",
                    summary="2D response to Stayman (no 4-card major)",
                    hcp_range=(15, 17),
                    is_artificial=True,
                )
            if call in (Call(CallType.BID, 2, Strain.HEARTS), Call(CallType.BID, 2, Strain.SPADES)):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="STAYMAN_SHOW_MAJOR",
                    summary=f"{call} Stayman response showing 4+ {st_name}",
                    hcp_range=(15, 17),
                    suit_lens={st_idx: (4, 5)},
                    natural_suit=st_idx,
                )

        # Opener completing Jacoby Transfer
        t_suit = transfer_target_by_side.get(side)
        if t_suit is not None and seat == self.opening_seat and _is_suit_idx(st_idx) and st_idx == t_suit:
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="TRANSFER_ACCEPT",
                summary=f"Completing transfer to {call} (3+ {st_name} if super-accepted)",
                hcp_range=(15, 17),
                suit_lens={t_suit: (3, 5) if lvl == 3 else (2, 5)},
                agreed_suit=t_suit,
            )

        # --- Over Strong 2C opening ---
        if opening == Call(CallType.BID, 2, Strain.CLUBS):
            if is_responder_first and call == Call(CallType.BID, 2, Strain.DIAMONDS):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="RESP_2C_2D_WAITING",
                    summary="2D waiting response to strong 2C (artificial, GF)",
                    hcp_range=(0, 37),
                    forcing=FORCING_GAME,
                    is_artificial=True,
                )
            if is_responder_first:
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="RESP_2C_POSITIVE",
                    summary=f"Positive response {call} to strong 2C (8+ HCP, GF)",
                    hcp_range=(8, 37),
                    suit_lens=({st_idx: (5, 13)} if _is_suit_idx(st_idx) else {}),
                    forcing=FORCING_GAME,
                    natural_suit=(st_idx if _is_suit_idx(st_idx) else None),
                )
            if seat == self.opening_seat and call == Call(CallType.BID, 2, Strain.NT):
                sb.balanced = True
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="OPEN_REBID_2NT_AFTER_2C",
                    summary="2C - 2D - 2NT rebid (22-24 HCP, balanced)",
                    hcp_range=(22, 24),
                )

        # --- Responder's first call over 1-level suit opening ---
        if opening.level == 1 and _is_suit_idx(op_st) and is_responder_first:
            # Raising opener's suit (1M->2M/3M/4M, or 1m->2m/3m, including 1C-(X)-2C!)
            if _is_suit_idx(st_idx) and st_idx == op_st:
                is_maj = _is_major_idx(op_st)
                min_sup = 3 if is_maj else 4
                if lvl == 2:
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="SIMPLE_RAISE",
                        summary=f"Simple/competitive raise {call} (6-10 HCP, {min_sup}+ {st_name})",
                        hcp_range=(6, 10),
                        suit_lens={st_idx: (min_sup, 13)},
                        natural_suit=st_idx,
                        agreed_suit=st_idx,
                    )
                if lvl == 3:
                    lo_r, hi_r = (6, 9) if opp_intervened else (10, 12)
                    min_r = 4 if is_maj else 5
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="LIMIT_OR_PREEMPT_RAISE",
                        summary=f"Raise to {call} ({lo_r}-{hi_r} HCP, {min_r}+ {st_name})",
                        hcp_range=(lo_r, hi_r),
                        suit_lens={st_idx: (min_r, 13)},
                        natural_suit=st_idx,
                        agreed_suit=st_idx,
                    )
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="GAME_RAISE",
                    summary=f"Game raise {call} (5+ trump or opening values)",
                    hcp_range=(6, 16),
                    suit_lens={st_idx: (4 if is_maj else 5, 13)},
                    natural_suit=st_idx,
                    agreed_suit=st_idx,
                )

            # Jacoby 2NT over 1H/1S uncontested; Jordan 2NT if contested
            if lvl == 2 and st_idx == 4 and _is_major_idx(op_st):
                if opp_intervened:
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="JORDAN_2NT",
                        summary=f"Jordan 2NT limit+ raise of {opening} (10+ HCP, 4+ {SUIT_NAMES[op_st]})",
                        hcp_range=(10, 37),
                        suit_lens={op_st: (4, 13)},
                        forcing=FORCING_ONE_ROUND,
                        is_artificial=True,
                        agreed_suit=op_st,
                    )
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="JACOBY_2NT",
                    summary=f"Jacoby 2NT GF raise of {opening} (13+ HCP, 4+ {SUIT_NAMES[op_st]})",
                    hcp_range=(13, 37),
                    suit_lens={op_st: (4, 13)},
                    forcing=FORCING_GAME,
                    is_artificial=True,
                    agreed_suit=op_st,
                )

            # Weak jump shift by responder over opponent's Takeout X (e.g. 1H - X - 2S): NF, 0-7 HCP, 6+ suit
            if (
                opp_intervened
                and last_x_seat is not None
                and (last_x_seat.value % 2) == opp_side
                and lvl == 2
                and _is_suit_idx(st_idx)
                and st_idx > op_st
            ):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="RESP_WEAK_JUMP_OVER_X",
                    summary=f"Weak jump shift {call} over opp X (0-7 HCP, 6+ {st_name}, NF)",
                    hcp_range=(0, 7),
                    suit_lens={st_idx: (6, 13)},
                    forcing=FORCING_NONE,
                    natural_suit=st_idx,
                )

            # 1-level new suit response
            if lvl == 1 and _is_suit_idx(st_idx):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="RESP_1_OVER_1",
                    summary=f"1-over-1 response {call} (6+ HCP, 4+ {st_name}, 1RF)",
                    hcp_range=(6, 37),
                    suit_lens={st_idx: (4, 13)},
                    forcing=FORCING_ONE_ROUND,
                    natural_suit=st_idx,
                )

            # 2-over-1 new suit response (e.g. 1S-2D, 1H-2C, 1S-2H)
            if lvl == 2 and _is_suit_idx(st_idx) and st_idx < op_st:
                # Cuebid of opponent's natural suit = limit+ raise / GF probe
                if opp_intervened and st_idx in op_side.natural_suits:
                    agree = op_st if _is_major_idx(op_st) else None
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="RESP_CUEBID_OPP_SUIT",
                        summary=f"Cuebid {call} of opp suit (10+ HCP, forcing)",
                        hcp_range=(10, 37),
                        suit_lens=({op_st: (3, 13)} if agree is not None else {}),
                        forcing=FORCING_ONE_ROUND,
                        is_artificial=True,
                        agreed_suit=agree,
                    )
                if not opp_intervened and not sb.passed_hand:
                    min_21 = 5 if st_idx == 2 else 4
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="RESP_2_1_GF",
                        summary=f"2/1 GF response {call} (12+ HCP, {min_21}+ {st_name}, GF)",
                        hcp_range=(12, 37),
                        suit_lens={st_idx: (min_21, 13)},
                        forcing=FORCING_GAME,
                        natural_suit=st_idx,
                    )
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="RESP_2_LEVEL_CONSTRUCTIVE",
                    summary=f"Constructive/free 2-level response {call} (9+ HCP, 5+ {st_name})",
                    hcp_range=(9, 37),
                    suit_lens={st_idx: (5 if opp_intervened or sb.passed_hand else 4, 13)},
                    forcing=(FORCING_NONE if (opp_intervened or sb.passed_hand) else FORCING_ONE_ROUND),
                    natural_suit=st_idx,
                )

            # Jump over opponent suit or splinter/strong jump shift (lvl == 3 in unbid suit)
            if lvl >= 3 and _is_suit_idx(st_idx) and st_idx in op_side.natural_suits:
                agree = op_st if _is_major_idx(op_st) else None
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="RESP_CUEBID_OPP_SUIT",
                    summary=f"Cuebid {call} of opp suit (10+ HCP, forcing)",
                    hcp_range=(10, 37),
                    suit_lens=({op_st: (3, 13)} if agree is not None else {}),
                    forcing=FORCING_ONE_ROUND,
                    is_artificial=True,
                    agreed_suit=agree,
                )

            # Free competitive suit bid after opponent's 1NT overcall is NF (5-11 HCP, 5+ suit)
            if (
                opp_intervened
                and _is_suit_idx(st_idx)
                and last_bid == Call(CallType.BID, 1, Strain.NT)
            ):
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="RESP_COMP_OVER_1NT",
                    summary=f"Competitive suit bid {call} after opp 1NT overcall (5-11 HCP, 5+ {st_name}, NF)",
                    hcp_range=(5, 11),
                    suit_lens={st_idx: (5, 13)},
                    forcing=FORCING_NONE,
                    natural_suit=st_idx,
                )

            # 1NT / 2NT / 3NT responses over 1-level suit opening
            if st_idx == 4:
                opp_s = next(iter(op_side.natural_suits), None)
                if lvl == 1:
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="RESP_1NT",
                        summary="1NT response (6-10 HCP)",
                        hcp_range=(6, 10),
                        stopper_suit=(opp_s if opp_intervened else None),
                    )
                if lvl == 2:
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="RESP_2NT_INV",
                        summary="Natural invitational 2NT response (10-12 HCP)",
                        hcp_range=(10, 12),
                        stopper_suit=(opp_s if opp_intervened else None),
                    )
                if lvl == 3:
                    return BidMeaning(
                        idx=idx,
                        seat=seat,
                        call=call,
                        category="SIGN_OFF",
                        summary="Natural 3NT response (13-15 HCP)",
                        hcp_range=(13, 15),
                        stopper_suit=(opp_s if opp_intervened else None),
                    )

        # --- Later rebids by Opener / Responder ---
        # Raising partner's natural suit (agreement!)
        if _is_suit_idx(st_idx) and any(m.natural_suit == st_idx for m in pb.meanings) and not any(m.natural_suit == st_idx for m in sb.meanings):
            agree = st_idx
            min_s = 3 if (my_side.forcing_level == FORCING_GAME or _is_major_idx(st_idx)) else 4
            lo_r, hi_r = (0, 37)
            if seat == self.opening_seat:
                lo_r, hi_r = (16, 21) if lvl >= 3 else (11, 15)
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="RAISE_PARTNER_SUIT",
                summary=f"Raising partner's {st_name} to {call} (agreed fit)",
                hcp_range=(lo_r, hi_r),
                suit_lens={st_idx: (min_s, 13)},
                natural_suit=st_idx,
                agreed_suit=agree,
            )

        # Opener's simple (non-reverse, non-jump) 2-level new-suit rebid (e.g. 1D-1H-2C, 1H-1S-2D): NF
        if (
            seat == self.opening_seat
            and opening.level == 1
            and _is_suit_idx(op_st)
            and lvl == 2
            and _is_suit_idx(st_idx)
            and st_idx < op_st
            and my_side.forcing_level != FORCING_GAME
        ):
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="OPEN_REBID_NEW_SUIT",
                summary=f"Opener simple 2-level new-suit rebid {call} (11-17 HCP, 4+ {st_name}, NF)",
                hcp_range=(11, 17),
                suit_lens={st_idx: (4, 13)},
                forcing=FORCING_NONE,
                natural_suit=st_idx,
            )

        # Opener NT rebids
        if seat == self.opening_seat and st_idx == 4:
            opp_s = next(iter(op_side.natural_suits), None)
            if lvl == 1:
                sb.balanced = True
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="OPEN_REBID_1NT",
                    summary="Opener 1NT rebid (12-14 HCP, balanced)",
                    hcp_range=(12, 14),
                    stopper_suit=(opp_s if opp_intervened else None),
                )
            if lvl == 2:
                sb.balanced = True
                lo_r = 12 if my_side.forcing_level == FORCING_GAME else 18
                hi_r = 21 if my_side.forcing_level == FORCING_GAME else 19
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="OPEN_REBID_2NT",
                    summary=f"Opener 2NT rebid ({lo_r}-{hi_r} HCP, balanced)",
                    hcp_range=(lo_r, hi_r),
                    stopper_suit=(opp_s if opp_intervened else None),
                )
            if lvl == 3:
                return BidMeaning(
                    idx=idx,
                    seat=seat,
                    call=call,
                    category="SIGN_OFF",
                    summary="Opener 3NT rebid (balanced)",
                    hcp_range=(13, 21),
                    stopper_suit=(opp_s if opp_intervened else None),
                )

        # Rebid of own suit (6+ cards in non-GF, 5+ in GF)
        if _is_suit_idx(st_idx) and any(m.natural_suit == st_idx for m in sb.meanings):
            min_rebid_l = 6 if (seat == self.opening_seat and lvl == 2 and my_side.forcing_level != FORCING_GAME) else 5
            lo_r, hi_r = ((16, 21) if (seat == self.opening_seat and lvl >= 3 and my_side.forcing_level != FORCING_GAME) else (0, 37))
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="REBID_OWN_SUIT",
                summary=f"Rebidding own {st_name} ({min_rebid_l}+ {st_name})",
                hcp_range=(lo_r, hi_r),
                suit_lens={st_idx: (min_rebid_l, 13)},
                natural_suit=st_idx,
            )

        # NT rebid by responder / later seat
        if st_idx == 4:
            opp_s = next(iter(op_side.natural_suits), None)
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="NT_CONTINUATION",
                summary=f"NT continuation {call}" + (f" (stopper in {SUIT_NAMES[opp_s]})" if opp_s is not None and opp_intervened else ""),
                hcp_range=(0, 37),
                stopper_suit=(opp_s if opp_intervened else None),
            )

        # Cuebid of opponent natural suit later in auction
        if _is_suit_idx(st_idx) and opp_intervened and st_idx in op_side.natural_suits:
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="CUEBID_OPP_SUIT",
                summary=f"Cuebid {call} of opp suit (forcing/stopper ask)",
                hcp_range=(11, 37),
                forcing=FORCING_ONE_ROUND,
                is_artificial=True,
            )

        # Generic natural new suit continuation (control/second suit/4SF)
        if _is_suit_idx(st_idx):
            is_opener_non_reverse_2 = (
                seat == self.opening_seat
                and lvl == 2
                and _is_suit_idx(op_st)
                and st_idx < op_st
            )
            new_suit_forcing = (
                FORCING_ONE_ROUND
                if (
                    lvl >= 2
                    and not _is_game_bid(call)
                    and not sb.passed_hand
                    and not is_opener_non_reverse_2
                )
                else FORCING_NONE
            )
            return BidMeaning(
                idx=idx,
                seat=seat,
                call=call,
                category="NEW_SUIT_CONTINUATION",
                summary=f"New suit {call} ({4}+ {st_name})",
                hcp_range=(0, 37),
                suit_lens={st_idx: (4, 13)},
                natural_suit=st_idx,
                forcing=new_suit_forcing,
            )

        return BidMeaning(
            idx=idx,
            seat=seat,
            call=call,
            category="OTHER_BID",
            summary=f"Call {call}",
        )

    # ------------------------------------------------------------------
    # Query & Export Helpers
    # ------------------------------------------------------------------

    def for_seat(self, my_seat: Seat) -> Dict[str, Any]:
        """Return a structured view relative to `my_seat`, including both partner and opponents."""
        partner = my_seat.partner
        lho = Seat((my_seat.value + 1) % 4)
        rho = Seat((my_seat.value + 3) % 4)
        my_side_id = my_seat.value % 2
        opp_side_id = 1 - my_side_id
        my_side = self.sides[my_side_id]
        op_side = self.sides[opp_side_id]
        pb = self.seats[partner]
        lb = self.seats[lho]
        rb = self.seats[rho]

        # Combined fit check per suit: max(my + partner, ...) is left to caller with Hand,
        # here expose partner's known natural suits and stoppers.
        partner_natural_suits = {
            m.natural_suit for m in pb.meanings if m.natural_suit is not None
        }
        return {
            "me": self.seats[my_seat],
            "partner": pb,
            "lho": lb,
            "rho": rb,
            "my_side": my_side,
            "opp_side": op_side,
            "partner_hcp_min": pb.hcp_lo,
            "partner_hcp_max": pb.hcp_hi,
            "partner_natural_suits": partner_natural_suits,
            "our_forcing_level": my_side.forcing_level,
            "our_agreed_suit": my_side.agreed_suit,
            "opp_natural_suits": set(op_side.natural_suits),
            "opp_artificial_suits": set(op_side.artificial_suits),
            "opp_agreed_suit": op_side.agreed_suit,
            "opp_preempted": op_side.preempted,
            "opp_combined_hcp_min": lb.hcp_lo + rb.hcp_lo,
            "opp_combined_hcp_max": min(40, lb.hcp_hi + rb.hcp_hi),
            "opp_threat_level": op_side.threat_level(lb, rb),
            "four_nt_intent": self.four_nt_intent,
            "rkcb_interfered": self.rkcb_interfered,
            "rkcb_interference_call": self.rkcb_interference_call,
            "forcing_pass": detect_forcing_pass(
                self.history, my_seat, self.dealer
            ),
        }

    def to_seat_constraints(
        self,
        hcp_slack: int = 0,
        actor: Optional[Seat] = None,
        opp_hcp_slack: Optional[int] = None,
        opp_len_slack: int = 0,
    ) -> Dict[Seat, Dict[str, Any]]:
        """Export per-seat constraints compatible with `BayesianSingleDummyBidder._infer_seat_constraints`.

        When ``actor`` is provided, opponent seats (those not in ``{actor, actor.partner}``)
        use ``opp_hcp_slack`` (defaulting to ``hcp_slack``) and ``opp_len_slack`` to model
        asymmetric partner-vs-opponent trust (MicroBridge ``HandCondition.txt``).
        """
        out: Dict[Seat, Dict[str, Any]] = {}
        partner_side = {actor, actor.partner} if actor is not None else None
        for seat, sb in self.seats.items():
            is_opp = partner_side is not None and seat not in partner_side
            eff_hcp = (
                opp_hcp_slack
                if (is_opp and opp_hcp_slack is not None)
                else hcp_slack
            )
            eff_len = opp_len_slack if is_opp else 0
            lo = max(0, sb.hcp_lo - eff_hcp) if sb.hcp_lo > 0 else 0
            hi = min(37, sb.hcp_hi + eff_hcp) if sb.hcp_hi < 37 else 37
            if eff_len > 0:
                min_len = {
                    i: (max(0, v - eff_len) if v > 0 else 0)
                    for i, v in sb.min_len.items()
                }
                max_len = {
                    i: (min(13, v + eff_len) if v < 13 else 13)
                    for i, v in sb.max_len.items()
                }
            else:
                min_len = dict(sb.min_len)
                max_len = dict(sb.max_len)
            out[seat] = {
                "hcp_lo": lo,
                "hcp_hi": hi,
                "min_len": min_len,
                "max_len": max_len,
            }
        return out

    def explain_sequence(self) -> str:
        """Render a multi-line explanation of all bids and inferred 4-seat beliefs."""
        lines: List[str] = ["Auction Meaning Trace (Partnership + Opponents):"]
        if not self.sequence_log:
            lines.append("  (opening turn - no prior calls)")
        else:
            for m in self.sequence_log:
                lines.append("  " + m.format_line())
        lines.append("4-Seat Belief Summary:")
        for seat in (Seat.NORTH, Seat.EAST, Seat.SOUTH, Seat.WEST):
            sb = self.seats[seat]
            suit_reqs = [
                f"{SUIT_NAMES[i]}>={sb.min_len[i]}"
                for i in (3, 2, 1, 0)
                if sb.min_len[i] > 0
            ]
            stops = [SUIT_NAMES[i] for i in (3, 2, 1, 0) if sb.stopper_shown[i]]
            req_s = ",".join(suit_reqs) if suit_reqs else "any"
            stop_s = f" stop[{','.join(stops)}]" if stops else ""
            lines.append(
                f"  {seat} ({sb.role:<10}): HCP {sb.hcp_lo}..{sb.hcp_hi}, len[{req_s}]{stop_s}"
            )
        ns = self.sides[0]
        ew = self.sides[1]
        lines.append(
            f"Side State: NS(force={ns.forcing_level}, agree={STRAIN_NAMES.get(ns.agreed_suit, 'NONE') if ns.agreed_suit is not None else 'NONE'}, nat={sorted(SUIT_NAMES[s] for s in ns.natural_suits)}) | "
            f"EW(force={ew.forcing_level}, agree={STRAIN_NAMES.get(ew.agreed_suit, 'NONE') if ew.agreed_suit is not None else 'NONE'}, nat={sorted(SUIT_NAMES[s] for s in ew.natural_suits)}, preempt={ew.preempted})"
        )
        return "\n".join(lines)
