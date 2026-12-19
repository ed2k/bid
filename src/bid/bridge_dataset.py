"""Full-board (Auction + Card Play) dataset generator & PyTorch Dataset for BridgeLLM.

Generates complete duplicate deals played through:
  - Bidding teacher: ``TreeDSL`` (e.g. ``system/brill_jps_diff.tdsl``) or
    ``BeliefStateBidder`` (default, deterministic).
  - Card-play teacher:
      * ``"heuristic"``: fast legal rule-based leads & plays (``seat_api``)
      * ``"dd"``: double-dummy optimal card chooser (``DDSolver.solve_board_cards``)
      * ``"hybrid"``: likelihood-weighted PIMC search (``play_hybrid.choose_card``)

Every decision yields a unified training example with:
  - ``tokens``: deterministic Bridge state token IDs
  - ``legal_mask``: bool ``[90]`` (strict legality over 38 calls + 52 cards)
  - ``action_target``: int ``0..89``
  - ``belief_targets``: int ``[52]`` (relative seats ``0..3``)
  - ``belief_mask``: bool ``[52]`` (True only for hidden cards)
  - ``trick_target``: realized declarer tricks ``0..13``
  - ``imp_target``: actor-perspective signed IMP score proxy
  - ``phase``: ``0`` (bidding) or ``1`` (card play)
  - ``board_id``: deal index (enables zero-leakage board-level train/val splits).
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp
import os
import random
import time
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import torch
from torch.utils.data import Dataset, Sampler

from bid.belief_bidder import BeliefStateBidder
from bid.bridge_tokenizer import (
    NUM_ACTIONS,
    PAD_ID,
    call_to_action_id,
    card_to_action_id,
    encode_belief_targets,
    encode_bidding_state,
    encode_play_state,
    legal_bidding_mask,
    legal_play_mask,
)
from bid.dds import DDSolver
from bid.eval_vs_dds import BiddingArena, build_deals, load_bidding_system
from bid.models import Call, CallType, Card, Rank, Seat, Strain, Suit
from bid.play_hybrid import PlayContext, choose_card as hybrid_choose_card, completed_tricks
from bid.scoring import Vulnerability, calculate_contract_score, score_to_imp
from bid.seat_api import (
    choose_card as heuristic_choose_card,
    choose_lead as heuristic_choose_lead,
    contract_of,
    derive_play,
    legal_cards,
)


def _pick_play_card_with_optimal(
    teacher: str,
    hands_rem: Dict[Seat, List[Card]],
    full_hands: Dict[Seat, List[Card]],
    played: List[Tuple[Seat, Card]],
    calls: List[Call],
    to_play: Seat,
    dealer: Seat,
    declarer: Seat,
    level: int,
    strain: Strain,
    doubled: int,
    vuln: int,
    trick: List[Tuple[Seat, Card]],
    dummy_cards: List[Card],
    hybrid_worlds: int,
    seed: int,
) -> Tuple[Card, Optional[List[Card]]]:
    avail = hands_rem[to_play]
    legal = legal_cards(avail, trick)
    if len(legal) == 1:
        return legal[0], None

    if teacher == "dd":
        trump = DDSolver.strain_to_dds_index(strain)
        leader = trick[0][0] if trick else to_play
        scores = DDSolver.solve_board_cards(hands_rem, trump, int(leader.value), trick)
        if scores:
            legal_set = set(legal)
            cand_scores = []
            for s_idx, rank, sc in scores:
                c = Card(Suit(3 - int(s_idx)), Rank(int(rank)))
                if c in legal_set:
                    cand_scores.append((sc, -int(c.rank.value), c))
            if cand_scores:
                # Maximize actor-side DD tricks; break ties by conserving high honors
                cand_scores.sort(key=lambda item: (item[0], item[1]), reverse=True)
                best_sc = cand_scores[0][0]
                optimal = [c for sc, _, c in cand_scores if sc == best_sc]
                return cand_scores[0][2], optimal

    elif teacher == "hybrid":
        dummy_seat = declarer.partner
        known: Dict[Seat, List[Card]] = {to_play: list(full_hands[to_play])}
        if len(played) > 0 and to_play != dummy_seat:
            known[dummy_seat] = list(dummy_cards)
        if len(played) > 0 and to_play == dummy_seat:
            known[declarer] = list(full_hands[declarer])
        ctx = PlayContext(
            known_hands=known,
            to_play=to_play,
            level=level,
            strain=strain,
            declarer=declarer,
            doubled=doubled,
            vuln=vuln,
            calls=calls,
            dealer=dealer,
            played=list(played),
            trick=list(trick),
        )
        res = hybrid_choose_card(ctx, num_worlds=hybrid_worlds, seed=seed)
        if res is not None and res.card in legal:
            return res.card, None

    # Heuristic fallback (also used when teacher == "heuristic" or DDS unavailable)
    if not played:
        return heuristic_choose_lead(avail, declarer, strain), None
    return heuristic_choose_card(avail, list(trick), to_play, strain, declarer), None


def _pick_play_card(
    teacher: str,
    hands_rem: Dict[Seat, List[Card]],
    full_hands: Dict[Seat, List[Card]],
    played: List[Tuple[Seat, Card]],
    calls: List[Call],
    to_play: Seat,
    dealer: Seat,
    declarer: Seat,
    level: int,
    strain: Strain,
    doubled: int,
    vuln: int,
    trick: List[Tuple[Seat, Card]],
    dummy_cards: List[Card],
    hybrid_worlds: int,
    seed: int,
) -> Card:
    card, _ = _pick_play_card_with_optimal(
        teacher=teacher,
        hands_rem=hands_rem,
        full_hands=full_hands,
        played=played,
        calls=calls,
        to_play=to_play,
        dealer=dealer,
        declarer=declarer,
        level=level,
        strain=strain,
        doubled=doubled,
        vuln=vuln,
        trick=trick,
        dummy_cards=dummy_cards,
        hybrid_worlds=hybrid_worlds,
        seed=seed,
    )
    return card


def generate_board_examples(
    deal: Any,
    bidder: Any,
    board_id: int = 0,
    play_teacher: str = "heuristic",
    hybrid_worlds: int = 4,
    seed: int = 0,
    include_play: bool = True,
    skip_forced_plays: bool = True,
    auto_alerts: bool = False,
    max_seq_len: int = 320,
) -> Tuple[List[Dict[str, Any]], bool]:
    """Play one full board (auction + optional 52-card play) and collect examples.

    Returns ``(examples, is_passed_out)``.
    """
    arena = BiddingArena(deterministic=True)
    hist, _ = arena.play_board(deal, bidder, bidder)

    # Record bidding turns sequentially before backfilling realized contract outcome
    raw_examples: List[Dict[str, Any]] = []
    prefix: List[Call] = []
    for idx, call in enumerate(hist):
        seat = Seat((deal.dealer.value + idx) % 4)
        hand = deal.hands[seat]
        seq = encode_bidding_state(
            hand=hand,
            history=prefix,
            seat=seat,
            dealer=deal.dealer,
            vuln=deal.vuln,
            auto_alerts=auto_alerts,
            max_seq_len=max_seq_len,
        )
        mask = legal_bidding_mask(prefix, seat, deal.dealer)
        aid = call_to_action_id(call)
        b_tgt, b_mask = encode_belief_targets(deal.hands, viewer=seat)
        raw_examples.append({
            "board_id": board_id,
            "phase": 0,
            "seat": seat,
            "tokens": seq,
            "legal_mask": mask,
            "action_target": aid,
            "belief_targets": b_tgt,
            "belief_mask": b_mask,
        })
        prefix.append(call)

    con = contract_of(hist, deal.dealer, deal.vuln)
    if con is None:
        for ex in raw_examples:
            ex["trick_target"] = 0
            ex["imp_target"] = 0.0
        return raw_examples, True

    level, strain, declarer, doubled = con
    dummy_seat = declarer.partner
    full_hands: Dict[Seat, List[Card]] = {s: list(deal.hands[s].cards) for s in Seat}
    hands_rem: Dict[Seat, List[Card]] = {s: list(deal.hands[s].cards) for s in Seat}
    dummy_cards = list(full_hands[dummy_seat])

    played: List[Tuple[Seat, Card]] = []
    played_cards_only: List[Card] = []

    if include_play:
        for ply in range(52):
            to_play, trick = derive_play(played_cards_only, declarer, strain)
            avail = hands_rem[to_play]
            legal = legal_cards(avail, trick)

            card, optimal_cards = _pick_play_card_with_optimal(
                teacher=play_teacher,
                hands_rem=hands_rem,
                full_hands=full_hands,
                played=played,
                calls=list(hist),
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

            if not (skip_forced_plays and len(legal) <= 1):
                viewer = declarer if to_play == dummy_seat else to_play
                shown_dummy = dummy_cards if (len(played) > 0 and to_play != dummy_seat) else None
                if to_play == dummy_seat:
                    # Declarer controls dummy and sees both dummy and declarer hands
                    shown_dummy = full_hands[declarer]
                seq = encode_play_state(
                    hand=avail,
                    played=played,
                    calls=hist,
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
                mask = legal_play_mask(avail, trick)
                aid = card_to_action_id(card)
                # Viewer sees own hand, dummy (once opening lead happened), and played cards
                vis_dummy = dummy_seat if (len(played) > 0 or to_play == declarer) else None
                b_tgt, b_mask = encode_belief_targets(
                    deal.hands,
                    viewer=to_play,
                    dummy_seat=vis_dummy,
                    played_cards=played_cards_only,
                )
                # If dummy is on turn, declarer sees declarer's own cards as well
                if to_play == dummy_seat:
                    for c_dec in full_hands[declarer]:
                        b_mask[card_to_action_id(c_dec) - 38] = False

                ex_play = {
                    "board_id": board_id,
                    "phase": 1,
                    "seat": to_play,
                    "tokens": seq,
                    "legal_mask": mask,
                    "action_target": aid,
                    "belief_targets": b_tgt,
                    "belief_mask": b_mask,
                }
                if optimal_cards is not None:
                    opt_mask = torch.zeros(NUM_ACTIONS, dtype=torch.bool)
                    for oc in optimal_cards:
                        opt_mask[card_to_action_id(oc)] = True
                    ex_play["optimal_action_mask"] = opt_mask
                raw_examples.append(ex_play)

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
        same_side = seat in (declarer, dummy_seat)
        signed = decl_score if same_side else -decl_score
        ex["trick_target"] = realized_tricks
        ex["imp_target"] = float(score_to_imp(signed))

    return raw_examples, False


# --------------------------------------------------------------------------- #
# Multiprocessing worker & packed CSR dataset storage
# --------------------------------------------------------------------------- #

_WORKER_BIDDER = None
_WORKER_CFG: Dict[str, Any] = {}


def _init_worker(cfg: Dict[str, Any]) -> None:
    global _WORKER_BIDDER, _WORKER_CFG
    _WORKER_CFG = cfg
    if cfg["use_belief_bidder"]:
        _WORKER_BIDDER = BeliefStateBidder(cfg["bidder_path"])
    else:
        _WORKER_BIDDER = load_bidding_system(cfg["bidder_path"])


def _run_worker_board(task: Tuple[int, Any]) -> Tuple[List[Dict[str, Any]], bool]:
    board_id, deal = task
    examples, is_po = generate_board_examples(
        deal=deal,
        bidder=_WORKER_BIDDER,
        board_id=board_id,
        play_teacher=_WORKER_CFG["play_teacher"],
        hybrid_worlds=_WORKER_CFG["hybrid_worlds"],
        seed=_WORKER_CFG["seed"] + board_id * 101,
        include_play=_WORKER_CFG["include_play"],
        skip_forced_plays=_WORKER_CFG["skip_forced_plays"],
        auto_alerts=_WORKER_CFG.get("auto_alerts", False),
        max_seq_len=_WORKER_CFG["max_seq_len"],
    )
    # Strip torch.Tensors before IPC so macOS workers never touch torch_shm_manager/fds.
    for ex in examples:
        for k in ("legal_mask", "belief_targets", "belief_mask", "optimal_action_mask"):
            if k in ex:
                v = ex[k]
                if isinstance(v, torch.Tensor):
                    ex[k] = v.tolist()
    return examples, is_po


def pack_examples(
    examples: Sequence[Dict[str, Any]],
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Pack variable-length examples into a compact CSR tensor dict."""
    n = len(examples)
    flat_tokens: List[int] = []
    offsets = torch.zeros(n + 1, dtype=torch.int64)
    board_ids = torch.zeros(n, dtype=torch.int64)
    phases = torch.zeros(n, dtype=torch.uint8)
    legal_masks = torch.zeros((n, NUM_ACTIONS), dtype=torch.bool)
    action_targets = torch.zeros(n, dtype=torch.int64)
    belief_targets = torch.zeros((n, 52), dtype=torch.uint8)
    belief_masks = torch.zeros((n, 52), dtype=torch.bool)
    trick_targets = torch.zeros(n, dtype=torch.int64)
    imp_targets = torch.zeros(n, dtype=torch.float32)
    has_optimal = any("optimal_action_mask" in ex for ex in examples)
    optimal_action_masks = torch.zeros((n, NUM_ACTIONS), dtype=torch.bool) if has_optimal else None

    cur = 0
    for i, ex in enumerate(examples):
        toks = ex["tokens"]
        flat_tokens.extend(toks)
        cur += len(toks)
        offsets[i + 1] = cur
        board_ids[i] = int(ex["board_id"])
        phases[i] = int(ex["phase"])
        legal_masks[i] = torch.as_tensor(ex["legal_mask"], dtype=torch.bool)
        aid = int(ex["action_target"])
        action_targets[i] = aid
        belief_targets[i] = torch.as_tensor(ex["belief_targets"], dtype=torch.uint8)
        belief_masks[i] = torch.as_tensor(ex["belief_mask"], dtype=torch.bool)
        trick_targets[i] = int(ex["trick_target"])
        imp_targets[i] = float(ex["imp_target"])
        if optimal_action_masks is not None:
            if "optimal_action_mask" in ex:
                optimal_action_masks[i] = torch.as_tensor(ex["optimal_action_mask"], dtype=torch.bool)
            else:
                optimal_action_masks[i, aid] = True

    out: Dict[str, Any] = {
        "flat_tokens": torch.tensor(flat_tokens, dtype=torch.int16),
        "offsets": offsets,
        "board_ids": board_ids,
        "phases": phases,
        "legal_masks": legal_masks,
        "action_targets": action_targets,
        "belief_targets": belief_targets,
        "belief_masks": belief_masks,
        "trick_targets": trick_targets,
        "imp_targets": imp_targets,
        "metadata": metadata or {},
    }
    if optimal_action_masks is not None:
        out["optimal_action_masks"] = optimal_action_masks
    return out


def merge_packed_datasets(shards: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Merge multiple CSR packed dataset shards with disjoint shifted ``board_ids``."""
    if not shards:
        raise ValueError("merge_packed_datasets requires at least one shard")
    if len(shards) == 1:
        single = dict(shards[0])
        meta = dict(single.get("metadata", {}))
        meta.setdefault("num_shards", 1)
        single["metadata"] = meta
        return single

    flat_parts: List[torch.Tensor] = []
    offs_parts: List[torch.Tensor] = [torch.zeros(1, dtype=torch.int64)]
    board_parts: List[torch.Tensor] = []
    has_opt = any("optimal_action_masks" in s for s in shards)
    opt_parts: List[torch.Tensor] = []

    tok_offset = 0
    board_offset = 0
    first_meta = dict(shards[0].get("metadata", {}))
    sum_keys = ("num_boards", "passed_out_boards", "num_bid_examples", "num_play_examples")
    totals = {k: 0 for k in sum_keys}
    elapsed_sum = 0.0
    max_seq = int(first_meta.get("max_seq_len", 320))

    for sh in shards:
        flat_parts.append(sh["flat_tokens"])
        offs = sh["offsets"]
        offs_parts.append(offs[1:] + tok_offset)
        tok_offset += int(sh["flat_tokens"].numel())

        bids = sh["board_ids"]
        if bids.numel() > 0:
            min_b = int(bids.min().item())
            max_b = int(bids.max().item())
            board_parts.append(bids + (board_offset - min_b))
            board_offset += (max_b - min_b) + 1
        else:
            board_parts.append(bids)

        if has_opt:
            if "optimal_action_masks" in sh:
                opt_parts.append(sh["optimal_action_masks"])
            else:
                n_s = int(sh["action_targets"].numel())
                one_hot = torch.zeros((n_s, NUM_ACTIONS), dtype=torch.bool)
                if n_s > 0:
                    one_hot.scatter_(1, sh["action_targets"].unsqueeze(1), True)
                opt_parts.append(one_hot)

        sm = sh.get("metadata", {})
        for k in sum_keys:
            totals[k] += int(sm.get(k, 0))
        elapsed_sum += float(sm.get("elapsed_sec", 0.0))
        max_seq = max(max_seq, int(sm.get("max_seq_len", max_seq)))

    meta = dict(first_meta)
    meta.update(totals)
    meta["elapsed_sec"] = round(elapsed_sum, 2)
    meta["max_seq_len"] = max_seq
    meta["num_shards"] = len(shards)

    out: Dict[str, Any] = {
        "flat_tokens": torch.cat(flat_parts),
        "offsets": torch.cat(offs_parts),
        "board_ids": torch.cat(board_parts),
        "phases": torch.cat([s["phases"] for s in shards]),
        "legal_masks": torch.cat([s["legal_masks"] for s in shards]),
        "action_targets": torch.cat([s["action_targets"] for s in shards]),
        "belief_targets": torch.cat([s["belief_targets"].to(torch.uint8) for s in shards]),
        "belief_masks": torch.cat([s["belief_masks"] for s in shards]),
        "trick_targets": torch.cat([s["trick_targets"] for s in shards]),
        "imp_targets": torch.cat([s["imp_targets"] for s in shards]),
        "metadata": meta,
    }
    if has_opt:
        out["optimal_action_masks"] = torch.cat(opt_parts)
    return out


def generate_dataset(
    num_boards: int,
    seed: int = 42,
    bidder_path: str = "system/brill_jps_diff.tdsl",
    use_belief_bidder: bool = True,
    bidder: Optional[Any] = None,
    play_teacher: str = "heuristic",
    hybrid_worlds: int = 4,
    include_play: bool = True,
    skip_forced_plays: bool = True,
    auto_alerts: bool = False,
    max_seq_len: int = 320,
    workers: int = 1,
) -> Dict[str, Any]:
    """Generate and pack ``num_boards`` full boards into a CSR tensor dict."""
    t0 = time.time()
    deals = build_deals(num_boards, seed=seed, include_stratified=False)
    tasks = list(enumerate(deals))
    cfg = {
        "bidder_path": bidder_path,
        "use_belief_bidder": bool(use_belief_bidder),
        "play_teacher": play_teacher,
        "hybrid_worlds": int(hybrid_worlds),
        "seed": int(seed),
        "include_play": bool(include_play),
        "skip_forced_plays": bool(skip_forced_plays),
        "auto_alerts": bool(auto_alerts),
        "max_seq_len": int(max_seq_len),
    }

    all_examples: List[Dict[str, Any]] = []
    passed_out = 0

    if workers > 1 and num_boards >= 4:
        ctx = mp.get_context("spawn")
        chunk = max(1, min(64, num_boards // (workers * 4)))
        with ProcessPoolExecutor(
            max_workers=workers,
            mp_context=ctx,
            initializer=_init_worker,
            initargs=(cfg,),
        ) as executor:
            for board_exs, is_po in executor.map(_run_worker_board, tasks, chunksize=chunk):
                all_examples.extend(board_exs)
                if is_po:
                    passed_out += 1
    else:
        global _WORKER_BIDDER, _WORKER_CFG
        if bidder is not None:
            _WORKER_BIDDER = bidder
            _WORKER_CFG = cfg
        else:
            _init_worker(cfg)
        for t in tasks:
            board_exs, is_po = _run_worker_board(t)
            all_examples.extend(board_exs)
            if is_po:
                passed_out += 1

    elapsed = time.time() - t0
    n_bid = sum(1 for ex in all_examples if ex["phase"] == 0)
    n_play = len(all_examples) - n_bid
    meta = {
        "num_boards": num_boards,
        "seed": seed,
        "bidder_path": bidder_path,
        "use_belief_bidder": use_belief_bidder,
        "play_teacher": play_teacher,
        "hybrid_worlds": hybrid_worlds,
        "include_play": include_play,
        "skip_forced_plays": skip_forced_plays,
        "auto_alerts": bool(auto_alerts),
        "max_seq_len": max_seq_len,
        "passed_out_boards": passed_out,
        "num_bid_examples": n_bid,
        "num_play_examples": n_play,
        "elapsed_sec": round(elapsed, 2),
    }
    return pack_examples(all_examples, metadata=meta)


def save_bridge_dataset(path: str, data: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    torch.save(data, path)


def load_bridge_dataset(path: str) -> Dict[str, Any]:
    return torch.load(path, map_location="cpu", weights_only=False)


class BridgeBoardDataset(Dataset):
    """PyTorch Dataset backed by a packed CSR dict from ``pack_examples``."""

    def __init__(self, packed: Dict[str, Any], indices: Optional[Sequence[int]] = None):
        self.packed = packed
        n_total = int(packed["offsets"].numel() - 1)
        self.indices = list(range(n_total)) if indices is None else list(indices)
        self.has_optimal = "optimal_action_masks" in packed

    def __len__(self) -> int:
        return len(self.indices)

    def lengths(self) -> List[int]:
        """Return token sequence length for each item in dataset order."""
        offs = self.packed["offsets"]
        return [int(offs[i + 1].item() - offs[i].item()) for i in self.indices]

    def __getitem__(self, idx: int) -> Dict[str, torch.Tensor]:
        raw_i = self.indices[idx]
        s = int(self.packed["offsets"][raw_i].item())
        e = int(self.packed["offsets"][raw_i + 1].item())
        item = {
            "tokens": self.packed["flat_tokens"][s:e].to(torch.long),
            "legal_mask": self.packed["legal_masks"][raw_i],
            "action_target": self.packed["action_targets"][raw_i],
            "belief_target": self.packed["belief_targets"][raw_i].to(torch.long),
            "belief_mask": self.packed["belief_masks"][raw_i],
            "trick_target": self.packed["trick_targets"][raw_i],
            "imp_target": self.packed["imp_targets"][raw_i],
            "phase": self.packed["phases"][raw_i],
        }
        if self.has_optimal:
            item["optimal_action_mask"] = self.packed["optimal_action_masks"][raw_i]
        return item


def split_dataset_by_board(
    packed: Dict[str, Any],
    val_frac: float = 0.1,
    seed: int = 42,
) -> Tuple[List[int], List[int]]:
    """Split example indices into `(train_indices, val_indices)` by unique `board_id`."""
    board_ids = packed["board_ids"]
    unique_boards = sorted({int(b) for b in board_ids.tolist()})
    if len(unique_boards) < 2 or val_frac <= 0.0:
        return list(range(len(board_ids))), []
    gen = torch.Generator().manual_seed(seed)
    perm = torch.randperm(len(unique_boards), generator=gen).tolist()
    n_val = max(1, int(round(len(unique_boards) * val_frac)))
    val_boards = {unique_boards[perm[i]] for i in range(min(n_val, len(unique_boards) - 1))}
    train_idx: List[int] = []
    val_idx: List[int] = []
    for i, b in enumerate(board_ids.tolist()):
        if int(b) in val_boards:
            val_idx.append(i)
        else:
            train_idx.append(i)
    return train_idx, val_idx


def collate_bridge_batch(
    batch: Sequence[Dict[str, torch.Tensor]],
    pad_bucket: int = 32,
) -> Dict[str, torch.Tensor]:
    """Collate variable-length BridgeBoardDataset items into right-padded tensors.

    Rounds ``max_len`` up to a multiple of ``pad_bucket`` so MPS/CUDA graph caches
    only compile a handful of static shapes instead of every token count.
    """
    bsz = len(batch)
    raw_max = max(int(item["tokens"].numel()) for item in batch)
    max_len = ((raw_max + pad_bucket - 1) // pad_bucket) * pad_bucket if pad_bucket > 1 else raw_max
    input_ids = torch.full((bsz, max_len), PAD_ID, dtype=torch.long)
    seq_lens = torch.zeros(bsz, dtype=torch.long)
    for i, item in enumerate(batch):
        t = item["tokens"]
        n = int(t.numel())
        input_ids[i, :n] = t
        seq_lens[i] = max(1, n)
    out = {
        "input_ids": input_ids,
        "seq_lens": seq_lens,
        "legal_mask": torch.stack([b["legal_mask"] for b in batch]),
        "action_targets": torch.stack([b["action_target"] for b in batch]),
        "belief_targets": torch.stack([b["belief_target"] for b in batch]),
        "belief_masks": torch.stack([b["belief_mask"] for b in batch]),
        "trick_targets": torch.stack([b["trick_target"] for b in batch]),
        "imp_targets": torch.stack([b["imp_target"] for b in batch]),
        "phases": torch.stack([b["phase"] for b in batch]),
    }
    if all("optimal_action_mask" in b for b in batch):
        out["optimal_action_masks"] = torch.stack([b["optimal_action_mask"] for b in batch])
    return out


class LengthBucketBatchSampler(Sampler[List[int]]):
    """Groups similar-length sequences into batches to minimize padding FLOPs.

    When ``shuffle=True``, each epoch shuffles dataset indices, sorts within
    mega-batches of size ``batch_size * mega_batch_mult`` by sequence length,
    chunks into batches of ``batch_size``, and yields batches in random order.
    """

    def __init__(
        self,
        lengths: Sequence[int],
        batch_size: int,
        mega_batch_mult: int = 16,
        shuffle: bool = True,
        seed: int = 42,
    ):
        self.lengths = list(lengths)
        self.batch_size = max(1, int(batch_size))
        self.mega_batch_mult = max(1, int(mega_batch_mult))
        self.shuffle = bool(shuffle)
        self.seed = int(seed)
        self._epoch = 0

    def __len__(self) -> int:
        return (len(self.lengths) + self.batch_size - 1) // self.batch_size

    def __iter__(self) -> Iterator[List[int]]:
        n = len(self.lengths)
        if n == 0:
            return
        if not self.shuffle:
            order = sorted(range(n), key=lambda i: self.lengths[i])
            for start in range(0, n, self.batch_size):
                yield order[start:start + self.batch_size]
            return

        rng = random.Random(self.seed + self._epoch)
        self._epoch += 1
        indices = list(range(n))
        rng.shuffle(indices)
        mega_size = self.batch_size * self.mega_batch_mult
        batches: List[List[int]] = []
        for start in range(0, n, mega_size):
            mega = indices[start:start + mega_size]
            mega.sort(key=lambda i: self.lengths[i])
            for b_start in range(0, len(mega), self.batch_size):
                batches.append(mega[b_start:b_start + self.batch_size])
        rng.shuffle(batches)
        yield from batches
