from typing import List, Dict, Set, Callable, Optional, Any, Union, Tuple
from bid.models import (
    Hand,
    Call,
    CallType,
    Seat,
    Strain,
    Suit,
    auction_legality_flags,
    is_call_legal,
)
from bid.features import BridgeFeatures
from bid.system import BiddingSystem, Rule

class RuleCondition:
    """Predicate condition on bridge features."""
    def __init__(self, key: str, op: str, value: Any):
        self.key = key
        self.op = op # '==', '!=', '>=', '<=', '>', '<', 'in', 'not_in'
        self.value = value

    def evaluate(self, features: Dict[str, Any]) -> bool:
        if self.key not in features:
            return False
        v = features[self.key]
        if self.op == '==': return v == self.value
        if self.op == '!=': return v != self.value
        if self.op == '>=': return v >= self.value
        if self.op == '<=': return v <= self.value
        if self.op == '>': return v > self.value
        if self.op == '<': return v < self.value
        if self.op == 'in': return v in self.value
        if self.op == 'not_in': return v not in self.value
        return False

    def __repr__(self):
        return f"{self.key} {self.op} {self.value}"

class DecisionNetRule:
    def __init__(self,
                 rule_id: str,
                 call: Call,
                 conditions: List[RuleCondition],
                 description: str = "",
                 is_negative: bool = False,
                 priority: int = 10,
                 intent: Optional[str] = None):
        self.rule_id = rule_id
        self.call = call
        self.conditions = conditions
        self.description = description
        self.is_negative = is_negative
        self.priority = priority
        # Semantic intent (ASK / SHOW / TRANSFER / ENCODE / ...). Purely
        # descriptive: matching and execution stay flat `feature op constant`
        # conjunctions. It exists so convention and explain tooling can read
        # a rule's purpose back out of the DSL.
        self.intent = intent

    def matches(self, features: Dict[str, Any]) -> bool:
        return all(c.evaluate(features) for c in self.conditions)

    def __repr__(self):
        prefix = "NOT " if self.is_negative else ""
        return f"Rule({self.rule_id}: {prefix}{self.call} IF {self.conditions})"

class IntersectionNode:
    """
    Represents an intersection where multiple rules fire simultaneously.
    Can have an attached learned refinement classifier (e.g. ID3 tree).
    """
    def __init__(self, rule_ids: Tuple[str, ...]):
        self.rule_ids = tuple(sorted(rule_ids))
        self.refinement_classifier: Optional[Any] = None

    def attach_refinement(self, classifier: Any):
        self.refinement_classifier = classifier

    def resolve(self, features: Dict[str, Any], candidate_actions: Set[Call]) -> Set[Call]:
        if self.refinement_classifier is not None:
            # Classifier predicts a single call or narrowed set
            predicted = self.refinement_classifier.predict(features)
            if isinstance(predicted, Call):
                return {predicted}
            elif isinstance(predicted, (set, list)):
                return set(predicted)
        return candidate_actions

class DecisionNet:
    """
    Selection Strategy φ(s) -> 2^A.
    Implements rule matching, conflict detection, intersection nodes, and local refinement trees.
    """
    def __init__(self, name: str = "DecisionNet"):
        self.name = name
        self.rules: List[DecisionNetRule] = []
        self.intersection_nodes: Dict[Tuple[str, ...], IntersectionNode] = {}
        self.wrapped_system: Optional[BiddingSystem] = None

    def add_rule(self, rule: DecisionNetRule):
        # Skip exact duplicates: the pre-fix exporter double-wrote negative
        # rules, and repeated save->load cycles squared them (24 identical
        # NO_D_WITH_MAJOR_HEA blocks in one historical system.dsl).
        body = (rule.rule_id, str(rule.call), rule.priority, rule.is_negative,
                rule.intent,
                tuple((c.key, c.op, str(c.value)) for c in rule.conditions))
        for existing in self.rules:
            if (existing.rule_id, str(existing.call), existing.priority,
                    existing.is_negative, existing.intent,
                    tuple((c.key, c.op, str(c.value)) for c in existing.conditions)) == body:
                return
        self.rules.append(rule)

    def attach_system(self, system: BiddingSystem):
        self.wrapped_system = system

    def attach_refinement(self, rule_ids: Tuple[str, ...], classifier: Any):
        key = tuple(sorted(rule_ids))
        if key not in self.intersection_nodes:
            self.intersection_nodes[key] = IntersectionNode(key)
        self.intersection_nodes[key].attach_refinement(classifier)

    def actions(self,
                hand: Hand,
                history: List[Call],
                my_seat: Seat = Seat.SOUTH,
                dealer: Seat = Seat.NORTH,
                vuln: int = 0) -> List[Call]:
        """
        Evaluate partial state s and return candidate calls φ(s).

        The result is ORDERED by rule priority (highest first; ties by call
        string), so deterministic consumers can take actions()[0] and DSL
        PRIORITY: fields finally bite on the DecisionNet path.  The full
        candidate set is still returned — PIDM searches the whole frontier.
        """
        features = BridgeFeatures.extract_all(hand, history, my_seat, dealer, vuln)

        # 1. Evaluate explicit decision net rules
        rule_priority: Dict[Call, int] = {}   # call -> max matched rule priority
        negative_calls: Set[Call] = set()
        matched_rule_ids: List[str] = []

        for r in self.rules:
            if r.matches(features):
                if r.is_negative:
                    negative_calls.add(r.call)
                else:
                    prev = rule_priority.get(r.call)
                    rule_priority[r.call] = r.priority if prev is None else max(prev, r.priority)
                    matched_rule_ids.append(r.rule_id)

        # 2. If wrapped BiddingSystem is present, add its matched bid if any
        if self.wrapped_system is not None:
            sys_rule = self.wrapped_system.get_bid(history, hand)
            if sys_rule:
                rule_priority[sys_rule.call] = max(
                    rule_priority.get(sys_rule.call, 0), sys_rule.priority)
                matched_rule_ids.append(f"sys_{sys_rule.description or str(sys_rule.call)}")

        # Default fallback if no positive rules matched
        if not rule_priority:
            candidate_calls = [(Call(CallType.PASS), 0)]
        else:
            candidate_calls = [(c, p) for c, p in rule_priority.items()
                               if c not in negative_calls]
            if not candidate_calls:
                candidate_calls = [(Call(CallType.PASS), 0)]

        # 3. Check for intersection node refinement if multiple rules matched
        if len(matched_rule_ids) > 1:
            key = tuple(sorted(matched_rule_ids))
            resolved = None
            if key in self.intersection_nodes:
                resolved = self.intersection_nodes[key].resolve(
                    features, {c for c, _ in candidate_calls})
            else:
                # Check for subset intersection keys
                for inter_key, inter_node in self.intersection_nodes.items():
                    if set(inter_key).issubset(set(matched_rule_ids)):
                        resolved = inter_node.resolve(
                            features, {c for c, _ in candidate_calls})
                        break
            if resolved is not None:
                prio_by_call = dict(candidate_calls)
                candidate_calls = [(c, prio_by_call.get(c, 0)) for c in resolved]

        # 4. Filter out illegal calls based on auction history
        last_bid, x_ok, xx_ok = auction_legality_flags(history, my_seat, dealer)
        legal_calls: List[Tuple[Call, int]] = [
            (c, prio) for c, prio in candidate_calls if is_call_legal(c, last_bid, x_ok, xx_ok)
        ]

        if not legal_calls:
            legal_calls = [(Call(CallType.PASS), 0)]

        # priority order (highest first), call string as deterministic tie-break
        legal_calls.sort(key=lambda cp: (-cp[1], str(cp[0])))
        return [c for c, _ in legal_calls]

    def best_call(self,
                  hand: Hand,
                  history: List[Call],
                  my_seat: Seat = Seat.SOUTH,
                  dealer: Seat = Seat.NORTH,
                  vuln: int = 0) -> Call:
        """The priority winner of φ(s): actions(...)[0], explicit for
        deterministic single-pick consumers (review tooling, tests)."""
        return self.actions(hand, history, my_seat, dealer, vuln)[0]

    def bid_with_explanation(self,
                             hand: Hand,
                             history: List[Call],
                             my_seat: Seat = Seat.SOUTH,
                             dealer: Seat = Seat.NORTH,
                             vuln: int = 0) -> Any:
        """Brill-style bid result with ``bid`` / ``means`` / ``requires`` /
        ``explanation``. The returned call is identical to ``best_call``.
        """
        from bid.bid_result import BidResultWithExplanation
        from bid.diff_dsl_net import DiffDSLNet

        exp = DiffDSLNet(self, device="cpu").explain_hand(
            hand, list(history), my_seat, dealer, vuln)
        result = BidResultWithExplanation.from_explanation(exp)
        assert result.bid == str(self.best_call(hand, history, my_seat, dealer, vuln))
        return result

    def clone(self) -> 'DecisionNet':
        new_net = DecisionNet(self.name)
        new_net.rules = list(self.rules)
        new_net.wrapped_system = self.wrapped_system
        for k, v in self.intersection_nodes.items():
            node = IntersectionNode(k)
            node.refinement_classifier = v.refinement_classifier
            new_net.intersection_nodes[k] = node
        return new_net

    @staticmethod
    def export_tree_lines(node, indent: int = 4) -> List[str]:
        """Serialise an ID3 tree as an indented SPLIT/LEAF block.

        `SPLIT <feature> <= <threshold>` is followed by its two children at
        indent + 2, left (<= threshold) first.  A missing child is emitted as a
        LEAF carrying the parent's majority prediction, which mirrors
        ID3Node.predict's fallback and keeps the block balanced so parsers
        never have to handle a null branch.
        """
        if node is None:
            return []
        pad = " " * indent
        if getattr(node, "is_leaf", False):
            return [f"{pad}LEAF {node.prediction}"]
        # `fallback` is the node's majority prediction.  ID3Node.predict returns
        # it when the split feature is absent at inference time (e.g. the
        # feature set changed since the tree was fitted); without it a parser
        # has to guess a direction and the JS port would diverge from Python.
        split = f"{pad}SPLIT {node.feature_name} <= {node.threshold}"
        if getattr(node, "prediction", None) is not None:
            split += f" fallback {node.prediction}"
        out = [split]
        for child in (node.left_child, node.right_child):
            if child is not None:
                out.extend(DecisionNet.export_tree_lines(child, indent + 2))
            else:
                out.append(f"{' ' * (indent + 2)}LEAF {node.prediction}")
        return out

    @staticmethod
    def _fmt_cond_value(value: Any) -> str:
        """Render a condition value so the DSL parser reads it back unchanged.

        Strings are quoted because the parser coerces bare numeric-looking
        tokens to int: `shape_pattern == 4432` would load back as the int
        4432 and then never equal the feature's string '4432', silently
        killing the rule. That is invisible in the exported file — the line
        looks right — so it has to be fixed here at the writer.
        Quoting matches how hand-written systems already spell string
        literals (`partner_last_call == 'NONE'` in brill.dsl).
        """
        if isinstance(value, str):
            return "'%s'" % value.replace("'", "\\'")
        return str(value)

    def export_dsl(self) -> str:
        """Exports the current refined DecisionNet rules and attached ID3 exception trees to DSL code."""
        lines = [
            f"# ==========================================",
            f"# IMPROVED BIDDING SYSTEM: {self.name}",
            f"# Generated via Continuous Self-Improvement Pipeline",
            f"# ==========================================\n",
            "# --- Active Rules & Conventions ---"
        ]

        for r in self.rules:
            call_str = str(r.call)
            lines.append(f"\nRULE {r.rule_id}:")
            lines.append(f"  CALL: {call_str}")
            lines.append(f"  PRIORITY: {r.priority}")
            if r.intent:
                lines.append(f"  INTENT: {r.intent}")
            if r.is_negative:
                # one block per rule: the pre-fix fall-through double-wrote
                # every negative rule (missing continue), and repeated
                # save->load cycles squared the duplicates
                lines.append("  NEGATIVE: True")
                for c in r.conditions:
                    lines.append("  CONDITION: %s %s %s"
                             % (c.key, c.op, self._fmt_cond_value(c.value)))
                if r.description:
                    lines.append(f"  # {r.description}")
                continue
            for c in r.conditions:
                lines.append("  CONDITION: %s %s %s"
                             % (c.key, c.op, self._fmt_cond_value(c.value)))
            if r.description:
                lines.append(f"  # {r.description}")

        if self.intersection_nodes:
            lines.append("\n\n# --- Refined ID3 Exception Trees (Speedup Learning Splits) ---")
            for key, node in self.intersection_nodes.items():
                lines.append(f"\nINTERSECTION {' ^ '.join(key)}:")
                if node.refinement_classifier is not None and hasattr(node.refinement_classifier, "call"):
                    lines.append(f"  RESOLVED_CALL: {node.refinement_classifier.call}")
                    continue
                if node.refinement_classifier is not None and hasattr(node.refinement_classifier, "root"):
                    root = node.refinement_classifier.root
                    if root is not None:
                        if root.is_leaf:
                            lines.append(f"  RESOLVED_CALL: {root.prediction}")
                        else:
                            # Full tree, not the old depth-1 SPLIT_FEATURE sketch
                            # that no loader ever read back.
                            lines.append("  TREE:")
                            lines.extend(self.export_tree_lines(root, 4))

        return "\n".join(lines) + "\n"

    def save_dsl(self, filepath: str) -> None:
        """Saves the refined bidding system DSL to a file on disk."""
        dsl_content = self.export_dsl()
        with open(filepath, "w") as f:
            f.write(dsl_content)

