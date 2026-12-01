# Anatomy of the 144-Board Gap to Remote Brill

Companion to [`REMOTE_BRILL_RANDOM_144_RESULTS.md`](./REMOTE_BRILL_RANDOM_144_RESULTS.md). All IMP signs are **remote Brill's net** (positive = Brill gained); `brill_jps_diff` is the negation. Seeds `44256 / 67413 / 28146`, 48 boards each; these seeds are now **inspected diagnostic seeds** — validate any follow-up on fresh ones.

## 1. Executive summary

The `+373 IMP` deterministic gap is **not one or two disasters**. Brill won 65 boards for `+489` gross IMP and lost 22 for `−116`; 57 were tied. Three mechanisms, in order of leverage:

1. **Level/contract class** — Brill bought the higher contract class on 39 boards worth **`+225 IMP` (60% of the gap)**. The largest slices were `game vs partscore` (12 boards, `+81`) and `game vs pass-out` (17 boards, `+80`), plus four slam-vs-partscore/game boards (`+50`).
2. **Strain selection** — of all declared contracts, Brill used a DD-optimal strain in **110/147 (74.8%)**, local in only **73/139 (52.5%)**. Non-optimal local contracts carry `+110 IMP` of half-board-scored gap versus `+18` for Brill. The classic form was local landing in `3NT` while `4S`/`4H` was the making game.
3. **Local overbidding / going down** — local declared 139 contracts and went down in **60 (43%)**, conceding 110 undertricks; Brill went down in 44/147 (30%), conceding 77. Net trick balance was `+14` for Brill versus `−22` for local. Of the 49 boards where Brill won ≥5 IMP, **23 featured a local contract going down**.

What is *not* the cause here: fallback passes. The 33 boards containing a `FALLBACK_PASS` by local contributed only `+40 IMP` (`1.21/board`) versus `+333` (`3.00/board`) on the other 111 boards — the opposite of the Round-9 `FALLTHROUGH_PASS` diagnosis on older seeds.

The four uncommitted rule additions to `system/brill_jps_diff.dsl` were also A/B tested on the same boards: **they changed exactly 1 of 144 boards and made it 11 IMP worse**. Details in §5.

## 2. Method

- Replayed all 144 boards with `BiddingArena(deterministic=True)`, `RemoteBrill(BrillClient(cache_path=/tmp/brill_random_144_cache.json))` and the current DSL. A transport that raises on any cache miss was installed: **2,600 cache hits, 0 misses, 0 network calls**.
- Every replayed board's IMP was asserted equal to the original run's `--dump` value — 144/144 matched.
- For every call: local rule ID via `DiffDSLNet.explain_hand`, Brill's call plus its `requires` string via the cached `/bid` response.
- For every table: final contract, declarer, exact DD tricks, DDS par, and exact duplicate score. The single retained data file is [`data/brill_big_losses.json`](../data/brill_big_losses.json): detailed records for the **49 boards where Brill won ≥5 IMP** (our big losses), with filter metadata embedded. All other generated data files were pruned; the aggregate tables in this document are the record for the other boards.

## 3. Decomposition

### 3.1 Highest contract class each system bought

| Brill class | Local class | Boards | Brill IMP |
| :--- | :--- | ---: | ---: |
| GAME | GAME | 46 | +87 |
| GAME | PART | 12 | +81 |
| GAME | PASS | 17 | +80 |
| SLAM | PART | 2 | +27 |
| SLAM | GAME | 2 | +23 |
| PART | PART | 26 | +18 |
| PASS | PART | 12 | +21 |
| PART | PASS | 6 | +14 |
| GAME | SLAM | 1 | +11 |
| PART | SLAM | 1 | +11 |
| PART | GAME | 11 | −3 |
| PASS | GAME | 7 | +3 |
| PASS | PASS | 1 | 0 |

Rolled up: **Brill higher class on 39 boards (`+225`), same class on 73 (`+105`), local higher class on 32 (`+43`)** — Brill still won IMPs even when local nominally bought the higher class, because those contracts more often went down.

### 3.2 Contract outcomes (correct scoring: a contract of level *L* needs *L* + 6 tricks)

| | Declared | Made | Down | Down % | Undertricks | Overtricks | Net trick balance |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Brill | 147 | 103 | 44 | 30% | 77 | 91 | +14 |
| Local | 139 | 79 | 60 | 43% | 110 | 88 | −22 |

### 3.3 Strain and par

| | DD-optimal strain | Non-optimal | Optimal rate | IMP on non-optimal boards (half-board credit) |
| :--- | ---: | ---: | ---: | ---: |
| Brill | 110 | 37 | 74.8% | +18 |
| Local | 73 | 66 | 52.5% | +110 |

Average score minus par (per table, from each system's own perspective): Brill `+63.4`, local `−63.4`; median Brill `0`, local `−35`.

## 4. Representative failures (all from the 144 boards)

### 4.1 Missed slam by stopping in a partscore — seed 44256 board 42 (`+14`)
`N:76.AKJ7543.2.QJ4 T85432.T8..AK975 AKJ.Q96.AT9643.8 Q9.2.KQJ875.T632` (NS can take 12 hearts).
- Brill NS: `4H – 4NT – 5H – 6H`, 6H by North making 12 (`+980`).
- Local NS: `1H – 2H – 2S – P – P – P`, 2S by South **down 2** (DD spades 6).
- Local calls: `1H` `BD_open_uncont_P111`, `2S` `BD_later_cont_P722_suitc`, then `BD_later_cont_P717` pass. Wrong strain *and* wrong level; Brill's RKCB sequence found the heart slam.

### 4.2 NT bias with a major fit — seed 28146 board 5 (`+13`)
`N:K63.AK4.QJ3.8632 42.9653.AT92.KT7 AQJ85.QJ872.8.94 T97.T.K7654.AQJ5` (NS: 10 spades, 10 hearts, only 7 NT tricks).
- Brill NS: `1C – 1D – 1S – 2D – X – P – 4S`, 4S by South making 10.
- Local NS: `1NT – 2C – 2D – 3NT`, 3NT by North **down 2** (`BD_later_uncont_P523`). Brill's `spadegame and S >= 5` rule reached the correct game.

### 4.3 Competitive overbid doubled — seed 44256 board 30 (`+12`)
`N:K.KT982.Q86.AKQ6 T874.Q4.J4.T9754 A653.J63.T95.J83 QJ92.A75.AK732.2` (par: EW 2S).
- Local EW raised to `4S` via `R9_COMP_FIT9_4S` after `1H – 1S – 2H – 2S – 3C – 3H`; Brill NS doubled (`penalty`) and 4S went **down 2**, giving Brill NS `+500` against local NS `−100` in 3NT at the other table.
- This is the same Track-1 competitive-fit family that the ablation in `NEXT_GEN_IMPROVEMENT_ROADMAP.md` found to be offline-overfit; it is still firing live.

### 4.4 Strong-NT 3NT blast down four — seed 67413 board 46 (`+9`)
`N:Q7.KQ8.AKQ876.QT 54.A542.JT43.876 62.973.52.AKJ942 AKJT983.JT6.9.53` (NS: 10 clubs, 5 NT tricks).
- Local NS: `1NT` (`BD_open_uncont_P183_suitc`) then `3NT` (`BD_later_uncont_P57`), **down 4** with only 5 tricks. Brill reached 4S the other way and collected.

### 4.5 A local win for contrast — seed 28146 board 6 (`−11`)
Local NS bid `1S – 3H – 3S – 4S` (`R9_RESP_PRE_3S_L3`, `R9_OC_ACCEPT_4S_AFTER_3S`), making 4S where Brill NS played 4H by West making 10. The R9 preempt-response rules are not uniformly bad; the losses come from the ones that push to an unmakeable level/strain.

## 5. Controlled A/B: the four uncommitted rules

Replayed the same 144 cached boards against the pre-change DSL (`git show HEAD:system/brill_jps_diff.dsl`) and paired the per-board IMPs:

| DSL | Det total Brill IMP | Boards that differ from HEAD |
| :--- | ---: | ---: |
| `HEAD` `7e3033c` | +362 | — |
| working tree (+4 rules) | **+373** | 1 board (worse by 11) |

Only `R11_2NT_3NT_STRONG_6NT` fired — once, on seed 44256 board 11. Both sides held the same cards; Brill stopped in `3NT` making 11 tricks, local jumped `2NT – 3NT – 6NT` on 20 HCP / 8 controls / balanced, but South could take only **11** tricks in NT, so `6NT` went down 1: the whole `+11` board gap. The other three rules (`R12_PARTNER_3H_RAISE_4H`, `R12_4H_DIAMOND_SLAM_TRY_4NT`, `R12_2D_2H_INVITE_2NT`) never matched a live auction. The rule's two positive test boards (seed 505 boards 9/58) can take 13 NT tricks, so the current condition (`hcp > 19.5`, `controls > 7.5`, balanced, short ≥ 2) does not separate 11-trick from 13-trick hands.

## 6. What to fix, in order of expected leverage

1. **Strain before level.** Gate `3NT` on absence of an 8+ card major fit and add a DD-trick prior (`dd_pred_head`/Bayesian SD rollout) before jumping to game; 66 local contracts used a non-DD-optimal strain and carried most of the same-class IMP loss.
2. **Competitive level discipline.** Re-examine `R9_COMP_FIT9_4S` and related fit-raise rules with doubled-contract and vulnerability penalties (§4.3); they repeatedly buy an unmakeable game.
3. **Tighten `R11_2NT_3NT_STRONG_6NT`.** Require a slam-try/`4NT` sequence or a stricter trick potential than `hcp > 19.5`; otherwise pass 3NT (or bid 4NT) on 20 HCP. This is a confirmed 11-IMP regression, though small in aggregate.
4. **Do not re-tune on fallback passes** for these seeds — they are not where the loss lives. Use the fresh-seed gate (e.g. `404/505/606` are also inspected; pick new unseen seeds) before adopting any change.

## 7. Caveats

- The replay is offline-deterministic; hybrid figures in the companion report come from the stochastic Bayesian wrapper and were not re-attributed rule-by-rule here.
- "DD-optimal strain" means the strain with the most makeable tricks for the declaring side, not the highest-scoring contract (par may favor a doubled sacrifice). It is a diagnostic proxy, not a verdict on every board.
- IMP attribution by rule ID is presence-based; a rule firing on a losing board is not proof of causation, except in §5 where the paired A/B isolates the changed board.

## 8. Implemented patches and validation

Two of the §6 ideas were implemented in `system/brill_jps_diff.dsl`; the larger DD-head gating was **not** (it requires a new feature across the CPU/GPU encoders and is left as a follow-up).

| Change | Status |
| :--- | :--- |
| `R11_2NT_3NT_STRONG_6NT`: `CALL: 6NT` → `CALL: 4NT` | Adopted. On its only firing board the auction now ends in `4NT` making exactly 11 tricks instead of `6NT` down one. `tests/test_diff_dsl_net.py` updated to expect `4NT` (4 targeted tests pass). |
| `R9_COMP_FIT9_4S`: added `opp_bid_count <= 3` | Adopted. On seed 44256 board 30 local now bids `3S` via `R9_COMP_FIT9_3S` instead of doubled `4S` down two. |
| Major-fit veto (`spade_len <= 4.5`, `heart_len <= 4.5`) on `BD_later_uncont_P519/P523` and `hcp > 9.5` on `P57` | **Rejected and reverted.** Ablation on the diagnostic boards made Brill's net **9 IMP better** (+8/+6 regressions on 44256 b12/b19 outweighed the gains), so it was removed. |
| DD-trick gating of game/slam jumps via `dd_pred_head` | Not implemented; needs a new shared feature in `src/bid/features.py` and `research/gpu_arena.py`. |

Ablation on the inspected 144 boards (Brill net; lower is better for local):

| Variant | Det | Hybrid |
| :--- | ---: | ---: |
| Control (working tree before patches) | +373 | +274 |
| `R11` only | +362 | — |
| `R9` only | +366 | — |
| `3NT` gating only | +382 (rejected) | — |
| **`R11` + `R9` (adopted)** | **+355** | **+267** |

Independent validation on three fresh random seeds (`28619 / 62278 / 84521`, 144 boards): control and patched DSL produced **identical results** in both modes (+201 det / +215 hybrid for Brill, **0 of 144 boards changed**). None of the patched conditions fired there, so this is a no-regression check, not positive evidence on unseen data. Those three seeds are now inspected as well; future validation must use new unseen seeds. The temporary paired dumps were pruned from the repository; the summary above is the retained record.

The DD-head gating remains the only measured large lever (det → hybrid = 99 IMP on the first diagnostic set), so the practical recommendation is still to run the hybrid wrapper for matches and to add a shared DD-trick feature before further rule mining.
