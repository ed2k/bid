#!/usr/bin/env python3
"""Play one full board: our SeatApi engine at South, remote Brill elsewhere."""
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "research"))

from bid.brill import BrillClient
from bid.brill.convert import (auction_ctx, hand_pbn, parse_card, seat_from_letter,
                               parse_call)
from bid.brill.play import PlayState
from bid.dds import DDSolver
from bid.eval_vs_dds import build_deals
from bid.models import Seat
from bid.sampling import PartialState
from bid.seat_api import SeatApiEngine, derive_play, parse_ctx, to_ctx

SEED = 90210
DSL = os.path.join(REPO, "system", "brill_jps_diff.dsl")
CACHE = "/tmp/brill_fullboard_cache.json"

deal = build_deals(1, seed=SEED, include_stratified=False)[0]
dealer = deal.dealer
vuln = int(deal.vuln)
hands = {s: hand_pbn(deal.hands[s]) for s in Seat}
print("PBN:", DDSolver.deal_to_pbn(deal), "dealer", dealer.name, "vuln", vuln, flush=True)

client = BrillClient(cache_path=CACHE)
engine = SeatApiEngine(DSL)

# ---------------- bidding ----------------
history = []
seat = dealer
bids = []
for _ in range(36):
    if seat == Seat.SOUTH:
        r = engine.bid(deal.hands[seat], history, seat, dealer, vuln)
        token = r["bid"]
        call = parse_ctx(token)[0]
        bids.append((seat.name, str(call), "ours", r["explanation"]))
    else:
        res = client.bid(deal.hands[seat], ctx=auction_ctx(history),
                         seat=seat, dealer=dealer, vul=vuln)
        call = parse_call(res.bid)
        bids.append((seat.name, str(call), "Brill", getattr(res, "requires", "")))
    history.append(call)
    if len(history) >= 4 and all(str(c) == "PASS" for c in history[-3:]):
        break
    seat = Seat((seat.value + 1) % 4)

print("\nBIDDING")
for s, c, who, why in bids:
    print("  %-5s %-4s [%s] %s" % (s, c, who, str(why)[:90]))
client.flush_cache()

con = PartialState(Seat.NORTH, None, history, dealer, vuln).get_contract()
if con is None:
    print("\nPASSED OUT — no card play")
    sys.exit(0)
lvl, strain, declarer, dbl = con
dummy = declarer.partner
print("\nCONTRACT: %d%s by %s%s" % (lvl, str(strain), declarer.name, "X" * dbl))

state = PlayState.from_deal(DDSolver.deal_to_pbn(deal), ctx=auction_ctx(history),
                            dealer=seat_from_letter(dealer.name),
                            vul=vuln)
print("opening leader:", state.leader(), flush=True)

# ---------------- card play ----------------
plays = []
while not state.complete:
    who = state.leader()
    # Dummy convention: declarer plays dummy's cards, so the request asks the
    # declarer with `hand` = declarer's cards and `dummy` = dummy's cards.
    asking = declarer if seat_from_letter(who) == dummy else seat_from_letter(who)
    seat = seat_from_letter(who)
    played_cards = [parse_card(c) for _, c in state.played]
    if seat == Seat.SOUTH:
        if not state.played:
            r = engine.lead(deal.hands[seat], history, seat, dealer, vuln)
        else:
            r = engine.play(deal.hands[seat], deal.hands[dummy],
                            played_cards, history, seat, dealer, vuln)
        card = r["card"]
        tag = "ours"
    else:
        if not state.played:
            res = client.lead(deal.hands[asking], ctx=auction_ctx(history),
                              seat=asking, dealer=dealer, vul=vuln)
        else:
            res = client.play(deal.hands[asking], played=played_cards,
                              dummy=deal.hands[dummy], ctx=auction_ctx(history),
                              seat=asking, dealer=dealer, vul=vuln)
        card = res.card
        tag = "Brill"
    _, trick = derive_play(played_cards, declarer, strain)
    held = state.remaining(who)
    if trick:
        led = trick[0][1].suit
        legal = [c for c in held if parse_card(c).suit == led] or held
    else:
        legal = held
    assert card in legal, (who, card, legal)
    state.push(card, who)
    plays.append((who, card, tag))
    client.flush_cache()

print("\nCARD PLAY")
for i in range(0, 52, 4):
    print("  trick %2d: %s" % (i // 4 + 1,
          " ".join("%s:%s(%s)" % (s, c, t) for s, c, t in plays[i:i + 4])))
print("\nTRICKS NS/EW:", state.tricks(), "result (declarer tricks - need):", state.result())
print("cache hits/misses:", client.cache_hits, client.cache_misses)
