# Auction sampler and DDS result probabilities

`bid.auction_sampler` turns an auction's *meanings* plus known cards into a set
of complete deals, then scores a contract on those deals with native DDS.

## Quick start

```python
from bid.models import Seat
from bid.brill.convert import hand_from_pbn, parse_call
from bid.auction_sampler import auction_result_probabilities

north = hand_from_pbn("AKQ82.AJ4.KT9.76")
auction = [parse_call(c) for c in
           ("1S", "PASS", "2S", "PASS", "4S", "PASS", "PASS", "PASS")]

# One entry per call. None leaves a call unconstrained.
meanings = [
    "hcp >= 12, spade_len >= 5",   # North 1S
    None,                           # East pass
    "hcp >= 6, spade_len >= 3",    # South 2S
    None,
    "hcp >= 12, spade_len >= 5",   # North 4S
    None, None, None,
]

result = auction_result_probabilities(
    auction, meanings,
    known_hands={Seat.NORTH: north},
    n_samples=500,
    seed=7,
)
print(result["contract"], result["make_probability"])
print(result["trick_distribution"])
print(result["expected_score_ns"])
```

`auction_result_probabilities` infers the final contract and declarer from the
auction. Pass `contract="4S"` (and optionally `declarer=Seat.SOUTH`) to score a
different contract.

## Meaning formats

Each `meanings[i]` is the information carried by `auction[i]`. Supported forms:

* DSL text: `"hcp >= 12, spade_len >= 5"` or `"hcp >= 12 and spade_len >= 5"`.
* A list of `RuleCondition` objects.
* A `BidResultWithExplanation` (`DecisionNet.bid_with_explanation`) or a
  `BidExplanation` (`DiffDSLNet.explain_hand`). The conditions are read from
  the explanation automatically.
* A `TreeBidExplanation` (`TreeDSL.choose_call`).
* A `BidMeaning` record, which is also what
  `meanings_from_explanations(auction, explanations)` returns.

```python
from bid.auction_sampler import meanings_from_explanations

explanations = [system.bid_with_explanation(hand, auction[:i], seat, dealer, vuln)
                for i, (hand, seat) in ...]
meanings = meanings_from_explanations(auction, explanations)
```

A completely known seat is treated as ground truth and is *not* checked against
its own meanings by default. Set `strict_known=True` to enforce them. A hand
with fewer than 13 cards is treated as a set of known cards; the rest of that
hand is sampled.

## Lower-level APIs

* `sample_deals_from_auction(auction, meanings, known_hands, ...)` — the usual
  entry point, with one meaning per call.
* `sample_deals_from_meanings(records, known_hands, ...)` — takes explicit
  `BidMeaning(seat, call, conditions, history_before)` records.
* `dd_result_probabilities(deals, contract, declarer=...)` — DDS scoring only;
  accepts a `ContractSpec`, a contract string plus declarer, or a 4-tuple.
* `dd_trick_distribution(deals, strain, declarer)` — trick distribution for one
  strain/declarer pair.
* `contract_from_auction(auction, dealer)` — final `ContractSpec`, or `None` for
  a passed-out auction.

## Output fields

`auction_result_probabilities` returns:

| field | meaning |
| --- | --- |
| `contract`, `declarer`, `doubled` | final contract |
| `make_probability` | fraction of sampled deals where DD tricks >= target |
| `trick_distribution` | `{tricks: probability}` |
| `score_distribution` | `{declaring-side score: probability}` |
| `ns_score_distribution` | `{North-South score: probability}` |
| `expected_tricks` | mean double-dummy tricks |
| `expected_score_declaring_side` | mean duplicate score for declarer's side |
| `expected_score_ns` | mean duplicate score from North-South's view |
| `dd_table` | optional, with `include_dd_table=True`: all 5 strains x 4 seats |

All scores use the repo's duplicate scoring (`bid.scoring.score`), including
vulnerability, games, slams and doubled/redoubled contracts.

## Sampling model and limits

Constraints are the *necessary* conditions from the call's firing rule, not a
full posterior over hands. The sampler deals the most constrained seats first
and rejects hands that fail any of their conditions. It raises `RuntimeError`
with per-seat failure counts when the constraints look unsatisfiable rather
than looping forever.

`SampleStats` (pass `stats=SampleStats()`) reports attempt counts:

```python
from bid.auction_sampler import SampleStats

stats = SampleStats()
deals = sample_deals_from_auction(..., stats=stats)
print(stats.to_dict())
```

For a fixed seed the sampler is deterministic. DDS itself is exact double
dummy, so the reported probabilities are conditional on the sampled set of
deals, not a single-dummy simulation.
