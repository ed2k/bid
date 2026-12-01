# Remote Brill vs `brill_jps_diff` — 144-board random-seed match

Live duplicate team match played on 2026-11-30 against the remote Brill service (`https://brillservice.aalborgdata.dk`, build `0.1.0+20261130.1010.gef3bb45-dirty`). Three random, previously unused seeds of 48 boards each; each board played at two tables with the sides swapped, using [`research/team_match.py`](../research/team_match.py).

> **Sign convention:** every IMP figure below is **remote Brill's net** (positive = remote Brill won the board). `brill_jps_diff`'s score is the negation. This is the same convention as `team_match.py --remote-a` and the earlier `remote Brill beats champion +2.63` measurement.

## 1. Headline result

| Mode | Boards | Remote Brill net | IMP/board | se | t | W / L / T (Brill) | Verdict |
| :--- | ---: | ---: | ---: | ---: | ---: | :---: | :--- |
| `det` | 144 | **+373** | **+2.590** | 0.469 | **+5.53** | 65 / 22 / 57 | remote Brill wins (95%) |
| `hybrid` | 144 | **+274** | **+1.903** | 0.465 | **+4.09** | 61 / 26 / 57 | remote Brill wins (95%) |

`det` = deterministic priority-winner rules; `hybrid` = the same DSL wrapped in `BayesianSingleDummyBidder` (`--bayes-b --bayes-mode hybrid --opp-prior auto`). On these boards remote Brill won by **+373 IMP** deterministically and **+274 IMP** with the Bayesian wrapper — the wrapper narrowed the gap by **99 IMP** but did not flip the result.

## 2. Per-seed breakdown

| Mode | Seed | Total IMP | IMP/board | se | t | W / L / T (Brill) | Contested | Uncontested | Pass-outs (Brill / local / both) |
| :--- | ---: | ---: | ---: | ---: | ---: | :---: | :--- | :--- | :---: |
| det | 44256 | +196 | +4.083 | 0.851 | +4.80 | 24 / 7 / 17 | +129 (34 bds) | +67 (14 bds) | 0 / 0 / 0 |
| det | 67413 | +74 | +1.542 | 0.713 | +2.16 | 21 / 7 / 20 | +72 (38 bds) | +2 (10 bds) | 0 / 0 / 0 |
| det | 28146 | +103 | +2.146 | 0.834 | +2.57 | 20 / 8 / 20 | +92 (37 bds) | +11 (11 bds) | 1 / 1 / 1 |
| hybrid | 44256 | +150 | +3.125 | 0.830 | +3.77 | 22 / 9 / 17 | +100 (35 bds) | +50 (13 bds) | 0 / 0 / 0 |
| hybrid | 67413 | +35 | +0.729 | 0.739 | +0.99 | 19 / 8 / 21 | +35 (38 bds) | +0 (10 bds) | 0 / 0 / 0 |
| hybrid | 28146 | +89 | +1.854 | 0.822 | +2.26 | 20 / 9 / 19 | +74 (37 bds) | +15 (11 bds) | 1 / 1 / 1 |

Contested = either table's auction had bids from both partnerships. Pass-outs count tables where all four calls were `PASS`.

## 3. Per-board detail

`Net(D)` is the raw point swing in remote Brill's favour in the deterministic match; `D` / `H` are the IMP swings in the deterministic and hybrid matches. All values positive = remote Brill gained. `C` marks a contested auction in the deterministic match.

### Seed 44256

| Bd | Net(D) | D IMP | H IMP | C | Bd | Net(D) | D IMP | H IMP | C |
| ---: | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | :---: |
| 0 | +500 | +11 | +11 | ✓ | 1 | +470 | +10 | +10 | ✓ |
| 2 | +470 | +10 | +0 | ✓ | 3 | +0 | +0 | +0 | ✓ |
| 4 | +210 | +5 | +5 | ✓ | 5 | +630 | +12 | +1 | ✓ |
| 6 | +220 | +6 | +6 | ✓ | 7 | +50 | +2 | +2 | ✓ |
| 8 | +0 | +0 | +1 | ✓ | 9 | -50 | -2 | -2 | ✓ |
| 10 | +10 | +0 | +0 | ✓ | 11 | +510 | +11 | +0 |  |
| 12 | +0 | +0 | +0 | ✓ | 13 | +250 | +6 | +6 | ✓ |
| 14 | -290 | -7 | -7 | ✓ | 15 | +0 | +0 | +0 | ✓ |
| 16 | -20 | -1 | -1 |  | 17 | +880 | +13 | +13 |  |
| 18 | +0 | +0 | +0 | ✓ | 19 | +0 | +0 | +0 |  |
| 20 | -200 | -5 | -5 | ✓ | 21 | +20 | +1 | +1 |  |
| 22 | +400 | +9 | +9 | ✓ | 23 | -120 | -3 | -3 | ✓ |
| 24 | +0 | +0 | -6 |  | 25 | -210 | -5 | -5 | ✓ |
| 26 | +0 | +0 | +0 |  | 27 | +10 | +0 | +0 | ✓ |
| 28 | +160 | +4 | -2 |  | 29 | +530 | +11 | +11 |  |
| 30 | +600 | +12 | +12 | ✓ | 31 | -40 | -1 | -1 | ✓ |
| 32 | +0 | +0 | +0 |  | 33 | +230 | +6 | +6 |  |
| 34 | +280 | +7 | +7 | ✓ | 35 | +650 | +12 | +12 |  |
| 36 | +450 | +10 | +10 |  | 37 | +680 | +12 | +12 | ✓ |
| 38 | -10 | +0 | +0 | ✓ | 39 | +0 | +0 | +0 | ✓ |
| 40 | +0 | +0 | +0 |  | 41 | +0 | +0 | +0 | ✓ |
| 42 | +1080 | +14 | +11 | ✓ | 43 | +0 | +0 | +0 | ✓ |
| 44 | +700 | +12 | +12 | ✓ | 45 | +0 | +0 | +0 | ✓ |
| 46 | +760 | +13 | +13 | ✓ | 47 | +510 | +11 | +11 | ✓ |

### Seed 67413

| Bd | Net(D) | D IMP | H IMP | C | Bd | Net(D) | D IMP | H IMP | C |
| ---: | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | :---: |
| 0 | +0 | +0 | +0 | ✓ | 1 | -40 | -1 | -1 | ✓ |
| 2 | +0 | +0 | +0 |  | 3 | +500 | +11 | +0 | ✓ |
| 4 | -300 | -7 | -12 | ✓ | 5 | -150 | -4 | -5 | ✓ |
| 6 | +0 | +0 | +0 |  | 7 | +0 | +0 | +0 | ✓ |
| 8 | +70 | +2 | +2 | ✓ | 9 | +0 | +0 | +0 |  |
| 10 | +220 | +6 | +6 | ✓ | 11 | +340 | +8 | +8 | ✓ |
| 12 | +310 | +7 | -11 | ✓ | 13 | -450 | -10 | -10 | ✓ |
| 14 | +0 | +0 | +5 | ✓ | 15 | +430 | +10 | +10 | ✓ |
| 16 | +0 | +0 | +0 | ✓ | 17 | +300 | +7 | +11 | ✓ |
| 18 | +60 | +2 | +0 |  | 19 | +0 | +0 | +0 |  |
| 20 | +100 | +3 | +3 | ✓ | 21 | +20 | +1 | +2 | ✓ |
| 22 | +370 | +9 | +2 | ✓ | 23 | -280 | -7 | -7 | ✓ |
| 24 | +100 | +3 | +3 | ✓ | 25 | -160 | -4 | -4 | ✓ |
| 26 | +80 | +2 | +2 | ✓ | 27 | +0 | +0 | +0 |  |
| 28 | +80 | +2 | +2 | ✓ | 29 | -450 | -10 | -10 | ✓ |
| 30 | +90 | +3 | +3 | ✓ | 31 | +0 | +0 | +0 |  |
| 32 | +0 | +0 | +0 | ✓ | 33 | +20 | +1 | +1 | ✓ |
| 34 | +0 | +0 | +0 | ✓ | 35 | +500 | +11 | +11 | ✓ |
| 36 | +30 | +1 | +1 | ✓ | 37 | +0 | +0 | +0 | ✓ |
| 38 | +0 | +0 | +0 | ✓ | 39 | +0 | +0 | +0 |  |
| 40 | +430 | +10 | +0 | ✓ | 41 | +0 | +0 | +0 | ✓ |
| 42 | +0 | +0 | +0 |  | 43 | -10 | +0 | +0 | ✓ |
| 44 | +0 | +0 | +5 | ✓ | 45 | +410 | +9 | +9 | ✓ |
| 46 | +400 | +9 | +9 | ✓ | 47 | +0 | +0 | +0 |  |

### Seed 28146

| Bd | Net(D) | D IMP | H IMP | C | Bd | Net(D) | D IMP | H IMP | C |
| ---: | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | :---: |
| 0 | +450 | +10 | +10 | ✓ | 1 | +830 | +13 | +13 | ✓ |
| 2 | -10 | +0 | -4 | ✓ | 3 | +0 | +0 | +0 |  |
| 4 | -40 | -1 | -1 |  | 5 | +820 | +13 | +13 | ✓ |
| 6 | -570 | -11 | -11 | ✓ | 7 | +310 | +7 | +7 |  |
| 8 | +510 | +11 | +0 | ✓ | 9 | +250 | +6 | +0 | ✓ |
| 10 | +350 | +8 | +8 | ✓ | 11 | +550 | +11 | +11 | ✓ |
| 12 | +0 | +0 | +0 |  | 13 | +0 | +0 | +0 | ✓ |
| 14 | +0 | +0 | +0 |  | 15 | +0 | +0 | +0 | ✓ |
| 16 | +370 | +9 | +2 | ✓ | 17 | +250 | +6 | +6 | ✓ |
| 18 | +50 | +2 | +2 | ✓ | 19 | +240 | +6 | +6 | ✓ |
| 20 | +0 | +0 | +0 |  | 21 | +0 | +0 | +0 | ✓ |
| 22 | +480 | +10 | +10 | ✓ | 23 | -510 | -11 | -11 | ✓ |
| 24 | +0 | +0 | +0 |  | 25 | +0 | +0 | +4 | ✓ |
| 26 | -40 | -1 | -1 | ✓ | 27 | +0 | +0 | +0 | ✓ |
| 28 | -240 | -6 | -6 | ✓ | 29 | +200 | +5 | +5 | ✓ |
| 30 | -400 | -9 | -9 | ✓ | 31 | +40 | +1 | +6 | ✓ |
| 32 | +10 | +0 | +5 | ✓ | 33 | +0 | +0 | +0 | ✓ |
| 34 | -360 | -8 | -8 | ✓ | 35 | +0 | +0 | +0 | ✓ |
| 36 | -50 | -2 | -2 |  | 37 | +150 | +4 | +4 | ✓ |
| 38 | +0 | +0 | +0 |  | 39 | +0 | +0 | +2 | ✓ |
| 40 | +0 | +0 | +0 | ✓ | 41 | +290 | +7 | +11 |  |
| 42 | +450 | +10 | +10 | ✓ | 43 | +0 | +0 | +0 | ✓ |
| 44 | +0 | +0 | +0 | ✓ | 45 | +250 | +6 | +0 | ✓ |
| 46 | +300 | +7 | +7 | ✓ | 47 | +0 | +0 | +0 |  |

## 4. Largest IMP swings

Top 12 boards by absolute deterministic IMP swing (positive = remote Brill gained).

| Seed | Board | Det IMP | Hybrid IMP | Contested |
| ---: | ---: | ---: | ---: | :---: |
| 44256 | 42 | +14 | +11 | yes |
| 44256 | 46 | +13 | +13 | yes |
| 44256 | 17 | +13 | +13 | no |
| 28146 | 5 | +13 | +13 | yes |
| 28146 | 1 | +13 | +13 | yes |
| 44256 | 44 | +12 | +12 | yes |
| 44256 | 37 | +12 | +12 | yes |
| 44256 | 35 | +12 | +12 | no |
| 44256 | 30 | +12 | +12 | yes |
| 44256 | 5 | +12 | +1 | yes |
| 67413 | 35 | +11 | +11 | yes |
| 67413 | 3 | +11 | +0 | yes |

## 5. Method and reproduction

- **Deals:** `build_deals(48, seed=s, include_stratified=False)` for each of the three random seeds; the same deal is played at both tables and the RNG is reseeded per board/table, so the comparison is paired.
- **System:** `system/brill_jps_diff.dsl` at git HEAD `7e3033c73dff4a77096aea59d595c20885abc372`, working-tree version with the four uncommitted rule additions (`R11_2NT_3NT_STRONG_6NT`, `R12_PARTNER_3H_RAISE_4H`, `R12_4H_DIAMOND_SLAM_TRY_4NT`, `R12_2D_2H_INVITE_2NT`); SHA-256 `b52d5b9f412e0e791953c0e04268b0fafc44e4b611cad6d914292cd6eb5f5d67`.
- **Scoring:** exact double-dummy contract scores converted to IMPs; duplicate team net `s1 - s2` (NS score at table 1 minus NS score at table 2).
- **HTTP cost:** 1,370 unique Brill requests; one response cache (`/tmp/brill_random_144_cache.json`) was shared across all six runs, so the hybrid runs reused 431 / 842 / 1,249 cached calls.

Equivalent CLI commands (one per seed, mode):

```bash
PYTHONPATH=src:research .venv/bin/python3 research/team_match.py \
  --remote-a --b system/brill_jps_diff.dsl --boards 48 --seed 44256 \
  --cache /tmp/brill_random_144_cache.json \
  --dump /tmp/det_s44256.json
# add --bayes-b --bayes-mode hybrid --opp-prior auto for the hybrid run
```

The generated per-board JSON files were pruned. The single retained data file is [`data/brill_big_losses.json`](../data/brill_big_losses.json) — detailed records for the 49 big-loss boards (Brill ≥5 IMP).

## 6. Comparison with prior runs and caveats

- On the previously reported 144-board diagnostic (`seed=7, 42, 99`) the same harness gave remote Brill **+220 IMP** (`det`) and **+178 IMP** (hybrid) against earlier DSL revisions. This random-seed set gives **+373 / +274**, i.e. a wider gap for the current working-tree DSL. Seeds differ, remote Brill's build is newer, and the DSL has four new rules, so this is not a controlled A/B comparison.
- `RemoteBrill` hands PIDM a single candidate call while the local DSL hands it a ranked candidate list with one-seat lookahead. That asymmetry favours the local side, so the remote engine's win is strong evidence.
- A follow-up auction-level attribution (DD contracts, par, rule IDs, and a paired A/B of the four uncommitted rules) is in [`REMOTE_BRILL_GAP_ANALYSIS.md`](./REMOTE_BRILL_GAP_ANALYSIS.md). The single retained data file is [`data/brill_big_losses.json`](../data/brill_big_losses.json) — detailed records for the 49 big-loss boards (Brill ≥5 IMP), with filter metadata embedded. The earlier claim that no attribution was performed applies only to this original report.
