#!/usr/bin/env python3
"""Play one board as a team match: our engine holds one side, Brill the other.

Two tables, sides swapped, full bidding and all 52 cards at each table.
Positive net IMP means OUR team won the board.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "research"))

from bid.brill import BrillClient                                  # noqa: E402
from bid.brill.convert import auction_ctx, hand_pbn, parse_call, parse_card, seat_from_letter  # noqa: E402
from bid.brill.play import PlayState                               # noqa: E402
from bid.brill.convert import seat_letter                          # noqa: E402
from bid.dds import DDSolver                                       # noqa: E402
from bid.eval_vs_dds import build_deals                            # noqa: E402
from bid.models import Seat                                        # noqa: E402
from bid.scoring import Vulnerability, calculate_contract_score   # noqa: E402
from bid.sampling import PartialState                              # noqa: E402
from bid.seat_api import SeatApiEngine, derive_play, parse_ctx     # noqa: E402
import team_match as tm                                            # noqa: E402

SEED = 13579
DSL = os.path.join(REPO, "system", "brill_jps_diff.dsl")
CACHE = "/tmp/brill_team_board_cache.json"


def play_table(client, engine, deal, our_side, table_no):
    dealer, vuln = deal.dealer, int(deal.vuln)
    hands = {s: hand_pbn(deal.hands[s]) for s in Seat}
    history = []
    bids = []
    seat = dealer
    for _ in range(36):
        if seat in our_side:
            r = engine.bid(deal.hands[seat], history, seat, dealer, vuln)
            call = parse_ctx(r["bid"])[0]
            bids.append((seat.name, str(call), "ours", r["explanation"]))
        else:
            res = client.bid(deal.hands[seat], ctx=auction_ctx(history),
                             seat=seat, dealer=dealer, vul=vuln)
            call = parse_call(res.bid)
            bids.append((seat.name, str(call), "Brill", ""))
        history.append(call)
        if len(history) >= 4 and all(str(c) == "PASS" for c in history[-3:]):
            break
        seat = Seat((seat.value + 1) % 4)

    con = PartialState(Seat.NORTH, None, history, dealer, vuln).get_contract()
    print("\nTABLE %d  our side = %s" % (table_no,
          "NS" if Seat.NORTH in our_side else "EW"))
    print("  bidding:", " ".join("%s:%s" % (s, c) for s, c, _, _ in bids))
    if con is None:
        print("  passed out")
        return 0.0, bids, []
    level, strain, declarer, dbl = con
    dummy = declarer.partner
    print("  contract: %d%s by %s%s" %
          (level, str(strain), declarer.name, "X" * dbl))

    state = PlayState.from_deal(DDSolver.deal_to_pbn(deal),
                                ctx=auction_ctx(history),
                                dealer=seat_letter(dealer.name), vul=vuln)
    plays = []
    while not state.complete:
        who = state.leader()
        wseat = seat_from_letter(who)
        played_cards = [parse_card(c) for _, c in state.played]
        to_play, trick = derive_play(played_cards, declarer, strain)
        assert to_play == wseat, (to_play, wseat)
        asking = declarer if wseat == dummy else wseat
        if asking in our_side:
            source_hand = deal.hands[dummy] if wseat == dummy else deal.hands[asking]
            r = engine.play(source_hand, deal.hands[dummy], played_cards,
                            history, asking, dealer, vuln)
            card = r["card"]
        else:
            if not state.played:
                res = client.lead(deal.hands[asking], ctx=auction_ctx(history),
                                  seat=asking, dealer=dealer, vul=vuln)
            else:
                res = client.play(deal.hands[asking], played=played_cards,
                                  dummy=deal.hands[dummy],
                                  ctx=auction_ctx(history), seat=asking,
                                  dealer=dealer, vul=vuln)
            card = res.card
        held = state.remaining(who)
        if trick:
            led = trick[0][1].suit
            legal = [c for c in held if parse_card(c).suit == led] or held
        else:
            legal = held
        assert card in legal, (who, card, legal)
        state.push(card, who)
        plays.append((who, card))
    print("  tricks NS/EW:", state.tricks(), "declarer result:", state.result())
    ns_tricks, ew_tricks = state.tricks()
    decl_tricks = ns_tricks if declarer in (Seat.NORTH, Seat.SOUTH) else ew_tricks
    score_decl = calculate_contract_score(
        level=level, strain=strain, doubled=dbl,
        is_vulnerable=Vulnerability.is_vulnerable(vuln, declarer),
        tricks_taken=decl_tricks)
    score_ns = score_decl if declarer in (Seat.NORTH, Seat.SOUTH) else -score_decl
    return score_ns, bids, plays


def main():
    deal = build_deals(1, seed=SEED, include_stratified=False)[0]
    print("PBN:", DDSolver.deal_to_pbn(deal), "dealer", deal.dealer.name,
          "vuln", int(deal.vuln))
    client = BrillClient(cache_path=CACHE)
    engine = SeatApiEngine(DSL)
    s1, b1, p1 = play_table(client, engine, deal,
                            (Seat.NORTH, Seat.SOUTH), 1)
    s2, b2, p2 = play_table(client, engine, deal,
                            (Seat.EAST, Seat.WEST), 2)
    client.flush_cache()
    # Table 1 our side NS -> our score s1; table 2 our side EW -> our score -s2
    net = s1 - s2
    print("\nTEAM RESULT  table1 NS=%+d  table2 NS=%+d  our net=%+d  IMP=%+d"
          % (s1, s2, net, tm.to_imps(net)))
    print("Brill requests cache: hits=%d misses=%d"
          % (client.cache_hits, client.cache_misses))


if __name__ == "__main__":
    main()
