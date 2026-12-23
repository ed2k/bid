"""Train all 8 BEN-style split non-Transformer models from packed Bridge datasets.

Trains and bundles into a single checkpoint (`ben_split_v1.pt`):
  1. `BENBidderLSTM` (Stage-1 50k -> optional Stage-3 Brill fine-tune)
  2. `BENBidInfoLSTM` (4-seat HCP + suit-length belief predictor)
  3. `BENPlayMLP` x4 (`decl_suit`, `decl_nt`, `def_suit`, `def_nt`) using
     predicted `BENBidInfoLSTM` vectors (zero train/test mismatch) and soft
     multi-optimal DD targets (`optimal_action_masks`)
  4. `BENMidSDMLP` x2 (`mid_suit`, `mid_nt`) predicting declarer total tricks
     `P(0..13)` at any trick `0..12`

Example (local smoke test on replay slice):
  .venv/bin/python research/train_ben_split.py \\
    --stage1-data data/stage1_replay_50k.pt \\
    --brill-data data/brill_train_alerts.pt \\
    --bid-epochs 2 --brill-epochs 2 --info-epochs 2 --play-epochs 2 --sd-epochs 2 \\
    --max-bid 8000 --max-play 8000 \\
    --out data/ben_split_smoke.pt

Example (full Phase-1 on Kaggle / Colab Tesla T4):
  python3 research/train_ben_split.py \\
    --stage1-data /kaggle/input/bridge-llm-datasets/bridge_llm_stage1_50k.pt \\
    --brill-data /kaggle/input/bridge-llm-datasets/brill_train_alerts.pt \\
    --out /kaggle/working/ben_split_v1.pt
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
import numpy as np
import torch.nn as nn
import numpy as np
import torch.nn.functional as F
from torch.utils.data import DataLoader, TensorDataset

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bid.ben_split_models import (  # noqa: E402
    BID_INFO_DIM,
    BID_STEP_DIM,
    PLAY_STATE_DIM,
    SD_MID_DIM,
    BENBidInfoLSTM,
    BENBidderLSTM,
    BENMidSDMLP,
    BENPlayMLP,
    BENSplitEngine,
    _ID52_HCP,
    _ID52_TO_BEN32,
    _SUIT_TO_BEN_IDX,
)
from bid.bridge_tokenizer import (  # noqa: E402
    NUM_CALL_ACTIONS,
    TOKEN_TO_ID,
    VOCAB,
    call_to_action_id,
    call_to_token,
    card_to_id52,
    card_to_token,
)
from bid.models import ALL_STANDARD_CALLS, Card, Rank, Suit  # noqa: E402

# --------------------------------------------------------------------------- #
# Fast integer token lookup tables for CSR decoding
# --------------------------------------------------------------------------- #

_TOK_PHASE_BID = TOKEN_TO_ID["<phase:bid>"]
_TOK_PHASE_PLAY = TOKEN_TO_ID["<phase:play>"]
_TOK_HAND = TOKEN_TO_ID["<hand>"]
_TOK_DUMMY = TOKEN_TO_ID["<dummy>"]
_TOK_AUCTION = TOKEN_TO_ID["<auction>"]
_TOK_TRICKS = TOKEN_TO_ID["<tricks>"]
_TOK_TRICK = TOKEN_TO_ID["<trick>"]
_TOK_CONTRACT = TOKEN_TO_ID["<contract>"]
_TOK_VOIDS = TOKEN_TO_ID["<voids>"]
_TOK_SEP = TOKEN_TO_ID["<sep>"]

_ME_TO_SEAT = {TOKEN_TO_ID[f"ME:{c}"]: i for i, c in enumerate(("N", "E", "S", "W"))}
_DLR_TO_SEAT = {TOKEN_TO_ID[f"DLR:{c}"]: i for i, c in enumerate(("N", "E", "S", "W"))}
_DECL_TO_SEAT = {TOKEN_TO_ID[f"DECL:{c}"]: i for i, c in enumerate(("N", "E", "S", "W"))}
_REL_TO_IDX = {
    TOKEN_TO_ID["REL:ME"]: 0,
    TOKEN_TO_ID["REL:LHO"]: 1,
    TOKEN_TO_ID["REL:PART"]: 2,
    TOKEN_TO_ID["REL:RHO"]: 3,
}
_ROLE_TO_IDX = {
    TOKEN_TO_ID["ROLE:DECL"]: 0,
    TOKEN_TO_ID["ROLE:DUMMY"]: 1,
    TOKEN_TO_ID["ROLE:DEF"]: 2,
}
_VUL_TO_NSEW = {
    TOKEN_TO_ID["VUL:NONE"]: (0.0, 0.0),
    TOKEN_TO_ID["VUL:NS"]: (1.0, 0.0),
    TOKEN_TO_ID["VUL:EW"]: (0.0, 1.0),
    TOKEN_TO_ID["VUL:BOTH"]: (1.0, 1.0),
}
_DBL_TO_VAL = {
    TOKEN_TO_ID["DBL:0"]: 0.0,
    TOKEN_TO_ID["DBL:1"]: 1.0,
    TOKEN_TO_ID["DBL:2"]: 2.0,
}

# Call token -> 0..37
_CALL_TOK_TO_ID: Dict[int, int] = {
    TOKEN_TO_ID[call_to_token(c)]: call_to_action_id(c) for c in ALL_STANDARD_CALLS
}
# Contract call token -> (level, strain_idx 0=C,1=D,2=H,3=S,4=NT)
_STRAIN_CH = {"C": 0, "D": 1, "H": 2, "S": 3, "NT": 4}
_CONTRACT_TOK_TO_LS: Dict[int, Tuple[int, int]] = {}
for c in ALL_STANDARD_CALLS:
    s = call_to_token(c)
    if s and s[0].isdigit():
        _CONTRACT_TOK_TO_LS[TOKEN_TO_ID[s]] = (int(s[0]), _STRAIN_CH[s[1:]])

# Card token -> id52 (0..51)
_CARD_TOK_TO_ID52: Dict[int, int] = {}
for su in Suit:
    for rk in Rank:
        card = Card(su, rk)
        tok = card_to_token(card)
        if tok in TOKEN_TO_ID:
            _CARD_TOK_TO_ID52[TOKEN_TO_ID[tok]] = card_to_id52(card)

# Void tokens -> (rel 1..3, ben_suit 0..3)
_VOID_TOK_TO_RS: Dict[int, Tuple[int, int]] = {}
for rel_i, rel_name in ((1, "LHO"), (2, "PART"), (3, "RHO")):
    for ben_s, sc in enumerate(("S", "H", "D", "C")):
        t = f"VOID_{rel_name}:{sc}"
        if t in TOKEN_TO_ID:
            _VOID_TOK_TO_RS[TOKEN_TO_ID[t]] = (rel_i, ben_s)

# Tricks NS/EW tokens -> int 0..13
_TRICKS_NS_TO_INT: Dict[int, int] = {
    TOKEN_TO_ID[f"TRICKS_NS:{k}"]: k for k in range(14) if f"TRICKS_NS:{k}" in TOKEN_TO_ID
}
_TRICKS_EW_TO_INT: Dict[int, int] = {
    TOKEN_TO_ID[f"TRICKS_EW:{k}"]: k for k in range(14) if f"TRICKS_EW:{k}" in TOKEN_TO_ID
}


def best_device() -> torch.device:
    if torch.cuda.is_available():
        return torch.device("cuda")
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def board_split_mask(board_ids: torch.Tensor, val_frac: float = 0.08, seed: int = 42) -> torch.Tensor:
    """Return boolean `is_val` mask split strictly by `board_id` (zero board leakage)."""
    uniq = torch.unique(board_ids)
    g = torch.Generator().manual_seed(seed)
    perm = uniq[torch.randperm(len(uniq), generator=g)]
    n_val = max(1, int(round(len(uniq) * val_frac)))
    val_set = set(perm[:n_val].tolist())
    return torch.tensor([int(b) in val_set for b in board_ids.tolist()], dtype=torch.bool)


# --------------------------------------------------------------------------- #
# Dataset Extractors
# --------------------------------------------------------------------------- #

def extract_bid_tensors(
    packed: Dict[str, Any],
    max_examples: int = 0,
    max_steps: int = 24,
) -> Dict[str, torch.Tensor]:
    """Decode phase==0 (bidding) examples into padded `[N, max_steps, 78]` tensors."""
    t0 = time.time()
    ft = packed["flat_tokens"].numpy()
    off = packed["offsets"].numpy()
    phases = packed["phases"].numpy()
    b_ids = packed["board_ids"].numpy()
    act_t = packed["action_targets"].numpy()
    lm = packed["legal_masks"]
    bt = packed["belief_targets"].numpy()

    idxs = torch.nonzero(packed["phases"] == 0, as_tuple=False).squeeze(-1).tolist()
    if max_examples > 0 and len(idxs) > max_examples:
        idxs = idxs[:max_examples]
    n = len(idxs)

    x_seq_np = np.zeros((n, max_steps, BID_STEP_DIM), dtype=np.float32)
    seq_lens_np = np.zeros(n, dtype=np.int64)
    targets_np = np.zeros(n, dtype=np.int64)
    bid_info_np = np.zeros((n, BID_INFO_DIM), dtype=np.float32)
    out_bids_np = np.zeros(n, dtype=np.int64)
    legal_m = lm[idxs, :NUM_CALL_ACTIONS].bool().clone()

    for row, idx in enumerate(idxs):
        toks = ft[off[idx]:off[idx + 1]].tolist()
        me_val = 0
        dlr_val = 0
        vul_ns, vul_ew = 0.0, 0.0
        hand_32 = np.zeros(32, dtype=np.float32)
        calls: List[int] = []
        sec = 0  # 1=hand, 2=auction
        for t in toks:
            if t == _TOK_HAND:
                sec = 1
                continue
            elif t == _TOK_AUCTION:
                sec = 2
                continue
            elif t == _TOK_SEP:
                break
            if sec == 0:
                if t in _ME_TO_SEAT:
                    me_val = _ME_TO_SEAT[t]
                elif t in _DLR_TO_SEAT:
                    dlr_val = _DLR_TO_SEAT[t]
                elif t in _VUL_TO_NSEW:
                    vul_ns, vul_ew = _VUL_TO_NSEW[t]
            elif sec == 1:
                cid52 = _CARD_TOK_TO_ID52.get(t)
                if cid52 is not None:
                    hand_32[_ID52_TO_BEN32[cid52]] += 1.0
            elif sec == 2:
                cid = _CALL_TOK_TO_ID.get(t)
                if cid is not None:
                    calls.append(cid)

        vw, vt = (vul_ns, vul_ew) if me_val in (0, 2) else (vul_ew, vul_ns)
        n_calls = min(len(calls), max_steps - 1)
        steps = n_calls + 1
        seq_lens_np[row] = steps
        x_seq_np[row, :steps, :32] = hand_32
        x_seq_np[row, :steps, 32] = vw
        x_seq_np[row, :steps, 33] = vt
        for s_i in range(steps):
            rel = ((dlr_val + s_i) - me_val) % 4
            x_seq_np[row, s_i, 34 + rel] = 1.0
            prev_cid = 38 if s_i == 0 else calls[s_i - 1]
            x_seq_np[row, s_i, 38 + prev_cid] = 1.0
            if rel == 0:
                x_seq_np[row, s_i, 77] = 1.0

        targets_np[row] = int(act_t[idx])
        out_bids_np[row] = int(b_ids[idx])

        bt_row = bt[idx].tolist()
        for c52, rel in enumerate(bt_row):
            if 0 <= rel < 4:
                base = rel * 5
                bid_info_np[row, base] += _ID52_HCP[c52] * 0.025
                bid_info_np[row, base + 1 + _SUIT_TO_BEN_IDX[c52 // 13]] += 1.0 / 13.0

    print(f"[extract_bid] n={n} examples in {time.time() - t0:.1f}s", flush=True)
    return {
        "x": torch.from_numpy(x_seq_np),
        "seq_lens": torch.from_numpy(seq_lens_np),
        "targets": torch.from_numpy(targets_np),
        "legal_mask": legal_m,
        "bid_info": torch.from_numpy(bid_info_np),
        "board_ids": torch.from_numpy(out_bids_np),
    }


def extract_play_and_sd_tensors(
    packed: Dict[str, Any],
    bid_info_model: Optional[BENBidInfoLSTM],
    device: torch.device,
    max_examples: int = 0,
    max_bid_steps: int = 24,
) -> Dict[str, Any]:
    """Decode phase==1 (play) examples into 4 play buckets + 2 mid-SD buckets."""
    t0 = time.time()
    ft = packed["flat_tokens"].numpy()
    off = packed["offsets"].numpy()
    phases = packed["phases"].numpy()
    b_ids = packed["board_ids"].numpy()
    act_t = packed["action_targets"].numpy()
    lm = packed["legal_masks"]
    bt = packed["belief_targets"].numpy()
    tt = packed["trick_targets"].numpy()
    opt_m = packed.get("optimal_action_masks")

    idxs = torch.nonzero(packed["phases"] == 1, as_tuple=False).squeeze(-1).tolist()
    if max_examples > 0 and len(idxs) > max_examples:
        idxs = idxs[:max_examples]
    n = len(idxs)

    play_x_np = np.zeros((n, PLAY_STATE_DIM), dtype=np.float32)
    play_y_np = np.zeros(n, dtype=np.int64)
    play_legal = lm[idxs, NUM_CALL_ACTIONS:].bool().clone()
    play_opt = opt_m[idxs, NUM_CALL_ACTIONS:].bool().clone() if opt_m is not None else None
    play_bucket_np = np.zeros(n, dtype=np.int64)  # 0=decl_suit, 1=decl_nt, 2=def_suit, 3=def_nt

    sd_x_np = np.zeros((n, SD_MID_DIM), dtype=np.float32)
    sd_y_np = np.zeros(n, dtype=np.int64)
    sd_is_nt_np = np.zeros(n, dtype=np.bool_)
    out_bids_np = np.zeros(n, dtype=np.int64)

    # Streaming 4096-row buffer for BENBidInfoLSTM (uses ~30MB instead of 15GB!)
    chunk_sz = 4096
    auc_buf = np.zeros((chunk_sz, max_bid_steps, BID_STEP_DIM), dtype=np.float32)
    auc_lens_buf = np.ones(chunk_sz, dtype=np.int64)
    chunk_rows: List[int] = []

    def _flush_bid_info() -> None:
        if not chunk_rows or bid_info_model is None:
            chunk_rows.clear()
            return
        k = len(chunk_rows)
        bid_info_model.eval()
        with torch.no_grad():
            bx = torch.from_numpy(auc_buf[:k]).to(device)
            bl = torch.from_numpy(auc_lens_buf[:k] - 1).to(device)
            out = bid_info_model(bx)
            pred = out[torch.arange(k, device=device), bl].float().cpu().numpy()
        play_x_np[chunk_rows, 360:380] = pred
        auc_buf[:k].fill(0.0)
        chunk_rows.clear()

    for row, idx in enumerate(idxs):
        toks = ft[off[idx]:off[idx + 1]].tolist()
        me_val = 0
        dlr_val = 0
        decl_val = 0
        role_idx = 2  # 0=DECL, 1=DUMMY, 2=DEF
        vul_ns, vul_ew = 0.0, 0.0
        level = 1
        strain_idx = 4
        dbl = 0.0
        trks_ns = 0
        trks_ew = 0

        hand_ids: List[int] = []
        dummy_ids: List[int] = []
        calls: List[int] = []
        voids_rs: List[Tuple[int, int]] = []
        played_rel_cards: List[Tuple[int, int]] = []
        cur_trick_cards: List[int] = []
        cur_trick_lead_rel = 0

        sec = 0
        cur_actor_rel = 0
        for t in toks:
            if t == _TOK_CONTRACT:
                sec = 1
                continue
            elif t == _TOK_VOIDS:
                sec = 2
                continue
            elif t == _TOK_HAND:
                sec = 3
                continue
            elif t == _TOK_DUMMY:
                sec = 4
                continue
            elif t == _TOK_AUCTION:
                sec = 5
                continue
            elif t == _TOK_TRICKS:
                sec = 6
                continue
            elif t == _TOK_TRICK:
                sec = 7
                continue
            elif t == _TOK_SEP:
                break

            if sec == 0:
                if t in _ME_TO_SEAT:
                    me_val = _ME_TO_SEAT[t]
                elif t in _DLR_TO_SEAT:
                    dlr_val = _DLR_TO_SEAT[t]
                elif t in _DECL_TO_SEAT:
                    decl_val = _DECL_TO_SEAT[t]
                elif t in _ROLE_TO_IDX:
                    role_idx = _ROLE_TO_IDX[t]
                elif t in _VUL_TO_NSEW:
                    vul_ns, vul_ew = _VUL_TO_NSEW[t]
            elif sec == 1:
                if t in _CONTRACT_TOK_TO_LS:
                    level, strain_idx = _CONTRACT_TOK_TO_LS[t]
                elif t in _DBL_TO_VAL:
                    dbl = _DBL_TO_VAL[t]
                elif t in _TRICKS_NS_TO_INT:
                    trks_ns = _TRICKS_NS_TO_INT[t]
                elif t in _TRICKS_EW_TO_INT:
                    trks_ew = _TRICKS_EW_TO_INT[t]
            elif sec == 2:
                rs = _VOID_TOK_TO_RS.get(t)
                if rs is not None:
                    voids_rs.append(rs)
            elif sec == 3:
                c52 = _CARD_TOK_TO_ID52.get(t)
                if c52 is not None:
                    hand_ids.append(c52)
            elif sec == 4:
                c52 = _CARD_TOK_TO_ID52.get(t)
                if c52 is not None:
                    dummy_ids.append(c52)
            elif sec == 5:
                cid = _CALL_TOK_TO_ID.get(t)
                if cid is not None:
                    calls.append(cid)
            elif sec == 6:
                if t in _REL_TO_IDX:
                    cur_actor_rel = _REL_TO_IDX[t]
                else:
                    c52 = _CARD_TOK_TO_ID52.get(t)
                    if c52 is not None:
                        played_rel_cards.append((cur_actor_rel, c52))
                        cur_actor_rel = (cur_actor_rel + 1) % 4
            elif sec == 7:
                if t in _REL_TO_IDX:
                    cur_trick_lead_rel = _REL_TO_IDX[t]
                    cur_actor_rel = cur_trick_lead_rel
                else:
                    c52 = _CARD_TOK_TO_ID52.get(t)
                    if c52 is not None:
                        cur_trick_cards.append(c52)
                        played_rel_cards.append((cur_actor_rel, c52))
                        cur_actor_rel = (cur_actor_rel + 1) % 4

        played_set = {c52 for _, c52 in played_rel_cards}
        for c52 in hand_ids:
            if c52 not in played_set:
                play_x_np[row, c52] = 1.0
        for c52 in dummy_ids:
            if c52 not in played_set:
                play_x_np[row, 52 + c52] = 1.0
        for rel, c52 in played_rel_cards:
            play_x_np[row, 104 + rel * 32 + _ID52_TO_BEN32[c52]] += 1.0
        for ci, c52 in enumerate(cur_trick_cards[:3]):
            play_x_np[row, 232 + ci * 32 + _ID52_TO_BEN32[c52]] = 1.0
        play_x_np[row, 328 + (cur_trick_lead_rel if cur_trick_cards else 0)] = 1.0
        play_x_np[row, 332 + strain_idx] = 1.0
        play_x_np[row, 337 + role_idx] = 1.0
        for rel, ben_s in voids_rs:
            play_x_np[row, 340 + (rel - 1) * 4 + ben_s] = 1.0

        decl_trks = trks_ns if decl_val in (0, 2) else trks_ew
        def_trks = trks_ew if decl_val in (0, 2) else trks_ns
        vw, vt = (vul_ns, vul_ew) if me_val in (0, 2) else (vul_ew, vul_ns)
        done_trks = len(played_rel_cards) // 4
        play_x_np[row, 352] = decl_trks / 13.0
        play_x_np[row, 353] = def_trks / 13.0
        play_x_np[row, 354] = level / 7.0
        play_x_np[row, 355] = dbl / 2.0
        play_x_np[row, 356] = vw
        play_x_np[row, 357] = vt
        play_x_np[row, 358] = max(0, 13 - done_trks) / 13.0
        play_x_np[row, 359] = 1.0 if len(played_rel_cards) == 0 else 0.0

        play_y_np[row] = int(act_t[idx]) - NUM_CALL_ACTIONS
        is_decl = role_idx in (0, 1)
        is_nt = strain_idx == 4
        play_bucket_np[row] = (0 if is_decl else 2) + (1 if is_nt else 0)
        out_bids_np[row] = int(b_ids[idx])

        bt_row = bt[idx].tolist()
        me_full32 = np.zeros(32, dtype=np.float32)
        me_to_decl_shift = (me_val - decl_val) % 4
        for c52, rel_me in enumerate(bt_row):
            if rel_me == 0:
                me_full32[_ID52_TO_BEN32[c52]] += 1.0
            if c52 not in played_set and 0 <= rel_me < 4:
                rel_decl = (rel_me + me_to_decl_shift) % 4
                sd_x_np[row, rel_decl * 32 + _ID52_TO_BEN32[c52]] += 1.0

        for ci, c52 in enumerate(cur_trick_cards[:3]):
            sd_x_np[row, 128 + ci * 32 + _ID52_TO_BEN32[c52]] = 1.0
        lead_rel_me = cur_trick_lead_rel if cur_trick_cards else 0
        lead_rel_decl = (lead_rel_me + me_to_decl_shift) % 4
        sd_x_np[row, 224 + lead_rel_decl] = 1.0
        sd_x_np[row, 228 + me_to_decl_shift] = 1.0
        sd_x_np[row, 232 + strain_idx] = 1.0
        sd_x_np[row, 237] = decl_trks / 13.0
        sd_x_np[row, 238] = def_trks / 13.0
        sd_x_np[row, 239] = level / 7.0
        sd_x_np[row, 240] = dbl / 2.0
        sd_x_np[row, 241] = len(played_rel_cards) / 52.0
        sd_y_np[row] = max(0, min(13, int(round(float(tt[idx])))))
        sd_is_nt_np[row] = is_nt

        if bid_info_model is not None:
            slot = len(chunk_rows)
            n_calls = min(len(calls), max_bid_steps - 1)
            steps = n_calls + 1
            auc_lens_buf[slot] = steps
            auc_buf[slot, :steps, :32] = me_full32
            auc_buf[slot, :steps, 32] = vw
            auc_buf[slot, :steps, 33] = vt
            for s_i in range(steps):
                rel = ((dlr_val + s_i) - me_val) % 4
                auc_buf[slot, s_i, 34 + rel] = 1.0
                prev_cid = 38 if s_i == 0 else calls[s_i - 1]
                auc_buf[slot, s_i, 38 + prev_cid] = 1.0
                if rel == 0:
                    auc_buf[slot, s_i, 77] = 1.0
            chunk_rows.append(row)
            if len(chunk_rows) >= chunk_sz:
                _flush_bid_info()

    _flush_bid_info()

    print(f"[extract_play_sd] n={n} examples in {time.time() - t0:.1f}s", flush=True)
    return {
        "play_x": torch.from_numpy(play_x_np),
        "play_y": torch.from_numpy(play_y_np),
        "play_legal": play_legal,
        "play_opt": play_opt,
        "play_bucket": torch.from_numpy(play_bucket_np),
        "sd_x": torch.from_numpy(sd_x_np),
        "sd_y": torch.from_numpy(sd_y_np),
        "sd_is_nt": torch.from_numpy(sd_is_nt_np),
        "board_ids": torch.from_numpy(out_bids_np),
    }


# --------------------------------------------------------------------------- #
# Training Loops
# --------------------------------------------------------------------------- #

def _train_bidder_lstm(
    model: BENBidderLSTM,
    data: Dict[str, torch.Tensor],
    device: torch.device,
    epochs: int,
    batch_size: int,
    lr: float,
    val_mask: torch.Tensor,
    label: str = "bidder",
) -> Dict[str, float]:
    tr_idx = torch.nonzero(~val_mask, as_tuple=False).squeeze(-1)
    va_idx = torch.nonzero(val_mask, as_tuple=False).squeeze(-1)
    if len(va_idx) == 0:
        va_idx = tr_idx

    tr_ds = TensorDataset(
        data["x"][tr_idx], data["seq_lens"][tr_idx], data["targets"][tr_idx], data["legal_mask"][tr_idx]
    )
    va_ds = TensorDataset(
        data["x"][va_idx], data["seq_lens"][va_idx], data["targets"][va_idx], data["legal_mask"][va_idx]
    )
    tr_ld = DataLoader(tr_ds, batch_size=batch_size, shuffle=True, drop_last=False)
    va_ld = DataLoader(va_ds, batch_size=batch_size, shuffle=False, drop_last=False)

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs))
    amp = device.type == "cuda"
    scaler = torch.cuda.amp.GradScaler(enabled=amp)

    best_loss = float("inf")
    best_state = None
    best_metrics: Dict[str, float] = {}
    for ep in range(1, epochs + 1):
        t0 = time.time()
        model.train()
        for bx, bl, by, bm in tr_ld:
            bx, bl, by, bm = bx.to(device), bl.to(device), by.to(device), bm.to(device)
            opt.zero_grad()
            with torch.amp.autocast(device_type="cuda", enabled=amp):
                logits_seq = model(bx)
                logits = logits_seq[torch.arange(bx.size(0), device=device), bl - 1]
                masked = logits.masked_fill(~bm, -1e4)
                loss = F.cross_entropy(masked, by)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
        sched.step()

        model.eval()
        v_loss, v_ok, v_n = 0.0, 0, 0
        with torch.no_grad():
            for bx, bl, by, bm in va_ld:
                bx, bl, by, bm = bx.to(device), bl.to(device), by.to(device), bm.to(device)
                logits_seq = model(bx)
                logits = logits_seq[torch.arange(bx.size(0), device=device), bl - 1]
                masked = logits.masked_fill(~bm, -1e9)
                v_loss += float(F.cross_entropy(masked, by, reduction="sum").item())
                v_ok += int((masked.argmax(dim=-1) == by).sum().item())
                v_n += int(bx.size(0))
        val_l = v_loss / max(1, v_n)
        val_acc = v_ok / max(1, v_n)
        mark = "*" if val_l < best_loss else " "
        if val_l < best_loss:
            best_loss = val_l
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_metrics = {"val_loss": val_l, "val_acc": val_acc}
        print(
            f"[{label}] ep {ep:2d}/{epochs} {mark} | val_loss={val_l:.4f} acc={100*val_acc:.2f}% ({time.time()-t0:.1f}s)",
            flush=True,
        )
    if best_state is not None:
        model.load_state_dict(best_state)
    return best_metrics


def _train_bid_info_lstm(
    model: BENBidInfoLSTM,
    data: Dict[str, torch.Tensor],
    device: torch.device,
    epochs: int,
    batch_size: int,
    lr: float,
    val_mask: torch.Tensor,
) -> Dict[str, float]:
    tr_idx = torch.nonzero(~val_mask, as_tuple=False).squeeze(-1)
    va_idx = torch.nonzero(val_mask, as_tuple=False).squeeze(-1)
    if len(va_idx) == 0:
        va_idx = tr_idx

    tr_ds = TensorDataset(data["x"][tr_idx], data["seq_lens"][tr_idx], data["bid_info"][tr_idx])
    va_ds = TensorDataset(data["x"][va_idx], data["seq_lens"][va_idx], data["bid_info"][va_idx])
    tr_ld = DataLoader(tr_ds, batch_size=batch_size, shuffle=True)
    va_ld = DataLoader(va_ds, batch_size=batch_size, shuffle=False)

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs))
    amp = device.type == "cuda"
    scaler = torch.cuda.amp.GradScaler(enabled=amp)

    best_loss = float("inf")
    best_state = None
    best_metrics: Dict[str, float] = {}
    for ep in range(1, epochs + 1):
        t0 = time.time()
        model.train()
        for bx, bl, by in tr_ld:
            bx, bl, by = bx.to(device), bl.to(device), by.to(device)
            opt.zero_grad()
            with torch.amp.autocast(device_type="cuda", enabled=amp):
                out = model(bx)
                pred = out[torch.arange(bx.size(0), device=device), bl - 1]
                loss = F.smooth_l1_loss(pred, by, beta=0.05)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
        sched.step()

        model.eval()
        v_loss, hcp_err, len_err, v_n = 0.0, 0.0, 0.0, 0
        with torch.no_grad():
            for bx, bl, by in va_ld:
                bx, bl, by = bx.to(device), bl.to(device), by.to(device)
                out = model(bx)
                pred = out[torch.arange(bx.size(0), device=device), bl - 1]
                v_loss += float(F.smooth_l1_loss(pred, by, beta=0.05, reduction="sum").item()) / BID_INFO_DIM
                # Hidden seats: LHO(1), PART(2), RHO(3) -> indices 5..19
                p_hid = pred[:, 5:].view(-1, 3, 5)
                y_hid = by[:, 5:].view(-1, 3, 5)
                hcp_err += float((p_hid[:, :, 0] - y_hid[:, :, 0]).abs().mean(dim=-1).sum().item()) * 40.0
                len_err += float((p_hid[:, :, 1:] - y_hid[:, :, 1:]).abs().mean(dim=(1, 2)).sum().item()) * 13.0
                v_n += int(bx.size(0))
        val_l = v_loss / max(1, v_n)
        hcp_mae = hcp_err / max(1, v_n)
        len_mae = len_err / max(1, v_n)
        mark = "*" if val_l < best_loss else " "
        if val_l < best_loss:
            best_loss = val_l
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_metrics = {"val_loss": val_l, "hcp_mae": hcp_mae, "len_mae": len_mae}
        print(
            f"[bid_info] ep {ep:2d}/{epochs} {mark} | val_loss={val_l:.5f} hcp_mae={hcp_mae:.2f} len_mae={len_mae:.2f} ({time.time()-t0:.1f}s)",
            flush=True,
        )
    if best_state is not None:
        model.load_state_dict(best_state)
    return best_metrics


def _train_play_mlp(
    model: BENPlayMLP,
    x: torch.Tensor,
    y: torch.Tensor,
    legal: torch.Tensor,
    opt_m: Optional[torch.Tensor],
    val_mask: torch.Tensor,
    device: torch.device,
    epochs: int,
    batch_size: int,
    lr: float,
    label: str,
) -> Dict[str, float]:
    tr_idx = torch.nonzero(~val_mask, as_tuple=False).squeeze(-1)
    va_idx = torch.nonzero(val_mask, as_tuple=False).squeeze(-1)
    if len(va_idx) == 0:
        va_idx = tr_idx
    has_opt = opt_m is not None
    tr_om = opt_m[tr_idx] if has_opt else F.one_hot(y[tr_idx], 52).bool()
    va_om = opt_m[va_idx] if has_opt else F.one_hot(y[va_idx], 52).bool()

    tr_ds = TensorDataset(x[tr_idx], y[tr_idx], legal[tr_idx], tr_om)
    va_ds = TensorDataset(x[va_idx], y[va_idx], legal[va_idx], va_om)
    tr_ld = DataLoader(tr_ds, batch_size=batch_size, shuffle=True)
    va_ld = DataLoader(va_ds, batch_size=batch_size, shuffle=False)

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs))
    amp = device.type == "cuda"
    scaler = torch.cuda.amp.GradScaler(enabled=amp)

    best_loss = float("inf")
    best_state = None
    best_metrics: Dict[str, float] = {}
    for ep in range(1, epochs + 1):
        t0 = time.time()
        model.train()
        for bx, by, bl, bom in tr_ld:
            bx, by, bl, bom = bx.to(device), by.to(device), bl.to(device), bom.to(device)
            opt.zero_grad()
            with torch.amp.autocast(device_type="cuda", enabled=amp):
                logits = model(bx).masked_fill(~bl, -1e4)
                # Soft multi-optimal DD cross-entropy
                valid_opt = bom & bl
                counts = valid_opt.sum(dim=-1, keepdim=True)
                soft = torch.where(
                    counts > 0,
                    valid_opt.float() / counts.clamp(min=1).float(),
                    F.one_hot(by, 52).float(),
                )
                log_p = F.log_softmax(logits, dim=-1)
                loss = -(soft * log_p).sum(dim=-1).mean()
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
        sched.step()

        model.eval()
        v_loss, v_top1, v_opt, v_n = 0.0, 0, 0, 0
        with torch.no_grad():
            for bx, by, bl, bom in va_ld:
                bx, by, bl, bom = bx.to(device), by.to(device), bl.to(device), bom.to(device)
                logits = model(bx).masked_fill(~bl, -1e9)
                valid_opt = bom & bl
                counts = valid_opt.sum(dim=-1, keepdim=True)
                soft = torch.where(
                    counts > 0,
                    valid_opt.float() / counts.clamp(min=1).float(),
                    F.one_hot(by, 52).float(),
                )
                log_p = F.log_softmax(logits, dim=-1)
                v_loss += float((-(soft * log_p).sum(dim=-1)).sum().item())
                pred = logits.argmax(dim=-1)
                v_top1 += int((pred == by).sum().item())
                v_opt += int(valid_opt[torch.arange(bx.size(0), device=device), pred].sum().item())
                v_n += int(bx.size(0))
        val_l = v_loss / max(1, v_n)
        acc = v_top1 / max(1, v_n)
        opt_acc = v_opt / max(1, v_n)
        mark = "*" if val_l < best_loss else " "
        if val_l < best_loss:
            best_loss = val_l
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_metrics = {"val_loss": val_l, "play_acc": acc, "play_opt_acc": opt_acc}
        print(
            f"[play:{label}] ep {ep:2d}/{epochs} {mark} | val_loss={val_l:.4f} acc={100*acc:.1f}% opt={100*opt_acc:.2f}% ({time.time()-t0:.1f}s)",
            flush=True,
        )
    if best_state is not None:
        model.load_state_dict(best_state)
    return best_metrics


def _train_mid_sd_mlp(
    model: BENMidSDMLP,
    x: torch.Tensor,
    y: torch.Tensor,
    val_mask: torch.Tensor,
    device: torch.device,
    epochs: int,
    batch_size: int,
    lr: float,
    label: str,
) -> Dict[str, float]:
    tr_idx = torch.nonzero(~val_mask, as_tuple=False).squeeze(-1)
    va_idx = torch.nonzero(val_mask, as_tuple=False).squeeze(-1)
    if len(va_idx) == 0:
        va_idx = tr_idx

    tr_ds = TensorDataset(x[tr_idx], y[tr_idx])
    va_ds = TensorDataset(x[va_idx], y[va_idx])
    tr_ld = DataLoader(tr_ds, batch_size=batch_size, shuffle=True)
    va_ld = DataLoader(va_ds, batch_size=batch_size, shuffle=False)

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs))
    amp = device.type == "cuda"
    scaler = torch.cuda.amp.GradScaler(enabled=amp)
    bins = torch.arange(14, dtype=torch.float32, device=device)

    best_loss = float("inf")
    best_state = None
    best_metrics: Dict[str, float] = {}
    for ep in range(1, epochs + 1):
        t0 = time.time()
        model.train()
        for bx, by in tr_ld:
            bx, by = bx.to(device), by.to(device)
            opt.zero_grad()
            with torch.amp.autocast(device_type="cuda", enabled=amp):
                logits = model(bx)
                loss = F.cross_entropy(logits, by)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
        sched.step()

        model.eval()
        v_loss, v_mae, v_exact, v_n = 0.0, 0.0, 0, 0
        with torch.no_grad():
            for bx, by in va_ld:
                bx, by = bx.to(device), by.to(device)
                logits = model(bx)
                v_loss += float(F.cross_entropy(logits, by, reduction="sum").item())
                probs = F.softmax(logits, dim=-1)
                exp_t = (probs * bins).sum(dim=-1)
                v_mae += float((exp_t - by.float()).abs().sum().item())
                v_exact += int((logits.argmax(dim=-1) == by).sum().item())
                v_n += int(bx.size(0))
        val_l = v_loss / max(1, v_n)
        mae = v_mae / max(1, v_n)
        exact = v_exact / max(1, v_n)
        mark = "*" if val_l < best_loss else " "
        if val_l < best_loss:
            best_loss = val_l
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_metrics = {"val_loss": val_l, "trick_mae": mae, "exact_acc": exact}
        print(
            f"[sd:{label}] ep {ep:2d}/{epochs} {mark} | val_loss={val_l:.4f} trk_mae={mae:.3f} exact={100*exact:.1f}% ({time.time()-t0:.1f}s)",
            flush=True,
        )
    if best_state is not None:
        model.load_state_dict(best_state)
    return best_metrics


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Train BEN-style split non-Transformer models")
    ap.add_argument("--stage1-data", required=True, help="Path to packed Stage-1 .pt dataset")
    ap.add_argument("--brill-data", default="", help="Optional Brill alerts .pt for bidder Stage-3 fine-tune")
    ap.add_argument("--out", required=True, help="Output bundled checkpoint (.pt)")
    ap.add_argument("--bid-epochs", type=int, default=15)
    ap.add_argument("--brill-epochs", type=int, default=8)
    ap.add_argument("--info-epochs", type=int, default=12)
    ap.add_argument("--play-epochs", type=int, default=12)
    ap.add_argument("--sd-epochs", type=int, default=12)
    ap.add_argument("--bid-batch-size", type=int, default=512)
    ap.add_argument("--mlp-batch-size", type=int, default=1024)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--brill-lr", type=float, default=1.5e-4)
    ap.add_argument("--max-bid", type=int, default=0)
    ap.add_argument("--max-play", type=int, default=0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--device", default="auto")
    args = ap.parse_args(argv)

    t_start = time.time()
    torch.manual_seed(args.seed)
    dev = best_device() if args.device == "auto" else torch.device(args.device)
    print(f"Training BEN split models on {dev}...", flush=True)

    packed = torch.load(args.stage1_data, map_location="cpu", weights_only=False)
    bid_data = extract_bid_tensors(packed, max_examples=args.max_bid)
    bid_val = board_split_mask(bid_data["board_ids"], val_frac=0.08, seed=args.seed)

    # 1. Component A: BENBidderLSTM (Stage 1 -> optional Stage 3 Brill)
    bidder = BENBidderLSTM().to(dev)
    m_bid_s1 = _train_bidder_lstm(
        bidder, bid_data, dev, epochs=args.bid_epochs,
        batch_size=args.bid_batch_size, lr=args.lr, val_mask=bid_val, label="bidder_s1",
    )
    m_bid_s3: Dict[str, float] = {}
    if args.brill_data and os.path.exists(args.brill_data) and args.brill_epochs > 0:
        brill_packed = torch.load(args.brill_data, map_location="cpu", weights_only=False)
        brill_bid = extract_bid_tensors(brill_packed, max_examples=0)
        brill_val = board_split_mask(brill_bid["board_ids"], val_frac=0.10, seed=args.seed)
        m_bid_s3 = _train_bidder_lstm(
            bidder, brill_bid, dev, epochs=args.brill_epochs,
            batch_size=256, lr=args.brill_lr, val_mask=brill_val, label="bidder_brill",
        )

    # 2. Component B: BENBidInfoLSTM
    bid_info = BENBidInfoLSTM().to(dev)
    m_info = _train_bid_info_lstm(
        bid_info, bid_data, dev, epochs=args.info_epochs,
        batch_size=args.bid_batch_size, lr=args.lr, val_mask=bid_val,
    )
    del bid_data

    # Extract play & mid-SD tensors using the freshly trained BENBidInfoLSTM
    ps = extract_play_and_sd_tensors(
        packed, bid_info_model=bid_info, device=dev, max_examples=args.max_play
    )
    del packed
    ps_val = board_split_mask(ps["board_ids"], val_frac=0.08, seed=args.seed)

    # 3. Component C: 4 Split Play MLPs
    play_models: Dict[str, BENPlayMLP] = {}
    play_metrics: Dict[str, Dict[str, float]] = {}
    bucket_names = ("decl_suit", "decl_nt", "def_suit", "def_nt")
    for b_idx, name in enumerate(bucket_names):
        sel = torch.nonzero(ps["play_bucket"] == b_idx, as_tuple=False).squeeze(-1)
        if len(sel) < 16:
            print(f"[play:{name}] skipped (n={len(sel)})", flush=True)
            continue
        m = BENPlayMLP().to(dev)
        play_metrics[name] = _train_play_mlp(
            m,
            ps["play_x"][sel],
            ps["play_y"][sel],
            ps["play_legal"][sel],
            ps["play_opt"][sel] if ps["play_opt"] is not None else None,
            ps_val[sel],
            dev,
            epochs=args.play_epochs,
            batch_size=args.mlp_batch_size,
            lr=args.lr,
            label=name,
        )
        play_models[name] = m

    # 4. Component D: 2 Mid-Game Single-Dummy MLPs
    sd_models: Dict[str, BENMidSDMLP] = {}
    sd_metrics: Dict[str, Dict[str, float]] = {}
    for is_nt_flag, name in ((False, "mid_suit"), (True, "mid_nt")):
        sel = torch.nonzero(ps["sd_is_nt"] == is_nt_flag, as_tuple=False).squeeze(-1)
        if len(sel) < 16:
            print(f"[sd:{name}] skipped (n={len(sel)})", flush=True)
            continue
        m = BENMidSDMLP().to(dev)
        sd_metrics[name] = _train_mid_sd_mlp(
            m,
            ps["sd_x"][sel],
            ps["sd_y"][sel],
            ps_val[sel],
            dev,
            epochs=args.sd_epochs,
            batch_size=args.mlp_batch_size,
            lr=args.lr * 0.5,
            label=name,
        )
        sd_models[name] = m

    elapsed = round(time.time() - t_start, 1)
    engine = BENSplitEngine(
        bidder=bidder,
        bid_info=bid_info,
        play_models=play_models,
        sd_models=sd_models,
        device="cpu",
        meta={
            "elapsed_sec": elapsed,
            "bidder_s1": m_bid_s1,
            "bidder_brill": m_bid_s3,
            "bid_info": m_info,
            "play": play_metrics,
            "sd": sd_metrics,
        },
    )
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    engine.save_checkpoint(args.out)
    print(f"Saved {args.out} in {elapsed:.1f}s | meta={engine.meta}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
