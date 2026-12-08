"""Tests for Milestone 3: BridgeLLMHybridAgent, duplicate IMP eval, and Stage-3 RL."""
from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
RESEARCH_DIR = os.path.join(REPO_ROOT, "research")
for _p in (SRC_DIR, RESEARCH_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bid.bridge_llm import BridgeLLM, BridgeLLMAgent, BridgeLLMConfig, best_device  # noqa: E402
from bid.bridge_llm_hybrid import (  # noqa: E402
    BridgeLLMHybridAgent,
    _infer_shown_voids,
    _sample_void_consistent_worlds,
)
from bid.eval_vs_dds import build_deals  # noqa: E402
from bid.models import Call, CallType, Seat, Strain, Suit  # noqa: E402
from bid.play_hybrid import PlayContext  # noqa: E402
from bid.seat_api import derive_play, legal_cards  # noqa: E402
from eval_bridge_llm import evaluate_duplicate_match  # noqa: E402
from rl_bridge_llm import collect_duplicate_rollout, train_rl_selfplay  # noqa: E402


class TestBridgeLLMMilestone3(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(7)
        self.device = best_device()
        self.cfg = BridgeLLMConfig.from_preset("tiny", max_seq_len=384)
        self.model = BridgeLLM(self.cfg).to(self.device)
        self.neural = BridgeLLMAgent(self.model, device=self.device, temperature=0.0)

    def test_hybrid_agent_belief_reweight_and_full_rollout(self):
        hybrid = BridgeLLMHybridAgent(
            neural=self.neural,
            num_worlds=4,
            belief_beta=0.35,
            prior_weight=10.0,
            entropy_threshold=0.0,
        )
        deal = build_deals(1, seed=212, include_stratified=False)[0]
        calls = [Call(CallType.BID, 3, Strain.NT)]
        level, strain, declarer, doubled = 3, Strain.NT, deal.dealer, 0
        dummy_seat = declarer.partner

        hands_rem = {s: list(deal.hands[s].cards) for s in Seat}
        played = []
        played_cards = []
        sources = []

        for _ in range(52):
            to_play, trick = derive_play(played_cards, declarer, strain)
            shown_dummy = None
            if to_play == dummy_seat:
                shown_dummy = list(deal.hands[declarer].cards)
            elif len(played) > 0:
                shown_dummy = list(deal.hands[dummy_seat].cards)

            card, info = hybrid.choose_card(
                hand=hands_rem[to_play],
                played=played,
                calls=calls,
                to_play=to_play,
                dealer=deal.dealer,
                declarer=declarer,
                level=level,
                strain=strain,
                doubled=doubled,
                vuln=deal.vuln,
                dummy_cards=shown_dummy,
            )
            legal = legal_cards(hands_rem[to_play], trick)
            self.assertIn(card, legal)
            sources.append(info["source"])
            hands_rem[to_play].remove(card)
            played.append((to_play, card))
            played_cards.append(card)

        self.assertIn("bridge_llm_hybrid", sources)
        self.assertEqual(len(played), 52)

    def test_duplicate_match_symmetry(self):
        deals = build_deals(4, seed=303, include_stratified=False)
        res = evaluate_duplicate_match(
            deals=deals,
            cand_bidder=self.neural,
            cand_player=self.neural,
            base_bidder=self.neural,
            base_player=self.neural,
        )
        self.assertEqual(res["boards"], 4)
        self.assertEqual(res["total_imp"], 0)
        self.assertEqual(res["mean_imp"], 0.0)
        self.assertEqual(res["mean_dd_bid_imp"], 0.0)
        self.assertEqual(res["ties"], 4)

    def test_stage3_rl_selfplay_step(self):
        with tempfile.TemporaryDirectory() as td:
            sft_ckpt = os.path.join(td, "tiny_sft.pt")
            rl_ckpt = os.path.join(td, "tiny_rl.pt")
            self.model.save_checkpoint(sft_ckpt, extra={"tag": "test"})

            init_weight = self.model.policy_head.weight.detach().clone().cpu()
            res = train_rl_selfplay(
                sft_ckpt=sft_ckpt,
                iters=2,
                boards_per_iter=4,
                ppo_epochs=2,
                batch_size=32,
                lr=5e-4,
                kl_beta=0.04,
                out_path=rl_ckpt,
                verbose=False,
            )
            self.assertTrue(os.path.exists(rl_ckpt))
            hist = res["history"]
            self.assertEqual(len(hist), 2)
            for rec in hist:
                self.assertGreater(rec["examples"], 0)
                self.assertTrue(math.isfinite(rec["total_loss"]))
                self.assertTrue(math.isfinite(rec["kl"]))
                self.assertGreaterEqual(rec["kl"], -1e-5)

            loaded, extra = BridgeLLM.load_checkpoint(rl_ckpt, device="cpu")
            self.assertIn("rl_history", extra)
            delta = (loaded.policy_head.weight.detach() - init_weight).abs().max().item()
            self.assertGreater(delta, 0.0)

    def test_hybrid_fallback_rl_selfplay(self):
        tdsl_path = os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
        if not os.path.exists(tdsl_path):
            self.skipTest("brill_jps_diff.tdsl not present")
        deals = build_deals(4, seed=42, include_stratified=False)
        full_recs, _ = collect_duplicate_rollout(
            deals=deals,
            policy_agent=self.neural,
            opp_agent=self.neural,
            include_play=False,
            hybrid_fallback=False,
        )
        fb_recs, _ = collect_duplicate_rollout(
            deals=deals,
            policy_agent=self.neural,
            opp_agent=self.neural,
            include_play=False,
            tdsl_path=tdsl_path,
            hybrid_fallback=True,
        )
        self.assertGreater(len(full_recs), 0)
        self.assertLess(len(fb_recs), len(full_recs))

        with tempfile.TemporaryDirectory() as td:
            sft_ckpt = os.path.join(td, "tiny_sft.pt")
            rl_ckpt = os.path.join(td, "tiny_hyb_rl.pt")
            self.model.save_checkpoint(sft_ckpt)
            res = train_rl_selfplay(
                sft_ckpt=sft_ckpt,
                iters=1,
                boards_per_iter=4,
                ppo_epochs=1,
                batch_size=16,
                lr=5e-4,
                kl_beta=0.04,
                include_play=False,
                tdsl_path=tdsl_path,
                hybrid_fallback=True,
                out_path=rl_ckpt,
                verbose=False,
            )
            self.assertTrue(os.path.exists(rl_ckpt))
            self.assertEqual(len(res["history"]), 1)

    def test_shown_voids_respected_by_hybrid_sampler(self):
        deal = build_deals(1, seed=212, include_stratified=False)[0]
        w_card = deal.hands[Seat.WEST].cards[0]
        led_suit = w_card.suit
        n_card = deal.hands[Seat.NORTH].cards[0]
        # Construct an off-suit discard by East on West's lead to signal a void.
        e_card = next(c for c in deal.hands[Seat.EAST].cards if c.suit != led_suit)
        s_card = deal.hands[Seat.SOUTH].cards[0]
        played = [
            (Seat.WEST, w_card),
            (Seat.NORTH, n_card),
            (Seat.EAST, e_card),
            (Seat.SOUTH, s_card),
        ]
        voids = _infer_shown_voids(played)
        self.assertEqual(voids[Seat.EAST], {led_suit})

        ctx = PlayContext(
            known_hands={
                Seat.NORTH: list(deal.hands[Seat.NORTH].cards),
                Seat.SOUTH: list(deal.hands[Seat.SOUTH].cards),
            },
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
            played=played,
            trick=[],
        )
        worlds = _sample_void_consistent_worlds(ctx, num_worlds=8, voids=voids, seed=99)
        self.assertEqual(len(worlds), 8)
        for world, _ in worlds:
            self.assertEqual(len(world[Seat.EAST]), 13)
            self.assertEqual(len(world[Seat.WEST]), 13)
            unseen_east = [c for c in world[Seat.EAST] if c != e_card]
            self.assertFalse(any(c.suit == led_suit for c in unseen_east))


if __name__ == "__main__":
    unittest.main()
