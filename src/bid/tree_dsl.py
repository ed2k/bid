"""Explainable Auction-Prefix Tree DSL (`TreeDSL`).

Represents bridge bidding as an explicit, human-readable prefix tree (or DAG via
`ON <CALL>: GOTO <node>`) where each node holds local `RULE` statements
evaluated under exact `(-priority, str(call))` semantics with optional negative
vetoes (`NOT IF ... -> <CALL>`) and an optional flat `DecisionNet` fallback for
uncovered or deep competitive sequences.

Grammar (`.tdsl`)::

    SYSTEM <name>
    FALLBACK <path/to/fallback.dsl>

    NODE root:
      RULE OPEN_2C: PRIORITY 100 IF hcp >= 22 -> 2C
      ON PASS: GOTO root
      ON 1NT:
        ON PASS:
          RULE NT_TEXAS_S: PRIORITY 90 IF spade_len >= 6, hcp >= 9 -> 4H
          ON 2C:
            ON PASS:
              RULE NT_STAY_2H: PRIORITY 80 IF heart_len >= 4 -> 2H
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from bid.decision_net import DecisionNet, DecisionNetRule, RuleCondition
from bid.eval_vs_dds import _split_conditions, load_decision_net_dsl, parse_call, parse_condition
from bid.features import BridgeFeatures
from bid.models import (
    Call,
    CallType,
    Hand,
    Seat,
    auction_legality_flags,
    is_call_legal,
)
from bid.scoring import Vulnerability

FALLBACK_NODE_NAME = "__fallback__"
_RULE_HEADER_RE = re.compile(r"^RULE\s+(\S+?)\s*:\s*(.+)$")
_CALL_NAMES: Tuple[str, ...] = (
    ("PASS",)
    + tuple(f"{lvl}{st}" for lvl in range(1, 8) for st in ("C", "D", "H", "S", "NT"))
    + ("X", "XX")
)
_CALL_TO_IDX: Dict[str, int] = {name: i for i, name in enumerate(_CALL_NAMES)}


def _repo_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def resolve_fallback_path(fallback_path: str, base_dir: Optional[str] = None) -> str:
    """Resolve a relative `FALLBACK` path cleanly against `base_dir` or repo root."""
    if os.path.isabs(fallback_path) and os.path.exists(fallback_path):
        return fallback_path
    if os.path.exists(fallback_path):
        return os.path.abspath(fallback_path)
    if base_dir is not None:
        cand = os.path.join(base_dir, fallback_path)
        if os.path.exists(cand):
            return os.path.abspath(cand)
    repo_cand = os.path.join(_repo_root(), fallback_path)
    if os.path.exists(repo_cand):
        return os.path.abspath(repo_cand)
    return fallback_path


def resolve_import_path(import_name: str, base_dir: Optional[str] = None) -> str:
    """Resolve an ``IMPORT <system>`` directive to a ``.tdsl`` file path."""
    key = import_name.strip().lower()
    candidates: List[str] = [f"{import_name}.tdsl"]
    if key != import_name:
        candidates.append(f"{key}.tdsl")
    if key == "brill_minus":
        candidates.append("brill_jps_diff.tdsl")
    search_dirs: List[str] = []
    if base_dir is not None:
        search_dirs.append(base_dir)
    search_dirs.append(os.path.join(_repo_root(), "system"))
    for d in search_dirs:
        for fname in candidates:
            cand = os.path.join(d, fname)
            if os.path.exists(cand):
                return os.path.abspath(cand)
    return os.path.join(search_dirs[0], candidates[0])


def _format_value(val: Any) -> str:
    if isinstance(val, list):
        return "[" + ", ".join(_format_value(v) for v in val) + "]"
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, str):
        # Always quote strings: unquoted numeric-looking strings like '5332'
        # would be parsed back as ints and silently change rule semantics.
        return "'%s'" % val.replace("'", "\\'")
    return str(val)


def _matches_public_auction_len(rule: TreeRule, auction_len: int) -> bool:
    """Return False if any ``auction_len`` guard on ``rule`` fails at ``auction_len``."""
    for cond in rule.conditions:
        if cond.key == "auction_len" and not cond.evaluate({"auction_len": int(auction_len)}):
            return False
    return True


@dataclass
class TreeRule:
    """Single rule anchored at a specific `TreeNode`."""

    rule_id: str
    call: Call
    conditions: List[RuleCondition] = field(default_factory=list)
    priority: int = 10
    is_negative: bool = False
    description: str = ""

    def matches(self, features: Dict[str, Any]) -> bool:
        return all(c.evaluate(features) for c in self.conditions)

    def clone(self) -> "TreeRule":
        return TreeRule(
            rule_id=self.rule_id,
            call=self.call,
            conditions=[RuleCondition(c.key, c.op, copy.deepcopy(c.value)) for c in self.conditions],
            priority=int(self.priority),
            is_negative=bool(self.is_negative),
            description=self.description,
        )

    def to_line(self) -> str:
        parts = [f"RULE {self.rule_id}:"]
        if int(self.priority) != 10:
            parts.append(f"PRIORITY {int(self.priority)}")
        if self.is_negative:
            parts.append("NOT")
        if self.conditions:
            cond_str = ", ".join(f"{c.key} {c.op} {_format_value(c.value)}" for c in self.conditions)
            parts.append(f"IF {cond_str}")
        else:
            parts.append("IF TRUE")
        parts.append(f"-> {self.call}")
        return " ".join(parts)


@dataclass
class TreeNode:
    """Auction prefix node holding local rules and call-indexed child transitions."""

    name: str
    rules: List[TreeRule] = field(default_factory=list)
    transitions: Dict[str, str] = field(default_factory=dict)  # str(call) -> target_node_name
    is_named: bool = True

    def clone(self) -> "TreeNode":
        return TreeNode(
            name=self.name,
            rules=[r.clone() for r in self.rules],
            transitions=dict(self.transitions),
            is_named=bool(self.is_named),
        )


@dataclass
class TreeBidExplanation:
    """Explainable decision record for `TreeDSL.choose_call`."""

    call: Call
    call_str: str
    node_name: str
    path_tokens: List[str]
    source: str  # "tree_rule" | "tree_default_pass" | "dsl_fallback"
    rule_id: str
    conditions: List[str] = field(default_factory=list)
    priority: int = 0
    vetoed_calls: List[str] = field(default_factory=list)

    def to_trace(self) -> str:
        path_str = " -> ".join(self.path_tokens) if self.path_tokens else "<opening>"
        conds = ", ".join(self.conditions) if self.conditions else "TRUE"
        lines = [
            f"TREE PATH [{self.node_name}]: {path_str}",
            f"DECISION [{self.source}] RULE {self.rule_id} (prio={self.priority}) -> BID {self.call_str}",
            f"IF {conds}",
        ]
        if self.vetoed_calls:
            lines.append(f"VETOED: {', '.join(self.vetoed_calls)}")
        return "\n".join(lines)


class TreeDSL:
    """Explainable prefix-tree bidding system compilable to `TensorTreeDecisionNet`."""

    def __init__(
        self,
        name: str = "tree_dsl",
        nodes: Optional[Dict[str, TreeNode]] = None,
        root_name: str = "root",
        fallback_path: Optional[str] = None,
        fallback_net: Optional[DecisionNet] = None,
        imports: Optional[List[str]] = None,
        imported_trees: Optional[Dict[str, "TreeDSL"]] = None,
    ):
        self.name = name
        self.root_name = root_name
        self.nodes: Dict[str, TreeNode] = nodes if nodes is not None else {root_name: TreeNode(root_name)}
        self.fallback_path = fallback_path
        self.fallback_net = fallback_net
        self.imports: List[str] = list(imports) if imports is not None else []
        self.imported_trees: Dict[str, "TreeDSL"] = (
            dict(imported_trees) if imported_trees is not None else {}
        )
        self.last_explanation: Optional[TreeBidExplanation] = None

    def clone(self) -> "TreeDSL":
        return TreeDSL(
            name=self.name,
            nodes={k: v.clone() for k, v in self.nodes.items()},
            root_name=self.root_name,
            fallback_path=self.fallback_path,
            fallback_net=self.fallback_net,
            imports=list(self.imports),
            imported_trees=dict(self.imported_trees),
        )

    def node_names_in_order(self) -> List[str]:
        """Return deterministic node ordering starting with `root_name`."""
        names = [self.root_name] if self.root_name in self.nodes else []
        for k in self.nodes:
            if k not in names and k != FALLBACK_NODE_NAME:
                names.append(k)
        return names

    def _resolve_transition(
        self,
        current_tree: "TreeDSL",
        target: Optional[str],
    ) -> Optional[Tuple["TreeDSL", str]]:
        """Resolve local or cross-system ``<system>::<node>`` transition target."""
        if not target or target == FALLBACK_NODE_NAME:
            return None
        if "::" in target:
            ref_sys, ref_node = target.split("::", 1)
            ref_key = ref_sys.strip().lower()
            ref_name = ref_node.strip()
            next_tree = current_tree.imported_trees.get(ref_key) or self.imported_trees.get(ref_key)
            if next_tree is not None and ref_name in next_tree.nodes:
                return next_tree, ref_name
            return None
        if target in current_tree.nodes:
            return current_tree, target
        return None

    def trace_node_resolved(
        self,
        history: Sequence[Call],
    ) -> Tuple[Optional["TreeDSL"], str, List[str]]:
        """Walk ``history`` supporting ``IMPORT`` cross-system transitions."""
        cur_tree: Optional[TreeDSL] = self
        cur = self.root_name
        path: List[str] = []
        for call in history:
            tok = str(call)
            path.append(tok)
            if cur_tree is None or cur == FALLBACK_NODE_NAME:
                cur = FALLBACK_NODE_NAME
                cur_tree = None
                continue
            node = cur_tree.nodes.get(cur)
            if node is None:
                cur = FALLBACK_NODE_NAME
                cur_tree = None
                continue
            resolved = self._resolve_transition(cur_tree, node.transitions.get(tok))
            if resolved is None:
                resolved = self._resolve_transition(cur_tree, node.transitions.get("*"))
            if resolved is None:
                cur = FALLBACK_NODE_NAME
                cur_tree = None
            else:
                cur_tree, cur = resolved
        return cur_tree, cur, path

    def trace_node(self, history: Sequence[Call]) -> Tuple[str, List[str]]:
        """Walk `history` from `root_name` and return `(current_node_name, path_tokens)`."""
        owner, local_name, path = self.trace_node_resolved(history)
        if owner is not None and owner is not self and local_name != FALLBACK_NODE_NAME:
            return f"{owner.name}::{local_name}", path
        return local_name, path

    @staticmethod
    def _eval_rule_list(
        rules: Sequence[Any],
        feats: Dict[str, Any],
        last_bid: Optional[Call],
        x_ok: bool,
        xx_ok: bool,
    ) -> Tuple[List[Tuple[int, Any]], Dict[str, str], List[Any], List[Tuple[str, str, str]]]:
        """Evaluate positive & negative rules with exact `(-priority, str(call))` ordering.

        Returns `(winners_sorted, vetoed_map, all_matched, vetoed_traces)`.
        `winners_sorted` contains `(rule_idx, rule_obj)` deduplicated per call (highest priority).
        """
        vetoed_map: Dict[str, str] = {}
        all_matched: List[Any] = []
        matched_pos: List[Tuple[int, Any]] = []

        for idx, r in enumerate(rules):
            if r.matches(feats):
                all_matched.append(r)
                if r.is_negative:
                    vetoed_map.setdefault(str(r.call), r.rule_id)
                else:
                    matched_pos.append((idx, r))

        best_per_call: Dict[str, Tuple[int, Any]] = {}
        vetoed_legal: List[Tuple[str, str, str, int]] = []
        for idx, r in matched_pos:
            c_str = str(r.call)
            if not is_call_legal(r.call, last_bid, x_ok, xx_ok):
                continue
            if c_str in vetoed_map:
                vetoed_legal.append((r.rule_id, c_str, vetoed_map[c_str], int(r.priority)))
                continue
            prev = best_per_call.get(c_str)
            if prev is None or int(r.priority) > int(prev[1].priority):
                best_per_call[c_str] = (idx, r)

        winners = sorted(
            best_per_call.values(),
            key=lambda item: (-int(item[1].priority), str(item[1].call)),
        )
        win_prio = int(winners[0][1].priority) if winners else None
        vetoed_traces = [
            (rid, c_str, neg_id)
            for rid, c_str, neg_id, r_prio in vetoed_legal
            if win_prio is None or r_prio > win_prio
        ]
        return winners, vetoed_map, all_matched, vetoed_traces

    def _eval_position(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
    ) -> Dict[str, Any]:
        """Shared evaluation returning node trace, features, winners, and source metadata."""
        hist_list = list(history)
        feats = BridgeFeatures.extract_all(hand, hist_list, my_seat, dealer, vuln)
        last_bid, x_ok, xx_ok = auction_legality_flags(hist_list, my_seat, dealer)
        owner, local_name, path_tokens = self.trace_node_resolved(hist_list)
        node_name = (
            f"{owner.name}::{local_name}"
            if (owner is not None and owner is not self and local_name != FALLBACK_NODE_NAME)
            else local_name
        )
        node = (
            owner.nodes.get(local_name)
            if (owner is not None and local_name != FALLBACK_NODE_NAME)
            else None
        )

        if node is not None and node.rules:
            winners, vetoed_map, matched, vetoed_traces = self._eval_rule_list(
                node.rules, feats, last_bid, x_ok, xx_ok
            )
            if winners:
                return {
                    "feats": feats,
                    "node_name": node_name,
                    "path_tokens": path_tokens,
                    "source": "tree_rule",
                    "winners": winners,
                    "vetoed_map": vetoed_map,
                    "matched": matched,
                    "vetoed_traces": vetoed_traces,
                }

        if self.fallback_net is not None:
            fb_winners, fb_vetoed, fb_matched, fb_vtraces = self._eval_rule_list(
                self.fallback_net.rules, feats, last_bid, x_ok, xx_ok
            )
            return {
                "feats": feats,
                "node_name": node_name,
                "path_tokens": path_tokens,
                "source": "dsl_fallback",
                "winners": fb_winners,
                "vetoed_map": fb_vetoed,
                "matched": fb_matched,
                "vetoed_traces": fb_vtraces,
            }

        return {
            "feats": feats,
            "node_name": node_name,
            "path_tokens": path_tokens,
            "source": "tree_default_pass",
            "winners": [],
            "vetoed_map": {},
            "matched": [],
            "vetoed_traces": [],
        }

    def choose_call(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> Tuple[Call, TreeBidExplanation]:
        """Select a call and emit an explainable `TreeBidExplanation`."""
        ev = self._eval_position(hand, history, my_seat, dealer, vuln)
        winners = ev["winners"]
        if winners:
            _, best_rule = winners[0]
            conds = [f"{c.key} {c.op} {_format_value(c.value)}" for c in best_rule.conditions]
            exp = TreeBidExplanation(
                call=best_rule.call,
                call_str=str(best_rule.call),
                node_name=ev["node_name"],
                path_tokens=ev["path_tokens"],
                source=ev["source"],
                rule_id=best_rule.rule_id,
                conditions=conds,
                priority=int(best_rule.priority),
                vetoed_calls=sorted(ev["vetoed_map"].keys()),
            )
            self.last_explanation = exp
            return best_rule.call, exp

        p_call = Call(CallType.PASS)
        src = "dsl_fallback" if ev["source"] == "dsl_fallback" else "tree_default_pass"
        rid = "FB_DEFAULT_PASS" if src == "dsl_fallback" else "TREE_DEFAULT_PASS"
        exp = TreeBidExplanation(
            call=p_call,
            call_str="PASS",
            node_name=ev["node_name"],
            path_tokens=ev["path_tokens"],
            source=src,
            rule_id=rid,
            priority=0,
            vetoed_calls=sorted(ev["vetoed_map"].keys()),
        )
        self.last_explanation = exp
        return p_call, exp

    def actions(
        self,
        hand: Hand,
        history: List[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> List[Call]:
        """Return priority-ordered candidate calls matching `DecisionNet.actions`."""
        ev = self._eval_position(hand, history, my_seat, dealer, vuln)
        winners = ev["winners"]
        if winners:
            return [r.call for _, r in winners]
        return [Call(CallType.PASS)]

    def matched_rules(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> List[Any]:
        """Return matched rules for the active tree node (or fallback DSL if needed)."""
        ev = self._eval_position(hand, history, my_seat, dealer, vuln)
        return list(ev["matched"])

    def explain_hand(
        self,
        hand: Hand,
        history: Sequence[Call],
        seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> Any:
        """Return `BidExplanation` compatible with `DiffDSLNet.explain_hand`."""
        from bid.diff_dsl_net import AtomTrace, BidExplanation

        ev = self._eval_position(hand, history, seat, dealer, vuln)
        feats = ev["feats"]
        winners = ev["winners"]
        p_hcp = float(feats.get("partner_hcp_min", 0))
        if not winners:
            return BidExplanation(
                call_idx=0,
                call_str="PASS",
                rule_idx=None,
                rule_id="FALLBACK_PASS",
                priority=0.0,
                conditions=[],
                vetoed_rules=list(ev["vetoed_traces"]),
                partner_hcp_est=p_hcp,
            )

        win_idx, best_rule = winners[0]
        c_str = str(best_rule.call)
        c_idx = _CALL_TO_IDX.get(c_str, 0)
        cond_traces = [
            AtomTrace(
                atom_idx=i,
                feature=c.key,
                op=c.op,
                threshold=c.value,
                actual_value=feats.get(c.key),
                satisfied=bool(c.evaluate(feats)),
            )
            for i, c in enumerate(best_rule.conditions)
        ]
        return BidExplanation(
            call_idx=c_idx,
            call_str=c_str,
            rule_idx=int(win_idx),
            rule_id=best_rule.rule_id,
            priority=float(best_rule.priority),
            conditions=cond_traces,
            vetoed_rules=list(ev["vetoed_traces"]),
            partner_hcp_est=p_hcp,
        )

    def bid_with_explanation(
        self,
        hand: Hand,
        history: Sequence[Call],
        seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> Any:
        """Return `BidResultWithExplanation` compatible with `DecisionNet` / `DiffDSLNet`."""
        from bid.bid_result import BidResultWithExplanation

        return BidResultWithExplanation.from_explanation(
            self.explain_hand(hand, history, seat, dealer, vuln)
        )

    def describe_call_at_history(
        self,
        history: Sequence[Call | str],
        raw_call: Call | str,
    ) -> Optional[Any]:
        """Synthesize a Brill-compatible disclosure for ``raw_call`` at ``history`` from the TDSL tree."""
        from bid.bid_result import (
            BidResultWithExplanation,
            format_brill_explanation_conds,
            format_brill_requires,
        )

        hist_calls: List[Call] = [
            c if isinstance(c, Call) else parse_call(str(c)) for c in history
        ]
        try:
            call_obj = raw_call if isinstance(raw_call, Call) else parse_call(str(raw_call))
        except Exception:
            return None
        call_tok = str(call_obj)

        owner, local_name, path_tokens = self.trace_node_resolved(hist_calls)
        if owner is None or local_name == FALLBACK_NODE_NAME:
            return None
        node = owner.nodes.get(local_name)
        if node is None or not node.rules:
            return None
        node_name = (
            f"{owner.name}::{local_name}" if owner is not self else local_name
        )

        auction_len = len(hist_calls)
        matching = [
            r
            for r in node.rules
            if not r.is_negative
            and str(r.call) == call_tok
            and _matches_public_auction_len(r, auction_len)
        ]
        if not matching:
            return None

        matching.sort(key=lambda r: -int(r.priority))
        unconditional = [r for r in matching if len(r.conditions) == 0]
        top_rule = unconditional[0] if unconditional else matching[0]

        cond_strs = [
            f"{c.key} {c.op} {_format_value(c.value)}"
            for c in top_rule.conditions
            if c.key not in ("auction_len", "ace_topology")
        ]
        requires = format_brill_requires(cond_strs)
        exp_conds = format_brill_explanation_conds(cond_strs)
        conv_means, conv_alert = _infer_tdsl_conventional_meta(
            node_name, top_rule.rule_id, call_tok
        )
        means = top_rule.description or conv_means or top_rule.rule_id
        explanation = f"{means} :: {exp_conds}" if exp_conds else means
        alert = conv_alert
        return BidResultWithExplanation(
            bid=call_tok,
            alert=alert,
            means=means,
            requires=requires,
            explanation=explanation,
            rule_set=node_name,
            rule_id=top_rule.rule_id,
            priority=float(top_rule.priority),
            fallback=False,
            raw={
                "node_name": node_name,
                "path_tokens": list(path_tokens),
                "conditions": cond_strs,
                "source": "tdsl_annotator",
            },
        )

    def annotate_auction(
        self,
        calls: Sequence[Call | str],
        existing: Optional[Sequence[Optional[Any]]] = None,
        *,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
        fallback_explain: bool = True,
    ) -> List[Optional[Any]]:
        """Annotate every call in ``calls`` using public TDSL rules (with optional fallback disclosures)."""
        from bid.bid_result import explain_fallback_bid

        annotated: List[Optional[Any]] = []
        hist_calls: List[Call] = []
        for idx, raw_call in enumerate(calls):
            call_obj = raw_call if isinstance(raw_call, Call) else parse_call(str(raw_call))
            prev = existing[idx] if (existing is not None and idx < len(existing)) else None
            has_explicit = False
            if prev is not None:
                if isinstance(prev, dict):
                    has_explicit = bool(prev.get("requires") or prev.get("explanation"))
                else:
                    has_explicit = bool(
                        getattr(prev, "requires", "") or getattr(prev, "explanation", "")
                    )
            if has_explicit:
                annotated.append(prev)
            else:
                desc = self.describe_call_at_history(hist_calls, call_obj)
                if desc is None and fallback_explain:
                    seat = Seat((dealer.value + idx) % 4)
                    desc = explain_fallback_bid(call_obj, hist_calls, seat, dealer=dealer, vuln=vuln)
                annotated.append(desc if desc is not None else prev)
            hist_calls.append(call_obj)
        return annotated

    def best_call(
        self,
        hand: Hand,
        history: List[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> Call:
        call, _ = self.choose_call(hand, history, my_seat, dealer, vuln)
        return call

    def get_bid(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
    ) -> Call:
        call, _ = self.choose_call(hand, history, my_seat, dealer, vuln)
        return call

    def to_tdsl_str(self) -> str:
        """Serialize the `TreeDSL` cleanly into canonical human-readable `.tdsl` text."""
        lines: List[str] = [f"SYSTEM {self.name}"]
        for imp in self.imports:
            lines.append(f"IMPORT {imp}")
        if self.fallback_path:
            lines.append(f"FALLBACK {self.fallback_path}")
        lines.append("")

        top_named: Set[str] = {n.name for n in self.nodes.values() if n.is_named}
        emitted: Set[str] = set()

        def _emit_node_body(node: TreeNode, indent_str: str) -> None:
            for r in node.rules:
                lines.append(f"{indent_str}{r.to_line()}")
            for call_tok, target_name in node.transitions.items():
                target = self.nodes.get(target_name)
                is_inline_child = (
                    target is not None
                    and (not target.is_named)
                    and (target_name not in emitted)
                    and target_name == f"{node.name}/{call_tok}"
                )
                if is_inline_child and target is not None:
                    emitted.add(target_name)
                    lines.append(f"{indent_str}ON {call_tok}:")
                    _emit_node_body(target, indent_str + "  ")
                else:
                    lines.append(f"{indent_str}ON {call_tok}: GOTO {target_name}")

        ordered_top = [self.root_name] if self.root_name in top_named else []
        for n_name in self.nodes:
            if n_name in top_named and n_name not in ordered_top:
                ordered_top.append(n_name)
        # Include any non-root reachable anonymous nodes not inlined
        for n_name in self.nodes:
            if n_name not in ordered_top:
                is_child_inlined = any(
                    not self.nodes[n_name].is_named and n_name == f"{p_name}/{tok}"
                    for p_name, p_node in self.nodes.items()
                    for tok, tgt in p_node.transitions.items()
                    if tgt == n_name
                )
                if not is_child_inlined:
                    ordered_top.append(n_name)

        for n_name in ordered_top:
            if n_name in emitted:
                continue
            emitted.add(n_name)
            lines.append(f"NODE {n_name}:")
            _emit_node_body(self.nodes[n_name], "  ")
            lines.append("")

        return "\n".join(lines).rstrip() + "\n"


def _parse_rule_line(line: str) -> TreeRule:
    m = _RULE_HEADER_RE.match(line)
    if not m:
        raise ValueError(f"Malformed RULE line: {line!r}")
    rule_id, rest = m.group(1), m.group(2).strip()
    if "->" not in rest:
        raise ValueError(f"RULE line missing '-> <CALL>': {line!r}")
    lhs, call_tok = rest.rsplit("->", 1)
    call_obj = parse_call(call_tok.strip())
    lhs = lhs.strip()

    priority = 10
    prio_m = re.match(r"^PRIORITY\s+(-?\d+)\b\s*(.*)$", lhs)
    if prio_m:
        priority = int(prio_m.group(1))
        lhs = prio_m.group(2).strip()

    is_negative = False
    if lhs == "NOT" or lhs.startswith("NOT "):
        is_negative = True
        lhs = lhs[3:].strip()

    conditions: List[RuleCondition] = []
    if lhs.startswith("IF "):
        cond_str = lhs[3:].strip()
        if cond_str and cond_str.upper() != "TRUE":
            conditions = [parse_condition(c) for c in _split_conditions(cond_str)]
    elif lhs:
        raise ValueError(f"Unexpected clause {lhs!r} in RULE line: {line!r}")

    return TreeRule(
        rule_id=rule_id,
        call=call_obj,
        conditions=conditions,
        priority=priority,
        is_negative=is_negative,
    )


def parse_tree_dsl(
    text: str,
    base_dir: Optional[str] = None,
    load_fallback: bool = True,
    load_imports: bool = True,
    _loading_stack: Optional[Set[str]] = None,
) -> TreeDSL:
    """Parse `.tdsl` source text into a `TreeDSL` instance."""
    system_name = "tree_dsl"
    fallback_path: Optional[str] = None
    imports: List[str] = []
    nodes: Dict[str, TreeNode] = {}
    root_name = "root"

    # Stack of (indent_level, TreeNode)
    stack: List[Tuple[int, TreeNode]] = []

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" \t"))
        if "\t" in raw_line[:indent]:
            raise ValueError(f"Line {lineno}: tabs not supported in indentation; use spaces.")

        while stack and indent <= stack[-1][0]:
            stack.pop()

        if not stack:
            if stripped.startswith("SYSTEM "):
                system_name = stripped.split("SYSTEM ", 1)[1].strip()
                continue
            if stripped.startswith("FALLBACK "):
                fallback_path = stripped.split("FALLBACK ", 1)[1].strip()
                continue
            if stripped.startswith("IMPORT "):
                raw_imp = stripped.split("IMPORT ", 1)[1].strip()
                imp_key = raw_imp.lower()
                if not raw_imp:
                    raise ValueError(f"Line {lineno}: empty IMPORT directive.")
                if imp_key not in imports:
                    imports.append(imp_key)
                continue
            m_node = re.match(r"^NODE\s+(\S+):$", stripped)
            if m_node:
                n_name = m_node.group(1)
                if n_name == FALLBACK_NODE_NAME:
                    raise ValueError(f"Line {lineno}: {FALLBACK_NODE_NAME!r} is reserved.")
                node = nodes.get(n_name)
                if node is None:
                    node = TreeNode(name=n_name, is_named=True)
                    nodes[n_name] = node
                stack.append((indent, node))
                continue
            raise ValueError(f"Line {lineno}: unexpected top-level directive {stripped!r}")

        parent = stack[-1][1]
        if stripped.startswith("RULE "):
            parent.rules.append(_parse_rule_line(stripped))
            continue

        m_goto = re.match(r"^ON\s+([^:]+):\s*GOTO\s+(\S+)$", stripped)
        if m_goto:
            raw_tok = m_goto.group(1).strip()
            call_tok = "*" if raw_tok == "*" else str(parse_call(raw_tok))
            target_name = m_goto.group(2).strip()
            parent.transitions[call_tok] = target_name
            continue

        m_on = re.match(r"^ON\s+([^:]+):$", stripped)
        if m_on:
            raw_tok = m_on.group(1).strip()
            if raw_tok == "*":
                raise ValueError(f"Line {lineno}: ON * requires GOTO <node>")
            call_tok = str(parse_call(raw_tok))
            child_name = f"{parent.name}/{call_tok}"
            if child_name in nodes:
                raise ValueError(f"Line {lineno}: duplicate child branch {child_name!r}")
            child = TreeNode(name=child_name, is_named=False)
            nodes[child_name] = child
            parent.transitions[call_tok] = child_name
            stack.append((indent, child))
            continue

        raise ValueError(f"Line {lineno}: unrecognized tree statement {stripped!r}")

    if root_name not in nodes:
        if nodes:
            root_name = next(iter(nodes))
        else:
            nodes[root_name] = TreeNode(root_name, is_named=True)

    # Validate GOTO targets
    for n_name, node in nodes.items():
        for call_tok, tgt in node.transitions.items():
            if tgt == FALLBACK_NODE_NAME:
                continue
            if "::" in tgt:
                ref_sys, ref_node = tgt.split("::", 1)
                ref_key = ref_sys.strip().lower()
                ref_name = ref_node.strip()
                if not ref_key or not ref_name:
                    raise ValueError(
                        f"Node {n_name!r} transition ON {call_tok} has malformed cross-system target {tgt!r}"
                    )
                if ref_key not in imports:
                    raise ValueError(
                        f"Node {n_name!r} transition ON {call_tok} targets {tgt!r} without 'IMPORT {ref_key}'"
                    )
                continue
            if tgt not in nodes:
                raise ValueError(f"Node {n_name!r} transition ON {call_tok} points to unknown node {tgt!r}")

    imported_trees: Dict[str, TreeDSL] = {}
    if load_imports and imports:
        stack = set(_loading_stack) if _loading_stack is not None else set()
        stack.add(system_name.lower())
        for imp_key in imports:
            if imp_key in stack:
                raise ValueError(f"Circular TDSL IMPORT detected involving {imp_key!r}")
            imp_path = resolve_import_path(imp_key, base_dir=base_dir)
            if not os.path.exists(imp_path):
                raise FileNotFoundError(
                    f"IMPORT TDSL file not found: {imp_key!r} (resolved {imp_path!r})"
                )
            with open(imp_path, "r") as fh:
                imp_text = fh.read()
            imported_trees[imp_key] = parse_tree_dsl(
                imp_text,
                base_dir=os.path.dirname(os.path.abspath(imp_path)),
                load_fallback=load_fallback,
                load_imports=True,
                _loading_stack=stack,
            )
        for n_name, node in nodes.items():
            for call_tok, tgt in node.transitions.items():
                if "::" not in tgt:
                    continue
                ref_sys, ref_node = tgt.split("::", 1)
                ref_key = ref_sys.strip().lower()
                ref_name = ref_node.strip()
                ref_tree = imported_trees.get(ref_key)
                if ref_tree is not None and ref_name not in ref_tree.nodes:
                    raise ValueError(
                        f"Node {n_name!r} transition ON {call_tok} targets unknown node {ref_name!r} in imported system {ref_key!r}"
                    )

    fallback_net: Optional[DecisionNet] = None
    if load_fallback and fallback_path:
        resolved = resolve_fallback_path(fallback_path, base_dir=base_dir)
        if not os.path.exists(resolved):
            raise FileNotFoundError(f"FALLBACK DSL file not found: {fallback_path!r} (resolved {resolved!r})")
        fallback_net = load_decision_net_dsl(resolved)

    return TreeDSL(
        name=system_name,
        nodes=nodes,
        root_name=root_name,
        fallback_path=fallback_path,
        fallback_net=fallback_net,
        imports=imports,
        imported_trees=imported_trees,
    )


def load_tree_dsl(path: str, load_fallback: bool = True) -> TreeDSL:
    """Load and parse a `.tdsl` file from disk."""
    with open(path, "r") as fh:
        text = fh.read()
    tree = parse_tree_dsl(text, base_dir=os.path.dirname(os.path.abspath(path)), load_fallback=load_fallback)
    if tree.name == "tree_dsl":
        tree.name = os.path.splitext(os.path.basename(path))[0]
    return tree


def save_tree_dsl(tree: TreeDSL, path: str) -> None:
    """Serialize `tree` cleanly to `path`."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w") as fh:
        fh.write(tree.to_tdsl_str())


_RKCB_RESP_RE = re.compile(r"^rkcb_[cdhs]_5[cdhs]_")


def _infer_tdsl_conventional_meta(
    node_name: str,
    rule_id: str,
    call_tok: str,
) -> Tuple[Optional[str], bool]:
    """Infer Brill-style conventional ``(means, alert)`` matching ``../bridge/web/tdsl.js``."""
    rid = str(rule_id or "").lower()
    node = str(node_name or "").lower()
    call = str(call_tok or "").upper()

    # Texas Transfers over 1NT / 2NT
    if "_tex_" in rid:
        if call == "4D":
            return "Texas Transfer to Hearts (6+ Hearts)", True
        if call == "4H" and "tex_4h" not in rid:
            return "Texas Transfer to Spades (6+ Spades)", True

    # Unusual vs Unusual cuebids
    if rid in ("c1_u2n_3h_s", "d1_u2n_3h_s") and call == "3H":
        return "Unusual vs Unusual cuebid (5+ Spades, invitational+)", True
    if rid == "c1_u2n_3d_c" and call == "3D":
        return "Unusual vs Unusual cuebid (4+ Clubs, limit+ raise)", True
    if rid == "d1_u2n_3c_d" and call == "3C":
        return "Unusual vs Unusual cuebid (4+ Diamonds, limit+ raise)", True

    # Narrowed Michaels Cuebid (only the cuebid itself, not natural follow-ups)
    if "_mich" in rid and "mich" not in node:
        return "Michaels Cuebid (5-5 two-suiter)", True

    # Unusual 2NT
    if ("unusual" in rid or "u2nt" in rid or "unt" in rid) and call == "2NT":
        return "Unusual 2NT (5-5 two lowest unbid suits)", True

    # Scoped RKCB 1430 / Queen Ask / King Ask disclosures (never alert natural signoffs or PASS)
    if "rkcb" in rid:
        if "5nt_" in rid and call != "PASS":
            return "Specific King response to 5NT", True
        if "qask" in rid and call != "PASS":
            return "RKCB Queen Ask", True
        if "_qa_" in rid and call != "PASS":
            return "RKCB Queen Ask response", True
        if _RKCB_RESP_RE.match(rid):
            if call == "5C":
                return "RKCB 1430 response (1 or 4 keycards)", True
            if call == "5D":
                return "RKCB 1430 response (0 or 3 keycards)", True
            if call == "5H":
                return "RKCB 1430 response (2 keycards without trump Queen)", True
            if call == "5S":
                return "RKCB 1430 response (2 keycards with trump Queen)", True
        if call == "4NT":
            return "RKCB 1430 keycard ask", True
        if call == "5NT":
            return "RKCB 5NT specific King ask", True
        return None, False

    if call == "4NT" and "bw" in rid:
        return "RKCB 1430 keycard ask", True

    rid_upper = rid.upper()
    alert = any(
        k in rid_upper
        for k in (
            "STAY",
            "XFER",
            "TRF",
            "JACOBY",
            "NEGX",
            "SPLINT",
            "C2_WAIT",
            "OPEN_2C",
        )
    )
    return None, alert


def describe_tdsl_call_at_history(
    tree: TreeDSL,
    history: Sequence[Call | str],
    raw_call: Call | str,
) -> Optional[Any]:
    """Module-level wrapper matching ``../bridge/web/tdsl.js#describeTdslCallAtHistory``."""
    return tree.describe_call_at_history(history, raw_call)


def annotate_auction_with_tdsl(
    tree: TreeDSL,
    calls: Sequence[Call | str],
    existing: Optional[Sequence[Optional[Any]]] = None,
    *,
    dealer: Seat = Seat.NORTH,
    vuln: int = Vulnerability.NONE,
    fallback_explain: bool = True,
) -> List[Optional[Any]]:
    """Module-level wrapper matching ``../bridge/web/tdsl.js#annotateAuctionWithTdsl``."""
    return tree.annotate_auction(
        calls,
        existing=existing,
        dealer=dealer,
        vuln=vuln,
        fallback_explain=fallback_explain,
    )
