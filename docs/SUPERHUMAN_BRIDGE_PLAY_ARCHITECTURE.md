# Architecture Proposal: Building a Superhuman Full-Game Bridge Robot (Bidding + Card Play — Without LLM Training vs. With LLM Training)

This document proposes two complete, end-to-end architectures for a **superhuman contract bridge robot** covering the **entire game**—**bidding** (uncontested constructive, competitive, preemptive, balancing, doubles, and slam exploration) and **card play** (opening leads, declarer play, and defense)—grounded directly in the building blocks already implemented in this repository:

### Existing Building Blocks in `bid`
- **Bidding Engine & Optimization**:
  - Prefix-tree bidding system & GPU compiler: [`system/brill_jps_diff.tdsl`](../system/brill_jps_diff.tdsl), [`src/bid/tree_dsl.py`](../src/bid/tree_dsl.py) (`TreeDSL`), [`src/bid/tree_gpu.py`](../src/bid/tree_gpu.py) (`TensorTreeDecisionNet`)
  - Node-scoped GPU Joint Policy Search (single & coupled depth-2 partnership edits): [`research/tree_jps.py`](../research/tree_jps.py) (`run_tree_jps`, `analyze_tree_on_bundle`)
  - 4-seat sequential auction belief engine & contextual modules: [`src/bid/belief_state.py`](../src/bid/belief_state.py) (`AuctionBeliefState`), [`src/bid/belief_bidder.py`](../src/bid/belief_bidder.py) (`BeliefStateBidder`), [`src/bid/belief_modules.py`](../src/bid/belief_modules.py)
  - Online Bayesian auction rollout search: [`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py) (`BayesianSingleDummyBidder`), [`src/bid/conventions_fsm.py`](../src/bid/conventions_fsm.py), [`src/bid/protocol.py`](../src/bid/protocol.py) (`ProtocolOpType`)
- **Card-Play Engine & Exact Oracles**:
  - Double-dummy & per-card solver: [`src/bid/dds.py`](../src/bid/dds.py) (`DDSolver`, `solve_board_cards` with `fut.equals` touching-card expansion, `get_tricks`)
  - Single-dummy search & PIMC scoring: [`src/bid/sds.py`](../src/bid/sds.py) (`SDSScorer`, `PlaySearcher`, `SearchConfig`)
  - Likelihood-weighted PIMC play chooser: [`src/bid/play_hybrid.py`](../src/bid/play_hybrid.py) (`sample_worlds`, `auction_log_likelihood`, `play_log_likelihood`, `choose_lead`, `choose_card`)
  - Exact single-dummy suit-combination oracle: [`src/bid/suitc.py`](../src/bid/suitc.py) (`SuitC`)
  - Auction-meaning-conditioned deal sampler: [`src/bid/auction_sampler.py`](../src/bid/auction_sampler.py) (`sample_deals_from_auction`)
- **CoT / Neural / RL Infrastructure**:
  - Semantic-atom tokenizer, decoder-only CoT Transformer, constrained bidder, and RL self-play prototype: [`src/bid/cot_tokenizer.py`](../src/bid/cot_tokenizer.py), [`src/bid/cot_model.py`](../src/bid/cot_model.py), [`src/bid/cot_bidder.py`](../src/bid/cot_bidder.py), [`src/bid/rl_finetune.py`](../src/bid/rl_finetune.py)

As observed in [`docs/thoughts.md`](thoughts.md), both halves of Bridge are fundamentally unbounded:
> *"biding system policy selection is unbounded problem / card distribution feature is unbounded problem / can neural network landed on a super human one just by playing with itself / existing human designed opening bid is based on simulation, unlikely to change"*

Bidding and card play are not two separate games—they are **one continuous imperfect-information game**:
1. **Bidding's true objective is single-dummy card-play EV** (not double-dummy par!).
2. **Card play's starting belief state is the exact 4-seat posterior induced by the auction.**

Any robot that treats bidding and card play as disconnected silos leaks IMPs at both seams.

---

## Why Current Bidding + PIMC Robots Fall Short of Superhuman

### Bidding Ceilings
1. **Unbounded Auction Space & Long-Tail Competitive Sequences**: Even a 773-node / 2032-rule `TreeDSL` covers ~40% of live decisions before hitting deep round-3+ competitive fallback rules. Hard-coded rules struggle with high-level competitive decisions (4-level / 5-level sacrifices, penalty vs. takeout doubles, forcing passes, balancing after interference).
2. **Double-Dummy Valuation Bias in Bidding**: Evaluating bidding rollouts solely with double-dummy tricks (`DDS`) systematically overvalues fragile `3NT` contracts, thin slams requiring a two-way guess, and light doubles—often by $0.5\text{–}1.0$ tricks relative to realistic single-dummy play EV.
3. **Co-Adaptation & Disclosure Constraints**: Partnership bidding requires coordinated `(Opener, Responder)` meanings that remain **legally disclosable** (WBF / ACBL alert rules) while adapting to arbitrary opponent interference and systems.
4. **Slam & Hand-Evaluation Precision**: Judging working vs. wasted honors (e.g., $\spadesuit Kx$ in partner's shortness vs. $\heartsuit Kx$ in partner's suit), trump quality, and side-suit control chains goes far beyond static HCP thresholds.

### Card-Play Ceilings (and the Auction-to-Play Seam)
1. **Strategy Fusion**: Classic single-solve PIMC ([`src/bid/play_hybrid.py`](../src/bid/play_hybrid.py)) evaluates each candidate card $c$ as if the actor sees all four hands immediately *after* playing $c$, missing safety plays, discovery plays, and delayed finesses.
2. **Defensive Non-Locality & Signaling Blindness**: `SolveBoardPBN` assumes partner is double-dummy in every world, assigning zero value to attitude, count, suit-preference, or Smith-echo signals—and risking throwing away partner's crucial signal.
3. **Auction-to-Play Belief Handoff Loss & Belief Drift**: If the play engine uses rough heuristic auction likelihoods instead of the exact bidding engine's system/belief posterior—and re-samples independently instead of maintaining a rejuvenated Sequential Monte Carlo (SMC) particle filter—beliefs collapse by tricks 5–7.
4. **Endgame Sampling Variance**: Continuing to sample randomly when $\le 500$ hidden layouts remain adds avoidable variance where exact enumeration is exact.
5. **Objective Mismatch (IMP vs. Matchpoints)**: Averaging raw duplicate points ignores the steep IMP asymmetry between making game vs. going down 1 (which demands safety plays at IMPs) and the rank-threshold objective of Matchpoints (which demands overtrick hunting).

---

## Method 1: Superhuman Full-Game Bridge WITHOUT LLM Training

**Core thesis:** Unify **Prefix-Tree + GPU Tree-JPS Bidding** (`TreeDSL`, `BeliefStateBidder`, single-dummy `BayesianSingleDummyBidder`) with an **exact SMC Bayesian Belief Handoff**, **Weighted $\alpha\mu$ Imperfect-Information Declarer Search + `SuitC`**, and **Signaling-Aware Coupled Defense**. Zero LLM pretraining or large-model GPU cluster is required—only exact solvers (`libdds`, `SuitC`), GPU/CPU policy search on interpretable `.tdsl` rules, and game-theoretic search.

```mermaid
flowchart TD
    DEAL["Private Hand + Vuln + Auction History"] --> BS["Unified 4-Seat Bayesian Belief Engine (belief_state.py + TreeDSL / Opp Prior)"]
    BS --> PHASE{"Game Phase?"}

    PHASE -->|"Bidding"| TDSL["Prefix-Tree System (brill_jps_diff.tdsl) + Belief Modules (Slam / Comp Guards)"]
    TDSL --> AMP{"Ambiguous / High-Leverage Call?"}
    AMP -->|"Routine Constructive"| BCALL["Emit System Call + Exact Alert Meaning"]
    AMP -->|"Competitive / Slam / Double"| BSEARCH["Single-Dummy Bayesian Auction Search (SMC Worlds + Rollouts + Opp Best-Response)"]
    BSEARCH --> SDVAL["Single-Dummy Play EV (SuitC + Fast Alpha-Mu / SD Calibration)"]
    SDVAL --> BCALL

    PHASE -->|"Card Play"| SMC["SMC Belief Tracker (Exact Auction Posterior + Gibbs Card-Swap + Endgame Enum <= 500)"]
    BS --> SMC
    SMC --> ROLE{"Play Role?"}
    ROLE -->|"Opening Lead"| OL["Auction-Sampled Lead Search + Robustness Regularizer"]
    ROLE -->|"Declarer"| SU["SuitC Oracle (Vacancy & Entries) -> Move Ordering"]
    SU --> AM["Weighted Alpha-Mu Search (Iterative Commitment Depth M, Vector Dominance)"]
    SMC --> AM
    ROLE -->|"Defender"| COUP["2-Ply Coupled Defense + Partner Belief Inference"]
    COUP --> SIG["Bounded-Regret Signaling Bonus I(w; c | partner)"]
    SMC --> SIG

    OL --> UTIL["IMP / MP Utility Selector"]
    AM --> UTIL
    SIG --> UTIL
    UTIL --> PCARD["Selected Card + Verified Audit Trace"]
```

### 1.1 Bidding Engine (Without LLM Training)

Method 1 achieves superhuman bidding with 100% legal explainability by layering four complementary non-LLM subsystems:

1. **Human-Grounded, Machine-Optimized Prefix-Tree System (`TreeDSL` + GPU `Tree-JPS`)**:
   - Keep proven opening/constructive conventions (as noted in [`docs/thoughts.md`](thoughts.md), human opening structures are already heavily simulation-tested and cleanly disclosable) in [`system/brill_jps_diff.tdsl`](../system/brill_jps_diff.tdsl), compiled bit-for-bit to GPU via [`src/bid/tree_gpu.py`](../src/bid/tree_gpu.py) (`TensorTreeDecisionNet`).
   - Run **offline GPU Tree-JPS** ([`research/tree_jps.py`](../research/tree_jps.py)) across large deal bundles:
     - **Single-rule threshold & call search** inside each auction node (zero cross-branch side effects because transitions are strictly prefix-scoped);
     - **Coupled depth-2 `(Opener, Responder)` joint search** with Empirical Bayes shrinkage to optimize coordinated partnership boundaries (e.g., invite vs. game thresholds, Jacoby/Stayman/competitive raises);
     - **VOI-guided protocol synthesis** ([`src/bid/protocol.py`](../src/bid/protocol.py)) to discover high-value convention gadgets (e.g., specialized splinter/cuebid/competitive relay responses) where entropy over partner's hand has the highest Value of Information.
2. **Invariant Contextual Belief Modules (`BeliefStateBidder` + `belief_modules.py`)**:
   - Layer [`src/bid/belief_bidder.py`](../src/bid/belief_bidder.py) and [`src/bid/belief_modules.py`](../src/bid/belief_modules.py) on top of `TreeDSL` to enforce structural bridge invariants across arbitrary unseen auctions:
     - Slam corridors with strict keycard floors (3+ keycards before 5-level probes) and cheapest control cuebids;
     - Forcing-pass detection and competitive Law-of-Total-Tricks fit guards;
     - Working-honor hand re-evaluation (devaluing scattered honors in opponent suits, upgrading trump honors and shortness in partner's fit).
3. **Online Single-Dummy Bayesian Auction Search (`BayesianSingleDummyBidder` Upgraded)**:
   - On high-leverage / ambiguous calls (3- to 5-level competitive decisions, close game/slam tries, balancing, penalty vs. takeout doubles), trigger online simulation extending [`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py):
     - Generate top-$K$ legal candidate calls from `TreeDSL.actions()` + `BeliefStateBidder` + forced tactical probes (`X`, `PASS`, cheapest raise/sacrifice).
     - Draw $N \approx 64\text{–}128$ posterior worlds consistent with **both** our exact `TreeDSL` rules and an adaptive opponent bidding prior (using MCMC/Gibbs card-swaps so tight competitive constraints don't starve rejection sampling).
     - Roll out the remaining auction per `(candidate, world)` using batched `TensorTreeDecisionNet` / opponent policy.
     - **Close the DD-vs-SD gap**: Score terminal contracts with **single-dummy expected IMPs/MPs** (combining `libdds` with `SDSScorer` / `SuitC` single-dummy adjustments or fast depth-1 play rollouts rather than raw double-dummy par!).
4. **Competitive Best-Response / Double Guard**:
   - Before choosing a high-level sacrifice (e.g., `4S` over `4H`, `5m` over `4M`) or penalty `X`, evaluate the opponent's best response across the posterior world set (`X` vs. bidding on vs. `PASS`) so the bidder does not assume passive opponents.

### 1.2 Seamless Auction-to-Play SMC Belief Tracker

At the instant the auction ends (`3` consecutive passes), **do not discard the auction engine's beliefs**. Hand the exact weighted world particles directly from §1.1 into a persistent **Sequential Monte Carlo (SMC) particle filter** for card play:

1. **Exact Auction Posterior Initialization (`t = 0`)**:
   - Each particle $w_i$ already satisfies the exact `TreeDSL` / `AuctionBeliefState` rule meanings of our side and the opponent policy prior from [`src/bid/auction_sampler.py`](../src/bid/auction_sampler.py) + [`src/bid/belief_state.py`](../src/bid/belief_state.py).
2. **Per-Trick Policy-Conditioned Bayes Update**:
   Whenever hidden seat $p$ plays card $c_t$ at step $t$, update particle weights via:
   $$w_i^{(t)} \propto w_i^{(t-1)} \cdot P_{\text{policy}}\!\left(c_t \mid \text{obs}_p(w_i), h_t, \text{agreements}\right)$$
   combining three non-LLM domain likelihoods:
   - **Opening-lead table likelihood**: 4th-best, MUD, 3rd/5th, top of touching honors, singleton leads vs. trumps, leading partner's bid suit;
   - **Declared carding agreement likelihood**: Standard vs. UDCA attitude, present count on declarer's suit, suit preference on ruffs/discards, Smith echo;
   - **DD-regret softmax likelihood**: reuse `DDSolver.solve_board_cards` (with `fut.equals` expansion) and score:
     $$P_{\text{DD}}(c_t \mid w_i) \propto \exp\!\left(-\beta \cdot \Delta_{\text{tricks}}(c_t, w_i)\right)$$
     where $\Delta_{\text{tricks}} \ge 0$ is the DD trick loss of $c_t$ in world $w_i$ ($\beta$ tuned lower on potential falsecard spots).
3. **ESS Resampling & Gibbs Card-Swap Rejuvenation**:
   - Monitor $\text{ESS} = \frac{(\sum_i \tilde{w}_i)^2}{\sum_i \tilde{w}_i^2}$. When $\text{ESS} < K / 2$, resample and run $R$ Metropolis-Hastings **2-card / 4-card cycle swaps** between hidden hands (preserving voids, suit lengths, and played tricks) so particles never collapse to duplicates by trick 7.
4. **Endgame Exact World Enumeration**:
   - When the exact number of hidden assignments consistent with observed voids and card counts drops to $\le 500$ (typically tricks 8–10), switch from SMC sampling to **100% exact enumeration** with exact Bayesian posterior weights.

### 1.3 Declarer Play: Weighted $\alpha\mu$ Search + `SuitC`

Upgrade [`src/bid/sds.py`](../src/bid/sds.py) (`PlaySearcher`) into a full **Weighted $\alpha\mu$ (Alpha-Mu) Imperfect-Information Search**:

1. **Weighted Pareto-Front Outcome Vectors**:
   Propagate probability-weighted outcome vectors across the $K$ surviving worlds rather than scalar averages, pruning strictly dominated vectors:
   $$\text{Vector } A \succeq B \iff \forall i \in \{1..K\},\; U_i(A) \ge U_i(B)$$
2. **True Imperfect-Information Branching (Eliminating Strategy Fusion)**:
   At `Max` nodes (declarer + dummy), commit to **one single card $c$ across all surviving worlds** up to iterative commitment depth $M = 1, 2, 3, \dots$. At `Min` nodes, partition surviving worlds by the defender's observed card $c_{\text{opp}}$—revealing actual information gain (voids, high/low spots) inside the search tree so discovery plays, ducks, and safety plays emerge directly from math.
3. **Single-Dummy Defense Bound at `Min` Nodes**:
   Pure $\alpha\mu$ lets `Min` pick worst-case double-dummy defense per world, sometimes inducing "phantom DD fear" (abandoning good lines against unfindable x-ray shifts). Constrain `Min` moves per partition to plausible single-dummy defensive candidates (via `play_log_likelihood` / partner-visible regret) or blend $0.85 \cdot \text{DD-Min} + 0.15 \cdot \text{Single-Dummy Expected Defense}$.
4. **`SuitC` Micro-Oracle Integration** ([`src/bid/suitc.py`](../src/bid/suitc.py)):
   Feed SMC-inferred vacant-place counts (`-wv`, `-ev`) and entry limits (`-ls`, `-ln`) into `SuitC` on critical trump and side-suit combinations to seed move ordering and guarantee exact safety plays (`N<k>`) even at shallow commitment depth $M=2$.
5. **High-Throughput `libdds` Leaf Engine**:
   Batch leaves via multi-threaded `libdds` `SolveAllBoards` + `solve_board_cards` (`fut.equals` expanded) with canonical transposition tables keyed by `(remaining_cards_bitmap, trick, leader, to_play)`, porting the inner $\alpha\mu$ loop from Python to C++ / Rust / Cython.

### 1.4 Defense & Opening Leads: Signaling-Aware Coupled Search

1. **Bounded-Regret Mutual-Information Signaling**:
   Among cards in the same DD equivalence class (via `fut.equals` or within $\epsilon$ expected utility), choose the card $c$ maximizing expected partner decision gain:
   $$c^* = \arg\max_{c \in \mathcal{C}} \Big[ \mathbb{E}_W[U(c)] + \lambda_{\text{sig}} \cdot \mathbb{E}_{w \sim W}\big[ U_{\text{partner}}(w \mid c) - U_{\text{partner}}(w \mid \emptyset) \big] \Big]$$
   estimated via a **2-ply coupled partner rollout**: simulate partner's belief state *from partner's private perspective* given partner observes $c$, and score partner's resulting switch/continuation on trick $t+1$.
2. **Auction-Conditioned Opening Leads**:
   Evaluate all legal leads across $K \approx 128\text{–}256$ auction-posterior SMC worlds using `solve_board_cards`, transformed into IMP/MP utility with a small robustness penalty on speculative underleads of Aces/Kings in suit contracts unless the expected gain clears a safety threshold.
3. **Controlled Falsecarding**:
   Suppress truth-telling spot selection when partner's hand/defense is already clear and declarer is the player facing a guess (e.g., restricted-choice or two-way finesse positions).

### 1.5 Exact IMP / Matchpoint Utility & Time Allocation

Convert contract scores to **tournament utility inside each world** before averaging:
- **IMPs**:
  $$\text{Score}_{\text{IMP}}(c) = \sum_{i=1}^K \tilde{w}_i \cdot \text{IMP}\!\left(S(c, w_i) - S_{\text{baseline}}(w_i)\right)$$
  Automatically induces safety plays in vulnerable games/slams (avoiding $-11$ IMP risk for $+1$ IMP overtrick) and accurate competitive sacrifices in bidding.
- **Matchpoints**: Optimize $\sum_i \tilde{w}_i \cdot \mathbb{I}[S(c, w_i) \ge S_{\text{field}}(w_i)]$ (or smooth logistic rank), naturally shifting both bidding (preferring `NT`/majors over minors) and play (hunting overtricks).
- **Adaptive Compute Budget**: $< 20\text{ ms}$ on routine constructive bids and forced/singleton plays; $0.5\text{–}3.0\text{ s}$ on high-leverage competitive bids, slam decisions, opening leads, trick-1 plans, and endgame squeezes.

### 1.6 Concrete Module Roadmap in `bid` (Method 1)

| Subsystem | Existing Foundation in `bid` | Required Upgrade | Training Compute |
| --- | --- | --- | --- |
| Bidding System & Offline Search | `brill_jps_diff.tdsl`, `tree_dsl.py`, `tree_gpu.py`, `research/tree_jps.py`, `protocol.py` | Expand round-3+ contested subtrees; multi-round coupled Tree-JPS + VOI gadget synthesis | GPU simulation only (no LLM) |
| Online Bidding Search | `belief_bidder.py`, `belief_modules.py`, `bayesian_search.py` | SMC/Gibbs world sampler, single-dummy play leaf EV, competitive opp best-response guard | None |
| Shared SMC Belief Tracker | `auction_sampler.py`, `belief_state.py`, `play_hybrid.py` | Persistent particle filter across auction $\to$ play, Gibbs swaps, DD-regret + carding likelihood, exact enum ($\le 500$) | None |
| Declarer & Defense Play | `sds.py` (`PlaySearcher`), `suitc.py`, `dds.py` | Weighted Pareto $\alpha\mu$ in C++/Cython, Min-node SD bound, `SolveAllBoards`, 2-ply coupled signaling | None |

---

## Method 2: Superhuman Full-Game Bridge WITH LLM Training

**Core thesis:** Train a **single unified, grounded Reasoning LLM** across the **full 90-action Bridge game** (`38` calls during bidding + `52` cards during play), equipped with a **deterministic code-computed state header**, a **continuous 52-card Auxiliary Belief Head**, an **explicit `<alert>` disclosure stream**, and a **Value / Trick-Distribution Head**, optimized via **World-Model Pretraining $\to$ Search-Distilled CoT SFT $\to$ Full-Board Two-Table Duplicate Self-Play RL $\to$ Search-Guided Expert Iteration**.

```mermaid
flowchart TD
    PROMPT["Deterministic State Header (HCP, LTC, Suit Counts, Played Bitmap, Convention Card, Legal Mask)"] --> LLM["Unified Reasoning LLM Backbone (1.5B-8B)"]
    LLM --> BH["Continuous 52-Card Belief Head P(c in seat | h_t) Across Auction + Play"]
    LLM --> VH["Value Head (Auction SD-IMP EV / 14-Bin Declarer Trick Distribution)"]
    LLM --> ROUTER{"Decision Entropy / Leverage Critical?"}

    ROUTER -->|"Routine Bid or Play (System 1, <15 ms)"| PH["Masked Policy Head (38 Calls or 52 Cards) + Alert Tag"]
    ROUTER -->|"Critical Bid or Play (System 2)"| COT["CoT Planning Trace + Explicit Alert Meaning + Optional Tool Calls"]

    COT --> TOOLS{"Phase Verifier / Search"}
    TOOLS -->|"Bidding"| BTOOL["LLM-Guided Bayesian Auction Rollouts (Sampled from Belief Head + Value Head)"]
    TOOLS -->|"Card Play"| PTOOL["SuitC / Sampled DDS / LLM-Guided Alpha-Mu (Sampled from Belief Head)"]
    BH --> TOOLS
    BTOOL --> OUT["Legal Call + Alert or Legal Card + Verified Reasoning"]
    PTOOL --> OUT
    PH --> OUT
```

### 2.1 Why Naive LLM Training Fails — and What Full-Game LLM Training Uniquely Unlocks

Naive text-only SFT on raw human BBO/Vugraph PBN files fails in both phases:
1. **In Bidding**: Human logs mix incompatible systems (SAYC, 2/1, Precision, Acol, Polish Club) with missing alerts and human competitive errors; ungrounded LLMs hallucinate HCP/keycards and leak illegal bids.
2. **In Card Play**: Autoregressive text models drop spot cards over 52-card histories and fail exact endgame squeeze/combination math.

A **Grounded Multi-Head Reasoning LLM trained via Verifiable Self-Play RL** solves every one of those defects while unlocking capabilities pure symbolic search cannot easily replicate:
- **End-to-End Unified Credit Assignment (Bidding $\leftrightarrow$ Play)**: A single backbone learns *directly* which hands actually make `3NT` or `6S` single-dummy (closing bidding's DD-vs-SD valuation gap automatically!) and uses every nuance of the auction (hesitations of sequence, unusual jumps, opponent convention-card prompts, natural-language alerts) to guide card play without brittle hand-coded parsers.
- **Unbounded Hand-Evaluation & Strategic Abstraction**: Directly solves both unbounded problems in [`docs/thoughts.md`](thoughts.md)—compressing subtle working-honor upgrades, competitive judgment, strip-and-endplays, squeezes, and deceptive defense into fast System-1 intuition (`< 15 ms`) and compact System-2 `<think>` plans.
- **Zero-Shot Convention-Card Adaptation**: Conditioning on a structured or natural-language convention card (e.g., `2/1 GF + Flannery + UDCA` or opponent `Precision + Rusinow leads`) lets one model play and defend cleanly against unfamiliar systems.

### 2.2 Architecture: Deterministic Grounding + Unified 90-Action Multi-Head Backbone

Evolving [`src/bid/cot_tokenizer.py`](../src/bid/cot_tokenizer.py), [`src/bid/cot_model.py`](../src/bid/cot_model.py), and [`src/bid/cot_bidder.py`](../src/bid/cot_bidder.py) from a 5M bidding prototype to a **1.5B–8B full-game backbone**:

1. **Deterministic Code-Computed State Header (Zero Arithmetic / Counting Errors)**:
   Never ask the Transformer to manually sum HCP or count 38 played cards from raw logs. Inject exact code-verified fields before every turn:
   - **Bidding Header**: Own hand (suit-sorted), exact `hcp`, `controls`, `losing_trick_count`, `suit_lens`, vulnerability, scoring (`IMP`/`MP`), declared system card & partner/opponent alerts, `AuctionBeliefState` summary, and **38-call legality mask**.
   - **Card-Play Header**: Own hand (+ dummy if visible), exact remaining suit counts, tricks won/lost, contract/doubled/declarer, observed voids, full auction + alert meanings, trick history, declared carding agreements, and **52-card legality mask**.
2. **Unified Multi-Head Outputs (on Final Hidden State $h_t$)**:
   - **Reasoning & Alert LM Head**: Emits `<think>...</think>` planning traces, explicit `<alert>...</alert>` disclosures on artificial/conventional bids, and optional symbolic tool calls (`<call_suitc>`, `<call_dds_sample>`, `<call_rollout>`).
   - **Continuous 52-Card Belief Head**: Predicts $P(\text{card } c \in \text{seat } s \mid h_t)$ at **every single bidding call and every single played card** ($t = 1 \dots L_{\text{auction}} + 52$), keeping the model's latent state continuously calibrated to exact Bayesian card locations.
   - **Unified Legally Masked Policy Head**: `38` call logits (during bidding) + `52` card logits (during play), hard-masked to legal moves so illegal bids/cards are structurally impossible (`0%` illegal rate).
   - **Dual-Phase Value Head**: Predicts expected single-dummy IMP/MP value during bidding and a **14-bin declarer trick distribution** $P(T_{\text{declarer}} = k \mid h_t)$ during play.
3. **Adaptive System-1 / System-2 Routing**:
   - Routine openings, forced responses, singletons, and clear low-entropy spots execute directly from the Policy Head in **`< 15 ms` (0 reasoning tokens)**.
   - High-entropy / high-leverage decisions (competitive 3–5 level bids, slam probes, opening leads, trick-1 plans, endgame pivots) trigger System-2 `<think>` generation plus optional search verification.

### 2.3 Four-Stage Full-Game Training Pipeline

#### Stage 1: Full-Board World-Model & Continuous Belief Pretraining
- **Corpus**: Millions of complete `(Convention Card + Auction + Alerts + 52-Card Play)` trajectories synthesized from diverse bidding systems (`TreeDSL`, `BEN`, `WBridge5`, Precision/Blue Club) + Vugraph records, with varied carding agreements explicitly placed in the header.
- **Objectives**:
  1. Continuous **52-card masked belief cross-entropy** at every call and card;
  2. Next-call / next-card imitation + final single-dummy trick-distribution prediction.

#### Stage 2: Search-Distilled Verifiable CoT SFT (Bidding + Play Cold Start)
- Generate compact, verifiable `<think>` traces from **Method 1's full-game oracle**:
  - **Bidding traces**: HCP/LTC/keycard counts, fit estimation, competitive/slam rollout EVs from `TreeDSL` + `BeliefStateBidder` + `BayesianSingleDummyBidder`;
  - **Card-play traces**: loser/winner counts, `SuitC` safety-play logic, SMC inferences, defensive signal choices, and $\alpha\mu$ Pareto outcomes.
- **Symbolic Verifier Filter**: Reject any trace whose stated HCP, suit lengths, voids, keycards, or remaining card counts disagree with the deterministic state header, or whose final action disagrees with the Method-1 verified move.

#### Stage 3: Full-Board Duplicate Self-Play RL (GRPO / PPO + Asymmetric 4-Hand Critic)
Upgrading [`src/bid/rl_finetune.py`](../src/bid/rl_finetune.py) from single-table REINFORCE vs. DDS to a true superhuman RL loop:
- **Mixed Episode Curriculum (Duplicate Two-Table Rewards)**:
  Play every training deal across **two duplicate tables** (canceling deal luck completely!) across three complementary episode types:
  1. **Full-Board Episodes (Bidding + Card Play)** — rewards true end-to-end IMP/MP synergy (bidding contracts the model can actually make, and defending contracts the opponents overbid);
  2. **Factored Bidding-Only Episodes** — fixed strong play engine / single-dummy evaluator at both tables, isolating clean bidding credit assignment;
  3. **Factored Card-Play-Only Episodes** — identical auction & contract at both tables, isolating clean opening-lead, declarer, and defensive credit assignment.
- **Asymmetric Information-Set Critic**:
  - The **Actor** sees strictly legal partial information (own hand + dummy + public history).
  - A **detached 4-Hand Value Critic** (used *only* during training to compute low-variance advantages $\hat{A}_t$, discarded at inference) sees all 52 cards, giving crisp credit to early bids, trick-2 discovery plays, and defensive signals whose payoff arrives 10 tricks later.
- **Composite Verifiable Objective**:
  $$\mathcal{L}_{\text{RL}} = \mathcal{L}_{\text{GRPO/PPO}}(\text{DupIMP/MP}) + \lambda_B \mathcal{L}_{\text{Belief-CE}} + \lambda_V \mathcal{L}_{\text{TrickDist}} - \beta_{\text{KL}} D_{\text{KL}}(\pi_\theta \parallel \pi_{\text{sys}})$$

#### Answering `docs/thoughts.md`: Two Modes of Self-Play Bidding RL
[`docs/thoughts.md`](thoughts.md) asks: *"can neural network landed on a super human one just by playing with itself?"* The answer splits into two distinct regimes that must be designed intentionally:

1. **Mode A — Legally Disclosable, Human-Compatible Superhuman Bidding (Recommended for Real Play)**:
   - Anchor opening & conventional nodes with a **KL penalty to the declared system (`brill_jps_diff.tdsl` / convention card)** and train with **cross-play league partners** (fixed `TreeDSL`/`BeliefState` partners + diverse historical snapshots).
   - **Result**: The RL LLM cannot invent secret undocumented codes; instead it achieves superhuman strength through **superior hand evaluation, competitive judgment, slam decision-making, tactical doubles, and auction-conditioned card play**—while remaining 100% legal, alertable, and playable with or against humans!
2. **Mode B — Unconstrained "Machine-Protocol" Self-Play (Pure Research Ceiling)**:
   - Drop the convention-card KL anchor and allow symmetric self-play pairs to co-adapt freely from scratch (subject only to Bridge legality).
   - **Result**: Self-play *will* surpass human opening structures (as seen in machine-discovered strong-pass / relay / information-theoretic bidding protocols), **but** produces opaque machine encodings that require automated post-hoc rule extraction / disclosure translation before legal human tournament play.

#### Stage 4: Full-Game Search-Guided Expert Iteration
- **Bidding**: At high-leverage calls, sample worlds from the LLM's **Belief Head**, roll out top-$K$ candidate bids using the fast System-1 Policy Head + opponent model, and score leaves with the LLM's **Single-Dummy Value Head**.
- **Card Play**: At high-leverage tricks, sample worlds from the LLM's **Belief Head** and run **LLM-Guided $\alpha\mu$ Search** backed by `libdds` at leaves.
- Distill both search-improved policies and reasoning traces back into the LLM weights for iterative self-improvement.

### 2.4 Key Risks & Mitigations (Full-Game LLM)

| Risk | Failure Mode | Concrete Mitigation |
| --- | --- | --- |
| **Undisclosed bidding / signaling collusion** | Self-play partners evolve private encrypted bids or micro-spot codes illegal in real Bridge | Cross-play league with fixed partners (`TreeDSL` / Method 1), KL anchor on declared conventions, public `<alert>` supervision, and equivalence-class card invariance |
| **Actor-Critic information leakage** | 4-hand critic leaks hidden cards into actor representations if weights are shared | Strictly separate/detached critic network during training; discard critic at inference |
| **Bidding-play credit assignment noise** | A terrible play ruins a great bid (or vice versa), muddying full-board RL gradients | Mix full-board duplicate episodes with factored bidding-only and fixed-contract play-only duplicate episodes |
| **Inference latency** | Generating long CoT tokens on every bid and card is too slow for real-time play | Default `< 15 ms` System-1 Policy Head; invoke System-2 CoT + Search only on high-entropy critical decisions (~8–12 turns per entire board) |
| **Arithmetic / card-counting drift** | Model miscounts HCP, keycards, or remaining trumps mid-CoT | Deterministic code-computed state header + symbolic verifier filtering during SFT/RL |

---

## Method 1 vs. Method 2 Comparison & Recommended Strategy

### Full-Game Comparison Matrix

| Dimension | Method 1: Without LLM Training (`TreeDSL` + `Tree-JPS` + `BayesianSearch` + SMC + $\alpha\mu$ + `SuitC`) | Method 2: With LLM Training (Grounded Multi-Head Reasoning LLM + Full-Board Duplicate RL + Search) |
| --- | --- | --- |
| **Constructive & Slam Bidding** | Exact, 100% alertable via `TreeDSL` + `BeliefState` slam corridors + `Tree-JPS` | Learns nuanced hand-evaluation upgrades & slam judgment; needs KL/cross-play anchor to keep alerts honest |
| **Competitive & High-Level Bidding** | Strong via single-dummy `BayesianSingleDummyBidder` rollouts + best-response double guard; relies on explicit opp priors | Major strength: unbounded competitive judgment & opponent style/alert adaptation directly from full auction context |
| **Declarer Play** | Near-exact theoretical single-dummy ceiling via weighted Pareto $\alpha\mu$ + `SuitC` + `libdds` | Superhuman System-1 intuition (`< 15 ms`), matching/exceeding Method 1 when paired with Stage-4 search |
| **Defense & Signaling** | Rigorous bounded-regret MI signaling over explicit declared carding conventions | Organic defensive timing & deception; requires cross-play + carding regularization to prevent secret codes |
| **Unfamiliar Systems / Alerts** | Requires adding system priors / parser rules per convention | Reads natural-language convention cards & opponent alerts natively in context |
| **Training Compute Cost** | **\$0 LLM training** (local GPU/MPS used only for fast `Tree-JPS` rule search) | **High** (multi-GPU pretraining, CoT SFT, duplicate RL, and search distillation) |
| **Inference Cost & Deployment** | Runs cleanly on local CPU/laptop or browser WASM (`20 ms – 2 s` on critical turns) | Needs GPU (or aggressive quantization) for System-2 CoT; `< 15 ms` GPU System-1 |
| **Explainability & Legal Alerts** | 100% deterministic, auditable rule/Pareto/MI traces | Rich natural-language `<think>` + `<alert>` traces (grounded by deterministic state header) |
| **Readiness in `bid`** | **High / Immediate**: core modules (`tree_dsl`, `tree_gpu`, `tree_jps`, `belief_bidder`, `bayesian_search`, `dds`, `sds`, `suitc`, `play_hybrid`) already live | **Early Prototype**: `cot_tokenizer`, `cot_model`, `cot_bidder`, `rl_finetune` exist at 5M bidding-only scale |

### Recommended Path: Build Method 1 First $\rightarrow$ Distill & Compound with Method 2

Jumping straight to Method 2 before finishing Method 1 wastes enormous RL compute trying to rediscover basic bidding structure, suit combinations, and exact Bayesian card counting from noisy gradients. The highest-leverage path for `bid` is a **two-phase sequential hybrid**:

1. **Phase A — Complete Method 1 (Full-Game Zero-LLM Superhuman Engine)**:
   - **Bidding**: Continue migrating round-3+ contested subtrees into [`system/brill_jps_diff.tdsl`](../system/brill_jps_diff.tdsl), optimize partnership nodes with [`research/tree_jps.py`](../research/tree_jps.py), and upgrade [`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py) to score rollouts with single-dummy play EV + competitive double best-response checks.
   - **Play**: Upgrade [`src/bid/play_hybrid.py`](../src/bid/play_hybrid.py) + [`src/bid/auction_sampler.py`](../src/bid/auction_sampler.py) into a persistent auction-to-play **SMC + Gibbs-swap belief tracker** with exact endgame enumeration ($\le 500$); upgrade [`src/bid/sds.py`](../src/bid/sds.py) + [`src/bid/suitc.py`](../src/bid/suitc.py) into **weighted Pareto $\alpha\mu$** (C++/Cython + `SolveAllBoards`) plus **2-ply coupled MI signaling**.
   - **Immediate Payoff**: Ships a deterministic, auditable, zero-LLM superhuman bidding + play engine in [`src/bid/seat_api.py`](../src/bid/seat_api.py) (`--bayes --play superhuman`) AND serves as the exact teacher/verifier for Phase B.
2. **Phase B — Train Method 2 on Top of Method 1**:
   - Use Phase A's full-game engine to generate millions of verified full-board `(Auction + Alerts + Play)` traces, exact 52-card belief targets, and RL league anchors.
   - Train a compact **1.5B–3B grounded multi-head Reasoning LLM** (Belief Head + Trick/IMP Value Head + 90-action Masked Policy Head), unlocking `< 15 ms` System-1 full-game play, natural-language alert comprehension, and **Stage-4 LLM-Guided Bayesian Bidding + $\alpha\mu$ Play Search**.

---

## Full-Game Superhuman Evaluation & Verification Protocol

Following the frozen-seed discipline of [`docs/EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md), evaluate both full-game strength and isolated phase attribution on **unseen duplicate seeds** (288+ boards per gate, reporting paired IMP/board, bootstrap SE, and $t$-statistic):

1. **Full-Board Duplicate Team Matches** (Bidding + Opening Lead + Declarer + Defense end-to-end):
   - Paired matches vs. `remote_brill`, `BEN` (+ BGADLL/DDS), `WBridge5` / strong robot baselines, and historical Vugraph expert results.
2. **Four Isolated Attribution Slices** (preventing bidding gains from hiding play leaks, or vice versa):
   - **Bidding Slice**: Duplicate match scored with *both* exact DDS and a fixed single-dummy play engine (verifying bidding gains translate to real single-dummy play, not DD illusions!).
   - **Opening Lead Slice**: Fixed identical auction/contract and fixed downstream play at both tables; robot on lead only.
   - **Declarer Play Slice**: Fixed identical auction/contract and fixed defense at both tables; robot declares only.
   - **Defense Slice**: Fixed identical auction/contract and fixed declarer at both tables; robot defends as a pair.
3. **Targeted Diagnostic & Compliance Suites**:
   - **Bidding diagnostics**: Uncontested slam corridors (3-keycard floor), competitive 3–5 level sacrifices & penalty doubles, forcing passes, and legal alert consistency under cross-play.
   - **Play diagnostics**: `SuitC` IMP safety-play puzzles, discovery & delayed-finesse hands, imperfect-information squeezes & endplays, bounded-regret defensive signaling (attitude/count/suit-preference), and zero illegal-collusion drift under cross-play with fixed partners.
4. **Target Bar for "Superhuman"**:
   - Positive paired full-board duplicate IMPs (**$\ge +0.30$ IMP/board** over top existing robots across $\ge 288$ unseen boards, positive on both bidding and play slices), **$0$ illegal calls/plays**, **$100\%$ legally disclosable alerts & carding** in human-compatible mode, and **$< 1.0\text{ s}$ median turn latency**.
