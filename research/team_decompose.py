#!/usr/bin/env python3
"""Split a team-match net into its auction and play components.

    python3 research/team_decompose.py /tmp/team_5.json

Input is the JSON written by `play_vs_remote_brill.py --team --out`.  For each
board the net (our side) is `A_open - A_closed` in the NS frame, where A is the
duplicate score actually obtained.  Splitting at D, the double-dummy score of
the contract each room reached:

    net  = (D_open - D_closed)      auction: whose contract is better, at DD
         + (A_open - D_open)        open room: our defence vs DD
         - (A_closed - D_closed)    closed room: our declarer vs DD

Positive is good for us in every term, so the two components add up exactly to
the net and you can see which half of the game is costing the IMPs.

WHY THIS EXISTS
---------------
`team_match.py` reports net IMP and nothing else, which cannot distinguish "we
bid worse" from "we played worse".  On the five boards this was written for,
the auction component was +10 points and the play component -1000: the whole
result was card play, and 4 of 5 boards reached the same contract in both
rooms.  That distinction is what decides where to work next.

Caveat: D is a double-dummy number, so the play term measures our declarer and
defence against perfect play by the other side.  Both sides err, so the term is
"who erred less against DD", not "who played better".
"""
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))

from bid.dds import DDSolver                                    # noqa: E402
from bid.eval_vs_dds import build_deals                         # noqa: E402
from bid.models import Seat, Strain                             # noqa: E402
from bid.scoring import Vulnerability, score as dup_score        # noqa: E402


def room(res, deal, vuln):
    """NS-frame actual and double-dummy scores for one room."""
    if res["passed_out"]:
        return {"contract": "PASS", "decl": "-", "A": 0, "D": 0, "dd": 0,
                "tr": 0}
    strain = Strain[res["strain"]]
    decl = Seat[res["declarer"]]
    dd = DDSolver().solve_dd_table(deal)[(strain, decl)]
    vul = Vulnerability.is_vulnerable(vuln, decl)
    d_score = dup_score(res["contract"], vul, dd)
    return {"contract": res["contract"], "decl": decl.name,
            "A": res["score_ns"],
            "D": d_score if decl in (Seat.NORTH, Seat.SOUTH) else -d_score,
            "dd": dd, "tr": res["decl_tricks"]}


def main(path):
    data = json.load(open(path))
    print("%-7s %-3s  %-13s %-13s  %6s %6s %6s %5s"
          % ("seed", "vul", "open", "closed", "net", "auct", "play", "IMP"))
    tot = {"net": 0, "auct": 0, "play": 0, "imp": 0}
    for b in data["boards"]:
        deal = build_deals(1, seed=b["seed"], include_stratified=False)[0]
        vuln = int(deal.vuln)
        o, c = room(b["open"], deal, vuln), room(b["closed"], deal, vuln)
        net = o["A"] - c["A"]
        auct = o["D"] - c["D"]
        play = (o["A"] - o["D"]) - (c["A"] - c["D"])
        imp = b.get("imp", 0)
        for k, v in (("net", net), ("auct", auct), ("play", play), ("imp", imp)):
            tot[k] += v
        print("%-7d %-3d  %-13s %-13s  %+6d %+6d %+6d %+5d"
              % (b["seed"], vuln,
                 "%s/%s %d" % (o["contract"], o["decl"], o["tr"]),
                 "%s/%s %d" % (c["contract"], c["decl"], c["tr"]),
                 net, auct, play, imp))
    print("\nTOTALS  net %+d  auction %+d  play %+d  IMP %+d  (NS frame)"
          % (tot["net"], tot["auct"], tot["play"], tot["imp"]))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/team_5.json")
