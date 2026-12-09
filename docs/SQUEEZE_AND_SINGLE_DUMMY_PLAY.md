# Squeeze Play, Discovery Lookahead & Single-Dummy Enhancements

This document describes the architecture, algorithms, and CLI options implemented to address the three classic limitations of flat 1-ply PIMC + Double-Dummy Solver (DDS) card play:

1. **No explicit "test-then-squeeze" / discovery planning** (strategy fusion in flat PIMC)
2. **Missed subtle early count rectification** (small world budgets + DD peeking)
3. **Zero pseudo-squeeze pressure** (DDS assumes omniscient defenders who never mis-discard)

*(Note: `play_hybrid.evaluate` evaluates every legal card in one `DDSolver.solve_board_cards` call per world—there is no top-6 candidate filter—so the bottleneck on discovery and count rectification was flat 1-ply DD lookahead and small sampled world counts.)*

---

## 1. Architecture Overview

```mermaid
flowchart TD
    CTX["PlayContext (hand, dummy, auction, played)"] --> ADAPT["Adaptive World Budget (level >= 6 or 3NT, early tricks -> >= 24 worlds)"]
    ADAPT --> SW["sample_worlds (AuctionBeliefState + play_log_likelihood + neural beliefs)"]
    SW --> EVAL["evaluate (1 DDS solve per world + composite_utility)"]
    EVAL --> PSEUDO{"Declarer lead with 0% DD make?"}
    PSEUDO -->|"Yes"| WIN["Pseudo-squeeze tie-break: cash long-suit master card"]
    PSEUDO -->|"No"| QUIRK{"use_quirk enabled?"}
    WIN --> QUIRK
    QUIRK -->|"Yes (declarer/dummy lead)"| AMU["PlaySearcher.solve_amu (M=2 QUIRK lookahead, spot-card preserved)"]
    QUIRK -->|"No"| SUITC{"use_suitc enabled?"}
    AMU --> SUITC
    SUITC -->|"Yes (declarer/dummy lead)"| SC["SuitCSolver optimal_lead_ranks"]
    SUITC -->|"No"| OUT["Final Selected Card"]
    SC --> OUT
```

---

## 2. How Each Limitation Is Addressed

### 2.1 Test-Then-Squeeze & Discovery Planning (`use_quirk=True`)

- **Limitation**: In flat PIMC, each sampled world is solved independently by DDS from trick $t$ to trick 13. Because DDS assumes declarer *already knows* which defender holds a guard or finesse card inside each world, playing an exploratory card (cashing a side Ace, testing a suit for voids/splits before committing to a squeeze vs. finesse) receives zero information-gathering bonus.
- **Solution ([src/bid/sds.py](file:///Users/admin/Documents/GitHub/bid/src/bid/sds.py) & [src/bid/play_hybrid.py](file:///Users/admin/Documents/GitHub/bid/src/bid/play_hybrid.py))**:
  - `PlaySearcher.solve_amu(..., M=quirk_depth, candidate_moves=cand_list)` runs `QUIRK` Pareto-front committed-strategy lookahead (`M=2` by default) over the top weighted worlds (`quirk_worlds=8`, capped at `max_leaf_solves=256` checked cleanly at empty-trick boundaries).
  - Because `PlaySearcher` forbids strategy fusion—declarer must commit to one move across indistinguishable worlds and can only branch *after* observing defenders' responses—exploratory/discovery leads naturally outrank premature commitments when they distinguish critical layouts.
  - Candidate selection (`cand_list`) keeps up to `quirk_top_k=5` moves within `0.65` expected tricks of `best_card` and explicitly retains at least one low spot card (`rank <= 7` within `1.0` trick) so count-rectification ducks are never pruned.

### 2.2 Subtle Early Count Rectification (`adaptive_worlds=True`)

- **Limitation**: Early in the hand (tricks 1–4), an unusual duck to rectify the count for a squeeze may appear in only 15–20% of realistic layouts; with only `--hybrid-worlds 6`, too few worlds represent those layouts and DD peeking inflates side finesses.
- **Solution ([src/bid/play_hybrid.py](file:///Users/admin/Documents/GitHub/bid/src/bid/play_hybrid.py))**:
  - When `adaptive_worlds=True` and declarer/dummy is acting on early tricks (`len(ctx.played) < 16`) in high-leverage contracts (`level >= 6` slams or `level >= 3` `NT`), `choose_card` / `choose_lead` automatically raises the world sample count to `max(num_worlds, 24)`.
  - Combined with `AuctionBeliefState` + `play_log_likelihood` oversampling (`60x`) and `use_quirk=True`, rare squeeze/rectification layouts are both sampled and evaluated without strategy fusion.

### 2.3 Pseudo-Squeezes (`evaluate` Zero-Cost Tie-Breaker)

- **Limitation**: Both DDS and `QUIRK` assume perfect-defense discards, so a pseudo-squeeze (running a long suit hoping a defender discards the wrong guard) has `0%` theoretical equity against DD defense.
- **Solution ([src/bid/play_hybrid.py](file:///Users/admin/Documents/GitHub/bid/src/bid/play_hybrid.py))**:
  - Inside `evaluate()`, when declarer or dummy is on lead (`not ctx.trick`) and **all** sampled worlds indicate zero legitimate DD chance of making (`best_goal <= 0.0`), `_tiebreak_key` applies a zero-risk pseudo-squeeze tie-breaker favoring unplayed master cards (`_is_master_in_suit`) in declarer's/dummy's longest remaining suit.
  - Because this only breaks ties when `best_goal == 0.0`, it never compromises any legitimate making line (`make_probability > 0`), while systematically running squeeze/pressure winners when only a defensive error can save the contract.

---

## 3. Usage & CLI Flags

### Python API ([src/bid/play_hybrid.py](file:///Users/admin/Documents/GitHub/bid/src/bid/play_hybrid.py))

```python
from bid.play_hybrid import choose_card

res = choose_card(
    ctx,
    num_worlds=12,
    use_quirk=True,        # Test-then-squeeze / discovery lookahead
    adaptive_worlds=True,  # >= 24 worlds on early 3NT/slam tricks
    use_suitc=False,       # Optional single-suit SuitC advisor
)
```

### Evaluation CLI ([research/eval_bridge_llm.py](file:///Users/admin/Documents/GitHub/bid/research/eval_bridge_llm.py))

```bash
.venv/bin/python research/eval_bridge_llm.py \
  --candidate belief-tdsl \
  --fallback-bidder llm \
  --ckpt data/bridge_llm_brill_2500.pt \
  --play-agent hybrid --hybrid-worlds 8 \
  --use-quirk --adaptive-worlds \
  --baseline tdsl --baseline-play heuristic \
  --boards 16 --seed 12345
```

---

## 4. Remaining Roadmap
- **Neural Defender Discard Model**: For true probabilistic pseudo-squeeze planning even when `make_probability` isn't zeroed at trick 1, roll out 3–4 trick endings against an imperfect-information defender policy (`BridgeLLM` or `opp_policy_prior.pt`) instead of pure DD defense.
- **Exact Endgame Enumeration**: Already active (`<= 14` unseen cards, `<= 512` void-consistent layouts), handling automatic simple, double, and strip squeezes as well as Vienna coups in tricks 7–13.
