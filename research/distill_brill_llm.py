#!/usr/bin/env python3
"""Remote Brill distillation, active DAgger, and duplicate evaluation for BridgeLLM."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import random
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
RESEARCH_DIR = os.path.join(REPO_ROOT, "research")
for _p in (SRC_DIR, RESEARCH_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bid.arena import BiddingArena  # noqa: E402
from bid.belief_bidder import BeliefStateBidder  # noqa: E402
from bid.brill import BrillClient  # noqa: E402
from bid.brill.convert import (  # noqa: E402
    SEAT_ORDER,
    auction_ctx,
    hand_from_pbn,
    parse_call,
    parse_ctx,
    seat_from_letter,
    vul_from_str,
)
from bid.bridge_dataset import (  # noqa: E402
    _pick_play_card,
    load_bridge_dataset,
    pack_examples,
    save_bridge_dataset,
)
from bid.bridge_llm import BELIEF_WEIGHTING_MODES, BridgeLLMAgent, best_device  # noqa: E402
from bid.bridge_tokenizer import (  # noqa: E402
    NUM_ACTIONS,
    call_to_action_id,
    card_to_action_id,
    encode_belief_targets,
    encode_bidding_state,
    encode_play_state,
    legal_bidding_mask,
    legal_play_mask,
)
from bid.dds import DDSolver  # noqa: E402
from bid.eval_vs_dds import build_deals  # noqa: E402
from bid.models import Call, CallType, Card, Seat  # noqa: E402
from bid.play_hybrid import completed_tricks  # noqa: E402
from bid.sampling import Deal  # noqa: E402
from bid.scoring import Vulnerability, calculate_contract_score, score_to_imp  # noqa: E402
from bid.seat_api import contract_of, derive_play  # noqa: E402
from train_bridge_llm import train_stage1  # noqa: E402


class _RemoteBrillBidder:
    """Adapter presenting ``BrillClient`` as a ``DecisionNet`` bidder for ``BiddingArena``."""

    def __init__(self, client: Any, delay: float = 0.0):
        self.client = client
        self.delay = float(delay)
        self.name = "remote_brill"
        self.queries = 0

    def actions(
        self,
        hand: Any,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
    ) -> List[Call]:
        res = self.client.bid(
            hand,
            ctx=auction_ctx(history),
            seat=my_seat,
            dealer=dealer,
            vul=vuln,
        )
        self.queries += 1
        if self.delay > 0:
            time.sleep(self.delay)
        if res and getattr(res, "bid", None):
            return [parse_call(res.bid)]
        return [Call(CallType.PASS)]

    def best_action(
        self,
        hand: Any,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
    ) -> Call:
        return self.actions(hand, history, my_seat, dealer, vuln)[0]


def _parse_deal_pbn(deal_str: str, vul: Any = 0) -> Deal:
    """Parse PBN deal ``'<dealer>:<N> <E> <S> <W>'`` into a ``Deal``."""
    dealer_part, body = str(deal_str).strip().split(":", 1)
    dealer = seat_from_letter(dealer_part)
    chunks = body.strip().split()
    if len(chunks) != 4:
        raise ValueError(f"Expected 4 PBN hands, got {len(chunks)}: {deal_str!r}")
    hands = {seat: hand_from_pbn(chunk) for seat, chunk in zip(SEAT_ORDER, chunks)}
    v_int = vul if isinstance(vul, int) else vul_from_str(str(vul))
    return Deal(hands=hands, dealer=dealer, vuln=v_int)


def brill_calls_to_examples(
    deal: Deal,
    calls: Sequence[Call],
    board_id: int,
    include_play: bool = False,
    play_teacher: str = "hybrid",
    hybrid_worlds: int = 6,
    seed: int = 42,
    max_seq_len: int = 320,
    only_seats: Optional[Sequence[Seat]] = None,
    auto_alerts: bool = False,
) -> Tuple[List[Dict[str, Any]], bool]:
    """Convert a Remote Brill auction on ``deal`` into packed-ready BridgeLLM examples."""
    seat_filter = set(only_seats) if only_seats is not None else None
    raw_examples: List[Dict[str, Any]] = []

    for j, call in enumerate(calls):
        curr = Seat((deal.dealer.value + j) % 4)
        if seat_filter is not None and curr not in seat_filter:
            continue
        prefix = list(calls[:j])
        mask = legal_bidding_mask(prefix, curr, deal.dealer)
        try:
            aid = call_to_action_id(call)
        except (KeyError, ValueError):
            continue
        if not bool(mask[aid].item()):
            continue

        seq = encode_bidding_state(
            hand=deal.hands[curr],
            history=prefix,
            seat=curr,
            dealer=deal.dealer,
            vuln=deal.vuln,
            auto_alerts=auto_alerts,
            max_seq_len=max_seq_len,
        )
        b_tgt, b_msk = encode_belief_targets(deal.hands, viewer=curr)
        raw_examples.append({
            "board_id": board_id,
            "phase": 0,
            "seat": curr,
            "tokens": seq,
            "legal_mask": mask,
            "action_target": aid,
            "belief_targets": b_tgt,
            "belief_mask": b_msk,
        })

    con = contract_of(calls, deal.dealer, deal.vuln)
    if con is None:
        for ex in raw_examples:
            ex.pop("seat")
            ex["trick_target"] = 0
            ex["imp_target"] = 0.0
        return raw_examples, True

    level, strain, declarer, doubled = con
    dummy_seat = declarer.partner

    if include_play:
        full_hands: Dict[Seat, List[Card]] = {s: list(deal.hands[s].cards) for s in Seat}
        hands_rem: Dict[Seat, List[Card]] = {s: list(deal.hands[s].cards) for s in Seat}
        played: List[Tuple[Seat, Card]] = []
        played_cards_only: List[Card] = []

        for ply in range(52):
            to_play, trick = derive_play(played_cards_only, declarer, strain)
            avail = hands_rem[to_play]
            dummy_cards = full_hands[dummy_seat]
            card = _pick_play_card(
                teacher=play_teacher,
                hands_rem=hands_rem,
                full_hands=full_hands,
                played=played,
                calls=list(calls),
                to_play=to_play,
                dealer=deal.dealer,
                declarer=declarer,
                level=level,
                strain=strain,
                doubled=doubled,
                vuln=deal.vuln,
                trick=trick,
                dummy_cards=dummy_cards,
                hybrid_worlds=hybrid_worlds,
                seed=seed + ply,
            )
            mask = legal_play_mask(avail, trick)
            if int(mask.sum().item()) > 1:
                viewer = declarer if to_play == dummy_seat else to_play
                shown_dummy = dummy_cards if (len(played) > 0 and to_play != dummy_seat) else None
                if to_play == dummy_seat:
                    shown_dummy = full_hands[declarer]
                seq = encode_play_state(
                    hand=avail,
                    played=played,
                    calls=list(calls),
                    to_play=to_play,
                    dealer=deal.dealer,
                    declarer=declarer,
                    level=level,
                    strain=strain,
                    doubled=doubled,
                    vuln=deal.vuln,
                    dummy_cards=shown_dummy,
                    viewer=viewer,
                    auto_alerts=auto_alerts,
                    max_seq_len=max_seq_len,
                )
                aid = card_to_action_id(card)
                vis_dummy = dummy_seat if (len(played) > 0 or to_play == declarer) else None
                b_tgt, b_mask = encode_belief_targets(
                    deal.hands,
                    viewer=to_play,
                    dummy_seat=vis_dummy,
                    played_cards=played_cards_only,
                )
                if to_play == dummy_seat:
                    for c_dec in full_hands[declarer]:
                        b_mask[card_to_action_id(c_dec) - 38] = False
                raw_examples.append({
                    "board_id": board_id,
                    "phase": 1,
                    "seat": to_play,
                    "tokens": seq,
                    "legal_mask": mask,
                    "action_target": aid,
                    "belief_targets": b_tgt,
                    "belief_mask": b_mask,
                })

            hands_rem[to_play].remove(card)
            played.append((to_play, card))
            played_cards_only.append(card)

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
    for ex in raw_examples:
        seat = ex.pop("seat")
        signed = decl_score if seat in (declarer, dummy_seat) else -decl_score
        ex["trick_target"] = realized_tricks
        ex["imp_target"] = float(score_to_imp(signed))

    return raw_examples, False


def load_dagger_jsonl_examples(
    path: str,
    start_board_id: int = 100000,
    max_seq_len: int = 320,
    auto_alerts: bool = False,
) -> List[Dict[str, Any]]:
    """Load cached Brill DAgger JSONL rows into unified BridgeLLM training examples."""
    examples: List[Dict[str, Any]] = []
    deal_board_map: Dict[str, int] = {}
    par_cache: Dict[str, int] = {}
    tricks_cache: Dict[Tuple[str, Any, Seat], int] = {}

    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            deal_key = str(row["deal"]).strip()
            deal = _parse_deal_pbn(deal_key, vul=row.get("vul", 0))
            if deal_key not in deal_board_map:
                deal_board_map[deal_key] = start_board_id + len(deal_board_map)
            board_id = deal_board_map[deal_key]

            prefix = parse_ctx(row.get("ctx", ""))
            target_call = parse_call(row["call"])
            seat = (
                seat_from_letter(row["seat"])
                if "seat" in row and row["seat"] is not None
                else Seat((deal.dealer.value + len(prefix)) % 4)
            )

            mask = legal_bidding_mask(prefix, seat, deal.dealer)
            try:
                aid = call_to_action_id(target_call)
            except (KeyError, ValueError):
                continue
            if not bool(mask[aid].item()):
                continue

            seq = encode_bidding_state(
                hand=deal.hands[seat],
                history=prefix,
                seat=seat,
                dealer=deal.dealer,
                vuln=deal.vuln,
                auto_alerts=auto_alerts,
                max_seq_len=max_seq_len,
            )
            b_tgt, b_msk = encode_belief_targets(deal.hands, viewer=seat)

            if deal_key not in par_cache:
                par_score, _ = DDSolver.calculate_par(deal, deal.vuln)
                par_cache[deal_key] = int(par_score)
            par_ns = par_cache[deal_key]
            signed_par = par_ns if seat in (Seat.NORTH, Seat.SOUTH) else -par_ns

            # Estimate trick count using the latest bid strain in prefix + call if any
            last_bid_strain = None
            for c in reversed(prefix + [target_call]):
                if c.type == CallType.BID and c.strain is not None:
                    last_bid_strain = c.strain
                    break
            if last_bid_strain is not None:
                tk_key = (deal_key, last_bid_strain, seat)
                if tk_key not in tricks_cache:
                    tricks_cache[tk_key] = int(
                        DDSolver.get_tricks(deal, last_bid_strain, seat)
                    )
                trick_target = tricks_cache[tk_key]
            else:
                trick_target = 7

            examples.append({
                "board_id": board_id,
                "phase": 0,
                "tokens": seq,
                "legal_mask": mask,
                "action_target": aid,
                "belief_targets": b_tgt,
                "belief_mask": b_msk,
                "trick_target": trick_target,
                "imp_target": float(score_to_imp(signed_par)),
            })
    return examples


def harvest_brill_autobid(
    deals: Sequence[Deal],
    client: Any,
    include_play: bool = False,
    play_teacher: str = "hybrid",
    hybrid_worlds: int = 6,
    delay: float = 0.05,
    max_seq_len: int = 320,
    start_board_id: int = 0,
    extra_examples: Sequence[Dict[str, Any]] = (),
    concurrency: int = 1,
    auto_alerts: bool = False,
) -> Dict[str, Any]:
    """Query ``BrillClient.autobid_hands`` across ``deals`` and pack into CSR."""
    t0 = time.time()
    all_examples: List[Dict[str, Any]] = list(extra_examples)
    passed_out = 0
    errors = 0
    workers = max(1, int(concurrency))

    auctions: Dict[int, List[Call]] = {}
    if workers > 1 and len(deals) >= 4:
        cache_lock = threading.Lock()
        tls = threading.local()
        base_cache = dict(client._cache) if hasattr(client, "_cache") else {}

        def _get_worker_client() -> Any:
            wc = getattr(tls, "client", None)
            if wc is None:
                if isinstance(client, BrillClient):
                    wc = BrillClient(
                        base_url=client.base_url,
                        timeout=client.timeout,
                        retries=client.retries,
                        backoff=client.backoff,
                        user_agent=client.user_agent,
                        cache_path=None,
                        transport=client._transport,
                    )
                    wc._cache = dict(base_cache)
                else:
                    wc = client
                tls.client = wc
                tls.seen = set(base_cache.keys())
            return wc

        def _fetch(item: Tuple[int, Deal]) -> Tuple[int, Optional[List[Call]], Optional[Dict[str, Any]]]:
            i, deal = item
            wc = _get_worker_client()
            prev_misses = getattr(wc, "cache_misses", 0)
            try:
                res = wc.autobid_hands(deal.hands, dealer=deal.dealer, vul=deal.vuln)
                calls = [parse_call(tok) for tok in res.calls]
                new_entries = None
                if isinstance(wc, BrillClient) and getattr(wc, "cache_misses", 0) > prev_misses:
                    new_entries = {k: v for k, v in wc._cache.items() if k not in tls.seen}
                    tls.seen.update(new_entries)
                    if delay > 0:
                        time.sleep(delay)
                return i, calls, new_entries
            except Exception:  # noqa: BLE001
                return i, None, None

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_fetch, (idx, d)) for idx, d in enumerate(deals)]
            completed = 0
            for fut in as_completed(futs):
                i, calls, entries = fut.result()
                completed += 1
                if calls is None:
                    errors += 1
                else:
                    auctions[i] = calls
                if entries and hasattr(client, "_cache"):
                    with cache_lock:
                        client._cache.update(entries)
                if completed % 200 == 0 and hasattr(client, "flush_cache"):
                    with cache_lock:
                        client.flush_cache()
                    print(
                        f"  harvested {completed}/{len(deals)} (errors={errors}, {time.time() - t0:.1f}s)",
                        flush=True,
                    )
    else:
        for idx, deal in enumerate(deals):
            try:
                res = client.autobid_hands(deal.hands, dealer=deal.dealer, vul=deal.vuln)
                auctions[idx] = [parse_call(tok) for tok in res.calls]
            except Exception:  # noqa: BLE001
                errors += 1
                continue
            if delay > 0:
                time.sleep(delay)

    for idx, deal in enumerate(deals):
        calls = auctions.get(idx)
        if calls is None:
            continue
        exs, is_po = brill_calls_to_examples(
            deal=deal,
            calls=calls,
            board_id=start_board_id + idx,
            include_play=include_play,
            play_teacher=play_teacher,
            hybrid_worlds=hybrid_worlds,
            seed=42 + idx * 101,
            max_seq_len=max_seq_len,
            auto_alerts=auto_alerts,
        )
        all_examples.extend(exs)
        if is_po:
            passed_out += 1

    meta = {
        "num_boards": len(deals),
        "passed_out_boards": passed_out,
        "errors": errors,
        "num_bid_examples": sum(1 for ex in all_examples if ex["phase"] == 0),
        "num_play_examples": sum(1 for ex in all_examples if ex["phase"] == 1),
        "source": "remote_brill_autobid",
        "auto_alerts": bool(auto_alerts),
        "max_seq_len": max_seq_len,
        "elapsed_sec": round(time.time() - t0, 2),
    }
    return pack_examples(all_examples, metadata=meta)


def _evaluate_and_harvest_room(
    deal: Deal,
    ns_bidder: Any,
    ew_bidder: Any,
    brill_is_ns: bool,
    client: Any,
    board_id: int,
    disagreement_repeat: int,
    max_seq_len: int,
    delay: float,
    arena: BiddingArena,
    tdsl_fallback_only: bool = False,
    tdsl_matcher: Optional[Any] = None,
    auto_alerts: bool = False,
) -> Tuple[List[Call], float, List[Dict[str, Any]], int, int]:
    calls, ns_score = arena.play_board(deal, ns_bidder, ew_bidder)
    brill_seats = (Seat.NORTH, Seat.SOUTH) if brill_is_ns else (Seat.EAST, Seat.WEST)
    exs, _ = brill_calls_to_examples(
        deal=deal,
        calls=calls,
        board_id=board_id,
        include_play=False,
        max_seq_len=max_seq_len,
        only_seats=brill_seats,
        auto_alerts=auto_alerts,
    )

    con = contract_of(calls, deal.dealer, deal.vuln)
    if con is not None:
        level, strain, declarer, doubled = con
        tricks = int(DDSolver.get_tricks(deal, strain, declarer))
        decl_score = calculate_contract_score(
            level, strain, doubled,
            Vulnerability.is_vulnerable(deal.vuln, declarer), tricks,
        )
    else:
        tricks = 0
        decl_score = 0

    disagreements = 0
    student_steps = 0
    for j, stu_call in enumerate(calls):
        curr = Seat((deal.dealer.value + j) % 4)
        if curr in brill_seats:
            continue
        prefix = list(calls[:j])
        if tdsl_fallback_only and tdsl_matcher is not None:
            if not bool(
                tdsl_matcher.explain_hand(
                    deal.hands[curr], prefix, curr, deal.dealer, deal.vuln
                ).is_fallback
            ):
                continue
        student_steps += 1
        try:
            res = client.bid(
                deal.hands[curr], ctx=auction_ctx(prefix),
                seat=curr, dealer=deal.dealer, vul=deal.vuln,
            )
            if delay > 0:
                time.sleep(delay)
            brill_call = parse_call(res.bid) if (res and res.bid) else None
        except Exception:  # noqa: BLE001
            brill_call = None

        if brill_call is None or brill_call == stu_call:
            continue

        mask = legal_bidding_mask(prefix, curr, deal.dealer)
        try:
            aid = call_to_action_id(brill_call)
        except (KeyError, ValueError):
            continue
        if not bool(mask[aid].item()):
            continue

        disagreements += 1
        seq = encode_bidding_state(
            hand=deal.hands[curr], history=prefix, seat=curr,
            dealer=deal.dealer, vuln=deal.vuln, auto_alerts=auto_alerts,
            max_seq_len=max_seq_len,
        )
        b_tgt, b_msk = encode_belief_targets(deal.hands, viewer=curr)
        signed = (
            decl_score
            if (con is not None and curr in (con[2], con[2].partner))
            else -decl_score
        )
        ex = {
            "board_id": board_id,
            "phase": 0,
            "tokens": seq,
            "legal_mask": mask,
            "action_target": aid,
            "belief_targets": b_tgt,
            "belief_mask": b_msk,
            "trick_target": tricks,
            "imp_target": float(score_to_imp(signed)),
        }
        for _ in range(max(1, disagreement_repeat)):
            exs.append(dict(ex))

    return calls, ns_score, exs, disagreements, student_steps


def harvest_brill_dagger(
    deals: Sequence[Deal],
    student_agent: Any,
    client: Any,
    disagreement_repeat: int = 3,
    max_seq_len: int = 320,
    delay: float = 0.05,
    tdsl_fallback_only: bool = False,
    tdsl_path: Optional[str] = None,
    auto_alerts: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Run Open & Closed matches of ``student_agent`` vs Remote Brill and harvest DAgger data."""
    t0 = time.time()
    arena = BiddingArena(deterministic=True)
    brill_bidder = _RemoteBrillBidder(client=client, delay=delay)
    tdsl_matcher: Optional[Any] = None
    student_bidder: Any = student_agent
    if tdsl_fallback_only:
        resolved_tdsl = tdsl_path or os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
        wrapped = BeliefStateBidder(resolved_tdsl, fallback_bidder=student_agent)
        student_bidder = wrapped
        tdsl_matcher = wrapped.tree_dsl
    all_examples: List[Dict[str, Any]] = []
    total_imp = 0
    wins = losses = ties = 0
    total_disagree = 0
    total_steps = 0

    for idx, deal in enumerate(deals):
        # Open Room: Student NS vs Brill EW
        _, open_ns, ex1, d1, s1 = _evaluate_and_harvest_room(
            deal=deal,
            ns_bidder=student_bidder,
            ew_bidder=brill_bidder,
            brill_is_ns=False,
            client=client,
            board_id=idx * 2,
            disagreement_repeat=disagreement_repeat,
            max_seq_len=max_seq_len,
            delay=delay,
            arena=arena,
            tdsl_fallback_only=tdsl_fallback_only,
            tdsl_matcher=tdsl_matcher,
            auto_alerts=auto_alerts,
        )
        # Closed Room: Brill NS vs Student EW
        _, closed_ns, ex2, d2, s2 = _evaluate_and_harvest_room(
            deal=deal,
            ns_bidder=brill_bidder,
            ew_bidder=student_bidder,
            brill_is_ns=True,
            client=client,
            board_id=idx * 2 + 1,
            disagreement_repeat=disagreement_repeat,
            max_seq_len=max_seq_len,
            delay=delay,
            arena=arena,
            tdsl_fallback_only=tdsl_fallback_only,
            tdsl_matcher=tdsl_matcher,
            auto_alerts=auto_alerts,
        )
        all_examples.extend(ex1)
        all_examples.extend(ex2)
        total_disagree += d1 + d2
        total_steps += s1 + s2

        imp = int(score_to_imp(open_ns - closed_ns))
        total_imp += imp
        if imp > 0:
            wins += 1
        elif imp < 0:
            losses += 1
        else:
            ties += 1

    n = max(1, len(deals))
    summary = {
        "boards": len(deals),
        "student_mean_dd_imp": total_imp / n,
        "student_total_dd_imp": total_imp,
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "student_disagreements": total_disagree,
        "student_steps": total_steps,
        "agreement_rate": 1.0 - (total_disagree / max(1, total_steps)),
        "examples": len(all_examples),
        "tdsl_fallback_only": bool(tdsl_fallback_only),
        "auto_alerts": bool(auto_alerts),
        "elapsed_sec": round(time.time() - t0, 2),
    }
    packed = pack_examples(all_examples, metadata={**summary, "source": "remote_brill_dagger"})
    return packed, summary


def _slice_packed_by_boards(
    packed: Dict[str, Any], max_examples: int, seed: int = 42
) -> Dict[str, Any]:
    """Select up to ``max_examples`` preserving whole-board grouping."""
    n_tot = int(packed["action_targets"].numel())
    if max_examples <= 0 or max_examples >= n_tot:
        return packed

    board_ids = packed["board_ids"].tolist()
    by_board: Dict[int, List[int]] = {}
    for i, b in enumerate(board_ids):
        by_board.setdefault(int(b), []).append(i)

    boards = list(by_board.keys())
    rng = random.Random(seed)
    rng.shuffle(boards)
    keep_idx: List[int] = []
    for b in boards:
        keep_idx.extend(by_board[b])
        if len(keep_idx) >= max_examples:
            break
    keep_idx.sort()

    offs = packed["offsets"]
    flat = packed["flat_tokens"]
    sel_tokens: List[torch.Tensor] = []
    new_offs = torch.zeros(len(keep_idx) + 1, dtype=torch.int64)
    cur = 0
    for k, raw_i in enumerate(keep_idx):
        s = int(offs[raw_i].item())
        e = int(offs[raw_i + 1].item())
        tok = flat[s:e]
        sel_tokens.append(tok)
        cur += int(tok.numel())
        new_offs[k + 1] = cur

    idx_t = torch.tensor(keep_idx, dtype=torch.long)
    out_slice = {
        "flat_tokens": torch.cat(sel_tokens) if sel_tokens else torch.zeros(0, dtype=torch.int16),
        "offsets": new_offs,
        "board_ids": packed["board_ids"][idx_t],
        "phases": packed["phases"][idx_t],
        "legal_masks": packed["legal_masks"][idx_t],
        "action_targets": packed["action_targets"][idx_t],
        "belief_targets": packed["belief_targets"][idx_t],
        "belief_masks": packed["belief_masks"][idx_t],
        "trick_targets": packed["trick_targets"][idx_t],
        "imp_targets": packed["imp_targets"][idx_t],
        "metadata": dict(packed.get("metadata", {})),
    }
    if "optimal_action_masks" in packed:
        out_slice["optimal_action_masks"] = packed["optimal_action_masks"][idx_t]
    return out_slice


def mix_packed_datasets(
    primary: Dict[str, Any],
    replay: Optional[Dict[str, Any]] = None,
    replay_max_examples: int = 0,
    seed: int = 42,
) -> Dict[str, Any]:
    """Concatenate ``primary`` with an optional board-grouped slice of ``replay``."""
    if replay is None or replay_max_examples == 0 and replay["action_targets"].numel() == 0:
        return primary
    if replay_max_examples < 0:
        return primary

    sub_r = _slice_packed_by_boards(replay, replay_max_examples, seed=seed)
    n_p = int(primary["action_targets"].numel())
    if n_p == 0:
        return sub_r
    n_r = int(sub_r["action_targets"].numel())
    if n_r == 0:
        return primary

    max_board_p = int(primary["board_ids"].max().item())
    min_board_r = int(sub_r["board_ids"].min().item())
    shift = (max_board_p + 1) - min_board_r

    p_tok_len = int(primary["flat_tokens"].numel())
    new_offs = torch.cat([
        primary["offsets"],
        sub_r["offsets"][1:] + p_tok_len,
    ])
    meta = dict(primary.get("metadata", {}))
    meta["replay_examples"] = n_r
    meta["auto_alerts"] = bool(
        meta.get("auto_alerts", False)
        or sub_r.get("metadata", {}).get("auto_alerts", False)
    )
    meta["max_seq_len"] = max(
        int(primary.get("metadata", {}).get("max_seq_len", 320)),
        int(sub_r.get("metadata", {}).get("max_seq_len", 320)),
    )

    out_mix = {
        "flat_tokens": torch.cat([primary["flat_tokens"], sub_r["flat_tokens"]]),
        "offsets": new_offs,
        "board_ids": torch.cat([primary["board_ids"], sub_r["board_ids"] + shift]),
        "phases": torch.cat([primary["phases"], sub_r["phases"]]),
        "legal_masks": torch.cat([primary["legal_masks"], sub_r["legal_masks"]]),
        "action_targets": torch.cat([primary["action_targets"], sub_r["action_targets"]]),
        "belief_targets": torch.cat([
            primary["belief_targets"].to(torch.uint8),
            sub_r["belief_targets"].to(torch.uint8),
        ]),
        "belief_masks": torch.cat([primary["belief_masks"], sub_r["belief_masks"]]),
        "trick_targets": torch.cat([primary["trick_targets"], sub_r["trick_targets"]]),
        "imp_targets": torch.cat([primary["imp_targets"], sub_r["imp_targets"]]),
        "metadata": meta,
    }
    if "optimal_action_masks" in primary or "optimal_action_masks" in sub_r:
        def _opt_or_onehot(d: Dict[str, Any]) -> torch.Tensor:
            if "optimal_action_masks" in d:
                return d["optimal_action_masks"]
            m = torch.zeros((int(d["action_targets"].numel()), NUM_ACTIONS), dtype=torch.bool)
            if m.size(0) > 0:
                m.scatter_(1, d["action_targets"].unsqueeze(1), True)
            return m
        out_mix["optimal_action_masks"] = torch.cat([_opt_or_onehot(primary), _opt_or_onehot(sub_r)])
    return out_mix


def main() -> int:
    ap = argparse.ArgumentParser(description="Remote Brill distillation & DAgger for BridgeLLM")
    ap.add_argument("--mode", choices=("harvest", "dagger", "finetune", "eval-brill"), required=True)
    ap.add_argument("--boards", type=int, default=48)
    ap.add_argument("--seed", type=int, default=35607)
    ap.add_argument("--cache", default=os.path.join(REPO_ROOT, "data", "brill_autobid_cache.json"))
    ap.add_argument("--delay", type=float, default=0.05)
    ap.add_argument("--concurrency", type=int, default=1,
                    help="Concurrent HTTP worker threads for --mode harvest")
    ap.add_argument("--include-play", action="store_true")
    ap.add_argument("--auto-alerts", action="store_true",
                    help="Inject AuctionBeliefState-inferred ALERT:* tokens after calls")
    ap.add_argument("--play-teacher", choices=("hybrid", "dd", "heuristic"), default="hybrid")
    ap.add_argument("--hybrid-worlds", type=int, default=6)
    ap.add_argument("--jsonl", default=None, help="Optional cached DAgger JSONL to include")
    ap.add_argument("--student-ckpt", default=None, help="Student checkpoint for dagger/eval-brill")
    ap.add_argument("--tdsl", default=os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"),
                    help="TreeDSL file for --tdsl-fallback-only DAgger/eval")
    ap.add_argument("--tdsl-fallback-only", action="store_true",
                    help="Harvest/evaluate DAgger only on steps where TreeDSL has no matching rule")
    ap.add_argument("--disagreement-repeat", type=int, default=3)
    ap.add_argument("--brill-data", default=None, help="Packed Brill .pt dataset for finetune")
    ap.add_argument("--replay-data", default=None, help="Optional Stage-1 .pt replay buffer")
    ap.add_argument("--replay-examples", type=int, default=0)
    ap.add_argument("--resume", default=None, help="Checkpoint to fine-tune from")
    ap.add_argument("--preset", choices=("tiny", "small", "medium", "large"), default="medium")
    ap.add_argument("--epochs", type=int, default=5)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--belief-weighting", choices=BELIEF_WEIGHTING_MODES, default="hcp")
    ap.add_argument("--use-jepa", action="store_true",
                    help="Enable JEPA partial->full-deal predictor + SADL loss during fine-tuning")
    ap.add_argument("--jepa-dim", type=int, default=128)
    ap.add_argument("--w-jepa", type=float, default=0.25)
    ap.add_argument("--w-sadl", type=float, default=0.25)
    ap.add_argument("--w-demand", type=float, default=0.1)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--out", default=os.path.join(REPO_ROOT, "data", "bridge_llm_brill.pt"))
    args = ap.parse_args()

    if args.mode == "harvest":
        deals = build_deals(args.boards, seed=args.seed, include_stratified=False)
        extra = (
            load_dagger_jsonl_examples(args.jsonl, auto_alerts=args.auto_alerts)
            if args.jsonl and os.path.exists(args.jsonl)
            else []
        )
        client = BrillClient(cache_path=args.cache)
        try:
            packed = harvest_brill_autobid(
                deals=deals,
                client=client,
                include_play=args.include_play,
                play_teacher=args.play_teacher,
                hybrid_worlds=args.hybrid_worlds,
                delay=args.delay,
                extra_examples=extra,
                concurrency=args.concurrency,
                auto_alerts=args.auto_alerts,
            )
        finally:
            client.flush_cache()
        save_bridge_dataset(args.out, packed)
        m = packed["metadata"]
        print(
            f"Saved {args.out} | boards={m['num_boards']} errors={m['errors']} | "
            f"bid={m['num_bid_examples']} play={m['num_play_examples']} | time={m['elapsed_sec']}s"
        )
        return 0

    if args.mode in ("dagger", "eval-brill"):
        if not args.student_ckpt:
            raise ValueError(f"--student-ckpt is required for --mode {args.mode}")
        dev = best_device() if args.device == "auto" else args.device
        student = BridgeLLMAgent.from_checkpoint(args.student_ckpt, device=dev)
        deals = build_deals(args.boards, seed=args.seed, include_stratified=False)
        client = BrillClient(cache_path=args.cache)
        try:
            packed, summary = harvest_brill_dagger(
                deals=deals,
                student_agent=student,
                client=client,
                disagreement_repeat=args.disagreement_repeat if args.mode == "dagger" else 1,
                delay=args.delay,
                tdsl_fallback_only=args.tdsl_fallback_only,
                tdsl_path=args.tdsl,
                auto_alerts=args.auto_alerts,
            )
        finally:
            client.flush_cache()
        print(
            f"[student vs remote_brill] boards={summary['boards']} | "
            f"mean_dd_imp={summary['student_mean_dd_imp']:+.2f} "
            f"(tot={summary['student_total_dd_imp']:+d}, "
            f"W/L/T={summary['wins']}/{summary['losses']}/{summary['ties']}) | "
            f"agree={100 * summary['agreement_rate']:.1f}% "
            f"({summary['student_disagreements']}/{summary['student_steps']} diff) | "
            f"{summary['elapsed_sec']}s"
        )
        if args.mode == "dagger":
            save_bridge_dataset(args.out, packed)
            print(f"Saved DAgger dataset: {args.out} ({summary['examples']} examples)")
        return 0

    # --mode finetune
    if not args.brill_data:
        raise ValueError("--brill-data is required for --mode finetune")
    brill_packed = load_bridge_dataset(args.brill_data)
    replay_packed = (
        load_bridge_dataset(args.replay_data)
        if args.replay_data and os.path.exists(args.replay_data) and args.replay_examples > 0
        else None
    )
    mixed = mix_packed_datasets(
        primary=brill_packed,
        replay=replay_packed,
        replay_max_examples=args.replay_examples,
        seed=args.seed,
    )
    res = train_stage1(
        packed=mixed,
        preset=args.preset,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        warmup_steps=20,
        val_frac=0.1,
        seed=args.seed,
        device=args.device,
        out_path=args.out,
        resume_path=args.resume,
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
