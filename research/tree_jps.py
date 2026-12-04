#!/usr/bin/env python3
"""Tree-Scoped Joint Policy Search (Tree-JPS) on GPU / MPS / CPU.

Operates directly on a human-readable `TreeDSL` (`.tdsl`), preserving strict
node scoping (`node_id = TRANSITION[node_id, call_idx]`) so rule edits in one
auction branch never collide with or corrupt another branch:
  1. `analyze_tree_on_bundle`: attributes active counts and mean IMPs to every
     tree node and rule, and discovers depth-2 `(r_parent, r_child)` partnership pairs.
  2. Node-scoped single-rule GPU search: evaluates both call retargets/ablations
     and numeric condition threshold shifts (`+/- 1`, `+/- 0.5`) in packed mega-batches.
  3. Depth-2 coupled `(Opener/Parent, Responder/Child)` joint GPU search: evaluates
     coordinated `(r1, r2)` edits simultaneously with Empirical Bayes shrinkage.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
if os.path.join(REPO_ROOT, "research") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "research"))

from bid import tensor_arena as ga  # noqa: E402
from bid.eval_vs_dds import parse_call  # noqa: E402
from bid.models import Call, CallType  # noqa: E402
from bid.tree_dsl import TreeDSL, TreeRule, load_tree_dsl, save_tree_dsl  # noqa: E402
from bid.tree_gpu import (  # noqa: E402
    TensorTreeDecisionNet,
    eval_tree_on_boards,
    play_tree_match_gpu,
)
from gpu_evolve_dsl import candidate_calls_for_rule, slice_bundle  # noqa: E402
from jps_search import jps_shrink_edge  # noqa: E402

_SHIFT_DELTAS: Dict[str, Tuple[float, ...]] = {
    "hcp": (-1.0, 1.0, -2.0, 2.0),
    "total_points": (-1.0, 1.0),
    "longest_suit_len": (-1.0, 1.0),
    "second_longest_len": (-1.0, 1.0),
    "spade_len": (-1.0, 1.0),
    "heart_len": (-1.0, 1.0),
    "diamond_len": (-1.0, 1.0),
    "club_len": (-1.0, 1.0),
    "controls": (-1.0, 1.0),
    "losing_trick_count": (-1.0, 1.0),
    "quick_tricks": (-0.5, 0.5),
    "ace_count": (-1.0, 1.0),
    "s_top3_honors": (-1.0, 1.0),
    "h_top3_honors": (-1.0, 1.0),
    "d_top3_honors": (-1.0, 1.0),
    "c_top3_honors": (-1.0, 1.0),
}


def analyze_tree_on_bundle(
    bundle: ga.DealBundle,
    cand_tree: TensorTreeDecisionNet,
    opp_net: Union[TensorTreeDecisionNet, ga.TensorDecisionNet],
) -> Dict[str, Any]:
    """Play `cand_tree` vs `opp_net` and summarize per-node, per-rule, and depth-2 pair stats."""
    stats = play_tree_match_gpu(bundle, cand_tree, opp_net, record_stats=True)
    imps = stats["imps"]
    act_nodes = stats["active_node_mask"]
    act_rules = stats["active_rule_mask"]

    node_rows: List[Dict[str, Any]] = []
    for u_i, n_name in enumerate(cand_tree.idx_to_node):
        mask = act_nodes[:, u_i]
        cnt = int(mask.sum().item())
        if cnt == 0:
            continue
        mean_imp = float(imps[mask].mean().item())
        sum_imp = float(imps[mask].sum().item())
        node_rows.append(
            {
                "node_idx": u_i,
                "node_name": n_name,
                "active_boards": cnt,
                "mean_imp": mean_imp,
                "sum_imp": sum_imp,
            }
        )
    node_rows.sort(key=lambda d: d["sum_imp"])  # worst negative IMPs first

    rule_rows: List[Dict[str, Any]] = []
    for r_i in range(cand_tree.num_rules):
        mask = act_rules[:, r_i]
        cnt = int(mask.sum().item())
        if cnt == 0:
            continue
        mean_imp = float(imps[mask].mean().item())
        sum_imp = float(imps[mask].sum().item())
        rule_rows.append(
            {
                "rule_idx": r_i,
                "rule_id": cand_tree.rule_ids[r_i],
                "call": ga.CALL_NAMES[int(cand_tree.rule_call[r_i].item())],
                "active_boards": cnt,
                "mean_imp": mean_imp,
                "sum_imp": sum_imp,
            }
        )
    rule_rows.sort(key=lambda d: d["sum_imp"])

    stats["node_rows"] = node_rows
    stats["rule_rows"] = rule_rows
    return stats


def _eval_single_atom(
    col_vals: torch.Tensor,
    op_codes: torch.Tensor,
    thresh_vals: torch.Tensor,
) -> torch.Tensor:
    sat = (
        ((op_codes == ga.OP_EQ) & (col_vals == thresh_vals))
        | ((op_codes == ga.OP_NE) & (col_vals != thresh_vals))
        | ((op_codes == ga.OP_GE) & (col_vals >= thresh_vals))
        | ((op_codes == ga.OP_LE) & (col_vals <= thresh_vals))
        | ((op_codes == ga.OP_GT) & (col_vals > thresh_vals))
        | ((op_codes == ga.OP_LT) & (col_vals < thresh_vals))
    )
    return sat.to(torch.float32)


def run_packed_tree_override_batch(
    base_bundle: ga.DealBundle,
    cand_tree: TensorTreeDecisionNet,
    opp_net: Union[TensorTreeDecisionNet, ga.TensorDecisionNet],
    board_idx: torch.Tensor,
    ov_r1: torch.Tensor,
    ov_c1: torch.Tensor,
    ov_s1: torch.Tensor,
    ov_d1: torch.Tensor,
    ov_cond_shift1: torch.Tensor,
    ov_uold1: torch.Tensor,
    ov_feat1: torch.Tensor,
    ov_op1: torch.Tensor,
    ov_val1: torch.Tensor,
    ov_r2: Optional[torch.Tensor] = None,
    ov_c2: Optional[torch.Tensor] = None,
    ov_s2: Optional[torch.Tensor] = None,
    ov_d2: Optional[torch.Tensor] = None,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Evaluate packed single-rule or coupled depth-2 tree overrides on GPU."""
    sub = slice_bundle(base_bundle, board_idx)
    B_tot = sub.num_boards
    dev = sub.hand_features.device
    R = max(1, cand_tree.num_rules)
    b_arange = torch.arange(B_tot, device=dev)
    opp_is_tree = isinstance(opp_net, TensorTreeDecisionNet)
    has_r2 = ov_r2 is not None and ov_c2 is not None and ov_s2 is not None and ov_d2 is not None

    def _select(X: torch.Tensor, cand_node: torch.Tensor, lmask: torch.Tensor) -> torch.Tensor:
        if cand_tree.num_rules == 0:
            if cand_tree.fallback_t_net is not None:
                _, fb_c = cand_tree.fallback_t_net.call_scores(X, lmask)
                return fb_c
            return torch.full((B_tot,), ga.IDX_PASS, dtype=torch.long, device=dev)

        atom_sat = cand_tree.evaluate_atoms(X)  # (B_tot, U)
        hits = atom_sat @ cand_tree.rule_atom_mat.T  # (B_tot, R)
        feat_match = (hits - cand_tree.rule_n_atoms[None, :]).abs() < 0.5
        node_match = cand_tree.rule_node[None, :] == cand_node[:, None]
        matched = feat_match & node_match

        # Optional threshold mutation for ov_r1
        if bool(ov_cond_shift1.any().item()):
            base_other = hits[b_arange, ov_r1] - atom_sat[b_arange, ov_uold1]
            new_sat = _eval_single_atom(X[b_arange, ov_feat1], ov_op1, ov_val1)
            new_feat_match = ((base_other + new_sat) - cand_tree.rule_n_atoms[ov_r1]).abs() < 0.5
            new_node_match = cand_tree.rule_node[ov_r1] == cand_node
            shifted_match = new_feat_match & new_node_match
            matched[b_arange, ov_r1] = torch.where(ov_cond_shift1, shifted_match, matched[b_arange, ov_r1])

        pos_matched = matched & (~cand_tree.rule_neg[None, :])
        if cand_tree.has_neg_rules:
            neg_matched = (matched & cand_tree.rule_neg[None, :]).to(torch.float32)
            vetoed_calls = (neg_matched @ cand_tree.neg_rule_call_mat) > 0.5
        else:
            vetoed_calls = torch.zeros((B_tot, 38), dtype=torch.bool, device=dev)

        valid_pos = pos_matched & (~vetoed_calls[:, cand_tree.rule_call]) & lmask[:, cand_tree.rule_call]
        valid_pos[b_arange, ov_r1] = (
            pos_matched[b_arange, ov_r1]
            & (~ov_d1)
            & (~vetoed_calls[b_arange, ov_c1])
            & lmask[b_arange, ov_c1]
        )
        if has_r2:
            assert ov_r2 is not None and ov_c2 is not None and ov_d2 is not None
            valid_pos[b_arange, ov_r2] = (
                pos_matched[b_arange, ov_r2]
                & (~ov_d2)
                & (~vetoed_calls[b_arange, ov_c2])
                & lmask[b_arange, ov_c2]
            )

        NEG_INF = -1e9
        scores = cand_tree.rule_score[None, :].expand(B_tot, R).clone()
        scores[b_arange, ov_r1] = ov_s1
        if has_r2:
            assert ov_r2 is not None and ov_s2 is not None
            scores[b_arange, ov_r2] = ov_s2
        masked_scores = torch.where(valid_pos, scores, torch.full_like(scores, NEG_INF))
        max_score, best_r = masked_scores.max(dim=1)
        tree_has = max_score > (NEG_INF / 2)

        chosen = cand_tree.rule_call[best_r]
        chosen = torch.where(best_r == ov_r1, ov_c1, chosen)
        if has_r2:
            assert ov_r2 is not None and ov_c2 is not None
            chosen = torch.where(best_r == ov_r2, ov_c2, chosen)

        fb_mask = ~tree_has
        if cand_tree.fallback_t_net is not None and bool(fb_mask.any().item()):
            _, fb_c = cand_tree.fallback_t_net.call_scores(X[fb_mask], lmask[fb_mask])
            out_c = chosen.clone()
            out_c[fb_mask] = fb_c
            return out_c
        return torch.where(tree_has, chosen, torch.full_like(chosen, ga.IDX_PASS))

    def _run_table(cand_is_ns: bool) -> torch.Tensor:
        env = ga.BatchedAuctionEnv(sub)
        env.passes_since_last_np = torch.zeros(B_tot, dtype=torch.long, device=dev)
        cand_node = torch.full((B_tot,), cand_tree.root_idx, dtype=torch.long, device=dev)
        opp_node = torch.full((B_tot,), opp_net.root_idx, dtype=torch.long, device=dev) if opp_is_tree else None

        for _ in range(ga.MAX_AUCTION_CALLS):
            if bool(env.done.all().item()):
                break
            X, seat = env.build_features()
            lmask = env.legal_mask(seat)
            is_ns = (seat % 2) == 0
            cand_turn = is_ns if cand_is_ns else (~is_ns)
            cand_calls = _select(X, cand_node, lmask)
            if opp_is_tree and opp_node is not None:
                _, opp_calls = opp_net.call_scores(X, opp_node, lmask)
            else:
                _, opp_calls = opp_net.call_scores(X, lmask)
            calls = torch.where(cand_turn, cand_calls, opp_calls)
            active = ~env.done
            cand_node = torch.where(active, cand_tree.step_nodes(cand_node, calls), cand_node)
            if opp_is_tree and opp_node is not None:
                opp_node = torch.where(active, opp_net.step_nodes(opp_node, calls), opp_node)
            env.step(calls)
        return env.terminal_ns_scores()

    return _run_table(cand_is_ns=True), _run_table(cand_is_ns=False)


def _propose_single_candidates(
    cand_tree: TensorTreeDecisionNet,
    r_idx: int,
    allow_thresh_shifts: bool = True,
) -> List[Dict[str, Any]]:
    """Return call + threshold-shift mutations for tree rule `r_idx`."""
    _, _, rule = cand_tree.rule_refs[r_idx]
    if rule.is_negative:
        return []
    old_call = int(cand_tree.rule_call[r_idx].item())
    prio = float(rule.priority)
    cands: List[Dict[str, Any]] = []

    for c_new in candidate_calls_for_rule(old_call, allow_doubles=False):
        disable = c_new < 0
        eff_call = ga.IDX_PASS if disable else int(c_new)
        new_score = prio * 64.0 - float(ga.CALL_LEX_RANK[eff_call])
        cands.append(
            {
                "kind": "disable" if disable else "call",
                "r_idx": r_idx,
                "call_idx": eff_call,
                "score": new_score,
                "disable": disable,
                "cond_shift": False,
                "cond_i": -1,
                "u_old": 0,
                "feat_col": 0,
                "op_code": ga.OP_GE,
                "new_val": 0.0,
                "raw_val": None,
            }
        )

    if allow_thresh_shifts and rule.conditions:
        new_score = prio * 64.0 - float(ga.CALL_LEX_RANK[old_call])
        for c_i, cond in enumerate(rule.conditions):
            deltas = _SHIFT_DELTAS.get(cond.key)
            if not deltas or cond.op not in (">=", "<=", ">", "<", "=="):
                continue
            if not isinstance(cond.value, (int, float)) or isinstance(cond.value, bool):
                continue
            f_col = ga.FEAT_TO_COL.get(cond.key)
            if f_col is None:
                continue
            op_code = ga._OP_MAP[cond.op]
            orig_v = float(cond.value)
            # Find unique atom index matching (f_col, op_code, orig_v)
            u_matches = torch.where(
                (cand_tree.atom_feat == f_col)
                & (cand_tree.atom_op == op_code)
                & ((cand_tree.atom_val - orig_v).abs() < 1e-4)
            )[0]
            if int(u_matches.numel()) == 0:
                continue
            u_old = int(u_matches[0].item())
            for d in deltas:
                nv = orig_v + d
                if nv < 0.0 and cond.key != "losing_trick_count":
                    continue
                raw_nv: Union[int, float] = int(round(nv)) if isinstance(cond.value, int) else round(nv, 2)
                cands.append(
                    {
                        "kind": "thresh",
                        "r_idx": r_idx,
                        "call_idx": old_call,
                        "score": new_score,
                        "disable": False,
                        "cond_shift": True,
                        "cond_i": c_i,
                        "u_old": u_old,
                        "feat_col": f_col,
                        "op_code": op_code,
                        "new_val": float(raw_nv),
                        "raw_val": raw_nv,
                    }
                )
    return cands


def _apply_single_edit(tree: TreeDSL, cand_tree: TensorTreeDecisionNet, mut: Dict[str, Any]) -> None:
    node_name, local_i, _ = cand_tree.rule_refs[mut["r_idx"]]
    node = tree.nodes[node_name]
    if mut["disable"]:
        node.rules.pop(local_i)
        return
    rule = node.rules[local_i]
    if mut["kind"] == "call":
        rule.call = parse_call(ga.CALL_NAMES[mut["call_idx"]])
    elif mut["kind"] == "thresh":
        rule.conditions[mut["cond_i"]].value = mut["raw_val"]


def _apply_coupled_edit(
    tree: TreeDSL,
    cand_tree: TensorTreeDecisionNet,
    r1_idx: int,
    c1_idx: int,
    r2_idx: int,
    c2_idx: int,
) -> None:
    edits: List[Tuple[str, int, int]] = []
    for r_i, c_i in ((r1_idx, c1_idx), (r2_idx, c2_idx)):
        n_name, l_i, _ = cand_tree.rule_refs[r_i]
        edits.append((n_name, l_i, c_i))
    # Apply modifications (sort deletions descending by local index so indices stay valid)
    for n_name, l_i, c_i in sorted(edits, key=lambda x: x[1], reverse=True):
        if c_i < 0:
            tree.nodes[n_name].rules.pop(l_i)
        else:
            tree.nodes[n_name].rules[l_i].call = parse_call(ga.CALL_NAMES[c_i])


def run_tree_jps(
    tree: TreeDSL,
    train_bundle: ga.DealBundle,
    opp_net: Union[TensorTreeDecisionNet, ga.TensorDecisionNet],
    val_bundle: Optional[ga.DealBundle] = None,
    device: Union[str, torch.device] = "cpu",
    max_single_rules: int = 24,
    max_coupled_pairs: int = 8,
    min_active_boards: int = 3,
    lambda_shrink: float = 15.0,
    min_shrunk_imp: float = 0.015,
    min_t_stat: float = 1.25,
    batch_boards: int = 4096,
    verbose: bool = True,
) -> Tuple[TreeDSL, Dict[str, Any]]:
    """Run one pass of node-scoped single-rule + coupled depth-2 Tree-JPS on GPU."""
    work_tree = tree.clone()
    dev = torch.device(device)
    t_tree = TensorTreeDecisionNet(work_tree, device=dev)
    stats = analyze_tree_on_bundle(train_bundle, t_tree, opp_net)
    base_imps = stats["imps"]
    base_mean = float(base_imps.mean().item())
    val_base_mean = (
        float(play_tree_match_gpu(val_bundle, t_tree, opp_net)["imps"].mean().item())
        if val_bundle is not None
        else None
    )

    if verbose:
        print(
            f"[Tree-JPS] Start {work_tree.name}: train_mean={base_mean:+.4f} IMP/bd"
            + (f", val_mean={val_base_mean:+.4f}" if val_base_mean is not None else "")
            + f", active_nodes={len(stats['node_rows'])}, active_rules={len(stats['rule_rows'])}"
        )

    accepted_edits: List[Dict[str, Any]] = []
    B_train = train_bundle.num_boards

    # --- Phase A: Single-rule node-scoped search (call swaps + threshold shifts) ---
    act_rules = stats["active_rule_mask"]
    candidate_rules = [row for row in stats["rule_rows"] if row["active_boards"] >= min_active_boards][:max_single_rules]

    single_proposals: List[Tuple[float, float, Dict[str, Any], torch.Tensor]] = []
    # Pack candidates in mega-batches
    cur_b_idx: List[torch.Tensor] = []
    cur_muts: List[Dict[str, Any]] = []
    cur_slices: List[Tuple[int, int, Dict[str, Any], torch.Tensor]] = []
    cur_tot = 0

    def _flush_single_batch() -> None:
        nonlocal cur_b_idx, cur_muts, cur_slices, cur_tot
        if cur_tot == 0:
            return
        cat_b = torch.cat(cur_b_idx, dim=0)
        ov_r1 = torch.empty(cur_tot, dtype=torch.long, device=dev)
        ov_c1 = torch.empty(cur_tot, dtype=torch.long, device=dev)
        ov_s1 = torch.empty(cur_tot, dtype=torch.float32, device=dev)
        ov_d1 = torch.empty(cur_tot, dtype=torch.bool, device=dev)
        ov_cs = torch.empty(cur_tot, dtype=torch.bool, device=dev)
        ov_uo = torch.empty(cur_tot, dtype=torch.long, device=dev)
        ov_fc = torch.empty(cur_tot, dtype=torch.long, device=dev)
        ov_op = torch.empty(cur_tot, dtype=torch.uint8, device=dev)
        ov_nv = torch.empty(cur_tot, dtype=torch.float32, device=dev)

        for st_i, en_i, m_info, _ in cur_slices:
            ov_r1[st_i:en_i] = m_info["r_idx"]
            ov_c1[st_i:en_i] = m_info["call_idx"]
            ov_s1[st_i:en_i] = m_info["score"]
            ov_d1[st_i:en_i] = m_info["disable"]
            ov_cs[st_i:en_i] = m_info["cond_shift"]
            ov_uo[st_i:en_i] = m_info["u_old"]
            ov_fc[st_i:en_i] = m_info["feat_col"]
            ov_op[st_i:en_i] = m_info["op_code"]
            ov_nv[st_i:en_i] = m_info["new_val"]

        s1_out, s2_out = run_packed_tree_override_batch(
            train_bundle,
            t_tree,
            opp_net,
            cat_b,
            ov_r1,
            ov_c1,
            ov_s1,
            ov_d1,
            ov_cs,
            ov_uo,
            ov_fc,
            ov_op,
            ov_nv,
        )
        new_imps = ga.points_to_imps_tensor(s1_out - s2_out).to(torch.float32)

        for st_i, en_i, m_info, b_vec in cur_slices:
            old_sub = base_imps[b_vec]
            new_sub = new_imps[st_i:en_i]
            delta = new_sub - old_sub
            chg = int((delta.abs() > 0.5).sum().item())
            if chg == 0:
                continue
            g_sum = float(delta.sum().item())
            shrunk = jps_shrink_edge(g_sum, chg, B_train, lambda_shrink=lambda_shrink)
            std_d = float(delta.std(unbiased=True).item()) if delta.numel() > 1 else 0.0
            se = std_d / math.sqrt(float(delta.numel())) if delta.numel() > 1 else 1e9
            t_val = (float(delta.mean().item()) / se) if se > 1e-6 else (10.0 if g_sum > 0 else 0.0)
            if shrunk >= min_shrunk_imp and t_val >= min_t_stat:
                single_proposals.append((shrunk, t_val, m_info, b_vec))

        cur_b_idx, cur_muts, cur_slices, cur_tot = [], [], [], 0

    import math  # used in _flush_single_batch

    for row in candidate_rules:
        r_i = row["rule_idx"]
        b_vec = torch.where(act_rules[:, r_i])[0]
        for m_info in _propose_single_candidates(t_tree, r_i, allow_thresh_shifts=True):
            n_b = int(b_vec.numel())
            if cur_tot > 0 and cur_tot + n_b > batch_boards:
                _flush_single_batch()
            st_i = cur_tot
            en_i = cur_tot + n_b
            cur_b_idx.append(b_vec)
            cur_muts.append(m_info)
            cur_slices.append((st_i, en_i, m_info, b_vec))
            cur_tot = en_i
    _flush_single_batch()

    # Keep best proposal per rule and verify greedily on full/val bundles
    best_by_rule: Dict[int, Tuple[float, float, Dict[str, Any]]] = {}
    for shrunk, t_val, m_info, _ in single_proposals:
        r_i = m_info["r_idx"]
        if r_i not in best_by_rule or shrunk > best_by_rule[r_i][0]:
            best_by_rule[r_i] = (shrunk, t_val, m_info)

    for shrunk, t_val, m_info in sorted(best_by_rule.values(), key=lambda x: x[0], reverse=True):
        # Verify on current work_tree (recompiled cleanly to avoid rule-index drift)
        cand_w = work_tree.clone()
        t_cur = TensorTreeDecisionNet(cand_w, device=dev, fallback_t_net=t_tree.fallback_t_net)
        r_id_target = t_tree.rule_ids[m_info["r_idx"]]
        matched_cur = [idx for idx, rid in enumerate(t_cur.rule_ids) if rid == r_id_target]
        if not matched_cur:
            continue
        cur_mut = dict(m_info)
        cur_mut["r_idx"] = matched_cur[0]
        _apply_single_edit(cand_w, t_cur, cur_mut)
        t_new = TensorTreeDecisionNet(cand_w, device=dev, fallback_t_net=t_tree.fallback_t_net)

        cur_train_imps = play_tree_match_gpu(train_bundle, t_cur, opp_net)["imps"]
        new_train_imps = play_tree_match_gpu(train_bundle, t_new, opp_net)["imps"]
        train_gain = float((new_train_imps - cur_train_imps).mean().item())
        if train_gain <= 0.0:
            continue
        val_gain = None
        if val_bundle is not None:
            cur_val = play_tree_match_gpu(val_bundle, t_cur, opp_net)["imps"]
            new_val = play_tree_match_gpu(val_bundle, t_new, opp_net)["imps"]
            val_gain = float((new_val - cur_val).mean().item())
            if val_gain < 0.0:
                continue
        work_tree = cand_w
        accepted_edits.append(
            {
                "type": f"single_{m_info['kind']}",
                "rule": r_id_target,
                "train_gain": train_gain,
                "val_gain": val_gain,
            }
        )
        if verbose:
            print(f"  [ACCEPT single {m_info['kind']}] {r_id_target}: train_gain={train_gain:+.4f}" + (f", val_gain={val_gain:+.4f}" if val_gain is not None else ""))

    # --- Phase B: Depth-2 Coupled `(Parent, Child)` Joint Search ---
    t_tree2 = TensorTreeDecisionNet(work_tree, device=dev, fallback_t_net=t_tree.fallback_t_net)
    stats2 = analyze_tree_on_bundle(train_bundle, t_tree2, opp_net)
    base_imps2 = stats2["imps"]
    act2 = stats2["active_rule_mask"]
    pairs = sorted(stats2["pair_boards"].items(), key=lambda kv: int(kv[1].numel()), reverse=True)[:max_coupled_pairs]

    coupled_proposals: List[Tuple[float, str, int, int, str, int, int]] = []
    for (r1_i, r2_i), pair_b in pairs:
        b_union = torch.where(act2[:, r1_i] | act2[:, r2_i])[0]
        if int(b_union.numel()) == 0:
            continue
        old_c1 = int(t_tree2.rule_call[r1_i].item())
        old_c2 = int(t_tree2.rule_call[r2_i].item())
        p1 = float(t_tree2.rule_refs[r1_i][2].priority)
        p2 = float(t_tree2.rule_refs[r2_i][2].priority)
        if t_tree2.rule_refs[r1_i][2].is_negative or t_tree2.rule_refs[r2_i][2].is_negative:
            continue
        c1_list = [old_c1] + candidate_calls_for_rule(old_c1, allow_doubles=False)[:4]
        c2_list = [old_c2] + candidate_calls_for_rule(old_c2, allow_doubles=False)[:4]

        c_b_idx: List[torch.Tensor] = []
        c_meta: List[Tuple[int, int, int, int]] = []
        c_tot = 0

        def _flush_coupled_batch() -> None:
            nonlocal c_b_idx, c_meta, c_tot
            if c_tot == 0:
                return
            cat_b = torch.cat(c_b_idx, dim=0)
            ov_r1 = torch.empty(c_tot, dtype=torch.long, device=dev)
            ov_c1 = torch.empty(c_tot, dtype=torch.long, device=dev)
            ov_s1 = torch.empty(c_tot, dtype=torch.float32, device=dev)
            ov_d1 = torch.empty(c_tot, dtype=torch.bool, device=dev)
            ov_r2 = torch.empty(c_tot, dtype=torch.long, device=dev)
            ov_c2 = torch.empty(c_tot, dtype=torch.long, device=dev)
            ov_s2 = torch.empty(c_tot, dtype=torch.float32, device=dev)
            ov_d2 = torch.empty(c_tot, dtype=torch.bool, device=dev)
            for st_i, en_i, x1, x2 in c_meta:
                d1 = x1 < 0
                d2 = x2 < 0
                ec1 = ga.IDX_PASS if d1 else x1
                ec2 = ga.IDX_PASS if d2 else x2
                ov_r1[st_i:en_i] = r1_i
                ov_c1[st_i:en_i] = ec1
                ov_s1[st_i:en_i] = p1 * 64.0 - float(ga.CALL_LEX_RANK[ec1])
                ov_d1[st_i:en_i] = d1
                ov_r2[st_i:en_i] = r2_i
                ov_c2[st_i:en_i] = ec2
                ov_s2[st_i:en_i] = p2 * 64.0 - float(ga.CALL_LEX_RANK[ec2])
                ov_d2[st_i:en_i] = d2
            zb = torch.zeros(c_tot, dtype=torch.bool, device=dev)
            zl = torch.zeros(c_tot, dtype=torch.long, device=dev)
            zu = torch.zeros(c_tot, dtype=torch.uint8, device=dev)
            zf = torch.zeros(c_tot, dtype=torch.float32, device=dev)
            s1_o, s2_o = run_packed_tree_override_batch(
                train_bundle,
                t_tree2,
                opp_net,
                cat_b,
                ov_r1,
                ov_c1,
                ov_s1,
                ov_d1,
                zb,
                zl,
                zl,
                zu,
                zf,
                ov_r2=ov_r2,
                ov_c2=ov_c2,
                ov_s2=ov_s2,
                ov_d2=ov_d2,
            )
            nimps = ga.points_to_imps_tensor(s1_o - s2_o).to(torch.float32)
            for st_i, en_i, x1, x2 in c_meta:
                delta = nimps[st_i:en_i] - base_imps2[b_union]
                chg = int((delta.abs() > 0.5).sum().item())
                if chg == 0:
                    continue
                shr = jps_shrink_edge(float(delta.sum().item()), chg, B_train, lambda_shrink=lambda_shrink)
                if shr >= min_shrunk_imp:
                    coupled_proposals.append(
                        (shr, t_tree2.rule_ids[r1_i], x1, old_c1, t_tree2.rule_ids[r2_i], x2, old_c2)
                    )
            c_b_idx, c_meta, c_tot = [], [], 0

        for nc1 in c1_list:
            for nc2 in c2_list:
                if nc1 == old_c1 and nc2 == old_c2:
                    continue
                if c_tot > 0 and c_tot + int(b_union.numel()) > batch_boards:
                    _flush_coupled_batch()
                st_i = c_tot
                en_i = c_tot + int(b_union.numel())
                c_b_idx.append(b_union)
                c_meta.append((st_i, en_i, nc1, nc2))
                c_tot = en_i
        _flush_coupled_batch()

    for shr, rid1, nc1, _, rid2, nc2, _ in sorted(coupled_proposals, key=lambda x: x[0], reverse=True)[:5]:
        cand_w = work_tree.clone()
        t_cur = TensorTreeDecisionNet(cand_w, device=dev, fallback_t_net=t_tree.fallback_t_net)
        m1 = [i for i, r_s in enumerate(t_cur.rule_ids) if r_s == rid1]
        m2 = [i for i, r_s in enumerate(t_cur.rule_ids) if r_s == rid2]
        if not m1 or not m2:
            continue
        _apply_coupled_edit(cand_w, t_cur, m1[0], nc1, m2[0], nc2)
        t_new = TensorTreeDecisionNet(cand_w, device=dev, fallback_t_net=t_tree.fallback_t_net)
        cur_tr = play_tree_match_gpu(train_bundle, t_cur, opp_net)["imps"]
        new_tr = play_tree_match_gpu(train_bundle, t_new, opp_net)["imps"]
        tr_gain = float((new_tr - cur_tr).mean().item())
        if tr_gain <= 0.0:
            continue
        v_gain = None
        if val_bundle is not None:
            cur_v = play_tree_match_gpu(val_bundle, t_cur, opp_net)["imps"]
            new_v = play_tree_match_gpu(val_bundle, t_new, opp_net)["imps"]
            v_gain = float((new_v - cur_v).mean().item())
            if v_gain < 0.0:
                continue
        work_tree = cand_w
        accepted_edits.append(
            {
                "type": "coupled_pair",
                "rule1": rid1,
                "rule2": rid2,
                "train_gain": tr_gain,
                "val_gain": v_gain,
            }
        )
        if verbose:
            print(f"  [ACCEPT coupled] ({rid1}, {rid2}): train_gain={tr_gain:+.4f}" + (f", val_gain={v_gain:+.4f}" if v_gain is not None else ""))

    final_t = TensorTreeDecisionNet(work_tree, device=dev, fallback_t_net=t_tree.fallback_t_net)
    final_train_mean = float(play_tree_match_gpu(train_bundle, final_t, opp_net)["imps"].mean().item())
    final_val_mean = (
        float(play_tree_match_gpu(val_bundle, final_t, opp_net)["imps"].mean().item())
        if val_bundle is not None
        else None
    )
    summary = {
        "train_before": base_mean,
        "train_after": final_train_mean,
        "val_before": val_base_mean,
        "val_after": final_val_mean,
        "accepted_edits": accepted_edits,
        "initial_node_rows": stats["node_rows"],
        "initial_pair_count": len(stats["pair_boards"]),
    }
    return work_tree, summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Tree-Scoped Joint Policy Search (Tree-JPS) on GPU")
    ap.add_argument("--tree", default=os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"))
    ap.add_argument("--opp", default=os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl"))
    ap.add_argument("--bundle", default=os.path.join(REPO_ROOT, "data", "colab_bundle_500.pt"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--device", default=None)
    ap.add_argument("--train-boards", type=int, default=350)
    ap.add_argument("--val-boards", type=int, default=150)
    ap.add_argument("--max-rules", type=int, default=20)
    ap.add_argument("--max-pairs", type=int, default=6)
    args = ap.parse_args()

    dev = ga.pick_device(args.device)
    t0 = time.time()
    bundle = ga.DealBundle.load(args.bundle, device=dev)
    n_tr = min(args.train_boards, bundle.num_boards)
    n_val = min(args.val_boards, max(0, bundle.num_boards - n_tr))
    tr_bundle = slice_bundle(bundle, torch.arange(0, n_tr, device=dev))
    val_bundle = slice_bundle(bundle, torch.arange(n_tr, n_tr + n_val, device=dev)) if n_val > 0 else None

    tree = load_tree_dsl(args.tree)
    opp_net = ga.TensorDecisionNet.from_dsl(args.opp, device=dev)

    new_tree, summary = run_tree_jps(
        tree,
        tr_bundle,
        opp_net,
        val_bundle=val_bundle,
        device=dev,
        max_single_rules=args.max_rules,
        max_coupled_pairs=args.max_pairs,
    )
    print(f"[Tree-JPS] Done in {time.time() - t0:.2f}s on {dev}: {summary['train_before']:+.4f} -> {summary['train_after']:+.4f} IMP/bd")
    if args.out:
        save_tree_dsl(new_tree, args.out)
        print(f"Saved updated tree to {args.out}")


if __name__ == "__main__":
    main()
