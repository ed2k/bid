#!/usr/bin/env python3
"""Track 2: On-Policy DAgger + Hybrid SD/DD Counterfactual Mining (`research/dagger_cont_miner.py`).

Harvests on-policy competitive & game/slam disagreement states against:
  - Live/cached Remote Brill on `seed=301` (`96` boards)
  - PyTorch `BEN-21GF` on `seed=401` (`240` boards)

Scores every `c_teacher != c_student` disagreement via `BatchedAuctionEnv`
continuation rollouts + `SingleDummyContractEvaluator` `"hybrid"` (`50% SD + 50% DD`),
keeps teacher-student agreements as negative controls, fits selective depth-3
`ID3DecisionTree`s per `subslice_distill` sub-slice (`priority=650`), and applies a
two-tier acceptance gate:
  1) 5-opponent league Train (`>= +4.0 IMP`) + Val (`> 0.0 IMP`) on `colab_bundle_r5_strat.pt`
  2) Non-negative (`>= 0 IMP`) on disjoint `seed=305` matches vs. Remote Brill (`32` bds)
     and `BEN-21GF` (`64` bds).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
if os.path.join(REPO_ROOT, "research") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "research"))

import gpu_arena as ga
import jps_search as jps
import subslice_distill as sd
import team_match as tm
from bid.arena import BiddingArena
from bid.brill import BrillClient
from bid.brill.convert import auction_ctx, parse_call as brill_parse_call
from bid.decision_net import DecisionNet, DecisionNetRule, RuleCondition
from bid.diff_dsl_net import DiffDSLNet, compact_dsl_file
from bid.epbot_adapter import BENPyTorchBidder
from bid.eval_vs_dds import build_deals, load_decision_net_dsl, parse_call
from bid.features import BridgeFeatures
from bid.learner import ID3DecisionTree
from bid.models import Call, CallType, Seat
from bid.sampling import PartialState
from bid.single_dummy_nn import SingleDummyContractEvaluator


def _make_row_from_feats(feats: Dict[str, Any]) -> Any:
    obj = sd._NUM_ROW_CLS()
    for k in sd.NUMERIC_ID3_KEYS:
        v = feats[k]
        setattr(obj, k, 1.0 if isinstance(v, bool) and v else (0.0 if isinstance(v, bool) else float(v)))
    return obj


class _DetDSLWrapper:
    """Single-call wrapper matching GPU `TensorDecisionNet` priority winner."""

    def __init__(self, net: DecisionNet, name: str = "dsl"):
        self.net = net
        self.name = name

    def actions(self, hand: Any, history: Sequence[Call], seat: Seat, dealer: Seat, vuln: int) -> List[Call]:
        return [self.net.best_call(hand, list(history), seat, dealer, vuln)]


def _winning_priority(net: DecisionNet, hand: Any, history: Sequence[Call], seat: Seat, dealer: Seat, vuln: int) -> float:
    feats = BridgeFeatures.extract_all(hand, list(history), seat, dealer, vuln)
    c_win = net.best_call(hand, list(history), seat, dealer, vuln)
    best_p = 0.0
    for r in net.rules:
        if (not r.is_negative) and r.call == c_win and r.matches(feats):
            best_p = max(best_p, float(r.priority))
    return best_p


def harvest_teacher_trajectories(
    student_net: DecisionNet,
    teacher_obj: Any,
    teacher_name: str,
    n_boards: int,
    seed: int,
    query_mode: str = "all_post_open",
) -> Tuple[List[Any], List[Dict[str, Any]]]:
    """Play on-policy trajectories (`student NS vs teacher EW` and vice versa) and record turns."""
    deals = build_deals(n_boards, seed=seed, include_stratified=False)
    records: List[Dict[str, Any]] = []

    for b_idx, deal in enumerate(deals):
        for stud_is_ns in (True, False):
            stud_seats = {Seat.NORTH, Seat.SOUTH} if stud_is_ns else {Seat.EAST, Seat.WEST}
            hist: List[Call] = []
            curr = deal.dealer
            while len(hist) < 28:
                ps = PartialState(curr, deal.hands[curr], hist, deal.dealer, deal.vuln)
                if ps.is_auction_over():
                    break
                hand = deal.hands[curr]
                if curr in stud_seats:
                    feats = BridgeFeatures.extract_all(hand, hist, curr, deal.dealer, deal.vuln)
                    c_stud = student_net.best_call(hand, hist, curr, deal.dealer, deal.vuln)
                    sl_name = sd.classify_subslice_dict(feats)
                    # Only harvest sub-sliced turns below the 900-priority convention layer
                    if sl_name is not None and _winning_priority(student_net, hand, hist, curr, deal.dealer, deal.vuln) < 900.0:
                        should_q = True
                        if query_mode == "comp_or_lvl2":
                            should_q = bool(feats["opponents_bid"]) or int(feats["last_bid_level"]) >= 2
                        if should_q:
                            if teacher_name == "brill":
                                try:
                                    res = teacher_obj.bid(
                                        hand, ctx=auction_ctx(hist), seat=curr, dealer=deal.dealer, vul=deal.vuln
                                    )
                                    c_teach = brill_parse_call(res.bid) if (res and getattr(res, "bid", None)) else c_stud
                                except Exception:
                                    c_teach = c_stud
                            else:
                                c_teach = teacher_obj.actions(hand, hist, curr, deal.dealer, deal.vuln)[0]
                            records.append(
                                {
                                    "teacher": teacher_name,
                                    "board_idx": b_idx,
                                    "stud_is_ns": stud_is_ns,
                                    "turn": len(hist),
                                    "prefix": [ga.CALL_TO_IDX.get(str(x), ga.IDX_PASS) for x in hist],
                                    "slice": sl_name,
                                    "c_stud": ga.CALL_TO_IDX.get(str(c_stud), ga.IDX_PASS),
                                    "c_teach": ga.CALL_TO_IDX.get(str(c_teach), ga.IDX_PASS),
                                    "row": _make_row_from_feats(feats),
                                }
                            )
                    next_c = c_stud
                else:
                    if teacher_name == "brill":
                        try:
                            res = teacher_obj.bid(
                                hand, ctx=auction_ctx(hist), seat=curr, dealer=deal.dealer, vul=deal.vuln
                            )
                            next_c = brill_parse_call(res.bid) if (res and getattr(res, "bid", None)) else Call(CallType.PASS)
                        except Exception:
                            next_c = Call(CallType.PASS)
                    else:
                        next_c = teacher_obj.actions(hand, hist, curr, deal.dealer, deal.vuln)[0]
                hist.append(next_c)
                curr = Seat((curr.value + 1) % 4)
        if teacher_name == "brill" and (b_idx + 1) % 24 == 0:
            teacher_obj.flush_cache()

    if teacher_name == "brill":
        teacher_obj.flush_cache()
    return deals, records


def score_disagreements_hybrid(
    deals: Sequence[Any],
    bundle: ga.DealBundle,
    records: List[Dict[str, Any]],
    student_t: ga.TensorDecisionNet,
    opp_t: ga.TensorDecisionNet,
    sd_eval: Optional[SingleDummyContractEvaluator],
) -> None:
    """Populate `hybrid_gain` (IMPs of `c_teach` vs `c_stud`) on disagreement records."""
    dis_idxs = [i for i, r in enumerate(records) if r["c_teach"] != r["c_stud"]]
    if not dis_idxs:
        return

    groups: Dict[Tuple[bool, int], List[int]] = defaultdict(list)
    for i in dis_idxs:
        records[i]["hybrid_gain"] = 0.0
        groups[(records[i]["stud_is_ns"], records[i]["turn"])].append(i)

    dev = bundle.hand_features.device
    for (stud_is_ns, turn), g_idxs in groups.items():
        m = len(g_idxs)
        b_idx_t = torch.tensor([records[i]["board_idx"] for i in g_idxs], dtype=torch.long, device=dev)
        pref_t = torch.tensor([records[i]["prefix"] for i in g_idxs], dtype=torch.long, device=dev)
        c_teach_t = torch.tensor([records[i]["c_teach"] for i in g_idxs], dtype=torch.long, device=dev)
        c_stud_t = torch.tensor([records[i]["c_stud"] for i in g_idxs], dtype=torch.long, device=dev)

        sub_rep = jps.slice_bundle(bundle, torch.cat([b_idx_t, b_idx_t], dim=0))
        env = ga.BatchedAuctionEnv(sub_rep)
        env.passes_since_last_np = torch.zeros(2 * m, dtype=torch.long, device=dev)
        for step_k in range(turn):
            sc = pref_t[:, step_k].repeat(2)
            env.step(sc)

        env.step(torch.cat([c_teach_t, c_stud_t], dim=0))
        for _ in range(turn + 1, ga.MAX_AUCTION_CALLS):
            if bool(env.done.all().item()):
                break
            X_r, seat_r = env.build_features()
            lm_r = env.legal_mask(seat_r)
            is_ns = (seat_r % 2) == 0
            cand_turn = is_ns if stud_is_ns else (~is_ns)
            _, s_calls = student_t.call_scores(X_r, lm_r)
            _, o_calls = opp_t.call_scores(X_r, lm_r)
            env.step(torch.where(cand_turn, s_calls, o_calls))

        dd_ns = env.terminal_ns_scores()
        if sd_eval is not None:
            deals_rep = [deals[records[i]["board_idx"]] for i in g_idxs] * 2
            sd_ns = sd_eval.evaluate_env_terminals(deals_rep, env)
            ns_sc = 0.50 * sd_ns + 0.50 * dd_ns
        else:
            ns_sc = dd_ns
        caller_sc = ns_sc if stud_is_ns else -ns_sc
        imps = ga.points_to_imps_tensor(caller_sc[:m] - caller_sc[m:]).to(torch.float32).tolist()
        for r_idx, g_imp in zip(g_idxs, imps):
            records[r_idx]["hybrid_gain"] = float(g_imp)


def synthesize_dagger_proposals(
    records: Sequence[Dict[str, Any]],
    min_gain: float = 2.0,
    min_pos_per_slice_call: int = 3,
    min_leaf_rows: int = 5,
    min_leaf_pos_gain: float = 1.0,
) -> List[Tuple[float, DecisionNetRule, Dict[str, Any]]]:
    """Fit selective ID3 trees per sub-slice using positive-gain disagreements + agreement controls."""
    by_slice: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_slice[rec["slice"]].append(rec)

    proposals: List[Tuple[float, DecisionNetRule, Dict[str, Any]]] = []
    cand_features = list(sd.NUMERIC_ID3_KEYS)

    for sl_name, sl_recs in sorted(by_slice.items()):
        pos_recs = [r for r in sl_recs if r["c_teach"] != r["c_stud"] and r.get("hybrid_gain", 0.0) >= min_gain]
        pos_call_counts = Counter(r["c_teach"] for r in pos_recs)
        eligible_calls = {c for c, cnt in pos_call_counts.items() if cnt >= min_pos_per_slice_call}
        if not eligible_calls:
            continue

        # Target call = c_teach on qualifying positive disagreements, else c_stud (negative control)
        rows = [r["row"] for r in sl_recs]
        labels: List[Call] = []
        gains: List[float] = []
        changed_flags: List[bool] = []
        for r in sl_recs:
            is_pos = (
                r["c_teach"] != r["c_stud"]
                and r["c_teach"] in eligible_calls
                and r.get("hybrid_gain", 0.0) >= min_gain
            )
            tgt_c = r["c_teach"] if is_pos else r["c_stud"]
            labels.append(parse_call(ga.CALL_NAMES[tgt_c]))
            gains.append(float(r.get("hybrid_gain", 0.0)) if r["c_teach"] != r["c_stud"] else 0.0)
            changed_flags.append(bool(r["c_teach"] != r["c_stud"]))

        tree = ID3DecisionTree(max_depth=4, min_samples_split=8)
        tree.fit(rows, labels, candidate_features=cand_features)
        leaves = sd._collect_leaf_paths_and_indices(tree.root, rows)
        guard_conds = [RuleCondition(k, op, val) for k, op, val in sd.SUBSLICE_GUARDS[sl_name]]

        leaf_idx = 0
        for path_conds, pred_call, idxs in leaves:
            if pred_call is None or len(idxs) < min_leaf_rows:
                continue
            pred_c = ga.CALL_TO_IDX.get(str(pred_call))
            if pred_c not in eligible_calls:
                continue
            n_ch = sum(1 for i in idxs if sl_recs[i]["c_stud"] != pred_c)
            if n_ch < min_pos_per_slice_call:
                continue
            # Leaf expected hybrid gain across rows matching this leaf
            leaf_gains = [
                (sl_recs[i].get("hybrid_gain", 0.0) if sl_recs[i]["c_teach"] == pred_c else (-abs(sl_recs[i].get("hybrid_gain", 0.0)) if sl_recs[i]["c_teach"] != sl_recs[i]["c_stud"] else 0.0))
                for i in idxs
                if sl_recs[i]["c_stud"] != pred_c
            ]
            if not leaf_gains:
                continue
            mean_g = sum(leaf_gains) / len(leaf_gains)
            if mean_g < min_leaf_pos_gain:
                continue

            leaf_idx += 1
            rid = f"T2_DAG_{sl_name}_P{leaf_idx}_{ga.CALL_NAMES[pred_c]}"
            conds = [RuleCondition(c.key, c.op, c.value) for c in guard_conds] + list(path_conds)
            rule = DecisionNetRule(
                rule_id=rid,
                call=pred_call,
                conditions=conds,
                priority=650,
                is_negative=False,
                description=f"Track 2 hybrid SD/DD DAgger rule ({sl_name})",
            )
            sd_g = (
                math.sqrt(sum((x - mean_g) ** 2 for x in leaf_gains) / (len(leaf_gains) - 1))
                if len(leaf_gains) > 1
                else 0.0
            )
            t_stat = (mean_g / (sd_g / math.sqrt(len(leaf_gains)))) if sd_g > 1e-6 else mean_g
            score = sum(leaf_gains) * (n_ch / (n_ch + 8.0))
            meta = {
                "slice": sl_name,
                "n_leaf": len(idxs),
                "n_changed": n_ch,
                "mean_gain": mean_g,
                "t_stat": t_stat,
            }
            proposals.append((score, rule, meta))

        print(f"  [Track 2] {sl_name:<26}: {len(sl_recs):4d} states ({len(pos_recs):2d} pos dis) -> {leaf_idx} rules", flush=True)

    proposals.sort(key=lambda x: x[0], reverse=True)
    return proposals


def _val_external_seed305(
    cand_net: DecisionNet,
    deals_brill: Sequence[Any],
    deals_ben: Sequence[Any],
    brill_client: Optional[BrillClient],
    ben_bidder: BENPyTorchBidder,
    seed: int = 305,
) -> Tuple[Optional[int], int]:
    """Return `(stud_total_vs_brill_32, stud_total_vs_ben_64)` on disjoint validation seed=305."""
    arena = BiddingArena(deterministic=True)
    stud = _DetDSLWrapper(cand_net, name="cand")
    tot_brill: Optional[int] = None
    if brill_client is not None:
        rem = tm.RemoteBrill(brill_client)
        res_br = tm.play_match(rem, stud, list(deals_brill), arena, seed, "remote_brill", "cand")
        brill_client.flush_cache()
        tot_brill = -int(res_br["total"])
    res_bn = tm.play_match(ben_bidder, stud, list(deals_ben), arena, seed, "BEN-21GF", "cand")
    tot_ben = -int(res_bn["total"])
    return tot_brill, tot_ben


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", default="data/colab_bundle_r5_strat.pt")
    ap.add_argument("--dsl", default="system/brill_jps_diff.dsl")
    ap.add_argument("--out-dsl", default="system/brill_jps_diff.dsl")
    ap.add_argument("--brill-boards", type=int, default=96)
    ap.add_argument("--ben-boards", type=int, default=240)
    ap.add_argument("--brill-seed", type=int, default=301)
    ap.add_argument("--ben-seed", type=int, default=401)
    ap.add_argument("--val-seed", type=int, default=305)
    ap.add_argument("--min-train-gain", type=float, default=4.0)
    ap.add_argument("--skip-remote-brill", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    t0 = time.perf_counter()
    base_py = load_decision_net_dsl(args.dsl)
    student_t = ga.TensorDecisionNet(base_py, device="cpu")
    sd_path = os.path.join(REPO_ROOT, "data", "ben_sd_lead.pt")
    sd_eval = SingleDummyContractEvaluator.from_checkpoint(sd_path, device="cpu") if os.path.exists(sd_path) else None

    ben_bidder = BENPyTorchBidder.from_checkpoint(os.path.join(REPO_ROOT, "data", "ben_21gf_bidder.pt"), name="BEN-21GF")
    ben_opp_t = ga.TensorDecisionNet.from_dsl("system/ben_21gf_distilled.dsl", device="cpu")
    brill_opp_t = ga.TensorDecisionNet.from_dsl("system/brill_distilled.dsl", device="cpu")

    all_records: List[Dict[str, Any]] = []
    brill_client: Optional[BrillClient] = None
    if not args.skip_remote_brill and args.brill_boards > 0:
        brill_client = BrillClient(cache_path="/tmp/brill_dagger_r7_s301.json", timeout=25, retries=2)
        try:
            probe = brill_client.bid("AKQ2.J54.T98.762", ctx="", seat=Seat.NORTH, dealer=Seat.NORTH, vul=0)
            if not probe or not getattr(probe, "bid", None):
                brill_client = None
        except Exception as exc:
            print(f"[Track 2] Remote Brill unreachable ({exc}); skipping live Brill harvest.", flush=True)
            brill_client = None

    if brill_client is not None:
        print(f"Harvesting Remote Brill on {args.brill_boards} boards (seed={args.brill_seed})...", flush=True)
        br_deals, br_recs = harvest_teacher_trajectories(
            base_py, brill_client, "brill", args.brill_boards, args.brill_seed, query_mode="comp_or_lvl2"
        )
        print(f"  Harvested {len(br_recs)} Brill states; precomputing DD bundle...", flush=True)
        br_bundle = ga.DealBundle.from_deals(br_deals, compute_dd=True, device="cpu")
        score_disagreements_hybrid(br_deals, br_bundle, br_recs, student_t, brill_opp_t, sd_eval)
        all_records.extend(br_recs)

    if args.ben_boards > 0:
        print(f"Harvesting BEN-21GF on {args.ben_boards} boards (seed={args.ben_seed})...", flush=True)
        bn_deals, bn_recs = harvest_teacher_trajectories(
            base_py, ben_bidder, "ben", args.ben_boards, args.ben_seed, query_mode="all_post_open"
        )
        print(f"  Harvested {len(bn_recs)} BEN states; precomputing DD bundle...", flush=True)
        bn_bundle = ga.DealBundle.from_deals(bn_deals, compute_dd=True, device="cpu")
        score_disagreements_hybrid(bn_deals, bn_bundle, bn_recs, student_t, ben_opp_t, sd_eval)
        all_records.extend(bn_recs)

    proposals = synthesize_dagger_proposals(all_records)
    print(f"Track 2 Tier-1 proposals: {len(proposals)}", flush=True)
    if not proposals:
        return 0

    full = ga.DealBundle.load(args.bundle, device="cpu")
    tr_b = jps.slice_bundle(full, torch.arange(0, 5000))
    val_b = jps.slice_bundle(full, torch.arange(5000, 7500))
    league = [
        student_t,
        brill_opp_t,
        ga.TensorDecisionNet.from_dsl("system/brill_distilled_shipdd.dsl", device="cpu"),
        ga.TensorDecisionNet.from_dsl("system/brill_gpu_evolved.dsl", device="cpu"),
        ben_opp_t,
    ]
    out_net, accepted = sd.gate_rules_multi_opponent(
        base_py, proposals, tr_b, val_b, league, min_train_gain=args.min_train_gain, max_candidates_eval=40
    )
    if not accepted:
        print(f"Track 2: 0 candidates passed Tier-1 Train/Val gate ({time.perf_counter() - t0:.1f}s).")
        return 0

    # Tier 2: Check disjoint validation matches on seed=305 (32 bds Brill + 64 bds BEN)
    val_br_deals = build_deals(32, seed=args.val_seed, include_stratified=False)
    val_bn_deals = build_deals(64, seed=args.val_seed, include_stratified=False)
    val_client = BrillClient(cache_path="/tmp/brill_dagger_r7_val305.json", timeout=25, retries=2) if brill_client is not None else None
    base_br, base_bn = _val_external_seed305(base_py, val_br_deals, val_bn_deals, val_client, ben_bidder, seed=args.val_seed)
    print(f"  [Track 2 Tier-2 seed={args.val_seed} base] Brill_32={base_br} IMP, BEN_64={base_bn:+d} IMP", flush=True)

    kept_entries = sorted(accepted, key=lambda x: x[3])  # ascending by val_gain so weakest drop first if needed
    kept_rules = [e[0] for e in kept_entries]
    while kept_rules:
        test_net = DecisionNet(base_py.name)
        test_net.rules = list(base_py.rules) + kept_rules
        cand_br, cand_bn = _val_external_seed305(test_net, val_br_deals, val_bn_deals, val_client, ben_bidder, seed=args.val_seed)
        d_br = (cand_br - base_br) if (cand_br is not None and base_br is not None) else 0
        d_bn = cand_bn - base_bn
        print(f"  [Track 2 Tier-2 {len(kept_rules)} rules] delta Brill_32={d_br:+d} IMP, delta BEN_64={d_bn:+d} IMP", flush=True)
        if d_br >= 0 and d_bn >= 0:
            break
        # Drop weakest rule and re-verify
        dropped = kept_rules.pop(0)
        print(f"    Dropping {dropped.rule_id} to maintain non-negative Tier-2 validation.", flush=True)

    if kept_rules and not args.dry_run:
        final_net = DecisionNet(base_py.name)
        final_net.rules = list(base_py.rules) + kept_rules
        dn = DiffDSLNet(final_net, device="cpu")
        n_exp = dn.export_dsl(args.out_dsl)
        compact_dsl_file(args.out_dsl, args.out_dsl)
        print(f"Track 2 exported {len(kept_rules)} gated rules -> {args.out_dsl} ({n_exp} rules) in {time.perf_counter() - t0:.1f}s")
    else:
        print(f"Track 2 finished ({len(kept_rules)} rules kept) in {time.perf_counter() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
