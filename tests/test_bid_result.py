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

    def test_brill_syntax_requires_alert_and_wire_dict(self):
        from bid.belief_bidder import BeliefStateBidder
        from bid.bridge_llm import BridgeLLM, BridgeLLMAgent, BridgeLLMConfig
        from bid.models import Call, CallType, Hand, Strain

        stayman_hist = [Call(CallType.BID, 1, Strain.NT), Call(CallType.PASS)]
        r = BidResultWithExplanation.from_auction_meaning(
            Call(CallType.BID, 2, Strain.CLUBS),
            stayman_hist,
            Seat.SOUTH,
            dealer=Seat.NORTH,
        )
        self.assertTrue(r.alert)
        self.assertIn(" :: ", r.explanation)
        self.assertIn("hcp >= 8", r.requires)
        br = r.to_brill_dict()
        self.assertEqual(br["bid"], "2C")
        self.assertTrue(br["alert"])
        for k in ("bid", "alert", "means", "requires", "explanation", "ruleSet"):
            self.assertIn(k, br)

        r_1h = BidResultWithExplanation.from_auction_meaning(
            Call(CallType.BID, 1, Strain.HEARTS),
            [],
            Seat.NORTH,
            dealer=Seat.NORTH,
        )
        self.assertIn(" and ", r_1h.requires)
        self.assertIn("H >= 5", r_1h.requires)

        # Open 1NT wire format (`1N`) via BeliefStateBidder
        net = BeliefStateBidder(TDSL)
        h_1nt = Hand.from_string("SAKQ2 HKJ4 DQ85 CT73")
        b_res = net.bid_with_explanation(h_1nt, [], Seat.NORTH, Seat.NORTH, 0)
        b_br = b_res.to_brill_dict()
        self.assertEqual(b_br["bid"], "1N")
        self.assertFalse(b_br["alert"])
        self.assertIn("hcp", b_br["requires"])
        self.assertNotIn("AtomTrace", b_br["requires"])
        self.assertIn(" :: ", b_br["explanation"])
        self.assertTrue(b_br["ruleSet"])

        # Neural BridgeLLMAgent.bid_with_explanation
        llm = BridgeLLMAgent(BridgeLLM(BridgeLLMConfig.from_preset("tiny")), device="cpu")
        n_res = llm.bid_with_explanation(h_1nt, [], Seat.NORTH, Seat.NORTH, 0)
        n_br = n_res.to_brill_dict()
        for k in ("bid", "alert", "means", "requires", "explanation", "ruleSet"):
            self.assertIn(k, n_br)

    def test_check_requires_against_hand_and_or(self):
        from bid.bid_result import check_requires_against_hand
        from bid.models import Hand

        h_1h = Hand.from_string("S73 HAKJ54 DA8 C9632")  # 12 HCP, 5H, bal=False
        self.assertEqual(
            check_requires_against_hand("hcp >= 12 and hcp <= 21 and H >= 5", h_1h),
            [],
        )
        self.assertEqual(
            check_requires_against_hand(
                "(hcp >= 15 and balanced) or (hcp >= 12 and H >= 5 and LightMajorOpening(H))",
                h_1h,
            ),
            [],
        )
        unmet = check_requires_against_hand("hcp >= 15 and balanced", h_1h)
        self.assertEqual(unmet, ["hcp >= 15", "balanced"])

    def test_check_auction_consistency_flags_violations(self):
        from bid.bid_result import check_auction_consistency
        from bid.models import Call, CallType, Hand, Strain

        deal = build_deals(1, seed=7, include_stratified=False)[0]
        h_1nt = Hand.from_string("SAKQ2 HKJ4 DQ85 CT73")  # 16 HCP balanced
        h_fake = Hand.from_string("SJ98654 H72 D85 C973")  # 1 HCP, 6S

        calls = [Call(CallType.BID, 1, Strain.NT), Call(CallType.PASS), Call(CallType.PASS), Call(CallType.PASS)]
        exps = [{"requires": "hcp >= 15 and hcp <= 17 and balanced", "explanation": "1NT :: HCP 15-17, Balanced"}, None, None, None]

        hands_ok = {**deal.hands, Seat.NORTH: h_1nt}
        rep_ok = check_auction_consistency(hands_ok, calls, dealer=Seat.NORTH, explanations=exps, seats=[Seat.NORTH])
        self.assertTrue(rep_ok.is_consistent)
        self.assertEqual(rep_ok.consistency_rate, 1.0)

        hands_bad = {**deal.hands, Seat.NORTH: h_fake}
        rep_bad = check_auction_consistency(hands_bad, calls, dealer=Seat.NORTH, explanations=exps, seats=[Seat.NORTH])
        self.assertFalse(rep_bad.is_consistent)
        self.assertEqual(rep_bad.consistent_calls, 0)
        sources = {iss.source for iss in rep_bad.issues}
        self.assertIn("requires", sources)
        self.assertIn("belief_meaning", sources)

        # Partial hands (<13 cards) are skipped cleanly
        rep_partial = check_auction_consistency({Seat.NORTH: h_fake.cards[:12]}, calls, dealer=Seat.NORTH)
        self.assertEqual(rep_partial.checked_seats, [])
        self.assertEqual(rep_partial.total_calls_checked, 0)


if __name__ == "__main__":
    unittest.main()
