"""Explainable Belief-State Decision Layer (`BeliefStateBidder`, Option 2).

Combines the sequential 4-seat `AuctionBeliefState` (tracking both partnership
and opponent bid meanings) with a base `DiffDSLNet` / `DecisionNet` fallback.
Every bid emits a structured `BeliefBidExplanation` with:
  1. Step-by-step interpreted auction trace (both sides),
  2. Inferred 4-seat HCP / suit-length / stopper / forcing summary,
  3. Exact fired rule ID and quantitative/symbolic rationale.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from bid.belief_modules import (
    decide_1suit_system,
    decide_brill_mimic,
    decide_comp_entry,
    decide_control_cuebid,
    decide_direct_comp,
    decide_nt_system,
    decide_opening,
    decide_opener_rebid_game,
    decide_prefix_rules,
    decide_quantitative_4nt,
    decide_resp1_no_pass,
    decide_slam_corridor,
    decide_slam_rkcb,
    decide_slam_veto,
    decide_strong_2c,
    decide_suit_1_response,
)
from bid.belief_state import (
    AuctionBeliefState,
    FORCING_GAME,
    FORCING_ONE_ROUND,
    STRAIN_NAMES,
    SUIT_NAMES,
)
from bid.decision_net import DecisionNet
from bid.diff_dsl_net import BidExplanation, DiffDSLNet
from bid.eval_vs_dds import load_decision_net_dsl, parse_call
from bid.tree_dsl import TreeDSL, load_tree_dsl
from bid.features import BridgeFeatures
from bid.models import (
    Call,
    CallType,
    Hand,
    Seat,
    Strain,
    Suit,
    auction_legality_flags,
    is_call_legal,
)
from bid.scoring import Vulnerability

_STOPPER_KEYS = ("c_stopper", "d_stopper", "h_stopper", "s_stopper")
_NON_CONSTRUCTIVE_CATEGORIES = {
    "WEAK_TWO_OPEN",
    "PREEMPT_OPEN",
    "WEAK_JUMP_OVERCALL",
    "FORCED_X_ADVANCE",
    "RESP_WEAK_JUMP_OVER_X",
}


def _default_dsl_path() -> str:
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(repo_root, "system", "brill_jps_diff.tdsl")


@dataclass
class BeliefBidExplanation:
    """Human- and machine-verifiable explanation for a `BeliefStateBidder` call."""

    call: Call
    call_str: str
    source: str
    rule_id: str
    reason: str
    belief_state: AuctionBeliefState
    fallback_explanation: Optional[BidExplanation] = None

    def to_trace(self) -> str:
        """Render the complete auction interpretation, 4-seat beliefs, and rule rationale."""
        lines = [self.belief_state.explain_sequence()]
        lines.append(f"Decision [{self.source}] {self.rule_id} -> BID {self.call_str}")
        lines.append(f"Reason: {self.reason}")
        if self.fallback_explanation is not None:
            lines.append(f"Base DSL: {self.fallback_explanation.to_cot_str()}")
        return "\n".join(lines)


class BeliefStateBidder:
    """Explainable symbolic bidder driven by `AuctionBeliefState` + `DiffDSLNet`."""

    DEFAULT_RULE_FLAGS: Dict[str, bool] = {
        "forcing_guard": True,
        "comp_raise": True,
        "strain_stopper": True,
        "double_handling": True,
        "core_openings": True,
        "core_nt_system": True,
        "core_1suit_system": False,
        "core_suit_1_resp": False,
        "core_strong_2c": True,
        "core_slam_rkcb": False,
        "core_quantitative_4nt": False,
        "core_control_cuebid": False,
        "core_slam_corridor": False,
        "core_resp1_no_pass": False,
        "core_comp_entry": False,
        "core_opener_rebid_game": False,
        "core_direct_comp": False,
        "slam_veto": True,
        "later_round_guard": True,
        "core_prefix_rules": False,
        "brill_mimic_targeted": False,
    }

    def __init__(
        self,
        dsl_or_net: Optional[Union[str, DecisionNet, DiffDSLNet, TreeDSL]] = None,
        weights_path: Optional[str] = None,
        device: str = "cpu",
        rule_flags: Optional[Dict[str, bool]] = None,
        name: str = "belief_state_bidder",
        fallback_bidder: Optional[Any] = None,
    ):
        path_or_net = dsl_or_net or _default_dsl_path()
        self.tree_dsl: Optional[TreeDSL] = None
        if isinstance(path_or_net, TreeDSL) or (
            isinstance(path_or_net, str) and path_or_net.lower().endswith(".tdsl")
        ):
            self.tree_dsl = (
                path_or_net
                if isinstance(path_or_net, TreeDSL)
                else load_tree_dsl(path_or_net)
            )
            self.decision_net = self.tree_dsl.fallback_net
            self.diff_net = (
                DiffDSLNet(self.decision_net, device=device)
                if self.decision_net is not None
                else None
            )
        elif isinstance(path_or_net, DiffDSLNet):
            self.diff_net = path_or_net
            self.decision_net = path_or_net.to_decision_net()
        elif isinstance(path_or_net, DecisionNet):
            self.decision_net = path_or_net
            self.diff_net = DiffDSLNet(path_or_net, device=device)
        else:
            self.decision_net = load_decision_net_dsl(path_or_net)
            self.diff_net = DiffDSLNet(self.decision_net, device=device)

        if weights_path and self.diff_net is not None:
            self.diff_net.load_weights_if_available(weights_path)

        self.name = name
        self.rule_flags: Dict[str, bool] = dict(self.DEFAULT_RULE_FLAGS)
        if rule_flags:
            self.rule_flags.update(rule_flags)
        self.fallback_bidder: Optional[Any] = fallback_bidder
        self.fallback_bid_count: int = 0
        self.last_explanation: Optional[BeliefBidExplanation] = None

    @staticmethod
    def _hand_stopper(hand_feats: Dict[str, Any], suit_idx: int) -> bool:
        return int(hand_feats.get(_STOPPER_KEYS[suit_idx], 0)) > 0

    @staticmethod
    def _is_legal(
        call: Call,
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
    ) -> bool:
        return is_call_legal(call, last_bid, x_ok, xx_ok)

    @staticmethod
    def _cheapest_legal_bid_in_strain(
        strain: Strain,
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
        max_level: int = 4,
    ) -> Optional[Call]:
        for lvl in range(1, max_level + 1):
            c = Call(CallType.BID, lvl, strain)
            if is_call_legal(c, last_bid, x_ok, xx_ok):
                return c
        return None

    def _choose_forcing_continuation(
        self,
        hand: Hand,
        hand_feats: Dict[str, Any],
        view: Dict[str, Any],
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
    ) -> Optional[Tuple[Call, str, str]]:
        """Pick a natural forcing continuation when `forcing_guard` prevents an illegal/premature PASS."""
        partner = view["partner"]
        my_side = view["my_side"]
        opp_nat = view["opp_natural_suits"]
        comb_lo = int(hand.hcp) + int(partner.hcp_lo)

        # 0. Michaels preference when partner made a Michaels cuebid
        p_mich = [m for m in partner.meanings if m.category == "MICHAELS"]
        if p_mich:
            m_call = p_mich[0].call
            op_st = int(m_call.strain.value) if m_call.strain is not None else -1
            if op_st in (0, 1):
                m_cands = [max((3, 2), key=lambda si: (hand.length(Suit(si)), si))]
            elif op_st == 2:
                m_cands = [3]
            elif op_st == 3:
                m_cands = [2]
            else:
                m_cands = []
            for m in m_cands:
                if hand.length(Suit(m)) >= 2:
                    c = self._cheapest_legal_bid_in_strain(Strain(m), last_bid, x_ok, xx_ok, max_level=4)
                    if c is not None:
                        return (
                            c,
                            "BS_FORCING_GUARD",
                            f"Side is in {my_side.forcing_level}; preferring Michaels major {SUIT_NAMES[m]} ({hand.length(Suit(m))} cards)",
                        )

        # 1. Support agreed suit or partner's natural major with 3+ cards
        cand_majors: List[int] = []
        if my_side.agreed_suit in (2, 3):
            cand_majors.append(int(my_side.agreed_suit))
        for m in (3, 2):
            if m in view["partner_natural_suits"] and m not in cand_majors:
                cand_majors.append(m)

        for m in cand_majors:
            if hand.length(Suit(m)) >= 3:
                c = self._cheapest_legal_bid_in_strain(Strain(m), last_bid, x_ok, xx_ok, max_level=4)
                if c is not None:
                    return (
                        c,
                        "BS_FORCING_GUARD",
                        f"Side is in {my_side.forcing_level}; supporting partner's {SUIT_NAMES[m]} with {hand.length(Suit(m))} cards",
                    )

        # 2. Balanced hand with opponent suits stopped -> cheapest NT up to 3NT
        all_stopped = all(
            self._hand_stopper(hand_feats, s) or partner.stopper_shown[s]
            for s in opp_nat
        )
        if all_stopped and hand_feats.get("is_semi_balanced", False):
            max_nt = 3 if comb_lo >= 25 or my_side.forcing_level == FORCING_GAME else 2
            c = self._cheapest_legal_bid_in_strain(Strain.NT, last_bid, x_ok, xx_ok, max_level=max_nt)
            if c is not None:
                return (
                    c,
                    "BS_FORCING_GUARD",
                    f"Side is in {my_side.forcing_level}; bidding {c} balanced with opp suits stopped",
                )

        # 3. Longest biddable suit (length >= 5, then >= 4) up to game
        suits_by_len = sorted((0, 1, 2, 3), key=lambda s: (hand.length(Suit(s)), s), reverse=True)
        for min_l in (5, 4, 3):
            for s in suits_by_len:
                if hand.length(Suit(s)) < min_l:
                    continue
                if s in opp_nat and s not in view["partner_natural_suits"]:
                    continue
                c = self._cheapest_legal_bid_in_strain(Strain(s), last_bid, x_ok, xx_ok, max_level=4)
                if c is not None:
                    return (
                        c,
                        "BS_FORCING_GUARD",
                        f"Side is in {my_side.forcing_level}; showing/rebidding {hand.length(Suit(s))}-card {SUIT_NAMES[s]}",
                    )

        # 4. Fallback cheapest legal suit or NT up to 4NT
        for st in (Strain.NT, Strain.CLUBS, Strain.DIAMONDS, Strain.HEARTS, Strain.SPADES):
            c = self._cheapest_legal_bid_in_strain(st, last_bid, x_ok, xx_ok, max_level=4)
            if c is not None:
                return (
                    c,
                    "BS_FORCING_GUARD",
                    f"Side is in {my_side.forcing_level}; keeping auction open with {c}",
                )
        return None

    def _check_comp_raise(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat,
        state: AuctionBeliefState,
        view: Dict[str, Any],
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
    ) -> Optional[Tuple[Call, str, str]]:
        """Raise partner's natural 5+ major in contested auctions instead of passing."""
        if last_bid is None:
            return None
        partner = view["partner"]
        me = view["me"]
        opp_side = view["opp_side"]
        my_ns = my_seat.value % 2
        opp_acted = (
            opp_side.bid_count > 0
            or (state.last_double_seat is not None and (state.last_double_seat.value % 2) != my_ns)
        )
        if not opp_acted:
            return None

        # Only trigger if partner actually bid a constructive 5+ natural major and I haven't supported yet
        nat_majors = [
            m.natural_suit
            for m in partner.meanings
            if m.natural_suit in (2, 3)
            and m.category not in _NON_CONSTRUCTIVE_CATEGORIES
            and partner.min_len[m.natural_suit] >= 5
        ]
        if not nat_majors:
            return None
        # Check if I already raised/bid partner's suit
        already_bid_suit = any(m.natural_suit in nat_majors or m.agreed_suit in nat_majors for m in me.meanings)
        if already_bid_suit:
            return None

        # Prefer highest-priority natural major (spades over hearts if both)
        for m_idx in sorted(set(nat_majors), reverse=True):
            my_len = hand.length(Suit(m_idx))
            if my_len < 3:
                continue
            if (
                partner.role in ("OVERCALLER", "BALANCER")
                and opp_side.bid_count >= 2
                and not opp_side.preempted
                and int(view.get("opp_combined_hcp_min", 0)) >= 17
                and my_len < 4
            ):
                continue
            comb_lo = int(hand.hcp) + int(partner.hcp_lo)
            fit_len = my_len + int(partner.min_len[m_idx])
            m_strain = Strain(m_idx)
            rule_tag = "BS_ADVANCER_RAISE" if partner.role in ("OVERCALLER", "BALANCER") else "BS_COMP_RAISE"

            c2 = Call(CallType.BID, 2, m_strain)
            if self._is_legal(c2, last_bid, x_ok, xx_ok) and (hand.hcp >= 6 or (my_len >= 4 and hand.total_points >= 6)):
                return (
                    c2,
                    rule_tag,
                    f"Competitive support: {my_len} cards in partner's natural {SUIT_NAMES[m_idx]} ({fit_len}+ fit, {hand.hcp} HCP)",
                )

            c3 = Call(CallType.BID, 3, m_strain)
            if self._is_legal(c3, last_bid, x_ok, xx_ok) and (
                (my_len >= 4 and hand.total_points >= 7)
                or (my_len >= 3 and hand.hcp >= 10)
            ):
                return (
                    c3,
                    rule_tag,
                    f"LoTT/invitational 3-level raise of partner's {SUIT_NAMES[m_idx]} ({my_len} trumps, {fit_len}+ fit, comb>={comb_lo})",
                )

            c4 = Call(CallType.BID, 4, m_strain)
            if self._is_legal(c4, last_bid, x_ok, xx_ok) and comb_lo >= 23 and (my_len >= 4 or hand.total_points >= 11):
                return (
                    c4,
                    rule_tag,
                    f"Competitive 4{SUIT_NAMES[m_idx]} game raise ({fit_len}+ fit, comb_hcp>={comb_lo})",
                )
        return None

    def _check_strain_stopper(
        self,
        base_call: Call,
        hand: Hand,
        hand_feats: Dict[str, Any],
        view: Dict[str, Any],
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
    ) -> Optional[Tuple[Call, str, str]]:
        """Correct unstopped 3NT bids or pull unbalanced 3NT into an 8+ major fit."""
        if base_call != Call(CallType.BID, 3, Strain.NT):
            return None

        partner = view["partner"]
        my_side = view["my_side"]
        opp_nat = sorted(view["opp_natural_suits"])
        comb_lo = int(hand.hcp) + int(partner.hcp_lo)

        unstopped_opp = [
            s
            for s in opp_nat
            if (not self._hand_stopper(hand_feats, s)) and (not partner.stopper_shown[s])
        ]

        # Find best 8+ major fit
        best_major: Optional[int] = None
        for m_idx in (3, 2):
            fit_len = hand.length(Suit(m_idx)) + int(partner.min_len[m_idx])
            if my_side.agreed_suit == m_idx or (fit_len >= 8 and partner.min_len[m_idx] >= 4):
                c4m = Call(CallType.BID, 4, Strain(m_idx))
                if self._is_legal(c4m, last_bid, x_ok, xx_ok):
                    best_major = m_idx
                    break

        if unstopped_opp:
            opp_str = ",".join(SUIT_NAMES[s] for s in unstopped_opp)
            if best_major is not None:
                c4m = Call(CallType.BID, 4, Strain(best_major))
                return (
                    c4m,
                    "BS_STOPPER_AVOID_3NT",
                    f"Opp showed natural {opp_str} with no stopper shown by either partner; choosing 4{SUIT_NAMES[best_major]} major fit",
                )
            for m_idx in (1, 0):
                fit_len = hand.length(Suit(m_idx)) + int(partner.min_len[m_idx])
                if (my_side.agreed_suit == m_idx or fit_len >= 9) and comb_lo >= 25:
                    c5m = Call(CallType.BID, 5, Strain(m_idx))
                    if self._is_legal(c5m, last_bid, x_ok, xx_ok):
                        return (
                            c5m,
                            "BS_STOPPER_AVOID_3NT",
                            f"Opp showed natural {opp_str} unstopped; choosing 5{SUIT_NAMES[m_idx]} ({fit_len}+ minor fit)",
                        )
            # Cuebid opponent's suit at 3-level to ask partner for a stopper (if below 3NT)
            for s in unstopped_opp:
                cue = Call(CallType.BID, 3, Strain(s))
                if self._is_legal(cue, last_bid, x_ok, xx_ok) and (last_bid is None or last_bid.level <= 2):
                    return (
                        cue,
                        "BS_STOPPER_AVOID_3NT",
                        f"Opp showed natural {SUIT_NAMES[s]} unstopped by us; cuebidding {cue} instead of unstopped 3NT",
                    )

        # Pull unbalanced 3NT into an 8+ major fit (or 4NT RKCB when slam-worthy)
        if best_major is not None and (hand_feats.get("has_singleton") or hand_feats.get("has_void") or hand.length(Suit(best_major)) >= 5):
            if comb_lo >= 29 and int(hand.controls) >= 5:
                c4nt = Call(CallType.BID, 4, Strain.NT)
                if self._is_legal(c4nt, last_bid, x_ok, xx_ok):
                    return (
                        c4nt,
                        "BS_STRAIN_SLAM_4NT",
                        f"Slam-try 4NT with {SUIT_NAMES[best_major]} fit (comb_lo>={comb_lo}, ctrl={hand.controls}) instead of 3NT",
                    )
            c4m = Call(CallType.BID, 4, Strain(best_major))
            fit_len = hand.length(Suit(best_major)) + int(partner.min_len[best_major])
            return (
                c4m,
                "BS_STRAIN_MAJOR_FIT",
                f"Unbalanced hand with {fit_len}+ {SUIT_NAMES[best_major]} fit; preferring 4{SUIT_NAMES[best_major]} over 3NT",
            )
        return None

    def _check_double_handling(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat,
        state: AuctionBeliefState,
        view: Dict[str, Any],
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
    ) -> Optional[Tuple[Call, str, str]]:
        """Handle Power X over opponent preempts and Negative X in responder seat."""
        x_call = Call(CallType.DOUBLE)
        if not self._is_legal(x_call, last_bid, x_ok, xx_ok) or last_bid is None:
            return None

        my_side = view["my_side"]
        opp_side = view["opp_side"]
        me = view["me"]

        # 1. Power / Takeout X over opponent preempt
        if view["opp_preempted"] and my_side.bid_count == 0 and last_bid.level <= 4:
            opp_s = opp_side.last_natural_suit
            opp_len = hand.length(Suit(opp_s)) if opp_s is not None else 3
            unbid_majors = [m for m in (2, 3) if m != opp_s]
            min_unbid_maj = min((hand.length(Suit(m)) for m in unbid_majors), default=0)
            if opp_len <= 2 and (
                (hand.hcp >= 16 and hand.controls >= 4)
                or (hand.hcp >= 13 and min_unbid_maj >= 3)
            ):
                return (
                    x_call,
                    "BS_PREEMPT_POWER_X",
                    f"Takeout/Power X over opponent preempt {last_bid} ({hand.hcp} HCP, {opp_len} cards in opp suit)",
                )

        # 2. Negative X by responder over 1m - (1H/1S/2C/2D) or 1H - (1S)
        opening = state.opening_bid
        if (
            opening is not None
            and state.opening_seat == my_seat.partner
            and opening.level == 1
            and opening.strain in (Strain.CLUBS, Strain.DIAMONDS, Strain.HEARTS)
            and my_side.bid_count == 1
            and len(me.meanings) == 0
            and last_bid.level <= 2
            and last_bid.strain is not None
            and last_bid.strain != Strain.NT
        ):
            opp_st = int(last_bid.strain.value)
            op_st = int(opening.strain.value)
            unbid_majors = [m for m in (2, 3) if m != op_st and m != opp_st]
            need_hcp = 7 if last_bid.level == 1 else 9
            if unbid_majors and hand.hcp >= need_hcp:
                has_4_unbid_maj = any(hand.length(Suit(m)) >= 4 for m in unbid_majors)
                if len(unbid_majors) == 2:
                    has_4_unbid_maj = (hand.length(Suit.HEARTS) >= 4 and hand.length(Suit.SPADES) >= 4)
                if has_4_unbid_maj:
                    maj_names = "/".join(SUIT_NAMES[m] for m in unbid_majors)
                    return (
                        x_call,
                        "BS_NEG_DOUBLE",
                        f"Negative X over {opening}-({last_bid}) with {hand.hcp} HCP and 4+ in unbid major ({maj_names})",
                    )
        return None

    def _check_later_round_guard(
        self,
        base_call: Call,
        base_rule_id: str,
        base_priority: float,
        hand: Hand,
        hand_feats: Dict[str, Any],
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        state: AuctionBeliefState,
        view: Dict[str, Any],
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
    ) -> Optional[Tuple[Call, str, str]]:
        """Guard weak low-priority later-round DSL bids and strong balanced TKO X rebids."""
        partner = view["partner"]
        me = view["me"]
        opp_side = view["opp_side"]
        my_ns = my_seat.value % 2
        opp_acted = (
            opp_side.bid_count > 0
            or (state.last_double_seat is not None and (state.last_double_seat.value % 2) != my_ns)
        )

        # A. Strong balanced 1NT rebid (18-20 HCP) after Takeout X and 1-level response
        if (
            base_call.type == CallType.BID
            and base_call.level == 1
            and base_call.strain != Strain.NT
            and 18 <= hand.hcp <= 20
            and hand_feats.get("is_balanced", False)
            and len(me.meanings) == 1
            and me.meanings[0].category == "TAKEOUT_X"
            and partner.meanings
            and partner.meanings[-1].call.type == CallType.BID
            and partner.meanings[-1].call.level == 1
            and partner.meanings[-1].natural_suit is not None
            and opp_side.last_natural_suit is not None
        ):
            opp_suit = int(opp_side.last_natural_suit)
            partner_suit = int(partner.meanings[-1].natural_suit)
            c1nt = Call(CallType.BID, 1, Strain.NT)
            if (
                self._hand_stopper(hand_feats, opp_suit)
                and hand.length(Suit(partner_suit)) < 4
                and self._is_legal(c1nt, last_bid, x_ok, xx_ok)
            ):
                return (
                    c1nt,
                    "BS_TKO_STRONG_1NT_REBID",
                    f"1NT rebid after takeout X ({hand.hcp} HCP balanced, {SUIT_NAMES[opp_suit]} stopped, {hand.length(Suit(partner_suit))}-card {SUIT_NAMES[partner_suit]})",
                )

        # B. Low-priority BD_later_* sanity vetoes
        if not (base_rule_id.startswith("BD_later_") or base_priority <= 15.0):
            return None
        if base_call.type != CallType.BID or base_call.strain is None:
            return None

        first_p = next(
            (c for i, c in enumerate(history) if Seat((dealer.value + i) % 4) == my_seat.partner),
            None,
        )
        partner_passed = (
            (first_p is not None and first_p.type == CallType.PASS)
            or int(partner.hcp_hi) <= 11
        )
        partner_max = min(int(partner.hcp_hi), 11) if partner_passed else int(partner.hcp_hi)
        comb_max = int(hand.hcp) + partner_max

        if base_call == Call(CallType.BID, 3, Strain.NT) and comb_max < 24 and hand.hcp < 17:
            return (
                Call(CallType.PASS),
                "BS_LATER_3NT_VETO",
                f"Vetoing {base_rule_id or 'low-priority'} 3NT with comb_max={comb_max} < 24 (HCP={hand.hcp}, partner<={partner_max})",
            )

        if base_call == Call(CallType.BID, 2, Strain.NT) and opp_acted and hand.hcp < 11 and comb_max < 23:
            return (
                Call(CallType.PASS),
                "BS_LATER_2NT_VETO",
                f"Vetoing {base_rule_id or 'low-priority'} 2NT in competition with {hand.hcp} HCP, comb_max={comb_max} < 23",
            )

        opp_opened_suit = any(
            Seat((dealer.value + i) % 4).value % 2 != my_ns
            and c.type == CallType.BID
            and c.level == 1
            and c.strain == base_call.strain
            for i, c in enumerate(history)
        )
        if (
            base_call.level == 2
            and base_call.strain != Strain.NT
            and opp_acted
            and hand.hcp <= 11
            and partner_passed
            and (int(base_call.strain.value) in view["opp_natural_suits"] or opp_opened_suit)
        ):
            return (
                Call(CallType.PASS),
                "BS_LATER_OPP_SUIT_VETO",
                f"Vetoing {base_rule_id or 'low-priority'} 2{STRAIN_NAMES[int(base_call.strain.value)]} into opp suit with {hand.hcp} HCP and passed partner",
            )

        return None

    def _apply_belief_rules(
        self,
        hand: Hand,
        hand_feats: Dict[str, Any],
        state: AuctionBeliefState,
        view: Dict[str, Any],
        hist_list: List[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
        base_call: Call,
        base_rule_id: str = "",
        base_priority: float = 100.0,
    ) -> Optional[Tuple[Call, str, str]]:
        """Run toggleable belief-state subtrees and guards before DSL fallback."""
        core_res: Optional[Tuple[Call, str, str]] = None
        if self.rule_flags.get("core_openings", False):
            core_res = decide_opening(hand, hand_feats, hist_list, my_seat, dealer, vuln, last_bid, x_ok, xx_ok)
        if core_res is None and self.rule_flags.get("core_nt_system", False):
            core_res = decide_nt_system(hand, hand_feats, state, view, hist_list, my_seat, last_bid, x_ok, xx_ok)
        if core_res is None and self.rule_flags.get("core_strong_2c", False):
            core_res = decide_strong_2c(hand, hand_feats, state, view, hist_list, my_seat, last_bid, x_ok, xx_ok)
        if core_res is None and self.rule_flags.get("core_1suit_system", False):
            core_res = decide_1suit_system(hand, hand_feats, state, view, hist_list, my_seat, last_bid, x_ok, xx_ok)
        if core_res is None and self.rule_flags.get("core_direct_comp", False):
            core_res = decide_direct_comp(hand, hand_feats, state, view, hist_list, my_seat, dealer, vuln, last_bid, x_ok, xx_ok)
        if core_res is None and self.rule_flags.get("core_suit_1_resp", False):
            core_res = decide_suit_1_response(hand, hand_feats, state, view, hist_list, my_seat, last_bid, x_ok, xx_ok)
        if core_res is None and self.rule_flags.get("core_slam_rkcb", False):
            core_res = decide_slam_rkcb(hand, hand_feats, state, view, hist_list, my_seat, dealer, last_bid, x_ok, xx_ok, base_call)
        if core_res is None and self.rule_flags.get("core_quantitative_4nt", False):
            core_res = decide_quantitative_4nt(hand, hand_feats, state, view, hist_list, my_seat, dealer, last_bid, x_ok, xx_ok, base_call)
        if core_res is None and self.rule_flags.get("core_control_cuebid", False):
            core_res = decide_control_cuebid(hand, hand_feats, state, view, hist_list, my_seat, dealer, last_bid, x_ok, xx_ok, base_call)
        if core_res is None and self.rule_flags.get("core_slam_corridor", False):
            core_res = decide_slam_corridor(hand, hand_feats, state, view, hist_list, my_seat, dealer, last_bid, x_ok, xx_ok, base_call)
        if core_res is None and self.rule_flags.get("core_resp1_no_pass", False):
            core_res = decide_resp1_no_pass(hand, hand_feats, state, view, hist_list, my_seat, last_bid, x_ok, xx_ok, base_call)
        if core_res is None and self.rule_flags.get("core_comp_entry", False):
            core_res = decide_comp_entry(hand, hand_feats, state, view, hist_list, my_seat, dealer, last_bid, x_ok, xx_ok, base_call)
        if core_res is None and self.rule_flags.get("core_opener_rebid_game", False):
            core_res = decide_opener_rebid_game(hand, hand_feats, state, view, hist_list, my_seat, last_bid, x_ok, xx_ok, base_call)
        if core_res is None and self.rule_flags.get("slam_veto", False):
            core_res = decide_slam_veto(hand, hand_feats, state, view, hist_list, my_seat, dealer, last_bid, x_ok, xx_ok, base_call)
        if core_res is None and self.rule_flags.get("core_prefix_rules", False):
            core_res = decide_prefix_rules(hand, hand_feats, state, view, hist_list, my_seat, vuln, last_bid, x_ok, xx_ok)
        if core_res is None and self.rule_flags.get("brill_mimic_targeted", False):
            core_res = decide_brill_mimic(hand, hand_feats, state, view, hist_list, my_seat, dealer, vuln, last_bid, x_ok, xx_ok, base_call)
        if core_res is not None:
            return core_res

        # 1. Forcing guard: never pass below game in an active forcing sequence
        if self.rule_flags.get("forcing_guard", True) and base_call.type == CallType.PASS:
            my_side = view["my_side"]
            last_bid_by_partner = False
            for idx in range(len(hist_list) - 1, -1, -1):
                if hist_list[idx].type == CallType.BID:
                    last_bid_by_partner = (Seat((dealer.value + idx) % 4) == my_seat.partner)
                    break
            in_active_force = (
                my_side.forcing_level == FORCING_GAME
                or (my_side.forcing_level == FORCING_ONE_ROUND and last_bid_by_partner)
            )
            if in_active_force and (last_bid is None or last_bid.level <= 4):
                res = self._choose_forcing_continuation(hand, hand_feats, view, last_bid, x_ok, xx_ok)
                if res is not None:
                    return res

        # 2. Strain & stopper guard: avoid unstopped 3NT or unbalanced 3NT with 8+ major fit
        if self.rule_flags.get("strain_stopper", True) and base_call.type == CallType.BID:
            res = self._check_strain_stopper(base_call, hand, hand_feats, view, last_bid, x_ok, xx_ok)
            if res is not None:
                return res

        # 3. Competitive raise & advancer support when base DSL passes
        if self.rule_flags.get("comp_raise", True) and base_call.type == CallType.PASS:
            res = self._check_comp_raise(hand, hist_list, my_seat, state, view, last_bid, x_ok, xx_ok)
            if res is not None:
                return res

        # 4. Preempt power X & Negative X when base DSL passes
        if self.rule_flags.get("double_handling", True) and base_call.type == CallType.PASS:
            res = self._check_double_handling(hand, hist_list, my_seat, state, view, last_bid, x_ok, xx_ok)
            if res is not None:
                return res

        # 5. Later-round sanity guard for weak BD_later_* fallbacks & TKO balanced rebids
        if self.rule_flags.get("later_round_guard", True):
            res = self._check_later_round_guard(
                base_call, base_rule_id, base_priority, hand, hand_feats, hist_list,
                my_seat, dealer, state, view, last_bid, x_ok, xx_ok,
            )
            if res is not None:
                return res

        return None

    def choose_call_fast(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
        base_call: Call,
    ) -> Call:
        """Fast rollout entry point that skips `self.diff_net.explain_hand`."""
        hist_list = list(history)
        last_bid, x_ok, xx_ok = auction_legality_flags(hist_list, my_seat, dealer)
        safe_base = base_call if self._is_legal(base_call, last_bid, x_ok, xx_ok) else Call(CallType.PASS)
        state = AuctionBeliefState.from_auction(hist_list, dealer=dealer, vuln=vuln)
        view = state.for_seat(my_seat)
        hand_feats = BridgeFeatures.extract_hand_features(hand)
        res = self._apply_belief_rules(
            hand, hand_feats, state, view, hist_list, my_seat, dealer, vuln, last_bid, x_ok, xx_ok, safe_base
        )
        return res[0] if res is not None else safe_base

    def _call_fallback_bidder(
        self,
        hand: Hand,
        hist_list: List[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
    ) -> Optional[Call]:
        if self.fallback_bidder is None:
            return None
        fb = self.fallback_bidder
        fb_call: Optional[Call] = None
        if hasattr(fb, "best_call"):
            fb_call = fb.best_call(hand, hist_list, my_seat, dealer, vuln)
        elif hasattr(fb, "best_action"):
            fb_call = fb.best_action(hand, hist_list, my_seat, dealer, vuln)
        elif hasattr(fb, "actions"):
            cands = fb.actions(hand, hist_list, my_seat, dealer, vuln)
            if cands:
                fb_call = cands[0]
        elif hasattr(fb, "choose_call"):
            res = fb.choose_call(hand, hist_list, my_seat, dealer, vuln)
            fb_call = res[0] if isinstance(res, tuple) else res
        if fb_call is None or not self._is_legal(fb_call, last_bid, x_ok, xx_ok):
            return Call(CallType.PASS)
        return fb_call

    def choose_call(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> Tuple[Call, BeliefBidExplanation]:
        """Choose an explainable bridge call using `AuctionBeliefState` + base `DiffDSLNet`."""
        hist_list = list(history)
        state = AuctionBeliefState.from_auction(hist_list, dealer=dealer, vuln=vuln)
        view = state.for_seat(my_seat)
        hand_feats = BridgeFeatures.extract_hand_features(hand)
        last_bid, x_ok, xx_ok = auction_legality_flags(hist_list, my_seat, dealer)

        base_exp = (
            self.tree_dsl.explain_hand(hand, hist_list, my_seat, dealer, vuln)
            if self.tree_dsl is not None
            else self.diff_net.explain_hand(hand, hist_list, my_seat, dealer, vuln)
        )
        tdsl_unmatched = (self.tree_dsl is not None and bool(base_exp.is_fallback))
        used_hybrid_fallback = False
        if tdsl_unmatched and self.fallback_bidder is not None:
            fb_call = self._call_fallback_bidder(
                hand, hist_list, my_seat, dealer, vuln, last_bid, x_ok, xx_ok
            )
            if fb_call is not None:
                base_call = fb_call
                rule_id_for_guards = "HYB_FALLBACK"
                rule_pri_for_guards = 10.0
                used_hybrid_fallback = True
            else:
                base_call = parse_call(base_exp.call_str)
                rule_id_for_guards = base_exp.rule_id
                rule_pri_for_guards = float(getattr(base_exp, "priority", 100.0))
        else:
            base_call = parse_call(base_exp.call_str)
            rule_id_for_guards = base_exp.rule_id
            rule_pri_for_guards = float(getattr(base_exp, "priority", 100.0))

        if not self._is_legal(base_call, last_bid, x_ok, xx_ok):
            base_call = Call(CallType.PASS)

        res = self._apply_belief_rules(
            hand, hand_feats, state, view, hist_list, my_seat, dealer, vuln, last_bid, x_ok, xx_ok, base_call,
            base_rule_id=rule_id_for_guards,
            base_priority=rule_pri_for_guards,
        )
        if res is not None:
            c, rid, rsn = res
            exp = BeliefBidExplanation(c, str(c), "belief_rule", rid, rsn, state, base_exp)
            self.last_explanation = exp
            return c, exp

        if used_hybrid_fallback:
            self.fallback_bid_count += 1
            exp = BeliefBidExplanation(
                call=base_call,
                call_str=str(base_call),
                source="hybrid_fallback",
                rule_id="HYB_FALLBACK",
                reason=(
                    f"No matching TDSL rule; delegated to "
                    f"{type(self.fallback_bidder).__name__}."
                ),
                belief_state=state,
                fallback_explanation=base_exp,
            )
            self.last_explanation = exp
            return base_call, exp

        # Fallback to base TreeDSL/DiffDSLNet decision (including explicit PASS rules)
        exp = BeliefBidExplanation(
            call=base_call,
            call_str=str(base_call),
            source="dsl_fallback",
            rule_id=base_exp.rule_id,
            reason="No belief-state override triggered; using base DSL rule.",
            belief_state=state,
            fallback_explanation=base_exp,
        )
        self.last_explanation = exp
        return base_call, exp

    def actions(
        self,
        hand: Hand,
        history: List[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> List[Call]:
        """Single-candidate list for `BiddingArena` / `PIDMEngine` parity."""
        call, _ = self.choose_call(hand, history, my_seat, dealer, vuln)
        return [call]

    def best_call(
        self,
        hand: Hand,
        history: List[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> Call:
        call, _ = self.choose_call(hand, history, my_seat, dealer, vuln)
        return call

    def bid_with_explanation(
        self,
        hand: Hand,
        history: List[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> Any:
        """Brill-style bid result; uses the base DSL + contextual meaning."""
        from bid.bid_result import (
            BidResultWithExplanation,
            explain_fallback_bid,
            format_brill_explanation_conds,
        )
        call, exp = self.choose_call(hand, history, my_seat, dealer, vuln)
        if exp.source == "hybrid_fallback":
            return explain_fallback_bid(
                call,
                history,
                my_seat,
                dealer=dealer,
                vuln=vuln,
                extra_raw={"belief_reason": exp.reason},
            )
        base = exp.fallback_explanation
        if base is None:
            base = (
                self.tree_dsl.explain_hand(hand, history, my_seat, dealer, vuln)
                if self.tree_dsl is not None
                else self.diff_net.explain_hand(hand, history, my_seat, dealer, vuln)
            )
        meaning_res = BidResultWithExplanation.from_auction_meaning(
            call,
            history,
            my_seat,
            dealer=dealer,
            vuln=vuln,
            rule_id=exp.rule_id,
            rule_set=str(getattr(base, "node_name", "") or ""),
        )

        result = (
            BidResultWithExplanation.from_tree_explanation(base)
            if self.tree_dsl is not None
            else BidResultWithExplanation.from_explanation(base)
        )
        result.bid = str(call)
        result.alert = meaning_res.alert
        result.rule_set = result.rule_set or meaning_res.rule_set
        if exp.source != "dsl_fallback":
            result.raw["belief_reason"] = exp.reason
            result.means = "%s (%s: %s)" % (result.means, exp.rule_id, exp.reason)
            if not result.requires and meaning_res.requires:
                result.requires = meaning_res.requires
                result.raw["conditions"] = list(meaning_res.raw.get("conditions", []))
            cond_disp = format_brill_explanation_conds(
                result.raw.get("conditions", [])
            )
            result.explanation = (
                f"{result.means} :: {cond_disp}" if cond_disp else result.means
            )
        return result

    def get_bid(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> Call:
        call, _ = self.choose_call(hand, history, my_seat, dealer, vuln)
        return call
