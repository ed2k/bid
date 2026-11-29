#!/usr/bin/env python3
"""Track 1: De-Aliased Sub-Slice Counterfactual Overlay (`research/subslice_distill.py`).

Fixes rule aliasing in the coarse 3-slice distillation (`open_uncont`,
`later_uncont`, `later_cont`) by partitioning post-opening turns into 16
mutually-exclusive auction-family sub-slices, scoring counterfactual legal
calls via vectorized `BatchedAuctionEnv` rollouts on `0..4999` Training boards,
fitting high-confidence `ID3DecisionTree` counterfactual leaves, and gating
every candidate rule (`priority=450`) across the multi-opponent league on both
Training (`0..4999`, `>= +6.0 IMP`) and Validation (`5000..7499`, `> 0.0 IMP`).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
if os.path.join(REPO_ROOT, "research") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "research"))

import gpu_arena as ga
import jps_search as jps
from bid.decision_net import DecisionNet, DecisionNetRule, RuleCondition
from bid.diff_dsl_net import DiffDSLNet, compact_dsl_file
from bid.eval_vs_dds import load_decision_net_dsl, parse_call
from bid.learner import ID3DecisionTree, ID3Node


# 16 mutually-exclusive post-opening auction-family sub-slices using strictly
# canonical `ga.FEAT_TO_COL` predicates (`prio=450` sits cleanly above `BD_*` 10..13
# and well below Track 2 DAgger 650 & P1/P2/R5/R6 >= 800 conventions).
SUBSLICE_GUARDS: Dict[str, List[Tuple[str, str, Any]]] = {
    # Competitive first-action slices (`is_opening == False`, `opponents_bid == True`, `my_last_call == "NONE"`)
    "S01_overcall_vs_1m": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "==", "NONE"),
        ("partner_last_call", "in", ["NONE", "PASS"]),
        ("last_bid_level", "==", 1),
        ("last_bid_strain", "in", ["C", "D"]),
    ],
    "S02_overcall_vs_1M": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "==", "NONE"),
        ("partner_last_call", "in", ["NONE", "PASS"]),
        ("last_bid_level", "==", 1),
        ("last_bid_strain", "in", ["H", "S"]),
    ],
    "S03_over_opp_1nt": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "==", "NONE"),
        ("partner_last_call", "in", ["NONE", "PASS"]),
        ("opp_last_call", "==", "1NT"),
        ("last_bid_level", "==", 1),
        ("last_bid_strain", "==", "NT"),
    ],
    "S04_over_weak2": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "==", "NONE"),
        ("partner_last_call", "in", ["NONE", "PASS"]),
        ("last_bid_level", "==", 2),
        ("last_bid_strain", "in", ["D", "H", "S"]),
    ],
    "S05_over_3preempt": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "==", "NONE"),
        ("partner_last_call", "in", ["NONE", "PASS"]),
        ("last_bid_level", "==", 3),
    ],
    "S06_advancer_over_overcall": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "==", "NONE"),
        ("partner_opened", "==", False),
        ("partner_last_call", "not_in", ["NONE", "PASS", "X", "XX"]),
        ("last_bid_level", "<=", 3),
    ],
    "S07_advancer_over_x": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "==", "NONE"),
        ("partner_opened", "==", False),
        ("partner_last_call", "==", "X"),
        ("last_bid_level", "<=", 3),
    ],
    "S08_resp_vs_interference": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "==", "NONE"),
        ("partner_opened", "==", True),
        ("partner_last_call", "not_in", ["NONE", "PASS"]),
        ("last_bid_level", "<=", 3),
    ],
    # Competitive later-turn slices (`is_opening == False`, `opponents_bid == True`, `my_last_call != "NONE"`)
    "S09_comp_rebid_lvl1_2": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "!=", "NONE"),
        ("last_bid_level", "<=", 2),
    ],
    "S10_comp_game_lvl3": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "!=", "NONE"),
        ("last_bid_level", "==", 3),
    ],
    "S11_comp_game_lvl4": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "!=", "NONE"),
        ("last_bid_level", "==", 4),
    ],
    "S12_comp_slam_lvl5plus": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", True),
        ("my_last_call", "!=", "NONE"),
        ("last_bid_level", ">=", 5),
    ],
    # Uncontested constructive slices (`is_opening == False`, `opponents_bid == False`)
    "S13_uncont_resp_1m": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", False),
        ("my_last_call", "==", "NONE"),
        ("partner_last_call", "in", ["1C", "1D"]),
    ],
    "S14_uncont_resp_1M": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", False),
        ("my_last_call", "==", "NONE"),
        ("partner_last_call", "in", ["1H", "1S"]),
    ],
    "S15_uncont_opener_rebid": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", False),
        ("partner_opened", "==", False),
        ("my_last_call", "!=", "NONE"),
        ("last_bid_level", "<=", 3),
    ],
    "S16_uncont_resp_rebid_game": [
        ("is_opening", "==", False),
        ("opponents_bid", "==", False),
        ("partner_opened", "==", True),
        ("my_last_call", "!=", "NONE"),
        ("last_bid_level", "<=", 4),
    ],
}

_EXCLUDED_ID3_KEYS = (
    {"shape_pattern", "vuln_pressure", "opp_strength_class"}
    | set(ga.CALL_STRING_FEATURES)
    | set(ga.STRAIN_STRING_FEATURES)
    | set(ga.SEAT_STRING_FEATURES)
)
NUMERIC_ID3_KEYS: Tuple[str, ...] = tuple(k for k in ga.FEATURE_KEYS if k not in _EXCLUDED_ID3_KEYS)

_SUBSLICE_NAMES: Tuple[str, ...] = tuple(SUBSLICE_GUARDS.keys())


def build_subslice_masks(X: torch.Tensor) -> Dict[str, torch.Tensor]:
    """Vectorized classification of feature rows `(B, F)` into all 16 mutually-exclusive slices."""
    is_open = X[:, ga.FEAT_TO_COL["is_opening"]] > 0.5
    opps_bid = X[:, ga.FEAT_TO_COL["opponents_bid"]] > 0.5
    my_last = X[:, ga.FEAT_TO_COL["my_last_call"]].round().to(torch.long)
    p_last = X[:, ga.FEAT_TO_COL["partner_last_call"]].round().to(torch.long)
    p_open = X[:, ga.FEAT_TO_COL["partner_opened"]] > 0.5
    opp_last = X[:, ga.FEAT_TO_COL["opp_last_call"]].round().to(torch.long)
    lvl = X[:, ga.FEAT_TO_COL["last_bid_level"]].round().to(torch.long)
    st = X[:, ga.FEAT_TO_COL["last_bid_strain"]].round().to(torch.long)

    c_none = -1
    c_pass = ga.IDX_PASS
    c_x = ga.IDX_X
    c_xx = ga.IDX_XX
    c_1nt = ga.CALL_TO_IDX["1NT"]
    c_1c, c_1d = ga.CALL_TO_IDX["1C"], ga.CALL_TO_IDX["1D"]
    c_1h, c_1s = ga.CALL_TO_IDX["1H"], ga.CALL_TO_IDX["1S"]

    post_open = ~is_open
    comp_first = post_open & opps_bid & (my_last == c_none)
    p_np = (p_last == c_none) | (p_last == c_pass)
    p_has_bid = (p_last != c_none) & (p_last != c_pass) & (p_last != c_x) & (p_last != c_xx)

    comp_later = post_open & opps_bid & (my_last != c_none)
    uncont = post_open & (~opps_bid)

    return {
        "S01_overcall_vs_1m": comp_first & p_np & (lvl == 1) & ((st == 0) | (st == 1)),
        "S02_overcall_vs_1M": comp_first & p_np & (lvl == 1) & ((st == 2) | (st == 3)),
        "S03_over_opp_1nt": comp_first & p_np & (opp_last == c_1nt) & (lvl == 1) & (st == 4),
        "S04_over_weak2": comp_first & p_np & (lvl == 2) & ((st == 1) | (st == 2) | (st == 3)),
        "S05_over_3preempt": comp_first & p_np & (lvl == 3),
        "S06_advancer_over_overcall": comp_first & (~p_open) & p_has_bid & (lvl <= 3),
        "S07_advancer_over_x": comp_first & (~p_open) & (p_last == c_x) & (lvl <= 3),
        "S08_resp_vs_interference": comp_first & p_open & (p_last != c_none) & (p_last != c_pass) & (lvl <= 3),
        "S09_comp_rebid_lvl1_2": comp_later & (lvl <= 2),
        "S10_comp_game_lvl3": comp_later & (lvl == 3),
        "S11_comp_game_lvl4": comp_later & (lvl == 4),
        "S12_comp_slam_lvl5plus": comp_later & (lvl >= 5),
        "S13_uncont_resp_1m": uncont & (my_last == c_none) & ((p_last == c_1c) | (p_last == c_1d)),
        "S14_uncont_resp_1M": uncont & (my_last == c_none) & ((p_last == c_1h) | (p_last == c_1s)),
        "S15_uncont_opener_rebid": uncont & (~p_open) & (my_last != c_none) & (lvl <= 3),
        "S16_uncont_resp_rebid_game": uncont & p_open & (my_last != c_none) & (lvl <= 4),
    }


def classify_subslice_dict(feats: Dict[str, Any]) -> Optional[str]:
    """Python scalar classifier matching `SUBSLICE_GUARDS` and `build_subslice_masks`."""
    if bool(feats["is_opening"]):
        return None
    opps_bid = bool(feats["opponents_bid"])
    my_last = str(feats["my_last_call"])
    p_last = str(feats["partner_last_call"])
    p_open = bool(feats["partner_opened"])
    opp_last = str(feats["opp_last_call"])
    lvl = int(feats["last_bid_level"])
    st = str(feats["last_bid_strain"])

    if opps_bid:
        if my_last == "NONE":
            if p_last in ("NONE", "PASS"):
                if lvl == 1 and st in ("C", "D"):
                    return "S01_overcall_vs_1m"
                if lvl == 1 and st in ("H", "S"):
                    return "S02_overcall_vs_1M"
                if lvl == 1 and st == "NT" and opp_last == "1NT":
                    return "S03_over_opp_1nt"
                if lvl == 2 and st in ("D", "H", "S"):
                    return "S04_over_weak2"
                if lvl == 3:
                    return "S05_over_3preempt"
                return None
            if not p_open:
                if p_last == "X" and lvl <= 3:
                    return "S07_advancer_over_x"
                if p_last not in ("NONE", "PASS", "X", "XX") and lvl <= 3:
                    return "S06_advancer_over_overcall"
                return None
            if p_open and p_last not in ("NONE", "PASS") and lvl <= 3:
                return "S08_resp_vs_interference"
            return None
        if lvl <= 2:
            return "S09_comp_rebid_lvl1_2"
        if lvl == 3:
            return "S10_comp_game_lvl3"
        if lvl == 4:
            return "S11_comp_game_lvl4"
        return "S12_comp_slam_lvl5plus"

    if my_last == "NONE":
        if p_last in ("1C", "1D"):
            return "S13_uncont_resp_1m"
        if p_last in ("1H", "1S"):
            return "S14_uncont_resp_1M"
        return None
    if not p_open and lvl <= 3:
        return "S15_uncont_opener_rebid"
    if p_open and lvl <= 4:
        return "S16_uncont_resp_rebid_game"
    return None


def _make_numeric_row_cls(keys: Tuple[str, ...]) -> Any:
    def _keys(self) -> Tuple[str, ...]:
        return keys

    def _get(self, k: str, default: Any = None) -> Any:
        return getattr(self, k, default)

    return type("SubsliceFeatRow", (), {"__slots__": tuple(keys), "keys": _keys, "get": _get})


_NUM_ROW_CLS = _make_numeric_row_cls(NUMERIC_ID3_KEYS)
_NUM_COL_IDX = [ga.FEAT_TO_COL[k] for k in NUMERIC_ID3_KEYS]


def tensor_row_to_feat_obj(x_row: torch.Tensor) -> Any:
    obj = _NUM_ROW_CLS()
    vals = x_row.detach().cpu().tolist()
    for k, col in zip(NUMERIC_ID3_KEYS, _NUM_COL_IDX):
        setattr(obj, k, float(vals[col]))
    return obj


def collect_subslice_states(
    tr_bundle: ga.DealBundle,
    cand_net: ga.TensorDecisionNet,
    sparring_nets: Sequence[ga.TensorDecisionNet],
    max_per_slice: int = 1600,
    max_turn: int = 8,
) -> Dict[str, List[Dict[str, Any]]]:
    """Capture `(board_idx, turn, opp_idx, cand_is_ns, prefix_calls, X_row, legal_mask, cur_c)`."""
    B = tr_bundle.num_boards
    dev = tr_bundle.hand_features.device
    captured: Dict[str, List[Dict[str, Any]]] = {name: [] for name in _SUBSLICE_NAMES}

    for opp_idx, opp_net in enumerate(sparring_nets):
        for cand_is_ns in (True, False):
            env = ga.BatchedAuctionEnv(tr_bundle)
            env.passes_since_last_np = torch.zeros(B, dtype=torch.long, device=dev)
            hist_steps: List[torch.Tensor] = []

            for t in range(ga.MAX_AUCTION_CALLS):
                if bool(env.done.all().item()):
                    break
                X, seat = env.build_features()
                lmask = env.legal_mask(seat)
                is_ns = (seat % 2) == 0
                cand_turn = (is_ns if cand_is_ns else (~is_ns)) & (~env.done)

                # Inspect cand_net winning rules & priority
                matched = cand_net.match_rules(X)
                if cand_net.has_neg_rules:
                    neg_matched = (matched & cand_net.rule_neg[None, :]).to(torch.float32)
                    vetoed_calls = (neg_matched @ cand_net.neg_rule_call_mat) > 0.5
                    rule_vetoed = vetoed_calls[:, cand_net.rule_call]
                else:
                    rule_vetoed = torch.zeros_like(matched)
                rule_legal = lmask[:, cand_net.rule_call]
                valid_pos = matched & (~cand_net.rule_neg[None, :]) & (~rule_vetoed) & rule_legal
                scores = torch.where(
                    valid_pos,
                    cand_net.rule_score[None, :].expand(B, -1),
                    torch.full((B, cand_net.num_rules), -1e9, dtype=torch.float32, device=dev),
                )
                max_sc, best_r = scores.max(dim=1)
                has_match = max_sc > -5e8
                win_prio = torch.where(
                    has_match,
                    cand_net.rule_prio[best_r],
                    torch.zeros(B, dtype=torch.float32, device=dev),
                )
                cand_calls = torch.where(
                    has_match,
                    cand_net.rule_call[best_r],
                    torch.full((B,), ga.IDX_PASS, dtype=torch.long, device=dev),
                )

                if 1 <= t <= max_turn:
                    elig = cand_turn & (win_prio < 900.0)
                    if bool(elig.any().item()):
                        sl_masks = build_subslice_masks(X)
                        prefix_mat = torch.stack(hist_steps, dim=1)  # (B, t)
                        for sl_name, m_t in sl_masks.items():
                            cur_list = captured[sl_name]
                            if len(cur_list) >= max_per_slice:
                                continue
                            sel = torch.where(elig & m_t)[0]
                            if int(sel.numel()) == 0:
                                continue
                            take = min(int(sel.numel()), max_per_slice - len(cur_list))
                            sel = sel[:take]
                            for b_val, pref_row, x_r, lm_r, cc_v in zip(
                                sel.cpu().tolist(),
                                prefix_mat[sel].cpu().tolist(),
                                X[sel].cpu(),
                                lmask[sel].cpu(),
                                cand_calls[sel].cpu().tolist(),
                            ):
                                cur_list.append(
                                    {
                                        "board_idx": int(b_val),
                                        "turn": t,
                                        "opp_idx": opp_idx,
                                        "cand_is_ns": cand_is_ns,
                                        "prefix": pref_row,
                                        "x_row": x_r,
                                        "lmask": lm_r,
                                        "cur_c": int(cc_v),
                                    }
                                )

                _, opp_calls = opp_net.call_scores(X, lmask)
                step_c = torch.where(cand_turn, cand_calls, opp_calls)
                hist_steps.append(step_c)
                env.step(step_c)

    return captured


def _rollout_from_turn_groups(
    tr_bundle: ga.DealBundle,
    states: List[Dict[str, Any]],
    cand_net: ga.TensorDecisionNet,
    sparring_nets: Sequence[ga.TensorDecisionNet],
    candidate_calls: List[int],
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Return `(base_caller_pts, q_pts: (N, len(candidate_calls)), legal_mat: (N, len(candidate_calls)))`."""
    N = len(states)
    K = len(candidate_calls)
    dev = tr_bundle.hand_features.device
    cand_to_col = {c: j for j, c in enumerate(candidate_calls)}

    base_pts = torch.zeros(N, dtype=torch.float32, device="cpu")
    q_pts = torch.full((N, K), float("nan"), dtype=torch.float32, device="cpu")
    legal_mat = torch.stack([s["lmask"][candidate_calls] for s in states], dim=0)  # (N, K) bool

    # Group by (opp_idx, cand_is_ns, turn) so prefix replay has uniform turn length
    groups: Dict[Tuple[int, bool, int], List[int]] = defaultdict(list)
    for idx, st in enumerate(states):
        groups[(st["opp_idx"], st["cand_is_ns"], st["turn"])].append(idx)

    for (opp_idx, cand_is_ns, turn), g_idxs in groups.items():
        opp_net = sparring_nets[opp_idx]
        m = len(g_idxs)
        b_idx_t = torch.tensor([states[i]["board_idx"] for i in g_idxs], dtype=torch.long, device=dev)
        pref_t = torch.tensor([states[i]["prefix"] for i in g_idxs], dtype=torch.long, device=dev)  # (m, turn)
        cur_c_t = torch.tensor([states[i]["cur_c"] for i in g_idxs], dtype=torch.long, device=dev)

        # Evaluate baseline cur_c + all K candidate calls in one stacked mega-batch `(K + 1) * m`
        n_stacks = K + 1
        sub_rep = jps.slice_bundle(tr_bundle, b_idx_t.repeat(n_stacks))
        env = ga.BatchedAuctionEnv(sub_rep)
        env.passes_since_last_np = torch.zeros(n_stacks * m, dtype=torch.long, device=dev)

        for step_k in range(turn):
            step_c = pref_t[:, step_k].repeat(n_stacks)
            env.step(step_c)

        # Stack 0..K-1 step fixed call candidate_calls[j]; stack K steps cur_c_t
        forced_blocks = [torch.full((m,), c_v, dtype=torch.long, device=dev) for c_v in candidate_calls]
        forced_blocks.append(cur_c_t)
        env.step(torch.cat(forced_blocks, dim=0))

        for _ in range(turn + 1, ga.MAX_AUCTION_CALLS):
            if bool(env.done.all().item()):
                break
            X_r, seat_r = env.build_features()
            lm_r = env.legal_mask(seat_r)
            is_ns = (seat_r % 2) == 0
            cand_turn = is_ns if cand_is_ns else (~is_ns)
            _, c_calls = cand_net.call_scores(X_r, lm_r)
            _, o_calls = opp_net.call_scores(X_r, lm_r)
            env.step(torch.where(cand_turn, c_calls, o_calls))

        ns_pts = env.terminal_ns_scores().cpu()
        caller_pts = ns_pts if cand_is_ns else -ns_pts
        base_g = caller_pts[K * m :]
        g_idx_t = torch.tensor(g_idxs, dtype=torch.long)
        base_pts[g_idx_t] = base_g
        for j in range(K):
            q_pts[g_idx_t, j] = caller_pts[j * m : (j + 1) * m]

    return base_pts, q_pts, legal_mat


def _collect_leaf_paths_and_indices(
    root: Optional[ID3Node],
    rows: Sequence[Any],
) -> List[Tuple[List[RuleCondition], Optional[Call], List[int]]]:
    """Walk fitted `ID3Node` and return `(path_conds, leaf_call, matching_row_indices)`."""
    leaves: List[Tuple[List[RuleCondition], Optional[Call], List[int]]] = []

    def _walk(node: Optional[ID3Node], conds: List[RuleCondition], idxs: List[int]) -> None:
        if node is None or not idxs:
            return
        if node.is_leaf:
            leaves.append((list(conds), node.prediction, idxs))
            return
        fk = node.feature_name
        th = node.threshold
        left_idxs: List[int] = []
        right_idxs: List[int] = []
        if node.is_continuous:
            for r_i in idxs:
                val = rows[r_i].get(fk)
                if val is not None and val <= th:
                    left_idxs.append(r_i)
                else:
                    right_idxs.append(r_i)
            _walk(node.left_child, conds + [RuleCondition(fk, "<=", th)], left_idxs)
            _walk(node.right_child, conds + [RuleCondition(fk, ">", th)], right_idxs)
        else:
            for r_i in idxs:
                if rows[r_i].get(fk) == th:
                    left_idxs.append(r_i)
                else:
                    right_idxs.append(r_i)
            _walk(node.left_child, conds + [RuleCondition(fk, "==", th)], left_idxs)
            _walk(node.right_child, conds + [RuleCondition(fk, "!=", th)], right_idxs)

    _walk(root, [], list(range(len(rows))))
    return leaves


_STRAIN_SPLIT_SLICES = {
    "S06_advancer_over_overcall",
    "S08_resp_vs_interference",
    "S09_comp_rebid_lvl1_2",
    "S10_comp_game_lvl3",
    "S13_uncont_resp_1m",
    "S14_uncont_resp_1M",
    "S16_uncont_resp_rebid_game",
}
_CODE_TO_STRAIN: Dict[int, str] = {0: "C", 1: "D", 2: "H", 3: "S", 4: "NT"}


def mine_subslice_candidate_rules(
    tr_bundle: ga.DealBundle,
    cand_net: ga.TensorDecisionNet,
    sparring_nets: Sequence[ga.TensorDecisionNet],
    max_per_slice: int = 2400,
    max_depth: int = 4,
    min_samples_split: int = 24,
    min_leaf_rows: int = 14,
    min_leaf_gain: float = 0.80,
    min_leaf_t: float = 1.70,
    label_imp_thresh: float = 2.0,
    allow_doubles: bool = False,
) -> List[Tuple[float, DecisionNetRule, Dict[str, Any]]]:
    """Mine candidate sub-slice counterfactual rules ranked by shrunk Train IMP edge."""
    captured = collect_subslice_states(tr_bundle, cand_net, sparring_nets, max_per_slice=max_per_slice)
    proposals: List[Tuple[float, DecisionNetRule, Dict[str, Any]]] = []
    if allow_doubles:
        common_probe_names = ("PASS", "X", "1NT", "2C", "2D", "2H", "2S", "2NT", "3C", "3D", "3H", "3S", "3NT", "4H", "4S", "5C", "5D")
    else:
        common_probe_names = ("PASS", "1NT", "2C", "2D", "2H", "2S", "2NT", "3C", "3D", "3H", "3S", "3NT", "4H", "4S", "5C", "5D")
    common_probe_idx = [ga.CALL_TO_IDX[n] for n in common_probe_names]

    p_st_col = ga.FEAT_TO_COL["partner_last_bid_strain"]
    for sl_name in _SUBSLICE_NAMES:
        raw_states = captured[sl_name]
        if sl_name in _STRAIN_SPLIT_SLICES:
            by_strain: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            for st in raw_states:
                st_code = int(round(float(st["x_row"][p_st_col].item())))
                st_str = _CODE_TO_STRAIN.get(st_code)
                if st_str is not None:
                    by_strain[st_str].append(st)
            sub_groups = [
                (f"{sl_name}_{st_str}", sub_s, [RuleCondition("partner_last_bid_strain", "==", st_str)])
                for st_str in ("C", "D", "H", "S", "NT")
                if len((sub_s := by_strain.get(st_str, []))) >= 25
            ]
        else:
            sub_groups = [(sl_name, raw_states, [])] if len(raw_states) >= 40 else []

        base_guards = [RuleCondition(k, op, val) for k, op, val in SUBSLICE_GUARDS[sl_name]]
        for bucket_name, states, extra_conds in sub_groups:
            cur_counts = Counter(st["cur_c"] for st in states)
            lm_sum = torch.stack([st["lmask"] for st in states], dim=0).sum(dim=0)
            legal_cands = [
                c for c in range(38)
                if int(lm_sum[c].item()) >= max(10, int(0.05 * len(states)))
                and (allow_doubles or c not in (ga.IDX_X, ga.IDX_XX))
            ]
            # Score top plausible legal calls (current observed calls + common game/partscore/X/PASS + highest frequency)
            freq_sorted = sorted(
                legal_cands,
                key=lambda c: (c in cur_counts or c in common_probe_idx, cur_counts.get(c, 0), int(lm_sum[c].item())),
                reverse=True,
            )
            probe_calls = freq_sorted[:10]
            if ga.IDX_PASS in legal_cands and ga.IDX_PASS not in probe_calls:
                probe_calls.append(ga.IDX_PASS)
            if not probe_calls:
                continue

            base_pts, q_pts, legal_mat = _rollout_from_turn_groups(
                tr_bundle, states, cand_net, sparring_nets, probe_calls
            )
            # delta_imps[i, j] = signed IMPs of switching row i from cur_c -> probe_calls[j]
            delta_pts = q_pts - base_pts.unsqueeze(1)
            delta_imps = ga.points_to_imps_tensor(delta_pts.reshape(-1)).reshape(len(states), len(probe_calls)).to(torch.float32)
            delta_imps = torch.where(legal_mat, delta_imps, torch.full_like(delta_imps, -1e4))

            rows = [tensor_row_to_feat_obj(st["x_row"]) for st in states]
            labels: List[Call] = []
            best_gains, best_col = delta_imps.max(dim=1)
            for i, st in enumerate(states):
                c_idx = probe_calls[int(best_col[i].item())] if float(best_gains[i].item()) >= label_imp_thresh else st["cur_c"]
                labels.append(parse_call(ga.CALL_NAMES[c_idx]))

            tree = ID3DecisionTree(max_depth=max_depth, min_samples_split=min_samples_split)
            tree.fit(rows, labels, candidate_features=list(NUMERIC_ID3_KEYS))
            leaves = _collect_leaf_paths_and_indices(tree.root, rows)

            guard_conds = list(extra_conds) + [RuleCondition(c.key, c.op, c.value) for c in base_guards]
            leaf_k = 0
            for path_conds, pred_call, idxs in leaves:
                if pred_call is None or len(idxs) < min_leaf_rows:
                    continue
                pred_c = ga.CALL_TO_IDX.get(str(pred_call))
                if pred_c is None or pred_c not in probe_calls:
                    continue
                p_col = probe_calls.index(pred_c)
                leaf_cur = [states[i]["cur_c"] for i in idxs]
                mode_cur = Counter(leaf_cur).most_common(1)[0][0]
                if pred_c == mode_cur:
                    continue

                idx_t = torch.tensor(idxs, dtype=torch.long)
                leg_sub = legal_mat[idx_t, p_col]
                if int(leg_sub.sum().item()) < min_leaf_rows:
                    continue
                gains = delta_imps[idx_t, p_col][leg_sub]
                n_changed = int(sum(1 for i, is_l in zip(idxs, leg_sub.tolist()) if is_l and states[i]["cur_c"] != pred_c))
                if n_changed < 5:
                    continue

                mean_g = float(gains.mean().item())
                sd_g = float(gains.std(unbiased=True).item()) if int(gains.numel()) > 1 else 0.0
                se_g = sd_g / math.sqrt(float(gains.numel()))
                t_stat = (mean_g / se_g) if se_g > 1e-6 else 0.0
                if mean_g < min_leaf_gain or t_stat < min_leaf_t:
                    continue

                shrunk = float(gains.sum().item()) * (n_changed / (n_changed + 12.0)) / max(1, tr_bundle.num_boards)
                leaf_k += 1
                rid = f"T1_{bucket_name}_P{leaf_k}_{ga.CALL_NAMES[pred_c]}"
                conds = [RuleCondition(c.key, c.op, c.value) for c in guard_conds] + list(path_conds)
                rule = DecisionNetRule(
                    rule_id=rid,
                    call=pred_call,
                    conditions=conds,
                    priority=450,
                    is_negative=False,
                    description=f"Track 1 subslice ({bucket_name}) counterfactual ID3 leaf",
                )
                meta = {
                    "slice": bucket_name,
                    "n_leaf": len(idxs),
                    "n_changed": n_changed,
                    "mean_gain": mean_g,
                    "t_stat": t_stat,
                    "shrunk": shrunk,
                    "sum_gain": float(gains.sum().item()),
                }
                proposals.append((shrunk, rule, meta))

            print(f"  [Track 1] {bucket_name:<30}: {len(states):4d} states -> {leaf_k} leaf candidates", flush=True)

    proposals.sort(key=lambda x: x[0], reverse=True)
    return proposals


def _record_baseline_trajectories(
    bundle: ga.DealBundle,
    t_net: ga.TensorDecisionNet,
    opp_net: ga.TensorDecisionNet,
) -> Dict[str, Any]:
    """Play Table 1 & Table 2 once and record visited `(board_idx, X, legal_mask, max_score, chosen)`
    on `t_net` turns so single-rule additions only re-simulate touched boards (bit-exact).
    """
    B = bundle.num_boards
    dev = bundle.hand_features.device
    imps_res = None
    visited_b: List[torch.Tensor] = []
    visited_X: List[torch.Tensor] = []
    visited_lm: List[torch.Tensor] = []
    visited_sc: List[torch.Tensor] = []
    visited_call: List[torch.Tensor] = []
    scores_tbl: List[torch.Tensor] = []

    for cand_is_ns in (True, False):
        env = ga.BatchedAuctionEnv(bundle)
        env.passes_since_last_np = torch.zeros(B, dtype=torch.long, device=dev)
        for _ in range(ga.MAX_AUCTION_CALLS):
            if bool(env.done.all().item()):
                break
            X, seat = env.build_features()
            lm = env.legal_mask(seat)
            is_ns = (seat % 2) == 0
            cand_turn = (is_ns if cand_is_ns else (~is_ns)) & (~env.done)
            if bool(cand_turn.any().item()):
                idx_c = torch.where(cand_turn)[0]
                Xc = X[idx_c]
                lmc = lm[idx_c]
                matched = t_net.match_rules(Xc)
                if t_net.has_neg_rules:
                    neg_m = (matched & t_net.rule_neg[None, :]).to(torch.float32)
                    vc = (neg_m @ t_net.neg_rule_call_mat) > 0.5
                    rv = vc[:, t_net.rule_call]
                else:
                    rv = torch.zeros_like(matched)
                vp = matched & (~t_net.rule_neg[None, :]) & (~rv) & lmc[:, t_net.rule_call]
                sc_mat = torch.where(
                    vp,
                    t_net.rule_score[None, :].expand(int(idx_c.numel()), -1),
                    torch.full((int(idx_c.numel()), t_net.num_rules), -1e9, dtype=torch.float32, device=dev),
                )
                max_sc, best_r = sc_mat.max(dim=1)
                has_m = max_sc > -5e8
                win_c = torch.where(has_m, t_net.rule_call[best_r], torch.full((int(idx_c.numel()),), ga.IDX_PASS, dtype=torch.long, device=dev))
                visited_b.append(idx_c)
                visited_X.append(Xc)
                visited_lm.append(lmc)
                visited_sc.append(max_sc)
                visited_call.append(win_c)

            _, c_all = t_net.call_scores(X, lm)
            _, o_all = opp_net.call_scores(X, lm)
            env.step(torch.where(cand_turn, c_all, o_all))
        scores_tbl.append(env.terminal_ns_scores())

    imps_res = ga.points_to_imps_tensor(scores_tbl[0] - scores_tbl[1]).to(torch.float32)
    return {
        "imps": imps_res,
        "vb": torch.cat(visited_b) if visited_b else torch.empty(0, dtype=torch.long, device=dev),
        "vX": torch.cat(visited_X, dim=0) if visited_X else torch.empty((0, ga.NUM_FEATURES), dtype=torch.float32, device=dev),
        "vlm": torch.cat(visited_lm, dim=0) if visited_lm else torch.empty((0, 38), dtype=torch.bool, device=dev),
        "vsc": torch.cat(visited_sc) if visited_sc else torch.empty(0, dtype=torch.float32, device=dev),
        "vcall": torch.cat(visited_call) if visited_call else torch.empty(0, dtype=torch.long, device=dev),
    }


def _sparse_rule_delta_sum(
    bundle: ga.DealBundle,
    cand_t: ga.TensorDecisionNet,
    opp_net: ga.TensorDecisionNet,
    base_rec: Dict[str, Any],
    rule_idx_in_cand: int,
) -> Tuple[float, torch.Tensor]:
    """Bit-exact `(delta_sum, affected_boards)` on `bundle` by re-simulating ONLY touched boards."""
    vb = base_rec["vb"]
    dev = bundle.hand_features.device
    empty_b = torch.empty(0, dtype=torch.long, device=dev)
    if int(vb.numel()) == 0:
        return 0.0, empty_b
    vX = base_rec["vX"]
    vlm = base_rec["vlm"]
    r_c = int(cand_t.rule_call[rule_idx_in_cand].item())
    r_sc = float(cand_t.rule_score[rule_idx_in_cand].item())

    # Evaluate ONLY the atoms belonging to `rule_idx_in_cand` for O(nnz) speed
    u_cols = torch.where(cand_t.rule_atom_mat[rule_idx_in_cand] > 0.5)[0]
    matched_r = torch.ones(vX.shape[0], dtype=torch.bool, device=dev)
    for u_c in u_cols.tolist():
        col = int(cand_t.atom_feat[u_c].item())
        op = int(cand_t.atom_op[u_c].item())
        val = float(cand_t.atom_val[u_c].item())
        x_col = vX[:, col]
        if op == ga.OP_EQ:
            matched_r &= (x_col - val).abs() < 1e-4
        elif op == ga.OP_NE:
            matched_r &= (x_col - val).abs() >= 1e-4
        elif op == ga.OP_GE:
            matched_r &= x_col >= val - 1e-5
        elif op == ga.OP_LE:
            matched_r &= x_col <= val + 1e-5
        elif op == ga.OP_GT:
            matched_r &= x_col > val + 1e-5
        elif op == ga.OP_LT:
            matched_r &= x_col < val - 1e-5
        elif op == ga.OP_IN:
            iv = torch.clamp(x_col.round().to(torch.long) + 1, 0, 63)
            matched_r &= cand_t.atom_in_lut[u_c, iv]
        elif op == ga.OP_NOT_IN:
            iv = torch.clamp(x_col.round().to(torch.long) + 1, 0, 63)
            matched_r &= ~cand_t.atom_in_lut[u_c, iv]
        if not bool(matched_r.any().item()):
            return 0.0, empty_b

    legal_r = vlm[:, r_c]
    beats_or_ties = matched_r & legal_r & (r_sc >= base_rec["vsc"] - 1e-4) & (base_rec["vcall"] != r_c)
    if not bool(beats_or_ties.any().item()):
        return 0.0, empty_b
    affected_b = torch.unique(vb[beats_or_ties])
    sub = jps.slice_bundle(bundle, affected_b)
    _, s1 = ga.play_boards_batched(sub, cand_t, opp_net)
    _, s2 = ga.play_boards_batched(sub, opp_net, cand_t)
    new_imps = ga.points_to_imps_tensor(s1 - s2).to(torch.float32)
    old_imps = base_rec["imps"][affected_b]
    return float((new_imps - old_imps).sum().item()), affected_b


def _update_baseline_record(
    bundle: ga.DealBundle,
    cand_t: ga.TensorDecisionNet,
    opp_net: ga.TensorDecisionNet,
    rec: Dict[str, Any],
    affected_b: torch.Tensor,
) -> Dict[str, Any]:
    """Incrementally update only `affected_b` inside `rec` in O(|affected_b|)."""
    if int(affected_b.numel()) == 0:
        return rec
    sub = jps.slice_bundle(bundle, affected_b)
    sub_rec = _record_baseline_trajectories(sub, cand_t, opp_net)
    new_imps = rec["imps"].clone()
    new_imps[affected_b] = sub_rec["imps"]

    # Keep non-affected cached turns and append updated ones remapped to global board indices
    aff_mask = torch.zeros(bundle.num_boards, dtype=torch.bool, device=bundle.hand_features.device)
    aff_mask[affected_b] = True
    keep = ~aff_mask[rec["vb"]] if int(rec["vb"].numel()) > 0 else torch.empty(0, dtype=torch.bool, device=aff_mask.device)
    sub_vb = affected_b[sub_rec["vb"]] if int(sub_rec["vb"].numel()) > 0 else sub_rec["vb"]
    return {
        "imps": new_imps,
        "vb": torch.cat([rec["vb"][keep], sub_vb]),
        "vX": torch.cat([rec["vX"][keep], sub_rec["vX"]], dim=0),
        "vlm": torch.cat([rec["vlm"][keep], sub_rec["vlm"]], dim=0),
        "vsc": torch.cat([rec["vsc"][keep], sub_rec["vsc"]]),
        "vcall": torch.cat([rec["vcall"][keep], sub_rec["vcall"]]),
    }


def gate_rules_multi_opponent(
    base_net: DecisionNet,
    proposals: Sequence[Tuple[float, DecisionNetRule, Dict[str, Any]]],
    tr_bundle: ga.DealBundle,
    val_bundle: ga.DealBundle,
    opp_nets: Sequence[ga.TensorDecisionNet],
    min_train_gain: float = 6.0,
    max_candidates_eval: int = 45,
    max_opp_val_drop: float = 2.0,
) -> Tuple[DecisionNet, List[Tuple[DecisionNetRule, Dict[str, Any], float, float]]]:
    """Greedily accept candidate rules that strictly improve both Train and Val across all opponents."""
    dev = tr_bundle.hand_features.device
    cur_rules = list(base_net.rules)
    existing_ids = {r.rule_id for r in cur_rules}
    cur_net = DecisionNet(base_net.name)
    cur_net.rules = list(cur_rules)
    cur_t = ga.TensorDecisionNet(cur_net, device=dev)

    print(f"  Caching baseline trajectories across {len(opp_nets)} opponents...", flush=True)
    tr_recs = [_record_baseline_trajectories(tr_bundle, cur_t, opp) for opp in opp_nets]
    val_recs: Optional[List[Dict[str, Any]]] = None

    accepted: List[Tuple[DecisionNetRule, Dict[str, Any], float, float]] = []
    n_opps = float(len(opp_nets))
    for _, rule, meta in proposals[:max_candidates_eval]:
        rid = rule.rule_id
        suffix = 1
        while rid in existing_ids:
            suffix += 1
            rid = f"{rule.rule_id}_{suffix}"
        rule_c = DecisionNetRule(
            rid,
            rule.call,
            list(rule.conditions),
            priority=rule.priority,
            is_negative=rule.is_negative,
            description=rule.description,
        )
        cand_net = DecisionNet(cur_net.name)
        cand_net.rules = cur_rules + [rule_c]
        cand_t = ga.TensorDecisionNet(cand_net, device=dev)
        new_r_idx = cand_t.num_rules - 1

        tr_res = [_sparse_rule_delta_sum(tr_bundle, cand_t, opp, rec, new_r_idx) for opp, rec in zip(opp_nets, tr_recs)]
        tr_gain = sum(d for d, _ in tr_res) / n_opps
        if tr_gain < min_train_gain:
            continue

        if val_recs is None:
            val_recs = [_record_baseline_trajectories(val_bundle, cur_t, opp) for opp in opp_nets]

        val_res = [_sparse_rule_delta_sum(val_bundle, cand_t, opp, rec, new_r_idx) for opp, rec in zip(opp_nets, val_recs)]
        val_gain = sum(d for d, _ in val_res) / n_opps
        min_opp_val = min(d for d, _ in val_res)
        if val_gain <= 0.0 or min_opp_val < -max_opp_val_drop:
            continue

        cur_rules.append(rule_c)
        existing_ids.add(rid)
        cur_net = cand_net
        cur_t = cand_t
        tr_recs = [
            _update_baseline_record(tr_bundle, cur_t, opp, rec, aff_b)
            for opp, rec, (_, aff_b) in zip(opp_nets, tr_recs, tr_res)
        ]
        val_recs = [
            _update_baseline_record(val_bundle, cur_t, opp, rec, aff_b)
            for opp, rec, (_, aff_b) in zip(opp_nets, val_recs, val_res)
        ]
        accepted.append((rule_c, meta, tr_gain, val_gain))
        print(
            f"  [ACCEPT TRACK 1] {rid:<42} ({rule_c.call}) | "
            f"leaf_n={meta['n_leaf']} ch={meta['n_changed']} leaf_t={meta['t_stat']:+.2f} | "
            f"train={tr_gain:+.1f} IMP | val={val_gain:+.1f} IMP",
            flush=True,
        )

    out_net = DecisionNet(base_net.name)
    out_net.rules = cur_rules
    return out_net, accepted


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", default="data/colab_bundle_r5_strat.pt")
    ap.add_argument("--dsl", default="system/brill_jps_diff.dsl")
    ap.add_argument("--out-dsl", default="system/brill_jps_diff.dsl")
    ap.add_argument("--max-per-slice", type=int, default=2400)
    ap.add_argument("--min-train-gain", type=float, default=6.0)
    ap.add_argument("--allow-x", action="store_true")
    ap.add_argument("--max-opp-val-drop", type=float, default=2.0)
    ap.add_argument("--sd-weight", type=float, default=0.5)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    t0 = time.perf_counter()
    dev = ga.pick_device(args.device)
    full = ga.DealBundle.load(args.bundle, device=dev)
    tr_b = jps.slice_bundle(full, torch.arange(0, 5000, device=dev))
    val_b = jps.slice_bundle(full, torch.arange(5000, 7500, device=dev))
    tr_b.eval_sd_weight = float(args.sd_weight)
    val_b.eval_sd_weight = float(args.sd_weight)

    base_py = load_decision_net_dsl(args.dsl)
    cand_t = ga.TensorDecisionNet(base_py, device=dev)
    opp_start = ga.TensorDecisionNet(base_py, device=dev)
    opp_bd = ga.TensorDecisionNet.from_dsl("system/brill_distilled.dsl", device=dev)
    opp_ship = ga.TensorDecisionNet.from_dsl("system/brill_distilled_shipdd.dsl", device=dev)
    opp_ev = ga.TensorDecisionNet.from_dsl("system/brill_gpu_evolved.dsl", device=dev)
    opp_champ = ga.TensorDecisionNet.from_dsl("system/champion_system.dsl", device=dev)
    opp_ben = ga.TensorDecisionNet.from_dsl("system/ben_21gf_distilled.dsl", device=dev)
    sparring = [opp_bd, opp_ev, opp_ben]
    league = [opp_start, opp_bd, opp_ship, opp_ev, opp_champ, opp_ben]

    print(f"Mining Track 1 sub-slice counterfactual candidates on {args.dsl} [{dev}]...", flush=True)
    proposals = mine_subslice_candidate_rules(
        tr_b, cand_t, sparring, max_per_slice=args.max_per_slice, allow_doubles=args.allow_x
    )
    if not proposals:
        # Retry once with relaxed tree split floor while keeping Val > 0 strict gate unchanged
        print("  0 leaf candidates with strict threshold; retrying depth=4 min_samples_split=16 min_leaf_gain=0.55...", flush=True)
        proposals = mine_subslice_candidate_rules(
            tr_b,
            cand_t,
            sparring,
            max_per_slice=args.max_per_slice,
            max_depth=4,
            min_samples_split=16,
            min_leaf_rows=10,
            min_leaf_gain=0.55,
            min_leaf_t=1.50,
            label_imp_thresh=1.5,
            allow_doubles=args.allow_x,
        )

    print(f"Candidate rules extracted: {len(proposals)}. Running Train/Val multi-opponent gate...", flush=True)
    out_net, accepted = gate_rules_multi_opponent(
        base_py,
        proposals,
        tr_b,
        val_b,
        league,
        min_train_gain=args.min_train_gain,
        max_opp_val_drop=args.max_opp_val_drop,
    )
    tot_tr = sum(x[2] for x in accepted)
    tot_val = sum(x[3] for x in accepted)
    print(f"Track 1 summary: accepted {len(accepted)} rules (Train {tot_tr:+.1f} IMP, Val {tot_val:+.1f} IMP) in {time.perf_counter() - t0:.1f}s")

    if accepted and not args.dry_run:
        dn = DiffDSLNet(out_net, device="cpu")
        n_exp = dn.export_dsl(args.out_dsl)
        compact_dsl_file(args.out_dsl, args.out_dsl)
        t_check = ga.TensorDecisionNet.from_dsl(args.out_dsl, device="cpu")
        d_check = DiffDSLNet.from_dsl(args.out_dsl, device="cpu")
        env = ga.BatchedAuctionEnv(jps.slice_bundle(val_b, torch.arange(64)))
        env.passes_since_last_np = torch.zeros(64, dtype=torch.long)
        mismatches = 0
        for _ in range(25):
            if bool(env.done.all().item()):
                break
            X, s = env.build_features()
            lm = env.legal_mask(s)
            _, tc = t_check.call_scores(X, lm)
            _, dc = d_check.call_scores(X, lm, soft=False)
            mismatches += int((tc[~env.done] != dc[~env.done]).sum().item())
            env.step(dc)
        assert mismatches == 0, f"Parity mismatch after Track 1 export: {mismatches}"
        print(f"Exported & verified 0-mismatch parity -> {args.out_dsl} ({n_exp} rules)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
