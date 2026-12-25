# BridgeLLM Training, Fine-Tuning & Deployment Pipeline

This document specifies the complete end-to-end training, fine-tuning, evaluation, and hybrid deployment pipeline for `BridgeLLM` (the unified multi-head Bridge Transformer covering both bidding and card play).

---

## 1. Overview & End-to-End Pipeline

`BridgeLLM` is trained across three progressive stages—**Stage 1 (Multi-Task SFT)**, **Stage 2 (Duplicate Self-Play RL)**, and **Stage 3 (Remote Brill Distillation + Active DAgger + Replay Fine-Tuning)**—and deployed either standalone or as the neural fallback inside a guarded `TreeDSL -> [HYB]` hybrid bidder paired with PIMC card play.

```mermaid
flowchart TD
    S0["Stage 0: Tokenization and State Encoding (bridge_tokenizer.py)"] --> D1["Stage 1 Data Gen (build_bridge_llm_dataset.py)"]
    D1 -->|"10k boards, DD play teacher"| SFT["Stage 1 Multi-Task SFT (train_bridge_llm.py)"]
    SFT -->|"bridge_llm_medium_10k.pt"| RL["Stage 2 Duplicate Self-Play RL (rl_bridge_llm.py)"]
    SFT -->|"bridge_llm_medium_10k.pt (init)"| S3H["Stage 3A Remote Brill Harvest (distill_brill_llm.py --mode harvest)"]
    S3H -->|"brill_500.pt, brill_2000.pt"| S3D["Stage 3B Active DAgger (distill_brill_llm.py --mode dagger)"]
    S3D -->|"brill_dagger.pt mixed into brill_2500.pt"| S3FT["Stage 3C Replay Fine-Tuning (distill_brill_llm.py --mode finetune / Colab)"]
    D1 -->|"6,000 replay examples"| S3FT
    S3FT -->|"bridge_llm_brill_2500.pt (recommended)"| HYB["Guarded Hybrid Deployment (BeliefStateBidder + TDSL -> HYB + PIMC)"]
    RL -->|"bridge_llm_medium_rl.pt"| HYB
    HYB --> EVAL["Duplicate IMP Evaluation (eval_bridge_llm.py)"]
    S3FT --> KAG["Public Release (Kaggle Model and Datasets)"]
```

---

## 2. Model Architecture & Tokenizer

### 2.1 Semantic-Atom Tokenizer (`src/bid/bridge_tokenizer.py`)

- **Fixed OOV-free vocabulary**: `VOCAB_SIZE = 426`, including:
  - Special tokens (`SPECIAL_TOKENS`): `<pad>` (`0`), `<bos>` (`1`), `<sep>` (`2`), `<think>` (`3`), `</think>` (`4`), `<alert>` (`5`), `</alert>` (`6`), `<eos>` (`7`).
  - Structural & role tags: `<phase:bid>`, `<phase:play>`, `<meta>`, `<hand>`, `<dummy>`, `<auction>`, `<tricks>`, `<trick>`, `<contract>`, `<voids>`, `VOID`, `ME:*`, `DLR:*`, `DECL:*`, `ROLE:*`, `REL:*`, `VUL:*`, `MODE:*`, `DBL:*`, `SYS:*`, `OPP:*`, `CARDING:*`, `LEAD:*`.
  - Complete action tokens: 38 standard calls (`0..37`) + 52 cards (`38..89`), yielding `NUM_ACTIONS = 90`.
  - Alert & strategic atoms (`ALERT:*`, `THINK:*`) and code-computed hand/trick statistics (`HCP:0..37`, `CTRL:0..12`, `LTC:0..12`, `LEN_{S,H,D,C}:0..13`, `TRICKS_NS/EW:0..13`, `REMAIN_{LHO,PART,RHO}:0..13`, `NEEDED:7..13`, `VOID_{LHO,PART,RHO}:{S,H,D,C}`, `N:0..52`).
- **Deterministic state representation & strict legality**: Every decision constructs a sequence from code-computed hand/auction/trick atoms (never forcing the Transformer to count points or cards autoregressively) plus an exact boolean `legal_mask` of shape `[90]` (`legal_bidding_mask` / `legal_play_mask`).

### 2.2 Transformer Backbone & Multi-Task Heads (`src/bid/bridge_llm.py`)

`BridgeLLM` is a causal decoder-only Transformer using:
- **Normalization**: `RMSNorm` (`eps=1e-6`).
- **Positional encoding**: Real-valued Rotary Position Embeddings (`_build_rope_cache`, `rope_theta=10000.0`, no complex tensors for MPS safety).
- **Attention & MLP**: Fused causal `F.scaled_dot_product_attention` + `SwiGLUFFN` (`w_gate_up`, `w_down`).
- **Backbone presets** (`BridgeLLMConfig.from_preset`, with `VOCAB_SIZE=426`, `NUM_ACTIONS=90`, `max_seq_len=384`):

| Preset | Layers | Heads | `d_model` | `d_ff` | Exact Parameters | Status / Target Hardware |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `tiny` | 4 | 6 | 192 | 512 | `1,913,311` (~1.9M) | Unit tests & sanity checks |
| `small` | 6 | 8 | 320 | 896 | `7,859,423` (~7.9M) | Fast local CPU/MPS iteration |
| `medium` | 8 | 8 | 384 | 1024 | `14,446,303` (~14.4M) | **Active preset for all released 55 MB checkpoints** |
| `large` | 12 | 10 | 640 | 1728 | `59,963,103` (~60.0M) | Colab L4 / A100 scale-up target |

- **Pooled decision heads** (pooled from the final valid token index `seq_lens - 1`):
  1. `policy_logits` `[B, 90]`: Masked with `-1e9` (`float32`) or `-1e4` (`float16`/`bfloat16`) on illegal actions via `mask_policy_logits`.
  2. `belief_logits` `[B, 52, 4]`: Relative-seat hidden-card distribution (`0=me`, `1=LHO`, `2=partner`, `3=RHO`).
  3. `value_trick_logits` `[B, 14]`: Declarer trick distribution over `0..13`.
  4. `value_imp` `[B]`: Scalar expected duplicate IMP value.
  5. Optional `lm_logits` `[B, T, 426]`: Weight-tied to `tok_emb.weight` for CoT / `<alert>` prediction when `lm_targets` is provided.

---

## 3. Stage 1: Full-Board Dataset Generation & Multi-Task SFT

### 3.1 Dataset Generation (`research/build_bridge_llm_dataset.py` & `src/bid/bridge_dataset.py`)

Each board is simulated through complete auction + 52-card play using:
- **Bidding teacher**: `BeliefStateBidder` over `system/brill_jps_diff.tdsl` by default (pass `--no-belief-bidder` for raw `TreeDSL`).
- **Card-play teacher**:
  - `dd` (used for Stage 1 datasets): Exact double-dummy optimal solver (`DDSolver.solve_board_cards`, breaking ties to conserve high honors).
  - `hybrid`: Likelihood-weighted PIMC search (`play_hybrid.choose_card`).
  - `heuristic`: Fast rule-based leads & plays (`seat_api`).
- **Packed format**: Stored as `.pt` dicts containing `flat_tokens` (`int16`), CSR-style `offsets` (`int64`), `board_ids`, `phases` (`0=bid`, `1=play`), `legal_masks`, `action_targets`, `belief_targets`, `belief_masks` (True only for unseen cards), `trick_targets`, `imp_targets`, and `metadata`. Forced single-card plays are skipped by default (`skip_forced_plays=True`).

**CLI commands used to generate Stage 1 datasets:**

```bash
# 2k-board starter dataset (~69 MB, 97,427 examples)
.venv/bin/python research/build_bridge_llm_dataset.py \
  --boards 2000 --seed 42 \
  --tdsl system/brill_jps_diff.tdsl \
  --play-teacher dd --hybrid-worlds 4 \
  --max-seq-len 320 \
  --out data/bridge_llm_stage1.pt

# 10k-board full Stage 1 dataset (~348 MB, 487,967 examples)
.venv/bin/python research/build_bridge_llm_dataset.py \
  --boards 10000 --seed 1000 \
  --tdsl system/brill_jps_diff.tdsl \
  --play-teacher dd --hybrid-worlds 4 \
  --max-seq-len 320 \
  --out data/bridge_llm_stage1_10k.pt
```

### 3.2 Multi-Task Supervised Fine-Tuning (`research/train_bridge_llm.py`)

- **Composite objective (`BridgeLLM.compute_loss`)**:
  $$\mathcal{L} = w_{\text{policy}}\,\text{CE}(\text{masked\_logits}, a^*) + w_{\text{belief}}\,\text{CE}_{\text{hidden}}(b, s^*) + w_{\text{trick}}\,\text{CE}(v_{\text{trk}}, t^*) + w_{\text{imp}}\,\text{SmoothL1}(v_{\text{imp}}, \text{imp}^*)$$
  Default weights: `w_policy=1.0`, `w_belief=0.5`, `w_trick=0.25`, `w_imp=0.1`.
- **Zero-leakage validation**: `split_dataset_by_board(..., val_frac=0.1, seed=42)` keeps all bidding and card-play decisions from the same `board_id` strictly in either train or validation.
- **Batching & optimization**:
  - `LengthBucketBatchSampler(mega_batch_mult=16)` + `collate_bridge_batch` minimizes padding overhead.
  - `AdamW` (`lr=5e-4`, `weight_decay=0.05`), gradient norm clip `1.0`.
  - Schedule: Linear warmup over `warmup_steps=100`, followed by cosine decay down to `0.1 * lr`.
  - Precision: Automatic CUDA AMP (`bfloat16` if supported, else `float16` + `GradScaler`); `fp32` on MPS/CPU.
  - Checkpointing: Saves best validation `total_loss` checkpoint with `config`, `state_dict`, and `extra={"epoch", "metrics"}`; supports warm restart via `--resume`.

**CLI command:**

```bash
.venv/bin/python research/train_bridge_llm.py \
  --data data/bridge_llm_stage1_10k.pt \
  --preset medium \
  --epochs 6 --batch-size 64 --lr 5e-4 \
  --weight-decay 0.05 --warmup-steps 100 --val-frac 0.1 \
  --out data/bridge_llm_medium_10k.pt
```

---

## 4. Stage 2: Two-Table Duplicate Self-Play RL (`research/rl_bridge_llm.py`)

Stage 2 aligns the SFT policy directly to duplicate IMP scoring without requiring external teachers:

- **Duplicate rollout (`collect_duplicate_rollout`)**:
  - For each deal, the candidate plays **NS** in the Open Room (`cand_is_ns=True`) and **EW** in the Closed Room (`cand_is_ns=False`) against a frozen opponent snapshot `opp_agent` (`temperature=0.0`), while the candidate samples at `temperature=1.0`.
  - Duplicate outcome is converted to IMPs via `score_to_imp(open_ns - closed_ns)` (`-dup_imp` for Closed Room records).
  - Per-step advantages `dup_imp - pred_imp` are standardized across the rollout batch.
- **PPO-clip + KL-anchored update (`ppo_update_step`)**:
  - Clips policy ratio within `[1 - clip_eps, 1 + clip_eps]` (`--clip-eps 0.2`) over legal actions only.
  - Adds exact legal-masked KL divergence against the frozen initial SFT reference (`--kl-beta 0.04`), value SmoothL1 (`w_value=0.2`), trick CE (`w_trick=0.1`), belief CE (`w_belief=0.25`), and entropy bonus (`w_entropy=0.01`), optimized with `AdamW` (`lr=1e-4`, `weight_decay=0.01`, grad clip `1.0`, `pad_bucket=32`).
- **Self-play progression & model selection**:
  - Updates the opponent snapshot every 2 iterations if `rollout_imp > 0.0`.
  - Evaluates greedily on `--eval-boards` held-out duplicate boards against the frozen SFT reference (`ref_greedy`), saving checkpoints whenever `eval_imp > best_eval_imp`.

**Hybrid-aware RL (`--hybrid-fallback`)**: Pass `--hybrid-fallback` (with `--tdsl system/brill_jps_diff.tdsl`) to run rollouts and held-out evaluations inside `BeliefStateBidder(tdsl, fallback_bidder=...)`. PPO then records and optimizes only the unmatched neural fallback steps (`exp.source == "hybrid_fallback"`), matching production `TDSL -> [HYB]` deployment.

**CLI commands:**

```bash
# Standalone SFT -> Duplicate Self-Play RL
.venv/bin/python research/rl_bridge_llm.py \
  --sft-ckpt data/bridge_llm_medium_10k.pt \
  --iters 5 --boards-per-iter 16 --ppo-epochs 2 \
  --batch-size 64 --lr 1e-4 --kl-beta 0.04 --clip-eps 0.2 \
  --eval-boards 16 --eval-every 1 \
  --out data/bridge_llm_medium_rl.pt

# Hybrid-aware RL optimizing only TDSL-unmatched fallback steps (recommended on GPU)
.venv/bin/python research/rl_bridge_llm.py \
  --sft-ckpt data/bridge_llm_brill_2500.pt \
  --tdsl system/brill_jps_diff.tdsl --hybrid-fallback \
  --iters 50 --boards-per-iter 64 --ppo-epochs 2 --no-play \
  --batch-size 64 --lr 5e-5 --kl-beta 0.04 --clip-eps 0.2 \
  --eval-boards 32 --eval-every 5 \
  --out data/bridge_llm_brill_hybrid_rl.pt
```

*(Verified checkpoint result on `data/bridge_llm_medium_rl.pt`: `best_eval_imp = +1.0625` vs frozen SFT reference.)*

---

## 5. Stage 3: Remote Brill Distillation, Active DAgger & Replay Fine-Tuning

Stage 3 (`research/distill_brill_llm.py`) aligns `BridgeLLM` to live **Remote Brill** bidding decisions while preserving Stage-1 card-play and hidden-card belief calibration.

### 5.1 Harvest (`--mode harvest`)

Uses `BrillClient` (with local JSON cache `--cache`, configurable `--concurrency` and `--delay`) to record full auctions played by Remote Brill across all 4 seats and pack them into bidding examples (`num_play_examples=0`, `source="remote_brill_autobid"`):

```bash
# Harvest 2,000 boards from Remote Brill into data/brill_2000.pt (20,190 bidding examples)
.venv/bin/python research/distill_brill_llm.py \
  --mode harvest \
  --boards 2000 --seed 35607 \
  --cache data/brill_autobid_cache.json \
  --concurrency 4 --delay 0.05 \
  --out data/brill_2000.pt
```

### 5.2 Active DAgger (`--mode dagger`)

Plays the current student checkpoint (`--student-ckpt`) against Remote Brill in Open and Closed rooms on each board (`harvest_brill_dagger`). At every student decision step, it queries Remote Brill for the oracle action: whenever the student disagrees, that state is upweighted by repeating the corrective Brill label `--disagreement-repeat 3` times.

Use `--tdsl-fallback-only` (with `--tdsl system/brill_jps_diff.tdsl`) to wrap the student in `BeliefStateBidder` and query/collect DAgger examples **only** on steps where TreeDSL has no matching rule (`is_fallback=True`), focusing 100% of fine-tuning capacity on actual `[HYB]` fallback decisions:

```bash
# Full-auction DAgger
.venv/bin/python research/distill_brill_llm.py \
  --mode dagger \
  --student-ckpt data/bridge_llm_medium.pt \
  --boards 48 --seed 35607 \
  --disagreement-repeat 3 \
  --out data/brill_dagger.pt

# Targeted TDSL-unmatched fallback DAgger (recommended)
.venv/bin/python research/distill_brill_llm.py \
  --mode dagger \
  --student-ckpt data/bridge_llm_brill_2500.pt \
  --tdsl system/brill_jps_diff.tdsl --tdsl-fallback-only \
  --boards 64 --seed 90210 \
  --disagreement-repeat 3 \
  --out data/brill_dagger_fallback.pt
```

*(Recorded run on 48 boards: student agreed on `70.5%` of steps (`129` disagreements / `438` steps), `student_mean_dd_imp = -0.42`, yielding `818` DAgger examples.)*

### 5.3 Replay-Mixed Fine-Tuning (`--mode finetune`) & Google Colab Workflow

Because Brill datasets (`brill_500.pt`, `brill_2000.pt`, `brill_dagger.pt`, `brill_combined.pt`, `brill_2500.pt`) contain bidding examples (`play=0`), fine-tuning on Brill data alone would degrade card-play policy and belief heads. `mix_packed_datasets` concatenates the primary Brill dataset with a whole-board slice (`_slice_packed_by_boards`) of Stage-1 data (`--replay-data` / `--replay-examples`), shifting `board_ids` to preserve zero-leakage board splitting inside `train_stage1`.

For the flagship `bridge_llm_brill_2500.pt` run (`research/train_bridge_llm_colab.ipynb`):
1. Upload `brill_2500.pt` (26,199 examples = 20,190 from `brill_2000.pt` + 6,009 from `brill_combined.pt`), `bridge_llm_stage1_10k.pt`, `bridge_llm_medium_10k.pt`, and the codebase archive (`bridge_llm_code.tar.gz`) to Google Drive (`/content/drive/MyDrive/bid_llm/`).
2. Extract code to `/content/bid` on a CUDA GPU runtime and run low-LR replay fine-tuning (`lr=3e-5`, `epochs=6`, `batch_size=128`, `warmup_steps=20`). Note: the saved `bridge_llm_brill_2500.pt` used `--replay-examples 6000` (where hidden-card `bel_acc` dropped `48.0% -> 38.0%`), so [train_bridge_llm_colab.ipynb](file:///Users/admin/Documents/GitHub/bid/research/train_bridge_llm_colab.ipynb) now recommends `--replay-examples 25000` (~50/50 Stage-1 replay) to preserve card-play and belief accuracy:

```bash
PYTHONPATH=/content/bid/src:/content/bid/research python /content/bid/research/distill_brill_llm.py \
  --mode finetune \
  --brill-data /content/drive/MyDrive/bid_llm/brill_2500.pt \
  --replay-data /content/drive/MyDrive/bid_llm/bridge_llm_stage1_10k.pt \
  --replay-examples 25000 \
  --resume /content/drive/MyDrive/bid_llm/bridge_llm_medium_10k.pt \
  --epochs 6 \
  --batch-size 128 \
  --lr 3e-5 \
  --out /content/drive/MyDrive/bid_llm/bridge_llm_brill_2500.pt
```

To audit a student directly against Remote Brill without writing a dataset, run:

```bash
.venv/bin/python research/distill_brill_llm.py \
  --mode eval-brill \
  --student-ckpt data/bridge_llm_brill_2500.pt \
  --boards 48 --seed 35607
```

---

## 6. Artifacts Inventory

### 6.1 Training & Distillation Datasets (`data/`)

| File | Size | Examples (`bid` / `play`) | Boards | Seed / Teacher / Source |
| :--- | :---: | :---: | :---: | :--- |
| [bridge_llm_stage1_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_stage1_50k.pt) | 1.1 GB | `2,434,552` (`442,002` / `1,992,550`) | 50,000 (843 passed out) | `seed=2000`, synced `9,760`-line `brill_jps_diff.tdsl`, DD soft multi-optimal targets, `auto_alerts=True`, `uint8` `belief_targets` |
| [stage1_replay_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/stage1_replay_50k.pt) | 22.68 MB | `50,027` | 1,029 | Whole-board slice of `bridge_llm_stage1_50k.pt` (`seed=42`, `auto_alerts=True`, `has_opt=True`) |
| [brill_train_alerts.pt](file:///Users/admin/Documents/GitHub/bid/data/brill_train_alerts.pt) | 7.82 MB | `26,709` (`25,233` + `1,476`) | 2,500 + 128 DAgger | Merged `brill_2500_alerts.pt` + `brill_dagger_128_alerts.pt` (`auto_alerts=True`) |
| [brill_2500_alerts.pt](file:///Users/admin/Documents/GitHub/bid/data/brill_2500_alerts.pt) | 7.39 MB | `25,233` (`25,233` / `0`) | 2,500 (15 passed out) | Cached Remote Brill autobid re-packed with `auto_alerts=True` (`22,243` `ALERT:*` tokens, `0` overlap with `--seed 90210`) |
| [brill_dagger_128_alerts.pt](file:///Users/admin/Documents/GitHub/bid/data/brill_dagger_128_alerts.pt) | 446 KB | `1,476` | 128 | `--seed 77700`, `--tdsl-fallback-only --auto-alerts` (`84.8%` agree, `83/546` diff × 3) |
| [bridge_llm_stage1_10k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_stage1_10k.pt) | 348 MB | `487,967` (`89,701` / `398,266`) | 10,000 (164 passed out) | `seed=1000`, `BeliefStateBidder` (`brill_jps_diff.tdsl`) + DD play |
| [bridge_llm_stage1.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_stage1.pt) | 69 MB | `97,427` (`17,927` / `79,500`) | 2,000 (35 passed out) | `seed=42`, `BeliefStateBidder` (`brill_jps_diff.tdsl`) + DD play |
| [brill_2500.pt](file:///Users/admin/Documents/GitHub/bid/data/brill_2500.pt) | 17 MB | `26,199` (`20,190` + `6,009` replay) | 2,000 + combined | Remote Brill autobid (`brill_2000.pt` + `brill_combined.pt`, `auto_alerts=False`) |
| [brill_2000.pt](file:///Users/admin/Documents/GitHub/bid/data/brill_2000.pt) | 13 MB | `20,190` (`20,190` / `0`) | 2,000 (11 passed out) | Remote Brill autobid (`errors=0`) |
| [brill_combined.pt](file:///Users/admin/Documents/GitHub/bid/data/brill_combined.pt) | 3.8 MB | `6,009` (`5,191` + `818` replay) | 500 + 48 DAgger | `brill_500.pt` + `brill_dagger.pt` |
| [brill_500.pt](file:///Users/admin/Documents/GitHub/bid/data/brill_500.pt) | 3.3 MB | `5,191` (`5,191` / `0`) | 500 (4 passed out) | Remote Brill autobid (`errors=0`) |
| [brill_dagger.pt](file:///Users/admin/Documents/GitHub/bid/data/brill_dagger.pt) | 537 KB | `818` | 48 | Remote Brill DAgger (`70.5%` agree, `129/438` diff) |

### 6.2 Trained Checkpoints (`data/`)

All checkpoints use the `medium` preset (`14,446,303` parameters, ~55 MB each, `max_seq_len=384`, `vocab_size=426`, `num_actions=90`).

| Checkpoint | Size | Training Stage | Epoch | Verified Saved Validation / RL Metrics |
| :--- | :---: | :--- | :---: | :--- |
| [bridge_llm_medium.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium.pt) | 55 MB | Stage 1 SFT (2k boards) | 6 | `val_loss=2.0017`, `pol=0.757`, `bel=0.861`, `bid_acc=78.9%`, `play_acc=73.9%`, `bel_acc=46.1%`, `trk_mae=1.26` |
| [bridge_llm_medium_10k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_10k.pt) | 55 MB | Stage 1 SFT (10k boards) | 6 | `val_loss=1.6786`, `pol=0.653`, `bel=0.760`, `bid_acc=86.5%`, `play_acc=75.6%`, `bel_acc=48.0%`, `trk_mae=1.11` |
| [bridge_llm_medium_rl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_rl.pt) | 55 MB | Stage 2 Duplicate RL | — | `best_eval_imp=+1.0625` vs frozen SFT reference |
| [bridge_llm_brill.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill.pt) | 55 MB | Stage 3 Brill 500 + DAgger | 1 | `val_loss=1.8367`, `pol=0.672`, `bel=0.836`, `bid_acc=79.5%`, `play_acc=78.1%`, `bel_acc=43.7%`, `trk_mae=1.14` |
| [bridge_llm_brill_2500.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_2500.pt) | 55 MB | Stage 3 Brill 2500 + 6k replay | 6 | `val_loss=2.1477`, `pol=0.721`, `bel=1.034`, `bid_acc=78.5%`, `play_acc=72.4%`, `bel_acc=38.0%`, `trk_mae=1.19` |
| [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) | 55 MB | Stage 1 SFT (`50k` + `hcp` + soft DD + `auto_alerts`) | 4 | `val_loss=1.8985`, `pol=1.085`, `bel=0.680`, `bid_acc=95.60%`, `play_opt_acc=93.18%` (`play_acc=34.25%`), `bel_acc=52.23%`, `AKQJT=55.15%`, `trk_mae=0.73` |
| [bridge_llm_brill_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k.pt) | 55 MB | Stage 3 (`brill_2500` alert-mismatched + `50k` replay + `hcp`) | 6 | `val_loss=1.9803`, `pol=0.942`, `bel=0.819`, `bid_acc=82.77%`, `play_opt_acc=93.84%`, `bel_acc=44.61%`, `AKQJT=47.91%`, `trk_mae=0.89` |
| [bridge_llm_brill_50k_alerts.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_alerts.pt) | 55 MB | Stage 3 (`brill_train_alerts` + `50k` replay + `hcp`) | 4 | `val_loss=1.9110`, `pol=0.928`, `bel=0.806`, `bid_acc=84.69%`, `play_opt_acc=93.74%`, `bel_acc=45.50%`, `AKQJT=48.90%`, `trk_mae=0.82` |
| [bridge_llm_brill_50k_bal.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_bal.pt) | 55 MB | Stage 3 (`brill_train_alerts` + `16k` replay (`62.5%/37.5%`) + `hcp`) | 6 | `val_loss=1.9859`, `pol=0.790`, `bel=0.914`, `bid_acc=83.41%`, `play_opt_acc=94.54%`, `bel_acc=42.02%`, `AKQJT=44.91%`, `trk_mae=1.02` **(recommended for Remote Brill fallback)** |
| [bridge_llm_medium_50k_jepa_sadl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k_jepa_sadl.pt) | 56 MB | Stage 1 SFT (`50k` + `hcp` + JEPA + SADL, `w_demand=1.0`, `lr=5e-4`) | 3 | `val_loss=1.8918`, `pol=1.078`, `bel=0.673`, `bid_acc=96.80%`, `play_opt_acc=93.48%`, `bel_acc=52.79%`, `AKQJT=56.03%`, `trk_mae=0.72`, `jepa_cos=0.861 (m=+0.860)`, `sadl=0.53/0.62` **(strongest Stage-1 backbone)** |
| [bridge_llm_brill_50k_jepa_sadl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_jepa_sadl.pt) | 56 MB | Stage 3 cold-start JEPA + SADL (`w_demand=0.1`, `lr=3e-5`) | 4 | `val_loss=1.9670`, `pol=0.801`, `bel=0.928`, `bid_acc=82.37%`, `play_opt_acc=92.65%`, `AKQJT=44.45%`, `trk_mae=0.99`, `jepa_cos=0.987`, `sadl=0.20/0.01` |
| [bridge_llm_brill_50k_jepa_sadl_v2.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_jepa_sadl_v2.pt) | 56 MB | Stage 3 from Stage-1 JEPA+SADL (`w_demand=1.0`, `lr=3e-5`) | 6 | `val_loss=1.9726`, `pol=0.800`, `bel=0.931`, `bid_acc=82.92%`, `play_opt_acc=92.39%`, `AKQJT=43.84%`, `trk_mae=0.99`, `jepa_cos=0.832 (m=+0.830)`, `sadl=0.57/0.50` |
| [bridge_llm_brill_50k_jepa_frozen.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_jepa_frozen.pt) | 56 MB | Stage 3 from Stage-1 JEPA+SADL (frozen JEPA, `w=0`, `lr=3e-5`) | 6 | `val_loss=1.9728`, `pol=0.799`, `bel=0.931`, `bid_acc=82.7%`, `play_opt_acc=92.6%`, `AKQJT=43.7%`, `trk_mae=0.99`, `jepa_cos=0.797 (m=+0.796)`, `sadl=0.57/0.48` |

---

## 7. Guarded Hybrid Deployment (`TDSL -> [HYB]`) & Evaluation

### 7.1 Runtime Architecture

In production and evaluation, `BridgeLLM` is deployed via a **symbolic-first, neural-fallback, guard-protected** pipeline:

1. **Bidding (`src/bid/belief_bidder.py` & `src/bid/seat_api.py`)**:
   - `BeliefStateBidder` evaluates [brill_jps_diff.tdsl](file:///Users/admin/Documents/GitHub/bid/system/brill_jps_diff.tdsl) first. Because `.tdsl` has no catch-all `FALLBACK` rule, unmatched contexts invoke `fallback_bidder` (`BridgeLLMAgent` or `BridgeLLMHybridAgent`).
   - `_call_fallback_bidder` runs **before** `_apply_belief_rules`, ensuring symbolic sanity filters—including RKCB 5-level step safety and `later_round_guard` (`BS_TKO_STRONG_1NT_REBID`, `BS_LATER_3NT_VETO`, `BS_LATER_2NT_VETO`, `BS_LATER_OPP_SUIT_VETO`)—guard every neural fallback bid.
2. **Card Play (`src/bid/play_hybrid.py` & `src/bid/bridge_llm_hybrid.py`)**:
   - `HybridPlayPlayer` runs auction-conditioned PIMC with void inference, 60x auction-conditioned world oversampling with deduplication, exact endgame enumeration (`<= 14` unseen cards and `<= 512` combinations), and `composite_utility` (`0.65 * imp + 0.25 * make_prob + 0.10 * opp_fail_prob`).
   - Optionally, `BridgeLLMHybridAgent` (`--play-agent llm-hybrid`) reweights sampled worlds using `BridgeLLM` belief distributions (`belief_beta`), policy priors (`prior_weight`), and entropy gating (`entropy_threshold`).

### 7.2 Evaluation Commands & Verified Benchmarks (`research/eval_bridge_llm.py`)

```bash
# Guarded TDSL -> [HYB] + PIMC play vs Live Remote Brill (8-board paired duplicate)
.venv/bin/python research/eval_bridge_llm.py \
  --candidate belief-tdsl \
  --fallback-bidder llm \
  --ckpt data/bridge_llm_brill_2500.pt \
  --tdsl system/brill_jps_diff.tdsl \
  --play-agent hybrid --hybrid-worlds 6 \
  --baseline remote-brill \
  --boards 8 --seed 90210

# Guarded TDSL -> [HYB] + PIMC play vs TreeDSL+heuristic (24-board unseen duplicate)
.venv/bin/python research/eval_bridge_llm.py \
  --candidate belief-tdsl \
  --fallback-bidder llm \
  --ckpt data/bridge_llm_brill_2500.pt \
  --tdsl system/brill_jps_diff.tdsl \
  --play-agent hybrid --hybrid-worlds 6 \
  --baseline tdsl --baseline-play heuristic \
  --boards 24 --seed 12345
```

Verified match results:
- **8-board `--seed 90210` vs Live Remote Brill (`bridge_llm_brill_2500.pt`)**:
  - Guarded `TDSL -> [HYB]` + PIMC play (`n=38` fallbacks): **`+3` IMPs** (`+0.38`/bd, `dd_bid_imp=+2.25`, `W/L/T=3/2/3`, `154.22s`) vs `+4` IMPs (`657.55s`) for standalone `.tdsl` + PIMC play.
- **32-board `--seed 90210` vs Live Remote Brill (`bridge_llm_brill_2500.pt`, `--play-agent hybrid --hybrid-worlds 6`)**:
  - Guarded `TDSL -> [HYB]` + PIMC play (`n=144` fallbacks): **`-2.81` IMPs/bd** (`tot=-90`, `W/L/T=5/22/5`, `dd_bid_imp=-0.78`, `decl_trk_diff=-0.43`, `def_trk_saved=-0.44`, `2277.52s`).
  - **Updated `32`-board milestone (`bridge_llm_brill_50k_bal.pt`, synced `3,604`-node `.tdsl`, `--play-agent hybrid --use-suitc --sd-ckpt data/ben_sd_lead.pt --sd-lead-weight 0.5`, `ply<32` boost, `n=141` fallbacks):** **`-1.03` IMPs/bd** (`tot=-33`, `W/L/T=8/16/8`, **`dd_bid_imp=+0.09`**, `decl_trk_diff=-0.46`, `def_trk_saved=-0.37`, **`1380.63s`**) — a **`+57` IMP (`+1.78` IMP/bd)** total improvement and **`+28` Bid IMP** jump into positive bidding over Live Remote Brill.
  - **Latest `32`-board milestone (+ MicroBridge defaults: `use_dd_trap_fix + opp_hcp_slack=2, opp_len_slack=0 + tactical guards`, `n=141` fallbacks, zero timeouts):** **`-0.72` IMPs/bd** (**`tot=-23`**, **`W/L/T=9/15/8`**, **`dd_bid_imp=+0.09`**, `decl_trk_diff=-0.46`, **`def_trk_saved=-0.32`**, **`410.82s`**) — another **`+10` IMPs (`+0.31` IMP/bd)** pure card-play gain (`+67` IMPs cumulative vs. `-2.81`).
  - Primary failure modes exposed at 32-board scale: competitive/partscore/game bidding swings on unmatched sequences (`bd 17` `-13`, `bd 28` `-11`, `bd 23` `-7`, `bd 24` `-6`, `bd 31` `-6` bid IMPs) and declarer/defense play gaps against Remote Brill (`bd 8` `-14`, `bd 26` `-10`, `bd 7` `-7`, `bd 25` `-7` play IMPs), motivating `--tdsl-fallback-only` DAgger and `--hybrid-fallback` RL.
- **24-board `--seed 12345` vs `TreeDSL+heuristic` (`bridge_llm_brill_2500.pt`)**:
  - Guarded `TDSL -> [HYB]` + PIMC play (`n=76` fallbacks): **`+4.29` IMPs/bd** (`+103` IMPs, `W/L/T=18/4/2`, `dd_bid_imp=+0.21`) vs `+3.96` IMPs/bd (`+95` IMPs, `20/2/2`) for standalone `.tdsl` + PIMC play.
- **16-board `--seed 12345` Belief-Guided PIMC Sweep vs `TreeDSL+heuristic` (`--hybrid-worlds 6`, `oversample_mult=2` for `llm-hybrid`)**:

| Checkpoint | Play Agent | `belief_beta` | `mean_imp` (`tot`, `W/L/T`) | `dd_bid_imp` | `decl_trk_diff` | `def_trk_saved` | Time |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `bridge_llm_medium_10k.pt` (`n=45`) | `hybrid` | — | **`+5.44`** (`+87`, `13/1/2`) | `+0.88` | `+1.00` | `+0.60` | `120.6s` |
| `bridge_llm_medium_10k.pt` (`n=45`) | `llm-hybrid` | `0.0` | `+3.56` (`+57`, `11/1/4`) | `+0.88` | `+0.82` | `+0.20` | `239.8s` |
| `bridge_llm_medium_10k.pt` (`n=45`) | `llm-hybrid` | `0.25` | `+3.12` (`+50`, `13/1/2`) | `+0.88` | `+0.73` | `+0.00` | `241.6s` |
| `bridge_llm_medium_10k.pt` (`n=45`) | `llm-hybrid` | `0.5` | `+2.56` (`+41`, `12/1/3`) | `+0.88` | `+0.73` | `+0.20` | `255.3s` |
| `bridge_llm_brill_2500.pt` (`n=47`) | `hybrid` | — | **`+4.88`** (`+78`, `12/2/2`) | `-0.12` | `+1.00` | `+1.71` | `88.8s` |
| `bridge_llm_brill_2500.pt` (`n=47`) | `llm-hybrid` | `0.0` | `+2.25` (`+36`, `9/2/5`) | `-0.12` | `+0.78` | `+0.57` | `243.6s` |
| `bridge_llm_brill_2500.pt` (`n=47`) | `llm-hybrid` | `0.25` | `+2.75` (`+44`, `12/2/2`) | `-0.12` | `+0.56` | `+1.29` | `243.5s` |
| `bridge_llm_brill_2500.pt` (`n=47`) | `llm-hybrid` | `0.5` | `+2.75` (`+44`, `12/3/1`) | `-0.12` | `+0.33` | `+1.43` | `242.0s` |

  **Takeaway:** Pure auction-conditioned PIMC (`--play-agent hybrid`) remains both stronger and ~2.5× faster than `llm-hybrid`, even after `BridgeLLMHybridAgent.choose_card` was updated to preserve `composite_utility` ranking. In addition, `bridge_llm_medium_10k.pt` (`dd_bid_imp=+0.88`, `bel_acc=48.0%`) outperformed `bridge_llm_brill_2500.pt` (`dd_bid_imp=-0.12`, `bel_acc=38.0%`) on these 16 boards, motivating the increased `--replay-examples 25000` recommendation.

### 7.3 50k HCP-Graduated Belief, Soft DD, Auto-Alerts & `belief_beta` Conclusions

Training and inference upgrades added for the `50k` generation:
- **HCP-graduated belief weighting (`--belief-weighting hcp`, default):** `2–9=0.5, T=1.5, J=2.0, Q=2.5, K=3.5, A=4.0` in [bridge_llm.py](file:///Users/admin/Documents/GitHub/bid/src/bid/bridge_llm.py), with `honor_belief_acc` (`AKQJT`), `honor_belief_loss`, and `hcp_belief_acc` tracked in [train_bridge_llm.py](file:///Users/admin/Documents/GitHub/bid/research/train_bridge_llm.py).
- **Soft multi-optimal DD play targets (`policy_cross_entropy`):** distributes target mass across all DD-tied optimal cards (`optimal_action_masks`) in [bridge_dataset.py](file:///Users/admin/Documents/GitHub/bid/src/bid/bridge_dataset.py) and reports `play_opt_acc`.
- **Auto-alerts (`--auto-alerts`):** injects `ALERT:*` tokens across Stage-1 (`bridge_llm_stage1_50k.pt`) and Stage-3 (`brill_train_alerts.pt`).
- **`sample_worlds` fixes (`src/bid/play_hybrid.py`):** split effective `belief_beta` half into `AKQJT` honor proposal biasing (`pool_goal >= 240`) and half into `_score_world` (no double-counting), added `0.20` spot-card floor and `0.05` probability floor, and scaled defense to `0.5 * belief_beta`.

#### `32`-Board `--seed 90210` Remote Brill Fallback-Only Bidding (`distill_brill_llm.py --mode eval-brill`)

| Checkpoint | `mean_dd_imp` (`tot`, `W/L/T`) | `agree` (`diff / steps`) | `16bd` Full Match (`tot`, `dd_bid_imp`) |
| :--- | :---: | :---: | :---: |
| **[bridge_llm_brill_50k_bal.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_bal.pt)** | **`+0.09`** (`+3`, `8/7/17`) | `81.8%` (`26/143`) | `-1.00` (`-16`, `+0.75`) |
| [bridge_llm_brill_50k_alerts.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_alerts.pt) | `-0.12` (`-4`, `6/7/19`) | **`83.2%`** (`24/143`) | `-1.31` (`-21`, `+0.44`) |
| [bridge_llm_brill_2500.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_2500.pt) | `-0.19` (`-6`, `6/7/19`) | **`83.2%`** (`24/143`) | **`+0.12`** (`+2`, `+1.31`) |
| [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) | `-1.09` (`-35`, `3/10/19`) | `78.8%` (`29/137`) | `-1.00` (`-16`, `+0.44`) |

- **Auto-alerts consistency matters:** fine-tuning `medium_50k` (`use_auto_alerts=True`) on alert-free `brill_2500.pt` dropped `16bd` Brill agreement to `77.5%` (`+0.00` `dd_bid_imp`, `val_loss=1.9803`); re-packing Brill auctions with `auto_alerts=True` + `128` DAgger boards recovered `val_loss=1.9110`, `80.0%` agreement (`+0.44` on `16bd`), and `83.2%` agreement (`-0.12` on `32bd`).
- **Balanced replay wins on Remote Brill:** `brill_50k_bal` (`16k` replay, `62.5%` Brill) was the only positive checkpoint on `32bd` (`+0.09` IMP/bd, `+3` IMPs).

#### `16`-Board `--seed 12345` `llm-hybrid` Belief-Head Play Sweep (Before vs. After `play_hybrid.py` Fixes)

| Checkpoint | `belief_beta` | Scoring | `mean_imp` (`tot`, `W/L/T`) | `dd_bid_imp` | `decl_trk_diff` | `def_trk_saved` |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: |
| [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) | `0.0` | no NN reweight | **`+6.31`** (`+101`, `14/0/2`) | `+0.19` | `+0.89` | **`+2.29`** |
| [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) | `0.25` | before fix | `+6.00` (`+96`, `15/0/1`) | `+0.19` | **`+1.11`** | `+1.43` |
| [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) | `0.25` | `AKQJT` + single-count | `+5.62` (`+90`, `14/0/2`) | `+0.19` | `+0.67` | `+2.00` |
| [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) | `0.5` | `AKQJT` + single-count | `+4.69` (`+75`, `13/1/2`) | `+0.19` | `+0.67` | `+2.00` |
| [bridge_llm_brill_50k_bal.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_bal.pt) | `0.25` | before fix | `+5.12` (`+82`, `15/0/1`) | `+0.31` | `+0.89` | `+1.00` |
| [bridge_llm_brill_50k_bal.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_bal.pt) | `0.25` | `AKQJT` + single-count | `+6.00` (`+96`, `14/0/2`) | **`+0.31`** | `+0.78` | `+2.00` |

#### `32`-Board `--seed 12345` `llm-hybrid` Validation (`bridge_llm_medium_50k.pt`, Fixes `1–4`, `n=83` fallbacks)

| `belief_beta` | `mean_imp` (`tot`, `W/L/T`) | `dd_bid_imp` | `decl_trk_diff` | `def_trk_saved` | Time |
| :---: | :---: | :---: | :---: | :---: | :---: |
| **`0.0` (no NN reweight)** | **`+5.88`** (`+188`, **`29/0/3`**) | `+0.09` | **`+0.88`** | **`+1.81`** | `929.73s` |
| `0.25` (fixes `1–4`) | `+5.41` (`+173`, `30/1/1`) | `+0.09` | `+0.75` | `+1.50` | `811.21s` |

#### Key Takeaways & Production Recommendations

1. **Keep `belief_beta=0.0` as the production default.** Even after removing double-counting and applying `AKQJT`-heavy weights, proposal/scoring split (`pool_goal >= 240`), `0.20` spot floor, `0.05` prob floor, and `0.5×` defense scaling, symbolic auction/play likelihood (`beta=0.0`) still outperforms `beta=0.25` on `32` boards (`+5.88` vs `+5.41` IMP/bd, `+15` IMPs, `0` losses vs `1`).
2. **The `AKQJT` belief head adds its main value as a multi-task training regularizer**, not via direct PIMC world reweighting — at `~55%` `AKQJT` accuracy, direct neural reweighting still injects too much noise relative to hard symbolic constraints, whereas training with it lifted `medium_50k` to `bid_acc=95.60%`, `play_opt_acc=93.18%`, `AKQJT=55.15%`, and `trk_mae=0.73`.
3. **Recommended checkpoints by role:**
   - **Remote Brill fallback bidding:** [bridge_llm_brill_50k_bal.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_bal.pt) (`+0.09` IMP/bd on `32bd` Remote Brill).
   - **Balanced bidding + `AKQJT` belief / trick estimation:** [bridge_llm_brill_50k_alerts.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_alerts.pt) (`83.2%` Brill agree, `AKQJT=48.90%`, `trk_mae=0.82`).
   - **Standalone TDSL / card-play / `llm-hybrid` backbone:** [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) (`+5.88` IMP/bd, `29/0/3` on `32bd`).
4. **Next-stage BEN-inspired neural upgrades:** see [BEN_BAYES_AND_SD_INTEGRATION.md](file:///Users/admin/Documents/GitHub/bid/docs/BEN_BAYES_AND_SD_INTEGRATION.md) for generative Bayes' rule hand sampling (`--bayes-bid-beta`) and Single-Dummy trick evaluation (`--sd-ckpt`, `--sd-blend`, `--sd-lead-weight`).

### 7.4 JEPA + SADL Stage-1 & Stage-3 A/B Experiments

Added optional `use_jepa` (`jepa_predictor` + `deal_encoder` over `208`-dim 4-hand `belief_targets`) + one-sided **SADL** (`arXiv:2611.21596`, `sadl_loss` + zero-mean `vicreg_demand_loss`) in [bridge_llm.py](file:///Users/admin/Documents/GitHub/bid/src/bid/bridge_llm.py), wired into [train_bridge_llm.py](file:///Users/admin/Documents/GitHub/bid/research/train_bridge_llm.py), [distill_brill_llm.py](file:///Users/admin/Documents/GitHub/bid/research/distill_brill_llm.py), and fast z-scored declarer-only joint-deal PIMC world scoring (`jepa_reweight_worlds`, `--jepa-beta`) in [bridge_llm_hybrid.py](file:///Users/admin/Documents/GitHub/bid/src/bid/bridge_llm_hybrid.py).

#### 1. Stage-1 `50k` Pretraining A/B (`bs=256`, `lr=5e-4`, Colab Tesla T4)

| Checkpoint | Ep | `val_loss` (`pol` / `bel`) | `bid_acc` | `play_opt_acc` | `bel_acc` | `AKQJT` | `trk_mae` | `jepa_cos (margin)` | `sadl (k / q)` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) | 4 | `1.8985` (`1.085` / `0.680`) | `95.60%` | `93.18%` | `52.23%` | `55.15%` | `0.728` | — | — |
| **[bridge_llm_medium_50k_jepa_sadl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k_jepa_sadl.pt)** | **3** | **`1.8918`** (**`1.078`** / **`0.673`**) | **`96.80%`** | **`93.48%`** | **`52.79%`** | **`56.03%`** | **`0.719`** | **`0.861 (+0.860)`** | **`0.53 / 0.62`** |

- **Every Stage-1 validation metric improved in 3 epochs vs 4** (Epoch 4 reached `bid_acc=97.6%`, `play_opt=93.7%`, `AKQJT=56.2%`, `trk_mae=0.71`, `jepa_cos=0.867 (+0.866)`, `sadl=0.54/0.63`, while Epoch 3 had best `val_loss=1.8918`).
- **True-deal discrimination diagnostic (`stage1_replay_50k.pt`, 128 play + 128 bid states vs 32 random hidden-seat permutations):**
  - Play (2 hidden hands, LHO/RHO): `true_cos=0.9013`, `margin=+0.0603` (`std=0.0468`), **`avg_rank=4.8 / 33`** (random `17.0`).
  - Bidding (3 hidden hands): `true_cos=0.7930`, `margin=+0.1583` (`std=0.1539`), **`avg_rank=8.8 / 33`** (random `17.0`).

#### 2. Stage-3 Brill Fine-Tuning A/B (`brill_train_alerts` + `16k` replay, `lr=3e-5`, `bs=128`, `seed=42`)

| Checkpoint | `val_loss` (`pol`) | `bid_acc` | `play_opt_acc` | `AKQJT` | `trk_mae` | `jepa_cos (margin)` | `sadl (k/q)` | `32bd` `eval-brill` (synced `.tdsl`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **[bridge_llm_brill_50k_bal.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_bal.pt)** | `1.9859` (**`0.790`**) | **`83.41%`** | **`94.54%`** | **`44.91%`** | `1.021` | — | — | **`+0.09`** (`+3`, `8/7/17`, **`81.6%`**) |
| [bridge_llm_brill_50k_jepa_sadl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_jepa_sadl.pt) (cold-start, `w_dem=0.1`) | **`1.9670`** (`0.801`) | `82.37%` | `92.65%` | `44.45%` | `0.993` | `0.987` (collapsed) | `0.20 / 0.01` | `-0.16` (`-5`, `7/8/17`, `79.6%`) |
| [bridge_llm_brill_50k_jepa_sadl_v2.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_jepa_sadl_v2.pt) (from Stage-1 JEPA, `w_dem=1.0`) | `1.9726` (`0.800`) | `82.92%` | `92.39%` | `43.84%` | **`0.989`** | **`0.832 (+0.830)`** | **`0.57 / 0.50`** | `-0.44` (`-14`, `3/8/21`, `79.5%`) |
| [bridge_llm_brill_50k_jepa_frozen.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_jepa_frozen.pt) (from Stage-1 JEPA, frozen `w=0`) | `1.9728` (`0.799`) | `82.7%` | `92.6%` | `43.7%` | `0.99` | `0.797 (+0.796)` | `0.57 / 0.48` | `-0.44` (`-14`, `3/8/21`, `79.5%`) |

#### 3. Joint Latent PIMC World-Reweighting Sweep (`16` boards `--seed 12345`, `llm-hybrid`, `sd_lead_weight=0.0`)

| Checkpoint | `jepa_beta` / Mode | `mean_imp` (`tot`, `W/L/T`) | `dd_bid_imp` | `decl_trk_diff` | `def_trk_saved` | Time |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) | `0.0` (baseline) | **`+6.19`** (`+99`, `15/0/1`) | **`+0.19`** | `+0.75` | **`+2.12`** | `265.1s` |
| [bridge_llm_medium_50k_jepa_sadl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k_jepa_sadl.pt) | `0.0` (`pool_n=eff_worlds`) | `+5.62` (`+90`, `14/1/1`) | `-0.19` | `+0.75` | **`+2.12`** | `266.0s` |
| [bridge_llm_medium_50k_jepa_sadl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k_jepa_sadl.pt) | `1e-9` (decl `pool_n=64` control) | `+5.75` (`+92`, `15/1/0`) | `-0.19` | `+1.25` | **`+2.12`** | `276.3s` |
| [bridge_llm_medium_50k_jepa_sadl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k_jepa_sadl.pt) | `0.25` (z-scored, all seats) | `+5.25` (`+84`, `14/0/2`) | `-0.19` | `+1.12` | `+1.75` | `290.5s` |
| [bridge_llm_medium_50k_jepa_sadl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k_jepa_sadl.pt) | `0.50` (z-scored, all seats) | `+5.56` (`+89`, `14/0/2`) | `-0.19` | **`+1.38`** | `+1.50` | `292.2s` |
| [bridge_llm_medium_50k_jepa_sadl.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k_jepa_sadl.pt) | **`0.50` (z-scored, declarer-only)** | **`+6.00`** (`+96`, `15/1/0`) | `-0.19` | **`+1.38`** | **`+2.12`** | `276.1s` |
| [bridge_llm_brill_50k_jepa_frozen.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_jepa_frozen.pt) | `0.0` (`pool_n=eff_worlds`) | `+5.75` (`+92`, `14/1/1`) | **`+0.19`** | `+0.75` | **`+2.12`** | `327.3s` |
| [bridge_llm_brill_50k_jepa_frozen.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_jepa_frozen.pt) | **`0.50` (z-scored, declarer-only)** | `+5.88` (`+94`, `15/1/0`) | **`+0.19`** | `+1.25` | **`+2.12`** | `585.2s` |

- **Takeaways & Production Verdict**:
  1. **Stage-1 JEPA + SADL works as a representation learner**: zero-mean `vicreg_demand_loss` (`w_demand=1.0`) + one-sided SADL completely eliminated collapse (`jepa_margin=+0.860`, `sadl=0.53/0.62`), beat the 4-epoch baseline on every Stage-1 metric in 3 epochs (`bid_acc +1.20%`, `AKQJT +0.88%`, `play_opt +0.30%`, `trk_mae -0.009`), and ranked the true deal at `4.8 / 33` among random hidden-hand completions in play.
  2. **Declarer-only z-scored `jepa_reweight_worlds` consistently beats `jepa_beta=0.0` on JEPA checkpoints**: gating JEPA reweighting to declarer/dummy lifted `medium_50k_jepa_sadl` by **`+0.38` IMP/bd (`+6` IMPs)** over `0.0` (`+6.00` vs `+5.62`) and **`+0.25` IMP/bd (`+4` IMPs)** over the `pool_n=64` control (`1e-9`, `+5.75`), and lifted `brill_50k_jepa_frozen` from `+5.75 -> +5.88` (`decl +0.75 -> +1.25`, `def=+2.12` preserved).
  3. **No net end-to-end gain over the non-JEPA production stack**: freezing JEPA (`w=0`) during Stage-3 Brill fine-tuning gave the exact same `-0.44` (`79.5%`) Remote Brill result as active JEPA (`v2`), proving the Stage-1 JEPA+SADL backbone itself transfers slightly worse to low-LR Remote Brill distillation than `medium_50k` (`+0.09`, `81.6%`), and neither JEPA checkpoint beat `medium_50k` (`+6.19`) on the 16-board match. **Keep [bridge_llm_brill_50k_bal.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_brill_50k_bal.pt) (Remote Brill fallback), [bridge_llm_medium_50k.pt](file:///Users/admin/Documents/GitHub/bid/data/bridge_llm_medium_50k.pt) (standalone `llm-hybrid`), and `jepa_beta=0.0` as production defaults.**

---

## 8. Published Kaggle Artifacts & Reproduction

Both checkpoints and training datasets are publicly hosted on Kaggle:

- **Kaggle Model**: https://www.kaggle.com/models/ed2ked2k/bridge-llm (PyTorch `default` instance, version `3`: all 13 `bridge_llm_*.pt` checkpoints + 3 BEN split/SD checkpoints (`ben_sd_lead.pt`, `ben_split_v1.pt`, `ben_split_v2_sd.pt`) + synced `brill_jps_diff.tdsl` + docs + `bridge_llm_code.tar.gz`)
- **Kaggle Dataset**: https://www.kaggle.com/datasets/ed2ked2k/bridge-llm-datasets (version `2`: all 12 `.pt` datasets — Stage 1 `2k`/`10k`/`50k` + `stage1_replay_50k` + Brill `500`/`2000`/`2500`/`combined`/`dagger` + alert-matched `brill_2500_alerts`/`brill_dagger_128_alerts`/`brill_train_alerts`)

**Download via Kaggle CLI:**

```bash
# Download datasets into data/
.venv/bin/kaggle datasets download -d ed2ked2k/bridge-llm-datasets -p data --unzip

# Download model checkpoints & system/brill_jps_diff.tdsl into data/
.venv/bin/kaggle models instances versions download ed2ked2k/bridge-llm/pyTorch/default/3 -p data --untar
```
