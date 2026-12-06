# Tree DSL (`brill_jps_diff.tdsl`) Migration Status

Status of the prefix-tree bidding engine (`TreeDSL` / `.tdsl`) and migration from `system/brill_jps_diff.dsl` to [`system/brill_jps_diff.tdsl`](file:///Users/admin/Documents/GitHub/bid/system/brill_jps_diff.tdsl).

> **Note:** Earlier auto-converted flat-to-tree dumps (`brill_jps_diff.tdsl` / `brill_jps_diff_struct.tdsl`) were discarded and replaced by the hand-structured prefix subtrees now stored in [`system/brill_jps_diff.tdsl`](file:///Users/admin/Documents/GitHub/bid/system/brill_jps_diff.tdsl), backed by `FALLBACK system/brill_jps_diff.dsl` (`0.50`) for uncovered auctions.

---

## Completed Architecture & Integrations

### 1. Core Tree Engine, GPU Compiler & Tree-JPS
- **Parser / Serializer / CPU Engine**: [`src/bid/tree_dsl.py`](file:///Users/admin/Documents/GitHub/bid/src/bid/tree_dsl.py)
  - Supports `ROOT`, shared `NODE`s (DAG reuse via `ON <CALL>: GOTO <node>`), `FALLBACK <path>`, `DEFAULT_PRIORITY <float>`, and `ALLOW`/`FORBID` rules.
  - Shared `_eval_rule_list` / `_eval_position` evaluation powering `actions()` (full sorted candidate frontier), `explain_hand()` (returning `BidExplanation` with `AtomTrace` / `matched_rule_conditions`), `bid_with_explanation()`, and `matched_rules()`.
- **GPU Decision Net**: [`src/bid/tree_gpu.py`](file:///Users/admin/Documents/GitHub/bid/src/bid/tree_gpu.py)
  - `TensorTreeDecisionNet` compiles `.tdsl` transition tables (`transition_lut`), node-gated unique-atom matmul evaluation, and fallback `TensorDecisionNet` (`play_tree_boards_batched`, `play_tree_match_gpu`, `eval_tree_on_boards`).
  - Verified bit-for-bit CPU vs. GPU parity.
- **GPU/MPS Tree-JPS Search**: [`research/tree_jps.py`](file:///Users/admin/Documents/GitHub/bid/research/tree_jps.py)
  - Node-local rule weight search (`analyze_tree_on_bundle`, `run_packed_tree_override_batch`, `run_tree_jps` single and coupled depth-2 pairs).

### 2. Bidder Engines (`BeliefStateBidder` & `BayesianSingleDummyBidder`)
- [`src/bid/belief_bidder.py`](file:///Users/admin/Documents/GitHub/bid/src/bid/belief_bidder.py): Native `TreeDSL` / `.tdsl` support in `__init__`, `choose_call`, and `bid_with_explanation`.
- [`src/bid/bayesian_search.py`](file:///Users/admin/Documents/GitHub/bid/src/bid/bayesian_search.py): Native `TreeDSL` / `.tdsl` support (`tree_t_net`, calibrated neural heads with `data/diff_dsl_jps.pt`, `set_opponent`, `_eval_tensor_policy`, `_step_policy_node`, world replay, `_generate_candidates`, `_rollout_candidates_batch`, `decide_with_explanation`).

### 3. CLI, Tooling & Linting
- [`src/bid/lint_dsl.py`](file:///Users/admin/Documents/GitHub/bid/src/bid/lint_dsl.py): Node-scoped `lint_tree_file` and `.tdsl` dispatch in `lint_file` (node-scoped disjointness / non-shadowing checks).
- [`src/bid/seat_api.py`](file:///Users/admin/Documents/GitHub/bid/src/bid/seat_api.py): `SeatApiEngine.bid` runs `self.bayes.bid_with_explanation` when `use_bayes=True` on `.tdsl` systems.
- [`research/team_match.py`](file:///Users/admin/Documents/GitHub/bid/research/team_match.py): Enabled `--bayes-b` and `opp_model` for `TreeDSL`.
- [`src/bid/explain_board.py`](file:///Users/admin/Documents/GitHub/bid/src/bid/explain_board.py) & [`src/bid/trace_factory.py`](file:///Users/admin/Documents/GitHub/bid/src/bid/trace_factory.py): Switched to `load_bidding_system` + `matched_rules()`.

---

## `system/brill_jps_diff.tdsl` Migration Progress

Expanded [`system/brill_jps_diff.tdsl`](file:///Users/admin/Documents/GitHub/bid/system/brill_jps_diff.tdsl) from its initial starter (`58` nodes / `159` rules) and incorporated the expanded competitive/response continuations from `../bridge/web/assets/systems/brill_jps_diff.tdsl` to **`773` nodes, `2032` rules** (`180` compiled GPU atoms, `0` lint issues / `0` warnings). The latest sync replayed the `83a213c..6586ae9` delta from bridge (**229** new rules, **0** dropped, **6** modified weak-jump-overcall guards), with the 10 `*_PASS_WK` rules tightened to `hcp <= 5, longest_suit_len <= 4` so 5-/6-card suit overcalls still reach `brill_jps_diff.dsl`'s JPS-tuned rules; the dead `adv_mich_hs` and `adv_over_2d_oc` subtrees are not shipped.
- **Uncontested openings & responses**: Full 3-round uncontested `1S`, `1H`, `1D`, `1C` subtrees plus `1NT`/`2NT`/`2C` and shared `NODE`s (`r3_op_1nt`, `r3_op_2nt_18`, `r3_1m_1h_1s`, `r3_1m_rebid_2x`, `r3_1m_rebid_3x`, `r3_over_reverse`, `op_accept_3h`, `op_accept_3s`, `op_after_3m_3nt`), Weak `2D/2H/2S` (including `resp_w2h_comp` / `resp_w2s_comp`), and `3H/3S` responses.
- **Direct-seat overcalls (`1S`, `1H`, `1D`, `1C`, `1NT`, `2D/2H/2S/3H/3S`)**: `1NT`, Michaels, Unusual `2NT`, takeout/power `X`, 1- and 2-level suit overcalls (`5+` / `6+` suits with LTC / honor guards), weak jump overcalls (`6+` / `7+` cards, `5–10` HCP), and natural overcalls / doubles over opponent `1NT` (`COMP_1NT_*`).
- **Advancer subtrees (shared DAG `NODE`s)**: Systems-on over partner `1NT` overcall (`adv_over_1nt`) and balancing `1NT` (`adv_over_bal_1nt`), takeout `X` advancer over `1`-level and preempt openings (`adv_tko_vs_1s/1h/1d/1c/2d/2h/2s/3h/3s`), Michaels / Unusual `2NT` advancer (`adv_u2nt_cd`, `adv_mich_hs_adv`), simple suit overcall advancer + overcaller rebids (`adv_over_1s_oc/1h_oc/1d_oc/2c_oc/2d_oc/2h_oc`, `adv_wjo_2s/2h`).
- **Responder vs interference subtrees**: Responses over `X` (Jordan `2NT` + opener continuations, `XX`, preemptive/competitive raises, free 1-level majors), over 1-/2-/3-level overcalls (negative `X` + opener rebids, competitive/limit/game raises + opener 9-fit jumps, free new suits, NT stoppers), and over `1NT` interference (`X` systems-on, `2C` stolen-bid `X`/transfers, `2D/2H/2S` competitive `X` + natural/GF bids + advancer raises).
- **Balancing seat & opener reopening**: Shared 4th-seat balancing nodes after `1X - PASS - PASS` (`bal_vs_1s/1h/1d/1c/1nt`) plus opener reopening rebids after `1H/1S - 2C/2D - PASS - PASS` (`bal_open_1s`, `bal_open_1h`, plus `1H - 2C - PASS - PASS` 5-5 `2D`).
- **GPU literal compliance & selective fallback**: All RHS comparisons use numeric/boolean literals. Marginal contested decisions that do not match a positive rule in `.tdsl` fall through cleanly to `FALLBACK system/brill_jps_diff.dsl`.

### Coverage & Tuning Benchmark (`35607`, `15332`, `83587` — `144` boards vs `remote_brill`)
| System | Brill IMP (`144` bds) | Cont / Uncont | Seed Breakdown | Paired Delta vs `det` Baseline (`+262`) | Notes |
| --- | --- | --- | --- | --- | --- |
| `brill_jps_diff.tdsl` (raw) | **`+160`** (`23.1s`) | `+112` / `+48` | `35607: 32, 15332: 31, 83587: 97` | **`-102` IMP** | `tree_rule`: `552/1367` (`40.4%`), `fallback`: `815/1367` (`59.6%`) |
| `BeliefState(brill_jps_diff.tdsl)` | **`+70`** (`14.7s`) | `+49` / `+21` | `35607: 16, 15332: 14, 83587: 40` | **`-192` IMP** | Contextual guards + native contested subtrees |

---

## Hybrid Play Engine (`src/bid/play_hybrid.py`)

The play half of `../bridge/web/hybrid-worker-core.js` is now ported to Python.  It complements, rather than replaces, the auction-conditioned search in `src/bid/sds.py`:

- **`DDSolver.solve_board_cards`** ([`src/bid/dds.py`](file:///Users/admin/Documents/GitHub/bid/src/bid/dds.py)) exposes libdds `SolveBoardPBN` and returns the double-dummy trick value for **every** legal card in one solve (expanding `fut.equals[i]` touching equivalence classes so no legal card is omitted).  The wrapper's `dealPBN` struct was reordered to match `DealPBN` (`trump, first, currentTrickSuit, currentTrickRank, remainCards`); the previous order made every call fail with `-99`.
- **Likelihood-weighted worlds**: `auction_log_likelihood` and `play_log_likelihood` are direct ports of the JS heuristics (opening ranges, rebids, overcalls/Michaels/Unusual 2NT, raises, passes, doubles, opening-lead/carding inference).  `sample_worlds` completes the hidden hands and weights them by `exp((logL - bestLogL) * 0.7)` (bridge's random-sampling path, floored at `-8`).
- **Card choice**: `choose_lead` / `choose_card` evaluate legal cards by weighted duplicate score and actor-side make/trick tie-breakers (`+1` for declarer, `-1` for defense).  DDS `first` is the current-trick leader, while the returned score is for the side of the seat on turn; `evaluate` converts both back to declarer tricks using `13 - completed_tricks`.
- **Scope note**: this is a *single-world-per-sample* PIMC chooser.  `sds.PlaySearcher` remains the deeper two-hand/Pareto search; a follow-up can feed these likelihood-weighted worlds into it.
- **Tests**: [`tests/test_play_hybrid.py`](file:///Users/admin/Documents/GitHub/bid/tests/test_play_hybrid.py) covers hand metrics, seat rotation, auction/lead likelihood ordering, deterministic world sampling, DD-value agreement on a fully known deal, `fut.equals` touching-card expansion, defensive tie-breaking, follow-suit legality, and determinism.

---

## Verification Status
- **Linter**: `lint_file("system/brill_jps_diff.tdsl")` -> `0 issue(s), 0 warning(s)`
- **Unit tests**: `tests/test_play_hybrid.py` (`15` passed), `tests/test_seat_api.py` (`9` passed), `tests/test_slam_corridor.py` (`11` passed), `tests/test_tree_dsl.py` (`5` passed), `tests/test_lint_dsl.py` (`10` passed), `tests/test_bid_result.py` (`3` passed), `tests/test_play_search.py` (`6` passed, `3` skipped for unavailable native DDS3 solver) -> `62 tests in 87.477s — OK (skipped=3)`.
- **GPU compilation & CPU parity**: `TensorTreeDecisionNet(load_tree_dsl("system/brill_jps_diff.tdsl"))` (`180` atoms) + bit-for-bit parity check passed (`test_exact_bit_for_bit_cpu_vs_gpu_parity`).
- **Structural parity with bridge `6586ae9`**: all **773** shared nodes have identical rule multisets. Ours has **2032** of bridge's **2057** rules; the 25 omissions are exactly the unreachable `adv_mich_hs` alias and `adv_over_2d_oc` subtree (14 nodes).
- **Behavioural diff vs. pre-sync `HEAD`**: 1,058 decisions over 46 deals / 23 auction prefixes produced 20 call changes, all confined to contested direct-seat/advancer sequences (`1H`, `P-P-1S`, `1C-1D`, `1H-1S`, `1S`); **0** changes on uncontested prefixes.

---

## Next / Remaining Work
1. Migrate deeper round-3+ contested sequences currently handled by the `60.1%` `brill_jps_diff.dsl` fallback (`BD_later_cont_*` / `P1_*` / `P2_*`).
2. Evaluate `BayesianSingleDummyBidder("system/brill_jps_diff.tdsl", ...)` on tuning and held-out validation blocks.
3. Wire `play_hybrid.sample_worlds` into `sds.PlaySearcher` so card play uses the same likelihood-weighted information sets as bridge, and benchmark against the local seat API.
