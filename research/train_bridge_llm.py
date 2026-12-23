#!/usr/bin/env python3
"""Stage-1 Multi-Task Supervised Trainer for BridgeLLM (Policy + Belief + Value)."""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from typing import Any, Dict, Optional

import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bid.bridge_dataset import (  # noqa: E402
    BridgeBoardDataset,
    LengthBucketBatchSampler,
    collate_bridge_batch,
    load_bridge_dataset,
    split_dataset_by_board,
)
from bid.bridge_llm import (  # noqa: E402
    BELIEF_WEIGHTING_MODES,
    BridgeLLM,
    BridgeLLMConfig,
    belief_card_weights,
    belief_cross_entropy,
    best_device,
    honor_card_mask,
    policy_cross_entropy,
    sadl_loss,
    vicreg_demand_loss,
)


@torch.no_grad()
def evaluate_loader(
    model: BridgeLLM,
    loader: DataLoader,
    device: torch.device,
    w_policy: float = 1.0,
    w_belief: float = 0.5,
    w_trick: float = 0.25,
    w_imp: float = 0.1,
    belief_weights: Optional[torch.Tensor] = None,
) -> Dict[str, float]:
    """Evaluate policy accuracy, hidden-card belief accuracy (all, AKQJT, HCP-weighted), trick MAE, and losses."""
    was_training = model.training
    model.eval()

    n_items = 0
    sum_total = 0.0
    sum_policy = 0.0
    sum_belief = 0.0
    bid_correct = 0
    bid_total = 0
    play_correct = 0
    play_opt_correct = 0
    play_total = 0
    belief_correct = 0
    belief_total = 0
    honor_correct = 0
    honor_total = 0
    honor_loss_sum = 0.0
    hcp_correct_w = 0.0
    hcp_total_w = 0.0
    trick_abs_err = 0.0
    jepa_cos_sum = 0.0
    jepa_margin_sum = 0.0
    sadl_k_sum = 0.0
    sadl_q_sum = 0.0
    jepa_batches = 0

    trick_bins = torch.arange(14, dtype=torch.float32, device=device)
    h_mask_52 = honor_card_mask(device=device)
    hcp_w_52 = belief_card_weights("hcp", device=device)

    for batch in loader:
        input_ids = batch["input_ids"].to(device)
        seq_lens = batch["seq_lens"].to(device)
        legal_mask = batch["legal_mask"].to(device)
        action_targets = batch["action_targets"].to(device)
        belief_targets = batch["belief_targets"].to(device)
        belief_masks = batch["belief_masks"].to(device)
        trick_targets = batch["trick_targets"].to(device)
        imp_targets = batch["imp_targets"].to(device)
        phases = batch["phases"].to(device)
        opt_mask = batch.get("optimal_action_masks")
        if opt_mask is not None:
            opt_mask = opt_mask.to(device)

        bsz = input_ids.size(0)
        out = model(
            input_ids,
            seq_lens=seq_lens,
            return_lm=False,
            return_pooled=bool(model.cfg.use_jepa),
        )
        if model.cfg.use_jepa and "jepa_pred" in out and "pooled" in out and bsz >= 2:
            z_pred = out["jepa_pred"]
            z_tgt = model.encode_deal(belief_targets)
            zp_n = F.normalize(z_pred.float(), dim=-1)
            zt_n = F.normalize(z_tgt.float(), dim=-1)
            cos_b = (zp_n * zt_n).sum(dim=-1).mean()
            cross_b = (zp_n @ zt_n.T).fill_diagonal_(0.0).sum() / float(bsz * (bsz - 1))
            d_loss = 0.5 * (vicreg_demand_loss(z_pred) + vicreg_demand_loss(z_tgt))
            _, s_stats = sadl_loss(out["pooled"], z_pred, d_loss)
            jepa_cos_sum += float(cos_b.item())
            jepa_margin_sum += float((cos_b - cross_b).item())
            sadl_k_sum += float(s_stats["sadl_k"])
            sadl_q_sum += float(s_stats["sadl_q"])
            jepa_batches += 1
        masked = model.mask_policy_logits(out["policy_logits"], legal_mask)
        l_pol = policy_cross_entropy(
            masked,
            action_targets,
            legal_mask,
            optimal_action_mask=opt_mask,
        )

        b_logits = out["belief_logits"].view(-1, 4)
        b_tgt = belief_targets.view(-1)
        b_msk = belief_masks.view(-1)
        l_bel = belief_cross_entropy(
            out["belief_logits"],
            belief_targets,
            belief_mask=belief_masks,
            card_weights=belief_weights,
        )
        l_trk = F.cross_entropy(out["value_trick_logits"], trick_targets)
        l_imp = F.smooth_l1_loss(out["value_imp"], imp_targets)
        l_tot = w_policy * l_pol + w_belief * l_bel + w_trick * l_trk + w_imp * l_imp

        n_items += bsz
        sum_total += float(l_tot.item()) * bsz
        sum_policy += float(l_pol.item()) * bsz
        sum_belief += float(l_bel.item()) * bsz

        preds = masked.argmax(dim=-1)
        is_bid = phases == 0
        is_play = phases == 1
        if is_bid.any():
            bid_correct += int((preds[is_bid] == action_targets[is_bid]).sum().item())
            bid_total += int(is_bid.sum().item())
        if is_play.any():
            play_correct += int((preds[is_play] == action_targets[is_play]).sum().item())
            if opt_mask is not None:
                p_preds = preds[is_play]
                p_opt = opt_mask[is_play]
                opt_hits = p_opt.gather(1, p_preds.unsqueeze(1)).squeeze(1)
                play_opt_correct += int(opt_hits.sum().item())
            else:
                play_opt_correct += int((preds[is_play] == action_targets[is_play]).sum().item())
            play_total += int(is_play.sum().item())

        b_pred_52 = out["belief_logits"].argmax(dim=-1)
        if b_msk.any():
            b_preds = b_logits[b_msk].argmax(dim=-1)
            belief_correct += int((b_preds == b_tgt[b_msk]).sum().item())
            belief_total += int(b_msk.sum().item())

        h_msk = (belief_masks & h_mask_52.unsqueeze(0)).view(-1)
        if h_msk.any():
            h_preds = b_logits[h_msk].argmax(dim=-1)
            honor_correct += int((h_preds == b_tgt[h_msk]).sum().item())
            honor_total += int(h_msk.sum().item())
            honor_loss_sum += float(
                F.cross_entropy(b_logits[h_msk], b_tgt[h_msk], reduction="sum").item()
            )

        w_hcp = hcp_w_52.unsqueeze(0) * belief_masks.float()
        hcp_correct_w += float(((b_pred_52 == belief_targets).float() * w_hcp).sum().item())
        hcp_total_w += float(w_hcp.sum().item())

        t_probs = F.softmax(out["value_trick_logits"], dim=-1)
        exp_tricks = (t_probs * trick_bins).sum(dim=-1)
        trick_abs_err += float((exp_tricks - trick_targets.float()).abs().sum().item())

    if was_training:
        model.train()

    denom = max(1, n_items)
    return {
        "total_loss": sum_total / denom,
        "policy_loss": sum_policy / denom,
        "belief_loss": sum_belief / denom,
        "bid_acc": bid_correct / max(1, bid_total),
        "play_acc": play_correct / max(1, play_total),
        "play_opt_acc": play_opt_correct / max(1, play_total),
        "belief_acc": belief_correct / max(1, belief_total),
        "honor_belief_acc": honor_correct / max(1, honor_total),
        "honor_belief_loss": honor_loss_sum / max(1, honor_total),
        "hcp_belief_acc": hcp_correct_w / max(1e-8, hcp_total_w),
        "trick_mae": trick_abs_err / denom,
        "jepa_cos": jepa_cos_sum / max(1, jepa_batches) if jepa_batches > 0 else 0.0,
        "jepa_margin": jepa_margin_sum / max(1, jepa_batches) if jepa_batches > 0 else 0.0,
        "sadl_k": sadl_k_sum / max(1, jepa_batches) if jepa_batches > 0 else 0.0,
        "sadl_q": sadl_q_sum / max(1, jepa_batches) if jepa_batches > 0 else 0.0,
    }


def train_stage1(
    packed: Dict[str, Any],
    preset: str = "medium",
    epochs: int = 10,
    batch_size: int = 64,
    lr: float = 5e-4,
    weight_decay: float = 0.05,
    warmup_steps: int = 100,
    val_frac: float = 0.1,
    seed: int = 42,
    device: Optional[str | torch.device] = None,
    out_path: Optional[str] = None,
    resume_path: Optional[str] = None,
    use_amp: Optional[bool] = None,
    num_workers: int = 0,
    w_policy: float = 1.0,
    w_belief: float = 0.5,
    w_trick: float = 0.25,
    w_imp: float = 0.1,
    belief_weighting: str = "hcp",
    use_jepa: bool = False,
    jepa_dim: int = 128,
    w_jepa: float = 0.0,
    w_sadl: float = 0.0,
    w_demand: float = 0.0,
    verbose: bool = True,
) -> Dict[str, Any]:
    """Train a `BridgeLLM` multi-head checkpoint with zero-leakage board split."""
    torch.manual_seed(seed)
    dev = best_device() if (device is None or str(device) == "auto") else torch.device(device)
    amp_enabled = (dev.type == "cuda") if use_amp is None else (bool(use_amp) and dev.type == "cuda")
    amp_dtype = (
        torch.bfloat16
        if (amp_enabled and torch.cuda.is_bf16_supported())
        else torch.float16
    )
    scaler = torch.cuda.amp.GradScaler(enabled=(amp_enabled and amp_dtype == torch.float16))

    train_idx, val_idx = split_dataset_by_board(packed, val_frac=val_frac, seed=seed)
    train_ds = BridgeBoardDataset(packed, train_idx)
    val_ds = BridgeBoardDataset(packed, val_idx if val_idx else train_idx)

    pin_mem = dev.type == "cuda"
    train_sampler = LengthBucketBatchSampler(
        train_ds.lengths(), batch_size=batch_size, mega_batch_mult=16, shuffle=True, seed=seed
    )
    val_sampler = LengthBucketBatchSampler(
        val_ds.lengths(), batch_size=batch_size, mega_batch_mult=16, shuffle=False, seed=seed
    )
    train_loader = DataLoader(
        train_ds,
        batch_sampler=train_sampler,
        collate_fn=collate_bridge_batch,
        num_workers=num_workers,
        pin_memory=pin_mem,
    )
    val_loader = DataLoader(
        val_ds,
        batch_sampler=val_sampler,
        collate_fn=collate_bridge_batch,
        num_workers=num_workers,
        pin_memory=pin_mem,
    )

    if resume_path:
        model, _ = BridgeLLM.load_checkpoint(
            resume_path, device=dev, enable_jepa=use_jepa, jepa_dim=jepa_dim
        )
    else:
        max_len = int(packed.get("metadata", {}).get("max_seq_len", 320))
        use_auto_alerts = bool(packed.get("metadata", {}).get("auto_alerts", False))
        cfg = BridgeLLMConfig.from_preset(
            preset,
            max_seq_len=max(384, max_len + 16),
            use_auto_alerts=use_auto_alerts,
            use_jepa=use_jepa,
            jepa_dim=jepa_dim,
        )
        model = BridgeLLM(cfg).to(dev)

    if (
        getattr(model, "deal_encoder", None) is not None
        and w_jepa <= 0.0
        and w_sadl <= 0.0
        and w_demand <= 0.0
    ):
        for p in model.deal_encoder.parameters():
            p.requires_grad = False
        if getattr(model, "jepa_predictor", None) is not None:
            for p in model.jepa_predictor.parameters():
                p.requires_grad = False

    opt = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=lr,
        weight_decay=weight_decay,
    )
    total_steps = max(1, epochs * max(1, len(train_loader)))
    b_weights = belief_card_weights(belief_weighting, device=dev)

    def _lr_for_step(step: int) -> float:
        if warmup_steps > 0 and step < warmup_steps:
            return lr * float(step + 1) / float(warmup_steps)
        progress = min(1.0, float(step - warmup_steps) / float(max(1, total_steps - warmup_steps)))
        return lr * (0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * progress)))

    best_val_loss = float("inf")
    history = []
    step = 0

    for ep in range(1, epochs + 1):
        t_ep = time.time()
        model.train()
        tr_loss = 0.0
        tr_n = 0
        for batch in train_loader:
            cur_lr = _lr_for_step(step)
            for pg in opt.param_groups:
                pg["lr"] = cur_lr
            step += 1

            opt.zero_grad()
            with torch.amp.autocast(
                device_type="cuda", dtype=amp_dtype, enabled=amp_enabled
            ):
                loss, _ = model.compute_loss(
                    input_ids=batch["input_ids"].to(dev, non_blocking=pin_mem),
                    legal_mask=batch["legal_mask"].to(dev, non_blocking=pin_mem),
                    action_targets=batch["action_targets"].to(dev, non_blocking=pin_mem),
                    seq_lens=batch["seq_lens"].to(dev, non_blocking=pin_mem),
                    belief_targets=batch["belief_targets"].to(dev, non_blocking=pin_mem),
                    belief_mask=batch["belief_masks"].to(dev, non_blocking=pin_mem),
                    trick_targets=batch["trick_targets"].to(dev, non_blocking=pin_mem),
                    imp_targets=batch["imp_targets"].to(dev, non_blocking=pin_mem),
                    w_policy=w_policy,
                    w_belief=w_belief,
                    w_trick=w_trick,
                    w_imp=w_imp,
                    w_jepa=w_jepa,
                    w_sadl=w_sadl,
                    w_demand=w_demand,
                    belief_weights=b_weights,
                    optimal_action_mask=(
                        batch["optimal_action_masks"].to(dev, non_blocking=pin_mem)
                        if "optimal_action_masks" in batch
                        else None
                    ),
                )
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()

            bsz = int(batch["input_ids"].size(0))
            tr_loss += float(loss.item()) * bsz
            tr_n += bsz

        val_metrics = evaluate_loader(
            model, val_loader, dev,
            w_policy=w_policy, w_belief=w_belief, w_trick=w_trick, w_imp=w_imp,
            belief_weights=b_weights,
        )
        ep_rec = {
            "epoch": ep,
            "train_loss": tr_loss / max(1, tr_n),
            **{f"val_{k}": v for k, v in val_metrics.items()},
            "elapsed_sec": round(time.time() - t_ep, 2),
        }
        history.append(ep_rec)

        improved = val_metrics["total_loss"] < best_val_loss
        if improved:
            best_val_loss = val_metrics["total_loss"]
            if out_path:
                os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
                model.save_checkpoint(
                    out_path,
                    extra={"epoch": ep, "belief_weighting": belief_weighting, "metrics": val_metrics},
                )

        if verbose:
            mark = "*" if improved else " "
            jepa_tag = (
                f" jepa_cos={val_metrics['jepa_cos']:.3f}"
                f"(m={val_metrics['jepa_margin']:+.3f})"
                f" sadl={val_metrics['sadl_k']:.2f}/{val_metrics['sadl_q']:.2f}"
                if model.cfg.use_jepa
                else ""
            )
            print(
                f"ep {ep:2d}/{epochs} {mark} | tr_loss={ep_rec['train_loss']:.4f} "
                f"| val_loss={val_metrics['total_loss']:.4f} "
                f"(pol={val_metrics['policy_loss']:.3f}, bel={val_metrics['belief_loss']:.3f}) "
                f"| bid_acc={100*val_metrics['bid_acc']:.1f}% "
                f"play_acc={100*val_metrics['play_acc']:.1f}% "
                f"(opt={100*val_metrics['play_opt_acc']:.1f}%) "
                f"bel_acc={100*val_metrics['belief_acc']:.1f}% "
                f"(AKQJT={100*val_metrics['honor_belief_acc']:.1f}%) "
                f"trk_mae={val_metrics['trick_mae']:.2f}{jepa_tag} ({ep_rec['elapsed_sec']}s)",
                flush=True,
            )

    if out_path and os.path.exists(out_path):
        model, _ = BridgeLLM.load_checkpoint(out_path, device=dev)

    return {"model": model, "history": history, "best_val_loss": best_val_loss, "device": str(dev)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage-1 supervised training for BridgeLLM")
    ap.add_argument("--data", default=os.path.join(REPO_ROOT, "data", "bridge_llm_stage1.pt"))
    ap.add_argument("--preset", choices=("tiny", "small", "medium", "large"), default="medium")
    ap.add_argument("--epochs", type=int, default=10)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--lr", type=float, default=5e-4)
    ap.add_argument("--weight-decay", type=float, default=0.05)
    ap.add_argument("--warmup-steps", type=int, default=100)
    ap.add_argument("--val-frac", type=float, default=0.1)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--resume", default=None)
    ap.add_argument("--out", default=os.path.join(REPO_ROOT, "data", "bridge_llm_medium.pt"))
    ap.add_argument("--amp", dest="use_amp", action="store_true", default=None,
                    help="Enable mixed precision on CUDA (default: auto on CUDA)")
    ap.add_argument("--no-amp", dest="use_amp", action="store_false",
                    help="Disable mixed precision on CUDA")
    ap.add_argument("--num-workers", type=int, default=0,
                    help="PyTorch DataLoader worker processes")
    ap.add_argument("--w-policy", type=float, default=1.0)
    ap.add_argument("--w-belief", type=float, default=0.5)
    ap.add_argument("--w-trick", type=float, default=0.25)
    ap.add_argument("--w-imp", type=float, default=0.1)
    ap.add_argument("--belief-weighting", choices=BELIEF_WEIGHTING_MODES, default="hcp",
                    help="Per-rank belief loss weighting (default: hcp)")
    ap.add_argument("--use-jepa", action="store_true",
                    help="Enable JEPA partial->full-deal predictor + SADL loss")
    ap.add_argument("--jepa-dim", type=int, default=128)
    ap.add_argument("--w-jepa", type=float, default=0.25)
    ap.add_argument("--w-sadl", type=float, default=0.25)
    ap.add_argument("--w-demand", type=float, default=0.1)
    args = ap.parse_args()

    packed = load_bridge_dataset(args.data)
    res = train_stage1(
        packed=packed,
        preset=args.preset,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        weight_decay=args.weight_decay,
        warmup_steps=args.warmup_steps,
        val_frac=args.val_frac,
        seed=args.seed,
        device=args.device,
        out_path=args.out,
        resume_path=args.resume,
        use_amp=args.use_amp,
        num_workers=args.num_workers,
        w_policy=args.w_policy,
        w_belief=args.w_belief,
        w_trick=args.w_trick,
        w_imp=args.w_imp,
        belief_weighting=args.belief_weighting,
        use_jepa=args.use_jepa,
        jepa_dim=args.jepa_dim,
        w_jepa=args.w_jepa if args.use_jepa else 0.0,
        w_sadl=args.w_sadl if args.use_jepa else 0.0,
        w_demand=args.w_demand if args.use_jepa else 0.0,
        verbose=True,
    )
    print(f"Done on {res['device']}: best_val_loss={res['best_val_loss']:.4f}, saved={args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
