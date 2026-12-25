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
import itertools
import math
import random
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from bid.belief_state import AuctionBeliefState
from bid.dds import DDSolver
from bid.models import Call, CallType, Card, Hand, Rank, Seat, Strain, Suit
from bid.sampling import Deal
from bid.scoring import Vulnerability, calculate_contract_score
from bid.sds import PlayPosition, PlaySearcher, SearchConfig, trick_winner
from bid.suitc import SuitCSolver

__all__ = [
    "PlayContext",
    "PlaySearchResult",
    "assign_seats",
    "auction_log_likelihood",
    "belief_state_log_likelihood",
    "choose_card",
    "choose_lead",
    "completed_tricks",
    "effective_play_worlds",
    "hand_metrics",
    "infer_shown_voids",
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
    side_transfer_suit: List[Optional[int]] = [None, None]
    side_two_suiter_suits: List[Optional[Tuple[int, int]]] = [None, None]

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
                        side_two_suiter_suits[side] = (2, 3)
                        if shape[2] < 5:
                            log_l -= (5 - shape[2]) * 1.6
                        if shape[3] < 5:
                            log_l -= (5 - shape[3]) * 1.6
                        if shape[denom] >= 3:
                            log_l -= (shape[denom] - 2) * 1.2
                    elif denom == 2:
                        side_two_suiter_suits[side] = (3, -1)
                        if shape[3] < 5:
                            log_l -= (5 - shape[3]) * 1.6
                        best_minor = max(shape[0], shape[1])
                        if best_minor < 5:
                            log_l -= (5 - best_minor) * 1.4
                        if shape[2] >= 3:
                            log_l -= (shape[2] - 2) * 1.2
                    else:
                        side_two_suiter_suits[side] = (2, -1)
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
                    side_two_suiter_suits[side] = (u1, u2)
                    if shape[u1] < 5:
                        log_l -= (5 - shape[u1]) * 1.5
                    if shape[u2] < 5:
                        log_l -= (5 - shape[u2]) * 1.5
                elif denom == 4 and level == 1:
                    is_balancing_1nt = passes == 2
                    center_hcp = 12.5 if is_balancing_1nt else 16.5
                    log_l -= (hcp - center_hcp) ** 2 / (4.5 if is_balancing_1nt else 4.0)
                    if not semi_balanced:
                        log_l -= 1.6
                    if highest is not None and highest[2] < 4:
                        opp_ranks = [int(c.rank.value) for c in world[seat]
                                     if c.suit == Suit(highest[2])]
                        n = len(opp_ranks)
                        has_stop = (
                            14 in opp_ranks
                            or (13 in opp_ranks and n >= 2)
                            or (12 in opp_ranks and n >= 3)
                            or (11 in opp_ranks and n >= 4)
                        )
                        if not has_stop:
                            log_l -= 1.4
                elif denom == 4 and level >= 2:
                    # Natural 2NT/3NT overcall (e.g. 3NT over a weak two).
                    if level == 2:
                        log_l -= (hcp - 19.5) ** 2 / 4.5
                        if not semi_balanced:
                            log_l -= 1.4
                    else:
                        if hcp < 16:
                            log_l -= (16 - hcp) * 0.7
                        elif hcp > 22:
                            log_l -= (hcp - 22) * 0.45
                    if highest is not None and highest[2] < 4:
                        opp_ranks = [int(c.rank.value) for c in world[seat]
                                     if c.suit == Suit(highest[2])]
                        n = len(opp_ranks)
                        has_a = 14 in opp_ranks
                        has_k = 13 in opp_ranks
                        has_q = 12 in opp_ranks
                        has_j = 11 in opp_ranks
                        basic_stop = (
                            has_a
                            or (has_k and n >= 2)
                            or (has_q and n >= 3)
                            or (has_j and n >= 4)
                        )
                        solid_stop = (
                            (has_a and (has_k or has_q
                                       or (has_j and n >= 3)))
                            or (has_k and has_q and n >= 2)
                            or (has_k and has_j and n >= 3)
                        )
                        if not basic_stop:
                            log_l -= 3.2 if level >= 3 else 2.2
                        elif level >= 3:
                            if solid_stop:
                                log_l += 0.7
                            elif not has_a and n <= 2:
                                log_l -= 1.2
                elif denom < 4:
                    min_legal_level = (
                        (highest[1] if denom > highest[2] else highest[1] + 1)
                        if highest is not None else 1
                    )
                    jump_levels = level - min_legal_level
                    if jump_levels >= 1:
                        # Weak / preemptive jump overcall.
                        expected_len = 8 if level >= 4 else (
                            7 if level == 3 else 6)
                        if shape[denom] < expected_len:
                            log_l -= (expected_len - shape[denom]) * 1.4
                        else:
                            log_l += 0.6
                        if hcp > 11:
                            log_l -= (hcp - 11) * 0.65
                        elif hcp < 3:
                            log_l -= (3 - hcp) * 0.3
                    else:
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
                is_texas_transfer = bool(
                    partner_opened_nt and level == 4 and denom in (1, 2)
                )
                is_transfer = bool(
                    (
                        partner_opened_nt
                        and highest is not None
                        and (
                            (highest[1] == 1 and level == 2)
                            or (highest[1] == 2 and level == 3)
                        )
                        and denom in (1, 2)
                    )
                    or is_texas_transfer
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
                is_texas_completion = bool(
                    len(prev_bids) == 1
                    and prev_bids[0].strain is not None
                    and int(prev_bids[0].strain) == 4
                    and int(prev_bids[0].level) in (1, 2)
                    and side_transfer_suit[side] is not None
                    and denom == side_transfer_suit[side]
                    and level == 4
                    and highest is not None
                    and _side(highest[0]) == side
                    and highest[1] == 4
                    and highest[2] == denom - 1
                )
                is_transfer_super_accept = bool(
                    len(prev_bids) == 1
                    and prev_bids[0].strain is not None
                    and int(prev_bids[0].strain) == 4
                    and int(prev_bids[0].level) == 1
                    and side_transfer_suit[side] is not None
                    and denom == side_transfer_suit[side]
                    and level == 3
                )
                is_transfer_completion = bool(
                    (
                        len(prev_bids) == 1
                        and prev_bids[0].strain is not None
                        and int(prev_bids[0].strain) == 4
                        and int(prev_bids[0].level) in (1, 2)
                        and side_transfer_suit[side] is not None
                        and denom == side_transfer_suit[side]
                        and level == int(prev_bids[0].level) + 1
                    )
                    or is_texas_completion
                )
                is_artificial_ask = bool(
                    (level == 4 and denom == 0 and highest is not None
                     and _side(highest[0]) == side and highest[2] == 4)
                    or (level == 4 and denom == 4 and highest is not None
                        and _side(highest[0]) == side)
                )
                two_suiter = side_two_suiter_suits[side]
                is_two_suiter_advance = bool(
                    not prev_bids
                    and two_suiter is not None
                    and denom < 4
                    and (denom in two_suiter or (two_suiter[1] == -1 and denom <= 1))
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
                    min_xfer_len = 6 if is_texas_transfer else 5
                    if shape[target_suit] < min_xfer_len:
                        log_l -= (min_xfer_len - shape[target_suit]) * 1.6
                    if is_texas_transfer and hcp < 7:
                        log_l -= (7 - hcp) * 0.35
                    side_transfer_suit[side] = target_suit
                    if partner_suit_by_side[side] is None:
                        partner_suit_by_side[side] = target_suit
                elif is_transfer_super_accept:
                    if shape[denom] < 4:
                        log_l -= (4 - shape[denom]) * 2.2
                    else:
                        log_l += 0.35
                    side_transfer_suit[side] = None
                elif is_transfer_completion:
                    if not is_texas_completion and shape[denom] >= 4:
                        log_l -= 0.7
                    side_transfer_suit[side] = None
                elif is_artificial_ask:
                    if hcp < 14:
                        log_l -= (14 - hcp) * 0.55
                elif is_two_suiter_advance and two_suiter is not None:
                    s0, s1 = two_suiter
                    min_pref_level = (
                        highest[1]
                        if (highest is not None and denom > highest[2])
                        else ((highest[1] if highest is not None else 2) + 1)
                    )
                    if level == min_pref_level:
                        if hcp > 10:
                            log_l -= (hcp - 10) * 0.45
                        if shape[denom] < 2:
                            log_l -= (2 - shape[denom]) * 1.1
                        if s0 >= 0 and s1 >= 0 and denom in (s0, s1):
                            other_suit = s1 if denom == s0 else s0
                            if shape[denom] < shape[other_suit]:
                                log_l -= (shape[other_suit] - shape[denom]) * 1.4
                            if denom == s1 and shape[s1] == shape[s0]:
                                log_l -= 0.8
                    else:
                        if shape[denom] < 3:
                            log_l -= (3 - shape[denom]) * 1.5
                        min_jump_hcp = 10 if level >= 4 else 8
                        if hcp < min_jump_hcp:
                            log_l -= (min_jump_hcp - hcp) * 0.45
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


def belief_state_log_likelihood(
    world: Dict[Seat, List[Card]],
    constraints: Dict[Seat, Dict[str, Any]],
    hidden_seats: Optional[Iterable[Seat]] = None,
) -> float:
    """Log-likelihood adjustment from ``AuctionBeliefState.to_seat_constraints``.

    Scores each hidden seat's sampled hand against inferred HCP intervals and
    min/max suit-length bounds across natural, artificial, transfer, Stayman,
    and competitive bidding sequences.
    """
    log_l = 0.0
    seats = list(hidden_seats) if hidden_seats is not None else list(Seat)
    for seat in seats:
        sc = constraints.get(seat)
        if not sc:
            continue
        hcp, shape = hand_metrics(world[seat])
        lo_h = int(sc.get("hcp_lo", 0))
        hi_h = int(sc.get("hcp_hi", 37))
        if hcp < lo_h:
            log_l -= (lo_h - hcp) * 0.75
        elif hcp > hi_h:
            log_l -= (hcp - hi_h) * 0.75
        min_len = sc.get("min_len", {})
        max_len = sc.get("max_len", {})
        for su_i in range(4):
            lo_l = int(min_len.get(su_i, 0))
            hi_l = int(max_len.get(su_i, 13))
            if shape[su_i] < lo_l:
                log_l -= (lo_l - shape[su_i]) * 1.5
            elif shape[su_i] > hi_l:
                log_l -= (shape[su_i] - hi_l) * 1.5
    return log_l


# --------------------------------------------------------------------------- #
# Play likelihood (port of playLogLikelihood)
# --------------------------------------------------------------------------- #

def play_log_likelihood(world: Dict[Seat, List[Card]], strain: Strain,
                        played: Sequence[Tuple[Seat, Card]], *,
                        declarer: Optional[Seat] = None,
                        calls: Optional[Sequence[Call]] = None,
                        dealer: Seat = Seat.NORTH,
                        visible: Optional[Iterable[Seat]] = None,
                        actor: Optional[Seat] = None) -> float:
    """Heuristic log-likelihood of the opening lead / carding shown so far.

    ``played`` is the complete history, including the current trick.  The
    optional context (declarer, auction, visible hands, actor) enables the
    inference blocks that need to know who is hidden.
    """
    if not played:
        return 0.0
    log_l = 0.0
    # The opening lead is always the first card of the history.
    leader, lead_card = played[0]
    suit = lead_card.suit
    rank = int(lead_card.rank.value)
    suit_ranks = [int(c.rank.value) for c in world[leader] if c.suit == suit]

    def has(target: int) -> bool:
        return target in suit_ranks

    trump = int(strain.value)
    is_nt = strain == Strain.NT
    decl_side = _side(declarer) if declarer is not None else None
    dummy_seat = (Seat((declarer.value + 2) % 4)
                  if declarer is not None else None)
    auction = list(calls or [])

    def call_seat(index: int) -> Seat:
        return Seat((dealer.value + index) % 4)

    if not is_nt:
        # Suit-contract opening-lead inference (non-trump side-suit leads).
        if int(suit.value) != trump:
            if rank == 14:                   # Ace lead
                if has(13) or len(suit_ranks) == 1:
                    log_l += 0.8
                else:
                    log_l -= 0.7
            elif rank == 13:                 # King lead
                if has(12) or has(14):
                    log_l += 1.0
                elif len(suit_ranks) == 1:
                    log_l += 1.5
                elif len(suit_ranks) == 2:
                    log_l += 0.5
                else:
                    log_l -= 1.2
            elif rank == 12:                 # Queen lead
                if has(13):
                    log_l -= 1.8
                if has(11):
                    log_l += 0.8
            elif rank <= 9:                  # low lead
                if has(14):
                    log_l -= 1.4
                if has(13) and has(12):
                    log_l -= 1.5
                if len(suit_ranks) == 1:
                    log_l += 0.95
                elif (len(suit_ranks) == 2
                      and all(r <= rank for r in suit_ranks)):
                    log_l += 0.4
    else:
        # Notrump opening honor-lead inference.
        if rank == 12:                       # Queen
            if has(13):
                log_l -= 2.4
            if has(11):
                log_l += 0.9
            else:
                log_l -= 0.8
            if has(14) and not has(11):
                log_l -= 1.4
        elif rank == 11:                     # Jack
            if has(12):
                log_l -= 2.2
            if has(10):
                log_l += 0.7
        elif rank == 13:                     # King
            if has(12):
                log_l += 1.0
            elif has(14):
                log_l += 0.7
            else:
                log_l -= 1.2
        elif rank == 14:                     # Ace
            if has(13):
                log_l += 1.0
            elif len(suit_ranks) < 5:
                log_l -= 0.8
        if rank in (11, 12, 13):
            # Honour leads are usually from length in notrump: K from KQ98642
            # is the normal lead, K from KQ doubleton is a last resort.  The
            # honour tests above only look at *which* honours are held, so
            # without this the sampler is free to keep the leader short in the
            # suit he just led, and the play side cannot see the long suit
            # sitting behind it (the 90213 3NT: a heart returned into a
            # seven-card suit at trick two).
            if len(suit_ranks) >= 5:
                log_l += 0.6
            elif len(suit_ranks) == 4:
                log_l += 0.3
            elif len(suit_ranks) <= 2:
                log_l -= 0.8
        elif rank <= 9:                      # low lead
            decl_bid_led_suit = any(
                call.type == CallType.BID and call.strain is not None
                and decl_side is not None
                and _side(call_seat(i)) == decl_side
                and int(call.strain) == int(suit.value)
                and int(call.level) <= 3
                for i, call in enumerate(auction)
            )
            higher_count = sum(1 for r in suit_ranks if r > rank)
            top_honors = sum(1 for r in suit_ranks if r >= 11)
            major_honor = has(14) or has(13) or has(12)
            fourth_best = (rank <= 7 and not decl_bid_led_suit
                           or higher_count == 3)
            if fourth_best and higher_count >= 2:
                if len(suit_ranks) >= 4:
                    log_l += 0.85
                    if len(suit_ranks) >= 5:
                        log_l += 0.3
                if higher_count == 3:
                    log_l += 0.65
                elif higher_count >= 5:
                    log_l -= 0.7
                if major_honor:
                    log_l += 0.7
                elif top_honors >= 1:
                    log_l += 0.25
                else:
                    log_l -= 0.55
            elif rank >= 8 and higher_count <= 1:
                # Passive / top-of-nothing / MUD lead (e.g. 8 from 982).
                if len(suit_ranks) <= 3:
                    log_l += 0.45
                elif len(suit_ranks) >= 5:
                    log_l -= 0.75
                if major_honor:
                    log_l -= 0.75
            elif rank <= 7 and not decl_bid_led_suit:
                if len(suit_ranks) <= 2:
                    log_l -= 0.9

        # Unled partner-suit inference against NT.
        partner = Seat((leader.value + 2) % 4)
        partner_natural_suit: Optional[int] = None
        leader_opened_nt = False
        for i, call in enumerate(auction):
            if call.type != CallType.BID or call.strain is None:
                continue
            seat = call_seat(i)
            if (seat == leader and int(call.strain) == 4
                    and int(call.level) <= 2):
                leader_opened_nt = True
            if (seat == partner and int(call.strain) < 4
                    and int(call.level) <= 3):
                is_artificial_2c = (
                    int(call.level) == 2 and int(call.strain) == 0)
                if not leader_opened_nt and not is_artificial_2c:
                    partner_natural_suit = int(call.strain)
                    break
        if (partner_natural_suit is not None
                and partner_natural_suit != int(suit.value)):
            partner_ranks = [
                int(c.rank.value) for c in world[leader]
                if int(c.suit.value) == partner_natural_suit
            ]
            if len(partner_ranks) >= 3:
                log_l -= 1.8
            elif len(partner_ranks) == 2:
                honor = any(r >= 11 for r in partner_ranks)
                log_l -= 1.6 if honor else 0.7
            else:
                log_l += 0.6

        # Trick-2 same-suit honor continuation (e.g. Q then J denies the ace).
        tricks = [list(played[i:i + 4])
                  for i in range(0, len(played), 4)]
        if len(tricks) >= 2 and tricks[1]:
            t2_seat, t2_card = tricks[1][0]
            if t2_seat == leader and t2_card.suit == suit:
                rank2 = int(t2_card.rank.value)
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

    # Mid-hand card reading across played tricks.
    if declarer is None or visible is None:
        return log_l
    visible_seats = set(visible)
    all_tricks = [list(played[i:i + 4])
                  for i in range(0, len(played), 4)]
    seen_by_seat: Dict[Seat, set] = {seat: set() for seat in Seat}
    led_suits: set = set()

    def is_hidden(seat: Seat) -> bool:
        return (seat not in visible_seats and seat != actor
                and seat != dummy_seat)

    def held_at_trick(seat: Seat, target_suit: Suit) -> List[int]:
        return [int(c.rank.value) for c in world[seat]
                if c.suit == target_suit and c not in seen_by_seat[seat]]

    for ti, plays in enumerate(all_tricks):
        if not plays:
            continue
        lead_seat, lead_play = plays[0]
        lead_suit = lead_play.suit
        lead_rank = int(lead_play.rank.value)

        # 1. Mid-hand fresh-suit honor leads and defensive switches.
        if ti >= 1 and lead_suit not in led_suits and is_hidden(lead_seat):
            rem_ranks = held_at_trick(lead_seat, lead_suit)
            if is_nt:
                if lead_rank == 13 and len(rem_ranks) >= 2:
                    if 12 in rem_ranks:
                        log_l += 1.3
                    elif 11 in rem_ranks:
                        log_l += 0.4
                    elif 14 not in rem_ranks:
                        log_l -= 1.6
                elif lead_rank == 12 and len(rem_ranks) >= 2:
                    if 13 in rem_ranks:
                        log_l -= 1.8
                    if 11 in rem_ranks:
                        log_l += 1.0
                    elif 10 not in rem_ranks:
                        log_l -= 0.8
                elif (_side(lead_seat) != decl_side and lead_rank <= 7):
                    higher = sum(1 for r in rem_ranks if r > lead_rank)
                    has_major = any(r >= 12 for r in rem_ranks)
                    has_honor = any(r >= 11 for r in rem_ranks)
                    if len(rem_ranks) >= 4 and has_honor:
                        log_l += 1.1
                        if has_major:
                            log_l += 0.35
                    elif (len(rem_ranks) == 3 and has_major
                          and higher >= 1):
                        log_l += 0.3
                    elif len(rem_ranks) <= 2:
                        log_l -= 1.2
                    elif not has_honor:
                        log_l -= 0.7
            elif (int(lead_suit.value) != trump
                  and _side(lead_seat) != decl_side and ti <= 5):
                # Early low side-suit switch suggests a singleton/doubleton
                # ruff rather than underleading an unsupported honor.
                dummy_ranks = held_at_trick(dummy_seat, lead_suit)
                dummy_strong = (
                    any(r >= 12 for r in dummy_ranks)
                    or sum(1 for r in dummy_ranks if r >= 11) >= 2
                )
                if lead_rank == 13 and len(rem_ranks) >= 2:
                    if 12 in rem_ranks or 14 in rem_ranks:
                        log_l += 1.0
                    else:
                        log_l -= 1.2
                elif lead_rank == 12 and len(rem_ranks) >= 2:
                    if 13 in rem_ranks:
                        log_l -= 1.8
                    if 11 in rem_ranks:
                        log_l += 0.9
                elif lead_rank <= 10:
                    if 14 in rem_ranks:
                        log_l -= 1.5
                    if 13 in rem_ranks and 12 in rem_ranks:
                        log_l -= 1.6
                    if len(rem_ranks) == 1:
                        log_l += 2.1 if dummy_strong else 1.3
                    elif (len(rem_ranks) == 2
                          and all(r <= lead_rank for r in rem_ranks)):
                        log_l += 0.65 if dummy_strong else 0.35
                    elif dummy_strong and len(rem_ranks) >= 3:
                        log_l -= 1.4 if 13 in rem_ranks else 0.45

        # 2. Third-hand lowest-of-touching-honors inference.
        if len(plays) >= 3:
            p2_seat, p2_card = plays[1]
            p3_seat, p3_card = plays[2]
            r3 = int(p3_card.rank.value)
            if (p3_card.suit == lead_suit and is_hidden(p3_seat)
                    and 11 <= r3 <= 13):
                p2_below = (p2_card.suit != lead_suit
                            or int(p2_card.rank.value) < r3 - 1)
                if (lead_rank < r3 and p2_below
                        and (r3 - 1) in held_at_trick(p3_seat, lead_suit)):
                    log_l -= 1.6

        # 3. Fourth-hand cheapest-winner and finesse-loss inferences.
        if len(plays) == 4:
            p4_seat, p4_card = plays[3]
            r4 = int(p4_card.rank.value)
            if p4_card.suit == lead_suit and is_hidden(p4_seat):
                ruffed = (
                    not is_nt and int(lead_suit.value) != trump
                    and any(card.suit == Suit(trump)
                            for _, card in plays[:3])
                )
                if not ruffed:
                    max_prev = 0
                    max_prev_seat: Optional[Seat] = None
                    for seat, card in plays[:3]:
                        if card.suit == lead_suit:
                            r_prev = int(card.rank.value)
                            if r_prev > max_prev:
                                max_prev = r_prev
                                max_prev_seat = seat
                    rem4 = held_at_trick(p4_seat, lead_suit)
                    if (11 <= r4 <= 14 and r4 > max_prev
                            and r4 - 1 > max_prev):
                        if (r4 - 1) in rem4:
                            log_l -= 2.2
                    elif (r4 < max_prev and max_prev_seat is not None
                          and _side(max_prev_seat) != _side(p4_seat)
                          and max_prev < 14):
                        higher_non_ace = any(max_prev < r < 14
                                             for r in rem4)
                        has_ace = 14 in rem4
                        if not is_nt and int(lead_suit.value) == trump:
                            if higher_non_ace:
                                log_l -= 2.8
                            if has_ace:
                                log_l -= 2.4 if max_prev >= 9 else 1.6
                        else:
                            if higher_non_ace:
                                log_l -= 2.4 if max_prev >= 9 else 1.4
                            if has_ace:
                                if max_prev <= 11:
                                    log_l -= 1.1 if is_nt else 1.7
                                else:
                                    log_l -= 0.65 if is_nt else 1.3

        led_suits.add(lead_suit)
        for seat, card in plays:
            seen_by_seat[seat].add(card)

    return log_l


# --------------------------------------------------------------------------- #
# World sampling
# --------------------------------------------------------------------------- #

def infer_shown_voids(played: Sequence[Tuple[Seat, Card]]) -> Dict[Seat, Set[Suit]]:
    """Infer guaranteed suit voids for any seat that failed to follow suit."""
    voids: Dict[Seat, Set[Suit]] = {s: set() for s in Seat}
    for i in range(0, len(played), 4):
        trick = played[i:i + 4]
        if not trick:
            continue
        led_suit = trick[0][1].suit
        for seat, card in trick[1:]:
            if card.suit != led_suit:
                voids[seat].add(led_suit)
    return voids


def _multinomial_count(counts: Sequence[int]) -> int:
    total = sum(counts)
    num = math.factorial(total)
    den = 1
    for k in counts:
        den *= math.factorial(k)
    return num // den


def _world_assign_key(
    assigned: Dict[Seat, List[Card]], hidden: Sequence[Seat]
) -> Tuple[Tuple[Tuple[int, int], ...], ...]:
    return tuple(
        tuple(sorted((int(c.suit), int(c.rank)) for c in assigned[seat]))
        for seat in hidden
    )


def sample_worlds(ctx: PlayContext, num_worlds: int = 12,
                  seed: int = 2024,
                  rng: Optional[random.Random] = None,
                  oversample_mult: int = 60,
                  max_exact_worlds: int = 512,
                  belief_probs: Optional[Any] = None,
                  belief_beta: float = 0.0,
                  relax_beliefs: bool = False,
                  ) -> List[Tuple[Dict[Seat, List[Card]], float]]:
    """Complete the hidden hands and weight them by auction+play likelihood.

    Matches ``../bridge/web/hybrid-worker-core.js``:
    - Uses exact void-consistent enumeration in small endgames (``<= 14``
      unseen cards and at most ``max_exact_worlds`` combinations).
    - Otherwise oversamples deduplicated void-consistent worlds (up to
      ``min(900/1800, max(120, num_worlds * oversample_mult))`` when an
      auction is present), scores them, and keeps the top ``num_worlds``.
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

    if not hidden:
        return [({seat: list(cards) for seat, cards in known.items()}, 1.0)]

    target_n = max(1, num_worlds)
    voids = infer_shown_voids(ctx.played)
    has_hidden_voids = any(bool(voids[seat]) for seat in hidden)

    belief_constraints: Optional[Dict[Seat, Dict[str, Any]]] = None
    if ctx.calls and not relax_beliefs:
        try:
            belief_constraints = AuctionBeliefState.from_auction(
                list(ctx.calls), dealer=ctx.dealer, vuln=ctx.vuln
            ).to_seat_constraints(
                hcp_slack=1,
                actor=ctx.to_play,
                opp_hcp_slack=2,
                opp_len_slack=0,
            )
        except Exception:
            belief_constraints = None

    belief_mat: Optional[List[List[float]]] = None
    if belief_probs is not None and float(belief_beta) > 0.0:
        belief_mat = (
            belief_probs.tolist()
            if hasattr(belief_probs, "tolist")
            else [[float(v) for v in row] for row in belief_probs]
        )
    hidden_played_sets = {seat: set(played_by_seat[seat]) for seat in hidden}

    # Asymmetric effective beta (declarer benefits more from NN shape/finesse info)
    is_declarer_side = ctx.to_play in (ctx.declarer, ctx.declarer.partner)
    eff_beta = float(belief_beta) if is_declarer_side else (0.5 * float(belief_beta))

    # HCP-graduated AKQJT weights with a small spot-card floor to preserve suit-split signal
    _BELIEF_HONOR_WEIGHTS = {14: 1.6, 13: 1.4, 12: 1.0, 11: 0.75, 10: 0.5}
    _BELIEF_SPOT_WEIGHT = 0.20

    def _card_id52(card: Card) -> int:
        return int(card.suit.value) * 13 + (int(card.rank.value) - 2)

    def _score_world(world_map: Dict[Seat, List[Card]], nn_beta: Optional[float] = None) -> float:
        score = (
            auction_log_likelihood(world_map, ctx.calls, ctx.dealer)
            + play_log_likelihood(
                world_map, ctx.strain, ctx.played,
                declarer=ctx.declarer, calls=ctx.calls, dealer=ctx.dealer,
                visible=set(ctx.known_hands), actor=ctx.to_play,
            )
        )
        if belief_constraints is not None:
            score += belief_state_log_likelihood(
                world_map, belief_constraints, hidden_seats=hidden
            )
        b_nn = eff_beta if nn_beta is None else float(nn_beta)
        if belief_mat is not None and b_nn > 0.0:
            ll_nn = 0.0
            for seat in hidden:
                rel = (seat.value - ctx.to_play.value) % 4
                p_set = hidden_played_sets[seat]
                for card in world_map[seat]:
                    if card in p_set:
                        continue
                    w_c = _BELIEF_HONOR_WEIGHTS.get(int(card.rank.value), _BELIEF_SPOT_WEIGHT)
                    ll_nn += w_c * math.log(max(0.05, float(belief_mat[_card_id52(card)][rel])))
            score += b_nn * ll_nn
        return score

    def _build_world(assigned: Dict[Seat, List[Card]]) -> Dict[Seat, List[Card]]:
        world: Dict[Seat, List[Card]] = {
            seat: list(cards) for seat, cards in known.items()
        }
        for seat in hidden:
            world[seat] = list(played_by_seat[seat]) + assigned[seat]
        return world

    # 1. Exact endgame enumeration when the remaining space is small.
    if (
        len(unseen) <= 14
        and len(hidden) <= 3
        and max_exact_worlds > 0
        and _multinomial_count([need[s] for s in hidden]) <= max_exact_worlds
    ):
        exact_worlds: List[Dict[Seat, List[Card]]] = []

        def _enum_visit(
            seat_idx: int, pool: List[Card], assigned: Dict[Seat, List[Card]]
        ) -> None:
            if len(exact_worlds) >= max_exact_worlds:
                return
            seat = hidden[seat_idx]
            banned = voids[seat]
            if seat_idx == len(hidden) - 1:
                if any(c.suit in banned for c in pool):
                    return
                assigned[seat] = list(pool)
                exact_worlds.append(_build_world(assigned))
                return
            k = need[seat]
            eligible = [c for c in pool if c.suit not in banned]
            if len(eligible) < k:
                return
            for pick in itertools.combinations(eligible, k):
                picked_set = set(pick)
                rem_pool = [c for c in pool if c not in picked_set]
                assigned[seat] = list(pick)
                _enum_visit(seat_idx + 1, rem_pool, assigned)
                if len(exact_worlds) >= max_exact_worlds:
                    return

        _enum_visit(0, unseen, {})
        if exact_worlds:
            cap_limit = max(target_n, 48)
            cap = min(len(exact_worlds), cap_limit)
            if ctx.calls or belief_mat is not None:
                scored = sorted(
                    ((w, _score_world(w)) for w in exact_worlds),
                    key=lambda item: item[1],
                    reverse=True,
                )[:cap]
                best = scored[0][1]
                return [
                    (w, math.exp(max(-6.0, min(0.0, (s - best) * 0.45))))
                    for w, s in scored
                ]
            return [(w, 1.0) for w in exact_worlds[:cap]]

    # 2. Monte Carlo sampling (oversampled & ranked by log-likelihood when auction/beliefs exist).
    use_oversample = (bool(ctx.calls) or belief_mat is not None) and oversample_mult > 1
    if use_oversample:
        high_contract = ctx.level >= 5
        min_pool = 240 if belief_mat is not None else 120
        pool_goal = min(
            1800 if high_contract else 900,
            max(min_pool, target_n * oversample_mult),
        )
    else:
        pool_goal = target_n

    suit_ban_count = (
        {suit: sum(1 for seat in hidden if suit in voids[seat]) for suit in Suit}
        if has_hidden_voids
        else {}
    )

    # Split eff_beta cleanly without double-counting: half steers AKQJT honors into
    # the oversampled pool, half scores HCP+spot belief in _score_world.
    if belief_mat is not None:
        if use_oversample:
            draw_beta = 0.5 * eff_beta
            score_beta = 0.5 * eff_beta
            draw_honors_only = True
        else:
            draw_beta = eff_beta
            score_beta = 0.0
            draw_honors_only = False
    else:
        draw_beta = 0.0
        score_beta = 0.0
        draw_honors_only = False

    def _draw_assigned() -> Optional[Dict[Seat, List[Card]]]:
        pool = list(unseen)
        rng.shuffle(pool)
        if not has_hidden_voids and draw_beta <= 0.0:
            assigned: Dict[Seat, List[Card]] = {}
            offset = 0
            for seat in hidden:
                take = need[seat]
                assigned[seat] = pool[offset:offset + take]
                offset += take
            return assigned

        if has_hidden_voids:
            pool.sort(key=lambda c: -suit_ban_count[c.suit])
        rem = dict(need)
        assigned = {seat: [] for seat in hidden}
        for card in pool:
            eligible = [
                seat for seat in hidden
                if rem[seat] > 0 and card.suit not in voids[seat]
            ]
            if not eligible:
                return None
            if (
                draw_beta > 0.0
                and belief_mat is not None
                and (not draw_honors_only or int(card.rank.value) >= 10)
            ):
                cid = _card_id52(card)
                weights = [
                    rem[seat]
                    * (max(0.05, float(belief_mat[cid][(seat.value - ctx.to_play.value) % 4])) ** draw_beta)
                    for seat in eligible
                ]
                if sum(weights) <= 0.0:
                    weights = [rem[seat] for seat in eligible]
            else:
                weights = [rem[seat] for seat in eligible]
            chosen = rng.choices(eligible, weights=weights, k=1)[0]
            assigned[chosen].append(card)
            rem[chosen] -= 1
        return assigned

    worlds: List[Tuple[Dict[Seat, List[Card]], float]] = []
    seen: Set[Tuple[Tuple[Tuple[int, int], ...], ...]] = set()
    max_attempts = pool_goal * 4 + 200
    for _ in range(max_attempts):
        if len(worlds) >= pool_goal:
            break
        assigned = _draw_assigned()
        if assigned is None:
            continue
        key = _world_assign_key(assigned, hidden)
        if key in seen:
            continue
        seen.add(key)
        w = _build_world(assigned)
        worlds.append((w, _score_world(w, nn_beta=score_beta)))

    # Fallback if constrained void sampling could not fill even 1 world.
    if not worlds:
        for _ in range(target_n):
            pool = list(unseen)
            rng.shuffle(pool)
            assigned = {}
            offset = 0
            for seat in hidden:
                take = need[seat]
                assigned[seat] = pool[offset:offset + take]
                offset += take
            w = _build_world(assigned)
            worlds.append((w, _score_world(w)))

    if use_oversample:
        worlds.sort(key=lambda item: item[1], reverse=True)
        chosen_worlds = worlds[:target_n]
        best = chosen_worlds[0][1]
        return [
            (w, math.exp(max(-8.0, min(0.0, (s - best) * 0.7))))
            for w, s in chosen_worlds
        ]

    best = max((score for _, score in worlds), default=0.0)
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


def _apply_suitc_tiebreak(
    ctx: PlayContext,
    evaluated: Dict[Card, Dict[str, float]],
    best_card: Card,
    max_trick_gap: float = 0.35,
) -> Card:
    """Consult SuitC when declarer/dummy leads to a trick with multiple same-suit choices."""
    dummy_seat = ctx.declarer.partner
    if (
        ctx.trick
        or ctx.to_play not in (ctx.declarer, dummy_seat)
        or ctx.declarer not in ctx.known_hands
        or dummy_seat not in ctx.known_hands
        or not SuitCSolver.is_available()
    ):
        return best_card

    target_suit = best_card.suit
    suit_cands = [c for c in evaluated if c.suit == target_suit]
    if len(suit_cands) < 2:
        return best_card

    voids = infer_shown_voids(ctx.played)
    lho = Seat((ctx.declarer.value + 1) % 4)
    rho = Seat((ctx.declarer.value + 3) % 4)
    if target_suit in voids.get(lho, set()) or target_suit in voids.get(rho, set()):
        return best_card

    played_set = {c for _, c in ctx.played}
    decl_all = ctx.known_hands[ctx.declarer]
    dummy_all = ctx.known_hands[dummy_seat]
    decl_set = set(decl_all)
    dummy_set = set(dummy_all)

    decl_rem = [c for c in decl_all if c.suit == target_suit and c not in played_set]
    dummy_rem = [c for c in dummy_all if c.suit == target_suit and c not in played_set]
    ew_rem = [
        Card(target_suit, r)
        for r in Rank
        if Card(target_suit, r) not in played_set
        and Card(target_suit, r) not in decl_set
        and Card(target_suit, r) not in dummy_set
    ]
    if len(ew_rem) < 2 or (len(decl_rem) + len(dummy_rem)) < 3:
        return best_card

    west_vacant = max(0, 13 - sum(1 for s, _ in ctx.played if s == lho))
    east_vacant = max(0, 13 - sum(1 for s, _ in ctx.played if s == rho))
    n_str = SuitCSolver.cards_to_suitc_str(dummy_rem)
    s_str = SuitCSolver.cards_to_suitc_str(decl_rem)
    ew_str = SuitCSolver.cards_to_suitc_str(ew_rem)
    leader = "s" if ctx.to_play == ctx.declarer else "n"

    opt_ranks, _ = SuitCSolver.optimal_lead_ranks(
        n_str,
        s_str,
        ew_str,
        leader=leader,
        west_vacant=west_vacant,
        east_vacant=east_vacant,
    )
    if not opt_ranks:
        return best_card

    matching = [c for c in suit_cands if SuitCSolver.cards_to_suitc_str([c]) in opt_ranks]
    if not matching:
        return best_card

    best_trks = evaluated[best_card]["expected_declarer_tricks"]
    best_u = evaluated[best_card]["composite_utility"]
    boosted_any = False
    for c in matching:
        gap_c = best_trks - evaluated[c]["expected_declarer_tricks"]
        if gap_c <= max_trick_gap:
            bonus = min(0.11, 0.34 * max(0.05, max_trick_gap - max(0.0, gap_c)))
            # Ensure tied or near-tied SuitC-optimal card clears best_u cleanly.
            if (evaluated[c]["composite_utility"] + bonus) <= best_u and gap_c <= 0.10:
                evaluated[c]["composite_utility"] = best_u + bonus
            else:
                evaluated[c]["composite_utility"] += bonus
            boosted_any = True

    if SuitCSolver.cards_to_suitc_str([best_card]) in opt_ranks:
        return best_card

    suitc_card = max(matching, key=lambda c: evaluated[c]["composite_utility"])
    trick_gap = best_trks - evaluated[suitc_card]["expected_declarer_tricks"]
    if trick_gap <= max_trick_gap and boosted_any:
        return suitc_card
    return best_card


def _is_master_in_suit(card: Card, played_set: Set[Card]) -> bool:
    """Return True if ``card`` is the highest unplayed rank in its suit."""
    return all(
        Card(card.suit, Rank(r)) in played_set
        for r in range(int(card.rank.value) + 1, 15)
    )


def _apply_quirk_lookahead(
    ctx: PlayContext,
    evaluated: Dict[Card, Dict[str, float]],
    worlds: Sequence[Tuple[Dict[Seat, List[Card]], float]],
    best_card: Card,
    *,
    quirk_depth: int = 2,
    quirk_worlds: int = 8,
    quirk_top_k: int = 5,
    max_leaf_solves: int = 256,
) -> Card:
    """Run committed-strategy ``QUIRK`` lookahead on declarer leads to prevent strategy fusion."""
    dummy_seat = ctx.declarer.partner
    if (
        ctx.trick
        or ctx.to_play not in (ctx.declarer, dummy_seat)
        or ctx.declarer not in ctx.known_hands
        or dummy_seat not in ctx.known_hands
        or len(evaluated) < 2
        or len(worlds) < 2
    ):
        return best_card

    best_trks = evaluated[best_card]["expected_declarer_tricks"]
    ranked = sorted(
        evaluated.items(),
        key=lambda kv: (kv[1]["composite_utility"], kv[1]["expected_declarer_tricks"]),
        reverse=True,
    )
    cand_list: List[Card] = [
        c for c, st in ranked
        if (best_trks - st["expected_declarer_tricks"]) <= 0.65
    ][:quirk_top_k]
    if best_card not in cand_list:
        cand_list.insert(0, best_card)
    # Keep at least one low spot card within 1.0 trick so count-rectification ducks are explored
    if all(int(c.rank.value) > 7 for c in cand_list):
        low_cands = [
            c for c, st in ranked
            if int(c.rank.value) <= 7 and (best_trks - st["expected_declarer_tricks"]) <= 1.0
        ]
        if low_cands:
            cand_list.append(low_cands[-1])
    if len(cand_list) < 2:
        return best_card

    played_by_seat = _played_by_seat(ctx.played)
    top_worlds = sorted(worlds, key=lambda item: item[1], reverse=True)[:quirk_worlds]
    rem_worlds = [_world_remaining(w, played_by_seat) for w, _ in top_worlds]
    if not rem_worlds or not rem_worlds[0].get(ctx.to_play):
        return best_card

    past = (
        ctx.past_declarer_tricks
        if ctx.past_declarer_tricks is not None
        else completed_tricks(ctx.played, ctx.strain, ctx.declarer)
    )
    total_completed = len(ctx.played) // 4
    needed = ctx.level + 6
    try:
        pos = PlayPosition(
            hands=rem_worlds[0],
            trump=ctx.strain,
            declarer=ctx.declarer,
            to_play=ctx.to_play,
            leader=ctx.to_play,
            trick=[],
            tricks_max=past,
            tricks_min=max(0, total_completed - past),
        )
        searcher = PlaySearcher(
            SearchConfig(
                target=needed,
                front_cap=24,
                prune_sequences=True,
                max_leaf_solves=max_leaf_solves,
            )
        )
        res = searcher.solve_amu(
            pos, rem_worlds, M=quirk_depth, candidate_moves=cand_list
        )
    except Exception:
        return best_card

    if not res.per_move:
        return best_card
    chosen, _ = max(
        res.per_move.items(),
        key=lambda kv: (
            kv[1].p_at_least(needed),
            kv[1].mean(),
            evaluated[kv[0]]["composite_utility"] if kv[0] in evaluated else 0.0,
        ),
    )
    return chosen if chosen in evaluated else best_card


def _nt_opening_lead_bonus(
    ctx: PlayContext, card: Card, hand_cards: Sequence[Card]
) -> float:
    """Lightweight single-dummy NT opening-lead tie-breaker (max <= 0.050).

    Favors long suits, top of touching honor sequences (including interior
    sequences such as JT in KJT862), and suits not bid naturally by declarer's
    side so Monte Carlo near-ties resolve toward standard Bridge leads.
    """
    same_suit_ranks = {c.rank.value for c in hand_cards if c.suit == card.suit}
    len_s = len(same_suit_ranks)
    bonus = 0.0
    if len_s == 5:
        bonus += 0.015
    elif len_s >= 6:
        bonus += 0.035

    r = int(card.rank.value)
    if r >= 10 and (r - 1) in same_suit_ranks:
        bonus += 0.015

    if ctx.calls:
        decl_bid_suits: Set[Suit] = set()
        for idx, call in enumerate(ctx.calls):
            bidder = Seat((ctx.dealer.value + idx) % 4)
            if (
                _same_side(bidder, ctx.declarer)
                and call.type == CallType.BID
                and call.strain is not None
                and call.strain != Strain.NT
            ):
                decl_bid_suits.add(Suit(call.strain.value))
        if card.suit not in decl_bid_suits:
            bonus += 0.008

    return bonus


def _apply_sd_opening_lead_bonus(
    ctx: PlayContext,
    evaluated: Dict[Card, Dict[str, float]],
    worlds: Sequence[Tuple[Dict[Seat, List[Card]], float]],
    sd_evaluator: Any,
    sd_lead_weight: float,
) -> None:
    """Blend BEN Single-Dummy opening-lead EV into ``composite_utility`` at ply 0."""
    if (
        len(ctx.played) != 0
        or ctx.trick
        or sd_evaluator is None
        or sd_lead_weight <= 0.0
        or not evaluated
        or not worlds
    ):
        return
    cand_cards = list(evaluated.keys())
    w_deals = [
        Deal(
            hands={s: Hand(cards) for s, cards in world_map.items()},
            dealer=ctx.dealer,
            vuln=ctx.vuln,
        )
        for world_map, _ in worlds
    ]
    w_weights = [max(1e-6, float(w_raw)) for _, w_raw in worlds]
    is_vul = Vulnerability.is_vulnerable(ctx.vuln, ctx.declarer)
    actor_is_declarer = _same_side(ctx.to_play, ctx.declarer)
    score_lut = [
        calculate_contract_score(
            level=ctx.level,
            strain=ctx.strain,
            doubled=ctx.doubled,
            is_vulnerable=is_vul,
            tricks_taken=k,
        )
        for k in range(14)
    ]
    batch_deals: List[Deal] = []
    batch_strains: List[Strain] = []
    batch_decls: List[Seat] = []
    batch_leads: List[Card] = []
    for deal in w_deals:
        for c in cand_cards:
            batch_deals.append(deal)
            batch_strains.append(ctx.strain)
            batch_decls.append(ctx.declarer)
            batch_leads.append(c)
    probs_batch = sd_evaluator.predict_tricks_for_leads(
        batch_deals, batch_strains, batch_decls, batch_leads
    ).detach().cpu().tolist()
    n_c = len(cand_cards)
    ev_by_card: Dict[Card, float] = {}
    for c_i, c in enumerate(cand_cards):
        w_sum = 0.0
        s_sum = 0.0
        for w_i, w_wt in enumerate(w_weights):
            row = probs_batch[w_i * n_c + c_i]
            decl_sc = sum(float(row[k]) * score_lut[k] for k in range(14))
            actor_sc = decl_sc if actor_is_declarer else -decl_sc
            w_sum += w_wt
            s_sum += w_wt * actor_sc
        ev_by_card[c] = s_sum / max(1e-8, w_sum)
    best_sd = max(ev_by_card.values())
    for c, sc in ev_by_card.items():
        evaluated[c]["composite_utility"] += float(sd_lead_weight) * math.exp(
            -max(0.0, best_sd - sc) / 200.0
        )
        evaluated[c]["sd_lead_ev"] = sc


_BOTH_FINESSE_SPECS: Tuple[Tuple[int, frozenset, Tuple[Tuple[frozenset, frozenset], ...]], ...] = (
    # (key_rank, relevant_band, exact_holding_pairs)
    # Type 1: Q missing (AJ/KT, AT/KJ, AJT/Kx, Ax/KJT)
    (12, frozenset({14, 13, 12, 11, 10}), (
        (frozenset({14, 11}), frozenset({13, 10})),
        (frozenset({14, 10}), frozenset({13, 11})),
        (frozenset({14, 11, 10}), frozenset({13})),
        (frozenset({14}), frozenset({13, 11, 10})),
    )),
    # Type 2: J missing (KT/Q9, K9/QT, KT9/Qx, Kx/QT9)
    (11, frozenset({13, 12, 11, 10, 9}), (
        (frozenset({13, 10}), frozenset({12, 9})),
        (frozenset({13, 9}), frozenset({12, 10})),
        (frozenset({13, 10, 9}), frozenset({12})),
        (frozenset({13}), frozenset({12, 10, 9})),
    )),
    # Type 3: T missing (Q9/J8, Q8/J9, Q98/Jx, Qx/J98)
    (10, frozenset({12, 11, 10, 9, 8}), (
        (frozenset({12, 9}), frozenset({11, 8})),
        (frozenset({12, 8}), frozenset({11, 9})),
        (frozenset({12, 9, 8}), frozenset({11})),
        (frozenset({12}), frozenset({11, 9, 8})),
    )),
)


def _detect_both_finesse_suits(
    ctx: PlayContext, played_set: Set[Card]
) -> Dict[Suit, int]:
    """Detect classic two-way finesse suits (MicroBridge ``SET_BOTH_FINESS_INFO.txt``).

    Returns ``{suit: key_rank_int}`` for non-trump, non-led suits held by declarer
    and dummy with ``>= 5`` combined remaining cards (at least 1 in each hand).
    """
    dummy_seat = ctx.declarer.partner
    if (
        ctx.to_play not in (ctx.declarer, dummy_seat)
        or len(ctx.played) >= 36
        or ctx.declarer not in ctx.known_hands
        or dummy_seat not in ctx.known_hands
    ):
        return {}
    trump_suit = Suit(ctx.strain.value) if ctx.strain != Strain.NT else None
    led_suit = ctx.trick[0][1].suit if ctx.trick else None
    decl_rem = [c for c in ctx.known_hands[ctx.declarer] if c not in played_set]
    dummy_rem = [c for c in ctx.known_hands[dummy_seat] if c not in played_set]

    out: Dict[Suit, int] = {}
    for s in Suit:
        if s == trump_suit or (led_suit is not None and s == led_suit):
            continue
        dr = {int(c.rank.value) for c in decl_rem if c.suit == s}
        dmr = {int(c.rank.value) for c in dummy_rem if c.suit == s}
        if not dr or not dmr or (len(dr) + len(dmr)) < 5:
            continue
        for key_rank, band, pairs in _BOTH_FINESSE_SPECS:
            if Card(s, Rank(key_rank)) in played_set:
                continue
            db = dr & band
            dmb = dmr & band
            for p_a, p_b in pairs:
                if (db == p_a and dmb == p_b) or (db == p_b and dmb == p_a):
                    out[s] = key_rank
                    break
            if s in out:
                break
    return out


def evaluate(ctx: PlayContext,
             candidates: Sequence[Card],
             worlds: Sequence[Tuple[Dict[Seat, List[Card]], float]],
             use_suitc: bool = False,
             use_quirk: bool = False,
             sd_evaluator: Optional[Any] = None,
             sd_lead_weight: float = 0.0,
             use_dd_trap_fix: bool = True) -> Optional[PlaySearchResult]:
    """Weighted candidate evaluation using one DDS solve per world."""
    if not candidates:
        return None
    trump = DDSolver.strain_to_dds_index(ctx.strain)
    played_by_seat = _played_by_seat(ctx.played)
    played_set_eval = {c for _, c in ctx.played}
    declarer_won = completed_tricks(ctx.played, ctx.strain, ctx.declarer)
    past = (ctx.past_declarer_tricks
            if ctx.past_declarer_tricks is not None
            else declarer_won)
    # DDS wants the *leader* of the current trick in ``first``, but its
    # returned score is the maximum tricks for the side of the hand to play
    # (the actor).  Remaining tricks include the current trick, i.e. every
    # trick not already completed by either side.
    total_completed = len(ctx.played) // 4
    total_remaining = 13 - total_completed
    leader = ctx.trick[0][0] if ctx.trick else ctx.to_play
    actor_is_declarer = _same_side(ctx.to_play, ctx.declarer)
    is_vul = Vulnerability.is_vulnerable(ctx.vuln, ctx.declarer)
    candidate_set = set(candidates)

    both_fin_suits = (
        _detect_both_finesse_suits(ctx, played_set_eval)
        if use_dd_trap_fix
        else {}
    )
    def_seats = (
        [s for s in Seat if s not in (ctx.declarer, ctx.declarer.partner)]
        if both_fin_suits
        else []
    )
    prev_key_side: Dict[Suit, Seat] = {}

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
        penalty_suits: Set[Suit] = set()
        if both_fin_suits:
            for bf_suit, key_rank in both_fin_suits.items():
                d0_cards = [c for c in remaining[def_seats[0]] if c.suit == bf_suit]
                d1_cards = [c for c in remaining[def_seats[1]] if c.suit == bf_suit]
                if not d0_cards or not d1_cards or (len(d0_cards) + len(d1_cards)) < 4:
                    continue
                key_card = Card(bf_suit, Rank(key_rank))
                holder: Optional[Seat] = None
                if key_card in d0_cards:
                    holder = def_seats[0]
                elif key_card in d1_cards:
                    holder = def_seats[1]
                if holder is not None:
                    prev_holder = prev_key_side.get(bf_suit)
                    if prev_holder is not None and prev_holder != holder:
                        penalty_suits.add(bf_suit)
                    prev_key_side[bf_suit] = holder

        for dds_suit, rank, actor_side_tricks in scores:
            card = Card(Suit(3 - int(dds_suit)), Rank(int(rank)))
            if card not in candidate_set:
                continue
            declarer_future = (
                actor_side_tricks if actor_is_declarer
                else total_remaining - actor_side_tricks
            )
            declarer_total = past + declarer_future
            if card.suit in penalty_suits:
                declarer_total = max(past, declarer_total - 1)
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
    best_score = max(v["expected_score"] for v in evaluated.values())
    best_goal = max(
        v["make_probability"] if actor_is_declarer else 1.0 - v["make_probability"]
        for v in evaluated.values()
    )
    best_actor_tricks = max(
        v["expected_declarer_tricks"]
        if actor_is_declarer
        else 13.0 - v["expected_declarer_tricks"]
        for v in evaluated.values()
    )
    for values in evaluated.values():
        goal_prob = (
            values["make_probability"]
            if actor_is_declarer
            else 1.0 - values["make_probability"]
        )
        actor_tricks = (
            values["expected_declarer_tricks"]
            if actor_is_declarer
            else 13.0 - values["expected_declarer_tricks"]
        )
        score_comp = math.exp(-max(0.0, best_score - values["expected_score"]) / 200.0)
        goal_comp = math.exp(-max(0.0, best_goal - goal_prob) * 3.0)
        trick_comp = math.exp(-max(0.0, best_actor_tricks - actor_tricks) * 1.1)
        values["composite_utility"] = 0.65 * score_comp + 0.25 * goal_comp + 0.10 * trick_comp

    if (
        len(ctx.played) == 0
        and not ctx.trick
        and ctx.strain == Strain.NT
        and ctx.to_play in ctx.known_hands
    ):
        leader_hand = ctx.known_hands[ctx.to_play]
        for card_c, values in evaluated.items():
            values["composite_utility"] += _nt_opening_lead_bonus(ctx, card_c, leader_hand)

    if sd_evaluator is not None and sd_lead_weight > 0.0:
        _apply_sd_opening_lead_bonus(ctx, evaluated, worlds, sd_evaluator, sd_lead_weight)

    played_set = {c for _, c in ctx.played}

    # Section 4D-2: Mid-Game Defensive Surrounding / Interior-Honor Lead Tiebreaker
    # When a defender leads mid-game through a weak dummy (dummy on leader's left with
    # no remaining honor >= T in that suit) from a broken tenace (e.g. QTx, KTx, KJx, AJx),
    # prefer the interior honor (J/T) over a low spot (<= 9) within tight DDS tolerance.
    dummy_seat = ctx.declarer.partner
    if (
        not actor_is_declarer
        and len(ctx.played) > 0
        and not ctx.trick
        and ((ctx.to_play.value + 1) % 4) == dummy_seat.value
        and dummy_seat in ctx.known_hands
        and ctx.to_play in ctx.known_hands
        and len(evaluated) >= 2
    ):
        dummy_rem = [c for c in ctx.known_hands[dummy_seat] if c not in played_set]
        leader_rem = [c for c in ctx.known_hands[ctx.to_play] if c not in played_set]
        for s in Suit:
            suit_items = [(c, v) for c, v in evaluated.items() if c.suit == s]
            if len(suit_items) < 2:
                continue
            dummy_ranks = [int(c.rank.value) for c in dummy_rem if c.suit == s]
            if not dummy_ranks or max(dummy_ranks) >= 10:
                continue
            my_ranks = {int(c.rank.value) for c in leader_rem if c.suit == s}
            has_q = 12 in my_ranks
            has_k = 13 in my_ranks
            has_a = 14 in my_ranks
            if 11 in my_ranks and (has_k or has_a) and not has_q:
                interior_target: Optional[int] = 11
            elif 10 in my_ranks and (has_q or has_k) and (11 not in my_ranks):
                interior_target = 10
            else:
                interior_target = None
            if interior_target is None:
                continue
            honor_pair = next(((c, v) for c, v in suit_items if int(c.rank.value) == interior_target), None)
            low_pairs = [(c, v) for c, v in suit_items if int(c.rank.value) <= 9]
            if honor_pair is None or not low_pairs:
                continue
            honor_card, honor_vals = honor_pair
            _, best_low_vals = max(low_pairs, key=lambda kv: kv[1]["expected_score"])
            score_close = (best_low_vals["expected_score"] - honor_vals["expected_score"]) <= 35.0
            honor_def_trks = 13.0 - honor_vals["expected_declarer_tricks"]
            low_def_trks = 13.0 - best_low_vals["expected_declarer_tricks"]
            tricks_close = (low_def_trks - honor_def_trks) <= 0.08
            honor_goal = 1.0 - honor_vals["make_probability"]
            low_goal = 1.0 - best_low_vals["make_probability"]
            goal_close = (low_goal - honor_goal) <= 0.05
            if score_close and tricks_close and goal_close:
                honor_vals["composite_utility"] += 0.032
                for _, lv in low_pairs:
                    lv["composite_utility"] -= 0.025

    led_suit = ctx.trick[0][1].suit if ctx.trick else None
    trump_suit = Suit(ctx.strain.value) if ctx.strain != Strain.NT else None
    is_doomed_lead = actor_is_declarer and not ctx.trick and best_goal <= 0.0
    suit_rem_counts: Dict[Suit, int] = {}
    if is_doomed_lead:
        for c in candidates:
            suit_rem_counts[c.suit] = suit_rem_counts.get(c.suit, 0) + 1
    cur_win_seat = trick_winner(ctx.trick, ctx.strain) if ctx.trick else None
    partner_winning = cur_win_seat is not None and _same_side(cur_win_seat, ctx.to_play)
    partner_safe_win = False
    if partner_winning and led_suit is not None:
        if len(ctx.trick) == 3:
            partner_safe_win = True
        else:
            cur_win_card = next((c for s, c in ctx.trick if s == cur_win_seat), None)
            if cur_win_card is not None:
                if trump_suit is not None and cur_win_card.suit == trump_suit and cur_win_card.suit != led_suit:
                    partner_safe_win = True
                else:
                    visible_cards = (
                        played_set
                        | {c for _, c in ctx.trick}
                        | {c for cards in ctx.known_hands.values() for c in cards}
                    )
                    partner_safe_win = all(
                        Card(led_suit, Rank(r)) in visible_cards
                        for r in range(int(cur_win_card.rank.value) + 1, 15)
                    )
    is_def_mid_lead = (not actor_is_declarer) and (not ctx.trick) and (len(ctx.played) > 0)
    my_trump_count = (
        sum(
            1
            for c in ctx.known_hands.get(ctx.to_play, ())
            if c not in played_set and c.suit == trump_suit
        )
        if trump_suit is not None
        else 0
    )

    def _tiebreak_key(
        item: Tuple[Card, Dict[str, float]]
    ) -> Tuple[float, float, float, float, int, int, int, int, int, int, int, int]:
        card_c, st = item
        is_off_suit = led_suit is not None and card_c.suit != led_suit
        non_trump_discard = (
            0
            if (is_off_suit and trump_suit is not None and card_c.suit == trump_suit)
            else 1
        )
        avoid_ace_discard = 0 if (is_off_suit and card_c.rank == Rank.ACE) else 1
        avoid_last_trump = (
            0
            if (
                trump_suit is not None
                and card_c.suit == trump_suit
                and my_trump_count == 1
                and len(ctx.played) < 36
            )
            else 1
        )
        if led_suit is not None and not is_off_suit and partner_winning:
            would_win = (
                trick_winner(list(ctx.trick) + [(ctx.to_play, card_c)], ctx.strain)
                == ctx.to_play
            )
            if partner_safe_win:
                avoid_overtake_partner = 0 if would_win else 1
            else:
                avoid_overtake_partner = 1 if would_win else 0
        else:
            avoid_overtake_partner = 1
        def_master_lead = (
            1
            if (
                is_def_mid_lead
                and _is_master_in_suit(card_c, played_set)
                and (trump_suit is None or card_c.suit != trump_suit)
            )
            else 0
        )
        conserve_rank = -int(card_c.rank.value) if led_suit is not None else 0
        pseudo_master = 0
        pseudo_len = 0
        if is_doomed_lead and _is_master_in_suit(card_c, played_set):
            pseudo_master = 1
            pseudo_len = suit_rem_counts.get(card_c.suit, 0)
        return (
            st["composite_utility"],
            st["expected_score"],
            tie_sign * st["make_probability"],
            tie_sign * st["expected_declarer_tricks"],
            non_trump_discard,
            avoid_ace_discard,
            avoid_last_trump,
            avoid_overtake_partner,
            def_master_lead,
            pseudo_master,
            pseudo_len,
            conserve_rank,
        )

    best_card, best_stats = max(evaluated.items(), key=_tiebreak_key)
    if use_quirk:
        best_card = _apply_quirk_lookahead(ctx, evaluated, worlds, best_card)
        best_stats = evaluated[best_card]
    if use_suitc:
        best_card = _apply_suitc_tiebreak(ctx, evaluated, best_card)
        best_stats = evaluated[best_card]
    return PlaySearchResult(
        card=best_card,
        expected_score=best_stats["expected_score"],
        make_probability=best_stats["make_probability"],
        expected_declarer_tricks=best_stats["expected_declarer_tricks"],
        per_card=evaluated,
        num_worlds=len(worlds),
    )


def effective_play_worlds(
    ctx: PlayContext,
    num_worlds: int,
    adaptive_worlds: bool = False,
) -> int:
    """Compute phase-aware PIMC sample count (opening lead / trick-1 / early declarer boosts)."""
    eff_worlds = int(num_worlds)
    if eff_worlds >= 4:
        if len(ctx.played) == 0 and not ctx.trick:
            # Opening lead has maximum hidden information (39 unseen cards);
            # boost PIMC sample count at 1 ply/board to curb Monte Carlo variance.
            eff_worlds = max(eff_worlds, 18)
        elif (
            len(ctx.played) < 4
            and _same_side(ctx.to_play, ctx.declarer)
            and (ctx.level >= 4 or (ctx.level >= 3 and ctx.strain == Strain.NT) or ctx.doubled > 0)
        ):
            # Trick 1 declarer/dummy hold-up vs win decision (26 unseen cards, 1 ply/board).
            eff_worlds = max(eff_worlds, 32)
        elif (
            len(ctx.played) < 32
            and _same_side(ctx.to_play, ctx.declarer)
            and (ctx.level >= 4 or (ctx.level >= 3 and ctx.strain == Strain.NT) or ctx.doubled > 0)
        ):
            # Early & mid-game declarer/dummy plays (tricks 2-8, before exact endgame
            # enumeration kicks in at <= 512 layouts) drive make-or-break game/slam swings.
            eff_worlds = max(eff_worlds, 16)
    if (
        adaptive_worlds
        and _same_side(ctx.to_play, ctx.declarer)
        and len(ctx.played) < 16
        and (ctx.level >= 6 or (ctx.level >= 3 and ctx.strain == Strain.NT))
    ):
        eff_worlds = max(eff_worlds, 24)
    return eff_worlds


def choose_card(ctx: PlayContext, num_worlds: int = 12,
                seed: int = 2024, use_suitc: bool = False,
                use_quirk: bool = False,
                adaptive_worlds: bool = False,
                sd_evaluator: Optional[Any] = None,
                sd_lead_weight: float = 0.0,
                ben_split_engine: Optional[Any] = None,
                ben_bayes_beta: float = 0.0,
                ben_bayes_partner_only: bool = False,
                ben_play_prior: float = 0.0,
                ben_sd_blend: float = 0.0,
                use_dd_trap_fix: bool = True,
                two_phase_pimc: bool = False) -> Optional[PlaySearchResult]:
    """Pick the legal card with the best likelihood-weighted duplicate score."""
    candidates = legal_cards_to_play(ctx)
    if not candidates:
        return None
    eff_worlds = effective_play_worlds(ctx, num_worlds, adaptive_worlds=adaptive_worlds)
    use_ben_bayes = (
        ben_split_engine is not None
        and ben_bayes_beta > 0.0
        and bool(ctx.calls)
    )
    pool_n = min(64, max(eff_worlds, eff_worlds * 4)) if use_ben_bayes else eff_worlds
    worlds = sample_worlds(ctx, num_worlds=pool_n, seed=seed)
    if use_ben_bayes and worlds:
        worlds = ben_split_engine.score_worlds_bayes_bid(
            ctx,
            worlds,
            num_worlds=eff_worlds,
            bayes_bid_beta=ben_bayes_beta,
            partner_only=ben_bayes_partner_only,
        )
    res = evaluate(
        ctx,
        candidates,
        worlds,
        use_suitc=use_suitc,
        use_quirk=use_quirk,
        sd_evaluator=sd_evaluator,
        sd_lead_weight=sd_lead_weight,
        use_dd_trap_fix=use_dd_trap_fix,
    )
    if (
        res is not None
        and two_phase_pimc
        and len(candidates) >= 3
        and len(ctx.played) < 36
        and len(res.per_card) >= 2
    ):
        # MicroBridge two-phase PIMC: prune dominated plays after Phase 1, then
        # stress-test the top 2-3 close contenders with extra normal + USEINFO=0 worlds.
        ranked_p1 = sorted(
            res.per_card.items(),
            key=lambda kv: (kv[1]["composite_utility"], kv[1]["expected_score"]),
            reverse=True,
        )
        lead_u = float(ranked_p1[0][1]["composite_utility"])
        lead_t = float(ranked_p1[0][1]["expected_declarer_tricks"])
        contenders = [
            c
            for c, st in ranked_p1
            if (lead_u - float(st["composite_utility"])) <= 0.18
            and abs(lead_t - float(st["expected_declarer_tricks"])) <= 0.45
        ][:3]
        if len(contenders) >= 2:
            extra_n = max(eff_worlds, 12)
            n_norm = extra_n // 2
            n_relax = extra_n - n_norm
            extra_worlds: List[Tuple[Dict[Seat, List[Card]], float]] = []
            if n_norm > 0:
                extra_worlds.extend(
                    sample_worlds(ctx, num_worlds=n_norm, seed=seed + 7919, relax_beliefs=False)
                )
            if n_relax > 0:
                extra_worlds.extend(
                    sample_worlds(ctx, num_worlds=n_relax, seed=seed + 15839, relax_beliefs=True)
                )
            if extra_worlds:
                res_p2 = evaluate(
                    ctx,
                    contenders,
                    list(worlds) + extra_worlds,
                    use_suitc=use_suitc,
                    use_quirk=use_quirk,
                    sd_evaluator=sd_evaluator,
                    sd_lead_weight=sd_lead_weight,
                    use_dd_trap_fix=use_dd_trap_fix,
                )
                if res_p2 is not None:
                    res = res_p2
    if (
        res is not None
        and ben_split_engine is not None
        and ben_sd_blend > 0.0
        and len(ctx.played) < 36
        and len(res.per_card) > 1
    ):
        ranked = sorted(
            res.per_card.items(),
            key=lambda kv: kv[1]["composite_utility"],
            reverse=True,
        )
        top_cands = [c for c, _ in ranked[:5]]
        sd_evals = ben_split_engine.evaluate_moves_sd_2ply(ctx, top_cands, worlds)
        if sd_evals:
            from bid.scoring import score_to_imp
            # Blend normalized SD 2-ply expected score (in IMP-like units) with DD composite_utility
            ref_score = sum(v["sd_expected_score"] for v in sd_evals.values()) / len(sd_evals)
            is_decl = _same_side(ctx.to_play, ctx.declarer)
            best_c = res.card
            best_u = -1e9
            for c in top_cands:
                dd_u = float(res.per_card[c]["composite_utility"])
                sd_v = sd_evals[c]
                sd_imp = float(score_to_imp(int(round(sd_v["sd_expected_score"] - ref_score))))
                mp = sd_v["sd_make_probability"] if is_decl else (1.0 - sd_v["sd_make_probability"])
                sd_u = 0.65 * sd_imp + 0.35 * mp
                comb_u = (1.0 - float(ben_sd_blend)) * dd_u + float(ben_sd_blend) * sd_u
                if comb_u > best_u:
                    best_u = comb_u
                    best_c = c
            if best_c != res.card:
                st = res.per_card[best_c]
                res = PlaySearchResult(
                    card=best_c,
                    expected_score=st["expected_score"],
                    make_probability=st["make_probability"],
                    expected_declarer_tricks=st["expected_declarer_tricks"],
                    per_card=res.per_card,
                    num_worlds=res.num_worlds,
                )
    if (
        res is not None
        and ben_split_engine is not None
        and ben_play_prior > 0.0
        and len(res.per_card) > 1
    ):
        probs = ben_split_engine.predict_play_probs(ctx, list(res.per_card.keys()))
        best_c = max(
            res.per_card.items(),
            key=lambda kv: kv[1]["composite_utility"] + float(ben_play_prior) * float(probs.get(kv[0], 0.0)),
        )[0]
        if best_c != res.card:
            st = res.per_card[best_c]
            res = PlaySearchResult(
                card=best_c,
                expected_score=st["expected_score"],
                make_probability=st["make_probability"],
                expected_declarer_tricks=st["expected_declarer_tricks"],
                per_card=res.per_card,
                num_worlds=res.num_worlds,
            )
    return res


def choose_lead(ctx: PlayContext, num_worlds: int = 12,
                seed: int = 2024, use_suitc: bool = False,
                use_quirk: bool = False,
                adaptive_worlds: bool = False,
                sd_evaluator: Optional[Any] = None,
                sd_lead_weight: float = 0.0) -> Optional[PlaySearchResult]:
    """Opening lead (``ctx.trick`` must be empty)."""
    if ctx.trick:
        raise ValueError("choose_lead requires an empty trick")
    return choose_card(
        ctx,
        num_worlds=num_worlds,
        seed=seed,
        use_suitc=use_suitc,
        use_quirk=use_quirk,
        adaptive_worlds=adaptive_worlds,
        sd_evaluator=sd_evaluator,
        sd_lead_weight=sd_lead_weight,
    )
