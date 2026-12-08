"""Offline unit tests for Remote Brill distillation & active DAgger."""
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

from bid.brill.models import AutobidResult, BidResult  # noqa: E402
from bid.bridge_dataset import pack_examples, split_dataset_by_board  # noqa: E402
from bid.bridge_llm import BridgeLLM, BridgeLLMAgent, BridgeLLMConfig, best_device  # noqa: E402
from bid.eval_vs_dds import build_deals  # noqa: E402
from distill_brill_llm import (  # noqa: E402
    harvest_brill_autobid,
    harvest_brill_dagger,
    load_dagger_jsonl_examples,
    mix_packed_datasets,
)
from train_bridge_llm import train_stage1  # noqa: E402


class _MockBrillClient:
    """Offline stand-in for BrillClient."""

    def __init__(self):
        self.bid_calls = 0

    def autobid_hands(self, hands, dealer="N", vul=0, **kw):
        return AutobidResult(auction="1C-P-1H-P-2H-P-P-P")

    def bid(self, hand, ctx="", seat=None, dealer=None, vul=0):
        # Always choose legal Pass unless auction just opened (legal 1C).
        self.bid_calls += 1
        return BidResult(bid="1C" if not ctx else "P")


class TestBridgeLLMBrillDistill(unittest.TestCase):
    def test_load_dagger_jsonl_examples(self):
        path = os.path.join(REPO_ROOT, "data", "traces", "dagger_dd_harvest.jsonl")
        if not os.path.exists(path):
            self.skipTest("cached dagger_dd_harvest.jsonl not present")
        exs = load_dagger_jsonl_examples(path)
        self.assertGreater(len(exs), 100)
        for ex in exs:
            aid = ex["action_target"]
            self.assertTrue(bool(ex["legal_mask"][aid].item()))
            self.assertGreater(len(ex["tokens"]), 4)
            self.assertGreaterEqual(ex["trick_target"], 0)
            self.assertLessEqual(ex["trick_target"], 13)
        packed = pack_examples(exs)
        tr_idx, val_idx = split_dataset_by_board(packed, val_frac=0.2, seed=7)
        self.assertGreater(len(tr_idx), 0)
        self.assertGreater(len(val_idx), 0)

    def test_harvest_autobid_dagger_and_finetune_mix(self):
        torch.manual_seed(11)
        dev = best_device()
        cfg = BridgeLLMConfig.from_preset("tiny", max_seq_len=384)
        model = BridgeLLM(cfg).to(dev)
        client = _MockBrillClient()
        deals = build_deals(4, seed=404, include_stratified=False)

        brill_packed = harvest_brill_autobid(
            deals=deals,
            client=client,
            include_play=True,
            play_teacher="heuristic",
            delay=0.0,
            concurrency=2,
        )
        self.assertGreater(brill_packed["metadata"]["num_bid_examples"], 16)
        self.assertGreater(brill_packed["metadata"]["num_play_examples"], 0)

        # Exercise active DAgger matching against the offline mock Brill client
        student = BridgeLLMAgent(model, device=dev, temperature=0.0)
        dagger_packed, summary = harvest_brill_dagger(
            deals=deals[:2],
            student_agent=student,
            client=client,
            disagreement_repeat=2,
            delay=0.0,
        )
        self.assertEqual(summary["boards"], 2)
        self.assertGreater(dagger_packed["action_targets"].numel(), 0)

        mixed = mix_packed_datasets(
            primary=brill_packed,
            replay=dagger_packed,
            replay_max_examples=12,
            seed=42,
        )
        self.assertGreater(
            int(mixed["action_targets"].numel()),
            int(brill_packed["action_targets"].numel()),
        )

        with tempfile.TemporaryDirectory() as td:
            base_ckpt = os.path.join(td, "tiny_base.pt")
            ft_ckpt = os.path.join(td, "tiny_ft.pt")
            model.save_checkpoint(base_ckpt)
            res = train_stage1(
                packed=mixed,
                epochs=2,
                batch_size=16,
                lr=5e-4,
                warmup_steps=2,
                val_frac=0.25,
                out_path=ft_ckpt,
                resume_path=base_ckpt,
                verbose=False,
            )
            self.assertTrue(os.path.exists(ft_ckpt))
            self.assertTrue(math.isfinite(res["best_val_loss"]))
            reloaded, _ = BridgeLLM.load_checkpoint(ft_ckpt, device="cpu")
            self.assertEqual(reloaded.cfg.d_model, cfg.d_model)

    def test_harvest_dagger_tdsl_fallback_only(self):
        tdsl_path = os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
        if not os.path.exists(tdsl_path):
            self.skipTest("brill_jps_diff.tdsl not present")
        torch.manual_seed(17)
        dev = best_device()
        cfg = BridgeLLMConfig.from_preset("tiny", max_seq_len=384)
        model = BridgeLLM(cfg).to(dev)
        student = BridgeLLMAgent(model, device=dev, temperature=0.0)
        deals = build_deals(4, seed=404, include_stratified=False)

        c_all = _MockBrillClient()
        _, sum_all = harvest_brill_dagger(
            deals=deals,
            student_agent=student,
            client=c_all,
            disagreement_repeat=2,
            delay=0.0,
            tdsl_fallback_only=False,
        )
        c_fb = _MockBrillClient()
        _, sum_fb = harvest_brill_dagger(
            deals=deals,
            student_agent=student,
            client=c_fb,
            disagreement_repeat=2,
            delay=0.0,
            tdsl_fallback_only=True,
            tdsl_path=tdsl_path,
        )
        self.assertFalse(sum_all["tdsl_fallback_only"])
        self.assertTrue(sum_fb["tdsl_fallback_only"])
        self.assertLess(sum_fb["student_steps"], sum_all["student_steps"])
        self.assertLess(c_fb.bid_calls, c_all.bid_calls)


if __name__ == "__main__":
    unittest.main()
