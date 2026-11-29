# Holistic Review of Methods & Colab GPU Superhuman Bidding Training Guide

This document provides a complete architectural and algorithmic review of all **11 methods** implemented across this repository (`src/bid/` and `research/`) and pairs directly with the hands-on Google Colab GPU notebook [`notebooks/train_superhuman_bidding_from_scratch.ipynb`](../notebooks/train_superhuman_bidding_from_scratch.ipynb).

---

## 1. End-to-End Architecture: How All 11 Methods Fit Together

Rather than treating symbolic Bridge rules and deep reinforcement learning / search as competing paradigms, the repository unifies them into a single neuro-symbolic pipeline where **every improvement compiles back into a 100% explainable, auditable `.dsl` rule set and `DiffDSLNet` checkpoint**:

```mermaid
flowchart TD
    M1["1. Feature Engine (158 Keys)\nsrc/bid/features.py + suitc.py\nBitmasks, LTC, SuitC, conv_state, RKCB"] --> M2["2. Symbolic DSL & DecisionNet\ndecision_net.py + translator.py + diagnostics.py\nPriority + Negative Veto (~Call) + Gap Linting"]
    M2 --> M3["3. Expert Trace Distillation\nresearch/brill_distill.py + distill_ben_dsl.py\nPer-Slice ID3 Trees + DD Leaf Relabeling"]
    M2 --> M4["4. VOI & Autonomous Flywheel\nconvention_search.py + autoloop.py + flywheel.py\nCompetitive VOI + Tiered Significance Gates"]
    M3 --> M5["5. Lockstep GPU Arena (16,800 bd/s)\nresearch/gpu_arena.py\nTensorDecisionNet + BatchedAuctionEnv + DealBundle"]
    M4 --> M5
    M5 --> M6["6. Differentiable DSL Network (DiffDSLNet)\nsrc/bid/diff_dsl_net.py\nSTE Gradients (∇ atom_val) + 3-Seat & Cliff Heads"]
    M5 --> M7["7. GPU Joint Policy Search (JPS)\nresearch/jps_search.py + gpu_evolve_dsl.py\nDepth-2 Coupled JPS + alterReach + Multi-League"]
    M6 --> M7
    M7 --> M8["8. DAgger Harvesting & Rule Grafting\nresearch/brill_dagger_dd.py + graft_conventions.py\nLive Trajectory Capture + DD Counterfactual Filter"]
    M8 --> M9["9. Single-Dummy Table Search\nsrc/bid/bayesian_search.py + single_dummy_nn.py\nHybrid SD+DD Round-Robin IMPs + A-K Controls"]
    M2 --> M10["10. Neural CoT Student & RL\nsrc/bid/cot_model.py + mine_disagreements.py + rl_finetune.py\n6-Layer Transformer + Active Arbitrage + REINFORCE"]
```

---

## 2. Holistic Review of All 11 Repository Methods

### Method 1 — 158-Feature Bitmask Hand, `SuitC`, and Sequence-Exact Convention State Engine
- **Files**: [`src/bid/features.py`](../src/bid/features.py), [`src/bid/suitc.py`](../src/bid/suitc.py), [`src/bid/tensor_arena.py`](../src/bid/tensor_arena.py), [`research/gpu_arena.py`](../research/gpu_arena.py)
- **What it does**:
  - Computes `158` canonical hand and auction features using precomputed integer suit bitmasks (`Hand.suit_masks`), splitting cleanly into ~90 static hand features (`hcp`, suit lengths, `losing_trick_count`, `quick_tricks`, `controls`, `rule20_total`, `rule_of_15`, `first_round_controls`, `second_round_controls`, `*_realsolid`, `SuitC` `long_suit_intermediates` / `short_suit_wasted_hcp`, `is_vulnerable`, `partner_opened`) and dynamic auction features updated in lockstep on GPU (`BatchedAuctionEnv`).
  - Integrates Gerrit van der Velde's native `bin/SuitC` solver (`SuitCSolver`) for single-dummy expected tricks, safety plays, and stopper analysis.
  - Implements an extended sequence-exact convention and slam finite-state machine (`conv_state`), resolving `effective_trump`, `rkcb_keycards`, `rkcb_has_queen`, `rkcb_0314_step`, `outside_king_count`, `partner_kc_promised`, `total_partnership_keycards`, `seq_partner_hcp_min`, `combined_fit_len_est`, and explicit opponent-suit flags (`opp_bid_*`) with **0-mismatch CPU/GPU parity**.
- **Strengths & Limitations**: Eliminates Python dictionary overhead during GPU rollouts and fixes turn-3+ convention blindness (Jacoby `2NT` vs. natural `2NT`, RKCB `0314` keycard count). Must maintain strict CPU/GPU parity whenever new dynamic keys are added.

### Method 2 — Declarative `.dsl` Compiler, Priority/Veto `DecisionNet`, and Gap Diagnostics
- **Files**: [`src/bid/decision_net.py`](../src/bid/decision_net.py), [`src/bid/translator.py`](../src/bid/translator.py), [`src/bid/lint_dsl.py`](../src/bid/lint_dsl.py), [`src/bid/diagnostics.py`](../src/bid/diagnostics.py), [`src/bid/coverage_gap.py`](../src/bid/coverage_gap.py)
- **What it does**:
  - Parses symbolic `.dsl` rules of flat conjunctions (`feature op constant`), positive priorities (`PRIORITY`), and negative vetoes (`NEGATIVE: True`). Resolves ties deterministically by `(-priority, str(call))` after filtering for legal bridge calls (`PASS, 1C..7NT, X, XX`).
  - `ParDiagnosticEngine` compares actual contracts against Double-Dummy Par and classifies bidding flaws (`MISSED_GAME`, `MISSED_SLAM`, `SOFT_DEFENSE`, `OVERBID_DOWN`, `MISSED_PENALTY_DBL`, `TAKEOUT_PASS`).
- **Strengths & Limitations**: Human-readable, git-diffable, and 100% browser-exportable (`src/bid/web_export.py`). Flat rule matching alone has zero gradient signal, which motivates Methods 5–7.

### Method 3 — Expert Trace Distillation via Per-Slice ID3 Trees & DD Leaf Relabeling
- **Files**: [`research/brill_distill.py`](../research/brill_distill.py), [`src/bid/learner.py`](../src/bid/learner.py), [`research/merge_dsl.py`](../research/merge_dsl.py), [`research/leaf_ceiling.py`](../research/leaf_ceiling.py)
- **What it does**:
  - Groups expert bidding traces (`data/brill_traces_330k.jsonl`) by auction slice (`open_uncont`, `later_uncont`, `later_cont`) and fits Shannon information-gain `ID3DecisionTree` classifiers (`id3_tree_to_rules`) into `__slots__`-optimized feature rows.
  - Supports `--relabel outcome` to replace majority-vote leaf actions with the highest expected Double-Dummy outcome observed inside each leaf.
- **Strengths & Limitations**: Converts hundreds of thousands of opaque expert traces into ~`1,833` fast symbolic rules in minutes, but pure imitation cannot surpass the teacher (`~78-83%` turn fidelity) and suffers compounding error when deviating off-policy.

### Method 4 — Competitive VOI Convention Synthesis & Autonomous Flywheel
- **Files**: [`src/bid/convention_search.py`](../src/bid/convention_search.py), [`src/bid/autoloop.py`](../src/bid/autoloop.py), [`src/bid/flywheel.py`](../src/bid/flywheel.py), [`src/bid/optimizer.py`](../src/bid/optimizer.py)
- **What it does**:
  - `convention_search.py` mutates parameterized `ConventionProtocol` objects (target feature, threshold shifts, response swaps, priority bumps) scored by Competitive Value of Information (`Net VOI = VOI_partner - λ_leak * Leakage + λ_preempt * Disruption`).
  - `flywheel.py` and `autoloop.py` generate targeted mutations from `ParDiagnosticEngine` flaws, screen on small board tiers (`8 -> 24 -> 96` boards) using paired $z$-statistics (`|z| >= 2.0`), gate by `SDSScorer`, and auto-promote champions to `system/champion_system.dsl`.
- **Strengths & Limitations**: Principled anti-overfitting statistical gates on CPU, but CPU `BiddingArena` runs at only ~`4 boards/sec`.

### Method 5 — Lockstep GPU-Vectorized Arena (`TensorDecisionNet`, `BatchedAuctionEnv`, `DealBundle`)
- **Files**: [`research/gpu_arena.py`](../research/gpu_arena.py), [`docs/GPU_ACCELERATION.md`](./GPU_ACCELERATION.md)
- **What it does**:
  - Deduplicates all unique `(feature, op, threshold)` conditions into $U$ atoms, evaluates `(B, U)` once per step, computes all $R$ rule conjunctions in a single Tensor-Core matrix multiply `(B, U) @ (U, R)`, and applies priorities via `64 * prio - lex_rank(call)`.
  - Precomputes 20-entry Double-Dummy tables `(B, 4, 5)` and exact WBF duplicate score lookup tables (`SCORE_LUT: (36, 3, 2, 14)`) inside `DealBundle` `.pt` archives, hitting **16,817 boards/sec on Colab A100** (**300x–4,000x faster than CPU**).
  - Provides `gpu_continuation_q_values(bundle, net, prefix_calls)` to score all `38` candidate calls by rolling out full auctions on GPU (~`4,200 rollouts/sec`).

### Method 6 — Neuro-Symbolic Differentiable DSL Network (`DiffDSLNet`) with STE Gradients & 100% Explainability
- **Files**: [`src/bid/diff_dsl_net.py`](../src/bid/diff_dsl_net.py), [`docs/DIFF_DSL_NET.md`](./DIFF_DSL_NET.md)
- **What it does**:
  - Compiles `.dsl` rules directly into `nn.Module` parameters: `atom_val` ($\theta_u$), `rule_atom_logits` ($W_{\text{rule}}$), `rule_prio_param`, and `rule_call_logits`, plus v2 auxiliary heads: 15-dim 3-seat `seat_belief_net`, `value_head`, 10-strain Double-Dummy trick predictor `dd_pred_head`, and `10 × 5` trick-cliff predictor `dd_cliff_head`.
  - In `soft=False` mode, matches `DecisionNet.best_call` with **0 mismatches**. In `soft=True` mode, replaces step gates with Straight-Through Estimator (STE) sigmoids ($\beta = 10.0$) so gradients $\nabla_{\theta_u} \mathcal{L}$ flow backward into continuous rule thresholds.
  - Guarantees **100% explainable output** on every bid via `BidExplanation` and `.to_cot_str()`, exports weights losslessly back to `.dsl` via `export_dsl()`, and supports bit-exact rule compaction (`compact_dsl_file`).

### Method 7 — Multi-Generation GPU Joint Policy Search (`JPS` / `SD-JPS`) & Multi-League Self-Play
- **Files**: [`research/jps_search.py`](../research/jps_search.py), [`research/gpu_evolve_dsl.py`](../research/gpu_evolve_dsl.py), [`research/build_sd_bundle.py`](../research/build_sd_bundle.py), [`docs/JPS_INTEGRATION.md`](./JPS_INTEGRATION.md)
- **What it does**:
  - Solves cooperative multi-agent local optima in Bridge across iterative GPU stages:
    0. **Online Auxiliary Head Training**: Fits `seat_belief_net`, `value_head`, `dd_pred_head`, and `dd_cliff_head` on self-play rollouts (`cpu`/`cuda` recommended).
    1. **Depth-2 Coupled JPS + `alterReach`**: Jointly searches `(r_1 -> c_1', r_2 -> c_2')` pairs in packed GPU mega-batches using Empirical Bayes reachability shrinkage ($\frac{N}{N+\lambda} \overline{\Delta \text{IMP}}$).
    2. **STE Gradient-Guided Threshold Shifts**: Uses `compute_ste_gradient_importance` ($\nabla_{\theta_u}(-V + 0.25 H(\pi))$) to rank and refine continuous thresholds.
    3. **Mega-Batched Partner-Belief & Beam-2 Conjunction Splits**: Evaluates partner-belief, fit, and depth-2 conjunction splits (`clone_and_split_rule_multi`) across `DealBundle` boards with optional precomputed Single-Dummy trick blending (`sd_trick_probs` / `--sd-weight`).
  - Validates every edit against a growing **League Pool** of prior generations and external opponents (`--extra-opp`, e.g., [`system/ben_21gf_distilled.dsl`](../system/ben_21gf_distilled.dsl)) with per-opponent non-regression gating (`--max-opp-val-drop`) and disjoint external `seed=305` gating (`gpu-scale` is opt-in so standard CUDA runs stay fast).

### Method 8 — Interactive DAgger, Competitive Rulebook Translation & Double-Dummy Grafting
- **Files**: [`research/brill_dagger.py`](../research/brill_dagger.py), [`research/brill_dagger_dd.py`](../research/brill_dagger_dd.py), [`research/graft_conventions.py`](../research/graft_conventions.py), [`research/brill_to_dsl.py`](../research/brill_to_dsl.py), [`research/brill_comp_harvest.py`](../research/brill_comp_harvest.py), [`research/support_interference_track.py`](../research/support_interference_track.py), [`system/brill_comp_constraints.json`](../system/brill_comp_constraints.json)
- **What it does**:
  - Runs the student policy directly against live or external opponents (`BrillClient`) so training states match the exact on-policy competitive distribution, avoiding fallthrough `PASS` errors.
  - Translates exact depth-1..4 competitive Brill rulebooks (`auction_context_exact`, systematic depth-1..3 interference/reopening enumeration) and grafts `Val2500` + `seed=305`-vetted `BR_COMP_*` and `R9_*` support-after-interference scaffolds (`+58` kept `R9_*` rules in Round 9, bringing [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl) to **`2,036` rules** alongside `1,230` parsed competitive HCP/suit-length bounds in `brill_comp_constraints.json`).

### Method 9 — Imperfect-Information Single-Dummy Search, Opening-Lead SD & Neural Opponent Prior
- **Files**: [`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py), [`src/bid/single_dummy_nn.py`](../src/bid/single_dummy_nn.py), [`src/bid/opp_policy_nn.py`](../src/bid/opp_policy_nn.py), [`research/train_opp_prior.py`](../research/train_opp_prior.py), [`research/export_ben_pytorch.py`](../research/export_ben_pytorch.py), [`src/bid/pidm.py`](../src/bid/pidm.py), [`src/bid/sds.py`](../src/bid/sds.py), [`src/bid/sampling.py`](../src/bid/sampling.py)
- **What it does**:
  - At the bidding table, generates $K$ unseen 39-card completions consistent with auction HCP/suit-length bounds (`_infer_seat_constraints`), constructive A-K honor controls, `opp_dsl_or_net="auto"` opponent debiasing ([`research/team_match.py`](../research/team_match.py) `--opp-prior auto`), and vectorized `TensorDecisionNet` / optional [`OpponentPolicyNet`](../src/bid/opp_policy_nn.py) priors (plus opt-in `use_comp_constraints`, `use_opp_nn`, `opp_nn_rollout`, and `enable_early_comp_search` flags gated off by default after `seed=305` `S0..S3` evaluation).
  - Evaluates candidate calls via two-stage rollout screening (Stage A fast `K = 20` neural-SD sweep across `BatchedAuctionEnv` skipping `DDSolver` below threshold, Stage B `"hybrid"` `K_dd <= 12` verification with calibrated margins `min_imp_margin=1.65`, `min_t_stat=1.45`) and posterior-weighted round-robin IMPs (`-193 IMP` across `144` unseen `remote_brill` `seed=101/202/303` boards, paired `Δ = +12 IMP, t=+0.42` vs `d7d5eec`, and `-8` vs `64`-bd `BEN-21GF` `seed=7`).

### Method 10 — Neural Chain-of-Thought (`CoT`) Transformer Student, Active Mining & RL Fine-Tuning
- **Files**: [`src/bid/cot_model.py`](../src/bid/cot_model.py), [`src/bid/cot_bidder.py`](../src/bid/cot_bidder.py), [`src/bid/build_cot_dataset.py`](../src/bid/build_cot_dataset.py), [`src/bid/mine_disagreements.py`](../src/bid/mine_disagreements.py), [`src/bid/refresh_student.py`](../src/bid/refresh_student.py), [`src/bid/rl_finetune.py`](../src/bid/rl_finetune.py)
- **What it does**:
  - Trains a 6-layer, 256-dim (~5M param) causal Transformer (`COTModel`) on symbolic rule explanations (`trace_factory.py`) with cross-entropy loss masked to post-`<sep>` reasoning + bid tokens, constrained decoding over legal bids, active disagreement arbitration (`mine_disagreements.py`), automated incumbent gating (`refresh_student.py`), and policy-gradient `REINFORCE` self-play against Double-Dummy IMP rewards (`rl_finetune.py`).

### Method 11 — External Engine Benchmarks (`EPBot` / `BEN-21GF`), 16-Sub-Slice Distillation & Par-Swing Mining
- **Files**: [`src/bid/epbot_adapter.py`](../src/bid/epbot_adapter.py), [`research/distill_ben_dsl.py`](../research/distill_ben_dsl.py), [`research/subslice_distill.py`](../research/subslice_distill.py), [`research/dagger_cont_miner.py`](../research/dagger_cont_miner.py), [`research/par_swing_miner.py`](../research/par_swing_miner.py), [`research/team_match.py`](../research/team_match.py)
- **What it does**:
  - Wraps external bidding engines through uniform adapters (`EPBotAdapter` for `EPBot64.dll` via Wine and [`BENPyTorchBidder`](../src/bid/epbot_adapter.py#L574) for `--ben-a` `BEN-21GF` PyTorch head-to-head team matches, with `research/team_match.py` tracking two-table competition `contested(h1) or contested(h2)`) plus [`research/par_swing_miner.py`](../research/par_swing_miner.py) and [`research/dagger_cont_miner.py`](../research/dagger_cont_miner.py) to mine high-swing competitive states.
  - [`research/distill_ben_dsl.py`](../research/distill_ben_dsl.py) distills PyTorch `BEN-21GF` into fast symbolic [`system/ben_21gf_distilled.dsl`](../system/ben_21gf_distilled.dsl) (`511` rules, `73.7%` unseen turn fidelity), while [`research/subslice_distill.py`](../research/subslice_distill.py) (with strain-conditioned sub-bucketing) + [`research/support_interference_track.py`](../research/support_interference_track.py) reach **`2,036` rules** (**`+148 IMP` H2H** over `d7d5eec` and **`+242 IMP`** over `c513e75` on untouched HeldOut `2,500`, **`+2,778 IMP`** vs `champion_system`, **`+4,367 IMP`** vs `ben_21gf_distilled`).

---

## 3. Method Comparison Matrix

| Method | Optimization Unit | Training Compute | Inference Latency | Explainability | Best Role in Training From Scratch |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Hand-Authored DSL + Gaps** | Rules | Seconds (CPU) | `< 1 ms` | 100% | Warm-start seed (`PASS, 1C..7NT, X, XX`) |
| **ID3 + GPU Q-Table Rollouts** | Subtrees & Labels | Seconds–Minutes (GPU) | `< 1 ms` | 100% | Rapidly growing from 28 rules to 500–1,979 rules |
| **`DiffDSLNet` + `JPS` (GPU)** | Coupled Pairs, $\theta_u$, Beam-2 Splits | 15–90 min (Colab GPU) | `< 1 ms` | 100% | Escaping partnership local optima & tuning thresholds |
| **DAgger + DD Grafting** | Off-Policy States & Conventions | 5–60 min | `< 1 ms` | 100% | Closing competitive gaps & slamming conventions |
| **`BayesianSingleDummyBidder`** | Table Lookahead ($K$ Worlds) | None (Test-time) | `50–250 ms` | 100% (Rule + EV) | High-leverage competitive / game / slam decisions |
| **CoT Transformer + REINFORCE** | ~5M Dense Params | 20–120 min (GPU) | `15–40 ms` | Generative CoT | Alternative sequence-model student |

---

## 4. Practical Google Colab GPU Recipe

Run the interactive notebook [`notebooks/train_superhuman_bidding_from_scratch.ipynb`](../notebooks/train_superhuman_bidding_from_scratch.ipynb) on Colab with the following GPU tier sizing:

| Colab GPU Tier | Cost Rate | Best For | Recommended `--bundle` & `--generations` | Expected Runtime |
| :--- | :---: | :--- | :--- | :---: |
| **`Tesla T4` (16 GB)** | `1.15 CU/hr` | Tutorial walkthrough, `B <= 2,500`, Stages 1–5 + 1-Gen JPS | `colab_bundle_500.pt` / `2,500` boards, `--generations 2` | `5 – 15 min` |
| **`NVIDIA L4` (24 GB)** *(Recommended)* | `1.94 CU/hr` | Full `B = 10,000+` from-scratch self-play + Multi-Gen JPS | `colab_bundle_10k.pt`, `--generations 3 --gpu-scale` | `20 – 45 min` |
| **`NVIDIA A100` (40 GB)** | `6.73 CU/hr` | Large `B >= 25,000` JPS sweeps & CoT Transformer RL | `colab_bundle_10k.pt` / `50k`, `--generations 6 --gpu-scale` | `15 – 40 min` |

### One-Line CLI Equivalent on Colab GPU
```bash
PYTHONPATH=src:research python3 research/jps_search.py \
  --bundle data/colab_bundle_10k.pt \
  --dsl system/champion_system.dsl \
  --out-dsl system/scratch_jps_evolved.dsl \
  --out-pt data/scratch_jps.pt \
  --generations 3 --gpu-scale --device cuda
```
