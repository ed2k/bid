# Remote Brill Detailed Losing Boards (`HEAD` `82bffdf`, 2,036 Rules)

This document catalogs every losing duplicate board for [`system/brill_jps_diff.dsl`](../system/brill_jps_diff.dsl) at commit `82bffdf` (`2,036` rules) against `remote_brill`, evaluated with exact Double-Dummy (`DD`) contract scoring via [`research/team_match.py`](../research/team_match.py) (`T1`: `Brill NS` vs `HEAD EW`; `T2`: `HEAD NS` vs `Brill EW`).

> **Important Anti-Leakage Note**:
> Prior to Round 9 diagnostics, `seed=101, 202, 303` were untouched unseen test seeds. Now that their boards and auctions are documented here for engineering diagnosis, **`seed=101, 202, 303` must be treated as inspected diagnostic seeds**. Any future round (`Round 10+`) must validate on fresh unseen seeds (for example `seed=404, 505, 606`).

## Overview & Notation

| Split | Sample | Net `Det` IMP | `Det` Losses (Gross Lost) | Net `Hybrid` IMP | `Hybrid` Losses (Gross Lost) |
|---|---|---|---|---|---|
| **Unseen Test (`seed=101, 202, 303`)** *(now inspected)* | `144` bds (`48` each) | **`-180`** (`-20 / -45 / -115`) | `59` losses (`-377 IMP`) | **`-193`** (`-23 / -58 / -112`) | `60` losses (`-394 IMP`) |
| **Diagnostic (`seed=7, 42, 99`)** | `144` bds (`48` each) | **`-182`** (`-49 / -50 / -83`) | `56` losses (`-359 IMP`) | **`-190`** (`-65 / -60 / -65`) | `58` losses (`-353 IMP`) |

- **Hands**: `Spades.Hearts.Diamonds.Clubs (HCP)`, where `-` denotes a void.
- **`DD` Tricks**: Double-Dummy makeable trick counts (`a/b` indicates declarer `N`/`S` or `E`/`W` when asymmetric).
- **`Par`**: Exact DD par contract(s) and `NS` score from the cached board bundle (abbreviated per solver output, e.g., `45H` = `4H` or `5H`, `34N` = `3NT` or `4NT`).
- **Auctions**: Bracketed tags `[RuleID]` mark deterministic `HEAD` calls (`T1` EW, `T2` NS) as dumped by the replay diagnostic. `Det` scores come directly from those deterministic auctions; `Hyb` reflects `--bayes-b hybrid` (`BayesianSingleDummyBidder`) paired/evaluated IMPs.

---

## 1. Root-Cause Synthesis Across All Losing Boards

1. **`partner_opened` Bug on Overcall + Opposition Double ([`src/bid/features.py`](../src/bid/features.py#L367), [`src/bid/tensor_arena.py`](../src/bid/tensor_arena.py#L811))**:
   - Both feature extractors compute `partner_opened` using `last_bid_seat == my_seat.partner`, where `last_bid_seat` only updates on `CallType.BID` (ignoring `X`).
   - In `N:1H E:1S S:X W:?` (`seed=303 bd=42`, `-8 IMP`), `last_bid_seat` is `EAST` (`my_seat.partner`), so `partner_opened` evaluates to `True` even though North opened `1H` and East merely overcalled `1S` on 4 HCP! That caused `R9_RESP_GAME_4S_BAL4` (intended only when partner opened `1S`) to jump to `4S -> 4SX -300`.
2. **Garbage Overcalls & Off-Shape `1NT`/`1D` Openings in Base `BD_*` Rules**:
   - **0–6 HCP vulnerable overcalls / 2-card suit overcalls**: `s202 b10` (`2S` on `0` HCP giving Brill a free cue-bid to `6H`, `-13`), `s202 b43` (`2D` on `0` HCP causing partner to double `3NT +1` for `+950`, `-13`), `s7 b20` (`1H` on `3` HCP for `1HX -800`, `-14`), `s202 b13` (`1S` vul on **2-card `95`**, `-500`, `-7`), `s303 b42` (`1S` on `4` HCP, `-8`), `s7 b37` (`2D` vul on `5` HCP `T743`, `-13`).
   - **12–13 HCP / off-shape `1NT` openings (`BD_open_uncont_P159`, `P167`)**: opening `1NT` with a **void** (`s42 b30`, `4-0-3-6` `12` HCP -> `4HX -500`, `-15`), `12` HCP `4-3-3-3` vul (`s303 b33` -> `1NTX -500`, `-9`), `13` HCP (`s101 b17` `-6`, `s101 b47` `-7`), or singleton spade `1-4-3-5` (`s303 b25` `18` HCP -> `3NT -2` missing `4H`, `-13`).
   - **Singleton/doubleton `1D` openings hiding a 6-card suit**: `s7 b26` (`1D` on singleton `2` with `6` HCP, `-11`), `s202 b15` (`1D` on `2-3-2-6`, `-11`), `s7 b21` (`1D` on `K75.KJT764.A7.Q8`, `-6`).
3. **Uncontested Constructive Dropouts & Wrong-Strain Auctions**:
   - Passing forcing/limit minor or 2/1 responses: `s99 b18` (`1H-2D-PASS` on `13+14` HCP missing `6D/3NT`, `-7`), `s303 b37` (`1D-2D-PASS` on `14+11` HCP missing `3NT`, `-10`).
   - `1NT` Stayman/transfer errors: `s303 b25` (`-13`) and `s303 b03` (`-7`) answered `2D` to Stayman `2C` while holding 4 hearts; `s202 b43` (`-13`) and `s101 b38` (`-10`) passed `1NT(17/18)-2D-2H` with `8–9` HCP; `s99 b20` blasted `2NT-3NT` with 5 hearts (`-12`); `s7 b35` transferred `1NT(12)-2H-2S` (`-6`).
   - Artificial `2C - 2S - 4S` (`BD_later_uncont_P532` -> `P488`) landing in a 4-3 fit (`s42 b20` `-10`, `s303 b04` `-5`), passing `6D` King-ask (`s42 b43` `-14`), and responder hiding an 8-card club suit in `1S-1NT-2H-4H` (`s303 b17` `-11`).
4. **Takeout / Power Double & 5-Level Penalty Double Errors**:
   - Passing `R5_POWER_X_OVER_PREEMPT` (`4H-X-P-P`) with `T954` spades and 10 HCP (`s202 b25`, `4HX +2` `+790` vs `4S +1`, `-15`), or passing `3H` after `2D-(X)-P-3H` with `20` HCP (`s99 b03`, `-15`).
   - Penalty-doubling making 5-level contracts (`s99 b23` `5DX =` `-14`, `s99 b24` `5CX =` with a club void `-12`) and doubling `3NT` based on partner's junk overcall (`s202 b43` `-13`).
5. **Remaining Strong-Hand Passivity & `Val2500`-Pruned `FALLTHROUGH` Sequences**:
   - Passing `2D-(2S)` on **19 HCP** (`s303 b36`, `-12`), passing weak `2D` uncontested on `15` HCP `6-5` majors (`s303 b20`, `-7`), passing `1NT-(2S)` with `AK87653` (`s101 b18`, `-13`), passing `2H-(3C)` with `14` HCP + 4 hearts (`s99 b32`, `-8`), passing `2D-(2H)` with 5 hearts (`s7 b29`, `-9`), and the `Val2500`-pruned `FALLTHROUGH` boards (`s42 b18` `-11`, `s99 b25` `-11`, `s7 b19` `-10`, `s7 b32` `-10`, `s303 b11` `-7`, `s99 b24` T1 `-12`).

---

## 2. Unseen Test Seeds (`seed=101, 202, 303`) — 59 Det / 60 Hyb Losses

### Major & Medium Swings (`#01`–`#36`, `-5` to `-15 IMP`)

#### `#01 [seed=202 bd=25]` — Det `-15` | Hyb `-15` IMP | Dlr: `N` Vul: `None` | Par: `NS: W 6Nx, W 6Sx (+100)`
- **Hands**: `N=762.-.T9653.AJT53 (5)` | `E=T954.Q8.AQ842.Q7 (10)` | `S=-.AKJT97532.-.9842 (8)` | `W=AKQJ83.64.KJ7.K6 (17)`
- **DD**: `NS[NT:2/2 S:2/2 H:12/12 D:2/2 C:12/12]` | `EW[NT:3/11 S:10/11 H:1/1 D:9/10 C:1/1]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4HX` by `S` (`12tr, +2`) -> `NS +790`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:4H  W:X[R5_POWER_X_OVER_PREEMPT]  N:PASS  E:PASS[BD_later_cont_P811]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4S` by `W` (`11tr, +1`) -> `NS -450`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:4H[BD_open_uncont_P107]  W:4S  N:PASS[BD_later_cont_P775]  E:PASS  S:PASS[FALLTHROUGH]`
- **Why it lost**: At T1 West doubled `4H` (`R5_POWER_X_OVER_PREEMPT`), and East (`T954` spades, `Q8` hearts, 10 HCP) passed it out (`BD_later_cont_P811`) instead of pulling to `4S`; `4HX` made 12 tricks (`+790`) vs `4S +1` (`-450`).

#### `#02 [seed=101 bd=18]` — Det `-13` | Hyb `-14` IMP | Dlr: `N` Vul: `Both` | Par: `NS: EW 45H (-650)`
- **Hands**: `N=AQ65.J9.AJ2.A642 (16)` | `E=KJT42.Q.KT743.Q7 (11)` | `S=9873.T42.85.JT95 (1)` | `W=-.AK87653.Q96.K83 (12)`
- **DD**: `NS[NT:4/4 S:5/5 H:2/2 D:3/3 C:6/6]` | `EW[NT:8/8 S:7/7 H:11/11 D:10/10 C:7/7]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2S` by `E` (`7tr, -1`) -> `NS +100`
  `N:1NT  E:2S[BD_later_cont_P330]  S:PASS  W:PASS[BD_later_cont_P717]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `W` (`11tr, +1`) -> `NS -650`
  `N:1NT[BD_open_uncont_P161]  E:2S  S:PASS[BD_later_cont_P616]  W:2NT  N:PASS[BD_later_cont_P520]  E:3D  S:PASS[P2_DAGGER_PASS_OPP_SUIT_S]  W:4H  N:PASS[BD_later_cont_P572]  E:PASS  S:PASS[P2_DAGGER_PASS_OPP_SUIT_S]`
- **Why it lost**: Over partner's `2S` overcall of `1NT`, `HEAD` West passed (`BD_later_cont_P717`) with a spade void and `AK87653` (`12` HCP), playing `2S -1` in a 5-0 fit while `4H +1` was cold.

#### `#03 [seed=202 bd=10]` — Det `-13` | Hyb `-13` IMP | Dlr: `N` Vul: `Both` | Par: `NS: EW 7H (-2210)`
- **Hands**: `N=K2.864.A8542.642 (7)` | `E=AQ64.AQJT9.-.AJT8 (18)` | `S=T98753.73.73.975 (0)` | `W=J.K52.KQJT96.KQ3 (15)`
- **DD**: `NS[NT:1/1 S:4/4 H:0/0 D:1/1 C:0/0]` | `EW[NT:12/12 S:9/9 H:13/13 D:12/12 C:13/13]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3NT` by `E` (`12tr, +3`) -> `NS -690`
  `N:PASS  E:1H[BD_open_uncont_P201]  S:PASS  W:2D[BD_later_uncont_P149]  N:PASS  E:3NT[BD_later_uncont_P519]  S:PASS  W:PASS[BD_later_uncont_P585]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `6H` by `E` (`13tr, +1`) -> `NS -1460`
  `N:PASS[BD_open_uncont_P0]  E:1H  S:2S[BD_later_cont_P138]  W:3S  N:PASS[BD_later_cont_P726]  E:4NT  S:PASS[P2_DAGGER_PASS_OPP_SUIT_S]  W:5D  N:PASS[P2_DAGGER_PASS_OPP_SUIT_D]  E:6H  S:PASS[P2_DAGGER_PASS_OPP_SUIT_S]  W:PASS  N:PASS[P2_DAGGER_PASS_OPP_SUIT_D]`
- **Why it lost**: Double error — at T1 `HEAD` East jumped `1H-2D-3NT` on an `18`-HCP `4-5-0-4` void-diamond hand (missing slam); at T2 `HEAD` South jump-overcalled `2S` vulnerable on **0 HCP** (`T98753`), giving Brill a `3S` cue-bid into `6H +1`.

#### `#04 [seed=202 bd=17]` — Det `-13` | Hyb `-13` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 6S (-980)`
- **Hands**: `N=T.KT852.54.KQJ72 (9)` | `E=AKJ82.J6.KT6.A86 (16)` | `S=Q54.974.982.9543 (2)` | `W=9763.AQ3.AQJ73.T (13)`
- **DD**: `NS[NT:2/2 S:1/1 H:5/5 D:2/2 C:6/6]` | `EW[NT:9/9 S:12/12 H:7/7 D:11/11 C:6/7]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4S` by `E` (`12tr, +2`) -> `NS -680`
  `N:PASS  E:1NT[BD_open_uncont_P220]  S:PASS  W:2C[BD_later_uncont_P185]  N:X  E:2S[BD_later_uncont_P531]  S:PASS  W:4S[BD_later_uncont_P480]  N:PASS  E:PASS[BD_later_uncont_P723]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `6S` by `E` (`12tr, +0`) -> `NS -1430`
  `N:PASS[BD_open_uncont_P0]  E:1NT  S:PASS[BD_later_cont_P188]  W:2C  N:PASS[BD_later_cont_P395]  E:3S  S:PASS[BD_later_cont_P470]  W:6S  N:PASS[BD_later_cont_P443]  E:PASS  S:PASS[BD_later_cont_P473]`
- **Why it lost**: Over `1NT-2C-(X)-2S`, `HEAD` West (`13` HCP, 4-card spade fit, singleton club `T`) signed off in `4S` (`BD_later_uncont_P480`), missing a cold `6S` (`29` combined HCP + 5-4 fit + singleton).

#### `#05 [seed=202 bd=43]` — Det `-13` | Hyb `-13` IMP | Dlr: `N` Vul: `Both` | Par: `NS: S 345N (+460)`
- **Hands**: `N=AJ6.AT83.KQ5.K83 (17)` | `E=T932.2.T8743.T74 (0)` | `S=Q84.KQ974.92.Q92 (9)` | `W=K75.J65.AJ6.AJ65 (14)`
- **DD**: `NS[NT:10/11 S:8/8 H:10/11 D:7/7 C:8/8]` | `EW[NT:2/2 S:5/5 H:2/2 D:5/6 C:4/4]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3NTX` by `N` (`10tr, +1`) -> `NS +950`
  `N:1NT  E:2D[BD_later_cont_P84_JPS_G1_short_suit_wasted_hcp_0_2D]  S:3NT  W:X[BD_later_cont_P756]  N:PASS  E:PASS[BD_later_cont_P763]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2H` by `N` (`10tr, +2`) -> `NS +170`
  `N:1NT[BD_open_uncont_P161]  E:PASS  S:2D[BD_later_uncont_P65]  W:PASS  N:2H[BD_later_uncont_P518]  E:PASS  S:PASS[BD_later_uncont_P507]  W:PASS`
- **Why it lost**: Triple error — at T1 East overcalled `2D` vulnerable on **0 HCP** (`T8743`), leading `14`-HCP West to double `3NT` (`3NTX +1`, `+950`); at T2 `HEAD` South (`9` HCP, `KQ974` hearts) passed `1NT-2D-2H` (`BD_later_uncont_P507`) without inviting opposite `17` HCP.

#### `#06 [seed=303 bd=25]` — Det `-13` | Hyb `-13` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 5Sx (-500)`
- **Hands**: `N=A8765.873.JT2.A8 (9)` | `E=T2.QJ652.AQ9.J54 (10)` | `S=QJ943.4.8654.762 (3)` | `W=K.AKT9.K73.KQT93 (18)`
- **DD**: `NS[NT:5/5 S:8/8 H:2/2 D:5/5 C:2/2]` | `EW[NT:7/7 S:5/5 H:11/11 D:7/7 C:9/9]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3NT` by `W` (`7tr, -2`) -> `NS +200`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:PASS  W:1NT[BD_open_uncont_P167_JPS_G11_controls_5_1NT]  N:PASS  E:2C[BD_later_uncont_P159]  S:PASS  W:2D[BD_later_uncont_P526]  N:PASS  E:3NT[BD_later_uncont_P523]  S:PASS  W:PASS[BD_later_uncont_P583]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `E` (`11tr, +1`) -> `NS -650`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:PASS[BD_open_uncont_P0]  W:1C  N:1S[BD_later_cont_P165]  E:2H  S:3S[BD_later_cont_P625]  W:4H  N:PASS[BD_later_cont_P749]  E:PASS  S:PASS[BD_later_cont_P565]`
- **Why it lost**: At T1 West opened `1NT` (`1-4-3-5` with singleton `K` of spades!) and then responded `2D` (denying 4-card majors!) to Stayman `2C` despite holding `AKT9` of hearts (`3NT -2` vs `4H +1`).

#### `#07 [seed=101 bd=26]` — Det `0` | Hyb `-13` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 6D (-920)`
- **Hands**: `N=JT65.K763.9.A843 (8)` | `E=Q4.-.KQJ85432.KJ7 (12)` | `S=8732.AQT94.6.962 (6)` | `W=AK9.J852.AT7.QT5 (14)`
- **DD**: `NS[NT:2/2 S:6/6 H:7/7 D:1/1 C:5/5]` | `EW[NT:7/7 S:7/7 H:6/6 D:12/12 C:7/7]`
- **T1 (`Brill NS` vs `HEAD EW`)**: Det `3NT` by `W` (`7tr, -2`) -> `NS +200`
  `N:PASS  E:1D[BD_open_uncont_P174]  S:PASS  W:1H[BD_later_uncont_P130]  N:PASS  E:2D[BD_later_uncont_P149]  S:PASS  W:3NT[BD_later_uncont_P524]  N:PASS  E:PASS[BD_later_uncont_P584]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: Det `3NT` by `W` (`7tr, -2`) -> `NS +200`
  `N:PASS[BD_open_uncont_P0]  E:1D  S:1H[BD_later_cont_P87_JPS_G1_long_suit_intermediates_2_1H]  W:3NT  N:PASS[BD_later_cont_P755]  E:PASS  S:PASS[BD_later_cont_P461_JPS_G1_combined_hcp_min_21_2D_JPS_G10_combined_hcp_min_21_PASS]`
- **Why it lost (`Hyb` only)**: Deterministic pushed (`3NT -2` = `+200` at both tables; both missed `5D`/`6D` lacking a heart stopper), whereas `--bayes-b hybrid` search diverged to `-13 IMP`.

#### `#08 [seed=303 bd=36]` — Det `-12` | Hyb `-10` IMP | Dlr: `N` Vul: `NS` | Par: `NS: S 4N (+630)`
- **Hands**: `N=-.T432.AQT876.984 (6)` | `E=KJ6542.A5.2.A763 (12)` | `S=AQ8.KQ7.KJ94.KJT (19)` | `W=T973.J986.53.Q52 (3)`
- **DD**: `NS[NT:9/10 S:5/5 H:9/9 D:11/11 C:7/7]` | `EW[NT:3/3 S:8/8 H:3/3 D:2/2 C:5/5]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `5D` by `N` (`11tr, +0`) -> `NS +600`
  `N:2D  E:2S[BD_later_cont_P705]  S:4NT  W:PASS[BD_later_cont_P810]  N:5D  E:PASS[BD_later_cont_P565]  S:PASS  W:PASS[BD_later_cont_P473]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2S` by `E` (`8tr, +0`) -> `NS -110`
  `N:2D[BD_open_uncont_P66]  E:2S  S:PASS[BD_later_cont_P722_suitc_JPS_G1_support_in_partner_suit_3_PASS_JPS_G8_opp_bid_spades_1_PASS]  W:PASS  N:PASS[BD_later_cont_P394_JPS_G1_combined_hcp_min_21_2D_JPS_G13_combined_hcp_min_21_PASS]`
- **Why it lost**: Over `N:2D E:2S`, `HEAD` South **passed with `19` HCP, `AQ8` spade double-stopper, and `KJ94` diamond fit**, selling out to `2S =` (`-110`) instead of bidding `3NT`/`5D` (`+600`).

#### `#09 [seed=303 bd=32]` — Det `0` | Hyb `-12` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 6N (+990)`
- **Hands**: `N=A7.K95.AQ94.AQ73 (19)` | `E=864.Q87632.2.JT6 (3)` | `S=K532.T4.JT8763.K (7)` | `W=QJT9.AJ.K5.98542 (11)`
- **DD**: `NS[NT:12/12 S:10/10 H:8/8 D:12/12 C:9/9]` | `EW[NT:1/1 S:3/3 H:5/5 D:0/0 C:3/3]`
- **T1 (`Brill NS` vs `HEAD EW`)**: Det `3NT` by `N` (`12tr, +3`) -> `NS +690`
  `N:1D  E:2H[BD_later_cont_P294]  S:X  W:PASS[FALLTHROUGH]  N:3NT  E:PASS[BD_later_cont_P461_JPS_G1_combined_hcp_min_21_2D_JPS_G10_combined_hcp_min_21_PASS]  S:PASS  W:PASS[BD_later_cont_P572]`
- **T2 (`HEAD NS` vs `Brill EW`)**: Det `3NT` by `N` (`12tr, +3`) -> `NS +690`
  `N:2C[BD_open_uncont_P183]  E:PASS  S:2S[BD_later_uncont_P532]  W:PASS  N:3NT[BD_later_uncont_P450]  E:PASS  S:PASS[BD_later_uncont_P585]  W:PASS`
- **Why it lost (`Hyb` only)**: Deterministic pushed (`3NT +3` = `+690` at both tables), while `hybrid` search altered the auction for `-12 IMP`.

#### `#10 [seed=202 bd=15]` — Det `-11` | Hyb `-11` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 4S, NS 4H (+420)`
- **Hands**: `N=AK.KQT.42.KJT942 (16)` | `E=853.9.AKQT9.AQ75 (15)` | `S=QJT72.AJ854.J8.6 (9)` | `W=964.7632.7653.83 (0)`
- **DD**: `NS[NT:7/6 S:10/10 H:10/10 D:5/4 C:9/9]` | `EW[NT:3/3 S:3/3 H:2/2 D:8/8 C:3/3]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4H` by `N` (`10tr, +0`) -> `NS +620`
  `N:1NT  E:X[BD_later_cont_P219]  S:2D  W:PASS[BD_later_cont_P609]  N:2H  E:PASS[BD_later_cont_P523]  S:2S  W:PASS[P2_DAGGER_PASS_OPP_SUIT_D]  N:4H  E:PASS[BD_later_cont_P572]  S:PASS  W:PASS[P2_DAGGER_PASS_OPP_SUIT_D]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2C` by `N` (`9tr, +1`) -> `NS +110`
  `N:1D[BD_open_uncont_P161_JPS_G13_losing_trick_count_5_1D]  E:PASS  S:1H[BD_later_uncont_P349]  W:PASS  N:2C[BD_later_uncont_P155]  E:PASS  S:PASS[BD_later_uncont_P510]  W:PASS`
- **Why it lost**: North opened **`1D` on a doubleton (`42`)** (`2-3-2-6`, 16 HCP) instead of `1C`/`1NT`, rebid `2C` over `1H`, and South (`9` HCP, `QJT72.AJ854`) passed `2C` (`BD_later_uncont_P510`), missing cold `4H`/`4S` (`+620`).

#### `#11 [seed=202 bd=16]` — Det `-11` | Hyb `+2` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 45S (-450)`
- **Hands**: `N=T82.863.AJ542.86 (5)` | `E=QJ974.74.9.KQJ43 (9)` | `S=3.KQ52.KQT763.T7 (10)` | `W=AK65.AJT9.8.A952 (16)`
- **DD**: `NS[NT:2/2 S:1/1 H:4/4 D:8/8 C:1/1]` | `EW[NT:7/7 S:11/11 H:7/7 D:5/5 C:11/11]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3D` by `S` (`8tr, -1`) -> `NS -50`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:1D  W:X[P2_DAGGER_TAKEOUT_X_OVER_1D]  N:PASS  E:1S[BD_later_cont_P386]  S:2D  W:2S[P1_ADV_RAISE_2S]  N:3D  E:PASS[BD_later_cont_P749]  S:PASS  W:PASS[BD_later_cont_P557]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `5C` by `E` (`11tr, +0`) -> `NS -600`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:2D[BD_open_uncont_P66]  W:X  N:PASS[BD_later_uncont_P512]  E:3C  S:PASS[BD_later_cont_P443]  W:3D  N:PASS[P2_DAGGER_PASS_OPP_SUIT_D]  E:4D  S:PASS[BD_later_cont_P441]  W:5C  N:PASS[P2_DAGGER_PASS_OPP_SUIT_D]  E:PASS  S:PASS[BD_later_cont_P437]`
- **Why it lost (`Det`)**: Over East's `1S` response to West's takeout double, `P1_ADV_RAISE_2S` only raised to `2S` with `16` HCP + singleton diamond, and East (`5-5` black suits, stiff diamond) sold out to `3D -1` instead of bidding `4S` (`-650`). (`Hybrid` turned this into `+2 IMP`.)

#### `#12 [seed=303 bd=17]` — Det `-11` | Hyb `-11` IMP | Dlr: `N` Vul: `EW` | Par: `NS: W 5Nx (+500)`
- **Hands**: `N=AKJ95.A7653.743.- (12)` | `E=Q32.QT2.AQT82.86 (10)` | `S=7.94.65.AKQJ9532 (10)` | `W=T864.KJ8.KJ9.T74 (8)`
- **DD**: `NS[NT:5/5 S:6/6 H:8/8 D:5/5 C:11/11]` | `EW[NT:2/8 S:5/7 H:3/3 D:6/6 C:0/0]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `5C` by `S` (`11tr, +0`) -> `NS +400`
  `N:1S  E:2D[BD_later_cont_P193_JPS_G2_long_suit_intermediates_2_2D]  S:5C  W:PASS[BD_later_cont_P822]  N:PASS  E:PASS[BD_later_cont_P437]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `N` (`8tr, -2`) -> `NS -100`
  `N:1S[BD_open_uncont_P231]  E:PASS  S:1NT[BD_later_uncont_P153]  W:PASS  N:2H[BD_later_uncont_P230]  E:PASS  S:4H[BD_later_uncont_P500]  W:PASS  N:PASS[BD_later_uncont_P638]  E:PASS`
- **Why it lost**: Holding **8 solid clubs (`AKQJ9532`)** and doubleton `94` heart, `HEAD` South responded `1NT` to `1S` and then jumped to `4H` (`BD_later_uncont_P500`) in a 5-2 fit (`-2`) without ever bidding clubs (`5C =`, `+400`).

#### `#13 [seed=303 bd=11]` — Det `-7` | Hyb `-11` IMP | Dlr: `N` Vul: `NS` | Par: `NS: EW 5D (-600)`
- **Hands**: `N=AJT9653.A.2.T932 (9)` | `E=K8.KJ432.AQ765.7 (13)` | `S=Q4.T9876.T9.Q865 (4)` | `W=72.Q5.KJ843.AKJ4 (14)`
- **DD**: `NS[NT:2/2 S:8/8 H:3/3 D:1/1 C:4/4]` | `EW[NT:9/9 S:5/5 H:10/10 D:11/11 C:8/8]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2S` by `N` (`8tr, +0`) -> `NS +110`
  `N:1S  E:2H[BD_later_cont_P264]  S:PASS  W:PASS[FALLTHROUGH]  N:2S  E:PASS[BD_later_cont_P521]  S:PASS  W:PASS[BD_later_cont_P524]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4S` by `N` (`8tr, -2`) -> `NS -200`
  `N:3S[BD_open_uncont_P145]  E:PASS  S:4S[BD_later_uncont_P609]  W:PASS  N:PASS[BD_later_uncont_P634]  E:PASS`
- **Why it lost**: At T1 `HEAD` West hit `FALLTHROUGH` (`PASS`) holding `14` HCP (`KJ843.AKJ4`) over `1S-(2H)-P`, missing cold `4H`/`5D`; at T2 South raised `3S` to `4S` vulnerable on `Q4` and 4 HCP (`-200`).

#### `#14 [seed=101 bd=38]` — Det `-10` | Hyb `-10` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 4H (+420)`
- **Hands**: `N=K.AJ986.5432.963 (8)` | `E=T975.K5.976.K875 (6)` | `S=AQ82.T7.AQJ.AJT2 (18)` | `W=J643.Q432.KT8.Q4 (8)`
- **DD**: `NS[NT:9/9 S:8/8 H:10/10 D:9/9 C:10/10]` | `EW[NT:3/3 S:4/4 H:3/3 D:3/3 C:3/3]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4H` by `N` (`10tr, +0`) -> `NS +620`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:1C  W:1D[BD_later_cont_P73_JPS_G1_combined_hcp_min_21_1D]  N:1H  E:PASS[BD_later_cont_P230]  S:2NT  W:PASS[BD_later_cont_P470]  N:3D  E:PASS[BD_later_cont_P554]  S:3S  W:PASS[P2_DAGGER_PASS_OPP_SUIT_S]  N:4H  E:PASS[P2_DAGGER_PASS_OPP_SUIT_S]  S:PASS  W:PASS[P2_DAGGER_PASS_OPP_SUIT_S]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2H` by `S` (`10tr, +2`) -> `NS +170`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:1NT[BD_open_uncont_P167_JPS_G11_controls_5_1NT]  W:PASS  N:2D[BD_later_uncont_P65]  E:PASS  S:2H[BD_later_uncont_P518]  W:PASS  N:PASS[BD_later_uncont_P507]  E:PASS`
- **Why it lost**: South opened `1NT` on `18` HCP (`6` controls), and North (`8` HCP, 5 hearts, stiff `SK`) passed `2H` after transferring (`BD_later_uncont_P507`), missing vulnerable `4H` (`+620`).

#### `#15 [seed=202 bd=14]` — Det `-10` | Hyb `-10` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 34N (-430)`
- **Hands**: `N=K53.QT93.T9872.J (6)` | `E=AQJT.7542.6.QT42 (9)` | `S=9762.A8.AQ4.8765 (10)` | `W=84.KJ6.KJ53.AK93 (15)`
- **DD**: `NS[NT:3/3 S:3/3 H:4/4 D:6/6 C:2/2]` | `EW[NT:10/10 S:9/9 H:9/9 D:7/7 C:11/11]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2NT` by `W` (`10tr, +2`) -> `NS -180`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:PASS  W:1NT[BD_open_uncont_P179]  N:PASS  E:2C[BD_later_uncont_P182]  S:PASS  W:2D[BD_later_uncont_P526]  N:PASS  E:2NT[BD_later_uncont_P522]  S:PASS  W:PASS[BD_later_uncont_P402]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `W` (`10tr, +1`) -> `NS -630`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:PASS[BD_open_uncont_P0]  W:1NT  N:2D[BD_later_cont_P193_JPS_G2_long_suit_intermediates_2_2D]  E:3S  S:PASS[BD_later_cont_P776]  W:3NT  N:PASS[BD_later_cont_P470]  E:PASS  S:PASS[P2_DAGGER_PASS_OPP_SUIT_S]`
- **Why it lost**: At T1 `HEAD` West (`15` HCP) passed East's `2NT` invite (`10` tricks); at T2 `HEAD` North overcalled `2D` on `6` HCP (`T9872`), pushing Brill East into a `3S` splinter -> `3NT +1` (`-630`).

#### `#16 [seed=303 bd=37]` — Det `-10` | Hyb `-10` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 3N (-400)`
- **Hands**: `N=K853.J93.76.QT84 (6)` | `E=A97.754.KT52.AK3 (14)` | `S=Q42.AQT8.83.J762 (9)` | `W=JT6.K62.AQJ94.95 (11)`
- **DD**: `NS[NT:3/3 S:5/5 H:5/5 D:3/3 C:6/6]` | `EW[NT:9/9 S:8/8 H:8/8 D:10/10 C:7/7]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2D` by `E` (`10tr, +2`) -> `NS -130`
  `N:PASS  E:1D[BD_open_uncont_P173]  S:PASS  W:2D[BD_later_uncont_P126]  N:PASS  E:PASS[BD_later_uncont_P517]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `E` (`9tr, +0`) -> `NS -600`
  `N:PASS[BD_open_uncont_P0]  E:1D  S:PASS[BD_later_cont_P76]  W:2D  N:PASS[BD_later_cont_P470]  E:2NT  S:PASS[BD_later_cont_P470]  W:3NT  N:PASS[BD_later_cont_P470]  E:PASS  S:PASS[BD_later_cont_P470]`
- **Why it lost**: In `1D-2D`, `HEAD` West bid a simple `2D` on `11` HCP (`AQJ94`) and East (`14` HCP) passed (`BD_later_uncont_P517`), missing `25`-HCP vulnerable `3NT` (`-600`).

#### `#17 [seed=101 bd=32]` — Det `-9` | Hyb `-9` IMP | Dlr: `N` Vul: `NS` | Par: `NS: EW 4H (-620)`
- **Hands**: `N=Q52.A52.AQ976.T6 (12)` | `E=T843.KJT94.5.QJ4 (7)` | `S=K97.876.JT832.53 (4)` | `W=AJ6.Q3.K4.AK9872 (17)`
- **DD**: `NS[NT:2/2 S:4/4 H:2/2 D:7/7 C:2/2]` | `EW[NT:7/8 S:8/9 H:10/10 D:5/6 C:10/10]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3D` by `N` (`7tr, -2`) -> `NS -200`
  `N:1D  E:1H[BD_later_cont_P87_JPS_G1_long_suit_intermediates_2_1H]  S:3D  W:PASS[BD_later_cont_P776]  N:PASS  E:PASS[BD_later_cont_P461_JPS_G1_combined_hcp_min_21_2D_JPS_G10_combined_hcp_min_21_PASS]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2C` by `N` (`2tr, -6`) -> `NS -600`
  `N:1D[BD_open_uncont_P173]  E:PASS  S:PASS[BD_later_uncont_P5]  W:X  N:2C[BD_later_uncont_P163]  E:PASS  S:PASS[BD_later_uncont_P510]  W:PASS`
- **Why it lost**: At T1 West (`17` HCP) passed over `1D-(1H)-3D` missing `4H`; at T2 North (`AQ976` diamonds, **`T6` clubs!**) rescued `1D (P) P (X)` into a **2-2 club fit** (`2C -6`, `-600`!).

#### `#18 [seed=303 bd=01]` — Det `-9` | Hyb `-9` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 34N (-430)`
- **Hands**: `N=T6.KQ96532.73.AJ (10)` | `E=752.AT4.AQT85.83 (10)` | `S=QJ83.8.K942.7542 (6)` | `W=AK94.J7.J6.KQT96 (14)`
- **DD**: `NS[NT:2/2 S:4/4 H:7/7 D:3/3 C:2/2]` | `EW[NT:10/10 S:9/9 H:6/6 D:10/10 C:9/9]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3H` by `N` (`7tr, -2`) -> `NS -100`
  `N:3H  E:PASS[BD_later_cont_P776]  S:PASS  W:PASS[BD_later_cont_P557]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4HX` by `N` (`7tr, -3`) -> `NS -500`
  `N:4H[BD_open_uncont_P105]  E:PASS  S:PASS[BD_later_uncont_P634]  W:X  N:PASS[BD_later_uncont_P634]  E:PASS  S:PASS[BD_later_uncont_P634]`
- **Why it lost**: `HEAD` North opened `4H` (`BD_open_uncont_P105`) on 7-card `KQ96532` and got doubled for `-500`, whereas Brill opened `3H` undoubled (`-100`).

#### `#19 [seed=303 bd=33]` — Det `-9` | Hyb `-9` IMP | Dlr: `N` Vul: `EW` | Par: `NS: NS 2H (+110)`
- **Hands**: `N=T843.JT.AQ6.8752 (7)` | `E=AQ2.985.K43.K963 (12)` | `S=J7.AKQ73.JT2.AJ4 (16)` | `W=K965.642.9875.QT (5)`
- **DD**: `NS[NT:7/7 S:6/6 H:8/8 D:7/7 C:7/7]` | `EW[NT:5/5 S:6/6 H:5/5 D:5/5 C:6/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `1NTX` by `E` (`5tr, -2`) -> `NS +500`
  `N:PASS  E:1NT[BD_open_uncont_P159]  S:X  W:PASS[BD_later_uncont_P166]  N:PASS  E:PASS[BD_later_uncont_P158]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `1NT` by `S` (`7tr, +0`) -> `NS +90`
  `N:PASS[BD_open_uncont_P0]  E:1C  S:1NT[P2_DAGGER_1NT_OVERCALL]  W:PASS  N:PASS[BD_later_cont_P211]  E:PASS`
- **Why it lost**: `BD_open_uncont_P159` opened a **12-HCP `4-3-3-3` vulnerable `1NT`**, caught and doubled for `-500` (while Brill East opened `1C`).

#### `#20 [seed=303 bd=40]` — Det `-9` | Hyb `0` IMP | Dlr: `N` Vul: `None` | Par: `NS: NS 5Hx (-300)`
- **Hands**: `N=3.AQJT982.83.Q97 (9)` | `E=KJ97.76.J7652.KJ (9)` | `S=T52.53.KT4.A8652 (7)` | `W=AQ864.K4.AQ9.T43 (15)`
- **DD**: `NS[NT:3/4 S:1/2 H:9/9 D:2/3 C:7/7]` | `EW[NT:5/5 S:10/10 H:4/4 D:9/10 C:6/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4H` by `N` (`9tr, -1`) -> `NS -50`
  `N:4H  E:PASS[BD_later_cont_P776]  S:PASS  W:PASS[BD_later_cont_P573]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4S` by `E` (`10tr, +0`) -> `NS -420`
  `N:3H[BD_open_uncont_P103]  E:PASS  S:4H[BD_later_uncont_P624]  W:X  N:PASS[BD_later_uncont_P634]  E:4S  S:PASS[BD_later_cont_P565]  W:PASS  N:PASS[BD_later_cont_P565]`
- **Why it lost (`Det`)**: Brill's immediate `4H` preempt shut `15`-HCP West (`AQ864.K4.AQ9.T43`) out (`4H -1`), while `HEAD`'s `3H - P - 4H` sequence let Brill West double and reach `4S =` (`-420`).

#### `#21 [seed=202 bd=23]` — Det `+4` | Hyb `-9` IMP | Dlr: `N` Vul: `None` | Par: `NS: NS 45S (+450)`
- **Hands**: `N=KJ942.AT.43.JT94 (9)` | `E=853.QJ8642.2.753 (3)` | `S=AT6.5.AT9876.AQ6 (14)` | `W=Q7.K973.KQJ5.K82 (14)`
- **DD**: `NS[NT:8/8 S:11/11 H:5/5 D:9/9 C:11/11]` | `EW[NT:3/3 S:2/2 H:7/7 D:3/3 C:2/2]`
- **T1 (`Brill NS` vs `HEAD EW`)**: Det `3NT` by `N` (`8tr, -1`) -> `NS -50`
  `N:PASS  E:2H[BD_open_uncont_P89]  S:3D  W:PASS[BD_later_cont_P776]  N:3NT  E:PASS[BD_later_cont_P461_JPS_G1_combined_hcp_min_21_2D_JPS_G10_combined_hcp_min_21_PASS]  S:PASS  W:PASS[BD_later_cont_P572]`
- **T2 (`HEAD NS` vs `Brill EW`)**: Det `2D` by `S` (`9tr, +1`) -> `NS +110`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:1D[BD_open_uncont_P173]  W:PASS  N:1S[BD_later_uncont_P315]  E:PASS  S:2D[BD_later_uncont_P149]  W:PASS  N:PASS[BD_later_uncont_P513]  E:PASS`
- **Why it lost (`Hyb` only)**: Deterministic won `+4 IMP`, whereas `hybrid` search diverged to `-9 IMP`.

#### `#22 [seed=303 bd=31]` — Det `-8` | Hyb `-8` IMP | Dlr: `N` Vul: `Both` | Par: `NS: EW 23S, EW 23H (-140)`
- **Hands**: `N=82.8653.J872.J63 (2)` | `E=KT964.T742.A3.87 (7)` | `S=QJ75.AJ.KQ654.Q4 (15)` | `W=A3.KQ9.T9.AKT952 (16)`
- **DD**: `NS[NT:5/5 S:3/3 H:3/3 D:7/7 C:2/2]` | `EW[NT:8/8 S:9/9 H:9/9 D:6/6 C:10/10]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2S` by `E` (`9tr, +1`) -> `NS -140`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:1NT  W:PASS[FALLTHROUGH]  N:PASS  E:2S[BD_later_cont_P330]  S:PASS  W:PASS[BD_later_cont_P717]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `1NTX` by `S` (`5tr, -2`) -> `NS -500`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:1NT[BD_open_uncont_P179]  W:X  N:PASS[BD_later_uncont_P1]  E:PASS  S:PASS[BD_later_uncont_P190]`
- **Why it lost**: At T1 `HEAD` West (`16` HCP, `AKT952` clubs) hit `FALLTHROUGH` (`PASS`) over `1NT`, whereas Brill West doubled `1NT` at T2 for `-500` (and `HEAD` NS lacked a `2D` runout).

#### `#23 [seed=303 bd=42]` — Det `-8` | Hyb `-8` IMP | Dlr: `N` Vul: `None` | Par: `NS: NS 3Dx (-100)`
- **Hands**: `N=T9.AKQ52.Q75.KT9 (14)` | `E=7543.JT3.K98.843 (4)` | `S=Q82.9.JT632.QJ72 (6)` | `W=AKJ6.8764.A4.A65 (16)`
- **DD**: `NS[NT:6/6 S:5/5 H:7/7 D:8/8 C:7/7]` | `EW[NT:7/7 S:8/8 H:6/6 D:5/5 C:6/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4SX` by `E` (`8tr, -2`) -> `NS +300`
  `N:1H  E:1S[BD_later_cont_P73]  S:X  W:4S[R9_RESP_GAME_4S_BAL4]  N:X  E:PASS[BD_later_cont_P731]  S:PASS  W:PASS[BD_later_cont_P557]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2C` by `N` (`7tr, -1`) -> `NS -50`
  `N:1H[BD_open_uncont_P190]  E:PASS  S:PASS[BD_later_uncont_P139_suitc]  W:X  N:2C[BD_later_uncont_P163]  E:PASS  S:PASS[BD_later_cont_P510]  W:PASS`
- **Why it lost (`partner_opened` bug)**: First, `BD_later_cont_P73` overcalled `1S` on **4 HCP** (`7543`). Second, after South's `X`, `R9_RESP_GAME_4S_BAL4` jumped to `4S` because `partner_opened` ([`src/bid/features.py#L367`](../src/bid/features.py#L367), [`src/bid/tensor_arena.py#L811`](../src/bid/tensor_arena.py#L811)) treats `last_bid_seat == partner` as `partner_opened = True`, forgetting North opened `1H`!

#### `#24 [seed=101 bd=14]` — Det `-7` | Hyb `-5` IMP | Dlr: `N` Vul: `NS` | Par: `NS: E 6Sx, EW 6Hx (+800)`
- **Hands**: `N=A9.862.KT762.T73 (7)` | `E=K83.A73.J84.J642 (9)` | `S=72.K4.AQ93.AK985 (16)` | `W=QJT654.QJT95.5.Q (8)`
- **DD**: `NS[NT:11/11 S:4/4 H:4/4 D:12/12 C:12/12]` | `EW[NT:1/1 S:9/8 H:9/9 D:1/1 C:1/1]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3D` by `N` (`12tr, +3`) -> `NS +170`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:1NT  W:2S[BD_later_cont_P330]  N:2NT  E:PASS[BD_later_cont_P718]  S:3C  W:PASS[BD_later_cont_P443]  N:3D  E:PASS[BD_later_cont_P549]  S:PASS  W:PASS[BD_later_cont_P440]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3H` by `E` (`9tr, +0`) -> `NS -140`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:1D[BD_open_uncont_P161_JPS_G13_losing_trick_count_5_1D]  W:2D  N:PASS[BD_later_cont_P695]  E:3H  S:PASS[BD_later_cont_P579]  W:PASS  N:PASS[P2_DAGGER_PASS_OPP_SUIT_D]`
- **Why it lost**: Over Brill's `2D` Michaels cue-bid (`5-6` majors), `HEAD` North (`KT762` diamonds + `A9` spades, 7 HCP) and `16`-HCP South both passed, defending `3H =` (`-140`) when NS make 12 tricks in `6D`/`6C` (`11` in `3NT`).

#### `#25 [seed=101 bd=47]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `NS` | Par: `NS: W 23H (-140)`
- **Hands**: `N=T96.K83.J6.AKQT9 (13)` | `E=Q872.J9754.A32.2 (7)` | `S=KJ53.62.QT9854.4 (6)` | `W=A4.AQT.K7.J87653 (14)`
- **DD**: `NS[NT:6/6 S:7/7 H:4/4 D:8/8 C:6/7]` | `EW[NT:6/6 S:5/5 H:8/9 D:5/5 C:6/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2D` by `S` (`8tr, +0`) -> `NS +90`
  `N:1C  E:1NT[BD_later_cont_P87_JPS_G15_is_favorable_vuln_1_1NT]  S:2D  W:PASS[BD_later_cont_P695]  N:PASS  E:PASS[BD_later_cont_P461_JPS_G1_combined_hcp_min_21_2D_JPS_G10_combined_hcp_min_21_PASS]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3C` by `S` (`7tr, -2`) -> `NS -200`
  `N:1NT[BD_open_uncont_P159]  E:PASS  S:3C[BD_later_uncont_P174]  W:PASS  N:PASS[BD_later_uncont_P634]  E:PASS`
- **Why it lost**: At T1 East overcalled `1NT` on `7` HCP (`Q872.J9754.A32.2`); at T2 North opened light `1NT` (`13` HCP) and South (`6` HCP, stiff club, 6 diamonds) bid `3C` (`BD_later_uncont_P174`) expecting a transfer/relay, which North passed for `-200`.

#### `#26 [seed=202 bd=13]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `NS` | Par: `NS: EW 345N (-660)`
- **Hands**: `N=95.9873.J7.AJ976 (6)` | `E=763.42.A43.KT432 (7)` | `S=KJT4.Q6.QT9852.8 (8)` | `W=AQ82.AKJT5.K6.Q5 (19)`
- **DD**: `NS[NT:1/1 S:3/3 H:1/1 D:6/6 C:3/3]` | `EW[NT:11/11 S:10/10 H:11/11 D:7/7 C:10/10]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `1H` by `W` (`11tr, +4`) -> `NS -200`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:PASS  W:1H[BD_open_uncont_P204]  N:PASS  E:PASS[BD_later_uncont_P139_suitc]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2S` by `N` (`3tr, -5`) -> `NS -500`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:PASS[BD_open_uncont_P63]  W:1H  N:1S[BD_later_cont_P73]  E:PASS  S:2S[R9_ADV_1S_RAISE_2S_L1]  W:PASS  N:PASS[BD_later_cont_P657]  E:PASS`
- **Why it lost**: At T1 East (`7` HCP: `A43` + `KT432`) passed `1H` (`3NT`/`4H` cold for EW); at T2 `BD_later_cont_P73` overcalled `1S` **vulnerable on a 2-card `95` spade suit and `6` HCP**, raised to `2S` for `-500` in a 4-2 fit.

#### `#27 [seed=202 bd=26]` — Det `-7` | Hyb `0` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 23S (-140)`
- **Hands**: `N=-.J642.KJ62.AJ975 (10)` | `E=KJT92.A.A9874.Q6 (14)` | `S=A643.75.QT5.KT82 (9)` | `W=Q875.KQT983.3.43 (7)`
- **DD**: `NS[NT:6/6 S:2/2 H:4/4 D:7/7 C:8/8]` | `EW[NT:4/4 S:9/9 H:7/8 D:5/6 C:2/2]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3D` by `E` (`5tr, -4`) -> `NS +400`
  `N:PASS  E:1S[BD_open_uncont_P231]  S:PASS  W:2S[BD_later_uncont_P259]  N:X  E:PASS[BD_later_uncont_P487]  S:2NT  W:PASS[BD_later_cont_P504]  N:PASS  E:3D[BD_later_cont_P527]  S:PASS  W:PASS[BD_later_cont_P778]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4S` by `E` (`9tr, -1`) -> `NS +100`
  `N:PASS[BD_open_uncont_P0]  E:1S  S:PASS[P2_DAGGER_PASS_OPP_SUIT_S]  W:4S  N:PASS[BD_later_cont_P397]  E:PASS  S:PASS[P2_DAGGER_PASS_OPP_SUIT_S]`
- **Why it lost (`Det`)**: After Brill South escaped a doubling trap via `2NT`, `HEAD` East bid `3D` (`BD_later_cont_P527`) directly into North's diamond suit (playing a 5-1 fit down 4, `-400` vul) instead of passing or competing `3S`.

#### `#28 [seed=202 bd=44]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `Both` | Par: `NS: EW 6D (-1370)`
- **Hands**: `N=J.9765.853.KQJ84 (7)` | `E=K32.AKT8.A9762.9 (14)` | `S=Q98754.Q43.QJ.A6 (11)` | `W=AT6.J2.KT4.T7532 (8)`
- **DD**: `NS[NT:3/3 S:4/4 H:4/4 D:1/1 C:5/5]` | `EW[NT:8/8 S:9/9 H:8/8 D:12/12 C:8/8]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `1NT` by `E` (`8tr, +1`) -> `NS -120`
  `N:PASS  E:1D[BD_open_uncont_P173]  S:1S  W:X[BD_later_cont_P240]  N:PASS  E:1NT[BD_later_cont_P180]  S:PASS  W:PASS[BD_later_cont_P230]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2S` by `S` (`4tr, -4`) -> `NS -400`
  `N:PASS[BD_open_uncont_P0]  E:1D  S:2S[BD_later_cont_P377]  W:PASS  N:PASS[BD_later_cont_P717]  E:PASS`
- **Why it lost**: Holding `11` HCP (`Q98754.Q43.QJ.A6`), `HEAD` South made a **weak jump overcall `2S` vulnerable** (`BD_later_cont_P377`) instead of `1S`, going down 4 (`-400` vs `-120`).

#### `#29 [seed=303 bd=03]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 3Hx, NS 3Cx (-100)`
- **Hands**: `N=KT.Q976.QJ8.9862 (8)` | `E=AQ98.53.T432.KQ5 (11)` | `S=732.AK42.K6.AT74 (14)` | `W=J654.JT8.A975.J3 (7)`
- **DD**: `NS[NT:6/6 S:5/5 H:8/8 D:5/5 C:8/8]` | `EW[NT:6/6 S:8/8 H:5/5 D:8/8 C:5/5]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2H` by `N` (`8tr, +0`) -> `NS +110`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:1C  W:1D[BD_later_cont_P73_JPS_G1_combined_hcp_min_21_1D]  N:1H  E:2D[R9_ADV_1D_RAISE_2D]  S:2H  W:PASS[BD_later_cont_P722]  N:PASS  E:PASS[BD_later_cont_P510]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2NT` by `S` (`6tr, -2`) -> `NS -200`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:1NT[BD_open_uncont_P159]  W:PASS  N:2C[BD_later_uncont_P52]  E:PASS  S:2D[BD_later_uncont_P526]  W:PASS  N:2NT[BD_later_uncont_P522]  E:PASS  S:PASS[BD_later_uncont_P402]  W:PASS`
- **Why it lost**: At T2 South opened `1NT` (`14` HCP), **denied a 4-card major via `2D`** (`BD_later_uncont_P526`) despite holding `AK42` in hearts, and North invited `2NT` — missing `2H =` and going `-200`.

#### `#30 [seed=303 bd=18]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `Both` | Par: `NS: N 4Hx, NS 5Cx (-100)`
- **Hands**: `N=T8652.AKJ.K75.K5 (14)` | `E=7.7543.AQ82.9832 (6)` | `S=93.Q862.J.AQJT76 (10)` | `W=AKQJ4.T9.T9643.4 (10)`
- **DD**: `NS[NT:7/4 S:5/4 H:9/8 D:3/3 C:10/10]` | `EW[NT:3/3 S:8/8 H:3/3 D:10/10 C:3/3]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3NT` by `N` (`7tr, -2`) -> `NS -200`
  `N:1S  E:2D[BD_later_cont_P84_JPS_G1_short_suit_wasted_hcp_0_2D]  S:X  W:PASS[BD_later_cont_P703]  N:2NT  E:PASS[BD_later_cont_P470]  S:3NT  W:PASS[BD_later_cont_P572]  N:PASS  E:PASS[BD_later_cont_P470]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `S` (`4tr, -5`) -> `NS -500`
  `N:1S[BD_open_uncont_P219]  E:PASS  S:1NT[BD_later_uncont_P153]  W:PASS  N:2S[BD_later_uncont_P221]  E:PASS  S:2NT[BD_later_uncont_P447]  W:PASS  N:3NT[BD_later_uncont_P414]  E:PASS  S:PASS[BD_later_uncont_P574]  W:PASS`
- **Why it lost**: North rebid a 5-card `T8652` spade suit (`2S`) over `1NT` and pushed to `3NT` from South's `J` diamond (`-5`, `-500` vs North's `K75` `-200`, while `4H`/`5C` make more tricks).

#### `#31 [seed=303 bd=20]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `None` | Par: `NS: EW 4S, EW 4H (-420)`
- **Hands**: `N=J7.53.962.AKQ873 (10)` | `E=942.Q2.KQT874.JT (8)` | `S=AQ6.T76.J53.9642 (7)` | `W=KT853.AKJ984.A.5 (15)`
- **DD**: `NS[NT:1/1 S:2/2 H:2/2 D:1/1 C:7/7]` | `EW[NT:6/6 S:10/10 H:10/10 D:10/10 C:6/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2D` by `E` (`10tr, +2`) -> `NS -130`
  `N:PASS  E:2D[BD_open_uncont_P66]  S:PASS  W:PASS[BD_later_uncont_P516]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `W` (`10tr, +0`) -> `NS -420`
  `N:PASS[BD_open_uncont_P48]  E:2D  S:PASS[FALLTHROUGH]  W:4H  N:PASS[BD_later_cont_P394_JPS_G1_combined_hcp_min_21_2D_JPS_G13_combined_hcp_min_21_PASS]  E:PASS  S:PASS[BD_later_cont_P470]`
- **Why it lost**: Opposite partner's weak `2D`, `HEAD` West (`KT853.AKJ984.A.5`, `15` HCP, `6-5` majors) passed `2D` (`BD_later_uncont_P516`), missing cold `4H`/`4S` (`-420`).

#### `#32 [seed=303 bd=46]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 5D (-400)`
- **Hands**: `N=K764.A87643.6.76 (7)` | `E=A853.-.98753.Q432 (6)` | `S=QT2.K92.JT.KJT85 (10)` | `W=J9.QJT5.AKQ42.A9 (17)`
- **DD**: `NS[NT:5/5 S:6/6 H:8/8 D:2/2 C:6/6]` | `EW[NT:8/7 S:7/6 H:5/5 D:11/11 C:7/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3NT` by `W` (`7tr, -2`) -> `NS +200`
  `N:2H  E:PASS[BD_later_cont_P612]  S:3H  W:3NT[BD_later_cont_P576]  N:PASS  E:PASS[BD_later_cont_P762]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `N` (`8tr, -2`) -> `NS -100`
  `N:2H[BD_open_uncont_P81]  E:PASS  S:4H[BD_later_uncont_P509]  W:PASS  N:PASS[BD_later_uncont_P634]  E:PASS`
- **Why it lost**: At T1 West overbid `3NT` over `2H-3H` (`-200`, `5D` makes `11`); at T2 South raised weak `2H` to `4H` (`BD_later_uncont_P509`) on a flat `3-3-2-5` 10-count (`-100`).

#### `#33 [seed=101 bd=10]` — Det `-6` | Hyb `-6` IMP | Dlr: `N` Vul: `NS` | Par: `NS: NS 4Sx (-200)`
- **Hands**: `N=A7.J7.KQ763.QJ43 (13)` | `E=4.KT96543.T94.96 (3)` | `S=KJT953.Q.J52.A87 (11)` | `W=Q862.A82.A8.KT52 (13)`
- **DD**: `NS[NT:4/4 S:9/9 H:3/3 D:9/9 C:8/8]` | `EW[NT:8/8 S:4/4 H:10/10 D:3/3 C:4/5]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4SX` by `S` (`9tr, -1`) -> `NS -200`
  `N:1D  E:2H[BD_later_cont_P294]  S:2S  W:4H[R9_ADV_2H_GAME_4H_SHP]  N:4S  E:PASS[BD_later_cont_P775]  S:PASS  W:X[BD_later_cont_P571]  N:PASS  E:PASS[BD_later_cont_P810]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `E` (`10tr, +0`) -> `NS -420`
  `N:1D[BD_open_uncont_P173]  E:3H  S:PASS[BD_later_cont_P779]  W:4H  N:PASS[BD_later_cont_P565]  E:PASS  S:PASS[BD_later_cont_P572]`
- **Why it lost**: T1 (`HEAD` EW) achieved Par (`4SX -1` = `EW +200`, helped by `R9_ADV_2H_GAME_4H_SHP`), but at T2 Brill's `3H` jump overcall shut out `HEAD` South (`KJT953.Q.J52.A87`, `11` HCP) so Brill played `4H =` undoubled (`NS -420`).

#### `#34 [seed=101 bd=17]` — Det `-6` | Hyb `-6` IMP | Dlr: `N` Vul: `NS` | Par: `NS: NS 12N (+120)`
- **Hands**: `N=73.A962.QT96.AJ5 (11)` | `E=94.843.J8532.Q94 (3)` | `S=KJT2.K75.K4.K732 (13)` | `W=AQ865.QJT.A7.T86 (13)`
- **DD**: `NS[NT:8/8 S:6/7 H:8/8 D:7/7 C:8/8]` | `EW[NT:5/5 S:6/6 H:5/5 D:6/6 C:5/5]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `1NT` by `S` (`8tr, +1`) -> `NS +120`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:1C  W:1S[BD_later_cont_P376]  N:X  E:PASS[BD_later_cont_P193]  S:1NT  W:PASS[BD_later_cont_P320]  N:PASS  E:PASS[BD_later_cont_P193]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `S` (`8tr, -1`) -> `NS -100`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:1NT[BD_open_uncont_P159]  W:PASS  N:2C[BD_later_uncont_P159]  E:PASS  S:2S[BD_later_uncont_P531]  W:PASS  N:3NT[BD_later_uncont_P460]  E:PASS  S:PASS[BD_later_uncont_P583]  W:PASS`
- **Why it lost**: `BD_open_uncont_P159` opened `1NT` on `13` HCP (`4-3-2-4`), and `11`-HCP North forced to `3NT` (`-1`, `-100` vs `+120`).

#### `#35 [seed=101 bd=45]` — Det `-6` | Hyb `-6` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 3N (+400)`
- **Hands**: `N=A92.84.T97642.Q5 (6)` | `E=6.KQ5.A85.KT8632 (12)` | `S=KQJ74.A93.K.AJ97 (18)` | `W=T853.JT762.QJ3.4 (4)`
- **DD**: `NS[NT:9/9 S:9/9 H:6/6 D:8/8 C:7/7]` | `EW[NT:4/4 S:4/3 H:7/7 D:5/5 C:6/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2S` by `S` (`9tr, +1`) -> `NS +140`
  `N:PASS  E:1NT[BD_open_uncont_P159]  S:2S  W:PASS[BD_later_cont_P616]  N:PASS  E:PASS[BD_later_cont_P493]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4S` by `S` (`9tr, -1`) -> `NS -100`
  `N:PASS[BD_open_uncont_P64]  E:1C  S:1S[BD_later_cont_P376]  W:X  N:2S[R9_ADV_1S_RAISE_2S_L1]  E:PASS  S:4S[R9_OPEN_JUMP_4S_STRONG]  W:PASS  N:PASS[BD_later_cont_P731]  E:PASS`
- **Why it lost**: After `R9_ADV_1S_RAISE_2S_L1` raised `1S` to `2S` on `A92` + `6` HCP, `R9_OPEN_JUMP_4S_STRONG` jumped to `4S -1` (`9` tricks; `3NT` makes `9` tricks and T1 stopped in `2S +1`).

#### `#36 [seed=303 bd=04]` — Det `-5` | Hyb `-6` IMP | Dlr: `N` Vul: `None` | Par: `NS: EW 3Hx (+100)`
- **Hands**: `N=A53.A6.KQJ965.A9 (18)` | `E=8.KQ732.T72.KQ43 (10)` | `S=QT42.T98.4.J8752 (3)` | `W=KJ976.J54.A83.T6 (9)`
- **DD**: `NS[NT:8/8 S:7/7 H:5/5 D:8/8 C:7/7]` | `EW[NT:5/5 S:6/6 H:8/8 D:5/5 C:5/5]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3H` by `E` (`8tr, -1`) -> `NS +50`
  `N:1D  E:1H[BD_later_cont_P292]  S:PASS  W:2H[R9_RESP_COMP_2H_L1]  N:3D  E:3H[R9_OPEN_COMP_3H_9FIT]  S:PASS  W:PASS[BD_later_cont_P770]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4S` by `S` (`7tr, -3`) -> `NS -150`
  `N:2C[BD_open_uncont_P183]  E:PASS  S:2S[BD_later_uncont_P532]  W:PASS  N:4S[BD_later_uncont_P488]  E:PASS  S:PASS[BD_later_uncont_P720]  W:PASS`
- **Why it lost**: At T1 `R9_*` competed accurately to `3H -1` (`+50`), but at T2 `HEAD` North opened `2C` on `18` HCP (`A53.A6.KQJ965.A9`) and jumped to `4S` over artificial `2S` (`BD_later_uncont_P532`) in a 4-3 fit (`-150`).

### Minor Swings (`#37`–`#65`, `-1` to `-5 IMP`)

| # | Board | Det | Hyb | T1 (`Brill NS` vs `HEAD EW`, Det) | T2 (`HEAD NS` vs `Brill EW`, Det) |
|---|---|---|---|---|---|
| `#37` | `s101 b22` | `-5` | `-5` | `1NT` by `E` (`5tr, -2`, `NS +100`) | `2C` by `E` (`8tr, +0`, `NS -90`) |
| `#38` | `s202 b34` | `-5` | `-5` | `2S` by `S` (`8tr, +0`, `NS +110`) | `2S` by `N` (`7tr, -1`, `NS -100`) |
| `#39` | `s202 b35` | `-5` | `-5` | `2D` by `W` (`9tr, +1`, `NS -110`) | `5C` by `N` (`8tr, -3`, `NS -300`) |
| `#40` | `s303 b19` | `-5` | `-5` | `Passed Out` (`NS +0`) | `3H` by `E` (`11tr, +2`, `NS -200`) |
| `#41` | `s303 b22` | `-5` | `-5` | `4S` by `S` (`12tr, +2`, `NS +480`) | `4C` by `E` (`7tr, -3`, `NS +300`) |
| `#42` | `s303 b29` | `-5` | `-5` | `2H` by `S` (`7tr, -1`, `NS -100`) | `4H` by `S` (`7tr, -3`, `NS -300`) |
| `#43` | `s303 b38` | `-5` | `-5` | `3NT` by `E` (`8tr, -1`, `NS +50`) | `2NT` by `E` (`8tr, +0`, `NS -120`) |
| `#44` | `s303 b44` | `-5` | `-5` | `2S` by `N` (`8tr, +0`, `NS +110`) | `4S` by `N` (`8tr, -2`, `NS -100`) |
| `#45` | `s202 b19` | `+12` | `-5` | Det: `2NT` by `N` (`7tr, -1`, `NS -100`) | Det: `2SX` by `E` (`6tr, -2`, `NS +500`) *(Hyb diverged)* |
| `#46` | `s303 b23` | `0` | `-4` | Det: `3NT` by `N` (`9tr, +0`, `NS +400`) | Det: `3NT` by `S` (`9tr, +0`, `NS +400`) *(Hyb diverged)* |
| `#47` | `s101 b40` | `-3` | `-3` | `3NT` by `E` (`6tr, -3`, `NS +300`) | `2NT` by `E` (`6tr, -2`, `NS +200`) |
| `#48` | `s202 b45` | `-3` | `-3` | `3NT` by `N` (`8tr, -1`, `NS -50`) | `4S` by `N` (`7tr, -3`, `NS -150`) |
| `#49` | `s202 b47` | `-3` | `-3` | `1NT` by `E` (`7tr, +0`, `NS -90`) | `1NTX` by `S` (`6tr, -1`, `NS -200`) |
| `#50` | `s303 b12` | `-3` | `-3` | `3NT` by `E` (`6tr, -3`, `NS +150`) | `4S` by `W` (`9tr, -1`, `NS +50`) |
| `#51` | `s303 b35` | `-3` | `-3` | `3NT` by `E` (`6tr, -3`, `NS +150`) | `1NT` by `E` (`6tr, -1`, `NS +50`) |
| `#52` | `s303 b43` | `-3` | `+3` | `3S` by `S` (`9tr, +0`, `NS +140`) | `3C` by `W` (`8tr, -1`, `NS +50`) |
| `#53` | `s101 b39` | `+5` | `-3` | Det: `4D` by `S` (`9tr, -1`, `NS -100`) | Det: `3S` by `W` (`8tr, -1`, `NS +100`) *(Hyb diverged)* |
| `#54` | `s101 b05` | `-2` | `-2` | `3H` by `S` (`8tr, -1`, `NS -50`) | `4H` by `S` (`8tr, -2`, `NS -100`) |
| `#55` | `s101 b20` | `-2` | `-2` | `2D` by `E` (`8tr, +0`, `NS -90`) | `2S` by `W` (`9tr, +1`, `NS -140`) |
| `#56` | `s101 b36` | `-2` | `-2` | `3C` by `W` (`7tr, -2`, `NS +100`) | `2H` by `E` (`7tr, -1`, `NS +50`) |
| `#57` | `s202 b01` | `-2` | `-2` | `3H` by `N` (`8tr, -1`, `NS -50`) | `4H` by `N` (`8tr, -2`, `NS -100`) |
| `#58` | `s202 b09` | `-2` | `-2` | `1NT` by `S` (`6tr, -1`, `NS -50`) | `2C` by `E` (`9tr, +1`, `NS -110`) |
| `#59` | `s202 b28` | `-2` | `-2` | `3NT` by `E` (`10tr, +1`, `NS -430`) | `4H` by `E` (`12tr, +2`, `NS -480`) |
| `#60` | `s303 b06` | `-2` | `-2` | `3D` by `N` (`7tr, -2`, `NS -100`) | `2C` by `E` (`11tr, +3`, `NS -150`) |
| `#61` | `s101 b09` | `-1` | `-1` | `4H` by `N` (`12tr, +2`, `NS +480`) | `3NT` by `N` (`11tr, +2`, `NS +460`) |
| `#62` | `s101 b11` | `-1` | `-1` | `2D` by `S` (`10tr, +2`, `NS +130`) | `2S` by `W` (`6tr, -2`, `NS +100`) |
| `#63` | `s101 b28` | `-1` | `-1` | `4S` by `E` (`10tr, +0`, `NS -620`) | `4H` by `W` (`11tr, +1`, `NS -650`) |
| `#64` | `s303 b00` | `-1` | `-1` | `4S` by `S` (`10tr, +0`, `NS +620`) | `3NT` by `S` (`9tr, +0`, `NS +600`) |
| `#65` | `s303 b34` | `-1` | `+6` | `3D` by `N` (`6tr, -3`, `NS -150`) | `3H` by `E` (`10tr, +1`, `NS -170`) |

---

## 3. Diagnostic Seeds (`seed=7, 42, 99`) — 56 Det / 58 Hyb Losses

*(Note: Round 9 fixed `seed=42 bd=24`, formerly `-11 IMP` on `1H-(2C)-PASS-PASS-PASS`, to **`0 IMP` deterministic** — `4H = (+620)` at both tables; see minor `#38` below where `--bayes-b hybrid` still dropped `-5 IMP`.)*

### Major & Medium Swings (`#01`–`#31`, `-6` to `-15 IMP`)

#### `#01 [seed=42 bd=30]` — Det `-15` | Hyb `-15` IMP | Dlr: `N` Vul: `Both` | Par: `NS: EW 4S (-620)`
- **Hands**: `N=862.KQJ65.QT95.K (11)` | `E=Q974.-.AK4.QJT765 (12)` | `S=JT3.T9.873.A8432 (5)` | `W=AK5.A87432.J62.9 (12)`
- **DD**: `NS[NT:4/4 S:3/3 H:5/5 D:5/5 C:3/3]` | `EW[NT:9/9 S:10/10 H:8/8 D:7/7 C:10/10]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4HX` by `E` (`8tr, -2`) -> `NS +500`
  `N:PASS  E:1NT[BD_open_uncont_P159]  S:PASS  W:4D[BD_later_uncont_P151]  N:PASS  E:4H[BD_later_uncont_P700]  S:PASS  W:PASS[BD_later_uncont_P636]  N:X  E:PASS[BD_later_uncont_P721]  S:PASS  W:PASS[BD_later_uncont_P636]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `E` (`9tr, +0`) -> `NS -600`
  `N:PASS[BD_open_uncont_P4]  E:1C  S:1D[BD_later_cont_P73_JPS_G1_combined_hcp_min_21_1D]  W:2H  N:PASS[BD_later_cont_P722]  E:3NT  S:PASS[BD_later_cont_P470]  W:PASS  N:PASS[BD_later_cont_P572]`
- **Why it lost**: `BD_open_uncont_P159` opened **`1NT` with a heart void and 6 clubs (`4-0-3-6`, 12 HCP!)**, sending West (`A87432`) via `4D` Texas transfer into `4HX -2` (`+500`) instead of `3NT`/`4S` (`-600`).

#### `#02 [seed=99 bd=03]` — Det `-15` | Hyb `-13` IMP | Dlr: `N` Vul: `NS` | Par: `NS: NS 7N (+2220)`
- **Hands**: `N=985.A975.AQ8.543 (10)` | `E=K2.KJ.JT6432.J92 (9)` | `S=AQT743.Q3.K.AKQ8 (20)` | `W=J6.T8642.975.T76 (1)`
- **DD**: `NS[NT:13/13 S:13/13 H:11/11 D:9/9 C:13/13]` | `EW[NT:0/0 S:0/0 H:2/2 D:4/4 C:0/0]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `6S` by `S` (`13tr, +1`) -> `NS +1460`
  `N:PASS  E:2D[BD_open_uncont_P65]  S:X  W:PASS[BD_later_uncont_P512]  N:2NT  E:PASS[BD_later_cont_P456_JPS_G6_opp_suit_stoppers_1_PASS]  S:3S  W:PASS[BD_later_cont_P461_JPS_G1_combined_hcp_min_21_2D_JPS_G10_combined_hcp_min_21_PASS]  N:4D  E:PASS[BD_later_cont_P470]  S:4NT  W:PASS[BD_later_cont_P470]  N:5H  E:PASS[BD_later_cont_P475]  S:6S  W:PASS[BD_later_cont_P473]  N:PASS  E:PASS[BD_later_cont_P479]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3H` by `N` (`11tr, +2`) -> `NS +200`
  `N:PASS[BD_open_uncont_P0]  E:2D  S:X[R5_POWER_X_OVER_PREEMPT]  W:PASS  N:3H[R6_PREEMPT_X_JUMP_3H]  E:PASS  S:PASS[BD_later_cont_P769]  W:PASS`
- **Why it lost**: After `2D-(X)-P-3H`, `HEAD` South (`20` HCP, `AQT743.Q3.K.AKQ8`) passed `3H` (`BD_later_cont_P769`), stopping in a 4-2 heart partscore when `6S`/`7NT` (`13` tricks) are cold.

#### `#03 [seed=7 bd=47]` — Det `-10` | Hyb `-15` IMP | Dlr: `N` Vul: `EW` | Par: `NS: NS 7D (+2140)`
- **Hands**: `N=K86.K953.AKQT72.- (15)` | `E=J9532.Q72.63.976 (3)` | `S=A.AT4.984.AQJT82 (15)` | `W=QT74.J86.J5.K543 (7)`
- **DD**: `NS[NT:12/12 S:9/9 H:12/12 D:13/13 C:12/12]` | `EW[NT:1/1 S:4/4 H:1/1 D:0/0 C:1/1]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `6D` by `N` (`13tr, +1`) -> `NS +940`
  `N:1D  E:1S[BD_later_cont_P127_JPS_G1_combined_hcp_min_21_1S]  S:3NT  W:PASS[BD_later_cont_P748]  N:6D  E:PASS[BD_later_cont_P473]  S:PASS  W:PASS[BD_later_cont_P569]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `S` (`12tr, +3`) -> `NS +490`
  `N:1D[BD_open_uncont_P180]  E:PASS  S:3NT[BD_later_uncont_P117]  W:PASS  N:PASS[BD_later_uncont_P585]  E:PASS`
- **Why it lost**: `1D-3NT` (`BD_later_uncont_P117`) on `A.AT4.984.AQJT82` (`15` HCP, `6`-card clubs, diamond support) jammed space and North (`6-4` with a club void) passed `3NT` (`BD_later_uncont_P585`), missing `6D`/`7D`.

#### `#04 [seed=7 bd=20]` — Det `-14` | Hyb `-14` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 6S (+980)`
- **Hands**: `N=KJ5.AKJ7.AJ753.6 (17)` | `E=T73.QT832.64.J53 (3)` | `S=AQ62.64.KQ82.T82 (11)` | `W=984.95.T9.AKQ974 (9)`
- **DD**: `NS[NT:7/7 S:12/12 H:9/9 D:12/12 C:7/7]` | `EW[NT:2/2 S:1/1 H:4/4 D:0/0 C:6/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `1HX` by `E` (`4tr, -3`) -> `NS +800`
  `N:1D  E:1H[BD_later_cont_P87_JPS_G1_long_suit_intermediates_2_1H]  S:X  W:PASS[FALLTHROUGH]  N:PASS  E:PASS[BD_later_cont_P87]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `S` (`7tr, -2`) -> `NS -200`
  `N:1D[BD_open_uncont_P180]  E:PASS  S:1S[BD_later_uncont_P319]  W:PASS  N:2D[BD_later_uncont_P149]  E:PASS  S:2NT[BD_later_uncont_P522]  W:PASS  N:3C[BD_later_uncont_P433]  E:PASS  S:3NT[BD_later_uncont_P637]  W:PASS  N:PASS[BD_later_uncont_P585]  E:PASS`
- **Why it lost**: At T1 `HEAD` East overcalled `1H` vulnerable on **3 HCP** (`QT832`) for `1HX -800`; at T2 `HEAD` NS bid `3NT` (`-2` off 6 club tricks) despite `x` opposite `T82` in clubs when `5D`/`6D`/`6S` make.

#### `#05 [seed=42 bd=43]` — Det `-14` | Hyb `-13` IMP | Dlr: `N` Vul: `Both` | Par: `NS: EW 45S (-650)`
- **Hands**: `N=T8.AJ43.QT62.T76 (7)` | `E=AKQJ743.96.AJ.K2 (18)` | `S=96.KT875.853.943 (3)` | `W=52.Q2.K974.AQJ85 (12)`
- **DD**: `NS[NT:0/0 S:0/0 H:5/5 D:2/2 C:0/0]` | `EW[NT:8/8 S:11/11 H:8/8 D:9/9 C:11/11]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `6D` by `W` (`9tr, -3`) -> `NS +300`
  `N:PASS  E:1S[BD_open_uncont_P231]  S:PASS  W:3NT[BD_later_uncont_P154]  N:PASS  E:4NT[BD_later_uncont_P573]  S:PASS  W:5D[P1_RKCB_0314_5D]  N:PASS  E:5NT[BD_later_uncont_P729]  S:PASS  W:6D[P1_KASK_RESP_6D]  N:PASS  E:PASS[BD_later_uncont_P750]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4S` by `E` (`11tr, +1`) -> `NS -650`
  `N:PASS[BD_open_uncont_P0]  E:1S  S:PASS[BD_later_cont_P87]  W:2C  N:2D[BD_later_cont_P470_JPS_G9_opp_suit_stoppers_0_2D]  E:3S  S:PASS[BD_later_cont_P775]  W:4S  N:PASS[BD_later_cont_P470]  E:PASS  S:PASS[BD_later_cont_P470]`
- **Why it lost**: After `1S-3NT-4NT(RKCB)-5D-5NT(King ask)-6D`, `BD_later_uncont_P750` **passed `6D` (a King-ask response!)** instead of signing off in `6S` (and EW were off `HA` + `HK` anyway).

#### `#06 [seed=99 bd=23]` — Det `-14` | Hyb `-8` IMP | Dlr: `N` Vul: `None` | Par: `NS: NS 6Hx, NS 6Cx (-300)`
- **Hands**: `N=QJ.AQ9642.6.QJ43 (12)` | `E=KT92.75.AKQT32.8 (12)` | `S=63.JT83.8.AK9762 (8)` | `W=A8754.K.J9754.T5 (8)`
- **DD**: `NS[NT:2/2 S:1/1 H:10/10 D:1/1 C:10/10]` | `EW[NT:1/1 S:11/11 H:1/1 D:11/11 C:1/1]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4H` by `N` (`10tr, +0`) -> `NS +420`
  `N:1H  E:2D[BD_later_cont_P202]  S:2H  W:PASS[BD_later_cont_P722]  N:3H  E:PASS[BD_later_cont_P557]  S:4H  W:PASS[BD_later_cont_P565]  N:PASS  E:PASS[BD_later_cont_P565]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `5DX` by `E` (`11tr, +0`) -> `NS -550`
  `N:1H[BD_open_uncont_P201]  E:2D  S:4H[R9_RESP_GAME_4H_SHORT]  W:5D  N:PASS[BD_later_cont_P822]  E:PASS  S:X[BD_later_cont_P571]  W:PASS  N:PASS[BD_later_cont_P827]  E:PASS`
- **Why it lost**: At T1 West (`5-5` `A8754`/`J9754`) failed to raise `2D`; at T2 `R9_RESP_GAME_4H_SHORT` bid `4H` (fixing the old `1H-2D-PASS` dropout), pushing Brill into making `5D`, which `BD_later_cont_P571` then penalty-doubled on `8` HCP (`-550`).

#### `#07 [seed=7 bd=37]` — Det `-13` | Hyb `-13` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 4H (+420)`
- **Hands**: `N=KQT.AQ643.98.QT3 (13)` | `E=A8.J975.T743.874 (5)` | `S=J9754.KT2.Q.AJ62 (11)` | `W=632.8.AKJ652.K95 (11)`
- **DD**: `NS[NT:5/5 S:9/9 H:10/10 D:4/4 C:9/9]` | `EW[NT:7/7 S:3/3 H:3/3 D:9/9 C:3/3]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4H` by `N` (`10tr, +0`) -> `NS +620`
  `N:1H  E:2D[BD_later_cont_P84_JPS_G1_short_suit_wasted_hcp_0_2D]  S:3D  W:PASS[BD_later_cont_P776]  N:4H  E:PASS[P2_DAGGER_PASS_OPP_SUIT_D]  S:PASS  W:PASS[BD_later_cont_P572]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `1NT` by `N` (`5tr, -2`) -> `NS -200`
  `N:1H[BD_open_uncont_P190]  E:PASS  S:1S[BD_later_uncont_P319]  W:PASS  N:1NT[BD_later_uncont_P161]  E:PASS  S:PASS[BD_later_uncont_P227]  W:PASS`
- **Why it lost**: At T1 East overcalled `2D` vul on `5` HCP (`T743`), handing Brill a `3D` cue-bid to `4H`; at T2 South (`11` HCP, `KT2` hearts, stiff `DQ`) passed `1H-1S-1NT` (`-200`) instead of showing support/game values.

#### `#08 [seed=42 bd=27]` — Det `-13` | Hyb `-13` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 45S (+450)`
- **Hands**: `N=AQJ842.A7.AK7.K7 (21)` | `E=K76.QJT3.JT62.QJ (10)` | `S=953.5.9843.A8432 (4)` | `W=T.K98642.Q5.T965 (5)`
- **DD**: `NS[NT:7/7 S:11/11 H:6/6 D:9/9 C:10/10]` | `EW[NT:3/3 S:2/2 H:7/7 D:3/3 C:3/3]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `5S` by `N` (`11tr, +0`) -> `NS +650`
  `N:2C  E:PASS[BD_later_cont_P669]  S:2D  W:PASS[BD_later_cont_P461_JPS_G1_combined_hcp_min_21_2D_JPS_G10_combined_hcp_min_21_PASS]  N:2S  E:PASS[BD_later_cont_P467]  S:3S  W:PASS[BD_later_cont_P470]  N:4C  E:PASS[BD_later_cont_P470]  S:4S  W:PASS[BD_later_cont_P470]  N:5S  E:PASS[BD_later_cont_P479]  S:PASS  W:PASS[BD_later_cont_P473]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `N` (`7tr, -2`) -> `NS -200`
  `N:2NT[BD_open_uncont_P248]  E:PASS  S:3NT[BD_later_uncont_P382]  W:PASS  N:PASS[BD_later_uncont_P581]  E:PASS`
- **Why it lost**: North opened `2NT` (`BD_open_uncont_P248`) on `21` HCP with a **6-card `AQJ842` spade suit**, burying the spade fit (`3NT -2` vs `5S =`).

#### `#09 [seed=99 bd=10]` — Det `-12` | Hyb `-12` IMP | Dlr: `N` Vul: `None` | Par: `NS: NS 5Sx, NS 5Hx (-100)`
- **Hands**: `N=QT9832.JT765.7.K (6)` | `E=J6.K32.AQT2.QT98 (12)` | `S=A54.AQ8.964.7642 (10)` | `W=K7.94.KJ853.AJ53 (12)`
- **DD**: `NS[NT:3/3 S:10/10 H:10/10 D:3/3 C:3/3]` | `EW[NT:10/9 S:3/3 H:3/3 D:10/10 C:10/10]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3H` by `S` (`10tr, +1`) -> `NS +170`
  `N:PASS  E:1D[BD_open_uncont_P173]  S:PASS  W:2D[BD_later_uncont_P125]  N:3D  E:PASS[BD_later_cont_P776]  S:3H  W:PASS[BD_later_cont_P546]  N:PASS  E:PASS[BD_later_cont_P545]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `E` (`10tr, +1`) -> `NS -430`
  `N:PASS[BD_open_uncont_P117]  E:1D  S:PASS[BD_later_cont_P188]  W:2D  N:PASS[BD_later_cont_P418]  E:2NT  S:PASS[BD_later_cont_P470]  W:3NT  N:PASS[BD_later_cont_P443]  E:PASS  S:PASS[BD_later_cont_P470]`
- **Why it lost**: Over `1D-2D`, Brill North cue-bid `3D` Michaels (`6-5` majors) to win `3H +1` and disrupt `3NT`, whereas `HEAD` North passed (`BD_later_cont_P418`).

#### `#10 [seed=99 bd=20]` — Det `-12` | Hyb `-12` IMP | Dlr: `N` Vul: `EW` | Par: `NS: E 4S, EW 4H (-420)`
- **Hands**: `N=8.QJ92.QT83.QJ73 (8)` | `E=AQT3.AK8.A754.K6 (20)` | `S=K9754.3.K962.T52 (6)` | `W=J62.T7654.J.A984 (6)`
- **DD**: `NS[NT:5/5 S:2/2 H:3/3 D:6/6 C:5/5]` | `EW[NT:8/8 S:10/9 H:10/10 D:6/7 C:8/8]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3NT` by `E` (`8tr, -1`) -> `NS +100`
  `N:PASS  E:2NT[BD_open_uncont_P186]  S:PASS  W:3NT[BD_later_uncont_P394]  N:PASS  E:PASS[BD_later_uncont_P581]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `E` (`10tr, +0`) -> `NS -620`
  `N:PASS[BD_open_uncont_P0]  E:2NT  S:PASS[BD_later_cont_P456_JPS_G6_opp_suit_stoppers_1_PASS]  W:3D  N:PASS[FALLTHROUGH]  E:3H  S:PASS[BD_later_cont_P470]  W:3NT  N:PASS[BD_later_cont_P443]  E:4H  S:PASS[BD_later_cont_P470]  W:PASS  N:PASS[BD_later_cont_P443]`
- **Why it lost**: Opposite `2NT`, `HEAD` West (`6` HCP, 5 hearts `T7654`, singleton `DJ`) blasted `3NT` (`-1`, `+100`) instead of transferring `3D -> 4H =` (`-620`).

#### `#11 [seed=99 bd=24]` — Det `-12` | Hyb `-12` IMP | Dlr: `N` Vul: `NS` | Par: `NS: NS 5Hx (-200)`
- **Hands**: `N=T2.KT8542.T97.T5 (3)` | `E=K964.Q76.AKJ5.J8 (14)` | `S=AQJ853.AJ9.Q832.- (14)` | `W=7.3.64.AKQ976432 (9)`
- **DD**: `NS[NT:1/1 S:9/9 H:10/10 D:7/7 C:1/1]` | `EW[NT:8/4 S:4/3 H:2/2 D:6/5 C:11/11]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `1S` by `S` (`9tr, +2`) -> `NS +140`
  `N:PASS  E:1D[BD_open_uncont_P173]  S:1S  W:PASS[FALLTHROUGH]  N:PASS  E:PASS[BD_later_cont_P190]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `5CX` by `W` (`11tr, +0`) -> `NS -550`
  `N:2H[BD_open_uncont_P89]  E:X  S:4H[R9_W2_GAME_4H_HCP]  W:5C  N:PASS[BD_later_cont_P821]  E:PASS  S:X[P2_DAGGER_PENALTY_X_5LVL_SAC]  W:PASS  N:PASS[BD_later_cont_P827]  E:PASS`
- **Why it lost**: At T1 `HEAD` West passed `1S` (`FALLTHROUGH`) holding **9 solid clubs (`AKQ976432`)** when `5C` makes; at T2 `P2_DAGGER_PENALTY_X_5LVL_SAC` doubled `5C` with a club void (`-550` vs `5HX -200`).

#### `#12 [seed=7 bd=12]` — Det `0` | Hyb `-12` IMP | Dlr: `N` Vul: `None` | Par: `NS: EW 345N (-460)`
- **Hands**: `N=J964.J.J642.AK85 (10)` | `E=AK82.T42.QT.Q962 (11)` | `S=T75.Q87653.75.T4 (2)` | `W=Q3.AK9.AK983.J73 (17)`
- **DD**: `NS[NT:1/1 S:3/3 H:5/5 D:2/2 C:2/2]` | `EW[NT:11/11 S:9/9 H:8/8 D:10/10 C:11/11]`
- **T1 (`Brill NS` vs `HEAD EW`)**: Det `3NT` by `W` (`11tr, +2`) -> `NS -460`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:PASS  W:1NT[BD_open_uncont_P179]  N:PASS  E:2C[BD_later_uncont_P185]  S:PASS  W:2D[BD_later_uncont_P526]  N:PASS  E:3NT[BD_later_uncont_P523]  S:PASS  W:PASS[BD_later_uncont_P583]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: Det `3NT` by `W` (`11tr, +2`) -> `NS -460`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:2H[BD_open_uncont_P89]  W:2NT  N:PASS[FALLTHROUGH]  E:3C  S:PASS[BD_later_cont_P461_JPS_G1_combined_hcp_min_21_2D_JPS_G10_combined_hcp_min_21_PASS]  W:3D  N:PASS[BD_later_cont_P554]  E:3NT  S:PASS[BD_later_cont_P470]  W:PASS  N:PASS[BD_later_cont_P572]`
- **Why it lost (`Hyb` only)**: Deterministic pushed (`3NT +2` = `-460` at both tables), while `hybrid` search diverged to `-12 IMP`.

#### `#13 [seed=7 bd=26]` — Det `-11` | Hyb `-11` IMP | Dlr: `N` Vul: `EW` | Par: `NS: W 3N (-400)`
- **Hands**: `N=KJ54.T4.2.QT8653 (6)` | `E=32.K9876.AQ76.72 (9)` | `S=T86.AQ532.T853.K (9)` | `W=AQ97.J.KJ94.AJ94 (16)`
- **DD**: `NS[NT:4/4 S:5/5 H:4/4 D:3/3 C:6/6]` | `EW[NT:8/9 S:7/7 H:8/8 D:9/9 C:7/7]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `1S` by `W` (`7tr, +0`) -> `NS -80`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:PASS  W:1D[BD_open_uncont_P178]  N:PASS  E:1H[BD_later_uncont_P130]  S:PASS  W:1S[BD_later_uncont_P319]  N:PASS  E:PASS[BD_later_uncont_P141]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `W` (`9tr, +0`) -> `NS -600`
  `N:1D[BD_open_uncont_P48_JPS_G8_controls_2_1D]  E:1H  S:PASS[BD_later_cont_P288]  W:3NT  N:PASS[BD_later_cont_P443]  E:PASS  S:PASS[BD_later_cont_P572]`
- **Why it lost**: At T1 `HEAD` East (`9` HCP, `AQ76` diamonds) passed `1D-1H-1S` (`-80`); at T2 `HEAD` North opened **`1D` on singleton `2` and `6` HCP**, driving Brill EW to `3NT =` (`-600`).

#### `#14 [seed=42 bd=18]` — Det `-11` | Hyb `-6` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 45H (-450)`
- **Hands**: `N=K98764.87.KQJT.8 (9)` | `E=QJ2.QT93.A8.JT73 (10)` | `S=T53.K5.96532.A95 (7)` | `W=A.AJ642.74.KQ642 (14)`
- **DD**: `NS[NT:2/2 S:8/8 H:1/2 D:8/8 C:1/1]` | `EW[NT:9/9 S:5/5 H:11/11 D:5/5 C:11/11]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3S` by `N` (`8tr, -1`) -> `NS -50`
  `N:2S  E:PASS[BD_later_cont_P721]  S:3S  W:PASS[BD_later_cont_P545]  N:PASS  E:PASS[BD_later_cont_P470]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `W` (`9tr, +0`) -> `NS -600`
  `N:2S[P2_DAGGER_WEAK_2S_64_SHAPE]  E:PASS  S:PASS[FALLTHROUGH]  W:X  N:PASS[BD_later_uncont_P439]  E:3C  S:PASS[BD_later_cont_P549]  W:3NT  N:PASS[BD_later_cont_P443]  E:PASS  S:PASS[BD_later_cont_P565]`
- **Why it lost**: `R9_W2_RAISE_3S` was pruned by `Val2500`, so `HEAD` South still hit `FALLTHROUGH` (`PASS`) over `2S` with `T53` + `HK` + `CA`, letting Brill balance `X -> 3NT =` (`-600`).

#### `#15 [seed=99 bd=25]` — Det `-11` | Hyb `0` IMP | Dlr: `N` Vul: `EW` | Par: `NS: EW 45S, EW 45H (-450)`
- **Hands**: `N=A962.98.AKJ9.J82 (13)` | `E=K754.AKQT7.Q76.5 (14)` | `S=J3.543.T8543.763 (1)` | `W=QT8.J62.2.AKQT94 (12)`
- **DD**: `NS[NT:2/2 S:2/2 H:1/1 D:6/6 C:1/1]` | `EW[NT:10/10 S:11/11 H:11/11 D:7/7 C:11/11]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2D` by `N` (`6tr, -2`) -> `NS -100`
  `N:1D  E:1H[BD_later_cont_P292]  S:PASS  W:PASS[FALLTHROUGH]  N:X  E:PASS[BD_later_cont_P286]  S:2D  W:PASS[BD_later_cont_P493]  N:PASS  E:PASS[BD_later_cont_P521]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `E` (`11tr, +1`) -> `NS -650`
  `N:1D[BD_open_uncont_P173]  E:1H  S:2D[BD_later_cont_P193_JPS_G2_long_suit_intermediates_2_2D]  W:3D  N:PASS[BD_later_cont_P776]  E:4H  S:PASS[P2_DAGGER_PASS_OPP_SUIT_D]  W:PASS  N:PASS[BD_later_cont_P572]`
- **Why it lost (`Det`)**: `Val2500` pruned `R9_ADV_1H_CUE_2D`/`R9_ADV_1H_RAISE_2H`, leaving `HEAD` West (`12` HCP, `J62` hearts + `AKQT94` clubs) in `FALLTHROUGH` (`PASS`) over `1D-(1H)-PASS` (`Hybrid` tied `0 IMP`).

#### `#16 [seed=7 bd=19]` — Det `-10` | Hyb `0` IMP | Dlr: `N` Vul: `Both` | Par: `NS: EW 45H (-650)`
- **Hands**: `N=K98642.AT.965.KQ (12)` | `E=A.KQJ54.J4.J8753 (12)` | `S=JT3.986.K872.T96 (4)` | `W=Q75.732.AQT3.A42 (12)`
- **DD**: `NS[NT:3/3 S:6/6 H:2/2 D:4/4 C:2/2]` | `EW[NT:10/10 S:7/7 H:11/11 D:9/9 C:11/11]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2S` by `N` (`6tr, -2`) -> `NS -200`
  `N:1S  E:2H[BD_later_cont_P264]  S:PASS  W:PASS[FALLTHROUGH]  N:2S  E:PASS[BD_later_cont_P493]  S:PASS  W:PASS[BD_later_cont_P493]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `W` (`11tr, +1`) -> `NS -650`
  `N:1S[BD_open_uncont_P231]  E:2S  S:PASS[BD_later_cont_P612]  W:4H  N:PASS[BD_later_cont_P561]  E:PASS  S:PASS[BD_later_cont_P569]`
- **Why it lost (`Det`)**: Over `1S-(2H)-PASS`, `HEAD` West (`12` HCP, `732` hearts) hit `FALLTHROUGH` (`PASS`) and missed `4H +1` (`Hybrid` tied `0 IMP`).

#### `#17 [seed=7 bd=32]` — Det `-10` | Hyb `+1` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 6Dx (-1100)`
- **Hands**: `N=J83.J854.JT8653.- (3)` | `E=A9.A9732.-.KQJT32 (14)` | `S=K7642.Q6.A97.975 (9)` | `W=QT5.KT.KQ42.A864 (14)`
- **DD**: `NS[NT:2/2 S:5/5 H:2/3 D:7/7 C:1/1]` | `EW[NT:11/11 S:7/8 H:10/10 D:6/6 C:12/12]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2H` by `E` (`10tr, +2`) -> `NS -170`
  `N:PASS  E:1C[BD_open_uncont_P193]  S:1S  W:X[BD_later_cont_P240]  N:PASS  E:2H[BD_later_cont_P260]  S:PASS  W:PASS[FALLTHROUGH]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `E` (`11tr, +2`) -> `NS -660`
  `N:PASS[BD_open_uncont_P64]  E:1C  S:1S[BD_later_cont_P165]  W:2S  N:PASS[BD_later_cont_P612]  E:2NT  S:PASS[P2_DAGGER_PASS_OPP_SUIT_S]  W:3NT  N:PASS[BD_later_cont_P562]  E:PASS  S:PASS[P2_DAGGER_PASS_OPP_SUIT_S]`
- **Why it lost (`Det`)**: After West's negative double and East's `2H` reverse, `14`-HCP West hit `FALLTHROUGH` (`PASS`), stopping in `2H +2` with `28` combined HCP (`3NT`/`6C` cold). (`Hybrid` recovered `+1 IMP`.)

#### `#18 [seed=42 bd=20]` — Det `-10` | Hyb `-10` IMP | Dlr: `N` Vul: `None` | Par: `NS: N 34N (+430)`
- **Hands**: `N=AQ4.AK86.KT.AK87 (23)` | `E=K97.T53.AJ953.J6 (9)` | `S=T865.Q2.84.Q9432 (4)` | `W=J32.J974.Q762.T5 (4)`
- **DD**: `NS[NT:10/8 S:10/9 H:9/8 D:7/6 C:11/10]` | `EW[NT:3/3 S:3/3 H:4/4 D:5/5 C:2/2]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3NT` by `N` (`10tr, +1`) -> `NS +430`
  `N:2C  E:PASS[BD_later_cont_P669]  S:2D  W:PASS[P2_DAGGER_PASS_OPP_SUIT_D]  N:2NT  E:PASS[BD_later_cont_P470]  S:3C  W:PASS[P2_DAGGER_PASS_OPP_SUIT_D]  N:3H  E:PASS[BD_later_cont_P470]  S:3NT  W:PASS[P2_DAGGER_PASS_OPP_SUIT_D]  N:PASS  E:PASS[BD_later_cont_P470]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4S` by `S` (`9tr, -1`) -> `NS -50`
  `N:2C[BD_open_uncont_P171]  E:PASS  S:2S[BD_later_uncont_P532]  W:PASS  N:4S[BD_later_uncont_P488]  E:PASS  S:PASS[BD_later_uncont_P720]  W:PASS`
- **Why it lost**: Identical `2C - 2S - 4S` bug to `s303 b04`: `BD_later_uncont_P532` bids `2S` on `T865` (`4` HCP) and `BD_later_uncont_P488` raises `AQ4` to `4S -1` in a 4-3 fit instead of `2NT`/`3NT` (`+430`).

#### `#19 [seed=99 bd=29]` — Det `-10` | Hyb `0` IMP | Dlr: `N` Vul: `Both` | Par: `NS: EW 5H (-650)`
- **Hands**: `N=T8764.Q9.87.AK97 (9)` | `E=KJ532.JT7.A2.532 (9)` | `S=Q.86.KQJT654.864 (8)` | `W=A9.AK5432.93.QJT (14)`
- **DD**: `NS[NT:2/2 S:4/4 H:2/2 D:8/8 C:6/6]` | `EW[NT:10/10 S:8/8 H:11/11 D:5/5 C:6/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4D` by `S` (`8tr, -2`) -> `NS -200`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:3D  W:PASS[BD_later_cont_P543]  N:4D  E:PASS[BD_later_cont_P456_JPS_G6_opp_suit_stoppers_1_PASS]  S:PASS  W:PASS[BD_later_cont_P545]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `W` (`11tr, +1`) -> `NS -650`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:2D[BD_open_uncont_P74]  W:2H  N:PASS[BD_later_cont_P721]  E:3H  S:PASS[BD_later_cont_P443]  W:4H  N:PASS[BD_later_cont_P565]  E:PASS  S:PASS[BD_later_cont_P443]`
- **Why it lost (`Det`)**: At T1 Brill opened `3D` on 7-card `KQJT654` and `HEAD` West (`14` HCP, `AK5432` hearts) passed (`BD_later_cont_P543`); at T2 `HEAD` South opened only `2D` (`BD_open_uncont_P74`), letting Brill EW bid `2H -> 4H +1`.

#### `#20 [seed=7 bd=29]` — Det `-9` | Hyb `-9` IMP | Dlr: `N` Vul: `None` | Par: `NS: NS 4Sx (-300)`
- **Hands**: `N=853.3.KT7654.KJ7 (7)` | `E=AK74.AJ874.9.A64 (16)` | `S=QJ962.65.AQ2.QT9 (11)` | `W=T.KQT92.J83.8532 (6)`
- **DD**: `NS[NT:5/5 S:8/8 H:3/3 D:8/8 C:4/4]` | `EW[NT:7/7 S:5/5 H:10/10 D:4/4 C:9/9]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `3D` by `N` (`8tr, -1`) -> `NS -50`
  `N:2D  E:2H[BD_later_cont_P699]  S:3D  W:PASS[BD_later_cont_P775]  N:PASS  E:PASS[BD_later_cont_P579]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `4H` by `E` (`10tr, +0`) -> `NS -420`
  `N:PASS[BD_open_uncont_P64]  E:1H  S:1S[BD_later_cont_P376]  W:4H  N:PASS[BD_later_cont_P749]  E:PASS  S:PASS[BD_later_cont_P443]`
- **Why it lost**: Over `2D-(2H)-3D`, `HEAD` West passed (`BD_later_cont_P775`) with **5-card `KQT92` support and singleton `ST`**, letting NS buy `3D -1` while `4H =` (`-420`) is cold.

#### `#21 [seed=42 bd=39]` — Det `-1` | Hyb `-9` IMP | Dlr: `N` Vul: `Both` | Par: `NS: NS 3Hx, N 3Dx (-100)`
- **Hands**: `N=4.QJ952.542.T872 (3)` | `E=865.AKT6.T873.AK (14)` | `S=AKT9.87.AKQ9.J93 (17)` | `W=QJ732.43.J6.Q654 (6)`
- **DD**: `NS[NT:6/6 S:4/4 H:8/8 D:8/7 C:7/7]` | `EW[NT:7/7 S:8/8 H:5/5 D:5/5 C:6/6]`
- **T1 (`Brill NS` vs `HEAD EW`)**: Det `2H` by `S` (`8tr, +0`) -> `NS +110`
  `N:PASS  E:1D[BD_open_uncont_P173]  S:1NT  W:PASS[BD_later_cont_P332]  N:2D  E:PASS[BD_later_cont_P493]  S:2H  W:PASS[BD_later_cont_P493]  N:PASS  E:PASS[BD_later_cont_P493]`
- **T2 (`HEAD NS` vs `Brill EW`)**: Det `2D` by `N` (`8tr, +0`) -> `NS +90`
  `N:PASS[BD_open_uncont_P0]  E:1D  S:1NT[P2_DAGGER_1NT_OVERCALL]  W:PASS  N:2D[BD_later_cont_P269]  E:PASS  S:PASS[FALLTHROUGH]  W:PASS`
- **Why it lost**: On T2 `HEAD` South hit `FALLTHROUGH` (`PASS`) over North's `2D` transfer (`-1` IMP det), and `hybrid` search lost `-9 IMP`.

#### `#22 [seed=7 bd=03]` — Det `+6` | Hyb `-9` IMP | Dlr: `N` Vul: `None` | Par: `NS: EW 3N (-400)`
- **Hands**: `N=QJT96.43.JT62.96 (4)` | `E=K8754.-.K83.Q8743 (8)` | `S=3.AJ9865.A94.AT5 (13)` | `W=A2.KQT72.Q75.KJ2 (15)`
- **DD**: `NS[NT:4/4 S:6/6 H:6/6 D:6/6 C:4/4]` | `EW[NT:9/9 S:7/7 H:6/6 D:7/7 C:9/9]`
- **T1 (`Brill NS` vs `HEAD EW`)**: Det `3NT` by `W` (`9tr, +0`) -> `NS -400`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:1H  W:1NT[P2_DAGGER_1NT_OVERCALL]  N:PASS  E:2NT[P2_DAGGER_2NT_ADV_OVER_1NT_OVERCALL]  S:PASS  W:3NT[P2_DAGGER_3NT_OVER_2NT_INV]  N:PASS  E:PASS[BD_later_cont_P763]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: Det `2NT` by `W` (`9tr, +1`) -> `NS -150`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:1H[BD_open_uncont_P201]  W:1NT  N:PASS[BD_later_cont_P332]  E:2H  S:PASS[BD_later_cont_P493]  W:2S  N:PASS[P2_DAGGER_PASS_OPP_SUIT_S]  E:2NT  S:PASS[BD_later_cont_P493]  W:PASS  N:PASS[P2_DAGGER_PASS_OPP_SUIT_S]`
- **Why it lost (`Hyb` only)**: Deterministic won `+6 IMP`, whereas `hybrid` search turned it into `-9 IMP`.

#### `#23 [seed=99 bd=32]` — Det `-8` | Hyb `-6` IMP | Dlr: `N` Vul: `None` | Par: `NS: NS 45H (+450)`
- **Hands**: `N=A.KQ7654.542.J98 (10)` | `E=QJ.T2.AJ86.AQ763 (14)` | `S=KT82.AJ98.KT7.K4 (14)` | `W=976543.3.Q93.T52 (2)`
- **DD**: `NS[NT:10/10 S:7/7 H:11/11 D:6/6 C:6/6]` | `EW[NT:3/3 S:6/6 H:2/2 D:6/6 C:7/7]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4H` by `N` (`11tr, +1`) -> `NS +450`
  `N:2H  E:PASS[BD_later_cont_P721]  S:4H  W:PASS[BD_later_cont_P459]  N:PASS  E:PASS[BD_later_cont_P565]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3C` by `E` (`7tr, -2`) -> `NS +100`
  `N:2H[BD_open_uncont_P89]  E:3C  S:PASS[BD_later_cont_P776]  W:PASS  N:PASS[BD_later_cont_P403]`
- **Why it lost**: Over `N:2H E:3C`, `HEAD` South (`KT82.AJ98.KT7.K4`, `14` HCP + 4-card heart fit!) passed (`BD_later_cont_P776`), selling out to `3C -2` (`+100`) instead of bidding `4H +1` (`+450`).

#### `#24 [seed=7 bd=39]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `Both` | Par: `NS: W 23S, EW 23H (-140)`
- **Hands**: `N=QT4.8.KJT.KJT854 (10)` | `E=96.Q65.AQ9763.32 (8)` | `S=AJ8.K9432.542.96 (8)` | `W=K7532.AJT7.8.AQ7 (14)`
- **DD**: `NS[NT:5/6 S:4/4 H:4/4 D:2/3 C:6/6]` | `EW[NT:7/7 S:8/9 H:9/9 D:10/10 C:6/7]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2D` by `E` (`10tr, +2`) -> `NS -130`
  `N:PASS  E:2D[BD_open_uncont_P66]  S:PASS  W:PASS[BD_later_uncont_P516]  N:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2H` by `S` (`4tr, -4`) -> `NS -400`
  `N:1D[BD_open_uncont_P48_JPS_G8_controls_2_1D]  E:PASS  S:1H[BD_later_uncont_P130]  W:1S  N:PASS[FALLTHROUGH]  E:PASS  S:2H[BD_later_cont_P263]  W:PASS  N:PASS[FALLTHROUGH]  E:PASS`
- **Why it lost**: `HEAD` North opened `1D` on `QT4.8.KJT.KJT854` (`10` HCP, 6 clubs, 3 diamonds), and South rebid a 5-card `K9432` suit (`2H -4`, `-400` vs `-130`).

#### `#25 [seed=42 bd=45]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `None` | Par: `NS: NS 4H (+420)`
- **Hands**: `N=8.J87543.A94.K74 (8)` | `E=952.T.QJ62.AT862 (7)` | `S=AKQJ4.Q9.K73.QJ5 (18)` | `W=T763.AK62.T85.93 (7)`
- **DD**: `NS[NT:9/9 S:9/9 H:10/10 D:7/7 C:8/8]` | `EW[NT:3/3 S:3/3 H:3/3 D:5/5 C:5/5]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4H` by `N` (`10tr, +0`) -> `NS +420`
  `N:2H  E:PASS[BD_later_cont_P721]  S:2NT  W:PASS[BD_later_cont_P456_JPS_G6_opp_suit_stoppers_1_PASS]  N:3C  E:PASS[P2_DAGGER_PASS_OPP_SUIT_H]  S:4H  W:PASS[BD_later_cont_P470]  N:PASS  E:PASS[BD_later_cont_P470]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `1S` by `S` (`9tr, +2`) -> `NS +140`
  `N:PASS[BD_open_uncont_P85]  E:PASS  S:1S[BD_open_uncont_P221]  W:PASS  N:PASS[BD_later_uncont_P139_suitc]  E:PASS`
- **Why it lost**: North passed `1S` with `8` HCP + `J87543` hearts (`BD_later_uncont_P139_suitc`) opposite `18` HCP (`4H` / `3NT` cold for `+420`).

#### `#26 [seed=99 bd=13]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `NS` | Par: `NS: S 1N (+90)`
- **Hands**: `N=J7542.JT62.Q.875 (4)` | `E=T6.AK93.K94.Q432 (12)` | `S=A8.Q7.AJT63.AT96 (15)` | `W=KQ93.854.8752.KJ (9)`
- **DD**: `NS[NT:6/7 S:6/6 H:6/6 D:6/6 C:7/7]` | `EW[NT:6/6 S:6/5 H:7/7 D:6/6 C:6/5]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2NT` by `E` (`6tr, -2`) -> `NS +100`
  `N:PASS  E:1NT[BD_open_uncont_P159]  S:PASS  W:2C[BD_later_uncont_P185]  N:PASS  E:2D[BD_later_uncont_P526]  S:PASS  W:2NT[BD_later_uncont_P522]  N:PASS  E:PASS[BD_later_uncont_P402]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2S` by `N` (`6tr, -2`) -> `NS -200`
  `N:PASS[BD_open_uncont_P0]  E:1C  S:1NT[P2_DAGGER_1NT_OVERCALL]  W:X  N:2S[BD_later_cont_P300]  E:PASS  S:PASS[BD_later_cont_P717]  W:PASS`
- **Why it lost**: North bid `2S` (`BD_later_cont_P300`) over `1NT-(X)` on `4` HCP into a 5-2 spade fit (`-200` vulnerable) instead of staying in `1NT` or transferring with `4-4` majors.

#### `#27 [seed=99 bd=18]` — Det `-7` | Hyb `-7` IMP | Dlr: `N` Vul: `None` | Par: `NS: EW 6D (-920)`
- **Hands**: `N=KQJ.863.T62.9854 (6)` | `E=T42.AQT74.K7.A76 (13)` | `S=9753.KJ52.Q4.JT2 (7)` | `W=A86.9.AJ9853.KQ3 (14)`
- **DD**: `NS[NT:2/2 S:3/3 H:4/4 D:1/1 C:2/2]` | `EW[NT:11/11 S:10/10 H:9/9 D:12/12 C:9/9]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2D` by `W` (`12tr, +4`) -> `NS -170`
  `N:PASS  E:1H[BD_open_uncont_P190]  S:PASS  W:2D[BD_later_uncont_P149]  N:PASS  E:PASS[BD_later_uncont_P517]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `3NT` by `W` (`11tr, +2`) -> `NS -460`
  `N:PASS[BD_open_uncont_P0]  E:1H  S:1S[BD_later_cont_P73]  W:2D  N:PASS[BD_later_cont_P614]  E:2H  S:PASS[BD_later_cont_P470]  W:3NT  N:PASS[BD_later_cont_P569]  E:PASS  S:PASS[BD_later_cont_P470]`
- **Why it lost**: **`BD_later_uncont_P517` passed a game-forcing `2/1` `1H-2D` response** with `13` HCP opposite `14` HCP (`2D +4`, missing `3NT`/`6D`).

#### `#28 [seed=7 bd=35]` — Det `-6` | Hyb `-7` IMP | Dlr: `N` Vul: `NS` | Par: `NS: EW 1234D (-130)`
- **Hands**: `N=K72.Q82.AT7.K764 (12)` | `E=4.KT765.Q632.932 (5)` | `S=JT653.J43.K8.JT5 (6)` | `W=AQ98.A9.J954.AQ8 (17)`
- **DD**: `NS[NT:5/5 S:6/6 H:4/4 D:3/3 C:5/5]` | `EW[NT:7/7 S:6/6 H:8/8 D:10/10 C:7/7]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2C` by `W` (`7tr, -1`) -> `NS +50`
  `N:1C  E:1NT[BD_later_cont_P87_JPS_G15_is_favorable_vuln_1_1NT]  S:PASS  W:2C[BD_later_cont_P222_JPS_G2_combined_hcp_min_26_2C]  N:PASS  E:PASS[BD_later_cont_P654]  S:PASS`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2S` by `N` (`6tr, -2`) -> `NS -200`
  `N:1NT[BD_open_uncont_P159]  E:PASS  S:2H[BD_later_uncont_P208]  W:PASS  N:2S[BD_later_uncont_P495]  E:PASS  S:PASS[BD_later_uncont_P465]  W:PASS`
- **Why it lost**: T1 East overcalled `1NT` on `5` HCP (`4.KT765.Q632.932`, `+50`), while at T2 North opened light `1NT` (`12` HCP, `4-3-3-3`) and South transferred to `2S -2` (`-200` vul).

#### `#29 [seed=7 bd=21]` — Det `-6` | Hyb `-6` IMP | Dlr: `N` Vul: `EW` | Par: `NS: W 2N (-120)`
- **Hands**: `N=K75.KJT764.A7.Q8 (13)` | `E=93.Q983.K32.KJT7 (9)` | `S=AJT84.2.J984.932 (6)` | `W=Q62.A5.QT65.A654 (12)`
- **DD**: `NS[NT:5/5 S:8/8 H:7/7 D:5/5 C:4/4]` | `EW[NT:6/8 S:4/5 H:5/6 D:8/8 C:9/9]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2S` by `S` (`8tr, +0`) -> `NS +110`
  `N:1H  E:PASS[BD_later_cont_P76]  S:1S  W:PASS[BD_later_cont_P190]  N:1NT  E:PASS[BD_later_cont_P76]  S:2D  W:PASS[BD_later_cont_P493]  N:2S  E:PASS[BD_later_cont_P467]  S:PASS  W:PASS[BD_later_cont_P493]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2D` by `N` (`5tr, -3`) -> `NS -150`
  `N:1D[BD_open_uncont_P201_JPS_G15_is_favorable_vuln_1_1D]  E:PASS  S:2D[BD_later_uncont_P318]  W:PASS  N:PASS[BD_later_uncont_P516]  E:PASS`
- **Why it lost**: `BD_open_uncont_P201_JPS_G15_is_favorable_vuln_1_1D` opened **`1D` on a doubleton (`A7`) while holding `KJT764` in hearts**, landing in `2D -3` (`-150`) instead of `2S =` (`+110`).

#### `#30 [seed=99 bd=21]` — Det `-6` | Hyb `-6` IMP | Dlr: `N` Vul: `NS` | Par: `NS: NS 23S (+140)`
- **Hands**: `N=7652.J98.85.A976 (5)` | `E=J9.AT732.K63.T52 (8)` | `S=AQT83.Q5.A92.KJ4 (16)` | `W=K4.K64.QJT74.Q83 (11)`
- **DD**: `NS[NT:6/6 S:9/9 H:5/5 D:5/5 C:8/8]` | `EW[NT:5/5 S:4/4 H:8/8 D:8/7 C:5/5]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `2S` by `N` (`9tr, +1`) -> `NS +140`
  `N:PASS  E:PASS[BD_open_uncont_P0]  S:1NT  W:PASS[BD_later_cont_P193]  N:PASS  E:2H[BD_later_cont_P281]  S:X  W:PASS[FALLTHROUGH]  N:2S  E:PASS[BD_later_cont_P461_JPS_G1_combined_hcp_min_21_2D_JPS_G10_combined_hcp_min_21_PASS]  S:PASS  W:PASS[BD_later_cont_P493]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `1NT` by `S` (`6tr, -1`) -> `NS -100`
  `N:PASS[BD_open_uncont_P0]  E:PASS  S:1NT[BD_open_uncont_P220]  W:PASS  N:PASS[BD_later_uncont_P167]  E:PASS`
- **Why it lost**: At T1 East balanced `1NT` with `2H` (`BD_later_cont_P281`), pushing Brill NS out of `1NT -1` into their making `2S +1` fit (`+140` vs `-100`).

#### `#31 [seed=99 bd=33]` — Det `-6` | Hyb `-6` IMP | Dlr: `N` Vul: `None` | Par: `NS: NS 4H (+420)`
- **Hands**: `N=9873.KQ942.A74.Q (11)` | `E=JT52.T6.KT.A9743 (8)` | `S=A4.AJ73.J62.K652 (13)` | `W=KQ6.85.Q9853.JT8 (8)`
- **DD**: `NS[NT:8/8 S:6/6 H:10/10 D:6/6 C:6/6]` | `EW[NT:5/5 S:6/6 H:3/3 D:6/6 C:7/7]`
- **T1 (`Brill NS` vs `HEAD EW`)**: `4H` by `N` (`10tr, +0`) -> `NS +420`
  `N:1H  E:PASS[BD_later_cont_P76]  S:2NT  W:PASS[BD_later_cont_P455]  N:3C  E:PASS[BD_later_cont_P470]  S:4H  W:PASS[BD_later_cont_P470]  N:PASS  E:PASS[BD_later_cont_P470]`
- **T2 (`HEAD NS` vs `Brill EW`)**: `2H` by `N` (`10tr, +2`) -> `NS +170`
  `N:1H[BD_open_uncont_P6]  E:PASS  S:2H[BD_later_uncont_P162]  W:PASS  N:PASS[P2_DAGGER_PASS_1H_2H_MIN_OPENER]  E:PASS`
- **Why it lost**: `HEAD` South bid only `2H` (`BD_later_uncont_P162`) with **`13` HCP and `AJ73` heart support** (opening strength + 4-card trump fit, instead of Jacoby `2NT` or a limit raise), missing cold `4H` (`+420`).

### Minor Swings (`#32`–`#62`, `-1` to `-5 IMP`)

| # | Board | Det | Hyb | T1 (`Brill NS` vs `HEAD EW`, Det) | T2 (`HEAD NS` vs `Brill EW`, Det) |
|---|---|---|---|---|---|
| `#32` | `s7 b17` | `-5` | `-5` | `2S` by `S` (`6tr, -2`, `NS -200`) | `4S` by `N` (`6tr, -4`, `NS -400`) |
| `#33` | `s7 b30` | `-5` | `-5` | `3NT` by `W` (`8tr, -1`, `NS +50`) | `4C` by `W` (`10tr, +0`, `NS -130`) |
| `#34` | `s42 b17` | `-5` | `-5` | `3S` by `N` (`9tr, +0`, `NS +140`) | `4S` by `N` (`9tr, -1`, `NS -50`) |
| `#35` | `s42 b26` | `-5` | `-5` | `4S` by `E` (`9tr, -1`, `NS +50`) | `3D` by `W` (`10tr, +1`, `NS -130`) |
| `#36` | `s42 b35` | `-5` | `-5` | `2H` by `S` (`6tr, -2`, `NS -100`) | `2HX` by `N` (`6tr, -2`, `NS -300`) |
| `#37` | `s99 b27` | `-5` | `-5` | `3C` by `S` (`8tr, -1`, `NS -100`) | `2NT` by `S` (`5tr, -3`, `NS -300`) |
| `#38` | `s42 b24` | `0` | `-5` | Det: `4H` by `N` (`10tr, +0`, `NS +620`) | Det: `4H` by `N` (`10tr, +0`, `NS +620`) *(R9 fixed Det!)* |
| `#39` | `s99 b17` | `0` | `-5` | Det: `4S` by `N` (`10tr, +0`, `NS +620`) | Det: `4S` by `N` (`10tr, +0`, `NS +620`) *(Hyb diverged)* |
| `#40` | `s42 b02` | `-4` | `-4` | `2H` by `S` (`8tr, +0`, `NS +110`) | `2C` by `S` (`7tr, -1`, `NS -50`) |
| `#41` | `s42 b42` | `-4` | `-4` | `4H` by `S` (`11tr, +1`, `NS +450`) | `3S` by `W` (`6tr, -3`, `NS +300`) |
| `#42` | `s99 b38` | `-4` | `-4` | `2S` by `S` (`8tr, +0`, `NS +110`) | `3S` by `S` (`8tr, -1`, `NS -50`) |
| `#43` | `s99 b40` | `-4` | `-4` | `2NT` by `E` (`7tr, -1`, `NS +50`) | `3C` by `W` (`9tr, +0`, `NS -110`) |
| `#44` | `s7 b44` | `0` | `-4` | Det: `4H` by `S` (`10tr, +0`, `NS +620`) | Det: `3NT` by `N` (`10tr, +1`, `NS +630`) *(Hyb diverged)* |
| `#45` | `s7 b14` | `-3` | `-3` | `Passed Out` (`NS +0`) | `3C` by `W` (`9tr, +0`, `NS -110`) |
| `#46` | `s99 b00` | `-3` | `-3` | `2SX` by `S` (`5tr, -3`, `NS -500`) | `5C` by `E` (`11tr, +0`, `NS -600`) |
| `#47` | `s42 b23` | `-2` | `-2` | `3D` by `N` (`10tr, +1`, `NS +130`) | `2H` by `E` (`7tr, -1`, `NS +50`) |
| `#48` | `s99 b11` | `-2` | `-2` | `3D` by `S` (`8tr, -1`, `NS -50`) | `1H` by `E` (`8tr, +1`, `NS -110`) |
| `#49` | `s99 b22` | `-2` | `-2` | `2S` by `S` (`8tr, +0`, `NS +110`) | `1NT` by `W` (`6tr, -1`, `NS +50`) |
| `#50` | `s99 b41` | `-2` | `-2` | `5C` by `S` (`10tr, -1`, `NS -100`) | `2S` by `W` (`10tr, +2`, `NS -170`) |
| `#51` | `s99 b42` | `-2` | `-2` | `3C` by `S` (`11tr, +2`, `NS +150`) | `2S` by `W` (`7tr, -1`, `NS +100`) |
| `#52` | `s99 b01` | `0` | `-2` | Det: `3H` by `N` (`7tr, -2`, `NS -100`) | Det: `3H` by `N` (`7tr, -2`, `NS -100`) *(Hyb diverged)* |
| `#53` | `s7 b02` | `-1` | `-1` | `3S` by `N` (`9tr, +0`, `NS +140`) | `2D` by `E` (`7tr, -1`, `NS +100`) |
| `#54` | `s7 b08` | `-1` | `-1` | `1NT` by `E` (`7tr, +0`, `NS -90`) | `2C` by `E` (`9tr, +1`, `NS -110`) |
| `#55` | `s7 b13` | `-1` | `-1` | `3H` by `W` (`4tr, -5`, `NS +250`) | `1NT` by `N` (`11tr, +4`, `NS +210`) |
| `#56` | `s7 b41` | `-1` | `-1` | `4S` by `S` (`12tr, +2`, `NS +480`) | `4S` by `N` (`11tr, +1`, `NS +450`) |
| `#57` | `s42 b36` | `-1` | `-1` | `4H` by `N` (`11tr, +1`, `NS +450`) | `3NT` by `N` (`10tr, +1`, `NS +430`) |
| `#58` | `s42 b40` | `-1` | `-1` | `2S` by `E` (`10tr, +2`, `NS -170`) | `3H` by `W` (`11tr, +2`, `NS -200`) |
| `#59` | `s99 b34` | `-1` | `-1` | `4S` by `N` (`11tr, +1`, `NS +650`) | `4H` by `N` (`10tr, +0`, `NS +620`) |
| `#60` | `s99 b37` | `-1` | `-1` | `4S` by `N` (`10tr, +0`, `NS +420`) | `3NT` by `S` (`9tr, +0`, `NS +400`) |
| `#61` | `s99 b44` | `-1` | `-1` | `4S` by `N` (`10tr, +0`, `NS +620`) | `3NT` by `S` (`9tr, +0`, `NS +600`) |
| `#62` | `s99 b45` | `-1` | `-1` | `2NT` by `E` (`9tr, +1`, `NS -150`) | `3C` by `E` (`12tr, +3`, `NS -170`) |
