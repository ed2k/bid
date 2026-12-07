# Slam Bidding Plan — Reachability + Interference

Status: milestone 1 implemented behind default-off flags; milestones 2–4 proposed.

## 1. Goal

Close the slam gap against remote Brill without loosening the rest of the
system. Success is measured on fresh, unseen seeds with paired
`team_match.py` + `paired_diff.py`:

- **≥ 20 IMP paired gain** over 144 unseen boards,
- **non-zero slam-rule firing** (4NT / 5NT / 6+ by our side),
- no regression on non-slam boards.

Do not tune on inspected seeds. Keep the consolidated big-loss record in
`data/brill_big_losses.json`.

## 2. What the data says

From `docs/CURRENT_GAP_CHECK.md` and `data/brill_big_losses.json`:

- The DSL already contains **29 slam-related rules, 37 `4NT` rules, 18 `5NT`,
  17 `6NT`**, but across the 144-board match our side made **one** slam call
  and Brill made **22**.
- The report's conclusion: *"The rules are not missing — the auction paths
  diverge before the sequence-specific slam conditions can match."*
- In the 49 big-loss boards, **two were genuine missed slams worth +26 IMP**
  (`44256/37` +12, `44256/42` +14), both contested. `28146/11` is the
  opposite failure: our EW overbid to `6S` and went down four (+11 IMP to
  Brill), while Brill's EW stopped in `2NT`. It is an overbidding problem, not
  a missed slam, and is tracked separately:

| board | Brill | ours | diagnosis |
|---|---|---|---|
| 44256/37 | `1NT-(2S)-3D-3NT-6D` | `1NT-P-2C-P-2D-P-3NT` | missed diamond slam |
| 44256/42 | `4H-P-4NT-P-5H-P-6H` | `1H-2H-2S-P-P-P` | missed heart slam |
| 28146/11 | `2NT` by EW | `6S` by EW, down 4 | our overbid |

This is primarily a **reachability + interference** problem, not a “write more
slam rules” problem; the third board adds a **safety** constraint so the
corridor cannot turn a marginal 31-HCP game into a hopeless slam.

## 3. Root causes

1. **Slam rules are prefix-scoped, not state-scoped.** The `.tdsl` reaches slam
   branches only through exact prefixes such as `1NT → 2NT → 4NT`. The flat
   `.dsl` `P1_RKCB_*` rules are high priority but sit behind `conv_state`; if
   the exact prefix never appears they are dead code.
2. **`conv_state` only looks at the last two calls.** `eval_conv_state_cpu`
   (`src/bid/conventions_fsm.py`) sets `RKCB_ASK` only when partner's last call
   is `4NT`, and `RKCB_RESP` only when our last call is `4NT` and partner's is
   `5C–5S`. Any interference over `4NT` breaks the state instantly.
3. **The control-cuebid state is computed but unused.** `CONV_CONTROL_CUEBID`
   (`conv_state == 14`) has **zero rules** in `system/brill_jps_diff.dsl`.
   States `11` and `13` are also empty. The “show controls, then ask” corridor
   does not exist in the rule file.
4. **`4NT` is overloaded.** `conv_state == 5` treats any partner `4NT` after a
   suit bid as RKCB, including quantitative auctions. The tree separately has
   quantitative `NT_Q4_*` rules. Without an explicit `4nt_intent`, the layers
   disagree.
5. **The existing slam code is switched off or not in the default engine.**
   `decide_slam_rkcb` (`src/bid/belief_modules.py`) already implements 0314
   answers, follow-ups and a 31+ HCP uncontested probe, but `core_slam_rkcb`
   defaults to `False`, and `BeliefStateBidder` is not the default engine in
   `seat_api.py` / `team_match.py`.
6. **`slam_veto` is too aggressive in competition.** It can pass when combined
   max HCP < 31 even after we have shown a fit and the opponents jammed us,
   turning a contested slam try into a pass-out.

## 4. Proposed architecture: a slam corridor

Do not add another layer of prefix rules. Drive one **semantic state machine**
from the whole auction, then expose it to both the belief layer and a small set
of state-keyed DSL rules.

```
fit?            agreed_suit != NONE, or my_len + partner.min_len >= 8
strength?       comb_lo = hcp + partner.hcp_lo
slam zone       comb_lo >= 31, or comb_lo >= 29 with shortness/controls
                grand zone: comb_lo >= 35, 5 keycards, trump Q
  ↓
try             cheapest control cuebid, or 4NT RKCB if trump agreed
  ↓
ask 4NT         intent = RKCB only if trump is a suit; else quantitative
  ↓
answer          0314: 5C=0/3, 5D=1/4, 5H=2/5 no Q, 5S=2/5 + Q
                interference: DOPI (below)
  ↓
queen/king ask  5NT = trump Q ask; 6x = king ask
  ↓
place/signoff   6M/6m/6NT, 7M/7NT, or 5M/5m/5NT
```

The corridor is a **semantic gate**, not a new prefix. It must be reachable
from any auction that establishes a fit and the required strength/controls.

### Where it lives

- `src/bid/conventions_fsm.py` — history-only helpers:
  `classify_4nt_intent`, `rkcb_interference`, `detect_forcing_pass`,
  `dopi_response`, `decode_dopi_response`.
- `src/bid/features.py` — `BridgeFeatures.extract_slam_state(history, seat)`;
  deliberately *not* part of the 129-column vector.
- `src/bid/belief_state.py` — `four_nt_intent`, `rkcb_interfered`,
  `rkcb_interference_call` on `AuctionBeliefState`; `forcing_pass` in
  `for_seat()`.
- `src/bid/belief_modules.py` — `decide_slam_rkcb` (answers + follow-up +
  DOPI + implicit-trump inference), `decide_slam_corridor`,
  `decide_control_cuebid`, and `decide_slam_veto` (competitive relaxation).
- `system/brill_jps_diff.dsl` / `.tdsl` — add a few **state-keyed** rules
  (`conv_state == 14`, explicit `four_nt_intent == 'RKCB'`, forcing pass),
  not more prefix copies.

## 5. Milestone 1 (implemented, default-off)

History-level state that makes later milestones safe:

1. `classify_4nt_intent`: `RKCB | QUANTITATIVE | MINORS | NONE`.
   - suit agreement before the `4NT` → `RKCB`
   - `1NT` opening and no suit agreement → `QUANTITATIVE`
   - our side has not bid and opponents opened `4H/4S` → `MINORS`
2. `rkcb_interference`: detects an opponent bid at the 5-level after a RKCB
   `4NT`, returning the interference call.
3. `CONV_RKCB_INTERFERED = 15` in the CPU and GPU `conv_state` machines.
4. `detect_forcing_pass`: true only at the seat on turn, when our side has
   shown a slam try and the last call is an opponent bid at the 5-level.
5. **DOPI** in `decide_slam_rkcb`:
   - `X` = 0 or 3 keycards,
   - `P` = 1 or 4,
   - cheapest two steps above the overcall = 2 or 5 without / with the trump Q.
   The asker decodes the DOPI answer and places `5M / 6M / 7M`.
6. `decide_slam_veto` no longer converts a contested 6+ bid into a pass when
   `forcing_pass` or `rkcb_interfered` is true and we have a fit with ≥ 4
   controls.

`core_slam_rkcb` remains `False` by default, so the current engine is
unchanged until the validation gate passes.

### Why DOPI and not ROPI

DOPI is chosen for one consistent implementation. ROPI (double = 1/4, pass =
0/3) is a documented alternative but must not be mixed with DOPI in the same
partnership; `dopi_response` / `decode_dopi_response` are the single source of
truth.

## 6. Milestones 2–4

### Milestone 2 (implemented, default-off)

- `decide_slam_corridor` (`core_slam_corridor`): from an agreed fit of **9+
  cards** in the slam zone, overrides only a non-forcing signoff (pass or game
  below slam) and chooses the cheapest of `4NT` RKCB and a control cuebid. It
  never overrides an existing slam try, a DOPI/forcing-pass spot, or a call
  above `4NT`. The 9-card gate is what stops a marginal 31-HCP 8-card fit
  (`28146/11`-style) from being pushed to a hopeless slam.
- `decide_slam_rkcb` now infers the trump when the fit is implicit: after a
  RKCB `4NT`, it uses the last suit our side bid before the ask (e.g.
  `1H-(2H)-2S-P-3H-P-4NT` asks in hearts, not the last natural suit spades).
  This makes the 0314 response and the follow-up placement fire on auctions
  the prefix-scoped DSL cannot reach.
- The follow-up places a small slam with four keycards and a 9+ card fit even
  without the trump queen. Requiring five keycards or the queen was leaving
  cold slams on the table (`44256/42`, `515151/45`).
- `decide_control_cuebid` (`core_control_cuebid`): after partner cuebids a
  side suit at the 3/4 level, shows the cheapest side control, then `4NT`
  RKCB, then signs off in the agreed strain. It refuses `4NT` with fewer than
  four controls unless combined strength is already 31+.
- Both modules are wired into `BeliefStateBidder` **after** `core_slam_rkcb`
  and **before** `slam_veto`, and both flags default to `False`.
- Covered by `tests/test_slam_corridor.py` and `tests/test_slam_interference.py`.
- `decide_quantitative_4nt` (`core_quantitative_4nt`): answers partner's
  **quantitative** `4NT` with `6NT` on a maximum (16+ HCP, or a good 15 with
  four controls) and pass on a minimum. `classify_4nt_intent` already
  separates quantitative from RKCB, but the base DSL still has prefix-scoped
  `P1_RKCB_*` responses that match auctions such as `1S-3NT-4NT` and answer in
  a suit the partnership never agreed. On `90415/9` this turned a failing `6H`
  into a making `6NT` (13 tricks, 33 combined HCP) for an 18 IMP swing; on
  `60101/28` the good-15 acceptance recovered a further 11 IMP. The module
  only acts when partner made a `QUANTITATIVE` `4NT`; RKCB asks still go
  through `decide_slam_rkcb`.
- The `conv_state == 14` DSL rules and the `four_nt_intent`-guarded DSL rules
  are **deferred** until the modules pass the paired match gate; adding live
  DSL rules now would bypass the default-off guardrail.

### Milestone 3 — forcing pass + competitive cuebids

- Treat pass as forcing after our slam try and their 5-level bid; partner must
  double or bid on. (The forcing-pass state and veto relaxation landed in
  milestone 1; the competitive cuebid/penalty routing is still open.)
- Cuebid of their suit = control-showing/asking; `X` = penalty/lead-direction,
  using `opp_natural_suits` + `agreed_suit`.
- Keep the corridor alive after interference instead of falling back to `PASS`.


### Milestone 4 — mining and thresholds

- Harvest every Brill auction containing `4NT` / `5NT` / `6+`, including
  `requires` strings.
- Label each decision by semantic class (`ASK`, `ANSWER_0_3`, `ANSWER_1_4`,
  `QUEEN_ASK`, `PLACE_6`, `PLACE_7`, `SIGNOFF_5`, `DOUBLE`, `PASS_FORCING`).
- Mine only the **ask-side** thresholds (`comb_lo`, controls, fit, shortness,
  trump quality) with monotonic constraints, conditioned on corridor state,
  not exact prefix.
- Do **not** learn the answer layer: it is the deterministic 0314 + DOPI table.
- Split uncontested vs contested; the contested slice is the target.

## 7. Measurement and audit

`research/team_match.py` now accepts `--belief-a` / `--belief-b` and repeatable
`--rule-flag NAME=BOOL`, and reports **slam calls (`4NT`/`5NT`/`6+`)** for both
sides. A candidate/control pair can therefore be run on the same deals and
cache without changing any default.

A deeper audit (still future work) should also report:

- count of states in the slam zone (fit + `comb_lo`/controls),
- split by uncontested/contested and by `conv_state`,
- reach rate: how often a slam-zone state is followed by a slam try,
- conversion: how often a slam try reaches a making slam.

This distinguishes “never reach the corridor” from “reach it and choose
wrongly”, which the aggregate firing counts cannot.

## 8. Evaluation gates

- **Unit:** 0314 steps, trump Q, DOPI, forcing pass, cuebid control,
  `4nt_intent` disambiguation, `conv_state` CPU/GPU parity, veto not firing on
  legitimate contested slams. (`tests/test_slam_interference.py` covers
  milestone 1.)
- **Offline:** replay the 144 boards; require slam reach rate up and non-slam
  boards unchanged.
- **Online:** paired `team_match.py` + `paired_diff.py` on **≥ 144 unseen
  boards**; require **≥ 20 IMP paired gain** and non-zero slam firing.
- **Guardrails:** flags default-off, deterministic, no DDS at inference,
  explanations via `BeliefBidExplanation`.

## 9. Risks

- **Over-bidding in the slam zone.** Gate the corridor on `comb_lo`, controls
  and fit; keep `slam_veto` on for uncontested blasts and relax it only in
  competition.
- **`4NT` ambiguity.** `classify_4nt_intent` is now fixed and
  `decide_quantitative_4nt` answers the quantitative branch, so the
  quantitative and RKCB layers no longer fight. Do not add another `4NT` rule
  without routing it through the same intent check.
- **DOPI/ROPI drift.** One partnership, one scheme; all responses go through
  `dopi_response` / `decode_dopi_response`.
- **Belief-layer only.** Milestone 1 is not live in `seat_api.py` /
  `team_match.py` until `core_slam_rkcb` is enabled and validated.

## 10. Immediate next step

The `team_match.py` CLI now accepts `--belief-a` / `--belief-b` and repeatable
`--rule-flag NAME=BOOL`, so a candidate can be run without changing any default:

```bash
python3 research/team_match.py --remote-a \
  --a system/brill_jps_diff.dsl --b system/brill_jps_diff.dsl \
  --belief-b \
  --rule-flag core_slam_rkcb=true \
  --rule-flag core_control_cuebid=true \
  --rule-flag core_slam_corridor=true \
  --rule-flag core_quantitative_4nt=true \
  --boards 48 --seed <unseen> \
  --cache /tmp/slam_unseen_cache.json --dump /tmp/slam_candidate_<seed>.json
```

Run the same command without the four `--rule-flag` arguments for the control,
then `research/paired_diff.py candidate control`. Because remote Brill is on A,
the dump's IMP is Brill's net; `paired_diff.py` now reports the candidate's
gain directly, so a **positive paired delta means the candidate gained**.

The first 144-board gate on `71829 / 90415 / 63108` produced **zero change**:
the corridor never fired because its `comb_lo >= 31` lower-bound gate is almost
never met by an agreed 9-card fit, and the three deals with 31+ actual HCP and
a 9-card fit never showed the fit in the auction. The `core_quantitative_4nt`
module then fixed `90415/9` (`1S-3NT-4NT-6NT`, +1470 instead of `6H` down) for
a **18 IMP** paired gain on that seed, but the other two seeds were unchanged.

A second gate on `60101 / 60102 / 60103` gave **+13 IMP** with the original
16-HCP acceptance, then **+24 IMP** after the good-15 rule: `60101/14` gained
21 IMP from `decide_slam_rkcb` (stopping in a making `5D` instead of the base
DSL's failing `6S`) and `60101/28` gained 3 IMP from accepting a good 15 with
`6NT`. `60102` and `60103` were unchanged.

The fresh-seed gate on `70101 / 70102 / 70103` then produced **0 IMP, 0 moved
boards, 0 module firings**. The `60101` gain did not replicate. An audit of
`70103` (Brill made 10 slam calls, we made 0) found only one corridor call
with an agreed 9-card fit, and it was already at the 5-level. The conclusion
is that the remaining gap is **reachability in the base system**: our auctions
hide 3-card fits behind `1NT`/`2NT`/`3NT` and rarely make a slam try, so the
state-keyed modules never get a decision to make. The gate therefore **fails**,
and no live `conv_state == 14` DSL rules are added.

The reachability fix has two parts:

1. `decide_slam_rkcb` now probes 4NT on a 9+ fit when the asker has 16+ HCP,
   five or more trumps and **three or more keycards**, instead of requiring
   31+ combined HCP. The keycard gate is essential: on `70103/3` a 16-HCP
   `1H-3H` hand with only one keycard asked 4NT, got the 5S response and was
   stranded in a failing 6C. Requiring three keycards keeps that hand in 4H.
   The probe now reaches `6S` on `70103/6` (`1S-3S-4NT-5D-6S`, +1430) for a
   **13 IMP** gain.
2. `decide_strong_2c` now invites 6NT over `2C-2NT-3NT` with a maximum
   positive (10+ HCP). `70103/35` reaches `6NT` making seven (+1470) instead
   of passing 3NT, worth **15 IMP**.

The 3-card limit raise that makes the fit visible comes from
`core_suit_1_resp`, which is validated together with the slam modules.
On the inspected seeds the combined candidate (five flags) scored
`70101 +14`, `70102 -4`, `70103 +22`, for **+32 IMP over 144 boards**.
The gain is still concentrated in three boards (`70103/3`, `70103/6`,
`70103/35`), with `70103/10` losing 11 IMP because
`core_suit_1_resp` changes a competitive response.

The fresh-seed gate on `80101 / 80102 / 80103` then came in at **+28 IMP over
144 unseen boards** (`80101 +14`, `80102 +6`, `80103 +8`; paired mean +0.194,
t +1.24) with 9 moved boards.  The gain is mostly the quantitative `4NT`
intent module correcting base-DSL RKCB answers:

- `80101/30` — base system treated South's quantitative `4NT` after Stayman
  as RKCB, answered `5S`, and played 5S (+480).  The candidate's `6NT` made
  (+990) for **+11 IMP**.
- `80103/33` — base system drove to a failing `6D` (−300) after a
  quantitative `4NT`; the candidate passed `4NT` making (+660) for **+14 IMP**.

The 9+ fit probe also fired on the fresh set.  The gate therefore **passes**
(≥20 IMP and non-zero slam firing).

### Independent rerun and attribution

A second unseen gate on `90101 / 90102 / 90103` scored **+36 IMP over 144
boards** (`90101 +25`, `90102 +13`, `90103 −2`; mean +0.250, t +1.41), so the
improvement replicates.  Running the arms separately on both gates gives:

| gate | all five flags | slam flags only | `core_suit_1_resp` only |
|---|---:|---:|---:|
| `80101-80103` | +28 | +21 | +7 |
| `90101-90103` | +36 | 0 | +36 |
| **combined (288)** | **+64** | **+21** | **+43** |

Both components contribute and the arms are additive.  The slam flags carry
the quantitative-`4NT` wins on the first gate; on the second gate neither side
made a slam call and the whole gain is response improvements:

- `90101/2` — control `1S-2D-2S-3NT` −100; candidate `1S-1NT-2H-4H` +420
  (**+11 IMP**).
- `90102/14` — control `1D-2D-3NT` −200; candidate `1D-1S-3S-4S` +650
  (**+13 IMP**).

The slam layer is therefore real but still seed-dependent; the larger and
more general win is `core_suit_1_resp`.  That module is the strongest lever
found so far (+43 over 288 unseen boards) and is the natural candidate to
promote to default-on in a separate change, with the slam flags kept additive
behind their own gate.

Replay status on the observed big-loss boards (candidate side):

- `44256/37` — still `1NT-P-3NT-P-P-P`: the base NT response never shows the
  7-card diamond suit, so there is no fit for the slam layer to find. This is
  an NT-continuation issue, not a slam-convention issue.
- `44256/42` — fixed: `1H-(2H)-2S-P-3H-P-4NT-P-5H-P-6H`, matching Brill.
- `28146/11` — not a missed slam; our EW overbid to `6S` down four. The
  corridor's 9-card-fit gate now suppresses that class of overbid.

The paired gate passed, so the `conv_state == 14` cuebid rules and
`four_nt_intent == 'RKCB'`-guarded state-keyed rules can now be added to
`system/brill_jps_diff.dsl` (and the `.tdsl` regenerated).

### Gate 5-7: the slam layer starves; `1M-1NT` is the recurring gap

Three more unseen gates (`100101-100103`, `110101-110103`, `120101-120103`)
scored **+16, +23 and −10 IMP**, so the improvement does not replicate
reliably.  The attribution is the important part:

| gate | all five flags | slam flags only | response only |
|---|---:|---:|---:|
| `100101-100103` | +16 | 0 | +16 |
| `110101-110103` | +23 | −10 | +33 |
| `120101-120103` | −10 | 0 | −10 |
| **combined (432)** | **+29** | **−10** | **+39** |

The slam layer made only one move across these 432 boards: `110101/10`
bid RKCB from a 9-card fit with only two keycards and turned a making 4S
(+420) into a failing 5S (−50).  `decide_slam_corridor` now applies the same
3-keycard floor as `decide_slam_rkcb`, and the replay stays in 4S.  `slam-only`
is therefore neutral on the later gates.  The remaining slam gap is
reachability: on `120103` Brill made eight slam calls and we made none.

The response layer is the only thing moving boards, and its gains are not
robust (pooled response-only **+82 over 720 unseen boards**, about +16/144).
Two board patterns explain most of the losses:

1. **`1M-1NT` continuation.**  `100101/39` (12 HCP, 6 hearts jumped to 4H
   over 1NT, down), `120101/0` (13 HCP, 5 spades passed 1NT, down three) and
   `120103/37` (13 HCP, 5 spades rebid a 4-card heart suit over 1NT, down
   three).  The base system has no sound rule for opener's rebid after a
   semi-forcing 1NT.
2. **Three-card limit raise.**  `120103/34` raised 1S to 3S on a 5-3 fit
   with 11 HCP opposite 12, and went down in 4S.  The 3-level limit raise
   should require four trumps; with three trumps bid 2M.

Concrete next change (implemented, default-off):

- A `1M-1NT` opener-rebid module now lives in `decide_opener_rebid_game`
  (`core_opener_rebid_game`): 5+ trumps and 12-14 HCP -> 2M; 6+ trumps and
  16-17 total -> 3M; 18+ total or 7+ trumps -> 4M; 15-17 balanced -> 2NT;
  18+ balanced -> 3NT.  It never passes 1NT or jumps to 4M with a 12-14 HCP
  five-card major, and it deliberately overrides a base pass *or* overjump.
- The 3-card raise branches in `core_suit_1_resp` and `core_1suit_system`
  now bid 2M; 3M is reserved for 4+ trumps.  The old `BS_1M_LIMIT_3M_3` rule
  is gone.
- Both remain default-off until they clear the paired unseen-seed gate; the
  candidate flag set is `core_opener_rebid_game=true` + `core_suit_1_resp=true`.
- Keep `core_suit_1_resp` default-off until those two rules make it net
  positive; the pooled evidence does not justify promoting it yet.

### Gate 8: P2/P3 fail; P2 is neutral, the response module carries the loss

The combined candidate (`core_opener_rebid_game=true` + `core_suit_1_resp=true`)
scored **−23 IMP over 144 paired unseen boards** (`170101-170103`: −14 / −6 /
−3, all 95% CIs overlapping zero), so neither module was promoted.
Decomposing the arms on the same seeds (control = default belief flags) gives:

| arm | total (144) | t |
|---|---:|---:|
| `core_opener_rebid_game` only (P2) | **+1** | +0.08 |
| `core_suit_1_resp` only (P3) | **−30** | −1.85 |
| both | **−23** | −1.17 |

P2 fires rarely — twice in 1,227 local decisions across the 144 boards — and
is effectively neutral; the response module carries the noise and the loss,
consistent with its earlier failure to replicate.  Both stay default-off.  The
P3 correctness fix (three trumps -> 2M, never 3M) is kept behind the flag
because the board evidence is unambiguous, but promoting `core_suit_1_resp`
needs a genuinely positive fresh-seed gate first.

`110101/45` (18 HCP balanced over 1H forced 2D instead of natural 2NT) is
fixed by deferring strong balanced no-fit hands to the base system, and
`100101/45` replays as `1H-2NT-3S-4NT-5C-6H` (+1010).  That fix is kept, but
it is not enough to carry a gate by itself.
