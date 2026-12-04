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
from typing import Any, Dict, Optional


@dataclass
class BidResultWithExplanation:
    bid: str
    means: str = ""
    requires: str = ""
    explanation: str = ""
    rule_id: str = ""
    priority: float = 0.0
    fallback: bool = False
    raw: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_explanation(cls, exp: Any) -> "BidResultWithExplanation":
        """Build a result from a `BidExplanation` produced by DiffDSLNet."""
        conds = [c.to_dsl_str() for c in getattr(exp, "conditions", [])]
        requires = " and ".join(conds)
        fallback = bool(getattr(exp, "is_fallback", False))
        rule_id = str(getattr(exp, "rule_id", "") or "")
        priority = float(getattr(exp, "priority", 0.0) or 0.0)
        means = ("FALLBACK_PASS" if fallback else
                 "%s (priority %g)" % (rule_id, priority))
        explanation = "%s :: %s" % (means, requires) if requires else means
        return cls(
            bid=str(getattr(exp, "call_str", "PASS")),
            means=means,
            requires=requires,
            explanation=explanation,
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
        conds = [str(c) for c in getattr(exp, "conditions", [])]
        requires = " and ".join(conds)
        fallback = str(getattr(exp, "source", "")) in ("dsl_fallback",
                                                       "tree_default_pass")
        rule_id = str(getattr(exp, "rule_id", "") or "")
        priority = float(getattr(exp, "priority", 0.0) or 0.0)
        means = ("FALLBACK_PASS" if fallback else
                 "%s (priority %g)" % (rule_id, priority))
        explanation = "%s :: %s" % (means, requires) if requires else means
        return cls(
            bid=str(getattr(exp, "call_str", "PASS")),
            means=means,
            requires=requires,
            explanation=explanation,
            rule_id=rule_id,
            priority=priority,
            fallback=fallback,
            raw={"conditions": conds, "node": getattr(exp, "node_name", ""),
                 "source": getattr(exp, "source", ""),
                 "path": list(getattr(exp, "path_tokens", [])),
                 "vetoed_calls": list(getattr(exp, "vetoed_calls", []))},
        )

    def to_dict(self) -> Dict[str, Any]:
        """JSON-friendly view, parallel to `BidResult.raw` plus our metadata."""
        return {
            "bid": self.bid,
            "means": self.means,
            "requires": self.requires,
            "explanation": self.explanation,
            "rule_id": self.rule_id,
            "priority": self.priority,
            "fallback": self.fallback,
            **self.raw,
        }
