# Boards 9–16 Remote Brill Play-Analyze-Improve Loop

This document continues the automated postmortem improvement cycle from [POSTMORTEM_8BD_IMPROVEMENT_LOOP.md](file:///Users/admin/Documents/GitHub/bid/docs/POSTMORTEM_8BD_IMPROVEMENT_LOOP.md) across the next 8 duplicate boards (**Boards 9–16, `--seed 90210`**), comparing our hybrid candidate (`BeliefStateBidder` on `system/brill_jps_diff.tdsl` with `data/bridge_llm_brill_2500.pt` fallback + `HybridPlayPlayer(num_worlds=6)`) against `RemoteBrill` (`data/brill_full_match_cache.json`).

---

## 1. Executive Summary & Scoreboard

On Boards 9–16, the post-Round-1 baseline posted `+3` DD Bidding IMPs (`+0.38`/bd) but dropped `-25` Card-Play IMPs (`-3.12`/bd) for **`-22` Total IMPs (`W/L/T = 1/6/1`)**. Automated postmortem analysis surfaced four clean, generalizable bugs:
1. A belief-state bug in `src/bid/belief_state.py` misclassifying simple 2-level competitive overcalls after an opponent raise (e.g., `1D - PASS - 2D - 2H` on Board 13) as weak jump overcalls (`5–10` HCP, `6+` cards).
2. Early critical declarer sample boosting (`>= 16` worlds) being restricted solely to leads (`not ctx.trick`), missing trick-3 tenace plays such as `AQ7` over dummy's `JD` lead in `4S` (Board 11, `-12` IMPs).
3. No tie-breaker preferring cashable non-trump master winners on mid-hand defensive leads (Board 13, `-4` IMPs).
4. `HybridPlayPlayer` defaulting to `use_suitc=False`, leaving single-dummy SuitC combination unblocking unused on `3NT` diamond leads (Board 9).

Fixing all four flipped Card-Play IMPs from **`-25` to `-10` (`+15` IMP gain)** and moved the Boards 9–16 scoreboard from **`-22` (`-2.75`/bd)** to **`-7` (`-0.88`/bd)** (combined **Boards 1–16** after Round 2: **`+0` IMPs overall** vs `RemoteBrill`, up from `-36` combined before Round 1).

| Metric (Boards 9–16) | Before Round 2 | After Round 2 | Delta |
| --- | ---: | ---: | ---: |
| **Boards (`W/L/T`)** | `8 (1/6/1)` | `8 (1/5/2)` | `-1 L / +1 T` |
| **Total IMPs (mean/bd)** | **`-22` (`-2.75`)** | **`-7` (`-0.88`)** | **`+15` (`+1.87`)** |
| **DD Bidding IMPs (mean/bd)** | `+3` (`+0.38`) | `+3` (`+0.38`) | `0` |
| **Card-Play IMPs (mean/bd)** | **`-25` (`-3.12`)** | **`-10` (`-1.25`)** | **`+15` (`+1.87`)** |
| **Opening Lead Mistakes / Gross IMPs** | `2` / `6` | `2` / `6` | `0` / `0` |
| **Declarer/Dummy Mistakes / Gross IMPs** | `6` / `19` | `5` / `8` | **`-1` / `-11`** |
| **Defense (excl. lead) Mistakes / Gross IMPs** | `3` / `6` | `3` / `4` | `0` / **`-2`** |
| **Consistency Violations (Cand / Opp)** | `3` / `9` | **`2` / `8`** | **`-1` / `-1`** |

### Board-by-Board Summary (Before -> After Round 2)

| Bd | Par | Open (Cand NS) `B -> A` | Closed (Cand EW) `B -> A` | Bid IMP | Play IMP (`B -> A`) | Total IMP (`B -> A`) | Outcome Summary |
| ---: | --- | --- | --- | ---: | ---: | ---: | --- |
| 9 | `-1100` | `4H/W (12/12)` -> `4H/W (12/12)` | `3NT/W (10/12)` -> `3NT/W (10/12)` | `+0` | `-2 -> -2` | `-2 -> -2` | SuitC fixed `T6.1 DT -> 8D`; late `T8 CK`/`T10 DQ` left `10/12` |
| 10 | `-420` | `4H/E (10/10)` -> `4H/E (10/10)` | `3NT/E (9/9)` -> `3NT/E (9/9)` | `-1` | `+0 -> +0` | `-1 -> -1` | Flat (`4H` vs `3NT` minor scoring swing) |
| 11 | `-620` | `4S/E (10/10)` -> `4S/E (10/10)` | `4S/E (9/10)` -> `4S/E (10/10)` | `+0` | **`-12 -> +0`** | **`-12 -> +0`** | Fixed Closed `T3.2 7D -> QD`; clean `10/10` |
| 12 | `+980` | `4S/N (11/12)` -> `4S/N (11/12)` | `4S/S (12/12)` -> `4S/S (12/12)` | `+0` | `-1 -> -1` | `-1 -> -1` | Open `T11.3 CA` vs `CQ` overtrick (`MISSED_SLAM` push) |
| 13 | `+140` | `2H/W (8/7)` -> `2H/W (8/7)` | `3D/N (9/8)` -> `3D/N (8/8)` | `+3` | **`-9 -> -5`** | **`-6 -> -2`** | Fixed `2H` belief bug + Closed `T6.1 SQ -> AH` cash-out |
| 14 | `-420` | `1NT/N (4/5)` -> `1NT/N (4/5)` | `1NT/N (4/5)` -> `1NT/N (5/5)` | `+0` | `+0 -> -2` | `+0 -> -2` | Closed EW `T8.1 ST` switch allowed `5/5` |
| 15 | `+110` | `3H/E (7/7)` -> `3H/E (7/7)` | `2S/S (9/8)` -> `2S/S (8/8)` | `+0` | `-1 -> +0` | `-1 -> +0` | Closed `T7.3 C8` by baseline returned `T1.3 HA` trick |
| 16 | `-400` | `2NT/W (9/8)` -> `2NT/W (9/8)` | `2D/E (12/11)` -> `2D/E (12/11)` | `+1` | `+0 -> +0` | `+1 -> +1` | Flat (`+1` bidding gain on `2NT` vs `2D`) |

---

## 2. Summary of Generalizable Changes

1. **Overcall vs. Weak Jump Overcall Classification (`src/bid/belief_state.py`)**:
   - **Previous behavior**: `_interpret_single_call` checked whether a suit overcall jumped by comparing `lvl` and `st_idx` against `opening` rather than `last_bid or opening`. On `1D - PASS - 2D - 2H`, because `H > D` and `opening == 1D`, `2H` was misclassified as `WEAK_JUMP_OVERCALL (5-10 HCP, 6+ H)`.
   - **Change**: Compute `prev_bid = last_bid or opening` and `cheapest_lvl = prev_lvl if (st_idx > prev_st) else prev_lvl + 1`. Classify any non-preemptive overcall at `lvl == cheapest_lvl` (`1..3`) as natural (`OVERCALL_1_SUIT` / `OVERCALL_2_SUIT`, `10-17` HCP), and trigger `WEAK_JUMP_OVERCALL` **only** when `lvl > cheapest_lvl`.
   - **Change reason**: Eliminates false belief-weight distortions on competitive auctions where responder raised before fourth/second seat overcalled, and removes false `WEAK_JUMP_OVERCALL` consistency violations.

2. **Extend Early Critical Declarer World Boost to Non-Lead Plies (`src/bid/play_hybrid.py`, `choose_card()`)**:
   - **Previous behavior**: `eff_worlds >= 16` for early game/slam/doubled declarer/dummy plays (`len(ctx.played) < 20`) required `and not ctx.trick`, leaving 2nd/3rd/4th-hand tenace decisions at trick 2–5 on `num_worlds=6`.
   - **Change**: Removed `and not ctx.trick` so all early declarer/dummy plays (`ply < 20`) in `4+` level, `3NT+`, or doubled contracts use `>= 16` worlds.
   - **Change reason**: Trick-2/3 finesse and tenace plays (`AQx` over `J`, hold-ups, ducking) face almost as much hidden-card entropy (`26` unseen cards) as declarer leads and regularly decide +/-10–12 IMPs.

3. **Defensive Mid-Hand Master-Winner Cash-Out Tie-Breaker (`src/bid/play_hybrid.py`, `evaluate()` / `_tiebreak_key`)**:
   - **Previous behavior**: When defenders were on lead mid-hand (`not ctx.trick and len(ctx.played) > 0`) and multiple suits tied in DDS expectation across sampled worlds (e.g., cashable `AH/KH` vs passive `QS/JS` on Board 13 Closed `T6.1`), `max()` picked by `Hand.cards` order (`SPADES > HEARTS > DIAMONDS > CLUBS`).
   - **Change**: Added `def_master_lead` (`1` if `is_def_mid_lead` and non-trump `_is_master_in_suit(card, played_set)`, else `0`) directly after `avoid_overtake_partner`.
   - **Change reason**: Only breaks strict DDS ties; when sampled DD worlds show identical expected tricks/score, cashing an obvious non-trump defensive winner avoids letting declarer pitch losers or endplay the defense.

4. **Default `use_suitc=True` on `HybridPlayPlayer` + `--start-board` CLI (`research/eval_bridge_llm.py`, `research/postmortem_report.py`)**:
   - Enabled `use_suitc: bool = True` as `HybridPlayPlayer`'s default so single-dummy `SuitCSolver` combination advice breaks declarer suit-lead ties automatically (configurable via `--no-play-suitc`), and added `--start-board` to `research/postmortem_report.py`.

---

## 3. Detailed Analysis of Boards Needing Improvement

### Board 11 — Closed Room Trick-3 `4S` Tenace (`-12` -> `0` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `3` [Both], Par `-620` `EW 4S`):
  - `NORTH` (HCP 14): `Q.AJ872.KJT3.QJ6`
  - `EAST`  (HCP 16): `AK6432.54.AQ7.K8`
  - `SOUTH` (HCP  4): `J85.K93.9542.T74`
  - `WEST`  (HCP  6): `T97.QT6.86.A9532`
- **Closed Auction** (`RemoteBrill` NS vs Candidate EW): `1H 1S PASS 2S X 4S PASS PASS PASS` -> `4S` by `EAST` (DD `10`, `-620`).
- **Before (Actual Play & Diagnosis)**:
  - `T1`: `S:3H W:6H N:7H E:4H` (North ducked or lost nothing — West played `6H`, South led `3H`, North won `7H`? Wait: North played `7H` -> `T2: N:AH E:5H S:9H W:TH`).
  - `T3`: `N:JD` -> **`E:7D` (`T3.2`, `-12` IMPs!)** `S:9D W:6D`, `T4: N:3D E:AD S:2D W:8D`. Playing low `7D` from `AQ7` allowed North to hold `KT3` over East's `AQ`, forcing East to concede a third trick plus lose the trump promotion / club tempo -> `9/10` (`+100` NS, `-12` IMP swing vs Open `10/10` `-620`). Optimal play was **`DQ`**.
  - **Root cause (`ply 9` diagnostic)**: At `num_worlds=6`, PIMC sampled 6 layouts where East went down in all of them (`AD: u=1.000/ev=-100/mk=0.00/t=9.00`, `QD: mk=0.00`, `7D: mk=0.00`). With `conserve_rank = -rank`, the exact tie picked **`7D`**! At `num_worlds=16`, **38%** of worlds make `4S`: `QD: u=1.000/ev=+172/mk=0.38/t=9.44` crushed `AD` (`ev=+76`) and `7D` (`ev=+29`)!
- **Change Reason & After Result**:
  - Removing `not ctx.trick` from the early-game declarer world boost increased `ply 9` from `6` to `16` worlds.
  - **After Closed Play (`4S/EAST 10/10`, `-620` NS, 0 mistakes)**:
    - `T1`: `S:3H W:6H N:7H E:4H` | `T2`: `N:AH E:5H S:9H W:TH`
    - **`T3`: `N:JD E:QD S:5D W:6D`** — East covers `JD` with `QD`!
    - `T4–T7`: `E:AS`, `E:KS`, `E:AD`, `E:7D S:4D W:TS N:KD` (ruffing the 3rd diamond in dummy cleanly) -> `10/10` (`-620`).
  - **Result**: **`+12` IMP recovery** (`-12 -> 0`).

---

### Board 13 — Competitive Belief Misclassification & Defense Cash-Out (`-6` -> `-2` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `0` [None], Par `+140` `NS 3S`):
  - `NORTH` (HCP 13): `KT83.J982.A64.AJ`
  - `EAST`  (HCP  6): `A964.T6.Q93.8654`
  - `SOUTH` (HCP  8): `752.7.KT82.KQT93`
  - `WEST`  (HCP 13): `QJ.AKQ543.J75.72`
- **Auctions**:
  - Open (Cand NS): `1D PASS 2D 2H PASS PASS PASS` (`2H/WEST`, DD `7`, `+50` NS).
  - Closed (`RemoteBrill` NS): `1D PASS 2D 2H 2S PASS 3D PASS PASS PASS` (`3D/NORTH`, DD `8`, `-50` NS).
  - **False Consistency Issue (Before)**: Both rooms flagged West's `2H` (`13` HCP) as a violation of `WEAK_JUMP_OVERCALL (4..11 HCP)` because `1D -> 2H` looked like a jump over `opening=1D` even though South had already bid **`2D`**!
- **Before (Actual Play & Diagnosis)**:
  - **Open `T1.1` (`NORTH`, Opening Lead)**: North led `H9` into West's `AKQ543`, giving away tempo (`8/7` made, `-110` NS, `-4` IMPs vs `CA/CJ/DA/SK`).
  - **Closed `T6.1` (`WEST`, Defense Switch)**: After `T1: E:8C..N:AC`, `T2–T4` (trumps drawn/played), `T5: E:TH S:7H W:QH N:2H`, West stood on lead at `T6` holding `AK` of hearts and `QJ` of spades. East's `T5` heart was `TH`, and North only had 1 heart higher left, while `AH/KH` was master!
    - At `nw=6` and `nw=16`, PIMC tied `QS: u=1.000/ev=-43/mk=0.54/t=8.82`, `JS`, `AH`, and `KH`, picking `QS` (`-4` IMPs), setting up North's `KT83` spades so `3D` made `9/8` (`+110`)!
- **Change Reason & After Result**:
  - Fixing `cheapest_lvl` in `belief_state.py` properly categorized `2H` as `OVERCALL_2_SUIT (10-17 HCP, 5+ H)` (**0 `WEAK_JUMP_OVERCALL` violations** in both rooms).
  - Adding `def_master_lead` to `_tiebreak_key` cleanly broke the `T6.1` tie in favor of cashing `AH`!
  - **After Closed Play (`3D/NORTH 8/8`, `-50` NS, 0 mistakes)**:
    - **`T6`: `W:AH N:8H E:6H S:TD`** — West cashes `AH`, forcing South's last trump! Defense subsequently wins `KH` (`T13`) and `AS` (`T11`), holding `3D` to `8/8` (`-50`)!
  - **Remaining Open item**: Open `T1.1` shifted from `H9` to `D6` (`8/7` still made, `-4` IMPs), because at `18` worlds `D6`/`9H` edge out `CA`/`DA` in `2H` partscore.
  - **Result**: **`+4` IMP recovery** (`-6 -> -2`).

---

### Board 9 — SuitC Unblocks `3NT` Diamonds, Late `CK`/`DQ` Slip Left (`-2` -> `-2` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `3` [Both], Par `-1100` `NS 7Cx`):
  - `NORTH` (HCP  4): `K7.T75.J543.8754`
  - `EAST`  (HCP  8): `84.Q632.AQT876.2`
  - `SOUTH` (HCP  7): `Q96532.4.2.AJT63`
  - `WEST`  (HCP 21): `AJT.AKJ98.K9.KQ9`
- **Closed Room (`3NT` by `WEST`, `RemoteBrill` NS vs Candidate EW)**: `PASS 2D PASS 3NT PASS PASS PASS` (DD `12`, `-690`).
- **Before vs. After**:
  - **Before**: `T1: N:KS E:4S S:2S W:AS`, `T2–T5` (5 hearts cashed ending in East dummy's `QH`), then at **`T6.1` (`EAST`)** East led **`DT`** (blocking `AQ876` against `D9` and flagging `SuitC opt lead from E in D: 8 (exp 5.73)`), then `T7.3 C2`, making `10/12` (`-630`).
  - **After (`use_suitc=True` default)**: At **`T6.1`**, SuitC kicked in cleanly (`T6: E:8D S:2D W:KD N:3D` — keeping `AQT76` unblocked!).
  - **Remaining issue**: At `T8.1` (`ply 28`, beyond `ply < 20` world boost), declarer West led `CK` (losing `12->11` vs `D9` to dummy), and at `T10.3` (`ply 38`, `W:9D N:4D E:QD`), dummy rose `DQ` instead of finessing `DT` (`12->10`), leaving `10/12` (`-630` = `-2` IMPs vs Open `4H 12/12` `-680`).

---

### Board 15 & Board 14 — Minor Partscore Swings

- **Board 15 (`-1` -> `0` IMPs)**:
  - Open (`3H/E 7/7`, `+100`) stayed flat; Closed (`2S/S`, `RemoteBrill` NS) previously made `9/8` (`+140`). In the After run, Closed still saw `T1.3 E:HA` (`-1` IMP vs low heart under `W:H4 N:HT`), then `RemoteBrill` South later played `T7.3 C8` instead of drawing trump (`9->8`), bringing `2S` back to `8/8` (`+110`) for `0` IMP.
- **Board 14 (`0` -> `-2` IMPs)**:
  - North (`AK.AQ92.J53.QT75`) played `1NT` in both rooms (`DD 5` tricks, `-100` NS). Open `Cand NS` took `4/5` (`T3.1 H8` instead of club, `T6.1 HA`). In Closed After, `RemoteBrill` North also slipped to `4/5` (`T3.1 H7`), until East (`Cand EW`) led **`ST`** at `T8.1` (`E:TS S:2C W:9S N:5D`) instead of `CJ/D6`, giving back the 5th trick (`-100`, net `-2` IMP).

---

## 4. Cumulative 16-Board Status & Next Targets

| Segment (`--seed 90210`) | Baseline -> After (`W/L/T`) | Bid IMP | Play IMP (`Before -> After`) | Total IMP (`Before -> After`) |
| --- | --- | ---: | ---: | ---: |
| **Boards 1–8** (Loop 1) | `1/4/3` -> `2/1/5` | `+18` | `-32 -> -11` | `-14 -> +7` |
| **Boards 9–16** (Loop 2) | `1/6/1` -> `1/5/2` | `+3` | `-25 -> -10` | `-22 -> -7` |
| **Combined (1–16)** | `2/10/4` -> `3/6/7` | **`+21`** | **`-57 -> -21`** | **`-36 -> +0`** |

Next highest-leverage play targets for a future Loop 3:
1. Extend the game/slam declarer `>= 12`-world boost beyond `ply < 20` whenever trumps remain or in `3NT` mid-game communications (targets **Bd 2 `T7.1` `-12` IMPs** and **Bd 9 `T8/T10` `-2` IMPs**).
2. Add a small suit-preservation / partner-signal discard term in doubled partscore defense + mid-game NT defense switches (targets **Bd 8 `T3.3 C2` `-7` IMPs** and **Bd 14 `T8.1 ST` `-2` IMPs**).

---

## 5. Reproducibility Commands

Run the regression tests (including Loop 1 + Loop 2 coverage):

```bash
.venv/bin/python -m unittest tests/test_play_improvements.py tests/test_belief_state.py tests/test_postmortem.py tests/test_play_hybrid.py tests/test_sds_scoring.py -v
```

Re-run the Boards 9–16 Remote Brill postmortem (`--seed 90210`):

```bash
.venv/bin/python research/postmortem_report.py \
  --start-board 9 --boards 8 --seed 90210 --baseline remote-brill \
  --candidate belief-tdsl --fallback-bidder llm --ckpt data/bridge_llm_brill_2500.pt \
  --play-agent hybrid --hybrid-worlds 6 --top-n 8
```
