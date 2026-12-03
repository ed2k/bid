# Gap-closure program: results and decisions

This records the four-phase program proposed after the rule, DD-predictor and Brill-mimicry studies. Sign convention throughout: **IMP figures are remote Brill's net**; lower is better for `brill_jps_diff`.

## Phase 0 — Evaluation discipline (adopted)

[`EVALUATION_PROTOCOL.md`](./EVALUATION_PROTOCOL.md) freezes all inspected seeds and reserves new seeds for tuning (`35607/15332/83587`) and untouched final validation (`45354/25650/55459`). Adoption requires ≥20 IMP paired gain over 144 unseen boards, no `HeldOut2500` regression, and a non-zero firing count.

## Phase 1 — Bayesian wrapper tuning (adopted as the recommended match setting)

Sweep on the reserved tuning seeds, 144 boards, shared cache, paired against deterministic play:

| Setting | Worlds / pool | Margins | Brill IMP | Paired Δ vs det |
| :--- | :--- | :--- | ---: | ---: |
| `det` | — | — | +262 | — |
| `hyb_default` | 20 / 240 | 1.65 / 1.45 | +267 | +5 |
| **`hyb_large`** | **40 / 480** | **1.50 / 1.30** | **+208** | **−54** |
| `hyb_oppnn` | 20 / 240 | 1.65 / 1.45 | +264 | +2 |
| `hyb_large_oppnn` | 40 / 480 | 1.50 / 1.30 | +235 | −27 |

Larger world pools and looser rollout margins were the only tuning change with a clear gain. Default hybrid was actually slightly worse than deterministic on these seeds, which explains earlier mixed results.

**Untouched final validation** (never used for selection):

| Setting | Brill IMP by seed | Total | Paired Δ |
| :--- | :--- | ---: | ---: |
| `det` | +115 / +103 / +97 | +315 | — |
| `hyb_large` | +76 / +116 / +88 | **+280** | **−35 (30/144 boards changed)** |

So the gain transfers out of sample, but is modest: **0.24 IMP/board**. The recommended match command is now reproducible with the new flags in [`research/team_match.py`](../research/team_match.py):

```bash
PYTHONPATH=src:research .venv/bin/python3 research/team_match.py \
  --remote-a --b system/brill_jps_diff.dsl --bayes-b --bayes-mode hybrid \
  --num-worlds 40 --pool-size 480 --min-imp-margin 1.50 --min-t-stat 1.30 \
  --boards 48 --seed 45354 --cache data/brill_final_cache.json
```

Defaults in `BayesianSingleDummyBidder` were **not** changed: the gain is seed-dependent and the baseline remains the conservative setting for other experiments.

## Phase 2 — Learned Brill opponent model (rejected)

Fine-tuned `OpponentPolicyNet` style 0 on the 1,300 observed live-Brill decisions (`/tmp/train_opp_brill.py`, checkpoint `/tmp/opp_policy_brill_finetuned.pt`): held-out call-prediction accuracy 68%. Despite the accuracy, wiring it into the wrapper with `opp_nn_rollout=True` gave +2 IMP (default params) and −27 IMP (large params) on tuning seeds — both worse than `hyb_large`'s −54.

After the Phase 4 harvest supplied 9,087 decisions, the model was retrained (`/tmp/train_opp_large.py`, checkpoint `/tmp/opp_policy_brill_large.pt`; held-out accuracy 64.6%) and retested inside `hyb_large`. It was **much worse: +55 IMP** versus `hyb_large` on the tuning seeds (9/144 boards changed). **Not adopted** in either form; predicting Brill's call better does not improve rollout decisions.

## Phase 3 — Strain/level decider (rejected)

[`StrainDecider`](../research/../src/bid/bayesian_search.py) prototype (`/tmp/strain_decider.py`) added same-level strain alternatives (`3NT→4H/4S/5C/5D`, `6NT→6S/6H/6D/6C`, etc.) to the Bayesian candidate set on game/slam decisions, letting exact-DD rollouts pick the strain. On the tuning seeds it changed 2/144 boards for −1 IMP. **Not adopted** — no measurable benefit, and it increases rollout cost.

## Phase 4 — Larger supervised harvest (completed)

Added [`research/harvest_brill_supervised.py`](../research/harvest_brill_supervised.py), which records each live-Brill decision with the 158-feature encoding, Brill's `requires` string and exact DD tricks for the actual declarer. A 48-board pilot produced 438 rows in 263s; the full 1,000-board harvest (seed `7777`) completed in 9,795s with **9,087 rows** (8,5 MB) at `/tmp/brill_supervised_1000.jsonl`, cache `/tmp/brill_harvest_1000.json` (9,086 cache hits, 0 misses on replay). Command:

```bash
PYTHONPATH=src:research .venv/bin/python3 research/harvest_brill_supervised.py \
  --boards 1000 --seed 7777 --cache /tmp/brill_harvest_1000.json \
  --out /tmp/brill_supervised_1000.jsonl
```

This dataset was used to retrain the opponent model (Phase 2 revisited above); the result was negative. It remains available for future sequence-mining experiments with enough occurrences per pattern. No adopted change depends on it.

## Overall outcome

Of the four phases, only **Phase 1** produced a validated improvement: `−35 IMP/144` on untouched seeds (≈0.24 IMP/board). That reduces the measured gap from +2.19 to +1.94 IMP/board on those seeds, but does not close it. Phases 2 and 3 were tested and rejected on paired evidence; Phase 4 is data collection for a future attempt at the larger, system-level gap. No DSL rules were added by this program.

The generated dump/model files under `data/` were pruned; the retained data file for this program's source match is [`data/brill_big_losses.json`](../data/brill_big_losses.json). All summary tables above remain in this document; the temporary sweep/validation dumps and rejected opponent checkpoints are no longer in the repository.

---

## Phase 5 / Round 13 — Structural Audit & Ablation of `brill_big_losses.json`

### Root-cause attribution across the 49 big-loss boards and 9,087 live Brill decisions

Cross-referencing [`data/brill_big_losses.json`](../data/brill_big_losses.json) (`455` gross det IMP lost, `352` gross hybrid IMP lost across `44256 / 67413 / 28146`) against [`system/brill_distilled.dsl`](../system/brill_distilled.dsl) and the 1,000-board (`9,087`-call) live Brill harvest identified **242 `CALL`-mutated rules** (`188` base `BD_*` rules + `43` `_JPS_` splits, plus suitc variants) introduced during DD self-play/JPS optimization:
- **36 of the 49 big-loss boards** (`339 / 455` det IMP = `74.5%`; `261 / 352` hybrid IMP = `74.1%`) execute at least one of those 242 mutated rules.
- **Out-of-sample live Brill agreement (`seed=7777`, `9,087` calls)** dropped from **`79.5%`** (`brill_distilled.dsl`) to **`76.6%`** (`brill_gpu_evolved.dsl`) to **`69.3%`** (`brill_jps_diff.dsl`), while false competitive bids when Brill passes jumped from **`3.8%` (`153/4,062`)** to **`14.8%` (`603/4,062`)**.
- Six root-cause buckets account for all 49 big losses: **(A)** self-play/JPS psychic overcalls (`12` bds, `+107` det), **(B)** corrupted `1C->1NT` / `1NT->2C` openings (`8` bds, `+80`), **(C)** uncontested dropouts & `_partner_hcp_window` / `opponents_bid` mismatches (`8` bds, `+69`), **(D)** wrong-strain / NT-blast mutations (`6` bds, `+65`), **(E)** takeout/power-`X` penalty pass-outs (`7` bds, `+59`), and **(F)** competitive Michaels / fit-jump gaps (`8` bds, `+75`).

### Reproducible candidate builder & `Val2500` offline benchmark

Added [`research/r13_gap_closure.py`](../research/r13_gap_closure.py) with three modular rule edits (`C1` psychic competitive purge of `35` rules; `C2` coupled uncontested restores, `shortest_suit_len > 1.5` `1NT` guards, Stayman `heart_len <= 3.5`, and constructive fallbacks; `C3` preempt-`X` / power-`X` follow-ups and aligned `1C-2C`/`1D-2D` Michaels replacing `R6_MICHAELS_COMP_2S`, pruned via `Val2500` dropping `R13_MICHAELS_1C_ADV_2S`/`2H`), plus a targeted `constructive_passout_alert` gate in `src/bid/bayesian_search.py`.

| Variant | Rules | `Val2500` vs `champion_system` | `Val2500` vs `ben_21gf_distilled` | `Val2500` `sum2` |
| :--- | ---: | ---: | ---: | ---: |
| `BASE` (`bda2cef`) | 2,040 | +2,942 | +5,025 | +7,967 |
| `C1` (psychic purge) | 2,040 | +3,867 | +5,679 | +9,546 |
| `C1 + C2_clean` | 2,046 | +3,985 | +5,560 | +9,545 |
| `C1 + C2_clean + C3` | 2,062 | +3,988 | +5,543 | +9,531 |

### Reserved tuning-seed evaluation (`35607 / 15332 / 83587`, 144 boards vs `remote_brill`)

Sign convention: **remote Brill's net** (negative delta = candidate improved our score).

| Candidate | Mode | Total Brill IMP | Paired Δ vs control | Changed boards | Verdict |
| :--- | :--- | ---: | ---: | ---: | :--- |
| `HEAD` (`bda2cef`) | `det` | +262 (`+55/+103/+104`) | — | — | Baseline |
| `C1` (35 psychic rules reverted) | `det` | +315 (`+64/+142/+109`) | **+53 IMP (worse)** | 18 / 144 | **Rejected** |
| `C1 + C2_clean` | `det` | +322 (`+66/+148/+108`) | **+60 IMP (worse)** | 31 / 144 | **Rejected** |
| `C1 + C2_clean + C3` | `det` | +322 (`+66/+148/+108`) | **+60 IMP (worse)** | 31 / 144 *(C3 changed 0 vs C1+C2)* | **Rejected** |
| `C2_clean` (`--no-c1`) | `det` | +267 (`+55/+109/+103`) | **+5 IMP (worse)** | 16 / 144 | **Rejected** |
| `C2_clean + C3` (`--no-c1`) | `det` | +259 (`+55/+105/+99`) | **−3 IMP (+3 better)** | 18 / 144 | **Rejected** (`< 20 IMP` gate) |
| `HEAD` + `constructive_passout_alert` | `hyb_large` | +214 (`+72/+86/+56`) | **+6 IMP vs Phase 1 `+208` (worse)** | 4 / 144 | **Rejected & reverted** |

### Key negative findings & outcome

1. **`Val2500` vs live Brill divergence (`C1`)**: Purging the 35 psychic competitive overcalls gained `+1,579 IMP` on `Val2500` (`champ+ben`) yet **lost `53 IMP` against live `remote_brill`** on `35607/15332/83587` (`72` vs `102` contested boards; Brill converted freed uncontested auctions into games). Inspecting only `≥5 IMP` loss boards (`brill_big_losses.json`) creates selection bias that hides boards where light interference disrupted Brill.
2. **Constructive / convention fixes (`C2`, `C3`) & Bayesian gate**: Without `C1`, `C2_clean` was flat (`+5` Brill IMP) and `C2_clean + C3` gained only `-3` Brill IMP (`+3` for us, `C3` contributing `−8` across two boards) — far short of the protocol's `≥20 IMP` paired gate. The `constructive_passout_alert` gate changed 4/144 boards for `+6` Brill IMP (`src/bid/bayesian_search.py` reverted).
3. **Adoption verdict**: **Nothing adopted.** Step C unseen validation (`71829/90415/63108`) was intentionally skipped so those seeds remain untouched. Both production artifacts remain unchanged:
   - `system/brill_jps_diff.dsl` SHA-256: `bcdf5e9ecc03680382d278c77ded77ca8e380208b3478c7094fdb1d2458c08a9`
   - `data/diff_dsl_jps.pt` SHA-256: `8741e1906267660a7bedd5e53e285bd4638d71c36141deea3ca597f3ea04759d`
