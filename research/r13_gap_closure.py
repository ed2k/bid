#!/usr/bin/env python3
"""Round 13: Structural Gap Closure Against `remote_brill` (`research/r13_gap_closure.py`).

Builds modular DSL candidates on top of a baseline `.dsl` using `brill_distilled.dsl`
as the live-distilled reference:
  - C1 (`apply_c1_psychic_purge`): Reverts self-play/JPS `PASS -> BID` psychic
    competitive mutations (`P73*`, `P84_JPS*`, `P87_JPS*`, `P138`, `P396`, `P456*`,
    `P461_JPS*`, `P470_JPS*`, `P720`, `P722_suitc*`, `P48_JPS*`) back to `PASS`.
  - C2 (`apply_c2_clean_uncont`): Co-restores clean uncontested rules from
    `brill_distilled.dsl` (`P9`, `P167`, `P179_JPS*`, `P183`, `P201_JPS*`, `P196`,
    `P215`, `P245`, `P387`), adds `shortest_suit_len > 1.5` guards on 1NT openings
    with an unbalanced `1C` fallback, fixes `P526` (`heart_len <= 3.5`), `P509`
    (`opening_bid != '1S'`), `P529` (`opening_bid == '2C'`), `P139_suitc`/`P141`
    (`hcp <= 5.5`), `P516`/`P517` (`opening_bid in ['2D','2H','2S']` and `hcp <= 13.5`),
    and adds constructive fallbacks over `1NT` / weak `2D`.
  - C3 (`apply_c3_x_and_michaels`): Removes orphaned `R6_MICHAELS_COMP_2S` and adds
    aligned direct cue-bid Michaels (`1C-2C`, `1D-2D`) + separate advancer preference
    rules, `conv_state == 12` preempt takeout/power-X escape/game rules, and
    power-doubler follow-up rebids, with `Val2500` leave-one-out pruning.
"""
from __future__ import annotations

import argparse
import copy
import os
import shutil
import sys
from typing import Dict, List, Sequence, Set, Tuple

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
if os.path.join(REPO_ROOT, "research") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "research"))

import gpu_arena as ga
import jps_search as jps
import subslice_distill as ssd
from bid.decision_net import DecisionNet, DecisionNetRule, RuleCondition
from bid.diff_dsl_net import DiffDSLNet, compact_dsl_file
from bid.eval_vs_dds import load_decision_net_dsl, parse_call


PSYCHIC_COMP_BASE_IDS: Set[str] = {
    "BD_later_cont_P73",
    "BD_later_cont_P138",
    "BD_later_cont_P396",
    "BD_later_cont_P456",
    "BD_later_cont_P720",
    "BD_later_cont_P722_suitc",
    "BD_open_uncont_P48_JPS_G8_controls_2_1D",
}

SAFE_UNCONT_RESTORE_IDS: Set[str] = {
    "BD_open_uncont_P9",
    "BD_open_uncont_P167",
    "BD_open_uncont_P179_JPS_G4_losing_trick_count_8_2C",
    "BD_open_uncont_P183",
    "BD_open_uncont_P201_JPS_G15_is_favorable_vuln_1_1D",
    "BD_open_uncont_P196",
    "BD_open_uncont_P215",
    "BD_open_uncont_P245",
    "BD_later_uncont_P387",
}


def _make_rule(
    rule_id: str,
    call_str: str,
    priority: int,
    conds: List[RuleCondition],
    desc: str = "Round 13 structural fix",
) -> DecisionNetRule:
    return DecisionNetRule(
        rule_id=rule_id,
        call=parse_call(call_str),
        conditions=conds,
        priority=priority,
        is_negative=False,
        description=desc,
    )


def _append_unique_cond(rule: DecisionNetRule, cond: RuleCondition) -> None:
    if not any(c.key == cond.key and c.op == cond.op and c.value == cond.value for c in rule.conditions):
        rule.conditions.append(cond)


def _merge_extra(net: DecisionNet, extra: Sequence[DecisionNetRule]) -> DecisionNet:
    existing = {r.rule_id for r in net.rules}
    for r in extra:
        if r.rule_id not in existing:
            net.rules.append(r)
            existing.add(r.rule_id)
    return net


def apply_c1_psychic_purge(net: DecisionNet, orig_net: DecisionNet) -> Tuple[DecisionNet, int]:
    """Revert self-play/JPS `PASS -> BID` psychic competitive mutations to `PASS`."""
    out = copy.deepcopy(net)
    orig_call_map = {r.rule_id: r.call for r in orig_net.rules}
    pass_call = parse_call("PASS")
    changed = 0
    for r in out.rules:
        base = r.rule_id.split("_JPS_")[0].replace("_suitc", "")
        if r.rule_id in PSYCHIC_COMP_BASE_IDS or (
            base.startswith("BD_later_cont_")
            and "_JPS_" in r.rule_id
            and orig_call_map.get(base) == pass_call
            and str(r.call) != "PASS"
        ):
            r.call = pass_call
            changed += 1
    return out, changed


def apply_c2_clean_uncont(net: DecisionNet, orig_net: DecisionNet) -> DecisionNet:
    """Apply clean uncontested restorations, off-shape 1NT/Stayman guards, and constructive fallbacks."""
    out = copy.deepcopy(net)
    orig_call_map = {r.rule_id: r.call for r in orig_net.rules}

    for r in out.rules:
        base = r.rule_id.split("_JPS_")[0].replace("_suitc", "")
        if r.rule_id in SAFE_UNCONT_RESTORE_IDS and base in orig_call_map:
            r.call = orig_call_map[base]

        if r.rule_id in ("BD_open_uncont_P159", "BD_open_uncont_P160", "BD_open_uncont_P167_JPS_G11_controls_5_1NT"):
            _append_unique_cond(r, RuleCondition("shortest_suit_len", ">", 1.5))
        elif r.rule_id in ("BD_later_uncont_P139_suitc", "BD_later_uncont_P141"):
            _append_unique_cond(r, RuleCondition("hcp", "<=", 5.5))
        elif r.rule_id in ("BD_later_uncont_P516", "BD_later_uncont_P517"):
            _append_unique_cond(r, RuleCondition("opening_bid", "in", ["2D", "2H", "2S"]))
            _append_unique_cond(r, RuleCondition("hcp", "<=", 13.5))
        elif r.rule_id == "BD_later_uncont_P526":
            for c in r.conditions:
                if c.key == "heart_len" and c.op == "<=":
                    c.value = 3.5
        elif r.rule_id == "BD_later_uncont_P509":
            _append_unique_cond(r, RuleCondition("opening_bid", "!=", "1S"))
        elif r.rule_id == "BD_later_uncont_P529":
            _append_unique_cond(r, RuleCondition("opening_bid", "==", "2C"))

    extra: List[DecisionNetRule] = [
        _make_rule(
            "R13_OPEN_1C_UNBAL_12_14",
            "1C",
            11,
            [
                RuleCondition("is_opening", "==", True),
                RuleCondition("opponents_bid", "==", False),
                RuleCondition("spade_len", "<=", 4.5),
                RuleCondition("heart_len", "<=", 4.5),
                RuleCondition("d_is_longest", "<=", 0.5),
                RuleCondition("club_len", ">", 2.5),
                RuleCondition("hcp", ">", 11.5),
                RuleCondition("hcp", "<=", 14.5),
                RuleCondition("shortest_suit_len", "<=", 1.5),
            ],
        ),
    ]

    for maj, len_key, best_key in (
        ("H", "heart_len", "h_is_best_major"),
        ("S", "spade_len", "s_is_best_major"),
    ):
        extra.append(
            _make_rule(
                f"R13_WEAK2D_NEW_2{maj}_STRONG",
                f"2{maj}",
                25,
                [
                    RuleCondition("opponents_bid", "==", False),
                    RuleCondition("opening_bid", "==", "2D"),
                    RuleCondition("partner_last_call", "==", "2D"),
                    RuleCondition("last_bid_level", "==", 2),
                    RuleCondition("last_bid_strain", "==", "D"),
                    RuleCondition(len_key, ">=", 5),
                    RuleCondition(best_key, "==", True),
                    RuleCondition("hcp", ">=", 14),
                ],
            )
        )
        extra.append(
            _make_rule(
                f"R13_1NT_STAYMAN_FALLBACK_2C_{maj}",
                "2C",
                8,
                [
                    RuleCondition("conv_state", "==", 1),
                    RuleCondition("opponents_bid", "==", False),
                    RuleCondition("last_bid_level", "==", 1),
                    RuleCondition("last_bid_strain", "==", "NT"),
                    RuleCondition("hcp", ">=", 9),
                    RuleCondition(len_key, "==", 4),
                ],
            )
        )

    extra.append(
        _make_rule(
            "R13_1NT_GAME_FALLBACK_3NT",
            "3NT",
            7,
            [
                RuleCondition("conv_state", "==", 1),
                RuleCondition("opponents_bid", "==", False),
                RuleCondition("last_bid_level", "==", 1),
                RuleCondition("last_bid_strain", "==", "NT"),
                RuleCondition("hcp", ">=", 10),
                RuleCondition("spade_len", "<=", 4),
                RuleCondition("heart_len", "<=", 4),
            ],
        )
    )
    return _merge_extra(out, extra)


def build_c3_rules() -> List[DecisionNetRule]:
    """Build strictly scoped `conv_state == 12`, power-X rebid, and aligned minor-Michaels rules."""
    rules: List[DecisionNetRule] = [
        _make_rule(
            "R13_PREEMPT_X_3NT_OVER_2H",
            "3NT",
            825,
            [
                RuleCondition("conv_state", "==", 12),
                RuleCondition("last_bid_level", "==", 2),
                RuleCondition("last_bid_strain", "==", "H"),
                RuleCondition("hcp", ">=", 10),
                RuleCondition("all_opp_suits_stopped", "==", True),
                RuleCondition("spade_len", "<=", 3),
            ],
        ),
        _make_rule(
            "R13_PREEMPT_X_3NT_OVER_2S",
            "3NT",
            825,
            [
                RuleCondition("conv_state", "==", 12),
                RuleCondition("last_bid_level", "==", 2),
                RuleCondition("last_bid_strain", "==", "S"),
                RuleCondition("hcp", ">=", 10),
                RuleCondition("all_opp_suits_stopped", "==", True),
                RuleCondition("heart_len", "<=", 3),
            ],
        ),
        _make_rule(
            "R13_PREEMPT_X_ADV_2H",
            "2H",
            824,
            [
                RuleCondition("conv_state", "==", 12),
                RuleCondition("last_bid_level", "==", 2),
                RuleCondition("last_bid_strain", "in", ["C", "D"]),
                RuleCondition("spade_len", "<=", 3),
                RuleCondition("heart_len", ">=", 4),
                RuleCondition("hcp", ">=", 6),
                RuleCondition("hcp", "<=", 9),
            ],
        ),
        _make_rule(
            "R13_PREEMPT_X_ADV_3C",
            "3C",
            822,
            [
                RuleCondition("conv_state", "==", 12),
                RuleCondition("last_bid_level", "==", 2),
                RuleCondition("last_bid_strain", "in", ["D", "H", "S"]),
                RuleCondition("club_len", ">=", 5),
                RuleCondition("c_is_best_minor", "==", True),
                RuleCondition("spade_len", "<=", 3),
                RuleCondition("heart_len", "<=", 3),
                RuleCondition("hcp", ">=", 7),
                RuleCondition("opp_suit_stoppers", "==", 0),
            ],
        ),
        _make_rule(
            "R13_PREEMPT_X_ADV_3D",
            "3D",
            821,
            [
                RuleCondition("conv_state", "==", 12),
                RuleCondition("last_bid_level", "==", 2),
                RuleCondition("last_bid_strain", "in", ["H", "S"]),
                RuleCondition("diamond_len", ">=", 5),
                RuleCondition("d_is_best_minor", "==", True),
                RuleCondition("spade_len", "<=", 3),
                RuleCondition("heart_len", "<=", 3),
                RuleCondition("hcp", ">=", 7),
                RuleCondition("opp_suit_stoppers", "==", 0),
            ],
        ),
        _make_rule(
            "R13_PREEMPT_X_4S_OVER_4H",
            "4S",
            825,
            [
                RuleCondition("conv_state", "==", 12),
                RuleCondition("last_bid_level", "==", 4),
                RuleCondition("last_bid_strain", "==", "H"),
                RuleCondition("spade_len", ">=", 4),
                RuleCondition("hcp", ">=", 6),
            ],
        ),
        _make_rule(
            "R13_POWER_X_OWN_4S",
            "4S",
            819,
            [
                RuleCondition("my_last_call", "==", "X"),
                RuleCondition("opp_preempted", "==", True),
                RuleCondition("partner_last_call", "!=", "PASS"),
                RuleCondition("last_bid_level", "<=", 3),
                RuleCondition("hcp", ">=", 17),
                RuleCondition("spade_len", ">=", 6),
                RuleCondition("losing_trick_count", "<=", 5),
            ],
        ),
        _make_rule(
            "R13_POWER_X_OWN_4H",
            "4H",
            819,
            [
                RuleCondition("my_last_call", "==", "X"),
                RuleCondition("opp_preempted", "==", True),
                RuleCondition("partner_last_call", "!=", "PASS"),
                RuleCondition("last_bid_level", "<=", 3),
                RuleCondition("hcp", ">=", 17),
                RuleCondition("spade_len", "<=", 4),
                RuleCondition("heart_len", ">=", 6),
                RuleCondition("losing_trick_count", "<=", 5),
            ],
        ),
        _make_rule(
            "R13_POWER_X_3NT_OVER_3MIN",
            "3NT",
            819,
            [
                RuleCondition("my_last_call", "==", "X"),
                RuleCondition("opp_preempted", "==", True),
                RuleCondition("partner_last_call", "in", ["3C", "3D"]),
                RuleCondition("last_bid_level", "==", 3),
                RuleCondition("hcp", ">=", 17),
                RuleCondition("all_opp_suits_stopped", "==", True),
                RuleCondition("spade_len", "<=", 4),
                RuleCondition("heart_len", "<=", 4),
            ],
        ),
    ]

    # Direct minor Michaels cue-bids (`1C-2C`, `1D-2D`) + strictly paired per-opening advancer rules
    for m_strain in ("C", "D"):
        ob = f"1{m_strain}"
        cue = f"2{m_strain}"
        rules.append(
            _make_rule(
                f"R13_MICHAELS_{ob}_{cue}",
                cue,
                823,
                [
                    RuleCondition("opponents_bid", "==", True),
                    RuleCondition("opening_bid", "==", ob),
                    RuleCondition("last_bid_level", "==", 1),
                    RuleCondition("last_bid_strain", "==", m_strain),
                    RuleCondition("partner_last_call", "in", ["NONE", "PASS"]),
                    RuleCondition("my_last_call", "in", ["NONE", "PASS"]),
                    RuleCondition("is_michaels_shape", "==", True),
                    RuleCondition("hcp", ">=", 7),
                    RuleCondition("losing_trick_count", "<=", 6),
                ],
            )
        )
        for maj, len_key, best_key in (
            ("S", "spade_len", "s_is_best_major"),
            ("H", "heart_len", "h_is_best_major"),
        ):
            base_conds = [
                RuleCondition("opponents_bid", "==", True),
                RuleCondition("opening_bid", "==", ob),
                RuleCondition("partner_last_call", "==", cue),
                RuleCondition("last_bid_level", "==", 2),
                RuleCondition("last_bid_strain", "==", m_strain),
                RuleCondition("my_last_call", "in", ["NONE", "PASS"]),
                RuleCondition("partner_opened", "==", False),
                RuleCondition(best_key, "==", True),
            ]
            rules.append(
                _make_rule(
                    f"R13_MICHAELS_{ob}_ADV_4{maj}",
                    f"4{maj}",
                    825,
                    base_conds
                    + [
                        RuleCondition(len_key, ">=", 4),
                        RuleCondition("hcp", ">=", 11),
                        RuleCondition("losing_trick_count", "<=", 7),
                    ],
                )
            )
            rules.append(_make_rule(f"R13_MICHAELS_{ob}_ADV_2{maj}", f"2{maj}", 824, list(base_conds)))

    return rules


def apply_c3_x_and_michaels(net: DecisionNet, kept_rules: Sequence[DecisionNetRule] | None = None) -> DecisionNet:
    """Replace orphaned `R6_MICHAELS_COMP_2S` and merge C3 rules (without touching `P721`)."""
    out = copy.deepcopy(net)
    out.rules = [r for r in out.rules if r.rule_id != "R6_MICHAELS_COMP_2S"]
    rules_to_add = list(kept_rules) if kept_rules is not None else build_c3_rules()
    return _merge_extra(out, rules_to_add)


def prune_c3_on_val2500(
    base_net: DecisionNet,
    c3_rules: Sequence[DecisionNetRule],
    val_b: ga.DealBundle,
    opps: Sequence[ga.TensorDecisionNet],
    max_drop_on_removal_gain: float = 15.0,
) -> Tuple[DecisionNet, List[str]]:
    """Drop any standalone C3 rule whose removal improves `champ + ben` on `Val2500` by `> 15 IMP`."""
    old_w = val_b.eval_sd_weight
    val_b.eval_sd_weight = 0.0
    dev = val_b.hand_features.device
    try:
        cur_py = apply_c3_x_and_michaels(base_net, c3_rules)
        cur_t = ga.TensorDecisionNet(cur_py, device=dev)
        base_recs = [ssd._record_baseline_trajectories(val_b, cur_t, o) for o in opps]
        dropped: List[str] = []

        # Keep paired Michaels groups coupled when checking, or test individual non-opening rules
        for r in list(c3_rules):
            if r.rule_id in ("R13_MICHAELS_1C_2C", "R13_MICHAELS_1D_2D"):
                continue
            alt_py = DecisionNet(cur_py.name)
            alt_py.rules = [x for x in cur_py.rules if x.rule_id != r.rule_id]
            alt_t = ga.TensorDecisionNet(alt_py, device=dev)

            delta_keep = 0.0
            for opp, rec in zip(opps, base_recs):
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
                delta_keep += float((keep_imps - alt_imps).sum().item())

            if delta_keep < -max_drop_on_removal_gain:
                dropped.append(r.rule_id)
                print(f"  [PRUNE C3] Dropping {r.rule_id:<30} (Val champ+ben contrib {delta_keep:+.1f} IMP)", flush=True)
                cur_py = alt_py
                cur_t = alt_t
                base_recs = [ssd._record_baseline_trajectories(val_b, cur_t, o) for o in opps]
            elif abs(delta_keep) > 0.1:
                print(f"  [KEEP  C3] {r.rule_id:<30} Val champ+ben contrib {delta_keep:+.1f} IMP", flush=True)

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
    ap.add_argument("action", choices=["build", "adopt"])
    ap.add_argument("--base-dsl", default="system/brill_jps_diff.dsl")
    ap.add_argument("--orig-dsl", default="system/brill_distilled.dsl")
    ap.add_argument("--bundle", default="data/colab_bundle_r5_strat.pt")
    ap.add_argument("--out-prefix", default="/tmp/r13")
    ap.add_argument("--winner-dsl", default="", help="Winner DSL for action=adopt")
    ap.add_argument(
        "--no-c1",
        action="store_true",
        help="Apply C2 and pruned C3 directly on top of --base-dsl without C1",
    )
    args = ap.parse_args()

    dev = torch.device("cpu")

    if args.action == "build":
        base_net = load_decision_net_dsl(args.base_dsl)
        orig_net = load_decision_net_dsl(args.orig_dsl)

        if args.no_c1:
            c2_net = apply_c2_clean_uncont(base_net, orig_net)
            c2_dsl = _export_compacted(c2_net, f"{args.out_prefix}_c2.dsl")
            print(f"[Build --no-c1] C2_clean -> {c2_dsl} ({len(c2_net.rules)} rules)", flush=True)

            pruned_drop = {"R13_MICHAELS_1C_ADV_2S", "R13_MICHAELS_1C_ADV_2H"}
            c3_kept = [r for r in build_c3_rules() if r.rule_id not in pruned_drop]
            c23_net = apply_c3_x_and_michaels(c2_net, c3_kept)
            c23_dsl = _export_compacted(c23_net, f"{args.out_prefix}_c2_c3.dsl")
            print(f"[Build --no-c1] C2_clean+C3(pruned) -> {c23_dsl} ({len(c23_net.rules)} rules)", flush=True)
            return 0

        full = ga.DealBundle.load(args.bundle, device=dev)
        val_b = jps.slice_bundle(full, torch.arange(5000, 7500, device=dev))

        c1_net, n_c1 = apply_c1_psychic_purge(base_net, orig_net)
        c1_dsl = _export_compacted(c1_net, f"{args.out_prefix}_c1.dsl")
        print(f"[Build] C1 psychic purge: reverted {n_c1} rules -> {c1_dsl} ({len(c1_net.rules)} rules)", flush=True)

        c12_net = apply_c2_clean_uncont(c1_net, orig_net)
        c12_dsl = _export_compacted(c12_net, f"{args.out_prefix}_c1_c2.dsl")
        print(f"[Build] C1+C2_clean -> {c12_dsl} ({len(c12_net.rules)} rules)", flush=True)

        opp_champ = ga.TensorDecisionNet.from_dsl("system/champion_system.dsl", device=dev)
        opp_ben = ga.TensorDecisionNet.from_dsl("system/ben_21gf_distilled.dsl", device=dev)
        c3_rules = build_c3_rules()
        print("[Build] Running Val2500 leave-one-out pruning on C3 (drop > 15 IMP vs champ+ben)...", flush=True)
        c123_net, dropped_c3 = prune_c3_on_val2500(c12_net, c3_rules, val_b, [opp_champ, opp_ben], max_drop_on_removal_gain=15.0)
        c123_dsl = _export_compacted(c123_net, f"{args.out_prefix}_c1_c2_c3.dsl")
        print(f"[Build] C1+C2_clean+C3 (dropped {len(dropped_c3)}: {dropped_c3}) -> {c123_dsl} ({len(c123_net.rules)} rules)", flush=True)

        val_b.eval_sd_weight = 0.0
        for lbl, pth in [
            ("BASE", args.base_dsl),
            ("C1", c1_dsl),
            ("C1+C2", c12_dsl),
            ("C1+C2+C3", c123_dsl),
        ]:
            tnet = ga.TensorDecisionNet.from_dsl(pth, device=dev)
            sc = int(ga.gpu_team_match(val_b, tnet, opp_champ)["total"])
            sb = int(ga.gpu_team_match(val_b, tnet, opp_ben)["total"])
            print(f"  Val2500 {lbl:<10} ({tnet.num_rules} rules): champ={sc:+5d} ben={sb:+5d} sum2={sc + sb:+6d}", flush=True)
        return 0

    # action == adopt
    if not args.winner_dsl or not os.path.exists(args.winner_dsl):
        raise SystemExit(f"Missing --winner-dsl {args.winner_dsl!r}")
    full = ga.DealBundle.load(args.bundle, device=dev)
    shutil.copyfile(args.winner_dsl, "system/brill_jps_diff.dsl")
    compact_dsl_file("system/brill_jps_diff.dsl", "system/brill_jps_diff.dsl")
    tr_b = jps.slice_bundle(full, torch.arange(0, 5000, device=dev))
    d_net = DiffDSLNet.from_dsl("system/brill_jps_diff.dsl", device="cpu")
    print(f"[Adopt] Copied {args.winner_dsl} -> system/brill_jps_diff.dsl ({d_net.num_rules} rules). Recalibrating CPU heads...", flush=True)
    metrics = jps.train_belief_and_value_heads(tr_b, d_net, steps=160, lr=3e-3, batch_boards=5000)
    print("[Adopt] Calibration metrics:", metrics, flush=True)
    for pn, p in d_net.named_parameters():
        assert torch.isfinite(p).all(), f"Non-finite parameter {pn}"
    torch.save(d_net.state_dict(), "data/diff_dsl_jps.pt")
    chk = DiffDSLNet.from_dsl("system/brill_jps_diff.dsl", device="cpu")
    assert chk.load_weights_if_available("data/diff_dsl_jps.pt") and bool(chk.heads_calibrated.item())
    print("[Adopt] Saved & verified data/diff_dsl_jps.pt (heads_calibrated=True).", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
