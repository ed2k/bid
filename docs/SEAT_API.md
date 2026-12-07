# Seat Robot API server

Implements the [Brill Seat Robot API](https://brill.aalborgdata.dk/seat-api.html)
with our own bidding engine and a card-play policy. It is stateless: every
answer is reconstructed from the request parameters (no session, no remembered
hands).

## Run

```bash
PYTHONPATH=src .venv/bin/python3 -m bid.seat_api --port 8090
# add --bayes to bid with BayesianSingleDummyBidder (40 worlds / 480 pool)
# add --play hybrid for likelihood-weighted PIMC card play (see below)
```

Binds `127.0.0.1` by default. For a public daily-event entry, put it behind
HTTPS with a valid certificate and ensure `Access-Control-Allow-Origin: *`
reaches the browser (the server sends it on `/`, `/bid`, `/lead`, `/play`,
errors and `OPTIONS` preflight).

## Endpoints

| Endpoint | Behaviour |
| :--- | :--- |
| `GET /` | 200 JSON `{engine, version, build, default_model, ...}`; also answers `?match=start` / `?match=end` with 200 (idempotent) |
| `GET /bid` | Our call as a spec token (`1S`, `--`, `Db`, `Rd`), plus `alert`, `explanation` (the rule headline from `BidResultWithExplanation.means`), `model`, `candidates` |
| `GET /lead` | Legal opening-lead card from the 13-card hand |
| `GET /play` | Legal card from the hand that owes one, including the dummy convention; `{boardOver:true}` when all 52 cards are played or the board was passed out |
| `OPTIONS` | 200 with CORS headers for a bearer-token preflight |

`ctx`, `meanings`, vul, time parameters, `matchtype`, system/carding names and
player names are all accepted and ignored where unused. `meanings` is not read:
we infer from the auction alone. Conformant, but weaker in a mixed field.

## Worked example (spec §8, board 7)

```
GET /bid  N, ctx=""            -> {"bid":"1S", "explanation":"BD_open_uncont_P221 (priority 10)", ...}
GET /lead E                    -> {"card":"CJ"}
GET /play N, dummy=S, played=HK         -> {"card":"H2"}   (dummy owes, declarer asked)
GET /play W, dummy=S, played=HKH2       -> {"card":"H3"}
GET /play N, dummy=S, played=HKH2H3     -> {"card":"HA"}
GET /play N, played=<52 cards>          -> {"boardOver":true}
```

All card choices are legal and follow suit. Tests: `tests/test_seat_api.py`
(9 passed), plus a live curl run against the spec's example.

## Card policy

The default policy is the fast heuristic; `--play hybrid` opts into the bridge
port in [`src/bid/play_hybrid.py`](../src/bid/play_hybrid.py).

- **Heuristic (default)**: opening lead is the top card of the longest
  non-trump suit (trump allowed for declarer). During play: follow suit; if
  partner is winning, play lowest; otherwise play the lowest card that wins the
  trick, else lowest. Discards are lowest cards.
- **Hybrid (`--play hybrid`)**: complete the unseen hands from the cards not
  visible in the request, weight each world by `auction_log_likelihood` +
  `play_log_likelihood` (opening-lead/carding inference, including the
  `596f259` 1NT/2NT stopper and weak-jump-overcall auction reads, plus
  mid-hand third-/fourth-hand card reading), and evaluate every
  legal card with one libdds `SolveBoardPBN` call per world. If libdds is
  unavailable, the engine silently falls back to the heuristic. Tune with
  `--play-samples` (default 12) and `--play-seed` (default 2024).

Either way the led suit is derived from the current trick, played cards are
subtracted from the **original** 13-card hands as the spec requires, and the
hybrid path is checked against the request's legal-card set before returning.

The deeper two-hand Pareto search in `src/bid/sds.py:PlaySearcher` remains
available; a follow-up can feed its likelihood-weighted worlds directly into
that search.

## Conformance status

- Stateless replay of `ctx` and `played`: yes.
- CORS on every response and OPTIONS preflight: yes.
- Explanation on every bid: yes (short rule headline, capped at 300 chars).
- Legal opening lead / 51 later cards / follow suit: yes.
- Dummy convention (declarer's `hand` + `dummy`, derive owner from `played`): yes.
- Board-over message (52 cards, or passed out): yes.
- Out-of-turn or malformed request: `400` with `{"error": ...}`, never a guessed call.
- Bearer token: **not implemented** (optional in the spec).
- `ourSystem` / `theirSystem` / carding names: accepted but not advertised in
  `GET /`, so Brill will not send them; we play the default DSL.
- `matchtype`: accepted, currently ignored (no MP-specific card choice).
- Time parameters: accepted, ignored (fixed thinking time).
- `players` / `dummyProgress` / `match` tracking: not advertised.

## §11 answers to send when entering

1. Reachable without a TM session: yes, request/response path is native.
2. Cold start: DSL load ≈ 1–2 s; later requests are much faster. With `--bayes`,
   allow the same plus wrapper construction.
3. One process answers all four seats, sharing no state; `ThreadingHTTPServer`
   permits concurrent requests.
4. Every `/bid` carries `alert` and `explanation`.
5. `meanings` is not read on any endpoint.
6. `matchtype` is accepted but does not yet reach card play.
7. Default system/carding: our DSL; no alternate system names advertised.
8. No time budgeting; fixed thinking.
9. Run behind HTTPS; no bearer token; CORS header present — verify with
   `curl -si ... -H "Origin: https://brill.aalborgdata.dk" | grep -i access-control`.

## Play one board against remote Brill

`research/play_vs_remote_brill.py` seats our engine at South and remote Brill
at the other three seats via `BrillClient`, playing bid → lead → all 52 cards
with the same stateless logic. Run:

```bash
PYTHONPATH=src:research .venv/bin/python3 research/play_vs_remote_brill.py
```

For a duplicate team board (our engine holds both seats of one side, Brill the
other, with the sides swapped at table 2):

```bash
PYTHONPATH=src:research .venv/bin/python3 research/play_team_vs_remote_brill.py
```

Source: [`src/bid/seat_api.py`](../src/bid/seat_api.py),
[`research/play_vs_remote_brill.py`](../research/play_vs_remote_brill.py).
