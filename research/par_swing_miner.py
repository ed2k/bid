#!/usr/bin/env python3
"""Par-Swing Failure Miner modeled on `../ben/src/badcontracts.py`.

Plays duplicate boards with deterministic or search-enabled bidders, compares each
resulting NS double-dummy score against `DDSolver.calculate_par`, buckets boards
into BEN-style error tiers (`matching <=100`, `gameswing 101..500`, `worse
501..1000`, `slamswing >1000`), and categorizes failure modes for targeted
DAgger / JPS training rounds.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from typing import Any, Dict, List, Optional

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bid.arena import BiddingArena
from bid.dds import DDSolver
from bid.eval_vs_dds import build_deals, load_decision_net_dsl
from bid.sampling import Deal, PartialState
from bid.models import Strain
from bid.scoring import diff_to_imps


def classify_par_swing(
    deal: Deal,
    history: List[Any],
    dd_ns_score: float,
    par_ns_score: int,
    par_contract: str,
) -> Dict[str, Any]:
    """Classify one board's `|dd_ns_score - par_ns_score|` into BEN tiers & root causes."""
    ps = PartialState(deal.dealer, deal.hands[deal.dealer], history, deal.dealer, deal.vuln)
    contract_tuple = ps.get_contract(allow_incomplete=True)
    if contract_tuple is None:
        contract_str = "PASS"
        lvl, strain, decl_seat, dbl = 0, Strain.NT, deal.dealer, 0
        tricks = 0
    else:
        lvl, strain, decl_seat, dbl = contract_tuple
        st_lbl = ["C", "D", "H", "S", "NT"][strain.value]
        dbl_lbl = "XX" if dbl == 2 else ("X" if dbl == 1 else "")
        contract_str = f"{lvl}{st_lbl}{dbl_lbl}"
        tricks = DDSolver.get_tricks(deal, strain, decl_seat)

    abs_diff = abs(float(dd_ns_score) - float(par_ns_score))
    signed_diff = float(dd_ns_score) - float(par_ns_score)
    imp_mag = diff_to_imps(int(round(abs_diff)))

    if abs_diff <= 100.0:
        bucket = "matching"
    elif abs_diff <= 500.0:
        bucket = "gameswing"
    elif abs_diff <= 1000.0:
        bucket = "worse"
    else:
        bucket = "slamswing"

    par_lvl = int(par_contract[0]) if par_contract and par_contract[0].isdigit() else 0
    failure_tag = "ok"
    if bucket != "matching":
        if par_lvl >= 6 and lvl < 6:
            failure_tag = "missed_slam"
        elif lvl >= 6 and contract_tuple is not None and tricks < lvl + 6:
            failure_tag = "overbid_slam"
        elif dbl >= 1 and contract_tuple is not None and tricks < lvl + 6:
            failure_tag = "penalty_disaster"
        elif contract_tuple is not None and strain == Strain.NT and tricks < lvl + 6:
            failure_tag = "unstopped_nt"
        elif par_lvl in (3, 4, 5) and lvl < par_lvl:
            failure_tag = "missed_game"
        elif lvl >= 3 and contract_tuple is not None and tricks < lvl + 6:
            failure_tag = "overbid_game"
        else:
            failure_tag = "competitive_swing"

    return {
        "bucket": bucket,
        "failure_tag": failure_tag,
        "contract": contract_str,
        "declarer": str(decl_seat) if contract_tuple is not None else "NONE",
        "tricks": int(tricks),
        "dd_ns_score": float(dd_ns_score),
        "par_ns_score": int(par_ns_score),
        "par_contract": par_contract,
        "abs_diff": float(abs_diff),
        "signed_diff": float(signed_diff),
        "imp_loss_vs_par": int(imp_mag),
        "auction": " ".join(str(c) for c in history),
    }


def mine_par_swings(
    deals: List[Deal],
    ns_model: Any,
    ew_model: Optional[Any] = None,
    deterministic: bool = True,
) -> Dict[str, Any]:
    """Run `deals` through `BiddingArena` and summarize par-swing failure buckets."""
    opp = ew_model or ns_model
    arena = BiddingArena(deterministic=deterministic)
    DDSolver.solve_dd_tables_batch(deals)

    bucket_counts: Counter = Counter()
    tag_counts: Counter = Counter()
    records: List[Dict[str, Any]] = []
    worst_records: List[Dict[str, Any]] = []

    for idx, deal in enumerate(deals):
        hist, ns_score = arena.play_board(deal, ns_model, opp)
        par_score, par_contract = DDSolver.calculate_par(deal, deal.vuln)
        rec = classify_par_swing(deal, hist, ns_score, par_score, par_contract)
        rec["board"] = idx
        bucket_counts[rec["bucket"]] += 1
        tag_counts[rec["failure_tag"]] += 1
        records.append(rec)
        if rec["bucket"] != "matching":
            worst_records.append(rec)

    worst_records.sort(key=lambda r: (-r["abs_diff"], r["board"]))
    n = len(deals)
    mean_imp_loss = sum(r["imp_loss_vs_par"] for r in records) / n if n else 0.0
    return {
        "n_boards": n,
        "mean_imp_loss": mean_imp_loss,
        "buckets": dict(bucket_counts),
        "failure_tags": dict(tag_counts),
        "worst_boards": worst_records[:25],
        "boards": records,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default=os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl"))
    ap.add_argument("--opp", default=None, help="Optional EW opponent DSL (defaults to self-play)")
    ap.add_argument("--boards", type=int, default=64)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=None, help="Optional JSON output path")
    args = ap.parse_args()

    ns_net = load_decision_net_dsl(args.model)
    ew_net = load_decision_net_dsl(args.opp) if args.opp else ns_net
    deals = build_deals(args.boards, seed=args.seed, include_stratified=False)
    report = mine_par_swings(deals, ns_net, ew_net, deterministic=True)

    print(
        f"Par-Swing Miner ({os.path.basename(args.model)}, {report['n_boards']} bds, seed={args.seed}): "
        f"mean_imp_loss={report['mean_imp_loss']:.3f}"
    )
    print("  Buckets:", report["buckets"])
    print("  Failure tags:", report["failure_tags"])
    for wb in report["worst_boards"][:5]:
        print(
            f"  Board #{wb['board']}: {wb['contract']} by {wb['declarer']} ({wb['dd_ns_score']:+.0f}) "
            f"vs Par {wb['par_contract']} ({wb['par_ns_score']:+d}) [{wb['bucket']} / {wb['failure_tag']}]"
        )
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w") as f:
            json.dump(report, f, indent=2)
        print(f"  Saved report to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
