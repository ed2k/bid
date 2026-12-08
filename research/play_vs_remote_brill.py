#!/usr/bin/env python3
"""Play one board against remote Brill: auction, opening lead, card play.

    python3 research/play_vs_remote_brill.py                 # live .tdsl, seed 90210
    python3 research/play_vs_remote_brill.py --team           # open + closed rooms
    python3 research/play_vs_remote_brill.py --seed 1234 --samples 24
    python3 research/play_vs_remote_brill.py --system system/brill_jps_diff.dsl

Solo mode: our engine holds South, remote Brill takes the other three seats and
plays dummy when we declare.  All traffic is live unless `--cache` points at a
previous run's file.

`--team` plays the same deal twice, as a duplicate team match does: the **open
room** with our pair as NS, the **closed room** with our pair as EW.  Our engine
bids and plays *both* seats of its side; Brill fills the other two and plays
dummy for them.  The board's net is `score(open) - score(closed)` from our side,
converted to IMPs — the same convention as `team_match.py`.

`--play-mode hybrid` (the default) routes the lead and every card through
`bid.play_hybrid`, the likelihood-weighted PIMC port of the JS engine, so the
opening lead is inferred from the auction rather than from an HCP heuristic.
Each decision falls back to the local heuristic if libdds or a world fails.

The declarer/dummy routing matters: when dummy is on lead or on turn, the
*declarer* chooses the card, so the decision belongs to the declarer's seat,
not to dummy's.
"""
import argparse
import json
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "research"))

from bid.brill import BrillClient                                 # noqa: E402
from bid.brill.convert import (auction_ctx, card_str, parse_call,  # noqa: E402
                               parse_card, seat_from_letter)
from bid.brill.play import PlayState                              # noqa: E402
from bid.dds import DDSolver                                      # noqa: E402
from bid.eval_vs_dds import build_deals                           # noqa: E402
from bid.models import CallType, Card, Rank, Seat, Suit           # noqa: E402
from bid.sampling import PartialState                             # noqa: E402
from bid.scoring import Vulnerability, score as duplicate_score    # noqa: E402
from bid.seat_api import SeatApiEngine, derive_play, parse_ctx    # noqa: E402

SYSTEM_DIR = os.path.join(REPO, "system")
LIVE_SYSTEM = os.path.join(SYSTEM_DIR, "brill_jps_diff.tdsl")
NS, EW = (Seat.NORTH, Seat.SOUTH), (Seat.EAST, Seat.WEST)


def call_str(call):
    if call.type == CallType.BID:
        strain = "NT" if call.strain.name == "NT" else call.strain.name[0]
        return "%d%s" % (call.level, strain)
    return {CallType.DOUBLE: "X", CallType.REDOUBLE: "XX"}.get(call.type, "P")


def contract_of(history, dealer):
    """(text, level, strain, declarer, doubled) or None when passed out."""
    ct = PartialState(Seat.SOUTH, None, history, dealer, 0).get_contract(
        allow_incomplete=True)
    if ct is None:
        return None
    level, strain, declarer, doubled = ct
    st = "NT" if strain.name == "NT" else strain.name[0]
    text = "%d%s%s" % (level, st, "X" if doubled == 1 else
                       "XX" if doubled == 2 else "")
    return text, level, strain, declarer, doubled


def play_table(client, engine, deal, our_seats):
    """Bid and play one table.  Returns a transcript dict."""
    dealer, vuln = deal.dealer, int(deal.vuln)
    history, log = [], []
    seat = dealer
    for _ in range(36):
        t = time.time()
        if seat in our_seats:
            r = engine.bid(deal.hands[seat], history, seat, dealer, vuln)
            call = parse_ctx(r["bid"])[0]
            # `SeatApiEngine.bid` drops the tree's provenance; re-ask the tree
            # (a rule match, microseconds) so the transcript shows whether the
            # live .tdsl decided or the flat .dsl fallback did.
            src = "dsl"
            if engine.tree is not None:
                _, exp = engine.tree.choose_call(deal.hands[seat], history,
                                                 seat, dealer, vuln)
                src = {"tree_rule": "tree", "tree_default_pass": "pass",
                       "dsl_fallback": "FB"}.get(exp.source, exp.source)
            log.append({"seat": seat.name, "call": call_str(call), "by": "ours",
                        "src": src, "why": r.get("explanation", ""),
                        "secs": round(time.time() - t, 2)})
        else:
            res = client.bid(deal.hands[seat], ctx=auction_ctx(history),
                             seat=seat, dealer=dealer, vul=vuln)
            call = parse_call(res.bid)
            log.append({"seat": seat.name, "call": call_str(call), "by": "Brill",
                        "src": "brill",
                        "why": getattr(res, "requires", "") or "",
                        "secs": round(time.time() - t, 2)})
        history.append(call)
        if PartialState(Seat.SOUTH, None, history, dealer,
                        vuln).is_auction_over():
            break
        seat = Seat((seat.value + 1) % 4)

    out = {"auction": log, "contract": None, "plays": [], "tricks": (0, 0),
           "score_ns": 0, "score_decl": 0, "passed_out": False}
    con = contract_of(history, dealer)
    if con is None:
        out["passed_out"] = True
        return out
    text, level, strain, declarer, doubled = con
    out.update(contract=text, level=level, strain=strain, declarer=declarer)

    state = PlayState.from_deal(DDSolver.deal_to_pbn(deal),
                                ctx=auction_ctx(history),
                                dealer=seat_from_letter(dealer.name), vul=vuln)
    dummy = declarer.partner
    plays = []
    while not state.complete:
        who = seat_from_letter(state.leader())     # seat that owes the card
        actor = declarer if who == dummy else who  # declarer answers for dummy
        played_cards = [parse_card(c) for _, c in state.played]
        opening = not state.played
        t = time.time()
        if actor in our_seats:
            if opening:
                card = engine.lead(deal.hands[who], history, who, dealer,
                                   vuln)["card"]
            elif who == dummy:
                # Dummy is on lead, so the declarer picks the card.  `hand`
                # must be the DECLARER's cards here: SeatApiEngine keys
                # `known_hands` off the seat it is asked about, and it draws
                # the card itself from `dummy`.  Passing dummy's hand twice
                # leaves the engine sampling its own cards as if hidden.
                card = engine.play(deal.hands[actor], deal.hands[dummy],
                                   played_cards, history, actor, dealer,
                                   vuln)["card"]
            else:
                card = engine.play(deal.hands[who], deal.hands[dummy],
                                   played_cards, history, who, dealer,
                                   vuln)["card"]
            by = "ours"
        else:
            if opening:
                card = client.lead(deal.hands[actor], ctx=auction_ctx(history),
                                   seat=actor, dealer=dealer, vul=vuln).card
            else:
                card = client.play(deal.hands[actor], played=played_cards,
                                   dummy=deal.hands[dummy],
                                   ctx=auction_ctx(history), seat=actor,
                                   dealer=dealer, vul=vuln).card
            by = "Brill"
        _, trick = derive_play(played_cards, declarer, strain)
        held = state.remaining(who)
        if trick:
            led = parse_card(trick[0][1]).suit
            legal = [c for c in held if parse_card(c).suit == led] or held
        else:
            legal = held
        if card not in legal:
            raise SystemExit("illegal card %s for %s; legal %s"
                             % (card, who.name, legal))
        state.push(card, who)
        plays.append({"seat": who.name, "card": card, "by": by,
                      "secs": round(time.time() - t, 2)})

    ns, ew = state.tricks()
    decl_tricks = ew if declarer in (Seat.EAST, Seat.WEST) else ns
    decl_score = duplicate_score(
        text, Vulnerability.is_vulnerable(vuln, declarer), decl_tricks)
    ns_score = decl_score if declarer in (Seat.NORTH, Seat.SOUTH) else -decl_score
    out.update(plays=plays, tricks=(ns, ew), decl_tricks=decl_tricks,
               score_ns=ns_score, score_decl=decl_score)
    return out


def print_table(res, title, deal, vuln):
    print("\n%s" % title)
    for row in res["auction"]:
        print("  %-5s %-4s %-5s %-4s %5.2fs  %s"
              % (row["seat"], row["call"], row["by"], row["src"], row["secs"],
                 str(row["why"])[:72]))
    ours = [r for r in res["auction"] if r["by"] == "ours"]
    if ours and any(r["src"] in ("tree", "pass", "FB") for r in ours):
        print("  our %d calls: %d tree rule, %d default pass, %d .dsl fallback"
              % (len(ours), sum(1 for r in ours if r["src"] == "tree"),
                 sum(1 for r in ours if r["src"] == "pass"),
                 sum(1 for r in ours if r["src"] == "FB")))
    if res["passed_out"]:
        print("  PASSED OUT — no card play")
        return
    plays = res["plays"]
    print("  CONTRACT %s by %s | OPENING LEAD %s: %s (%s)"
          % (res["contract"], res["declarer"].name, plays[0]["seat"],
             plays[0]["card"], plays[0]["by"]))
    for i in range(0, len(plays), 4):
        print("    trick %2d: %s" % (i // 4 + 1, "  ".join(
            "%s:%s%s" % (p["seat"][0], p["card"], "" if p["by"] == "Brill"
                         else "*") for p in plays[i:i + 4])))
    ns, ew = res["tricks"]
    print("  tricks NS/EW %s | declarer %d, needs %d | %s %+d (%+d NS)"
          % ((ns, ew), res["decl_tricks"], 6 + res["level"], res["contract"],
             res["score_decl"], res["score_ns"]))
    print("  " + dd_summary(res, deal, vuln))


def dd_summary(res, deal, vuln):
    """DD verdict for the contract and for the opening lead."""
    strain, declarer = res["strain"], res["declarer"]
    dd = DDSolver().solve_dd_table(deal)[(strain, declarer)]
    par, par_txt = DDSolver.calculate_par(deal, vuln)
    return ("DD %s takes %d in %s | par %+d NS (%s) | %+d to par | %s"
            % (declarer.name, dd, strain.name, par, par_txt,
               res["score_ns"] - par, lead_quality(deal, res["plays"], strain)))


def lead_quality(deal, plays, strain):
    """DD verdict on the opening lead (all four hands known)."""
    leader = Seat[plays[0]["seat"]]
    hands = {s: list(deal.hands[s].cards) for s in Seat}
    try:
        rows = DDSolver.solve_board_cards(
            hands, DDSolver.strain_to_dds_index(strain), leader.value, [])
    except Exception as exc:                                    # noqa: BLE001
        return "DD lead unavailable (%s)" % exc
    if not rows:
        return "DD lead unavailable"
    # solve_board_cards scores the side on lead; convert to declarer tricks.
    by_card = {(card_str(Card(Suit(3 - s), Rank(r)))): 13 - t for s, r, t in rows}
    best = min(by_card.values())
    chosen = plays[0]["card"]
    got = by_card.get(chosen)
    if got is None:
        return "DD lead: %s not in table" % chosen
    verdict = "optimal" if got == best else "costs %d trick(s)" % (got - best)
    optimal = "/".join(sorted(c for c, t in by_card.items() if t == best)[:4])
    return ("DD lead %s gives declarer %d (best %d via %s) — %s"
            % (chosen, got, best, optimal, verdict))


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=90210)
    ap.add_argument("--system", default=LIVE_SYSTEM,
                    help="bidding system: .tdsl (live tree) or .dsl")
    ap.add_argument("--play-mode", choices=["hybrid", "heuristic"],
                    default="hybrid")
    ap.add_argument("--samples", type=int, default=12,
                    help="PIMC worlds per card decision (hybrid only)")
    ap.add_argument("--lead-samples", type=int, default=0,
                    help="worlds for the opening lead (0 = same as --samples). "
                         "48 was tried on the five boards of 2026-12-07: it "
                         "flipped one lead and that one got worse, so it is "
                         "off by default until a real sample says otherwise")
    ap.add_argument("--team", action="store_true",
                    help="play the board open and closed; our pair holds NS "
                         "at one table and EW at the other")
    ap.add_argument("--boards", type=int, default=1,
                    help="play N consecutive deals (seed, seed+1, ...)")
    ap.add_argument("--cache", default="/tmp/brill_fullboard_cache.json")
    ap.add_argument("--out", help="write the transcript(s) as JSON")
    args = ap.parse_args()

    t0 = time.time()
    deal = build_deals(1, seed=args.seed, include_stratified=False)[0]
    dealer, vuln = deal.dealer, int(deal.vuln)
    print("PBN:", DDSolver.deal_to_pbn(deal))
    print("dealer %s | vuln %d | system %s | play %s | %s"
          % (dealer.name, vuln, os.path.relpath(args.system, REPO),
             args.play_mode, "TEAM (open + closed)" if args.team else "solo"),
          flush=True)

    client = BrillClient(cache_path=args.cache)
    engine = SeatApiEngine(args.system, play_mode=args.play_mode,
                           play_samples=args.samples,
                           lead_samples=args.lead_samples)
    print("brill %s | engine loaded in %.1fs"
          % (client.version().version, time.time() - t0), flush=True)

    rows = []
    for k in range(args.boards):
        seed = args.seed + k
        d = (deal if k == 0 else
             build_deals(1, seed=seed, include_stratified=False)[0])
        dv = int(d.vuln)
        if args.boards > 1:
            print("\nboard %d/%d  seed %d  dealer %s  vul %d"
                  % (k + 1, args.boards, seed, d.dealer.name, dv), flush=True)
        if args.team:
            open_res = play_table(client, engine, d, NS)
            client.flush_cache()
            closed_res = play_table(client, engine, d, EW)
            client.flush_cache()
            net = open_res["score_ns"] - closed_res["score_ns"]
            imp = _imps(net)
            if args.boards == 1:
                print_table(open_res, "OPEN ROOM  (our pair = NS)", d, dv)
                print_table(closed_res, "CLOSED ROOM  (our pair = EW)", d, dv)
                print("\nTEAM RESULT  open NS=%+d  closed NS=%+d  our net=%+d  "
                      "IMP=%+d" % (open_res["score_ns"], closed_res["score_ns"],
                                   net, imp))
            else:
                print("  open    %s" % summarize(open_res, d, dv))
                print("  closed  %s" % summarize(closed_res, d, dv))
                print("  NET %+d pts -> %+d IMP" % (net, imp))
            rows.append({"seed": seed, "pbn": DDSolver.deal_to_pbn(d),
                         "dealer": d.dealer.name, "vuln": dv,
                         "open": _jsonable(open_res),
                         "closed": _jsonable(closed_res),
                         "net_ns": net, "imp": imp})
        else:
            res = play_table(client, engine, d, (Seat.SOUTH,))
            client.flush_cache()
            if args.boards == 1:
                print_table(res, "SINGLE TABLE  (our engine = South)", d, dv)
            else:
                print("  solo    %s" % summarize(res, d, dv))
            rows.append({"seed": seed, "pbn": DDSolver.deal_to_pbn(d),
                         "dealer": d.dealer.name, "vuln": dv,
                         "table": _jsonable(res)})

    if args.boards > 1:
        total = sum(r["imp"] for r in rows if "imp" in r)
        won = sum(1 for r in rows if r.get("imp", 0) > 0)
        lost = sum(1 for r in rows if r.get("imp", 0) < 0)
        print("\n%d BOARDS  total %+d IMP  mean %+.2f  won/lost/tied %d/%d/%d"
              % (len(rows), total, total / len(rows), won, lost,
                 len(rows) - won - lost))
    print("cache hits/misses %d/%d | %.1fs total"
          % (client.cache_hits, client.cache_misses, time.time() - t0))

    if args.out:
        payload = {"system": os.path.relpath(args.system, REPO),
                   "mode": "team" if args.team else "solo",
                   "boards": rows,
                   "total_imp": sum(r.get("imp", 0) for r in rows)}
        with open(args.out, "w") as fh:
            json.dump(payload, fh, indent=1)
        print("wrote", args.out)
    return 0


def summarize(res, deal, vuln):
    """One compact line: contract, result, DD, par, lead verdict."""
    if res["passed_out"]:
        return "passed out"
    strain, declarer = res["strain"], res["declarer"]
    dd = DDSolver().solve_dd_table(deal)[(strain, declarer)]
    par, _ = DDSolver.calculate_par(deal, vuln)
    lead = lead_quality(deal, res["plays"], strain)
    lead = lead.split("— ")[-1] if "—" in lead else lead
    return ("%-5s by %-4s %2d tr (DD %2d)  NS %+5d  par %+5d  lead %s %s"
            % (res["contract"], declarer.name, res["decl_tricks"], dd,
               res["score_ns"], par, res["plays"][0]["card"], lead))


def _imps(points):
    from bid.scoring import diff_to_imps
    n = int(round(points))
    mag = diff_to_imps(n)
    return -mag if n < 0 else mag


def _jsonable(res):
    out = dict(res)
    # NB: Seat.NORTH and Strain.CLUBS are 0, so test `is not None`, not truth.
    out["declarer"] = (res["declarer"].name
                       if res.get("declarer") is not None else None)
    out["strain"] = (res["strain"].name
                     if res.get("strain") is not None else None)
    out["tricks"] = list(res["tricks"])
    return out


if __name__ == "__main__":
    sys.exit(main())
