# Brill-style explanation for our bids

Our bidder can now return the same useful fields Brill's `/bid` returns. The
existing call-only interface is unchanged — `actions()`, `best_call()` and
`choose_call()` still return `Call` objects and are used by `BiddingArena` /
`PIDMEngine`. Use the new `bid_with_explanation()` when you need an explanation.

## Result type

[`BidResultWithExplanation`](../src/bid/bid_result.py):

| Field | Meaning |
| :--- | :--- |
| `bid` | The chosen call, in our canonical form (`1NT`, `PASS`, `X`, …) |
| `means` | Human-readable summary: `rule_id (priority N)`; belief overrides append the belief rule and reason |
| `requires` | The DSL conditions that fired, joined with ` and ` (same shape as Brill's `requires`) |
| `explanation` | Combined `means :: requires`, matching Brill's combined string layout |
| `rule_id`, `priority`, `fallback` | Raw rule provenance |
| `raw` | `conditions`, `vetoed_rules`, `partner_hcp_est`, `value_est_imps`, `call_idx` |
| `to_dict()` | JSON-friendly copy of all of the above |

Note: our call strings are the repo canonical ones (`1NT` where Brill emits
`1N`, `PASS` where Brill emits `P`). Convert with `bid.brill.convert` if you
need wire-format parity.

## Usage

```python
from bid.eval_vs_dds import load_decision_net_dsl
from bid.models import Seat

net = load_decision_net_dsl("system/brill_jps_diff.dsl")
r = net.bid_with_explanation(hand, history, Seat.NORTH, dealer, vuln)
print(r.bid, "|", r.means, "|", r.requires, "|", r.explanation)
```

Available on:

- [`DecisionNet`](../src/bid/decision_net.py) — deterministic DSL rules
- [`DiffDSLNet`](../src/bid/diff_dsl_net.py) — differentiable net, same rule conditions
- [`BayesianSingleDummyBidder`](../src/bid/bayesian_search.py) — includes SD/DD rollout metadata via the underlying `BidExplanation`
- [`BeliefStateBidder`](../src/bid/belief_bidder.py) — appends the belief-rule reason

The method is guaranteed to return the same call as `best_call()` on the same
position (there is an assertion on the deterministic path). Tests:
`tests/test_bid_result.py`.
