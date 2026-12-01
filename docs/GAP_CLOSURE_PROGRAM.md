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
