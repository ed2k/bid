#!/usr/bin/env python3
"""Replay a cached remote-Brill team match with full per-board auctions.

    python3 research/replay_remote_match.py \
        --seeds 180101,180102,180103 --boards 48 \
        --cache /tmp/brill_180_cache.json --out /tmp/remote180/replay.json

WHY
---
`team_match.py --remote-a --dump` records only net/IMP/contested per board,
which is enough for a score but not for attribution.  This script replays the
same deals through the same two-table team-match protocol and records, for
each table, the final contract, declarer, score and complete auction.  If the
`--cache` from the original match is supplied, every Brill call is a cache
hit, so the replay is offline and reproduces the original score exactly.

It is intentionally deterministic (`BiddingArena(deterministic=True)`) to
match the default `team_match.py` mode; the cache is keyed on the Brill
request, not on our sampling, so replaying a `--pidm` match would still make
fresh Brill calls on divergent auctions.

Positive `imp` is remote Brill's net (the same sign convention as
`team_match.py --remote-a`).
"""
import argparse
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "research"))

from bid.arena import BiddingArena                              # noqa: E402
from bid.brill import BrillClient                               # noqa: E402
from bid.eval_vs_dds import (build_deals, load_bidding_system,  # noqa: E402
                             seed_board)
from bid.models import CallType, Seat                           # noqa: E402
from bid.sampling import PartialState                           # noqa: E402

from team_match import RemoteBrill, contested, passed_out, to_imps  # noqa: E402

SYSTEM_DIR = os.path.join(REPO, "system")


def auction_str(history, dealer):
    parts = []
    for i, c in enumerate(history):
        seat = Seat((dealer.value + i) % 4)
        if c.type == CallType.BID:
            strain = "NT" if c.strain.name == "NT" else c.strain.name[0]
            s = "%d%s" % (c.level, strain)
        elif c.type == CallType.DOUBLE:
            s = "X"
        elif c.type == CallType.REDOUBLE:
            s = "XX"
        else:
            s = "P"
        parts.append("%s:%s" % (seat.name[0], s))
    return " ".join(parts)


def contract_of(history, dealer):
    ps = PartialState(dealer, None, history, dealer, 0)
    ct = ps.get_contract(allow_incomplete=True)
    if ct is None:
        return "PASS_OUT", "-"
    level, strain, declarer, doubled = ct
    st = "NT" if strain.name == "NT" else strain.name[0]
    suffix = "X" if doubled == 1 else "XX" if doubled == 2 else ""
    return "%d%s%s" % (level, st, suffix), declarer.name


def hand_pbn(hand):
    from bid.models import Suit
    order = [Suit.SPADES, Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS]
    return ".".join("".join(str(c.rank) for c in hand.by_suit[s]) for s in order)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", required=True,
                    help="comma-separated seed list, e.g. 180101,180102")
    ap.add_argument("--boards", type=int, default=48,
                    help="boards per seed (must match the original match)")
    ap.add_argument("--cache", required=True,
                    help="Brill response cache from the original match")
    ap.add_argument("--system", default=os.path.join(SYSTEM_DIR,
                                                     "brill_jps_diff.dsl"))
    ap.add_argument("--out", required=True, help="per-board JSON output")
    args = ap.parse_args()

    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    b = load_bidding_system(args.system)
    b.name = os.path.splitext(os.path.basename(args.system))[0]

    rows = []
    for seed in seeds:
        client = BrillClient(cache_path=args.cache)
        a = RemoteBrill(client)
        deals = build_deals(args.boards, seed=seed, include_stratified=False)
        arena = BiddingArena(deterministic=True)
        for i, deal in enumerate(deals):
            seed_board(seed, i)
            h1, s1 = arena.play_board(deal, a, b)
            seed_board(seed, i)
            h2, s2 = arena.play_board(deal, b, a)
            net = s1 - s2
            ct1, d1 = contract_of(h1, deal.dealer)
            ct2, d2 = contract_of(h2, deal.dealer)
            rows.append({
                "seed": seed, "board": i,
                "net": int(round(net)), "imp": to_imps(net),
                "contested": (contested(h1, deal.dealer)
                              or contested(h2, deal.dealer)),
                "dealer": deal.dealer.name,
                "vuln": int(deal.vuln),
                "t1_bill_ns": ct1, "t1_decl": d1, "t1_score": s1,
                "t2_bill_ns": ct2, "t2_decl": d2, "t2_score": s2,
                "t1_auction": auction_str(h1, deal.dealer),
                "t2_auction": auction_str(h2, deal.dealer),
                "t1_passed": passed_out(h1), "t2_passed": passed_out(h2),
                "hands": {s.name: hand_pbn(deal.hands[s]) for s in deal.hands},
            })
        client.flush_cache()
        print("seed %d: %d cache hits, %d misses"
              % (seed, client.cache_hits, client.cache_misses))

    with open(args.out, "w") as fh:
        json.dump(rows, fh, indent=1)
    total = sum(r["imp"] for r in rows)
    print("Brill net %+d IMP over %d boards; wrote %s"
          % (total, len(rows), args.out))


if __name__ == "__main__":
    main()
