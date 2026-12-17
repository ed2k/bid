"""Targeted regression tests for postmortem-driven play improvements."""
from __future__ import annotations

import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bid.belief_bidder import BeliefStateBidder
from bid.belief_state import AuctionBeliefState
from bid.bid_result import check_requires_against_hand, explain_fallback_bid
from bid.brill.convert import parse_call
from bid.eval_vs_dds import build_deals
from bid.features import BridgeFeatures
from bid.models import Call, CallType, Card, Hand, Rank, Seat, Strain, Suit
from bid.play_hybrid import PlayContext, choose_card
from bid.tree_dsl import load_tree_dsl


class PlayImprovementsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.deals = build_deals(24, seed=90210, include_stratified=False)
        cls.bidder = BeliefStateBidder(os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"))

    def test_dont_overtake_partner_winner_bd7_t2(self) -> None:
        """Bd 7 Closed T2.3: Partner (E) led SK, South played S2; West (AJ84) must NOT overtake with SA."""
        d7 = self.deals[6]
        calls = [parse_call(x) for x in "PASS PASS 1C PASS 1D PASS 1H PASS 2H PASS PASS PASS".split()]
        played = [
            (Seat.WEST, Card(Suit.CLUBS, Rank.SIX)),
            (Seat.NORTH, Card(Suit.CLUBS, Rank.THREE)),
            (Seat.EAST, Card(Suit.CLUBS, Rank.JACK)),
            (Seat.SOUTH, Card(Suit.CLUBS, Rank.FOUR)),
            (Seat.EAST, Card(Suit.SPADES, Rank.KING)),
            (Seat.SOUTH, Card(Suit.SPADES, Rank.TWO)),
        ]
        ctx = PlayContext(
            known_hands={
                Seat.WEST: list(d7.hands[Seat.WEST].cards),
                Seat.NORTH: list(d7.hands[Seat.NORTH].cards),
            },
            to_play=Seat.WEST,
            level=2,
            strain=Strain.HEARTS,
            declarer=Seat.SOUTH,
            doubled=0,
            vuln=d7.vuln,
            dealer=d7.dealer,
            calls=calls,
            played=played,
            trick=played[4:],
        )
        res = choose_card(ctx, num_worlds=6, seed=2024)
        self.assertIsNotNone(res)
        self.assertNotEqual(res.card, Card(Suit.SPADES, Rank.ACE))
        self.assertIn(res.card, (Card(Suit.SPADES, Rank.FOUR), Card(Suit.SPADES, Rank.EIGHT)))

    def test_nt_opening_lead_prior_bd6_closed(self) -> None:
        """Bd 6 Closed T1.1: East (KJT862 clubs) vs 3NT should lead a club over D9."""
        d6 = self.deals[5]
        calls = [parse_call(x) for x in "PASS PASS 1S PASS 1NT PASS 3NT PASS PASS PASS".split()]
        ctx = PlayContext(
            known_hands={Seat.EAST: list(d6.hands[Seat.EAST].cards)},
            to_play=Seat.EAST,
            level=3,
            strain=Strain.NT,
            declarer=Seat.NORTH,
            doubled=0,
            vuln=d6.vuln,
            dealer=d6.dealer,
            calls=calls,
            played=[],
            trick=[],
        )
        res = choose_card(ctx, num_worlds=6, seed=2024)
        self.assertIsNotNone(res)
        self.assertEqual(res.card.suit, Suit.CLUBS)
        self.assertGreaterEqual(res.num_worlds, 18)

    def test_opening_lead_world_boost_bd4_open(self) -> None:
        """Bd 4 Open T1.1: South vs 4H(E) with boosted opening-lead worlds avoids losing DT lead."""
        d4 = self.deals[3]
        calls = [parse_call(x) for x in "PASS 1H PASS 3H PASS 4H PASS PASS PASS".split()]
        ctx = PlayContext(
            known_hands={Seat.SOUTH: list(d4.hands[Seat.SOUTH].cards)},
            to_play=Seat.SOUTH,
            level=4,
            strain=Strain.HEARTS,
            declarer=Seat.EAST,
            doubled=0,
            vuln=d4.vuln,
            dealer=d4.dealer,
            calls=calls,
            played=[],
            trick=[],
        )
        res = choose_card(ctx, num_worlds=6, seed=2024)
        self.assertIsNotNone(res)
        self.assertGreaterEqual(res.num_worlds, 18)
        self.assertNotEqual(res.card.suit, Suit.DIAMONDS)

    def test_belief_state_simple_2level_overcall_after_raise(self) -> None:
        """1D - PASS - 2D - 2H is a simple 2-level overcall, NOT WEAK_JUMP_OVERCALL."""
        calls_raised = [parse_call(x) for x in "1D PASS 2D 2H PASS PASS PASS".split()]
        st_raised = AuctionBeliefState.from_auction(calls_raised, dealer=Seat.NORTH, vuln=0)
        mean_2h = st_raised.sequence_log[3]
        self.assertEqual(mean_2h.category, "OVERCALL_2_SUIT")
        self.assertEqual(mean_2h.hcp_range, (10, 17))

        calls_jump = [parse_call(x) for x in "1D 2H PASS PASS PASS".split()]
        st_jump = AuctionBeliefState.from_auction(calls_jump, dealer=Seat.NORTH, vuln=0)
        self.assertEqual(st_jump.sequence_log[1].category, "WEAK_JUMP_OVERCALL")
        self.assertEqual(st_jump.sequence_log[1].hcp_range, (5, 10))

    def test_early_game_declarer_non_lead_boost_bd11_t3(self) -> None:
        """Bd 11 Closed T3.2: 4S(E) on JD lead with AQ7 in hand boosts to >=16 worlds and plays QD."""
        d11 = self.deals[10]
        calls = [parse_call(x) for x in "1H 1S PASS 2S X 4S PASS PASS PASS".split()]
        played = [
            (Seat.SOUTH, Card(Suit.HEARTS, Rank.THREE)),
            (Seat.WEST, Card(Suit.HEARTS, Rank.SIX)),
            (Seat.NORTH, Card(Suit.HEARTS, Rank.SEVEN)),
            (Seat.EAST, Card(Suit.HEARTS, Rank.FOUR)),
            (Seat.NORTH, Card(Suit.HEARTS, Rank.ACE)),
            (Seat.EAST, Card(Suit.HEARTS, Rank.FIVE)),
            (Seat.SOUTH, Card(Suit.HEARTS, Rank.NINE)),
            (Seat.WEST, Card(Suit.HEARTS, Rank.TEN)),
            (Seat.NORTH, Card(Suit.DIAMONDS, Rank.JACK)),
        ]
        ctx = PlayContext(
            known_hands={
                Seat.EAST: list(d11.hands[Seat.EAST].cards),
                Seat.WEST: list(d11.hands[Seat.WEST].cards),
            },
            to_play=Seat.EAST,
            level=4,
            strain=Strain.SPADES,
            declarer=Seat.EAST,
            doubled=0,
            vuln=d11.vuln,
            dealer=d11.dealer,
            calls=calls,
            played=played,
            trick=played[8:],
        )
        res = choose_card(ctx, num_worlds=6, seed=2024 + 9 * 19)
        self.assertIsNotNone(res)
        self.assertGreaterEqual(res.num_worlds, 16)
        self.assertEqual(res.card, Card(Suit.DIAMONDS, Rank.QUEEN))

    def test_def_mid_lead_master_winner_bd13_t6(self) -> None:
        """Bd 13 Closed T6.1: West on lead vs 3D(N) cashes master heart AH/KH instead of QS."""
        d13 = self.deals[12]
        calls = [parse_call(x) for x in "1D PASS 2D 2H 2S PASS 3D PASS PASS PASS".split()]
        played = [
            (Seat.EAST, Card(Suit.CLUBS, Rank.EIGHT)),
            (Seat.SOUTH, Card(Suit.CLUBS, Rank.THREE)),
            (Seat.WEST, Card(Suit.CLUBS, Rank.TWO)),
            (Seat.NORTH, Card(Suit.CLUBS, Rank.ACE)),
            (Seat.NORTH, Card(Suit.DIAMONDS, Rank.ACE)),
            (Seat.EAST, Card(Suit.DIAMONDS, Rank.THREE)),
            (Seat.SOUTH, Card(Suit.DIAMONDS, Rank.TWO)),
            (Seat.WEST, Card(Suit.DIAMONDS, Rank.FIVE)),
            (Seat.NORTH, Card(Suit.DIAMONDS, Rank.SIX)),
            (Seat.EAST, Card(Suit.DIAMONDS, Rank.NINE)),
            (Seat.SOUTH, Card(Suit.DIAMONDS, Rank.KING)),
            (Seat.WEST, Card(Suit.DIAMONDS, Rank.SEVEN)),
            (Seat.SOUTH, Card(Suit.DIAMONDS, Rank.EIGHT)),
            (Seat.WEST, Card(Suit.DIAMONDS, Rank.JACK)),
            (Seat.NORTH, Card(Suit.DIAMONDS, Rank.FOUR)),
            (Seat.EAST, Card(Suit.DIAMONDS, Rank.QUEEN)),
            (Seat.EAST, Card(Suit.HEARTS, Rank.TEN)),
            (Seat.SOUTH, Card(Suit.HEARTS, Rank.SEVEN)),
            (Seat.WEST, Card(Suit.HEARTS, Rank.QUEEN)),
            (Seat.NORTH, Card(Suit.HEARTS, Rank.TWO)),
        ]
        ctx = PlayContext(
            known_hands={
                Seat.WEST: list(d13.hands[Seat.WEST].cards),
                Seat.SOUTH: list(d13.hands[Seat.SOUTH].cards),
            },
            to_play=Seat.WEST,
            level=3,
            strain=Strain.DIAMONDS,
            declarer=Seat.NORTH,
            doubled=0,
            vuln=d13.vuln,
            dealer=d13.dealer,
            calls=calls,
            played=played,
            trick=[],
        )
        res = choose_card(ctx, num_worlds=6, seed=2024 + 20 * 19)
        self.assertIsNotNone(res)
        self.assertIn(
            res.card,
            (Card(Suit.HEARTS, Rank.ACE), Card(Suit.HEARTS, Rank.KING)),
        )

    def test_suitc_unblocks_diamonds_bd9_t6(self) -> None:
        """Bd 9 Closed T6.1: SuitC prefers 8D/7D/6D over DT when leading AQT876 opposite K9."""
        d9 = self.deals[8]
        calls = [parse_call(x) for x in "PASS 2D PASS 3NT PASS PASS PASS".split()]
        played = [
            (Seat.NORTH, Card(Suit.SPADES, Rank.KING)),
            (Seat.EAST, Card(Suit.SPADES, Rank.FOUR)),
            (Seat.SOUTH, Card(Suit.SPADES, Rank.TWO)),
            (Seat.WEST, Card(Suit.SPADES, Rank.ACE)),
            (Seat.WEST, Card(Suit.HEARTS, Rank.ACE)),
            (Seat.NORTH, Card(Suit.HEARTS, Rank.SEVEN)),
            (Seat.EAST, Card(Suit.HEARTS, Rank.TWO)),
            (Seat.SOUTH, Card(Suit.HEARTS, Rank.FOUR)),
            (Seat.WEST, Card(Suit.HEARTS, Rank.KING)),
            (Seat.NORTH, Card(Suit.HEARTS, Rank.FIVE)),
            (Seat.EAST, Card(Suit.HEARTS, Rank.THREE)),
            (Seat.SOUTH, Card(Suit.CLUBS, Rank.THREE)),
            (Seat.WEST, Card(Suit.HEARTS, Rank.JACK)),
            (Seat.NORTH, Card(Suit.HEARTS, Rank.TEN)),
            (Seat.EAST, Card(Suit.HEARTS, Rank.SIX)),
            (Seat.SOUTH, Card(Suit.CLUBS, Rank.SIX)),
            (Seat.WEST, Card(Suit.HEARTS, Rank.NINE)),
            (Seat.NORTH, Card(Suit.CLUBS, Rank.FOUR)),
            (Seat.EAST, Card(Suit.HEARTS, Rank.QUEEN)),
            (Seat.SOUTH, Card(Suit.SPADES, Rank.SIX)),
        ]
        ctx = PlayContext(
            known_hands={
                Seat.EAST: list(d9.hands[Seat.EAST].cards),
                Seat.WEST: list(d9.hands[Seat.WEST].cards),
            },
            to_play=Seat.EAST,
            level=3,
            strain=Strain.NT,
            declarer=Seat.WEST,
            doubled=0,
            vuln=d9.vuln,
            dealer=d9.dealer,
            calls=calls,
            played=played,
            trick=[],
        )
        res = choose_card(ctx, num_worlds=6, seed=2024 + 20 * 19, use_suitc=True)
        self.assertIsNotNone(res)
        self.assertIn(
            res.card,
            (
                Card(Suit.DIAMONDS, Rank.EIGHT),
                Card(Suit.DIAMONDS, Rank.SEVEN),
                Card(Suit.DIAMONDS, Rank.SIX),
            ),
        )

    def test_bd17_20hcp_5card_minor_opens_1c_not_2c(self) -> None:
        """Bd 17 North (20 HCP, LTC=4, 4135): open 1C rather than preempting spade fit with 2C."""
        d17 = self.deals[16]
        c, _ = self.bidder.choose_call(d17.hands[Seat.NORTH], [], Seat.NORTH, d17.dealer, d17.vuln)
        self.assertEqual(str(c), "1C")

    def test_bd18_dbl_2h_2s_monster_3card_support_bids_4s(self) -> None:
        """Bd 18 West (23 HCP, AKJ spades) over partner's 2S advance must bid 4S, not PASS."""
        d18 = self.deals[17]
        hist = [parse_call(x) for x in "PASS PASS 2H X PASS 2S PASS".split()]
        c, _ = self.bidder.choose_call(d18.hands[Seat.WEST], hist, Seat.WEST, d18.dealer, d18.vuln)
        self.assertEqual(str(c), "4S")

    def test_bd22_2c_2d_2nt_3h_completes_transfer_to_3s(self) -> None:
        """Bd 22 North after 2C-2D-2NT-3H (Jacoby transfer to S) completes to 3S."""
        d22 = self.deals[21]
        hist = [parse_call(x) for x in "2C PASS 2D PASS 2NT PASS 3H PASS".split()]
        c, _ = self.bidder.choose_call(d22.hands[Seat.NORTH], hist, Seat.NORTH, d22.dealer, d22.vuln)
        self.assertEqual(str(c), "3S")

    def test_bd23_rule_of_20_strong_5card_spades_opens_1s(self) -> None:
        """Bd 23 East (11 HCP, 5S-4D, AQJ92 spades, 2.0 QT): Rule-of-20 opens 1S."""
        d23 = self.deals[22]
        hist = [parse_call("PASS")]
        c, _ = self.bidder.choose_call(d23.hands[Seat.EAST], hist, Seat.EAST, d23.dealer, d23.vuln)
        self.assertEqual(str(c), "1S")

    def test_bd21_trick1_3nt_declarer_wins_ha(self) -> None:
        """Bd 21 Open T1.4: 3NT(S) boosts Trick-1 declarer worlds (>=32) and wins HA."""
        d21 = self.deals[20]
        calls = [parse_call(x) for x in "PASS PASS 1D PASS 1S PASS 2NT PASS 3NT PASS PASS PASS".split()]
        played = [
            (Seat.WEST, Card(Suit.HEARTS, Rank.TWO)),
            (Seat.NORTH, Card(Suit.HEARTS, Rank.FOUR)),
            (Seat.EAST, Card(Suit.HEARTS, Rank.JACK)),
        ]
        ctx = PlayContext(
            known_hands={
                Seat.SOUTH: list(d21.hands[Seat.SOUTH].cards),
                Seat.NORTH: list(d21.hands[Seat.NORTH].cards),
            },
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
            doubled=0,
            vuln=d21.vuln,
            dealer=d21.dealer,
            calls=calls,
            played=played,
            trick=played,
        )
        res = choose_card(ctx, num_worlds=6, seed=2024 + 3 * 19)
        self.assertIsNotNone(res)
        self.assertGreaterEqual(res.num_worlds, 32)
        self.assertEqual(res.card, Card(Suit.HEARTS, Rank.ACE))

    def test_bd22_third_hand_covers_non_master_partner_card(self) -> None:
        """Bd 22 Open T4.3: 3rd-hand declarer covers dummy's TC with KC/AC when JC is unseen."""
        d22 = self.deals[21]
        calls = [
            parse_call(x)
            for x in "2C PASS 2D PASS 2NT PASS 3H PASS 3S PASS 4S PASS PASS PASS".split()
        ]
        played = [
            (Seat.EAST, Card(Suit.CLUBS, Rank.FIVE)),
            (Seat.SOUTH, Card(Suit.CLUBS, Rank.TWO)),
            (Seat.WEST, Card(Suit.CLUBS, Rank.NINE)),
            (Seat.NORTH, Card(Suit.CLUBS, Rank.QUEEN)),
            (Seat.NORTH, Card(Suit.SPADES, Rank.ACE)),
            (Seat.EAST, Card(Suit.SPADES, Rank.TWO)),
            (Seat.SOUTH, Card(Suit.SPADES, Rank.FOUR)),
            (Seat.WEST, Card(Suit.SPADES, Rank.SEVEN)),
            (Seat.NORTH, Card(Suit.SPADES, Rank.JACK)),
            (Seat.EAST, Card(Suit.SPADES, Rank.THREE)),
            (Seat.SOUTH, Card(Suit.SPADES, Rank.KING)),
            (Seat.WEST, Card(Suit.SPADES, Rank.EIGHT)),
            (Seat.SOUTH, Card(Suit.CLUBS, Rank.TEN)),
            (Seat.WEST, Card(Suit.CLUBS, Rank.SIX)),
        ]
        ctx = PlayContext(
            known_hands={
                Seat.NORTH: list(d22.hands[Seat.NORTH].cards),
                Seat.SOUTH: list(d22.hands[Seat.SOUTH].cards),
            },
            to_play=Seat.NORTH,
            level=4,
            strain=Strain.SPADES,
            declarer=Seat.NORTH,
            doubled=0,
            vuln=d22.vuln,
            dealer=d22.dealer,
            calls=calls,
            played=played,
            trick=played[12:],
        )
        res = choose_card(ctx, num_worlds=6, seed=2024 + 14 * 19, use_suitc=True)
        self.assertIsNotNone(res)
        self.assertIn(
            res.card,
            (Card(Suit.CLUBS, Rank.KING), Card(Suit.CLUBS, Rank.ACE)),
        )

    def test_bd17_reopening_x_1s_20hcp_bids_4s(self) -> None:
        """Bd 17 North (20 HCP, 4 spades) over 1C-1H-P-P-X-P-1S-P raises to 4S."""
        d17 = self.deals[16]
        hist = [parse_call(x) for x in "1C 1H PASS PASS X PASS 1S PASS".split()]
        c, _ = self.bidder.choose_call(d17.hands[Seat.NORTH], hist, Seat.NORTH, d17.dealer, d17.vuln)
        self.assertEqual(str(c), "4S")

    def test_rkcb_d_kc_and_merged_brill_minus_nodes(self) -> None:
        """BridgeFeatures exposes rkcb_d_kc/rkcb_c_kc and TDSL contains brill_minus + local fixes."""
        d17 = self.deals[16]
        feats = BridgeFeatures.extract_all(d17.hands[Seat.NORTH], [], Seat.NORTH, d17.dealer, d17.vuln)
        self.assertIn("rkcb_d_kc", feats)
        self.assertIn("rkcb_c_kc", feats)

        tree = load_tree_dsl(os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"))
        for expected_node in ("rkcb_diamonds", "mich_vs_1h", "op_sw_1c1h_1nt"):
            self.assertIn(expected_node, tree.nodes)

        with open(os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"), encoding="utf-8") as f:
            tdsl_text = f.read()
        self.assertIn("RULE DBL2H_2S_4S_STRONG:", tdsl_text)
        self.assertIn("RULE REOP_1H_X1S_4S:", tdsl_text)

    def test_requires_opaque_or_and_heart_points(self) -> None:
        """check_requires_against_hand supports HeartPoints and skips opaque-OR false positives."""
        # West hand on Bd 15 has 10 HCP, 3 hearts, 0 singleton -> HeartPoints == 10
        d15 = self.deals[14]
        w_hand = d15.hands[Seat.WEST]
        self.assertEqual(check_requires_against_hand("HeartPoints >= 7", w_hand), [])
        self.assertNotEqual(check_requires_against_hand("HeartPoints >= 15", w_hand), [])

        # North hand with C == 4, HCP == 12 against "Preference(C) or (C >= 3, HCP <= 9)"
        c4_hcp12 = Hand.from_string("S:A42 H:K32 D:Q42 C:KJ42")
        self.assertEqual(
            check_requires_against_hand("Preference(C) or (C >= 3, HCP <= 9)", c4_hcp12),
            [],
        )

    def test_explain_fallback_bid_returns_brill_dict(self) -> None:
        """explain_fallback_bid returns valid Brill payload with ruleSet == hybrid_fallback."""
        hist = [parse_call("1D"), parse_call("PASS"), parse_call("1H"), parse_call("PASS")]
        res = explain_fallback_bid(
            Call(CallType.BID, level=1, strain=Strain.SPADES),
            hist,
            Seat.NORTH,
            dealer=Seat.NORTH,
        )
        payload = res.to_brill_dict()
        self.assertEqual(payload["bid"], "1S")
        self.assertTrue(payload["means"])
        self.assertTrue(payload["explanation"])
        self.assertEqual(payload["ruleSet"], "hybrid_fallback")


if __name__ == "__main__":
    unittest.main()
