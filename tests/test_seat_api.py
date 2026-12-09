"""Tests for the stateless Brill Seat Robot API engine."""
import os
import unittest

from bid.brill.convert import parse_card, seat_from_letter
from bid.seat_api import (SeatApiEngine, contract_of, parse_ctx,
                          parse_hand, parse_played, parse_vul, to_ctx)

N = "AKQ82.AJ4.KT9.76"
E = "J9.KQ98.876.J432"
S = "T73.762.A54.Q985"
W = "654.T53.QJ32.AKT"
AUCTION = "1S--2S--4S------"


class TestSeatApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = SeatApiEngine(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "system", "brill_jps_diff.tdsl"))

    def test_ctx_roundtrip(self):
        calls = parse_ctx(AUCTION)
        self.assertEqual(len(calls), 8)
        self.assertEqual(to_ctx(calls), AUCTION)
        self.assertEqual(to_ctx(parse_ctx("1S--2H--2S----Db------")),
                         "1S--2H--2S----Db------")

    def test_vulnerability(self):
        self.assertEqual(parse_vul(""), 0)
        self.assertEqual(parse_vul("NS"), 1)
        self.assertEqual(parse_vul("EW"), 2)
        self.assertEqual(parse_vul("Both"), 3)

    def test_contract_of(self):
        self.assertTrue(contract_of(parse_ctx(AUCTION),
                                    seat_from_letter("N"), 2))
        self.assertIsNone(contract_of(parse_ctx("----"),
                                      seat_from_letter("N"), 0))

    def test_bid_has_explanation(self):
        r = self.engine.bid(parse_hand(N), [], seat_from_letter("N"),
                            seat_from_letter("N"), 2)
        self.assertEqual(r["bid"], "1N")
        for k in ("bid", "alert", "means", "requires", "explanation", "ruleSet", "model"):
            self.assertIn(k, r)
        self.assertTrue(r["means"])
        self.assertTrue(r["requires"])
        self.assertIn(" :: ", r["explanation"])
        self.assertTrue(r["ruleSet"])

    def test_lead_from_hand(self):
        r = self.engine.lead(parse_hand(E), parse_ctx(AUCTION),
                             seat_from_letter("E"), seat_from_letter("N"), 2)
        self.assertIn(r["card"],
                      [s + rk for s, chunk in zip("SHDC", E.split("."))
                       for rk in chunk])

    def test_dummy_convention(self):
        # E led HK; dummy (South) owes card 2, asked of declarer North.
        r = self.engine.play(parse_hand(N), parse_hand(S),
                             parse_played("HK"), parse_ctx(AUCTION),
                             seat_from_letter("N"), seat_from_letter("N"), 2)
        self.assertIn(r["card"], ["H7", "H6", "H2"])
        # Then West follows suit from its own hand.
        r = self.engine.play(parse_hand(W), parse_hand(S),
                             parse_played("HKH2"), parse_ctx(AUCTION),
                             seat_from_letter("W"), seat_from_letter("N"), 2)
        self.assertIn(r["card"], ["HT", "H5", "H3"])

    def test_board_over(self):
        played = parse_played("HKH2H3HA" * 13)
        self.assertEqual(len(played), 52)
        r = self.engine.play(parse_hand(N), parse_hand(S), played,
                             parse_ctx(AUCTION), seat_from_letter("N"),
                             seat_from_letter("N"), 2)
        self.assertTrue(r["boardOver"])

    def test_play_emits_opponent_consistency_when_all_opponent_cards_known(self):
        # Play an actual valid 52-card deal where every seat follows suit cleanly
        # so assign_seats recovers all 13 cards per opponent on boardOver.
        from bid.dds import DDSolver
        from bid.eval_vs_dds import build_deals
        from bid.models import Seat
        from bid.seat_api import choose_card, legal_cards

        deal = build_deals(1, seed=7, include_stratified=False)[0]
        calls = parse_ctx(AUCTION)  # N deals: 1S-P-2S-P-4S-P-P-P -> N declarer, S dummy
        hands_rem = {s: list(deal.hands[s].cards) for s in Seat}
        played_cards = []
        from bid.seat_api import derive_play
        con = contract_of(calls, Seat.NORTH, 2)
        lvl, strain, declarer, _ = con
        for _ in range(52):
            to_play, trick = derive_play(played_cards, declarer, strain)
            legal = legal_cards(hands_rem[to_play], trick)
            c = legal[0]
            hands_rem[to_play].remove(c)
            played_cards.append(c)

        r = self.engine.play(
            deal.hands[Seat.NORTH],
            deal.hands[Seat.SOUTH],
            played_cards,
            calls,
            Seat.NORTH,
            Seat.NORTH,
            2,
        )
        self.assertTrue(r["boardOver"])
        self.assertIn("opponentConsistency", r)
        oc = r["opponentConsistency"]
        self.assertEqual(sorted(oc["checked_seats"]), ["EAST", "WEST"])
        self.assertEqual(oc["total_calls_checked"], 4)  # E pass, W pass, E pass, W pass
        self.assertIn("consistency_rate", oc)
        self.assertIn("issues", oc)

    def test_hybrid_lead_and_dummy_play_are_legal(self):
        previous = self.engine.play_mode
        self.engine.play_mode = "hybrid"
        try:
            r = self.engine.lead(parse_hand(E), parse_ctx(AUCTION),
                                 seat_from_letter("E"),
                                 seat_from_letter("N"), 2)
            self.assertIn(r["card"],
                          [s + rk for s, chunk in zip("SHDC", E.split("."))
                           for rk in chunk])
            # E led HK; dummy (South) must follow suit.
            r = self.engine.play(parse_hand(N), parse_hand(S),
                                 parse_played("HK"), parse_ctx(AUCTION),
                                 seat_from_letter("N"),
                                 seat_from_letter("N"), 2)
            self.assertIn(r["card"], ["H7", "H6", "H2"])
        finally:
            self.engine.play_mode = previous

    def test_hybrid_mode_is_opt_in(self):
        from bid.seat_api import SeatApiEngine
        with self.assertRaises(ValueError):
            SeatApiEngine("ignored.dsl", play_mode="bogus")


if __name__ == "__main__":
    unittest.main()
