"""Belief-guided PIMC + BridgeLLM hybrid card-play and bidding agent."""
from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from bid.bridge_llm import BridgeLLMAgent
from bid.bridge_tokenizer import card_to_action_id, card_to_id52
from bid.models import Card, Rank, Seat, Suit
from bid.play_hybrid import (
    PlayContext,
    auction_log_likelihood,
    evaluate as evaluate_worlds,
    play_log_likelihood,
    sample_worlds,
)
from bid.seat_api import derive_play, legal_cards


_ALL_CARDS: Tuple[Card, ...] = tuple(
    Card(suit, Rank(rank))
    for suit in Suit
    for rank in range(2, 15)
)


def _infer_shown_voids(played: Sequence[Tuple[Seat, Card]]) -> Dict[Seat, Set[Suit]]:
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


def _sample_void_consistent_worlds(
    ctx: PlayContext,
    num_worlds: int,
    voids: Dict[Seat, Set[Suit]],
    seed: int = 2024,
) -> List[Tuple[Dict[Seat, List[Card]], float]]:
    """Sample hidden-hand completions that respect observed suit voids."""
    has_voids = any(bool(v) for v in voids.values())
    if not has_voids:
        return sample_worlds(ctx, num_worlds=num_worlds, seed=seed)

    rng = random.Random(seed)
    played_by_seat: Dict[Seat, List[Card]] = {s: [] for s in Seat}
    for s, c in ctx.played:
        played_by_seat[s].append(c)

    known = {seat: list(cards) for seat, cards in ctx.known_hands.items()}
    hidden = [seat for seat in Seat if seat not in known]
    known_cards = {card for cards in known.values() for card in cards}
    hidden_played = {card for seat in hidden for card in played_by_seat[seat]}
    unseen = [
        card
        for card in _ALL_CARDS
        if card not in known_cards and card not in hidden_played
    ]
    need = {seat: 13 - len(played_by_seat[seat]) for seat in hidden}
    if sum(need.values()) != len(unseen):
        return sample_worlds(ctx, num_worlds=num_worlds, seed=seed)

    visible_known = set(ctx.known_hands)

    def _score_world(world_map: Dict[Seat, List[Card]]) -> float:
        return auction_log_likelihood(
            world_map, ctx.calls, ctx.dealer
        ) + play_log_likelihood(
            world_map,
            ctx.strain,
            ctx.played,
            declarer=ctx.declarer,
            calls=ctx.calls,
            dealer=ctx.dealer,
            visible=visible_known,
            actor=ctx.to_play,
        )

    # Group unseen cards by constrainedness: suits banned in more hidden seats first.
    suit_ban_count = {
        suit: sum(1 for seat in hidden if suit in voids.get(seat, ()))
        for suit in Suit
    }
    raw_worlds: List[Tuple[Dict[Seat, List[Card]], float]] = []
    max_attempts = max(num_worlds * 8, 64)
    for _ in range(max_attempts):
        if len(raw_worlds) >= num_worlds:
            break
        pool = list(unseen)
        rng.shuffle(pool)
        # Most-constrained cards placed first so unconstrained fillers never steal slots.
        pool.sort(key=lambda c: -suit_ban_count[c.suit])

        rem = dict(need)
        assigned: Dict[Seat, List[Card]] = {seat: [] for seat in hidden}
        valid = True
        for card in pool:
            eligible = [
                seat
                for seat in hidden
                if rem[seat] > 0 and card.suit not in voids.get(seat, ())
            ]
            if not eligible:
                valid = False
                break
            weights = [rem[seat] for seat in eligible]
            chosen = rng.choices(eligible, weights=weights, k=1)[0]
            assigned[chosen].append(card)
            rem[chosen] -= 1

        if valid:
            world: Dict[Seat, List[Card]] = {
                seat: list(cards) for seat, cards in known.items()
            }
            for seat in hidden:
                world[seat] = list(played_by_seat[seat]) + assigned[seat]
            raw_worlds.append((world, _score_world(world)))

    if len(raw_worlds) < num_worlds:
        fallback = sample_worlds(
            ctx, num_worlds=num_worlds - len(raw_worlds), seed=seed + 997
        )
        for world, _ in fallback:
            raw_worlds.append((world, _score_world(world)))

    best = max((score for _, score in raw_worlds), default=0.0)
    scale = 0.7 if ctx.calls else 0.45
    floor = -8.0 if ctx.calls else -6.0
    return [
        (world, math.exp(max(floor, min(0.0, (score - best) * scale))))
        for world, score in raw_worlds
    ]


def _full_13_cards(
    visible_cards: Sequence[Card], played_for_seat: Sequence[Card]
) -> List[Card]:
    """Combine remaining and played cards into an order-preserving deduplicated hand."""
    out: List[Card] = []
    seen = set()
    for c in list(played_for_seat) + list(visible_cards):
        if c not in seen:
            out.append(c)
            seen.add(c)
    return out


class BridgeLLMHybridAgent:
    """Method-2 hybrid agent: neural bidding/priors/beliefs + likelihood-weighted PIMC DDS."""

    def __init__(
        self,
        neural: BridgeLLMAgent,
        num_worlds: int = 8,
        belief_beta: float = 0.35,
        prior_weight: float = 2.0,
        entropy_threshold: float = 0.0,
        oversample_mult: int = 3,
        seed: int = 2024,
        name: str = "BridgeLLMHybrid",
    ):
        self.neural = neural
        self.num_worlds = int(num_worlds)
        self.belief_beta = float(belief_beta)
        self.prior_weight = float(prior_weight)
        self.entropy_threshold = float(entropy_threshold)
        self.oversample_mult = max(1, int(oversample_mult))
        self.seed = int(seed)
        self.name = name

    @classmethod
    def from_checkpoint(
        cls,
        path: str,
        device: Optional[Any] = None,
        temperature: float = 0.0,
        num_worlds: int = 8,
        belief_beta: float = 0.35,
        prior_weight: float = 2.0,
        entropy_threshold: float = 0.0,
        oversample_mult: int = 3,
        seed: int = 2024,
        name: str = "BridgeLLMHybrid",
    ) -> "BridgeLLMHybridAgent":
        neural = BridgeLLMAgent.from_checkpoint(
            path, device=device, temperature=temperature
        )
        return cls(
            neural=neural,
            num_worlds=num_worlds,
            belief_beta=belief_beta,
            prior_weight=prior_weight,
            entropy_threshold=entropy_threshold,
            oversample_mult=oversample_mult,
            seed=seed,
            name=name,
        )

    def choose_call(
        self,
        hand: Any,
        history: Any,
        seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> Tuple[Any, Dict[str, Any]]:
        return self.neural.choose_call(hand, history, seat, dealer, vuln)

    def actions(
        self,
        hand: Any,
        history: Any,
        my_seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> List[Any]:
        return self.neural.actions(hand, history, my_seat, dealer, vuln)

    def best_action(
        self,
        hand: Any,
        history: Any,
        my_seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> Any:
        return self.neural.best_action(hand, history, my_seat, dealer, vuln)

    def choose_card(
        self,
        hand: Any,
        played: Any,
        calls: Any,
        to_play: Seat,
        dealer: Seat,
        declarer: Seat,
        level: int,
        strain: Any,
        doubled: int = 0,
        vuln: int = 0,
        dummy_cards: Any = None,
        viewer: Optional[Seat] = None,
    ) -> Tuple[Card, Dict[str, Any]]:
        neural_card, info = self.neural.choose_card(
            hand=hand,
            played=played,
            calls=calls,
            to_play=to_play,
            dealer=dealer,
            declarer=declarer,
            level=level,
            strain=strain,
            doubled=doubled,
            vuln=vuln,
            dummy_cards=dummy_cards,
            viewer=viewer,
        )

        played_list: List[Tuple[Seat, Card]] = list(played)
        played_by_seat: Dict[Seat, List[Card]] = {s: [] for s in Seat}
        for s, c in played_list:
            played_by_seat[s].append(c)

        raw_cards = list(hand.cards) if hasattr(hand, "cards") else list(hand)
        played_here = set(played_by_seat[to_play])
        rem_cards = [c for c in raw_cards if c not in played_here]
        _, trick = derive_play([c for _, c in played_list], declarer, strain)
        legal = legal_cards(rem_cards, trick)
        if neural_card not in legal and legal:
            neural_card = legal[0]

        if (
            len(legal) <= 1
            or self.num_worlds <= 0
            or float(info.get("entropy", 0.0)) < self.entropy_threshold
        ):
            return neural_card, {**info, "source": "bridge_llm_fast"}

        full_self = _full_13_cards(rem_cards, played_by_seat[to_play])
        if len(full_self) != 13:
            return neural_card, {**info, "source": "bridge_llm_fast"}

        known_hands: Dict[Seat, List[Card]] = {to_play: full_self}
        dummy_seat = declarer.partner
        other_seat: Optional[Seat] = None
        if to_play == dummy_seat:
            other_seat = declarer
        elif len(played_list) > 0 or to_play == declarer:
            other_seat = dummy_seat

        if other_seat is not None and dummy_cards is not None:
            raw_other = (
                list(dummy_cards.cards)
                if hasattr(dummy_cards, "cards")
                else list(dummy_cards)
            )
            full_other = _full_13_cards(raw_other, played_by_seat[other_seat])
            if len(full_other) == 13:
                known_hands[other_seat] = full_other

        ctx = PlayContext(
            known_hands=known_hands,
            to_play=to_play,
            level=level,
            strain=strain,
            declarer=declarer,
            doubled=doubled,
            vuln=vuln,
            calls=list(calls),
            dealer=dealer,
            played=played_list,
            trick=trick,
        )
        pool_n = max(self.num_worlds, self.num_worlds * self.oversample_mult)
        voids = _infer_shown_voids(played_list)
        sampled = _sample_void_consistent_worlds(
            ctx,
            num_worlds=pool_n,
            voids=voids,
            seed=self.seed + len(played_list) * 31,
        )

        belief_probs = info["belief_probs"]  # [52, 4] relative to to_play
        hidden_seats = [s for s in Seat if s not in known_hands]
        played_sets = {s: set(played_by_seat[s]) for s in hidden_seats}

        ll_nns: List[float] = []
        for world, _ in sampled:
            ll_nn = 0.0
            for s in hidden_seats:
                rel = (s.value - to_play.value) % 4
                p_set = played_sets[s]
                for card in world[s]:
                    if card in p_set:
                        continue
                    prob = float(belief_probs[card_to_id52(card), rel].item())
                    ll_nn += math.log(max(1e-4, prob))
            ll_nns.append(ll_nn)

        best_ll_nn = max(ll_nns, default=0.0)
        weighted_worlds = sorted(
            [
                (
                    world,
                    float(w_heur)
                    * math.exp(max(-8.0, min(0.0, self.belief_beta * (ll_nn - best_ll_nn)))),
                )
                for (world, w_heur), ll_nn in zip(sampled, ll_nns)
            ],
            key=lambda item: item[1],
            reverse=True,
        )[: self.num_worlds]

        res = evaluate_worlds(ctx, legal, weighted_worlds)
        if res is None or not res.per_card:
            return neural_card, {**info, "source": "bridge_llm_fast"}

        policy_probs = info["policy_probs"]  # [90]
        best_card = max(
            res.per_card.keys(),
            key=lambda c: res.per_card[c]["expected_score"]
            + self.prior_weight
            * math.log(max(1e-4, float(policy_probs[card_to_action_id(c)].item()))),
        )
        if best_card not in legal:
            best_card = res.card if res.card in legal else neural_card

        stats = res.per_card.get(best_card, {})
        out_info = {
            **info,
            "source": "bridge_llm_hybrid",
            "num_worlds": res.num_worlds,
            "hybrid_expected_score": float(stats.get("expected_score", 0.0)),
            "hybrid_expected_tricks": float(stats.get("expected_declarer_tricks", 0.0)),
        }
        return best_card, out_info
