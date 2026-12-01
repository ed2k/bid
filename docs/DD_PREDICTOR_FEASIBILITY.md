# Feasibility: DD-trick predictor for rule gating

Step 1 of the gap-fix plan: can a model trained on exact double-dummy labels tell, from the information available at the bidding table, whether a `3NT` or `6NT` call will make? If not, adding DD-gated rules is not justified. **Result: it cannot.**

## Method

- Dataset: the 1,302 local calls in the 144 replayed boards. For every call, features are `BridgeFeatures.extract_all` over the pre-call auction, encoded by `research/gpu_arena.py` into 158 numeric inputs. The repo retains only the 49 big-loss boards' detailed records in [`data/brill_big_losses.json`](../data/brill_big_losses.json) (filter metadata embedded); the predictor experiment used the full 144-board replay.
- Labels: exact DD tricks from `DDSolver.solve_dd_table(deal)` for each of the five strains. For a bid, the label uses the **actual declarer** — the first member of the bidder's side to bid that strain — rather than the better of the two declarers. (Using the better declarer was an initial bug; it made the 11-trick `6NT` board look like a 12-trick hand.)
- Cross-validation: three folds holding out entire seeds (`44256 / 67413 / 28146`), never individual calls. Models: Ridge regression (α = 1/10/100), a small MLP regressor, and direct binary classifiers for `DD ≥ 9` and `DD ≥ 12` NT tricks.
- Evaluated on: all 48 local `3NT` calls, the five local `3NT` calls on boards where local won ≥5 IMP, the twelve where Brill won ≥5 IMP, and the three known `R11` slam positions (seed 44256 board 11 = 11 tricks; seed 505 boards 9/58 = 13 tricks).

## Results

| Model | Metric | Value |
| :--- | :--- | ---: |
| Ridge, α=10, OOF | trick MAE | 1.89 tricks |
| Ridge, α=100, OOF | 3NT-make AUC (48 calls) | 0.636 |
| MLP regressor, OOF | 3NT-make AUC | 0.663 |
| Direct `NT ≥ 9` classifier, declarer-correct labels, OOF | all NT-bid AUC | 0.467 |
| Same | 3NT subset AUC | 0.409 |
| Same | 3NT Brill-win ≥5 mean P(make) | 0.768 |
| Same | 3NT local-win ≥5 mean P(make) | 0.439 |
| Same | actual-making 3NT mean P | 0.507 |
| Same | down 3NT mean P | 0.657 (inverted) |
| Direct `NT ≥ 12` classifier, OOF | AUC (only 6 positives) | 0.428 |

Out-of-sample `6NT` positions (model trained on the 144 boards, evaluated on seed 505):

| Board | Actual NT tricks | Predicted P(12+) |
| :--- | ---: | ---: |
| `44256 b11` (the 11-trick board that lost 11 IMP) | 11 | 0.000 |
| `505 b9` (13-trick test board) | 13 | 0.001 |
| `505 b58` (13-trick test board) | 13 | 0.001 |

The two 13-trick hands are *less* likely to be predicted as making than the 11-trick hand (and all are near zero). The classifier has no usable signal at the slam threshold.

Best single symbolic feature for 3NT-make is `combined_hcp_max` (AUC 0.675), followed by `seq_combined_hcp_min` (0.652), `heart_hcp` (0.637) and `combined_hcp_min` (0.631). None is strong enough to gate a bid without large collateral damage, which is consistent with the earlier ablation where a fit-based `3NT` veto regressed by +9 IMP.

The repository's existing `dd_pred_head`/`dd_cliff_head` with `data/diff_dsl_jps.pt` was also checked: `P(9+ NT)` was 0.235–0.276 on all 48 local 3NT calls regardless of outcome, and `P(12+)` was 0.128 on the bad `6NT` board versus 0.134/0.136 on the two 13-trick boards. It is equally uninformative here.

## Conclusion

**No.** With the features available at decision time, neither the existing neural heads nor freshly trained predictors separate winning from losing `3NT`/`6NT` decisions (AUC ≈ 0.4–0.66; out-of-sample slam probabilities indistinguishable). The information gap is fundamental: the bidding table sees one hand plus the auction, and the auction-derived partner estimates in this feature set are too coarse to resolve 8-vs-9 or 11-vs-12 tricks. Adding DD-gated rules on top of these features would be guesswork, not a measurable improvement.

Caveat: the sample is small (48 `3NT` calls, only 6 positive `NT ≥ 12` positions), so this is evidence of *no demonstrated signal*, not proof that a better estimator is impossible. A larger harvest (1,000+ boards with exact DD labels and cached live auctions) would be needed before retrying.

## Implication for the improvement plan

Do not add DD-gated rules yet. The measured levers remain:
1. Run matches with `--bayes-b hybrid` (‑99 IMP/144 on the first diagnostic set), whose SD/DD rollouts use exact DD evaluation at rollout leaves rather than a state-level trick predictor.
2. Improve opponent/partner modelling and rollout evaluation inside `BayesianSingleDummyBidder`.
3. Keep rule additions limited to narrow, directly observable slices (already done: `R11 → 4NT`, `R9_COMP_FIT9_4S` with `opp_bid_count <= 3`), validated by paired tests on fresh seeds.

Raw arrays for reproduction: `/tmp/dd_predictor3_data.npz` (X, declarer-correct DD labels, per-call metadata); scripts `/tmp/dd_predictor.py`, `/tmp/dd_predictor2.py`, `/tmp/dd_predictor3.py`.
