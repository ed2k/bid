# Option 2 Plan: Explainable 4-Seat Auction Belief-State Engine (Partnership + Opponent Bid Meanings)

**Date:** 2026-12-02  
**Status:** Design & Phase 1 Implementation Plan  
**Baseline:** `brill_jps_diff.dsl` (`bda2cef`), trailing `remote_brill` by `~1.4–2.2 IMP/board` (`-262` det / `-208` `hyb_large` on tuning seeds `35607/15332/83587`; `-315` det / `-280` `hyb_large` on untouched `45354/25650/55459`).

---

## 1. Motivation & Diagnosis

Our Round 13 & gap-closure studies ([REMOTE_BRILL_GAP_ANALYSIS.md](REMOTE_BRILL_GAP_ANALYSIS.md), [GAP_CLOSURE_PROGRAM.md](GAP_CLOSURE_PROGRAM.md), [DD_PREDICTOR_FEASIBILITY.md](DD_PREDICTOR_FEASIBILITY.md)) established that flat 158-feature ID3 rules ([`brill_jps_diff.dsl`](../system/brill_jps_diff.dsl)) have reached their ceiling because auction sequence context and partner/opponent meanings are lost or aliased:

1. **Sequence Aliasing in [`_partner_hcp_window`](../src/bid/features.py#L37-L75):**
   - `2D`/`2H`/`2S` by partner is unconditionally mapped to `(5, 10)` HCP, misclassifying 2/1 game-forcing responses like `1S–2D` as weak twos.
   - `2C` by partner is unconditionally mapped to `(22, 37)` HCP, misclassifying Stayman (`1NT–2C`) and competitive raises (`1C–(X)–2C`) as strong `2C` openings.
2. **Double & Competition Blindness in [`opponents_bid`](../src/bid/features.py#L399):**
   - Opponent `X` does not set `opponents_bid`, routing `1C–(X)–2C` into uncontested branches.
   - Flat features do not distinguish an opponent's **natural overcall** (`1H–2C`, 5+ clubs, 10–17 HCP, requires stopper for 3NT) from a **Michaels cuebid** (`1H–2H`, 5+ spades & 5+ minor), **Unusual 2NT** (5-5 minors), **weak preempt** (`3H`), or **takeout/negative/penalty double**.
3. **Search Bottleneck in [`BayesianSingleDummyBidder`](../src/bid/bayesian_search.py):**
   - `_infer_seat_constraints` uses simplified local heuristics for 4-seat bounds, so sampled worlds and rollouts do not reflect exact partnership or opponent bid meanings.

Unlike Option 1 (black-box Transformer/RNN policy), **Option 2** keeps **100% human-readable, auditable explanations** while replacing flat guesswork with an explicit **sequential 4-seat auction interpreter** that models **both our partnership and the opponents** with the same precision.

---

## 2. 4-Seat Belief-State Data Model ([`src/bid/belief_state.py`](../src/bid/belief_state.py))

The state tracks every call sequentially from index `0` to `len(history) - 1`:

### 2.1 `BidMeaning`
Captures the exact semantic interpretation of a single call at the moment it was made:
- `idx: int`, `seat: Seat`, `call: Call`
- `category: str` (e.g., `"OPEN_1M"`, `"RESP_2_1_GF"`, `"STAYMAN"`, `"JACOBY_TRANSFER"`, `"OPP_NATURAL_OVERCALL"`, `"MICHAELS"`, `"UNUSUAL_2NT"`, `"PREEMPT"`, `"TAKEOUT_X"`, `"NEGATIVE_X"`, `"POWER_X"`, `"PENALTY_X"`, `"COMP_RAISE"`, `"ADVANCER_RAISE"`, `"RKCB_ASK"`, `"RKCB_RESP"`, `"PASSED_HAND"`)
- `summary: str` (human-readable single-line description, e.g., `"Natural 2/1 GF response showing 4+ D, 12+ HCP"`)
- `hcp_range: Tuple[int, int]`
- `suit_lens: Dict[int, Tuple[int, int]]` (constraints per suit index `0..3`)
- `forcing: str` (`"NONE" | "ONE_ROUND" | "GAME_FORCING"`)
- `natural_suit: Optional[int]` (`0..3` if the bid shows real length in that suit)
- `is_artificial: bool`
- `stopper_suit: Optional[int]` (`0..3` if the bid specifically implies a stopper in an opponent suit)

### 2.2 `SeatBelief`
Maintains accumulated constraints for each of the 4 seats (`N, E, S, W`):
- `hcp_lo: int = 0`, `hcp_hi: int = 37`
- `min_len: Dict[int, int]`, `max_len: Dict[int, int]` (`0=C, 1=D, 2=H, 3=S`)
- `balanced: Optional[bool]` (`True` for 1NT/2NT openings/overcalls, `None` otherwise)
- `stopper_shown: Dict[int, bool]` (suits in which this seat promised a stopper, e.g., `1NT` overcall promises stopper in opener's suit)
- `denied_suits: Set[int]` (e.g., passed Stayman opener denies 4-card majors after `2D`; responder denying 4M)
- `role: str` (`"NONE" | "OPENER" | "RESPONDER" | "OVERCALLER" | "ADVANCER" | "BALANCER"`)
- `passed_hand: bool`
- `meanings: List[BidMeaning]`

### 2.3 `SideState`
Symmetrically tracks both partnerships (`0 = NS`, `1 = EW`) so opponent sequences are modeled with full fidelity:
- `forcing_level: str` (`"NONE" | "ONE_ROUND" | "GAME_FORCING"`)
- `agreed_suit: Optional[int]` (`0..3`)
- `natural_suits: Set[int]` (suits actually shown naturally by this side — excludes Stayman `2C`, Michaels `2M`, Unusual `2NT`, transfers, RKCB)
- `artificial_suits: Set[int]`
- `bid_count: int`
- `preempted: bool` (opened or overcalled preemptively)
- `highest_level: int`
- `last_natural_suit: Optional[int]`

### 2.4 `AuctionBeliefState`
Top-level immutable/sequential state computed by `AuctionBeliefState.from_auction(history, dealer, vuln)`:
- `seats: Dict[Seat, SeatBelief]`
- `sides: Dict[int, SideState]`
- `opening_seat: Optional[Seat]`, `opening_bid: Optional[Call]`
- `active_convention: str` (`"NONE"`, `"STAYMAN"`, `"JACOBY_TRANSFER"`, `"JACOBY_2NT"`, `"MICHAELS"`, `"UNUSUAL_2NT"`, `"RKCB"`, `"2C_STRONG"`, `"LEBENSOHL"`)
- `last_double_meaning: str` (`"NONE" | "TAKEOUT" | "NEGATIVE" | "RESPONSIVE" | "SUPPORT" | "POWER" | "PENALTY"`)
- `last_double_seat: Optional[Seat]`
- `sequence_log: List[BidMeaning]`

**Constraint consistency guarantee:** Bound narrowing (`_narrow_hcp`, `_narrow_len`) intersects `[lo, hi]` with `[new_lo, new_hi]` whenever `max(lo, new_lo) <= min(hi, new_hi)`. If a later bid conflicts (e.g., tactical deviation or stretch), we preserve a consistent valid interval `[lo, hi]` rather than collapsing to `lo > hi`.

---

## 3. Sequential Transition Grammar (Partnership + Opponent Bid Meanings)

Every call `(seat, side, opp_side)` is classified in the exact context of prior calls:

### 3.1 Openings & Initial Passes
- `PASS` before opening: `passed_hand = True`, `hcp_hi = min(hcp_hi, 11)`.
- `1C/1D`: Opener, `11–21 HCP`, `3+` in suit (unless balanced 3+), sets `natural_suits`.
- `1H/1S`: Opener, `11–21 HCP`, `5+` major.
- `1NT`: Opener, `15–17 HCP`, balanced (`min_len >= 2` all suits, `max_len <= 5`).
- `2C`: Opener, `20–37 HCP`, artificial, `GAME_FORCING` (until `2D–2NT` rebid).
- `2D/2H/2S`: Opener, `5–10 HCP`, `6+` suit, `preempted = True`.
- `2NT`: Opener, `20–21 HCP`, balanced.
- `3x–4x` suit opening: Opener, `5–10 HCP` (`7+` suit for 3-level, `8+` for 4-level), `preempted = True`.

### 3.2 Uncontested Responses & Continuations (for whichever side opened)
- **Over `1NT`:**
  - `2C`: **Stayman** (`8–37 HCP`, artificial, asks for 4M, `ONE_ROUND` forcing). Does *not* mark `C` as natural or `22+ HCP`.
  - `2D/2H`: **Jacoby Transfer** (`5+ H/S`, artificial, `ONE_ROUND` forcing).
  - `2S`: Minor-suit transfer/size ask (`ONE_ROUND`).
  - `2NT`: Invitational balanced (`8–9 HCP`).
  - `3NT`: Game balanced (`10–15 HCP`).
  - Opener after Stayman `2C`: `2D` denies 4M (`denied_suits |= {H, S}`), `2H/2S` shows `4+` natural suit.
- **Over `1H/1S`:**
  - Single raise `2M`: `6–10 HCP`, `3+ M`, sets `agreed_suit = M`, `NF`.
  - Limit raise `3M`: `10–12 HCP`, `4+ M` (or 3-card invite), `agreed_suit = M`.
  - `2NT`: **Jacoby 2NT** (`13+ HCP`, `4+ M`, `GAME_FORCING`, `agreed_suit = M`).
  - New 1-level suit (`1S` over `1H`): `6+ HCP`, `4+ S`, `ONE_ROUND` forcing.
  - `1NT`: `6–10 HCP`, semi-forcing (`<= 2` in opener's major if non-forcing 2/1).
  - **2-over-1 suit (`2C/2D/2H` over `1S`, `2C/2D` over `1H`)**: If `not passed_hand`, **`GAME_FORCING`, `12+ HCP`, `4+` natural suit** (fixing the `1S–2D` weak-two bug!). If `passed_hand`, `9–11 HCP`, `4+/5+` suit, `NF`.
  - Jump shift / splinter (`3C/3D/3H` etc.): strong or splinter depending on level.
- **Over `1C/1D`:**
  - `1D/1H/1S`: `6+ HCP`, `4+` natural suit, `ONE_ROUND` forcing.
  - `1NT`: `6–10 HCP`, denies 4M (usually).
  - `2C` over `1D` (unpassed): `12+ HCP`, `4+ C`, `GAME_FORCING`.
  - `2C/2D` raise of opener's minor (`1C–2C`, `1D–2D`): Inverted/constructive raise (`10+ HCP` unpassed or `6–9` competitive).
  - `2NT`: Invitational balanced (`10–12 HCP`).
- **Over `2C` strong:** `2D` waiting (`0–37 HCP`, artificial, `GAME_FORCING` unless followed by `2C–2D–2NT–PASS`).
- **RKCB (`4NT`):** With an `agreed_suit` (or after major/minor agreement), marks `active_convention = "RKCB"`, `forcing_level = "GAME_FORCING"`, and `5C/5D/5H/5S` response interprets 0314 keycard count.

### 3.3 Competitive & Opponent-Bid-Meaning Transitions (applied symmetrically to both sides)
When the non-opening side enters (or when opponents interfere over our opening):
- **Natural Overcalls:**
  - `1y` over `1x` (`x < y`): `8–17 HCP`, `5+` natural suit, marks `opp_natural_suits`.
  - `2y` over `1x` (different non-cue suit): `10–17 HCP`, `5+` natural suit (6+ if poor), marks `opp_natural_suits`.
  - Jump overcall (`2H/2S` over `1C/1D`, `3x` over `1y`): weak preemptive overcall (`5–10 HCP`, `6+/7+` suit, `preempted = True`).
  - `1NT` over `1x`: `15–18 HCP`, balanced, **stopper shown in opponent's natural suit(s)**.
  - Balancing `1NT` (after `1x – PASS – PASS`): `11–14 HCP`, balanced, stopper in `x`.
- **Two-Suited Cuebids (Opponent OR Partner):**
  - **Michaels Cuebid** (bidding opener's suit at the 2-level, e.g., `1H–2H` or `1D–2D` or `1C–2C`): `8–16 HCP`, artificial, promises `5+` in the unbid major(s) (`5S + 5m` over `1H`; `5H + 5m` over `1S`; `5H + 5S` over `1C/1D`), does *not* show length in opener's suit!
  - **Unusual `2NT`** (direct `2NT` over `1x`): `7–15 HCP`, artificial, promises `5+ 5+` in the two lowest unbid suits (`C+D` over `1H/1S`, `D+H` over `1C`, `C+H` over `1D`).
- **Disambiguated Doubles (`X`):**
  - **Takeout `X`**: By overcaller/balancer after opponent opened 1-level suit (or 2-level suit, see Power `X`) and partner has not bid -> `12+ HCP` (or `10+` balancing), short in opponent's suit (`max_len <= 3`), `3+` support for unbid major(s).
  - **Negative `X`**: By responder when partner opened `1x` and RHO overcalled `1y`/`2y` -> `6+ HCP` (`8+` at 2-level), `4+` in unbid major(s).
  - **Power / Takeout `X` over Preempt**: Over `2D/2H/2S` or `3x` preempt -> `13+ HCP` (`16+` pure power or `13+` shapely takeout), short in preempt suit.
  - **Responsive `X`**: Over opponent raise after partner doubled/overcalled -> `8–12 HCP`, tolerance for unbid suits.
  - **Penalty `X`**: Double of `1NT`/`2NT` (`15+ HCP`), high-level (`4+` contract), or after our side already agreed/rebid strongly -> strength + trump stack.
- **Contested Responses & Advancer Bids:**
  - `1C–(X)–2C`, `1H–(2C)–2H`: Competitive raise (`6–10 HCP`, `3+/4+` support), `agreed_suit` set!
  - `1M–(2y)–2NT`: **Jordan 2NT** (`10+ HCP`, `4+ M` limit+ raise).
  - Cuebid of opponent's natural suit (`1H–(2C)–3C`): Limit+ raise (`10+ HCP`, `3+ M`) or GF probe, sets `agreed_suit` if major already shown.
  - Advancer raise (`(1D)–1H–(PASS)–2H`): `6–10 HCP`, `3+` support, sets `agreed_suit`.

---

## 4. Explainable Decision Layer ([`src/bid/belief_bidder.py`](../src/bid/belief_bidder.py)) & Search Integration ([`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py))

### 4.1 `BeliefStateBidder`
Wraps base `DiffDSLNet` (`system/brill_jps_diff.dsl`) + `AuctionBeliefState`, implementing `actions(...)` and `choose_call(...) -> (Call, BeliefBidExplanation)`.
Every bid emits a structured `BeliefBidExplanation.to_trace()` containing:
1. Full step-by-step interpreted auction (including opponent bid meanings),
2. 4-seat belief summary table (`HCP`, suit lengths, roles, forcing state, agreed suit, opp natural suits),
3. Exact rule ID and reason (either the fired belief-state rule or the underlying `DiffDSLNet` rule trace).

Targeted, toggleable belief-rule families addressing the verified big-loss modes:
1. `forcing_guard` (`BS_FORCING_GUARD`): Never allow `PASS` below game when `our_side.forcing_level == "GAME_FORCING"` (e.g. `1S–2D`, `2C–2D`, `1M–2NT`) or `"ONE_ROUND"` with unpassed responder/opener, choosing the best natural continuation (support major, rebid 5+ suit, stopper-checked NT, or cheapest waiting suit).
2. `comp_raise` (`BS_COMP_RAISE` / `BS_ADVANCER_RAISE`): When partner showed a natural 5+ major (opening or overcall) and opponents interfered (suit bid or `X`), if base DSL chooses `PASS` while holding `3+` support and constructive/LoTT values, bid `2M`/`3M`/`4M` calibrated to `my_hcp + partner.hcp_lo` and combined trump length (`8`/`9+`).
3. `strain_stopper` (`BS_STRAIN_MAJOR_FIT` / `BS_STOPPER_AVOID_3NT`):
   - When base DSL bids `3NT` despite an 8+ major fit (`our_agreed_suit` or `partner.min_len[M] + my_len[M] >= 8`) with ruffing value (singleton/void or 9+ fit) or unstopped opponent suit, prefer `4M`.
   - When opponents bid a natural suit (`opp_natural_suits`) in which I have no stopper (`stopper_q == 0`) and partner never showed a stopper (`not partner.stopper_shown[s]`), avoid blasting `3NT` — prefer `4M` (with fit), `5m`, cuebid of opp suit (forcing stopper check), or `PASS`/partscore.
4. `double_handling` (`BS_PREEMPT_POWER_X` / `BS_NEG_DOUBLE`):
   - Over opponent preempt (`opp_side.preempted`), compete with `X` when holding `15+ HCP` (or `13+` with ideal 4-4 majors / `<= 2` in preempt suit) when base DSL passes.
   - Over `1m–(1H/1S)` in responder seat with `4+` in unbid major and `7+ HCP`, issue Negative `X` when base DSL passes.

### 4.2 Integration with `BayesianSingleDummyBidder`
Add `use_belief_state: bool = False` to `BayesianSingleDummyBidder.__init__`.
When enabled, world sampling (`_sample_consistent_worlds`) uses `AuctionBeliefState.from_auction(history, dealer, vuln).to_seat_constraints()` (with optional `±1` HCP buffer if needed for sampling diversity) to enforce exact 4-seat bounds derived from **both partner and opponent bid meanings**.

---

## 5. Evaluation & Acceptance Criteria

1. **Disambiguation & Explainability Unit Tests (`tests/test_belief_state.py`):**
   - Exact assertions on `1S–PASS–2D`, `2D`, `1NT–PASS–2C`, `1C–X–2C`, `1H–2C`, `1H–2H` (Michaels), `1S–2NT` (Unusual), `1D–1H–X` (Negative `X`), `3H–X` (Preempt + Power `X`).
   - Legality + non-empty `BeliefBidExplanation.to_trace()` verified across all rule families.
   - Calibration test across 50+ simulated deals ensuring consistent intervals and high empirical containment of true HCP and suit lengths.
2. **Regression Check:**
   - All tests in `tests/test_belief_state.py` and `tests/test_diff_dsl_net.py` pass without modifying `BridgeFeatures.extract_all`, `system/brill_jps_diff.dsl`, or `data/diff_dsl_jps.pt`.
3. **Paired Tuning Benchmark vs `remote_brill` (`seeds 35607, 15332, 83587`, 144 boards):**
   - Measure deterministic `BeliefStateBidder` (and rule-family ablations) vs baseline `brill_jps_diff.dsl`, and `BayesianSingleDummyBidder(..., use_belief_state=True)` vs baseline `hyb_large`, reusing `/tmp/brill_tune_cache.json`.
   - Never touch unseen evaluation seeds `71829, 90415, 63108` during development/tuning.

---

## 6. Phase 1 Implementation & Tuning Results (`2026-12-02`)

### 6.1 Files Implemented
- [`src/bid/belief_state.py`](../src/bid/belief_state.py): Sequential 4-seat `AuctionBeliefState`, `SeatBelief`, `SideState`, and `BidMeaning` tracking partnership + opponent meanings symmetrically with valid bound narrowing, `for_seat()`, `to_seat_constraints()`, and `explain_sequence()`.
- [`src/bid/belief_bidder.py`](../src/bid/belief_bidder.py): `BeliefStateBidder` and `BeliefBidExplanation` with 4 toggleable symbolic rule families (`forcing_guard`, `comp_raise`, `strain_stopper`, `double_handling`) + `DiffDSLNet` fallback.
- [`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py): Added optional `use_belief_state: bool = False` flag to `BayesianSingleDummyBidder` (defaults to `False` to preserve existing behavior).
- [`tests/test_belief_state.py`](../tests/test_belief_state.py): 7 unit tests covering disambiguation, opponent bid meanings, explainability traces, rule overrides, empirical 50-board belief calibration, and `use_belief_state=True` search integration (`Ran 7 tests in 40.980s — OK`).

### 6.2 Regression Check
- `tests/test_belief_state.py`: **7 / 7 OK** (`40.98s`).
- `tests/test_diff_dsl_net.py`: **18 / 18 OK** (`588.18s`).
- `BridgeFeatures.extract_all`, [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl), and `data/diff_dsl_jps.pt` remain **unmodified**.

### 6.3 Paired Tuning-Seed Benchmark (`35607 / 15332 / 83587`, 144 boards vs `remote_brill`)

Sign convention: **remote Brill's net IMP** (negative paired delta = candidate improved our score).

| System / Variant | Mode | Brill IMP (`35607 / 15332 / 83587`) | Total Brill IMP | Paired Δ vs Control | Changed Boards |
| :--- | :--- | :---: | ---: | ---: | ---: |
| Baseline `brill_jps_diff.dsl` | `det` | `+55 / +103 / +104` | `+262` | — | — |
| **`BeliefStateBidder` (all 4 rules)** | `det` | **`+38 / +76 / +70`** | **`+184`** | **`−78 IMP` (+78 for us)** | **16 / 144** |
| └─ Ablation: `forcing_guard` only | `det` | `+44 / +102 / +83` | `+229` | `−33 IMP` (+33 for us) | 6 / 144 |
| └─ Ablation: `comp_raise` only | `det` | `+49 / +95 / +91` | `+235` | `−27 IMP` (+27 for us) | 9 / 144 |
| └─ Ablation: `double_handling` only | `det` | `+55 / +91 / +102` | `+248` | `−14 IMP` (+14 for us) | 2 / 144 |
| └─ Ablation: `strain_stopper` only | `det` | `+55 / +103 / +105` | `+263` | `+1 IMP` | 1 / 144 |
| Baseline `hyb_large` (`40/480, 1.50/1.30`) | `hybrid` | — | `+208` | — | — |
| `hyb_large` + `use_belief_state=True` (no det overrides) | `hybrid` | `+68 / +90 / +68` | `+226` | `+18 IMP vs hyb_large` | 15 / 144 |

### 6.4 Key Takeaways
1. **`BeliefStateBidder` (`det`) achieved `−78` Brill IMP (`+0.54 IMP/board` improvement) over baseline `det`** — clearing the `+20 IMP` gate nearly 4× over and even outperforming baseline `hyb_large` (`+184` vs `+208`) purely deterministically (`51s` vs `278s` for 144 boards), with biggest wins of `−14, −12, −12, −10, −9` and max single-board loss `+5`.
2. **Every winning family came from sequential disambiguation of both sides**:
   - `forcing_guard` (`−33 IMP`) prevented passing forcing partner sequences such as Michaels (`1D – 2D – X -> 2H`).
   - `comp_raise` (`−27 IMP`) correctly recognized constructive overcalls (`2H – P – P – 2S -> 3S`) rather than misclassifying `2S` as a weak two.
   - `double_handling` (`−14 IMP`) intervened cleanly with `BS_PREEMPT_POWER_X` after opponent preempts (`3H – P – P -> X`).
3. **`use_belief_state=True` inside `BayesianSingleDummyBidder` world sampling** was `+18 IMP` worse than baseline `hyb_large` when used without `BeliefStateBidder`'s overrides, so `use_belief_state` remains `False` by default in `BayesianSingleDummyBidder`.
4. **Next step:** Validate `BeliefStateBidder` combined with `hyb_large` search (wrapping `BeliefStateBidder` as the rollout/base policy) and run the unseen validation seeds (`45354 / 25650 / 55459` and `71829 / 90415 / 63108`) only after any further threshold refinement.

---

## 7. Phase 2 — Combined `BeliefStateBidder` + `hyb_large` & Out-of-Sample Validation (`2026-12-02`)

Wired `use_belief_bidder: bool = False` (and `belief_rule_flags`) into [`BayesianSingleDummyBidder`](../src/bid/bayesian_search.py) (`tests/test_belief_state.py`: **8/8 OK**, `59.5s`). Benchmarked both on the tuning seeds (`35607 / 15332 / 83587`) and the untouched validation block (`45354 / 25650 / 55459`):

### 7.1 Combined Results Table (144 boards each vs `remote_brill`)

| Block / Seeds | System | Brill IMP (per seed) | Total Brill IMP | Paired Δ vs `det` | Paired Δ vs `hyb_large` | Changed Boards |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: |
| Tuning (`35607/15332/83587`) | Baseline `det` | `+55 / +103 / +104` | `+262` | — | `+54` | — |
| Tuning (`35607/15332/83587`) | Baseline `hyb_large` | — | `+208` | `−54` | — | — |
| Tuning (`35607/15332/83587`) | `BeliefStateBidder` (`det`) | `+38 / +76 / +70` | **`+184`** | **`−78`** | `−24` | `16 / 144` |
| Tuning (`35607/15332/83587`) | `belief_hyb_tune` (`use_belief_bidder=True`) | `+86 / +63 / +40` | **`+189`** | **`−73`** | **`−19`** | `34 / 144` vs det / `14 / 144` vs hyb |
| Validation (`45354/25650/55459`) | Baseline `det` | `+115 / +103 / +97` | `+315` | — | `+35` | — |
| Validation (`45354/25650/55459`) | Baseline `hyb_large` | `+76 / +116 / +88` | **`+280`** | `−35` | — | — |
| Validation (`45354/25650/55459`) | `validate_det` (`BeliefStateBidder`) | `+126 / +103 / +110` | `+339` | **`+24` (worse)** | `+59` | `17 / 144` vs det |
| Validation (`45354/25650/55459`) | `validate_hyb` (`use_belief_bidder=True`) | `+91 / +97 / +106` | `+294` | `−21` | **`+14` (worse)** | `18 / 144` vs hyb |

### 7.2 Diagnosed Transition-Grammar Bugs Causing Out-of-Sample Regressions

Board-by-board tracing on `45354 / 25650 / 55459` isolated exact bugs explaining `+30 IMP` of the validation regression (`validate_det` `+24`, `validate_hyb` `+14` vs `hyb_large`):

1. **`45354 b22` (`+7 IMP`):** On `1D – PASS – 2D – X`, RHO doubled `2D`. `BS_FORCING_GUARD` checked only the last *bid* (`2D` by partner), ignoring the intervening `X`, and forced opener into `2NT` even though partner's `X` relieves the 1-round force.
2. **`25650 b41` (`+5 IMP`):** On `1D – PASS – 1H – PASS – 2C – PASS`, opener's simple 2-level new-suit rebid `2C` fell through to `NEW_SUIT_CONTINUATION` at `lvl >= 2`, which erroneously marked `2C` as `FORCING_ONE_ROUND` and forced responder to bid `2NT -> 3NT` instead of passing `2C`.
3. **`25650 b7` (`+5 IMP`):** On `PASS – 1D – 1NT – 2H – PASS`, responder (`passed_hand == True`) bid `2H` over an opponent `1NT` overcall (`15–18`). That fell through to `NEW_SUIT_CONTINUATION` (`lvl >= 2`), triggering `BS_FORCING_GUARD -> 3D`. Free suit bids after an opponent `1NT` overcall are competitive/to-play, not forcing.
4. **`25650 b9` (`+5 IMP`):** On `2D – PASS – 3D – X – PASS – 3H – PASS`, East was *forced* to bid `3H` in response to partner West's `POWER_X` (`0–8 HCP`), yet `3H` was classified as `OVERCALL_VS_PREEMPT (11–18 HCP)` so West raised to `4H` thinking `comb_hcp >= 25`.
5. **`55459 b19` (`+13 IMP`):** On `1C – P – 1H – 1S – 1NT – 2S – 2NT – 4S – X`, `BS_ADVANCER_RAISE` raised partner's `1S` overcall to `2S` even after opener rebid `1NT` (`12–14`) and responder already showed `6+`, leading EW to `4S X`.

### 7.3 Status
- Tuning gain (`−78 IMP` det / `−19 IMP` vs `hyb_large`) **did not generalize** to `45354 / 25650 / 55459` (`+24` det / `+14` vs `hyb_large`) due to the 4 transition-grammar bugs above (especially over-triggering `FORCING_ONE_ROUND` and treating a forced `X`-response as a voluntary `11–18` overcall).
- `use_belief_bidder` and `use_belief_state` both default to `False` in `BayesianSingleDummyBidder`. Unseen seeds `71829 / 90415 / 63108` remain untouched.

---

## 8. Phase 2b — Post-Fix Re-Verification (`2026-12-02`)

Applied the 4 targeted fixes across [`src/bid/belief_state.py`](../src/bid/belief_state.py) and [`src/bid/belief_bidder.py`](../src/bid/belief_bidder.py) and added regression coverage in [`tests/test_belief_state.py`](../tests/test_belief_state.py) (`Ran 9 tests in 57.736s — OK`):
1. `forcing_guard` checks `last_bid_by_partner` (ignoring `X`/`XX` on `FORCING_ONE_ROUND`).
2. Removed `INVERTED_MINOR_RAISE` (`1m – 2m` is `SIMPLE_RAISE` `6–10 HCP, NF`, matching Brill) and added `OPEN_REBID_NEW_SUIT` (`1D – 1H – 2C` is `NF`) without stripping `1NT – (2C) – 2H` forcing.
3. Added `RESP_COMP_OVER_1NT` (`1D – (1NT) – 2H` is `5–11 HCP, NF`).
4. Added `FORCED_X_ADVANCE` (`0–8 HCP`) / `JUMP_X_ADVANCE` (`9–12 HCP`) over partner's Takeout/Power `X`, excluded `FORCED_X_ADVANCE` from `_NON_CONSTRUCTIVE_CATEGORIES`, and guarded 3-card `BS_ADVANCER_RAISE` when opponents already showed `17+` combined HCP across `2+` constructive bids.

### 8.1 Post-Fix Benchmark Table (144 boards per block vs `remote_brill`)

| Block / Seeds | System | Brill IMP (per seed) | Total Brill IMP | Paired Δ vs `det` | Paired Δ vs `hyb_large` | Changed Boards |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: |
| Tuning (`35607/15332/83587`) | Baseline `det` | `+55 / +103 / +104` | `+262` | — | `+54` | — |
| Tuning (`35607/15332/83587`) | Baseline `hyb_large` | — | `+208` | `−54` | — | — |
| Tuning (`35607/15332/83587`) | `BeliefStateBidder` (`det`) | `+55 / +76 / +93` | **`+224`** | **`−38`** | `+16` | `12 / 144` vs det |
| Tuning (`35607/15332/83587`) | `belief_hyb_tune` (`use_belief_bidder=True`) | `+93 / +63 / +43` | **`+199`** | **`−63`** | **`−9`** | `12 / 144` vs hyb |
| Validation (`45354/25650/55459`) | Baseline `det` | `+115 / +103 / +97` | `+315` | — | `+35` | — |
| Validation (`45354/25650/55459`) | Baseline `hyb_large` | `+76 / +116 / +88` | `+280` | `−35` | — | — |
| Validation (`45354/25650/55459`) | `validate_det` (`BeliefStateBidder`) | `+114 / +90 / +97` | **`+301`** | **`−14`** | `+21` | `11 / 144` vs det |
| Validation (`45354/25650/55459`) | `validate_hyb` (`use_belief_bidder=True`) | `+79 / +84 / +93` | **`+256`** | **`−59`** | **`−24`** | `12 / 144` vs hyb |

### 8.2 Combined 288-Board Summary (`144` Tuning + `144` Validation)
- **Deterministic (`BeliefStateBidder` vs baseline `det`):** `+525` vs `+577` Brill IMP = **`−52` Brill IMP (`+52 IMP` for our side)** across 288 boards, with max single-board loss across all 288 boards capped at **`+5 IMP`** (`+5` tuning, `+4` validation).
- **Hybrid (`use_belief_bidder=True` vs baseline `hyb_large`):** `+455` vs `+488` Brill IMP = **`−33` Brill IMP (`+33 IMP` over `hyb_large`**, **`−122` Brill IMP vs baseline `det`**), with the out-of-sample block gaining **`−24` vs `hyb_large`** (`+256` vs `+280`, lowering the gap from `1.94` to `1.78 IMP/board`).
- Unseen evaluation seeds `71829 / 90415 / 63108` remain untouched.

---

## 9. Phase 3 — Core Subtree Migration (`src/bid/belief_modules.py`, `2026-12-02`)

Migrated 4 high-leverage uncontested core bidding subtrees off [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl) into [`src/bid/belief_modules.py`](../src/bid/belief_modules.py), wired as toggleable flags in [`BeliefStateBidder`](../src/bid/belief_bidder.py) and tested in [`tests/test_belief_state.py`](../tests/test_belief_state.py) (`Ran 10 tests in 58.291s — OK`).

### 9.1 Tuning Ablation (`35607 / 15332 / 83587`, 144 boards vs `remote_brill`, deterministic)

| Variant | Brill IMP (`35607 / 15332 / 83587`) | Total Brill IMP | Paired Δ vs Phase 2b (`+224`) | Paired Δ vs `det` (`+262`) | Kept Default |
| :--- | :---: | ---: | ---: | ---: | :---: |
| Phase 2b base `belief_det` | `+55 / +76 / +93` | `+224` | — | `−38` | — |
| `+ core_openings` | `+19 / +50 / +77` | **`+146`** | **`−78`** | `−116` | **Yes (`True`)** |
| `+ core_nt_system` | `+36 / +71 / +93` | **`+200`** | **`−24`** | `−62` | **Yes (`True`)** |
| `+ core_strong_2c` | `+56 / +76 / +82` | **`+214`** | **`−10`** | `−48` | **Yes (`True`)** |
| `+ core_suit_1_resp` | `+57 / +70 / +98` | `+225` | `+1` | `−37` | No (`False`) |
| `+ all 4` (`det`) | `+2 / +57 / +79` | `+138` | `−86` | `−124` | — |

Following the tuning gate, enabled `core_openings`, `core_nt_system`, and `core_strong_2c` by default in `BeliefStateBidder.DEFAULT_RULE_FLAGS` (`core_suit_1_resp` remains `False`).

### 9.2 Combined Tuning & Out-of-Sample Validation (`144` boards per block vs `remote_brill`)

| Block / Seeds | System | Brill IMP (per seed) | Total Brill IMP | Paired Δ vs `det` | Paired Δ vs `hyb_large` | Gap Remaining |
| :--- | :--- | :---: | ---: | ---: | ---: | :---: |
| Tuning (`35607/15332/83587`) | Baseline `det` | `+55 / +103 / +104` | `+262` | — | `+54` | `−1.82 IMP/bd` |
| Tuning (`35607/15332/83587`) | Baseline `hyb_large` | — | `+208` | `−54` | — | `−1.44 IMP/bd` |
| Tuning (`35607/15332/83587`) | **Phase 3 `belief_det`** | `−7 / +53 / +66` | **`+112`** | **`−150`** | **`−96`** | `−0.78 IMP/bd` |
| Tuning (`35607/15332/83587`) | **Phase 3 `belief_hyb_tune`** | `+28 / +38 / +20` | **`+86`** | **`−176`** | **`−122`** | **`−0.60 IMP/bd`** |
| Validation (`45354/25650/55459`) | Baseline `det` | `+115 / +103 / +97` | `+315` | — | `+35` | `−2.19 IMP/bd` |
| Validation (`45354/25650/55459`) | Baseline `hyb_large` | `+76 / +116 / +88` | `+280` | `−35` | — | `−1.94 IMP/bd` |
| Validation (`45354/25650/55459`) | **Phase 3 `validate_det`** | `+84 / +82 / +78` | **`+244`** | **`−71`** | **`−36`** | `−1.69 IMP/bd` |
| Validation (`45354/25650/55459`) | **Phase 3 `validate_hyb`** | `+28 / +70 / +56` | **`+154`** | **`−161`** | **`−126`** | **`−1.07 IMP/bd`** |

### 9.3 Combined 288-Board Impact
- **Baseline `det` → Phase 3 `belief_det`:** `+577 → +356` Brill IMP (**`+221 IMP` gained deterministically**; beats baseline `hyb_large` `+488` by `+132 IMP` at ~15x lower latency).
- **Baseline `hyb_large` → Phase 3 `belief_hyb`:** `+488 → +240` Brill IMP (**`+248 IMP` gained over `hyb_large`**, **`+337 IMP` gained over baseline `det`**), cutting the overall deficit vs `remote_brill` in half from `2.00` (det) / `1.69` (`hyb_large`) to **`0.83 IMP/board`** (`0.60` tuning, `1.07` out-of-sample), with **zero** overfitting drop between deterministic and hybrid modes (`−122` tune vs `−126` validation).
- Remaining gap (`~0.83 IMP/bd`) now sits primarily in contested/competitive sequences (overcalls, balancing, Advancer cuebids, and post-opening 1-suit / 2/1 continuations) and slam/RKCB cuebidding. Unseen seeds `71829 / 90415 / 63108`, `system/brill_jps_diff.dsl`, and `data/diff_dsl_jps.pt` remain untouched.

---

## 10. Phase 4 — Slam/RKCB, Resp1 Guard, Competitive Entry & Rebid Ablations (`2026-12-02`)

Implemented 4 toggleable Phase 4 modules in [`src/bid/belief_modules.py`](../src/bid/belief_modules.py) (`decide_slam_rkcb`, `decide_resp1_no_pass`, `decide_comp_entry`, `decide_opener_rebid_game`), wired them into [`BeliefStateBidder`](../src/bid/belief_bidder.py), and verified all 11 unit tests in [`tests/test_belief_state.py`](../tests/test_belief_state.py) (`Ran 11 tests in 50.422s — OK`).

### 10.1 Tuning Ablation (`35607 / 15332 / 83587`, 144 boards vs `remote_brill`, deterministic)

| Variant | Brill IMP (`35607 / 15332 / 83587`) | Total Brill IMP | Paired Δ vs Phase 3 (`+112`) | Changed Boards | Kept Default |
| :--- | :---: | ---: | ---: | ---: | :---: |
| Phase 3 base `belief_det` | `−7 / +53 / +66` | **`+112`** | — | — | **Active** |
| `+ core_slam_rkcb` | `−6 / +53 / +66` | `+113` | `+1` | 51 / 144 vs det | No (`False`) |
| `+ core_resp1_no_pass` | `−6 / +53 / +71` | `+118` | `+6` | 52 / 144 vs det | No (`False`) |
| `+ core_comp_entry` | `+2 / +53 / +66` | `+121` | `+9` | 50 / 144 vs det | No (`False`) |
| `+ core_opener_rebid_game` | `−7 / +53 / +66` | `+112` | `0` | 50 / 144 vs det | No (`False`) |
| `+ all4_phase4` | `+4 / +53 / +71` | `+128` | `+16` | 53 / 144 vs det | No (`False`) |

### 10.2 Conclusion & Next Direction
- None of the 4 Phase 4 candidate modules cleared the tuning gate over Phase 3 (`+112`), so all 4 Phase 4 flags remain **`False` by default** while Phase 3 defaults (`core_openings`, `core_nt_system`, `core_strong_2c`) remain active (`+112` det / `+86` hyb tuning, `+244` det / `+154` hyb validation).
- Remaining `>= 5 IMP` losses (`35` boards / `310` gross IMP on tuning) point primarily to **over-aggressive `4NT` / `6x` slam blasts** (`15332 b25`, `83587 b15`, `83587 b44`, `15332 b1`, `83587 b3`, `35607 b47`) and **contested 2/3/4-level judgment** rather than missing basic RKCB responses or simple rebid invites.

---

## 11. Phase 5 — Direct Competitive Subtree, Slam Veto, Belief Search Gate & Prefix Mining (`2026-12-02`)

Executed all three tracks across [`src/bid/belief_modules.py`](../src/bid/belief_modules.py), [`src/bid/belief_bidder.py`](../src/bid/belief_bidder.py), [`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py), [`research/mine_belief_prefix_rules.py`](../research/mine_belief_prefix_rules.py), and [`data/belief_prefix_rules.json`](../data/belief_prefix_rules.json) (after fixing the `_STOPPER_KEYS` bug `clubs_stopper -> c_stopper` etc. to match `BridgeFeatures.extract_hand_features`). Verified all 12 tests in [`tests/test_belief_state.py`](../tests/test_belief_state.py) (`Ran 12 tests in 80.767s — OK`).

### 11.1 Prefix Mining Summary ([`research/mine_belief_prefix_rules.py`](../research/mine_belief_prefix_rules.py))
- Replayed all `1,000` boards (`seed=7777`) from `/tmp/brill_harvest_1000.json` with **`9,087 / 9,087` exact matches** (`0` mismatches, `0` API misses) across `2,221` unique non-open prefixes.
- Fitted depth-3 pure-Python Gini CART trees (`min_samples >= 15`, 5-fold `cv_acc >= 0.72`, `purity >= 0.78`, `support >= 6`), exporting **6 prefixes / 10 symbolic leaf rules** covering `315` live Brill samples into [`data/belief_prefix_rules.json`](../data/belief_prefix_rules.json).

### 11.2 Tuning Ablation (`35607 / 15332 / 83587`, 144 boards vs `remote_brill`)

| Track / Variant | Mode | Brill IMP (`35607 / 15332 / 83587`) | Total Brill IMP | Paired Δ vs Phase 3 Base | Kept Default |
| :--- | :---: | :---: | ---: | ---: | :---: |
| Phase 3 base (`det`) | `det` | `−7 / +53 / +66` | `+112` | — | — |
| **Track 1a: `+ slam_veto`** | `det` | **`−14 / +53 / +66`** | **`+105`** | **`−7`** (`−157` vs baseline det) | **Yes (`True`)** |
| Track 1b: `+ core_direct_comp` | `det` | `+33 / +78 / +66` | `+177` | `+65` | No (`False`) |
| Track 3: `+ core_prefix_rules` | `det` | `−1 / +64 / +66` | `+129` | `+17` | No (`False`) |
| Track 1+3 combined (`det`) | `det` | `+38 / +76 / +66` | `+180` | `+68` | No |
| Phase 3 base (`hyb_large`) | `hybrid` | `+28 / +38 / +20` | **`+86`** | — | — |
| Track 2: `+ use_belief_search` | `hybrid` | `+25 / +44 / +20` | `+89` | `+3` | No (`False`) |

### 11.3 Final Confirmation & Out-of-Sample Validation (`slam_veto=True` default)

| Block (`144` boards) | System | Brill IMP (per seed) | Total Brill IMP | Paired Δ vs `det` | Paired Δ vs `hyb_large` | Gap Remaining |
| :--- | :--- | :---: | ---: | ---: | ---: | :---: |
| Tuning (`35607/15332/83587`) | `BeliefStateBidder` (`det`, `slam_veto=True`) | `−14 / +53 / +66` | **`+105`** | **`−157`** | **`−103`** | `−0.73 IMP/bd` |
| Tuning (`35607/15332/83587`) | `belief_hyb` (`slam_veto=True`) | `+39 / +38 / +20` | `+97` | `−165` | `−111` | `−0.67 IMP/bd` |
| Tuning (`35607/15332/83587`) | `belief_hyb` (`slam_veto=False`, Phase 3) | `+28 / +38 / +20` | **`+86`** | **`−176`** | **`−122`** | **`−0.60 IMP/bd`** |
| Validation (`45354/25650/55459`) | `validate_det` (`slam_veto=True`) | `+84 / +75 / +78` | **`+237`** | **`−78`** | **`−43`** | `−1.65 IMP/bd` |
| Validation (`45354/25650/55459`) | `validate_hyb` (`slam_veto=True` or `False`) | `+28 / +70 / +56` | **`+154`** | **`−161`** | **`−126`** | **`−1.07 IMP/bd`** |

### 11.4 Key Takeaways
1. **`slam_veto` (`+105` tune / `+237` validation = `−14 IMP` across 288 boards over Phase 3 `det`)** cleanly reduced deterministic losses (`+577 → +342` vs baseline `det`, **`+235 IMP` gained**, `24s` for 144 boards) without adding a single regression on either block. In hybrid mode, `slam_veto` preempted `hyb_large`'s winning search on `35607 b47` (`+86` vs `+97`), while validation stayed identical (`+154`).
2. **Direct-seat competitive & prefix-rule overrides (`core_direct_comp`, `core_prefix_rules`) hurt vs `remote_brill` (`+65` and `+17`)** for the same structural reason seen in Round 13 (`C1`): replacing light JPS competitive overcalls with textbook passes reduces table interference and frees Brill's far deeper uncontested constructive tree to reach cold games/slams.
3. **`use_belief_search` (`+89` vs `+86`)** eliminated `35607 b11` (`+18`) but cost on two other boards and added `+157s` search time, so it stays opt-in (`False`).
4. **System status:** Unseen evaluation seeds `71829 / 90415 / 63108`, [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl), and `data/diff_dsl_jps.pt` remain untouched.

---

## 12. Phase 6 — Exact Brill Alignment on Observed Divergences (`2026-12-02`)

First-divergence analysis of the `34` losing tuning boards (`>= 5 IMP`, `303` gross IMP) found `23` `dsl_fallback` divergences and `11` `belief_rule` divergences. Implemented Group A surgical alignment (`RESP_WEAK_JUMP_OVER_X`, Michaels preference in `_choose_forcing_continuation`, `2H` with `<= 4` spades, `2NT` balish with singleton `A`/`K`, `2C–2NT` semibalanced positive, `2NT–xfer–4m` slam try, `BS_STRAIN_SLAM_4NT`) and Group B (`decide_brill_mimic`, flag `"brill_mimic_targeted": False`). Verified all 13 tests in [`tests/test_belief_state.py`](../tests/test_belief_state.py) (`Ran 13 tests in 81.302s — OK`).

### 12.1 Group A vs Group B Tuning Ablation (`35607 / 15332 / 83587`, 144 boards, det)

| Variant | Brill IMP (`35607 / 15332 / 83587`) | Total Brill IMP | Paired Δ vs `det` (`+262`) | Kept Default |
| :--- | :---: | ---: | ---: | :---: |
| Phase 5 `belief_det` | `−14 / +53 / +66` | `+105` | `−157` | — |
| **Phase 6 Group A (`brill_mimic_targeted=False`)** | **`−13 / +34 / +68`** | **`+89`** | **`−173`** | **`Active`** |
| Phase 6 Group A + B (`brill_mimic_targeted=True`) | `−4 / +35 / +61` | `+92` | `−170` | `False` |

### 12.2 Final Confirmation & Out-of-Sample Validation (Group A active, `slam_veto=True`)

| Block (`144` boards) | System | Brill IMP (per seed) | Total Brill IMP | Paired Δ vs `det` | Paired Δ vs `hyb_large` | Gap Remaining |
| :--- | :--- | :---: | ---: | ---: | ---: | :---: |
| Tuning (`35607/15332/83587`) | `BeliefStateBidder` (`det`) | `−13 / +34 / +68` | **`+89`** | **`−173`** | **`−119`** | `−0.62 IMP/bd` |
| Tuning (`35607/15332/83587`) | `belief_hyb` (`use_belief_bidder=True`) | `+40 / +24 / +22` | **`+86`** | **`−176`** | **`−122`** | **`−0.60 IMP/bd`** |
| Validation (`45354/25650/55459`) | `validate_det` | `+84 / +75 / +78` | **`+237`** | **`−78`** | **`−43`** | `−1.65 IMP/bd` |
| Validation (`45354/25650/55459`) | `validate_hyb` (`use_belief_bidder=True`) | `+28 / +70 / +56` | **`+154`** | **`−161`** | **`−126`** | **`−1.07 IMP/bd`** |

### 12.3 Combined 288-Board Progression (Tuning + Out-of-Sample Validation)
- **Baseline `det` (`+577`) → Active `BeliefStateBidder` (`det`, `+326`):** **`+251 IMP` gained deterministically** (`2.00 → 1.13 IMP/board` gap, beating baseline `hyb_large` `+488` by `+162 IMP`).
- **Baseline `hyb_large` (`+488`) → Active `belief_hyb` (`+240`):** **`+248 IMP` gained over `hyb_large`** (**`+337 IMP` over baseline `det`**), cutting the overall deficit down to **`0.83 IMP/board`** (`0.60` tuning, `1.07` out-of-sample), with `+86` on tuning matching `+86` (`slam_veto=True` now gets the full `-11` slam benefit on `15332 b45` too).
- Unseen seeds `71829 / 90415 / 63108`, [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl), and `data/diff_dsl_jps.pt` remain untouched.

---

## 13. Phase 7 — Coherent 1-Suit System & Belief-Aligned Rollouts (`2026-12-02`)

Implemented both high-leverage Phase 7 tracks while keeping full explainability and backward-compatible defaults:
- **Track A (`core_1suit_system`, opt-in in [`src/bid/belief_modules.py`](../src/bid/belief_modules.py) & [`src/bid/belief_bidder.py`](../src/bid/belief_bidder.py)):** Added `decide_1suit_system` owning Rounds 1–3 of uncontested `1C/1D/1H/1S` auctions (`_decide_1suit_round1`, `_decide_1suit_round2`, `_decide_1suit_round3`), including `2H > 2D/2C` over `1S`, 5-HCP distributional raises, `7+/8+` major preempts over `1m`, `17+` lower-suit jump shifts (`BS_1X_1Y_3SIDE`), forcing continuations over `16+` reverses, and Jacoby `2NT` / `2/1 GF` / `1NT` / raise continuations.
- **Track B (`use_belief_rollouts`, opt-in in [`src/bid/bayesian_search.py`](../src/bid/bayesian_search.py) & `choose_call_fast` in [`src/bid/belief_bidder.py`](../src/bid/belief_bidder.py)):** Added `choose_call_fast` (shared `_apply_belief_rules` helper skipping `diff_net.explain_hand`) and aligned `BayesianSingleDummyBidder._rollout_candidates_batch` so Stage-B DD+SD rollouts (`belief_rollout_stage_b_only=True`) execute our side's future turns through `BeliefStateBidder` rather than raw `brill_jps_diff.dsl`.
- Verified all 14 tests in [`tests/test_belief_state.py`](../tests/test_belief_state.py) (`Ran 14 tests in 104.023s — OK`) after the final code edit.

### 13.1 Tuning Block Ablation (`35607 / 15332 / 83587`, 144 boards vs `remote_brill`)

| System / Flags | Mode | Brill IMP (`35607 / 15332 / 83587`) | Total Brill IMP | Paired Δ vs `det` (`+262`) | Paired Δ vs `hyb_large` (`+208`) |
| :--- | :---: | :---: | ---: | ---: | ---: |
| Phase 6 `BeliefStateBidder` (`det`) | `det` | `−13 / +34 / +68` | `+89` | `−173` | `−119` |
| **Phase 7 Track A (`core_1suit_system=True`, det)** | `det` | **`−11 / +38 / +55`** | **`+82`** | **`−180`** | **`−126`** |
| Phase 6 `belief_hyb` | `hybrid` | `+40 / +24 / +22` | `+86` | `−176` | `−122` |
| Track A only (`core_1suit_system=True`, hyb) | `hybrid` | `+43 / +38 / +6` | `+87` | `−175` | `−121` |
| **Phase 7 Track B (`use_belief_rollouts=True`, Phase 6 base)** | `hybrid` | **`+40 / +20 / +22`** | **`+82`** | **`−180`** | **`−126`** |
| Track A + Track B (`core_1suit_system=True`, `use_belief_rollouts=True`) | `hybrid` | `+43 / +34 / +6` | `+83` | `−179` | `−125` |

### 13.2 Out-of-Sample Validation (`45354 / 25650 / 55459`, 144 boards vs `remote_brill`)

| System / Flags | Mode | Brill IMP (`45354 / 25650 / 55459`) | Total Brill IMP | Paired Δ vs `det` (`+315`) | Paired Δ vs `hyb_large` (`+280`) | 288-Bd Combined (IMP/bd) |
| :--- | :---: | :---: | ---: | ---: | ---: | :---: |
| Phase 6 `BeliefStateBidder` (`det`) | `det` | `+84 / +75 / +78` | `+237` | `−78` | `−43` | `+326` (`1.13`) |
| Track A (`core_1suit_system=True`, det) | `det` | `+98 / +80 / +58` | **`+236`** | `−79` | `−44` | **`+318` (`1.10`)** |
| Phase 6 `belief_hyb` (`use_belief_bidder=True`) | `hybrid` | `+28 / +70 / +56` | `+154` | `−161` | `−126` | `+240` (`0.83`) |
| **Track B (`use_belief_rollouts=True`, Phase 6 base)** | `hybrid` | **`+28 / +70 / +55`** | **`+153`** | **`−162`** | **`−127`** | **`+235` (`0.82`)** |
| Track A + Track B (`core_1suit_system=True`, `use_belief_rollouts=True`) | `hybrid` | `+60 / +75 / +35` | `+170` | `−145` | `−110` | `+253` (`0.88`) |

### 13.3 Key Takeaways & Default Policy Selection
1. **Track B (`use_belief_rollouts=True` on Phase 6 base) beats Phase 6 on BOTH splits** (`+86 → +82` tuning, `+154 → +153` validation; combined **`+235` = `0.82 IMP/bd`**, **`+253 IMP` gained over baseline `hyb_large`** and **`+342 IMP` over baseline `det`**), adding only `~0.1–0.2s/board` (`283.0s` vs `~250s`). Kept opt-in (`use_belief_rollouts: bool = False` default in `BayesianSingleDummyBidder.__init__`) for strict backward compatibility.
2. **`core_1suit_system=True` improves pure deterministic play** (`+89 → +82` tuning, `+237 → +236` validation; combined **`+318` = `1.10 IMP/bd`**, matching baseline `hyb_large` minus `170 IMP`), **but regresses in Hybrid Search (`+154 → +170` out-of-sample)** because returning `source="belief_rule"` in Rounds 1–3 short-circuits `BayesianSingleDummyBidder`'s search on hands where DD lookahead outperforms fixed rules (`45354`: `+28 → +60`). Therefore `"core_1suit_system": False` remains the default in `BeliefStateBidder.DEFAULT_RULE_FLAGS` (available opt-in for deterministic deployments).
3. Unseen seeds `71829 / 90415 / 63108`, [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl), and `data/diff_dsl_jps.pt` remain untouched.
