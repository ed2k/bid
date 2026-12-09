"""A Brill-style result for one bid made by one of our systems.

Mirrors the useful fields of `bid.brill.models.BidResult` so callers can
consume local and remote bids through the same shape:

    bid          -- the call we chose (canonical repo string, e.g. ``1NT``)
    means        -- human-readable summary (rule id + priority)
    requires     -- the DSL conditions that fired, joined with ``and``
    explanation  -- ``"means :: requires"``, the combined Brill-style string
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Dict, List, Optional, Sequence

from bid.models import Call, Rank, Seat, Suit
from bid.scoring import Vulnerability


_REQ_KEY_MAP = (
    ("total_points", "totalpoints"),
    ("is_balanced", "balanced"),
    ("controls", "controls"),
    ("spades", "S"),
    ("hearts", "H"),
    ("diamonds", "D"),
    ("clubs", "C"),
    ("ltc", "losers"),
    ("tp", "totalpoints"),
    ("hcp", "hcp"),
)
_EXP_KEY_MAP = (
    ("total_points", "TP"),
    ("is_balanced", "Balanced"),
    ("controls", "Controls"),
    ("spades", "S"),
    ("hearts", "H"),
    ("diamonds", "D"),
    ("clubs", "C"),
    ("ltc", "Losers"),
    ("tp", "TP"),
    ("hcp", "HCP"),
)
_ALERT_CATEGORIES = frozenset({
    "STAYMAN",
    "STAYMAN_DENY_MAJORS",
    "STAYMAN_SHOW_MAJOR",
    "JACOBY_TRANSFER",
    "MINOR_TRANSFER_OR_SIZE",
    "TEXAS_TRANSFER",
    "JACOBY_2NT",
    "MICHAELS",
    "UNUSUAL_2NT",
    "RKCB_ASK",
    "RKCB_RESP",
    "OPEN_2C_STRONG",
    "RESP_2C_2D_WAITING",
    "JORDAN_2NT",
})
_SUIT_ORDER_NAMES = (
    (3, "spades"),
    (2, "hearts"),
    (1, "diamonds"),
    (0, "clubs"),
)


def _translate_cond(cond: str, key_map: Sequence[tuple[str, str]], exp_mode: bool) -> str:
    s = str(cond).strip()
    if exp_mode:
        s = re.sub(r"\bis_balanced\s*(?:>=|==)\s*(?:1|True)\b", "Balanced", s)
        s = re.sub(r"\bis_balanced\s*(?:<=|<|==)\s*(?:0|False)\b", "NOT Balanced", s)
        s = re.sub(r"\bis_balanced\s*<\s*1\b", "NOT Balanced", s)
        s = re.sub(r"\bbalanced\s*==\s*True\b", "Balanced", s)
        s = re.sub(r"\bbalanced\s*==\s*False\b", "NOT Balanced", s)
    else:
        s = re.sub(r"\bis_balanced\s*(?:>=|==)\s*(?:1|True)\b", "balanced", s)
        s = re.sub(r"\bis_balanced\s*(?:<=|<|==)\s*(?:0|False)\b", "not balanced", s)
        s = re.sub(r"\bis_balanced\s*<\s*1\b", "not balanced", s)
        s = re.sub(r"\bbalanced\s*==\s*True\b", "balanced", s)
        s = re.sub(r"\bbalanced\s*==\s*False\b", "not balanced", s)
    for src, dst in key_map:
        s = re.sub(rf"\b{re.escape(src)}\b", dst, s)
    return s


def format_brill_requires(conds: Sequence[str]) -> str:
    """Format DSL conditions using Brill's ``requires`` expression syntax."""
    parts = [_translate_cond(c, _REQ_KEY_MAP, exp_mode=False) for c in conds if str(c).strip()]
    return " and ".join(parts)


def format_brill_explanation_conds(conds: Sequence[str]) -> str:
    """Format DSL conditions using Brill's human-readable ``explanation`` syntax."""
    parts = [_translate_cond(c, _EXP_KEY_MAP, exp_mode=True) for c in conds if str(c).strip()]
    return ", ".join(parts)


@dataclass
class BidResultWithExplanation:
    bid: str
    alert: bool = False
    means: str = ""
    requires: str = ""
    explanation: str = ""
    rule_set: str = ""
    rule_id: str = ""
    priority: float = 0.0
    fallback: bool = False
    raw: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_explanation(cls, exp: Any) -> "BidResultWithExplanation":
        """Build a result from a `BidExplanation` produced by DiffDSLNet."""
        conds = [c.to_dsl_str() for c in getattr(exp, "conditions", [])]
        requires = format_brill_requires(conds)
        exp_conds = format_brill_explanation_conds(conds)
        fallback = bool(getattr(exp, "is_fallback", False))
        rule_id = str(getattr(exp, "rule_id", "") or "")
        priority = float(getattr(exp, "priority", 0.0) or 0.0)
        means = ("FALLBACK_PASS" if fallback else
                 "%s (priority %g)" % (rule_id, priority))
        explanation = "%s :: %s" % (means, exp_conds) if exp_conds else means
        return cls(
            bid=str(getattr(exp, "call_str", "PASS")),
            alert=False,
            means=means,
            requires=requires,
            explanation=explanation,
            rule_set="",
            rule_id=rule_id,
            priority=priority,
            fallback=fallback,
            raw={
                "conditions": conds,
                "vetoed_rules": list(getattr(exp, "vetoed_rules", [])),
                "partner_hcp_est": getattr(exp, "partner_hcp_est", None),
                "value_est_imps": getattr(exp, "value_est_imps", None),
                "call_idx": getattr(exp, "call_idx", None),
            },
        )

    @classmethod
    def from_tree_explanation(cls, exp: Any) -> "BidResultWithExplanation":
        """Build the same result shape from a `TreeBidExplanation`."""
        conds = [
            c.to_dsl_str() if hasattr(c, "to_dsl_str") else str(c)
            for c in getattr(exp, "conditions", [])
        ]
        requires = format_brill_requires(conds)
        exp_conds = format_brill_explanation_conds(conds)
        fallback = str(getattr(exp, "source", "")) in ("dsl_fallback",
                                                       "tree_default_pass")
        rule_id = str(getattr(exp, "rule_id", "") or "")
        rule_set = str(getattr(exp, "node_name", "") or "")
        priority = float(getattr(exp, "priority", 0.0) or 0.0)
        means = ("FALLBACK_PASS" if fallback else
                 "%s (priority %g)" % (rule_id, priority))
        explanation = "%s :: %s" % (means, exp_conds) if exp_conds else means
        return cls(
            bid=str(getattr(exp, "call_str", "PASS")),
            alert=False,
            means=means,
            requires=requires,
            explanation=explanation,
            rule_set=rule_set,
            rule_id=rule_id,
            priority=priority,
            fallback=fallback,
            raw={"conditions": conds, "node": rule_set,
                 "source": getattr(exp, "source", ""),
                 "path": list(getattr(exp, "path_tokens", [])),
                 "vetoed_calls": list(getattr(exp, "vetoed_calls", []))},
        )

    @classmethod
    def from_auction_meaning(
        cls,
        call: Call | str,
        history: Sequence[Call],
        seat: Seat,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
        *,
        rule_id: str = "",
        rule_set: str = "",
        priority: float = 0.0,
        fallback: bool = False,
        extra_raw: Optional[Dict[str, Any]] = None,
    ) -> "BidResultWithExplanation":
        """Build a Brill-syntax explanation from `AuctionBeliefState` for any bidder."""
        from bid.belief_state import AuctionBeliefState
        from bid.brill.convert import parse_call

        del seat  # call position is derived cleanly from dealer + len(history)
        call_obj = call if isinstance(call, Call) else parse_call(str(call))
        hist_list = list(history)
        state = AuctionBeliefState.from_auction(hist_list + [call_obj], dealer=dealer, vuln=vuln)
        meaning = state.sequence_log[-1] if state.sequence_log else None

        if meaning is None:
            conds: List[str] = []
            means = rule_id or str(call_obj)
            alert = False
            resolved_rs = rule_set or ("Opening Bid" if not hist_list else "")
        else:
            conds = []
            lo_h, hi_h = meaning.hcp_range
            if lo_h > 0:
                conds.append(f"hcp >= {int(lo_h)}")
            if hi_h < 37:
                conds.append(f"hcp <= {int(hi_h)}")
            for su_i, su_name in _SUIT_ORDER_NAMES:
                lo_l, hi_l = meaning.suit_lens.get(su_i, (0, 13))
                if lo_l > 0:
                    conds.append(f"{su_name} >= {int(lo_l)}")
                if hi_l < 13:
                    conds.append(f"{su_name} <= {int(hi_l)}")
            alert = bool(meaning.is_artificial or meaning.category in _ALERT_CATEGORIES)
            means = meaning.summary or meaning.category or str(call_obj)
            resolved_rs = rule_set or ("Opening Bid" if not hist_list else meaning.category)

        requires = format_brill_requires(conds)
        exp_conds = format_brill_explanation_conds(conds)
        explanation = f"{means} :: {exp_conds}" if exp_conds else means
        raw: Dict[str, Any] = {"conditions": conds}
        if meaning is not None:
            raw["category"] = meaning.category
            raw["forcing"] = meaning.forcing
        if extra_raw:
            raw.update(extra_raw)
        return cls(
            bid=str(call_obj),
            alert=alert,
            means=means,
            requires=requires,
            explanation=explanation,
            rule_set=resolved_rs,
            rule_id=rule_id,
            priority=priority,
            fallback=fallback,
            raw=raw,
        )

    def to_brill_dict(self) -> Dict[str, Any]:
        """Return Brill ``GET /bid`` JSON payload shape."""
        from bid.brill.convert import call_str, parse_call

        try:
            brill_bid = call_str(parse_call(self.bid)).replace("NT", "N")
        except Exception:
            brill_bid = str(self.bid)
        return {
            "bid": brill_bid,
            "alert": bool(self.alert),
            "means": self.means,
            "requires": self.requires,
            "explanation": self.explanation,
            "ruleSet": self.rule_set,
        }

    def to_dict(self) -> Dict[str, Any]:
        """JSON-friendly view, parallel to `BidResult.raw` plus our metadata."""
        return {
            "bid": self.bid,
            "alert": bool(self.alert),
            "means": self.means,
            "requires": self.requires,
            "explanation": self.explanation,
            "ruleSet": self.rule_set,
            "rule_id": self.rule_id,
            "priority": self.priority,
            "fallback": self.fallback,
            **self.raw,
        }


# --------------------------------------------------------------------------- #
# Bid Explanation vs. Actual Hand Consistency Verification
# --------------------------------------------------------------------------- #

_CLAUSE_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(>=|<=|!=|==|=|>|<)\s*(-?\d+(?:\.\d+)?|True|False)\s*$",
    re.IGNORECASE,
)


def _strip_outer_parens(expr: str) -> str:
    s = expr.strip()
    while s.startswith("(") and s.endswith(")"):
        depth = 0
        matched = True
        for i, ch in enumerate(s):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i < len(s) - 1:
                    matched = False
                    break
        if matched and depth == 0:
            s = s[1:-1].strip()
        else:
            break
    return s


def _split_top_level_or(expr: str) -> List[str]:
    s = _strip_outer_parens(expr)
    parts: List[str] = []
    depth = 0
    cur: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "(":
            depth += 1
            cur.append(ch)
            i += 1
            continue
        if ch == ")":
            depth = max(0, depth - 1)
            cur.append(ch)
            i += 1
            continue
        if depth == 0:
            if ch == "|":
                parts.append("".join(cur).strip())
                cur = []
                i += 1
                continue
            if (
                s[i : i + 2].lower() == "or"
                and (i == 0 or not (s[i - 1].isalnum() or s[i - 1] == "_"))
                and (i + 2 == n or not (s[i + 2].isalnum() or s[i + 2] == "_"))
            ):
                parts.append("".join(cur).strip())
                cur = []
                i += 2
                continue
        cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return [p for p in parts if p]


def _split_top_level_and(expr: str) -> List[str]:
    s = _strip_outer_parens(expr)
    parts: List[str] = []
    depth = 0
    cur: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "(":
            depth += 1
            cur.append(ch)
            i += 1
            continue
        if ch == ")":
            depth = max(0, depth - 1)
            cur.append(ch)
            i += 1
            continue
        if depth == 0:
            if ch == ",":
                parts.append("".join(cur).strip())
                cur = []
                i += 1
                continue
            if (
                s[i : i + 3].lower() == "and"
                and (i == 0 or not (s[i - 1].isalnum() or s[i - 1] == "_"))
                and (i + 3 == n or not (s[i + 3].isalnum() or s[i + 3] == "_"))
            ):
                parts.append("".join(cur).strip())
                cur = []
                i += 3
                continue
        cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return [p for p in parts if p]


def _hand_feature_map(hand: Any) -> Dict[str, Any]:
    from bid.bridge_tokenizer import compute_ltc

    lens = [hand.length(s) for s in Suit]
    bal = bool(hand.is_balanced)
    ltc = int(compute_ltc(hand))
    hcp = int(hand.hcp)
    tp = int(hand.total_points)
    ctrl = int(hand.controls)
    s_len = int(hand.length(Suit.SPADES))
    h_len = int(hand.length(Suit.HEARTS))
    d_len = int(hand.length(Suit.DIAMONDS))
    c_len = int(hand.length(Suit.CLUBS))
    return {
        "hcp": hcp,
        "totalpoints": tp,
        "total_points": tp,
        "tp": tp,
        "losers": ltc,
        "ltc": ltc,
        "losing_trick_count": ltc,
        "controls": ctrl,
        "s": s_len,
        "spades": s_len,
        "h": h_len,
        "hearts": h_len,
        "d": d_len,
        "diamonds": d_len,
        "c": c_len,
        "clubs": c_len,
        "longest_suit_len": max(lens) if lens else 0,
        "shortest_suit_len": min(lens) if lens else 0,
        "balanced": bal,
        "is_balanced": bal,
    }


def _eval_atomic_clause(clause: str, fmap: Dict[str, Any]) -> Optional[bool]:
    s = _strip_outer_parens(clause)
    if not s:
        return True
    low = s.lower()
    if low in ("balanced", "is_balanced"):
        return bool(fmap["balanced"])
    if low in ("not balanced", "not is_balanced"):
        return not bool(fmap["balanced"])

    m = _CLAUSE_RE.match(s)
    if not m:
        return None  # Unknown macro/predicate -> treat as neutral

    key = m.group(1).lower()
    if key not in fmap:
        return None
    op = m.group(2)
    rhs_raw = m.group(3)
    lhs = fmap[key]
    if rhs_raw.lower() in ("true", "false"):
        rhs: Any = rhs_raw.lower() == "true"
        lhs_cmp: Any = bool(lhs)
    else:
        rhs = float(rhs_raw)
        lhs_cmp = float(int(lhs) if isinstance(lhs, bool) else lhs)

    if op == ">=":
        return lhs_cmp >= rhs
    if op == "<=":
        return lhs_cmp <= rhs
    if op == ">":
        return lhs_cmp > rhs
    if op == "<":
        return lhs_cmp < rhs
    if op in ("==", "="):
        return lhs_cmp == rhs
    if op == "!=":
        return lhs_cmp != rhs
    return None


def _eval_requires_branch(expr: str, fmap: Dict[str, Any]) -> List[str]:
    or_parts = _split_top_level_or(expr)
    if len(or_parts) > 1:
        best_failures: Optional[List[str]] = None
        for branch in or_parts:
            fails = _eval_requires_branch(branch, fmap)
            if not fails:
                return []
            if best_failures is None or len(fails) < len(best_failures):
                best_failures = fails
        return best_failures or []

    failures: List[str] = []
    for clause in _split_top_level_and(expr):
        if len(_split_top_level_or(clause)) > 1:
            failures.extend(_eval_requires_branch(clause, fmap))
            continue
        ok = _eval_atomic_clause(clause, fmap)
        if ok is False:
            failures.append(_strip_outer_parens(clause))
    return failures


def check_requires_against_hand(requires: str, hand: Any) -> List[str]:
    """Return unmet clauses in a Brill ``requires`` expression for ``hand``."""
    if not requires or not str(requires).strip():
        return []
    fmap = _hand_feature_map(hand)
    return _eval_requires_branch(str(requires), fmap)


@dataclass
class BidConsistencyIssue:
    """Single discrepancy between a bid explanation/meaning and known hand cards."""

    call_idx: int
    seat: str
    bid: str
    source: str
    expected: str
    actual: str
    explanation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "call_idx": self.call_idx,
            "seat": self.seat,
            "bid": self.bid,
            "source": self.source,
            "expected": self.expected,
            "actual": self.actual,
            "explanation": self.explanation,
        }


@dataclass
class BidConsistencyReport:
    """Aggregate consistency report over known full-hand seats."""

    checked_seats: List[str] = field(default_factory=list)
    total_calls_checked: int = 0
    consistent_calls: int = 0
    issues: List[BidConsistencyIssue] = field(default_factory=list)

    @property
    def consistency_rate(self) -> float:
        if self.total_calls_checked <= 0:
            return 1.0
        return float(self.consistent_calls) / float(self.total_calls_checked)

    @property
    def is_consistent(self) -> bool:
        return len(self.issues) == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "checked_seats": list(self.checked_seats),
            "total_calls_checked": self.total_calls_checked,
            "consistent_calls": self.consistent_calls,
            "consistency_rate": round(self.consistency_rate, 4),
            "is_consistent": self.is_consistent,
            "issues": [iss.to_dict() for iss in self.issues],
        }


def _full_13_hand(raw_hand: Any) -> Optional[Any]:
    from bid.models import Card, Hand

    if raw_hand is None:
        return None
    cards = list(raw_hand.cards) if hasattr(raw_hand, "cards") else list(raw_hand)
    if len(cards) != 13 or len(set(cards)) != 13:
        return None
    if not all(isinstance(c, Card) for c in cards):
        return None
    return raw_hand if isinstance(raw_hand, Hand) else Hand(cards)


def check_auction_consistency(
    hands_by_seat: Dict[Seat, Any],
    calls: Sequence[Call],
    dealer: Seat = Seat.NORTH,
    vuln: int = Vulnerability.NONE,
    *,
    explanations: Optional[Sequence[Optional[Any]]] = None,
    seats: Optional[Sequence[Seat]] = None,
    hcp_slack: int = 0,
) -> BidConsistencyReport:
    """Verify bid explanations and contextual meanings against known 13-card hands."""
    from bid.belief_state import AuctionBeliefState

    valid_hands: Dict[Seat, Any] = {}
    for s in Seat:
        if s in hands_by_seat:
            fh = _full_13_hand(hands_by_seat[s])
            if fh is not None:
                valid_hands[s] = fh

    target_seats = [
        s for s in (list(seats) if seats is not None else list(Seat)) if s in valid_hands
    ]
    if not target_seats or not calls:
        return BidConsistencyReport(checked_seats=[s.name for s in target_seats])

    state = AuctionBeliefState.from_auction(list(calls), dealer=dealer, vuln=vuln)
    issues: List[BidConsistencyIssue] = []
    total_checked = 0
    consistent_calls = 0

    suit_checks = (
        (int(Suit.SPADES.value), "S"),
        (int(Suit.HEARTS.value), "H"),
        (int(Suit.DIAMONDS.value), "D"),
        (int(Suit.CLUBS.value), "C"),
    )

    for idx, call in enumerate(calls):
        seat = Seat((dealer.value + idx) % 4)
        if seat not in valid_hands or seat not in target_seats:
            continue
        hand = valid_hands[seat]
        total_checked += 1
        call_issues: List[BidConsistencyIssue] = []

        exp_entry = explanations[idx] if (explanations and idx < len(explanations)) else None
        req_str = ""
        exp_str = ""
        if exp_entry is not None:
            if isinstance(exp_entry, dict):
                req_str = str(exp_entry.get("requires", "") or "")
                exp_str = str(exp_entry.get("explanation", "") or "")
            else:
                req_str = str(getattr(exp_entry, "requires", "") or "")
                exp_str = str(getattr(exp_entry, "explanation", "") or "")

        if req_str:
            unmet = check_requires_against_hand(req_str, hand)
            actual_summary = (
                f"HCP={hand.hcp}, S={hand.length(Suit.SPADES)}, "
                f"H={hand.length(Suit.HEARTS)}, D={hand.length(Suit.DIAMONDS)}, "
                f"C={hand.length(Suit.CLUBS)}, bal={hand.is_balanced}"
            )
            for clause in unmet:
                call_issues.append(
                    BidConsistencyIssue(
                        call_idx=idx,
                        seat=seat.name,
                        bid=str(call),
                        source="requires",
                        expected=clause,
                        actual=actual_summary,
                        explanation=exp_str,
                    )
                )

        if idx < len(state.sequence_log):
            meaning = state.sequence_log[idx]
            lo_h, hi_h = meaning.hcp_range
            eff_lo_h = max(0, lo_h - hcp_slack) if lo_h > 0 else 0
            eff_hi_h = min(37, hi_h + hcp_slack) if hi_h < 37 else 37
            hcp = int(hand.hcp)
            if hcp < eff_lo_h or hcp > eff_hi_h:
                call_issues.append(
                    BidConsistencyIssue(
                        call_idx=idx,
                        seat=seat.name,
                        bid=str(call),
                        source="belief_meaning",
                        expected=f"hcp in {eff_lo_h}..{eff_hi_h} ({meaning.category})",
                        actual=f"HCP={hcp}",
                        explanation=exp_str or meaning.format_line(),
                    )
                )
            for su_i, su_lbl in suit_checks:
                lo_l, hi_l = meaning.suit_lens.get(su_i, (0, 13))
                actual_l = int(hand.length(Suit(su_i)))
                if actual_l < lo_l or actual_l > hi_l:
                    call_issues.append(
                        BidConsistencyIssue(
                            call_idx=idx,
                            seat=seat.name,
                            bid=str(call),
                            source="belief_meaning",
                            expected=f"{su_lbl} in {lo_l}..{hi_l} ({meaning.category})",
                            actual=f"{su_lbl}={actual_l}",
                            explanation=exp_str or meaning.format_line(),
                        )
                    )

        if not call_issues:
            consistent_calls += 1
        issues.extend(call_issues)

    return BidConsistencyReport(
        checked_seats=[s.name for s in target_seats],
        total_calls_checked=total_checked,
        consistent_calls=consistent_calls,
        issues=issues,
    )
