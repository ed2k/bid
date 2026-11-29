# `DiffDSLNet`: Neuro-Symbolic Differentiable DSL Network & Joint Policy Search

## 1. Motivation: Why Compile a `.dsl` Directly into Neural Network Weights?

Traditional approaches to Bridge bidding force an awkward trade-off between **symbolic rule systems** and **black-box neural networks**:

| Property | Pure Symbolic DSL ([`DecisionNet`](../src/bid/decision_net.py)) | Black-Box Neural Policy ([`BridgeA2CModel`](../../jps/python/a2c/model.py#L83-L190) / [`COTModel`](../src/bid/cot_model.py)) | **[`DiffDSLNet`](../src/bid/diff_dsl_net.py)** |
| :--- | :--- | :--- | :--- |
| **Step-0 Bidding Strength** | Strong ([`brill_gpu_evolved.dsl`](../system/brill_gpu_evolved.dsl)) | Random (`0%` accuracy) until millions of self-play games | **100% bit-identical to [`brill_gpu_evolved.dsl`](../system/brill_gpu_evolved.dsl) at step 0** |
| **Gradient Sensitivity ($\nabla_\theta$)** | None (hard boolean step functions) | Full backprop, but no domain structure | **Straight-Through Estimator (STE) gradients into exact rule thresholds & calls** |
| **Joint Policy Search (JPS)** | Local rule edits only; no gradient guidance | Needs replay buffer + SGD to generalize 1-deal search targets | **Global rule-level JPS + STE gradient-guided threshold/split search** |
| **Explainability** | 100% white-box | Black-box logits (or slow `25`-token autoregressive CoT) | **100% white-box ([`BidExplanation`](../src/bid/diff_dsl_net.py#L121-L145) + CoT string in 1 forward pass)** |
| **Round-Trip to `.dsl`** | Native | Impossible | **Lossless export via [`DiffDSLNet.export_dsl()`](../src/bid/diff_dsl_net.py#L755-L779)** |

[`DiffDSLNet`](../src/bid/diff_dsl_net.py#L148-L779) eliminates this trade-off by compiling any `.dsl` rule file directly into the parameters (`nn.Parameter`) of a 3-layer PyTorch `nn.Module`.

---

## 2. `DiffDSLNet` Architecture: How `.dsl` Logic Becomes Model Weights

Given a `.dsl` system with $F = 133$ features ([`src/bid/features.py`](../src/bid/features.py)), $U = 955$ unique condition atoms, $R = 1,840$ rules, and $A = 38$ bridge calls (`PASS, 1C..7NT, X, XX`), [`DiffDSLNet`](../src/bid/diff_dsl_net.py#L148-L779) maps the symbolic logic into three explicit neural layers plus a JPS partner-belief & value trunk:

```mermaid
flowchart TD
    X["Input Feature Tensor X\nShape: (B, 133)"] --> L1["Layer 1: Condition Atom Gate (evaluate_atoms)\nLearnable Parameter: atom_val θ ∈ ℝ^U\nHard: I(X[:, f_u] op_u θ_u) | Soft STE: σ(β · (X[:, f_u] - θ_u ± 0.5))\nOutput atom_sat: (B, U)"]
    L1 --> L2["Layer 2: Rule Conjunction Matrix (match_rules)\nLearnable Parameter: rule_atom_logits W_rule ∈ {0,1}^(R × U)\nhits = atom_sat @ W_rule^T\nHard: |hits - n_atoms| < 0.5 | Soft STE: σ(β · (hits - n_atoms + 0.5))\nOutput matched: (B, R)"]
    L2 --> L3["Layer 3: Priority & Call Readout (call_scores)\nLearnable Parameters: rule_prio_param ∈ ℝ^R, rule_call_logits ∈ ℝ^(R × 38)\nApplies negative-rule vetoes (~CALL) & legal_mask (B, 38)\nOutput: π(a|X) (B, 38) + best_calls (B,)"]
    X --> PB["JPS Partner-Belief Trunk (partner_belief_net)\nPredicts Partner [HCP, C_len, D_len, H_len, S_len] (B, 5)"]
    PB --> VH["State-Value Head (value_head)\nInput: Concat(X, matched, partner_belief) → V(s) (B, 1)"]
    L2 --> VH
```

### Layer 1: Condition Atom Gate ([`DiffDSLNet.evaluate_atoms`](../src/bid/diff_dsl_net.py#L314-L370))
- Every unique condition `(key, op, threshold)` across all rules in the `.dsl` is deduplicated into an atom index $u \in \{0, \dots, U-1\}$ with feature column `atom_feat[u]`, operator code `atom_op[u]`, and **learnable threshold parameter** `self.atom_val = nn.Parameter(tensor(U))` ($\theta_u$).
- **Hard Mode (`soft=False`)**: Evaluates exact comparisons (`==, !=, >=, <=, >, <, in, not_in`) against $\theta_u$, preserving half-integer distilled thresholds (`11.5`, `19.5`, `4.5`) bit-for-bit.
- **Differentiable STE Mode (`soft=True`)**: Computes smooth sigmoid gates with temperature $\beta = 10.0$:
  $$a_u^{\text{soft}}(X) = \begin{cases}
  \sigma\!\big(\beta (X_{f_u} - \theta_u + 0.5)\big) & \text{if } \text{op}_u \text{ is } \ge \\
  \sigma\!\big(\beta (\theta_u - X_{f_u} + 0.5)\big) & \text{if } \text{op}_u \text{ is } \le \\
  \sigma\!\big(\beta (X_{f_u} - \theta_u - 0.5)\big) & \text{if } \text{op}_u \text{ is } > \\
  \sigma\!\big(\beta (\theta_u - X_{f_u} - 0.5)\big) & \text{if } \text{op}_u \text{ is } <
  \end{cases}$$
  and returns the **Straight-Through Estimator (STE)**:
  $$a_u(X) = a_u^{\text{hard}}(X) + \Big(a_u^{\text{soft}}(X) - \text{stop\_grad}\big(a_u^{\text{soft}}(X)\big)\Big)$$
  so the forward pass is **100% exact** (`0` mismatches vs. Python [`DecisionNet`](../src/bid/decision_net.py)), while the backward pass delivers exact non-zero gradients $\frac{\partial \mathcal{L}}{\partial \theta_u}$ to every continuous threshold.

### Layer 2: Rule Conjunction Layer ([`DiffDSLNet.match_rules`](../src/bid/diff_dsl_net.py#L372-L384))
- A rule $r$ is a logical conjunction ($\text{AND}$) of $N_r$ atoms encoded in row $r$ of the binary matrix $W_{\text{rule}} \in \{0, 1\}^{R \times U}$ (`self.rule_atom_mat`):
  $$\text{hits}_{b, r} = \sum_{u=0}^{U-1} a_u(X_b) \, W_{\text{rule}}[r, u]$$
- Rule $r$ fires iff $\text{hits}_{b, r} == N_r$. In `soft=True` mode, [`match_rules`](../src/bid/diff_dsl_net.py#L372-L384) applies an STE sigmoid gate $\sigma(\beta(\text{hits}_{b, r} - N_r + 0.5))$ so gradients propagate from the policy/value loss through rule activations back into `atom_val`.

### Layer 3: Priority Scoring, Negative Vetoes & Call Assignment ([`DiffDSLNet.call_scores`](../src/bid/diff_dsl_net.py#L386-L441))
- Each rule has a learnable priority `self.rule_prio_param` ($\in \mathbb{R}^R$) and a learnable call-assignment logit row `self.rule_call_logits` ($\in \mathbb{R}^{R \times 38}$), initialized to $+10.0$ at the rule's DSL call $c_r$ and $-10.0$ elsewhere.
- Negative rules (`NEGATIVE: True`) unconditionally veto their target call via `neg_rule_call_mat`, and illegal calls are masked out via `legal_mask`.
- Among all active, legal, non-vetoed positive rules, the winning rule is:
  $$r^*(X_b) = \arg\max_{r \in \text{valid}(X_b)} \big(64 \cdot \text{prio}_r - \text{lex\_rank}(c_r)\big)$$
  and the emitted bid is `c_idx[r*(X_b)]` (falling back to `PASS` if no positive rule fires).

---

## 3. 100% Explainable Bid Output ([`BidExplanation`](../src/bid/diff_dsl_net.py#L121-L145))

Because the model's weights directly represent condition thresholds $\theta_u$, conjunctions $W_{\text{rule}}$, and rule-to-call assignments $W_{\text{call}}$, **every bid output by `DiffDSLNet` is deterministically explainable without post-hoc approximation**:

- Calling [`diff_net.explain_batch(X, legal_mask)`](../src/bid/diff_dsl_net.py#L459-L558) or [`diff_net.explain_hand(hand, history, seat, dealer, vuln)`](../src/bid/diff_dsl_net.py#L561-L618) inspects the winning rule $r^*(X_b)$, looks up all active atom indices $\{u : W_{\text{rule}}[r^*, u] = 1\}$, decodes both the **current learned threshold** $\theta_u$ and the **hand's actual feature value** $X_{b, f_u}$, and records any higher-priority positive rules that were vetoed by a negative rule.
- It returns a [`BidExplanation`](../src/bid/diff_dsl_net.py#L121-L145) object whose `.to_cot_str()` method formats a machine-verifiable Chain-of-Thought trace:
  ```text
  EXPLANATION RULE BD_open_uncont_P135 ( is_opening == True [actual=True] ) ( opponents_bid == False [actual=False] ) ( hcp <= 11.5 [actual=9] ) ( hcp <= 10.5 [actual=9] ) ( is_favorable_vuln > 0.5 [actual=1] ) ( longest_suit_len > 5.5 [actual=6] ) ( losing_trick_count > 6.5 [actual=8] ) ( total_points > 7.5 [actual=10] ) ( s_is_longest > 0.5 [actual=1] ) ( spade_len <= 6.5 [actual=6] ) ( s_top3_honors <= 1.5 [actual=1] ) ( losing_trick_count <= 8.5 [actual=8] ) -> BID 2S
  ```

---

## 4. How `DiffDSLNet` Improves with Joint Policy Search (`JPS`)

In [`research/jps_search.py`](../research/jps_search.py), we combine **JPS** (Tian et al., NeurIPS 2020) with `DiffDSLNet`'s differentiable rule structure across three synergistic stages:

```mermaid
flowchart LR
    S0["Initial DiffDSLNet\n(brill_gpu_evolved.dsl)\n+0.3584 IMP/bd"] --> S1["Stage 1: Depth-2 Coupled JPS\nJoint (Opener r1→c1, Responder r2→c2)\n+ alterReach Discovery & Shrinkage"]
    S1 --> S2["Stage 2: STE Gradient-Guided\nThreshold Search (∇_θ atom_val)\nShifts continuous cutoffs θ_u ± 1"]
    S2 --> S3["Stage 3: JPS Partner-Belief Splits\n(clone_and_split_rule on DiffDSLNet)\nAdds combined_hcp_min / fit rules"]
    S3 --> OUT["Exported brill_jps_diff.dsl\n+0.7876 IMP/bd on Held-Out Test\n(+120% improvement)"]
```

### Why JPS Is Even Stronger on `DiffDSLNet` Than on a Standard Neural Network

1. **Zero Catastrophic Forgetting (Rule = Information-Set Equivalence Class)**:
   - In [`../../jps`](../../jps/README.md), online tabular search finds a better joint action pair $(a_1', a_2')$ on a **single deal** and pushes that state-action pair into a replay buffer for A2C gradient updates (`loss_search`). Updating MLP weights on new states constantly risks perturbing bids on unrelated auctions.
   - In [`DiffDSLNet`](../src/bid/diff_dsl_net.py), each rule $r$ already represents an **explicit information-set cluster**. Overriding `(r_1 -> c_1, r_2 -> c_2)` in [`run_packed_coupled_override_batch`](../research/jps_search.py#L204-L287) evaluates the exact global impact across **all 5,000 training boards simultaneously** while provably leaving every board where $r_1, r_2$ do not fire 100% untouched.

2. **Stage 1 — Escaping Partnership Local Equilibria via Depth-2 Coupled JPS & `alterReach` ([`run_jps_coupled_search_on_diff_net`](../research/jps_search.py#L574-L746))**:
   - Single-rule coordinate ascent ([`research/gpu_evolve_dsl.py`](../research/gpu_evolve_dsl.py)) gets trapped whenever changing rule $r_1$ at turn $t$ requires partner's downstream rule $r_2$ at turn $t+2$ to adjust simultaneously.
   - [`record_jps_coupling_and_baseline`](../research/jps_search.py#L50-L139) records all co-occurring partnership rule pairs $(r_1, r_2)$ at turns $(t, t+2)$, and [`discover_alter_reach_partner_rules`](../research/jps_search.py#L142-L201) implements JPS's `alterReach` tracking: when $r_1$ is changed to a new call $c_1'$, it runs a fast probe rollout to find which partner rules $r_2 \in \text{succ}(r_1, c_1')$ become newly reachable at turn $t+2$.
   - All candidate pairs $(r_1 \to c_1', r_2 \to c_2')$ are evaluated in packed mega-batches and ranked using JPS's **Empirical Bayes Reachability Shrinkage** ([`jps_shrink_edge`](../research/jps_search.py#L290-L301)):
     $$\text{ShrunkEdge}(r_1, c_1', r_2, c_2') = \frac{N_{\text{active}}}{N_{\text{active}} + \lambda} \cdot \overline{\Delta \text{IMP}}$$
   - **Empirical Discovery**: Stage 1 evaluated `2,622` coupled pairs and discovered the coordinated competitive sequence `(BD_later_cont_P73: PASS -> 1H, BD_later_cont_P456: PASS -> 2D)`, gaining **`+640.0 IMPs` (`t = +4.29`, `n = 640` active boards)** on Train and **`+378.3 IMPs`** on out-of-fold Validation.

3. **Stage 2 — STE Gradient-Guided Threshold Tuning ([`search_threshold_shifts_on_diff_net`](../research/jps_search.py#L345-L454))**:
   - In a standard symbolic DSL, there are `955` condition atoms; exhaustively testing threshold perturbations across all atoms is expensive.
   - Because `DiffDSLNet` is differentiable in `soft=True` mode, [`compute_ste_gradient_importance`](../research/jps_search.py#L304-L342) runs **one** backward pass to compute $\left|\frac{\partial \mathcal{L}}{\partial \theta_u}\right|$ for every threshold $\theta_u$ in `DiffDSLNet.atom_val`, immediately ranking the top tunable thresholds by gradient sensitivity.
   - Evaluating $\theta_u \pm 1$ on the top gradient-ranked atoms accepted **3 multi-opponent validated threshold updates** directly in `DiffDSLNet.atom_val`:
     - `atom[92] losing_trick_count: 7.5 -> 6.5` (`+86.7 IMP` Train, `+11.7 IMP` Val)
     - `atom[101] heart_len: 5.5 -> 4.5` (`+142.0 IMP` Train, `+48.3 IMP` Val)
     - `atom[753] combined_hcp_min: 9.5 -> 8.5` (`+97.0 IMP` Train, `+91.0 IMP` Val)

4. **Stage 3 — JPS Partner-Belief Condition Splits ([`search_jps_partner_belief_splits_on_diff_net`](../research/jps_search.py#L457-L619))**:
   - Inspired by JPS's partner-hand belief bottleneck (`infer_p_hand`), Stage 3 refines high-traffic rules by splitting on inferred partnership strength/fit features (`combined_hcp_min`, `support_in_partner_suit`, `agreed_trump_len`, `partner_hcp_min`, `trump_intermediates`) using [`DiffDSLNet.clone_and_split_rule`](../src/bid/diff_dsl_net.py#L636-L706) (which dynamically expands the neural weight matrices `rule_atom_mat`, `rule_prio_param`, and `rule_call_logits`).
   - Accepted **4 validated partscore/competitive splits** on `combined_hcp_min <= 21` (`BD_later_cont_P73_JPS_combined_hcp_min_21_1D`, `BD_later_cont_P188_JPS_combined_hcp_min_21_1D`, `BD_later_cont_P461_JPS_combined_hcp_min_21_2D`, and `BD_later_cont_P84_JPS_combined_hcp_min_21_2D`).

---

## 5. Summary of Empirical Gains on Untouched Held-Out Test Boards

Exporting the 10-generation Colab `NVIDIA L4` GPU JPS-optimized `DiffDSLNet` weights to [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl) (`1,919` rules across the expanded `152`-feature schema) reached **`+1.0536 ± 0.1001 IMP/board` ($t = +10.53$, `+2,634 IMPs`)** over [`system/brill_distilled.dsl`](../system/brill_distilled.dsl) on the **2,500 untouched Held-Out Test boards** (`boards 7500..9999` of `data/colab_bundle_10k.pt`), beating Round 2 / Gen 7 ([`system/brill_jps_diff_gen7.dsl`](../system/brill_jps_diff_gen7.dsl)) head-to-head by **`+0.2288 ± 0.0519 IMP/board` ($t = +4.41$, `+572 IMPs`)**:

| System Progression | vs. [`brill_distilled.dsl`](../system/brill_distilled.dsl) (`2,500` Test bds) | vs. [`brill_distilled_shipdd.dsl`](../system/brill_distilled_shipdd.dsl) (`2,500` Test bds) | vs. [`brill_gpu_evolved.dsl`](../system/brill_gpu_evolved.dsl) (`2,500` Test bds) | Independent Seed-7 (`500` bds) vs. [`brill_distilled.dsl`](../system/brill_distilled.dsl) |
| :--- | :--- | :--- | :--- | :--- |
| Baseline [`system/brill_distilled.dsl`](../system/brill_distilled.dsl) | `0.0000` | `-0.0264` | `-0.3584 ± 0.0737` | `0.0000` |
| + GPU + `SuitC` ([`system/brill_gpu_evolved.dsl`](../system/brill_gpu_evolved.dsl), `1,840` rules) | `+0.3584 ± 0.0737` ($t = +4.86$) | `+0.3320 ± 0.0544` ($t = +6.10$) | `0.0000` | `+0.1720 ± 0.1680` ($t = +1.02$) |
| + 1-Gen CPU `DiffDSLNet` + JPS (`1,844` rules) | `+0.7876 ± 0.0883` ($t = +8.92$) | `+0.7244 ± 0.0783` ($t = +9.25$) | `+0.3208 ± 0.0610` ($t = +5.26$) | `+0.4100 ± 0.2192` ($t = +1.87$) |
| + Round 1 (Gen 1–3) Colab `L4` GPU `DiffDSLNet` + JPS (`1,855` rules) | `+0.9624 ± 0.0920` ($t = +10.46$, `+2,406 IMP`) | `+0.9184 ± 0.0854` ($t = +10.75$, `+2,296 IMP`) | `+0.5028 ± 0.0739` ($t = +6.80$, `+1,257 IMP`) | `+0.6540 ± 0.2473` ($t = +2.64$, `+327 IMP`) |
| + Round 2 (Gen 4–6) Colab `L4` GPU `DiffDSLNet` + JPS (`1,867` rules) | `+1.0008 ± 0.0990` ($t = +10.11$, `+2,502 IMP`) | `+0.9688 ± 0.0941` ($t = +10.29$, `+2,422 IMP`) | `+0.6092 ± 0.0861` ($t = +7.08$, `+1,523 IMP`) | `+0.6380 ± 0.2572` ($t = +2.48$, `+319 IMP`) |
| + Round 3 (Gen 8–10) Colab `L4` GPU `DiffDSLNet` + JPS (`1,919` rules) | `+1.0536 ± 0.1001` ($t = +10.53$, `+2,634 IMP`) | `+1.0124 ± 0.0952` ($t = +10.64$, `+2,531 IMP`) | `+0.6544 ± 0.0882` ($t = +7.42$, `+1,636 IMP`) | `+0.7120 ± 0.2582` ($t = +2.76$, `+356 IMP`) |
| **+ Round 6 (Stages 1–3, R6 Scaffolds & Gen 16–17 `T4` JPS League, [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl), `1,965` rules)** | **`+1.0880 ± 0.0998` ($t = +10.91$, `+2,720 IMP`)** | **`+1.0552 ± 0.0959` ($t = +11.01$, `+2,638 IMP`)** | **`+0.6928 ± 0.0896` ($t = +7.73$, `+1,732 IMP`)** | **`+0.8260 ± 0.2552` ($t = +3.24$, `+413 IMP`)** |

---

## 6. Quick Usage Reference

```bash
# 1. Run unit tests verifying 0-mismatch parity, STE gradients, explainability, and round-trip export
PYTHONPATH=src:research .venv/bin/python3 -m unittest tests/test_diff_dsl_net.py -v

# 2. Run the Multi-Generation GPU JPS + STE Gradient optimizer over DiffDSLNet
PYTHONPATH=src:research .venv/bin/python3 research/jps_search.py \
  --bundle data/colab_bundle_10k.pt \
  --dsl system/brill_gpu_evolved.dsl \
  --out-dsl system/brill_jps_diff.dsl \
  --out-pt data/diff_dsl_jps.pt \
  --generations 3 --gpu-scale

# 3. Evaluate the exported .dsl in a GPU team match
PYTHONPATH=src:research .venv/bin/python3 research/gpu_arena.py match \
  --a system/brill_jps_diff.dsl \
  --b system/brill_distilled.dsl \
  --bundle data/colab_bundle_500.pt
```

---

## 7. How `DiffDSLNet` + JPS Self-Improves in a Multi-Generation GPU Loop

On CPU, 1 narrow pass of [`research/jps_search.py`](../research/jps_search.py) (`2,622` coupled tasks) across `10,000` boards took `15,839s` (~4.4 hours). On a Google Colab `NVIDIA L4` GPU (`--generations 3 --gpu-scale --device cuda`), we ran a **3-generation League Self-Play loop** with **2x–3x wider search breadth per generation** (`5,334–5,406` coupled tasks + `64` STE-ranked atoms + `16` split predicates across `45` high-traffic rules) plus online `partner_belief_net` and `value_head` training:

```mermaid
flowchart TD
    G0["Generation g Policy\nDiffDSLNet_g (.dsl + .pt)"] --> P1["1. Online Belief & Value Head Training\nTrain partner_belief_net & value_head V(s)\non ~8,100 active decisions"]
    P1 --> P2["2. STE Backward Pass (soft=True)\nBackprop -V(s) + 0.25 H(π) to rank\n|∇_θ atom_val| and |∇_W rule_call_logits|"]
    P2 --> P3["3. Mega-Batched Depth-2 JPS + alterReach\nEvaluate ~5,400 coupled (r1→c1', r2→c2') pairs\nFilter by Empirical Bayes Shrinkage + t-stat"]
    P3 --> P4["4. Gradient-Guided Threshold & Split Search\nShift top-64 ∇ θ_u ∈ {±1, ±2} & split top-45 rules\nacross 16 partner-belief / SuitC predicates"]
    P4 --> P5["5. League Validation Gate\nVerify strict positive IMP gain across ALL League\nopponents {distilled, shipdd, evolved, Gen 1..g-1}"]
    P5 -->|"Promoted"| G1["Generation g+1 Policy\nAppend Gen g to League Opponent Pool"]
    G1 --> P1
```

### Generation-by-Generation Colab `NVIDIA L4` Self-Improvement Trajectory (Generations 1–10)

Across Rounds 1–3 (Gen 1–6 on the original schema; P1/P2 + Gen 7 locally; Round 3: Gen 8–10 on the expanded `152`-feature schema evaluating `9,586–9,640` coupled depth-2 pairs and `16,555` candidate splits per generation) on the Colab `NVIDIA L4`, [`DiffDSLNet`](../src/bid/diff_dsl_net.py) accepted **15 additional multi-opponent-validated updates in Round 3** (`3` coupled depth-2 JPS pairs, `7` STE gradient-guided threshold shifts, and `5` condition splits including `opp_bid_spades`, `controls`, and `opp_suit_stoppers`):

| Generation | League Pool Size | Coupled Pairs / Split Tasks Evaluated | Edits Accepted (Coupled / Thresh / Split) | Total Rules | Held-Out Test (`2,500` bds) vs [`brill_distilled.dsl`](../system/brill_distilled.dsl) | Held-Out Test (`2,500` bds) vs [`brill_gpu_evolved.dsl`](../system/brill_gpu_evolved.dsl) |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| **Gen 0** ([`brill_gpu_evolved.dsl`](../system/brill_gpu_evolved.dsl)) | `3` | — | — | `1,840` | `+0.3584 ± 0.0737` ($t = +4.86$) | `0.0000` |
| **Gen 1** (`L4` GPU, Round 1) | `3` | `5,334` / `2,800` | **`14`** (`1 / 3 / 10`) | `1,850` | `+0.9508 ± 0.0883` ($t = +10.77$) | `+0.3212 ± 0.0644` ($t = +4.99$) |
| **Gen 2** (`L4` GPU, Round 1) | `4` | `5,406` / `2,800` | **`9`** (`2 / 3 / 4`) | `1,854` | `+0.9552 ± 0.0907` ($t = +10.53$) | `+0.4708 ± 0.0684` ($t = +6.88$) |
| **Gen 3** (`L4` GPU, Round 1) | `5` | `5,376` / `2,800` | **`5`** (`1 / 3 / 1`) | `1,855` | `+0.9624 ± 0.0920` ($t = +10.46$) | `+0.5028 ± 0.0739` ($t = +6.80$) |
| **Gen 4** (`L4` GPU, Round 2) | `4` | `9,616` / `13,650` | **`9`** (`0 / 4 / 5`) | `1,860` | `+0.9864 ± 0.0931` ($t = +10.60$) | `+0.5296 ± 0.0758` ($t = +6.99$) |
| **Gen 5** (`L4` GPU, Round 2) | `5` | `9,622` / `13,650` | **`10`** (`2 / 5 / 3`) | `1,863` | `+0.9624 ± 0.0983` ($t = +9.79$) | `+0.5524 ± 0.0845` ($t = +6.54$) |
| **Gen 6** (`L4` GPU, Round 2) | `6` | `9,508` / `13,650` | **`7`** (`0 / 3 / 4`) | `1,867` | `+1.0008 ± 0.0990` ($t = +10.11$) | `+0.6092 ± 0.0861` ($t = +7.08$) |
| **Gen 7** (P1–P4 + 152-feat JPS, [`brill_jps_diff_gen7.dsl`](../system/brill_jps_diff_gen7.dsl)) | `4` | `—` / `2,800` | **`1`** (`0 / 0 / 1`) | `1,915` | `+0.9600 ± 0.0989` ($t = +9.71$) | `+0.5792 ± 0.0864` ($t = +6.70$) |
| **Gen 8** (`L4` GPU, Round 3) | `4` | `9,640` / `16,555` | **`10`** (`2 / 5 / 3`) | `1,918` | `+1.0232 ± 0.1013` ($t = +10.10$) | `+0.6400 ± 0.0890` ($t = +7.19$) |
| **Gen 9** (`L4` GPU, Round 3) | `5` | `9,586` / `16,555` | **`2`** (`0 / 1 / 1`) | `1,919` | `+1.0208 ± 0.1012` ($t = +10.09$) | `+0.6456 ± 0.0893` ($t = +7.23$) |
| **Gen 10** (`L4` GPU, Round 3, [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl)) | `6` | `9,604` / `16,555` | **`3`** (`1 / 1 / 1`) | **`1,919`** | **`+1.0536 ± 0.1001` ($t = +10.53$)** | **`+0.6544 ± 0.0882` ($t = +7.42$)** |

### Key Multi-Generation Discoveries from the Colab `L4` Runs

1. **Cross-Generation `alterReach` Chaining (`Gen 1` $\to$ `Gen 2` $\to$ `Gen 4` $\to$ `Gen 6`)**:
   - In **Gen 1 Stage 3**, JPS created `BD_later_cont_P722_suitc_JPS_G1_support_in_partner_suit_3_PASS` (`support_in_partner_suit >= 3: 2S -> PASS`, `+59.0 IMP` Train, `+70.3 IMP` Val) and `BD_later_cont_P84_JPS_G1_short_suit_wasted_hcp_0_2D` (`short_suit_wasted_hcp == 0: PASS -> 2D`, `+280.7 IMP` Train, `+167.0 IMP` Val).
   - In **Gen 2 Stage 1**, Depth-2 JPS discovered the coordinated pair `(BD_later_cont_P73: 1H -> 1S, BD_later_cont_P722_suitc_JPS_G1_support_in_partner_suit_3_PASS: PASS -> 1NT)` (`+46.2 IMP` Train, $t = +3.96$; `+57.0 IMP` Val) and created `BD_later_cont_P193_JPS_G2_long_suit_intermediates_2_2D` (`PASS -> 2D`).
   - In **Gen 4 & Gen 6 Stage 3**, JPS further refined both of those earlier-generation rules with second-order partscore ceilings:
     - `BD_later_cont_P193_JPS_G2_long_suit_intermediates_2_2D_JPS_G4_combined_hcp_min_21_1H` (`combined_hcp_min <= 21: 2D -> 1H`, `+31.2 IMP` Train, `+18.0 IMP` Val)
     - `BD_later_cont_P84_JPS_G1_short_suit_wasted_hcp_0_2D_JPS_G6_combined_hcp_min_21_1H` (`combined_hcp_min <= 21: 2D -> 1H`, `+6.3 IMP` Train, `+22.8 IMP` Val)
   - In **Gen 5 Stage 1**, Depth-2 JPS discovered two additional coupled opening/competitive pairs: `(BD_open_uncont_P0: PASS -> PASS, BD_open_uncont_P183: 1D -> 2C)` (`+48.2 IMP` Train, $t = +3.86$; `+55.2 IMP` Val) and `(BD_open_uncont_P159: 1C -> 1NT, BD_later_cont_P222: X -> 1D)` (`+12.2 IMP` Train, $t = +2.09$; `+22.6 IMP` Val).
2. **Stopper, Control & Vulnerability Splits Unlocked in Round 2 (Gen 4–6)**:
   - Vectorizing Stage 3 via [`run_packed_split_probe_batch`](../research/jps_search.py#L616-L699) (`13,650` candidate splits per generation) unlocked defensive stopper and control splits:
     - `BD_later_cont_P456_JPS_G6_opp_suit_stoppers_1_PASS` (`opp_suit_stoppers >= 1: 2D -> PASS`, `+55.0 IMP` Train, `+39.0 IMP` Val)
     - `BD_later_cont_P203_JPS_G6_opp_suit_stoppers_1_2C` (`opp_suit_stoppers >= 1: PASS -> 2C`, `+38.8 IMP` Train, `+27.3 IMP` Val)
     - `BD_later_cont_P84_JPS_G4_is_favorable_vuln_1_2D` (`is_favorable_vuln == 1: PASS -> 2D`, `+58.5 IMP` Train, `+13.2 IMP` Val)
     - `BD_later_cont_P76_JPS_G4_controls_4_1NT` (`controls >= 4: PASS -> 1NT`, `+11.8 IMP` Train, `+3.0 IMP` Val)
3. **Multi-Step STE Threshold Refinement Across 6 Generations**:
   - Guided by `compute_ste_gradient_importance`, Stage 2 accepted **21 continuous threshold refinements** across `combined_hcp_min`, `combined_hcp_max`, `heart_len`, `diamond_len`, `club_len`, `second_longest_len`, `third_longest_len`, `total_points`, `major_hcp`, `opp_bid_count`, and `losing_trick_count`.

---

## 8. Beating Live Remote Brill (`brillservice.aalborgdata.dk`) via the 4-Program Pipeline

Executing all 4 programs in [`docs/BEAT_REMOTE_BRILL_PROPOSAL.md`](./BEAT_REMOTE_BRILL_PROPOSAL.md) (152-feature sequence-exact convention/slam state machine in [`src/bid/features.py`](../src/bid/features.py) & [`research/gpu_arena.py`](../research/gpu_arena.py), [`research/graft_conventions.py`](../research/graft_conventions.py), [`research/brill_dagger_dd.py`](../research/brill_dagger_dd.py), Gen-7 JPS + 10-strain DD trick prediction in [`research/jps_search.py`](../research/jps_search.py), and test-time [`BayesianSingleDummyBidder`](../src/bid/bayesian_search.py)) turned our 16-board match (`seed=7`) against live Remote Brill from **`-3.19 ± 1.23 IMP/board` (`-51 IMPs`)** into a statistically significant **`+2.50 ± 1.08 IMP/board` ($t = +2.31$, `+40 IMPs`, `W/L/T = 6 / 3 / 7`; Contested `+4.89 ± 1.48 IMP/board`, $t = +3.31$) victory** while simultaneously lifting our Held-Out Test (`2,500` boards) margin over [`system/champion_system.dsl`](../system/champion_system.dsl) from `+0.8432` to **`+1.1516 ± 0.1365 IMP/board` ($t = +8.43$, `+2,879 IMPs`)**.

See [`docs/HOLISTIC_REVIEW_AND_COLAB_GUIDE.md`](./HOLISTIC_REVIEW_AND_COLAB_GUIDE.md) and [`notebooks/train_superhuman_bidding_from_scratch.ipynb`](../notebooks/train_superhuman_bidding_from_scratch.ipynb) for a holistic review of all 11 repository methods and an end-to-end Google Colab GPU tutorial training a superhuman bidding system from scratch.

---

## 9. Stages 1–3, Opening-Lead Single-Dummy Evaluator & Round 6 Multi-League Convergence

Building on Rounds 1–3, we completed a `BEN`-inspired upgrade cycle (**Stages 1–3**), exported `BEN`'s opening-lead and 14-trick Single-Dummy MLPs into PyTorch, distilled `BEN-21GF` into a symbolic opponent DSL, grafted gated Round-6 convention scaffolds, and verified multi-league convergence on Google Colab `T4`:

1. **Stage 1 — `DiffDSLNet` v2 Three-Seat Belief & DD Trick-Cliff Heads ([`src/bid/diff_dsl_net.py`](../src/bid/diff_dsl_net.py))**:
   - Expanded the locked feature schema to **`158` canonical keys** ([`src/bid/features.py`](../src/bid/features.py), [`src/bid/tensor_arena.py`](../src/bid/tensor_arena.py)), upgraded `seat_belief_net` from `5` partner scalars to a **`15`-dimensional 3-seat belief vector** (`LHO, Partner, RHO × [HCP, C, D, H, S]`, preserving backwards-compatible `infer_partner = infer_seats[:, 5:10]`), and added a `10 × 5` Double-Dummy trick-cliff head (`dd_cliff_head` at thresholds `DD_CLIFF_THRESHOLDS` across 10 `(NS/EW × N/S/H/D/C)` contracts).
   - Added [`compact_dsl_file`](../src/bid/diff_dsl_net.py) for lossless rule compaction and v2-aware `load_weights_if_available(..., heads_calibrated=True)`.
   - Recalibrated on CPU (`160` steps on `5,000` training boards in [`research/jps_search.py`](../research/jps_search.py) -> `belief_mse=0.0126`, `val_mse=0.2177`, `dd_mse=0.0433`, `cliff_bce=0.3400`, zero non-finite parameters; note: always run `train_belief_and_value_heads` on `cuda` or `cpu` rather than macOS `mps`, where `LayerNorm`/`Linear` backward produced `NaN`s in `x_norm.bias` / `seat_belief_net.0.weight`).

2. **Stage 2 — `BayesianSingleDummyBidder` & Neural Opening-Lead SD Evaluator ([`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py), [`src/bid/single_dummy_nn.py`](../src/bid/single_dummy_nn.py))**:
   - Upgraded `BayesianSingleDummyBidder` with exact posterior-weighted round-robin IMP matrices (`compute_weighted_round_robin_imps`), constructive A-K honor control constraints, and `opp_dsl_or_net` opponent debiasing.
   - Added [`research/export_ben_pytorch.py`](../research/export_ben_pytorch.py) to convert `BEN`'s Keras `Lead-Suit` (`max_abs_diff = 1.10e-4`, `8/8` argmax), `Lead-NT` (`1.19e-6`, `8/8` argmax), and 14-trick `SD` (`8.94e-8`, `8/8` argmax) networks into `data/ben_sd_lead.pt`.
   - Wrapped them in [`SingleDummyContractEvaluator`](../src/bid/single_dummy_nn.py) (`hand_to_ben32`, `predict_lead_and_tricks`, `evaluate_env_terminals`) matching `BEN`'s `[S, H, D, C]` card order and `NSHDC` (`4 - strain.value`) indexing, supporting `eval_mode` in `{"hybrid", "sd", "dd"}` (wired into [`research/team_match.py`](../research/team_match.py) via `--bayes-mode`). `"sd"` mode skips `DDSolver` completely at terminal rollout leaves.

3. **Stage 3 — External Engine Adapters, `BEN-21GF` Distillation & Par-Swing Mining ([`src/bid/epbot_adapter.py`](../src/bid/epbot_adapter.py), [`research/distill_ben_dsl.py`](../research/distill_ben_dsl.py), [`research/par_swing_miner.py`](../research/par_swing_miner.py))**:
   - Added [`EPBotAdapter`](../src/bid/epbot_adapter.py#L263) and [`BENPyTorchBidder`](../src/bid/epbot_adapter.py#L574) plus [`research/par_swing_miner.py`](../research/par_swing_miner.py) to classify bidding misses against par.
   - Distilled `BEN-21GF` across `1,400` disjoint boards (`seed=101`) into the fast symbolic opponent [`system/ben_21gf_distilled.dsl`](../system/ben_21gf_distilled.dsl) (`511` rules compiling cleanly into `TensorDecisionNet`, `73.7%` unseen `seed=202` turn fidelity).

4. **Round 6 Scaffolds & Colab `T4` Multi-League Verification ([`research/graft_conventions.py`](../research/graft_conventions.py), [`research/jps_search.py`](../research/jps_search.py))**:
   - Added [`build_round6_scaffolds(include_2c=False)`](../research/graft_conventions.py), gating out the `-18` Val IMP `2C_discovery` candidate and grafting `12` net-positive rules (`R6_RKCB_ASK_5NT_{S,H}`, `R6_KASK_PLACE_7{S,H}`, `R6_PREEMPT_X_*`, `R6_COMP_RAISE_3{H,S}`, `R6_MICHAELS_COMP_2S`, `R6_VETO_VUL_PHANTOM_4{S,H}_OVER_3NT`) onto [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl) (`1,965` rules), adding `+46` Train IMPs, **`+62` Val IMPs**, and flipping 64-board `BEN-21GF` (`seed=7`) from `-9` IMP to **`+3` IMP**.
   - Fixed `--gpu-scale` in [`research/jps_search.py`](../research/jps_search.py) to be strictly opt-in (`gpu_scale = bool(args.gpu_scale)`) alongside Stage 1/Stage 3 progress logging, and ran Colab `T4` Round 6 with `--extra-opp system/ben_21gf_distilled.dsl`: **Gen 16** (full Stage 0+1+2+3, `2,354` coupled pairs + `2,800` splits, `2230.2s`) and **Gen 17** (Stage 0+2+3 `--skip-coupled`, `2,800` splits, `744.1s`) accepted `0` additional edits across the 6-opponent validation gate, confirming convergence at the multi-league optimum. Compaction preserved `1,965 -> 1,965` rules with bit-for-bit `HeldOut2500` IMP parity (`+2,720` IMP).

### Observed Round 6 Benchmark Summary (`1,965` rules, `54/54` Unit Tests Passing)

| Suite / Matchup | Sample Size | Observed Result (`brill_jps_diff.dsl`) |
| :--- | :---: | :--- |
| **vs. [`system/brill_distilled.dsl`](../system/brill_distilled.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | **`+1.3440`** / **`+1.0880 ± 0.0998` (`t=+10.91`, `+2,720 IMP`)** / **`+0.8260` (`t=+3.24`)** |
| **vs. [`system/brill_distilled_shipdd.dsl`](../system/brill_distilled_shipdd.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | **`+1.2788`** / **`+1.0552 ± 0.0959` (`t=+11.01`, `+2,638 IMP`)** / **`+0.7820` (`t=+3.22`)** |
| **vs. [`system/brill_gpu_evolved.dsl`](../system/brill_gpu_evolved.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | **`+0.7636`** / **`+0.6928 ± 0.0896` (`t=+7.73`, `+1,732 IMP`)** / **`+0.4400` (`t=+1.96`)** |
| **vs. [`system/champion_system.dsl`](../system/champion_system.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | **`+1.0456`** / **`+1.0948 ± 0.1371` (`t=+7.98`, `+2,737 IMP`)** / **`+0.9840` (`t=+3.02`)** |
| **vs. [`system/ben_21gf_distilled.dsl`](../system/ben_21gf_distilled.dsl)** (`Val` / `HeldOut` / `Seed7`) | `2,500` / `2,500` / `500` | **`+1.9188`** / **`+1.7636 ± 0.1074` (`t=+16.42`, `+4,409 IMP`)** / **`+2.0840` (`t=+7.88`)** |
| **vs. PyTorch `BEN-21GF`** (`seed=7`: `det` / `hybrid` / `sd`) | `64` boards each | **`+3 IMP`** (`-0.05` BEN net) / **`+1 IMP`** (`-0.02` BEN net) / **`-11 IMP`** (`+0.17` BEN net, `t=+0.24`) |
| **vs. Cached `remote_brill`** (`seed=7 / 42 / 99` deterministic) | `3 × 48 = 144` bds | `remote_brill` led **`+49`** (`+1.02`, `t=+1.29`) / **`+96`** (`+2.00`, `t=+2.45`) / **`+75` (`+1.56`, `t=+1.74`)** |
| **vs. Cached `remote_brill`** (`seed=7 / 99` `--bayes-b hybrid`) | `2 × 48 = 96` bds | `remote_brill` led **`+52`** (`+1.08`, `t=+1.36`) / **`+65` (`+1.35`, `t=+1.49`)** (`+10` IMP gain on `seed=99`) |

---

## 10. Tracks 1–4: 16-Sub-Slice De-Aliasing, Beam-2 JPS & Two-Stage Auto-Prior Bayesian Search

Following Round 6 (`a0cdff4`, `1,965` rules), a `144`-board `remote_brill` diagnostic (`seed=7, 42, 99`) showed **`355 / 427` (`83%`) of $\ge 5$ IMP gross losses occurred in contested auctions**, largely concentrated in broad catch-all slices (`later_cont`, `later_uncont`). We implemented and verified all four remediation tracks documented in [`docs/NEXT_GEN_IMPROVEMENT_ROADMAP.md`](./NEXT_GEN_IMPROVEMENT_ROADMAP.md):

1. **Track 1 — 16-Sub-Slice De-Aliasing & Post-Ablation Pruning ([`research/subslice_distill.py`](../research/subslice_distill.py))**:
   - Split non-opening decisions into 16 mutually-exclusive sub-slices (`S01_overcall_vs_1m` .. `S16_uncont_resp_rebid_game`, `0` overlap in `BatchedAuctionEnv`), mined counterfactual ID3 leaf proposals on `0..4999` Training boards, initially accepted `14` `T1_*` rules (`242f3e8`, `1,979` rules), and then ran a leak-free ablation that diagnosed `7` Double-Dummy `X` rules as offline-overfit (`-116 IMP` deterministic vs `remote_brill`). Tightened `subslice_distill.py` (`--allow-x` default off, `--max-opp-val-drop 2.0`, adding `champion_system.dsl` to `league`) and promoted vetted variant `A3` (**`2` non-`X` `T1_*` rules**: `T1_S08_resp_vs_interference_P3_2S` and `T1_S07_advancer_over_x_P1_PASS`, bringing [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl) to **`1,967` rules** with `0`-mismatch CPU/GPU parity).
2. **Track 2 — On-Policy Competitive DAgger Mining ([`research/dagger_cont_miner.py`](../research/dagger_cont_miner.py))**:
   - Harvested `541` on-policy `Remote Brill` states (`seed=301`, `96` bds) and `1,592` PyTorch `BEN-21GF` states (`seed=401`, `240` bds), scored via `BatchedAuctionEnv` rollouts + [`SingleDummyContractEvaluator`](../src/bid/single_dummy_nn.py) `"hybrid"`, and extracted `10` selective proposals; `0` passed the 5-opponent Val/Train gate, so `0` speculative DAgger rules were added.
3. **Track 4 — Depth-2 Conjunction Beam Splits & Round 7 Colab Convergence ([`src/bid/diff_dsl_net.py`](../src/bid/diff_dsl_net.py), [`research/jps_search.py`](../research/jps_search.py))**:
   - Added [`DiffDSLNet.clone_and_split_rule_multi`](../src/bid/diff_dsl_net.py) and Stage 3b (`search_jps_beam2_splits_on_diff_net`) expanding single-predicate beams with orthogonal second predicates. Colab `T4` Round 7 (Gen 18, `641` beam2 tasks across 6 opponents) accepted `0` additional edits; compaction preserved `1,967 -> 1,967` rules cleanly and CPU recalibration (`160` steps, `n_decisions=38,661`) updated [`data/diff_dsl_jps.pt`](../data/diff_dsl_jps.pt) with zero non-finite weights (`belief_mse=0.012565`, `val_mse=0.221359`, `dd_mse=0.043654`, `cliff_bce=0.337822`).
4. **Track 3 — Two-Stage `K = 20` Neural-SD Screening, Auto Opponent Prior & Calibrated Search Gates ([`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py), [`research/team_match.py`](../research/team_match.py))**:
   - Upgraded `BayesianSingleDummyBidder` (`num_worlds=20`, `pool_size=240`, `min_imp_margin=1.65`, `min_t_stat=1.45`, `opp_dsl_or_net="auto"` via `--opp-prior auto`, repo-root `data/diff_dsl_jps.pt` fallback) with Stage A fast neural-SD screening (skipping `DDSolver` when `max_sd_edge < 0.50`) before Stage B `"hybrid"` verification on `K_dd <= 12` worlds, plus expanded competitive candidates and fixed two-table `contested(h1) or contested(h2)` tracking in `team_match.py`.

### Observed Tracks 1–4 Summary (`1,967` vetted `A3` rules, `55/55` Unit Tests Passing)

- **Direct H2H vs `a0cdff4`**: `+69 IMP` (`Val2500`, `+0.0276`, `t=+2.16`), `+8 IMP` (`HeldOut2500`, `+0.0032`), `-19 IMP` (`Seed7_500`, `W/L/T=0/3/497`).
- **5-Opponent Tensor Arena (`HeldOut2500`)**: `brill_distilled` **`+1.0848`** (`+2,712 IMP`), `brill_distilled_shipdd` **`+1.0592`** (`+2,648 IMP`, `+10` vs `a0cdff4`), `brill_gpu_evolved` **`+0.6924`** (`+1,731 IMP`), `champion_system` **`+1.1016 ± 0.1371`** (`t=+8.03`, **`+2,754 IMP`**, `+17` vs `a0cdff4` and `+749` over unvetted `242f3e8`), and `ben_21gf_distilled` **`+1.7712`** (`+4,428 IMP`, `+19` vs `a0cdff4`).
- **PyTorch `BEN-21GF` (`64` bds, `seed=7`)**: Deterministic **`+3 IMP`**, `--bayes-b --bayes-mode hybrid --opp-prior auto` **`+25 IMP`** (`BEN -0.39 ± 0.76`, `t=-0.51`, `CONTESTED +50`), `--bayes-mode sd` **`+4 IMP`** (up from `-11` in `a0cdff4`).
- **`remote_brill` (`144` bds, `seed=7, 42, 99`)**: Deterministic **`-215 IMP`** (`-49 / -91 / -75`, `+5 IMP` better than `a0cdff4`'s `-220`), and Track 3 `--bayes-b --bayes-mode hybrid --opp-prior auto` improved to **`-178 IMP`** (`-55 / -71 / -52`, **`+42 IMP` over `a0cdff4` det**, **`+72 IMP` over `242f3e8` Bayes**), flipping every single 48-board `remote_brill` seed to **`no significant difference (95%)`**. See [`docs/NEXT_GEN_IMPROVEMENT_ROADMAP.md`](./NEXT_GEN_IMPROVEMENT_ROADMAP.md) for the full `a0cdff4 / 242f3e8 / A2 / A1 / A3` ablation table.

---

## 11. Round 8: SD-Blended Arena, Depth-1..4 Competitive Brill Rules & Neural Opponent Prior

1. **Precomputed Single-Dummy Bundle Blending ([`src/bid/single_dummy_nn.py`](../src/bid/single_dummy_nn.py), [`src/bid/tensor_arena.py`](../src/bid/tensor_arena.py), [`research/build_sd_bundle.py`](../research/build_sd_bundle.py))**:
   - Precomputed `(B, 4, 5, 14)` `float16` trick distributions in `data/colab_bundle_r5_strat.pt` and `data/colab_bundle_500.pt`, wired `eval_sd_weight` blending into `BatchedAuctionEnv.terminal_ns_scores()` (`0`-IMP diff at `w=0.0`), and added `--sd-weight` + `--max-opp-val-drop` across [`research/subslice_distill.py`](../research/subslice_distill.py) and [`research/jps_search.py`](../research/jps_search.py).
2. **Depth-1..4 Competitive Brill Harvesting & Sound Constraints ([`research/brill_to_dsl.py`](../research/brill_to_dsl.py), [`research/brill_comp_harvest.py`](../research/brill_comp_harvest.py), [`system/brill_comp_constraints.json`](../system/brill_comp_constraints.json))**:
   - Harvested `220` depth-1..4 competitive auctions from Brill, distilled `1,034` range constraints, and added **`11` multi-opponent-vetted `BR_COMP_*` rules** (promoted candidate `after_t1`, bringing [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl) from `1,967` to **`1,978` rules** with `0`-mismatch parity). Meanwhile, `SD-Subslice` + Colab `T4` Round-8 `SD-JPS` (`r8_cand`, `1,985` rules) regressed on disjoint `seed=305` (`-156` vs `after_t1` `-133`) and was rejected at the selection gate.
3. **Neural `OpponentPolicyNet` & Opt-In Early Competitive Search ([`src/bid/opp_policy_nn.py`](../src/bid/opp_policy_nn.py), [`research/train_opp_prior.py`](../research/train_opp_prior.py), [`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py))**:
   - Trained a lightweight batched PyTorch prior (`158` features + `8` recent calls + `2` styles; Brill/BEN live top-1 `0.626`/`0.618`, top-3 `0.864`/`0.804`) and exposed `use_comp_constraints`, `use_opp_nn`, `opp_nn_rollout`, and `enable_early_comp_search` flags in [`BayesianSingleDummyBidder`](../src/bid/bayesian_search.py). Because `S0` (`-127`) outperformed `S1..S3` (`-135, -137, -137`) on `seed=305`, `S0` defaults remain `False` while all 4 capabilities remain available via explicit flags.

### Observed Round-8 Summary (`1,978` Rules, `56/56` Unit Tests Passing)

- **Direct H2H vs `c513e75` (`1,967`)**: **`+126 IMP`** on `Val2500` (`t=+2.90`), **`+126 IMP`** on untouched `HeldOut2500` (`+0.0504 ± 0.0190`, `t=+2.65`, `W/L/T=40/25/2435`), `-3 IMP` on `Seed7_500`.
- **5-Opponent Tensor Arena (`HeldOut2500`, `w=0.0`)**: `brill_distilled` **`+2,733`** (`+21`), `brill_distilled_shipdd` **`+2,668`** (`+20`), `brill_gpu_evolved` **`+1,785`** (`+54`), `champion_system` **`+2,857`** (`+1.1428 ± 0.1372`, `t=+8.33`, **`+103`** over `c513e75`), `ben_21gf_distilled` **`+4,505`** (`+77`).
- **External Engines — no measurable change vs `c513e75`**: `+3` / `+32` (`hybrid`) / `+15` (`sd`) IMP vs `64`-bd `BEN-21GF` (`seed=7`; was `+3 / +25 / +4`, deltas within noise), and `-220` det / `-179` Bayes `hybrid` (`-41 / -73 / -65`) vs `144`-bd `remote_brill` (was `-215` / `-178`). The offline gain does not yet transfer to live engines. See [`docs/NEXT_GEN_IMPROVEMENT_ROADMAP.md`](./NEXT_GEN_IMPROVEMENT_ROADMAP.md) Sections 5.1–5.2.

---

## 12. Round 9: Support-After-Interference Scaffolds & Cue-Bid/Jordan Parity

1. **Cue-Bid & Jordan `2NT` Trump Resolution ([`src/bid/features.py`](../src/bid/features.py), [`src/bid/tensor_arena.py`](../src/bid/tensor_arena.py))**:
   - Resolved `effective_trump`, `seq_partner_hcp_min >= 10`, and `combined_fit_len_est` for `is_partner_opp_cue` and `is_jordan_2nt` while preserving exact `158`-feature parity and untouched `conv_state` indices.
2. **Strain-Split Sub-Slices, Systematic Brill Harvest & Support Scaffolds ([`research/subslice_distill.py`](../research/subslice_distill.py), [`research/brill_comp_harvest.py`](../research/brill_comp_harvest.py), [`research/graft_conventions.py`](../research/graft_conventions.py), [`research/support_interference_track.py`](../research/support_interference_track.py))**:
   - Harvested systematic depth-1..3 interference/reopening prefixes (`1,230` sound entries in [`system/brill_comp_constraints.json`](../system/brill_comp_constraints.json)), pruned `82` Round-9 scaffold candidates on `Val2500` down to `58` kept `R9_*` rules (`r9_scaffolds`, **`2,036` rules**), and gated candidates on `seed=305` (`r9_scaffolds` won at `Brill2x = -209, All4 = -450`, rejecting overfit `r9_subslice` and `r9_full`). Recalibrated [`data/diff_dsl_jps.pt`](../data/diff_dsl_jps.pt) on CPU (`39,007` decisions).

### Observed Round-9 Summary (`2,036` Rules, `57/57` Unit Tests Passing)

- **Offline Tensor Arena (`HeldOut2500`, `w=0.0`)**: **`+148 IMP`** (`+0.0592 ± 0.0296`, `t=+2.00`, `W/L/T=98/74/2328`) direct H2H vs `d7d5eec` (`1,978`), `+242 IMP` (`t=+2.83`) vs `c513e75`; `+37 / +51 / +8` IMP vs the 3 Brill `.dsl` opponents (`-79` vs `champion_system`, `-138` vs `ben_21gf_distilled`).
- **Unseen Paired External Tests (`seed=101, 202, 303` `remote_brill`, `144` bds; `seed=101` `BEN-21GF`, `64` bds)**: paired `HEAD - d7d5eec` was `+24 IMP` (`t=+1.01`, `6/3/135`) det and `+12 IMP` (`t=+0.42`, `2/4/138`) `hybrid` vs `remote_brill`, and `+27` (`t=+1.49`) det / `+11` (`t=+1.37`) `hybrid` vs `BEN-21GF` — consistently positive on deterministic play across unseen seeds, but individually within sampling noise. See [`docs/NEXT_GEN_IMPROVEMENT_ROADMAP.md`](./NEXT_GEN_IMPROVEMENT_ROADMAP.md) Sections 6.1–6.2.







