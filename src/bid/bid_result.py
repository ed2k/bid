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
    ("spade_len", "S"),
    ("heart_len", "H"),
    ("diamond_len", "D"),
    ("club_len", "C"),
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
    ("spade_len", "S"),
    ("heart_len", "H"),
    ("diamond_len", "D"),
    ("club_len", "C"),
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
_STOPPER_RE = re.compile(r"^(not\s+)?stopper\s*\(\s*['\"]?([CDHS])['\"]?\s*\)$", re.IGNORECASE)
_SUIT_LONGEST_MAP = {
    "clublongest": "club_is_longest",
    "diamondlongest": "diamond_is_longest",
    "heartlongest": "heart_is_longest",
    "spadelongest": "spade_is_longest",
}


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


def _suit_support_points(hand: Any, suit: Suit) -> int:
    """Shortness-adjusted support points for ``suit`` (matches bridge/hybrid-worker-core.js)."""
    hcp = int(hand.hcp)
    trump_len = int(hand.length(suit))
    short_pts = 0
    for s in Suit:
        if s == suit:
            continue
        length = int(hand.length(s))
        if length == 0:
            short_pts += 5 if trump_len >= 4 else 3
        elif length == 1:
            short_pts += 3 if trump_len >= 4 else 2
        elif length == 2:
            short_pts += 1
    return hcp + short_pts


def _has_suit_stopper(hand: Any, suit: Suit) -> bool:
    cards = hand.by_suit[suit]
    if not cards:
        return False
    ranks = {int(c.rank.value) for c in cards}
    n = len(cards)
    return (
        14 in ranks
        or (13 in ranks and n >= 2)
        or (12 in ranks and n >= 3)
        or (11 in ranks and n >= 4)
    )


def _hand_feature_map(hand: Any) -> Dict[str, Any]:
    from bid.bridge_tokenizer import compute_ltc

    lens = [hand.length(s) for s in Suit]
    bal = bool(hand.is_balanced)
    min_len = min(lens) if lens else 0
    max_len = max(lens) if lens else 0
    semi_bal = bool(min_len >= 2 and max_len <= 6)
    ltc = int(compute_ltc(hand))
    hcp = int(hand.hcp)
    tp = int(hand.total_points)
    ctrl = int(hand.controls)
    s_len = int(hand.length(Suit.SPADES))
    h_len = int(hand.length(Suit.HEARTS))
    d_len = int(hand.length(Suit.DIAMONDS))
    c_len = int(hand.length(Suit.CLUBS))
    sp_pts = _suit_support_points(hand, Suit.SPADES)
    hp_pts = _suit_support_points(hand, Suit.HEARTS)
    dp_pts = _suit_support_points(hand, Suit.DIAMONDS)
    cp_pts = _suit_support_points(hand, Suit.CLUBS)
    len_pts = hcp + sum(max(0, int(l) - 4) for l in lens)
    return {
        "hcp": hcp,
        "totalpoints": tp,
        "total_points": tp,
        "tp": tp,
        "lengthpoints": len_pts,
        "supportpoints": max(sp_pts, hp_pts, dp_pts, cp_pts),
        "spadepoints": sp_pts,
        "heartpoints": hp_pts,
        "diamondpoints": dp_pts,
        "clubpoints": cp_pts,
        "losers": ltc,
        "ltc": ltc,
        "losing_trick_count": ltc,
        "controls": ctrl,
        "s": s_len,
        "spades": s_len,
        "spade_len": s_len,
        "h": h_len,
        "hearts": h_len,
        "heart_len": h_len,
        "d": d_len,
        "diamonds": d_len,
        "diamond_len": d_len,
        "c": c_len,
        "clubs": c_len,
        "club_len": c_len,
        "longest_suit_len": max_len,
        "shortest_suit_len": min_len,
        "balanced": bal,
        "is_balanced": bal,
        "balish": semi_bal,
        "semibalanced": semi_bal,
        "club_is_longest": c_len >= max_len,
        "diamond_is_longest": d_len >= max_len,
        "heart_is_longest": h_len >= max_len,
        "spade_is_longest": s_len >= max_len,
        "stopper_c": _has_suit_stopper(hand, Suit.CLUBS),
        "stopper_d": _has_suit_stopper(hand, Suit.DIAMONDS),
        "stopper_h": _has_suit_stopper(hand, Suit.HEARTS),
        "stopper_s": _has_suit_stopper(hand, Suit.SPADES),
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
    if low in ("balish", "semibalanced"):
        return bool(fmap["balish"])
    if low in ("not balish", "not semibalanced"):
        return not bool(fmap["balish"])
    if low in _SUIT_LONGEST_MAP:
        return bool(fmap[_SUIT_LONGEST_MAP[low]])
    if low.startswith("not ") and low[4:].strip() in _SUIT_LONGEST_MAP:
        return not bool(fmap[_SUIT_LONGEST_MAP[low[4:].strip()]])
    sm = _STOPPER_RE.match(s)
    if sm:
        neg = bool(sm.group(1))
        suit_ch = sm.group(2).lower()
        val = bool(fmap.get(f"stopper_{suit_ch}", False))
        return (not val) if neg else val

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


def _branch_has_parseable_clause(expr: str, fmap: Dict[str, Any]) -> bool:
    """Return True if ``expr`` has at least one parseable numeric/boolean constraint."""
    for part in _split_top_level_or(expr):
        for clause in _split_top_level_and(part):
            if len(_split_top_level_or(clause)) > 1:
                if _branch_has_parseable_clause(clause, fmap):
                    return True
            elif _eval_atomic_clause(clause, fmap) is not None:
                return True
    return False


def _eval_requires_branch(expr: str, fmap: Dict[str, Any]) -> List[str]:
    or_parts = _split_top_level_or(expr)
    if len(or_parts) > 1:
        # If any OR branch is purely an unparsed/opaque predicate (e.g. Preference(C),
        # Takeout(...), lightminoropening(...)), do not emit false violations.
        if any(not _branch_has_parseable_clause(branch, fmap) for branch in or_parts):
            return []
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


_FB_SUIT_LETTERS = ("C", "D", "H", "S")
_FB_SUIT_WORDS = ("Clubs", "Diamonds", "Hearts", "Spades")


def _make_fallback_result(
    call_str: str,
    *,
    means: str,
    description: str,
    requires: str = "",
    alert: bool = False,
    extra_raw: Optional[Dict[str, Any]] = None,
) -> BidResultWithExplanation:
    clean_req = str(requires or "").strip()
    clean_desc = str(description or means or "").strip()
    explanation = f"{clean_desc} :: {clean_req}" if clean_req else clean_desc
    raw: Dict[str, Any] = {"source": "hybrid_fallback"}
    if extra_raw:
        raw.update(extra_raw)
    return BidResultWithExplanation(
        bid=call_str,
        alert=bool(alert),
        means=means,
        requires=clean_req,
        explanation=explanation,
        rule_set="hybrid_fallback",
        rule_id="HYB_FALLBACK",
        priority=0.0,
        fallback=True,
        raw=raw,
    )


def explain_fallback_bid(
    call: Call | str,
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat = Seat.NORTH,
    vuln: int = Vulnerability.NONE,
    *,
    extra_raw: Optional[Dict[str, Any]] = None,
) -> BidResultWithExplanation:
    """Synthesize Brill-compatible bid disclosure solely from public ``history`` and ``call``."""
    from bid.brill.convert import parse_call
    from bid.models import CallType, Strain

    del vuln
    call_obj = call if isinstance(call, Call) else parse_call(str(call))
    call_str = str(call_obj)
    hist_calls = [c if isinstance(c, Call) else parse_call(str(c)) for c in history]

    seat_val = int(my_seat.value)
    partner_val = (seat_val + 2) % 4

    prior_calls: List[Tuple[int, Call]] = []
    for idx, c in enumerate(hist_calls):
        prior_calls.append(((int(dealer.value) + idx) % 4, c))

    prior_bids = [(s, c) for s, c in prior_calls if c.type == CallType.BID]
    our_bids = [(s, c) for s, c in prior_bids if s % 2 == seat_val % 2]
    partner_bids = [c for s, c in prior_bids if s == partner_val]
    my_bids = [c for s, c in prior_bids if s == seat_val]
    opp_bids = [c for s, c in prior_bids if s % 2 != seat_val % 2]
    last_bid_entry = prior_bids[-1] if prior_bids else None
    last_non_pass = next(
        ((s, c) for s, c in reversed(prior_calls) if c.type != CallType.PASS),
        None,
    )
    kw = {"extra_raw": extra_raw}

    # 1. PASS
    if call_obj.type == CallType.PASS:
        if not prior_bids:
            return _make_fallback_result(
                call_str,
                means="PASS_OPEN",
                description="Pass (below opening values)",
                requires="hcp <= 13",
                **kw,
            )
        if (
            last_bid_entry is not None
            and last_bid_entry[0] == partner_val
            and not my_bids
            and not opp_bids
        ):
            return _make_fallback_result(
                call_str,
                means="PASS_RESPONSE",
                description="Pass (signoff / weak response)",
                requires="hcp <= 10" if int(last_bid_entry[1].level) == 1 else "",
                **kw,
            )
        return _make_fallback_result(
            call_str,
            means="PASS",
            description="Pass (no further action)",
            **kw,
        )

    # 2. DOUBLE
    if call_obj.type == CallType.DOUBLE:
        if last_bid_entry is not None and last_bid_entry[0] % 2 != seat_val % 2:
            lb_seat, lb_call = last_bid_entry
            lb_lvl = int(lb_call.level)
            lb_den = int(lb_call.strain.value)
            if (
                len(partner_bids) == 1
                and not my_bids
                and int(partner_bids[0].level) == 1
                and lb_lvl <= 3
                and lb_den < 4
                and lb_seat == (seat_val + 3) % 4
            ):
                return _make_fallback_result(
                    call_str,
                    means="NEGATIVE_DOUBLE",
                    description="Negative double (values and unbid suit(s))",
                    requires="hcp >= 6",
                    alert=True,
                    **kw,
                )
            partner_doubled = any(
                s == partner_val and c.type == CallType.DOUBLE for s, c in prior_calls
            )
            my_passed = any(s == seat_val and c.type == CallType.PASS for s, c in prior_calls)
            if (
                not our_bids
                and not partner_doubled
                and my_passed
                and len(opp_bids) >= 2
                and lb_lvl >= 2
                and lb_den < 4
            ):
                return _make_fallback_result(
                    call_str,
                    means=f"LEAD_DIRECTING_X_{lb_lvl}{_FB_SUIT_LETTERS[lb_den]}",
                    description=f"Lead-directing / penalty double of {lb_lvl}{_FB_SUIT_LETTERS[lb_den]}",
                    alert=True,
                    **kw,
                )
            if not our_bids and lb_lvl <= 2 and lb_den < 4:
                return _make_fallback_result(
                    call_str,
                    means="TAKEOUT_DOUBLE",
                    description=f"Takeout double of {lb_lvl}{_FB_SUIT_LETTERS[lb_den]}",
                    requires="hcp >= 11",
                    **kw,
                )
            if (
                not our_bids
                and not partner_doubled
                and len(opp_bids) == 1
                and 3 <= lb_lvl <= 4
                and lb_den < 4
            ):
                return _make_fallback_result(
                    call_str,
                    means="TAKEOUT_DOUBLE",
                    description=f"Takeout / optional double of {lb_lvl}{_FB_SUIT_LETTERS[lb_den]}",
                    requires="hcp >= 11",
                    **kw,
                )
            if (
                not our_bids
                and not partner_doubled
                and len(opp_bids) >= 2
                and lb_lvl >= 3
                and lb_den < 4
            ):
                return _make_fallback_result(
                    call_str,
                    means=f"LEAD_DIRECTING_X_{lb_lvl}{_FB_SUIT_LETTERS[lb_den]}",
                    description=f"Lead-directing double of {lb_lvl}{_FB_SUIT_LETTERS[lb_den]}",
                    alert=True,
                    **kw,
                )
            if lb_lvl <= 3 and len(opp_bids) >= 2 and (our_bids or partner_doubled):
                return _make_fallback_result(
                    call_str,
                    means="COMPETITIVE_DOUBLE",
                    description="Competitive / responsive double (values)",
                    requires="hcp >= 8",
                    alert=True,
                    **kw,
                )
            return _make_fallback_result(
                call_str,
                means="PENALTY_DOUBLE",
                description=f"Penalty double of {lb_call}",
                **kw,
            )
        return _make_fallback_result(call_str, means="DOUBLE", description="Double", **kw)

    # 3. REDOUBLE
    if call_obj.type == CallType.REDOUBLE:
        if (
            len(partner_bids) == 1
            and int(partner_bids[0].level) == 1
            and partner_bids[0].strain != Strain.NT
            and not my_bids
            and last_non_pass is not None
            and last_non_pass[1].type == CallType.DOUBLE
        ):
            return _make_fallback_result(
                call_str,
                means="STRENGTH_REDOUBLE",
                description="Redouble (10+ HCP, interest in penalizing opponents)",
                requires="hcp >= 10",
                **kw,
            )
        return _make_fallback_result(
            call_str,
            means="SOS_OR_PENALTY_XX",
            description="Redouble (rescue / to play)",
            alert=True,
            **kw,
        )

    # 4. SUIT OR NT BID
    level = int(call_obj.level)
    denomination = int(call_obj.strain.value)
    is_nt = denomination == 4
    suit_letter = "NT" if is_nt else _FB_SUIT_LETTERS[denomination]
    suit_word = "No Trump" if is_nt else _FB_SUIT_WORDS[denomination]

    # 4A. Opening bid
    if not prior_bids:
        if level == 1 and is_nt:
            return _make_fallback_result(
                call_str,
                means="OPEN_1NT",
                description="Natural 1NT opening",
                requires="hcp >= 15 and hcp <= 17 and balanced",
                **kw,
            )
        if level == 1 and denomination in (2, 3):
            return _make_fallback_result(
                call_str,
                means=f"OPEN_1{suit_letter}",
                description=f"Natural 1{suit_letter} opening (5+ {suit_word})",
                requires=f"hcp >= 11 and {suit_letter} >= 5",
                **kw,
            )
        if level == 1 and denomination in (0, 1):
            return _make_fallback_result(
                call_str,
                means=f"OPEN_1{suit_letter}",
                description=f"Natural 1{suit_letter} opening (3+ {suit_word})",
                requires=f"hcp >= 11 and {suit_letter} >= 3",
                **kw,
            )
        if level == 2 and denomination == 0:
            return _make_fallback_result(
                call_str,
                means="OPEN_2C_STRONG",
                description="Strong artificial 2C opening",
                requires="hcp >= 19",
                alert=True,
                **kw,
            )
        if level == 2 and is_nt:
            return _make_fallback_result(
                call_str,
                means="OPEN_2NT",
                description="Natural strong 2NT opening",
                requires="hcp >= 20 and hcp <= 21 and balanced",
                **kw,
            )
        if level == 2 and 1 <= denomination <= 3:
            return _make_fallback_result(
                call_str,
                means=f"OPEN_WEAK_2{suit_letter}",
                description=f"Weak two opening (6+ {suit_word})",
                requires=f"hcp >= 5 and hcp <= 11 and {suit_letter} >= 6",
                **kw,
            )
        if level >= 3 and not is_nt:
            return _make_fallback_result(
                call_str,
                means=f"OPEN_PREEMPT_{level}{suit_letter}",
                description=f"Preemptive {level}{suit_letter} opening",
                requires=f"{suit_letter} >= 6",
                **kw,
            )
        return _make_fallback_result(
            call_str,
            means=f"OPEN_{level}{suit_letter}",
            description=f"Opening {level}{suit_letter}",
            **kw,
        )

    # 4B. Uncontested direct response to partner's 1NT opening
    if (
        len(prior_bids) == 1
        and len(partner_bids) == 1
        and int(partner_bids[0].level) == 1
        and int(partner_bids[0].strain.value) == 4
        and not opp_bids
    ):
        if level == 2 and denomination == 0:
            return _make_fallback_result(
                call_str,
                means="STAYMAN",
                description="Stayman (asking for 4-card major)",
                requires="hcp >= 8",
                alert=True,
                **kw,
            )
        if level == 2 and denomination == 1:
            return _make_fallback_result(
                call_str,
                means="JACOBY_TRANSFER_H",
                description="Jacoby transfer to Hearts (5+ Hearts)",
                requires="H >= 5",
                alert=True,
                **kw,
            )
        if level == 2 and denomination == 2:
            return _make_fallback_result(
                call_str,
                means="JACOBY_TRANSFER_S",
                description="Jacoby transfer to Spades (5+ Spades)",
                requires="S >= 5",
                alert=True,
                **kw,
            )
        if level == 2 and denomination == 3:
            return _make_fallback_result(
                call_str,
                means="NT_2S_MINOR_TRF",
                description="Artificial minor-suit relay / invitation over 1NT",
                alert=True,
                **kw,
            )
        if level == 2 and is_nt:
            return _make_fallback_result(
                call_str,
                means="NT_2NT_INV",
                description="Natural invitational 2NT",
                requires="hcp >= 8 and hcp <= 9",
                **kw,
            )
        if level == 3 and is_nt:
            return _make_fallback_result(
                call_str,
                means="NT_3NT_TO_PLAY",
                description="Natural 3NT to play",
                requires="hcp >= 9",
                **kw,
            )
        if level == 4 and is_nt:
            return _make_fallback_result(
                call_str,
                means="NT_4NT_QUANT",
                description="Quantitative 4NT slam invitation",
                requires="hcp >= 15",
                **kw,
            )

    # 4C. Advancer response to partner's takeout double
    partner_doubled = any(
        s == partner_val and c.type == CallType.DOUBLE for s, c in prior_calls
    )
    if not our_bids and partner_doubled and opp_bids:
        if not is_nt:
            if last_bid_entry is not None:
                lb_c = last_bid_entry[1]
                cheapest_lvl = int(lb_c.level) + (0 if denomination > int(lb_c.strain.value) else 1)
            else:
                cheapest_lvl = level
            is_forced_cheapest = level <= cheapest_lvl
            req_l = 4 if (level <= 2 or is_forced_cheapest) else 5
            return _make_fallback_result(
                call_str,
                means=f"ADV_TKO_{level}{suit_letter}",
                description=f"Response to partner's takeout double ({suit_word})",
                requires=f"{suit_letter} >= {req_l}",
                **kw,
            )
        return _make_fallback_result(
            call_str,
            means=f"ADV_TKO_{level}NT",
            description=f"Natural {level}NT response to partner's double",
            requires="hcp >= 6" if level == 1 else "hcp >= 9",
            **kw,
        )

    # 4C2. Rebid of a suit after own takeout double
    my_doubled = any(s == seat_val and c.type == CallType.DOUBLE for s, c in prior_calls)
    if not our_bids and my_doubled and opp_bids:
        if not is_nt:
            min_l = 4 if level == 1 else 5
            return _make_fallback_result(
                call_str,
                means=f"DBL_BID_{level}{suit_letter}",
                description=f"Competitive {level}{suit_letter} after takeout double ({min_l}+ {suit_word})",
                requires=f"{suit_letter} >= {min_l}",
                **kw,
            )
        return _make_fallback_result(
            call_str,
            means=f"DBL_BID_{level}NT",
            description=f"Natural {level}NT after double (strong balanced)",
            requires="hcp >= 15",
            **kw,
        )

    # 4D. Direct overcall
    if not our_bids and opp_bids:
        opp_opened = opp_bids[0]
        if (
            len(opp_bids) == 1
            and int(opp_opened.level) == 1
            and int(opp_opened.strain.value) == 4
            and level == 2
            and denomination == 0
        ):
            return _make_fallback_result(
                call_str,
                means="COMP_1NT_2C_CONV",
                description="Conventional 2C overcall over 1NT",
                alert=True,
                **kw,
            )
        if not is_nt and any(int(b.strain.value) == denomination for b in opp_bids):
            return _make_fallback_result(
                call_str,
                means=f"CUE_BID_{level}{suit_letter}",
                description=f"Cue-bid of opponents' {suit_word} (two-suited or strong)",
                alert=True,
                **kw,
            )
        if level == 1 and is_nt:
            return _make_fallback_result(
                call_str,
                means="OVERCALL_1NT",
                description="Natural 1NT overcall with stopper",
                requires="hcp >= 15 and hcp <= 18 and balanced",
                **kw,
            )
        if not is_nt:
            ref_bid = last_bid_entry[1] if last_bid_entry is not None else opp_opened
            is_jump = level > int(ref_bid.level) + (
                0 if denomination > int(ref_bid.strain.value) else 1
            )
            if is_jump:
                return _make_fallback_result(
                    call_str,
                    means=f"WJO_{level}{suit_letter}",
                    description=f"Preemptive jump overcall in {suit_word}",
                    requires=f"{suit_letter} >= 6",
                    **kw,
                )
            my_passed = any(s == seat_val and c.type == CallType.PASS for s, c in prior_calls)
            over_strong_nt = int(opp_opened.level) >= 2 and int(opp_opened.strain.value) == 4
            if my_passed or over_strong_nt:
                is_late_lead_dir = my_passed and len(opp_bids) >= 3 and level >= 3
                min_len = 4 if is_late_lead_dir else 5
                return _make_fallback_result(
                    call_str,
                    means=f"COMP_OVERCALL_{level}{suit_letter}",
                    description=f"Competitive / lead-directing {level}{suit_letter} overcall ({min_len}+ {suit_word})",
                    requires=f"{suit_letter} >= {min_len}",
                    **kw,
                )
            min_hcp = 8 if level == 1 else (11 if level >= 3 else 10)
            return _make_fallback_result(
                call_str,
                means=f"OVERCALL_{level}{suit_letter}",
                description=f"Natural {level}{suit_letter} overcall (5+ {suit_word})",
                requires=f"hcp >= {min_hcp} and {suit_letter} >= 5",
                **kw,
            )
        return _make_fallback_result(
            call_str,
            means=f"OVERCALL_{level}NT",
            description=f"Natural {level}NT overcall",
            **kw,
        )

    # 4D. 4NT RKCB when our side already bid a suit
    if level == 4 and is_nt and any(int(b.strain.value) < 4 for _, b in our_bids):
        return _make_fallback_result(
            call_str,
            means="RKCB_1430",
            description="Roman Keycard Blackwood (1430)",
            alert=True,
            **kw,
        )

    # 4D2. RKCB keycard response or 5NT King Ask
    if (
        level == 5
        and not is_nt
        and last_bid_entry is not None
        and last_bid_entry[0] == partner_val
        and int(last_bid_entry[1].level) == 4
        and int(last_bid_entry[1].strain.value) == 4
        and any(int(b.strain.value) < 4 for _, b in our_bids)
    ):
        resp_desc = (
            "RKCB response: 1 or 4 keycards"
            if denomination == 0
            else "RKCB response: 0 or 3 keycards"
            if denomination == 1
            else "RKCB response: 2 keycards without trump Queen"
            if denomination == 2
            else "RKCB response: 2 keycards with trump Queen"
        )
        return _make_fallback_result(
            call_str,
            means=f"RKCB_RESP_5{suit_letter}",
            description=resp_desc,
            alert=True,
            **kw,
        )
    if (
        level == 5
        and is_nt
        and any(int(b.level) == 4 and int(b.strain.value) == 4 for _, b in our_bids)
        and any(int(b.strain.value) < 4 for _, b in our_bids)
    ):
        return _make_fallback_result(
            call_str,
            means="RKCB_5NT_KING_ASK",
            description="5NT Grand Slam King Ask (all keycards held)",
            alert=True,
            **kw,
        )

    # 4E. Jacoby 2NT response over partner's uncontested 1H/1S opening
    if (
        level == 2
        and is_nt
        and len(prior_bids) == 1
        and len(partner_bids) == 1
        and int(partner_bids[0].level) == 1
        and int(partner_bids[0].strain.value) in (2, 3)
    ):
        maj_idx = int(partner_bids[0].strain.value)
        maj = _FB_SUIT_LETTERS[maj_idx]
        return _make_fallback_result(
            call_str,
            means=f"JACOBY_2NT_{maj}",
            description=f"Jacoby 2NT game-forcing {_FB_SUIT_WORDS[maj_idx]} raise",
            requires=f"hcp >= 12 and {maj} >= 4",
            alert=True,
            **kw,
        )

    # 4F. Raise / return to partner's suit
    first_partner_suit_idx = next(
        (i for i, (s, b) in enumerate(prior_bids) if s == partner_val and int(b.strain.value) == denomination),
        -1,
    )
    first_my_suit_idx = next(
        (i for i, (s, b) in enumerate(prior_bids) if s == seat_val and int(b.strain.value) == denomination),
        -1,
    )
    partner_introduced_suit = first_partner_suit_idx >= 0 and (
        first_my_suit_idx < 0 or first_partner_suit_idx < first_my_suit_idx
    )
    if not is_nt and partner_introduced_suit:
        partner_suit_count = sum(1 for b in partner_bids if int(b.strain.value) == denomination)
        partner_opened_major = (
            bool(partner_bids)
            and int(partner_bids[0].level) == 1
            and int(partner_bids[0].strain.value) in (2, 3)
            and int(partner_bids[0].strain.value) == denomination
        )
        is_delayed_pref = (
            partner_opened_major
            and bool(my_bids)
            and not any(int(b.strain.value) == denomination for b in my_bids)
        )
        is_partner_rebid_six_plus = partner_suit_count >= 2
        first_partner_suit_call_idx = next(
            (
                i
                for i, (s, c) in enumerate(prior_calls)
                if s == partner_val and c.type == CallType.BID and int(c.strain.value) == denomination
            ),
            -1,
        )
        partner_passed_before_suit = first_partner_suit_call_idx > 0 and any(
            s == partner_val and c.type == CallType.PASS
            for s, c in prior_calls[:first_partner_suit_call_idx]
        )
        is_partner_preempt = (
            first_partner_suit_call_idx >= 0
            and int(prior_calls[first_partner_suit_call_idx][1].level) >= 3
        )
        is_partner_balancing_two_level = (
            partner_passed_before_suit
            and first_partner_suit_call_idx >= 0
            and int(prior_calls[first_partner_suit_call_idx][1].level) >= 2
        )
        if is_partner_rebid_six_plus and is_delayed_pref:
            min_supp = 1
        elif (
            is_partner_rebid_six_plus
            or is_delayed_pref
            or is_partner_balancing_two_level
            or is_partner_preempt
        ):
            min_supp = 2
        else:
            min_supp = 3
        is_game = (denomination >= 2 and level == 4) or (denomination < 2 and level == 5)
        if is_delayed_pref:
            m_tag = f"GAME_PREF_{level}{suit_letter}" if is_game else f"PREF_{level}{suit_letter}"
            p_len_lbl = "6+" if is_partner_rebid_six_plus else "5+"
            desc = (
                f"Game preference in partner's {p_len_lbl} {suit_word}"
                if is_game
                else f"Preference to partner's {p_len_lbl} {suit_word}"
            )
        else:
            m_tag = f"GAME_RAISE_{level}{suit_letter}" if is_game else f"RAISE_{level}{suit_letter}"
            desc = (
                f"Game raise in partner's {suit_word}"
                if is_game
                else f"Support raise in partner's {suit_word}"
            )
        return _make_fallback_result(
            call_str,
            means=m_tag,
            description=desc,
            requires=f"{suit_letter} >= {min_supp}",
            **kw,
        )

    # 4G. Rebid / continuation of own suit
    if not is_nt and any(int(b.strain.value) == denomination for b in my_bids):
        partner_raised_suit = any(int(b.strain.value) == denomination for b in partner_bids)
        if partner_raised_suit:
            is_game = (denomination >= 2 and level == 4) or (denomination < 2 and level == 5)
            return _make_fallback_result(
                call_str,
                means=f"ACCEPT_GAME_{level}{suit_letter}" if is_game else f"COMPETE_{level}{suit_letter}",
                description=(
                    f"Accepting game invitation in agreed {suit_word}"
                    if is_game
                    else f"Continuing in agreed {suit_word}"
                ),
                requires=f"{suit_letter} >= 4",
                **kw,
            )
        min_len = 4 if partner_doubled else 5
        return _make_fallback_result(
            call_str,
            means=f"REBID_{level}{suit_letter}",
            description=f"Natural {suit_word} rebid",
            requires=f"{suit_letter} >= {min_len}",
            **kw,
        )

    # 4H. Cue-bid of opponents' suit in competitive auction
    if not is_nt and any(int(b.strain.value) == denomination for b in opp_bids) and our_bids:
        return _make_fallback_result(
            call_str,
            means=f"COMP_CUE_{level}{suit_letter}",
            description=f"Cue-bid of opponents' {suit_word} (strong raise / stopper ask)",
            alert=True,
            **kw,
        )

    # 4I. Natural new suit
    if not is_nt:
        return _make_fallback_result(
            call_str,
            means=f"NATURAL_{level}{suit_letter}",
            description=f"Natural {level}{suit_letter} (4+ {suit_word})",
            requires=f"{suit_letter} >= 4" if level <= 4 else "",
            **kw,
        )

    # 4J. Natural NT bid
    nt_desc = (
        "Natural 3NT (to play)"
        if level == 3
        else (f"Natural {level}NT slam" if level >= 6 else f"Natural {level}NT")
    )
    return _make_fallback_result(
        call_str,
        means=f"NATURAL_{level}NT",
        description=nt_desc,
        requires="hcp >= 6" if (level == 1 and not my_bids) else "",
        **kw,
    )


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
    tdsl_tree: Optional[Any] = None,
    seats: Optional[Sequence[Seat]] = None,
    hcp_slack: int = 0,
) -> BidConsistencyReport:
    """Verify bid explanations and contextual meanings against known 13-card hands."""
    from bid.belief_state import AuctionBeliefState

    if tdsl_tree is not None and calls:
        explanations = tdsl_tree.annotate_auction(
            calls,
            existing=explanations,
            dealer=dealer,
            vuln=vuln,
            fallback_explain=False,
        )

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
