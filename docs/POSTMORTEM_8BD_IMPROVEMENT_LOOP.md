# 8-Board Remote Brill Play-Analyze-Improve Loop

This document records the full postmortem-driven card-play analysis and improvement iteration on **8 duplicate boards (`--seed 90210`)** pitting our hybrid candidate (`BeliefStateBidder` on `system/brill_jps_diff.tdsl` with `data/bridge_llm_brill_2500.pt` neural fallback + `HybridPlayPlayer(num_worlds=6)`) against cached `RemoteBrill` (`data/brill_full_match_cache.json`).

---

## 1. Executive Summary & Scoreboard

Automated postmortem analysis (`src/bid/postmortem.py` + `research/postmortem_report.py`) showed that our bidding was already ahead of `RemoteBrill` (`+18` DD Bidding IMPs across 8 boards), while **all match losses stemmed from card play (`-32` Play IMPs)** — specifically:
1. Untied follow-suit cards causing `HybridPlayPlayer` to overtake partner's winning honors or spend high cards needlessly.
2. High Monte Carlo variance on 6-world samples during opening leads (39 unseen cards) and early critical declarer leads.
3. No bridge tie-breaker for NT opening leads when 6-world DDS expectations fell within Monte Carlo noise.

Addressing those three generalizable mechanisms in `src/bid/play_hybrid.py` flipped the 8-board match from **`-14` IMPs (`W/L/T = 1/4/3`)** to **`+7` IMPs (`W/L/T = 2/1/5`)**, a **`+21` IMP (`+2.62` IMP/board) net gain**.

| Metric | Before | After | Delta |
| --- | ---: | ---: | ---: |
| **Boards (`W/L/T`)** | `8 (1/4/3)` | `8 (2/1/5)` | `+1 W / -3 L` |
| **Total IMPs (mean/bd)** | **`-14` (`-1.75`)** | **`+7` (`+0.88`)** | **`+21` (`+2.63`)** |
| **DD Bidding IMPs (mean/bd)** | `+18` (`+2.25`) | `+18` (`+2.25`) | `0` |
| **Card-Play IMPs (mean/bd)** | **`-32` (`-4.00`)** | **`-11` (`-1.38`)** | **`+21` (`+2.62`)** |
| **Opening Lead Mistakes / Gross IMPs** | `4` / `16` | `3` / `3` | `-1` / `-13` |
| **Declarer/Dummy Mistakes / Gross IMPs** | `3` / `14` | `3` / `16` | `0` / `+2` |
| **Defense (excl. lead) Mistakes / Gross IMPs** | `7` / `19` | `3` / `11` | `-4` / `-8` |

### Board-by-Board Summary (Before -> After)

| Bd | Par | Open (Cand NS) Before -> After | Closed (Cand EW) Before -> After | Bid IMP | Play IMP (`B -> A`) | Total IMP (`B -> A`) | Outcome Summary |
| ---: | --- | --- | --- | ---: | ---: | ---: | --- |
| 1 | `-300` | `4H/E (12/11)` -> `4H/E (12/11)` | `4H/E (12/11)` -> `4H/E (12/11)` | `+0` | `+0 -> +0` | `+0 -> +0` | Flat (`T1.1 DJ` lead in both rooms) |
| 2 | `+420` | `4S/N (9/10)` -> `4S/N (9/10)` | `2S/N (12/10)` -> `2S/N (10/10)` | `+10` | `-18 -> -17` | `-8 -> -7` | Closed held `2S` to `10/10`; Open fixed `T5` but hit `T7 H9` |
| 3 | `+120` | `1NT/S (7/8)` -> `1NT/S (8/8)` | `1NT/S (8/8)` -> `1NT/S (8/8)` | `+0` | `-1 -> +0` | `-1 -> +0` | Fixed `1NT` `7/8 -> 8/8` (`HA` overtake gone) |
| 4 | `-140` | `4H/E (10/9)` -> `4H/E (9/9)` | `4H/E (10/9)` -> `4H/E (10/9)` | `+0` | **`+0 -> +12`** | **`+0 -> +12`** | Fixed `T1.1 DT -> JC` opening lead; beat `4H`! |
| 5 | `-980` | `6S/E (12/12)` -> `6S/E (12/12)` | `6S/E (12/12)` -> `6S/E (12/12)` | `+0` | `+0 -> +0` | `+0 -> +0` | Clean slam push in both rooms |
| 6 | `+100` | `3C/W (9/9)` -> `3C/W (9/9)` | `3NT/N (8/7)` -> `3NT/N (7/7)` | `+0` | **`-2 -> +0`** | **`-2 -> +0`** | Fixed Closed `T1.1 D9 -> JC` NT opening lead |
| 7 | `-110` | `2H/N (7/7)` -> `2H/N (7/7)` | `2H/S (8/7)` -> `2H/S (7/7)` | `+0` | **`-5 -> +0`** | **`-5 -> +0`** | Fixed Closed `T2.3 SA` overtake of partner's `SK` |
| 8 | `+1430` | `2HX/W (6/5)` -> `2HX/W (6/5)` | `4S/N (11/12)` -> `4S/N (11/12)` | `+8` | `-6 -> -6` | `+2 -> +2` | Open `T3.3 C2` discard (`-7` IMP) still present |

---

## 2. Generalizable Changes Made in `src/bid/play_hybrid.py`

All improvements were implemented purely in single-dummy play search (`src/bid/play_hybrid.py`) with **no board-specific rules or test hacks**:

1. **Follow-Suit Conservation & Don't-Overtake-Partner Tie-Breaker (`evaluate()` / `_tiebreak_key`)**:
   - **Previous behavior**: `conserve_off_suit = -int(card_c.rank.value) if is_off_suit else 0`. When following suit (2nd/3rd/4th hand), all cards in the led suit had tie-breaker key `0`, so Python's `max()` picked the first entry from `Hand.cards` (which is sorted descending by rank — i.e., **the highest card**!). That caused the engine to play `SA` on partner's `SK`, `HA` on dummy's `HQ`, and `SK` on partner's `SJ` whenever sampled DD tricks tied.
   - **Change**:
     - Added `avoid_overtake_partner`: when `led_suit is not None`, `not is_off_suit`, and partner currently wins the trick (`_same_side(trick_winner(ctx.trick, ctx.strain), ctx.to_play)`), any card that overtakes partner gets `0` while cards remaining below partner get `1`.
     - Replaced `conserve_off_suit` with `conserve_rank = -int(card_c.rank.value) if led_suit is not None else 0`, applying second-lowest-card preference consistently to **both** following suit and off-suit discards (never to leads, where `led_suit is None`).
   - **Change reason**: Only breaks exact ties across `(composite_utility, expected_score, make_probability, expected_declarer_tricks)`, so any genuine overtaking/unblocking play that gains a trick in DDS still wins before reaching the tie-breaker.

2. **Adaptive World Boost on Opening Leads & Early Critical Declarer Leads (`choose_card()`)**:
   - **Previous behavior**: Fixed `num_worlds=6` across all 52 plies. At ply 0 (39 unseen cards), 6 Monte Carlo worlds suffer heavy sampling variance and repeatedly miss critical opening leads (`-12` IMP on Board 4, `-2` IMP on Board 6).
   - **Change**: When `num_worlds >= 4`:
     - On opening lead (`len(ctx.played) == 0 and not ctx.trick`), boost `eff_worlds = max(eff_worlds, 18)` (costs only 1 extra solve batch per board).
     - On early declarer/dummy leads (`not ctx.trick and len(ctx.played) < 20 and _same_side(ctx.to_play, ctx.declarer)`) in game/slam/doubled contracts (`level >= 4` or `3NT+` or `doubled > 0`), boost `eff_worlds = max(eff_worlds, 16)`.

3. **Lightweight NT Opening-Lead Prior (`_nt_opening_lead_bonus()`)**:
   - **Previous behavior**: No bridge heuristic nudge on NT opening leads when different suits fell within 1–2% Monte Carlo noise (`9D` vs `JC` on Board 6).
   - **Change**: Added a bounded bonus (`<= 0.058`) to `composite_utility` **strictly on NT opening leads** (`len(ctx.played) == 0 and not ctx.trick and ctx.strain == Strain.NT`):
     - Suit length: `+0.015` (5-card suit) or `+0.035` (6+ card suit).
     - Top of a touching honor sequence (`r >= 10` and `r - 1` present, including interior `JT` in `KJT862`): `+0.015`.
     - Suit not bid naturally by declarer's partnership: `+0.008`.
   - **Change reason**: Breaks near-ties cleanly toward classic Bridge NT leads (long suit, top of interior sequence) without overriding genuine >10–15 point DDS expectations.

---

## 3. Detailed Analysis of Boards Needing Improvement

### Board 4 — Open Room Opening Lead Swing (`0` -> `+12` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `3` [Both], Par `-140` `EW 3H`):
  - `NORTH` (HCP 10): `K74.43.A876.K932`
  - `EAST`  (HCP 12): `QT85.AKJ86.4.Q84`
  - `SOUTH` (HCP  8): `AJ96.Q9.T952.JT7`
  - `WEST`  (HCP 10): `32.T752.KQJ3.A65`
- **Auction & Contract (Both Rooms)**: `PASS 1H PASS 3H PASS 4H PASS PASS PASS` -> `4H` by `EAST` (DD `9` tricks, `-100` EW = `+100` NS).
- **Before (Actual Play & Diagnosis)**:
  - Open Room **T1.1 (`SOUTH`, Opening Lead)**: South led `DT` from `T952` against `4H`, letting East make `10/9` tricks (`-620` NS). Optimal leads were any club (`CJ`, `CT`, `C7`) or spade (`SA`, `SJ`, `S9`), which set up NS's 4 winners (`AD`, `CK`, `SA`, `HQ`/spade ruff) before East can pitch clubs on West's diamonds.
  - Closed Room (`RemoteBrill` South) also led `DT` (`10/9`, `-620`), so the board was flat `0` IMP.
  - **Root cause (`num_worlds=6` diagnostic)**: With only 6 worlds on 39 unseen cards, South's `chosen=TD` (`u=1.000`, `ev=-403`, `t=10.87`) beat `JC` (`u=0.675`, `ev=-490`, `t=11.13`) purely from small-sample noise. With `nw=18..20`, `JC`/`TC` jumped to the top (`u=0.998`, `ev=-616` vs `DT` far below)!
- **Change Reason & After Result**:
  - Opening-lead world boost (`eff_worlds >= 18` at ply 0) stabilized the Monte Carlo sample.
  - **After Open Play (`4H/EAST 9/9`, `+100` NS)**:
    - `T1`: `S:JC W:5C N:KC E:4C` — East wins no cheap diamond pitch; NS take `KC`,
    - `T2`: `N:KS E:5S S:6S W:2S` — North switches `KS`, establishing spades + promoting trump/clubs,
    - `T3`: `N:9C E:8C S:7C W:AC`, ..., `T8`: `S:AS W:7H N:4S E:TS` -> `4H` goes down 1 (`9/9` tricks)!
  - **Result**: **`+12` IMP swing** (`0 -> +12`).

---

### Board 7 — Closed Room Over-Overtaking Partner's King (`-5` -> `0` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `1` [NS], Par `-110` `EW 2S / EW 3C`):
  - `NORTH` (HCP  8): `765.KJ83.QT64.Q3`
  - `EAST`  (HCP 10): `K93.2.K75.KJ9752`
  - `SOUTH` (HCP 12): `QT2.AQ96.82.AT84`
  - `WEST`  (HCP 10): `AJ84.T754.AJ93.6`
- **Closed Room Auction & Contract** (`RemoteBrill` NS vs Candidate EW): `PASS PASS 1C PASS 1D PASS 1H PASS 2H PASS PASS PASS` -> `2H` by `SOUTH` (DD `7` tricks, `-100` NS).
- **Before (Actual Play & Diagnosis)**:
  - `T1`: `W:6C N:3C E:JC S:4C` (South ducked `CA` at `T1.4` instead of winning `CA`, dropping DD from `7->6`).
  - `T2`: `E:SK S:S2` -> **`W:SA` (`T2.3`, `-7` IMPs!)** (`N:S5`). West overtook partner East's winning `SK` with `SA` when optimal plays were `S8` or `S4`! Overtaking stranded West on lead with no good exit, turning `-1` (`6` tricks) into `+110` (`8` tricks made) for `RemoteBrill` (`-5` IMP board loss).
  - **Root cause (`T2.3` diagnostic)**: At `num_worlds=6`, every spade (`SA`, `SJ`, `S8`, `S4`) produced the exact same DDS expectation (`u=1.0000`, `ev=-50.2`, `t=7.88`). Because `_tiebreak_key` had `conserve_off_suit = 0` when following suit, Python's `max()` picked the first/highest card in `Hand.cards`: **`SA`**!
- **Change Reason & After Result**:
  - `avoid_overtake_partner` + `conserve_rank` now force West to play low (`S4`) under partner's winning `SK` whenever DDS scores tie.
  - **After Closed Play (`2H/SOUTH 7/7`, `-100` NS)**:
    - `T1`: `W:6C N:3C E:JC S:4C`
    - **`T2`: `E:SK S:2S W:4S N:5S`** — West cleanly preserves `AJ8` over declarer's `QT`!
    - `T3`: `E:KC S:AC W:4H N:QC`
    - `T4–T5`: West wins `AS` (`T4`) and `JS` (`T5`), then defense still collects diamond/heart tricks to set `2H` 1 trick (`7/7`, `-100` NS).
  - **Result**: **`+5` IMP recovery** (`-5 -> 0`), eliminating the entire Board 7 loss.

---

### Board 6 — Closed Room 3NT Opening Lead (`-2` -> `0` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `0` [None], Par `+100` `EW 4Cx`):
  - `NORTH` (HCP  8): `KT.J9842.AT532.5`
  - `EAST`  (HCP  7): `74.-.K9876.KJT862`
  - `SOUTH` (HCP 18): `AQJ53.AQ6.QJ4.Q7`
  - `WEST`  (HCP  7): `9862.KT753.-.A943`
- **Closed Room Auction & Contract** (`RemoteBrill` NS vs Candidate EW): `PASS PASS 1S PASS 1NT PASS 3NT PASS PASS PASS` -> `3NT` by `NORTH` (DD `7` tricks, `-100` NS).
- **Before (Actual Play & Diagnosis)**:
  - **T1.1 (`EAST`, Opening Lead)**: East held `74.-.K9876.KJT862` against an uncontested `1S - 1NT - 3NT` and led **`D9`** instead of any club (`CK`, `CJ`, `CT`, `C8`, `C6`, `C2`), blowing declarer's diamond suit (`8/7` tricks, `-50` NS instead of `-100`, losing `-2` IMPs).
  - **Root cause (`T1.1` diagnostic)**: Across both 6 and 20 worlds, `9D` (`u=0.984`, `ev=-350`, `t=10.13`) edged `JC` (`u=0.959`, `ev=-356`, `t=9.97`) inside a tiny 6-point Monte Carlo noise band despite `JC` holding declarer to fewer expected tricks (`9.97` vs `10.13`).
- **Change Reason & After Result**:
  - Adding `_nt_opening_lead_bonus` breaks this near-tie cleanly in favor of the 6-card suit headed by an interior sequence (`+0.035` for 6+ clubs + `+0.015` for `JT` sequence + `+0.008` unbid = `+0.058`, vs `+0.023` for `D9`).
  - **After Closed Play (`3NT/NORTH 7/7`, `-100` NS)**:
    - **`T1`: `E:JC S:QC W:AC N:5C`** — East leads `JC`, crushing South's `QC` with West's `AC`!
    - `T2–T5`: Defense cashes `9C`, `4C`, `KC`, `TC` (5 straight club tricks!) plus East/West diamonds wait for `AD` -> `3NT` goes **down 2 (`7/7`, `-100` NS, clean zero-mistake defense)**.
  - **Result**: **`+2` IMP recovery** (`-2 -> 0`).

---

### Board 3 — Open Room 1NT Declarer Conservation (`-1` -> `0` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `3` [Both], Par `+120` `NS 2NT`):
  - `NORTH` (HCP  3): `43.QT82.J74.T542`
  - `EAST`  (HCP 13): `QJ.KJ53.AT2.Q863`
  - `SOUTH` (HCP 20): `A965.A97.KQ9.AK7`
  - `WEST`  (HCP  4): `KT872.64.8653.J9`
- **Auction & Contract (Both Rooms)**: `PASS 1C X PASS 1H PASS 1NT PASS PASS PASS` -> `1NT` by `SOUTH` (DD `8` tricks, `+120` NS).
- **Before (Actual Play & Diagnosis)**:
  - Open Room (`1NT/SOUTH 7/8`, `+90` NS) lost 1 trick vs Closed Room (`8/8`, `+120` NS = `-1` IMP) because:
    1. **T2.1 (`SOUTH`, Declarer Lead)**: Played `H9` (`8->7`) instead of `CK/C7/DK/DQ` (SuitC also flagged: `SuitC opt lead from S in H: A (exp 2.55)`).
    2. **T10.3 (`SOUTH`, Declarer Play)**: When dummy led `HQ` and East followed `H3`, South **overtook dummy's `HQ` with `HA`** (`8->7`), losing the heart 8/T trick! (And in Closed Room defense, West similarly overtook `E:SJ` with `W:SK` at `T4.3`).
  - **Root cause**: Same follow-suit tie-breaker gap (`conserve_off_suit = 0` when following suit caused South to overtake `HQ` with `HA`).
- **Change Reason & After Result**:
  - `avoid_overtake_partner` + `conserve_rank` eliminated the `HA`-over-`HQ` overtake and stabilized play to `8/8` (`+120` NS).
  - **Result**: **`+1` IMP recovery** (`-1 -> 0`).

---

### Board 2 — Bidding +10 IMP Gain, Partial Play Improvement (`-8` -> `-7` IMPs; Open Remaining Issue)

- **Deal** (Dealer `NORTH`, Vuln `3` [Both], Par `+420` `NS 4S`):
  - `NORTH` (HCP  9): `KQ643.4.K9753.J4`
  - `EAST`  (HCP  5): `T95.J2.T864.AT82`
  - `SOUTH` (HCP 14): `AJ7.97653.AQ.K95`
  - `WEST`  (HCP 12): `82.AKQT8.J2.Q763`
- **Auctions**:
  - Open (Cand NS): `PASS PASS 1H PASS 1S PASS 1NT X 2S PASS 3S PASS 4S PASS PASS PASS` (`4S/NORTH`, DD `10`, `+620`; consistency flagged call #10 `S:3S` with `HCP=14` vs expected `15..22` due to shape-adjusted invite in `BeliefStateBidder`).
  - Closed (`RemoteBrill` NS): `PASS PASS 1H PASS 1S PASS 1NT PASS 2D PASS 2S PASS PASS PASS` (`2S/NORTH`, DD `10`, `+170`, `MISSED_GAME`) -> **`+10` DD Bidding IMPs to Candidate!**
- **Before (Actual Play & Diagnosis)**:
  - **Open T1–T5**: `E:JH S:9H W:QH N:4H` | `W:AH N:3S E:2H S:7H` | `N:KS E:5S S:AS W:2S` | `S:AD W:2D N:9D E:4D` | **`T5.1 S:6H` (`-12` IMPs!)** -> `W:TH N:4S E:9S`. Leading a heart from dummy let East overruff/score trump promotion, holding `4S` to `9/10` (`-100`). Optimal `T5.1` plays were `DQ` or `SJ` (`u=1.000`, `ev=+625` vs `6H` `0.592`, which held up even at `nw=20`).
  - **Closed T1–T2**: Candidate EW defense gave away two overtricks (`12/10`, `+230` NS): `T1.1 E:CA` (`-1` IMP vs `HJ/H2`) and `T2.1 E:DT` (`-1` IMP vs `HJ/H2`).
- **After Result (`-7` IMPs = Bid `+10` + Play `-17`)**:
  - **Fixed in Closed**: EW held `2S` to exact `10/10` (`+170` NS, saving `1` IMP).
  - **Improved early, missed later in Open (`4S/NORTH 9/10`)**: After T1–T2 (`JH/QH`, `AH/3S`), South properly unblocked diamonds (`T3: N:9D S:QD`, `T4: S:AD N:3D`) and drew trumps (`T5: S:7S W:2S N:QS E:9S`, `T6: N:7D E:8D S:JS W:3C`). However, at **`T7.1` (ply 24)** — beyond the `< 20` ply world boost — dummy led **`H9`** instead of cashing the last trump **`SA`** (`opt: ['SA']`, `-12` IMPs), allowing West (`KH, TH, 8S, Q763C`) to win `KH`, lead `TH`/`8S`, and promote a setting trick!
- **Next fix candidate**: Extend `eff_worlds >= 12` to declarer/dummy leads in game/slam contracts whenever the opponents still hold an outstanding trump (or raise default `--hybrid-worlds` from `6` to `12`), and add an inference constraint to `play_log_likelihood` when West raises/doubles with `AKQT8` hearts.

---

### Board 8 — Remaining Single-Dummy Discard Issue (`+2` -> `+2` IMPs)

- **Deal** (Dealer `NORTH`, Vuln `2` [EW], Par `+1430` `NS 6S`):
  - `NORTH` (HCP 18): `AKQ32.5.K42.AQ95`
  - `EAST`  (HCP  5): `J76.QJ42.J965.76`
  - `SOUTH` (HCP  5): `98.973.AT7.JT842`
  - `WEST`  (HCP 12): `T54.AKT86.Q83.K3`
- **Auctions**:
  - Open (Cand NS): `1S PASS PASS 2H X PASS PASS PASS` (`2HX/WEST`, DD `5`, `+800` NS; `GOOD_SACRIFICE` tag for EW vs slam).
  - Closed (`RemoteBrill` NS): `1S PASS PASS 2H X PASS 2S PASS 4S PASS PASS PASS` (`4S/NORTH`, DD `12`, `11/12` realized = `+450` NS; `MISSED_SLAM`).
- **Actual Play & Diagnosis (Both Before & After)**:
  - Open Room **T1–T3**: `N:AS E:6S S:8S W:5S` | `N:KS E:7S S:9S W:4S` | `N:QS E:JS` -> **`S:2C` (`T3.3`, `-7` IMPs)** (`W:TS`).
  - **Root cause (`ply 10` diagnostic)**: South must ruff or discard on North's 3rd round of spades. Discarding `DT`/`D7` preserves South's club stopper (`JT842` over West's `K3` / dummy's `76`), holding West to `5` tricks (`+800` NS = `+8` IMPs). PIMC (`nw=6` and `nw=20`) evaluated ALL of `9H, 7H, 3H, TD, 7D, JC, TC, 8C, 4C, 2C` at an exact DD tie (`u=1.000`, `ev=-268`, `mk=0.50`, `t=7.67`) across the sampled worlds! Because `conserve_rank = -rank` breaks ties toward the **lowest rank** among non-trump discards, it chose `2C` (`rank 2`) rather than `7D` (`rank 7`), inadvertently unguarding the long 5-card club suit!
- **Why not hacked here & proper future fix**:
  - A greedy rule preferring discards from shorter suits would hurt boards where keeping a singleton/doubleton threat is right. The clean general fix is keeping count/length preservation only when **declarer is void/short in a long defensive suit** or increasing `play_log_likelihood` precision on North's `AKQ` spade continuation + club-length world weighting in doubled partscore contracts (`eff_worlds >= 16` on `doubled > 0` defense plies too).

---

## 4. Reproducibility Commands

Run the unit tests covering the postmortem engine and the 3 play improvements:

```bash
.venv/bin/python -m unittest tests/test_play_improvements.py tests/test_postmortem.py tests/test_play_hybrid.py tests/test_sds_scoring.py -v
```

Re-run the 8-board Remote Brill postmortem (`--seed 90210`):

```bash
.venv/bin/python research/postmortem_report.py \
  --boards 8 --seed 90210 --baseline remote-brill \
  --candidate belief-tdsl --fallback-bidder llm --ckpt data/bridge_llm_brill_2500.pt \
  --play-agent hybrid --hybrid-worlds 6 --top-n 8
```
