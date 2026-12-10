"""Tests for automated Bid + Card-Play Postmortem Engine (``bid.postmortem``)."""
from __future__ import annotations

import json
import os
import sys
import unittest
from typing import Dict, List, Optional, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bid.dds import DDSolver
from bid.eval_vs_dds import build_deals
from bid.models import Call, CallType, Card, Rank, Seat, Strain, Suit
from bid.play_hybrid import trick_winner
from bid.postmortem import (
    _DDS_STRAIN,
    analyze_duplicate_board,
    analyze_duplicate_match,
    analyze_room_play,
)
from bid.scoring import Vulnerability, calculate_contract_score, diff_to_imps, score_to_imp
from bid.seat_api import derive_play, legal_cards


def _generate_dd_playline(
    deal,
    declarer: Seat,
    strain: Strain,
    *,
    force_mistake_ply: Optional[int] = None,
) -> Tuple[List[Tuple[Seat, Card]], Optional[Dict[str, object]]]:
    """Play 52 cards DD-optimally, optionally injecting a deliberate trick-losing card."""
    hands_rem: Dict[Seat, List[Card]] = {s: list(deal.hands[s].cards) for s in Seat}
    played: List[Tuple[Seat, Card]] = []
    played_cards: List[Card] = []
    trump_dds = _DDS_STRAIN[strain]
    cur_decl_won = 0
    dummy = declarer.partner
    injected: Optional[Dict[str, object]] = None

    for ply in range(52):
        to_play, trick = derive_play(played_cards, declarer, strain)
        legal = legal_cards(hands_rem[to_play], trick)
        if len(legal) == 1:
            chosen = legal[0]
        else:
            first_val = trick[0][0].value if trick else to_play.value
            solved = DDSolver.solve_board_cards(hands_rem, trump_dds, first_val, trick)
            assert solved, "DDSolver.solve_board_cards must succeed in tests"
            best_sc = max(sc for _, _, sc in solved)
            worst_sc = min(sc for _, _, sc in solved)

            if force_mistake_ply == ply and best_sc > worst_sc:
                # Pick a legal card achieving worst_sc
                bad_s, bad_r, bad_sc = min(solved, key=lambda x: (x[2], x[0], x[1]))
                chosen = Card(Suit(3 - bad_s), Rank(bad_r))
                injected = {
                    "ply": ply,
                    "seat": to_play.name,
                    "best_sc": best_sc,
                    "played_sc": bad_sc,
                    "trick_loss": best_sc - bad_sc,
                }
            else:
                opt_s, opt_r, _ = max(solved, key=lambda x: (x[2], x[1]))
                chosen = Card(Suit(3 - opt_s), Rank(opt_r))

        hands_rem[to_play].remove(chosen)
        played.append((to_play, chosen))
        played_cards.append(chosen)
        if len(trick) == 3:
            full_t = trick + [(to_play, chosen)]
            if trick_winner(full_t, strain) in (declarer, dummy):
                cur_decl_won += 1

    return played, injected


def _find_suboptimal_ply(deal, declarer: Seat, strain: Strain, min_ply: int = 0) -> int:
    """Find the first ply >= min_ply on a DD-optimal line where a mistake is possible."""
    hands_rem: Dict[Seat, List[Card]] = {s: list(deal.hands[s].cards) for s in Seat}
    played_cards: List[Card] = []
    trump_dds = _DDS_STRAIN[strain]

    for ply in range(52):
        to_play, trick = derive_play(played_cards, declarer, strain)
        legal = legal_cards(hands_rem[to_play], trick)
        chosen = legal[0]
        if len(legal) > 1:
            first_val = trick[0][0].value if trick else to_play.value
            solved = DDSolver.solve_board_cards(hands_rem, trump_dds, first_val, trick)
            assert solved
            scores = {sc for _, _, sc in solved}
            if ply >= min_ply and len(scores) > 1:
                return ply
            opt_s, opt_r, _ = max(solved, key=lambda x: (x[2], x[1]))
            chosen = Card(Suit(3 - opt_s), Rank(opt_r))
        hands_rem[to_play].remove(chosen)
        played_cards.append(chosen)
    raise AssertionError("No ply with score variance found")


class PostmortemTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.deal = build_deals(1, seed=90210, include_stratified=False)[0]
        # Auction where South declares 3NT cleanly (Dealer N: P - P - 3N - P - P - P)
        # Ensure calls align with cls.deal.dealer.
        cls.calls_3n_by_dealer = [
            Call(CallType.BID, level=3, strain=Strain.NT),
            Call(CallType.PASS),
            Call(CallType.PASS),
            Call(CallType.PASS),
        ]
        cls.declarer = cls.deal.dealer
        cls.strain = Strain.NT

    def test_optimal_playline_has_zero_mistakes(self) -> None:
        played, _ = _generate_dd_playline(self.deal, self.declarer, self.strain)
        pm = analyze_room_play(
            self.deal,
            self.calls_3n_by_dealer,
            played,
            room_name="OPEN",
            check_suitc=False,
        )
        self.assertEqual(pm.mistakes, [])
        self.assertEqual(pm.realized_tricks, pm.dd_tricks)
        self.assertEqual(pm.ns_score, pm.dd_ns_score)
        self.assertIn(pm.contract_str, ("3NT", "3N"))

    def test_injected_suboptimal_play_detected_with_exact_imp(self) -> None:
        bad_ply = _find_suboptimal_ply(self.deal, self.declarer, self.strain, min_ply=0)
        played, info = _generate_dd_playline(
            self.deal, self.declarer, self.strain, force_mistake_ply=bad_ply
        )
        assert info is not None
        pm = analyze_room_play(
            self.deal,
            self.calls_3n_by_dealer,
            played,
            room_name="OPEN",
            check_suitc=True,
        )
        # Note: subsequent plies may still have 0 mistakes or extra ones; the injected ply MUST be present.
        matching = [m for m in pm.mistakes if m.ply == bad_ply]
        self.assertEqual(len(matching), 1)
        m = matching[0]
        self.assertEqual(m.seat, info["seat"])
        self.assertEqual(m.trick_loss, info["trick_loss"])
        self.assertGreater(m.trick_loss, 0)
        if bad_ply == 0:
            self.assertEqual(m.category, "OPENING_LEAD")
            self.assertEqual(m.role, "OPENING_LEAD")

        is_vul = Vulnerability.is_vulnerable(self.deal.vuln, self.declarer)
        sc_before = calculate_contract_score(
            level=3, strain=self.strain, doubled=0, is_vulnerable=is_vul, tricks_taken=m.dd_before
        )
        sc_after = calculate_contract_score(
            level=3, strain=self.strain, doubled=0, is_vulnerable=is_vul, tricks_taken=m.dd_after
        )
        self.assertEqual(m.imp_cost, diff_to_imps(abs(sc_before - sc_after)))
        self.assertTrue(len(m.optimal_cards) >= 1)

    def test_duplicate_board_and_match_rollup_and_rendering(self) -> None:
        bad_ply = _find_suboptimal_ply(self.deal, self.declarer, self.strain, min_ply=1)
        bad_played, _ = _generate_dd_playline(
            self.deal, self.declarer, self.strain, force_mistake_ply=bad_ply
        )
        opt_played, _ = _generate_dd_playline(self.deal, self.declarer, self.strain)

        open_res = {
            "calls": self.calls_3n_by_dealer,
            "played": bad_played,
        }
        closed_res = {
            "calls": self.calls_3n_by_dealer,
            "played": opt_played,
        }
        bd = analyze_duplicate_board(1, self.deal, open_res, closed_res, check_suitc=False)
        self.assertEqual(bd.total_imp, bd.dd_bid_imp + bd.play_imp)
        self.assertEqual(
            bd.total_imp,
            score_to_imp(bd.open_room.ns_score - bd.closed_room.ns_score),
        )
        self.assertIsNotNone(bd.open_room.ns_consistency)
        self.assertIsNotNone(bd.open_room.ew_consistency)

        match = analyze_duplicate_match([(1, self.deal, {"open": open_res, "closed": closed_res})])
        self.assertEqual(match.num_boards, 1)
        self.assertEqual(match.total_imp, bd.total_imp)
        self.assertEqual(match.total_imp, match.total_bid_imp + match.total_play_imp)

        payload = match.to_dict()
        dumped = json.dumps(payload)
        self.assertIn("boards", dumped)

        md = match.render_markdown(top_n=5)
        self.assertIn("# Duplicate Bid & Card-Play Postmortem Report", md)
        self.assertIn("## Match Summary", md)
        self.assertIn("## Board-by-Board Breakdown", md)


if __name__ == "__main__":
    unittest.main()
