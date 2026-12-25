"""Tests for the hybrid (likelihood-weighted PIMC) play chooser."""

import unittest
from unittest import mock

from bid.dds import DDSolver
from bid.eval_vs_dds import build_deals
from bid.models import Call, CallType, Card, Hand, Rank, Seat, Strain, Suit
from bid.play_hybrid import (PlayContext, _apply_suitc_tiebreak, assign_seats,
                             auction_log_likelihood,
                             belief_state_log_likelihood, choose_card,
                             choose_lead, completed_tricks, evaluate,
                             hand_metrics, legal_cards_to_play,
                             play_log_likelihood, sample_worlds)
from bid.seat_api import derive_play
from bid.suitc import SuitCSolver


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

    def test_nt_honour_lead_prefers_length(self):
        # K from KQ98642 is the normal notrump lead; K from KQ doubleton is a
        # last resort.  Both hold the honour combination the lead implies, so
        # only a length term separates them — and without one the sampler can
        # keep the leader short in the suit he just led.
        lead = [(Seat.WEST, card("HK"))]
        long_hearts = make_hand([
            "HK", "HQ", "H9", "H8", "H6", "H4", "H2",
            "S2", "S3", "D2", "D3", "C2", "C3",
        ])
        short_hearts = make_hand([
            "HK", "HQ", "S2", "S3", "S4", "S5", "S6",
            "D2", "D3", "D4", "C2", "C3", "C4",
        ])
        long_l = play_log_likelihood(self._world(long_hearts), Strain.NT, lead)
        short_l = play_log_likelihood(self._world(short_hearts), Strain.NT, lead)
        self.assertGreater(long_l, short_l)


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

    def test_sample_worlds_respects_shown_voids(self):
        w_card = self.hands[Seat.WEST][0]
        led_suit = w_card.suit
        n_card = self.hands[Seat.NORTH][0]
        e_card = next(c for c in self.hands[Seat.EAST] if c.suit != led_suit)
        s_card = self.hands[Seat.SOUTH][0]
        played = [
            (Seat.WEST, w_card),
            (Seat.NORTH, n_card),
            (Seat.EAST, e_card),
            (Seat.SOUTH, s_card),
        ]
        ctx = PlayContext(
            known_hands={
                Seat.NORTH: self.hands[Seat.NORTH],
                Seat.SOUTH: self.hands[Seat.SOUTH],
            },
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
            played=played,
            trick=[],
        )
        worlds = sample_worlds(ctx, num_worlds=8, seed=77)
        self.assertEqual(len(worlds), 8)
        for world, _ in worlds:
            unseen_east = [c for c in world[Seat.EAST] if c != e_card]
            self.assertFalse(any(c.suit == led_suit for c in unseen_east))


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

    def test_evaluate_defensive_total_remaining_accounts_for_defensive_tricks(self):
        # 8 tricks (32 cards) already played: defense won 5, declarer won 3.
        # Only 5 tricks remain. On North's lead (defending 2HX), if DDS returns:
        #   CQ: defense takes 3 of remaining 5 tricks (declarer gets 2 -> 5 total, -500)
        #   D2: defense takes 1 of remaining 5 tricks (declarer gets 4 -> 7 total, -100)
        # Before the fix, total_remaining used 13 - declarer_won = 10 instead of
        # 13 - 8 = 5, inflating expected_declarer_tricks by +5 (to 10 and 12!).
        rem_n = make_hand(["CQ", "C9", "D4", "D2", "S3"])
        rem_e = make_hand(["HJ", "H4", "DJ", "D9", "C7"])
        rem_s = make_hand(["CT", "C8", "C4", "C2", "DT"])
        rem_w = make_hand(["HK", "H6", "DQ", "C3", "S4"])
        # Build 32 distinct valid-shaped cards across 8 tricks (defense won 5, declarer won 3)
        played = [
            (Seat.NORTH, card("SA")), (Seat.EAST, card("S6")), (Seat.SOUTH, card("S9")), (Seat.WEST, card("S5")),
            (Seat.NORTH, card("SK")), (Seat.EAST, card("S7")), (Seat.SOUTH, card("S8")), (Seat.WEST, card("ST")),
            (Seat.NORTH, card("SQ")), (Seat.EAST, card("SJ")), (Seat.SOUTH, card("H7")), (Seat.WEST, card("S2")),
            (Seat.NORTH, card("DK")), (Seat.EAST, card("D5")), (Seat.SOUTH, card("DA")), (Seat.WEST, card("D8")),
            (Seat.SOUTH, card("CJ")), (Seat.WEST, card("CK")), (Seat.NORTH, card("CA")), (Seat.EAST, card("C6")),
            # Declarer EW wins T6-T8:
            (Seat.NORTH, card("H5")), (Seat.EAST, card("H2")), (Seat.SOUTH, card("H9")), (Seat.WEST, card("HT")),
            (Seat.WEST, card("H8")), (Seat.NORTH, card("C5")), (Seat.EAST, card("HQ")), (Seat.SOUTH, card("H3")),
            (Seat.EAST, card("D6")), (Seat.SOUTH, card("D7")), (Seat.WEST, card("HA")), (Seat.NORTH, card("D3")),
        ]
        self.assertEqual(len(played), 32)
        world = {
            Seat.NORTH: [c for s, c in played if s == Seat.NORTH] + rem_n,
            Seat.EAST: [c for s, c in played if s == Seat.EAST] + rem_e,
            Seat.SOUTH: [c for s, c in played if s == Seat.SOUTH] + rem_s,
            Seat.WEST: [c for s, c in played if s == Seat.WEST] + rem_w,
        }
        ctx = PlayContext(
            known_hands={Seat.NORTH: list(world[Seat.NORTH]), Seat.EAST: list(world[Seat.EAST])},
            to_play=Seat.NORTH,
            level=2,
            strain=Strain.HEARTS,
            declarer=Seat.WEST,
            doubled=1,
            vuln=2,  # EW vulnerable
            played=played,
            trick=[],
        )
        # Stub DDSolver.solve_board_cards: on remaining 5 tricks, CQ wins 3 for defense, D2 wins 1.
        mock_scores = [(3, 12, 3), (2, 2, 1)]  # dds_suit 3=Clubs Q=12 -> 3 def; 2=Diamonds 2 -> 1 def
        with mock.patch.object(DDSolver, "solve_board_cards", return_value=mock_scores):
            res = evaluate(ctx, [card("CQ"), card("D2")], [(world, 1.0)])
        self.assertIsNotNone(res)
        self.assertEqual(res.card, card("CQ"))
        # 3 tricks won so far + (5 remaining - 3 def future) = 5.0 declarer tricks (down 3 = +800 for NS)
        self.assertAlmostEqual(res.per_card[card("CQ")]["expected_declarer_tricks"], 5.0, places=6)
        self.assertAlmostEqual(res.per_card[card("D2")]["expected_declarer_tricks"], 7.0, places=6)
        self.assertAlmostEqual(res.per_card[card("CQ")]["make_probability"], 0.0, places=6)

    def test_exact_endgame_enumeration_and_oversampled_ranking(self):
        # 1. Exact endgame enumeration: 10 tricks played (8 unseen cards between E/W: C(8,4)=70 <= 512)
        played = []
        for idx in range(10):
            played.append((Seat.NORTH, self.hands[Seat.NORTH][idx]))
            played.append((Seat.EAST, self.hands[Seat.EAST][idx]))
            played.append((Seat.SOUTH, self.hands[Seat.SOUTH][idx]))
            played.append((Seat.WEST, self.hands[Seat.WEST][idx]))
        calls = [
            Call(CallType.PASS),
            Call(CallType.BID, 1, Strain.SPADES),
            Call(CallType.PASS),
            Call(CallType.PASS),
            Call(CallType.PASS),
        ]
        ctx_end = PlayContext(
            known_hands={
                Seat.NORTH: self.hands[Seat.NORTH],
                Seat.SOUTH: self.hands[Seat.SOUTH],
            },
            to_play=Seat.NORTH,
            level=1,
            strain=Strain.SPADES,
            declarer=Seat.EAST,
            calls=calls,
            dealer=Seat.NORTH,
            played=played,
            trick=[],
        )
        enum_worlds = sample_worlds(ctx_end, num_worlds=6, seed=11)
        # All exact worlds (or capped up to max(target,48)) should be unique and complete
        keys = {
            tuple(sorted((int(c.suit), int(c.rank)) for c in w[Seat.EAST]))
            for w, _ in enum_worlds
        }
        self.assertEqual(len(keys), len(enum_worlds))
        self.assertGreater(len(enum_worlds), 6)

        # 2. Auction-conditioned oversampling improves mean auction_log_likelihood vs 1x
        ctx_open = PlayContext(
            known_hands={Seat.WEST: self.hands[Seat.WEST]},
            to_play=Seat.WEST,
            level=1,
            strain=Strain.SPADES,
            declarer=Seat.NORTH,
            calls=[
                Call(CallType.BID, 1, Strain.SPADES),
                Call(CallType.PASS),
                Call(CallType.BID, 2, Strain.SPADES),
                Call(CallType.PASS),
                Call(CallType.BID, 4, Strain.SPADES),
                Call(CallType.PASS),
                Call(CallType.PASS),
                Call(CallType.PASS),
            ],
            dealer=Seat.NORTH,
        )
        raw_worlds = sample_worlds(ctx_open, num_worlds=8, seed=19, oversample_mult=1)
        over_worlds = sample_worlds(ctx_open, num_worlds=8, seed=19, oversample_mult=60)
        self.assertEqual(len(over_worlds), 8)
        raw_mean = sum(auction_log_likelihood(w, ctx_open.calls, Seat.NORTH) for w, _ in raw_worlds) / 8
        over_mean = sum(auction_log_likelihood(w, ctx_open.calls, Seat.NORTH) for w, _ in over_worlds) / 8
        self.assertGreaterEqual(over_mean, raw_mean)

    def test_suitc_optimal_lead_and_tiebreak(self):
        if not SuitCSolver.is_available():
            self.skipTest("bin/SuitC binary unavailable")
        ranks_full, exp_full = SuitCSolver.optimal_lead_ranks("KT5", "AJ92", "Q87643", leader="s")
        self.assertIn("2", ranks_full)
        self.assertAlmostEqual(exp_full, 3.5121, places=3)

        ranks_partial, _ = SuitCSolver.optimal_lead_ranks("KT", "AJ9", "Q87", leader="s")
        self.assertIn("9", ranks_partial)

        # KT5 (dummy=N) opposite AJ92 (declarer=S) with EW holding Q87643 in Spades
        s_cards = make_hand(["SA", "SJ", "S9", "S2", "HA", "HK", "H2", "DA", "DK", "D2", "CA", "CK", "C2"])
        n_cards = make_hand(["SK", "ST", "S5", "HQ", "HJ", "H3", "DQ", "DJ", "D3", "CQ", "CJ", "C3", "C4"])
        ctx = PlayContext(
            known_hands={Seat.NORTH: n_cards, Seat.SOUTH: s_cards},
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
        )
        evaluated = {
            card("SA"): {"composite_utility": 1.00, "expected_declarer_tricks": 9.20, "expected_score": 600.0, "make_probability": 0.9},
            card("S2"): {"composite_utility": 0.98, "expected_declarer_tricks": 9.10, "expected_score": 590.0, "make_probability": 0.89},
        }
        chosen = _apply_suitc_tiebreak(ctx, evaluated, card("SA"), max_trick_gap=0.35)
        self.assertEqual(chosen, card("S2"))

        # Guard: refuse override when PIMC shows trick loss exceeding max_trick_gap
        evaluated_big_gap = {
            card("SA"): {"composite_utility": 1.00, "expected_declarer_tricks": 9.60, "expected_score": 600.0, "make_probability": 0.9},
            card("S2"): {"composite_utility": 0.80, "expected_declarer_tricks": 9.10, "expected_score": 560.0, "make_probability": 0.8},
        }
        kept = _apply_suitc_tiebreak(ctx, evaluated_big_gap, card("SA"), max_trick_gap=0.35)
        self.assertEqual(kept, card("SA"))

    def test_tiebreak_conserves_trumps_and_honors_off_suit(self):
        # Void in Spades while defending 2H: North led SQ, East played SJ.
        # South holds 9H, 7H (trumps) and QD, 4D (off-suit). If all 4 tie in
        # DDS output, evaluate() must discard lowest non-trump (4D) rather than
        # ruffing partner's SQ with 9H or pitching QD.
        s_cards = make_hand([
            "H9", "H7", "DQ", "D4", "C8", "C7", "C6", "C5", "C4", "C3", "C2", "DA", "DK"
        ])
        world = {
            Seat.SOUTH: list(s_cards),
            Seat.NORTH: make_hand(["SK", "S9", "S8", "HA", "HK", "H2", "DJ", "D9", "D8", "CA", "CK", "CQ", "SQ"]),
            Seat.EAST: make_hand(["SJ", "ST", "S7", "S6", "HQ", "HJ", "H3", "DT", "D7", "D6", "CJ", "CT", "C9"]),
            Seat.WEST: make_hand(["SA", "S5", "S4", "S3", "S2", "HT", "H8", "H6", "H5", "H4", "D5", "D3", "D2"]),
        }
        played = [(Seat.NORTH, card("SQ")), (Seat.EAST, card("SJ"))]
        cands = make_hand(["H9", "H7", "DQ", "D4"])
        ctx = PlayContext(
            known_hands={Seat.SOUTH: list(s_cards)},
            to_play=Seat.SOUTH,
            level=2,
            strain=Strain.HEARTS,
            declarer=Seat.WEST,
            played=played,
            trick=list(played),
        )
        # Rank in DDS: 2..14, Suit index: 3 - suit.value (0=S,1=H,2=D,3=C)
        mock_scores = [[
            (3 - int(c.suit.value), int(c.rank.value), 5)
            for c in cands
        ]]
        with mock.patch.object(DDSolver, "solve_board_cards", side_effect=mock_scores):
            res = evaluate(ctx, cands, [(world, 1.0)])
        self.assertIsNotNone(res)
        self.assertEqual(res.card, card("D4"))

        # When leading (trick=[]), lowest-rank discard conservation is NOT applied.
        lead_cands = make_hand(["DA", "D4"])
        ctx_lead = PlayContext(
            known_hands={Seat.SOUTH: list(s_cards)},
            to_play=Seat.SOUTH,
            level=2,
            strain=Strain.HEARTS,
            declarer=Seat.WEST,
            played=[],
            trick=[],
        )
        lead_scores = [[(3 - int(c.suit.value), int(c.rank.value), 5) for c in lead_cands]]
        with mock.patch.object(DDSolver, "solve_board_cards", side_effect=lead_scores):
            res_lead = evaluate(ctx_lead, lead_cands, [(world, 1.0)])
        self.assertIsNotNone(res_lead)
        self.assertEqual(res_lead.card, card("DA"))

    def test_belief_state_log_likelihood_and_belief_guided_sampling(self):
        from bid.belief_state import AuctionBeliefState

        # 1NT opening by North (15-17 balanced) followed by 3 passes.
        calls_1nt = [
            Call(CallType.BID, 1, Strain.NT),
            Call(CallType.PASS),
            Call(CallType.PASS),
            Call(CallType.PASS),
        ]
        constraints = AuctionBeliefState.from_auction(
            calls_1nt, dealer=Seat.NORTH
        ).to_seat_constraints(hcp_slack=1)

        strong_bal = make_hand([
            "SA", "SQ", "S2", "HK", "HJ", "H4", "DK", "DQ", "D3", "CJ", "C9", "C5", "C2"
        ])  # 16 HCP balanced
        weak_hand = make_hand([
            "S8", "S7", "S6", "S5", "H9", "H8", "H7", "D9", "D8", "D7", "C8", "C7", "C6"
        ])  # 0 HCP, 4-3-3-3
        dummy_fill = make_hand([
            "SK", "SJ", "ST", "HA", "HQ", "HT", "DA", "DJ", "DT", "CA", "CK", "CQ", "CT"
        ])
        used = {id(c) for c in strong_bal}
        del used
        other1 = make_hand(["S9", "S4", "S3", "H6", "H5", "H3", "D6", "D5", "D4", "C4", "C3", "HT", "DT"])
        other2 = make_hand(["S8", "S7", "S6", "S5", "H9", "H8", "H7", "H2", "D9", "D8", "D7", "D2", "C8"])
        ll_strong = belief_state_log_likelihood(
            {Seat.NORTH: strong_bal, Seat.EAST: other1, Seat.SOUTH: dummy_fill, Seat.WEST: other2},
            constraints,
            hidden_seats=[Seat.NORTH],
        )
        ll_weak = belief_state_log_likelihood(
            {Seat.NORTH: weak_hand, Seat.EAST: other1, Seat.SOUTH: dummy_fill, Seat.WEST: other2},
            constraints,
            hidden_seats=[Seat.NORTH],
        )
        self.assertGreater(ll_strong, ll_weak + 5.0)

        # Neural belief-guided sampling: put P(SA in LHO=rel 1) = 0.98, others = 0.01
        south_hand = list(self.hands[Seat.SOUTH])
        # Build legal 52-card probs relative to South (to_play=South -> East=rel 3, North=rel 2, West=rel 1)
        probs = [[0.25, 0.25, 0.25, 0.25] for _ in range(52)]
        unseen_sa = next(c for c in self.hands[Seat.WEST] if c.suit == Suit.SPADES)
        cid_sa = int(unseen_sa.suit.value) * 13 + (int(unseen_sa.rank.value) - 2)
        probs[cid_sa] = [0.00, 0.98, 0.01, 0.01]  # West = rel 1
        ctx_s = PlayContext(
            known_hands={Seat.SOUTH: south_hand},
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.NORTH,
            calls=[],
            dealer=Seat.NORTH,
        )
        worlds = sample_worlds(
            ctx_s, num_worlds=20, seed=7, oversample_mult=1, belief_probs=probs, belief_beta=3.0
        )
        in_west = sum(1 for w, _ in worlds if unseen_sa in w[Seat.WEST])
        self.assertGreaterEqual(in_west, 15)

    def test_sample_worlds_oversample_belief_prioritizes_honors_over_spots(self):
        # Construct hands where Ace of Spades and Two of Spades are both unseen
        south_hand = make_hand(["SK", "SQ", "SJ", "HK", "HQ", "HJ", "DK", "DQ", "DJ", "CK", "CQ", "CJ", "C2"])
        sa = Card(Suit.SPADES, Rank.ACE)
        s2 = Card(Suit.SPADES, Rank.TWO)
        cid_sa = int(sa.suit.value) * 13 + (int(sa.rank.value) - 2)
        cid_s2 = int(s2.suit.value) * 13 + (int(s2.rank.value) - 2)

        # Give West (rel=1 relative to South) 0.99 on SA, and East (rel=3) 0.99 on S2;
        # SA (weight 1.6 + honor proposal bias) should dominate S2 (weight 0.20, no proposal bias).
        probs_both = [[0.25, 0.25, 0.25, 0.25] for _ in range(52)]
        probs_both[cid_sa] = [0.0, 0.99, 0.005, 0.005]
        probs_both[cid_s2] = [0.0, 0.005, 0.005, 0.99]

        probs_spot_only = [[0.25, 0.25, 0.25, 0.25] for _ in range(52)]
        probs_spot_only[cid_s2] = [0.0, 0.005, 0.005, 0.99]

        # Declarer perspective (South = partner of North declarer)
        ctx_s = PlayContext(
            known_hands={Seat.SOUTH: south_hand},
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.NORTH,
            calls=[],
            dealer=Seat.NORTH,
        )
        w_both = sample_worlds(
            ctx_s, num_worlds=20, seed=13, oversample_mult=4, belief_probs=probs_both, belief_beta=2.0
        )
        w_spot = sample_worlds(
            ctx_s, num_worlds=20, seed=13, oversample_mult=4, belief_probs=probs_spot_only, belief_beta=2.0
        )
        sa_in_west = sum(1 for w, _ in w_both if sa in w[Seat.WEST])
        self.assertGreaterEqual(sa_in_west, 18)
        # Spot-only signal produces weaker concentration than honor signal
        s2_in_east_spot_only = sum(1 for w, _ in w_spot if s2 in w[Seat.EAST])
        self.assertGreaterEqual(sa_in_west, s2_in_east_spot_only)
        # Verify worlds where SA is in West and S2 is in East remain strongly favored (non-zero spot floor works too)
        self.assertGreaterEqual(sum(1 for w, _ in w_both if sa in w[Seat.WEST] and s2 in w[Seat.EAST]), 10)

    def test_classic_simple_squeeze_endgame(self):
        # 4-card automatic simple squeeze on West at 7NT (9 tricks won, need 4/4):
        #   North (dummy): S2, HA, HK, H2
        #   South (lead):  CA, SA, S3, H4
        #   West:          SK, SJ, HQ, HJ
        #   East:          D9, D8, C9, C8
        # Only cashing CA squeezes West out of a guard to win 4/4 tricks.
        s_rem = make_hand(["CA", "SA", "S3", "H4"])
        n_rem = make_hand(["S2", "HA", "HK", "H2"])
        w_rem = make_hand(["SK", "SJ", "HQ", "HJ"])
        e_rem = make_hand(["D9", "D8", "C9", "C8"])

        rem_set = set(s_rem + n_rem + w_rem + e_rem)
        other_cards = [
            Card(su, Rank(r))
            for su in Suit
            for r in range(2, 15)
            if Card(su, Rank(r)) not in rem_set
        ]
        self.assertEqual(len(other_cards), 36)
        played_prefix = [
            (Seat((i) % 4), other_cards[i]) for i in range(36)
        ]
        full_hands = {
            Seat.NORTH: n_rem + [c for s, c in played_prefix if s == Seat.NORTH],
            Seat.EAST: e_rem + [c for s, c in played_prefix if s == Seat.EAST],
            Seat.SOUTH: s_rem + [c for s, c in played_prefix if s == Seat.SOUTH],
            Seat.WEST: w_rem + [c for s, c in played_prefix if s == Seat.WEST],
        }
        ctx = PlayContext(
            known_hands={Seat.NORTH: full_hands[Seat.NORTH], Seat.SOUTH: full_hands[Seat.SOUTH]},
            to_play=Seat.SOUTH,
            level=7,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
            played=played_prefix,
            trick=[],
            past_declarer_tricks=9,
        )
        if DDSolver.solve_board_cards(
            {Seat.NORTH: n_rem, Seat.EAST: e_rem, Seat.SOUTH: s_rem, Seat.WEST: w_rem},
            4,
            Seat.SOUTH.value,
            [],
        ) is None:
            self.skipTest("libdds SolveBoardPBN unavailable")
        res = evaluate(ctx, s_rem, [(full_hands, 1.0)])
        self.assertIsNotNone(res)
        self.assertEqual(res.card, card("CA"))
        self.assertEqual(round(res.expected_declarer_tricks), 13)

    def test_pseudo_squeeze_runs_long_winners_when_doomed(self):
        # Doomed 6NT contract (make_probability=0.0 across all tied plays):
        # Declarer holds DA (long 4-card suit), SA (singleton master), C4, C3.
        # On a complete DD tie, pseudo-squeeze tie-breaker runs DA (master in long suit).
        s_rem = make_hand(["SA", "DA", "D5", "D4", "D3", "C4", "C3"])
        n_rem = make_hand(["S5", "H5", "H4", "H3", "D2", "C5", "C2"])
        w_rem = make_hand(["SK", "SQ", "HK", "HQ", "DK", "DQ", "CK"])
        e_rem = make_hand(["SJ", "ST", "HJ", "HT", "DJ", "CQ", "CJ"])
        rem_set = set(s_rem + n_rem + w_rem + e_rem)
        other = [
            Card(su, Rank(r)) for su in Suit for r in range(2, 15)
            if Card(su, Rank(r)) not in rem_set
        ]
        played_prefix = [(Seat(i % 4), other[i]) for i in range(24)]
        world = {
            Seat.NORTH: n_rem + [c for s, c in played_prefix if s == Seat.NORTH],
            Seat.EAST: e_rem + [c for s, c in played_prefix if s == Seat.EAST],
            Seat.SOUTH: s_rem + [c for s, c in played_prefix if s == Seat.SOUTH],
            Seat.WEST: w_rem + [c for s, c in played_prefix if s == Seat.WEST],
        }
        ctx = PlayContext(
            known_hands={Seat.NORTH: world[Seat.NORTH], Seat.SOUTH: world[Seat.SOUTH]},
            to_play=Seat.SOUTH,
            level=6,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
            played=played_prefix,
            trick=[],
            past_declarer_tricks=4,
        )
        # Mock DDS so all 7 legal cards tie at 5 future tricks (9 total < 12 -> doomed)
        mock_scores = [[(3 - int(c.suit.value), int(c.rank.value), 5) for c in s_rem]]
        with mock.patch.object(DDSolver, "solve_board_cards", side_effect=mock_scores):
            res = evaluate(ctx, s_rem, [(world, 1.0)])
        self.assertIsNotNone(res)
        self.assertEqual(res.make_probability, 0.0)
        self.assertEqual(res.card, card("DA"))

    def test_quirk_lookahead_runs_cleanly_on_declarer_lead(self):
        played = [(Seat.WEST, self.hands[Seat.WEST][0])]
        # Play 3 cards so trick 1 finishes and North (dummy) leads trick 2? Simpler:
        # start directly with South on lead at empty trick after North-South known.
        ctx = PlayContext(
            known_hands={Seat.NORTH: self.hands[Seat.NORTH], Seat.SOUTH: self.hands[Seat.SOUTH]},
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
        )
        if DDSolver.solve_board_cards(self.hands, 4, Seat.SOUTH.value, []) is None:
            self.skipTest("libdds SolveBoardPBN unavailable")
        res = choose_card(ctx, num_worlds=3, seed=5, use_quirk=True)
        self.assertIsNotNone(res)
        self.assertIn(res.card, self.hands[Seat.SOUTH])

    def test_adaptive_worlds_scales_on_early_slam(self):
        ctx = PlayContext(
            known_hands={Seat.NORTH: self.hands[Seat.NORTH], Seat.SOUTH: self.hands[Seat.SOUTH]},
            to_play=Seat.SOUTH,
            level=6,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
        )
        with mock.patch("bid.play_hybrid.sample_worlds", return_value=[(self.hands, 1.0)]) as m_sw, \
             mock.patch("bid.play_hybrid.evaluate", return_value=None):
            choose_card(ctx, num_worlds=6, seed=1, adaptive_worlds=True)
        m_sw.assert_called_once()
        self.assertGreaterEqual(m_sw.call_args.kwargs["num_worlds"], 24)

    def test_auction_log_likelihood_texas_superaccept_balancing_and_michaels(self):
        from bid.play_hybrid import auction_log_likelihood

        # 1. Balancing 1NT (passes == 2) favors 12-HCP hand over 17-HCP hand
        w_bal12 = {
            Seat.NORTH: Hand.from_string("SAKQ2 H982 D943 C873").cards,
            Seat.EAST: Hand.from_string("S987 HAK32 DKT4 C652").cards,
            Seat.SOUTH: Hand.from_string("S654 H765 D872 C9543").cards,
            Seat.WEST: Hand.from_string("SJT3 HQJT4 DAQJ6 CAKQ").cards,  # 17 HCP
        }
        w_bal_swap = {
            **w_bal12,
            Seat.EAST: w_bal12[Seat.WEST],  # 17 HCP in balancing seat
            Seat.WEST: w_bal12[Seat.EAST],
        }
        # Auction: North 1S, East PASS, South PASS, West 1NT (balancing!)
        bal_calls = [
            Call(CallType.BID, 1, Strain.SPADES),
            Call(CallType.PASS),
            Call(CallType.PASS),
            Call(CallType.BID, 1, Strain.NT),
        ]
        # Swap so West has 12 HCP vs 17 HCP
        ll_12 = auction_log_likelihood(w_bal_swap, bal_calls, Seat.NORTH)
        ll_17 = auction_log_likelihood(w_bal12, bal_calls, Seat.NORTH)
        self.assertGreater(ll_12, ll_17)

        # 2. Texas transfer 1NT - PASS - 4D -> 4H favors 6+ hearts in responder
        w_tex6 = {
            Seat.NORTH: Hand.from_string("SAKQ2 HKJ3 DJT4 CKT5").cards,
            Seat.EAST: Hand.from_string("S987 H92 D9876 C9876").cards,
            Seat.SOUTH: Hand.from_string("S54 HQT8765 DA53 C42").cards,  # 6H, 8 HCP
            Seat.WEST: Hand.from_string("SJT63 HA4 DKQ2 CAQJ3").cards,
        }
        w_tex2 = {
            **w_tex6,
            Seat.SOUTH: Hand.from_string("S5432 H65 DA532 C842").cards,  # 2H
            Seat.EAST: Hand.from_string("S987 HQT8792 D987 C96").cards,
        }
        tex_calls = [
            Call(CallType.BID, 1, Strain.NT),
            Call(CallType.PASS),
            Call(CallType.BID, 4, Strain.DIAMONDS),
            Call(CallType.PASS),
            Call(CallType.BID, 4, Strain.HEARTS),
        ]
        self.assertGreater(
            auction_log_likelihood(w_tex6, tex_calls, Seat.NORTH),
            auction_log_likelihood(w_tex2, tex_calls, Seat.NORTH),
        )

        # 3. Jacoby super-accept (1NT - PASS - 2D - PASS - 3H) favors 4+ hearts in opener
        w_sa4 = {
            Seat.NORTH: Hand.from_string("SAKQ HAKJ3 DJT4 CT52").cards,  # 4H
            Seat.EAST: Hand.from_string("S987 H92 D9876 C9876").cards,
            Seat.SOUTH: Hand.from_string("S54 HQT876 DA53 C432").cards,
            Seat.WEST: Hand.from_string("SJT632 H54 DKQ2 CAQJ").cards,
        }
        w_sa2 = {
            **w_sa4,
            Seat.NORTH: Hand.from_string("SAKQ2 HAK DJT43 CT52").cards,  # 2H
            Seat.WEST: Hand.from_string("SJT63 HJ543 DKQ CAQJ").cards,
        }
        sa_calls = [
            Call(CallType.BID, 1, Strain.NT),
            Call(CallType.PASS),
            Call(CallType.BID, 2, Strain.DIAMONDS),
            Call(CallType.PASS),
            Call(CallType.BID, 3, Strain.HEARTS),
        ]
        self.assertGreater(
            auction_log_likelihood(w_sa4, sa_calls, Seat.NORTH),
            auction_log_likelihood(w_sa2, sa_calls, Seat.NORTH),
        )

    def test_midgame_defensive_surrounding_lead_prefers_interior_honor(self):
        # West (defender) leads mid-game through weak North (dummy on West's left)
        # holding K J 4 in Spades vs dummy's 7 6 3; DDS ties SJ and S4.
        w_hand = Hand.from_string("SKJ4 H852 D853 C8532").cards
        n_hand = Hand.from_string("S763 HAK4 DAQ4 CKQ42").cards
        e_hand = Hand.from_string("SQ92 HQT76 DJT7 CJ96").cards
        s_hand = Hand.from_string("SAT85 HJ93 DK962 CAT").cards
        world = {
            Seat.WEST: list(w_hand),
            Seat.NORTH: list(n_hand),
            Seat.EAST: list(e_hand),
            Seat.SOUTH: list(s_hand),
        }
        # Trick 1 completed (clubs), West won or leads trick 2
        played_t1 = [
            (Seat.WEST, card("C2")),
            (Seat.NORTH, card("C4")),
            (Seat.EAST, card("C6")),
            (Seat.SOUTH, card("CT")),
        ]
        cands = [card("SJ"), card("S4")]
        ctx = PlayContext(
            known_hands={Seat.WEST: list(w_hand), Seat.NORTH: list(n_hand)},
            to_play=Seat.WEST,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
            played=played_t1,
            trick=[],
            past_declarer_tricks=1,
        )
        # Mock DDS so SJ and S4 tie exactly at 4 defender tricks (declarer 9 total)
        mock_scores = [[(3 - int(c.suit.value), int(c.rank.value), 4) for c in cands]]
        with mock.patch.object(DDSolver, "solve_board_cards", side_effect=mock_scores):
            res = evaluate(ctx, cands, [(world, 1.0)])
        self.assertIsNotNone(res)
        self.assertEqual(res.card, card("SJ"))

    def test_choose_card_supports_sd_opening_lead_bonus(self):
        import os
        from bid.single_dummy_nn import SingleDummyContractEvaluator

        sd_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data",
            "ben_sd_lead.pt",
        )
        if not os.path.exists(sd_path):
            self.skipTest("data/ben_sd_lead.pt not present")
        sd_eval = SingleDummyContractEvaluator.from_checkpoint(sd_path, device="cpu")
        ctx = PlayContext(
            known_hands={Seat.WEST: list(self.hands[Seat.WEST])},
            to_play=Seat.WEST,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
            calls=[Call(CallType.BID, 3, Strain.NT)],
            dealer=Seat.SOUTH,
            played=[],
            trick=[],
        )
        if DDSolver.solve_board_cards(self.hands, 4, Seat.WEST.value, []) is None:
            self.skipTest("libdds SolveBoardPBN unavailable")
        res = choose_card(
            ctx,
            num_worlds=4,
            seed=11,
            sd_evaluator=sd_eval,
            sd_lead_weight=0.5,
        )
        self.assertIsNotNone(res)
        self.assertIn(res.card, self.hands[Seat.WEST])
        self.assertIn("sd_lead_ev", res.per_card[res.card])
        self.assertEqual(res.num_worlds, 18)

    def test_effective_play_worlds_boosts_midgame_declarer_through_trick_8(self):
        from bid.play_hybrid import effective_play_worlds

        # 24 played cards (start of trick 7, ply=24) in 4S game contract
        played_24 = [(Seat(i % 4), self.hands[Seat(i % 4)][i // 4]) for i in range(24)]
        ctx_decl = PlayContext(
            known_hands={Seat.NORTH: list(self.hands[Seat.NORTH]), Seat.SOUTH: list(self.hands[Seat.SOUTH])},
            to_play=Seat.NORTH,
            level=4,
            strain=Strain.SPADES,
            declarer=Seat.NORTH,
            played=played_24,
            trick=[],
        )
        self.assertEqual(effective_play_worlds(ctx_decl, 6), 16)
        # Defender at ply=24 keeps base num_worlds
        ctx_def = PlayContext(
            known_hands={Seat.WEST: list(self.hands[Seat.WEST]), Seat.SOUTH: list(self.hands[Seat.SOUTH])},
            to_play=Seat.WEST,
            level=4,
            strain=Strain.SPADES,
            declarer=Seat.NORTH,
            played=played_24,
            trick=[],
        )
        self.assertEqual(effective_play_worlds(ctx_def, 6), 6)

    def test_detect_both_finesse_suits_types_and_exclusions(self):
        from bid.play_hybrid import _detect_both_finesse_suits

        # Type 1 in Clubs (AJ3 / KT2, key=Q=12), Type 2 in Diamonds (KT3 / Q92, key=J=11),
        # Type 3 in Hearts (Q93 / J82, key=T=10). Spades is trump so excluded.
        decl_h = Hand.from_string("SAK32 HQ93 DKT3 CAJ3").cards
        dum_h = Hand.from_string("SQJ42 HJ82 DQ92 CKT2").cards
        ctx_nt = PlayContext(
            known_hands={Seat.SOUTH: decl_h, Seat.NORTH: dum_h},
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
        )
        found = _detect_both_finesse_suits(ctx_nt, set())
        self.assertEqual(found.get(Suit.CLUBS), 12)
        self.assertEqual(found.get(Suit.DIAMONDS), 11)
        self.assertEqual(found.get(Suit.HEARTS), 10)
        self.assertNotIn(Suit.SPADES, found)

        # Trump suit excluded; already-played key honor excluded
        ctx_spades = PlayContext(
            known_hands={Seat.SOUTH: decl_h, Seat.NORTH: dum_h},
            to_play=Seat.SOUTH,
            level=4,
            strain=Strain.HEARTS,
            declarer=Seat.SOUTH,
        )
        found_h = _detect_both_finesse_suits(ctx_spades, {card("CQ")})
        self.assertNotIn(Suit.HEARTS, found_h)
        self.assertNotIn(Suit.CLUBS, found_h)
        self.assertEqual(found_h.get(Suit.DIAMONDS), 11)

    def test_asymmetric_to_seat_constraints_widens_only_opponents(self):
        from bid.belief_state import AuctionBeliefState

        calls = [
            Call(CallType.BID, 1, Strain.SPADES),
            Call(CallType.BID, 2, Strain.HEARTS),
        ]
        bs = AuctionBeliefState.from_auction(calls, dealer=Seat.NORTH, vuln=0)
        c = bs.to_seat_constraints(
            hcp_slack=1, actor=Seat.SOUTH, opp_hcp_slack=2, opp_len_slack=1
        )
        base = bs.to_seat_constraints(hcp_slack=1)
        # Partner (NORTH) keeps tight hcp_slack=1 and exact min_len
        self.assertEqual(c[Seat.NORTH]["hcp_lo"], base[Seat.NORTH]["hcp_lo"])
        self.assertEqual(c[Seat.NORTH]["min_len"], base[Seat.NORTH]["min_len"])
        # Opponent (EAST) gets widened hcp_slack=2 and min_len reduced by 1
        self.assertEqual(c[Seat.EAST]["hcp_lo"], max(0, bs.seats[Seat.EAST].hcp_lo - 2))
        if bs.seats[Seat.EAST].min_len[Suit.HEARTS.value] > 0:
            self.assertEqual(
                c[Seat.EAST]["min_len"][Suit.HEARTS.value],
                max(0, bs.seats[Seat.EAST].min_len[Suit.HEARTS.value] - 1),
            )

    def test_two_phase_pimc_returns_legal_card(self):
        ctx = PlayContext(
            known_hands={Seat.NORTH: self.hands[Seat.NORTH], Seat.SOUTH: self.hands[Seat.SOUTH]},
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
            calls=[Call(CallType.BID, 3, Strain.NT), Call(CallType.PASS), Call(CallType.PASS), Call(CallType.PASS)],
            dealer=Seat.SOUTH,
        )
        if DDSolver.solve_board_cards(self.hands, 4, Seat.SOUTH.value, []) is None:
            self.skipTest("libdds SolveBoardPBN unavailable")
        res = choose_card(ctx, num_worlds=4, seed=19, two_phase_pimc=True)
        self.assertIsNotNone(res)
        self.assertIn(res.card, self.hands[Seat.SOUTH])


if __name__ == "__main__":
    unittest.main()
