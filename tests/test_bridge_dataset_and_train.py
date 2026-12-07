"""Tests for full-board dataset generation, Stage-1 training, and BridgeLLMAgent."""

import os
import sys
import tempfile
import unittest

import torch

from bid.belief_bidder import BeliefStateBidder
from bid.bridge_dataset import (
    BridgeBoardDataset,
    collate_bridge_batch,
    generate_board_examples,
    generate_dataset,
    load_bridge_dataset,
    save_bridge_dataset,
    split_dataset_by_board,
)
from bid.bridge_llm import BridgeLLMAgent
from bid.dds import DDSolver
from bid.eval_vs_dds import BiddingArena, build_deals
from bid.models import CallType, Seat
from bid.seat_api import contract_of, derive_play, legal_cards

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESEARCH_DIR = os.path.join(REPO_ROOT, "research")
if RESEARCH_DIR not in sys.path:
    sys.path.insert(0, RESEARCH_DIR)

from train_bridge_llm import train_stage1  # noqa: E402


class TestBridgeDatasetAndTraining(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tdsl_path = os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
        cls.bidder = BeliefStateBidder(cls.tdsl_path)

    def test_generate_board_examples_heuristic_and_dd(self):
        deal = build_deals(3, seed=12, include_stratified=False)[0]
        exs_h, po_h = generate_board_examples(
            deal, self.bidder, board_id=0, play_teacher="heuristic", skip_forced_plays=False
        )
        self.assertGreaterEqual(len(exs_h), 4)
        for ex in exs_h:
            self.assertTrue(ex["legal_mask"][ex["action_target"]].item())
            self.assertEqual(ex["belief_targets"].shape, (52,))
            self.assertEqual(ex["belief_mask"].shape, (52,))
            self.assertIn(ex["phase"], (0, 1))
            self.assertTrue(0 <= ex["trick_target"] <= 13)
        if not po_h:
            n_play = sum(1 for ex in exs_h if ex["phase"] == 1)
            self.assertEqual(n_play, 52)

        # Verify DD teacher skips trivial singletons cleanly when skip_forced_plays=True
        if DDSolver._find_and_load_lib() is not None:
            exs_dd, _ = generate_board_examples(
                deal, self.bidder, board_id=1, play_teacher="dd", skip_forced_plays=True
            )
            for ex in exs_dd:
                self.assertTrue(ex["legal_mask"][ex["action_target"]].item())

    def test_pack_save_load_split_and_collate(self):
        packed = generate_dataset(
            num_boards=8,
            seed=21,
            bidder_path=self.tdsl_path,
            use_belief_bidder=True,
            bidder=self.bidder,
            play_teacher="heuristic",
            workers=1,
        )
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "ds.pt")
            save_bridge_dataset(p, packed)
            loaded = load_bridge_dataset(p)

        train_idx, val_idx = split_dataset_by_board(loaded, val_frac=0.25, seed=7)
        self.assertTrue(train_idx and val_idx)
        train_boards = {int(loaded["board_ids"][i].item()) for i in train_idx}
        val_boards = {int(loaded["board_ids"][i].item()) for i in val_idx}
        self.assertEqual(len(train_boards & val_boards), 0)

        ds = BridgeBoardDataset(loaded, train_idx)
        batch = collate_bridge_batch([ds[i] for i in range(min(4, len(ds)))])
        self.assertEqual(batch["legal_mask"].shape[1], 90)
        self.assertEqual(batch["belief_targets"].shape[1:], (52,))

    def test_stage1_training_and_agent_full_board_rollout(self):
        packed = generate_dataset(
            num_boards=12,
            seed=55,
            bidder_path=self.tdsl_path,
            use_belief_bidder=True,
            bidder=self.bidder,
            play_teacher="heuristic",
            workers=1,
        )
        with tempfile.TemporaryDirectory() as td:
            ckpt = os.path.join(td, "tiny_stage1.pt")
            res = train_stage1(
                packed=packed,
                preset="tiny",
                epochs=3,
                batch_size=64,
                lr=1.5e-3,
                warmup_steps=3,
                val_frac=0.2,
                out_path=ckpt,
                verbose=False,
            )
            self.assertTrue(os.path.exists(ckpt))
            hist = res["history"]
            self.assertEqual(len(hist), 3)
            self.assertLess(hist[-1]["train_loss"], hist[0]["train_loss"])

            # Load checkpoint into BridgeLLMAgent and play an entire auction + 52 cards legally
            agent = BridgeLLMAgent.from_checkpoint(ckpt)
            deal = build_deals(1, seed=101, include_stratified=False)[0]
            arena = BiddingArena(deterministic=True)
            calls, _ = arena.play_board(deal, agent, agent)
            self.assertGreaterEqual(len(calls), 4)

            con = contract_of(calls, deal.dealer, deal.vuln)
            if con is None:
                # Play one synthetic 3NT contract on this deal to exercise agent.choose_card
                from bid.models import Call, Strain
                calls = [Call(CallType.BID, 3, Strain.NT)]
                con = (3, Strain.NT, deal.dealer, 0)

            level, strain, declarer, doubled = con
            hands_rem = {s: list(deal.hands[s].cards) for s in Seat}
            played = []
            played_cards_only = []
            for _ in range(52):
                to_play, trick = derive_play(played_cards_only, declarer, strain)
                dummy_seat = declarer.partner
                shown_dummy = (
                    list(deal.hands[declarer].cards)
                    if to_play == dummy_seat
                    else (list(deal.hands[dummy_seat].cards) if len(played) > 0 and to_play != dummy_seat else None)
                )
                card, info = agent.choose_card(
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
                self.assertEqual(info["belief_probs"].shape, (52, 4))
                hands_rem[to_play].remove(card)
                played.append((to_play, card))
                played_cards_only.append(card)
            self.assertEqual(len(played), 52)


if __name__ == "__main__":
    unittest.main()
