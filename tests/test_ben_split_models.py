"""Unit tests for BEN-style split non-Transformer models."""
from __future__ import annotations

import os
import tempfile
import unittest

import torch

from bid.ben_split_models import (
    BENBidInfoLSTM,
    BENBidderLSTM,
    BENMidSDMLP,
    BENPlayMLP,
    BENSplitEngine,
    id52_to_ben32_slot,
)
from bid.eval_vs_dds import build_deals
from bid.models import Call, CallType, Seat, Strain
from bid.play_hybrid import PlayContext, sample_worlds


class TestBENSplitModels(unittest.TestCase):
    def test_ben32_mapping_covers_all_52_cards(self):
        counts = [0] * 32
        for cid in range(52):
            slot = id52_to_ben32_slot(cid)
            self.assertTrue(0 <= slot < 32)
            counts[slot] += 1
        # Each of 4 suits has 7 honor/spot slots (1 card each) + 1 pip bucket (6 cards: 2..7)
        for s in range(4):
            for k in range(7):
                self.assertEqual(counts[s * 8 + k], 1)
            self.assertEqual(counts[s * 8 + 7], 6)

    def test_engine_roundtrip_and_runtime_apis(self):
        engine = BENSplitEngine(
            bidder=BENBidderLSTM(hidden_dim=32, num_layers=2),
            bid_info=BENBidInfoLSTM(hidden_dim=32, num_layers=2),
            play_models={
                k: BENPlayMLP(hidden_dim=64, num_blocks=1)
                for k in ("decl_suit", "decl_nt", "def_suit", "def_nt")
            },
            sd_models={
                k: BENMidSDMLP(hidden_dim=64, num_blocks=1)
                for k in ("mid_suit", "mid_nt")
            },
            device="cpu",
            meta={"version": "test"},
        )
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "ben_split_test.pt")
            engine.save_checkpoint(p)
            reloaded = BENSplitEngine.from_checkpoint(p, device="cpu")

        deal = build_deals(1, seed=77, include_stratified=False)[0]
        calls = [Call(CallType.BID, 1, Strain.HEARTS), Call(CallType.PASS)]
        bid, binfo = reloaded.choose_bid(deal.hands[Seat.SOUTH], calls, Seat.SOUTH, Seat.NORTH, vuln=0)
        self.assertIsInstance(bid, Call)
        self.assertEqual(binfo["source"], "ben_bidder_lstm")

        bi = reloaded.predict_bid_info(deal.hands[Seat.SOUTH], calls, Seat.SOUTH, Seat.NORTH, vuln=0)
        self.assertEqual(tuple(bi.shape), (20,))

        ctx = PlayContext(
            known_hands={
                Seat.SOUTH: list(deal.hands[Seat.SOUTH].cards),
                Seat.NORTH: list(deal.hands[Seat.NORTH].cards),
            },
            to_play=Seat.SOUTH,
            level=2,
            strain=Strain.HEARTS,
            declarer=Seat.SOUTH,
            calls=calls + [Call(CallType.BID, 2, Strain.HEARTS), Call(CallType.PASS), Call(CallType.PASS), Call(CallType.PASS)],
            dealer=Seat.NORTH,
        )
        worlds = sample_worlds(ctx, num_worlds=8, seed=11)
        rew = reloaded.score_worlds_bayes_bid(ctx, worlds, num_worlds=4, bayes_bid_beta=0.5)
        self.assertEqual(len(rew), 4)
        self.assertAlmostEqual(rew[0][1], 1.0, places=5)

        legal = list(deal.hands[Seat.SOUTH].cards)
        probs = reloaded.predict_play_probs(ctx, legal, bid_info_20=bi)
        self.assertEqual(len(probs), len(legal))
        self.assertAlmostEqual(sum(probs.values()), 1.0, places=4)

        sd_p = reloaded.predict_mid_sd_tricks(ctx, [w for w, _ in rew])
        self.assertIsNotNone(sd_p)
        self.assertEqual(tuple(sd_p.shape), (4, 14))
        self.assertTrue(torch.allclose(sd_p.sum(dim=-1), torch.ones(4), atol=1e-4))

        sd2 = reloaded.evaluate_moves_sd_2ply(ctx, legal[:3], rew)
        self.assertEqual(len(sd2), 3)
        for c in legal[:3]:
            self.assertIn("sd_expected_score", sd2[c])
            self.assertTrue(0.0 <= sd2[c]["sd_make_probability"] <= 1.0)

        # Partner-only Bayes reweighting is a clean no-op when partner (dummy) is already known
        rew_po_known = reloaded.score_worlds_bayes_bid(
            ctx, worlds, num_worlds=4, bayes_bid_beta=0.5, partner_only=True
        )
        self.assertEqual(rew_po_known, worlds[:4])

        # Partner-only Bayes reweighting runs when partner (East) is hidden (West defending)
        ctx_def = PlayContext(
            known_hands={
                Seat.WEST: list(deal.hands[Seat.WEST].cards),
                Seat.NORTH: list(deal.hands[Seat.NORTH].cards),
            },
            to_play=Seat.WEST,
            level=2,
            strain=Strain.HEARTS,
            declarer=Seat.SOUTH,
            calls=ctx.calls,
            dealer=Seat.NORTH,
        )
        w_def = sample_worlds(ctx_def, num_worlds=6, seed=13)
        rew_po_def = reloaded.score_worlds_bayes_bid(
            ctx_def, w_def, num_worlds=4, bayes_bid_beta=0.5, partner_only=True
        )
        self.assertEqual(len(rew_po_def), 4)
        self.assertAlmostEqual(rew_po_def[0][1], 1.0, places=5)


if __name__ == "__main__":
    unittest.main()
