#!/usr/bin/env python3
"""Brill Seat Robot API server for the local bidding/card-play engine.

Implements the contract at https://brill.aalborgdata.dk/seat-api.html:

    GET /          health + engine metadata (CORS + OPTIONS preflight)
    GET /bid       one call, with explanation/means/requires
    GET /lead      opening lead, before dummy is faced
    GET /play      every later card, including the dummy convention and
                   the extra 52-card /play that ends a board

Every request is answered from its own parameters: the auction is replayed
from `ctx`, and played cards are subtracted from the original 13-card hands.
No session state is kept between requests.

    PYTHONPATH=src python3 -m bid.seat_api --port 8090
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlparse

from bid.brill.convert import call_str, hand_from_pbn, parse_call, parse_card
from bid.models import Call, CallType, Card, Seat, Strain, Suit
from bid.sampling import PartialState
from bid.scoring import Vulnerability

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_DSL = os.path.join(REPO, "system", "brill_jps_diff.tdsl")
ENGINE = "bid"
VERSION = "gapfix-2026-12"
MODEL = "brill_jps_diff"

_PASS_TOKENS = {"--", "P", "PASS", "PA"}
_DOUBLE_TOKENS = {"DB", "DBL", "X", "DOUBLE"}
_REDOUBLE_TOKENS = {"RD", "RDBL", "XX", "REDOUBLE"}
_CTX_TOKEN = {CallType.PASS: "--", CallType.DOUBLE: "Db", CallType.REDOUBLE: "Rd"}
_SUIT_ORDER = (Strain.CLUBS, Strain.DIAMONDS, Strain.HEARTS, Strain.SPADES)


def parse_ctx(ctx: Any) -> List[Call]:
    """Spec `ctx` (concatenated 2-char tokens, or dash-separated) -> Calls."""
    s = str(ctx or "").strip()
    if not s:
        return []
    if "--" in s or "-" not in s:
        # Concatenated form: 1S--2H-- (the dash form never contains "--").
        toks = [s[i:i + 2] for i in range(0, len(s), 2)]
    else:
        toks = [t.strip() for t in s.split("-")]
    out: List[Call] = []
    for t in toks:
        u = t.strip().upper()
        if u in _PASS_TOKENS or u == "PASSTOKEN":
            out.append(Call(CallType.PASS))
        elif u in _DOUBLE_TOKENS:
            out.append(Call(CallType.DOUBLE))
        elif u in _REDOUBLE_TOKENS:
            out.append(Call(CallType.REDOUBLE))
        else:
            out.append(parse_call(u))
    return out


def to_ctx(calls: Sequence[Call]) -> str:
    """Calls -> the spec's concatenated `ctx` string."""
    out = []
    for c in calls:
        if c.type in _CTX_TOKEN:
            out.append(_CTX_TOKEN[c.type])
        else:
            out.append("%d%s" % (c.level, str(c.strain).replace("NT", "N")))
    return "".join(out)


def parse_vul(v: Any) -> int:
    s = str(v or "").strip().lower()
    if s in ("", "none", "0"):
        return int(Vulnerability.NONE)
    if s == "ns":
        return int(Vulnerability.NS)
    if s == "ew":
        return int(Vulnerability.EW)
    if s in ("all", "both"):
        return int(Vulnerability.BOTH)
    raise ValueError("unknown vul %r" % v)


def parse_hand(value: Any) -> Any:
    """Spec hand (S.H.D.C, `_` also accepted) -> repo Hand."""
    return hand_from_pbn(str(value or "").replace("_", "."))


def parse_played(value: Any) -> List[Card]:
    s = str(value or "")
    if len(s) % 2:
        raise ValueError("played must be an even number of characters")
    return [parse_card(s[i:i + 2]) for i in range(0, len(s), 2)]


def contract_of(calls: Sequence[Call], dealer: Seat, vuln: int) -> Optional[Tuple[int, Strain, Seat, int]]:
    if not calls or not any(c.type != CallType.PASS for c in calls):
        return None
    return PartialState(Seat.NORTH, None, list(calls), dealer, vuln).get_contract()


def card_dict(hand: Sequence[Card]) -> List[Card]:
    return list(hand)


def remaining(hand: Sequence[Card], played: Sequence[Card]) -> List[Card]:
    gone = {(c.suit, c.rank) for c in played}
    return [c for c in hand if (c.suit, c.rank) not in gone]


def legal_cards(hand: Sequence[Card], trick: Sequence[Tuple[Seat, Card]]) -> List[Card]:
    if not trick:
        return list(hand)
    led = trick[0][1].suit
    following = [c for c in hand if c.suit == led]
    return following or list(hand)


def _trick_winner(trick: Sequence[Tuple[Seat, Card]], trump: Strain) -> Seat:
    from bid.sds import trick_winner
    return trick_winner(list(trick), trump)


def choose_lead(hand: Sequence[Card], declarer: Seat, strain: Strain) -> Card:
    """Simple, legal lead: top of the longest non-trump suit (trump if declarer)."""
    groups: Dict[Any, List[Card]] = {}
    for c in hand:
        groups.setdefault(c.suit, []).append(c)
    trump_suit = {
        Strain.CLUBS: Suit.CLUBS, Strain.DIAMONDS: Suit.DIAMONDS,
        Strain.HEARTS: Suit.HEARTS, Strain.SPADES: Suit.SPADES,
    }.get(strain)
    suited = [(len(v), -max(c.rank.value for c in v), k)
              for k, v in groups.items()
              if k != trump_suit or not groups]
    if not suited:
        suited = [(len(v), -max(c.rank.value for c in v), k)
                  for k, v in groups.items()]
    _, _, suit = max(suited)
    return max(groups[suit], key=lambda c: c.rank.value)


def derive_play(played: Sequence[Card], declarer: Seat,
                strain: Strain) -> Tuple[Seat, List[Tuple[Seat, Card]]]:
    """Derive (seat owed the next card, current trick) from a flat play history.

    The opening leader is declarer's LHO; each later trick is led by the
    previous trick's winner, so the seat rotation cannot be read from
    ``len(played)`` alone.
    """
    seats: List[Seat] = []
    winner: Optional[Seat] = None
    cur = Seat((declarer.value + 1) % 4)
    for j, card in enumerate(played):
        if j % 4 == 0 and j:
            cur = winner  # type: ignore[assignment]
            if cur is None:
                raise ValueError("cannot derive trick leader")
        seats.append(cur)
        start = (j // 4) * 4
        trick_so_far = [(seats[k], played[k]) for k in range(start, j + 1)]
        if len(trick_so_far) == 4:
            winner = _trick_winner(trick_so_far, strain)
        cur = Seat((cur.value + 1) % 4)
    if not played:
        return Seat((declarer.value + 1) % 4), []
    if len(played) % 4 == 0:
        if winner is None:
            raise ValueError("cannot derive trick leader")
        return winner, []
    k = len(played) % 4
    return Seat((seats[-1].value + 1) % 4), [
        (seats[j], played[j]) for j in range(len(played) - k, len(played))]


def choose_card(hand: Sequence[Card], trick: Sequence[Tuple[Seat, Card]],
                to_play: Seat, trump: Strain, declarer: Seat) -> Card:
    legal = legal_cards(hand, trick)
    if not legal:
        raise ValueError("no legal card for %s" % to_play)
    if not trick:
        return choose_lead(legal, declarer, trump)
    winner = _trick_winner(trick, trump)
    if winner == to_play.partner:
        return min(legal, key=lambda c: c.rank.value)
    beating = []
    for c in legal:
        if _trick_winner(list(trick) + [(to_play, c)], trump) == to_play:
            beating.append(c)
    if beating:
        return min(beating, key=lambda c: c.rank.value)
    return min(legal, key=lambda c: c.rank.value)


class SeatApiEngine:
    """Stateless decision engine behind the HTTP endpoints.

    ``play_mode="hybrid"`` routes `/lead` and `/play` through
    :mod:`bid.play_hybrid` (likelihood-weighted worlds + one DDS solve per
    world) and silently falls back to the local heuristic when libdds is not
    available.  The default remains ``"heuristic"`` so existing callers are
    unaffected.
    """

    def __init__(self, dsl: str = DEFAULT_DSL, use_bayes: bool = False,
                 play_mode: str = "heuristic", play_samples: int = 12,
                 play_seed: int = 2024, lead_samples: Optional[int] = None,
                 fallback_bidder: Optional[Any] = None):
        if play_mode not in ("heuristic", "hybrid"):
            raise ValueError("play_mode must be 'heuristic' or 'hybrid'")
        self.play_mode = play_mode
        self.play_samples = max(1, int(play_samples))
        self.fallback_bidder = fallback_bidder
        # The opening lead is one decision per board and has no feedback, so it
        # can afford a much larger world count than a mid-hand card.
        self.lead_samples = max(1, int(lead_samples if lead_samples
                                        else play_samples))
        self.play_seed = int(play_seed)
        self.tree = None
        if str(dsl).lower().endswith(".tdsl"):
            from bid.tree_dsl import load_tree_dsl
            self.tree = load_tree_dsl(dsl)
        else:
            from bid.diff_dsl_net import DiffDSLNet
            self.diff = DiffDSLNet.from_dsl(dsl, device="cpu")
        self.use_bayes = use_bayes
        if use_bayes:
            from bid.bayesian_search import BayesianSingleDummyBidder
            self.bayes = BayesianSingleDummyBidder(
                dsl, opp_dsl_or_net="auto", eval_mode="hybrid",
                num_worlds=40, pool_size=480,
                min_imp_margin=1.50, min_t_stat=1.30)

    def _hybrid_lead(self, hand: Any, calls: Sequence[Call], seat: Seat,
                     dealer: Seat, vuln: int, level: int, strain: Strain,
                     declarer: Seat, doubled: int) -> Optional[Card]:
        from bid.play_hybrid import PlayContext, choose_lead as hybrid_choose

        try:
            ctx = PlayContext(
                known_hands={seat: list(hand.cards)},
                to_play=seat, level=level, strain=strain, declarer=declarer,
                doubled=doubled, vuln=vuln, calls=list(calls), dealer=dealer,
            )
            result = hybrid_choose(ctx, num_worlds=self.lead_samples,
                                   seed=self.play_seed)
        except (KeyError, ValueError) as exc:
            sys.stderr.write("hybrid lead fallback: %s\n" % exc)
            return None
        return result.card if result is not None else None

    def _hybrid_card(self, hand: Any, dummy: Any, played: Sequence[Card],
                     calls: Sequence[Call], seat: Seat, dealer: Seat,
                     vuln: int, to_play: Seat,
                     trick: Sequence[Tuple[Seat, Card]], level: int,
                     strain: Strain, declarer: Seat, doubled: int,
                     dummy_seat: Seat) -> Optional[Card]:
        from bid.play_hybrid import (PlayContext, assign_seats,
                                     choose_card as hybrid_choose)

        known = {seat: list(hand.cards)}
        if dummy is not None:
            known[dummy_seat] = list(dummy.cards)
        if to_play not in known:
            return None
        try:
            ctx = PlayContext(
                known_hands=known, to_play=to_play, level=level,
                strain=strain, declarer=declarer, doubled=doubled, vuln=vuln,
                calls=list(calls), dealer=dealer,
                played=assign_seats(played, declarer, strain),
                trick=list(trick),
            )
            result = hybrid_choose(ctx, num_worlds=self.play_samples,
                                   seed=self.play_seed)
        except (KeyError, ValueError) as exc:
            sys.stderr.write("hybrid play fallback: %s\n" % exc)
            return None
        return result.card if result is not None else None

    @staticmethod
    def _format_bid_response(
        result: Any,
        hist_list: Sequence[Call],
        seat: Seat,
        dealer: Seat,
        vuln: int,
    ) -> Dict[str, Any]:
        from bid.bid_result import BidResultWithExplanation

        meaning_res = BidResultWithExplanation.from_auction_meaning(
            result.bid, hist_list, seat, dealer=dealer, vuln=vuln,
            rule_set=getattr(result, "rule_set", ""),
        )
        result.alert = bool(getattr(result, "alert", False) or meaning_res.alert)
        if not getattr(result, "rule_set", ""):
            result.rule_set = meaning_res.rule_set
        payload = result.to_brill_dict()
        wire_bid = to_ctx([parse_call(result.bid)])
        return {
            **payload,
            "bid": wire_bid,
            "model": MODEL,
            "candidates": [{"bid": wire_bid, "score": 1.0}],
        }

    def bid(self, hand: Any, calls: Sequence[Call], seat: Seat,
            dealer: Seat, vuln: int) -> Dict[str, Any]:
        from bid.bid_result import BidResultWithExplanation

        hist_list = list(calls)
        if self.tree is not None:
            from bid.models import auction_legality_flags, is_call_legal
            call, exp = self.tree.choose_call(hand, hist_list, seat, dealer, vuln)
            if exp.source == "tree_default_pass":
                if self.fallback_bidder is not None:
                    fb = self.fallback_bidder
                    result: Optional[BidResultWithExplanation] = None
                    if hasattr(fb, "bid_with_explanation"):
                        result = fb.bid_with_explanation(hand, hist_list, seat, dealer, vuln)
                        fb_call = parse_call(result.bid)
                    else:
                        fb_call = None
                        if hasattr(fb, "best_call"):
                            fb_call = fb.best_call(hand, hist_list, seat, dealer, vuln)
                        elif hasattr(fb, "best_action"):
                            fb_call = fb.best_action(hand, hist_list, seat, dealer, vuln)
                        elif hasattr(fb, "actions"):
                            cands = fb.actions(hand, hist_list, seat, dealer, vuln)
                            fb_call = cands[0] if cands else None
                        elif hasattr(fb, "choose_call"):
                            res = fb.choose_call(hand, hist_list, seat, dealer, vuln)
                            fb_call = res[0] if isinstance(res, tuple) else res
                    last_bid, x_ok, xx_ok = auction_legality_flags(hist_list, seat, dealer)
                    if fb_call is None or not is_call_legal(fb_call, last_bid, x_ok, xx_ok):
                        fb_call = Call(CallType.PASS)
                        result = None
                    if result is None:
                        result = BidResultWithExplanation.from_auction_meaning(
                            fb_call,
                            hist_list,
                            seat,
                            dealer=dealer,
                            vuln=vuln,
                            rule_id="HYB_FALLBACK",
                            rule_set=str(getattr(exp, "node_name", "") or ""),
                        )
                    return self._format_bid_response(result, hist_list, seat, dealer, vuln)
                if self.use_bayes:
                    result = self.bayes.bid_with_explanation(hand, hist_list, seat, dealer, vuln)
                    return self._format_bid_response(result, hist_list, seat, dealer, vuln)
            result = BidResultWithExplanation.from_tree_explanation(exp)
            return self._format_bid_response(result, hist_list, seat, dealer, vuln)
        elif self.use_bayes:
            result = self.bayes.bid_with_explanation(hand, hist_list, seat, dealer, vuln)
        else:
            result = self.diff.bid_with_explanation(hand, hist_list, seat, dealer, vuln)
        return self._format_bid_response(result, hist_list, seat, dealer, vuln)

    def lead(self, hand: Any, calls: Sequence[Call], seat: Seat,
             dealer: Seat, vuln: int) -> Dict[str, Any]:
        con = contract_of(calls, dealer, vuln)
        if con is None:
            raise ValueError("cannot lead on a passed-out board")
        level, strain, declarer, doubled = con
        card = None
        if self.play_mode == "hybrid":
            card = self._hybrid_lead(hand, calls, seat, dealer, vuln, level,
                                     strain, declarer, doubled)
        if card is None:
            card = choose_lead(list(hand.cards), declarer, strain)
        return {"card": card_str(card), "model": MODEL}

    @staticmethod
    def _known_hands_from_play(
        hand: Any,
        dummy: Optional[Any],
        played: Sequence[Card],
        seat: Seat,
        declarer: Seat,
        strain: Strain,
    ) -> Dict[Seat, List[Card]]:
        """Collect any seats whose full 13 cards are known from request + play history."""
        from bid.models import Card, Rank
        from bid.play_hybrid import assign_seats

        known: Dict[Seat, List[Card]] = {}

        def _reg(s: Seat, cards_seq: Sequence[Card]) -> None:
            cs = list(cards_seq)
            if len(cs) == 13 and len(set(cs)) == 13:
                known[s] = cs

        if hand is not None and hasattr(hand, "cards"):
            _reg(seat, hand.cards)
        if dummy is not None and hasattr(dummy, "cards"):
            _reg(declarer.partner, dummy.cards)

        if played:
            try:
                seat_cards = assign_seats(played, declarer, strain)
            except ValueError:
                seat_cards = []
            by_seat: Dict[Seat, List[Card]] = {s: [] for s in Seat}
            for s, c in seat_cards:
                by_seat[s].append(c)
            for s, cs in by_seat.items():
                if s not in known:
                    _reg(s, cs)

        if len(known) == 3:
            used = {c for cs in known.values() for c in cs}
            if len(used) == 39:
                missing = [s for s in Seat if s not in known][0]
                rem = [
                    Card(su, Rank(rk))
                    for su in Suit
                    for rk in range(2, 15)
                    if Card(su, Rank(rk)) not in used
                ]
                if len(rem) == 13:
                    known[missing] = rem
        return known

    def play(self, hand: Any, dummy: Optional[Any], played: Sequence[Card],
             calls: Sequence[Call], seat: Seat, dealer: Seat,
             vuln: int) -> Dict[str, Any]:
        from bid.bid_result import check_auction_consistency

        con = contract_of(calls, dealer, vuln)
        opp_seats = [s for s in Seat if s not in (seat, seat.partner)]
        opp_consistency: Optional[Dict[str, Any]] = None
        if con is not None:
            known = self._known_hands_from_play(
                hand, dummy, played, seat, con[2], con[1]
            )
            if all(s in known for s in opp_seats):
                opp_consistency = check_auction_consistency(
                    known,
                    calls,
                    dealer=dealer,
                    vuln=vuln,
                    seats=opp_seats,
                    hcp_slack=1,
                ).to_dict()

        if con is None or len(played) >= 52:
            out: Dict[str, Any] = {"boardOver": True, "model": MODEL}
            if opp_consistency is not None:
                out["opponentConsistency"] = opp_consistency
            return out
        level, strain, declarer, doubled = con
        dummy_seat = declarer.partner
        to_play, trick = derive_play(played, declarer, strain)
        if to_play == dummy_seat:
            if dummy is None:
                raise ValueError("dummy's cards are required for dummy's play")
            source = dummy
        elif to_play == declarer:
            source = hand
        elif to_play == seat:
            source = hand
        else:
            # A defender not asked this turn: still answer from the given hand
            # when possible, otherwise fail loudly rather than fabricate a card.
            source = hand if seat == to_play else None
        if source is None:
            raise ValueError("request for %s but %s owes a card"
                             % (seat.name, to_play.name))
        avail = remaining(source.cards, played)
        card = None
        if self.play_mode == "hybrid":
            card = self._hybrid_card(hand, dummy, played, calls, seat, dealer,
                                     vuln, to_play, trick, level, strain,
                                     declarer, doubled, dummy_seat)
            if card is not None and card not in legal_cards(avail, trick):
                # Hybrid worlds can (rarely) disagree with the request's
                # visibility; never emit an illegal card.
                card = None
        if card is None:
            card = choose_card(avail, trick, to_play, strain, declarer)
        out = {"card": card_str(card), "model": MODEL}
        if opp_consistency is not None:
            out["opponentConsistency"] = opp_consistency
        return out


def card_str(card: Card) -> str:
    from bid.brill.convert import card_str as _card_str
    return _card_str(card)


class SeatApiHandler(BaseHTTPRequestHandler):
    engine: SeatApiEngine = None  # set by main()

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, status: int, obj: Any) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, msg: str) -> None:
        self._send(status, {"error": msg})

    def do_OPTIONS(self) -> None:
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        try:
            if u.path in ("/", ""):
                self._send(200, {
                    "engine": ENGINE, "version": VERSION, "build": MODEL,
                    "default_model": MODEL,
                    "players": False, "dummyProgress": False, "match": False,
                })
                return
            if u.path not in ("/bid", "/lead", "/play"):
                self._error(404, "unknown endpoint")
                return
            hand = parse_hand(q.get("hand"))
            seat = _seat(q.get("seat"))
            dealer = _seat(q.get("dealer"))
            calls = parse_ctx(q.get("ctx"))
            vuln = parse_vul(q.get("vul"))
            if u.path == "/bid":
                self._send(200, self.engine.bid(hand, calls, seat, dealer, vuln))
            elif u.path == "/lead":
                self._send(200, self.engine.lead(hand, calls, seat, dealer, vuln))
            else:
                played = parse_played(q.get("played"))
                dummy = parse_hand(q.get("dummy")) if q.get("dummy") else None
                self._send(200, self.engine.play(hand, dummy, played, calls,
                                                 seat, dealer, vuln))
        except Exception as exc:                                # noqa: BLE001
            self._error(400, str(exc))


def _seat(value: Any) -> Seat:
    from bid.brill.convert import seat_from_letter
    return seat_from_letter(value)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--dsl", default=DEFAULT_DSL)
    ap.add_argument("--bayes", action="store_true",
                    help="use BayesianSingleDummyBidder for /bid")
    ap.add_argument("--play", choices=("heuristic", "hybrid"),
                    default="heuristic",
                    help="card-play policy for /lead and /play")
    ap.add_argument("--play-samples", type=int, default=12,
                    help="worlds sampled per hybrid play decision")
    ap.add_argument("--play-seed", type=int, default=2024,
                    help="deterministic seed for hybrid play sampling")
    args = ap.parse_args()
    SeatApiHandler.engine = SeatApiEngine(
        args.dsl, use_bayes=args.bayes, play_mode=args.play,
        play_samples=args.play_samples, play_seed=args.play_seed)
    print("seat api on http://%s:%d (dsl=%s, bayes=%s, play=%s)"
          % (args.host, args.port, args.dsl, args.bayes, args.play),
          flush=True)
    ThreadingHTTPServer((args.host, args.port), SeatApiHandler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
