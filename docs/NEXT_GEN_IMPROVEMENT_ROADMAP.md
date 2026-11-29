# Next-Generation Improvement Roadmap: Breaking the Round 6 Plateau (`Tracks 1–4`)

## 1. Root-Cause Diagnosis of the Round 6 (`a0cdff4`) Plateau

Across untouched internal benchmarks, Round 6 ([`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl), `1,965` rules) holds a solid lead (`+1.0880 ± 0.0998 IMP/board`, `t = +10.91`, `+2,720 IMP` over [`system/brill_distilled.dsl`](../system/brill_distilled.dsl); `+1.0948` vs. [`system/champion_system.dsl`](../system/champion_system.dsl)) and edges PyTorch `BEN-21GF` (`+3 IMP` over 64 boards at `seed=7`). However, Colab `T4` Round 6 JPS accepted **`0` additional edits** in Generations 16–17 against the 6-opponent validation league, and a full `3 × 48 = 144`-board duplicate match (`seed=7, 42, 99`) against cached/live **Remote Brill** shows a **`-220 IMP` (`-1.53 IMP/board`)** deficit:

| Benchmark (`a0cdff4` Baseline) | Sample Size | Observed Result |
| :--- | :---: | :--- |
| vs. `remote_brill` (`seed=7` deterministic) | `48` bds | `remote_brill +49 IMP` (`+1.02`, `se 0.79`, `t=+1.29`) |
| vs. `remote_brill` (`seed=42` deterministic) | `48` bds | `remote_brill +96 IMP` (`+2.00`, `se 0.82`, `t=+2.45`) |
| vs. `remote_brill` (`seed=99` deterministic) | `48` bds | `remote_brill +75 IMP` (`+1.56`, `se 0.90`, `t=+1.74`) |
| vs. `remote_brill` (`seed=99` `--bayes-b hybrid`) | `48` bds | `remote_brill +65 IMP` (`+1.35`, `se 0.91`, `t=+1.49`, `+10 IMP` gain) |

Inspecting every $\ge 5$ IMP loss across the 144 `remote_brill` boards (`427` gross loss IMPs) reveals four concrete structural bottlenecks:

1. **Contested-Auction Concentration Masked by Table-1 Reporting (`83%` of Gross Losses)**:
   When classifying whether *either* table (`h1` or `h2`) involved opponent bidding—fixing [`research/team_match.py`](../research/team_match.py#L152) which previously checked only `h1`—the `>= 5` IMP losses break down as:
   - **`CONT_GAME`**: **`239 IMP` (`56%`)** — competitive 3NT, 4M, and 5-minor game/sacrifice judgment
   - **`UNCONT_GAME`**: **`66 IMP` (`15%`)** — constructive 2nd/3rd-round opener/responder game continuations
   - **`CONT_SLAM`**: **`63 IMP` (`15%`)** — slam exploration/signoff after opponent overcalls or preempts
   - **`CONT_PARTSCORE`**: **`53 IMP` (`12%`)** — competitive partscore push/pass decisions
   - **`UNCONT_PARTSCORE`**: **`6 IMP` (`1%`)**
2. **Coarse `BD_later` Rule Aliasing (`1,629` Base Rules at `priority 10..13`)**:
   Whereas Remote Brill organizes bidding into ~25+ specialized `ruleSet` families (`Defensive bidding when our side has passed twice`, `Overcalling Weak 2Ma Opening`, `Responses to 1Mi-1Ma`, `Responses to 1N-P-2C`, `Balancing 1N`, etc.), [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl) rests on three coarse distillation slices (`BD_open`: `257`, `BD_later`: `1,629`). A single `BD_later_cont` leaf fires across distinct auction prefixes, so tweaking one atom threshold or 1-predicate split cannot help one context without regressing another.
3. **Conservative Single-Dummy Search Trigger (`BayesianSingleDummyBidder`)**:
   Default [`BayesianSingleDummyBidder`](../src/bid/bayesian_search.py) runs only `num_worlds = 8` (`k_eff ≈ 3–6` after importance weighting) with strict gates (`min_imp_margin = 2.25 + 0.50` prior hurdle, `min_t_stat = 1.85`) and `opp_dsl_or_net = None` in [`research/team_match.py`](../research/team_match.py), leaving high-leverage `+1.5` to `+3.0 IMP` competitive overrides unplayed.
4. **1-Predicate Split Ceiling in `JPS` Stage 3**:
   Single-predicate splits (`search_jps_partner_belief_splits_on_diff_net`) cannot express coupled conjunction criteria (such as *9+ trump fit AND <= 6 losers*, or *unstopped opponent suit AND 3+ support*) needed to separate competitive game/sacrifice borders across a 6-opponent league.

---

## 2. Four-Track Improvement Architecture & Priority Hierarchy

```mermaid
flowchart TD
    B0["Baseline system/brill_jps_diff.dsl (1,965 rules)\nBD_open/later (10..13) | P1/P2/R5/R6 (812..923)"] --> T1["Track 1: De-Aliased Sub-Slice Counterfactual Overlay\nresearch/subslice_distill.py\n16 Mutually-Exclusive Auction Families (priority 450)\nBatched Q-Rollouts + ID3 Leaf Statistical Gate"]
    T1 --> T2["Track 2: On-Policy DAgger + Hybrid SD/DD Mining\nresearch/dagger_cont_miner.py\nSeed 301 Remote Brill (96 bds) + Seed 401 BEN (240 bds)\nTargeting CONT_GAME / CONT_SLAM Disagreements (priority 650)"]
    T2 --> T4["Track 4: Depth-2 Conjunction Beam-Split JPS\nDiffDSLNet.clone_and_split_rule_multi + jps_search Stage 3b\n2-Predicate Rules (prio parent + 1.5) -> Compact & CPU Recalibrate"]
    T4 --> T3["Track 3: Two-Stage K=20 Neural-SD Screening & Auto Opp-Prior\nBayesianSingleDummyBidder + team_match.py --opp-prior auto\nFast SD Screen (K=20) -> Hybrid Top-3 DD (K<=12) + Calibrated Gates"]
```

### Symbolic Priority Bands (Strict Non-Interference)

| Priority Band | Source | Guard & Role |
| :---: | :--- | :--- |
| **`10 .. 13`** | Base ID3 (`BD_open_*`, `BD_later_*`) | Fallback broad-coverage openings and continuations |
| **`440 .. 470`** | **Track 1** ([`research/subslice_distill.py`](../research/subslice_distill.py)) | 16 auction-family sub-slice counterfactual rules (`prio = 450`) breaking `BD_later` aliasing |
| **`640 .. 680`** | **Track 2** ([`research/dagger_cont_miner.py`](../research/dagger_cont_miner.py)) | On-policy `Remote Brill` + `BEN-21GF` competitive game/slam DAgger rules (`prio = 650`) |
| **`parent + 1.5`** | **Track 4** ([`research/jps_search.py`](../research/jps_search.py)) | Multi-opponent-gated depth-2 conjunction splits (`clone_and_split_rule_multi`) |
| **`812 .. 923`** | `R5_*`, `P1_*`, `P2_*`, `R6_*` ([`research/graft_conventions.py`](../research/graft_conventions.py)) | Preserved convention & slam protocols (`prio >= 900` invariant untouched) |

### Track Specifications

1. **Track 1 — De-Aliased Sub-Slice Counterfactual Overlay (`research/subslice_distill.py`)**:
   - Partitions turns `1..8` into **16 mutually-exclusive post-opening slices** (`S01_overcall_vs_1m`, `S02_overcall_vs_1M`, `S03_over_opp_1nt`, `S04_over_weak2`, `S05_over_3preempt`, `S06_advancer_over_overcall`, `S07_advancer_over_x`, `S08_resp_vs_interference`, `S09_comp_rebid_lvl1_2`, `S10_comp_game_lvl3`, `S11_comp_game_lvl4`, `S12_comp_slam_lvl5plus`, `S13_uncont_resp_1m`, `S14_uncont_resp_1M`, `S15_uncont_opener_rebid`, `S16_uncont_resp_rebid_game`) using canonical [`FEAT_TO_COL`](../src/bid/tensor_arena.py) keys only.
   - Rolls out training deals (`0..4999` of `data/colab_bundle_r5_strat.pt`) against multiple sparring opponents, computes counterfactual continuation `Q`-values in `BatchedAuctionEnv`, fits `ID3DecisionTree` per slice on the full `158`-feature schema, extracts statistically positive leaves (`n >= 14`, `mean_gain >= 0.80 IMP`, `t >= 1.70`), and gates each rule greedily across the 5-opponent league on both Train (`0..4999`, `>= +6.0 IMP`) and disjoint Validation (`5000..7499`, `> 0.0 IMP`).

2. **Track 2 — Automated On-Policy DAgger + Hybrid SD/DD Counterfactual Mining (`research/dagger_cont_miner.py`)**:
   - Harvests on-policy trajectories from **disjoint training seeds**: `96` boards vs. Live `Remote Brill` (`seed=301`, querying competitive & high-level states) and `240` boards vs. PyTorch `BEN-21GF` (`seed=401`).
   - Evaluates teacher vs. student disagreements via full `BatchedAuctionEnv` rollouts scored with [`SingleDummyContractEvaluator`](../src/bid/single_dummy_nn.py) `"hybrid"` (`50% SD + 50% DD`), retains agreements as negative controls, fits selective sub-slice trees (`prio = 650`), and enforces a two-tier gate: (i) multi-opponent Train (`>= +4.0 IMP`) + Val (`> 0.0 IMP`) on `colab_bundle_r5_strat.pt`, and (ii) non-negative performance on disjoint validation matches (`seed=305`).

3. **Track 4 — Depth-2 Conjunction Splits ("Beam Split JPS") (`DiffDSLNet` + `jps_search.py` Stage 3b)**:
   - Extends [`DiffDSLNet`](../src/bid/diff_dsl_net.py) with [`clone_and_split_rule_multi`](../src/bid/diff_dsl_net.py) and adds vectorized `run_packed_beam2_split_probe_batch` + `search_jps_beam2_splits_on_diff_net` to [`research/jps_search.py`](../research/jps_search.py).
   - Screens 1-predicate splits to form a top-36 beam, expands each beam entry with `~18` orthogonal second conditions (fit length, LTC, controls, stoppers, vulnerability, RKCB keycards), ranks by Empirical Bayes reach shrinkage, and validates across the multi-opponent league before compacting and recalibrating neural heads on **CPU** (avoiding macOS `mps` backward `NaN`s).

4. **Track 3 — Two-Stage `K = 20` Neural-SD Screening, Auto Opponent Prior & Calibrated Search Gates (`bayesian_search.py`, `team_match.py`)**:
   - Loads a multi-opponent prior pool (`system/brill_distilled.dsl`, `system/ben_21gf_distilled.dsl`) via `opp_dsl_or_net="auto"` (`--opp-prior auto` in [`research/team_match.py`](../research/team_match.py)), dynamically selecting the best-matching opponent model on observed auction calls.
   - Expands `_generate_candidates` for competitive `3M`/`4M`/`5m`/penalty-`X` spots, and uses **Stage A** (`K = 20` fast neural-SD rollouts with `0` `DDSolver` calls) to prune weak challengers, invoking **Stage B** (`DDSolver` `"hybrid"` on `K_dd <= 12` highest-weight worlds for `[base, top-2 challengers]`) with calibrated thresholds (`min_imp_margin=1.65`, `min_t_stat=1.45`, competitive `prior_hurdle=0.15`).
   - Fixes [`research/team_match.py`](../research/team_match.py#L152) to report `CONTESTED` whenever `contested(h1, deal.dealer) or contested(h2, deal.dealer)`.

---

## 3. Anti-Overfitting Split & Leakage Discipline

- **`data/colab_bundle_r5_strat.pt`**: `0..4999` = Train, `5000..7499` = Validation, `7500..9999` = untouched Held-Out Test (plus `data/colab_bundle_500.pt` `Seed7_500` untouched).
- **External Match Seeds**: `seed=301` (Brill harvest), `seed=401` (BEN harvest), and `seed=305` (validation/gate) are strictly disjoint from final benchmark seeds `7`, `42`, and `99`.

---

## 4. Observed Results (`a0cdff4` Baseline $\rightarrow$ Tracks 1–4 `HEAD`)

All benchmark evaluations below were run after compacting `system/brill_jps_diff.dsl` (`1,979` rules, `0`-mismatch CPU/GPU parity, `55/55` unit tests passing) and CPU-recalibrating `data/diff_dsl_jps.pt` (`160` steps, finite parameters).

### 4.1 Untouched Tensor Arena & Direct Head-to-Head (`a0cdff4` $\rightarrow$ `HEAD`)

| Suite / Matchup | Sample Size | `a0cdff4` (`1,965` rules) | `HEAD` (`1,979` rules) | Observed Delta |
| :--- | :---: | :--- | :--- | :--- |
| **Direct H2H (`HEAD` vs `a0cdff4`)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | baseline | **`+0.2424`** (`t=+4.92`) / **`+0.2488`** (`t=+4.63`) / **`+0.0940`** (`t=+0.73`) | **`+606`** / **`+622`** / **`+47 IMP`** |
| **vs. [`system/brill_distilled.dsl`](../system/brill_distilled.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | `+1.3440` / `+1.0880` (`+2,720`) / `+0.8260` | **`+1.4912`** / **`+1.1676 ± 0.1039`** (`t=+11.24`, `+2,919`) / **`+0.9040`** (`t=+3.37`) | **`+199 IMP`** HeldOut |
| **vs. [`system/brill_distilled_shipdd.dsl`](../system/brill_distilled_shipdd.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | `+1.2788` / `+1.0552` (`+2,638`) / `+0.7820` | **`+1.4148`** / **`+1.1204 ± 0.0995`** (`t=+11.26`, `+2,801`) / **`+0.8440`** (`t=+3.29`) | **`+163 IMP`** HeldOut |
| **vs. [`system/brill_gpu_evolved.dsl`](../system/brill_gpu_evolved.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | `+0.7636` / `+0.6928` (`+1,732`) / `+0.4400` | **`+0.9412`** / **`+0.7496 ± 0.0945`** (`t=+7.93`, `+1,874`) / **`+0.5880`** (`t=+2.38`) | **`+142 IMP`** HeldOut |
| **vs. [`system/champion_system.dsl`](../system/champion_system.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | **`+1.0456`** / **`+1.0948`** (`+2,737`) / **`+0.9840`** | `+0.6752` / `+0.8020 ± 0.1469` (`t=+5.46`, `+2,005`) / `+0.7680` (`t=+2.22`) | `-732 IMP` HeldOut (trade-off) |
| **vs. [`system/ben_21gf_distilled.dsl`](../system/ben_21gf_distilled.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | `+1.9188` / `+1.7636` (`+4,409`) / **`+2.0840`** | **`+1.9616`** / **`+1.8216 ± 0.1101`** (`t=+16.54`, `+4,554`) / `+2.0820` (`t=+7.73`) | **`+145 IMP`** HeldOut |

### 4.2 External Neural & Remote Engines (Our System Net IMPs; Positive = Our Win)

| Matchup | Sample / Split | `a0cdff4` | `HEAD` Deterministic | `HEAD` `--bayes-b` (`--opp-prior auto`) | Notes & Trade-offs |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **vs. PyTorch `BEN-21GF`** (`seed=305`, Track 3 val) | `64` bds | — | `-194 IMP` (`BEN +3.03`, `t=+3.87`) | **`-88 IMP`** (`hybrid`: `BEN +1.38`, `t=+1.82`) | **`+106 IMP`** (`CONTESTED -158 -> -52`) |
| **vs. PyTorch `BEN-21GF`** (`seed=7`, untouched) | `64` bds | `+3` (`det`) / `+1` (`hybrid`) / `-11` (`sd`) | `-19 IMP` (`BEN +0.30`, `t=+0.37`) | **`+42 IMP`** (`hybrid`: `-0.66`, `t=-0.90`) / **`+6 IMP`** (`sd`: `-0.09`, `t=-0.11`) | **`+61 IMP`** over `HEAD det`, **`+41 IMP`** over `a0cdff4` `hybrid` |
| **vs. Cached `remote_brill`** (`seed=305`, Track 3 val) | `32` bds | — | `-100 IMP` (`Brill +3.12`, `t=+3.13`) | **`-69 IMP`** (`hybrid`: `Brill +2.16`, `t=+1.88`) | **`+31 IMP`** (`CONTESTED -78 -> -48`) |
| **vs. `remote_brill`** (`seed=7`, untouched) | `48` bds | `-49` (`det`) / `-52` (`hybrid`) | `-84 IMP` (`Brill +1.75`, `t=+1.99`) | **`-73 IMP`** (`hybrid`: `Brill +1.52`, `t=+1.81`) | `+11 IMP` over `HEAD det`; `UNCONTESTED` tied (`+0`) |
| **vs. `remote_brill`** (`seed=42`, untouched) | `48` bds | `-96` (`det`) | `-136 IMP` (`Brill +2.83`, `t=+3.29`) | **`-89 IMP`** (`hybrid`: `Brill +1.85`, `t=+2.32`) | **`+47 IMP`** over `HEAD det` (`CONTESTED -131 -> -84`) |
| **vs. `remote_brill`** (`seed=99`, untouched) | `48` bds | `-75` (`det`) / `-65` (`hybrid`) | `-116 IMP` (`Brill +2.42`, `t=+2.61`) | **`-88 IMP`** (`hybrid`: `Brill +1.83`, `t=+2.27`) | **`+28 IMP`** over `HEAD det` (`CONTESTED -110 -> -77`) |
| **`remote_brill` Total** (`seed=7, 42, 99`) | `144` bds | `-220 IMP` (`det`) | `-336 IMP` (`det`) | **`-250 IMP`** (`hybrid`) | Bayes gains **`+86 IMP`** over `HEAD det`, still `-30 IMP` vs `a0cdff4 det` due to Track 1 competitive `X` rules tuned on offline league |

### 4.3 Post-Track-1 Ablation: Isolating Track 3 & Pruning Double-Dummy `X` Overfitting

Per-rule sparse attribution on `Val2500` showed that `research/subslice_distill.py` originally lacked [`system/champion_system.dsl`](../system/champion_system.dsl) in its league, allowed `X`/`XX` in ID3 relabeling (`common_probe_names` / `legal_cands`), and gated only on multi-opponent mean `val_gain > 0.0`. That let `7` Double-Dummy penalty `X` rules (notably paired `T1_S10_comp_game_lvl3_P2_X` + `P3_X` doubling competitive `3NT`, `-909 IMP` combined vs. `champion_system.dsl`) plus unvetted aggressive calls regress live play.

We updated [`research/subslice_distill.py`](../research/subslice_distill.py) (`--allow-x` default off, `--max-opp-val-drop 2.0`, `champion_system.dsl` added to `league`) and [`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py) (repo-root `data/diff_dsl_jps.pt` fallback), selected winner **`A3`** strictly on disjoint validation (`seed=305` + `Val2500`, without touching `HeldOut2500` or `seed=7, 42, 99`), adopted `A3` (`1,967` rules: `a0cdff4` + `T1_S08_resp_vs_interference_P3_2S` + `T1_S07_advancer_over_x_P1_PASS`) into [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl), and recalibrated [`data/diff_dsl_jps.pt`](../data/diff_dsl_jps.pt) on CPU (`160` steps, `n_decisions=38,661`, `belief_mse=0.012565`, `val_mse=0.221359`, `dd_mse=0.043654`, `cliff_bce=0.337822`):

| Candidate DSL | `Val2500` `sum5` / `champion` | `HeldOut2500` vs `champion_system` | `seed=305` Bayes (`Brill 32` + `BEN 64`) | `BEN-21GF` (`seed=7`, 64 bds) `det` / `hybrid` / `sd` | `remote_brill` (`seed=7 / 42 / 99`, 144 bds) `det` | `remote_brill` (`seed=7 / 42 / 99`, 144 bds) `Bayes hybrid` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`a0cdff4` (`1,965` base) / `A1` (+Track 3)** | `+15,877` / `+2,614` | `+2,737` | `-58 + -84 = -142` | `+3` / **`+25`** / **`+4`** | `-49 / -96 / -75` (`-220`) | `-55 / -76 / -52` (**`-183`**, `+37`) |
| **`242f3e8` (`1,979` unvetted Track 1)** | `+16,210` / `+1,688` | `+2,005` | `-69 + -88 = -157` | `-19` / **`+42`** / **`+6`** | `-84 / -136 / -116` (`-336`) | `-73 / -89 / -88` (`-250`, `+86`) |
| **`A2` (`1,972` `no_T1_X`)** | `+15,958` / `+2,316` | `+2,614` | `-60 + -72 = -132` | **`+3`** / **`+25`** / — | `-49 / -87 / -87` (`-223`) | `-55 / -67 / -64` (**`-186`**, `+64` vs `242f3e8` Bayes) |
| **`A3` (`1,967` vetted `HEAD`)** *(Adopted)* | **`+16,157`** / **`+2,682`** | **`+2,754`** | `-58 + -84 = -142` | **`+3`** / **`+25`** / **`+4`** | **`-49 / -91 / -75` (`-215`)** | **`-55 / -71 / -52` (`-178`, all 3 NS)** |

**Ablation Takeaways**:
- Removing the 7 Double-Dummy `X` rules (`242f3e8 -> A2`) recovered **`+113 IMP`** deterministic and **`+64 IMP`** Bayes across `144` `remote_brill` boards, plus `+609 IMP` vs `champion_system` on `HeldOut2500`.
- `A3` (`1,967` rules) achieves the best overall external and `champion_system` balance: **`-178 IMP`** vs `remote_brill` (`+42 IMP` better than `a0cdff4`'s `-220` and `+72 IMP` better than `242f3e8` Bayes, with every 48-board seed at `no significant difference (95%)`), **`+25 IMP`** (`hybrid`) / **`+4 IMP`** (`sd`) vs `BEN-21GF`, **`+2,754 IMP`** vs `champion_system` on `HeldOut2500`, and **`+4,428 IMP`** vs `ben_21gf_distilled`.

---

## 5. Round 8: Single-Dummy Bundle Blending, Competitive Brill Harvesting, Neural Opponent Prior & Bayesian Gating

Following `c513e75` (`1,967` rules), we executed four Round-8 tracks aimed at aligning offline GPU optimization with Single-Dummy table realism, expanding high-leverage competitive coverage from live Brill rulebooks, and providing neural/constraint priors for Bayesian search:

1. **SD-Blended Tensor Arena + Multi-Opponent Non-Regression (`SD-Subslice` & `SD-JPS`)**:
   - Added [`SingleDummyContractEvaluator.precompute_bundle_sd_trick_probs`](../src/bid/single_dummy_nn.py), [`DealBundle.sd_trick_probs` / `eval_sd_weight`](../src/bid/tensor_arena.py), [`BatchedAuctionEnv.terminal_ns_scores`](../src/bid/tensor_arena.py), and [`research/build_sd_bundle.py`](../research/build_sd_bundle.py) (`data/colab_bundle_r5_strat.pt` `(10000, 4, 5, 14)` and `data/colab_bundle_500.pt` `(500, 4, 5, 14)` in `float16`, row sums `[0.9996, 1.0004]`), plus `--sd-weight` and `--max-opp-val-drop` across [`research/subslice_distill.py`](../research/subslice_distill.py) and [`research/jps_search.py`](../research/jps_search.py).
2. **Depth-1..4 Competitive Brill Rule Harvesting & Sound Constraint Table ([`research/brill_to_dsl.py`](../research/brill_to_dsl.py), [`research/brill_comp_harvest.py`](../research/brill_comp_harvest.py))**:
   - Extended `brill_to_dsl.py` with `BOOLS` (`ruleof15`, `favorable`, `unfavorable`, `vulnerable`, `balancing`, `competitive`), `allow_approx`, and `auction_context_exact` (`len 1..4`).
   - Queried `220` depth-1..4 competitive prefixes from Brill, compiled `1,034` sound range bounds in [`system/brill_comp_constraints.json`](../system/brill_comp_constraints.json), translated `2,048` non-`X`/`XX` rules, and accepted **`11` `BR_COMP_*` rules** across all 6 opponents (`0.5 SD + 0.5 DD`, `max_opp_val_drop=2.0`) -> candidate `after_t1` (`1,978` rules).
3. **Batched PyTorch `OpponentPolicyNet` Prior ([`src/bid/opp_policy_nn.py`](../src/bid/opp_policy_nn.py), [`research/train_opp_prior.py`](../research/train_opp_prior.py))**:
   - Trained `OpponentPolicyNet` (`158` features + `8` recent calls + `2` opponent styles) on CPU (`736.0s`) over `997` live `Remote Brill`, `2,124` live `BEN-21GF`, and `30,000` distilled rows (`weighted_ce: 1.2989 -> 0.7643`; held-out live `top1`/`top3`: Brill `0.626`/`0.864`, BEN `0.618`/`0.804`) -> gitignored `data/opp_policy_prior.pt`.
4. **Disjoint `Val2500` + `seed=305` Gating & Early-Competitive Bayesian Search Sweep ([`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py))**:
   - While `SD-Subslice` (`+7` rules) + Colab `T4` Round-8 `SD-JPS` (`diff-dsl-jps-r8`, `130` threshold refinements -> `r8_cand`, `1,985` rules) pushed offline `Val2500 sum5` to `+16,562` (`champion=+2,943`), strict disjoint **`seed=305` gating** (`32b remote_brill + 64b BEN-21GF`) caught offline overfitting (`r8_cand` regressed to `sum96 = -156`, **REJECTED**), whereas **`after_t1` (`1,978` rules) passed the gate** (`Val2500 sum5 = +16,435`, `champion = +2,807`; `seed=305` `sum96 = -133 -> -127` after CPU head recalibration vs `c513e75`'s `-142`, **ADOPTED**; note `seed=305` was the selection set, so this margin is not independent evidence).
   - Recalibrated [`data/diff_dsl_jps.pt`](../data/diff_dsl_jps.pt) on CPU (`160` steps, `n_decisions=38,819`, `belief_mse=0.012591`, `val_mse=0.217082`, `dd_mse=0.042928`, `cliff_bce=0.337034`).
   - On `seed=305`, the `BayesianSingleDummyBidder` feature sweep measured `S0` (baseline Stage A/B hybrid) `= -127` (`Brill=-46, BEN=-81`) vs `S1` (`+comp_constraints + opp_nn`) `= -135` (`-46 / -89`), `S2` (`+early_comp_search`) `= -137` (`-53 / -84`), and `S3` (`+opp_nn_rollout`) `= -137` (`-55 / -82`). Per strict `seed=305` gating, **`S0` defaults remain pinned (`False`)** while all 4 Round-8 Bayesian features stay implemented & unit-tested behind opt-in flags.

### 5.1 Untouched Final Benchmark (`c513e75` `1,967` Rules -> `HEAD` `1,978` Rules, `56/56` Tests OK)

| Evaluation Slice / Opponent | Sample / Split | `c513e75` (`1,967`) | `HEAD` (`1,978`) | Net Delta (`HEAD - c513e75`) |
| :--- | :---: | :--- | :--- | :--- |
| **Direct H2H `HEAD` vs `c513e75`** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | `—` | **`+126`** (`t=+2.90`) / **`+126`** (`t=+2.65`) / `-3` (`t=-0.14`) | **`+126 IMP`** (`W/L/T=40/25/2435` on untouched `HeldOut2500`) |
| **Direct H2H `HEAD` vs `a0cdff4`** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | `Val +69, Held +8, S7 -19` | **`+195`** (`t=+3.62`) / **`+134`** (`t=+2.58`) / `-22` (`t=-0.88`) | **`+134 IMP`** vs `a0cdff4` on `HeldOut2500` (`+126` over the `c513e75` gap of `+8`) |
| **5-Opp Tensor Arena (`HeldOut2500`, `brill_distilled`)** | `2,500` | `+2,712 IMP` (`+1.0848`) | **`+2,733 IMP`** (`+1.0932`, `t=+10.92`) | **`+21 IMP`** |
| **5-Opp Tensor Arena (`HeldOut2500`, `brill_distilled_shipdd`)** | `2,500` | `+2,648 IMP` (`+1.0592`) | **`+2,668 IMP`** (`+1.0672`, `t=+11.08`) | **`+20 IMP`** |
| **5-Opp Tensor Arena (`HeldOut2500`, `brill_gpu_evolved`)** | `2,500` | `+1,731 IMP` (`+0.6924`) | **`+1,785 IMP`** (`+0.7140`, `t=+7.90`) | **`+54 IMP`** |
| **5-Opp Tensor Arena (`HeldOut2500`, `champion_system`)** | `2,500` | `+2,754 IMP` (`+1.1016`, `t=+8.03`) | **`+2,857 IMP`** (`+1.1428 ± 0.1372`, `t=+8.33`) | **`+103 IMP`** |
| **5-Opp Tensor Arena (`HeldOut2500`, `ben_21gf_distilled`)** | `2,500` | `+4,428 IMP` (`+1.7712`) | **`+4,505 IMP`** (`+1.8020`, `t=+16.80`) | **`+77 IMP`** |
| **vs. PyTorch `BEN-21GF`** (`seed=7`: `det` / `hybrid` / `sd`) | `64` bds each | `+3` / `+25` / `+4` | `+3` / `+32` / `+15` | `+0` / `+7` / `+11` — **within noise** (per-match SE ≈ `±48 IMP`; all NS) |
| **vs. `remote_brill`** (`seed=7 / 42 / 99` deterministic) | `144` bds | `-49 / -91 / -75` (`-215`) | `-49 / -91 / -80` (`-220`) | `-5 IMP` — **no change** (seeds 7 & 42 identical) |
| **vs. `remote_brill`** (`seed=7 / 42 / 99` `--bayes-b hybrid`) | `144` bds | `-55 / -71 / -52` (`-178`) | `-41 / -73 / -65` (`-179`) | `-1 IMP` — **no change** (per-seed swings `+14 / -2 / -13` are noise) |

### 5.2 Honest Assessment of Round 8

- **Offline (own yardstick): small but statistically real.** On untouched `HeldOut2500`, `HEAD` beats `c513e75` by `+126 IMP` (`+0.05 IMP/bd`, `t=+2.65`), but only `65 / 2,500` boards differ (`W/L = 40/25`). `Seed7_500` is flat (`-3`, `t=-0.14`). The 5-opponent arena gains (`+20..+103`) reflect the same effect. These are double-dummy self-play scores against DSL opponents — the same metric family the `11` `BR_COMP_*` rules were selected on.
- **External engines (the actual target): no measurable improvement.** `remote_brill` is unchanged (`-215 -> -220` det, `-178 -> -179` Bayes over `144` bds), and `BEN-21GF` deltas (`+0 / +7 / +11`) are well inside noise. Identical deterministic `remote_brill` results on seeds 7 and 42 show the new rules almost never fire in live Brill auctions.
- **`seed=305` gains are selection-biased.** `seed=305` was used to choose `after_t1` and the `S0..S3` defaults, so its `-142 -> -127` improvement is not independent evidence.
- **What Round 8 did deliver:** reusable infrastructure (SD-blended arena, `1,034` Brill competitive constraints, `OpponentPolicyNet`, opt-in Bayes flags) and a working selection gate that correctly rejected the offline-overfit `r8_cand` (`Val2500 +16,562` but `seed=305 -156`). None of the four opt-in Bayes features (`S1..S3`) helped on `seed=305`.

---

## 6. Round 9: Support After Interference, Cue-Bid/Jordan Trump Resolution & Paired Live Evaluation

Diagnostic replay of the `144`-board `remote_brill` (`seed=7, 42, 99`) deterministic match (`-220 IMP`) attributed **`-107 IMP` (`25` boards)** to selling out / getting outbid in competitive auctions where responder, advancer, weak-two responder, or reopening opener passed with support (`46` of `1,326` turns hit `FALLTHROUGH_PASS` with `0` matching rules, `19` holding `support >= 3` and `hcp >= 6`).

We implemented four coordinated fixes while holding out unseen test seeds `101, 202, 303`:

1. **Cue-Bid & Jordan `2NT` Trump Resolution ([`src/bid/features.py`](../src/bid/features.py), [`src/bid/tensor_arena.py`](../src/bid/tensor_arena.py))**:
   - Added `is_partner_opp_cue` and `is_jordan_2nt` handling in `effective_trump`, `seq_partner_hcp_min` (`>= 10`), and `combined_fit_len_est` while keeping `len(FEATURE_KEYS) == 158` and the `conv_state` enum unchanged (`0` parity mismatches across all 158 features).
2. **Strain-Split Sub-Slices & Systematic Brill Prefixes ([`research/subslice_distill.py`](../research/subslice_distill.py), [`research/brill_comp_harvest.py`](../research/brill_comp_harvest.py))**:
   - Added per-strain sub-bucketing (`_STRAIN_SPLIT_SLICES`) inside `mine_subslice_candidate_rules` without changing the 16 canonical masks, and added `build_systematic_interference_prefixes()` (`317` total prefixes harvested into `1,230` sound constraint entries in [`system/brill_comp_constraints.json`](../system/brill_comp_constraints.json)).
3. **Strain-Symmetric Support & Reopening Scaffolds + Selection Gating ([`research/graft_conventions.py`](../research/graft_conventions.py), [`research/support_interference_track.py`](../research/support_interference_track.py))**:
   - Constructed `4` rule families (`F1_resp_vs_interference`, `F2_advancer_support`, `F3_weak2_preempt_raises`, `F4_opener_reopen_and_fit_compete`; `82` candidate rules) and pruned `24` standalone losers via `Val2500` leave-one-out (`r9_scaffolds`, `2,036` rules, `58` `R9_*` rules). (`+F4` alone gained `+124` Val DD sum6.)
   - Strain-split distillation (`+9` rules -> `r9_subslice`, `2,045` rules, `Val2500 DD sum6 = +16,950`) and expanded Brill harvest (`+13` rules -> `r9_full`, `2,058` rules, `Val2500 DD sum6 = +17,675`) both **regressed on disjoint `seed=305`** (`Brill2x = -227`, `All4 = -476` / `-490` vs `d7d5eec`'s `-217` / `-456`) and were **REJECTED**.
   - **`r9_scaffolds` (`2,036` rules) won the `seed=305` gate** (`Brill2x = -209`, `All4 = -450` vs `-217`, `-456`) and was adopted into [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl) with CPU-recalibrated [`data/diff_dsl_jps.pt`](../data/diff_dsl_jps.pt) (`160` steps, `n_decisions=39,007`, `belief_mse=0.012522`, `val_mse=0.169594`, `dd_mse=0.043496`, `cliff_bce=0.335711`).

### 6.1 Final Verification (`d7d5eec` `1,978` Rules -> `HEAD` `2,036` Rules, `57/57` Tests OK)

| Split / Opponent | Sample | `d7d5eec` (`1,978`) | `HEAD` (`2,036`) | Paired Delta (`HEAD - d7d5eec`) / Verdict |
| :--- | :---: | :--- | :--- | :--- |
| **UNSEEN `remote_brill` (`seed=101 / 202 / 303`, det)** | `144` bds | `-48 / -54 / -102` (`-204`) | `-20 / -45 / -115` (`-180`) | **`+24 IMP`** (`+0.167 ± 0.164/bd`, `t=+1.01`, `W/L/T=6/3/135`) — positive trend, NS |
| **UNSEEN `remote_brill` (`seed=101 / 202 / 303`, `--bayes-b hybrid`)** | `144` bds | `-49 / -58 / -98` (`-205`) | `-23 / -58 / -112` (`-193`) | **`+12 IMP`** (`+0.083 ± 0.196/bd`, `t=+0.42`, `W/L/T=2/4/138`) — flat / noise |
| **UNSEEN `BEN-21GF` (`seed=101`: det / `--bayes-b hybrid`)** | `64` bds | `-97` / `-133` | `-70` / `-122` | **`+27`** (`t=+1.49`, `4/1/59`) / **`+11`** (`t=+1.37`, `2/0/62`) — positive trend, NS |
| **`BEN-21GF` (`seed=7`: det / `--bayes-b hybrid`)** | `64` bds | `+3` / `+32` | `-6` / `-8` | `-9` / `-40` (unpaired `t=-0.13 / -0.16`; Seed7 variance) |
| *Diagnostic `remote_brill` (`seed=7 / 42 / 99`, det)* *(non-independent)* | `144` bds | `-49 / -91 / -80` (`-220`) | `-49 / -50 / -83` (`-182`) | `+38` on diagnostic set (`seed=42 CONT` `-63 -> +12`; `FT 46 -> 44`) |
| *Diagnostic `remote_brill` (`seed=7 / 42 / 99`, `--bayes-b hybrid`)* *(non-independent)* | `144` bds | `-41 / -73 / -65` (`-179`) | `-65 / -60 / -65` (`-190`) | `-11` (all 3 matches `no significant difference (95%)`) |
| **Offline H2H `HEAD` vs `d7d5eec`** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | `—` | **`+209`** (`t=+2.47`) / **`+148`** (`t=+2.00`) / `-22` (`t=-0.56`) | Significant offline win on untouched `HeldOut2500` (`W/L/T=98/74/2328`) |
| **5-Opp Tensor Arena (`HeldOut2500`, `w=0.0`)** | `2,500` | `+2,733 / +2,668 / +1,785 / +2,857 / +4,505` | `+2,770 / +2,719 / +1,793 / +2,778 / +4,367` | `+37 / +51 / +8` vs Brill DSLs; `-79` vs `champion`, `-138` vs `ben_distilled` |

### 6.2 Honest Assessment of Round 9

- **Offline H2H & Brill-derived `.dsl` opponents improved cleanly**: `HEAD` beats `d7d5eec` by `+148 IMP` (`t=+2.00`) on untouched `HeldOut2500` and gains `+37 / +51 / +8` against the three Brill `.dsl` opponents (trading `-79` vs `champion_system` and `-138` vs `ben_21gf_distilled`).
- **On untouched live engines (`seed=101, 202, 303` `remote_brill` + `seed=101` `BEN-21GF`), every paired delta leaned positive (`+24`, `+12`, `+27`, `+11`) but stayed below `95%` statistical significance (`t = +0.42` to `+1.49`)**: only `4–6%` of live boards differed (`6/3/135` det and `2/4/138` hybrid vs `remote_brill`), because conservative `Val2500` pruning dropped `24` aggressive advancer/weak-two rules (`-188` to `-723` in offline self-play) and `seed=305` gating rightly rejected the `Val2500`-overfit ID3/Brill additions.
- **`BayesianSingleDummyBidder` (`hybrid`) did not retain the deterministic gains**: Stage A/B filtering occasionally overrode new competitive `R9_*` rules or shifted calibrated `val` heads (`seed=7` `BEN` `+32 -> -8`, `diag` `-179 -> -190`), indicating that closing the remaining live gap vs `remote_brill` (`~-180` IMP/144 bds) requires stronger opponent-calibrated live rollouts rather than more offline-DD rules alone.
- **Full losing-board catalog**: Every losing board against `remote_brill` (`seed=101, 202, 303` and `seed=7, 42, 99`, with full hands, DD trick tables, rule-annotated auctions, and root-cause diagnosis including the [`partner_opened`](../src/bid/features.py#L367) bug) is recorded in [`REMOTE_BRILL_LOSING_BOARDS.md`](REMOTE_BRILL_LOSING_BOARDS.md). Because those hands are now inspected, **`seed=101, 202, 303` are diagnostic-only going forward**; any Round 10+ must use fresh unseen test seeds (e.g. `seed=404, 505, 606`).



