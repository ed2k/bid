# Current gap check vs remote Brill (fresh 144 boards)

Bidding-only duplicate team match, three fresh unseen seeds
`85710 / 37898 / 15207`, 48 boards each, current
`system/brill_jps_diff.dsl`, live Brill service. Run with
`research/team_match.py --remote-a`; hybrid used
`--num-worlds 40 --pool-size 480 --min-imp-margin 1.50 --min-t-stat 1.30`.

**Sign convention:** positive IMP = remote Brill's net (Brill won the board).

| Mode | Brill IMP | IMP/board | se | t | W/L/T (Brill) | Contested | Uncontested |
| :--- | ---: | ---: | ---: | ---: | :--- | ---: | ---: |
| Deterministic | **+321** | +2.229 | 0.541 | +4.12 | 68 / 32 / 44 | +230 | +91 |
| Tuned hybrid | **+270** | +1.875 | 0.563 | +3.33 | 66 / 35 / 43 | +172 | +98 |

Paired hybrid − deterministic: **−51 IMP / 144** (−0.354 per board, se 0.244, t = −1.45), 20/144 boards changed. Direction matches earlier tuning results (−54 on tuning seeds, −35 on the previous untouched final seeds) but is not individually significant at 95%.

**Conclusion:** the gap is still roughly **1.9–2.2 IMP/board** in Brill's favour. The tuned wrapper trims about 0.35 IMP/board but does not close it. All three seeds are now inspected; future checks must use new unseen seeds.

## Where the calls diverge

Offline replay of all 144 boards (2,584 cache hits, 0 network calls; every IMP matched the live run) compared our call with Brill's at each of Brill's 1,292 decision points:

| Auction position | Divergence | | Call level | Divergence |
| :--- | ---: | :--- | :--- | ---: |
| Call 0 (opening) | 24/144 = 16.7% | | Pass | 15.5% |
| Call 1 | 38/144 = 26.4% | | 1-level | 32.6% |
| Call 2 | 56/144 = 38.9% | | 2-level | 57.2% |
| Call 3 | 55/144 = 38.2% | | 3+ level | 73.7% |
| Call 4+ | 228/716 = 31.8% | | | |

Contested auctions diverge more (34.0% vs 22.3% uncontested). Median first divergence is call index 2; 24 boards diverge immediately on the opening call.

**Slam conventions:** the DSL has 29 slam-related rules and 37 rules whose call is `4NT` (plus 18 `5NT`, 17 `6NT`), mostly RKCB/0314, king-ask and place-contract responses. They almost never fire: across these 144 boards our side made **one** 4NT/5NT/6+ call (`R11_2NT_3NT_STRONG_6NT`), while Brill made 22 such calls. At those 22 positions our system would have passed 9 times and bid something other than Brill's slam convention 10 more times. The rules are not missing — the auction paths diverge before the sequence-specific slam conditions can match.

## Distance to exact DDS par

Each final contract is rescored with exact DD tricks for its declarer and compared to `DDSolver.calculate_par` from the relevant side's perspective (this measures the *auction*, not card play):

| Side / table | Signed vs par | Absolute IMP loss | Exactly par | Within 1 IMP | DD-optimal strain (own-declared only) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Brill T1 | +1.674 | 5.604 IMP | 36/144 (25%) | 43/144 | 52/78 (67%) |
| Brill T2 | +0.285 | 5.826 IMP | 28/144 (19%) | 38/144 | 53/79 (67%) |
| Brill combined | +0.980 | 5.715 IMP | 64/288 (22%) | 81/288 | 105/157 (67%) |
| Ours combined | −0.980 | 5.715 IMP | same | same | 61/129 (47%) |

The absolute loss (~5.7 IMP/board) is in line with the repo's earlier 1,200-board measurement of remote Brill (≈5.0 mean absolute loss vs par). The positive signed deviation means Brill's *score* often exceeds par because the opponent underbid relative to the DD-optimal contract; par is not a ceiling on both sides simultaneously.

Raw dumps: `/tmp/current_gap/`, replay `/tmp/current_replay.json` (not retained in the repository). Cache: `/tmp/brill_current_gap_cache.json`.
