#!/usr/bin/env python3
"""Distill `BENPyTorchBidder` (`data/ben_21gf_bidder.pt`) into a TensorCore-fast
symbolic `.dsl` opponent (`system/ben_21gf_distilled.dsl`) for GPU JPS training.

Plays disjoint training deals (`--seed 101`, never touching Colab Val/Test
boards) with `BENPyTorchBidder`, extracts the 158 canonical `BridgeFeatures`,
partitions turns into 7 mutually-exclusive slices guarded solely by canonical
`FEAT_TO_COL` conditions, fits per-slice `ID3DecisionTree` classifiers,
compacts via `DiffDSLNet`, and reports out-of-sample turn fidelity on `--eval-seed`.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from collections import defaultdict
from typing import Any, Dict, List, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bid import tensor_arena as ga
from bid.decision_net import DecisionNet, DecisionNetRule, RuleCondition
from bid.diff_dsl_net import DiffDSLNet
from bid.epbot_adapter import BENPyTorchBidder
from bid.eval_vs_dds import build_deals, load_decision_net_dsl
from bid.features import BridgeFeatures
from bid.learner import ID3DecisionTree, id3_tree_to_rules
from bid.models import Call, CallType, Seat
from bid.sampling import PartialState


_SLICE_GUARDS: Dict[str, List[Tuple[str, str, Any]]] = {
    "open_uncont": [("is_opening", "==", True), ("opponents_bid", "==", False)],
    "open_cont": [("is_opening", "==", True), ("opponents_bid", "==", True)],
    "resp_first_uncont": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", False),
        ("my_last_call", "==", "NONE"),
    ],
    "later_uncont_low": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", False),
        ("my_last_call", "!=", "NONE"),
        ("last_bid_level", "<=", 3),
    ],
    "later_uncont_high": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", False),
        ("my_last_call", "!=", "NONE"),
        ("last_bid_level", ">=", 4),
    ],
    "later_cont_low": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("last_bid_level", "<=", 2),
    ],
    "later_cont_high": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("last_bid_level", ">=", 3),
    ],
}


def _make_row_cls(keys: Tuple[str, ...]) -> Any:
    def _keys(self) -> Tuple[str, ...]:
        return keys

    def _get(self, k: str, default: Any = None) -> Any:
        return getattr(self, k, default)

    return type("BenFeatRow", (), {"__slots__": tuple(keys), "keys": _keys, "get": _get})


def _classify_slice(feats: Dict[str, Any]) -> str:
    is_open = bool(feats["is_opening"])
    opps_bid = bool(feats["opponents_bid"])
    if is_open:
        return "open_cont" if opps_bid else "open_uncont"
    if not opps_bid:
        if str(feats["my_last_call"]) == "NONE":
            return "resp_first_uncont"
        return "later_uncont_low" if int(feats["last_bid_level"]) <= 3 else "later_uncont_high"
    return "later_cont_low" if int(feats["last_bid_level"]) <= 2 else "later_cont_high"


def collect_ben_traces(
    ben: BENPyTorchBidder,
    sparring_net: DecisionNet,
    n_boards: int,
    seed: int,
) -> Dict[str, Tuple[List[Any], List[Call]]]:
    """Play self-play + vs-sparring boards and collect `(FeatRow, ben_call)` by slice."""
    deals = build_deals(n_boards, seed=seed, include_stratified=False)
    feat_keys = tuple(ga.FEATURE_KEYS)
    RowCls = _make_row_cls(feat_keys)

    grouped: Dict[str, Tuple[List[Any], List[Call]]] = defaultdict(lambda: ([], []))
    n_self = n_boards // 2

    for b_idx, deal in enumerate(deals):
        # First half: BEN vs BEN; second half: alternating BEN NS vs sparring EW
        if b_idx < n_self:
            ben_seats = {Seat.NORTH, Seat.EAST, Seat.SOUTH, Seat.WEST}
        elif b_idx % 2 == 0:
            ben_seats = {Seat.NORTH, Seat.SOUTH}
        else:
            ben_seats = {Seat.EAST, Seat.WEST}

        history: List[Call] = []
        curr = deal.dealer
        while len(history) < 36:
            ps = PartialState(curr, deal.hands[curr], history, deal.dealer, deal.vuln)
            if ps.is_auction_over():
                break
            hand = deal.hands[curr]
            if curr in ben_seats:
                feats = BridgeFeatures.extract_all(hand, history, curr, deal.dealer, deal.vuln)
                call = ben.actions(hand, history, curr, deal.dealer, deal.vuln)[0]
                sl = _classify_slice(feats)
                row = RowCls()
                for k in feat_keys:
                    setattr(row, k, feats[k])
                grouped[sl][0].append(row)
                grouped[sl][1].append(call)
            else:
                acts = sparring_net.actions(hand, history, curr, deal.dealer, deal.vuln)
                call = acts[0] if acts else Call(CallType.PASS)
            history.append(call)
            curr = Seat((curr.value + 1) % 4)

    return grouped


def eval_turn_fidelity(ben: BENPyTorchBidder, student_net: DecisionNet, n_boards: int = 80, seed: int = 202) -> float:
    """Measure turn-level agreement between `BENPyTorchBidder` and `student_net` on unseen deals."""
    deals = build_deals(n_boards, seed=seed, include_stratified=False)
    agree = 0
    total = 0
    for deal in deals:
        history: List[Call] = []
        curr = deal.dealer
        while len(history) < 36:
            ps = PartialState(curr, deal.hands[curr], history, deal.dealer, deal.vuln)
            if ps.is_auction_over():
                break
            hand = deal.hands[curr]
            ben_call = ben.actions(hand, history, curr, deal.dealer, deal.vuln)[0]
            stud_acts = student_net.actions(hand, history, curr, deal.dealer, deal.vuln)
            stud_call = stud_acts[0] if stud_acts else Call(CallType.PASS)
            if stud_call == ben_call:
                agree += 1
            total += 1
            history.append(ben_call)
            curr = Seat((curr.value + 1) % 4)
    return (agree / total) if total else 0.0


def distill_ben_to_dsl(
    ben_weights: str,
    sparring_dsl: str,
    out_dsl: str,
    n_boards: int = 1400,
    seed: int = 101,
    max_depth: int = 7,
    min_samples_split: int = 5,
) -> DecisionNet:
    t0 = time.perf_counter()
    ben = BENPyTorchBidder.from_checkpoint(ben_weights, name="BEN-21GF")
    sparring = load_decision_net_dsl(sparring_dsl)
    grouped = collect_ben_traces(ben, sparring, n_boards=n_boards, seed=seed)

    # Filter candidate split features to those present in canonical TensorDecisionNet schema
    # Exclude raw 4-digit `shape_pattern` integer encoding so splits use clean suit lengths
    cand_feats = [
        k for k in ga.FEATURE_KEYS
        if k != "shape_pattern"
    ]

    all_rules: List[DecisionNetRule] = []
    for sl_name, guard_specs in _SLICE_GUARDS.items():
        X_rows, y_calls = grouped.get(sl_name, ([], []))
        if not X_rows:
            continue
        valid_feats = []
        for k in cand_feats:
            v0 = getattr(X_rows[0], k)
            if isinstance(v0, str):
                nuniq = len({str(getattr(r, k)) for r in X_rows[:600]})
                if 2 <= nuniq <= 40:
                    valid_feats.append(k)
            else:
                valid_feats.append(k)

        tree = ID3DecisionTree(max_depth=max_depth, min_samples_split=min_samples_split)
        tree.fit(X_rows, y_calls, candidate_features=valid_feats)
        guard_conds = [RuleCondition(k, op, val) for k, op, val in guard_specs]
        guard_rule = DecisionNetRule(f"GUARD_{sl_name}", Call(CallType.PASS), guard_conds, priority=1)
        rules = id3_tree_to_rules(
            tree,
            [guard_rule],
            base_id=f"BEN21GF_{sl_name}",
            base_priority=60 if "high" in sl_name else 50,
            description=f"Distilled BEN-21GF ({sl_name})",
        )
        print(f"  Slice {sl_name:<18}: {len(X_rows):5d} turns -> {len(rules):4d} rules")
        all_rules.extend(rules)

    net = DecisionNet("ben_21gf_distilled")
    net.rules = all_rules
    diff_net = DiffDSLNet(net, device="cpu")
    n_comp = diff_net.export_dsl(out_dsl)
    reloaded = load_decision_net_dsl(out_dsl)
    # Verify TensorDecisionNet compiles every exported rule cleanly
    ga.TensorDecisionNet.from_dsl(out_dsl, device="cpu")
    fidelity = eval_turn_fidelity(ben, reloaded, n_boards=60, seed=202)
    print(
        f"Distilled {n_comp} rules -> {out_dsl} in {time.perf_counter() - t0:.1f}s "
        f"| Held-out turn fidelity={fidelity * 100:.1f}%"
    )
    return reloaded


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ben-weights", default=os.path.join(REPO_ROOT, "data", "ben_21gf_bidder.pt"))
    ap.add_argument("--sparring", default=os.path.join(REPO_ROOT, "system", "brill_distilled.dsl"))
    ap.add_argument("--out", default=os.path.join(REPO_ROOT, "system", "ben_21gf_distilled.dsl"))
    ap.add_argument("--boards", type=int, default=1400)
    ap.add_argument("--seed", type=int, default=101)
    ap.add_argument("--max-depth", type=int, default=7)
    args = ap.parse_args()

    distill_ben_to_dsl(
        args.ben_weights,
        args.sparring,
        args.out,
        n_boards=args.boards,
        seed=args.seed,
        max_depth=args.max_depth,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
