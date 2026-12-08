import unittest
from bid.models import Hand, Card, Suit, Strain, Rank, Seat, Call, CallType
from bid.features import BridgeFeatures
from bid.sampling import Deal, PartialState

class TestFeaturesAndState(unittest.TestCase):

    def test_hand_feature_extraction(self):
        # 16 HCP, 5 spades, 3 hearts, 3 diamonds, 2 clubs, balanced, 4 controls (A=2, K=1, K=1)
        hand = Hand.from_string("SAKQ32 HK32 DA32 C43")
        feats = BridgeFeatures.extract_hand_features(hand)

        self.assertEqual(feats["hcp"], 16)
        self.assertEqual(feats["spade_len"], 5)
        self.assertEqual(feats["heart_len"], 3)
        self.assertEqual(feats["diamond_len"], 3)
        self.assertEqual(feats["club_len"], 2)
        self.assertTrue(feats["is_balanced"])
        self.assertFalse(feats["has_void"])
        self.assertFalse(feats["has_singleton"])
        self.assertEqual(feats["controls"], 6) # SA=2, SK=1, HK=1, DA=2
        self.assertEqual(feats["ace_count"], 2)
        self.assertEqual(feats["king_count"], 2)
        self.assertEqual(feats["queen_count"], 1)
        # RKCB keycard counts include the king of the agreed major.
        self.assertEqual(feats["rkcb_h_kc"], 3)   # SA, DA, HK
        self.assertEqual(feats["rkcb_s_kc"], 3)   # SA, DA, SK
        # The TDSL uses the long suit-name spellings.
        self.assertTrue(feats["spade_is_longest"])
        self.assertFalse(feats["heart_is_longest"])
        self.assertEqual(feats["spade_is_longest"], feats["s_is_longest"])

    def test_realsolid_matches_brills_measured_table(self):
        """`realsolid('X')` is Brill's suit-quality gate on 256 slam rows.

        It is NOT "AKQ and 6+". Fitted by probing Brill's own engine with
        `losers` pinned at 1 and only the target suit varying (status §6.53);
        350/350 held-out hands. Lock the whole table so a later "obvious"
        simplification cannot silently turn it into an over-bid.
        """
        # (spade holding, side suits, expected s_realsolid)
        cases = [
            ("SAKQJ32",     "HAKQ DAK CAQ",   True),   # AKQJ, 6  -> 6+  ok
            ("SAKQT32",     "HAKQ DAK CAQ",   False),  # AKQT, 6  -> needs 7
            ("SAKQ432",     "HAKQ DAK CAQ",   False),  # AKQ,  6  -> needs 8
            ("SAKQT543",    "HAKQ DAK CA",    True),   # AKQT, 7
            ("SAKQ5432",    "HAKQ DAK CA",    False),  # AKQ,  7
            ("SAKJ5432",    "HAKQ DAK CA",    False),  # AKJ,  7  -> needs 9
            ("SAKQ65432",   "HAK DAK CK",     True),   # AKQ,  8
            ("SAKJ98765",   "HAKQ DA CA",     False),  # AKJ,  8
            ("SAKJ987654",  "HAK DA CA",      True),   # AKJ,  9
            ("SAKT98765",   "HAKQ DA CA",     False),  # AKT,  8  -> never
            ("SAQJ987654",  "HAK DA CA",      False),  # no king -> never
            ("SAKQJ",       "HAKQ DAKQ32 CA", False),  # 4 cards -> never
            ("SAKT9876543", "HA DA CA",       False),  # AKT, 10 -> never
        ]
        for spades, rest, expected in cases:
            hand = Hand.from_string(spades + " " + rest)
            feats = BridgeFeatures.extract_hand_features(hand)
            self.assertEqual(len(hand.cards), 13, spades)
            self.assertEqual(feats["s_realsolid"], expected,
                             "spades=%s expected realsolid=%s" % (spades, expected))

        # ... and the same predicate is exposed per suit, not just spades.
        hand = Hand.from_string("HAKQJ32 SAKQ DAK CAQ")
        feats = BridgeFeatures.extract_hand_features(hand)
        self.assertTrue(feats["h_realsolid"])
        self.assertFalse(feats["s_realsolid"])   # 3-card spade suit

    def test_auction_feature_extraction(self):
        history = [
            Call(CallType.BID, 1, Strain.HEARTS),
            Call(CallType.PASS),
            Call(CallType.BID, 2, Strain.HEARTS),
            Call(CallType.PASS)
        ]
        # South is deciding next
        feats = BridgeFeatures.extract_auction_features(history, my_seat=Seat.SOUTH, dealer=Seat.NORTH)
        self.assertEqual(feats["auction_len"], 4)
        self.assertFalse(feats["is_opening"])
        self.assertEqual(feats["last_bid_level"], 2)
        self.assertEqual(feats["last_bid_strain"], "H")

    def test_partner_opened_tracks_first_bid_seat(self):
        from bid.brill.convert import parse_call

        cases = [
            (["1H", "1S", "PASS"], Seat.WEST, False),
            (["1H", "1S", "X"], Seat.WEST, False),
            (["PASS", "PASS", "1H", "1S"], Seat.NORTH, True),
        ]
        for calls, seat, expected in cases:
            feats = BridgeFeatures.extract_auction_features(
                [parse_call(call) for call in calls],
                my_seat=seat,
                dealer=Seat.NORTH,
            )
            self.assertEqual(feats["partner_opened"], expected, calls)

    def test_partner_hcp_window_inversion(self):
        """partner's bids must invert to the range they promised."""
        from bid.features import _partner_hcp_window
        B = lambda l, s: Call(CallType.BID, l, s)
        P = Call(CallType.PASS)
        cases = [
            ([], (0, 37)),                                  # nothing said
            ([P], (0, 37)),                                 # passes are not invertible
            ([B(1, Strain.NT)], (15, 17)),                  # precise
            ([B(2, Strain.NT)], (20, 21)),
            ([B(1, Strain.SPADES)], (11, 21)),              # wide
            ([B(2, Strain.CLUBS)], (22, 37)),               # strong/artificial
            ([B(2, Strain.HEARTS)], (5, 10)),               # weak two
            ([B(4, Strain.SPADES)], (5, 10)),               # preempt
            ([B(1, Strain.HEARTS), B(2, Strain.NT)], (20, 21)),   # narrows
            ([B(1, Strain.HEARTS), B(3, Strain.HEARTS)], (11, 21)),  # keeps the earlier
        ]
        for calls, expected in cases:
            self.assertEqual(_partner_hcp_window(calls), expected,
                             "calls=%s" % [str(c) for c in calls])

    def test_partner_hcp_window_ignores_non_bids(self):
        from bid.features import _partner_hcp_window
        calls = [Call(CallType.PASS),
                 Call(CallType.DOUBLE),
                 Call(CallType.REDOUBLE),
                 Call(CallType.BID, 1, Strain.NT)]
        # A takeout double says "values" but so does a penalty double say
        # something else; neither is safe to invert, so 1NT alone decides.
        self.assertEqual(_partner_hcp_window(calls), (15, 17))

    def test_combined_hcp_uses_my_hand_not_zero(self):
        """Regression: the combined features used to read `hcp` from the
        auction-features dict, which has no such key, silently making
        combined == partner's window."""
        # 16 HCP
        hand = Hand.from_string("SAKQ32 HK32 DA32 C43")
        history = [Call(CallType.BID, 1, Strain.NT), Call(CallType.PASS)]
        feats = BridgeFeatures.extract_all(hand, history, Seat.SOUTH,
                                           Seat.NORTH, 0)
        self.assertEqual(feats["hcp"], 16)
        self.assertEqual(feats["partner_hcp_min"], 15)
        self.assertEqual(feats["partner_hcp_max"], 17)
        self.assertEqual(feats["combined_hcp_min"], 31)
        self.assertEqual(feats["combined_hcp_max"], 33)

    def test_combined_hcp_max_never_exceeds_the_deck(self):
        hand = Hand.from_string("SAKQ32 HK32 DA32 C43")
        # No information about partner -> the honest upper bound is "any",
        # but it must still be clamped to 40 or the tree can split on
        # combined totals no deal can produce.
        feats = BridgeFeatures.extract_all(hand, [], Seat.SOUTH,
                                           Seat.NORTH, 0)
        self.assertEqual(feats["partner_hcp_min"], 0)
        self.assertEqual(feats["partner_hcp_max"], 37)
        self.assertEqual(feats["combined_hcp_min"], 16)
        self.assertEqual(feats["combined_hcp_max"], 40)

    def test_bitmask_representation_and_caching(self):
        hand = Hand.from_string("SAKQ32 HK32 DA32 C43")
        # Check that suit_masks has bits set correctly (bit 0 = 2, bit 12 = Ace)
        # Spades: A(12), K(11), Q(10), 3(1), 2(0)
        expected_spades_mask = (1 << 12) | (1 << 11) | (1 << 10) | (1 << 1) | (1 << 0)
        self.assertEqual(hand.suit_masks[Suit.SPADES], expected_spades_mask)

        # Verify caching
        self.assertIsNone(hand._cached_features)
        feats1 = BridgeFeatures.extract_hand_features(hand)
        self.assertIsNotNone(hand._cached_features)
        self.assertIs(hand._cached_features, hand._cached_features)
        feats2 = BridgeFeatures.extract_hand_features(hand)
        self.assertEqual(feats1, feats2)

        # Check LTC and quick tricks
        self.assertEqual(feats1["losing_trick_count"], 6)  # S: 0, H: 2, D: 2, C: 2 = 6
        self.assertEqual(feats1["quick_tricks"], 3.5)      # S: AK(2.0), H: Kxx(0.5), D: Axx(1.0) = 3.5

    def test_partial_state_contract_determination(self):
        # North 1H - East Pass - South 4H - West Pass - North Pass - East Pass (Over!)
        history = [
            Call(CallType.BID, 1, Strain.HEARTS),
            Call(CallType.PASS),
            Call(CallType.BID, 4, Strain.HEARTS),
            Call(CallType.PASS),
            Call(CallType.PASS),
            Call(CallType.PASS)
        ]
        hand = Hand.random()
        ps = PartialState(Seat.SOUTH, hand, history, dealer=Seat.NORTH)

        self.assertTrue(ps.is_auction_over())
        contract = ps.get_contract()
        self.assertIsNotNone(contract)
        level, strain, declarer, doubled = contract
        self.assertEqual(level, 4)
        self.assertEqual(strain, Strain.HEARTS)
        self.assertEqual(declarer, Seat.NORTH) # First bidder of hearts
        self.assertEqual(doubled, 0)

    def test_card_equality_hand_from_string_and_legal_calls(self):
        c1 = Card(Suit.SPADES, Rank.ACE)
        c2 = Card(Suit.SPADES, Rank.ACE)
        self.assertEqual(c1, c2)
        self.assertEqual(len({c1, c2}), 1)

        hand = Hand.from_string("SAKQ32 HK32 DA32 C43")
        hand2 = hand.from_string("SAKQ32 HK32 DA32 C43")
        self.assertEqual(len(hand2.cards), 13)

        # Opening: PASS + 35 bids legal, X/XX illegal
        ps_open = PartialState(Seat.NORTH, hand, [], dealer=Seat.NORTH)
        legal_open = ps_open.legal_calls()
        self.assertIn(Call(CallType.PASS), legal_open)
        self.assertNotIn(Call(CallType.DOUBLE), legal_open)
        self.assertNotIn(Call(CallType.REDOUBLE), legal_open)
        self.assertEqual(len(legal_open), 36)

        # After opponent's 1S opening: X legal, XX illegal, 1C..1S illegal
        ps_x = PartialState(Seat.EAST, hand, [Call(CallType.BID, 1, Strain.SPADES)], dealer=Seat.NORTH)
        legal_x = ps_x.legal_calls()
        self.assertIn(Call(CallType.DOUBLE), legal_x)
        self.assertNotIn(Call(CallType.REDOUBLE), legal_x)
        self.assertNotIn(Call(CallType.BID, 1, Strain.HEARTS), legal_x)
        self.assertIn(Call(CallType.BID, 1, Strain.NT), legal_x)

        # After opponent doubles partner's 1S: XX legal, X illegal
        ps_xx = PartialState(
            Seat.SOUTH,
            hand,
            [Call(CallType.BID, 1, Strain.SPADES), Call(CallType.DOUBLE)],
            dealer=Seat.NORTH,
        )
        legal_xx = ps_xx.legal_calls()
        self.assertIn(Call(CallType.REDOUBLE), legal_xx)
        self.assertNotIn(Call(CallType.DOUBLE), legal_xx)

    def test_extended_conv_states_11_to_14(self):
        from bid.brill.convert import parse_call
        from bid.conventions_fsm import (
            CONV_CONTROL_CUEBID,
            CONV_LEBENSOHL_2NT,
            CONV_PREEMPT_X_RESP,
            CONV_TWO_SUITED_ADV,
        )

        hand = Hand.from_string("SAKQ32 HK32 DA32 C43")
        # 12: Opponent preempted 2S, partner doubled
        f12 = BridgeFeatures.extract_all(hand, [parse_call("2S"), parse_call("X"), parse_call("PASS")], Seat.WEST, Seat.NORTH, 0)
        self.assertEqual(f12["conv_state"], CONV_PREEMPT_X_RESP)

        # 11: Opponent preempted 2S, partner bid Lebensohl 2NT (via passing first then 2NT or X then 2NT)
        f11 = BridgeFeatures.extract_all(hand, [parse_call("2S"), parse_call("X"), parse_call("PASS"), parse_call("2NT"), parse_call("PASS")], Seat.EAST, Seat.NORTH, 0)
        self.assertEqual(f11["conv_state"], CONV_LEBENSOHL_2NT)

        # 13: Opponent opened 1H, partner bid Unusual 2NT
        f13 = BridgeFeatures.extract_all(hand, [parse_call("1H"), parse_call("2NT"), parse_call("PASS")], Seat.WEST, Seat.NORTH, 0)
        self.assertEqual(f13["conv_state"], CONV_TWO_SUITED_ADV)

        # 14: Partnership fit in Spades agreed, partner cuebids 4D at control level
        hist14 = [parse_call(c) for c in ("1S", "PASS", "3S", "PASS", "4D", "PASS")]
        f14 = BridgeFeatures.extract_all(hand, hist14, Seat.SOUTH, Seat.NORTH, 0)
        self.assertEqual(f14["agreed_trump"], "S")
        self.assertEqual(f14["conv_state"], CONV_CONTROL_CUEBID)

    def test_opponents_bid_includes_double(self):
        from bid.brill.convert import parse_call

        hand = Hand.from_string("SKQ643 H4 DK9753 CJ4")
        # P - P - 1H - P - 1S - P - 1NT - X -> opponent West doubled 1NT
        hist = [parse_call(c) for c in ("PASS", "PASS", "1H", "PASS", "1S", "PASS", "1NT", "X")]
        feats = BridgeFeatures.extract_auction_features(hist, my_seat=Seat.NORTH, dealer=Seat.NORTH)
        self.assertTrue(feats["opponents_bid"])

if __name__ == "__main__":
    unittest.main()
