#!/usr/bin/env python3
"""Mine explainable, prefix-conditioned symbolic decision-tree rules from live Brill data.

Reconstructs full `(board, table)` auctions deterministically from
`/tmp/brill_harvest_1000.json` (`seed=7777`, `1,000` boards), verifies exact parity
against `/tmp/brill_supervised_1000.jsonl`, extracts the 16 canonical hand +
`AuctionBeliefState` features per prefix, fits depth-2/3 Gini CART trees with
5-fold CV validation, and exports high-purity leaf rules to
`data/belief_prefix_rules.json`.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "research"))

from bid.belief_modules import (
    PREFIX_FEATURE_NAMES,
    extract_prefix_rule_features,
    trim_auction_prefix,
)
from bid.belief_state import AuctionBeliefState
from bid.brill import BrillClient
from bid.eval_vs_dds import build_deals, load_decision_net_dsl, seed_board
from bid.features import BridgeFeatures
from bid.models import Call, MAX_AUCTION_CALLS, Seat
from bid.sampling import PartialState
import team_match as tm


# ---------------------------------------------------------------------------
# Minimal Pure-Python Gini CART Classifier (zero external dependencies)
# ---------------------------------------------------------------------------

class _TreeNode:
    def __init__(
        self,
        pred_cls: str,
        support: int,
        purity: float,
        feat_idx: Optional[int] = None,
        thresh: Optional[float] = None,
        left: Optional["_TreeNode"] = None,
        right: Optional["_TreeNode"] = None,
    ):
        self.pred_cls = pred_cls
        self.support = support
        self.purity = purity
        self.feat_idx = feat_idx
        self.thresh = thresh
        self.left = left
        self.right = right

    def predict(self, x: Sequence[float]) -> str:
        if self.feat_idx is None or self.thresh is None or self.left is None or self.right is None:
            return self.pred_cls
        return self.left.predict(x) if x[self.feat_idx] <= self.thresh else self.right.predict(x)

    def extract_leaves(self, conds: Optional[List[Tuple[int, str, float]]] = None) -> List[Dict[str, Any]]:
        cur = list(conds or [])
        if self.feat_idx is None or self.thresh is None or self.left is None or self.right is None:
            return [{
                "conditions": cur,
                "call": self.pred_cls,
                "support": self.support,
                "purity": round(self.purity, 4),
            }]
        out = self.left.extract_leaves(cur + [(self.feat_idx, "<=", round(self.thresh, 4))])
        out.extend(self.right.extract_leaves(cur + [(self.feat_idx, ">", round(self.thresh, 4))]))
        return out


def _gini_from_counts(counts: Counter, total: int) -> float:
    if total <= 0:
        return 0.0
    s = 0.0
    for c in counts.values():
        p = c / total
        s += p * p
    return 1.0 - s


def fit_cart(
    X: List[List[float]],
    y: List[str],
    max_depth: int = 3,
    min_samples_leaf: int = 6,
    depth: int = 0,
) -> _TreeNode:
    """Fit a deterministic Gini CART classifier using pure Python."""
    n = len(y)
    counts = Counter(y)
    pred_cls, best_cnt = max(sorted(counts.items()), key=lambda kv: kv[1])
    purity = best_cnt / max(1, n)

    if depth >= max_depth or purity == 1.0 or n < 2 * min_samples_leaf:
        return _TreeNode(pred_cls, n, purity)

    parent_gini = _gini_from_counts(counts, n)
    best_gain = 0.0
    best_feat: Optional[int] = None
    best_thresh: Optional[float] = None
    best_split: Optional[Tuple[List[int], List[int]]] = None

    num_feats = len(X[0])
    for f_idx in range(num_feats):
        order = sorted(range(n), key=lambda idx: X[idx][f_idx])
        right_counts = Counter(y)
        left_counts: Counter = Counter()
        for pos in range(n - 1):
            idx = order[pos]
            lbl = y[idx]
            left_counts[lbl] += 1
            right_counts[lbl] -= 1
            if right_counts[lbl] == 0:
                del right_counts[lbl]

            next_idx = order[pos + 1]
            v_cur = X[idx][f_idx]
            v_next = X[next_idx][f_idx]
            if v_cur == v_next:
                continue
            n_left = pos + 1
            n_right = n - n_left
            if n_left < min_samples_leaf or n_right < min_samples_leaf:
                continue

            g_l = _gini_from_counts(left_counts, n_left)
            g_r = _gini_from_counts(right_counts, n_right)
            gain = parent_gini - (n_left / n) * g_l - (n_right / n) * g_r
            if gain > best_gain + 1e-9:
                best_gain = gain
                best_feat = f_idx
                best_thresh = 0.5 * (v_cur + v_next)
                best_split = (order[: n_left], order[n_left:])

    if best_feat is None or best_thresh is None or best_split is None:
        return _TreeNode(pred_cls, n, purity)

    l_idx, r_idx = best_split
    left_node = fit_cart([X[i] for i in l_idx], [y[i] for i in l_idx], max_depth, min_samples_leaf, depth + 1)
    right_node = fit_cart([X[i] for i in r_idx], [y[i] for i in r_idx], max_depth, min_samples_leaf, depth + 1)
    return _TreeNode(pred_cls, n, purity, best_feat, best_thresh, left_node, right_node)


def cross_val_accuracy(
    X: List[List[float]],
    y: List[str],
    max_depth: int = 3,
    min_samples_leaf: int = 6,
    folds: int = 5,
) -> float:
    """Compute round-robin 5-fold cross-validation accuracy."""
    n = len(y)
    correct = 0
    for f in range(folds):
        tr_idx = [i for i in range(n) if (i % folds) != f]
        va_idx = [i for i in range(n) if (i % folds) == f]
        if not va_idx or not tr_idx:
            continue
        tree = fit_cart([X[i] for i in tr_idx], [y[i] for i in tr_idx], max_depth=max_depth, min_samples_leaf=min_samples_leaf)
        for i in va_idx:
            if tree.predict(X[i]) == y[i]:
                correct += 1
    return correct / max(1, n)


# ---------------------------------------------------------------------------
# Replay & Mining Pipeline
# ---------------------------------------------------------------------------

def replay_full_histories(
    cache_path: str,
    dsl_path: str,
    jsonl_path: str,
    boards: int = 1000,
    seed: int = 7777,
) -> Dict[str, List[Tuple[List[float], str]]]:
    """Reconstruct exact 1,000-board histories from cache and group samples by prefix."""
    expected: Dict[Tuple[int, int, int], Tuple[str, str]] = {}
    if jsonl_path and os.path.exists(jsonl_path):
        with open(jsonl_path, "r") as fh:
            for line in fh:
                r = json.loads(line)
                expected[(int(r["board"]), int(r["table"]), int(r["i"]))] = (str(r["seat"]), str(r["call"]))

    client = BrillClient(cache_path=cache_path)
    brill = tm.RemoteBrill(client)
    local = load_decision_net_dsl(dsl_path)
    deals = build_deals(boards, seed=seed, include_stratified=False)

    by_prefix: Dict[str, List[Tuple[List[float], str]]] = defaultdict(list)
    verified = 0
    mismatched = 0

    for b_i, deal in enumerate(deals):
        for table_id, (ns_m, ew_m) in ((1, (brill, local)), (2, (local, brill))):
            seed_board(seed, b_i)
            hist: List[Call] = []
            curr = deal.dealer
            while len(hist) < MAX_AUCTION_CALLS:
                ps = PartialState(curr, deal.hands[curr], hist, deal.dealer, deal.vuln)
                if ps.is_auction_over():
                    break
                active = ns_m if curr in (Seat.NORTH, Seat.SOUTH) else ew_m
                call = active.actions(deal.hands[curr], hist, curr, deal.dealer, deal.vuln)[0]
                is_brill = (active is brill)
                if is_brill:
                    key = (b_i, table_id, len(hist))
                    if key in expected:
                        exp_seat, exp_call = expected[key]
                        if exp_seat == curr.name and exp_call == str(call):
                            verified += 1
                        else:
                            mismatched += 1
                    trimmed = trim_auction_prefix(hist)
                    if trimmed and trimmed[0] not in ("1NT", "2NT", "2C"):
                        st = AuctionBeliefState.from_auction(hist, dealer=deal.dealer, vuln=deal.vuln)
                        view = st.for_seat(curr)
                        h_feats = BridgeFeatures.extract_hand_features(deal.hands[curr])
                        x_vec = extract_prefix_rule_features(deal.hands[curr], h_feats, view, curr, deal.vuln)
                        by_prefix["-".join(trimmed)].append((x_vec, str(call)))
                hist.append(call)
                curr = Seat((curr.value + 1) % 4)

    print(
        f"Replayed {boards} boards (seed={seed}): verified={verified}, mismatched={mismatched}, "
        f"api_misses={client.cache_misses}, unique_non_open_prefixes={len(by_prefix)}",
        flush=True,
    )
    return by_prefix


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", default="/tmp/brill_harvest_1000.json")
    ap.add_argument("--dsl", default=os.path.join(REPO, "system", "brill_jps_diff.dsl"))
    ap.add_argument("--jsonl", default="/tmp/brill_supervised_1000.jsonl")
    ap.add_argument("--boards", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=7777)
    ap.add_argument("--min-samples", type=int, default=15)
    ap.add_argument("--min-cv", type=float, default=0.72)
    ap.add_argument("--min-purity", type=float, default=0.78)
    ap.add_argument("--min-leaf-support", type=int, default=6)
    ap.add_argument("--max-depth", type=int, default=3)
    ap.add_argument("--out", default=os.path.join(REPO, "data", "belief_prefix_rules.json"))
    args = ap.parse_args()

    by_prefix = replay_full_histories(args.cache, args.dsl, args.jsonl, args.boards, args.seed)
    exported: Dict[str, Any] = {}
    total_rules = 0
    total_samples = 0

    for pfx_key, rows in sorted(by_prefix.items(), key=lambda kv: -len(kv[1])):
        if len(rows) < args.min_samples:
            continue
        X = [r[0] for r in rows]
        y = [r[1] for r in rows]
        # Skip trivial 1-class prefixes? Actually even high-purity 1-class leaves override DSL errors!
        cv_acc = cross_val_accuracy(X, y, max_depth=args.max_depth, min_samples_leaf=args.min_leaf_support)
        if cv_acc < args.min_cv:
            continue
        tree = fit_cart(X, y, max_depth=args.max_depth, min_samples_leaf=args.min_leaf_support)
        leaves = [
            lf
            for lf in tree.extract_leaves()
            if lf["support"] >= args.min_leaf_support and lf["purity"] >= args.min_purity
        ]
        if not leaves:
            continue
        exported[pfx_key] = {
            "cv_acc": round(cv_acc, 4),
            "n_samples": len(rows),
            "rules": leaves,
        }
        total_rules += len(leaves)
        total_samples += len(rows)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    payload = {
        "seed": args.seed,
        "boards": args.boards,
        "feature_names": list(PREFIX_FEATURE_NAMES),
        "min_samples": args.min_samples,
        "min_cv": args.min_cv,
        "min_purity": args.min_purity,
        "num_prefixes": len(exported),
        "num_rules": total_rules,
        "prefixes": exported,
    }
    with open(args.out, "w") as fh:
        json.dump(payload, fh, indent=2)

    print(
        f"Exported {len(exported)} prefixes ({total_rules} symbolic leaf rules covering {total_samples} Brill samples) -> {args.out}",
        flush=True,
    )
    for pfx_key in list(exported.keys())[:15]:
        e = exported[pfx_key]
        print(f"  {pfx_key:<20} n={e['n_samples']:3d} cv={e['cv_acc']:.3f} leaves={len(e['rules'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
