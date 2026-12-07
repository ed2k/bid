"""Tests for the hybrid (likelihood-weighted PIMC) play chooser."""

import unittest
from unittest import mock

from bid.dds import DDSolver
from bid.eval_vs_dds import build_deals
from bid.models import Call, CallType, Card, Hand, Rank, Seat, Strain, Suit
from bid.play_hybrid import (PlayContext, assign_seats, auction_log_likelihood,
                             choose_card, choose_lead, completed_tricks,
                             hand_metrics, legal_cards_to_play,
                             play_log_likelihood, sample_worlds)
from bid.seat_api import derive_play


_SUIT = {"C": Suit.CLUBS, "D": Suit.DIAMONDS,
         "H": Suit.HEARTS, "S": Suit.SPADES}
_RANK = {"T": 10, "J": 11, "Q": 12, "K": 13, "A": 14}


def card(spec):
    value = spec[1:]
    rank = _RANK[value] if value in _RANK else int(value)
    return Card(_SUIT[spec[0]], Rank(rank))


def make_hand(specs):
    return [card(s) for s in specs]


OPENER_16 = make_hand([
    "SA", "SK", "S2", "S3",
    "HA", "HK", "H2",
    "DQ", "D2", "D3",
    "C2", "C3", "C4",
])
OPENER_6 = make_hand([
    "S2", "S3", "S4", "S5",
    "H2", "H3",
    "D2", "D3", "D4",
    "C2", "C3", "C4", "C5",
])
FILLER = make_hand([
    "S6", "S7", "S8",
    "H4", "H5", "H6",
    "D4", "D5", "D6",
    "C6", "C7", "C8", "C9",
])


class TestHandMetrics(unittest.TestCase):
    def test_hcp_and_shape(self):
        hcp, shape = hand_metrics(make_hand(
            ["SA", "SK", "SQ", "HA", "DK", "C2"]))
        self.assertEqual(hcp, 16)
        # shape is indexed C, D, H, S
        self.assertEqual(shape, [1, 1, 1, 3])


class TestSeatAssignment(unittest.TestCase):
    def test_leader_and_winner_rotation(self):
        played = [card(c) for c in ("S2", "S3", "S4", "S5", "H2")]
        seats = [seat for seat, _ in assign_seats(played, Seat.NORTH, Strain.NT)]
        self.assertEqual(seats, [Seat.EAST, Seat.SOUTH, Seat.WEST,
                                 Seat.NORTH, Seat.NORTH])
        completed = [(seat, c) for seat, c in zip(seats[:4], played[:4])]
        self.assertEqual(completed_tricks(completed, Strain.NT, Seat.NORTH), 1)
        self.assertEqual(completed_tricks(completed, Strain.NT, Seat.EAST), 0)


class TestAuctionLikelihood(unittest.TestCase):
    def _world(self, north):
        return {Seat.NORTH: north, Seat.SOUTH: FILLER,
                Seat.EAST: FILLER, Seat.WEST: FILLER}

    def test_balanced_1nt_opener_scores_better(self):
        calls = [Call(CallType.BID, 1, Strain.NT), Call(CallType.PASS),
                 Call(CallType.PASS), Call(CallType.PASS)]
        good = auction_log_likelihood(self._world(OPENER_16), calls,
                                      Seat.NORTH)
        bad = auction_log_likelihood(self._world(OPENER_6), calls, Seat.NORTH)
        self.assertGreater(good, bad + 5.0)

    def test_strong_two_clubs_prefers_big_hand(self):
        calls = [Call(CallType.BID, 2, Strain.CLUBS), Call(CallType.PASS),
                 Call(CallType.PASS), Call(CallType.PASS)]
        good = auction_log_likelihood(self._world(OPENER_16), calls,
                                      Seat.NORTH)
        bad = auction_log_likelihood(self._world(OPENER_6), calls, Seat.NORTH)
        self.assertGreater(good, bad)

    def _world_at(self, seat, hand):
        world = {s: list(FILLER) for s in Seat}
        world[seat] = hand
        return world

    def test_one_nt_overcall_requires_a_heart_stopper(self):
        calls = [Call(CallType.BID, 1, Strain.HEARTS),
                 Call(CallType.BID, 1, Strain.NT),
                 Call(CallType.PASS), Call(CallType.PASS),
                 Call(CallType.PASS)]
        with_stop = make_hand([
            "S4", "S3", "S2", "HA", "H3", "H2",
            "DQ", "DJ", "D2", "CA", "CK", "CQ", "C3",
        ])
        without_stop = make_hand([
            "SA", "S3", "S2", "H4", "H3", "H2",
            "DQ", "DJ", "D2", "CA", "CK", "CQ", "C3",
        ])
        good = auction_log_likelihood(self._world_at(Seat.EAST, with_stop),
                                      calls, Seat.NORTH)
        bad = auction_log_likelihood(self._world_at(Seat.EAST, without_stop),
                                     calls, Seat.NORTH)
        self.assertGreater(good, bad)

    def test_natural_two_nt_over_weak_two_requires_a_stopper(self):
        calls = [Call(CallType.BID, 2, Strain.SPADES),
                 Call(CallType.BID, 2, Strain.NT),
                 Call(CallType.PASS), Call(CallType.PASS),
                 Call(CallType.PASS)]
        with_stop = make_hand([
            "SA", "S3", "S2", "HQ", "HJ", "H2",
            "D4", "D3", "D2", "CA", "CK", "CQ", "C3",
        ])
        without_stop = make_hand([
            "S4", "S3", "S2", "HQ", "HJ", "H2",
            "DA", "D3", "D2", "CA", "CK", "CQ", "C3",
        ])
        good = auction_log_likelihood(self._world_at(Seat.EAST, with_stop),
                                      calls, Seat.NORTH)
        bad = auction_log_likelihood(self._world_at(Seat.EAST, without_stop),
                                     calls, Seat.NORTH)
        self.assertGreater(good, bad)

    def test_weak_jump_overcall_prefers_seven_card_suit(self):
        calls = [Call(CallType.BID, 1, Strain.SPADES),
                 Call(CallType.BID, 3, Strain.HEARTS),
                 Call(CallType.PASS), Call(CallType.PASS),
                 Call(CallType.PASS)]
        long_hearts = make_hand([
            "S2", "S3", "HK", "HQ", "HJ", "HT", "H9", "H8", "H7",
            "D2", "D3", "D4", "D5",
        ])
        short_hearts = make_hand([
            "S2", "S3", "HK", "HQ", "HJ", "H9", "H8",
            "D2", "D3", "D4", "D5", "C2", "C3",
        ])
        good = auction_log_likelihood(self._world_at(Seat.EAST, long_hearts),
                                      calls, Seat.NORTH)
        bad = auction_log_likelihood(self._world_at(Seat.EAST, short_hearts),
                                     calls, Seat.NORTH)
        self.assertGreater(good, bad)


class TestPlayLikelihood(unittest.TestCase):
    def _world(self, west):
        return {Seat.NORTH: FILLER, Seat.SOUTH: FILLER,
                Seat.EAST: FILLER, Seat.WEST: west}

    def test_low_lead_away_from_ace_is_penalised(self):
        with_ace = make_hand(["SA", "S2", "S3", "H2", "D2", "C2"])
        short = make_hand(["S2", "H2", "H3", "D2", "D3", "C2"])
        lead = [(Seat.WEST, card("S2"))]
        penalised = play_log_likelihood(self._world(with_ace),
                                        Strain.HEARTS, lead)
        rewarded = play_log_likelihood(self._world(short),
                                       Strain.HEARTS, lead)
        self.assertGreater(rewarded, penalised)

    def test_trick_two_honor_continuation_is_inferred(self):
        played = [(Seat.WEST, card("SQ")), (Seat.NORTH, card("S2")),
                  (Seat.EAST, card("S3")), (Seat.SOUTH, card("S4")),
                  (Seat.WEST, card("SJ"))]
        with_ace = make_hand(["SA", "SQ", "SJ", "S5", "H2", "D2", "C2"])
        without_ace = make_hand(["SQ", "SJ", "S5", "H2", "D2", "C2"])
        denies = play_log_likelihood(self._world(with_ace), Strain.NT, played)
        allows = play_log_likelihood(self._world(without_ace),
                                     Strain.NT, played)
        self.assertGreater(allows, denies)

    def test_fourth_hand_cheap_win_denies_touching_honor(self):
        # North leads S5, East covers with ST, South plays S4, West wins with
        # SQ.  If West still holds SJ the cheap queen should be unlikely.
        played = [(Seat.NORTH, card("S5")), (Seat.EAST, card("ST")),
                  (Seat.SOUTH, card("S4")), (Seat.WEST, card("SQ"))]
        with_jack = make_hand([
            "SQ", "SJ", "S9", "S2",
            "HA", "HK", "HQ", "HJ",
            "DA", "DK", "CA", "CK", "C2",
        ])
        without_jack = make_hand([
            "SQ", "S9", "S8", "S2",
            "HA", "HK", "HQ", "HJ",
            "DA", "DK", "CA", "CK", "C2",
        ])

        def likelihood(west):
            return play_log_likelihood(
                self._world(west), Strain.HEARTS, played,
                declarer=Seat.SOUTH, visible={Seat.NORTH},
                actor=Seat.EAST,
            )

        self.assertGreater(likelihood(without_jack), likelihood(with_jack))


class TestWorldSampling(unittest.TestCase):
    def setUp(self):
        self.deal = build_deals(1, 130101)[0]
        self.hands = {s: list(self.deal.hands[s].cards) for s in Seat}

    def test_known_hand_preserved_and_deal_complete(self):
        known = {Seat.WEST: self.hands[Seat.WEST]}
        ctx = PlayContext(known_hands=known, to_play=Seat.WEST, level=3,
                          strain=Strain.NT, declarer=Seat.SOUTH)
        worlds = sample_worlds(ctx, num_worlds=4, seed=11)
        self.assertEqual(len(worlds), 4)
        for world, weight in worlds:
            self.assertGreaterEqual(weight, 0.0)
            self.assertEqual(world[Seat.WEST],
                             self.hands[Seat.WEST])
            for seat in Seat:
                self.assertEqual(len(world[seat]), 13)
            all_cards = [c for seat in Seat for c in world[seat]]
            self.assertEqual(len(all_cards), 52)
            self.assertEqual(len(set(all_cards)), 52)

    def test_seed_is_deterministic(self):
        known = {Seat.WEST: self.hands[Seat.WEST]}
        ctx = PlayContext(known_hands=known, to_play=Seat.WEST, level=3,
                          strain=Strain.NT, declarer=Seat.SOUTH)
        a = sample_worlds(ctx, num_worlds=3, seed=99)
        b = sample_worlds(ctx, num_worlds=3, seed=99)
        self.assertEqual(a, b)

    def test_rejects_wrong_known_hand_size(self):
        ctx = PlayContext(known_hands={Seat.WEST: self.hands[Seat.WEST][:12]},
                          to_play=Seat.WEST, level=3, strain=Strain.NT,
                          declarer=Seat.SOUTH)
        with self.assertRaises(ValueError):
            sample_worlds(ctx, num_worlds=1, seed=1)


class TestDdsBackedPlay(unittest.TestCase):
    def setUp(self):
        self.deal = build_deals(1, 130101)[0]
        self.hands = {s: list(self.deal.hands[s].cards) for s in Seat}

    def test_lead_value_matches_double_dummy(self):
        if DDSolver.solve_board_cards(self.hands,
                                      DDSolver.strain_to_dds_index(Strain.NT),
                                      Seat.WEST.value, []) is None:
            self.skipTest("libdds SolveBoardPBN unavailable")
        ctx = PlayContext(known_hands=self.hands, to_play=Seat.WEST,
                          level=3, strain=Strain.NT, declarer=Seat.SOUTH)
        result = choose_lead(ctx, num_worlds=1, seed=3)
        self.assertIsNotNone(result)
        self.assertIn(result.card, self.hands[Seat.WEST])
        truth = DDSolver.get_tricks(self.deal, Strain.NT, Seat.SOUTH)
        self.assertEqual(int(round(result.expected_declarer_tricks)), truth)

    def test_follows_suit_mid_trick(self):
        lead = card("S3")
        played = [(Seat.WEST, lead)]
        ctx = PlayContext(known_hands=self.hands, to_play=Seat.NORTH,
                          level=3, strain=Strain.NT, declarer=Seat.SOUTH,
                          played=played, trick=played)
        legal = legal_cards_to_play(ctx)
        self.assertTrue(legal)
        self.assertTrue(all(c.suit == Suit.SPADES for c in legal))
        if DDSolver.solve_board_cards(
                self.hands, DDSolver.strain_to_dds_index(Strain.NT),
                Seat.WEST.value, played) is None:
            self.skipTest("libdds SolveBoardPBN unavailable")
        result = choose_card(ctx, num_worlds=1, seed=5)
        self.assertIsNotNone(result)
        self.assertEqual(result.card.suit, Suit.SPADES)

    def test_full_board_matches_double_dummy(self):
        strain, declarer = Strain.SPADES, Seat.NORTH
        if DDSolver.solve_board_cards(
                self.hands, DDSolver.strain_to_dds_index(strain),
                (declarer.value + 1) % 4, []) is None:
            self.skipTest("libdds SolveBoardPBN unavailable")
        flat = []
        for _ in range(52):
            to_play, trick = derive_play(flat, declarer, strain)
            ctx = PlayContext(
                known_hands=self.hands, to_play=to_play, level=4,
                strain=strain, declarer=declarer,
                played=assign_seats(flat, declarer, strain), trick=trick,
            )
            result = choose_card(ctx, num_worlds=1, seed=1)
            self.assertIsNotNone(result)
            flat.append(result.card)
        self.assertEqual(len(flat), 52)
        won = completed_tricks(assign_seats(flat, declarer, strain),
                               strain, declarer)
        self.assertEqual(won, DDSolver.get_tricks(self.deal, strain, declarer))

    def test_choice_is_deterministic(self):
        ctx = PlayContext(known_hands=self.hands, to_play=Seat.WEST,
                          level=3, strain=Strain.NT, declarer=Seat.SOUTH)
        if DDSolver.solve_board_cards(
                self.hands, DDSolver.strain_to_dds_index(Strain.NT),
                Seat.WEST.value, []) is None:
            self.skipTest("libdds SolveBoardPBN unavailable")
        a = choose_lead(ctx, num_worlds=2, seed=17)
        b = choose_lead(ctx, num_worlds=2, seed=17)
        self.assertEqual(a.card, b.card)
        self.assertEqual(a.per_card.keys(), b.per_card.keys())

    def test_solve_board_cards_expands_touching_equals(self):
        hands = {
            Seat.NORTH: Hand.from_string("SAKQJ HAKQ DAKQ C432").cards,
            Seat.EAST: Hand.from_string("S987 H987 D987 C9876").cards,
            Seat.SOUTH: Hand.from_string("S654 H654 D654 CAKQJ").cards,
            Seat.WEST: Hand.from_string("ST32 HJT32 DJT32 CT5").cards,
        }
        scores = DDSolver.solve_board_cards(
            hands, DDSolver.strain_to_dds_index(Strain.NT), Seat.NORTH.value, []
        )
        if scores is None:
            self.skipTest("libdds SolveBoardPBN unavailable")
        returned = {Card(Suit(3 - s), Rank(r)) for s, r, _ in scores}
        self.assertEqual(returned, set(hands[Seat.NORTH]))

        ctx = PlayContext(
            known_hands=hands, to_play=Seat.NORTH, level=1,
            strain=Strain.NT, declarer=Seat.SOUTH,
        )
        res = choose_lead(ctx, num_worlds=1, seed=1)
        self.assertIsNotNone(res)
        self.assertEqual(set(res.per_card.keys()), set(hands[Seat.NORTH]))

    def test_defensive_tie_breaker_minimizes_declarer_tricks(self):
        # Construct two legal defensive choices in West (SA, S2) with identical
        # expected_score (= 0.0) across two weighted 1NT-VUL worlds (weights 10, 9):
        #   - S2: 7 tricks (-90) & 6 tricks (+100)  -> avg score 0.0, avg tricks 6.526
        #   - SA: 10 tricks (-180) & 5 tricks (+200) -> avg score 0.0, avg tricks 7.632
        # Defense must prefer S2 (fewer declarer tricks) on the score tie.
        w_cards = make_hand([
            "SA", "S2", "HK", "HQ", "H2", "DK", "DQ", "D2", "CK", "CQ", "C5", "C4", "C3"
        ])
        world = {
            Seat.WEST: list(w_cards),
            Seat.NORTH: make_hand(["S9", "S8", "S7", "HJ", "H9", "H8", "DJ", "D9", "D8", "CJ", "C9", "C8", "C7"]),
            Seat.EAST: make_hand(["SK", "SQ", "ST", "HT", "H7", "H6", "DT", "D7", "D6", "CT", "C6", "C2", "S6"]),
            Seat.SOUTH: make_hand(["SJ", "S5", "S4", "S3", "HA", "H5", "H4", "H3", "DA", "D5", "D4", "D3", "CA"]),
        }
        ctx = PlayContext(
            known_hands={Seat.WEST: list(w_cards)},
            to_play=Seat.WEST, level=1, strain=Strain.NT, declarer=Seat.SOUTH,
            vuln=2,  # EW non-vul? Wait: South NV vs VUL -> bit 1 is NS vul
        )
        # Ensure South (NS) is vulnerable cleanly via NS=1 bit in Vulnerability
        ctx.vuln = 1
        # DDS suit 0 = Spades; Rank 14 = Ace, Rank 2 = Two.
        mock_scores = [
            [(0, 14, 13 - 10), (0, 2, 13 - 7)],  # World 1 (w=10): SA allows 10, S2 allows 7
            [(0, 14, 13 - 5),  (0, 2, 13 - 6)],  # World 2 (w=9):  SA allows 5,  S2 allows 6
        ]
        with mock.patch("bid.play_hybrid.sample_worlds", return_value=[(world, 10.0), (world, 9.0)]), \
             mock.patch.object(DDSolver, "solve_board_cards", side_effect=mock_scores):
            res = choose_lead(ctx, num_worlds=2, seed=1)
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res.per_card[card("SA")]["expected_score"], 0.0, places=6)
        self.assertAlmostEqual(res.per_card[card("S2")]["expected_score"], 0.0, places=6)
        self.assertEqual(res.card, card("S2"))


if __name__ == "__main__":
    unittest.main()
