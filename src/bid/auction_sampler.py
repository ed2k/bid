"""Sample bridge deals from auction meanings, then score them with DDS.

The intended workflow is:

1. You have an auction and, for each call, the meaning the bidder attached to
   it (the ``conditions`` of the rule that fired, or Brill's explanation text).
2. You know one or more hands completely, or some cards in them.
3. :func:`sample_deals_from_auction` deals the unseen cards so that every
   sampled hand is consistent with the meanings of its own calls.
4. :func:`auction_result_probabilities` runs double-dummy on the sampled deals
   and reports make probabilities, trick distributions and score distributions.

Example
-------
>>> from bid.models import Seat
>>> from bid.brill.convert import hand_from_pbn, parse_call
>>> from bid.auction_sampler import auction_result_probabilities
>>> north = hand_from_pbn("AKQ82.AJ4.KT9.76")
>>> auction = [parse_call(c) for c in
...            ("1S", "PASS", "2S", "PASS", "4S", "PASS", "PASS", "PASS")]
>>> meanings = [
...     "hcp >= 12, spade_len >= 5",   # North 1S
...     None,                           # East pass
...     "hcp >= 6, spade_len >= 3",    # South 2S
...     None,
...     "hcp >= 12, spade_len >= 5",   # North 4S
...     None, None, None,
... ]
>>> result = auction_result_probabilities(
...     auction, meanings, known_hands={Seat.NORTH: north},
...     n_samples=200, seed=7)
>>> result["contract"], result["make_probability"]  # doctest: +SKIP
('4S', 0.63)

Notes
-----
* Conditions are evaluated with the same feature extractor the bidding
  systems use (``BridgeFeatures.extract_all``), so any key accepted by the
  DSL is accepted here: ``hcp``, ``spade_len``, ``is_balanced``,
  ``partner_hcp_min``, ``opp_suit_stoppers``, ...
* Meanings are *necessary* conditions, not sufficient ones. Sampling a deal
  that satisfies them is therefore a model of "what the auction tells us",
  not a claim that the bid was forced.
* A seat whose hand is completely known is not checked against its own
  meanings by default (its cards are ground truth). Pass ``strict_known=True``
  to enforce them as well. Partially known hands are always checked while
  their remaining cards are dealt.
* All randomness comes from a local ``random.Random(seed)`` instance, so a
  given seed reproduces the same deal set on the same Python version.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import random
import re
from typing import (
    Any,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
    Union,
)

from bid.brill.convert import parse_call
from bid.decision_net import RuleCondition
from bid.dds import DDSolver
from bid.eval_vs_dds import parse_condition
from bid.features import BridgeFeatures
from bid.models import (
    Call,
    CallType,
    Card,
    Hand,
    Rank,
    Seat,
    Strain,
    Suit,
)
from bid.sampling import Deal
from bid.scoring import Vulnerability, score as duplicate_score

__all__ = [
    "BidMeaning",
    "ContractSpec",
    "SampleStats",
    "conditions_from_meaning",
    "contract_from_auction",
    "dd_result_probabilities",
    "dd_trick_distribution",
    "meanings_from_explanations",
    "parse_contract",
    "sample_deals_from_auction",
    "sample_deals_from_meanings",
    "auction_result_probabilities",
]

# A meaning can be supplied as plain text, already-parsed conditions, an
# explanation object (local BidExplanation / TreeBidExplanation /
# BidResultWithExplanation), or a BidMeaning record.
MeaningLike = Union[
    None,
    str,
    Sequence[Any],
    RuleCondition,
    "BidMeaning",
    Any,
]


@dataclass
class BidMeaning:
    """The information a single call carries about the bidder's hand."""

    seat: Seat
    call: str = ""
    conditions: List[RuleCondition] = field(default_factory=list)
    history_before: Tuple[Call, ...] = ()

    def __post_init__(self) -> None:
        self.seat = Seat(self.seat)
        self.conditions = list(self.conditions)
        self.history_before = tuple(self.history_before)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seat": str(self.seat),
            "call": self.call,
            "conditions": [f"{c.key} {c.op} {c.value}" for c in self.conditions],
        }


def _seat_name(seat: Union[Seat, str]) -> Seat:
    if isinstance(seat, str):
        key = seat.strip().upper()
        if key not in ("N", "E", "S", "W"):
            raise ValueError("bad seat %r" % (seat,))
        return {"N": Seat.NORTH, "E": Seat.EAST,
                "S": Seat.SOUTH, "W": Seat.WEST}[key]
    return Seat(seat)


def _strain_name(strain: Union[Strain, str, int]) -> Strain:
    if isinstance(strain, str):
        key = strain.strip().upper()
        if key in ("N", "NT", "NOTRUMP"):
            return Strain.NT
        if key not in ("C", "D", "H", "S"):
            raise ValueError("bad strain %r" % (strain,))
        return {"C": Strain.CLUBS, "D": Strain.DIAMONDS,
                "H": Strain.HEARTS, "S": Strain.SPADES}[key]
    return Strain(strain)


@dataclass(frozen=True)
class ContractSpec:
    """A complete contract: level, strain, declarer and doubling state."""

    level: int
    strain: Strain
    declarer: Seat
    doubled: int = 0  # 0 = undoubled, 1 = doubled, 2 = redoubled

    def __post_init__(self) -> None:
        if not 1 <= int(self.level) <= 7:
            raise ValueError("contract level must be 1..7")
        object.__setattr__(self, "level", int(self.level))
        object.__setattr__(self, "strain", _strain_name(self.strain))
        object.__setattr__(self, "declarer", _seat_name(self.declarer))
        if int(self.doubled) not in (0, 1, 2):
            raise ValueError("doubled must be 0, 1 or 2")
        object.__setattr__(self, "doubled", int(self.doubled))

    @property
    def contract_str(self) -> str:
        suffix = "XX" if self.doubled == 2 else "X" if self.doubled == 1 else ""
        return f"{self.level}{self.strain}{suffix}"

    @property
    def target_tricks(self) -> int:
        return 6 + self.level

    def to_dict(self) -> Dict[str, Any]:
        return {
            "contract": self.contract_str,
            "level": self.level,
            "strain": str(self.strain),
            "declarer": str(self.declarer),
            "doubled": self.doubled,
        }


@dataclass
class SampleStats:
    """Diagnostics for one constrained-sampling run."""

    requested: int = 0
    produced: int = 0
    deal_attempts: int = 0
    hand_attempts: int = 0
    seat_failures: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "requested": self.requested,
            "produced": self.produced,
            "deal_attempts": self.deal_attempts,
            "hand_attempts": self.hand_attempts,
            "seat_failures": dict(self.seat_failures),
        }


# ---------------------------------------------------------------------------
# Meaning / condition normalization
# ---------------------------------------------------------------------------
def _split_condition_text(text: str) -> List[str]:
    """Split a condition string on commas or ``and`` outside quotes/brackets."""
    text = text.strip()
    if not text or text.upper() in ("TRUE", "NONE"):
        return []

    parts: List[str] = []
    depth = 0
    quote: Optional[str] = None
    cur: List[str] = []
    i = 0
    low = text.lower()
    while i < len(text):
        ch = text[i]
        if quote is not None:
            cur.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            cur.append(ch)
            i += 1
            continue
        if ch == "[":
            depth += 1
            cur.append(ch)
            i += 1
            continue
        if ch == "]":
            depth = max(0, depth - 1)
            cur.append(ch)
            i += 1
            continue
        if depth == 0 and ch == ",":
            part = "".join(cur).strip()
            if part:
                parts.append(part)
            cur = []
            i += 1
            continue
        if depth == 0 and low.startswith(" and ", i):
            part = "".join(cur).strip()
            if part:
                parts.append(part)
            cur = []
            i += 5
            continue
        cur.append(ch)
        i += 1
    part = "".join(cur).strip()
    if part:
        parts.append(part)
    return parts


def conditions_from_meaning(meaning: MeaningLike) -> List[RuleCondition]:
    """Coerce any supported meaning representation to ``RuleCondition`` list."""
    if meaning is None:
        return []
    if isinstance(meaning, BidMeaning):
        return [RuleCondition(c.key, c.op, c.value) for c in meaning.conditions]
    if isinstance(meaning, RuleCondition):
        return [meaning]
    if isinstance(meaning, str):
        return [parse_condition(p) for p in _split_condition_text(meaning)]
    if isinstance(meaning, Mapping):
        raw = meaning.get("conditions", meaning.get("requires",
                                                     meaning.get("explanation")))
        if raw is None:
            return []
        return conditions_from_meaning(raw)
    if isinstance(meaning, (list, tuple)):
        out: List[RuleCondition] = []
        for item in meaning:
            out.extend(conditions_from_meaning(item))
        return out

    # Explanation objects. ``BidResultWithExplanation`` has ``requires`` and a
    # ``raw['conditions']`` list of DSL strings. ``BidExplanation`` has
    # ``AtomTrace`` entries. ``TreeBidExplanation`` has plain strings.
    raw_conditions = None
    raw = getattr(meaning, "raw", None)
    if isinstance(raw, Mapping):
        raw_conditions = raw.get("conditions")
    if raw_conditions:
        return conditions_from_meaning(raw_conditions)

    requires = getattr(meaning, "requires", None)
    if requires:
        return conditions_from_meaning(requires)

    conds = getattr(meaning, "conditions", None)
    if conds:
        out = []
        for c in conds:
            if isinstance(c, RuleCondition):
                out.append(RuleCondition(c.key, c.op, c.value))
            elif isinstance(c, str):
                out.append(parse_condition(c))
            else:
                key = getattr(c, "feature", None) or getattr(c, "key", None)
                op = getattr(c, "op", None)
                val = getattr(c, "threshold", getattr(c, "value", None))
                if key is None or op is None:
                    raise TypeError(
                        "cannot read a condition from %r" % (c,))
                out.append(RuleCondition(key, op, val))
        return out

    raise TypeError(
        "unsupported meaning %r; pass a string, conditions, an explanation "
        "object or BidMeaning" % (meaning,))


def _meaning_to_record(meaning: MeaningLike, seat: Seat, call: str,
                       history: Sequence[Call]) -> BidMeaning:
    if isinstance(meaning, BidMeaning):
        hist = meaning.history_before or tuple(history)
        return BidMeaning(seat=meaning.seat, call=meaning.call or call,
                          conditions=meaning.conditions,
                          history_before=hist)
    if isinstance(meaning, Mapping) and "seat" in meaning:
        hist = meaning.get("history", meaning.get("history_before", history))
        return BidMeaning(seat=Seat(meaning["seat"]),
                          call=str(meaning.get("call", call)),
                          conditions=conditions_from_meaning(meaning),
                          history_before=tuple(hist))
    return BidMeaning(seat=seat, call=call,
                      conditions=conditions_from_meaning(meaning),
                      history_before=tuple(history))


def _normalize_meanings(auction: Sequence[Call],
                        meanings: Optional[Union[Sequence[MeaningLike],
                                                  Mapping[int, MeaningLike]]],
                        dealer: Seat) -> List[BidMeaning]:
    if meanings is None:
        return []
    if isinstance(meanings, (str, bytes)):
        raise TypeError(
            "meanings must be a sequence with one entry per call, not a "
            "single string")
    if isinstance(meanings, Mapping):
        if not all(isinstance(k, int) for k in meanings):
            raise TypeError(
                "meanings mapping must be keyed by auction index")
        seq: List[MeaningLike] = [None] * len(auction)
        for idx, val in meanings.items():
            if not 0 <= int(idx) < len(auction):
                raise IndexError("meaning index %d out of range" % idx)
            seq[int(idx)] = val
        meanings = seq
    meanings = list(meanings)
    if len(meanings) != len(auction):
        raise ValueError(
            "meanings has %d entries but auction has %d calls; pass one "
            "meaning per call (use None for calls you do not want to constrain)"
            % (len(meanings), len(auction)))

    out: List[BidMeaning] = []
    for i, (call, meaning) in enumerate(zip(auction, meanings)):
        if meaning is None:
            continue
        seat = Seat((dealer.value + i) % 4)
        out.append(_meaning_to_record(meaning, seat, str(call), auction[:i]))
    return out


def meanings_from_explanations(
        auction: Sequence[Call],
        explanations: Sequence[MeaningLike],
        dealer: Seat = Seat.NORTH) -> List[Optional[BidMeaning]]:
    """Turn a per-call explanation list into aligned ``BidMeaning`` objects."""
    if len(explanations) != len(auction):
        raise ValueError("explanations and auction must have the same length")
    out: List[Optional[BidMeaning]] = []
    for i, (call, exp) in enumerate(zip(auction, explanations)):
        if exp is None:
            out.append(None)
            continue
        seat = Seat((dealer.value + i) % 4)
        out.append(BidMeaning(
            seat=seat,
            call=str(call),
            conditions=conditions_from_meaning(exp),
            history_before=tuple(auction[:i]),
        ))
    return out


# ---------------------------------------------------------------------------
# Deal sampling
# ---------------------------------------------------------------------------
_HAND_FEATURE_KEYS: Optional[set] = None


def _hand_feature_keys() -> set:
    """Keys produced by the hand-only feature extractor (computed once)."""
    global _HAND_FEATURE_KEYS
    if _HAND_FEATURE_KEYS is None:
        sample = Hand([Card(s, r) for s in Suit for r in Rank][:13])
        _HAND_FEATURE_KEYS = set(
            BridgeFeatures.extract_hand_features(sample).keys())
    return _HAND_FEATURE_KEYS


def _conditions_match(hand: Hand, conditions: Sequence[RuleCondition],
                      history: Sequence[Call], seat: Seat, dealer: Seat,
                      vuln: int) -> bool:
    if not conditions:
        return True
    hand_feats = BridgeFeatures.extract_hand_features(hand)
    hand_keys = _hand_feature_keys()

    remaining: List[RuleCondition] = []
    for c in conditions:
        if c.key in hand_keys:
            if not c.evaluate(hand_feats):
                return False
        else:
            remaining.append(c)
    if not remaining:
        return True
    feats = BridgeFeatures.extract_all(hand, list(history), seat, dealer, vuln)
    return all(c.evaluate(feats) for c in remaining)


def _seat_constraints(meanings: Sequence[BidMeaning]) -> Dict[Seat, List[
        Tuple[Tuple[Call, ...], List[RuleCondition]]]]:
    out: Dict[Seat, List[Tuple[Tuple[Call, ...], List[RuleCondition]]]] = {
        s: [] for s in Seat}
    for m in meanings:
        if m.conditions:
            out[m.seat].append((m.history_before, list(m.conditions)))
    return out


def _tightness(constraints: Sequence[Tuple[Sequence[Call],
                                           Sequence[RuleCondition]]]) -> float:
    """Rough ordering score: larger means harder to satisfy."""
    t = 0.0
    for _, conds in constraints:
        for c in conds:
            key = str(c.key)
            op = str(c.op)
            val = c.value
            if key == "hcp" and isinstance(val, (int, float)):
                if op in (">=", ">"):
                    t += max(0.0, float(val) - 5.0) / 10.0
                elif op in ("<=", "<"):
                    t += max(0.0, 37.0 - float(val)) / 20.0
                elif op == "==":
                    t += 2.0
                else:
                    t += 0.7
            elif key.endswith("_len") and isinstance(val, (int, float)):
                t += float(val) / 4.0
            elif key in ("is_balanced", "balanced") and val is True:
                t += 2.5
            elif key.endswith("_has_ace") and val is True:
                t += 1.0
            else:
                t += 0.5
    return t


def _normalize_known_hands(
        known_hands: Optional[Union[Hand, Mapping[Seat, Hand]]],
        known_seat: Optional[Seat]) -> Dict[Seat, List[Card]]:
    if known_hands is None:
        return {}
    if isinstance(known_hands, Hand):
        if known_seat is None:
            raise ValueError("known_seat is required when known_hands is a Hand")
        known_hands = {Seat(known_seat): known_hands}
    out: Dict[Seat, List[Card]] = {}
    seen: Dict[Tuple[Suit, Rank], Seat] = {}
    for seat, hand in known_hands.items():
        seat = Seat(seat)
        cards = list(hand.cards)
        if len(cards) > 13:
            raise ValueError("known hand for %s has more than 13 cards" % seat)
        for card in cards:
            key = (card.suit, card.rank)
            if key in seen:
                raise ValueError("card %r is assigned to both %s and %s"
                                 % (card, seen[key], seat))
            seen[key] = seat
        out[seat] = cards
    return out


def _all_cards() -> List[Card]:
    return [Card(s, r) for s in Suit for r in Rank]


def _sample_deals_from_records(
        records: Sequence[BidMeaning],
        known_hands: Optional[Union[Hand, Mapping[Seat, Hand]]],
        *,
        known_seat: Optional[Seat],
        dealer: Seat,
        vuln: int,
        n_samples: int,
        seed: int,
        max_attempts: Optional[int],
        strict_known: bool,
        stats: Optional[SampleStats],
) -> List[Deal]:
    dealer = Seat(dealer)
    if n_samples <= 0:
        return []
    if max_attempts is None:
        max_attempts = max(1000, 500 * n_samples)

    constraints = _seat_constraints(records)
    known = _normalize_known_hands(known_hands, known_seat)

    known_count = sum(len(cards) for cards in known.values())
    known_keys = {(c.suit, c.rank) for cards in known.values() for c in cards}
    deck = [c for c in _all_cards() if (c.suit, c.rank) not in known_keys]
    if len(deck) != 52 - known_count:
        raise AssertionError("card accounting error")

    need = {s: 13 - len(known.get(s, [])) for s in Seat}
    if any(v < 0 for v in need.values()):
        raise ValueError("a known hand has more than 13 cards")
    if sum(need.values()) != len(deck):
        raise ValueError("known cards do not account for the full deal")

    # Fully known seats are fixed. Deal the most constrained seats first so
    # that tight hands are sampled before the deck has been eaten into.
    sampled_seats = [s for s in Seat if need[s] > 0]
    sampled_seats.sort(key=lambda s: _tightness(constraints[s]), reverse=True)

    rng = random.Random(seed)
    sample_stats = stats if stats is not None else None
    if sample_stats is not None:
        sample_stats.requested = n_samples
        sample_stats.produced = 0
        sample_stats.deal_attempts = 0
        sample_stats.hand_attempts = 0
        sample_stats.seat_failures = {}

    deals: List[Deal] = []
    failures: Counter = Counter()
    inner_cap = 2000
    fail_limit = max(5000, 50 * n_samples)

    attempt = 0
    while len(deals) < n_samples and attempt < max_attempts:
        attempt += 1
        if sample_stats is not None:
            sample_stats.deal_attempts = attempt
        rng.shuffle(deck)
        remaining = list(deck)
        hands: Dict[Seat, Hand] = {}

        ok = True
        # Fixed / partially fixed seats that need no sampling.
        for seat in Seat:
            if need[seat] == 0:
                hands[seat] = Hand(list(known.get(seat, [])))
                if strict_known and constraints[seat]:
                    if not all(_conditions_match(
                            hands[seat], conds, hist, seat, dealer, vuln)
                            for hist, conds in constraints[seat]):
                        ok = False
                        break
        if not ok:
            continue

        for idx, seat in enumerate(sampled_seats):
            need_n = need[seat]
            base_cards = list(known.get(seat, []))
            last = idx == len(sampled_seats) - 1

            if last:
                # All remaining cards belong to this seat.
                candidate_cards = base_cards + remaining
                if len(candidate_cards) != 13:
                    raise AssertionError("last seat did not receive 13 cards")
                candidate = Hand(candidate_cards)
                if constraints[seat] and not all(
                        _conditions_match(candidate, conds, hist, seat,
                                          dealer, vuln)
                        for hist, conds in constraints[seat]):
                    failures[str(seat)] += 1
                    if failures[str(seat)] >= fail_limit:
                        raise RuntimeError(
                            "could not sample a hand for %s after %d tries; "
                            "its meanings appear unsatisfiable (or conflict "
                            "with the known cards / other seats)" %
                            (seat, failures[str(seat)]))
                    ok = False
                    break
                hands[seat] = candidate
                remaining = []
                continue

            accepted = None
            for _ in range(inner_cap):
                if sample_stats is not None:
                    sample_stats.hand_attempts += 1
                rng.shuffle(remaining)
                candidate_cards = base_cards + remaining[:need_n]
                candidate = Hand(candidate_cards)
                if not constraints[seat] or all(
                        _conditions_match(candidate, conds, hist, seat,
                                          dealer, vuln)
                        for hist, conds in constraints[seat]):
                    accepted = candidate
                    break
            if accepted is None:
                failures[str(seat)] += inner_cap
                if failures[str(seat)] >= fail_limit:
                    raise RuntimeError(
                        "could not sample a hand for %s after ~%d tries; its "
                        "meanings appear unsatisfiable (or conflict with the "
                        "known cards / other seats)" %
                        (seat, failures[str(seat)]))
                ok = False
                break
            hands[seat] = accepted
            chosen = set(accepted.cards)
            # Keep only the cards that were actually used by this seat.
            remaining = [c for c in remaining if c not in chosen]

        if ok and len(hands) == 4 and all(len(h.cards) == 13
                                          for h in hands.values()):
            deals.append(Deal(hands, dealer, vuln))

    if len(deals) < n_samples:
        detail = ", ".join("%s=%d" % (k, v) for k, v in failures.items())
        raise RuntimeError(
            "produced %d/%d deals in %d attempts%s; check the meanings or "
            "raise max_attempts" %
            (len(deals), n_samples, attempt,
             (" (seat failures: " + detail + ")") if detail else ""))
    if sample_stats is not None:
        sample_stats.produced = len(deals)
        sample_stats.seat_failures = dict(failures)
    return deals


def sample_deals_from_meanings(
        meanings: Sequence[Union[BidMeaning, Mapping[str, Any]]],
        known_hands: Optional[Union[Hand, Mapping[Seat, Hand]]] = None,
        *,
        known_seat: Optional[Seat] = None,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
        n_samples: int = 200,
        seed: int = 0,
        max_attempts: Optional[int] = None,
        strict_known: bool = False,
        stats: Optional[SampleStats] = None,
) -> List[Deal]:
    """Sample deals from explicit ``BidMeaning`` records.

    This is the lower-level entry point: each record already carries its seat,
    call and the auction prefix it was made in, so no separate auction is
    needed. Use :func:`sample_deals_from_auction` when you have one meaning per
    call in an auction.
    """
    records: List[BidMeaning] = []
    for item in meanings:
        if isinstance(item, BidMeaning):
            records.append(item)
        elif isinstance(item, Mapping) and "seat" in item:
            records.append(_meaning_to_record(
                item, Seat(item["seat"]), str(item.get("call", "")),
                tuple(item.get("history", item.get("history_before", ())))))
        else:
            raise TypeError(
                "sample_deals_from_meanings expects BidMeaning records or "
                "mappings containing 'seat', got %r" % (item,))
    return _sample_deals_from_records(
        records, known_hands, known_seat=known_seat, dealer=dealer,
        vuln=vuln, n_samples=n_samples, seed=seed,
        max_attempts=max_attempts, strict_known=strict_known, stats=stats)


def sample_deals_from_auction(
        auction: Sequence[Call],
        meanings: Optional[Union[Sequence[MeaningLike],
                                  Mapping[int, MeaningLike]]] = None,
        known_hands: Optional[Union[Hand, Mapping[Seat, Hand]]] = None,
        *,
        known_seat: Optional[Seat] = None,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
        n_samples: int = 200,
        seed: int = 0,
        max_attempts: Optional[int] = None,
        strict_known: bool = False,
        stats: Optional[SampleStats] = None,
) -> List[Deal]:
    """Sample deals consistent with every call's meaning and the known cards.

    Parameters
    ----------
    auction:
        Calls in order. Passes/doubles may carry a meaning too; any of them can
        be ``None`` to leave that call unconstrained.
    meanings:
        One entry per auction call (or an ``{index: meaning}`` mapping). Each
        entry may be text (``"hcp >= 12, spade_len >= 5"``), a list of
        ``RuleCondition``, a ``BidResultWithExplanation`` / ``BidExplanation`` /
        ``TreeBidExplanation``, or a ``BidMeaning``. ``None`` skips the call.
    known_hands:
        A mapping from seat to a full or partial ``Hand``. A single ``Hand``
        is accepted together with ``known_seat``. Cards in a hand with fewer
        than 13 cards are treated as known and the rest are sampled.
    n_samples:
        Number of complete deals to return.
    seed:
        Seed for the local ``random.Random`` instance.
    max_attempts:
        Cap on complete-deal attempts. Defaults to ``max(1000, 500*n_samples)``.
    strict_known:
        Check completely known hands against their own meanings too. By default
        they are trusted as ground truth.
    stats:
        Optional ``SampleStats`` object filled in with attempt counts.

    Returns
    -------
    list[Deal]
        Deals with all four hands complete.

    Raises
    ------
    RuntimeError
        If the constraints appear unsatisfiable or the attempt budget runs out.
    """
    auction = list(auction)
    records = _normalize_meanings(auction, meanings, dealer)
    return _sample_deals_from_records(
        records, known_hands, known_seat=known_seat, dealer=dealer,
        vuln=vuln, n_samples=n_samples, seed=seed,
        max_attempts=max_attempts, strict_known=strict_known, stats=stats)


# ---------------------------------------------------------------------------
# Contract helpers
# ---------------------------------------------------------------------------
def parse_contract(contract: str,
                   declarer: Union[Seat, str, None] = None) -> ContractSpec:
    """Parse ``"4S"``, ``"3NT"``, ``"5DX"`` or ``"6HXX"`` plus a declarer."""
    text = str(contract).strip().upper().replace(" ", "")
    m = re.match(r"^([1-7])(NT|N|C|D|H|S)(XX|X)?$", text)
    if not m:
        raise ValueError("bad contract %r (expected e.g. '4S', '3NT', '5DX')"
                         % (contract,))
    if declarer is None:
        raise ValueError("declarer is required when parsing a contract string")
    level, strain_s, suffix = m.groups()
    strain = Strain.NT if strain_s in ("NT", "N") else {
        "C": Strain.CLUBS, "D": Strain.DIAMONDS,
        "H": Strain.HEARTS, "S": Strain.SPADES}[strain_s]
    doubled = 2 if suffix == "XX" else 1 if suffix == "X" else 0
    return ContractSpec(int(level), strain, _seat_name(declarer), doubled)


def contract_from_auction(auction: Sequence[Call],
                          dealer: Seat = Seat.NORTH
                          ) -> Optional[ContractSpec]:
    """Return the contract the auction reached, or ``None`` if passed out.

    Unlike ``PartialState.get_contract`` this accepts an incomplete auction,
    which is convenient when you want to ask "what is the probability this
    contract makes?" before the last pass is appended.
    """
    dealer = Seat(dealer)
    last_bid: Optional[Call] = None
    last_bid_seat: Optional[Seat] = None
    doubled = 0
    curr = dealer
    for call in auction:
        if call.type == CallType.BID:
            last_bid = call
            last_bid_seat = curr
            doubled = 0
        elif call.type == CallType.DOUBLE:
            doubled = 1
        elif call.type == CallType.REDOUBLE:
            doubled = 2
        curr = Seat((curr.value + 1) % 4)

    if last_bid is None or last_bid_seat is None:
        return None

    partnership = (last_bid_seat, last_bid_seat.partner)
    # Declarer is the first player of the winning partnership who bid the
    # strain, not necessarily the last bidder.
    curr = dealer
    declarer = last_bid_seat
    for call in auction:
        if (call.type == CallType.BID and call.strain == last_bid.strain
                and curr in partnership):
            declarer = curr
            break
        curr = Seat((curr.value + 1) % 4)
    return ContractSpec(last_bid.level, last_bid.strain, declarer, doubled)


def _coerce_contract(contract: Union[str, ContractSpec, Tuple, Call],
                     declarer: Optional[Union[Seat, str]] = None,
                     doubled: Optional[int] = None) -> ContractSpec:
    if isinstance(contract, ContractSpec):
        spec = contract
    elif isinstance(contract, str):
        if declarer is None:
            raise ValueError(
                "declarer is required when contract is a string; pass "
                "declarer=Seat.SOUTH (or use auction_result_probabilities(), "
                "which can infer it from the auction)")
        spec = parse_contract(contract, declarer)
    elif isinstance(contract, Call):
        if contract.type != CallType.BID:
            raise ValueError("contract must be a bid, not %r" % (contract,))
        if declarer is None:
            raise ValueError("declarer is required when contract is a Call")
        spec = ContractSpec(contract.level, contract.strain,
                            _seat_name(declarer), 0)
    elif isinstance(contract, (tuple, list)) and len(contract) == 4:
        level, strain, decl, dbl = contract
        spec = ContractSpec(int(level), _strain_name(strain),
                            _seat_name(decl), int(dbl))
    else:
        raise TypeError("unsupported contract %r" % (contract,))

    if declarer is not None:
        spec = ContractSpec(spec.level, spec.strain, _seat_name(declarer),
                            spec.doubled)
    if doubled is not None:
        spec = ContractSpec(spec.level, spec.strain, spec.declarer, doubled)
    return spec


# ---------------------------------------------------------------------------
# DDS result probabilities
# ---------------------------------------------------------------------------
def _trick_summary(tables: Sequence[Dict[Tuple[Strain, Seat], int]],
                   strain: Strain, declarer: Seat) -> Dict[str, Any]:
    counts: Counter = Counter()
    for table in tables:
        counts[int(table[(strain, declarer)])] += 1
    n = sum(counts.values())
    dist = {tricks: counts[tricks] / n for tricks in sorted(counts)}
    return {
        "n_samples": n,
        "expected_tricks": sum(t * c for t, c in counts.items()) / n,
        "trick_counts": dict(sorted(counts.items())),
        "trick_distribution": dist,
    }


def dd_trick_distribution(deals: Sequence[Deal],
                          strain: Union[Strain, str, int],
                          declarer: Union[Seat, str]) -> Dict[str, Any]:
    """Double-dummy trick distribution for one strain/declarer pair."""
    tables = DDSolver.solve_dd_tables_batch(list(deals))
    return _trick_summary(tables, _strain_name(strain), _seat_name(declarer))


def dd_result_probabilities(
        deals: Sequence[Deal],
        contract: Union[str, ContractSpec, Tuple, Call],
        *,
        declarer: Optional[Union[Seat, str]] = None,
        doubled: Optional[int] = None,
        vuln: int = Vulnerability.NONE) -> Dict[str, Any]:
    """Score ``contract`` on every deal and aggregate the outcomes with DDS.

    The contract's declarer is fixed. For each deal the double-dummy trick
    count determines whether the contract makes, the duplicate score, and the
    NS score (from North-South's point of view).
    """
    if not deals:
        raise ValueError("deals must be non-empty")
    spec = _coerce_contract(contract, declarer, doubled)
    tables = DDSolver.solve_dd_tables_batch(list(deals))

    target = spec.target_tricks
    declarer_vuln = Vulnerability.is_vulnerable(vuln, spec.declarer)
    ns_declaring = spec.declarer in (Seat.NORTH, Seat.SOUTH)

    trick_counts: Counter = Counter()
    score_counts: Counter = Counter()
    ns_score_counts: Counter = Counter()
    made = 0
    for table in tables:
        tricks = int(table[(spec.strain, spec.declarer)])
        s = duplicate_score(spec.contract_str, declarer_vuln, tricks)
        ns_score = s if ns_declaring else -s
        trick_counts[tricks] += 1
        score_counts[s] += 1
        ns_score_counts[ns_score] += 1
        if tricks >= target:
            made += 1

    n = len(tables)
    return {
        **spec.to_dict(),
        "declarer_vulnerable": declarer_vuln,
        "n_samples": n,
        "target_tricks": target,
        "made_count": made,
        "down_count": n - made,
        "make_probability": made / n,
        "expected_tricks": sum(t * c for t, c in trick_counts.items()) / n,
        "trick_counts": dict(sorted(trick_counts.items())),
        "trick_distribution": {
            t: trick_counts[t] / n for t in sorted(trick_counts)},
        "score_counts": dict(sorted(score_counts.items())),
        "score_distribution": {
            s: score_counts[s] / n for s in sorted(score_counts)},
        "ns_score_counts": dict(sorted(ns_score_counts.items())),
        "ns_score_distribution": {
            s: ns_score_counts[s] / n for s in sorted(ns_score_counts)},
        "expected_score_declaring_side":
            sum(s * c for s, c in score_counts.items()) / n,
        "expected_score_ns":
            sum(s * c for s, c in ns_score_counts.items()) / n,
    }


def auction_result_probabilities(
        auction: Sequence[Call],
        meanings: Optional[Union[Sequence[MeaningLike],
                                  Mapping[int, MeaningLike]]] = None,
        known_hands: Optional[Union[Hand, Mapping[Seat, Hand]]] = None,
        *,
        known_seat: Optional[Seat] = None,
        dealer: Seat = Seat.NORTH,
        vuln: int = Vulnerability.NONE,
        n_samples: int = 200,
        seed: int = 0,
        max_attempts: Optional[int] = None,
        strict_known: bool = False,
        contract: Optional[Union[str, ContractSpec, Tuple, Call]] = None,
        declarer: Optional[Union[Seat, str]] = None,
        doubled: Optional[int] = None,
        include_dd_table: bool = False,
        return_deals: bool = False,
        stats: Optional[SampleStats] = None,
) -> Dict[str, Any]:
    """End-to-end: sample deals from the auction, then score with DDS.

    If ``contract`` is omitted, the contract is taken from the auction (and the
    auction may be incomplete; it only needs a bid). If the auction was passed
    out, the result is ``{"passed_out": True, ...}`` with zero scores.

    Set ``include_dd_table=True`` to add mean trick counts for all 5 strains
    and 4 declarers (20 cells) under ``result["dd_table"]``. Set
    ``return_deals=True`` to include the sampled ``Deal`` objects.
    """
    auction = list(auction)
    if not auction and contract is None:
        raise ValueError("an empty auction has no contract; pass contract=")

    spec: Optional[ContractSpec]
    if contract is None:
        spec = contract_from_auction(auction, dealer)
        if spec is not None:
            if declarer is not None:
                spec = ContractSpec(spec.level, spec.strain,
                                    _seat_name(declarer), spec.doubled)
            if doubled is not None:
                spec = ContractSpec(spec.level, spec.strain, spec.declarer,
                                    doubled)
    else:
        # A bare contract string does not name a declarer; take the auction's
        # declarer (and doubling) unless the caller overrides them.
        if declarer is None or doubled is None:
            auction_spec = contract_from_auction(auction, dealer)
            if auction_spec is None:
                raise ValueError(
                    "cannot infer declarer/doubling from an auction with no "
                    "bid; pass declarer=... (and doubled=...) explicitly")
            if declarer is None:
                declarer = auction_spec.declarer
            if doubled is None:
                doubled = auction_spec.doubled
        spec = _coerce_contract(contract, declarer, doubled)

    deals = sample_deals_from_auction(
        auction, meanings, known_hands, known_seat=known_seat,
        dealer=dealer, vuln=vuln, n_samples=n_samples, seed=seed,
        max_attempts=max_attempts, strict_known=strict_known, stats=stats)

    if spec is None:
        result: Dict[str, Any] = {
            "passed_out": True,
            "n_samples": len(deals),
            "expected_score_ns": 0.0,
            "expected_score_declaring_side": 0.0,
        }
    else:
        result = dd_result_probabilities(deals, spec, vuln=vuln)
        result["passed_out"] = False

    if include_dd_table:
        tables = DDSolver.solve_dd_tables_batch(deals)
        table_out: Dict[str, Dict[str, Any]] = {}
        for strain in Strain:
            strain_out: Dict[str, Any] = {}
            for seat in Seat:
                counts: Counter = Counter(
                    int(t[(strain, seat)]) for t in tables)
                n = len(tables)
                strain_out[str(seat)] = {
                    "expected_tricks": sum(t * c for t, c
                                           in counts.items()) / n,
                    "trick_counts": dict(sorted(counts.items())),
                    "trick_distribution": {
                        t: counts[t] / n for t in sorted(counts)},
                }
            table_out[str(strain)] = strain_out
        result["dd_table"] = table_out

    if stats is not None:
        result["sampling"] = stats.to_dict()
    if return_deals:
        result["deals"] = deals
    return result
