# Architecture Proposal: Building a Superhuman Bridge Card-Play Robot (Without LLM Training vs. With LLM Training)

This document proposes two complete, production-grade architectures for a **superhuman contract bridge card-play engine** (covering **opening leads**, **declarer play**, and **defense**), anchored directly in the building blocks already implemented in this repository:

- Double-dummy & per-card solver: [`src/bid/dds.py`](../src/bid/dds.py) (`DDSolver`, `solve_board_cards`, `get_tricks`)
- Single-dummy search & PIMC scoring: [`src/bid/sds.py`](../src/bid/sds.py) (`SDSScorer`, `PlaySearcher`, `SearchConfig`)
- Likelihood-weighted PIMC play engine: [`src/bid/play_hybrid.py`](../src/bid/play_hybrid.py) (`sample_worlds`, `auction_log_likelihood`, `play_log_likelihood`, `choose_lead`, `choose_card`)
- Exact single-dummy suit-combination oracle: [`src/bid/suitc.py`](../src/bid/suitc.py) (`SuitC`)
- Auction-conditioned Bayesian deal sampler & belief engine: [`src/bid/auction_sampler.py`](../src/bid/auction_sampler.py), [`src/bid/belief_state.py`](../src/bid/belief_state.py) (`AuctionBeliefState`)
- CoT/RL infrastructure: [`src/bid/cot_tokenizer.py`](../src/bid/cot_tokenizer.py), [`src/bid/cot_model.py`](../src/bid/cot_model.py), [`src/bid/rl_finetune.py`](../src/bid/rl_finetune.py)

As noted in [`docs/thoughts.md`](thoughts.md), *"card distribution feature is unbounded problem"*: no flat hand-coded rule table can enumerate the combinatorial space of 52-card layouts, entry squeezes, safety plays, discovery plays, and partner signaling states. Solving card play to a superhuman level requires reasoning over **partially observable worlds** under **imperfect-information game theory**.

---

## Why Current PIMC (`play_hybrid.py` / Classic GIB) Is Not Superhuman

Our current hybrid play chooser in [`src/bid/play_hybrid.py`](../src/bid/play_hybrid.py) samples $N$ worlds consistent with visible cards, weights each world by heuristic `auction_log_likelihood` and `play_log_likelihood`, calls `DDSolver.solve_board_cards` once per world (now with `fut.equals` touching-card expansion and defensive tie-breaking fixed), and picks the highest weighted expected score.

That architecture is strong tactically, but it hits a hard ceiling well below human world champions (and below modern $\alpha\mu$ / Deep-RL play engines) for five structural reasons:

1. **Strategy Fusion (Perfect-Information Leaf Assumption)**  
   Standard PIMC evaluates each candidate card $c$ as if, immediately *after* playing $c$, the actor magically sees all four hands for the rest of the board. Consequently, PIMC:
   - **Never discovers information** (fails to duck a round or cash a side ace to obtain a count/entry read before choosing which way to finesse);
   - **Misses safety plays** (e.g., cashing an honor first to guard against a 4–0 split when picking up 9–10 tricks in IMPs matters more than an overtrick);
   - **Undervalues non-simultaneous options** (e.g., keeping a two-way finesse / squeeze threat alive instead of committing prematurely on trick 2).
2. **Defensive Non-Locality & Signaling Blindness**  
   In a world where partner does not know which spot card you hold, `SolveBoardPBN` assumes partner *already knows* your exact hand and will find double-dummy shifts automatically. PIMC therefore sees **zero value in attitude, count, suit-preference, or Smith-echo signals**, and worse, sometimes throws partner's needed signal away because both spot cards look identical double-dummy.
3. **Belief Drift Across Tricks**  
   By trick 6, the opening auction constraints alone are loose. Without a **policy-conditioned Sequential Monte Carlo (SMC) updater** that updates weights *and rejuvenates depleted particles via card-swap MCMC*, static weighted sampling collapses to 1–3 high-weight worlds or fails to rule out layouts incompatible with tricks 1–5.
4. **Endgame Non-Termination & Exact Enumeration**  
   Once fewer than $\approx 500$ hidden layouts remain consistent with observed voids, HCP bounds, and played cards (typically around tricks 8–10), sampling still adds Monte Carlo variance whereas **exact enumeration** turns the endgame into exact Bayesian decision theory.
5. **Objective Mismatch (IMP vs. Matchpoints vs. Table Field)**  
   Maximizing raw contract score differs subtly from maximizing **IMP expectation against the likely room contract**, which in turn differs completely from **Matchpoint probability of beating par/field tricks**.

Both methods below solve all five failure modes, via fundamentally different philosophies.

---

## Method 1: Superhuman Bridge Play WITHOUT LLM Training

**Core thesis:** Combine **exact combinatorial & double-dummy oracles** (`libdds` + `SuitC`) with **$\alpha\mu$ imperfect-information Pareto search**, a **Sequential Monte Carlo (SMC) Bayesian belief tracker**, and an **explicit mutual-information defensive signaling protocol**. Zero neural network pretraining or GPU cluster is required—only CPU threads, exact C/C++ solvers, and careful game-theoretic modeling.

```mermaid
flowchart TD
    S["Public State (Contract, Vuln, Auction, Played Tricks, Agreements)"] --> SMC
    AU["Auction Priors (belief_state.py + brill_jps_diff.tdsl + auction_sampler.py)"] --> SMC
    SMC["SMC Belief Tracker (Importance Weights + ESS Resampling + Gibbs Card-Swap)"] --> EN["World Set W (Exact Enum if <= 500 else Weighted Particles)"]
    EN --> R{"Seat Role?"}
    R -->|"Opening Lead"| OL["Auction-Sampled Lead Search + Robustness Regularizer"]
    R -->|"Declarer"| SU["SuitC Oracle (Vacancy & Entry Constraints) -> Prior Ordering"]
    SU --> AM["Weighted Alpha-Mu Search (Iterative Commitment Depth M, Vector Dominance)"]
    EN --> AM
    R -->|"Defender"| COUP["2-Ply Coupled Defense + Partner Belief Inference"]
    COUP --> INFO["Bounded-Regret Signaling Bonus I(w; c | partner)"]
    EN --> INFO
    OL --> U["IMP / MP Utility Selector"]
    AM --> U
    INFO --> U
    U --> ACT["Selected Card + Verified CoT Trace"]
```

### 1.1 Exact-Constraint + SMC Bayesian Belief Tracker

Rather than re-sampling independent random worlds from scratch on every trick (`play_hybrid.sample_worlds`), maintain a persistent **Sequential Monte Carlo (SMC) particle filter** per deal:

1. **Auction Initialization (`t = 0`)**:
   - Upgrade [`src/bid/auction_sampler.py`](../src/bid/auction_sampler.py) + [`src/bid/belief_state.py`](../src/bid/belief_state.py) from hard boundary rejection to **soft likelihood priors** over our actual system ([`system/brill_jps_diff.tdsl`](../system/brill_jps_diff.tdsl) / opponent system prior).
   - Draw $K \in [64, 256]$ initial worlds consistent with all hard auction meanings, public HCP/shape bounds, and lead agreements.
2. **Per-Trick Policy-Conditioned Bayes Update**:
   Whenever a hidden player $p$ plays card $c_t$ at trick step $t$, update every particle $w_i$ via:
   $$w_i^{(t)} \propto w_i^{(t-1)} \cdot P_{\text{policy}}\!\left(c_t \mid \text{obs}_p(w_i), h_t, \text{agreements}\right)$$
   Compute $P_{\text{policy}}$ with three lightweight, non-LLM domain components:
   - **Opening-lead table likelihood**: 4th-best vs. MUD/3rd-5th/top-of-nothing/AK lead conventions conditioned on suit length and auction.
   - **Carding agreement likelihood** (for defense & declarer falsecard tracking): UDCA vs. Standard attitude on partner's lead, count on declarer's lead, suit preference when giving a ruff or discarding in dummy's long suit.
   - **DD-regret softmax likelihood** (for tactical plays): solve each world (or reuse cached `fut.equals` equivalence classes from `DDSolver.solve_board_cards`) and weight by:
     $$P_{\text{DD}}(c_t \mid w_i) \propto \exp\!\left(-\beta \cdot \Delta_{\text{tricks}}(c_t, w_i)\right)$$
     where $\Delta_{\text{tricks}} \ge 0$ is the DD trick loss of $c_t$ compared to the optimal play in world $w_i$, with higher $\beta$ against strong opponents and lower $\beta$ (allowing falsecards) against deceptive lines.
3. **Resampling & Gibbs Rejuvenation**:
   - Track Effective Sample Size $\text{ESS} = \frac{(\sum_i \tilde{w}_i)^2}{\sum_i \tilde{w}_i^2}$. When $\text{ESS} < K / 2$, run systematic resampling followed by $R$ Metropolis-Hastings / Gibbs **2-card and 4-card cycle swaps** between hidden hands (preserving void constraints and trick counts) so all remaining particles stay diverse rather than collapsing to duplicates.
4. **Endgame Switch to Exact Enumeration**:
   - Compute exact count of valid card assignments respecting remaining lengths and observed voids (generalizing `hybrid-worker-core.js`'s exact-enumeration cutoff). When the count is $\le 500$, discard sampling and assign **exact posterior probabilities** over the complete state space.

### 1.2 Declarer Play: Full Weighted $\alpha\mu$ Search + `SuitC`

[`src/bid/sds.py`](../src/bid/sds.py) already implements an initial `PlaySearcher` (Algorithm 1–3 subset of Cazenave & Ventos's $\alpha\mu$ search). Turning it into a superhuman declarer engine requires five concrete upgrades:

1. **Weighted Outcome Vectors on Pareto Fronts**:
   Replace unweighted trick vectors in `OutcomeVector` with **probability-weighted score/trick distributions** derived directly from normalized SMC weights $\tilde{w}_i$. Maintain exact non-dominated Pareto fronts at `Max` and `Min` nodes:
   $$\text{Vector } A \succeq B \iff \forall i \in \{1..K\},\; U_i(A) \ge U_i(B)$$
   so moves that win on different subsets of worlds (the key to discovery and safety plays!) are never prematurely pruned by a scalar average.
2. **True Imperfect-Information Branching (Single Card Across Worlds)**:
   At `Max` nodes, declarer chooses **one card $c$ shared across all surviving worlds** up to commitment depth $M$ (extending iterative deepening $M = 1 \to 2 \to 3 \dots$). Wait for actual defensive responses at `Min` nodes: when opponent plays different cards in different worlds, partition the world set $W$ by opponent's observed card $c_{\text{opp}}$—**exposing real information gain** inside the search tree!
   - *Why this eliminates strategy fusion:* When a cash-the-Ace discovery play reveals a void in world subset $W_1$ vs. follow-suit in $W_2$, the recursive search splits into $W_1$ and $W_2$ on the *next* trick and solves each branch with the right finesse direction, proving the discovery play strictly dominates guessing blindly at trick 1.
3. **Single-Dummy Defense Model at `Min` Nodes (Defeating Phantom DD Fear)**:
   Pure $\alpha\mu$ assumes worst-case double-dummy defense in every world (`Min` picks the worst outcome separately per world), which sometimes causes an overly paranoid declarer to abandon legitimate lines because a defender could hypothetically make an unfindable x-ray shift. Fix this by bounding `Min` deviation:
   - Restrict `Min` branching in each world partition to cards whose `play_log_likelihood` / single-dummy partner-visible regret is within a plausible human/world-class envelope, or blend $0.85 \cdot \text{DD-Min} + 0.15 \cdot \text{Single-Dummy Expected Defense}$.
4. **Integration with [`src/bid/suitc.py`](../src/bid/suitc.py) (`SuitC`)**:
   - Before searching, query `SuitC` on the contract's key side-suit and trump-suit combinations using **SMC-inferred vacant-place parameters** (`-wv`, `-ev`) and entry counts (`-ls`, `-ln`).
   - Use `SuitC`'s exact single-dummy optimal plays (including IMP-weighted `P(tricks >= k)` safety-play thresholds) both as high-priority **move-ordering seeds** at depth 0 and as fast heuristics when time budgets tighten.
5. **High-Throughput `libdds` Leaf Engine**:
   - Batch leaf evaluations across surviving worlds via `libdds` `SolveAllBoards` (up to `MAXNOOFTABLES` deals in parallel C++ OpenMP threads) plus canonical **trick/card transposition tables** keyed by `(remaining_cards_bitmap, trick, leader, to_play)`.
   - Port the inner $\alpha\mu$ node loop and Pareto dominance checks from Python (`src/bid/sds.py`) to **C++ / Rust / Cython** so search hits 5–50× higher node throughput inside a 1–3 second per-board tournament budget.

### 1.3 Defense & Opening Leads: Signaling-Aware Coupled Search

Superhuman defense is much harder than declarer play because **two blind defenders must coordinate legally through the cards they play**. Method 1 handles this without learned weights through an explicit **Signaling-Aware Coupled Search**:

1. **Symmetrical Signal Reading + Signal Sending**:
   - Reading signals already lives inside the SMC Bayesian updater (§1.1).
   - For **sending signals**, compute equivalence sets from `DDSolver.solve_board_cards` (using `fut.equals[i]` and small-spot trick ties: e.g., cards within $\Delta_{\text{tricks}} = 0$ across $\ge 95\%$ of worlds). Among trick-equivalent defensive cards $c \in \mathcal{E}$ (such as $\diamondsuit 9$ vs. $\diamondsuit 2$ to signal encouragement/discouragement or count), choose $c$ maximizing **Expected Partner Mutual Information / Action Gain**:
     $$c^* = \arg\max_{c \in \mathcal{C}} \Big[ \mathbb{E}_W[U(c)] + \lambda_{\text{sig}} \cdot \mathbb{E}_{w \sim W}\big[ U_{\text{partner}}(w \mid c) - U_{\text{partner}}(w \mid \emptyset) \big] \Big]$$
     computed via a fast **2-ply coupled partner rollout**: simulate partner's belief state *from partner's private perspective* given partner sees our card $c$, and score partner's resulting decision on the next trick!
2. **Tempo-Aware Opening Leads**:
   - Opening lead uses $K \approx 128\text{–}256$ auction-conditioned SMC worlds from [`src/bid/auction_sampler.py`](../src/bid/auction_sampler.py).
   - Score every legal lead across worlds using `solve_board_cards`, apply **IMP/MP nonlinear payoff** (§1.4), and add a small **lead-uncertainty / signaling clarity bonus** so passive vs. active leads account for whether partner will read `4th-best` vs. `top-of-nothing` accurately.
3. **Falsecarding / Deception Guard (Bounded-Rational Declarer)**:
   - On defense against strong declarers, penalize deterministic "truth-telling" spots slightly when declarer (not partner!) needs the count/location to solve a two-way guess (`split-honors` or `restricted choice` positions).

### 1.4 Duplicate Scoring Utility & Adaptive Time Budget

At the root selector (`U`):
- **IMP scoring**: Evaluate **expected IMP delta** against a field baseline $S_{\text{par}}$ (approximated by the posterior mean/median contract score, e.g., $420$ or $400$), converting each world's integer bridge score gap into IMPs *inside* the world average rather than averaging raw scores:
  $$\text{Score}_{\text{IMP}}(c) = \sum_{i=1}^K \tilde{w}_i \cdot \text{IMP}\!\left(S(c, w_i) - S_{\text{baseline}}\right)$$
  Why? Going down 1 in a vulnerable `4S` to play an overtrick squeeze that risks a ruff costs $-520$ vs. $+30$ ($-11$ IMP risk for $+1$ IMP reward): computing `IMP(delta)` per world automatically selects **superhuman IMP safety plays** (`cashing Ace first`, avoiding risky overtricks).
- **Matchpoint (MP) scoring**: Evaluate $\sum_i \tilde{w}_i \cdot \mathbb{I}[\text{tricks}(c, w_i) \ge T_{\text{target}}]$ or continuous logistic rank around the posterior median trick count, naturally pivoting to aggressive overtrick plays at MPs.
- **Adaptive time allocation**: Spend $< 30\text{ ms}$ on forced plays / single equivalence classes, and allocate $1\text{–}3\text{ s}$ only to high-variance branching tricks (opening lead, first round of key suits, entry decisions, endgame squeeze points).

### 1.5 Engineering Roadmap Within `bid`

| Component | Existing Foundation | Required Upgrade | Zero-Training Effort |
| --- | --- | --- | --- |
| Belief tracking | `auction_sampler.py`, `belief_state.py`, `play_hybrid.py` | Persistent SMC + Gibbs swap + soft carding/DD-regret likelihood + endgame exact enum (`<=500`) | Medium |
| Declarer search | `sds.py` (`PlaySearcher`) | Weighted Pareto vectors, Min-node SD bound, `SuitC` ordering, C++/Cython inner loop | High |
| Defense & leads | `dds.py`, `play_hybrid.py` | Signal equivalence sets (`fut.equals`), 2-ply coupled partner belief inference, lead robustness | Medium |
| Parallel DDS | `dds.py` (`SolveBoardPBN`) | Multi-threaded `SolveAllBoards` batching + shared trick transposition table | Low–Medium |

---

## Method 2: Superhuman Bridge Play WITH LLM Training

**Core thesis:** Train an open-weights **reasoning LLM backbone** augmented with **deterministic state grounding**, an **auxiliary 52-card Bayesian belief head**, a **14-bin trick-distribution value head**, and **tool-calling hooks** (`SuitC`, batched DDS), optimized end-to-end via **verifiable Search-Distilled CoT SFT -> Asymmetric Duplicate Self-Play RL -> Search-Guided Expert Iteration**.

```mermaid
flowchart TD
    ST["Structured State Prompt (Deterministic Suit Counts, Played Bitmap, Alerts, Carding)"] --> LLM["Reasoning LLM Backbone (1.5B-8B) + LoRA / Full Weights"]
    LLM --> BH["52-Card Auxiliary Belief Head P(c in seat | h_t)"]
    LLM --> VH["14-Bin Declarer Trick-Distribution Value Head"]
    LLM --> ROUTER{"Entropy / Trick Margin Critical?"}
    ROUTER -->|"Low Uncertainty (System 1, <15 ms)"| PH["Legally Masked Policy Head"]
    ROUTER -->|"Critical Trick (System 2)"| COT["CoT Planning Trace + Optional Tool Calls"]
    COT --> TOOLS["Call SuitC / Sampled DDS / Bounded Alpha-Mu Guided by Policy+Value"]
    BH --> TOOLS
    TOOLS --> OUT["Chosen Card + Verifiable Strategic Explanation"]
```

### 2.1 Why Naive Pure-LLM Play Fails — and What LLM Training Uniquely Gains

Directly prompting or SFT-tuning a text LLM on BBO/Vugraph PBN logs fails immediately on two fronts:
1. **Arithmetic & card-tracking hallucination**: autoregressive token prediction drops 1–2 spots or miscounts trump losers in 10+ trick endgames.
2. **Data imitation ceiling**: even top human Vugraph experts make single-dummy slips under time pressure (~0.4–0.6 IMP/board error vs. theoretical single-dummy optimal). Cloning humans caps play at human-grandmaster level, not superhuman.

Properly engineered LLM training overcomes both bottlenecks **while unlocking capabilities pure C++ search cannot match cleanly**:
- **Unbounded convention & natural-language alert generalization** (directly reading arbitrary opponent alerts, Psyches, leads like `Rusinow`/`Journalist`/`Slawinski`, and unusual carding notes without hand-writing a parser for every new opponent agreement).
- **Abstract multi-trick strategic plan compression**: recognizing patterns (strip-and-endplay, Morton's Fork, trump coup, guard-squeeze, deceptive falsecards to steer declarer into a losing finesse) in **a single forward pass (`< 15 ms`)** rather than deep branching to trick 11.
- **Adaptive opponent exploitation**: conditioning play likelihood on observed opponent tendencies across the session (aggressive overcallers, passive defenders, predictable carders).

### 2.2 Architecture: Deterministic State Grounding + Multi-Head Reasoning LLM

Never ask the LLM to parse raw PBN play-by-play arithmetic from scratch. Borrow the strict semantic-token philosophy of [`src/bid/cot_tokenizer.py`](../src/bid/cot_tokenizer.py) and scale it to a 1.5B–8B decoder-only Transformer (evolving [`src/bid/cot_model.py`](../src/bid/cot_model.py)):

1. **Deterministic Computed State Header (Zero Counting Errors)**:
   Before every decision, Python/Rust injects exact computed facts into the structured prompt:
   - Exact cards held by actor (plus dummy if visible), **exact remaining cards per suit**, exact tricks won/lost (`tricks_ns`, `tricks_ew`, `needed`), remaining hidden card counts per invisible seat, and observed voids;
   - Contract, vulnerability, scoring mode (`IMP` or `MP`), natural-language/structured auction meanings & carding agreements;
   - Exact **legal-card mask** restricting all policy logits strictly to legal moves (`0` illegal plays possible).
2. **Multi-Task Output Heads (Attached to Last Hidden State $h_t$)**:
   - **Token LM / Reasoning Head**: Emits compact structured planning traces (`<think> ... </think> <play> card </play>`) and optional deterministic tool calls (`<call_suitc>`, `<call_dds_worlds>`) when System-2 verification is triggered.
   - **52-Card Auxiliary Belief Head**: Predicts logits over `[3 hidden seats]` (or `[4]` normalized with fixed visible seats) for every unplayed card $P(c \in s \mid h_t)$, plus hidden-seat HCP/distribution moments. This forces internal hidden representations to stay calibrated to Bayesian card locations!
   - **14-Bin Trick-Distribution Value Head**: Predicts $P(T_{\text{declarer}} = k \mid h_t)$ for $k \in \{0..13\}$, enabling instant expected IMP / MP calculation without rolling out every line to trick 13.
   - **Fast Policy Head**: Direct 52-card legal-masked logits over remaining cards for `< 15 ms` System-1 inference.
3. **Adaptive System-1 / System-2 Router**:
   - On routine tricks (e.g., following low, winning with forced touching honor, policy entropy $H(\pi) < \tau$ and value spread $< 0.05$ tricks), emit the Policy Head move immediately (`< 15 ms`).
   - On critical tricks (opening lead, trick 1 plan, entry/finesse/squeeze pivots, high entropy), allocate `<think>` tokens and optionally expand a lightweight **LLM-Guided $\alpha\mu$ / Rollout Search** using the LLM's Belief Head as the world prior and the Value Head / `libdds` at leaves.

### 2.3 Four-Stage Training Pipeline (No Imitation Ceiling)

All four stages extend the scaffolding already started in [`src/bid/cot_model.py`](../src/bid/cot_model.py) and [`src/bid/rl_finetune.py`](../src/bid/rl_finetune.py):

#### Stage 1: Grounded World-Model & Belief Pretraining
- **Corpus**: Millions of synthetic deals played across varied auctions (`TreeDSL`, `BEN`, `WBridge5`) + Vugraph deals, with randomized carding conventions (`Standard`, `UDCA`, `Lavinthal`, `MUD`, `4th-best`) explicitly described in the prompt header.
- **Objectives**:
  1. **Masked Hidden-Hand Belief Prediction** (Cross-Entropy on the 52-card Belief Head at every trick $t=1..52$);
  2. **Exact Next-Play & Outcome Prediction** (Next-card + 14-bin trick distribution from real play trajectories).
- **Result**: The backbone learns deep bridge card-reading, restricted choice, auction constraints, and carding conventions before touching RL.

#### Stage 2: Search-Distilled Verifiable CoT Supervised Fine-Tuning (Cold Start)
- Generate high-signal `<think>` traces using **Method 1's $\alpha\mu$ + `SuitC` + SMC oracle** on critical positions (including safety plays, discovery plays, endplays, signaling positions).
- **Strict Symbolic Verification Filter**: Discard any generated `<think>` trace where mentioned card counts, remaining suit lengths, keycard/HCP bounds, or trick counts contradict the deterministic state header, or where the final `<play>` disagrees with the verified $\alpha\mu$ action.
- Train SFT loss on verified traces + Belief/Value heads.

#### Stage 3: Duplicate-Table Self-Play RL (GRPO / PPO with Asymmetric Critic)
Notice why [`src/bid/rl_finetune.py`](../src/bid/rl_finetune.py)'s current single-table REINFORCE vs. DD must be upgraded for superhuman play:
- **Two-Table Duplicate Self-Play Reward (Zero Deal Variance)**:
  Play each deal at two tables with identical opening auctions (or randomized realistic auctions):
  - **Table 1**: $\text{Model}_t$ plays Declarer/NS against opponent pool EW;
  - **Table 2**: Opponent/anchor policy plays Declarer/NS against $\text{Model}_t$ EW (reusing the same cards).
  Optimize **paired duplicate IMPs** (for IMP training) or **paired Matchpoints** directly! Because deal luck cancels exactly between Table 1 and Table 2, policy gradients have dramatically lower variance than single-table vs. DDS (`rl_finetune.py` today).
- **Asymmetric Information-Set Critic**:
  - **Actor** sees *only* public information + own hand (+ dummy), exactly obeying Bridge legality.
  - **Value Critic** (used *only* for advantage baseline $\hat{A}_t$ during training, discarded at inference!) sees **all four hands**. This stabilizes long-horizon credit assignment (giving credit to a trick-2 duck or defensive signal that pays off at trick 11!) without leaking hidden information at play time.
- **Regularized Objective (Anti-Collusion & Belief Grounding)**:
  $$\mathcal{L}_{\text{RL}} = \mathcal{L}_{\text{GRPO/PPO}}(\text{DupIMP}) + \lambda_B \mathcal{L}_{\text{Belief-CE}} + \lambda_V \mathcal{L}_{\text{TrickDist}} - \beta_{\text{KL}} D_{\text{KL}}(\pi_\theta \parallel \pi_{\text{ref}})$$
  - Include **cross-play league training** (pairing NS with Method 1 bots, BEN, WBridge5, and older checkpoints under stated public carding agreements) and enforce a **public-agreement regularizer** so partners *cannot* invent illegal secret steganographic signaling codes outside declared agreements!

#### Stage 4: Search-Guided Expert Iteration (AlphaZero for Imperfect Information)
- At high-leverage training deals, use the RL model's **Belief Head** + **Policy Prior** to run **LLM-Guided $\alpha\mu$ / MCTS** backed by `libdds` at leaves.
- Feed search-improved policies and discovered multi-trick tactical lines back as fresh verifiable CoT + Policy distillation targets, iterating until self-play ELO plateaus above Method 1 and human world champions.

### 2.4 Critical Risks & Engineering Mitigations

| Risk in LLM Play | Failure Mode | Mitigation in Method 2 |
| --- | --- | --- |
| **Secret-code signaling collusion** | Two copies of the same RL model learn non-standard micro-spots ("odd=spades even=clubs") illegal in real bridge | Train with diverse league partners (Method 1 + fixed-carding clones) + KL penalty toward declared public carding policy + equivalence-class invariance augmentation |
| **Asymmetric critic leakage** | If Belief/Policy shares early weights with the 4-hand critic, private info leaks into actor | Separate Critic backbone completely (or feed 4-hand features only into a detached training-only critic network) |
| **Token/inference latency** | Full CoT generation on every trick takes seconds too long for tournament time | Default `< 15 ms` System-1 Policy Head; only trigger CoT/Search (`<think>`) when policy entropy or expected trick gap exceeds threshold |
| **Counting hallucination in CoT** | Model hallucinates an opponent void or miscounts trump losers mid-thought | Deterministic computed state header + strict verifier during SFT/RL rollout rejecting inconsistent intermediate assertions |

---

## Method 1 vs. Method 2 Comparison & Recommended Strategy

### Feature-by-Feature Comparison

| Dimension | Method 1: Non-LLM (SMC + $\alpha\mu$ + `SuitC` + Coupled Signaling) | Method 2: LLM-Trained (Grounded Reasoning LLM + Dual-Table RL + Search) |
| --- | --- | --- |
| **Declarer Play** | Near-exact theoretical single-dummy ceiling via weighted Pareto $\alpha\mu$ + `SuitC` + `libdds` | Superhuman intuition in System-1 (`<15 ms`), equal to Method 1 in Stage-4 Search |
| **Defense & Signaling** | Rigorous bounded-regret MI signaling over explicit declared conventions | Learns subtle defensive timing, deceptive plays, & unscripted signals organically (needs anti-collusion guard!) |
| **Unusual Auctions / Opponent Styles** | Limited by rule/belief models (`brill_jps_diff.tdsl`, heuristic likelihoods) | Excels at natural-language alerts, custom convention cards, and opponent adaptation |
| **Training Compute Cost** | **\$0 GPU training** (CPU/MPS tuning of small scalar hyperparameters only) | **High** (multi-GPU pretraining, SFT, duplicate RL, and DDS rollout generation) |
| **Inference Latency & Cost** | Predictable CPU/RAM (`20 ms – 2 s`/trick via C++ `libdds` + native $\alpha\mu$); runs cleanly in browser/WASM or local binary | Needs GPU (or heavy quantization) for System-2 CoT (`100 ms – 1.5 s`); `4–15 ms` on GPU for System-1 |
| **Explainability & Auditability** | 100% transparent: world weights, Pareto trick vectors, `SuitC` output, MI signal score | High readability via `<think>` traces, *provided* grounded & verified against state header |
| **Implementation Risk** | Low–Medium (well-understood bridge algorithms; C++/Rust speedup straightforward) | High (RL collusion, reward hacking, training pipeline complexity) |
| **Repo Readiness in `bid`** | **Immediate**: `dds.py`, `sds.py`, `suitc.py`, `auction_sampler.py`, `play_hybrid.py` already exist | **Partial**: `cot_tokenizer.py`, `cot_model.py`, `rl_finetune.py` exist at toy 5M scale |

### Recommended Strategy: Sequential Hybrid (Method 1 First $\rightarrow$ Method 2 On Top)

Attempting Method 2 before building Method 1 wastes compute trying to rediscover suit combinations, safety plays, and Bayesian belief updates via noisy RL gradients. The optimal path for `bid` is **sequentially compounding**:

1. **Phase A (Weeks 1–3) — Ship Method 1 Core**:
   - Upgrade `play_hybrid.py` + `auction_sampler.py` into a persistent **SMC + Gibbs-swap belief tracker** with exact endgame enumeration ($\le 500$ layouts).
   - Upgrade `sds.py` (`PlaySearcher`) + `suitc.py` into full **weighted Pareto $\alpha\mu$ search** (with Min-node SD bounds and `SolveAllBoards` C++/Cython acceleration).
   - Add **bounded-regret signaling + 2-ply coupled partner inference** using `fut.equals` equivalence classes.
   - *Payoff:* Immediately delivers a verifiable, superhuman-caliber, zero-training card-play engine usable live in [`src/bid/seat_api.py`](../src/bid/seat_api.py) (`--play superhuman`).
2. **Phase B (Weeks 4–8) — Distill & Surpass with Method 2**:
   - Use Phase A's engine to generate millions of **verified CoT traces, exact world beliefs, and duplicate-table RL anchors**.
   - Train a compact **1.5B–3B grounded multi-head Transformer** (Belief Head + Trick-Distribution Value Head + Legal Policy Head) so **System-1 plays at `< 15 ms`** while **System-2 combines LLM priors/plans with Phase A's $\alpha\mu$ + `libdds` verifier**.

---

## Superhuman Verification & Evaluation Protocol

Following the discipline of [`docs/EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md), never judge card play by total IMPs alone (which mixes bidding variance with play variance). Evaluate card play in **fixed-contract duplicate matches** on unseen frozen random seeds:

1. **Isolated Card-Play Duplicate Benchmark (Fixed Auctions)**:
   - Play **288+ unseen boards** where *both* tables receive the exact same contract & opening-auction history (generated from real `brill_jps_diff.tdsl` vs. `remote_brill` / `BEN` auctions), isolating **card-play IMP/board and MP%** across three separate slices:
     - **Opening Lead suite** (robot on lead, identical downstream play at both tables);
     - **Declarer Play suite** (robot declares, identical defenders at both tables);
     - **Defense suite** (robot defends as a pair, identical declarer at both tables).
2. **Targeted Grandmaster Tactical Test Suite** (Deterministic pass/fail puzzles):
   - **Safety plays & SuitC puzzles**: choosing 100%/95%-make safety lines in IMPs instead of greedy MP lines.
   - **Discovery & delayed finesse puzzles**: cashing side winners / ducking to count distribution before deciding which finesse or drop to take.
   - **Squeezes & endplays**: strip-and-throw-in, guard squeezes, Vienna coups under imperfect information.
   - **Defensive signaling & deception**: breaking `0`-regret spot ties strictly to signal attitude/count/suit preference for partner, and choosing deceptive falsecards *only* when partner cannot be misled.
3. **Target Bar for "Superhuman"**:
   - Beat naive PIMC (`play_hybrid.py`) by **$\ge +0.35$ IMP/board** in isolated card-play matches;
   - Achieve positive paired play IMPs against strong benchmarks (`remote_brill` play engine, `BEN` + BGADLL/DDS, and historical `WBridge5` / top Vugraph human play) with **$0$ illegal plays, $0$ collusion anomalies under cross-play, and $< 1.0\text{ s}$ median trick latency**.
