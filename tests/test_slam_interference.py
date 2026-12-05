"""Milestone 1 of the slam plan: 4NT intent, RKCB interference, DOPI, forcing pass.

These tests exercise the history-level helpers in ``bid.conventions_fsm`` and
the belief modules directly.  The modules stay behind their default-off flags;
nothing here changes the live engine.
"""
import os
import sys
import unittest

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bid.belief_modules import (
    decide_quantitative_4nt,
    decide_slam_rkcb,
    decide_slam_veto,
    decide_strong_2c,
)
from bid.belief_state import AuctionBeliefState
from bid.conventions_fsm import (
    CONV_RKCB_INTERFERED,
    classify_4nt_intent,
    decode_dopi_response,
    detect_forcing_pass,
    dopi_response,
    dopi_step_calls,
    eval_conv_state_gpu,
    rkcb_interference,
)
from bid.eval_vs_dds import parse_call
from bid.features import BridgeFeatures
from bid.models import Call, CallType, Hand, Seat, Strain


def _calls(*tokens):
    return [parse_call(t) for t in tokens]


def _pass():
    return Call(CallType.PASS)


class TestFourNtIntent(unittest.TestCase):
    def test_fit_is_rkcb(self):
        hist = _calls("1S", "PASS", "3S", "PASS", "4NT")
        self.assertEqual(classify_4nt_intent(hist, Seat.NORTH), "RKCB")

    def test_notrump_auction_is_quantitative(self):
        hist = _calls("1NT", "PASS", "2C", "PASS", "2D", "PASS", "4NT")
        self.assertEqual(classify_4nt_intent(hist, Seat.NORTH), "QUANTITATIVE")

    def test_strong_club_notrump_rebid_is_quantitative(self):
        hist = _calls("2C", "2D", "2NT", "PASS", "4NT")
        self.assertEqual(classify_4nt_intent(hist, Seat.NORTH), "QUANTITATIVE")

    def test_notrump_rebid_without_fit_is_quantitative(self):
        hist = _calls("1H", "1S", "2NT", "PASS", "4NT")
        self.assertEqual(classify_4nt_intent(hist, Seat.NORTH), "QUANTITATIVE")

    def test_unusual_4nt_over_their_major_is_minors(self):
        # North (their side) opens 4S, East (our side) bids 4NT.
        hist = [Call(CallType.BID, 4, Strain.SPADES), Call(CallType.BID, 4, Strain.NT)]
        self.assertEqual(classify_4nt_intent(hist, Seat.NORTH), "MINORS")

    def test_no_4nt(self):
        self.assertEqual(classify_4nt_intent(_calls("1S", "PASS"), Seat.NORTH), "NONE")


class TestDopiTable(unittest.TestCase):
    def test_steps_are_relative_to_interference(self):
        c_steps = dopi_step_calls(Call(CallType.BID, 5, Strain.CLUBS))
        self.assertEqual(c_steps, (Call(CallType.BID, 5, Strain.DIAMONDS),
                                   Call(CallType.BID, 5, Strain.HEARTS)))
        s_steps = dopi_step_calls(Call(CallType.BID, 5, Strain.SPADES))
        self.assertEqual(s_steps, (Call(CallType.BID, 5, Strain.NT),
                                   Call(CallType.BID, 6, Strain.CLUBS)))

    def test_response_round_trip(self):
        interference = Call(CallType.BID, 5, Strain.HEARTS)
        # (keycards, has_q) -> (DOPI call, decoded raw bucket)
        cases = [
            ((0, False), Call(CallType.DOUBLE), 0),
            ((0, True), Call(CallType.DOUBLE), 0),
            ((1, False), _pass(), 1),
            ((1, True), _pass(), 1),
            ((2, False), Call(CallType.BID, 5, Strain.SPADES), 2),
            ((2, True), Call(CallType.BID, 5, Strain.NT), 2),
            ((3, False), Call(CallType.DOUBLE), 0),
            ((4, False), _pass(), 1),
        ]
        for (kc, has_q), call, raw in cases:
            self.assertEqual(dopi_response(interference, kc, has_q), call)
            decoded = decode_dopi_response(interference, call)
            self.assertIsNotNone(decoded)
            self.assertEqual(decoded[0], raw)
            if raw == 2:
                self.assertEqual(decoded[1], has_q)
            else:
                self.assertIsNone(decoded[1])

    def test_no_steps_without_five_level_overcall(self):
        self.assertEqual(dopi_step_calls(None), (None, None))
        self.assertEqual(dopi_step_calls(Call(CallType.DOUBLE)), (None, None))
        self.assertEqual(dopi_step_calls(Call(CallType.BID, 5, Strain.NT)), (None, None))
        self.assertIsNone(dopi_response(None, 2, False))
        self.assertIsNone(dopi_response(Call(CallType.BID, 5, Strain.NT), 0, False))


class TestInterferenceAndForcingPass(unittest.TestCase):
    def test_interference_detected(self):
        hist = _calls("1S", "PASS", "3S", "PASS", "4NT", "5H")
        interfered, call = rkcb_interference(hist, Seat.NORTH)
        self.assertTrue(interfered)
        self.assertEqual(call, Call(CallType.BID, 5, Strain.HEARTS))

    def test_forcing_pass_only_at_my_turn(self):
        hist = _calls("1S", "PASS", "3S", "PASS", "4NT", "5H")
        # Dealer N: 4NT by North, 5H by East, South on turn.
        self.assertTrue(detect_forcing_pass(hist, Seat.SOUTH, Seat.NORTH))
        self.assertFalse(detect_forcing_pass(hist, Seat.NORTH, Seat.NORTH))
        self.assertFalse(detect_forcing_pass(hist, Seat.EAST, Seat.NORTH))

    def test_no_forcing_pass_when_opponents_silent(self):
        hist = _calls("1S", "PASS", "3S", "PASS", "4NT", "PASS")
        self.assertFalse(detect_forcing_pass(hist, Seat.SOUTH, Seat.NORTH))

    def test_extract_slam_state(self):
        hist = _calls("1S", "PASS", "3S", "PASS", "4NT", "5H")
        slam = BridgeFeatures.extract_slam_state(hist, Seat.SOUTH, Seat.NORTH)
        self.assertEqual(slam["four_nt_intent"], "RKCB")
        self.assertTrue(slam["rkcb_interfered"])
        self.assertTrue(slam["forcing_pass"])


class TestConvStateInterfered(unittest.TestCase):
    def test_cpu_state(self):
        hand = Hand.from_string("SAKQ32 HA32 DA32 C32")
        hist = _calls("1S", "PASS", "3S", "PASS", "4NT", "5H")
        feats = BridgeFeatures.extract_all(hand, hist, Seat.SOUTH, Seat.NORTH, 0)
        self.assertEqual(feats["conv_state"], CONV_RKCB_INTERFERED)
        self.assertEqual(feats["agreed_trump"], "S")

    def test_gpu_matches_cpu(self):
        # Same auction as above, encoded with the tensor-arena call codes.
        def t(v):
            return torch.tensor([v])

        state = eval_conv_state_gpu(
            opps_bid=t(True),
            partner_is_opener=t(True),
            i_am_opener=t(False),
            they_opened=t(False),
            opp_preempted=t(True),
            partner_made_last_bid=t(False),
            p_first=t(4),       # 1S
            p_last=t(20),       # 4NT
            my_first=t(14),     # 3S
            my_last=t(14),      # 3S
            p_last_st=t(3),     # S (last suit bid by partner)
            my_last_st=t(3),    # S
            agreed=t(3),        # S
            opening_bid=t(4),   # 1S
            last_lvl=t(5),
            last_st=t(2),       # H
        )
        self.assertEqual(int(state.item()), CONV_RKCB_INTERFERED)


class TestDopiBeliefModule(unittest.TestCase):
    def _state_and_view(self, tokens):
        hist = _calls(*tokens)
        state = AuctionBeliefState.from_auction(hist, dealer=Seat.NORTH)
        return hist, state

    def _run(self, hand_text, tokens, my_seat, last_bid, x_ok=False):
        hist, state = self._state_and_view(tokens)
        hand = Hand.from_string(hand_text)
        feats = BridgeFeatures.extract_all(hand, hist, my_seat, Seat.NORTH, 0)
        view = state.for_seat(my_seat)
        return decide_slam_rkcb(
            hand, feats, state, view, hist, my_seat, Seat.NORTH,
            last_bid, x_ok, False, _pass(),
        )

    def test_responder_double_with_three_keycards(self):
        res = self._run(
            "SAKQ32 HA32 DQ32 C32",
            ("1S", "PASS", "3S", "PASS", "4NT", "5H"),
            Seat.SOUTH,
            Call(CallType.BID, 5, Strain.HEARTS),
            x_ok=True,
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_RKCB_DOPI")
        self.assertEqual(call, Call(CallType.DOUBLE))

    def test_responder_pass_with_four_keycards(self):
        res = self._run(
            "SAKQ32 HA32 DA32 C32",
            ("1S", "PASS", "3S", "PASS", "4NT", "5H"),
            Seat.SOUTH,
            Call(CallType.BID, 5, Strain.HEARTS),
            x_ok=True,
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_RKCB_DOPI")
        self.assertEqual(call, _pass())

    def test_responder_second_step_with_two_keycards_and_queen(self):
        res = self._run(
            "SKQ32 HA32 DQ32 C32",
            ("1S", "PASS", "3S", "PASS", "4NT", "5H"),
            Seat.SOUTH,
            Call(CallType.BID, 5, Strain.HEARTS),
            x_ok=True,
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_RKCB_DOPI")
        self.assertEqual(call, Call(CallType.BID, 5, Strain.NT))

    def test_asker_places_slam_after_partner_dopi(self):
        res = self._run(
            "SAKQ32 HA32 DK32 C32",
            ("1S", "PASS", "3S", "PASS", "4NT", "5H", "5S"),
            Seat.NORTH,
            Call(CallType.BID, 5, Strain.SPADES),
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_RKCB_DOPI_DECIDE")
        self.assertEqual(call, Call(CallType.BID, 6, Strain.SPADES))

    def test_asker_signs_off_after_zero_three_answer(self):
        res = self._run(
            "SAKQ32 HA32 DK32 C32",
            ("1S", "PASS", "3S", "PASS", "4NT", "5H", "X"),
            Seat.NORTH,
            Call(CallType.BID, 5, Strain.HEARTS),
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_RKCB_DOPI_DECIDE")
        self.assertEqual(call, Call(CallType.BID, 5, Strain.SPADES))

    def test_normal_answer_does_not_use_dopi_after_interference(self):
        # 4NT - P - 5H - 5S: the 5H was a normal 0314 answer; N must not read
        # it as a DOPI step.
        res = self._run(
            "SAKQ32 HA32 DA32 C32",
            ("1S", "PASS", "3S", "PASS", "4NT", "PASS", "5H", "5S"),
            Seat.NORTH,
            Call(CallType.BID, 5, Strain.SPADES),
        )
        self.assertIsNone(res)


class TestImplicitTrumpRkcb(unittest.TestCase):
    """A RKCB 4NT can imply the trump when no raise announced the fit."""

    def _run(self, hand_text, tokens, my_seat, last_bid):
        hist = _calls(*tokens)
        state = AuctionBeliefState.from_auction(hist, dealer=Seat.NORTH)
        hand = Hand.from_string(hand_text)
        feats = BridgeFeatures.extract_all(hand, hist, my_seat, Seat.NORTH, 0)
        view = state.for_seat(my_seat)
        return decide_slam_rkcb(
            hand, feats, state, view, hist, my_seat, Seat.NORTH,
            last_bid, False, False, _pass(),
        )

    def test_responder_uses_last_partnership_suit_before_4nt(self):
        # 1H - (2H) - 2S - P - 3H - P - 4NT: the ask is in hearts, not spades.
        res = self._run(
            "SA432 HK32 DQ32 C32",
            ("1H", "2H", "2S", "PASS", "3H", "PASS", "4NT"),
            Seat.NORTH,
            Call(CallType.BID, 4, Strain.NT),
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_RKCB_RESP")
        self.assertEqual(call, Call(CallType.BID, 5, Strain.HEARTS))

    def test_asker_places_slam_in_implied_trump(self):
        res = self._run(
            "S98 HAQT9 DAKQJ C32",
            ("1H", "2H", "2S", "PASS", "3H", "PASS", "4NT", "PASS", "5H"),
            Seat.SOUTH,
            Call(CallType.BID, 5, Strain.HEARTS),
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_RKCB_DECIDE")
        self.assertEqual(call, Call(CallType.BID, 6, Strain.HEARTS))


class TestSlamVetoInCompetition(unittest.TestCase):
    def test_forcing_pass_protects_a_contested_slam_bid(self):
        tokens = ("1S", "PASS", "3S", "PASS", "4NT", "PASS", "5H", "5S")
        hist = _calls(*tokens)
        state = AuctionBeliefState.from_auction(hist, dealer=Seat.NORTH)
        view = state.for_seat(Seat.NORTH)
        self.assertTrue(view["forcing_pass"])

        hand = Hand.from_string("SAKQ32 HA32 DA32 C32")
        feats = BridgeFeatures.extract_all(hand, hist, Seat.NORTH, Seat.NORTH, 0)
        base = Call(CallType.BID, 6, Strain.SPADES)
        self.assertIsNone(
            decide_slam_veto(
                hand, feats, state, view, hist, Seat.NORTH, Seat.NORTH,
                hist[-1], False, False, base,
            )
        )

        # Without the forcing-pass state the same hand is vetoed and, because
        # 4S/3NT are below the opponents' 5S, the fallback is a pass-out.
        plain = dict(view)
        plain["forcing_pass"] = False
        plain["rkcb_interfered"] = False
        vetoed = decide_slam_veto(
            hand, feats, state, plain, hist, Seat.NORTH, Seat.NORTH,
            hist[-1], False, False, base,
        )
        self.assertIsNotNone(vetoed)
        self.assertEqual(vetoed[0], _pass())


class TestQuantitative4Nt(unittest.TestCase):
    def _run(self, hand_text, tokens, my_seat):
        hist = _calls(*tokens)
        state = AuctionBeliefState.from_auction(hist, dealer=Seat.NORTH)
        hand = Hand.from_string(hand_text)
        feats = BridgeFeatures.extract_all(hand, hist, my_seat, Seat.NORTH, 0)
        view = state.for_seat(my_seat)
        last_bid = next(c for c in reversed(hist) if c.type == CallType.BID)
        return decide_quantitative_4nt(
            hand, feats, state, view, hist, my_seat, Seat.NORTH,
            last_bid, False, False, _pass(),
        )

    def test_maximum_accepts_with_6nt(self):
        # South's 3NT over 1S was quantitative; 17 HCP is a maximum.
        res = self._run(
            "S7 HAKJ2 DQ96 CAK932",
            ("1S", "PASS", "3NT", "PASS", "4NT", "PASS"),
            Seat.SOUTH,
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_QUANT_4NT_6NT")
        self.assertEqual(call, Call(CallType.BID, 6, Strain.NT))

    def test_minimum_declines(self):
        res = self._run(
            "S75 HQJ2 DQ96 CAQJ93",
            ("1S", "PASS", "3NT", "PASS", "4NT", "PASS"),
            Seat.SOUTH,
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_QUANT_4NT_PASS")
        self.assertEqual(call, _pass())

    def test_good_fifteen_accepts(self):
        # 15 HCP with four controls is worth 31 combined opposite a 16-17
        # quantitative 4NT.
        res = self._run(
            "SQ8 HK74 DKJ62 CAQ63",
            ("1S", "PASS", "3NT", "PASS", "4NT", "PASS"),
            Seat.SOUTH,
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_QUANT_4NT_6NT")
        self.assertEqual(call, Call(CallType.BID, 6, Strain.NT))

    def test_quack_fifteen_declines(self):
        res = self._run(
            "SQJ8 HK76 DQJ6 CAQ3",
            ("1S", "PASS", "3NT", "PASS", "4NT", "PASS"),
            Seat.SOUTH,
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_QUANT_4NT_PASS")
        self.assertEqual(call, _pass())

    def test_rkcb_is_left_to_the_rkcb_module(self):
        res = self._run(
            "SAKQ32 HA32 DA32 C32",
            ("1S", "PASS", "3S", "PASS", "4NT", "PASS"),
            Seat.SOUTH,
        )
        self.assertIsNone(res)


class TestSlamProbeThreshold(unittest.TestCase):
    """The 9+ fit probe must not ask with a weak trump suit."""

    def _run(self, hand_text, tokens, my_seat):
        hist = _calls(*tokens)
        state = AuctionBeliefState.from_auction(hist, dealer=Seat.NORTH)
        hand = Hand.from_string(hand_text)
        feats = BridgeFeatures.extract_all(hand, hist, my_seat, Seat.NORTH, 0)
        view = state.for_seat(my_seat)
        last_bid = next(c for c in reversed(hist) if c.type == CallType.BID)
        return decide_slam_rkcb(
            hand, feats, state, view, hist, my_seat, Seat.NORTH,
            last_bid, False, False, _pass(),
        )

    def test_probes_with_four_keycards_and_nine_card_fit(self):
        # 1S-3S: 17 HCP, six spades and four keycards; 6S/7S are cold.
        res = self._run(
            "SAKQ976 HA4 DA76 C53",
            ("1S", "PASS", "3S", "PASS"),
            Seat.NORTH,
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_SLAM_RKCB_ASK")
        self.assertEqual(call, Call(CallType.BID, 4, Strain.NT))

    def test_does_not_probe_with_one_keycard(self):
        # 1H-3H: 16 HCP but only one keycard; 4NT would get the pair too high.
        res = self._run(
            "SKQJ HJT643 DAKQJ C2",
            ("1H", "PASS", "3H", "PASS"),
            Seat.NORTH,
        )
        self.assertIsNone(res)


class TestStrong2cQuantitative(unittest.TestCase):
    """2C-2NT-3NT should not be passed out with 32 combined HCP."""

    def _run(self, hand_text):
        hist = _calls("2C", "PASS", "2NT", "PASS", "3NT", "PASS")
        state = AuctionBeliefState.from_auction(hist, dealer=Seat.NORTH)
        hand = Hand.from_string(hand_text)
        feats = BridgeFeatures.extract_all(hand, hist, Seat.SOUTH, Seat.NORTH, 0)
        view = state.for_seat(Seat.SOUTH)
        return decide_strong_2c(
            hand, feats, state, view, hist, Seat.SOUTH,
            Call(CallType.BID, 3, Strain.NT), False, False,
        )

    def test_responder_invites_over_3nt_with_maximum(self):
        res = self._run("SK74 HKT3 DA972 C632")
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_2C_2NT_3NT_4NT")
        self.assertEqual(call, Call(CallType.BID, 4, Strain.NT))

    def test_responder_passes_with_minimum(self):
        res = self._run("SJ74 HQ73 DQ972 C632")
        self.assertIsNone(res)


if __name__ == "__main__":
    unittest.main()
