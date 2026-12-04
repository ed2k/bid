"""GPU/Tensor compiler & batched duplicate match engine for `TreeDSL`.

Compiles a `TreeDSL` prefix tree (or DAG) into GPU/MPS/CPU tensors reusing
`bid.tensor_arena`:
  - `transition_lut: (N_nodes, 38)` int64 lookup table (`0 = __fallback__`),
    updated in `O(1)` per step via `node_id = transition_lut[node_id, calls]`.
  - Unique-atom matrix `(B, U) @ (U, R)` gated by `rule_node == node_id[:, None]`.
  - Sparse/filtered delegation to `fallback_t_net` (`TensorDecisionNet`) only
    for rows where no tree rule matches (`~tree_has_match`).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import torch

from bid import tensor_arena as ga
from bid.models import Call
from bid.tree_dsl import FALLBACK_NODE_NAME, TreeDSL, TreeRule, load_tree_dsl


class TensorTreeDecisionNet:
    """PyTorch-compiled `TreeDSL` executable in lockstep on CUDA, MPS, or CPU."""

    def __init__(
        self,
        tree: TreeDSL,
        device: Union[str, torch.device] = "cpu",
        fallback_t_net: Optional[ga.TensorDecisionNet] = None,
    ):
        self.tree = tree
        self.name = tree.name
        self.device = torch.device(device)

        # Node 0 is always __fallback__; 1..N_nodes-1 follow tree.node_names_in_order()
        ordered_names = tree.node_names_in_order()
        self.idx_to_node: List[str] = [FALLBACK_NODE_NAME] + ordered_names
        self.node_to_idx: Dict[str, int] = {n: i for i, n in enumerate(self.idx_to_node)}
        self.num_nodes: int = len(self.idx_to_node)
        self.root_idx: int = self.node_to_idx.get(tree.root_name, 0)

        trans = torch.zeros((self.num_nodes, 38), dtype=torch.long)
        for u_idx in range(1, self.num_nodes):
            node = tree.nodes[self.idx_to_node[u_idx]]
            default_idx = None
            for call_tok, tgt_name in node.transitions.items():
                tgt_idx = self.node_to_idx.get(tgt_name, 0)
                if call_tok == "*":
                    default_idx = tgt_idx
                    continue
                c_idx = ga.CALL_TO_IDX.get(call_tok)
                if c_idx is not None:
                    trans[u_idx, c_idx] = tgt_idx
            if default_idx is not None:
                trans[u_idx] = default_idx
                # Restore any explicit child transitions overwritten by the default.
                for call_tok, tgt_name in node.transitions.items():
                    if call_tok == "*":
                        continue
                    c_idx = ga.CALL_TO_IDX.get(call_tok)
                    if c_idx is not None:
                        trans[u_idx, c_idx] = self.node_to_idx.get(tgt_name, 0)
        self.transition_lut = trans.to(self.device)

        if fallback_t_net is not None:
            self.fallback_t_net: Optional[ga.TensorDecisionNet] = fallback_t_net
        elif tree.fallback_net is not None:
            self.fallback_t_net = ga.TensorDecisionNet(tree.fallback_net, device=self.device)
        else:
            self.fallback_t_net = None

        self._compile_rules()

    def _compile_rules(self) -> None:
        """Flatten all node rules into unique-atom & rule-node tensors."""
        atom_index: Dict[Tuple[int, int, Any], int] = {}
        atom_feats: List[int] = []
        atom_ops: List[int] = []
        atom_vals: List[float] = []
        atom_in_masks: List[int] = []

        rule_atoms_list: List[List[int]] = []
        rule_unmatchable: List[bool] = []
        rule_nodes: List[int] = []
        rule_calls: List[int] = []
        rule_prios: List[int] = []
        rule_neg: List[bool] = []
        self.rule_refs: List[Tuple[str, int, TreeRule]] = []
        self.rule_ids: List[str] = []

        for u_idx in range(1, self.num_nodes):
            n_name = self.idx_to_node[u_idx]
            node = self.tree.nodes[n_name]
            for local_i, r in enumerate(node.rules):
                self.rule_refs.append((n_name, local_i, r))
                self.rule_ids.append(f"{n_name}::{r.rule_id}")
                rule_nodes.append(u_idx)
                rule_calls.append(ga.CALL_TO_IDX.get(str(r.call), ga.IDX_PASS))
                rule_prios.append(int(r.priority))
                rule_neg.append(bool(r.is_negative))

                r_atoms: List[int] = []
                unmatchable = False
                for cond in r.conditions:
                    if cond.key not in ga.FEAT_TO_COL:
                        unmatchable = True
                        break
                    f_idx = ga.FEAT_TO_COL[cond.key]
                    op_code = ga._OP_MAP[cond.op]
                    if op_code in (ga.OP_IN, ga.OP_NOT_IN):
                        mask = 0
                        for item in cond.value:
                            code = int(round(ga.encode_feature_value(cond.key, item))) + 1
                            if 0 <= code < 62:
                                mask |= 1 << code
                        key_tuple: Tuple[int, int, Any] = (f_idx, op_code, mask)
                        v_float = 0.0
                    else:
                        v_float = ga.encode_feature_value(cond.key, cond.value)
                        mask = 0
                        key_tuple = (f_idx, op_code, v_float)

                    u_a = atom_index.get(key_tuple)
                    if u_a is None:
                        u_a = len(atom_feats)
                        atom_index[key_tuple] = u_a
                        atom_feats.append(f_idx)
                        atom_ops.append(op_code)
                        atom_vals.append(v_float)
                        atom_in_masks.append(mask)
                    r_atoms.append(u_a)
                rule_atoms_list.append(r_atoms)
                rule_unmatchable.append(unmatchable)

        self.num_rules = len(self.rule_refs)
        self.num_atoms = max(1, len(atom_feats))
        if not atom_feats:
            atom_feats = [0]
            atom_ops = [ga.OP_GE]
            atom_vals = [-1e9]
            atom_in_masks = [0]

        self.atom_feat = torch.tensor(atom_feats, dtype=torch.long, device=self.device)
        self.atom_op = torch.tensor(atom_ops, dtype=torch.uint8, device=self.device)
        self.atom_val = torch.tensor(atom_vals, dtype=torch.float32, device=self.device)
        self.has_in_atoms = bool(((self.atom_op == ga.OP_IN) | (self.atom_op == ga.OP_NOT_IN)).any().item())
        in_lut = torch.zeros((len(atom_in_masks), 64), dtype=torch.bool)
        for u_i, m_val in enumerate(atom_in_masks):
            if m_val:
                for bit_i in range(62):
                    if (m_val >> bit_i) & 1:
                        in_lut[u_i, bit_i] = True
        self.atom_in_lut = in_lut.to(self.device)
        self.u_arange = torch.arange(len(atom_in_masks), dtype=torch.long, device=self.device)

        R = max(1, self.num_rules)
        U = self.num_atoms
        mat = torch.zeros((R, U), dtype=torch.float32)
        n_atoms = torch.zeros((R,), dtype=torch.float32)
        for r_idx, r_atoms in enumerate(rule_atoms_list):
            if rule_unmatchable[r_idx]:
                n_atoms[r_idx] = 1e6
                continue
            unique_r_atoms = set(r_atoms)
            for u_a in unique_r_atoms:
                mat[r_idx, u_a] = 1.0
            n_atoms[r_idx] = float(len(unique_r_atoms))

        self.rule_atom_mat = mat.to(self.device)
        self.rule_n_atoms = n_atoms.to(self.device)
        self.rule_node = torch.tensor(rule_nodes if rule_nodes else [-1], dtype=torch.long, device=self.device)
        self.rule_call = torch.tensor(rule_calls if rule_calls else [ga.IDX_PASS], dtype=torch.long, device=self.device)
        self.rule_prio = torch.tensor(rule_prios if rule_prios else [0], dtype=torch.float32, device=self.device)
        self.rule_neg = torch.tensor(rule_neg if rule_neg else [False], dtype=torch.bool, device=self.device)

        self.has_neg_rules = bool(self.rule_neg.any().item())
        ar38 = torch.arange(38, device=self.device)[None, :]
        self.pos_rule_call_mat = ((~self.rule_neg)[:, None] & (self.rule_call[:, None] == ar38)).to(torch.float32)
        self.neg_rule_call_mat = (self.rule_neg[:, None] & (self.rule_call[:, None] == ar38)).to(torch.float32)

        lex_ranks = torch.tensor(ga.CALL_LEX_RANK, dtype=torch.float32, device=self.device)
        rule_lex = lex_ranks[self.rule_call]
        self.rule_score = torch.where(
            self.rule_neg,
            torch.full_like(self.rule_prio, -1e9),
            self.rule_prio * 64.0 - rule_lex,
        )

    @classmethod
    def from_tdsl(
        cls,
        path_or_tree: Union[str, TreeDSL],
        device: Union[str, torch.device] = "cpu",
        fallback_t_net: Optional[ga.TensorDecisionNet] = None,
    ) -> "TensorTreeDecisionNet":
        tree = load_tree_dsl(path_or_tree) if isinstance(path_or_tree, str) else path_or_tree
        return cls(tree, device=device, fallback_t_net=fallback_t_net)

    def step_nodes(self, node_id: torch.Tensor, calls: torch.Tensor) -> torch.Tensor:
        """Advance batch `node_id: (B,)` on call indices `calls: (B,)` in 0..37."""
        safe_calls = calls.clamp(0, 37)
        return self.transition_lut[node_id.clamp(0, self.num_nodes - 1), safe_calls]

    def evaluate_atoms(self, X: torch.Tensor) -> torch.Tensor:
        vals = X[:, self.atom_feat]
        op = self.atom_op[None, :]
        thresh = self.atom_val[None, :]
        sat = (
            ((op == ga.OP_EQ) & (vals == thresh))
            | ((op == ga.OP_NE) & (vals != thresh))
            | ((op == ga.OP_GE) & (vals >= thresh))
            | ((op == ga.OP_LE) & (vals <= thresh))
            | ((op == ga.OP_GT) & (vals > thresh))
            | ((op == ga.OP_LT) & (vals < thresh))
        )
        if self.has_in_atoms:
            shifts = (vals.round().to(torch.long) + 1).clamp(0, 62)
            in_hit = self.atom_in_lut[self.u_arange[None, :], shifts]
            sat = sat | ((op == ga.OP_IN) & in_hit) | ((op == ga.OP_NOT_IN) & (~in_hit))
        return sat.to(torch.float32)

    def match_rules(self, X: torch.Tensor, node_id: torch.Tensor) -> torch.Tensor:
        """Return `(B, R)` boolean mask of rules matching both hand features and `node_id`."""
        B = X.shape[0]
        if self.num_rules == 0:
            return torch.zeros((B, 1), dtype=torch.bool, device=self.device)
        atom_sat = self.evaluate_atoms(X)
        hits = atom_sat @ self.rule_atom_mat.T
        feat_match = (hits - self.rule_n_atoms[None, :]).abs() < 0.5
        node_match = self.rule_node[None, :] == node_id[:, None]
        return feat_match & node_match

    def call_scores_detailed(
        self,
        X: torch.Tensor,
        node_id: torch.Tensor,
        legal_mask: torch.Tensor,
    ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        """Evaluate tree rules + filtered fallback.

        Returns `(cand_mask, best_calls, best_tree_rule, tree_has_match, valid_pos)`.
        """
        B = X.shape[0]
        dev = self.device
        NEG_INF = -1e9

        if self.num_rules > 0:
            matched = self.match_rules(X, node_id)  # (B, R)
            pos_matched = matched & (~self.rule_neg[None, :])
            if self.has_neg_rules:
                neg_matched = (matched & self.rule_neg[None, :]).to(torch.float32)
                vetoed_calls = (neg_matched @ self.neg_rule_call_mat) > 0.5
                pos_matched = pos_matched & (~vetoed_calls[:, self.rule_call])
            valid_pos = pos_matched & legal_mask[:, self.rule_call]
            active_scores = torch.where(
                valid_pos,
                self.rule_score[None, :].expand(B, -1),
                torch.full((B, self.num_rules), NEG_INF, dtype=torch.float32, device=dev),
            )
            max_score, best_r = active_scores.max(dim=1)
            tree_has_match = max_score > (NEG_INF / 2)
            tree_calls = torch.where(
                tree_has_match,
                self.rule_call[best_r],
                torch.full((B,), ga.IDX_PASS, dtype=torch.long, device=dev),
            )
            tree_cands = ((valid_pos.to(torch.float32) @ self.pos_rule_call_mat) > 0.5).to(torch.float32)
        else:
            valid_pos = torch.zeros((B, 1), dtype=torch.bool, device=dev)
            best_r = torch.zeros((B,), dtype=torch.long, device=dev)
            tree_has_match = torch.zeros((B,), dtype=torch.bool, device=dev)
            tree_calls = torch.full((B,), ga.IDX_PASS, dtype=torch.long, device=dev)
            tree_cands = torch.zeros((B, 38), dtype=torch.float32, device=dev)

        fb_mask = ~tree_has_match
        if self.fallback_t_net is not None and bool(fb_mask.any().item()):
            fb_cands, fb_calls = self.fallback_t_net.call_scores(X[fb_mask], legal_mask[fb_mask])
            best_calls = tree_calls.clone()
            best_calls[fb_mask] = fb_calls
            cand_mask = tree_cands.clone()
            cand_mask[fb_mask] = fb_cands
        else:
            best_calls = tree_calls
            cand_mask = tree_cands
            if bool(fb_mask.any().item()):
                cand_mask[fb_mask, ga.IDX_PASS] = 1.0

        return cand_mask, best_calls, best_r, tree_has_match, valid_pos

    def call_scores(
        self,
        X: torch.Tensor,
        node_id: torch.Tensor,
        legal_mask: torch.Tensor,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        cand_mask, best_calls, _, _, _ = self.call_scores_detailed(X, node_id, legal_mask)
        return cand_mask, best_calls


def play_tree_boards_batched(
    bundle: ga.DealBundle,
    ns_net: Union[TensorTreeDecisionNet, ga.TensorDecisionNet],
    ew_net: Union[TensorTreeDecisionNet, ga.TensorDecisionNet],
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Play all deals in `bundle` with tree or flat networks on N/S vs E/W."""
    env = ga.BatchedAuctionEnv(bundle)
    env.passes_since_last_np = torch.zeros(env.B, dtype=torch.long, device=env.device)
    ns_is_tree = isinstance(ns_net, TensorTreeDecisionNet)
    ew_is_tree = isinstance(ew_net, TensorTreeDecisionNet)
    ns_node = torch.full((env.B,), ns_net.root_idx, dtype=torch.long, device=env.device) if ns_is_tree else None
    ew_node = torch.full((env.B,), ew_net.root_idx, dtype=torch.long, device=env.device) if ew_is_tree else None

    for _ in range(ga.MAX_AUCTION_CALLS):
        if bool(env.done.all().item()):
            break
        X, seat = env.build_features()
        lmask = env.legal_mask(seat)
        is_ns = (seat % 2) == 0

        if ns_net is ew_net and ns_is_tree and ns_node is not None:
            _, calls = ns_net.call_scores(X, ns_node, lmask)
        else:
            if ns_is_tree and ns_node is not None:
                _, ns_calls = ns_net.call_scores(X, ns_node, lmask)
            else:
                _, ns_calls = ns_net.call_scores(X, lmask)
            if ew_is_tree and ew_node is not None:
                _, ew_calls = ew_net.call_scores(X, ew_node, lmask)
            else:
                _, ew_calls = ew_net.call_scores(X, lmask)
            calls = torch.where(is_ns, ns_calls, ew_calls)

        active = ~env.done
        if ns_is_tree and ns_node is not None:
            ns_node = torch.where(active, ns_net.step_nodes(ns_node, calls), ns_node)
        if ew_is_tree and ew_node is not None and (ew_net is not ns_net):
            ew_node = torch.where(active, ew_net.step_nodes(ew_node, calls), ew_node)
        env.step(calls)

    return env.history_calls, env.terminal_ns_scores()


def play_tree_match_gpu(
    bundle: ga.DealBundle,
    cand_tree: TensorTreeDecisionNet,
    opp_net: Union[TensorTreeDecisionNet, ga.TensorDecisionNet],
    record_stats: bool = False,
) -> Dict[str, Any]:
    """Play duplicate two-table match (`cand_tree` vs `opp_net`) on `bundle`.

    Returns dict with `imps`, `s1`, `s2`, and (if `record_stats=True`)
    `active_node_mask`, `active_rule_mask`, `rule_counts`, and depth-2
    `pair_boards` `(r_parent, r_child) -> board_idx_tensor`.
    """
    B = bundle.num_boards
    dev = bundle.hand_features.device
    opp_is_tree = isinstance(opp_net, TensorTreeDecisionNet)
    active_node_mask = torch.zeros((B, cand_tree.num_nodes), dtype=torch.bool, device=dev)
    active_rule_mask = torch.zeros((B, max(1, cand_tree.num_rules)), dtype=torch.bool, device=dev)
    pair_lists: Dict[Tuple[int, int], List[int]] = defaultdict(list)

    def _run_table(cand_is_ns: bool) -> torch.Tensor:
        env = ga.BatchedAuctionEnv(bundle)
        env.passes_since_last_np = torch.zeros(B, dtype=torch.long, device=dev)
        cand_node = torch.full((B,), cand_tree.root_idx, dtype=torch.long, device=dev)
        opp_node = torch.full((B,), opp_net.root_idx, dtype=torch.long, device=dev) if opp_is_tree else None

        turn_win_rule: List[torch.Tensor] = []
        turn_had_tree_rule: List[torch.Tensor] = []

        for t in range(ga.MAX_AUCTION_CALLS):
            if bool(env.done.all().item()):
                break
            X, seat = env.build_features()
            lmask = env.legal_mask(seat)
            is_ns = (seat % 2) == 0
            cand_turn = (is_ns if cand_is_ns else (~is_ns)) & (~env.done)

            _, cand_calls, best_r, has_match, valid_pos = cand_tree.call_scores_detailed(X, cand_node, lmask)
            if opp_is_tree and opp_node is not None:
                _, opp_calls = opp_net.call_scores(X, opp_node, lmask)
            else:
                _, opp_calls = opp_net.call_scores(X, lmask)

            calls = torch.where(cand_turn, cand_calls, opp_calls)

            if record_stats:
                if cand_tree.num_nodes > 0:
                    active_node_mask[cand_turn, cand_node[cand_turn]] = True
                if cand_tree.num_rules > 0:
                    win_prio = torch.where(
                        has_match,
                        cand_tree.rule_prio[best_r],
                        torch.full((B,), -1e9, dtype=torch.float32, device=dev),
                    )
                    could_matter = valid_pos & (cand_tree.rule_prio[None, :] >= win_prio[:, None])
                    active_rule_mask.logical_or_(cand_turn[:, None] & could_matter)
                    turn_win_rule.append(best_r.detach())
                    turn_had_tree_rule.append((cand_turn & has_match).detach())

                    if t >= 2:
                        both = turn_had_tree_rule[t - 2] & turn_had_tree_rule[t]
                        if bool(both.any().item()):
                            b_idx_v = torch.where(both)[0]
                            r1_v = turn_win_rule[t - 2][b_idx_v].cpu().tolist()
                            r2_v = turn_win_rule[t][b_idx_v].cpu().tolist()
                            for bi, r1_i, r2_i in zip(b_idx_v.cpu().tolist(), r1_v, r2_v):
                                pair_lists[(r1_i, r2_i)].append(bi)

            active = ~env.done
            cand_node = torch.where(active, cand_tree.step_nodes(cand_node, calls), cand_node)
            if opp_is_tree and opp_node is not None:
                opp_node = torch.where(active, opp_net.step_nodes(opp_node, calls), opp_node)
            env.step(calls)

        return env.terminal_ns_scores()

    s1 = _run_table(cand_is_ns=True)
    s2 = _run_table(cand_is_ns=False)
    imps = ga.points_to_imps_tensor(s1 - s2).to(torch.float32)

    out: Dict[str, Any] = {"imps": imps, "s1": s1, "s2": s2}
    if record_stats:
        pair_boards = {
            k: torch.tensor(sorted(set(v)), dtype=torch.long, device=dev)
            for k, v in pair_lists.items()
            if len(set(v)) >= 2
        }
        out["active_node_mask"] = active_node_mask
        out["active_rule_mask"] = active_rule_mask
        out["pair_boards"] = pair_boards
    return out


def eval_tree_on_boards(
    bundle: ga.DealBundle,
    cand_tree: TensorTreeDecisionNet,
    opp_net: Union[TensorTreeDecisionNet, ga.TensorDecisionNet],
    board_idx: torch.Tensor,
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Play `cand_tree` vs `opp_net` only on `board_idx` subset."""
    sub = ga.DealBundle(
        bundle.hand_features[board_idx],
        bundle.dealers[board_idx],
        bundle.vulns[board_idx],
        bundle.dd_tricks[board_idx],
        bundle.suit_lengths[board_idx],
        bundle.suit_has_king[board_idx],
        bundle.suit_has_queen[board_idx],
        bundle.suit_stopper_q[board_idx],
        bundle.ace_counts[board_idx],
        bundle.suit_intermediates[board_idx],
        bundle.sd_trick_probs[board_idx] if bundle.sd_trick_probs is not None else None,
        bundle.eval_sd_weight,
    )
    res = play_tree_match_gpu(sub, cand_tree, opp_net, record_stats=False)
    return res["s1"], res["s2"], res["imps"]
