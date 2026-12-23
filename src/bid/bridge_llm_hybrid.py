"""Belief-guided PIMC + BridgeLLM hybrid card-play and bidding agent."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import torch
import torch.nn.functional as F

from bid.bridge_llm import BridgeLLMAgent
from bid.bridge_tokenizer import (
    NUM_CALL_ACTIONS,
    action_id_to_call,
    call_to_action_id,
    card_to_action_id,
    card_to_id52,
    encode_bidding_state,
    infer_auction_alerts,
    legal_bidding_mask,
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
    effective_play_worlds,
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


def _expected_contract_score_from_probs(
    probs_14: Sequence[float],
    level: int,
    strain: Strain,
    doubled: int,
    is_vul: bool,
) -> float:
    """Compute nonlinear expected declarer duplicate score from 14 trick probs."""
    total = 0.0
    for k in range(14):
        p = float(probs_14[k])
        if p > 0.0:
            total += p * calculate_contract_score(
                level=level,
                strain=strain,
                doubled=doubled,
                is_vulnerable=is_vul,
                tricks_taken=k,
            )
    return total


def bayes_bid_reweight_worlds(
    neural: Any,
    ctx: PlayContext,
    weighted_worlds: Sequence[Tuple[Dict[Seat, List[Card]], float]],
    num_worlds: int,
    bayes_bid_beta: float,
    min_prob: float = 0.02,
    batch_size: int = 256,
) -> List[Tuple[Dict[Seat, List[Card]], float]]:
    """Reweight/filter worlds using BridgeLLM's generative bid log-likelihood.

    Scores each candidate world ``w`` by summing
    ``log(max(min_prob, P(a_t | hand_{w,s_t}, history_{<t})))`` across all
    observed auction calls made by hidden seats (not in ``ctx.known_hands``),
    then selects the top ``num_worlds`` by
    ``log(sym_w) + bayes_bid_beta * ll_bids``.
    """
    if (
        bayes_bid_beta <= 0.0
        or not weighted_worlds
        or not ctx.calls
        or num_worlds <= 0
    ):
        return list(weighted_worlds[:num_worlds])

    model = getattr(neural, "model", None)
    device = getattr(neural, "device", None)
    if model is None or device is None:
        return list(weighted_worlds[:num_worlds])

    calls_list = list(ctx.calls)
    use_alerts = bool(getattr(model.cfg, "use_auto_alerts", False))
    max_len = int(model.cfg.max_seq_len)
    alerts_full = (
        infer_auction_alerts(calls_list, dealer=ctx.dealer, vuln=ctx.vuln)
        if use_alerts
        else None
    )

    hidden_steps: List[Tuple[int, Seat, int, torch.Tensor, List[Call], Optional[List[Optional[str]]]]] = []
    for t, call_t in enumerate(calls_list):
        seat_t = Seat((ctx.dealer.value + t) % 4)
        if seat_t in ctx.known_hands:
            continue
        try:
            aid = call_to_action_id(call_t)
        except ValueError:
            continue
        hist_prefix = calls_list[:t]
        mask_t = legal_bidding_mask(hist_prefix, seat_t, ctx.dealer)
        alerts_prefix = alerts_full[:t] if (alerts_full is not None and t > 0) else None
        hidden_steps.append((t, seat_t, aid, mask_t, hist_prefix, alerts_prefix))

    if not hidden_steps:
        return list(weighted_worlds[:num_worlds])

    seq_ids_list: List[List[int]] = []
    masks_list: List[torch.Tensor] = []
    meta: List[Tuple[int, int]] = []  # (world_idx, action_id)
    for w_idx, (world_map, _) in enumerate(weighted_worlds):
        for _, seat_t, aid, mask_t, hist_prefix, alerts_prefix in hidden_steps:
            cards_s = world_map.get(seat_t)
            if not cards_s:
                continue
            toks = encode_bidding_state(
                hand=cards_s,
                history=hist_prefix,
                seat=seat_t,
                dealer=ctx.dealer,
                vuln=ctx.vuln,
                alerts=alerts_prefix,
                auto_alerts=False,
                max_seq_len=max_len,
            )
            seq_ids_list.append(toks)
            masks_list.append(mask_t)
            meta.append((w_idx, aid))

    if not seq_ids_list:
        return list(weighted_worlds[:num_worlds])

    ll_bids = [0.0] * len(weighted_worlds)
    was_training = model.training
    model.eval()
    try:
        with torch.no_grad():
            for start in range(0, len(seq_ids_list), max(1, batch_size)):
                end = min(len(seq_ids_list), start + max(1, batch_size))
                chunk_seqs = seq_ids_list[start:end]
                chunk_lens = [len(s) for s in chunk_seqs]
                max_t = max(chunk_lens)
                inp = torch.zeros((end - start, max_t), dtype=torch.long, device=device)
                for row, s in enumerate(chunk_seqs):
                    inp[row, : len(s)] = torch.tensor(s, dtype=torch.long, device=device)
                lens_t = torch.tensor(chunk_lens, dtype=torch.long, device=device)
                mask_b = torch.stack(masks_list[start:end], dim=0).to(device)
                out = model.forward(inp, seq_lens=lens_t, return_lm=False)
                masked_logits = model.mask_policy_logits(out["policy_logits"], mask_b)
                probs = F.softmax(masked_logits, dim=-1).cpu()
                for row in range(end - start):
                    w_idx, aid = meta[start + row]
                    p_val = float(probs[row, aid].item())
                    ll_bids[w_idx] += math.log(max(min_prob, p_val))
    finally:
        if was_training:
            model.train()

    scored: List[Tuple[float, Dict[Seat, List[Card]]]] = []
    for w_idx, (world_map, w_raw) in enumerate(weighted_worlds):
        comb = math.log(max(1e-6, float(w_raw))) + float(bayes_bid_beta) * ll_bids[w_idx]
        scored.append((comb, world_map))

    scored.sort(key=lambda item: item[0], reverse=True)
    top = scored[:num_worlds]
    best = top[0][0]
    return [
        (w_map, math.exp(max(-6.0, min(0.0, comb - best))))
        for comb, w_map in top
    ]


def jepa_reweight_worlds(
    neural: Any,
    ctx: PlayContext,
    weighted_worlds: Sequence[Tuple[Dict[Seat, List[Card]], float]],
    num_worlds: int,
    jepa_pred: Optional[torch.Tensor],
    jepa_beta: float,
    viewer: Optional[Seat] = None,
) -> List[Tuple[Dict[Seat, List[Card]], float]]:
    """Reweight/filter candidate worlds via joint 4-hand JEPA deal embedding similarity.

    Encodes all ``M`` candidate worlds into ``[M, 52]`` relative to ``viewer``
    (defaulting to ``ctx.to_play``, ``0=ME, 1=LHO, 2=PART, 3=RHO``) and runs
    ``model.encode_deal`` in a single fast MLP pass (<0.1ms), ranking worlds by
    ``log(sym_w) + jepa_beta * z_score(cos_sim)``.
    """
    if (
        jepa_beta <= 0.0
        or jepa_pred is None
        or not weighted_worlds
        or num_worlds <= 0
    ):
        return list(weighted_worlds[:num_worlds])

    model = getattr(neural, "model", None)
    if model is None or getattr(model, "deal_encoder", None) is None:
        return list(weighted_worlds[:num_worlds])

    viewer_seat = viewer if viewer is not None else ctx.to_play
    viewer_val = int(viewer_seat.value)
    n_w = len(weighted_worlds)
    bt = torch.zeros((n_w, 52), dtype=torch.long)
    for w_i, (world_map, _) in enumerate(weighted_worlds):
        for seat, cards in world_map.items():
            rel = (int(seat.value) - viewer_val) % 4
            for card in cards:
                bt[w_i, card_to_id52(card)] = rel

    was_training = model.training
    model.eval()
    try:
        with torch.no_grad():
            z_worlds = F.normalize(model.encode_deal(bt).float().cpu(), dim=-1)
            z_pred = F.normalize(jepa_pred.detach().float().cpu().view(1, -1), dim=-1)
            cos_sims = (z_worlds * z_pred).sum(dim=-1).tolist()
    finally:
        if was_training:
            model.train()

    if len(cos_sims) >= 2:
        mu = sum(cos_sims) / len(cos_sims)
        var = sum((c - mu) ** 2 for c in cos_sims) / len(cos_sims)
        sd = math.sqrt(var)
        if sd > 1e-6:
            z_scores = [max(-3.0, min(3.0, (c - mu) / sd)) for c in cos_sims]
        else:
            z_scores = [0.0 for _ in cos_sims]
    else:
        z_scores = [0.0 for _ in cos_sims]

    scored: List[Tuple[float, Dict[Seat, List[Card]]]] = []
    for w_i, (world_map, w_raw) in enumerate(weighted_worlds):
        comb = math.log(max(1e-6, float(w_raw))) + float(jepa_beta) * float(z_scores[w_i])
        scored.append((comb, world_map))
    scored.sort(key=lambda item: item[0], reverse=True)
    top = scored[:num_worlds]
    best = top[0][0]
    return [
        (w_map, math.exp(max(-6.0, min(0.0, comb - best))))
        for comb, w_map in top
    ]


class BridgeLLMHybridAgent:
    """Method-2 hybrid agent: EV bid rollout/priors/beliefs + likelihood-weighted PIMC DDS."""

    def __init__(
        self,
        neural: BridgeLLMAgent,
        num_worlds: int = 8,
        belief_beta: float = 0.0,
        bayes_bid_beta: float = 0.0,
        bayes_max_ply: int = 8,
        jepa_beta: float = 0.0,
        prior_weight: float = 0.0,
        entropy_threshold: float = 0.0,
        oversample_mult: int = 1,
        bid_worlds: int = 0,
        bid_top_k: int = 3,
        bid_entropy_threshold: float = 0.35,
        bid_min_prob: float = 0.08,
        continuation_bidder: Optional[Any] = None,
        sd_evaluator: Optional[Any] = None,
        sd_blend: float = 1.0,
        sd_lead_weight: float = 0.0,
        use_suitc: bool = True,
        use_quirk: bool = False,
        adaptive_worlds: bool = False,
        seed: int = 2024,
        name: str = "BridgeLLMHybrid",
    ):
        self.neural = neural
        self.num_worlds = int(num_worlds)
        self.belief_beta = float(belief_beta)
        self.bayes_bid_beta = float(bayes_bid_beta)
        self.bayes_max_ply = int(bayes_max_ply)
        self.jepa_beta = float(jepa_beta)
        self.prior_weight = float(prior_weight)
        self.entropy_threshold = float(entropy_threshold)
        self.oversample_mult = max(1, int(oversample_mult))
        self.bid_worlds = max(0, int(bid_worlds))
        self.bid_top_k = max(1, int(bid_top_k))
        self.bid_entropy_threshold = float(bid_entropy_threshold)
        self.bid_min_prob = float(bid_min_prob)
        self.continuation_bidder = continuation_bidder
        self.sd_evaluator = sd_evaluator
        self.sd_blend = max(0.0, min(1.0, float(sd_blend)))
        self.sd_lead_weight = float(sd_lead_weight)
        self.use_suitc = bool(use_suitc)
        self.use_quirk = bool(use_quirk)
        self.adaptive_worlds = bool(adaptive_worlds)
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
        bayes_bid_beta: float = 0.0,
        bayes_max_ply: int = 8,
        jepa_beta: float = 0.0,
        prior_weight: float = 0.0,
        entropy_threshold: float = 0.0,
        oversample_mult: int = 1,
        bid_worlds: int = 0,
        bid_top_k: int = 3,
        bid_entropy_threshold: float = 0.35,
        bid_min_prob: float = 0.08,
        continuation_bidder: Optional[Any] = None,
        sd_evaluator: Optional[Any] = None,
        sd_ckpt: Optional[str] = None,
        sd_blend: float = 1.0,
        sd_lead_weight: float = 0.0,
        use_suitc: bool = True,
        use_quirk: bool = False,
        adaptive_worlds: bool = False,
        seed: int = 2024,
        name: str = "BridgeLLMHybrid",
    ) -> "BridgeLLMHybridAgent":
        neural = BridgeLLMAgent.from_checkpoint(
            path, device=device, temperature=temperature
        )
        if sd_evaluator is None and sd_ckpt:
            from bid.single_dummy_nn import SingleDummyContractEvaluator

            sd_dev = device if device is not None else neural.device
            sd_evaluator = SingleDummyContractEvaluator.from_checkpoint(sd_ckpt, device=sd_dev)
        return cls(
            neural=neural,
            num_worlds=num_worlds,
            belief_beta=belief_beta,
            bayes_bid_beta=bayes_bid_beta,
            bayes_max_ply=bayes_max_ply,
            jepa_beta=jepa_beta,
            prior_weight=prior_weight,
            entropy_threshold=entropy_threshold,
            oversample_mult=oversample_mult,
            bid_worlds=bid_worlds,
            bid_top_k=bid_top_k,
            bid_entropy_threshold=bid_entropy_threshold,
            bid_min_prob=bid_min_prob,
            continuation_bidder=continuation_bidder,
            sd_evaluator=sd_evaluator,
            sd_blend=sd_blend,
            sd_lead_weight=sd_lead_weight,
            use_suitc=use_suitc,
            use_quirk=use_quirk,
            adaptive_worlds=adaptive_worlds,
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
        use_jepa_bid = self.jepa_beta > 0.0 and info.get("jepa_pred") is not None
        pool_n = (
            min(48, max(self.bid_worlds, self.bid_worlds * 4))
            if use_jepa_bid
            else (
                min(24, max(self.bid_worlds, self.bid_worlds * 2))
                if self.bayes_bid_beta > 0.0 and hist_list
                else self.bid_worlds
            )
        )
        sampled_worlds = sample_worlds(
            ctx,
            num_worlds=pool_n,
            seed=self.seed + len(hist_list) * 37,
            oversample_mult=60,
            belief_probs=info.get("belief_probs"),
            belief_beta=self.belief_beta,
        )
        if use_jepa_bid and sampled_worlds:
            sampled_worlds = jepa_reweight_worlds(
                self.neural,
                ctx,
                sampled_worlds,
                num_worlds=self.bid_worlds if self.bayes_bid_beta <= 0.0 else min(24, max(self.bid_worlds, self.bid_worlds * 2)),
                jepa_pred=info.get("jepa_pred"),
                jepa_beta=self.jepa_beta,
            )
        if self.bayes_bid_beta > 0.0 and hist_list and sampled_worlds:
            sampled_worlds = bayes_bid_reweight_worlds(
                self.neural,
                ctx,
                sampled_worlds,
                num_worlds=self.bid_worlds,
                bayes_bid_beta=self.bayes_bid_beta,
            )
        if not sampled_worlds:
            return neural_call, info

        cont_bidder = self.continuation_bidder if self.continuation_bidder is not None else self.neural
        use_sd = self.sd_evaluator is not None and self.sd_blend > 0.0
        use_dd = (not use_sd) or self.sd_blend < 1.0

        deals: List[Deal] = [
            Deal(
                hands={s: Hand(cards) for s, cards in world_map.items()},
                dealer=dealer,
                vuln=vuln,
            )
            for world_map, _ in sampled_worlds
        ]
        world_contracts: List[Dict[Call, Optional[Tuple[int, Strain, Seat, int]]]] = []
        unique_sd_keys: Dict[Tuple[int, int, Strain, Seat, int], int] = {}
        sd_deals: List[Deal] = []
        sd_levels: List[int] = []
        sd_strains: List[Strain] = []
        sd_declarers: List[Seat] = []
        sd_dbls: List[int] = []

        for w_idx, deal in enumerate(deals):
            c_map: Dict[Call, Optional[Tuple[int, Strain, Seat, int]]] = {}
            for c in candidates:
                final_hist = _simulate_auction_continuation(
                    deal, hist_list + [c], cont_bidder
                )
                con = contract_of(final_hist, dealer, vuln)
                c_map[c] = con
                if con is not None and use_sd:
                    lvl, st, decl, dbl = con
                    sd_key = (w_idx, lvl, st, decl, dbl)
                    if sd_key not in unique_sd_keys:
                        unique_sd_keys[sd_key] = len(sd_deals)
                        sd_deals.append(deal)
                        sd_levels.append(lvl)
                        sd_strains.append(st)
                        sd_declarers.append(decl)
                        sd_dbls.append(dbl)
            world_contracts.append(c_map)

        sd_score_cache: Dict[Tuple[int, int, Strain, Seat, int], float] = {}
        if use_sd and sd_deals:
            _, trick_probs = self.sd_evaluator.predict_lead_and_tricks(
                sd_deals, sd_levels, sd_strains, sd_declarers, sd_dbls
            )
            tp_cpu = trick_probs.detach().cpu().tolist()
            for sd_key, row_i in unique_sd_keys.items():
                _, lvl, st, decl, dbl = sd_key
                is_vul = Vulnerability.is_vulnerable(vuln, decl)
                sd_score_cache[sd_key] = _expected_contract_score_from_probs(
                    tp_cpu[row_i], lvl, st, dbl, is_vul
                )

        dd_cache: Dict[Tuple[int, Strain, Seat], int] = {}
        acc: Dict[Call, Dict[str, float]] = {
            c: {"weight": 0.0, "score": 0.0, "imp": 0.0, "win": 0.0}
            for c in candidates
        }

        for w_idx, (_, w_raw) in enumerate(sampled_worlds):
            weight = max(1e-6, float(w_raw))
            deal = deals[w_idx]
            c_map = world_contracts[w_idx]
            world_scores: Dict[Call, float] = {}
            for c in candidates:
                con = c_map[c]
                if con is None:
                    world_scores[c] = 0.0
                    continue
                lvl, st, decl, dbl = con
                decl_score = 0.0
                if use_sd:
                    sd_val = sd_score_cache[(w_idx, lvl, st, decl, dbl)]
                    if use_dd:
                        key = (w_idx, st, decl)
                        if key not in dd_cache:
                            dd_cache[key] = int(DDSolver.get_tricks(deal, st, decl))
                        is_vul = Vulnerability.is_vulnerable(vuln, decl)
                        dd_val = float(
                            calculate_contract_score(
                                level=lvl,
                                strain=st,
                                doubled=dbl,
                                is_vulnerable=is_vul,
                                tricks_taken=dd_cache[key],
                            )
                        )
                        decl_score = self.sd_blend * sd_val + (1.0 - self.sd_blend) * dd_val
                    else:
                        decl_score = sd_val
                else:
                    key = (w_idx, st, decl)
                    if key not in dd_cache:
                        dd_cache[key] = int(DDSolver.get_tricks(deal, st, decl))
                    is_vul = Vulnerability.is_vulnerable(vuln, decl)
                    decl_score = float(
                        calculate_contract_score(
                            level=lvl,
                            strain=st,
                            doubled=dbl,
                            is_vulnerable=is_vul,
                            tricks_taken=dd_cache[key],
                        )
                    )
                world_scores[c] = decl_score if decl in (seat, seat.partner) else -decl_score

            base_score = world_scores[neural_call]
            for c in candidates:
                sc = world_scores[c]
                imp_diff = float(score_to_imp(int(round(sc - base_score))))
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
        eff_worlds = effective_play_worlds(
            ctx, self.num_worlds, adaptive_worlds=self.adaptive_worlds
        )
        is_declarer_side = to_play in (declarer, dummy_seat)
        use_jepa_play = (
            self.jepa_beta > 0.0
            and is_declarer_side
            and info.get("jepa_pred") is not None
        )
        use_bayes_play = (
            self.bayes_bid_beta > 0.0
            and bool(ctx.calls)
            and (self.bayes_max_ply < 0 or len(played_list) <= self.bayes_max_ply)
        )
        pool_n = (
            min(64, max(eff_worlds, eff_worlds * 4))
            if use_jepa_play
            else (
                min(24, max(eff_worlds, eff_worlds * 2))
                if use_bayes_play
                else eff_worlds
            )
        )
        weighted_worlds = sample_worlds(
            ctx,
            num_worlds=pool_n,
            seed=self.seed + len(played_list) * 31,
            oversample_mult=eff_oversample,
            belief_probs=info["belief_probs"],
            belief_beta=self.belief_beta,
        )
        if use_jepa_play and weighted_worlds:
            weighted_worlds = jepa_reweight_worlds(
                self.neural,
                ctx,
                weighted_worlds,
                num_worlds=eff_worlds if not use_bayes_play else min(24, max(eff_worlds, eff_worlds * 2)),
                jepa_pred=info.get("jepa_pred"),
                jepa_beta=self.jepa_beta,
                viewer=viewer,
            )
        if use_bayes_play and weighted_worlds:
            weighted_worlds = bayes_bid_reweight_worlds(
                self.neural,
                ctx,
                weighted_worlds,
                num_worlds=eff_worlds,
                bayes_bid_beta=self.bayes_bid_beta,
            )

        res = evaluate_worlds(
            ctx,
            legal,
            weighted_worlds,
            use_suitc=self.use_suitc,
            use_quirk=self.use_quirk,
        )
        if res is None or not res.per_card:
            return neural_card, {**info, "source": "bridge_llm_fast"}

        sd_lead_ev: Optional[Dict[str, float]] = None
        use_sd_lead = (
            len(played_list) == 0
            and self.sd_evaluator is not None
            and self.sd_lead_weight > 0.0
            and weighted_worlds
        )
        if self.prior_weight == 0.0 and not use_sd_lead:
            best_card = res.card if res.card in legal else neural_card
        else:
            sd_bonus_by_card: Dict[Card, float] = {}
            if use_sd_lead:
                cand_cards = [c for c in res.per_card.keys() if c in legal]
                if cand_cards:
                    w_deals = [
                        Deal(
                            hands={s: Hand(cards) for s, cards in world_map.items()},
                            dealer=dealer,
                            vuln=vuln,
                        )
                        for world_map, _ in weighted_worlds
                    ]
                    w_weights = [max(1e-6, float(w_raw)) for _, w_raw in weighted_worlds]
                    is_vul = Vulnerability.is_vulnerable(vuln, declarer)
                    batch_deals: List[Deal] = []
                    batch_strains: List[Strain] = []
                    batch_decls: List[Seat] = []
                    batch_leads: List[Card] = []
                    for deal in w_deals:
                        for c in cand_cards:
                            batch_deals.append(deal)
                            batch_strains.append(strain)
                            batch_decls.append(declarer)
                            batch_leads.append(c)
                    probs_batch = self.sd_evaluator.predict_tricks_for_leads(
                        batch_deals, batch_strains, batch_decls, batch_leads
                    ).detach().cpu().tolist()
                    ev_by_card: Dict[Card, float] = {}
                    n_c = len(cand_cards)
                    for c_i, c in enumerate(cand_cards):
                        w_sum = 0.0
                        s_sum = 0.0
                        for w_i, w_wt in enumerate(w_weights):
                            decl_sc = _expected_contract_score_from_probs(
                                probs_batch[w_i * n_c + c_i],
                                level,
                                strain,
                                doubled,
                                is_vul,
                            )
                            def_sc = -decl_sc if to_play not in (declarer, declarer.partner) else decl_sc
                            w_sum += w_wt
                            s_sum += w_wt * def_sc
                        ev_by_card[c] = s_sum / max(1e-8, w_sum)
                    best_sd = max(ev_by_card.values())
                    for c, sc in ev_by_card.items():
                        sd_bonus_by_card[c] = math.exp(-max(0.0, best_sd - sc) / 200.0)
                    sd_lead_ev = {str(c): round(sc, 2) for c, sc in ev_by_card.items()}

            policy_probs = info["policy_probs"]  # [90]
            best_card = max(
                res.per_card.keys(),
                key=lambda c: float(
                    res.per_card[c].get(
                        "composite_utility", res.per_card[c]["expected_score"]
                    )
                )
                + (
                    self.prior_weight
                    * math.log(max(1e-4, float(policy_probs[card_to_action_id(c)].item())))
                    if self.prior_weight != 0.0
                    else 0.0
                )
                + (
                    self.sd_lead_weight * sd_bonus_by_card.get(c, 0.0)
                    if use_sd_lead
                    else 0.0
                ),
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
        if sd_lead_ev is not None:
            out_info["sd_lead_ev"] = sd_lead_ev
        return best_card, out_info
