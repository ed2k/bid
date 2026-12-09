#!/usr/bin/env python3
"""Build a packed full-board (Auction + Card Play) dataset for BridgeLLM."""
from __future__ import annotations

import argparse
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bid.bridge_dataset import generate_dataset, save_bridge_dataset  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate full-board BridgeLLM training dataset")
    ap.add_argument("--boards", type=int, default=1000, help="Number of deals to generate")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--tdsl", default=os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"))
    ap.add_argument("--no-belief-bidder", action="store_true",
                    help="Use raw TreeDSL instead of BeliefStateBidder")
    ap.add_argument("--play-teacher", choices=("heuristic", "dd", "hybrid"),
                    default="heuristic", help="Card-play teacher policy")
    ap.add_argument("--hybrid-worlds", type=int, default=4,
                    help="Worlds per decision when --play-teacher hybrid")
    ap.add_argument("--no-play", action="store_true", help="Only emit bidding examples")
    ap.add_argument("--keep-forced", action="store_true",
                    help="Keep single-legal-card plays in the dataset")
    ap.add_argument("--auto-alerts", action="store_true",
                    help="Inject AuctionBeliefState-inferred ALERT:* tokens after calls")
    ap.add_argument("--max-seq-len", type=int, default=320)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--out", default=os.path.join(REPO_ROOT, "data", "bridge_llm_stage1.pt"))
    args = ap.parse_args()

    packed = generate_dataset(
        num_boards=args.boards,
        seed=args.seed,
        bidder_path=args.tdsl,
        use_belief_bidder=not args.no_belief_bidder,
        play_teacher=args.play_teacher,
        hybrid_worlds=args.hybrid_worlds,
        include_play=not args.no_play,
        skip_forced_plays=not args.keep_forced,
        auto_alerts=args.auto_alerts,
        max_seq_len=args.max_seq_len,
        workers=args.workers,
    )
    save_bridge_dataset(args.out, packed)
    m = packed["metadata"]
    size_mb = os.path.getsize(args.out) / (1024 * 1024)
    print(
        f"Saved {args.out} ({size_mb:.2f} MB) | boards={m['num_boards']} "
        f"(passed_out={m['passed_out_boards']}) | bid={m['num_bid_examples']} "
        f"play={m['num_play_examples']} | teacher={m['play_teacher']} | "
        f"time={m['elapsed_sec']}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
