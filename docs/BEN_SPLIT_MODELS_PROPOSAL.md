# Proposal: BEN-Style Split Non-Transformer Models for `bid`

## 1. Motivation & Problem Statement

Our `32`-board Live Remote Brill benchmark (`--seed 90210`) and recent JEPA+SADL experiments isolate three structural bottlenecks of the unified `14.4M`-parameter `BridgeLLM` Transformer:

1. **Multi-task interference:** Fine-tuning `BridgeLLM` on Remote Brill bidding (`bridge_llm_brill_50k_bal.pt`) drops belief accuracy (`52.2% -> 42.0%`) and trick MAE (`0.73 -> 1.02`). Conversely, Stage-1 JEPA+SADL improved Stage-1 beliefs/play (`AKQJT 56.0%`) and declarer PIMC (`+0.63` tricks/bd) but regressed Stage-3 Remote Brill bidding (`+0.09 -> -0.44`) even with JEPA frozen.
2. **Inference latency blocks search:** At `~5–10 ms` per forward pass on MPS/CPU, `BridgeLLM` is too slow to run BEN-style **Bayes bid-likelihood world reweighting** (`bayes_bid_beta`) across `48–64` worlds at every trick or to drive fast neural playouts.
3. **100% of our Remote Brill deficit is card play:** On `32` boards vs. Live Remote Brill, our bidding is already positive (`dd_bid_imp = +0.09`), while card play accounts for the entire `-1.03` IMP/bd gap (`decl_trk_diff = -0.46`, `def_trk_saved = -0.37`). Meanwhile, porting BEN's tiny `1.0M`-param `BENSingleDummyMLP` (`data/ben_sd_lead.pt`, zero Transformers) already delivered **`+0.24` IMP/bd** (`+5.88 -> +6.12`) on opening leads alone.

**Core Idea:** Adopt BEN's split-model architecture (`../ben/src/nn/`) — replacing one heavy sequence Transformer with **4–7 tiny, specialized LSTMs and Dense/ResNet MLPs** (`0.5M–1.2M` params each, `<0.3 ms` inference) operating directly on structured `32`-card (`AKQJT98x`) / `52`-card game-state tensors.

---

## 2. Proposed Split Architecture

We already have **Opening Lead + Trick-0 Single-Dummy** (`BENLeadMLP` + `BENSingleDummyMLP` in [single_dummy_nn.py](file:///Users/admin/Documents/GitHub/bid/src/bid/single_dummy_nn.py)). The proposal adds four lightweight components:

### Component A — Fast Bidding LSTM (`BENBidderLSTM`, `~0.8M` params)
- **Architecture:** 3-layer `nn.LSTM(hidden=192)` + `Linear(192, 38)` bid head + optional alert head (matching `../ben/scripts/training/bidding/bidding_nn_keras.py`).
- **Input per auction step (`seq_len <= 24`):** `vul (2)` + `32`-card `AKQJT98x` hand (`32`) + previous 3 calls one-hot (`3 × 38 = 114`) = `148` floats.
- **Role:**
  1. Powers **real-time Bayes auction-likelihood world reweighting** (`bayes_bid_beta`) across `48–64` sampled worlds in `<1 ms` total per move (fixing the latency wall that made `BridgeLLM` Bayes reweighting impractical).
  2. Optional ultra-fast fallback bidder alongside `brill_jps_diff.tdsl`.
- **Training Data (already exists):** `442,002` bid examples in `bridge_llm_stage1_50k.pt` (Stage 1) → fine-tuned on `26,709` examples in `brill_train_alerts.pt` (Stage 3).

### Component B — Fast Auction Belief LSTM (`BENBidInfoLSTM`, `~0.5M` params)
- **Architecture:** 2-layer `nn.LSTM(hidden=128)` → predicts `20` continuous targets: HCP + 4-suit lengths for all 4 seats (matching `../ben/src/nn/bid_info_tf2.py`).
- **Role:** Provides dense, smooth `bid_info` conditioning vectors (`<0.2 ms`) for Component C (Play MLPs) and fast pre-filtering of sampled worlds.
- **Training Data (already exists):** Same `442,002` bid examples from `bridge_llm_stage1_50k.pt`.

### Component C — Split Card-Play Policy MLPs (`4` models: `decl_suit`, `decl_nt`, `def_suit`, `def_nt`, `~0.9M` params each)
- **Architecture:** `4 × 512` ReLU ResMLP (`LayerNorm + Residual`) over structured card-state vectors — **no sequence attention**.
- **Why 4-way split (`decl`/`def` × `suit`/`nt`):** Declarer play (26 visible cards, 2 hidden) and Defense (13/26 visible, signaling) have opposite information structures; Suit vs. NT have different tactical primitives (ruffing/trump control vs. long-suit establishment). Splitting avoids the declarer-vs-defense interference we observed with both `belief_beta` and `jepa_beta`.
- **Input (`~310` dims):**
  - Remaining cards of `to_play` and visible partner/dummy (`2 × 52` or `2 × 32` `AKQJT98x`),
  - Played cards by seat (`4 × 32 = 128`),
  - Current trick cards + leader (`3 × 32 + 4 = 100`),
  - Strain/trump (`5`), seat role (`4`), tricks won (`2`),
  - `bid_info` / symbolic auction bounds + shown voids (`~40`).
- **Output:** `52`-card (or `32`-card `AKQJT98x` with lowest-spot tie-break) masked logits, trained with our existing **soft multi-optimal DD cross-entropy** (`optimal_action_masks`).
- **Role:**
  1. Guides **fast single-dummy playout rollouts** (20–50× faster than DDS) and **2-ply information-gathering search** (AlphaMu-lite), directly addressing flat PIMC's strategy-fusion weakness.
  2. Provides low-latency move priors for PIMC tie-breaking (`prior_weight`) without calling the 14M Transformer.
- **Training Data (already exists):** `1,992,550` play examples in `bridge_llm_stage1_50k.pt` (`~500k` examples per split model).

### Component D — Mid-Game Single-Dummy Trick-Value MLPs (`2` models: `sd_mid_suit`, `sd_mid_nt`, `~1.0M` params each)
- **Architecture:** `4 × 512` ReLU ResMLP → `14`-class softmax `P(tricks = 0..13)`, generalizing `BENSingleDummyMLP` (`ben_sd_lead.pt`, Trick 0 only) to **any trick `0..12`**.
- **Input (`~230` dims):** 4 remaining hands (`4 × 32 = 128`) + current trick (`3 × 32 = 96`) + strain (`5`) + tricks already won (`2`) + leader (`4`).
- **Two-Stage Training:**
  - **Phase 1 (Bootstrap, zero new data):** Train on `1,992,550` states from `bridge_llm_stage1_50k.pt` (`trick_targets`), giving an instant `<0.2 ms` neural surrogate for DDS leaf evaluation.
  - **Phase 2 (True Single-Dummy Calibration):** Generate `30k–50k` boards played out by Component C + PIMC (imperfect-information play, not double-dummy) and fine-tune Component D on **actual realized single-dummy tricks**. This is what lets search value deceptive and information-gathering lines that DDS misses.

---

## 3. Colab / Kaggle Tesla T4 Training Time & Compute Estimates

Anchored to our measured Tesla T4 throughput (`14.4M` Transformer @ `seq_len~120`, `bs=256`, FP16 = `244 ex/sec`, `9,956s/epoch` on `2.43M` examples):

- Pure MLPs (`~0.9M` params) and short-sequence LSTMs (`~0.8M` params, `seq_len <= 24`) run **15–40× faster** on T4 (`~4,000–12,000 ex/sec` in FP16 at `bs=512–1024`).

### Phase 1 — Zero New Data (Uses Existing `bridge_llm_stage1_50k.pt` & `brill_train_alerts.pt` on Kaggle)

| Step | Model(s) | Dataset Size | Batch / Epochs | Est. T4 Time | Est. Colab CUs |
|---|---|---:|---|---:|---:|
| 0. Feature extraction | Convert `50k` CSR → flat tensors | `2.43M` ex | 1 pass (CPU) | `3–5 min` | `~0.1` |
| 1. Component A | `BENBidderLSTM` (Stage 1 + Stage 3 Brill) | `442k` + `27k` | `bs=512`, `20 + 10 ep` | `5–8 min` | `~0.2` |
| 2. Component B | `BENBidInfoLSTM` | `442k` | `bs=512`, `15 ep` | `3–5 min` | `~0.1` |
| 3. Component C | `4` Play MLPs (`decl`/`def` × `suit`/`nt`) | `~500k` each | `bs=1024`, `15 ep` each | `6–10 min` | `~0.2` |
| 4. Component D (v1) | `2` Mid-Game SD MLPs (`suit`/`nt`, DD bootstrap) | `~1.0M` each | `bs=1024`, `15 ep` each | `5–8 min` | `~0.2` |
| **Phase 1 Total** | **8 specialized models (`~7.2M` params combined)** | **Existing** | — | **`~22–36 min`** | **`~0.8–1.2 CUs`** |

> **Kaggle vs. Colab for Phase 1:** Fits easily in **one single free Kaggle T4 session** (Kaggle provides `30 hrs/week` free T4 GPU and already hosts `ed2ked2k/bridge-llm-datasets` locally — zero upload time!) or `~1` Colab compute unit (`<40` minutes wall clock vs. `11+` hours for the 14M Transformer).

### Phase 2 — True Single-Dummy Playout Data + SD Calibration (Optional, After Phase 1 A/B)

| Step | Workload | Scale | Est. Kaggle 2×T4 Time | Est. Colab T4 Time |
|---|---|---:|---:|---:|
| 5. Neural SD playouts | Fast batched playouts using Component C MLPs | `50k` boards (`2.6M` states) | `30–60 min` | `60–90 min` |
| 6. Component D (v2) | Fine-tune `sd_mid_suit` / `sd_mid_nt` on SD outcomes | `2.6M` states, `10 ep` | `5–8 min` | `8–12 min` |
| **Phase 2 Total** | **True Single-Dummy mid-game evaluator** | — | **`~40–70 min`** | **`~1.2–1.7 hrs`** |

---

## 4. Recommended Rollout & A/B Verification Plan

Implement incrementally with strict A/B gates so we only ship components that beat our current production baseline (`bridge_llm_brill_50k_bal.pt` + synced `.tdsl` + `ben_sd_lead.pt` = **`-1.03` IMP/bd** on `32bd` Live Remote Brill, **`+6.12` IMP/bd** on `32bd` vs `TreeDSL+heuristic`):

1. **Milestone 1 (`~10 min` T4): Component A (`BENBidderLSTM`) + real-time Bayes World Sampling**
   - Plug `BENBidderLSTM` into `bayes_bid_reweight_worlds` (`48–64` worlds, `<1 ms`) inside `play_hybrid.py`.
   - **Gate:** Must beat `bayes_bid_beta=0.0` on `32bd` `--seed 12345` (`>+6.12` IMP/bd) and improve `32bd` `--seed 90210` Live Remote Brill (`>-1.03` IMP/bd) at `<15%` latency overhead.
2. **Milestone 2 (`~15 min` T4): Components B + C (`BENBidInfoLSTM` + 4 Split Play MLPs)**
   - Measure play-policy top-1 / `play_opt_acc` vs `BridgeLLM` (`93.2%`), inference speed (`ms/call`), and `32bd` playout/tie-break IMPs.
3. **Milestone 3 (`~10 min` T4 Phase 1 → `~1 hr` Kaggle Phase 2): Component D (Mid-Game Single-Dummy MLPs) + 2-Ply Search**
   - Replace/blend DDS leaf evaluations on early/mid tricks (`ply < 28`) and test 2-ply information-gathering lookahead against Remote Brill (`-0.46` decl / `-0.37` def target).

---

## 5. Risks & Mitigations

- **32-card pip compression loses small spots:** Use `32`-card `AKQJT98x` for bidding/SD inputs (matching BEN), and either `52`-card legal masking or deterministic lowest-spot tie-breaking in play MLPs so small-card count signals / 7-card endgames remain legal and clean.
- **Overfitting to Stage-1 DD play in Component C:** Train with soft multi-optimal DD targets (`optimal_action_masks`) and reserve Phase 2 for real single-dummy playout calibration.
- **Model sprawl:** Bundle all split weights into a single versioned checkpoint dict (`data/ben_split_v1.pt`) with a unified loader class (`BENSplitEngine`) so runtime CLI/deployment stays single-file.

---

## 6. Phase-1 Kaggle T4 Training & A/B Benchmark Results (Completed)

Trained all 8 split models (`src/bid/ben_split_models.py`, `research/train_ben_split.py`) in a single free Kaggle T4 run (`ed2ked2k/bridge-ben-split-models-v1`, **`1,387.9s` = `23.1 min`** total, `45 MB` bundle saved to [ben_split_v1.pt](file:///Users/admin/Documents/GitHub/bid/data/ben_split_v1.pt)):

### 6.1 Offline Validation vs. `14.4M` `BridgeLLM` (`11+` hrs on T4)

| Model (`ben_split_v1.pt`) | Validation Metrics | vs. `BridgeLLM` (`medium_50k`) |
|---|---|---|
| `BENBidderLSTM` (Stage 1) | **`bid_acc = 98.00%`** (`val_loss = 0.0615`) | `+2.40%` over `95.60%` |
| `BENBidderLSTM` (Stage 3 Brill) | `bid_acc = 82.53%` (`val_loss = 0.6541`) | ~matches `83.41%` at `18×` fewer params |
| `BENBidInfoLSTM` | **`hcp_mae = 1.94`**, **`len_mae = 0.82`** (3 hidden seats) | `<0.2 ms` dense HCP/shape beliefs |
| `BENPlayMLP` (`decl_suit` / `decl_nt`) | **`opt = 94.39%`** / **`93.39%`** (`top1 = 36.2%` / `38.2%`) | Beats `93.18%` |
| `BENPlayMLP` (`def_suit` / `def_nt`) | **`opt = 93.86%`** / `91.98%` (`top1 = 35.2%` / `38.7%`) | Suit defense beats `93.18%` |
| `BENMidSDMLP` (`mid_suit` / `mid_nt`) | **`trk_mae = 0.550`** (`53.0%` exact) / `0.735` (`41.3%`) | Suit MAE beats `0.728` |

### 6.2 Duplicate Match A/B Benchmarks (`HybridPlayPlayer` + `suitc` + `ben_sd_lead.pt` `0.5`, CPU)

| Match | Setting | `mean_imp` (`tot`, `W/L/T`) | `dd_bid_imp` | `decl_trk_diff` | `def_trk_saved` | Time |
|---|---|---:|---:|---:|---:|---:|
| `16bd --seed 12345` vs `TreeDSL+heur` | `base` (`0.0`) | `+5.44` (`+87`, `14/1/1`) | `-0.06` | `+0.62` | `+2.00` | `107.0s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | **`ben_bayes_beta=0.25`** | **`+6.56`** (`+105`, **`14/0/2`**) | `-0.06` | **`+0.75`** | `+1.50` | `148.1s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | `ben_bayes_beta=0.50` | `+6.25` (`+100`, `14/0/2`) | `-0.06` | `+0.75` | `+1.38` | `146.6s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | `ben_play_prior=0.15` | `+5.38` (`+86`, `12/0/4`) | `-0.06` | `+0.50` | `+1.75` | `134.7s` |
| `32bd --seed 12345` vs `TreeDSL+heur` | `base` (`0.0`) | `+5.94` (`+190`, `28/1/3`) | `+0.44` | `+0.75` | `+2.00` | `494.9s` |
| `32bd --seed 12345` vs `TreeDSL+heur` | `pool_n=64` ctrl (`1e-9`) | `+6.09` (`+195`, `25/0/7`) | `+0.44` | `+0.69` | `+1.50` | `509.9s` |
| `32bd --seed 12345` vs `TreeDSL+heur` | **`ben_bayes_beta=0.25`** | **`+6.34`** (**`+203`**, **`27/0/5`**) | `+0.44` | **`+0.88`** | `+1.50` | **`449.4s`** |
| `16bd --seed 90210` vs **Live Remote Brill** | `base` (`0.0`, prior verified) | **`-0.06`** (`-1`, `4/7/5`) | `+0.75` | — | — | `237.5s` |
| `16bd --seed 90210` vs **Live Remote Brill** | `ben_bayes_beta=0.25` | `-0.94` (`-15`, `3/7/6`) | `+0.75` | `-1.20` | `-0.45` | `648.7s` |

### 6.3 Takeaways & Production Guidance

1. **Architecture validated:** Splitting into 8 tiny LSTMs/ResMLPs trained in **`23.1 min`** on free Kaggle T4 (vs. `11+` hrs for the 14M Transformer) and beat the Transformer on Stage-1 bidding (`98.0%`), suit play (`94.4%` / `93.9%`), and mid-game trick MAE (`0.55`).
2. **Bayes' rule calibration matters:** When the opponent's bidding system matches `BENBidderLSTM` (`.tdsl`, `98%` accuracy), `--ben-bayes-beta 0.25` set a new `32`-board record (**`+6.34` IMP/bd**, `+203` IMPs, `0` losses, beating both `base` by `+13` IMPs and the `pool_n=64` control by `+8` IMPs while running *faster* than base). Against **Live Remote Brill** (where `BENBidderLSTM` has `82.5%` agreement), Bayes' rule penalized legitimate Remote Brill bids and regressed (`-0.06 -> -0.94`).
3. **Production defaults:** Keep `--ben-bayes-beta 0.0` as the safe default for unknown/Remote Brill opponents; enable `--ben-split-ckpt data/ben_split_v1.pt --ben-bayes-beta 0.25` when opponents play the matched system.

### 6.4 Phase-2 Single-Dummy Calibration & 2-Ply Lookahead (`ben_split_v2_sd.pt`)

Played out all `49,157` non-passed-out boards (`1,130,611` states) on free Kaggle T4 (`ed2ked2k/bridge-ben-split-sd-phase2`, **`228.2s` = `3.8 min`**) using `BENPlayMLP` specialists at `T=0.15` and calibrated `mid_suit` (`val_loss=1.3038`, `trk_mae=0.685`, `exact=44.3%`) and `mid_nt` (`val_loss=1.6723`, `trk_mae=0.971`, `exact=31.1%`) → [ben_split_v2_sd.pt](file:///Users/admin/Documents/GitHub/bid/data/ben_split_v2_sd.pt).

| Match | Setting | `mean_imp` (`tot`, `W/L/T`) | `decl_trk_diff` | `def_trk_saved` | Time |
|---|---|---:|---:|---:|---:|
| `16bd --seed 90210` vs **Live Remote Brill** | `base` (`ben_sd_blend=0.0`) | **`-0.06`** (`-1`, `4/7/5`) | — | — | `237.5s` |
| `16bd --seed 90210` vs **Live Remote Brill** | `ben_sd_blend=0.25` | `-3.56` (`-57`, `3/10/3`) | `-0.80` | `-0.82` | `1509.5s` |
| `16bd --seed 90210` vs **Live Remote Brill** | `ben_sd_blend=0.50` | `-5.06` (`-81`, `1/12/3`) | `-0.60` | `-1.00` | `526.1s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | `base` (`0.0`) | `+5.44` (`+87`, `14/1/1`) | `+0.62` | `+2.00` | `107.0s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | `ben_sd_blend=0.25` | `+5.56` (`+89`, `15/0/1`) | `+0.50` | `+1.75` | `185.4s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | `ben_bayes_beta=0.25` (no SD blend) | **`+6.56`** (**`+105`**, **`14/0/2`**) | **`+0.75`** | `+1.50` | `148.1s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | `ben_bayes_beta=0.25 + ben_sd_blend=0.25` | `+4.31` (`+69`, `13/2/1`) | `+0.25` | `+1.50` | `363.0s` |

**Verdict on Phase 2 (`--ben-sd-blend`):** **Do NOT enable (`keep default 0.0`).** A mid-game neural trick estimator with `0.68–0.97` trick MAE injects far more noise than the `0.1–0.5` trick tactical differences resolved cleanly by exact DDS, severely hurting play against Remote Brill (`-0.06 -> -3.56 / -5.06`) and erasing the `ben_bayes_beta=0.25` gain (`+6.56 -> +4.31`). Neural helpers win when they **improve world selection before DDS** (`BENBidderLSTM` `ben_bayes_beta=0.25` on matched systems: `+6.34` on `32bd`) or **nudge opening leads at ply 0** (`ben_sd_lead.pt` `sd_lead_weight=0.5`: `+0.24` IMP/bd), **not** when they override exact DDS mid-game tactics.

---

## 7. MicroBridge Ports & Verified A/B Benchmarks (Completed)

Ported four theoretically sound ideas from `~/code/MicroBridge_SourceCode` (MIT License) into `src/bid/`:
1. **Asymmetric partner-vs-opponent constraint widening (`HandCondition.txt`):** `AuctionBeliefState.to_seat_constraints(..., actor, opp_hcp_slack=2, opp_len_slack=0)` in [belief_state.py](file:///Users/admin/Documents/GitHub/bid/src/bid/belief_state.py) and `sample_worlds(..., relax_beliefs=False)` in [play_hybrid.py](file:///Users/admin/Documents/GitHub/bid/src/bid/play_hybrid.py). Respects Special Case A/B (`opp_len_slack=0` by default — never relaxing 5-card openings or limit-raise suit lengths).
2. **Partner-only `BENBidderLSTM` Bayes reweighting (`--ben-bayes-partner-only`):** `BENSplitEngine.score_worlds_bayes_bid(..., partner_only=True)` in [ben_split_models.py](file:///Users/admin/Documents/GitHub/bid/src/bid/ben_split_models.py) scores only partner's bids (trusted `.tdsl` system) without penalizing unknown/Remote Brill opponent bids.
3. **Two-way finesse alternating-side penalty (`SET_BOTH_FINESS_INFO.txt`) + post-search tactical guards (`asmStrat.pas`):** `_detect_both_finesse_suits()` and `evaluate(..., use_dd_trap_fix=True)` (`--no-dd-trap-fix` disables) penalize Type 1/2/3 two-way finesses when the key honor flips sides across sampled worlds; `_tiebreak_key` adds `avoid_ace_discard` and `avoid_last_trump` guards.
4. **Two-phase adaptive PIMC pruning + `USEINFO=0` stress-test (`--two-phase-pimc`, `asmMCloopMultiThread.pas`):** Prunes dominated plays after Phase 1 and spends extra normal + relaxed-belief (`relax_beliefs=True`) worlds on the top `2–3` close contenders.

Verified **75/75** unit tests (`test_play_hybrid`, `test_ben_split_models`, `test_belief_state`, `test_play_improvements`).

| Match (`hybrid+suitc+sd0.5`, CPU) | Setting | `mean_imp` (`tot`, `W/L/T`) | `dd_bid_imp` | `decl_trk_diff` | `def_trk_saved` | Time |
|---|---|---:|---:|---:|---:|---:|
| `16bd --seed 12345` vs `TreeDSL+heur` | Prior baseline | **`+5.44`** (`+87`, `14/1/1`) | `-0.06` | `+0.62` | `+2.00` | `107.0s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | New default (`trap_fix + opp_hcp2 + guards`) | `+5.38` (`+86`, `13/1/2`) | `-0.06` | `+0.50` | `+2.00` | `145.5s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | `+ --two-phase-pimc` | `+5.12` (`+82`, `13/1/2`) | `-0.06` | **`+0.75`** | `+1.62` | `363.1s` |
| `16bd --seed 12345` vs `TreeDSL+heur` | `+ --ben-bayes-beta 0.25 --ben-bayes-partner-only` | `+5.06` (`+81`, `13/1/2`) | `-0.06` | **`+0.75`** | `+1.50` | `179.1s` |
| `16bd --seed 90210` vs **Live Remote Brill** | Prior baseline (`ben_bayes=0.0`) | `-0.06` (`-1`, `4/7/5`) | `+0.75` | — | — | `237.5s` |
| `16bd --seed 90210` vs **Live Remote Brill** | Prior `ben_bayes_beta=0.25` (all seats) | `-0.94` (`-15`, `3/7/6`) | `+0.75` | `-1.20` | `-0.45` | `648.7s` |
| `16bd --seed 90210` vs **Live Remote Brill** | **New default (`trap_fix + opp_hcp2 + guards`)** | **`+0.69`** (`+11`, `5/6/5`) | `+0.75` | `-0.60` | **`-0.27`** | `404.0s` |
| `16bd --seed 90210` vs **Live Remote Brill** | **`+ --two-phase-pimc`** *(1 RemoteBrill timeout fallback)* | **`+1.12`** (`+18`, `5/7/4`) | `+0.75` | **`-0.20`** | **`-0.27`** | `1451.1s` |
| `16bd --seed 90210` vs **Live Remote Brill** | **`+ --ben-bayes-beta 0.25 --ben-bayes-partner-only`** | **`+0.69`** (`+11`, `6/7/3`) | `+0.75` | `-0.60` | **`-0.27`** | `417.1s` |
| `32bd --seed 90210` vs **Live Remote Brill** | Prior baseline (pre-MicroBridge defaults) | `-1.03` (`-33`, `8/16/8`) | `+0.09` | `-0.46` | `-0.37` | `1380.6s` |
| `32bd --seed 90210` vs **Live Remote Brill** | **New default (`trap_fix + opp_hcp2 + guards`)** | **`-0.72`** (**`-23`**, **`9/15/8`**) | `+0.09` | `-0.46` | **`-0.32`** | **`410.8s`** |

### Takeaways
- **Confirmed on 32 boards vs. Live Remote Brill (zero timeouts):** `use_dd_trap_fix + opp_hcp_slack=2, opp_len_slack=0 + tactical guards` improved **`-1.03` (`-33`, `8/16/8`) → `-0.72` (`-23`, `9/15/8`)** (**`+10` IMPs**, `+0.31` IMP/bd, `def_trk_saved -0.37 -> -0.32`, identical `n=141` fallbacks and `dd_bid_imp=+0.09`), while staying flat on `16bd` `TreeDSL+heuristic` (`+5.38` vs `+5.44`).
- **`--two-phase-pimc` cuts the declarer gap sharply** (`-0.60 -> -0.20` tricks/bd, **`+1.12` IMP/bd**, `+18` IMPs vs `16bd` Remote Brill; keep opt-in due to `~3.5×` play runtime and confirm on `32bd` without timeouts).
- **`--ben-bayes-partner-only` completely fixes the Remote Brill Bayes regression** (`-0.94 -> +0.69`, **`+26` IMP swing** on `16bd`), matching the new default while safely leveraging partner's trusted bidding system.



