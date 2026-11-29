#!/usr/bin/env python3
"""Precompute and attach BEN Single-Dummy `(B, 4, 5, 14)` trick probability tensors
to existing `DealBundle` `.pt` checkpoints (`colab_bundle_r5_strat.pt`, `colab_bundle_500.pt`).
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Sequence

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bid import tensor_arena as ga
from bid.single_dummy_nn import SingleDummyContractEvaluator


def populate_sd_bundle(
    bundle_paths: Sequence[str],
    sd_weights: str = os.path.join(REPO_ROOT, "data", "ben_sd_lead.pt"),
    device: str = "cpu",
) -> None:
    dev = ga.pick_device(device)
    evaluator = SingleDummyContractEvaluator.from_checkpoint(sd_weights, device=dev)
    for b_path in bundle_paths:
        t0 = time.perf_counter()
        bundle = ga.DealBundle.load(b_path, device=dev)
        probs = evaluator.precompute_bundle_sd_trick_probs(bundle)
        assert probs.shape == (bundle.num_boards, 4, 5, 14), f"Unexpected shape {probs.shape}"
        assert torch.isfinite(probs.to(torch.float32)).all().item(), "Non-finite SD trick probs"
        rsums = probs.to(torch.float32).sum(dim=-1)
        min_s, max_s = float(rsums.min().item()), float(rsums.max().item())
        assert min_s >= 0.995 and max_s <= 1.005, f"Bad SD row sums [{min_s}, {max_s}]"

        bundle.sd_trick_probs = probs
        bundle.eval_sd_weight = 0.0
        bundle.save(b_path)
        print(
            f"[build_sd_bundle] {b_path}: shape={tuple(probs.shape)} "
            f"row_sum=[{min_s:.4f}, {max_s:.4f}] in {time.perf_counter() - t0:.1f}s",
            flush=True,
        )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--bundles",
        nargs="+",
        default=[
            os.path.join(REPO_ROOT, "data", "colab_bundle_r5_strat.pt"),
            os.path.join(REPO_ROOT, "data", "colab_bundle_500.pt"),
        ],
    )
    ap.add_argument("--sd-weights", default=os.path.join(REPO_ROOT, "data", "ben_sd_lead.pt"))
    ap.add_argument("--device", default="cpu")
    args = ap.parse_args()
    populate_sd_bundle(args.bundles, sd_weights=args.sd_weights, device=args.device)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
