#!/usr/bin/env python3
"""Targeted Depth-1..4 Competitive Brill Harvest, Sound Constraint Table & Rule Translation.

1. Rolls out `system/brill_jps_diff.dsl` vs reference opponents on `Train[0:5000]`
   of `data/colab_bundle_r5_strat.pt` to extract top canonical competitive/balancing
   auction prefixes of length 1..4.
2. Fetches `https://brillservice.aalborgdata.dk/getresponses?auction=<seq>` in parallel
   and caches raw responses in `data/brill_comp_responses.json`.
3. Compiles a strictly sound disjunctive constraint table `system/brill_comp_constraints.json`
   across `system/brill.md` and `data/brill_comp_responses.json` (only emitting
   `(prefix|call)` entries where 0 clauses were dropped).
4. Translates non-`X`/`XX` competitive depth-1..4 Brill rules via upgraded
   `brill_to_dsl.auction_context_exact`, screens by `Train` `0.5 SD + 0.5 DD` delta,
   and gates greedily across all 6 league opponents (including `champion_system.dsl`)
   with per-opponent validation non-regression (`max_opp_val_drop=2.0`).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
if os.path.join(REPO_ROOT, "research") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "research"))

import gpu_arena as ga
import jps_search as jps
import subslice_distill as ssd
from brill_parser import contradictions, parse_expr, rows_from_brill_md, to_dnf
import brill_to_dsl as b2d
from bid.decision_net import DecisionNet, DecisionNetRule, RuleCondition
from bid.diff_dsl_net import DiffDSLNet, compact_dsl_file
from bid.eval_vs_dds import load_decision_net_dsl, parse_call

API_URL = "https://brillservice.aalborgdata.dk/getresponses?auction="
UA_HDR = {"User-Agent": "Mozilla/5.0 (compatible; research)"}


def _to_brill_query_token(call_str: str) -> str:
    if call_str == "PASS":
        return "P"
    if call_str in ("X", "XX"):
        return call_str
    return call_str  # 1C..7NT accepted directly by service


def canonicalize_prefix_tokens(call_strs: Sequence[str]) -> str:
    toks = [b2d.norm_call(t) for t in call_strs if t and t.strip()]
    while toks and toks[0] == "PASS":
        toks.pop(0)
    return "-".join(toks)


def build_systematic_interference_prefixes() -> List[str]:
    """Enumerate canonical depth-1..3 competitive/support/preempt/reopening prefixes."""
    bid_pos = {b: i for i, b in enumerate(ga.BIDS_35)}
    pfxs: List[str] = []
    one_maj_min = ("1C", "1D", "1H", "1S")
    weak2 = ("2D", "2H", "2S")
    overcalls = ("1D", "1H", "1S", "1NT", "2C", "2D", "2H", "2S", "2NT", "3C", "3D")
    adv_follow = ("1D", "1H", "1S", "2C", "2D")
    reopen_oc = ("1D", "1H", "1S", "1NT", "2C", "2D", "2H", "2S")

    for op in one_maj_min + weak2:
        pfxs.append(op)
    for op in one_maj_min:
        pfxs.append(f"{op}-X")
        for oc in overcalls:
            if bid_pos[oc] > bid_pos[op]:
                pfxs.append(f"{op}-{oc}")
        pfxs.append(f"{op}-X-PASS")
        for oc in ("1D", "1H", "1S", "1NT", "2C", "2D", "2H", "2S"):
            if bid_pos[oc] > bid_pos[op]:
                pfxs.append(f"{op}-{oc}-PASS")
        for oc in adv_follow:
            if bid_pos[oc] > bid_pos[op]:
                pfxs.append(f"{op}-{oc}-X")
                for rsp in ("1H", "1S", "2C", "2D", "2H", "2S"):
                    if bid_pos[rsp] > bid_pos[oc]:
                        pfxs.append(f"{op}-{oc}-{rsp}")
        for oc in reopen_oc:
            if bid_pos[oc] > bid_pos[op]:
                pfxs.append(f"{op}-{oc}-PASS-PASS")
    for w2 in weak2:
        pfxs.append(f"{w2}-PASS")
        pfxs.append(f"{w2}-X")
        for oc in ("2H", "2S", "2NT", "3C", "3D"):
            if bid_pos[oc] > bid_pos[w2]:
                pfxs.append(f"{w2}-{oc}")

    seen: Set[str] = set()
    uniq: List[str] = []
    for p in pfxs:
        cp = canonicalize_prefix_tokens(p.split("-"))
        if cp and cp not in seen and 1 <= len(cp.split("-")) <= 4:
            seen.add(cp)
            uniq.append(cp)
    return uniq


def collect_top_competitive_prefixes(
    tr_bundle: ga.DealBundle,
    cand_t: ga.TensorDecisionNet,
    opp_nets: Sequence[ga.TensorDecisionNet],
    max_prefixes: int = 220,
) -> List[Tuple[str, int]]:
    """Collect canonical length 1..4 competitive/balancing prefixes visited on Train."""
    counts: Counter = Counter()
    B = tr_bundle.num_boards
    dev = tr_bundle.hand_features.device

    for opp in opp_nets:
        for cand_ns in (True, False):
            env = ga.BatchedAuctionEnv(tr_bundle)
            env.passes_since_last_np = torch.zeros(B, dtype=torch.long, device=dev)
            hist_strs: List[List[str]] = [[] for _ in range(B)]

            for t in range(10):
                if bool(env.done.all().item()):
                    break
                X, seat = env.build_features()
                lm = env.legal_mask(seat)
                active_b = ~env.done
                opps_bid = X[:, ga.FEAT_TO_COL["opponents_bid"]] > 0.5
                is_bal = X[:, ga.FEAT_TO_COL["is_balancing"]] > 0.5
                has_bid = X[:, ga.FEAT_TO_COL["last_bid_level"]] >= 1.0
                cand_turn = (((seat % 2) == 0) if cand_ns else ((seat % 2) != 0))
                record_m = active_b & cand_turn & (opps_bid | (is_bal & has_bid))
                if bool(record_m.any().item()):
                    for bi in torch.where(record_m)[0].tolist():
                        cpfx = canonicalize_prefix_tokens(hist_strs[bi])
                        if cpfx:
                            n_tok = len(cpfx.split("-"))
                            if 1 <= n_tok <= 4:
                                counts[cpfx] += 1

                if opp is cand_t:
                    _, calls = cand_t.call_scores(X, lm)
                else:
                    _, c_calls = cand_t.call_scores(X, lm)
                    _, o_calls = opp.call_scores(X, lm)
                    calls = torch.where(cand_turn, c_calls, o_calls)
                calls_list = calls.tolist()
                done_list = env.done.tolist()
                for bi in range(B):
                    if not done_list[bi]:
                        hist_strs[bi].append(ga.CALL_NAMES[calls_list[bi]])
                env.step(calls)

    return counts.most_common(max_prefixes)


def _fetch_prefix(cpfx: str) -> Tuple[str, Optional[List[Dict[str, Any]]]]:
    q_toks = [_to_brill_query_token(tok) for tok in cpfx.split("-")]
    q = urllib.parse.quote("-".join(q_toks), safe="-")
    url = API_URL + q
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers=UA_HDR)
            with urllib.request.urlopen(req, timeout=12) as resp:
                rows = json.loads(resp.read().decode("utf-8"))
            if isinstance(rows, list):
                return cpfx, rows
        except Exception:
            continue
    return cpfx, None


def fetch_brill_responses(
    prefixes: Sequence[str],
    cache_path: str,
    workers: int = 6,
) -> Dict[str, List[Dict[str, Any]]]:
    cached: Dict[str, List[Dict[str, Any]]] = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                cached = loaded
        except Exception:
            cached = {}

    todo = [p for p in prefixes if p not in cached]
    if todo:
        print(f"Fetching {len(todo)} depth-1..4 prefixes from brillservice ({workers} workers)...", flush=True)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for cpfx, rows in ex.map(_fetch_prefix, todo):
                if rows is not None:
                    cached[cpfx] = rows
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        with open(cache_path, "w") as fh:
            json.dump(cached, fh)
    else:
        print(f"Using cached {len(cached)} Brill prefixes from {cache_path}", flush=True)
    return cached


def _bounds_from_conds(conds: Sequence[Tuple[str, str, Any]]) -> Tuple[int, int, List[int]]:
    h_lo, h_hi = 0, 37
    min_l = [0, 0, 0, 0]
    suit_keys = {"club_len": 0, "diamond_len": 1, "heart_len": 2, "spade_len": 3}

    for k, op, v in conds:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        fv = float(v)
        if k == "hcp":
            if op == "==":
                iv = int(round(fv))
                h_lo = max(h_lo, iv)
                h_hi = min(h_hi, iv)
            elif op == ">=":
                h_lo = max(h_lo, math.ceil(fv))
            elif op == ">":
                h_lo = max(h_lo, int(math.floor(fv)) + 1)
            elif op == "<=":
                h_hi = min(h_hi, math.floor(fv))
            elif op == "<":
                h_hi = min(h_hi, int(math.ceil(fv)) - 1)
        elif k in suit_keys:
            su_i = suit_keys[k]
            if op == "==":
                min_l[su_i] = max(min_l[su_i], int(round(fv)))
            elif op == ">=":
                min_l[su_i] = max(min_l[su_i], math.ceil(fv))
            elif op == ">":
                min_l[su_i] = max(min_l[su_i], int(math.floor(fv)) + 1)
    return h_lo, min(37, max(0, h_hi)), min_l


def build_sound_constraint_table(
    responses: Dict[str, List[Dict[str, Any]]],
    out_path: str,
) -> Dict[str, Dict[str, Any]]:
    """Build strictly sound `(prefix|call) -> {hcp_lo, hcp_hi, min_len}` table."""
    grouped: Dict[Tuple[str, str], List[str]] = defaultdict(list)

    if os.path.exists(b2d.BRILL_MD):
        for r in rows_from_brill_md(b2d.BRILL_MD):
            cpfx = canonicalize_prefix_tokens(r.auction.split("-"))
            if cpfx and 1 <= len(cpfx.split("-")) <= 4:
                nc = b2d.norm_call(r.call)
                if nc != "PASS":
                    grouped[(cpfx, nc)].append(r.requires)

    for cpfx, rows in responses.items():
        canon = canonicalize_prefix_tokens(cpfx.split("-"))
        if not canon or not (1 <= len(canon.split("-")) <= 4):
            continue
        for row in rows:
            raw_b = row.get("displayBid") or row.get("bid") or ""
            nc = b2d.norm_call(str(raw_b))
            if nc != "PASS":
                grouped[(canon, nc)].append(str(row.get("requires") or ""))

    table: Dict[str, Dict[str, Any]] = {}
    for (cpfx, call_s), req_list in sorted(grouped.items()):
        sound = True
        disjunct_bounds: List[Tuple[int, int, List[int]]] = []
        for req_s in req_list:
            expr = parse_expr(req_s)
            if expr is None:
                sound = False
                break
            clauses = to_dnf(b2d.push_neg(expr))
            if len(clauses) > 64:
                sound = False
                break
            for clause in clauses:
                if contradictions(clause):
                    continue
                alts: List[List[Tuple[str, str, Any]]] = [[]]
                dead = False
                for lit in clause:
                    t = b2d.translate_literal(lit, allow_approx=False)
                    if t is b2d.SKIP:
                        sound = False
                        break
                    if t is b2d.FALSE:
                        dead = True
                        break
                    if t is b2d.TRUE:
                        continue
                    if isinstance(t, b2d.ALT):
                        grown = [a + o for a in alts for o in t.options]
                        if len(grown) > 64:
                            sound = False
                            break
                        alts = grown
                        continue
                    alts = [a + [t] for a in alts]
                if not sound:
                    break
                if dead:
                    continue
                for alt_conds in alts:
                    if not b2d.clause_contradictions(alt_conds):
                        disjunct_bounds.append(_bounds_from_conds(alt_conds))
            if not sound:
                break

        if sound and disjunct_bounds:
            h_lo = min(b[0] for b in disjunct_bounds)
            h_hi = max(b[1] for b in disjunct_bounds)
            m_len = [min(b[2][s_i] for b in disjunct_bounds) for s_i in range(4)]
            if h_lo > 0 or h_hi < 37 or max(m_len) > 0:
                table[f"{cpfx}|{call_s}"] = {
                    "hcp_lo": int(h_lo),
                    "hcp_hi": int(h_hi),
                    "min_len": [int(x) for x in m_len],
                }

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w") as fh:
        json.dump(table, fh, indent=2, sort_keys=True)
    print(f"[build_sound_constraint_table] Wrote {len(table)} sound entries -> {out_path}", flush=True)
    return table


def translate_competitive_brill_rules(
    responses: Dict[str, List[Dict[str, Any]]],
    existing_ids: Set[str],
    max_clauses: int = 64,
) -> List[DecisionNetRule]:
    """Translate non-`X`/`XX` depth-1..4 competitive Brill rules using `auction_context_exact`."""
    out: List[DecisionNetRule] = []
    seen_bodies: Set[Tuple[Any, ...]] = set()
    valid_calls = set(ga.CALL_NAMES)

    for cpfx, rows in sorted(responses.items()):
        canon = canonicalize_prefix_tokens(cpfx.split("-"))
        parts = canon.split("-") if canon else []
        if not (1 <= len(parts) <= 4):
            continue
        ctx = b2d.auction_context_exact(canon)
        if not ctx:
            continue

        for r_idx, row in enumerate(rows):
            call_s = b2d.norm_call(str(row.get("displayBid") or row.get("bid") or ""))
            if call_s in ("X", "XX", "PASS") or call_s not in valid_calls:
                continue
            expr = parse_expr(str(row.get("requires") or ""))
            if expr is None:
                continue
            clauses = to_dnf(b2d.push_neg(expr))
            if len(clauses) > max_clauses:
                continue
            try:
                pri_raw = int(float(row.get("priority") or 0))
            except (TypeError, ValueError):
                pri_raw = 0
            prio = 460 + min(25, max(0, pri_raw // 4))

            for c_i, clause in enumerate(clauses):
                if contradictions(clause):
                    continue
                alts: List[List[Tuple[str, str, Any]]] = [list(ctx)]
                dead = dropped = False
                for lit in clause:
                    t = b2d.translate_literal(lit, allow_approx=True)
                    if t is b2d.SKIP:
                        dropped = True
                        break
                    if t is b2d.FALSE:
                        dead = True
                        break
                    if t is b2d.TRUE:
                        continue
                    if isinstance(t, b2d.ALT):
                        grown = [a + o for a in alts for o in t.options]
                        if len(grown) > max_clauses:
                            dropped = True
                            break
                        alts = grown
                        continue
                    alts = [a + [t] for a in alts]
                if dropped or dead:
                    continue

                for vi, conds in enumerate(alts):
                    if b2d.clause_contradictions(conds) or len(conds) == len(ctx):
                        continue
                    # Merge duplicate predicates smoothly and emit DecisionNetRule
                    dedup_conds: List[RuleCondition] = []
                    seen_c = set()
                    valid_k = True
                    for fk, op, val in conds:
                        if fk not in ga.FEAT_TO_COL:
                            valid_k = False
                            break
                        sig_c = (fk, op, str(val))
                        if sig_c not in seen_c:
                            seen_c.add(sig_c)
                            dedup_conds.append(RuleCondition(fk, op, val))
                    if not valid_k:
                        continue
                    body = (
                        call_s,
                        prio,
                        tuple(sorted((c.key, c.op, b2d.fmt_value(c.value)) for c in dedup_conds)),
                    )
                    if body in seen_bodies:
                        continue
                    seen_bodies.add(body)
                    base_id = f"BR_COMP_{re.sub(r'[^0-9A-Za-z]', '_', canon)}_{call_s}_{r_idx}_{c_i}_{vi}"
                    rid = base_id
                    suf = 1
                    while rid in existing_ids:
                        suf += 1
                        rid = f"{base_id}_{suf}"
                    existing_ids.add(rid)
                    out.append(
                        DecisionNetRule(
                            rule_id=rid,
                            call=parse_call(call_s),
                            conditions=dedup_conds,
                            priority=prio,
                            is_negative=False,
                            description=f"Comp Brill ({canon}): {call_s}",
                        )
                    )
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", default="data/colab_bundle_r5_strat.pt")
    ap.add_argument("--dsl", default="system/brill_jps_diff.dsl")
    ap.add_argument("--out-dsl", default="/tmp/brill_jps_diff_after_t1.dsl")
    ap.add_argument("--cache-json", default="data/brill_comp_responses.json")
    ap.add_argument("--out-constraints", default="system/brill_comp_constraints.json")
    ap.add_argument("--max-prefixes", type=int, default=220)
    ap.add_argument("--sd-weight", type=float, default=0.5)
    ap.add_argument("--min-train-gain", type=float, default=6.0)
    ap.add_argument("--max-opp-val-drop", type=float, default=2.0)
    ap.add_argument("--device", default="cpu")
    args = ap.parse_args()

    dev = ga.pick_device(args.device)
    full = ga.DealBundle.load(args.bundle, device=dev)
    tr_b = jps.slice_bundle(full, torch.arange(0, 5000, device=dev))
    val_b = jps.slice_bundle(full, torch.arange(5000, 7500, device=dev))
    tr_b.eval_sd_weight = float(args.sd_weight)
    val_b.eval_sd_weight = float(args.sd_weight)

    base_py = load_decision_net_dsl(args.dsl)
    cand_t = ga.TensorDecisionNet(base_py, device=dev)
    opp_start = ga.TensorDecisionNet(base_py, device=dev)
    opp_bd = ga.TensorDecisionNet.from_dsl("system/brill_distilled.dsl", device=dev)
    opp_ship = ga.TensorDecisionNet.from_dsl("system/brill_distilled_shipdd.dsl", device=dev)
    opp_ev = ga.TensorDecisionNet.from_dsl("system/brill_gpu_evolved.dsl", device=dev)
    opp_champ = ga.TensorDecisionNet.from_dsl("system/champion_system.dsl", device=dev)
    opp_ben = ga.TensorDecisionNet.from_dsl("system/ben_21gf_distilled.dsl", device=dev)

    top_pfxs = collect_top_competitive_prefixes(
        tr_b, cand_t, [opp_bd, opp_champ, opp_ben], max_prefixes=args.max_prefixes
    )
    sys_pfxs = build_systematic_interference_prefixes()
    merged_pfxs = list(dict.fromkeys([p for p, _ in top_pfxs] + sys_pfxs))
    print(f"Collected {len(top_pfxs)} self-play + {len(sys_pfxs)} systematic -> {len(merged_pfxs)} unique prefixes", flush=True)
    responses = fetch_brill_responses(merged_pfxs, args.cache_json)
    build_sound_constraint_table(responses, args.out_constraints)

    existing_ids = {r.rule_id for r in base_py.rules}
    raw_rules = translate_competitive_brill_rules(responses, existing_ids)
    print(f"Translated {len(raw_rules)} non-X/XX competitive Brill candidate rules", flush=True)

    # Fast vectorized reachability pre-filter across ALL raw candidate rules at once
    screen_opps = [opp_bd, opp_champ]
    base_recs = [ssd._record_baseline_trajectories(tr_b, cand_t, o) for o in screen_opps]
    cur_rules = list(base_py.rules)
    proposals: List[Tuple[float, DecisionNetRule, Dict[str, Any]]] = []

    if raw_rules:
        extra_net = DecisionNet("raw_brill_comp")
        extra_net.rules = list(raw_rules)
        extra_t = ga.TensorDecisionNet(extra_net, device=dev)
        reach_counts = torch.zeros(len(raw_rules), dtype=torch.long, device=dev)
        for rec in base_recs:
            vX, vlm, vsc, vcall = rec["vX"], rec["vlm"], rec["vsc"], rec["vcall"]
            if int(vX.shape[0]) == 0:
                continue
            matched = extra_t.match_rules(vX)  # (N_turns, R_raw)
            r_c = extra_t.rule_call
            r_sc = extra_t.rule_score
            legal_m = vlm[:, r_c]
            beats = matched & legal_m & (r_sc[None, :] >= vsc[:, None] - 1e-4) & (vcall[:, None] != r_c[None, :])
            reach_counts = reach_counts + beats.sum(dim=0)
        reachable_idx = [
            idx for idx in torch.argsort(reach_counts, descending=True).tolist()
            if int(reach_counts[idx].item()) >= 4
        ][:180]
    else:
        reachable_idx = []

    print(f"Vectorized pre-screen: {len(reachable_idx)} reachable rules (from {len(raw_rules)})", flush=True)
    for r_k in reachable_idx:
        rule = raw_rules[r_k]
        test_net = DecisionNet(base_py.name)
        test_net.rules = cur_rules + [rule]
        test_t = ga.TensorDecisionNet(test_net, device=dev)
        r_idx = test_t.num_rules - 1
        d0, aff0 = ssd._sparse_rule_delta_sum(tr_b, test_t, screen_opps[0], base_recs[0], r_idx)
        d1, aff1 = ssd._sparse_rule_delta_sum(tr_b, test_t, screen_opps[1], base_recs[1], r_idx)
        avg_d = 0.5 * (d0 + d1)
        n_aff = max(int(aff0.numel()), int(aff1.numel()))
        if avg_d > 1.0 and n_aff >= 3:
            proposals.append((
                avg_d,
                rule,
                {"n_leaf": n_aff, "n_changed": n_aff, "t_stat": avg_d / max(1.0, math.sqrt(n_aff))},
            ))

    proposals.sort(key=lambda x: x[0], reverse=True)
    print(f"Screened {len(proposals)} positive Train rules; gating top 45 across 6-opp league...", flush=True)

    league = [opp_start, opp_bd, opp_ship, opp_ev, opp_champ, opp_ben]
    out_net, accepted = ssd.gate_rules_multi_opponent(
        base_py,
        proposals,
        tr_b,
        val_b,
        league,
        min_train_gain=args.min_train_gain,
        max_candidates_eval=45,
        max_opp_val_drop=args.max_opp_val_drop,
    )
    print(f"Brill Comp Harvest: accepted {len(accepted)} rules", flush=True)

    if accepted:
        dn = DiffDSLNet(out_net, device="cpu")
        dn.export_dsl(args.out_dsl)
        compact_dsl_file(args.out_dsl, args.out_dsl)
    else:
        shutil.copyfile(args.dsl, args.out_dsl)
    print(f"Wrote -> {args.out_dsl}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
