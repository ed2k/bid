#!/usr/bin/env python3
"""Round 9: Support After Interference & Reopening Track (`research/support_interference_track.py`).

Runs strictly on Train[0:5000], Val[5000:7500], and disjoint seed=305 (never touching
HeldOut[7500:10000], Seed7_500, or test seeds 101/202/303/7/42/99):
1. Fetches systematic competitive/support/preempt/reopening prefixes from Brill
   into `data/brill_comp_responses.json` and rebuilds `system/brill_comp_constraints.json`.
2. Builds `brill_agg_opp` (`brill_distilled.dsl` + depth-1 Brill 1/2-level suit overcalls)
   and evaluates Round-9 scaffold families `F1..F4` + standalone leave-one-out pruning
   on `Val2500` across the 6 standard opponents + `brill_agg_opp`.
3. Runs strain-conditioned `subslice_distill` + expanded `brill_comp_harvest` with
   `allow_doubles=False`, `max_opp_val_drop=3.0`, `sd_weight=0.5`.
4. Gates `{d7d5eec, r9_cand_scaffolds, r9_cand_subslice, r9_cand_full}` on `seed=305`
   (`48` bds `remote_brill` cached in `/tmp/brill_r9_val305.json` + `64` bds `BEN-21GF`,
   `det` & `hybrid`), adopts the winner into `system/brill_jps_diff.dsl`, and CPU-recalibrates
   `data/diff_dsl_jps.pt`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import time
from typing import Any, Dict, List, Sequence, Set, Tuple

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
if os.path.join(REPO_ROOT, "research") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "research"))

import brill_comp_harvest as bch
import graft_conventions as gc
import gpu_arena as ga
import jps_search as jps
import subslice_distill as ssd
import team_match as tm
from bid.arena import BiddingArena
from bid.bayesian_search import BayesianSingleDummyBidder
from bid.brill import BrillClient
from bid.decision_net import DecisionNet, DecisionNetRule, RuleCondition
from bid.diff_dsl_net import DiffDSLNet, compact_dsl_file
from bid.epbot_adapter import BENPyTorchBidder
from bid.eval_vs_dds import build_deals, load_decision_net_dsl

PAIRED_CONTINUATION_TOKENS = ("OPEN_JUMP", "OPEN_COMP", "JORDAN_", "OC_ACCEPT", "OC2_ACCEPT")


def _load_league(base_py: DecisionNet, responses: Dict[str, List[Dict[str, Any]]], dev: torch.device):
    opp_start = ga.TensorDecisionNet(base_py, device=dev)
    opp_bd = ga.TensorDecisionNet.from_dsl("system/brill_distilled.dsl", device=dev)
    opp_ship = ga.TensorDecisionNet.from_dsl("system/brill_distilled_shipdd.dsl", device=dev)
    opp_ev = ga.TensorDecisionNet.from_dsl("system/brill_gpu_evolved.dsl", device=dev)
    opp_champ = ga.TensorDecisionNet.from_dsl("system/champion_system.dsl", device=dev)
    opp_ben = ga.TensorDecisionNet.from_dsl("system/ben_21gf_distilled.dsl", device=dev)

    # Aggressive competitive sparring opponent: brill_distilled + Brill depth-1 suit overcalls
    bd_py = load_decision_net_dsl("system/brill_distilled.dsl")
    depth1_resp = {k: v for k, v in responses.items() if k in ("1C", "1D", "1H", "1S")}
    oc_rules = bch.translate_competitive_brill_rules(depth1_resp, {r.rule_id for r in bd_py.rules})
    agg_rules = list(bd_py.rules)
    added_oc = 0
    for r in oc_rules:
        if r.call.strain is not None and r.call.strain.name != "NT" and r.call.level <= 2:
            agg_rules.append(
                DecisionNetRule(
                    rule_id=f"AGG_{r.rule_id}",
                    call=r.call,
                    conditions=list(r.conditions),
                    priority=500,
                    is_negative=False,
                    description=r.description,
                )
            )
            added_oc += 1
    agg_py = DecisionNet("brill_agg_opp")
    agg_py.rules = agg_rules
    opp_agg = ga.TensorDecisionNet(agg_py, device=dev)
    print(f"[League] Built brill_agg_opp with +{added_oc} Brill depth-1 overcall rules", flush=True)

    std_opps = [
        ("start", opp_start),
        ("brill_dist", opp_bd),
        ("shipdd", opp_ship),
        ("evolved", opp_ev),
        ("champion", opp_champ),
        ("ben_dist", opp_ben),
    ]
    return std_opps, opp_agg


def _eval_rules_on_opps(
    bundle: ga.DealBundle,
    cand_py: DecisionNet,
    std_opps: Sequence[Tuple[str, ga.TensorDecisionNet]],
    opp_agg: ga.TensorDecisionNet,
    sd_weight: float,
) -> Tuple[int, Dict[str, int], int]:
    old_w = bundle.eval_sd_weight
    bundle.eval_sd_weight = float(sd_weight)
    try:
        cand_t = ga.TensorDecisionNet(cand_py, device=bundle.hand_features.device)
        per_opp: Dict[str, int] = {}
        for oname, o_net in std_opps:
            res = ga.gpu_team_match(bundle, cand_t, o_net)
            per_opp[oname] = int(res["total"])
        sum6 = sum(per_opp.values())
        agg_imp = int(ga.gpu_team_match(bundle, cand_t, opp_agg)["total"])
        return sum6, per_opp, agg_imp
    finally:
        bundle.eval_sd_weight = old_w


def _merge_rules(base_py: DecisionNet, extra: Sequence[DecisionNetRule], name: str) -> DecisionNet:
    existing = {r.rule_id for r in base_py.rules}
    merged = list(base_py.rules) + [r for r in extra if r.rule_id not in existing]
    out = DecisionNet(name)
    out.rules = merged
    return out


def _prune_standalone_scaffold_rules(
    base_py: DecisionNet,
    scaff_rules: Sequence[DecisionNetRule],
    val_b: ga.DealBundle,
    league6: Sequence[ga.TensorDecisionNet],
    max_sum6_drop: float = 10.0,
) -> Tuple[DecisionNet, List[str]]:
    """Leave-one-out check on `Val2500` (DD `w=0.0`) for standalone non-paired Round-9 rules."""
    old_w = val_b.eval_sd_weight
    val_b.eval_sd_weight = 0.0
    dev = val_b.hand_features.device
    try:
        full_py = _merge_rules(base_py, scaff_rules, f"{base_py.name}_r9")
        base_ids = {r.rule_id for r in base_py.rules}
        kept_extra = [r for r in scaff_rules if r.rule_id not in base_ids]
        dropped: List[str] = []

        cur_py = full_py
        cur_t = ga.TensorDecisionNet(cur_py, device=dev)
        base_recs = [ssd._record_baseline_trajectories(val_b, cur_t, o) for o in league6]

        for r in list(kept_extra):
            if any(tok in r.rule_id for tok in PAIRED_CONTINUATION_TOKENS):
                continue
            # Evaluate net without rule `r` across touched Val boards only (exact!)
            alt_rules = [x for x in cur_py.rules if x.rule_id != r.rule_id]
            alt_py = DecisionNet(cur_py.name)
            alt_py.rules = alt_rules
            alt_t = ga.TensorDecisionNet(alt_py, device=dev)

            # Find boards where leaving out `r` changes at least one decision vs `cur_t`
            sum_delta_keep = 0.0
            for opp, rec in zip(league6, base_recs):
                vX, vlm, vcall, vb = rec["vX"], rec["vlm"], rec["vcall"], rec["vb"]
                if int(vX.shape[0]) == 0:
                    continue
                _, alt_c = alt_t.call_scores(vX, vlm)
                diff_b = torch.unique(vb[alt_c != vcall])
                if int(diff_b.numel()) == 0:
                    continue
                sub = jps.slice_bundle(val_b, diff_b)
                _, s1 = ga.play_boards_batched(sub, alt_t, opp)
                _, s2 = ga.play_boards_batched(sub, opp, alt_t)
                alt_imps = ga.points_to_imps_tensor(s1 - s2).to(torch.float32)
                keep_imps = rec["imps"][diff_b]
                sum_delta_keep += float((keep_imps - alt_imps).sum().item())

            if sum_delta_keep < -max_sum6_drop:
                dropped.append(r.rule_id)
                print(f"  [PRUNE R9] Dropping standalone {r.rule_id:<32} (Val sum6 contribution {sum_delta_keep:+.1f} IMP)", flush=True)
                cur_py = alt_py
                cur_t = alt_t
                base_recs = [ssd._record_baseline_trajectories(val_b, cur_t, o) for o in league6]
            elif abs(sum_delta_keep) > 0.5:
                print(f"  [KEEP  R9] {r.rule_id:<32} Val sum6 contribution {sum_delta_keep:+.1f} IMP", flush=True)

        return cur_py, dropped
    finally:
        val_b.eval_sd_weight = old_w


def _export_compacted(net_py: DecisionNet, out_dsl: str) -> str:
    dn = DiffDSLNet(net_py, device="cpu")
    dn.export_dsl(out_dsl)
    compact_dsl_file(out_dsl, out_dsl)
    return out_dsl


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-dsl", default="/tmp/d7d5eec_brill_jps_diff.dsl")
    ap.add_argument("--base-pt", default="/tmp/d7d5eec_diff_dsl_jps.pt")
    ap.add_argument("--bundle", default="data/colab_bundle_r5_strat.pt")
    ap.add_argument("--cache-json", default="data/brill_comp_responses.json")
    ap.add_argument("--out-constraints", default="system/brill_comp_constraints.json")
    ap.add_argument("--sd-weight", type=float, default=0.5)
    ap.add_argument("--seed305-cache", default="/tmp/brill_r9_val305.json")
    ap.add_argument("--adopt", action="store_true", help="Adopt seed=305 winner into system/brill_jps_diff.dsl + recalibrate CPU")
    args = ap.parse_args()

    t0 = time.perf_counter()
    dev = torch.device("cpu")

    # 1. Harvest systematic Brill prefixes + rebuild sound constraint table
    full = ga.DealBundle.load(args.bundle, device=dev)
    tr_b = jps.slice_bundle(full, torch.arange(0, 5000, device=dev))
    val_b = jps.slice_bundle(full, torch.arange(5000, 7500, device=dev))

    base_py = load_decision_net_dsl(args.base_dsl)
    cand_t = ga.TensorDecisionNet(base_py, device=dev)
    opp_bd_tmp = ga.TensorDecisionNet.from_dsl("system/brill_distilled.dsl", device=dev)
    opp_ch_tmp = ga.TensorDecisionNet.from_dsl("system/champion_system.dsl", device=dev)
    opp_bn_tmp = ga.TensorDecisionNet.from_dsl("system/ben_21gf_distilled.dsl", device=dev)

    top_pfxs = bch.collect_top_competitive_prefixes(tr_b, cand_t, [opp_bd_tmp, opp_ch_tmp, opp_bn_tmp], max_prefixes=220)
    sys_pfxs = bch.build_systematic_interference_prefixes()
    merged_pfxs = list(dict.fromkeys([p for p, _ in top_pfxs] + sys_pfxs))
    print(f"[Harvest] {len(top_pfxs)} self-play + {len(sys_pfxs)} systematic -> {len(merged_pfxs)} prefixes", flush=True)
    responses = bch.fetch_brill_responses(merged_pfxs, args.cache_json, workers=6)
    bch.build_sound_constraint_table(responses, args.out_constraints)

    # 2. Load league & run F1..F4 ablations on Val2500
    std_opps, opp_agg = _load_league(base_py, responses, dev)
    league6 = [o for _, o in std_opps]
    league7 = league6 + [opp_agg]

    families = gc.build_round9_support_scaffolds()
    all_scaff = [r for fam in ("F1_resp_vs_interference", "F2_advancer_support", "F3_weak2_preempt_raises", "F4_opener_reopen_and_fit_compete") for r in families[fam]]

    print("\n=== Val2500 Scaffold Family Ablation ===", flush=True)
    for label, rules in [
        ("base (d7d5eec)", []),
        ("+F1_resp_vs_interference", families["F1_resp_vs_interference"]),
        ("+F2_advancer_support", families["F2_advancer_support"]),
        ("+F3_weak2_preempt_raises", families["F3_weak2_preempt_raises"]),
        ("+F4_opener_reopen_and_fit_compete", families["F4_opener_reopen_and_fit_compete"]),
        ("+F1+F2+F3+F4 (unpruned)", all_scaff),
    ]:
        net_v = _merge_rules(base_py, rules, f"{base_py.name}_{label}")
        s6_0, per0, agg0 = _eval_rules_on_opps(val_b, net_v, std_opps, opp_agg, sd_weight=0.0)
        s6_5, _, agg5 = _eval_rules_on_opps(val_b, net_v, std_opps, opp_agg, sd_weight=args.sd_weight)
        print(f"  {label:<36}: DD sum6={s6_0:+6d} champ={per0['champion']:+5d} agg={agg0:+5d} | SD0.5 sum6={s6_5:+6d} agg={agg5:+5d}", flush=True)

    print("\n=== Standalone Leave-One-Out Pruning on Val2500 (DD w=0.0, drop>10) ===", flush=True)
    scaff_py, dropped_ids = _prune_standalone_scaffold_rules(base_py, all_scaff, val_b, league6, max_sum6_drop=10.0)
    scaff_dsl = _export_compacted(scaff_py, "/tmp/r9_cand_scaffolds.dsl")
    s6_sc, per_sc, agg_sc = _eval_rules_on_opps(val_b, load_decision_net_dsl(scaff_dsl), std_opps, opp_agg, sd_weight=0.0)
    print(f"  Pruned scaffolds ({len(scaff_py.rules)} rules, dropped {len(dropped_ids)}): Val DD sum6={s6_sc:+d} champ={per_sc['champion']:+d} agg={agg_sc:+d}", flush=True)

    # 3. Strain-conditioned subslice_distill + expanded brill_comp_harvest
    tr_b.eval_sd_weight = float(args.sd_weight)
    val_b.eval_sd_weight = float(args.sd_weight)
    scaff_loaded = load_decision_net_dsl(scaff_dsl)
    scaff_t = ga.TensorDecisionNet(scaff_loaded, device=dev)
    sparring = [std_opps[1][1], std_opps[3][1], std_opps[5][1], opp_agg]
    print("\n=== Strain-Conditioned Track 1 Sub-Slice Distill (max_opp_val_drop=3.0, no X) ===", flush=True)
    t1_props = ssd.mine_subslice_candidate_rules(
        tr_b, scaff_t, sparring, max_per_slice=2400, allow_doubles=False
    )
    if not t1_props:
        t1_props = ssd.mine_subslice_candidate_rules(
            tr_b, scaff_t, sparring, max_per_slice=2400, max_depth=4,
            min_samples_split=16, min_leaf_rows=10, min_leaf_gain=0.55,
            min_leaf_t=1.50, label_imp_thresh=1.5, allow_doubles=False,
        )
    sub_py, sub_acc = ssd.gate_rules_multi_opponent(
        scaff_loaded, t1_props, tr_b, val_b, league7,
        min_train_gain=6.0, max_candidates_eval=45, max_opp_val_drop=3.0,
    )
    print(f"[Track 1 Strain-Split] Accepted {len(sub_acc)} rules", flush=True)
    sub_dsl = _export_compacted(sub_py, "/tmp/r9_cand_subslice.dsl")

    print("\n=== Expanded Brill Competitive Harvest (max_opp_val_drop=3.0, no X) ===", flush=True)
    sub_loaded = load_decision_net_dsl(sub_dsl)
    sub_t = ga.TensorDecisionNet(sub_loaded, device=dev)
    existing_ids = {r.rule_id for r in sub_loaded.rules}
    raw_br = bch.translate_competitive_brill_rules(responses, existing_ids)
    print(f"Translated {len(raw_br)} candidate Brill rules from {len(responses)} prefixes", flush=True)

    screen_opps = [std_opps[1][1], opp_agg]
    base_recs = [ssd._record_baseline_trajectories(tr_b, sub_t, o) for o in screen_opps]
    br_props: List[Tuple[float, DecisionNetRule, Dict[str, Any]]] = []
    if raw_br:
        ex_net = DecisionNet("raw_br_r9")
        ex_net.rules = list(raw_br)
        ex_t = ga.TensorDecisionNet(ex_net, device=dev)
        reach = torch.zeros(len(raw_br), dtype=torch.long, device=dev)
        for rec in base_recs:
            vX, vlm, vsc, vcall = rec["vX"], rec["vlm"], rec["vsc"], rec["vcall"]
            if int(vX.shape[0]) == 0:
                continue
            m = ex_t.match_rules(vX)
            r_c, r_sc = ex_t.rule_call, ex_t.rule_score
            beats = m & vlm[:, r_c] & (r_sc[None, :] >= vsc[:, None] - 1e-4) & (vcall[:, None] != r_c[None, :])
            reach = reach + beats.sum(dim=0)
        reach_idx = [i for i in torch.argsort(reach, descending=True).tolist() if int(reach[i].item()) >= 4][:240]
    else:
        reach_idx = []
    print(f"Vectorized pre-screen: {len(reach_idx)} reachable Brill rules", flush=True)
    cur_rules = list(sub_loaded.rules)
    for rk in reach_idx:
        rule = raw_br[rk]
        t_net = DecisionNet(sub_loaded.name)
        t_net.rules = cur_rules + [rule]
        t_ten = ga.TensorDecisionNet(t_net, device=dev)
        ri = t_ten.num_rules - 1
        d0, a0 = ssd._sparse_rule_delta_sum(tr_b, t_ten, screen_opps[0], base_recs[0], ri)
        d1, a1 = ssd._sparse_rule_delta_sum(tr_b, t_ten, screen_opps[1], base_recs[1], ri)
        avg_d = 0.5 * (d0 + d1)
        na = max(int(a0.numel()), int(a1.numel()))
        if avg_d > 1.0 and na >= 3:
            br_props.append((avg_d, rule, {"n_leaf": na, "n_changed": na, "t_stat": avg_d / max(1.0, math.sqrt(na))}))
    br_props.sort(key=lambda x: x[0], reverse=True)
    full_py, br_acc = ssd.gate_rules_multi_opponent(
        sub_loaded, br_props, tr_b, val_b, league7,
        min_train_gain=6.0, max_candidates_eval=45, max_opp_val_drop=3.0,
    )
    print(f"[Brill Harvest R9] Accepted {len(br_acc)} rules", flush=True)
    full_dsl = _export_compacted(full_py, "/tmp/r9_cand_full.dsl")

    # 4. Compare Val2500 + Gate on seed=305 (48b remote_brill + 64b BEN-21GF, det & hybrid)
    cands = [
        ("d7d5eec", args.base_dsl),
        ("r9_scaffolds", scaff_dsl),
        ("r9_subslice", sub_dsl),
        ("r9_full", full_dsl),
    ]
    print("\n=== Val2500 Summary Across Candidates (DD w=0.0) ===", flush=True)
    for cname, cdsl in cands:
        cn = load_decision_net_dsl(cdsl)
        s6, per, agg = _eval_rules_on_opps(val_b, cn, std_opps, opp_agg, sd_weight=0.0)
        print(f"  {cname:<14} ({len(cn.rules)} rules): DD sum6={s6:+6d} | champ={per['champion']:+5d} | agg={agg:+5d}", flush=True)

    print("\n=== Disjoint seed=305 Gate (48b remote_brill + 64b BEN-21GF) ===", flush=True)
    deals_48 = build_deals(48, seed=305, include_stratified=False)
    deals_64 = build_deals(64, seed=305, include_stratified=False)
    brill_a = tm.RemoteBrill(BrillClient(cache_path=args.seed305_cache))
    ben_a = BENPyTorchBidder.from_checkpoint("data/ben_21gf_bidder.pt", name="BEN-21GF")
    arena = BiddingArena(deterministic=True)

    gate_scores = {}
    for cname, cdsl in cands:
        det_b = load_decision_net_dsl(cdsl)
        det_b.name = cname
        r_br_det = tm.play_match(brill_a, det_b, deals_48, arena, 305, "remote_brill", cname)
        brill_a.client.flush_cache()
        r_be_det = tm.play_match(ben_a, det_b, deals_64, arena, 305, "BEN-21GF", cname)

        hyb_b = BayesianSingleDummyBidder(cdsl, opp_dsl_or_net="auto", eval_mode="hybrid", weights_path=args.base_pt)
        r_br_hyb = tm.play_match(brill_a, hyb_b, deals_48, arena, 305, "remote_brill", cname)
        brill_a.client.flush_cache()
        r_be_hyb = tm.play_match(ben_a, hyb_b, deals_64, arena, 305, "BEN-21GF", cname)

        s_bd, s_ed = -r_br_det["total"], -r_be_det["total"]
        s_bh, s_eh = -r_br_hyb["total"], -r_be_hyb["total"]
        brill_sum = s_bd + s_bh
        tot_sum = brill_sum + s_ed + s_eh
        gate_scores[cname] = (brill_sum, tot_sum, s_bd, s_bh, s_ed, s_eh, cdsl)
        print(
            f"  {cname:<14} | det: Brill={s_bd:+4d} BEN={s_ed:+4d} | hyb: Brill={s_bh:+4d} BEN={s_eh:+4d} | "
            f"Brill2x={brill_sum:+4d} All4={tot_sum:+4d}",
            flush=True,
        )

    best_name = max(gate_scores.keys(), key=lambda k: (gate_scores[k][0], gate_scores[k][1]))
    best_dsl = gate_scores[best_name][6]
    print(f"\n[seed=305 Winner] {best_name} ({best_dsl}) | Brill2x={gate_scores[best_name][0]:+d} | All4={gate_scores[best_name][1]:+d}", flush=True)

    if args.adopt and best_name != "d7d5eec":
        shutil.copyfile(best_dsl, "system/brill_jps_diff.dsl")
        compact_dsl_file("system/brill_jps_diff.dsl", "system/brill_jps_diff.dsl")
        d_net = DiffDSLNet.from_dsl("system/brill_jps_diff.dsl", device="cpu")
        print(f"Adopted {best_name} -> system/brill_jps_diff.dsl ({d_net.num_rules} rules). CPU recalibrating...", flush=True)
        metrics = jps.train_belief_and_value_heads(tr_b, d_net, steps=160, lr=3e-3, batch_boards=5000)
        print("CPU recalibration metrics:", metrics, flush=True)
        for pn, p in d_net.named_parameters():
            assert torch.isfinite(p).all(), f"Non-finite param {pn}"
        torch.save(d_net.state_dict(), "data/diff_dsl_jps.pt")
        d_chk = DiffDSLNet.from_dsl("system/brill_jps_diff.dsl", device="cpu")
        assert d_chk.load_weights_if_available("data/diff_dsl_jps.pt") and bool(d_chk.heads_calibrated.item())
        print("Verified finite data/diff_dsl_jps.pt with heads_calibrated=True", flush=True)
    elif args.adopt:
        print("Baseline d7d5eec won seed=305; keeping existing system/brill_jps_diff.dsl and data/diff_dsl_jps.pt.", flush=True)

    print(f"Done in {time.perf_counter() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
