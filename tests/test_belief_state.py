import os
import sys
import unittest
from unittest.mock import patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bid.arena import BiddingArena
from bid.bayesian_search import BayesianSingleDummyBidder
from bid.belief_bidder import BeliefBidExplanation, BeliefStateBidder
from bid.belief_state import (
    AuctionBeliefState,
    FORCING_GAME,
    FORCING_NONE,
    FORCING_ONE_ROUND,
)
from bid.diff_dsl_net import BidExplanation, DiffDSLNet
from bid.eval_vs_dds import build_deals, load_bidding_system, parse_call
from bid.models import Call, CallType, Hand, Seat, Suit
from bid.scoring import Vulnerability


def _calls(*tokens: str):
    return [parse_call(t) for t in tokens]


class TestBeliefStateEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dsl_path = os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
        cls.net = load_bidding_system(cls.dsl_path)
        cls.bidder = BeliefStateBidder(cls.net)

    def test_disambiguation_2_over_1_vs_weak_two(self):
        # 1S - PASS - 2D: responder 2D is 2/1 GF (12+ HCP, 4+ D), NOT weak two (5-10)
        st_gf = AuctionBeliefState.from_auction(_calls("1S", "PASS", "2D"), dealer=Seat.NORTH)
        south_b = st_gf.seats[Seat.SOUTH]
        self.assertEqual(south_b.meanings[0].category, "RESP_2_1_GF")
        self.assertGreaterEqual(south_b.hcp_lo, 12)
        self.assertGreaterEqual(south_b.min_len[Suit.DIAMONDS.value], 4)
        self.assertEqual(st_gf.sides[0].forcing_level, FORCING_GAME)

        # 2D opening: weak two (5-10 HCP, 6+ D)
        st_wk = AuctionBeliefState.from_auction(_calls("2D"), dealer=Seat.NORTH)
        north_b = st_wk.seats[Seat.NORTH]
        self.assertEqual(north_b.meanings[0].category, "WEAK_TWO_OPEN")
        self.assertEqual((north_b.hcp_lo, north_b.hcp_hi), (5, 10))
        self.assertGreaterEqual(north_b.min_len[Suit.DIAMONDS.value], 6)
        self.assertTrue(st_wk.sides[0].preempted)

    def test_disambiguation_stayman_vs_comp_raise_vs_strong_2c(self):
        # 1NT - PASS - 2C: Stayman (8+ HCP, artificial, clubs NOT natural)
        st_stay = AuctionBeliefState.from_auction(_calls("1NT", "PASS", "2C"), dealer=Seat.NORTH)
        south_b = st_stay.seats[Seat.SOUTH]
        self.assertEqual(south_b.meanings[0].category, "STAYMAN")
        self.assertEqual(south_b.hcp_lo, 8)
        self.assertTrue(south_b.meanings[0].is_artificial)
        self.assertNotIn(Suit.CLUBS.value, st_stay.sides[0].natural_suits)
        self.assertEqual(st_stay.sides[0].forcing_level, FORCING_ONE_ROUND)

        # 1C - X - 2C: opp X is TAKEOUT, responder 2C is competitive raise (6-10, 4+ C)
        st_comp = AuctionBeliefState.from_auction(_calls("1C", "X", "2C"), dealer=Seat.NORTH)
        east_b = st_comp.seats[Seat.EAST]
        south_c = st_comp.seats[Seat.SOUTH]
        self.assertEqual(east_b.meanings[0].category, "TAKEOUT_X")
        self.assertGreaterEqual(east_b.hcp_lo, 12)
        self.assertLessEqual(east_b.max_len[Suit.CLUBS.value], 3)
        self.assertEqual(south_c.meanings[0].category, "SIMPLE_RAISE")
        self.assertEqual((south_c.hcp_lo, south_c.hcp_hi), (6, 10))
        self.assertGreaterEqual(south_c.min_len[Suit.CLUBS.value], 4)

    def test_opponent_bid_meanings_overcall_michaels_unusual_negx_powerx(self):
        # 1H - 2C - PASS - PASS: East 2C is natural overcall (10-17 HCP, 5+ C)
        st_ov = AuctionBeliefState.from_auction(_calls("1H", "2C", "PASS", "PASS"), dealer=Seat.NORTH)
        view_s = st_ov.for_seat(Seat.SOUTH)
        self.assertIn(Suit.CLUBS.value, view_s["opp_natural_suits"])
        self.assertEqual((st_ov.seats[Seat.EAST].hcp_lo, st_ov.seats[Seat.EAST].hcp_hi), (10, 17))
        self.assertGreaterEqual(st_ov.seats[Seat.EAST].min_len[Suit.CLUBS.value], 5)

        # 1H - 2H: Michaels cuebid (artificial, 5+ S, H NOT opp natural suit)
        st_mic = AuctionBeliefState.from_auction(_calls("1H", "2H"), dealer=Seat.NORTH)
        east_m = st_mic.seats[Seat.EAST]
        self.assertEqual(east_m.meanings[0].category, "MICHAELS")
        self.assertTrue(east_m.meanings[0].is_artificial)
        self.assertGreaterEqual(east_m.min_len[Suit.SPADES.value], 5)
        self.assertNotIn(Suit.HEARTS.value, st_mic.sides[1].natural_suits)

        # 1S - 2NT: Unusual 2NT (artificial, 5+ C, 5+ D)
        st_u = AuctionBeliefState.from_auction(_calls("1S", "2NT"), dealer=Seat.NORTH)
        east_u = st_u.seats[Seat.EAST]
        self.assertEqual(east_u.meanings[0].category, "UNUSUAL_2NT")
        self.assertGreaterEqual(east_u.min_len[Suit.CLUBS.value], 5)
        self.assertGreaterEqual(east_u.min_len[Suit.DIAMONDS.value], 5)

        # 1D - 1H - X: Negative double (6+ HCP, 4+ S)
        st_nx = AuctionBeliefState.from_auction(_calls("1D", "1H", "X"), dealer=Seat.NORTH)
        south_nx = st_nx.seats[Seat.SOUTH]
        self.assertEqual(south_nx.meanings[0].category, "NEGATIVE_X")
        self.assertEqual(south_nx.meanings[0].double_meaning, "NEGATIVE")
        self.assertGreaterEqual(south_nx.hcp_lo, 6)
        self.assertGreaterEqual(south_nx.min_len[Suit.SPADES.value], 4)

        # 3H - X: Preempt open (5-11, 7+ H) + Power X (13+ HCP, short H)
        st_px = AuctionBeliefState.from_auction(_calls("3H", "X"), dealer=Seat.NORTH)
        self.assertEqual(st_px.seats[Seat.NORTH].meanings[0].category, "PREEMPT_OPEN")
        self.assertGreaterEqual(st_px.seats[Seat.NORTH].min_len[Suit.HEARTS.value], 7)
        self.assertEqual(st_px.seats[Seat.EAST].meanings[0].category, "POWER_X")
        self.assertGreaterEqual(st_px.seats[Seat.EAST].hcp_lo, 13)
        self.assertLessEqual(st_px.seats[Seat.EAST].max_len[Suit.HEARTS.value], 3)

    def test_explain_sequence_and_bid_trace(self):
        hist = _calls("1H", "2C", "PASS", "PASS")
        st = AuctionBeliefState.from_auction(hist, dealer=Seat.NORTH)
        trace_s = st.explain_sequence()
        self.assertIn("OVERCALL_2_SUIT", trace_s)
        self.assertIn("OPEN_1M", trace_s)
        self.assertIn("4-Seat Belief Summary", trace_s)

        hand = Hand.from_string("S984 HKJ75 DK42 C863")
        call, exp = self.bidder.choose_call(hand, _calls("1H", "2C"), Seat.SOUTH, Seat.NORTH)
        self.assertIsInstance(exp, BeliefBidExplanation)
        full_trace = exp.to_trace()
        self.assertIn("Auction Meaning Trace", full_trace)
        self.assertIn("Decision [", full_trace)
        self.assertEqual(str(call), exp.call_str)

    def test_belief_rules_forcing_comp_raise_and_stopper(self):
        # 1. BS_FORCING_GUARD prevents passing 1S - PASS - 2D - PASS
        opener_hand = Hand.from_string("SAKQT4 HA93 DKJ2 C84")
        c_gf, exp_gf = self.bidder.choose_call(
            opener_hand, _calls("1S", "PASS", "2D", "PASS"), Seat.NORTH, Seat.NORTH
        )
        self.assertNotEqual(c_gf.type, CallType.PASS)
        self.assertTrue(exp_gf.to_trace())

        # 2. BS_COMP_RAISE raises 1H - 2C - ? with 3+ H and 6+ HCP even if base DSL passes
        resp_hand = Hand.from_string("S842 HKQ7 DJ632 C754")
        fake_pass = BidExplanation(
            call_idx=0, call_str="PASS", rule_idx=0, rule_id="TEST_PASS", priority=1.0
        )
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c_raise, exp_raise = self.bidder.choose_call(
                resp_hand, _calls("1H", "2C"), Seat.SOUTH, Seat.NORTH
            )
        self.assertEqual(str(c_raise), "2H")
        self.assertEqual(exp_raise.rule_id, "BS_COMP_RAISE")

        # 3. BS_STOPPER_AVOID_3NT switches unstopped 3NT to 4H with 8+ major fit
        unstopped_3nt_hand = Hand.from_string("SAKQJ HKQ4 DAJ82 C42")
        fake_3nt = BidExplanation(
            call_idx=15, call_str="3NT", rule_idx=1, rule_id="TEST_3NT", priority=10.0
        )
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_3nt):
            c_4h, exp_4h = self.bidder.choose_call(
                unstopped_3nt_hand,
                _calls("1H", "2C", "2H", "PASS"),
                Seat.NORTH,
                Seat.NORTH,
            )
        self.assertEqual(str(c_4h), "4H")
        self.assertEqual(exp_4h.rule_id, "BS_STOPPER_AVOID_3NT")

    def test_empirical_calibration_on_simulated_deals(self):
        deals = build_deals(50, seed=19, include_stratified=False)
        arena = BiddingArena(deterministic=True)
        hcp_total = 0
        hcp_covered = 0
        len_total = 0
        len_covered = 0

        for d in deals:
            hist, _ = arena.play_board(d, self.net, self.net)
            st = AuctionBeliefState.from_auction(hist, dealer=d.dealer, vuln=d.vuln)
            for seat in Seat:
                sb = st.seats[seat]
                self.assertLessEqual(sb.hcp_lo, sb.hcp_hi)
                true_hcp = d.hands[seat].hcp
                hcp_total += 1
                if sb.hcp_lo <= true_hcp <= sb.hcp_hi:
                    hcp_covered += 1
                for su in Suit:
                    self.assertLessEqual(sb.min_len[su.value], sb.max_len[su.value])
                    true_l = d.hands[seat].length(su)
                    len_total += 1
                    if sb.min_len[su.value] <= true_l <= sb.max_len[su.value]:
                        len_covered += 1

        self.assertGreaterEqual(hcp_covered / max(1, hcp_total), 0.78)
        self.assertGreaterEqual(len_covered / max(1, len_total), 0.85)

    def test_bayesian_search_with_belief_state(self):
        bidder = BayesianSingleDummyBidder(
            self.dsl_path,
            num_worlds=4,
            pool_size=40,
            use_belief_state=True,
        )
        deals = build_deals(4, seed=7, include_stratified=False)
        d0 = deals[0]
        hist = _calls("1H", "2C", "2H", "3C")
        turn_seat = Seat((d0.dealer.value + len(hist)) % 4)
        _, weights, quality = bidder._sample_consistent_worlds(
            turn_seat, d0.hands[turn_seat], hist, d0.dealer, d0.vuln
        )
        self.assertGreater(len(weights), 0)
        self.assertGreater(quality, 0.15)
        call, exp = bidder.decide_with_explanation(
            d0.hands[turn_seat], hist, turn_seat, d0.dealer, d0.vuln
        )
        self.assertIsNotNone(call)
        self.assertTrue(exp.to_cot_str().startswith("EXPLANATION"))

    def test_bayesian_search_with_belief_bidder_override(self):
        bidder = BayesianSingleDummyBidder(
            self.dsl_path,
            num_worlds=4,
            pool_size=40,
            use_belief_state=False,
            use_belief_bidder=True,
        )
        # 3H preempt passed to West holding 13 HCP void in H -> BS_PREEMPT_POWER_X overrides base PASS to X
        west_hand = Hand.from_string("SAQJ42 H DKT93 CK843")
        deals = build_deals(1, seed=7, include_stratified=False)
        d0 = deals[0]
        hist = _calls("3H", "PASS", "PASS")
        call_ovr, exp_ovr = bidder.decide_with_explanation(
            west_hand, hist, Seat.WEST, Seat.NORTH, Vulnerability.NONE
        )
        self.assertEqual(str(call_ovr), "X")
        self.assertEqual(exp_ovr.rule_id, "BS_PREEMPT_POWER_X")
        self.assertEqual(exp_ovr.priority, 950.0)

        # Non-overridden contested turn runs normal Bayesian search
        hist_non_ovr = _calls("1H", "2C", "2H", "3C")
        turn_seat = Seat((d0.dealer.value + len(hist_non_ovr)) % 4)
        call_std, exp_std = bidder.decide_with_explanation(
            d0.hands[turn_seat], hist_non_ovr, turn_seat, d0.dealer, d0.vuln
        )
        self.assertIsNotNone(call_std)
        self.assertTrue(exp_std.to_cot_str().startswith("EXPLANATION"))
        self.assertNotIn(exp_std.rule_id, ("BS_FORCING_GUARD", "BS_COMP_RAISE", "BS_ADVANCER_RAISE", "BS_PREEMPT_POWER_X", "BS_NEG_DOUBLE"))

    def test_regressions_forcing_guard_x_opener_2c_1nt_2h_and_forced_x_advance(self):
        fake_pass = BidExplanation(
            call_idx=0, call_str="PASS", rule_idx=0, rule_id="TEST_PASS", priority=1.0
        )

        # Fix 1: 1D - PASS - 2D - X relieves 1RF so opener can pass when base DSL passes
        opener_min = Hand.from_string("S984 H742 DAQT53 C92")
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c1, exp1 = self.bidder.choose_call(
                opener_min, _calls("1D", "PASS", "2D", "X"), Seat.NORTH, Seat.NORTH
            )
        self.assertEqual(str(c1), "PASS")
        self.assertEqual(exp1.source, "dsl_fallback")

        # Fix 2: 1D - PASS - 1H - PASS - 2C - PASS: opener's simple 2C rebid is NF
        st_2c = AuctionBeliefState.from_auction(
            _calls("1D", "PASS", "1H", "PASS", "2C", "PASS"), dealer=Seat.NORTH
        )
        self.assertEqual(st_2c.seats[Seat.NORTH].meanings[-1].category, "OPEN_REBID_NEW_SUIT")
        self.assertEqual(st_2c.sides[0].forcing_level, FORCING_NONE)

        # Fix 3: PASS - 1D - 1NT - 2H - PASS: free 2H over opp 1NT overcall is NF
        st_over_1nt = AuctionBeliefState.from_auction(
            _calls("PASS", "1D", "1NT", "2H", "PASS"), dealer=Seat.NORTH
        )
        self.assertEqual(st_over_1nt.seats[Seat.WEST].meanings[-1].category, "RESP_COMP_OVER_1NT")
        self.assertEqual(st_over_1nt.sides[1].forcing_level, FORCING_NONE)

        # Fix 4: 2D - PASS - 3D - X - PASS - 3H - PASS: forced 3H advance is 0-8 HCP (not 11-18 overcall),
        # so West does NOT auto-raise to 4H via BS_ADVANCER_RAISE
        st_fx = AuctionBeliefState.from_auction(
            _calls("2D", "PASS", "3D", "X", "PASS", "3H", "PASS"), dealer=Seat.NORTH
        )
        east_fx = st_fx.seats[Seat.EAST]
        self.assertEqual(east_fx.meanings[-1].category, "FORCED_X_ADVANCE")
        self.assertEqual((east_fx.hcp_lo, east_fx.hcp_hi), (0, 8))
        west_14 = Hand.from_string("SAKT3 HQT2 D4 CKJ853")
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c4, exp4 = self.bidder.choose_call(
                west_14, _calls("2D", "PASS", "3D", "X", "PASS", "3H", "PASS"), Seat.WEST, Seat.NORTH
            )
        self.assertEqual(str(c4), "PASS")
        self.assertEqual(exp4.source, "dsl_fallback")

    def test_phase3_core_modules_openings_nt_suit1_and_2c(self):
        core_bidder = BeliefStateBidder(
            self.net,
            rule_flags={
                "core_openings": True,
                "core_nt_system": True,
                "core_suit_1_resp": True,
                "core_strong_2c": True,
            },
        )

        # 1. core_openings ladder
        c_2c, e_2c = core_bidder.choose_call(Hand.from_string("SAKQT2 HAK3 DAQ4 CK2"), [], Seat.NORTH, Seat.NORTH)
        self.assertEqual((str(c_2c), e_2c.rule_id), ("2C", "BS_OPEN_2C"))

        c_2nt, e_2nt = core_bidder.choose_call(Hand.from_string("SAKQ2 HKQ3 DAJ4 CQ32"), [], Seat.NORTH, Seat.NORTH)
        self.assertEqual((str(c_2nt), e_2nt.rule_id), ("2NT", "BS_OPEN_2NT"))

        c_1nt, e_1nt = core_bidder.choose_call(Hand.from_string("SAQ4 HKJ3 DQ842 CKQ2"), [], Seat.NORTH, Seat.NORTH)
        self.assertEqual((str(c_1nt), e_1nt.rule_id), ("1NT", "BS_OPEN_1NT"))

        c_1h, _ = core_bidder.choose_call(Hand.from_string("SKJ2 HAKJ74 D932 CQ4"), [], Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_1h), "1H")

        c_2s, _ = core_bidder.choose_call(Hand.from_string("SKQT942 H73 D842 C95"), [], Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_2s), "2S")

        c_pass, _ = core_bidder.choose_call(Hand.from_string("SQ42 HJ84 DK932 CT84"), [], Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_pass), "PASS")

        # 2. core_nt_system (1NT & 2NT)
        c_stay, _ = core_bidder.choose_call(Hand.from_string("SKJ42 HQ93 D842 CQ72"), _calls("1NT", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_stay), "2C")

        c_xfer, _ = core_bidder.choose_call(Hand.from_string("S93 HQT842 DK74 C832"), _calls("1NT", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_xfer), "2D")

        c_6nt, _ = core_bidder.choose_call(Hand.from_string("SAQ4 HKJ3 DAK2 CQJ84"), _calls("1NT", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_6nt), "6NT")

        c_2nt_xfer, _ = core_bidder.choose_call(Hand.from_string("SKQ842 H73 D942 C83"), _calls("2NT", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_2nt_xfer), "3H")

        c_2nt_op_xfer, _ = core_bidder.choose_call(Hand.from_string("SAKQ HKJ3 DAQ42 CJ82"), _calls("2NT", "PASS", "3H", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_2nt_op_xfer), "3S")

        c_2nt_stay, _ = core_bidder.choose_call(Hand.from_string("SKQ84 H73 D942 C832"), _calls("2NT", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_2nt_stay), "3C")

        c_2nt_stay_op, _ = core_bidder.choose_call(Hand.from_string("SAKQ2 HKJ3 DAQ4 CJ82"), _calls("2NT", "PASS", "3C", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_2nt_stay_op), "3S")

        # 3. core_suit_1_resp
        c_j2nt, _ = core_bidder.choose_call(Hand.from_string("SKQ84 HAQ3 DK42 CJ82"), _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_j2nt), "2NT")

        c_2d, _ = core_bidder.choose_call(Hand.from_string("S94 HKQ3 DAKJ82 C832"), _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_2d), "2D")

        # Strong 4-spade hand over 1H with <=4 card minors: Brill minus bids 1S up-the-line (H1_1S_4C_NOMINOR)
        c_bal_2c, e_bal_2c = core_bidder.choose_call(
            Hand.from_string("SAKQ2 H83 DAQ4 CK832"), _calls("1H", "PASS"), Seat.SOUTH, Seat.NORTH
        )
        self.assertEqual(str(c_bal_2c), "1S")
        self.assertEqual(e_bal_2c.source, "dsl_fallback")

        c_1nt_r, _ = core_bidder.choose_call(Hand.from_string("S94 HK832 DQ942 CJ32"), _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_1nt_r), "1NT")

        # 4. core_strong_2c
        c_2c_2d, _ = core_bidder.choose_call(Hand.from_string("S942 H842 DT932 C842"), _calls("2C", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_2c_2d), "2D")

        c_2c_2nt, _ = core_bidder.choose_call(Hand.from_string("SAKQ HKJ32 DAQ2 CKQ4"), _calls("2C", "PASS", "2D", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_2c_2nt), "2NT")

    def test_phase4_slam_rkcb_resp1_nopass_comp_entry_and_rebid(self):
        p4_bidder = BeliefStateBidder(
            self.net,
            rule_flags={
                "core_slam_rkcb": True,
                "core_resp1_no_pass": True,
                "core_comp_entry": True,
                "core_opener_rebid_game": True,
            },
        )
        fake_pass = BidExplanation(
            call_idx=0, call_str="PASS", rule_idx=0, rule_id="TEST_PASS", priority=1.0
        )

        # 1a. BS_RKCB_RESP (2 KC + trump Q over 4NT -> 5S)
        resp_2kq = Hand.from_string("SQJ42 HA43 DA42 C832")  # HA + DA = 2 KC, plus SQ
        c_rkcb, e_rkcb = p4_bidder.choose_call(
            resp_2kq, _calls("1S", "PASS", "2NT", "PASS", "4NT", "PASS"), Seat.SOUTH, Seat.NORTH
        )
        self.assertEqual((str(c_rkcb), e_rkcb.rule_id), ("5S", "BS_RKCB_RESP"))

        # 1b. BS_RKCB_DECIDE (asker has 2 KC -> total 4 KC + Q -> 6S)
        asker_2k = Hand.from_string("SA9842 HQ2 DAKJ3 CK2")  # SA + DA = 2 KC, + 5S (2 KC + Q) -> 4 KC + Q -> 6S
        c_dec, e_dec = p4_bidder.choose_call(
            asker_2k, _calls("1S", "PASS", "2NT", "PASS", "4NT", "PASS", "5S", "PASS"), Seat.NORTH, Seat.NORTH
        )
        self.assertEqual((str(c_dec), e_dec.rule_id), ("6S", "BS_RKCB_DECIDE"))

        # 1c. BS_2NT_XFER_FIT_4M: 2NT - P - 3H - P - 3S - P - 3NT - P -> 4S
        op_2nt_3s = Hand.from_string("SKJ4 HAQ3 DAKQ2 C842")
        with patch.object(p4_bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c_4s, e_4s = p4_bidder.choose_call(
                op_2nt_3s,
                _calls("2NT", "PASS", "3H", "PASS", "3S", "PASS", "3NT", "PASS"),
                Seat.NORTH,
                Seat.NORTH,
            )
        self.assertEqual((str(c_4s), e_4s.rule_id), ("4S", "BS_2NT_XFER_FIT_4M"))

        # 2. core_resp1_no_pass: 6+ HCP never passes 1S when base DSL passes
        resp_6 = Hand.from_string("S94 HK832 DQ942 CJ32")
        with patch.object(p4_bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c_np, e_np = p4_bidder.choose_call(resp_6, _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_np), "1NT")
        self.assertTrue(e_np.rule_id.startswith("BS_NOPASS_"))

        # 3a. BS_MICHAELS_ADV over 1H - 2H -> 2S / 4S
        adv_m = Hand.from_string("SKQ92 H84 DJT42 C973")
        with patch.object(p4_bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c_mic, e_mic = p4_bidder.choose_call(adv_m, _calls("1H", "2H", "PASS"), Seat.WEST, Seat.NORTH)
        self.assertEqual((str(c_mic), e_mic.rule_id), ("2S", "BS_MICHAELS_ADV"))

        # 3b. BS_4M_UNUSUAL_4NT over 4S with 5-5 minors & void S & 14 HCP
        hand_4nt = Hand.from_string("S HKQ3 DKJ842 CKQ842")
        with patch.object(p4_bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c_4nt, e_4nt = p4_bidder.choose_call(hand_4nt, _calls("4S"), Seat.EAST, Seat.NORTH)
        self.assertEqual((str(c_4nt), e_4nt.rule_id), ("4NT", "BS_4M_UNUSUAL_4NT"))

        # 4. core_opener_rebid_game: 1S - P - 2S - P -> 4S with 19 total pts
        op_19 = Hand.from_string("SAKQ942 HKQ3 D42 CA4")
        with patch.object(p4_bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c_reb, e_reb = p4_bidder.choose_call(
                op_19, _calls("1S", "PASS", "2S", "PASS"), Seat.NORTH, Seat.NORTH
            )
        self.assertEqual((str(c_reb), e_reb.rule_id), ("4S", "BS_REBID_1M_2M_4M"))

    def test_p2_p3_1m_1nt_rebid_and_three_card_raise(self):
        # P2: opener's rebid over a semi-forcing 1NT must not pass or overjump
        # a 12-14 HCP five-card major.
        rebid_bidder = BeliefStateBidder(
            self.net, rule_flags={"core_opener_rebid_game": True}
        )

        def rebid(hand, hist):
            c, e = rebid_bidder.choose_call(
                Hand.from_string(hand), _calls(*hist), Seat.NORTH, Seat.NORTH
            )
            return str(c), e.rule_id

        # 12 HCP, six hearts (the 100101/39 pattern) -> 2H, not 4H/PASS.
        self.assertEqual(rebid("SA2 HKQJ973 DQ2 C32", ("1H", "PASS", "1NT", "PASS")),
                         ("2H", "BS_1M_1NT_2M"))
        # 13 HCP, five spades (120101/0) -> 2S, not PASS.
        self.assertEqual(rebid("SAKJ84 HQJ2 DQ2 C43", ("1S", "PASS", "1NT", "PASS")),
                         ("2S", "BS_1M_1NT_2M"))
        # 6 trumps, 16 total -> 3M.
        self.assertEqual(rebid("SAKQ984 HA2 DQ3 C32", ("1S", "PASS", "1NT", "PASS")),
                         ("3S", "BS_1M_1NT_3M"))
        # 7 trumps -> 4M.
        self.assertEqual(rebid("SAKQJ973 HA2 D32 C32", ("1S", "PASS", "1NT", "PASS")),
                         ("4S", "BS_1M_1NT_4M"))
        # Balanced 15-17 -> 2NT; 18+ -> 3NT.
        self.assertEqual(rebid("SAKQ84 HA2 DQ32 C432", ("1S", "PASS", "1NT", "PASS")),
                         ("2NT", "BS_1M_1NT_2NT"))
        self.assertEqual(rebid("SAKQ84 HA2 DKQ2 C432", ("1S", "PASS", "1NT", "PASS")),
                         ("3NT", "BS_1M_1NT_3NT"))

        # P3: a 3-card raise is a simple 2M, never a 3M limit raise.
        resp_bidder = BeliefStateBidder(
            self.net, rule_flags={"core_suit_1_resp": True}
        )
        three_card = Hand.from_string("SQ83 HAQ2 D8432 CK2")  # 11 HCP, 3 spades
        c_raise, e_raise = resp_bidder.choose_call(
            three_card, _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH
        )
        self.assertEqual((str(c_raise), e_raise.rule_id),
                         ("2S", "BS_1M_RAISE_2M_3"))

    def test_phase5_direct_comp_slam_veto_belief_search_and_prefix_rules(self):
        p5_bidder = BeliefStateBidder(
            self.net,
            rule_flags={
                "core_direct_comp": True,
                "slam_veto": True,
                "core_prefix_rules": True,
            },
        )
        fake_4nt = BidExplanation(
            call_idx=20, call_str="4NT", rule_idx=1, rule_id="TEST_4NT", priority=900.0
        )

        # 1a. core_direct_comp: direct 1NT over 1D
        h_1nt = Hand.from_string("SAQ4 HKJ3 DQ942 CKQ2")
        c_1nt, e_1nt = p5_bidder.choose_call(h_1nt, _calls("1D"), Seat.EAST, Seat.NORTH)
        self.assertEqual((str(c_1nt), e_1nt.rule_id), ("1NT", "BS_DCOMP_1NT"))

        # 1b. core_direct_comp: Michaels 2H over 1H with 5S+5C
        h_mich = Hand.from_string("SAQJ84 H7 D84 CKQT93")
        c_mich, e_mich = p5_bidder.choose_call(h_mich, _calls("1H"), Seat.EAST, Seat.NORTH)
        self.assertEqual((str(c_mich), e_mich.rule_id), ("2H", "BS_DCOMP_MICHAELS"))

        # 1c. core_direct_comp: Direct PASS with flat 7 HCP over 1S (stops JPS psychic bids)
        h_flat = Hand.from_string("S984 HKT3 DJ742 CQ83")
        c_dp, e_dp = p5_bidder.choose_call(h_flat, _calls("1S"), Seat.EAST, Seat.NORTH)
        self.assertEqual((str(c_dp), e_dp.rule_id), ("PASS", "BS_DCOMP_PASS"))

        # 2. slam_veto: Veto unsupported 4NT blast over 3H - P - 4H -> PASS
        h_bad4nt = Hand.from_string("SKQ92 H84 DAQ93 C842")
        with patch.object(p5_bidder.tree_dsl, "explain_hand", return_value=fake_4nt):
            c_veto, e_veto = p5_bidder.choose_call(
                h_bad4nt, _calls("3H", "PASS", "4H"), Seat.WEST, Seat.NORTH
            )
        self.assertEqual((str(c_veto), e_veto.rule_id), ("PASS", "BS_SLAM_VETO"))

        # 3. core_prefix_rules: 1D - PASS with 4H -> 1H
        h_resp_1h = Hand.from_string("S842 HKJ94 DA83 C952")
        c_pfx, e_pfx = p5_bidder.choose_call(
            h_resp_1h, _calls("1D", "PASS"), Seat.SOUTH, Seat.NORTH
        )
        self.assertEqual(str(c_pfx), "1H")
        self.assertTrue(e_pfx.rule_id.startswith("BS_PFX_"))

        # 4. Track 2: BayesianSingleDummyBidder with use_belief_search=True
        bs_search = BayesianSingleDummyBidder(
            self.dsl_path,
            num_worlds=4,
            pool_size=40,
            use_belief_bidder=True,
            use_belief_search=True,
        )
        c_bs, exp_bs = bs_search.decide_with_explanation(
            Hand.from_string("SAKQ94 HK32 D942 C83"),
            _calls("1S", "2H", "2S", "3H"),
            Seat.NORTH,
            Seat.NORTH,
        )
        self.assertIsNotNone(c_bs)
        self.assertTrue(exp_bs.to_cot_str().startswith("EXPLANATION"))

    def test_phase6_brill_alignment_group_a_and_group_b(self):
        fake_pass = BidExplanation(
            call_idx=0, call_str="PASS", rule_idx=0, rule_id="TEST_PASS", priority=1.0
        )
        fake_3nt = BidExplanation(
            call_idx=15, call_str="3NT", rule_idx=1, rule_id="TEST_3NT", priority=10.0
        )

        # Group A1: 1H - X - 2S weak jump shift -> NF, opener passes
        st_wj = AuctionBeliefState.from_auction(_calls("1H", "X", "2S", "PASS"), dealer=Seat.NORTH)
        self.assertEqual(st_wj.seats[Seat.SOUTH].meanings[-1].category, "RESP_WEAK_JUMP_OVER_X")
        self.assertEqual(st_wj.sides[0].forcing_level, FORCING_NONE)
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c_wj, e_wj = self.bidder.choose_call(
                Hand.from_string("SAQ4 HAK985 DJ65 C97"),
                _calls("1H", "X", "2S", "PASS"),
                Seat.NORTH,
                Seat.NORTH,
            )
        self.assertEqual(str(c_wj), "PASS")

        # Group A2: 1S - 2S Michaels -> forcing guard prefers H over 5-card C
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c_mic_h, e_mic_h = self.bidder.choose_call(
                Hand.from_string("S85 HT72 DT32 CJT987"),
                _calls("PASS", "1S", "2S", "PASS"),
                Seat.NORTH,
                Seat.NORTH,
            )
        self.assertEqual((str(c_mic_h), e_mic_h.rule_id), ("3H", "BS_FORCING_GUARD"))

        # Group A3: 2H opening with 4 spades, 2NT opening balish singleton K, 2C->2NT pos, 2NT-xfer->4D slam try
        c_2h4s, _ = self.bidder.choose_call(
            Hand.from_string("SK842 HK97643 D C872"), [], Seat.NORTH, Seat.NORTH
        )
        self.assertEqual(str(c_2h4s), "2H")

        c_2nt_b, _ = self.bidder.choose_call(
            Hand.from_string("SAKT8 HA82 DK CAQJ63"), [], Seat.NORTH, Seat.NORTH
        )
        self.assertEqual(str(c_2nt_b), "2NT")

        c_2c_nt, _ = self.bidder.choose_call(
            Hand.from_string("SK6 HJT653 D983 CKJ2"), _calls("PASS", "PASS", "PASS", "2C", "PASS"), Seat.EAST, Seat.NORTH
        )
        self.assertEqual(str(c_2c_nt), "2NT")

        c_2nt_4d, e_2nt_4d = self.bidder.choose_call(
            Hand.from_string("SJ9632 HQT3 DAQT6 CT"),
            _calls("PASS", "PASS", "2NT", "PASS", "3H", "PASS", "3S", "PASS"),
            Seat.NORTH,
            Seat.NORTH,
        )
        self.assertEqual((str(c_2nt_4d), e_2nt_4d.rule_id), ("4D", "BS_2NT_XFER_4SUIT"))

        # Group A4: BS_STRAIN_SLAM_4NT upgrades slam-worthy 3NT pull with 8+ fit & >= 5 controls
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_3nt):
            c_s4nt, e_s4nt = self.bidder.choose_call(
                Hand.from_string("SAQ5 H DK842 CAKQ832"),
                _calls("PASS", "1S", "PASS"),
                Seat.WEST,
                Seat.NORTH,
            )
        self.assertEqual((str(c_s4nt), e_s4nt.rule_id), ("4NT", "BS_STRAIN_SLAM_4NT"))

        # Group B: decide_brill_mimic rules
        b_bidder = BeliefStateBidder(self.net, rule_flags={"brill_mimic_targeted": True})
        fake_2h = BidExplanation(call_idx=8, call_str="2H", rule_idx=1, rule_id="TEST_2H", priority=1.0)
        with patch.object(b_bidder.tree_dsl, "explain_hand", return_value=fake_2h):
            c_m2s, e_m2s = b_bidder.choose_call(
                Hand.from_string("S HAJ753 DK CAKJ643"), _calls("PASS", "PASS", "1S"), Seat.WEST, Seat.NORTH
            )
        self.assertEqual((str(c_m2s), e_m2s.rule_id), ("2S", "BS_MIMIC_MICHAELS"))

        fake_2s = BidExplanation(call_idx=9, call_str="2S", rule_idx=1, rule_id="TEST_2S", priority=1.0)
        with patch.object(b_bidder.tree_dsl, "explain_hand", return_value=fake_2s):
            c_3s, e_3s = b_bidder.choose_call(
                Hand.from_string("SKJT9743 H94 D C9764"), _calls("1D"), Seat.EAST, Seat.NORTH
            )
        self.assertEqual((str(c_3s), e_3s.rule_id), ("3S", "BS_MIMIC_PREEMPT_JUMP"))

        with patch.object(b_bidder.tree_dsl, "explain_hand", return_value=fake_pass):
            c_4nt_m, e_4nt_m = b_bidder.choose_call(
                Hand.from_string("SQJ7 H DAQT94 CQJ965"), _calls("3H", "PASS", "4H"), Seat.WEST, Seat.NORTH
            )
        self.assertEqual((str(c_4nt_m), e_4nt_m.rule_id), ("4NT", "BS_MIMIC_4M_4NT"))

        fake_2d = BidExplanation(call_idx=7, call_str="2D", rule_idx=1, rule_id="TEST_2D", priority=1.0)
        with patch.object(b_bidder.tree_dsl, "explain_hand", return_value=fake_2d):
            c_2h, e_2h = b_bidder.choose_call(
                Hand.from_string("SK HAK965 DA752 CAK3"), _calls("PASS", "1S", "PASS"), Seat.WEST, Seat.NORTH
            )
        self.assertEqual((str(c_2h), e_2h.rule_id), ("2H", "BS_MIMIC_2H_OVER_2D"))

        fake_1d = BidExplanation(call_idx=2, call_str="1D", rule_idx=1, rule_id="TEST_1D", priority=1.0)
        with patch.object(b_bidder.tree_dsl, "explain_hand", return_value=fake_1d):
            c_p, e_p = b_bidder.choose_call(
                Hand.from_string("SQ98 H2 D8762 CJT986"), _calls("PASS", "1C"), Seat.SOUTH, Seat.NORTH
            )
        self.assertEqual((str(c_p), e_p.rule_id), ("PASS", "BS_MIMIC_VETO_1D"))

    def test_phase7_1suit_system_and_belief_rollouts(self):
        b7 = BeliefStateBidder(self.net, rule_flags={"core_1suit_system": True})

        # 1. 1S - P - 2H (2/1 GF) - P - 3H - P - 4H (3-round coherent subtree)
        opener_1s = Hand.from_string("SAKQ84 HK83 D74 CQT2")
        resp_2h = Hand.from_string("S72 HAQJT6 DKQ85 C74")
        c_r1, e_r1 = b7.choose_call(resp_2h, _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual((str(c_r1), e_r1.rule_id), ("2H", "BS_1S_2H_GF"))
        c_r2, e_r2 = b7.choose_call(opener_1s, _calls("1S", "PASS", "2H", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual((str(c_r2), e_r2.rule_id), ("3H", "BS_21_SUPPORT_2H"))
        c_r3, e_r3 = b7.choose_call(resp_2h, _calls("1S", "PASS", "2H", "PASS", "3H", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual((str(c_r3), e_r3.rule_id), ("4H", "BS_1X_R3_GF_4M"))

        # 2. 1D - P - 1H - P - 1NT - P - 3NT (13 HCP) & 2NT (12 HCP inv)
        opener_1d_min = Hand.from_string("SQ84 HJ3 DAQT4 CKJ82")
        resp_1h_inv = Hand.from_string("SA95 HAK842 DJ8 C974")  # 12 HCP
        resp_1h_gf = Hand.from_string("SA95 HAK842 DQ8 C974")   # 13 HCP
        c_d1, _ = b7.choose_call(resp_1h_gf, _calls("1D", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_d1), "1H")
        c_d2, _ = b7.choose_call(opener_1d_min, _calls("1D", "PASS", "1H", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_d2), "1NT")
        c_d3_inv, e_d3_inv = b7.choose_call(resp_1h_inv, _calls("1D", "PASS", "1H", "PASS", "1NT", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual((str(c_d3_inv), e_d3_inv.rule_id), ("2NT", "BS_1X_R3_1NT_2NT"))
        c_d3, e_d3 = b7.choose_call(resp_1h_gf, _calls("1D", "PASS", "1H", "PASS", "1NT", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual((str(c_d3), e_d3.rule_id), ("3NT", "BS_1X_R3_1NT_3NT"))

        # 3. 1S - P - 2S (5 HCP + shortness) - P - 4S (19 total pts)
        resp_2s_short = Hand.from_string("SQ83 H98642 DK973 C")
        opener_strong = Hand.from_string("SAKJT5 HAK3 DJ5 CA84")
        c_s1, _ = b7.choose_call(resp_2s_short, _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_s1), "2S")
        c_s2, _ = b7.choose_call(opener_strong, _calls("1S", "PASS", "2S", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_s2), "4S")

        # 4. 1S - P - 2NT (Jacoby) - P - 3C (short) - P - 4S
        resp_j2nt = Hand.from_string("SKJ84 HAQ6 DQT53 CJ2")   # 13 HCP
        opener_short_c = Hand.from_string("SAQ732 HK84 DAJ74 C4")
        c_j1, _ = b7.choose_call(resp_j2nt, _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_j1), "2NT")
        c_j2, e_j2 = b7.choose_call(opener_short_c, _calls("1S", "PASS", "2NT", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual((str(c_j2), e_j2.rule_id), ("3C", "BS_1M_J2NT_SHORT"))
        c_j3, e_j3 = b7.choose_call(resp_j2nt, _calls("1S", "PASS", "2NT", "PASS", "3C", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual((str(c_j3), e_j3.rule_id), ("4S", "BS_1M_R3_J2NT_4M"))

        # 5. 1H - P - 1S - P - 2S - P - 4S
        opener_4s = Hand.from_string("SA982 HAKJ73 D84 C93")
        resp_1s_gf = Hand.from_string("SKJT75 H4 DAKT5 CQT4")
        c_h1, _ = b7.choose_call(resp_1s_gf, _calls("1H", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_h1), "1S")
        c_h2, _ = b7.choose_call(opener_4s, _calls("1H", "PASS", "1S", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_h2), "2S")
        c_h3, _ = b7.choose_call(resp_1s_gf, _calls("1H", "PASS", "1S", "PASS", "2S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c_h3), "4S")

        # 6. choose_call_fast matches choose_call identically
        for h_obj, hist_obj, st_seat in (
            (resp_2h, _calls("1S", "PASS"), Seat.SOUTH),
            (opener_1s, _calls("1S", "PASS", "2H", "PASS"), Seat.NORTH),
            (Hand.from_string("SAKQ94 HK32 D942 C83"), _calls("1S", "2H", "2S", "3H"), Seat.NORTH),
        ):
            c_full, e_full = b7.choose_call(h_obj, hist_obj, st_seat, Seat.NORTH)
            base_c = parse_call(e_full.fallback_explanation.call_str)
            c_fast = b7.choose_call_fast(h_obj, hist_obj, st_seat, Seat.NORTH, Vulnerability.NONE, base_c)
            self.assertEqual(c_fast, c_full)

        # 7. BayesianSingleDummyBidder with use_belief_bidder=True, use_belief_rollouts=True
        bs_roll = BayesianSingleDummyBidder(
            self.dsl_path,
            num_worlds=4,
            pool_size=40,
            use_belief_bidder=True,
            belief_rule_flags={"core_1suit_system": True},
            use_belief_rollouts=True,
            belief_rollout_stage_b_only=False,
        )
        c_br, exp_br = bs_roll.decide_with_explanation(
            Hand.from_string("SAKQ94 HK32 D942 C83"),
            _calls("1S", "2H", "2S", "3H"),
            Seat.NORTH,
            Seat.NORTH,
        )
        self.assertIsNotNone(c_br)
        self.assertTrue(exp_br.to_cot_str().startswith("EXPLANATION"))

    def test_later_round_guard_vetoes_and_tko_1nt_rebid(self):
        # 1. Strong balanced 1NT rebid after Takeout X (Board 3 Open)
        south_20 = Hand.from_string("SA965 HA97 DKQ9 CAK7")
        fake_1s = BidExplanation(
            call_idx=4, call_str="1S", rule_idx=1,
            rule_id="BD_later_cont_P242_JPS_G5_total_points_14_1S", priority=11.0,
        )
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_1s):
            c_1nt, exp_1nt = self.bidder.choose_call(
                south_20, _calls("PASS", "1C", "X", "PASS", "1H", "PASS"), Seat.SOUTH, Seat.NORTH
            )
        self.assertEqual(str(c_1nt), "1NT")
        self.assertEqual(exp_1nt.rule_id, "BS_TKO_STRONG_1NT_REBID")

        # 2. Veto 2C into opponent's 1C opening with <=11 HCP and passed partner (Board 7 Closed)
        east_10 = Hand.from_string("SK93 H2 DK75 CKJ9752")
        fake_2c = BidExplanation(
            call_idx=6, call_str="2C", rule_idx=1,
            rule_id="BD_later_cont_P203_JPS_G6_opp_suit_stoppers_1_2C", priority=11.0,
        )
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_2c):
            c_p1, exp_p1 = self.bidder.choose_call(
                east_10, _calls("PASS", "PASS", "1C", "PASS", "1D"), Seat.EAST, Seat.NORTH
            )
        self.assertEqual(str(c_p1), "PASS")
        self.assertEqual(exp_p1.rule_id, "BS_LATER_OPP_SUIT_VETO")

        # 3. Veto 2NT in competition with <11 HCP and passed partner
        west_10 = Hand.from_string("SAJ84 HT754 DAJ93 C6")
        fake_2nt = BidExplanation(
            call_idx=10, call_str="2NT", rule_idx=1,
            rule_id="BD_later_cont_P676", priority=10.0,
        )
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_2nt):
            c_p2, exp_p2 = self.bidder.choose_call(
                west_10, _calls("PASS", "PASS", "1C", "PASS", "1D", "2C", "PASS"), Seat.WEST, Seat.NORTH
            )
        self.assertEqual(str(c_p2), "PASS")
        self.assertEqual(exp_p2.rule_id, "BS_LATER_2NT_VETO")

        # 4. Veto 3NT when comb_max < 24 and hand.hcp < 17
        fake_3nt = BidExplanation(
            call_idx=15, call_str="3NT", rule_idx=1,
            rule_id="BD_later_cont_P713", priority=10.0,
        )
        with patch.object(self.bidder.tree_dsl, "explain_hand", return_value=fake_3nt):
            c_p3, exp_p3 = self.bidder.choose_call(
                east_10,
                _calls("PASS", "PASS", "1C", "PASS", "1D", "2C", "PASS", "2NT", "PASS"),
                Seat.EAST, Seat.NORTH,
            )
        self.assertEqual(str(c_p3), "PASS")
        self.assertEqual(exp_p3.rule_id, "BS_LATER_3NT_VETO")

    def test_distributional_slam_rkcb_and_rkcb_step_safety(self):
        tdsl_path = os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
        tdsl_bidder = BeliefStateBidder(tdsl_path)

        # Board 5 Closed: 1S - (3D) - 3S - P -> East (3 losers, void in D) bids 4NT -> West 5H -> East 6S
        east_slam = Hand.from_string("SAQJ9742 HAK D CK986")
        west_3s = Hand.from_string("SK653 HJ86 DA854 CJ3")
        south_wjo = Hand.from_string("S H7542 DKQT732 CQ54")

        c_wjo, _ = tdsl_bidder.choose_call(
            south_wjo, _calls("PASS", "1S"), Seat.SOUTH, Seat.NORTH, Vulnerability.NS
        )
        self.assertEqual(str(c_wjo), "3D")

        c_4nt, _ = tdsl_bidder.choose_call(
            east_slam, _calls("PASS", "1S", "3D", "3S", "PASS"), Seat.EAST, Seat.NORTH, Vulnerability.NS
        )
        self.assertEqual(str(c_4nt), "4NT")

        c_5h, _ = tdsl_bidder.choose_call(
            west_3s, _calls("PASS", "1S", "3D", "3S", "PASS", "4NT", "PASS"), Seat.WEST, Seat.NORTH, Vulnerability.NS
        )
        self.assertEqual(str(c_5h), "5H")

        c_6s, _ = tdsl_bidder.choose_call(
            east_slam, _calls("PASS", "1S", "3D", "3S", "PASS", "4NT", "PASS", "5H", "PASS"), Seat.EAST, Seat.NORTH, Vulnerability.NS
        )
        self.assertEqual(str(c_6s), "6S")

        # Non-distributional veto after partner's 5D RKCB answer must sign off in 5S, NEVER pass 5D
        east_bal_under = Hand.from_string("SAKQ84 HKQ3 D742 C84")
        fake_6s = BidExplanation(call_idx=28, call_str="6S", rule_idx=1, rule_id="TEST_6S", priority=10.0)
        with patch.object(tdsl_bidder.tree_dsl, "explain_hand", return_value=fake_6s):
            c_5s, exp_5s = tdsl_bidder.choose_call(
                east_bal_under,
                _calls("PASS", "1S", "3D", "3S", "PASS", "4NT", "PASS", "5D", "PASS"),
                Seat.EAST, Seat.NORTH, Vulnerability.NS,
            )
        self.assertEqual(str(c_5s), "5S")
        self.assertEqual(exp_5s.rule_id, "BS_SLAM_VETO")

    def test_tdsl_hybrid_fallback_only_on_unmatched_nodes(self):
        tdsl_path = os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")

        class _StubFallback:
            def __init__(self, ret_call):
                self.ret_call = ret_call
                self.calls = 0

            def best_action(self, hand, history, my_seat, dealer, vuln):
                self.calls += 1
                return self.ret_call

        # 1. Explicit TDSL -> PASS rule (is_fallback=False, e.g. 1S - 4 HCP -> S1_PASS) must NOT call fallback_bidder
        stub1 = _StubFallback(parse_call("2S"))
        b1 = BeliefStateBidder(tdsl_path, fallback_bidder=stub1)
        flat_hand = Hand.from_string("S84 H973 DQT64 C9532")
        c1, e1 = b1.choose_call(flat_hand, _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(c1), "PASS")
        self.assertEqual(e1.source, "dsl_fallback")
        self.assertEqual(stub1.calls, 0)

        # 2. Unmatched TDSL node (is_fallback=True, non-forcing) DOES call fallback_bidder
        fake_fb = BidExplanation(call_idx=0, call_str="PASS", rule_idx=None, rule_id="FALLBACK_PASS", priority=0.0)
        with patch.object(b1.tree_dsl, "explain_hand", return_value=fake_fb):
            c2, e2 = b1.choose_call(
                Hand.from_string("SAQJ84 HK72 D94 C832"),
                _calls("1D", "1H", "2D", "PASS"),
                Seat.NORTH,
                Seat.NORTH,
            )
        self.assertEqual(str(c2), "2S")
        self.assertEqual(e2.source, "hybrid_fallback")
        self.assertEqual(e2.rule_id, "HYB_FALLBACK")
        self.assertEqual(stub1.calls, 1)
        self.assertEqual(b1.fallback_bid_count, 1)

        # 3. Illegal fallback call (e.g. 1C after 2H) is clamped safely to PASS
        stub_illegal = _StubFallback(parse_call("1C"))
        b2 = BeliefStateBidder(tdsl_path, fallback_bidder=stub_illegal)
        with patch.object(b2.tree_dsl, "explain_hand", return_value=fake_fb):
            c3, e3 = b2.choose_call(
                flat_hand, _calls("2H", "PASS", "PASS"), Seat.WEST, Seat.NORTH
            )
        self.assertEqual(str(c3), "PASS")
        self.assertEqual(e3.source, "hybrid_fallback")
        self.assertEqual(stub_illegal.calls, 1)

        # 4. Belief guards (e.g. BS_TKO_STRONG_1NT_REBID) inspect and override fallback proposal (1S -> 1NT)
        stub_1s = _StubFallback(parse_call("1S"))
        b3 = BeliefStateBidder(tdsl_path, fallback_bidder=stub_1s)
        south_20 = Hand.from_string("SA965 HA97 DKQ9 CAK7")
        with patch.object(b3.tree_dsl, "explain_hand", return_value=fake_fb):
            c4, e4 = b3.choose_call(
                south_20, _calls("PASS", "1C", "X", "PASS", "1H", "PASS"), Seat.SOUTH, Seat.NORTH
            )
        self.assertEqual(str(c4), "1NT")
        self.assertEqual(e4.source, "belief_rule")
        self.assertEqual(e4.rule_id, "BS_TKO_STRONG_1NT_REBID")
        self.assertEqual(stub_1s.calls, 1)


if __name__ == "__main__":
    unittest.main()
