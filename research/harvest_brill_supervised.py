#!/usr/bin/env python3
"""Harvest live-Brill decisions with exact DD labels for supervised training.

Each JSONL row is one position where remote Brill chose a call:
    {seed, board, table, i, seat, call, requires, x[158], dd[5]}

`x` is the shared 158-feature encoding (`bid.tensor_arena`), `dd` is the exact
double-dummy trick count for the actual declarer in each strain (C,D,H,S,NT).
Brill responses are cached; replaying the same seed/cache needs no network.

    PYTHONPATH=src:research .venv/bin/python3 research/harvest_brill_supervised.py \
        --boards 1000 --seed 7777 --cache data/brill_harvest_1000.json \
        --out data/brill_supervised_1000.jsonl
"""
import argparse
import json
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "research"))

from bid.arena import BiddingArena                                  # noqa: E402
from bid.brill import BrillClient                                   # noqa: E402
from bid.brill.convert import auction_ctx, parse_call               # noqa: E402
from bid.dds import DDSolver                                        # noqa: E402
from bid.eval_vs_dds import build_deals, load_decision_net_dsl, seed_board  # noqa: E402
from bid.features import BridgeFeatures                             # noqa: E402
from bid.models import CallType, Seat, Strain                       # noqa: E402
from bid import tensor_arena as ga                                  # noqa: E402
import team_match as tm                                             # noqa: E402

STRAINS = [Strain.CLUBS, Strain.DIAMONDS, Strain.HEARTS, Strain.SPADES, Strain.NT]


def declarer_for(history, seat, strain, upto):
    side = seat.value % 2
    for j in range(upto + 1):
        c = history[j]
        if c.type == CallType.BID and c.strain == strain:
            s = Seat((history.dealer.value + j) % 4) if hasattr(history, "dealer") else None
            if s is not None and s.value % 2 == side:
                return s
    return seat


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--boards", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=7777)
    ap.add_argument("--cache", default="data/brill_harvest.json")
    ap.add_argument("--dsl", default=os.path.join(REPO, "system", "brill_jps_diff.dsl"))
    ap.add_argument("--out", default="data/brill_supervised.jsonl")
    args = ap.parse_args()

    client = BrillClient(cache_path=args.cache)
    brill = tm.RemoteBrill(client)
    brill.name = "remote_brill"
    local = load_decision_net_dsl(args.dsl)
    local.name = "local"
    arena = BiddingArena(deterministic=True)
    deals = build_deals(args.boards, seed=args.seed, include_stratified=False)
    t0 = time.time()
    nrows = 0
    with open(args.out, "w") as fh:
        for i, deal in enumerate(deals):
            seed_board(args.seed, i)
            h1, _ = arena.play_board(deal, brill, local)
            seed_board(args.seed, i)
            h2, _ = arena.play_board(deal, local, brill)
            dd = DDSolver.solve_dd_table(deal)
            for table, hist in ((1, h1), (2, h2)):
                for j, call in enumerate(hist):
                    seat = Seat((deal.dealer.value + j) % 4)
                    is_brill = (seat.value % 2 == 0) if table == 1 else (seat.value % 2 == 1)
                    if not is_brill:
                        continue
                    prefix = hist[:j]
                    feats = BridgeFeatures.extract_all(
                        deal.hands[seat], prefix, seat, deal.dealer, deal.vuln)
                    x = ga.encode_feature_dict(feats).numpy().tolist()
                    res = client.bid(deal.hands[seat], ctx=auction_ctx(prefix),
                                     seat=seat, dealer=deal.dealer, vul=deal.vuln)
                    if call.type == CallType.BID and call.strain is not None:
                        decl = seat
                        for k in range(j + 1):
                            ck = hist[k]
                            if ck.type == CallType.BID and ck.strain == call.strain:
                                sk = Seat((deal.dealer.value + k) % 4)
                                if sk.value % 2 == seat.value % 2:
                                    decl = sk
                                    break
                        dd_vec = [dd[(st, decl)] for st in STRAINS]
                    else:
                        dd_vec = [max(dd[(st, s)] for s in
                                      ((Seat.NORTH, Seat.SOUTH) if seat.value % 2 == 0
                                       else (Seat.EAST, Seat.WEST))) for st in STRAINS]
                    fh.write(json.dumps({
                        "seed": args.seed, "board": i, "table": table, "i": j,
                        "seat": seat.name, "call": str(call),
                        "requires": getattr(res, "requires", None) if res else None,
                        "x": x, "dd": dd_vec,
                    }) + "\n")
                    nrows += 1
            if (i + 1) % 50 == 0:
                client.flush_cache()
                print("board %d/%d rows=%d cache=%d/%d %.0fs"
                      % (i + 1, len(deals), nrows, client.cache_hits,
                         client.cache_misses, time.time() - t0), flush=True)
    client.flush_cache()
    print("done: %d boards, %d rows, %s in %.0fs"
          % (len(deals), nrows, args.out, time.time() - t0), flush=True)


if __name__ == "__main__":
    main()
