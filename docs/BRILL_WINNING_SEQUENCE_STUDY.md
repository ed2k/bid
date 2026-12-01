# Study: learning from remote Brill's winning sequences

Companion to [`REMOTE_BRILL_GAP_ANALYSIS.md`](./REMOTE_BRILL_GAP_ANALYSIS.md) and [`DD_PREDICTOR_FEASIBILITY.md`](./DD_PREDICTOR_FEASIBILITY.md). Question: do Brill's winning auctions contain repeatable calls/conventions we can copy into `system/brill_jps_diff.dsl`?

## Method

- Used the 1,300 Brill decisions in the 144 replayed boards. Each has Brill's call, its `requires` condition string, the exact auction prefix, and the final DD-scored result. The repo retains only the 49 big-loss boards' detailed records in [`data/brill_big_losses.json`](../data/brill_big_losses.json) (filter metadata embedded); the study itself used the full 144-board replay.
- Replayed **every Brill decision with our current system on the same hand and auction prefix** via `DecisionNet.best_call` / `DiffDSLNet.explain_hand`, producing 1,300 paired (Brill call → our call, our firing rule) records: `/tmp/brill_position_compare.json`.
- Grouped disagreements by `requires` and by board outcome (Brill ≥5 IMP win, ≤−5 loss, tie), then tested the most systematic differences as candidate DSL rules on the inspected boards and on three fresh unseen seeds (`28619/62278/84521`).

## Findings

### 1. Disagreement rate does not identify winning boards

| Outcome | Brill decisions | Disagreements |
| :--- | ---: | ---: |
| Brill wins ≥5 IMP | 440 | 155 (35%) |
| Brill loses ≤−5 IMP | 106 | 40 (38%) |
| Ties | 754 | 194 (26%) |

Brill's calls are standard openings/passes most of the time: `PASS` (empty/`hcp < 12 and not shapeopenings`/`makessense`), `1D/1C/1S/1H` shape or light openings, `1NT` 15–17 balanced. The conditions enriched on wins are these same ordinary rules — there is no distinctive "winning sequence" idiom (e.g. no special slam or squeeze sequence) that our system simply lacks.

### 2. Systematic differences that were tested

| # | Brill pattern | Our call | Boards | Mimic rule | Result |
| :-- | :--- | :--- | ---: | :--- | :--- |
| 1 | Open `1C` with 13–14 HCP and 4–5 clubs (`clublongest` / `4=3=3=3`) | `1NT` via `BD_open_uncont_P159` | 6 big Brill wins | New priority-20 `1C` rule (12–14 or 13–14 HCP, `club_len >= 4`) | **Rejected:** diagnostic net +6 / +17 IMP worse for us |
| 2 | Open `1NT` with 15–16 HCP and a 5+ minor/major | `2C` via `BD_open_uncont_P179_JPS_G4_losing_trick_count_8_2C` | 2 big Brill wins | Priority-12 `1NT` rule overriding the JPS `2C` refinement | Diagnostic **−20 IMP** for Brill (196→172, 74→74, 103→107) but **0 of 144** fresh boards changed → **not adopted** (no out-of-sample evidence, and it would override a Val2500-accepted refinement) |
| 3 | `PASS` where we make light `2D`/`2S`/`1H` overcalls | 2D/2S/1H via `BD_later_cont_P396`, `P330`, `P84_JPS_*`, etc. | 28 big Brill wins | No safe rule found: those calls occur inside auctions where the final contract differs for many reasons | Not adopted |
| 4 | `2D` showing 5–5 majors (`spades/hearts >= 5`, `totalpoints >= 8`) | `2S` via `R6_MICHAELS_COMP_2S` | 2 big Brill wins | Convention-level difference; changing one call would break the partnership's Michaels agreement | Not adopted |

### 3. Why copy-paste mimicry fails here

- The team match replays the same 52 cards at two tables with the sides swapped. A Brill call on, say, the North hand at table 1 and our call on the *same* North hand at table 2 occur in different auctions (different partner/opponent calls), so the same call need not produce the same contract.
- The `1NT` mimic that helped the inspected boards never fired on the fresh seeds — the hand pattern is rare — so its 20-IMP diagnostic gain is entirely seed-specific.
- This reproduces the earlier pattern: four new rules fired on 1/144 boards; DD-feature rules regressed; the only durable gains came from narrow observable predicates (`opp_bid_count`, `4NT` instead of a direct slam).

## Conclusion

**No rule adjustments were adopted from this study.** Brill's advantage is system-wide auction coherence (strain/level decisions across many calls), not a handful of idioms that can be copied into isolated rules. Mimicking individual calls either hurts, never fires out-of-sample, or conflicts with existing conventions.

The productive direction remains:
1. Use `--bayes-b hybrid` (‑99 IMP/144 on the first diagnostic set) and improve its rollout/opponent modelling.
2. Only add rules for predicates that are directly observable at the table and validated on fresh paired seeds (as already done for `R11 → 4NT` and `R9_COMP_FIT9_4S`).
3. If mimicry is revisited, harvest 1,000+ boards and mine **sequences** with counterfactual DD scoring (`brill_dagger_dd.py`, `dagger_cont_miner.py`) rather than single-call agreement — the 144-board sample has too few occurrences of any one pattern.

Raw data: `/tmp/brill_position_compare.json`; candidate DSLs `/tmp/brill_jps_diff_mimic1c.dsl`, `/tmp/brill_jps_diff_mimic1nt.dsl`. The repository's `system/brill_jps_diff.dsl` was not changed by this study.
