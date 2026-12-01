# Evaluation protocol (frozen)

All gap measurements against remote Brill must follow this protocol. It exists because several earlier rule changes looked good on inspected boards and changed nothing out of sample.

## Inspected / frozen seeds (must not be used to select a new change)

| Set | Seeds | Used for |
| :--- | :--- | :--- |
| Original diagnostic | `7, 42, 99` | historical baselines |
| Original unseen, now inspected | `101, 202, 303` | losing-board catalogue |
| Gate | `305` | Track 3 validation |
| First random 144 | `44256, 67413, 28146` | gap analysis, ablations |
| Gap-fix validation | `28619, 62278, 84521` | paired control/candidate, no rule fired |
| Tuning (new, reserved for parameter selection) | `35607, 15332, 83587` | Phase 1/2 tuning only |
| Final validation (new, untouched) | `45354, 25650, 55459` | final paired check only |

Any seed whose boards/auctions have been printed or analysed is inspected forever. Use fresh random seeds for any further round.

## Measurement rules

1. Duplicate team match via [`research/team_match.py`](../research/team_match.py) with `--remote-a`, 48 boards per seed, three seeds = 144 boards. Use one shared Brill response cache across all runs in a comparison so request counts stay comparable.
2. Run both modes: deterministic rules and `--bayes-b --bayes-mode hybrid --opp-prior auto` (or the explicit opponent setting under test).
3. Always save `--dump` JSON per seed. Compare candidates to the control with `research/paired_diff.py` on identical seeds; paired board deltas are the decision statistic, not two independent t-statistics.
4. Adopt a change only when: (a) paired gain ≥20 IMP over 144 **unseen** boards, (b) no regression on `HeldOut2500`, (c) the change has a non-zero firing count on those boards (a zero-firing "gain" is not evidence).
5. Record DSL SHA-256, git HEAD, seeds, cache path and raw dumps alongside any result.

## Sign convention

All IMP figures are **remote Brill's net** (positive = Brill won). Our system's gain is the negation.
