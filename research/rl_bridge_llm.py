#!/usr/bin/env python3
"""Stage-3 Two-Table Duplicate Self-Play RL (PPO-clip + KL anchor) for BridgeLLM."""
from __future__ import annotations

import argparse
import math
import os
import random
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import torch
import torch.nn.functional as F

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bid.belief_bidder import BeliefStateBidder  # noqa: E402
from bid.bridge_llm import (  # noqa: E402
    BELIEF_WEIGHTING_MODES,
    BridgeLLM,
    BridgeLLMAgent,
    belief_card_weights,
    belief_cross_entropy,
    best_device,
)
from bid.bridge_tokenizer import (  # noqa: E402
    PAD_ID,
    card_to_action_id,
    encode_belief_targets,
    encode_bidding_state,
    encode_play_state,
    legal_bidding_mask,
    legal_play_mask,
    pad_token_batch,
)
from bid.dds import DDSolver  # noqa: E402
from bid.eval_vs_dds import build_deals  # noqa: E402
from bid.models import MAX_AUCTION_CALLS, Call, Card, Seat  # noqa: E402
from bid.play_hybrid import completed_tricks  # noqa: E402
from bid.sampling import PartialState  # noqa: E402
from bid.scoring import Vulnerability, calculate_contract_score, score_to_imp  # noqa: E402
from bid.seat_api import contract_of, derive_play, legal_cards  # noqa: E402


def collate_rl_batch(
    batch: Sequence[Dict[str, Any]], pad_bucket: int = 32
) -> Dict[str, torch.Tensor]:
    """Collate RL rollout examples with fixed-bucket padding for fast MPS/CUDA kernels."""
    seqs = [ex["tokens"] for ex in batch]
    if pad_bucket > 1 and seqs:
        max_len = max(len(s) for s in seqs)
        bucket_len = max(pad_bucket, ((max_len + pad_bucket - 1) // pad_bucket) * pad_bucket)
        padded = [
            list(s) + [PAD_ID] * (bucket_len - len(s)) if len(s) < bucket_len else list(s)
            for s in seqs
        ]
        input_ids = torch.tensor(padded, dtype=torch.long)
        seq_lens = torch.tensor([max(1, len(s)) for s in seqs], dtype=torch.long)
    else:
        input_ids, seq_lens = pad_token_batch(seqs, pad_id=PAD_ID)

    return {
        "input_ids": input_ids,
        "seq_lens": seq_lens,
        "legal_mask": torch.stack([ex["legal_mask"] for ex in batch]),
        "action_targets": torch.tensor([ex["action_target"] for ex in batch], dtype=torch.long),
        "old_log_probs": torch.tensor([ex["old_log_prob"] for ex in batch], dtype=torch.float32),
        "advantages": torch.tensor([ex["advantage"] for ex in batch], dtype=torch.float32),
        "imp_targets": torch.tensor([ex["imp_target"] for ex in batch], dtype=torch.float32),
        "trick_targets": torch.tensor([ex["trick_target"] for ex in batch], dtype=torch.long),
        "belief_targets": torch.stack([ex["belief_target"] for ex in batch]),
        "belief_masks": torch.stack([ex["belief_mask"] for ex in batch]),
    }


class _RecordingFallbackProxy:
    """Proxy wrapping ``BridgeLLMAgent`` so ``BeliefStateBidder`` exposes ``last_info``."""

    def __init__(self, agent: BridgeLLMAgent):
        self.agent = agent
        self.last_info: Optional[Dict[str, Any]] = None

    def choose_call(
        self,
        hand: Any,
        history: Sequence[Call],
        seat: Seat,
        dealer: Seat,
        vuln: int = 0,
    ) -> Tuple[Call, Dict[str, Any]]:
        call, info = self.agent.choose_call(hand, history, seat, dealer, vuln)
        self.last_info = info
        return call, info


def _play_room_rollout(
    deal: Any,
    cand_agent: BridgeLLMAgent,
    opp_agent: BridgeLLMAgent,
    cand_is_ns: bool,
    include_play: bool = True,
    max_seq_len: int = 320,
    tdsl_path: Optional[str] = None,
    hybrid_fallback: bool = False,
) -> Tuple[int, List[Dict[str, Any]]]:
    """Play one table (Open if cand_is_ns else Closed) and record policy steps."""
    history: List[Call] = []
    curr = deal.dealer
    records: List[Dict[str, Any]] = []

    cand_proxy: Optional[_RecordingFallbackProxy] = None
    cand_tdsl: Optional[BeliefStateBidder] = None
    opp_tdsl: Optional[BeliefStateBidder] = None
    if hybrid_fallback:
        resolved_tdsl = tdsl_path or os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
        cand_proxy = _RecordingFallbackProxy(cand_agent)
        cand_tdsl = BeliefStateBidder(resolved_tdsl, fallback_bidder=cand_proxy)
        opp_tdsl = BeliefStateBidder(resolved_tdsl, fallback_bidder=opp_agent)

    while True:
        ps = PartialState(curr, deal.hands[curr], history, deal.dealer, deal.vuln)
        if ps.is_auction_over() or len(history) >= MAX_AUCTION_CALLS:
            break
        actor_is_cand = (curr in (Seat.NORTH, Seat.SOUTH)) == cand_is_ns
        if actor_is_cand:
            if hybrid_fallback and cand_tdsl is not None and cand_proxy is not None:
                cand_proxy.last_info = None
                call, exp = cand_tdsl.choose_call(
                    deal.hands[curr], history, curr, deal.dealer, deal.vuln
                )
                if exp.source == "hybrid_fallback" and cand_proxy.last_info is not None:
                    toks = encode_bidding_state(
                        hand=deal.hands[curr],
                        history=history,
                        seat=curr,
                        dealer=deal.dealer,
                        vuln=deal.vuln,
                        max_seq_len=max_seq_len,
                    )
                    mask = legal_bidding_mask(history, curr, deal.dealer)
                    b_tgt, b_msk = encode_belief_targets(deal.hands, viewer=curr)
                    info = cand_proxy.last_info
                    records.append({
                        "tokens": toks,
                        "legal_mask": mask,
                        "action_target": int(info["action_id"]),
                        "old_log_prob": math.log(max(1e-8, float(info["prob"]))),
                        "pred_imp": float(info["expected_imp"]),
                        "belief_target": b_tgt,
                        "belief_mask": b_msk,
                    })
            else:
                toks = encode_bidding_state(
                    hand=deal.hands[curr],
                    history=history,
                    seat=curr,
                    dealer=deal.dealer,
                    vuln=deal.vuln,
                    max_seq_len=max_seq_len,
                )
                mask = legal_bidding_mask(history, curr, deal.dealer)
                call, info = cand_agent.choose_call(
                    deal.hands[curr], history, curr, deal.dealer, deal.vuln
                )
                b_tgt, b_msk = encode_belief_targets(deal.hands, viewer=curr)
                aid = int(info["action_id"])
                records.append({
                    "tokens": toks,
                    "legal_mask": mask,
                    "action_target": aid,
                    "old_log_prob": math.log(max(1e-8, float(info["prob"]))),
                    "pred_imp": float(info["expected_imp"]),
                    "belief_target": b_tgt,
                    "belief_mask": b_msk,
                })
        else:
            if hybrid_fallback and opp_tdsl is not None:
                call, _ = opp_tdsl.choose_call(
                    deal.hands[curr], history, curr, deal.dealer, deal.vuln
                )
            else:
                call, _ = opp_agent.choose_call(
                    deal.hands[curr], history, curr, deal.dealer, deal.vuln
                )
        history.append(call)
        curr = Seat((curr.value + 1) % 4)

    con = contract_of(history, deal.dealer, deal.vuln)
    if con is None:
        return 0, []

    level, strain, declarer, doubled = con
    dummy_seat = declarer.partner

    if include_play:
        hands_rem: Dict[Seat, List[Card]] = {s: list(deal.hands[s].cards) for s in Seat}
        played: List[Tuple[Seat, Card]] = []
        played_cards: List[Card] = []

        for _ in range(52):
            to_play, trick = derive_play(played_cards, declarer, strain)
            actor_is_cand = (to_play in (Seat.NORTH, Seat.SOUTH)) == cand_is_ns
            shown_dummy: Optional[List[Card]] = None
            if to_play == dummy_seat:
                shown_dummy = list(deal.hands[declarer].cards)
            elif len(played) > 0:
                shown_dummy = list(deal.hands[dummy_seat].cards)

            if actor_is_cand:
                viewer = declarer if to_play == dummy_seat else to_play
                toks = encode_play_state(
                    hand=hands_rem[to_play],
                    played=played,
                    calls=history,
                    to_play=to_play,
                    dealer=deal.dealer,
                    declarer=declarer,
                    level=level,
                    strain=strain,
                    doubled=doubled,
                    vuln=deal.vuln,
                    dummy_cards=shown_dummy,
                    viewer=viewer,
                    max_seq_len=max_seq_len,
                )
                mask = legal_play_mask(hands_rem[to_play], trick)
                card, info = cand_agent.choose_card(
                    hand=hands_rem[to_play],
                    played=played,
                    calls=history,
                    to_play=to_play,
                    dealer=deal.dealer,
                    declarer=declarer,
                    level=level,
                    strain=strain,
                    doubled=doubled,
                    vuln=deal.vuln,
                    dummy_cards=shown_dummy,
                    viewer=viewer,
                )
                legal = legal_cards(hands_rem[to_play], trick)
                vis_dummy = dummy_seat if (len(played) > 0 or to_play == declarer) else None
                b_tgt, b_msk = encode_belief_targets(
                    deal.hands,
                    viewer=to_play,
                    dummy_seat=vis_dummy,
                    played_cards=played_cards,
                )
                if to_play == dummy_seat:
                    for c_dec in deal.hands[declarer].cards:
                        b_msk[card_to_action_id(c_dec) - 38] = False
                if len(legal) > 1:
                    aid = int(info["action_id"])
                    records.append({
                        "tokens": toks,
                        "legal_mask": mask,
                        "action_target": aid,
                        "old_log_prob": math.log(max(1e-8, float(info["prob"]))),
                        "pred_imp": float(info["expected_imp"]),
                        "belief_target": b_tgt,
                        "belief_mask": b_msk,
                    })
            else:
                card, _ = opp_agent.choose_card(
                    hand=hands_rem[to_play],
                    played=played,
                    calls=history,
                    to_play=to_play,
                    dealer=deal.dealer,
                    declarer=declarer,
                    level=level,
                    strain=strain,
                    doubled=doubled,
                    vuln=deal.vuln,
                    dummy_cards=shown_dummy,
                )

            hands_rem[to_play].remove(card)
            played.append((to_play, card))
            played_cards.append(card)

        realized_tricks = completed_tricks(played, strain, declarer)
    else:
        realized_tricks = int(DDSolver.get_tricks(deal, strain, declarer))

    is_vul = Vulnerability.is_vulnerable(deal.vuln, declarer)
    decl_score = calculate_contract_score(
        level=level,
        strain=strain,
        doubled=doubled,
        is_vulnerable=is_vul,
        tricks_taken=realized_tricks,
    )
    ns_score = decl_score if declarer in (Seat.NORTH, Seat.SOUTH) else -decl_score
    for r in records:
        r["trick_target"] = int(realized_tricks)
    return int(ns_score), records


def collect_duplicate_rollout(
    deals: Sequence[Any],
    policy_agent: BridgeLLMAgent,
    opp_agent: BridgeLLMAgent,
    include_play: bool = True,
    max_seq_len: int = 320,
    tdsl_path: Optional[str] = None,
    hybrid_fallback: bool = False,
) -> Tuple[List[Dict[str, Any]], float]:
    """Run two-table duplicate rollouts and assign exact duplicate IMP advantages."""
    all_records: List[Dict[str, Any]] = []
    imps: List[float] = []

    for deal in deals:
        open_ns, open_recs = _play_room_rollout(
            deal, policy_agent, opp_agent, cand_is_ns=True,
            include_play=include_play, max_seq_len=max_seq_len,
            tdsl_path=tdsl_path, hybrid_fallback=hybrid_fallback,
        )
        closed_ns, closed_recs = _play_room_rollout(
            deal, policy_agent, opp_agent, cand_is_ns=False,
            include_play=include_play, max_seq_len=max_seq_len,
            tdsl_path=tdsl_path, hybrid_fallback=hybrid_fallback,
        )
        dup_imp = float(score_to_imp(open_ns - closed_ns))
        imps.append(dup_imp)

        for r in open_recs:
            r["imp_target"] = dup_imp
            r["advantage"] = dup_imp - r["pred_imp"]
            all_records.append(r)
        for r in closed_recs:
            r["imp_target"] = -dup_imp
            r["advantage"] = (-dup_imp) - r["pred_imp"]
            all_records.append(r)

    if len(all_records) > 1:
        advs = [r["advantage"] for r in all_records]
        mean_a = sum(advs) / len(advs)
        var_a = sum((a - mean_a) ** 2 for a in advs) / len(advs)
        std_a = math.sqrt(var_a) + 1e-6
        for r in all_records:
            r["advantage"] = (r["advantage"] - mean_a) / std_a

    mean_imp = sum(imps) / max(1, len(imps))
    return all_records, mean_imp


def ppo_update_step(
    model: BridgeLLM,
    ref_model: BridgeLLM,
    opt: torch.optim.Optimizer,
    batch: Dict[str, torch.Tensor],
    device: torch.device,
    clip_eps: float = 0.2,
    kl_beta: float = 0.04,
    w_value: float = 0.2,
    w_belief: float = 0.25,
    w_trick: float = 0.1,
    w_entropy: float = 0.01,
    scaler: Optional[torch.cuda.amp.GradScaler] = None,
    amp_enabled: bool = False,
    amp_dtype: torch.dtype = torch.float16,
    belief_weights: Optional[torch.Tensor] = None,
) -> Dict[str, float]:
    """One PPO-clip + KL-anchored gradient step over a rollout minibatch."""
    model.train()
    ref_model.eval()

    input_ids = batch["input_ids"].to(device)
    seq_lens = batch["seq_lens"].to(device)
    legal_mask = batch["legal_mask"].to(device)
    action_targets = batch["action_targets"].to(device)
    old_lp = batch["old_log_probs"].to(device)
    advantages = batch["advantages"].to(device)
    imp_targets = batch["imp_targets"].to(device)
    trick_targets = batch["trick_targets"].to(device)
    belief_targets = batch["belief_targets"].to(device)
    belief_masks = batch["belief_masks"].to(device)

    opt.zero_grad()
    with torch.amp.autocast(device_type="cuda", dtype=amp_dtype, enabled=amp_enabled):
        out = model(input_ids, seq_lens=seq_lens, return_lm=False)
        with torch.no_grad():
            ref_out = ref_model(input_ids, seq_lens=seq_lens, return_lm=False)

        logits = model.mask_policy_logits(out["policy_logits"], legal_mask)
        log_probs = F.log_softmax(logits, dim=-1)
        probs = log_probs.exp()
        new_lp = log_probs.gather(1, action_targets.unsqueeze(1)).squeeze(1)

        ratio = torch.exp((new_lp - old_lp).clamp(-10.0, 10.0))
        surr1 = ratio * advantages
        surr2 = torch.clamp(ratio, 1.0 - clip_eps, 1.0 + clip_eps) * advantages
        loss_ppo = -torch.min(surr1, surr2).mean()

        ref_logits = ref_model.mask_policy_logits(ref_out["policy_logits"], legal_mask)
        ref_log_probs = F.log_softmax(ref_logits, dim=-1)
        kl_elem = torch.where(
            legal_mask,
            probs * (log_probs - ref_log_probs),
            torch.zeros_like(probs),
        )
        mean_kl = kl_elem.sum(dim=-1).mean()

        ent_elem = torch.where(
            legal_mask,
            -(probs * log_probs),
            torch.zeros_like(probs),
        )
        entropy = ent_elem.sum(dim=-1).mean()

        loss_val = F.smooth_l1_loss(out["value_imp"], imp_targets)
        loss_trk = F.cross_entropy(out["value_trick_logits"], trick_targets)
        loss_bel = belief_cross_entropy(
            out["belief_logits"],
            belief_targets,
            belief_mask=belief_masks,
            card_weights=belief_weights,
        )

        total_loss = (
            loss_ppo
            + kl_beta * mean_kl
            + w_value * loss_val
            + w_trick * loss_trk
            + w_belief * loss_bel
            - w_entropy * entropy
        )

    if scaler is not None and scaler.is_enabled():
        scaler.scale(total_loss).backward()
        scaler.unscale_(opt)
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        scaler.step(opt)
        scaler.update()
    else:
        total_loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()

    return {
        "total_loss": float(total_loss.item()),
        "ppo_loss": float(loss_ppo.item()),
        "kl": float(mean_kl.item()),
        "value_loss": float(loss_val.item()),
        "belief_loss": float(loss_bel.item()),
        "entropy": float(entropy.item()),
    }


def train_rl_selfplay(
    sft_ckpt: str,
    iters: int = 5,
    boards_per_iter: int = 16,
    ppo_epochs: int = 2,
    batch_size: int = 64,
    lr: float = 1e-4,
    kl_beta: float = 0.04,
    clip_eps: float = 0.2,
    include_play: bool = True,
    eval_boards: int = 0,
    eval_every: int = 2,
    seed: int = 123,
    device: Optional[str | torch.device] = None,
    out_path: Optional[str] = None,
    tdsl_path: Optional[str] = None,
    hybrid_fallback: bool = False,
    belief_weighting: str = "hcp",
    verbose: bool = True,
) -> Dict[str, Any]:
    """Run two-table duplicate self-play PPO starting from an SFT checkpoint."""
    torch.manual_seed(seed)
    rng = random.Random(seed)
    dev = best_device() if (device is None or str(device) == "auto") else torch.device(device)

    model, _ = BridgeLLM.load_checkpoint(sft_ckpt, device=dev)
    ref_model, _ = BridgeLLM.load_checkpoint(sft_ckpt, device=dev)
    ref_model.eval()
    for p in ref_model.parameters():
        p.requires_grad_(False)

    opp_model, _ = BridgeLLM.load_checkpoint(sft_ckpt, device=dev)
    opp_model.eval()
    for p in opp_model.parameters():
        p.requires_grad_(False)

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
    amp_enabled = dev.type == "cuda"
    amp_dtype = (
        torch.bfloat16
        if (amp_enabled and torch.cuda.is_bf16_supported())
        else torch.float16
    )
    scaler = torch.cuda.amp.GradScaler(enabled=(amp_enabled and amp_dtype == torch.float16))

    history: List[Dict[str, Any]] = []
    max_seq_len = max(128, model.cfg.max_seq_len - 16)
    eval_deals = (
        build_deals(eval_boards, seed=seed + 99991, include_stratified=False)
        if eval_boards > 0
        else []
    )
    ref_greedy = BridgeLLMAgent(model=ref_model, device=dev, temperature=0.0)
    best_eval_imp = float("-inf")
    saved_best = False
    b_weights = belief_card_weights(belief_weighting, device=dev)

    for it in range(1, iters + 1):
        t0 = time.time()
        deals = build_deals(boards_per_iter, seed=seed + it * 1009, include_stratified=False)
        model.eval()
        pol_agent = BridgeLLMAgent(model=model, device=dev, temperature=1.0)
        opp_agent = BridgeLLMAgent(model=opp_model, device=dev, temperature=0.0)

        records, rollout_imp = collect_duplicate_rollout(
            deals=deals,
            policy_agent=pol_agent,
            opp_agent=opp_agent,
            include_play=include_play,
            max_seq_len=max_seq_len,
            tdsl_path=tdsl_path,
            hybrid_fallback=hybrid_fallback,
        )

        metrics_accum: Dict[str, float] = {}
        n_steps = 0
        if records:
            for _ in range(ppo_epochs):
                rng.shuffle(records)
                for start in range(0, len(records), batch_size):
                    mb = records[start:start + batch_size]
                    batch = collate_rl_batch(mb, pad_bucket=32)
                    step_m = ppo_update_step(
                        model=model,
                        ref_model=ref_model,
                        opt=opt,
                        batch=batch,
                        device=dev,
                        clip_eps=clip_eps,
                        kl_beta=kl_beta,
                        scaler=scaler,
                        amp_enabled=amp_enabled,
                        amp_dtype=amp_dtype,
                        belief_weights=b_weights,
                    )
                    for k, v in step_m.items():
                        metrics_accum[k] = metrics_accum.get(k, 0.0) + v
                    n_steps += 1

        avg = {k: v / max(1, n_steps) for k, v in metrics_accum.items()}
        eval_imp: Optional[float] = None
        if eval_deals and (it % max(1, eval_every) == 0 or it == iters):
            model.eval()
            greedy_pol = BridgeLLMAgent(model=model, device=dev, temperature=0.0)
            _, eval_imp_val = collect_duplicate_rollout(
                deals=eval_deals,
                policy_agent=greedy_pol,
                opp_agent=ref_greedy,
                include_play=include_play,
                max_seq_len=max_seq_len,
                tdsl_path=tdsl_path,
                hybrid_fallback=hybrid_fallback,
            )
            eval_imp = float(eval_imp_val)

        rec = {
            "iter": it,
            "examples": len(records),
            "rollout_imp": float(rollout_imp),
            "eval_imp": eval_imp,
            **avg,
            "elapsed_sec": round(time.time() - t0, 2),
        }
        history.append(rec)

        saved_mark = " "
        if eval_imp is not None and eval_imp > best_eval_imp:
            best_eval_imp = eval_imp
            if out_path:
                os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
                model.save_checkpoint(
                    out_path, extra={"rl_history": history, "best_eval_imp": best_eval_imp}
                )
                saved_best = True
                saved_mark = "*"

        if verbose:
            eval_s = f" | eval_imp={eval_imp:+.2f}{saved_mark}" if eval_imp is not None else ""
            print(
                f"rl {it:2d}/{iters} | ex={len(records):4d} | rollout_imp={rollout_imp:+.2f}"
                f"{eval_s} | loss={avg.get('total_loss', 0.0):.4f} kl={avg.get('kl', 0.0):.4f} "
                f"ent={avg.get('entropy', 0.0):.3f} ({rec['elapsed_sec']}s)",
                flush=True,
            )

        if iters >= 2 and it % 2 == 0 and rollout_imp > 0.0:
            opp_model.load_state_dict(model.state_dict())

    if out_path and not saved_best:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        model.save_checkpoint(out_path, extra={"rl_history": history})
    elif out_path and saved_best and os.path.exists(out_path):
        model, _ = BridgeLLM.load_checkpoint(out_path, device=dev)

    return {"model": model, "history": history, "best_eval_imp": best_eval_imp, "device": str(dev)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage-3 Two-Table Duplicate Self-Play RL for BridgeLLM")
    ap.add_argument("--sft-ckpt", required=True, help="Initial SFT checkpoint")
    ap.add_argument("--iters", type=int, default=5)
    ap.add_argument("--boards-per-iter", type=int, default=16)
    ap.add_argument("--ppo-epochs", type=int, default=2)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--kl-beta", type=float, default=0.04)
    ap.add_argument("--clip-eps", type=float, default=0.2)
    ap.add_argument("--no-play", action="store_true")
    ap.add_argument("--eval-boards", type=int, default=0,
                    help="Held-out duplicate boards vs frozen SFT reference (0 disables)")
    ap.add_argument("--eval-every", type=int, default=2)
    ap.add_argument("--seed", type=int, default=123)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--tdsl", default=os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"),
                    help="TreeDSL file for --hybrid-fallback rollouts")
    ap.add_argument("--hybrid-fallback", action="store_true",
                    help="Run auctions through BeliefStateBidder(tdsl, fallback=policy) and optimize only fallback steps")
    ap.add_argument("--belief-weighting", choices=BELIEF_WEIGHTING_MODES, default="hcp")
    ap.add_argument("--out", default=os.path.join(REPO_ROOT, "data", "bridge_llm_rl.pt"))
    args = ap.parse_args()

    res = train_rl_selfplay(
        sft_ckpt=args.sft_ckpt,
        iters=args.iters,
        boards_per_iter=args.boards_per_iter,
        ppo_epochs=args.ppo_epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        kl_beta=args.kl_beta,
        clip_eps=args.clip_eps,
        include_play=not args.no_play,
        eval_boards=args.eval_boards,
        eval_every=args.eval_every,
        seed=args.seed,
        device=args.device,
        out_path=args.out,
        tdsl_path=args.tdsl,
        hybrid_fallback=args.hybrid_fallback,
        belief_weighting=args.belief_weighting,
        verbose=True,
    )
    print(f"Done on {res['device']}: iters={len(res['history'])}, saved={args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
