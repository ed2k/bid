"""Hybrid single-dummy play search.

Python port of the play half of ``../bridge/web/hybrid-worker-core.js``:

1. **Likelihood-weighted world sampling** -- the hidden hands are completed
   from the unseen cards and weighted by how well the *whole deal* explains
   the auction and the cards already played (``auctionLogLikelihood`` /
   ``playLogLikelihood`` in the JS engine).
2. **One DDS solve per world** -- libdds ``SolveBoardPBN`` returns the optimal
   future tricks for *every* legal card in the position, so candidate cards
   are compared without a separate solve per candidate.

This is deliberately independent of :mod:`bid.sds`: ``sds`` is a two-hand
*scoring* engine (declarer + dummy known) and a Pareto/alpha-mu *search* over
worlds supplied by the caller.  This module is the missing piece the browser
had: a card chooser that can start from one known hand and a contract, sample
the rest of the deal, and pick a legal card.

The public entry points are :func:`choose_lead` and :func:`choose_card`;
:class:`PlayContext` is the small, explicit description of the position.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import random
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from bid.dds import DDSolver
from bid.models import Call, CallType, Card, Rank, Seat, Strain, Suit
from bid.scoring import Vulnerability, calculate_contract_score
from bid.sds import trick_winner

__all__ = [
    "PlayContext",
    "PlaySearchResult",
    "assign_seats",
    "auction_log_likelihood",
    "choose_card",
    "choose_lead",
    "completed_tricks",
    "hand_metrics",
    "play_log_likelihood",
    "sample_worlds",
]

_ALL_CARDS: Tuple[Card, ...] = tuple(
    Card(suit, Rank(rank))
    for suit in Suit
    for rank in range(2, 15)
)


# --------------------------------------------------------------------------- #
# Position description
# --------------------------------------------------------------------------- #

@dataclass
class PlayContext:
    """A card-play position.

    ``known_hands`` holds the **original 13-card** hands for the seats whose
    cards we know (the player on turn, and dummy once faced).  Every other
    seat is sampled by :func:`sample_worlds`.

    ``played`` is the complete play history with the seat that played each
    card.  ``trick`` is the current (possibly empty) trick.  ``calls`` is the
    auction, used only to weight sampled worlds.
    """

    known_hands: Dict[Seat, List[Card]]
    to_play: Seat
    level: int
    strain: Strain
    declarer: Seat
    doubled: int = 0
    vuln: int = 0
    calls: List[Call] = field(default_factory=list)
    dealer: Seat = Seat.NORTH
    played: List[Tuple[Seat, Card]] = field(default_factory=list)
    trick: List[Tuple[Seat, Card]] = field(default_factory=list)
    past_declarer_tricks: Optional[int] = None


@dataclass
class PlaySearchResult:
    card: Card
    expected_score: float
    make_probability: float
    expected_declarer_tricks: float
    per_card: Dict[Card, Dict[str, float]]
    num_worlds: int


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #

def _side(seat: Seat) -> int:
    """0 for N/S, 1 for E/W (DDS/JS ``seat % 2``)."""
    return int(seat.value) % 2


def _same_side(a: Seat, b: Seat) -> bool:
    return _side(a) == _side(b)


def hand_metrics(cards: Iterable[Card]) -> Tuple[int, List[int]]:
    """Return ``(hcp, shape)`` with shape indexed C,D,H,S (JS ``denom``)."""
    hcp = 0
    shape = [0, 0, 0, 0]
    for card in cards:
        hcp += card.hcp
        shape[int(card.suit)] += 1
    return hcp, shape


def _played_by_seat(played: Sequence[Tuple[Seat, Card]]) -> Dict[Seat, List[Card]]:
    out: Dict[Seat, List[Card]] = {seat: [] for seat in Seat}
    for seat, card in played:
        out[seat].append(card)
    return out


def assign_seats(played: Sequence[Card], declarer: Seat,
                 strain: Strain) -> List[Tuple[Seat, Card]]:
    """Attach a seat to every card in a flat play history.

    The opening leader is declarer's LHO; later tricks are led by the winner
    of the previous trick.  This mirrors :func:`bid.seat_api.derive_play` but
    keeps the whole history instead of only the current trick.
    """
    out: List[Tuple[Seat, Card]] = []
    winner: Optional[Seat] = None
    current = Seat((declarer.value + 1) % 4)
    trick: List[Tuple[Seat, Card]] = []
    for card in played:
        if len(trick) == 4:
            winner = trick_winner(trick, strain)
            trick = []
            current = winner
        trick.append((current, card))
        out.append((current, card))
        current = Seat((current.value + 1) % 4)
    return out


def completed_tricks(played: Sequence[Tuple[Seat, Card]], strain: Strain,
                     declarer: Seat) -> int:
    """Completed tricks won by the declaring side."""
    won = 0
    for i in range(0, len(played) - 3, 4):
        trick = list(played[i:i + 4])
        if _same_side(trick_winner(trick, strain), declarer):
            won += 1
    return won


def legal_cards_to_play(ctx: PlayContext) -> List[Card]:
    """The on-turn hand after played cards, restricted to follow-suit."""
    played_here = set(_played_by_seat(ctx.played)[ctx.to_play])
    hand = [c for c in ctx.known_hands.get(ctx.to_play, [])
            if c not in played_here]
    if not ctx.trick:
        return hand
    led = ctx.trick[0][1].suit
    following = [c for c in hand if c.suit == led]
    return following or hand


# --------------------------------------------------------------------------- #
# Auction likelihood (port of auctionLogLikelihood)
# --------------------------------------------------------------------------- #

def auction_log_likelihood(world: Dict[Seat, List[Card]],
                           calls: Sequence[Call], dealer: Seat) -> float:
    """Heuristic log-likelihood that ``world`` produced ``calls``.

    Ported from the JS hybrid engine.  It is intentionally coarse: opening
    ranges, rebids, overcalls (including Michaels / Unusual 2NT), raises,
    notrump responses, passes, doubles and a combined-HCP prior.  The point is
    to rank sampled worlds, not to model the system exactly.
    """
    log_l = 0.0
    highest: Optional[Tuple[Seat, int, int]] = None  # (seat, level, denom)
    passes = 0
    metrics = {seat: hand_metrics(world[seat]) for seat in Seat}
    bids_by_seat: Dict[Seat, List[Call]] = {seat: [] for seat in Seat}
    partner_suit_by_side: List[Optional[int]] = [None, None]

    for index, call in enumerate(calls):
        seat = Seat((dealer.value + index) % 4)
        side = _side(seat)
        hcp, shape = metrics[seat]
        max_suit = max(shape)
        min_suit = min(shape)
        balanced = min_suit >= 2 and max_suit <= 5
        semi_balanced = min_suit >= 2 and max_suit <= 6

        if call.type == CallType.BID and call.strain is not None:
            level = int(call.level)
            denom = int(call.strain)
            prev_bids = bids_by_seat[seat]
            is_opening = highest is None
            is_overcall = bool(
                highest is not None
                and _side(highest[0]) != side
                and not prev_bids
            )
            is_rebid_own = (
                denom < 4
                and any(int(b.strain) == denom for b in prev_bids
                        if b.strain is not None)
            )
            is_partner_raise = (
                denom < 4
                and not is_rebid_own
                and partner_suit_by_side[side] == denom
            )

            if is_opening:
                if level == 1 and denom == 4:          # 1NT: 15-17 bal
                    log_l -= (hcp - 16) ** 2 / 3.5
                    if not balanced:
                        log_l -= 1.2 if semi_balanced else 2.6
                elif level == 2 and denom == 4:        # 2NT: 20-21 bal
                    log_l -= (hcp - 20.5) ** 2 / 3.0
                    if not balanced:
                        log_l -= 1.0 if semi_balanced else 2.2
                elif level == 2 and denom == 0:        # strong 2C
                    if hcp < 20:
                        log_l -= (20 - hcp) * 0.7
                elif level == 1 and denom in (2, 3):   # 1H / 1S
                    if hcp < 11:
                        log_l -= (11 - hcp) * 0.65
                    elif hcp > 21:
                        log_l -= (hcp - 21) * 0.5
                    if shape[denom] <= 3:
                        log_l -= 2.8
                    elif shape[denom] == 4:
                        log_l -= 1.3
                elif level == 1 and denom in (0, 1):   # 1C / 1D
                    if hcp < 11:
                        log_l -= (11 - hcp) * 0.6
                    elif hcp > 21:
                        log_l -= (hcp - 21) * 0.45
                    if shape[denom] < 3:
                        log_l -= 2.0
                elif level == 2 and 1 <= denom <= 3:   # weak two
                    if hcp < 5:
                        log_l -= (5 - hcp) * 0.5
                    elif hcp > 11:
                        log_l -= (hcp - 11) * 0.55
                    if shape[denom] <= 4:
                        log_l -= 2.8
                    elif shape[denom] == 5:
                        log_l -= 1.1
                elif level >= 3 and denom < 4:         # preempt
                    want_len = 7 if level >= 4 else 6
                    if shape[denom] < want_len:
                        log_l -= (want_len - shape[denom]) * 1.4
                    if hcp > 12:
                        log_l -= (hcp - 12) * 0.45

            elif is_rebid_own:
                # A rebid of one's own suit promises length.
                prev_own = next(b for b in prev_bids
                                if b.strain is not None and int(b.strain) == denom)
                is_jump = level >= int(prev_own.level) + 2
                if shape[denom] <= 4:
                    log_l -= 3.2
                elif shape[denom] == 5:
                    log_l -= 1.5
                else:
                    log_l += 0.45
                if is_jump:
                    if hcp < 15:
                        log_l -= (15 - hcp) * 0.55
                    if shape[denom] >= 7:
                        log_l += 0.35

            elif is_overcall:
                is_michaels = bool(
                    highest is not None
                    and highest[1] == 1
                    and denom < 4
                    and denom == highest[2]
                    and level == 2
                )
                is_unusual_2nt = bool(
                    highest is not None
                    and highest[1] == 1
                    and highest[2] < 4
                    and level == 2
                    and denom == 4
                )
                if is_michaels:
                    if denom <= 1:
                        if shape[2] < 5:
                            log_l -= (5 - shape[2]) * 1.6
                        if shape[3] < 5:
                            log_l -= (5 - shape[3]) * 1.6
                        if shape[denom] >= 3:
                            log_l -= (shape[denom] - 2) * 1.2
                    elif denom == 2:
                        if shape[3] < 5:
                            log_l -= (5 - shape[3]) * 1.6
                        best_minor = max(shape[0], shape[1])
                        if best_minor < 5:
                            log_l -= (5 - best_minor) * 1.4
                        if shape[2] >= 3:
                            log_l -= (shape[2] - 2) * 1.2
                    else:
                        if shape[2] < 5:
                            log_l -= (5 - shape[2]) * 1.6
                        best_minor = max(shape[0], shape[1])
                        if best_minor < 5:
                            log_l -= (5 - best_minor) * 1.4
                        if shape[3] >= 3:
                            log_l -= (shape[3] - 2) * 1.2
                elif is_unusual_2nt:
                    if highest is not None and highest[2] >= 2:
                        u1, u2 = 0, 1
                    elif highest is not None and highest[2] == 1:
                        u1, u2 = 0, 2
                    else:
                        u1, u2 = 1, 2
                    if shape[u1] < 5:
                        log_l -= (5 - shape[u1]) * 1.5
                    if shape[u2] < 5:
                        log_l -= (5 - shape[u2]) * 1.5
                elif denom == 4 and level == 1:
                    log_l -= (hcp - 16.5) ** 2 / 4.0
                    if not semi_balanced:
                        log_l -= 1.6
                elif denom < 4:
                    min_hcp = 8 if level == 1 else 10
                    if hcp < min_hcp:
                        log_l -= (min_hcp - hcp) * 0.45
                    if shape[denom] <= 3:
                        log_l -= 2.4
                    elif shape[denom] == 4:
                        log_l -= 1.0

            else:
                partner_opened_nt = bool(
                    highest is not None
                    and _side(highest[0]) == side
                    and highest[2] == 4
                    and highest[1] in (1, 2)
                )
                is_stayman = bool(
                    partner_opened_nt and denom == 0
                    and level == (highest[1] + 1 if highest else 0)
                )
                is_transfer = bool(
                    partner_opened_nt and highest is not None
                    and highest[1] == 1 and level == 2 and denom in (1, 2)
                )
                is_stayman_reply = bool(
                    len(prev_bids) == 1
                    and prev_bids[0].strain is not None
                    and int(prev_bids[0].strain) == 4
                    and int(prev_bids[0].level) == 1
                    and highest is not None
                    and _side(highest[0]) == side
                    and highest[1] == 2
                    and highest[2] == 0
                    and level == 2
                    and 1 <= denom <= 3
                )
                is_artificial_ask = bool(
                    (level == 4 and denom == 0 and highest is not None
                     and _side(highest[0]) == side and highest[2] == 4)
                    or (level == 4 and denom == 4 and highest is not None
                        and _side(highest[0]) == side)
                )
                if is_stayman:
                    need = 8 if highest is not None and highest[1] == 1 else 4
                    if hcp < need:
                        log_l -= (need - hcp) * 0.45
                    if max(shape[2], shape[3]) < 4:
                        log_l -= 1.8
                elif is_stayman_reply:
                    if denom == 1:
                        if shape[2] >= 4:
                            log_l -= 2.4
                        if shape[3] >= 4:
                            log_l -= 2.4
                    elif shape[denom] < 4:
                        log_l -= 2.5
                elif is_transfer:
                    target_suit = denom + 1
                    if shape[target_suit] < 5:
                        log_l -= (5 - shape[target_suit]) * 1.6
                elif is_artificial_ask:
                    if hcp < 14:
                        log_l -= (14 - hcp) * 0.55
                elif is_partner_raise:
                    min_support = 3 if not prev_bids else 2
                    if shape[denom] < min_support:
                        log_l -= (min_support - shape[denom]) * 1.2
                    if level >= 6:
                        min_hcp = 13
                    elif level >= 4:
                        min_hcp = 8
                    elif level == 3:
                        min_hcp = 9
                    else:
                        min_hcp = 6
                    if hcp < min_hcp:
                        log_l -= (min_hcp - hcp) * 0.4
                elif denom < 4:
                    min_len = 4
                    if level == 1:
                        min_len = 4
                    elif level == 2 and denom == 2:
                        min_len = 5
                    if shape[denom] < min_len:
                        log_l -= (min_len - shape[denom]) * 1.1
                    if level >= 6:
                        min_hcp = 14
                    elif level == 1:
                        min_hcp = 6
                    else:
                        min_hcp = 10
                    if hcp < min_hcp:
                        log_l -= (min_hcp - hcp) * 0.35
                else:
                    if level == 1:
                        is_opener_rebid = (
                            len(prev_bids) == 1 and int(prev_bids[0].level) == 1
                        )
                        expected = 13 if is_opener_rebid else 8.5
                        slope = 0.45 if is_opener_rebid else 0.3
                        log_l -= abs(hcp - expected) * slope
                    elif level == 2:
                        is_opener_jump = (
                            len(prev_bids) == 1 and int(prev_bids[0].level) == 1
                        )
                        expected = 18.5 if is_opener_jump else 11.5
                        log_l -= abs(hcp - expected) * 0.35
                    elif level == 3:
                        if hcp < 10:
                            log_l -= (10 - hcp) * 0.45
                    elif level == 4:
                        if hcp < 15:
                            log_l -= (15 - hcp) * 0.55
                    elif level == 6:
                        if hcp < 16:
                            log_l -= (16 - hcp) * 0.65
                    elif level >= 7:
                        if hcp < 18:
                            log_l -= (18 - hcp) * 0.7
                    if min_suit == 0:
                        log_l -= 1.2

            bids_by_seat[seat].append(call)
            if denom < 4 and partner_suit_by_side[side] is None:
                partner_suit_by_side[side] = denom
            highest = (seat, level, denom)
            passes = 0

        elif call.type == CallType.PASS:
            passes += 1
            if highest is None:
                if hcp >= 13:
                    log_l -= (hcp - 11.5) * 0.7
            elif not bids_by_seat[seat]:
                if _side(highest[0]) != side:
                    trap_pass = (
                        highest[1] == 1 and highest[2] < 4
                        and shape[highest[2]] >= 4
                    )
                    pass_hcp_cap = 16 if trap_pass else 13
                    if hcp >= pass_hcp_cap:
                        log_l -= (hcp - (pass_hcp_cap - 1)) * 0.45
                else:
                    cap = 7 + highest[1] * 2
                    if hcp > cap:
                        log_l -= (hcp - cap) * 0.35

        elif call.type == CallType.DOUBLE:
            is_one_level_tko = bool(
                highest is not None
                and highest[2] < 4
                and highest[1] == 1
                and not bids_by_seat[seat]
            )
            if is_one_level_tko:
                if hcp < 12:
                    log_l -= (12 - hcp) * 0.8
                if highest is not None and shape[highest[2]] >= 4:
                    log_l -= 1.4
                elif highest is not None and shape[highest[2]] == 3:
                    log_l -= 0.4
            else:
                if hcp < 11:
                    log_l -= (11 - hcp) * 0.55
                if (highest is not None and highest[2] < 4
                        and highest[1] <= 2 and shape[highest[2]] >= 4):
                    log_l -= 0.9
            passes = 0

        elif call.type == CallType.REDOUBLE:
            if hcp < 10:
                log_l -= (10 - hcp) * 0.5
            passes = 0

        if (highest is None and passes >= 4) or (highest is not None and passes >= 3):
            break

    # Combined partnership strength prior for the final contract.
    if highest is not None:
        decl_side = _side(highest[0])
        partner_a = Seat(decl_side)
        partner_b = Seat(decl_side + 2)
        side_bids = (len(bids_by_seat[partner_a])
                     + len(bids_by_seat[partner_b]))
        is_pure_preempt = (
            side_bids == 1 and highest[1] >= 3 and highest[2] < 4
        )
        combined_hcp = metrics[partner_a][0] + metrics[partner_b][0]
        if highest[2] == 4:
            if highest[1] >= 7 and combined_hcp < 36:
                log_l -= (36 - combined_hcp) * 0.85
            elif highest[1] == 6 and combined_hcp < 32:
                log_l -= (32 - combined_hcp) * 0.85
            elif highest[1] == 3 and combined_hcp < 24:
                log_l -= (24 - combined_hcp) * 0.55
            elif highest[1] == 2 and combined_hcp < 21:
                log_l -= (21 - combined_hcp) * 0.35
        elif not is_pure_preempt:
            if highest[1] >= 7 and combined_hcp < 33:
                log_l -= (33 - combined_hcp) * 0.75
            elif highest[1] == 6 and combined_hcp < 29:
                log_l -= (29 - combined_hcp) * 0.65
            elif highest[1] == 5 and combined_hcp < 24:
                log_l -= (24 - combined_hcp) * 0.4
            elif highest[1] == 4 and combined_hcp < 22:
                log_l -= (22 - combined_hcp) * 0.4
    return log_l


# --------------------------------------------------------------------------- #
# Play likelihood (port of playLogLikelihood)
# --------------------------------------------------------------------------- #

def play_log_likelihood(world: Dict[Seat, List[Card]], strain: Strain,
                        played: Sequence[Tuple[Seat, Card]]) -> float:
    """Heuristic log-likelihood of the opening lead / carding shown so far."""
    if not played:
        return 0.0
    log_l = 0.0
    # ``played`` is the complete history, including the current trick, so the
    # opening lead is always its first card.
    leader, lead_card = played[0]
    suit = lead_card.suit
    rank = int(lead_card.rank.value)
    suit_ranks = [int(c.rank.value) for c in world[leader] if c.suit == suit]

    def has(target: int) -> bool:
        return target in suit_ranks

    if strain != Strain.NT:
        if suit == Suit(strain.value):
            return 0.0
        if rank == 14:                       # Ace lead
            if has(13) or len(suit_ranks) == 1:
                log_l += 0.8
            else:
                log_l -= 0.7
        elif rank == 13:                     # King lead
            if has(12) or has(14):
                log_l += 1.0
            else:
                log_l -= 1.2
        elif rank == 12:                     # Queen lead
            if has(13):
                log_l -= 1.8
            if has(11):
                log_l += 0.8
        elif rank <= 9:                      # low lead
            if has(14):
                log_l -= 1.4
            if has(13) and has(12):
                log_l -= 1.5
            if len(suit_ranks) == 1:
                log_l += 0.95
            elif len(suit_ranks) == 2 and all(r <= rank for r in suit_ranks):
                log_l += 0.4
        return log_l

    # Notrump opening-lead inference.
    if rank == 12:                           # Queen
        if has(13):
            log_l -= 2.4
        if has(11):
            log_l += 0.9
        else:
            log_l -= 0.8
        if has(14) and not has(11):
            log_l -= 1.4
    elif rank == 11:                         # Jack
        if has(12):
            log_l -= 2.2
        if has(10):
            log_l += 0.7
    elif rank == 13:                         # King
        if has(12):
            log_l += 1.0
        elif has(14):
            log_l += 0.7
        else:
            log_l -= 1.2
    elif rank == 14:                         # Ace
        if has(13):
            log_l += 1.0
        elif len(suit_ranks) < 5:
            log_l -= 0.8

    # Trick-2 same-suit honor continuation (e.g. Q then J denies the ace).
    # It is the lead of the second trick, whether that trick is complete
    # (``played[4]``) or still in progress.
    second_lead: Optional[Tuple[Seat, Card]] = None
    if len(played) >= 8:
        second_lead = played[4]
    elif len(played) >= 5:
        partial = len(played) % 4
        if partial:
            second_lead = played[len(played) - partial]
    if second_lead is not None:
        lead2_seat, lead2_card = second_lead
        if lead2_seat == leader and lead2_card.suit == suit:
            rank2 = int(lead2_card.rank.value)
            if rank == 12 and rank2 == 11:
                if has(14):
                    log_l -= 3.2
                if has(10):
                    log_l += 1.0
                if len(suit_ranks) >= 4:
                    log_l += 0.8
                else:
                    log_l -= 1.0
            elif rank == 13 and rank2 == 12:
                if has(14) and not has(11):
                    log_l -= 1.4
                if has(11):
                    log_l += 0.8
                if len(suit_ranks) >= 4:
                    log_l += 0.6
    return log_l


# --------------------------------------------------------------------------- #
# World sampling
# --------------------------------------------------------------------------- #

def sample_worlds(ctx: PlayContext, num_worlds: int = 12,
                  seed: int = 2024,
                  rng: Optional[random.Random] = None
                  ) -> List[Tuple[Dict[Seat, List[Card]], float]]:
    """Complete the hidden hands and weight them by auction+play likelihood.

    Returns ``[(world, weight), ...]`` with the best-explaining world at
    weight 1.0.  Known hands are preserved exactly; every hidden seat gets a
    full 13-card original hand (played cards included).
    """
    rng = rng or random.Random(seed)
    played_by_seat = _played_by_seat(ctx.played)
    known = {seat: list(cards) for seat, cards in ctx.known_hands.items()}
    for seat, cards in known.items():
        if len(cards) != 13:
            raise ValueError(
                "known hand for %s has %d cards, expected 13"
                % (seat.name, len(cards))
            )
    hidden = [seat for seat in Seat if seat not in known]
    known_cards = {card for cards in known.values() for card in cards}
    hidden_played = {
        card for seat in hidden for card in played_by_seat[seat]
    }
    unseen = [card for card in _ALL_CARDS
              if card not in known_cards and card not in hidden_played]
    need = {seat: 13 - len(played_by_seat[seat]) for seat in hidden}
    if sum(need.values()) != len(unseen):
        raise ValueError(
            "inconsistent position: %d unseen cards for %d hidden slots"
            % (len(unseen), sum(need.values()))
        )

    worlds: List[Tuple[Dict[Seat, List[Card]], float]] = []
    for _ in range(max(1, num_worlds)):
        pool = list(unseen)
        rng.shuffle(pool)
        world: Dict[Seat, List[Card]] = {seat: list(cards)
                                         for seat, cards in known.items()}
        offset = 0
        for seat in hidden:
            take = need[seat]
            world[seat] = list(played_by_seat[seat]) + pool[offset:offset + take]
            offset += take
        log_l = (auction_log_likelihood(world, ctx.calls, ctx.dealer)
                 + play_log_likelihood(world, ctx.strain, ctx.played))
        worlds.append((world, log_l))

    best = max((score for _, score in worlds), default=0.0)
    # bridge uses a 0.7 slope / -8 floor on the random-sampling path (0.45 /
    # -6 only for exact enumeration, which this sampler does not do).
    scale = 0.7 if ctx.calls else 0.45
    floor = -8.0 if ctx.calls else -6.0
    return [
        (world, math.exp(max(floor, min(0.0, (score - best) * scale))))
        for world, score in worlds
    ]


# --------------------------------------------------------------------------- #
# Candidate evaluation
# --------------------------------------------------------------------------- #

def _world_remaining(world: Dict[Seat, List[Card]],
                     played_by_seat: Dict[Seat, List[Card]]
                     ) -> Dict[Seat, List[Card]]:
    return {
        seat: [card for card in world[seat]
               if card not in set(played_by_seat[seat])]
        for seat in Seat
    }


def evaluate(ctx: PlayContext,
             candidates: Sequence[Card],
             worlds: Sequence[Tuple[Dict[Seat, List[Card]], float]]
             ) -> Optional[PlaySearchResult]:
    """Weighted candidate evaluation using one DDS solve per world."""
    if not candidates:
        return None
    trump = DDSolver.strain_to_dds_index(ctx.strain)
    played_by_seat = _played_by_seat(ctx.played)
    completed = completed_tricks(ctx.played, ctx.strain, ctx.declarer)
    past = (ctx.past_declarer_tricks
            if ctx.past_declarer_tricks is not None
            else completed)
    # DDS wants the *leader* of the current trick in ``first``, but its
    # returned score is the maximum tricks for the side of the hand to play
    # (the actor).  Remaining tricks include the current trick, i.e. every
    # trick not already completed.
    total_remaining = 13 - completed
    leader = ctx.trick[0][0] if ctx.trick else ctx.to_play
    actor_is_declarer = _same_side(ctx.to_play, ctx.declarer)
    is_vul = Vulnerability.is_vulnerable(ctx.vuln, ctx.declarer)
    candidate_set = set(candidates)

    totals: Dict[Card, Dict[str, float]] = {
        card: {"weight": 0.0, "score": 0.0, "tricks": 0.0, "make": 0.0}
        for card in candidates
    }

    for world, weight in worlds:
        remaining = _world_remaining(world, played_by_seat)
        scores = DDSolver.solve_board_cards(
            remaining, trump, int(leader.value), ctx.trick
        )
        if not scores:
            continue
        for dds_suit, rank, actor_side_tricks in scores:
            card = Card(Suit(3 - int(dds_suit)), Rank(int(rank)))
            if card not in candidate_set:
                continue
            declarer_future = (
                actor_side_tricks if actor_is_declarer
                else total_remaining - actor_side_tricks
            )
            declarer_total = past + declarer_future
            contract_score = calculate_contract_score(
                level=ctx.level, strain=ctx.strain, doubled=ctx.doubled,
                is_vulnerable=is_vul, tricks_taken=declarer_total,
            )
            actor_score = contract_score if actor_is_declarer else -contract_score
            bucket = totals[card]
            bucket["weight"] += weight
            bucket["score"] += actor_score * weight
            bucket["tricks"] += declarer_total * weight
            bucket["make"] += (1.0 if declarer_total >= ctx.level + 6 else 0.0) * weight

    evaluated = {
        card: {
            "expected_score": values["score"] / values["weight"],
            "make_probability": values["make"] / values["weight"],
            "expected_declarer_tricks": values["tricks"] / values["weight"],
            "weight": values["weight"],
        }
        for card, values in totals.items()
        if values["weight"] > 0.0
    }
    if not evaluated:
        return None

    tie_sign = 1.0 if actor_is_declarer else -1.0
    best = max(
        evaluated.items(),
        key=lambda item: (
            item[1]["expected_score"],
            tie_sign * item[1]["make_probability"],
            tie_sign * item[1]["expected_declarer_tricks"],
        ),
    )
    return PlaySearchResult(
        card=best[0],
        expected_score=best[1]["expected_score"],
        make_probability=best[1]["make_probability"],
        expected_declarer_tricks=best[1]["expected_declarer_tricks"],
        per_card=evaluated,
        num_worlds=len(worlds),
    )


def choose_card(ctx: PlayContext, num_worlds: int = 12,
                seed: int = 2024) -> Optional[PlaySearchResult]:
    """Pick the legal card with the best likelihood-weighted duplicate score."""
    candidates = legal_cards_to_play(ctx)
    if not candidates:
        return None
    worlds = sample_worlds(ctx, num_worlds=num_worlds, seed=seed)
    return evaluate(ctx, candidates, worlds)


def choose_lead(ctx: PlayContext, num_worlds: int = 12,
                seed: int = 2024) -> Optional[PlaySearchResult]:
    """Opening lead (``ctx.trick`` must be empty)."""
    if ctx.trick:
        raise ValueError("choose_lead requires an empty trick")
    return choose_card(ctx, num_worlds=num_worlds, seed=seed)
