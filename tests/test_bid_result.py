"""Tests for the Brill-style bid result with explanation/means/requires."""
import os
import unittest

from bid.bid_result import BidResultWithExplanation
from bid.brill.convert import parse_call
from bid.diff_dsl_net import DiffDSLNet
from bid.eval_vs_dds import build_deals, load_bidding_system
from bid.models import Seat

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TDSL = os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
FLAT_DSL = os.path.join(REPO_ROOT, "system", "champion_system.dsl")


class TestBidResultWithExplanation(unittest.TestCase):
    def test_decision_net_bid_result_matches_best_call(self):
        net = load_bidding_system(TDSL)
        deal = build_deals(4, seed=7, include_stratified=False)[0]
        seat, dealer, vuln = Seat.NORTH, deal.dealer, deal.vuln
        result = net.bid_with_explanation(deal.hands[seat], [], seat, dealer, vuln)
        self.assertEqual(result.bid, str(net.best_call(deal.hands[seat], [], seat, dealer, vuln)))
        for field in ("bid", "means", "requires", "explanation"):
            self.assertTrue(hasattr(result, field), field)
        self.assertIn(" :: ", result.explanation)
        self.assertIsInstance(result.to_dict()["conditions"], list)

    def test_diff_net_bid_result_has_rule_conditions(self):
        diff = DiffDSLNet.from_dsl(FLAT_DSL, device="cpu")
        deal = build_deals(8, seed=42, include_stratified=False)[0]
        seat, dealer, vuln = Seat.SOUTH, deal.dealer, deal.vuln
        hist = [parse_call(c) for c in ("PASS", "1H", "PASS")]
        result = diff.bid_with_explanation(deal.hands[seat], hist, seat, dealer, vuln)
        self.assertTrue(result.requires)
        self.assertTrue(result.explanation.startswith(result.means))
        self.assertEqual(result.bid, str(diff.explain_hand(deal.hands[seat], hist,
                                                            seat, dealer, vuln).call_str))

    def test_from_explanation_fallback(self):
        from bid.diff_dsl_net import BidExplanation
        exp = BidExplanation(call_idx=0, call_str="PASS", rule_idx=None,
                             rule_id="", priority=0.0)
        r = BidResultWithExplanation.from_explanation(exp)
        self.assertEqual(r.bid, "PASS")
        self.assertTrue(r.fallback)
        self.assertEqual(r.means, "FALLBACK_PASS")
        self.assertEqual(r.requires, "")


if __name__ == "__main__":
    unittest.main()
