#!/usr/bin/env python3
"""Run a duplicate match and generate a full Bid & Card-Play Postmortem report."""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, List, Optional, Tuple

RESEARCH_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(RESEARCH_DIR)
SRC_DIR = os.path.join(REPO_ROOT, "src")
for _p in (SRC_DIR, RESEARCH_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bid.arena import BiddingArena  # noqa: E402
from bid.belief_bidder import BeliefStateBidder  # noqa: E402
from bid.brill import BrillClient  # noqa: E402
from bid.bridge_llm import BridgeLLMAgent, best_device  # noqa: E402
from bid.bridge_llm_hybrid import BridgeLLMHybridAgent  # noqa: E402
from bid.eval_vs_dds import build_deals, load_bidding_system  # noqa: E402
from bid.postmortem import analyze_duplicate_match  # noqa: E402
from eval_bridge_llm import (  # noqa: E402
    HeuristicPlayPlayer,
    HybridPlayPlayer,
    RemoteBrillBidder,
    RemoteBrillPlayer,
    play_duplicate_board,
)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Automated duplicate Bid + Card-Play Postmortem Report")
    ap.add_argument("--candidate", choices=("belief-tdsl", "llm", "tdsl"), default="belief-tdsl")
    ap.add_argument("--fallback-bidder", choices=("none", "llm", "llm-hybrid", "bayes"), default="llm")
    ap.add_argument("--ckpt", default=os.path.join(REPO_ROOT, "data", "bridge_llm_brill_2500.pt"))
    ap.add_argument("--tdsl", default=os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"))
    ap.add_argument("--boards", type=int, default=4)
    ap.add_argument("--start-board", type=int, default=1, help="1-indexed first board to run")
    ap.add_argument("--seed", type=int, default=90210)
    ap.add_argument("--baseline", choices=("tdsl", "remote-brill"), default="remote-brill")
    ap.add_argument("--brill-cache", default=os.path.join(REPO_ROOT, "data", "brill_full_match_cache.json"))
    ap.add_argument("--delay", type=float, default=0.05)
    ap.add_argument("--play-agent", choices=("hybrid", "llm-hybrid", "heuristic"), default="hybrid")
    ap.add_argument("--baseline-play", choices=("heuristic", "hybrid"), default="heuristic")
    ap.add_argument("--hybrid-worlds", type=int, default=6)
    ap.add_argument("--use-suitc", action="store_true", default=True)
    ap.add_argument("--no-play-suitc", action="store_true", help="Disable SuitC advisor in HybridPlayPlayer")
    ap.add_argument("--use-quirk", action="store_true")
    ap.add_argument("--adaptive-worlds", action="store_true")
    ap.add_argument("--bid-worlds", type=int, default=0)
    ap.add_argument("--bid-top-k", type=int, default=3)
    ap.add_argument("--bid-entropy-threshold", type=float, default=0.35)
    ap.add_argument("--no-suitc-check", action="store_true", help="Disable SuitC note on declarer lead mistakes")
    ap.add_argument("--top-n", type=int, default=8, help="Number of top losing boards in deep-dive section")
    ap.add_argument("--out-md", default=None, help="Optional Markdown output file path")
    ap.add_argument("--out-json", default=None, help="Optional JSON output file path")
    ap.add_argument("--device", default="auto")
    args = ap.parse_args(argv)

    dev = best_device() if args.device == "auto" else args.device
    start_bd = max(1, int(args.start_board))
    deals = build_deals(start_bd - 1 + args.boards, seed=args.seed, include_stratified=False)[
        start_bd - 1 :
    ]

    brill_client: Optional[BrillClient] = None
    if args.baseline == "remote-brill":
        brill_client = BrillClient(cache_path=args.brill_cache)
        base_bidder: Any = RemoteBrillBidder(client=brill_client, delay=args.delay)
        base_player: Any = RemoteBrillPlayer(client=brill_client, delay=args.delay)
    else:
        base_bidder = load_bidding_system(args.tdsl)
        base_player = (
            HybridPlayPlayer(num_worlds=args.hybrid_worlds)
            if args.baseline_play == "hybrid"
            else HeuristicPlayPlayer()
        )

    neural_shared: Optional[BridgeLLMAgent] = None
    llm_hybrid_shared: Optional[BridgeLLMHybridAgent] = None

    def _get_neural() -> BridgeLLMAgent:
        nonlocal neural_shared
        if neural_shared is None:
            if not args.ckpt:
                raise ValueError("--ckpt is required for llm / llm-hybrid")
            neural_shared = BridgeLLMAgent.from_checkpoint(args.ckpt, device=dev)
        return neural_shared

    def _get_llm_hybrid() -> BridgeLLMHybridAgent:
        nonlocal llm_hybrid_shared
        if llm_hybrid_shared is None:
            cont = (
                BeliefStateBidder(args.tdsl, fallback_bidder=_get_neural())
                if args.bid_worlds > 0
                else None
            )
            llm_hybrid_shared = BridgeLLMHybridAgent(
                neural=_get_neural(),
                num_worlds=args.hybrid_worlds,
                bid_worlds=args.bid_worlds,
                bid_top_k=args.bid_top_k,
                bid_entropy_threshold=args.bid_entropy_threshold,
                continuation_bidder=cont,
            )
        return llm_hybrid_shared

    try:
        if args.candidate == "tdsl":
            cand_bidder: Any = load_bidding_system(args.tdsl)
        elif args.candidate == "llm":
            cand_bidder = _get_llm_hybrid() if args.bid_worlds > 0 or args.play_agent == "llm-hybrid" else _get_neural()
        else:
            fb: Optional[Any] = None
            if args.fallback_bidder == "llm":
                fb = _get_neural()
            elif args.fallback_bidder == "llm-hybrid":
                fb = _get_llm_hybrid()
            elif args.fallback_bidder == "bayes":
                from bid.bayesian_search import BayesianSingleDummyBidder

                fb = BayesianSingleDummyBidder(args.tdsl, num_worlds=max(8, args.hybrid_worlds), pool_size=80)
            cand_bidder = BeliefStateBidder(args.tdsl, fallback_bidder=fb)

        if args.play_agent == "llm-hybrid":
            cand_player: Any = _get_llm_hybrid()
        elif args.play_agent == "hybrid":
            cand_player = HybridPlayPlayer(
                num_worlds=args.hybrid_worlds,
                use_suitc=(args.use_suitc and not args.no_play_suitc),
                use_quirk=args.use_quirk,
                adaptive_worlds=args.adaptive_worlds,
            )
        else:
            cand_player = HeuristicPlayPlayer()

        arena = BiddingArena(deterministic=True)
        board_records: List[Tuple[int, Any, Any]] = []
        for idx, deal in enumerate(deals, start=start_bd):
            rec = play_duplicate_board(
                deal, cand_bidder, cand_player, base_bidder, base_player, arena=arena
            )
            board_records.append((idx, deal, rec))

        report = analyze_duplicate_match(board_records, check_suitc=not args.no_suitc_check)
        md_text = report.render_markdown(top_n=args.top_n)
        print(md_text)

        if args.out_md:
            os.makedirs(os.path.dirname(os.path.abspath(args.out_md)), exist_ok=True)
            with open(args.out_md, "w", encoding="utf-8") as f:
                f.write(md_text + "\n")
        if args.out_json:
            os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
            with open(args.out_json, "w", encoding="utf-8") as f:
                json.dump(report.to_dict(), f, indent=2)
    finally:
        if brill_client is not None:
            brill_client.flush_cache()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
