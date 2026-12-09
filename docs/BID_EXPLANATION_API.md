# Brill-style explanation for our bids

Our bidder can now return the same useful fields Brill's `/bid` returns. The
existing call-only interface is unchanged — `actions()`, `best_call()` and
`choose_call()` still return `Call` objects and are used by `BiddingArena` /
`PIDMEngine`. Use the new `bid_with_explanation()` when you need an explanation.

## Result type

[`BidResultWithExplanation`](../src/bid/bid_result.py):

| Field | Meaning |
| :--- | :--- |
| `bid` | The chosen call, in canonical repo form (`1NT`, `PASS`, `X`, …); `to_brill_dict()` converts to Brill wire form (`1N`, `P`, `X`, …) |
| `alert` | Boolean artificial/conventional alert flag inferred from `AuctionBeliefState` |
| `means` | Human-readable summary (`rule_id (priority N)` or contextual auction meaning; belief overrides append the belief rule and reason) |
| `requires` | DSL conditions translated into Brill expression syntax (`hcp`, `totalpoints`, `losers`, `S/H/D/C`, `balanced`) joined with ` and ` |
| `explanation` | Combined `means :: cond1, cond2, ...` matching Brill's `/bid` string layout |
| `ruleSet` (`rule_set`) | Tree node / contextual auction rule set name |
| `rule_id`, `priority`, `fallback` | Raw rule provenance |
| `raw` | `conditions`, `vetoed_rules`, `partner_hcp_est`, `value_est_imps`, `call_idx` |
| `to_dict()` / `to_brill_dict()` | JSON-friendly copy (`to_brill_dict()` matches Brill `/bid`: `bid`, `alert`, `means`, `requires`, `explanation`, `ruleSet`) |

Note: `SeatApiEngine.bid()` returns the `to_brill_dict()` shape directly (`1N`, `P`, `X`, …) alongside `model` and `candidates`.

## Usage

```python
from bid.eval_vs_dds import load_bidding_system
from bid.models import Seat

net = load_bidding_system("system/brill_jps_diff.tdsl")
r = net.bid_with_explanation(hand, history, Seat.NORTH, dealer, vuln)
print(r.to_brill_dict())
```

Available on:

- [`DecisionNet`](../src/bid/decision_net.py) — deterministic DSL rules
- [`DiffDSLNet`](../src/bid/diff_dsl_net.py) — differentiable net, same rule conditions
- [`BayesianSingleDummyBidder`](../src/bid/bayesian_search.py) — includes SD/DD rollout metadata via the underlying `BidExplanation`
- [`BeliefStateBidder`](../src/bid/belief_bidder.py) — supports TreeDSL, DiffDSLNet, belief rules, and `HYB_FALLBACK`
- [`BridgeLLMAgent`](../src/bid/bridge_llm.py) / [`BridgeLLMHybridAgent`](../src/bid/bridge_llm_hybrid.py) — contextual `AuctionBeliefState` Brill explanations for neural bids

## Explanation vs. Actual Hand Consistency Verification

When all 13 cards of opponent hands are known (e.g. after dummy appears plus full card play in `SeatApiEngine.play()`, or post-board in `eval_bridge_llm.py`), you can verify bid explanations (`requires`) and contextual `AuctionBeliefState` bounds against the actual hands:

- `check_requires_against_hand(requires, hand)` — evaluates Brill `requires` expressions (`hcp`, `totalpoints`, `losers`, `controls`, `S/H/D/C`, `balanced`, `and`/`or`/`|`, nested parens) against a 13-card `Hand` and returns unmet clauses.
- `check_auction_consistency(hands_by_seat, calls, dealer, vuln, *, explanations=None, seats=None, hcp_slack=0)` — skips incomplete hands (`< 13` distinct cards) and returns a `BidConsistencyReport` (`checked_seats`, `total_calls_checked`, `consistent_calls`, `consistency_rate`, `is_consistent`, `issues`).
- `SeatApiEngine.play()` automatically attaches `"opponentConsistency"` whenever both opponent hands (13 distinct cards each) are reconstructible from the request + play history (including `boardOver: True`).
- `play_full_board` / `evaluate_duplicate_match` in [eval_bridge_llm.py](../research/eval_bridge_llm.py) automatically compute `ew_consistency`, `ns_consistency`, `opp_consistency_rate`, `opp_consistency_calls`, and `opp_consistency_issues`.

The method is guaranteed to return the same call as `best_call()` on the same
position (there is an assertion on the deterministic path). Tests:
`tests/test_bid_result.py`.
