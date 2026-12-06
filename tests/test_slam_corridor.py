"""Milestone 2: slam corridor and control cuebids (default-off)."""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bid.belief_bidder import BeliefStateBidder
from bid.belief_modules import decide_control_cuebid, decide_slam_corridor
from bid.belief_state import AuctionBeliefState
from bid.eval_vs_dds import parse_call
from bid.features import BridgeFeatures
from bid.models import Call, CallType, Hand, Seat, Strain


def _calls(*tokens):
    return [parse_call(t) for t in tokens]


def _bid(level, strain):
    return Call(CallType.BID, level, strain)


PASS = Call(CallType.PASS)


class _SlamModuleCase(unittest.TestCase):
    def run_module(self, module, hand_text, tokens, my_seat, last_bid, base_call=None):
        hist = _calls(*tokens)
        state = AuctionBeliefState.from_auction(hist, dealer=Seat.NORTH)
        hand = Hand.from_string(hand_text)
        feats = BridgeFeatures.extract_all(hand, hist, my_seat, Seat.NORTH, 0)
        view = state.for_seat(my_seat)
        return module(
            hand,
            feats,
            state,
            view,
            hist,
            my_seat,
            Seat.NORTH,
            last_bid,
            True,
            False,
            base_call if base_call is not None else PASS,
        )


class TestSlamCorridor(_SlamModuleCase):
    def test_from_major_fit_at_game(self):
        # 1S - P - 3S - P - 4S - P, South to act with a strong hand.
        res = self.run_module(
            decide_slam_corridor,
            "SAKQ32 HAK2 DA32 C32",
            ("1S", "PASS", "3S", "PASS", "4S", "PASS"),
            Seat.SOUTH,
            _bid(4, Strain.SPADES),
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_SLAM_CORRIDOR")
        self.assertEqual(call, _bid(4, Strain.NT))

    def test_prefers_cheaper_control_cuebid(self):
        # Heart fit, partner cuebids 4C; 4D is cheaper than 4NT.
        res = self.run_module(
            decide_slam_corridor,
            "SAKQ3 HAKQ2 DA32 C32",
            ("1H", "PASS", "3H", "PASS", "4C", "PASS"),
            Seat.SOUTH,
            _bid(4, Strain.CLUBS),
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_SLAM_CORRIDOR")
        self.assertEqual(call, _bid(4, Strain.DIAMONDS))

    def test_does_not_fire_below_strength(self):
        res = self.run_module(
            decide_slam_corridor,
            "SAQ432 HQ32 DQ32 C32",
            ("1S", "PASS", "3S", "PASS", "4S", "PASS"),
            Seat.SOUTH,
            _bid(4, Strain.SPADES),
        )
        self.assertIsNone(res)

    def test_does_not_fire_with_only_two_keycards(self):
        # 31+ HCP and 5 controls but only two keycards (SA, HA; no SK):
        # launching RKCB would turn a making game into a failing five-level
        # contract.  The corridor needs the same 3-keycard floor as the probe.
        res = self.run_module(
            decide_slam_corridor,
            "SAQJ32 HAK2 DKQ2 C32",
            ("1S", "PASS", "3S", "PASS", "4S", "PASS"),
            Seat.SOUTH,
            _bid(4, Strain.SPADES),
        )
        self.assertIsNone(res)

    def test_does_not_override_existing_slam_try(self):
        for base in (_bid(4, Strain.NT), _bid(6, Strain.SPADES)):
            res = self.run_module(
                decide_slam_corridor,
                "SAKQ32 HAK2 DA32 C32",
                ("1S", "PASS", "3S", "PASS", "4S", "PASS"),
                Seat.SOUTH,
                _bid(4, Strain.SPADES),
                base_call=base,
            )
            self.assertIsNone(res)

    def test_does_not_fire_after_interference(self):
        # 1S - P - 3S - P - 4NT - (5H); a DOPI/forcing-pass spot, not a corridor.
        res = self.run_module(
            decide_slam_corridor,
            "SAKQ32 HAK2 DA32 C32",
            ("1S", "PASS", "3S", "PASS", "4NT", "5H"),
            Seat.SOUTH,
            _bid(5, Strain.HEARTS),
        )
        self.assertIsNone(res)


class TestControlCuebid(_SlamModuleCase):
    def test_shows_cheapest_side_control(self):
        # 1S - P - 3S - P - 4C - P; 4D is the cheapest control.
        res = self.run_module(
            decide_control_cuebid,
            "SAKQ32 HAK2 DA32 C32",
            ("1S", "PASS", "3S", "PASS", "4C", "PASS"),
            Seat.SOUTH,
            _bid(4, Strain.CLUBS),
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_CONTROL_CUEBID")
        self.assertEqual(call, _bid(4, Strain.DIAMONDS))

    def test_signs_off_without_side_control(self):
        # No side ace/singleton and only 3 controls: do not launch RKCB.
        res = self.run_module(
            decide_control_cuebid,
            "SAKQ32 HQJ2 DQJ2 CQ2",
            ("1S", "PASS", "3S", "PASS", "4C", "PASS"),
            Seat.SOUTH,
            _bid(4, Strain.CLUBS),
        )
        self.assertIsNotNone(res)
        call, rid, _ = res
        self.assertEqual(rid, "BS_CONTROL_CUEBID_SIGNOFF")
        self.assertEqual(call, _bid(4, Strain.SPADES))

    def test_leaves_existing_cuebid_alone(self):
        res = self.run_module(
            decide_control_cuebid,
            "SAKQ32 HAK2 DA32 C32",
            ("1S", "PASS", "3S", "PASS", "4C", "PASS"),
            Seat.SOUTH,
            _bid(4, Strain.CLUBS),
            base_call=_bid(4, Strain.DIAMONDS),
        )
        self.assertIsNone(res)

    def test_does_not_respond_to_trump_or_4nt(self):
        for last in (_bid(4, Strain.SPADES), _bid(4, Strain.NT)):
            res = self.run_module(
                decide_control_cuebid,
                "SAKQ32 HAK2 DA32 C32",
                ("1S", "PASS", "3S", "PASS", "4S", "PASS"),
                Seat.SOUTH,
                last,
            )
            self.assertIsNone(res)


class TestFlagDefaults(unittest.TestCase):
    def test_new_slam_modules_are_default_off(self):
        flags = BeliefStateBidder.DEFAULT_RULE_FLAGS
        self.assertFalse(flags["core_slam_corridor"])
        self.assertFalse(flags["core_control_cuebid"])
        self.assertFalse(flags["core_slam_rkcb"])
        self.assertFalse(flags["core_quantitative_4nt"])


if __name__ == "__main__":
    unittest.main()
