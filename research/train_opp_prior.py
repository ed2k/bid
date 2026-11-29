#!/usr/bin/env python3
"""Train batched `OpponentPolicyNet` (`style_id`: 0=Brill, 1=BEN-21GF) on CPU.

Collects:
  - Disjoint live Remote Brill on-policy turns (`seed=301`, 112 bds, cached, weight=5.0)
  - Disjoint PyTorch BEN-21GF on-policy turns (`seed=401`, 240 bds, weight=4.0)
  - Symbolic `brill_distilled.dsl` & `ben_21gf_distilled.dsl` batched rollouts
    across `colab_bundle_r5_strat.pt[0:5000]` (subsampled to ~30,000 states, weight=1.0).

Trains strictly on CPU (avoiding macOS MPS backward NaNs), validates top-1 / top-3
accuracy against the symbolic DSL priors on held-out board splits, asserts finiteness,
and saves to `data/opp_policy_prior.pt`.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any, Dict, List, Sequence, Tuple

import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, TensorDataset

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
if os.path.join(REPO_ROOT, "research") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "research"))

import gpu_arena as ga
import jps_search as jps
from bid.brill import BrillClient
from bid.brill.convert import auction_ctx, parse_call as brill_parse_call
from bid.epbot_adapter import BENPyTorchBidder
from bid.eval_vs_dds import build_deals, load_decision_net_dsl, parse_call
from bid.features import BridgeFeatures
from bid.models import Call, CallType, MAX_AUCTION_CALLS, Seat, auction_legality_flags, is_call_legal
from bid.opp_policy_nn import (
    PAD_CALL_ID,
    OpponentPolicyNet,
    extract_recent_calls,
    extract_recent_calls_from_indices,
)
from bid.sampling import PartialState


def _scalar_legal_mask(history: Sequence[Call], my_seat: Seat, dealer: Seat) -> torch.Tensor:
    last_bid, x_ok, xx_ok = auction_legality_flags(list(history), my_seat, dealer)
    lm = torch.zeros(38, dtype=torch.bool)
    for c_i, c_name in enumerate(ga.CALL_NAMES):
        if is_call_legal(parse_call(c_name), last_bid, x_ok, xx_ok):
            lm[c_i] = True
    return lm


def collect_live_teacher_rows(
    student_net: Any,
    teacher_obj: Any,
    teacher_kind: str,
    n_boards: int,
    seed: int,
    style_id: int,
    weight: float,
    board_group_offset: int,
    hist_len: int = 8,
) -> Dict[str, torch.Tensor]:
    """Play `student` vs `teacher` on `n_boards` deals and collect teacher-turn tensors."""
    deals = build_deals(n_boards, seed=seed, include_stratified=False)
    xs: List[torch.Tensor] = []
    recs: List[torch.Tensor] = []
    lms: List[torch.Tensor] = []
    ys: List[int] = []
    styles: List[int] = []
    ws: List[float] = []
    groups: List[int] = []

    for b_idx, deal in enumerate(deals):
        for stud_is_ns in (True, False):
            stud_seats = {Seat.NORTH, Seat.SOUTH} if stud_is_ns else {Seat.EAST, Seat.WEST}
            hist: List[Call] = []
            hist_codes: List[int] = []
            curr = deal.dealer
            while len(hist) < MAX_AUCTION_CALLS:
                ps = PartialState(curr, deal.hands[curr], hist, deal.dealer, deal.vuln)
                if ps.is_auction_over():
                    break
                hand = deal.hands[curr]
                if curr in stud_seats:
                    c_next = student_net.best_call(hand, hist, curr, deal.dealer, deal.vuln)
                else:
                    if teacher_kind == "brill":
                        try:
                            res = teacher_obj.bid(
                                hand, ctx=auction_ctx(hist), seat=curr, dealer=deal.dealer, vul=deal.vuln
                            )
                            c_next = brill_parse_call(res.bid) if (res and getattr(res, "bid", None)) else Call(CallType.PASS)
                        except Exception:
                            c_next = Call(CallType.PASS)
                    else:
                        c_next = teacher_obj.actions(hand, hist, curr, deal.dealer, deal.vuln)[0]

                    c_code = ga.CALL_TO_IDX.get(str(c_next), ga.IDX_PASS)
                    feats = BridgeFeatures.extract_all(hand, hist, curr, deal.dealer, deal.vuln)
                    x_row = ga.encode_feature_dict(feats)
                    rc_row = extract_recent_calls_from_indices(hist_codes, hist_len=hist_len).squeeze(0)
                    lm_row = _scalar_legal_mask(hist, curr, deal.dealer)
                    if bool(lm_row[c_code].item()):
                        xs.append(x_row)
                        recs.append(rc_row)
                        lms.append(lm_row)
                        ys.append(c_code)
                        styles.append(style_id)
                        ws.append(weight)
                        groups.append(board_group_offset + b_idx)

                hist.append(c_next)
                hist_codes.append(ga.CALL_TO_IDX.get(str(c_next), ga.IDX_PASS))
                curr = Seat((curr.value + 1) % 4)

        if teacher_kind == "brill" and (b_idx + 1) % 28 == 0:
            teacher_obj.flush_cache()

    if teacher_kind == "brill":
        teacher_obj.flush_cache()

    return {
        "X": torch.stack(xs, dim=0) if xs else torch.empty((0, ga.NUM_FEATURES)),
        "recent": torch.stack(recs, dim=0) if recs else torch.empty((0, hist_len), dtype=torch.long),
        "lmask": torch.stack(lms, dim=0) if lms else torch.empty((0, 38), dtype=torch.bool),
        "y": torch.tensor(ys, dtype=torch.long),
        "style": torch.tensor(styles, dtype=torch.long),
        "w": torch.tensor(ws, dtype=torch.float32),
        "group": torch.tensor(groups, dtype=torch.long),
    }


@torch.no_grad()
def collect_dsl_rollout_rows(
    tr_bundle: ga.DealBundle,
    student_t: ga.TensorDecisionNet,
    opp_t: ga.TensorDecisionNet,
    style_id: int,
    max_rows: int = 15000,
    weight: float = 1.0,
    board_group_offset: int = 10000,
    hist_len: int = 8,
    seed: int = 17,
) -> Dict[str, torch.Tensor]:
    """Collect vectorized `(X, recent, lmask, target, style)` rows from `tr_bundle`."""
    B = tr_bundle.num_boards
    xs, recs, lms, ys, groups = [], [], [], [], []
    for stud_ns in (True, False):
        env = ga.BatchedAuctionEnv(tr_bundle)
        env.passes_since_last_np = torch.zeros(B, dtype=torch.long)
        for _ in range(MAX_AUCTION_CALLS):
            if bool(env.done.all().item()):
                break
            X, seat = env.build_features()
            lm = env.legal_mask(seat)
            rc = extract_recent_calls(env, hist_len=hist_len)
            stud_turn = ((seat % 2) == 0) if stud_ns else ((seat % 2) != 0)
            opp_turn = (~stud_turn) & (~env.done)
            _, s_calls = student_t.call_scores(X, lm)
            _, o_calls = opp_t.call_scores(X, lm)
            if bool(opp_turn.any().item()):
                idx = torch.where(opp_turn)[0]
                xs.append(X[idx].cpu())
                recs.append(rc[idx].cpu())
                lms.append(lm[idx].cpu())
                ys.append(o_calls[idx].cpu())
                groups.append(idx.cpu() + board_group_offset)
            calls = torch.where(stud_turn, s_calls, o_calls)
            env.step(calls)

    X_all = torch.cat(xs, dim=0)
    rc_all = torch.cat(recs, dim=0)
    lm_all = torch.cat(lms, dim=0)
    y_all = torch.cat(ys, dim=0)
    g_all = torch.cat(groups, dim=0)

    if int(X_all.shape[0]) > max_rows:
        gen = torch.Generator().manual_seed(seed + style_id)
        perm = torch.randperm(int(X_all.shape[0]), generator=gen)[:max_rows]
        X_all, rc_all, lm_all, y_all, g_all = X_all[perm], rc_all[perm], lm_all[perm], y_all[perm], g_all[perm]

    n = int(X_all.shape[0])
    return {
        "X": X_all,
        "recent": rc_all,
        "lmask": lm_all,
        "y": y_all,
        "style": torch.full((n,), style_id, dtype=torch.long),
        "w": torch.full((n,), weight, dtype=torch.float32),
        "group": g_all,
    }


def _dsl_accuracy_on_rows(
    dsl_t: ga.TensorDecisionNet,
    X: torch.Tensor,
    lmask: torch.Tensor,
    y: torch.Tensor,
) -> float:
    if int(X.shape[0]) == 0:
        return 0.0
    _, best = dsl_t.call_scores(X, lmask)
    return float((best == y).to(torch.float32).mean().item())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", default="data/colab_bundle_r5_strat.pt")
    ap.add_argument("--student-dsl", default="system/brill_jps_diff.dsl")
    ap.add_argument("--brill-cache", default="/tmp/brill_r8_s301.json")
    ap.add_argument("--brill-boards", type=int, default=112)
    ap.add_argument("--ben-boards", type=int, default=240)
    ap.add_argument("--dsl-per-style", type=int, default=15000)
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--out-pt", default="data/opp_policy_prior.pt")
    args = ap.parse_args()

    t0 = time.perf_counter()
    # Force CPU to avoid macOS MPS backward NaNs on LayerNorm/Linear
    dev = torch.device("cpu")

    stud_py = load_decision_net_dsl(args.student_dsl)
    stud_t = ga.TensorDecisionNet(stud_py, device="cpu")
    brill_dist_t = ga.TensorDecisionNet.from_dsl("system/brill_distilled.dsl", device="cpu")
    ben_dist_t = ga.TensorDecisionNet.from_dsl("system/ben_21gf_distilled.dsl", device="cpu")

    print(f"[train_opp_prior] Harvesting live Remote Brill ({args.brill_boards} bds, seed=301)...", flush=True)
    brill_client = BrillClient(cache_path=args.brill_cache)
    d_brill = collect_live_teacher_rows(
        stud_py, brill_client, "brill", args.brill_boards, seed=301, style_id=0, weight=5.0, board_group_offset=0
    )
    print(f"  live Brill rows: {int(d_brill['X'].shape[0])}", flush=True)

    print(f"[train_opp_prior] Harvesting PyTorch BEN-21GF ({args.ben_boards} bds, seed=401)...", flush=True)
    ben_bidder = BENPyTorchBidder.from_checkpoint(os.path.join(REPO_ROOT, "data", "ben_21gf_bidder.pt"), name="BEN-21GF")
    d_ben = collect_live_teacher_rows(
        stud_py, ben_bidder, "ben", args.ben_boards, seed=401, style_id=1, weight=4.0, board_group_offset=2000
    )
    print(f"  live BEN rows  : {int(d_ben['X'].shape[0])}", flush=True)

    full_b = ga.DealBundle.load(args.bundle, device="cpu")
    tr_b = jps.slice_bundle(full_b, torch.arange(0, 5000))
    d_bdist = collect_dsl_rollout_rows(
        tr_b, stud_t, brill_dist_t, style_id=0, max_rows=args.dsl_per_style, weight=1.0, board_group_offset=10000
    )
    d_bendist = collect_dsl_rollout_rows(
        tr_b, stud_t, ben_dist_t, style_id=1, max_rows=args.dsl_per_style, weight=1.0, board_group_offset=10000
    )
    print(f"  DSL rows       : brill_dist={int(d_bdist['X'].shape[0])}, ben_dist={int(d_bendist['X'].shape[0])}", flush=True)

    def _split_group(d: Dict[str, torch.Tensor]) -> Tuple[Dict[str, torch.Tensor], Dict[str, torch.Tensor]]:
        # Deterministic 85% / 15% split by board group index
        is_val = (d["group"] % 20) >= 17
        tr_m = ~is_val
        return ({k: v[tr_m] for k, v in d.items()}, {k: v[is_val] for k, v in d.items()})

    tr_parts, val_live_brill = [], None
    val_live_ben = None
    for tag, d in [("brill", d_brill), ("ben", d_ben), ("bdist", d_bdist), ("bendist", d_bendist)]:
        tr_p, val_p = _split_group(d)
        tr_parts.append(tr_p)
        if tag == "brill":
            val_live_brill = val_p
        elif tag == "ben":
            val_live_ben = val_p

    X_tr = torch.cat([p["X"] for p in tr_parts], dim=0)
    rc_tr = torch.cat([p["recent"] for p in tr_parts], dim=0)
    lm_tr = torch.cat([p["lmask"] for p in tr_parts], dim=0)
    y_tr = torch.cat([p["y"] for p in tr_parts], dim=0)
    st_tr = torch.cat([p["style"] for p in tr_parts], dim=0)
    w_tr = torch.cat([p["w"] for p in tr_parts], dim=0)

    torch.manual_seed(42)
    model = OpponentPolicyNet(num_features=ga.NUM_FEATURES, hist_len=8, num_styles=2, hidden_dim=256).to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-4)
    loader = DataLoader(TensorDataset(X_tr, rc_tr, lm_tr, y_tr, st_tr, w_tr), batch_size=512, shuffle=True)

    for ep in range(1, args.epochs + 1):
        model.train()
        tot_l = 0.0
        tot_w = 0.0
        for xb, rcb, lmb, yb, stb, wb in loader:
            opt.zero_grad()
            logits = model.forward_logits(xb, rcb, style_id=stb)
            masked_logits = logits.masked_fill(~lmb, -1e9)
            ce = F.cross_entropy(masked_logits, yb, reduction="none")
            loss = (ce * wb).sum() / wb.sum().clamp(min=1e-6)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            opt.step()
            tot_l += float((ce.detach() * wb).sum().item())
            tot_w += float(wb.sum().item())
        if ep in (1, 4, 8, args.epochs):
            print(f"  epoch {ep:2d}/{args.epochs}: weighted_ce={tot_l / max(1e-6, tot_w):.4f}", flush=True)

    model.eval()
    for pn, p in model.named_parameters():
        assert torch.isfinite(p).all().item(), f"Non-finite parameter {pn}"

    def _eval_split(vp: Dict[str, torch.Tensor], style_id: int) -> Tuple[float, float]:
        if int(vp["X"].shape[0]) == 0:
            return 0.0, 0.0
        with torch.no_grad():
            probs, top1 = model.predict_probs(vp["X"], vp["lmask"], vp["recent"], style_id=style_id)
            acc1 = float((top1 == vp["y"]).to(torch.float32).mean().item())
            top3 = probs.topk(3, dim=-1).indices
            acc3 = float((top3 == vp["y"].unsqueeze(-1)).any(dim=-1).to(torch.float32).mean().item())
            return acc1, acc3

    nn_b1, nn_b3 = _eval_split(val_live_brill, 0)
    dsl_b1 = _dsl_accuracy_on_rows(brill_dist_t, val_live_brill["X"], val_live_brill["lmask"], val_live_brill["y"])
    nn_e1, nn_e3 = _eval_split(val_live_ben, 1)
    dsl_e1 = _dsl_accuracy_on_rows(ben_dist_t, val_live_ben["X"], val_live_ben["lmask"], val_live_ben["y"])

    metrics = {
        "brill_val_n": int(val_live_brill["X"].shape[0]),
        "brill_nn_top1": nn_b1,
        "brill_nn_top3": nn_b3,
        "brill_dsl_top1": dsl_b1,
        "ben_val_n": int(val_live_ben["X"].shape[0]),
        "ben_nn_top1": nn_e1,
        "ben_nn_top3": nn_e3,
        "ben_dsl_top1": dsl_e1,
    }
    print(
        f"[Held-Out Live Val] Brill (n={metrics['brill_val_n']}): NN top1={nn_b1:.3f} top3={nn_b3:.3f} vs brill_distilled top1={dsl_b1:.3f}\n"
        f"                    BEN   (n={metrics['ben_val_n']}): NN top1={nn_e1:.3f} top3={nn_e3:.3f} vs ben_distilled   top1={dsl_e1:.3f}",
        flush=True,
    )

    os.makedirs(os.path.dirname(args.out_pt) or ".", exist_ok=True)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "num_features": ga.NUM_FEATURES,
            "hist_len": 8,
            "num_styles": 2,
            "hidden_dim": 256,
            "metrics": metrics,
        },
        args.out_pt,
    )
    reloaded = OpponentPolicyNet.from_checkpoint(args.out_pt, device="cpu")
    r_p, _ = reloaded.predict_probs(val_live_brill["X"][:4], val_live_brill["lmask"][:4], val_live_brill["recent"][:4], style_id=0)
    assert torch.isfinite(r_p).all().item()
    print(f"Saved & verified -> {args.out_pt} in {time.perf_counter() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
