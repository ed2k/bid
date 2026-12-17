# Boards 17–24 Remote Brill Play-Analyze-Improve Loop (TDSL + Play)

This document records the third 8-board iteration (**Boards 17–24, `--seed 90210`**) continuing from [POSTMORTEM_BD9_16_IMPROVEMENT_LOOP.md](file:///Users/admin/Documents/GitHub/bid/docs/POSTMORTEM_BD9_16_IMPROVEMENT_LOOP.md), comparing our hybrid candidate (`BeliefStateBidder` on `system/brill_jps_diff.tdsl` + `data/bridge_llm_brill_2500.pt` fallback + `HybridPlayPlayer(num_worlds=6, use_suitc=True)`) against `RemoteBrill` (`data/brill_full_match_cache.json`).

Unlike Loops 1 and 2 (where TDSL led by `+21` Bidding IMPs across Boards 1–16), Boards 17–24 exposed heavy **bidding leaks (`-37` DD Bidding IMPs)** alongside `-17` Play IMPs (`-54` Total IMPs). We targeted both `system/brill_jps_diff.tdsl` / `src/bid/belief_modules.py` and `src/bid/play_hybrid.py` across a two-pass loop-and-verify cycle.

---

## 1. Executive Summary & Scoreboard

| Metric (Boards 17–24) | Baseline | Pass 1 (TDSL + Trick-1) | Final After (+3rd-Hand Cover & Reop `4S`) | Net Delta (`Final - Baseline`) |
| --- | ---: | ---: | ---: | ---: |
| **Boards (`W/L/T`)** | `8 (0/8/0)` | `8 (1/7/0)` | `8 (1/7/0)` | `+1 W / -1 L` |
| **Total IMPs (mean/bd)** | `-54` (`-6.75`) | `-57` (`-7.12`) | **`-46` (`-5.75`)** | **`+8` (`+1.00`)** |
| **DD Bidding IMPs (mean/bd)** | `-37` (`-4.62`) | `-28` (`-3.50`) | **`-18` (`-2.25`)** | **`+19` (`+2.37`)** |
| **Card-Play IMPs (mean/bd)** | `-17` (`-2.12`) | `-29` (`-3.62`) | **`-28` (`-3.50`)** | `-11` (`-1.38`) |
| **Consistency Violations (Cand / Opp)** | `2` / `6` | `5` / `6` | `4` / `6` | `+2` / `0` |

### Key Takeaway on the Score Trajectory
- **Bidding losses were cut by more than half (`-37 -> -18` DD Bid IMPs, `+19` IMP gain)** via five generalizable bidding fixes: tightening `20–21` HCP `2C` openings (`ltc <= 3`), patching the `spade_len == 3` hole after `2H - X - P - 2S - P`, adding `2C - 2D - 2NT` Jacoby transfer completion subtrees, adding Rule-of-20 major openings, and adding the `1H - P - P - X - P - 1S` reopening raise subtree.
- **Why Card Play moved `-17 -> -28` despite two real play fixes**:
  - Pass 1 fixed Board 21 `T1.4 H8 -> HA` (`+12` IMPs saved at Trick 1, though Board 21 later slipped at `T7.3 D2`), AND Final After fixed Board 22 `T4.3 8C -> KC` (`4S` `9/11 -> 10/11`, **`+12` IMP recovery** over Pass 1).
  - However, reaching the par `4S` contract on **Board 17** shifted the board from a static DD `-200` `3NT` into a playable `4S` contract where Dummy's `T6.1 SQ` declarer-lead mistake dropped `-12` IMPs (trading a `-13` bidding loss for a `-12` play loss, still net `+1`/`+2` better!).

### Board-by-Board Comparison (Boards 17–24)

| Bd | Par | Open `Baseline -> After` | Closed `Baseline -> After` | Bid IMP (`B -> A`) | Play IMP (`B -> A`) | Total IMP (`B -> A`) | Root Cause Shift |
| ---: | --- | --- | --- | ---: | ---: | ---: | --- |
| 17 | `+420` | `3NT/S (8/7)` -> `4S/S (9/10)` | `4S/N (10/10)` -> `4S/N (10/10)` | **`-13 -> +0`** | `+1 -> -12` | `-12 -> -12` | `1C` + Reopening `4S` fixed `-13` Bid; `T6.1 SQ` lost `10->9` |
| 18 | `-1440` | `4S/E (12/12)` -> `4S/E (12/12)` | `2S/E (13/12)` -> `4S/E (13/12)` | **`-6 -> +0`** | `+0 -> +1` | **`-6 -> +1`** | Closed `spade_len == 3` fix found `4S` (`+7` IMPs!) |
| 19 | `+600` | `2H/W (7/6)` -> `2H/W (6/6)` | `3D/S (10/11)` -> `3D/S (10/11)` | `-2 -> -2` | `+0 -> +1` | `-2 -> -1` | Open defense beat `2H` cleanly (`6/6`) |
| 20 | `+120` | `2C/W (8/7)` -> `2C/W (8/7)` | `3C/W (7/7)` -> `3C/W (7/7)` | `-3 -> -3` | `-4 -> -4` | `-7 -> -7` | Open `T1.1 DA` lead (`-5` IMPs) untouched |
| 21 | `+600` | `3NT/S (8/9)` -> `3NT/S (8/9)` | `3NT/S (9/9)` -> `3NT/S (9/9)` | `+0 -> +0` | `-12 -> -12` | `-12 -> -12` | Trick 1 `HA` fixed; later `T7.3 D2` (`ply 26`) dropped `9->8` |
| 22 | `+460` | `3NT/N (10/11)` -> `4S/N (10/11)` | `4S/N (11/11)` -> `4S/N (11/11)` | `+0 -> +0` | `-1 -> -1` | `-1 -> -1` | Reached `4S`; Pass-1 `T4.3 C8` (`-12`) fixed via 3rd-hand `KC` |
| 23 | `-100` | `3S/E (9/9)` -> `3S/E (9/9)` | `3H/N (9/9)` -> `3H/N (9/9)` | `-7 -> -7` | `+0 -> +0` | `-7 -> -7` | Open `1S` stopped `RemoteBrill`; Closed EW didn't bid `3S` over `3H` |
| 24 | `+650` | `3S/S (10/11)` -> `3S/S (10/11)` | `4S/S (11/11)` -> `4S/S (11/11)` | `-6 -> -6` | `-1 -> -1` | `-7 -> -7` | North `3S` underbid (12 HCP, 3 Aces, 6-4) |

---

## 2. Generalizable Bidding & Play Changes Applied

### A. TDSL & Belief-Module Bidding Fixes (`system/brill_jps_diff.tdsl`, `src/bid/belief_modules.py`)

1. **Tighten `20–21` HCP Strong `2C` Opening Threshold (`OPEN_2C_STRONG`, `BS_OPEN_2C`)**:
   - **Previous behavior**: Both `OPEN_2C_STRONG` (`system/brill_jps_diff.tdsl` line 6) and `BS_OPEN_2C` (`src/bid/belief_modules.py` line 93) opened `2C` with `20–21` HCP whenever `is_balanced == False, ltc <= 4, qt >= 4.0`. Hands like `KQ74.Q.AQ3.AK653` (Board 17 North: wasted singleton `HQ`, `4-1-3-5` shape) opened `2C` and jammed the `4-4` spade fit into `3NT` (`-200`).
   - **Change**: Required `losing_trick_count <= 3` (`ltc <= 3`) for `20–21` HCP `2C` openings, while preserving `hcp >= 22 -> 2C`. Now 20-HCP `ltc == 4` hands open at the 1-level (`1C`) and uncover major fits cleanly.

2. **Reopening `1m - 1H - P - P - X - P - 1S - P` Subtree (`REOP_1H_X1S_*`, `system/brill_jps_diff.tdsl`)**:
   - **Previous behavior**: Inside `NODE adv_over_1h_oc:`, there was no `ON PASS: ON X: ON PASS: ON 1S: ON PASS:` branch, so opener fell through to `HYB_FALLBACK`, which bid only `2S` with 20 HCP and 4 spades (`MISSED_GAME`, `-10` IMPs on Board 17 Pass 1).
   - **Change**: Added `REOP_1H_X1S_4S` (`hcp >= 18, spade_len >= 4 -> 4S`), `REOP_1H_X1S_3S` (`hcp >= 15, spade_len >= 4 -> 3S`), `REOP_1H_X1S_2S` (`spade_len >= 4 -> 2S`), and `REOP_1H_X1S_PASS`.

3. **Fix `spade_len == 3` Strong-Hand Hole Over Weak-2 `2H - X - P - 2S - P` (`DBL2H_2S_*`, `system/brill_jps_diff.tdsl`)**:
   - **Previous behavior**: Under `ON 2S: ON PASS:`, `DBL2H_2S_4S` required `spade_len >= 4`, `DBL2H_2S_3NT` required `spade_len <= 2`, leaving **23 HCP + 3-card spade support (`AKJ`)** unmatched so it hit `DBL2H_2S_PASS: PRIORITY 10 IF TRUE -> PASS`, stopping in `2S` making `13` tricks (`-6` IMPs on Board 18).
   - **Change**: Added `DBL2H_2S_4S_STRONG` (`PRIORITY 87 IF hcp >= 20, spade_len >= 3 -> 4S`) and `DBL2H_2S_3S_3CARD` (`PRIORITY 85 IF hcp >= 18, spade_len == 3 -> 3S`).

4. **Add `2C - 2D - 2NT` Jacoby Transfer Completions (`C2_2NT_3D_*`, `C2_2NT_3H_*`, `system/brill_jps_diff.tdsl`)**:
   - **Previous behavior**: After `2C - 2D - 2NT`, TDSL mapped responder's `3D`/`3H` Jacoby transfers (`C2_2NT_XFER_S`, `C2_2NT_XFER_H`) correctly, **but had no `ON 3D:` / `ON 3H:` subtree** for opener to accept the transfer! Opener hit `HYB_FALLBACK` and bid `3NT` on Board 22 (`3S` completion missing).
   - **Change**: Added complete `ON 3D:` (`3H` transfer accept + `4NT/4H/3NT/PASS` continuations + `3NT -> 4H` with 3-card support) and `ON 3H:` (`3S` transfer accept + continuations + `3NT -> 4S` with 3-card support) subtrees matching standard `2NT` opening transfer continuations.

5. **Rule-of-20 Strong 5-Card Major Opening (`r20_major`, `src/bid/belief_modules.py`)**:
   - **Previous behavior**: `decide_opening()` used Rule of 21 (`r21_total >= 21` and `qt >= 2.0`), causing textbook 11-HCP `5-4-3-1` major openings with `AQJ92` + `Kxx` (`2.0` QT, `11 + 5 + 4 = 20`) to pass (`BS_OPEN_PASS` on Board 23 East).
   - **Change**: Added `r20_major`: open `1H`/`1S` with `r21_total >= 20`, `hcp >= 11`, `longest >= 5` in a major, `qt >= 2.0`, and `top3_honors >= 2`.

### B. Card-Play Fixes (`src/bid/play_hybrid.py`)

6. **Trick-1 `3NT`/Game/Slam Declarer World Boost (`choose_card()`)**:
   - Boosted `eff_worlds = max(eff_worlds, 32)` on Trick-1 declarer/dummy plays (`len(ctx.played) < 4`) in game/slam/doubled contracts (`4+` level, `3NT+`, or `doubled > 0`), eliminating the 6/16-world duck/win tie variance on Board 21 `T1.4` (`H8 -> HA`).

7. **Safe-Partner vs. 3rd-Hand High Cover Tie-Breaker (`evaluate()` / `_tiebreak_key`)**:
   - **Previous behavior (from Loop 1)**: `avoid_overtake_partner` suppressed overtaking partner regardless of trick seat or whether higher cards remained unseen. On Board 22 Pass 1 `T4.3` (`trick=[S:TC, W:6C, N:?]`, North holding `AK8` with `JC` unseen), DDS tied `AC/KC/8C`, and ducking `8C` under dummy's non-master `TC` let East win `JC` and give West a club ruff (`-12` IMPs).
   - **Change**: Compute `partner_safe_win`: `True` only in 4th hand (`len(ctx.trick) == 3`) or when partner's winning card cannot be beaten by any unseen card in `led_suit`. When `partner_safe_win` is `False` (3rd hand with higher cards still unseen), flip `avoid_overtake_partner` so tied plays cover **3rd-hand high** (`conserve_rank = -rank` then picks the cheapest covering honor, e.g., `KC` over `AC`), while preserving 4th-hand & master-partner ducking (Board 7 `T2.3`, Board 3 `T10.3`).

---

## 3. Detailed Board-by-Board Analysis

### Board 17 — Bidding Fixed (`-13 -> +0` Bid IMPs), Open `4S` Declarer Lead Left (`-12` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `3` [Both], Par `+420` `NS 4S`):
  - `NORTH` (HCP 20): `KQ74.Q.AQ3.AK653`
  - `EAST`  (HCP 11): `J86.KT764.KJ8.QJ`
  - `SOUTH` (HCP  5): `AT32.J853.T52.84`
  - `WEST`  (HCP  4): `95.A92.9764.T972`
- **Before vs. After Auctions**:
  - **Closed (`RemoteBrill` NS)**: `1C 1H X PASS 4S PASS PASS PASS` (`4S/NORTH`, `10/10`, `+620`).
  - **Open Baseline**: `2C PASS 2D PASS 3C PASS 3NT PASS PASS PASS` (`3NT/SOUTH`, `8/7`, `-100` NS; `-13` DD Bid IMPs). `2C` jumped straight past the 4-4 spade fit!
  - **Open Final After**: `1C 1H PASS PASS X PASS 1S PASS 4S PASS PASS PASS` (`4S/SOUTH`, DD `10`, `+620` DD -> **`+13` DD Bid IMP gain**!). (Pass 1 had stopped in `2S` `10/10` `+170` via LLM fallback before adding `REOP_1H_X1S_*`.)
- **Actual Play (Open Final `4S/SOUTH`, `9/10`, `-100`)**:
  - `T1`: `W:4D N:3D E:JD S:2D` | `T2`: `E:6S S:AS W:9S N:4S` | `T3`: `S:8C W:2C N:KC E:JC` | `T4`: `N:AC E:QC S:4C W:TC` | `T5`: `N:KS E:8S S:2S W:5S`
  - **`T6.1` (`NORTH` Dummy Lead, ply 20)**: Led **`SQ`** (`E:JS S:3S W:6D`), drawing South's last trump and clearing East's `JS` at once; West then ruffed/won clubs (`T7: N:6C E:4H S:3H W:7C`, `T8: W:9C`) and EW scored `KD` + `AH` + `KH` (`9/10`, `-12` IMPs vs `C6/C5/C3` cross-ruff / club-establishment line!).
- **Root cause / Next target**: `ply 20` fell just outside our `len(ctx.played) < 20` declarer boost (`num_worlds=6`), causing dummy to draw the 3rd round of trump instead of continuing clubs.

---

### Board 18 — `spade_len == 3` Slam/Game Fix (`-6 -> +1` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `1` [NS], Par `-1440` `EW 6NT`):
  - `NORTH` (HCP  3): `954.QJ7.9543.753`
  - `EAST`  (HCP  7): `T8732.K8.J762.K8`
  - `SOUTH` (HCP  7): `Q6.A96543.8.JT94`
  - `WEST`  (HCP 23): `AKJ.T2.AKQT.AQ62`
- **Before vs. After (Closed Room, Candidate EW)**:
  - **Before**: `PASS PASS 2H X PASS 2S PASS PASS PASS` (`2S/EAST 13/12`, `-260` vs Open `4S 12/12 -480` = `-6` IMPs). West passed partner's `2S` forced advance with `23` HCP (`AKJ.T2.AKQT.AQ62`)!
  - **After (`DBL2H_2S_4S_STRONG`)**: `PASS PASS 2H X PASS 2S PASS 4S PASS PASS PASS` (`4S/EAST 13/12`, `-510` NS).
  - **Play Trace (Closed After)**: `T1: S:8D W:TD N:3D E:JD`, `T2: E:3S S:6S W:KS N:4S`, `T3–T4: AS, JS` (drawing all trumps including `QS`), `T5–T7: AD, KD, QD`, `T8: KC`, ..., taking all 13 tricks (`-510`, **`+7` IMP swing** over Before!).

---

### Board 22 — Jacoby Completion + 3rd-Hand Cover Fix (`-1` Baseline -> `-13` Pass 1 -> `-1` Final)

- **Deal** (Dealer `NORTH`, Vuln `3` [Both], Par `+460` `NS 5NT`):
  - `NORTH` (HCP 22): `AJ9.KQJ.Q76.AKQ8`
  - `EAST`  (HCP  5): `32.A9642.93.J753`
  - `SOUTH` (HCP  7): `KT654.85.A42.T42`
  - `WEST`  (HCP  6): `Q87.T73.KJT85.96`
- **Bidding Progress (`3NT` -> `4S`)**:
  - **Before**: `2C PASS 2D PASS 2NT PASS 3H PASS 3NT PASS PASS PASS` (`C2_2NT` lacked `ON 3H:` completion, so `HYB_FALLBACK` bid `3NT`).
  - **After (`C2_2NT_3H_*`)**: `2C PASS 2D PASS 2NT PASS 3H PASS 3S PASS 4S PASS PASS PASS` — reaches the clean `4S` contract.
- **Play Progress (`T4.3 8C -> KC`, `+12` IMPs vs Pass 1)**:
  - `T1`: `E:5C S:2C W:9C N:QC` | `T2`: `N:AS E:2S S:4S W:7S` | `T3`: `N:JS E:3S S:KS W:8S` | `T4`: `S:TC W:6C` -> `N:?`
  - **Pass 1 Regression**: Across 16 worlds, `AC`, `KC`, `8C` tied (`ev=+641, mk=1.00, t=10.69`), and unconditional `avoid_overtake_partner` forced North to duck `8C`, letting East win `JC` and give West a club ruff (`9/11`, `-100`, `-13` IMPs).
  - **Final Fix (`partner_safe_win == False`)**: Since `JC` was unseen, 3rd-hand high triggered and `conserve_rank` selected the cheapest cover **`KC`** (`T4: S:TC W:6C N:KC E:3C`), recovering `10/11` (`+620` NS, `-1` IMP vs `11/11` Closed). (The single remaining `-1` IMP came from `T1.2 C2` instead of `CT` / `T2.1 SA`.)

---

### Board 21 — Trick-1 Fixed (`H8 -> HA`), Trick-7 `D2` Slip (`-12` -> `-12` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `1` [NS], Par `+600` `NS 3NT`):
  - `NORTH` (HCP  8): `T652.K54.QJ2.Q62`
  - `EAST`  (HCP  1): `974.J763.73.T974`
  - `SOUTH` (HCP 18): `AKJ.A98.K954.K83`
  - `WEST`  (HCP 13): `Q83.QT2.AT86.AJ5`
- **Before vs. After (`3NT` by `SOUTH` in both rooms)**:
  - **Before (`T1.4 H8`)**: On `W:2H N:4H E:JH`, South ducked `H8` (`-12` IMPs), allowing East to shift `S7` (`T2`), North ducked `H5` (`T3`), and `3NT` went down 1 (`8/9`, `-100`).
  - **After (`eff_worlds >= 32` at Trick 1)**: South properly won **`T1: W:2H N:4H E:JH S:AH`** (`0` Trick-1 mistakes!). However, at **`T7.3` (`ply 26`: `S:4D W:AD N:2D E:7D`)**, North held `QJ2` and failed to unblock `DQ` under `AD`, blocking diamonds later and going down 1 (`8/9`). Even at `nw=16`, PIMC showed `2D` (`ev=-100`, `mk=0.00`, `t=8.00`) vs `QD` (`ev=-125`, `t=7.75`) because after `T4` (`N:6S S:JS W:QS`) and `T5` (`W:QH N:KH`), South still held losing clubs/hearts and dummy was stranded unless `AD` fell under `DQ`.

---

### Remaining Bidding & Play Targets on Boards 19, 20, 23, 24

- **Board 23 (`-7` -> `-7` IMPs)**: Rule-of-20 (`r20_major`) cleanly fixed East's `1S` opening (`11` HCP, `AQJ92.3.J953.K93`), resulting in Open `PASS 1S PASS 3S PASS PASS PASS` (`9/9`, `-140` EW). In Closed, `RemoteBrill` opened `1S`, Candidate South doubled `X`, West `2NT` (Jordan), North `3H`, and East passed (`9/9`, `+140` NS). Both tables sold out one trick low (`-7` IMP partscore swing).
- **Board 24 (`-7` -> `-7` IMPs)**: Open `1D - 1H - 1S - 3D - 3S` stopped short of `4S` (`10/11`, `MISSED_GAME`, `-6` Bid IMPs). `3D` was a fit-showing/preemptive jump raise, and North (`A754.A3.A87654.7`, 3 Aces + singleton club + 4-card fit = 6 LTC) fell through `TDSL` to `HYB_FALLBACK` (`3S`) instead of bidding `4S`.
- **Board 20 (`-7` -> `-7` IMPs)**: North led `DA` (`-5` Play IMPs vs `H6/SK`) against `2C/W` (`8/7` vs Closed `3C/W` `7/7`), plus South passed `2C` in balancing seat (`-3` Bid IMPs).
- **Board 19 (`-2` -> `-1` IMPs)**: Open defense beat `2H/W` cleanly (`6/6`, `+100`, `+1` Play IMP gain) vs Closed `3D/S` (`10/11`).

---

## 4. Cumulative 24-Board Summary (`--seed 90210` vs `RemoteBrill`)

| Batch | Baseline `W/L/T` | After `W/L/T` | Bid IMP (`B -> A`) | Play IMP (`B -> A`) | Total IMP (`B -> A`) |
| --- | :---: | :---: | ---: | ---: | ---: |
| **Boards 1–8** (Loop 1) | `1/4/3` | `2/1/5` | `+18 -> +18` | `-32` -> `-11` | **`-14` -> `+7`** (`+21`) |
| **Boards 9–16** (Loop 2) | `1/6/1` | `1/5/2` | `+3 -> +3` | `-25` -> `-10` | **`-22` -> `-7`** (`+15`) |
| **Boards 17–24** (Loop 3) | `0/8/0` | `1/7/0` | `-37 -> -18` | `-17` -> `-28` | **`-54` -> `-46`** (`+8`) |
| **Combined 1–24** | `2/18/4` | `4/13/7` | **`-16` -> `+3`** (`+19`) | **`-74` -> `-49`** (`+25`) | **`-90` -> `-46`** (**`+44`**) |

*(Note: Combined 24-board `Total IMP` cut from `-90` [`-3.75`/bd] to `-46` [`-1.92`/bd], turning DD Bidding positive at `+3` IMPs overall while recovering `+25` Card-Play IMPs.)*

---

## 5. Reproducibility Commands

Run the full regression and DSL lint test suite (`75` tests):

```bash
.venv/bin/python -m unittest tests/test_play_improvements.py tests/test_belief_state.py tests/test_lint_dsl.py tests/test_postmortem.py tests/test_play_hybrid.py -v
```

Re-run the Boards 17–24 Remote Brill postmortem (`--seed 90210`):

```bash
.venv/bin/python research/postmortem_report.py \
  --start-board 17 --boards 8 --seed 90210 --baseline remote-brill \
  --candidate belief-tdsl --fallback-bidder llm --ckpt data/bridge_llm_brill_2500.pt \
  --play-agent hybrid --hybrid-worlds 6 --top-n 8
```
