"""Tests for auction-meaning -> constrained deal sampling -> DDS probabilities."""
import random
import unittest
from types import SimpleNamespace

from bid.auction_sampler import (
    BidMeaning,
    ContractSpec,
    SampleStats,
    auction_result_probabilities,
    conditions_from_meaning,
    contract_from_auction,
    dd_result_probabilities,
    meanings_from_explanations,
    sample_deals_from_auction,
)
from bid.brill.convert import hand_from_pbn, parse_call
from bid.dds import DDSolver
from bid.models import Card, Hand, Rank, Seat, Strain, Suit
from bid.sampling import Deal
from bid.scoring import Vulnerability, score


N = "AKQ82.AJ4.KT9.76"
E = "J9.KQ98.876.J432"
S = "T73.762.A54.Q985"
W = "654.T53.QJ32.AKT"


def _deal():
    return Deal({Seat.NORTH: hand_from_pbn(N),
                 Seat.EAST: hand_from_pbn(E),
                 Seat.SOUTH: hand_from_pbn(S),
                 Seat.WEST: hand_from_pbn(W)},
                dealer=Seat.NORTH, vuln=Vulnerability.NONE)


class TestAuctionSampler(unittest.TestCase):
    def test_condition_text_and_explanations(self):
        conds = conditions_from_meaning("hcp >= 12 and spade_len >= 5")
        self.assertEqual([(c.key, c.op, c.value) for c in conds],
                         [("hcp", ">=", 12), ("spade_len", ">=", 5)])

        conds2 = conditions_from_meaning("hcp >= 12, spade_len >= 5")
        self.assertEqual(len(conds2), 2)

        class Exp:
            conditions = [SimpleNamespace(feature="hcp", op=">=",
                                          threshold=12)]

        conds3 = conditions_from_meaning(Exp())
        self.assertEqual((conds3[0].key, conds3[0].op, conds3[0].value),
                         ("hcp", ">=", 12))

        auction = [parse_call("1S"), parse_call("PASS")]
        meanings = meanings_from_explanations(
            auction, [Exp(), None], dealer=Seat.NORTH)
        self.assertEqual(meanings[0].seat, Seat.NORTH)
        self.assertEqual(meanings[0].history_before, ())
        self.assertIsNone(meanings[1])

    def test_sample_respects_known_hand_and_meanings(self):
        auction = [parse_call(c) for c in
                   ("1S", "PASS", "2S", "PASS", "4S", "PASS", "PASS", "PASS")]
        meanings = [
            "hcp >= 12, spade_len >= 5",   # N 1S (known, not checked)
            None,
            "hcp >= 6, spade_len >= 3",    # S 2S
            None,
            "hcp >= 12, spade_len >= 5",   # N 4S (known, not checked)
            None, None, None,
        ]
        known = {Seat.NORTH: hand_from_pbn(N)}
        stats = SampleStats()
        deals = sample_deals_from_auction(
            auction, meanings, known, n_samples=12, seed=11, stats=stats)
        self.assertEqual(len(deals), 12)
        self.assertEqual(stats.produced, 12)
        for deal in deals:
            self.assertEqual([str(c) for c in deal.hands[Seat.NORTH].cards],
                             [str(c) for c in known[Seat.NORTH].cards])
            south = deal.hands[Seat.SOUTH]
            self.assertGreaterEqual(south.hcp, 6)
            self.assertGreaterEqual(south.length(Suit.SPADES), 3)
            # all 52 cards are present exactly once
            all_cards = [str(c) for h in deal.hands.values() for c in h.cards]
            self.assertEqual(len(all_cards), 52)
            self.assertEqual(len(set(all_cards)), 52)

    def test_partial_known_cards_are_kept(self):
        auction = [parse_call("1NT"), parse_call("PASS"),
                   parse_call("3NT"), parse_call("PASS"),
                   parse_call("PASS"), parse_call("PASS")]
        known = {Seat.NORTH: Hand([Card(Suit.SPADES, Rank.ACE),
                                   Card(Suit.HEARTS, Rank.KING)])}
        meanings = ["hcp >= 15, hcp <= 17, is_balanced == True",
                    None, "hcp >= 10", None, None, None]
        deals = sample_deals_from_auction(
            auction, meanings, known, n_samples=5, seed=4)
        for deal in deals:
            self.assertEqual(len(deal.hands[Seat.NORTH].cards), 13)
            self.assertIn("AS", [str(c) for c in deal.hands[Seat.NORTH].cards])
            self.assertIn("KH", [str(c) for c in deal.hands[Seat.NORTH].cards])
            self.assertIn(deal.hands[Seat.NORTH].hcp, (15, 16, 17))

    def test_sample_deals_from_explicit_meanings(self):
        records = [
            BidMeaning(Seat.NORTH, "1S", conditions_from_meaning(
                "hcp >= 12, spade_len >= 5"), history_before=()),
            BidMeaning(Seat.SOUTH, "2S", conditions_from_meaning(
                "hcp >= 6, spade_len >= 3"),
                history_before=(parse_call("1S"), parse_call("PASS"))),
        ]
        deals = sample_deals_from_auction(
            [parse_call("1S"), parse_call("PASS"), parse_call("2S")],
            [records[0], None, records[1]],
            {Seat.WEST: hand_from_pbn(W)}, n_samples=3, seed=2)
        self.assertEqual(len(deals), 3)
        from bid.auction_sampler import sample_deals_from_meanings
        deals2 = sample_deals_from_meanings(
            records, {Seat.WEST: hand_from_pbn(W)}, n_samples=3, seed=2)
        self.assertEqual(
            [[str(c) for c in d.hands[s].cards] for d in deals
             for s in Seat],
            [[str(c) for c in d.hands[s].cards] for d in deals2
             for s in Seat])
        for deal in deals2:
            self.assertGreaterEqual(deal.hands[Seat.NORTH].hcp, 12)
            self.assertGreaterEqual(
                deal.hands[Seat.NORTH].length(Suit.SPADES), 5)
            self.assertGreaterEqual(deal.hands[Seat.SOUTH].hcp, 6)

    def test_contract_from_auction_and_dd_probabilities(self):
        deal = _deal()
        auction = [parse_call(c) for c in
                   ("1S", "PASS", "2S", "PASS", "4S", "PASS", "PASS", "PASS")]
        spec = contract_from_auction(auction)
        self.assertEqual(spec.contract_str, "4S")
        self.assertEqual(spec.declarer, Seat.NORTH)

        table = DDSolver.solve_dd_table(deal)
        tricks = table[(Strain.SPADES, Seat.NORTH)]
        result = dd_result_probabilities([deal], spec)
        self.assertEqual(result["n_samples"], 1)
        self.assertEqual(result["expected_tricks"], float(tricks))
        self.assertEqual(result["make_probability"],
                         1.0 if tricks >= 10 else 0.0)
        expected_score = score("4S", False, tricks)
        self.assertEqual(result["expected_score_ns"], float(expected_score))

    def test_end_to_end_auction_probabilities(self):
        auction = [parse_call(c) for c in
                   ("1S", "PASS", "2S", "PASS", "4S", "PASS", "PASS", "PASS")]
        meanings = [
            "hcp >= 12, spade_len >= 5", None,
            "hcp >= 6, spade_len >= 3", None,
            "hcp >= 12, spade_len >= 5", None, None, None,
        ]
        result = auction_result_probabilities(
            auction, meanings, {Seat.NORTH: hand_from_pbn(N)},
            n_samples=8, seed=5, include_dd_table=True)
        self.assertEqual(result["contract"], "4S")
        self.assertEqual(result["declarer"], "N")
        self.assertFalse(result["passed_out"])
        self.assertEqual(result["n_samples"], 8)
        self.assertGreaterEqual(result["make_probability"], 0.0)
        self.assertLessEqual(result["make_probability"], 1.0)
        self.assertEqual(set(result["dd_table"]), {"C", "D", "H", "S", "NT"})
        for strain_cells in result["dd_table"].values():
            self.assertEqual(set(strain_cells), {"N", "E", "S", "W"})

    def test_passed_out_auction(self):
        auction = [parse_call("PASS")] * 4
        result = auction_result_probabilities(
            auction, None, n_samples=2, seed=1)
        self.assertTrue(result["passed_out"])
        self.assertEqual(result["expected_score_ns"], 0.0)


if __name__ == "__main__":
    unittest.main()
