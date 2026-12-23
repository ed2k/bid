"""Tests for the Brill-style bid result with explanation/means/requires."""
import os
import unittest

from bid.bid_result import (
    BidResultWithExplanation,
    check_auction_consistency,
    explain_fallback_bid,
)
from bid.brill.convert import parse_call
from bid.diff_dsl_net import DiffDSLNet
from bid.eval_vs_dds import build_deals, load_bidding_system
from bid.models import Hand, Seat
from bid.tree_dsl import (
    annotate_auction_with_tdsl,
    describe_tdsl_call_at_history,
    load_tree_dsl,
)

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

    def test_describe_tdsl_call_at_history_and_catchall_pass(self):
        tree = load_tree_dsl(TDSL)
        d_1nt = describe_tdsl_call_at_history(tree, [], "1NT")
        self.assertIsNotNone(d_1nt)
        self.assertEqual(d_1nt.bid, "1NT")
        self.assertFalse(d_1nt.alert)
        self.assertIn("hcp >= 15", d_1nt.requires)

        d_stay = describe_tdsl_call_at_history(tree, ["1NT", "PASS"], "2C")
        self.assertIsNotNone(d_stay)
        self.assertTrue(d_stay.alert)

        # Unconditional catch-all PASS after 1NT - PASS must not leak narrower sibling requires
        d_pass = describe_tdsl_call_at_history(tree, ["1NT", "PASS"], "PASS")
        self.assertIsNotNone(d_pass)
        self.assertEqual(d_pass.requires, "")

        # Off-tree path returns None
        self.assertIsNone(describe_tdsl_call_at_history(tree, ["7NT", "X", "XX"], "PASS"))

    def test_annotate_auction_with_tdsl_preserves_and_falls_back(self):
        tree = load_tree_dsl(TDSL)
        calls = [parse_call(c) for c in "1NT PASS 2C PASS 2H PASS 4H PASS PASS PASS".split()]
        existing = [None] * len(calls)
        existing[2] = BidResultWithExplanation(
            bid="2C",
            alert=True,
            means="CUSTOM_STAYMAN",
            requires="hcp >= 8",
            explanation="Custom Stayman :: HCP >= 8",
        )
        annotated = annotate_auction_with_tdsl(tree, calls, existing=existing, dealer=Seat.NORTH)
        self.assertEqual(len(annotated), len(calls))
        self.assertEqual(annotated[2].means, "CUSTOM_STAYMAN")
        self.assertIn("hcp >= 15", annotated[0].requires)

        # Off-tree call gets fallback explanation when fallback_explain=True
        off_calls = [parse_call(c) for c in "1H 1S 7NT".split()]
        off_ann = annotate_auction_with_tdsl(tree, off_calls, dealer=Seat.NORTH, fallback_explain=True)
        self.assertIsNotNone(off_ann[-1])
        self.assertEqual(off_ann[-1].rule_set, "hybrid_fallback")

    def test_explain_fallback_bid_contextual_cases(self):
        def _fb(hist_s: str, bid_s: str, seat_i: int) -> BidResultWithExplanation:
            hist = [parse_call(x) for x in hist_s.split()] if hist_s else []
            return explain_fallback_bid(parse_call(bid_s), hist, Seat(seat_i), dealer=Seat.NORTH)

        p_open = _fb("", "PASS", 0)
        self.assertEqual(p_open.means, "PASS_OPEN")
        self.assertEqual(p_open.requires, "hcp <= 13")

        neg_x = _fb("1D 1S", "X", 2)
        self.assertEqual(neg_x.means, "NEGATIVE_DOUBLE")
        self.assertTrue(neg_x.alert)

        tko_x = _fb("1S", "X", 1)
        self.assertEqual(tko_x.means, "TAKEOUT_DOUBLE")
        self.assertEqual(tko_x.requires, "hcp >= 11")

        xx = _fb("1S X", "XX", 2)
        self.assertEqual(xx.means, "STRENGTH_REDOUBLE")
        self.assertEqual(xx.requires, "hcp >= 10")

        stay = _fb("1NT PASS", "2C", 2)
        self.assertEqual(stay.means, "STAYMAN")
        self.assertTrue(stay.alert)

        xfer_s = _fb("1NT PASS", "2H", 2)
        self.assertEqual(xfer_s.means, "JACOBY_TRANSFER_S")
        self.assertTrue(xfer_s.alert)

        rkcb = _fb("1S PASS 3S PASS", "4NT", 0)
        self.assertEqual(rkcb.means, "RKCB_1430")
        self.assertTrue(rkcb.alert)

        r5d = _fb("1S PASS 3S PASS 4NT PASS", "5D", 2)
        self.assertEqual(r5d.means, "RKCB_RESP_5D")
        self.assertTrue(r5d.alert)

        j2n = _fb("1S PASS", "2NT", 2)
        self.assertEqual(j2n.means, "JACOBY_2NT_S")
        self.assertTrue(j2n.alert)

        wjo = _fb("1D", "2S", 1)
        self.assertEqual(wjo.means, "WJO_2S")
        self.assertEqual(wjo.requires, "S >= 6")

        g_raise = _fb("1S PASS", "4S", 2)
        self.assertEqual(g_raise.means, "GAME_RAISE_4S")
        self.assertEqual(g_raise.requires, "S >= 3")

        g_pref = _fb("1S PASS 2C PASS", "4S", 2)
        self.assertEqual(g_pref.means, "GAME_PREF_4S")
        self.assertEqual(g_pref.requires, "S >= 2")

        cue = _fb("1D 1H", "2H", 2)
        self.assertEqual(cue.means, "COMP_CUE_2H")
        self.assertTrue(cue.alert)

    def test_check_auction_consistency_with_tdsl_tree(self):
        tree = load_tree_dsl(TDSL)
        weak_north = Hand.from_string("S:Q432 H:843 D:943 C:K32")  # 5 HCP
        calls = [parse_call(c) for c in "1NT PASS PASS PASS".split()]
        rep = check_auction_consistency({Seat.NORTH: weak_north}, calls, dealer=Seat.NORTH, tdsl_tree=tree)
        self.assertFalse(rep.is_consistent)
        self.assertTrue(any(i.source == "requires" and "hcp" in i.expected.lower() for i in rep.issues))

    def test_ace_topology_feature(self):
        from bid.features import BridgeFeatures

        cases = [
            ("S:A432 H:A432 D:32 C:432", "RANK"),
            ("S:432 H:432 D:A432 C:A32", "RANK"),
            ("S:A432 H:432 D:32 C:A432", "COLOR"),
            ("S:432 H:A432 D:A32 C:432", "COLOR"),
            ("S:A432 H:432 D:A32 C:432", "MIXED"),
            ("S:432 H:A432 D:32 C:A432", "MIXED"),
            ("S:A432 H:A432 D:A32 C:432", "NONE"),
            ("S:K432 H:Q432 D:32 C:J432", "NONE"),
        ]
        for h_str, expected in cases:
            feats = BridgeFeatures.extract_all(Hand.from_string(h_str), [], Seat.NORTH, Seat.NORTH, 0)
            self.assertEqual(feats["ace_topology"], expected, h_str)

    def test_tdsl_imports_blue_club_and_precision(self):
        for rel in ("system/blue_club.tdsl", "system/precision.tdsl"):
            path = os.path.join(REPO_ROOT, rel)
            t = load_tree_dsl(path)
            self.assertIn("brill_minus", t.imports)
            self.assertIn("brill_minus", t.imported_trees)
            cross = [
                (n.name, tok, tgt)
                for n in t.nodes.values()
                for tok, tgt in n.transitions.items()
                if "::" in tgt
            ]
            self.assertGreater(len(cross), 0)
            # Find one cross-system transition from root and verify trace_node resolves into brill_minus::*
            root_cross = next((item for item in cross if item[0] == t.root_name), None)
            if root_cross is not None:
                _, tok, tgt = root_cross
                node_name, _ = t.trace_node([parse_call(tok)])
                self.assertEqual(node_name, tgt)

        # Verify delayed-pref after partner rebid (6+) uses min_supp=1 and preempt raise uses min_supp=2
        del_6 = explain_fallback_bid(
            parse_call("3S"),
            [parse_call(c) for c in "1S PASS 2C PASS 2S PASS".split()],
            Seat.SOUTH,
            dealer=Seat.NORTH,
            vuln=0,
        )
        self.assertEqual(del_6.means, "PREF_3S")
        self.assertEqual(del_6.requires, "S >= 1")
        self.assertIn("6+", del_6.explanation)

        pre_r = explain_fallback_bid(
            parse_call("4H"),
            [parse_call(c) for c in "3H PASS".split()],
            Seat.SOUTH,
            dealer=Seat.NORTH,
            vuln=0,
        )
        self.assertEqual(pre_r.means, "GAME_RAISE_4H")
        self.assertEqual(pre_r.requires, "H >= 2")

    def test_requires_stopper_balish_longest_and_tdsl_disclosures(self):
        from bid.bid_result import check_requires_against_hand
        from bid.tree_dsl import _infer_tdsl_conventional_meta

        h = Hand.from_string("SAQ32 HKT984 D82 C54")  # 10 HCP, 5H (longest), S/H stoppers, balish
        self.assertEqual(
            check_requires_against_hand("stopper('S') and stopper('H') and balish and heartlongest", h),
            [],
        )
        unmet = check_requires_against_hand("stopper('C') and clublongest", h)
        self.assertEqual(unmet, ["stopper('C')", "clublongest"])

        # Texas Transfers, Unusual-vs-Unusual, narrowed Michaels, scoped RKCB
        m_tex, a_tex = _infer_tdsl_conventional_meta("root_1nt", "NT1_TEX_4D", "4D")
        self.assertTrue(a_tex)
        self.assertIn("Texas Transfer to Hearts", m_tex)

        m_uvu, a_uvu = _infer_tdsl_conventional_meta("c1_u2n", "c1_u2n_3h_s", "3H")
        self.assertTrue(a_uvu)
        self.assertIn("Unusual vs Unusual", m_uvu)

        # Michaels cuebid itself alerts; natural follow-up inside a mich node does not
        _, a_mich_open = _infer_tdsl_conventional_meta("root_1c", "COMP_1C_MICH", "2C")
        self.assertTrue(a_mich_open)
        _, a_mich_follow = _infer_tdsl_conventional_meta("adv_mich_hs_adv", "ADV_MICH_2H", "2H")
        self.assertFalse(a_mich_follow)

        # RKCB 1430 responses alert, natural slam signoff / PASS do not
        m_5d, a_5d = _infer_tdsl_conventional_meta("rkcb_spades", "RKCB_S_5D_03", "5D")
        self.assertTrue(a_5d)
        self.assertIn("0 or 3 keycards", m_5d)
        _, a_signoff = _infer_tdsl_conventional_meta("rkcb_spades", "RKCB_S_6S", "6S")
        self.assertFalse(a_signoff)
        _, a_pass = _infer_tdsl_conventional_meta("rkcb_spades", "RKCB_S_PASS", "PASS")
        self.assertFalse(a_pass)


if __name__ == "__main__":
    unittest.main()
