"""Belief-guided PIMC + BridgeLLM hybrid card-play and bidding agent."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from bid.bridge_llm import BridgeLLMAgent
from bid.bridge_tokenizer import (
    NUM_CALL_ACTIONS,
    action_id_to_call,
    card_to_action_id,
    card_to_id52,
)
from bid.dds import DDSolver
from bid.models import (
    MAX_AUCTION_CALLS,
    Call,
    CallType,
    Card,
    Hand,
    Seat,
    Strain,
    Suit,
    auction_legality_flags,
    is_call_legal,
)
from bid.play_hybrid import (
    PlayContext,
    evaluate as evaluate_worlds,
    infer_shown_voids,
    sample_worlds,
)
from bid.sampling import Deal, PartialState
from bid.scoring import Vulnerability, calculate_contract_score, score_to_imp
from bid.seat_api import contract_of, derive_play, legal_cards


def _infer_shown_voids(played: Sequence[Tuple[Seat, Card]]) -> Dict[Seat, Set[Suit]]:
    """Infer guaranteed suit voids for any seat that failed to follow suit."""
    return infer_shown_voids(played)


def _sample_void_consistent_worlds(
    ctx: PlayContext,
    num_worlds: int,
    voids: Optional[Dict[Seat, Set[Suit]]] = None,
    seed: int = 2024,
) -> List[Tuple[Dict[Seat, List[Card]], float]]:
    """Sample hidden-hand completions respecting observed suit voids."""
    del voids  # Enforced directly inside bid.play_hybrid.sample_worlds
    return sample_worlds(ctx, num_worlds=num_worlds, seed=seed)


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


def _pick_bidder_call(
    bidder: Any,
    hand: Hand,
    history: List[Call],
    seat: Seat,
    dealer: Seat,
    vuln: int,
) -> Call:
    """Query any bidder interface and return a strictly legal Call."""
    call: Optional[Call] = None
    if hasattr(bidder, "best_call"):
        call = bidder.best_call(hand, history, seat, dealer, vuln)
    elif hasattr(bidder, "choose_call"):
        res = bidder.choose_call(hand, history, seat, dealer, vuln)
        call = res[0] if isinstance(res, tuple) else res
    elif hasattr(bidder, "best_action"):
        call = bidder.best_action(hand, history, seat, dealer, vuln)
    elif hasattr(bidder, "actions"):
        cands = bidder.actions(hand, history, seat, dealer, vuln)
        call = cands[0] if cands else None
    last_bid, x_ok, xx_ok = auction_legality_flags(history, seat, dealer)
    if call is None or not is_call_legal(call, last_bid, x_ok, xx_ok):
        return Call(CallType.PASS)
    return call


def _simulate_auction_continuation(
    deal: Deal,
    start_history: Sequence[Call],
    bidder: Any,
    max_calls: int = MAX_AUCTION_CALLS,
) -> List[Call]:
    """Complete a partial auction on ``deal`` using ``bidder``."""
    hist = list(start_history)
    curr = Seat((deal.dealer.value + len(hist)) % 4)
    while len(hist) < max_calls:
        ps = PartialState(curr, deal.hands[curr], hist, deal.dealer, deal.vuln)
        if ps.is_auction_over():
            break
        nxt = _pick_bidder_call(
            bidder, deal.hands[curr], hist, curr, deal.dealer, deal.vuln
        )
        hist.append(nxt)
        curr = Seat((curr.value + 1) % 4)
    return hist


class BridgeLLMHybridAgent:
    """Method-2 hybrid agent: EV bid rollout/priors/beliefs + likelihood-weighted PIMC DDS."""

    def __init__(
        self,
        neural: BridgeLLMAgent,
        num_worlds: int = 8,
        belief_beta: float = 0.0,
        prior_weight: float = 0.0,
        entropy_threshold: float = 0.0,
        oversample_mult: int = 1,
        bid_worlds: int = 0,
        bid_top_k: int = 3,
        bid_entropy_threshold: float = 0.35,
        bid_min_prob: float = 0.08,
        continuation_bidder: Optional[Any] = None,
        seed: int = 2024,
        name: str = "BridgeLLMHybrid",
    ):
        self.neural = neural
        self.num_worlds = int(num_worlds)
        self.belief_beta = float(belief_beta)
        self.prior_weight = float(prior_weight)
        self.entropy_threshold = float(entropy_threshold)
        self.oversample_mult = max(1, int(oversample_mult))
        self.bid_worlds = max(0, int(bid_worlds))
        self.bid_top_k = max(1, int(bid_top_k))
        self.bid_entropy_threshold = float(bid_entropy_threshold)
        self.bid_min_prob = float(bid_min_prob)
        self.continuation_bidder = continuation_bidder
        self.seed = int(seed)
        self.name = name

    @classmethod
    def from_checkpoint(
        cls,
        path: str,
        device: Optional[Any] = None,
        temperature: float = 0.0,
        num_worlds: int = 8,
        belief_beta: float = 0.0,
        prior_weight: float = 0.0,
        entropy_threshold: float = 0.0,
        oversample_mult: int = 1,
        bid_worlds: int = 0,
        bid_top_k: int = 3,
        bid_entropy_threshold: float = 0.35,
        bid_min_prob: float = 0.08,
        continuation_bidder: Optional[Any] = None,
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
            bid_worlds=bid_worlds,
            bid_top_k=bid_top_k,
            bid_entropy_threshold=bid_entropy_threshold,
            bid_min_prob=bid_min_prob,
            continuation_bidder=continuation_bidder,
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
        hist_list = list(history)
        neural_call, info = self.neural.choose_call(hand, hist_list, seat, dealer, vuln)
        if self.bid_worlds <= 0:
            return neural_call, info
        if (
            float(info.get("entropy", 0.0)) < self.bid_entropy_threshold
            and float(info.get("prob", 0.0)) >= 0.85
        ):
            return neural_call, info

        raw_cards = list(hand.cards) if hasattr(hand, "cards") else list(hand)
        if len(raw_cards) != 13:
            return neural_call, info

        last_bid, x_ok, xx_ok = auction_legality_flags(hist_list, seat, dealer)
        policy_probs = info["policy_probs"]
        scored_aids = sorted(
            range(NUM_CALL_ACTIONS),
            key=lambda a: float(policy_probs[a].item()),
            reverse=True,
        )
        candidates: List[Call] = []
        cand_probs: Dict[Call, float] = {}
        for aid in scored_aids:
            c = action_id_to_call(aid)
            if not is_call_legal(c, last_bid, x_ok, xx_ok):
                continue
            p = float(policy_probs[aid].item())
            if c == neural_call or (p >= self.bid_min_prob and len(candidates) < self.bid_top_k):
                if c not in cand_probs:
                    candidates.append(c)
                    cand_probs[c] = p
            if len(candidates) >= self.bid_top_k and neural_call in cand_probs:
                break
        if neural_call not in cand_probs:
            candidates.insert(0, neural_call)
            cand_probs[neural_call] = float(info.get("prob", 0.0))
        candidates = candidates[: self.bid_top_k]
        if neural_call not in candidates and candidates:
            candidates[-1] = neural_call
        if len(candidates) < 2:
            return neural_call, info

        ctx = PlayContext(
            known_hands={seat: raw_cards},
            to_play=seat,
            level=1,
            strain=Strain.NT,
            declarer=seat,
            vuln=vuln,
            calls=hist_list,
            dealer=dealer,
        )
        sampled_worlds = sample_worlds(
            ctx,
            num_worlds=self.bid_worlds,
            seed=self.seed + len(hist_list) * 37,
            oversample_mult=60,
            belief_probs=info.get("belief_probs"),
            belief_beta=self.belief_beta,
        )
        if not sampled_worlds:
            return neural_call, info

        cont_bidder = self.continuation_bidder if self.continuation_bidder is not None else self.neural
        dd_cache: Dict[Tuple[int, Strain, Seat], int] = {}
        acc: Dict[Call, Dict[str, float]] = {
            c: {"weight": 0.0, "score": 0.0, "imp": 0.0, "win": 0.0}
            for c in candidates
        }

        for w_idx, (world_map, w_raw) in enumerate(sampled_worlds):
            weight = max(1e-6, float(w_raw))
            deal = Deal(
                hands={s: Hand(cards) for s, cards in world_map.items()},
                dealer=dealer,
                vuln=vuln,
            )
            world_scores: Dict[Call, int] = {}
            for c in candidates:
                final_hist = _simulate_auction_continuation(
                    deal, hist_list + [c], cont_bidder
                )
                con = contract_of(final_hist, dealer, vuln)
                if con is None:
                    world_scores[c] = 0
                    continue
                lvl, st, decl, dbl = con
                key = (w_idx, st, decl)
                if key not in dd_cache:
                    dd_cache[key] = int(DDSolver.get_tricks(deal, st, decl))
                tricks = dd_cache[key]
                is_vul = Vulnerability.is_vulnerable(vuln, decl)
                decl_score = calculate_contract_score(
                    level=lvl,
                    strain=st,
                    doubled=dbl,
                    is_vulnerable=is_vul,
                    tricks_taken=tricks,
                )
                world_scores[c] = decl_score if decl in (seat, seat.partner) else -decl_score

            base_score = world_scores[neural_call]
            for c in candidates:
                sc = world_scores[c]
                imp_diff = float(score_to_imp(sc - base_score))
                win = 1.0 if sc >= base_score else 0.0
                b = acc[c]
                b["weight"] += weight
                b["score"] += weight * sc
                b["imp"] += weight * imp_diff
                b["win"] += weight * win

        per_cand_stats: Dict[str, Dict[str, float]] = {}
        for c in candidates:
            denom = max(1e-8, acc[c]["weight"])
            per_cand_stats[str(c)] = {
                "prob": cand_probs.get(c, 0.0),
                "ev_score": acc[c]["score"] / denom,
                "ev_imp": acc[c]["imp"] / denom,
                "win_rate": acc[c]["win"] / denom,
            }

        best_call = max(
            candidates,
            key=lambda c: (
                per_cand_stats[str(c)]["ev_imp"],
                per_cand_stats[str(c)]["ev_score"],
                per_cand_stats[str(c)]["prob"],
            ),
        )
        return best_call, {
            **info,
            "source": "bridge_llm_bid_ev",
            "bid_ev": per_cand_stats,
        }

    def actions(
        self,
        hand: Any,
        history: Any,
        my_seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> List[Any]:
        call, _ = self.choose_call(hand, history, my_seat, dealer, vuln)
        return [call]

    def best_action(
        self,
        hand: Any,
        history: Any,
        my_seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> Any:
        call, _ = self.choose_call(hand, history, my_seat, dealer, vuln)
        return call

    def bid_with_explanation(
        self,
        hand: Any,
        history: Any,
        my_seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> Any:
        """Return a Brill-syntax `BidResultWithExplanation` preserving EV metadata."""
        from bid.bid_result import BidResultWithExplanation

        hist_list = list(history)
        call, info = self.choose_call(hand, hist_list, my_seat, dealer, vuln)
        extra: Dict[str, Any] = {
            "source": info.get("source"),
            "action_id": info.get("action_id"),
            "prob": info.get("prob"),
            "expected_imp": info.get("expected_imp"),
            "entropy": info.get("entropy"),
        }
        if "bid_ev" in info:
            extra["bid_ev"] = info["bid_ev"]
        return BidResultWithExplanation.from_auction_meaning(
            call,
            hist_list,
            my_seat,
            dealer=dealer,
            vuln=vuln,
            rule_id="BRIDGE_LLM_EV" if info.get("source") == "bridge_llm_bid_ev" else "BRIDGE_LLM",
            extra_raw=extra,
        )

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
        eff_oversample = max(60, self.oversample_mult * 10) if self.oversample_mult > 1 else 60
        weighted_worlds = sample_worlds(
            ctx,
            num_worlds=self.num_worlds,
            seed=self.seed + len(played_list) * 31,
            oversample_mult=eff_oversample,
            belief_probs=info["belief_probs"],
            belief_beta=self.belief_beta,
        )

        res = evaluate_worlds(ctx, legal, weighted_worlds)
        if res is None or not res.per_card:
            return neural_card, {**info, "source": "bridge_llm_fast"}

        if self.prior_weight == 0.0:
            best_card = res.card if res.card in legal else neural_card
        else:
            policy_probs = info["policy_probs"]  # [90]
            best_card = max(
                res.per_card.keys(),
                key=lambda c: float(
                    res.per_card[c].get(
                        "composite_utility", res.per_card[c]["expected_score"]
                    )
                )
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
