"""Phase-2 True Single-Dummy Playout Generator & Mid-Game SD Calibrator.

Generates realistic imperfect-information Single-Dummy playouts by playing out
real bid contracts from `bridge_llm_stage1_50k.pt` using `ben_split_v1.pt`'s
4 `BENPlayMLP` specialists (each seat sees ONLY its own hand + dummy + played
cards + `bid_info`, never the 4-hand DD layout), then fine-tunes `sd_mid_suit`
and `sd_mid_nt` on the **realized single-dummy tricks** -> `ben_split_v2_sd.pt`.

Example (local smoke test):
  .venv/bin/python research/train_ben_sd_phase2.py \\
    --init-ckpt data/ben_split_v1.pt \\
    --stage1-data data/stage1_replay_50k.pt \\
    --boards 128 --epochs 2 --device cpu --out /tmp/ben_split_v2_smoke.pt

Example (Kaggle T4 full Phase-2):
  python3 research/train_ben_sd_phase2.py \\
    --init-ckpt /kaggle/input/.../ben_split_v1.pt \\
    --stage1-data /kaggle/input/bridge-llm-datasets/bridge_llm_stage1_50k.pt \\
    --boards 25000 --epochs 10 --out /kaggle/working/ben_split_v2_sd.pt
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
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
    BENSplitEngine,
    _ID52_TO_BEN32,
    _SUIT_TO_BEN_IDX,
)
from bid.bridge_tokenizer import (  # noqa: E402
    TOKEN_TO_ID,
    call_to_action_id,
    call_to_token,
)
from bid.models import ALL_STANDARD_CALLS  # noqa: E402

# Fast integer lookup tables
_TOK_CONTRACT = TOKEN_TO_ID["<contract>"]
_TOK_VOIDS = TOKEN_TO_ID["<voids>"]
_TOK_HAND = TOKEN_TO_ID["<hand>"]
_TOK_DUMMY = TOKEN_TO_ID["<dummy>"]
_TOK_AUCTION = TOKEN_TO_ID["<auction>"]
_TOK_TRICKS = TOKEN_TO_ID["<tricks>"]
_TOK_TRICK = TOKEN_TO_ID["<trick>"]
_TOK_SEP = TOKEN_TO_ID["<sep>"]
_ME_TO_SEAT = {TOKEN_TO_ID[f"ME:{c}"]: i for i, c in enumerate(("N", "E", "S", "W"))}
_DLR_TO_SEAT = {TOKEN_TO_ID[f"DLR:{c}"]: i for i, c in enumerate(("N", "E", "S", "W"))}
_DECL_TO_SEAT = {TOKEN_TO_ID[f"DECL:{c}"]: i for i, c in enumerate(("N", "E", "S", "W"))}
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
_CALL_TOK_TO_ID: Dict[int, int] = {
    TOKEN_TO_ID[call_to_token(c)]: call_to_action_id(c) for c in ALL_STANDARD_CALLS
}
_STRAIN_CH = {"C": 0, "D": 1, "H": 2, "S": 3, "NT": 4}
_CONTRACT_TOK_TO_LS: Dict[int, Tuple[int, int]] = {}
for c in ALL_STANDARD_CALLS:
    s = call_to_token(c)
    if s and s[0].isdigit():
        _CONTRACT_TOK_TO_LS[TOKEN_TO_ID[s]] = (int(s[0]), _STRAIN_CH[s[1:]])


def best_device() -> torch.device:
    if torch.cuda.is_available():
        return torch.device("cuda")
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def extract_board_specs(
    packed: Dict[str, Any],
    max_boards: int,
) -> List[Dict[str, Any]]:
    """Extract unique `(hands_4x13_id52, dealer, declarer, level, strain, dbl, vul_ns, vul_ew, calls)`."""
    t0 = time.time()
    ft = packed["flat_tokens"].numpy()
    off = packed["offsets"].numpy()
    phases = packed["phases"].numpy()
    b_ids = packed["board_ids"].numpy()
    bt = packed["belief_targets"].numpy()

    specs: List[Dict[str, Any]] = []
    seen_boards = set()
    play_idxs = np.nonzero(phases == 1)[0]

    for idx in play_idxs:
        bid = int(b_ids[idx])
        if bid in seen_boards:
            continue
        seen_boards.add(bid)

        toks = ft[off[idx]:off[idx + 1]].tolist()
        me_val = 0
        dlr_val = 0
        decl_val = 0
        vul_ns, vul_ew = 0.0, 0.0
        level = 1
        strain_idx = 4
        dbl = 0.0
        calls: List[int] = []
        sec = 0
        for t in toks:
            if t == _TOK_CONTRACT:
                sec = 1
                continue
            elif t in (_TOK_VOIDS, _TOK_HAND, _TOK_DUMMY):
                sec = 3
                continue
            elif t == _TOK_AUCTION:
                sec = 2
                continue
            elif t in (_TOK_TRICKS, _TOK_TRICK, _TOK_SEP):
                break
            if sec == 0:
                if t in _ME_TO_SEAT:
                    me_val = _ME_TO_SEAT[t]
                elif t in _DLR_TO_SEAT:
                    dlr_val = _DLR_TO_SEAT[t]
                elif t in _DECL_TO_SEAT:
                    decl_val = _DECL_TO_SEAT[t]
                elif t in _VUL_TO_NSEW:
                    vul_ns, vul_ew = _VUL_TO_NSEW[t]
            elif sec == 1:
                if t in _CONTRACT_TOK_TO_LS:
                    level, strain_idx = _CONTRACT_TOK_TO_LS[t]
                elif t in _DBL_TO_VAL:
                    dbl = _DBL_TO_VAL[t]
            elif sec == 2:
                cid = _CALL_TOK_TO_ID.get(t)
                if cid is not None:
                    calls.append(cid)

        # Reconstruct absolute 4 hands (`seat 0..3 -> 52-bit bool mask`) from bt relative to me_val
        hands_mask = np.zeros((4, 52), dtype=np.bool_)
        bt_row = bt[idx]
        for c52 in range(52):
            rel = int(bt_row[c52])
            if 0 <= rel < 4:
                abs_seat = (me_val + rel) % 4
                hands_mask[abs_seat, c52] = True

        specs.append({
            "board_id": bid,
            "hands_mask": hands_mask,
            "dealer": dlr_val,
            "declarer": decl_val,
            "level": level,
            "strain": strain_idx,
            "dbl": dbl,
            "vul_ns": vul_ns,
            "vul_ew": vul_ew,
            "calls": calls,
        })
        if len(specs) >= max_boards:
            break

    print(f"[extract_board_specs] extracted {len(specs)} boards in {time.time() - t0:.1f}s", flush=True)
    return specs


@torch.no_grad()
def run_batched_sd_playouts(
    engine: BENSplitEngine,
    specs: Sequence[Dict[str, Any]],
    device: torch.device,
    batch_boards: int = 512,
    sample_stride: int = 2,
    temperature: float = 0.0,
    seed: int = 42,
) -> Dict[str, torch.Tensor]:
    """Play out all boards using single-dummy `BENPlayMLP` specialists and record `(sd_x, realized_tricks)`."""
    t0 = time.time()
    rng = torch.Generator(device="cpu").manual_seed(seed)
    n_total = len(specs)
    # Precompute card -> suit (0..3) and rank (0..12)
    c_suit = np.array([c // 13 for c in range(52)], dtype=np.int64)
    c_rank = np.array([c % 13 for c in range(52)], dtype=np.int64)
    c_ben32 = np.array(_ID52_TO_BEN32, dtype=np.int64)
    suit_ben = np.array([_SUIT_TO_BEN_IDX[s] for s in range(4)], dtype=np.int64)

    all_sd_x: List[np.ndarray] = []
    all_sd_y: List[np.ndarray] = []
    all_sd_nt: List[np.ndarray] = []
    all_bids: List[np.ndarray] = []

    for b_start in range(0, n_total, batch_boards):
        chunk = specs[b_start:b_start + batch_boards]
        B = len(chunk)

        # State arrays for B boards in parallel
        rem = np.stack([sp["hands_mask"].copy() for sp in chunk], axis=0)  # [B, 4, 52]
        played32 = np.zeros((B, 4, 32), dtype=np.float32)
        voids = np.zeros((B, 4, 4), dtype=np.float32)  # [B, abs_seat, ben_suit]
        decl = np.array([sp["declarer"] for sp in chunk], dtype=np.int64)
        dummy = (decl + 2) % 4
        strain = np.array([sp["strain"] for sp in chunk], dtype=np.int64)
        level = np.array([sp["level"] for sp in chunk], dtype=np.float32)
        dbl = np.array([sp["dbl"] for sp in chunk], dtype=np.float32)
        vul_ns = np.array([sp["vul_ns"] for sp in chunk], dtype=np.float32)
        vul_ew = np.array([sp["vul_ew"] for sp in chunk], dtype=np.float32)
        board_ids = np.array([sp["board_id"] for sp in chunk], dtype=np.int64)

        # Precompute bid_info [B, 4, 20] using BENBidInfoLSTM once per board!
        bid_info_all = np.zeros((B, 4, BID_INFO_DIM), dtype=np.float32)
        if engine.bid_info is not None:
            max_st = 24
            ax = np.zeros((B * 4, max_st, BID_STEP_DIM), dtype=np.float32)
            al = np.ones(B * 4, dtype=np.int64)
            for i, sp in enumerate(chunk):
                dlr_v = sp["dealer"]
                calls = sp["calls"]
                n_c = min(len(calls), max_st - 1)
                steps = n_c + 1
                for s_v in range(4):
                    row = i * 4 + s_v
                    al[row] = steps
                    # Initial 32-card hand of seat s_v
                    cids = np.nonzero(rem[i, s_v])[0]
                    for cid in cids:
                        ax[row, :steps, c_ben32[cid]] += 1.0
                    vw, vt = (sp["vul_ns"], sp["vul_ew"]) if s_v in (0, 2) else (sp["vul_ew"], sp["vul_ns"])
                    ax[row, :steps, 32] = vw
                    ax[row, :steps, 33] = vt
                    for t_i in range(steps):
                        rel = ((dlr_v + t_i) - s_v) % 4
                        ax[row, t_i, 34 + rel] = 1.0
                        prev_c = 38 if t_i == 0 else calls[t_i - 1]
                        ax[row, t_i, 38 + prev_c] = 1.0
                        if rel == 0:
                            ax[row, t_i, 77] = 1.0
            bx = torch.from_numpy(ax).to(device)
            bl = torch.from_numpy(al - 1).to(device)
            out = engine.bid_info(bx)
            pred = out[torch.arange(B * 4, device=device), bl].float().cpu().numpy()
            bid_info_all = pred.reshape(B, 4, BID_INFO_DIM)

        # Play 52 plies
        to_play = (decl + 1) % 4  # LHO leads trick 0
        trick_lead = to_play.copy()
        trick_cards = np.full((B, 4), -1, dtype=np.int64)
        trick_pos = 0
        decl_trks = np.zeros(B, dtype=np.int64)
        def_trks = np.zeros(B, dtype=np.int64)

        rec_sd_x: List[np.ndarray] = []

        for ply in range(52):
            # Record mid-game SD feature snapshot every `sample_stride` plies (ply 2..46)
            if 2 <= ply <= 46 and (ply % sample_stride == 0):
                sd_snap = np.zeros((B, SD_MID_DIM), dtype=np.float32)
                for i in range(B):
                    dv = decl[i]
                    for rel_d in range(4):
                        abs_s = (dv + rel_d) % 4
                        cids = np.nonzero(rem[i, abs_s])[0]
                        base = rel_d * 32
                        for cid in cids:
                            sd_snap[i, base + c_ben32[cid]] += 1.0
                    for ci in range(trick_pos):
                        sd_snap[i, 128 + ci * 32 + c_ben32[trick_cards[i, ci]]] = 1.0
                    sd_snap[i, 224 + ((trick_lead[i] - dv) % 4)] = 1.0
                    sd_snap[i, 228 + ((to_play[i] - dv) % 4)] = 1.0
                    sd_snap[i, 232 + strain[i]] = 1.0
                    sd_snap[i, 237] = decl_trks[i] / 13.0
                    sd_snap[i, 238] = def_trks[i] / 13.0
                    sd_snap[i, 239] = level[i] / 7.0
                    sd_snap[i, 240] = dbl[i] / 2.0
                    sd_snap[i, 241] = ply / 52.0
                rec_sd_x.append(sd_snap)

            # Determine legal moves for each board i at `to_play[i]`
            legal = np.zeros((B, 52), dtype=np.bool_)
            forced = np.full(B, -1, dtype=np.int64)
            buckets = np.zeros(B, dtype=np.int64)  # 0=decl_suit, 1=decl_nt, 2=def_suit, 3=def_nt
            need_nn: List[int] = []

            for i in range(B):
                s = to_play[i]
                hand_m = rem[i, s]
                if trick_pos > 0:
                    lead_s = c_suit[trick_cards[i, 0]]
                    suit_m = hand_m[lead_s * 13:(lead_s + 1) * 13]
                    if suit_m.any():
                        legal[i, lead_s * 13:(lead_s + 1) * 13] = suit_m
                    else:
                        legal[i] = hand_m
                else:
                    legal[i] = hand_m

                leg_ids = np.nonzero(legal[i])[0]
                if len(leg_ids) == 1:
                    forced[i] = leg_ids[0]
                else:
                    is_d = (s == decl[i]) or (s == dummy[i])
                    is_n = strain[i] == 4
                    buckets[i] = (0 if is_d else 2) + (1 if is_n else 0)
                    need_nn.append(i)

            chosen = forced.copy()
            if need_nn:
                # Build PLAY_STATE_DIM features for boards needing NN
                nn_x = np.zeros((len(need_nn), PLAY_STATE_DIM), dtype=np.float32)
                for r, i in enumerate(need_nn):
                    s = to_play[i]
                    dv = decl[i]
                    dm = dummy[i]
                    nn_x[r, :52] = rem[i, s]
                    # Visible other hand: declarer when dummy plays; dummy if ply>0 or to_play==declarer
                    vis_s = dv if s == dm else (dm if (ply > 0 or s == dv) else -1)
                    if vis_s >= 0 and vis_s != s:
                        nn_x[r, 52:104] = rem[i, vis_s]
                    for rel in range(4):
                        abs_s = (s + rel) % 4
                        nn_x[r, 104 + rel * 32:104 + (rel + 1) * 32] = played32[i, abs_s]
                    for ci in range(trick_pos):
                        nn_x[r, 232 + ci * 32 + c_ben32[trick_cards[i, ci]]] = 1.0
                    nn_x[r, 328 + ((trick_lead[i] - s) % 4)] = 1.0
                    nn_x[r, 332 + strain[i]] = 1.0
                    role_idx = 0 if s == dv else (1 if s == dm else 2)
                    nn_x[r, 337 + role_idx] = 1.0
                    for rel in (1, 2, 3):
                        abs_s = (s + rel) % 4
                        nn_x[r, 340 + (rel - 1) * 4:340 + rel * 4] = voids[i, abs_s]
                    vw, vt = (vul_ns[i], vul_ew[i]) if s in (0, 2) else (vul_ew[i], vul_ns[i])
                    nn_x[r, 352] = decl_trks[i] / 13.0
                    nn_x[r, 353] = def_trks[i] / 13.0
                    nn_x[r, 354] = level[i] / 7.0
                    nn_x[r, 355] = dbl[i] / 2.0
                    nn_x[r, 356] = vw
                    nn_x[r, 357] = vt
                    nn_x[r, 358] = max(0, 13 - (ply // 4)) / 13.0
                    nn_x[r, 359] = 1.0 if ply == 0 else 0.0
                    nn_x[r, 360:380] = bid_info_all[i, s]

                bucket_keys = ("decl_suit", "decl_nt", "def_suit", "def_nt")
                nn_arr = np.array(need_nn, dtype=np.int64)
                nn_b = buckets[nn_arr]
                for b_idx, b_key in enumerate(bucket_keys):
                    loc = np.nonzero(nn_b == b_idx)[0]
                    if len(loc) == 0:
                        continue
                    pm = engine.play_models[b_key]
                    bx = torch.from_numpy(nn_x[loc]).to(device)
                    bm = torch.from_numpy(legal[nn_arr[loc]])
                    logits = pm(bx).float().cpu().masked_fill(~bm, -1e9)
                    if temperature > 0.0:
                        probs = F.softmax(logits / temperature, dim=-1)
                        picks = torch.multinomial(probs, 1, generator=rng).squeeze(-1).numpy()
                    else:
                        picks = logits.argmax(dim=-1).numpy()
                    chosen[nn_arr[loc]] = picks

            # Apply chosen cards & track voids / tricks
            for i in range(B):
                s = to_play[i]
                cid = int(chosen[i])
                rem[i, s, cid] = False
                played32[i, s, c_ben32[cid]] += 1.0
                if trick_pos > 0:
                    lead_s = c_suit[trick_cards[i, 0]]
                    if c_suit[cid] != lead_s:
                        voids[i, s, suit_ben[lead_s]] = 1.0
                trick_cards[i, trick_pos] = cid

            trick_pos += 1
            if trick_pos < 4:
                to_play = (to_play + 1) % 4
            else:
                # Resolve trick winner
                for i in range(B):
                    tr_s = strain[i]  # 0=C,1=D,2=H,3=S,4=NT
                    lead_s = c_suit[trick_cards[i, 0]]
                    best_k = 0
                    best_is_tr = (tr_s < 4 and lead_s == tr_s)
                    best_rk = c_rank[trick_cards[i, 0]]
                    for k in range(1, 4):
                        cs = c_suit[trick_cards[i, k]]
                        cr = c_rank[trick_cards[i, k]]
                        is_tr = (tr_s < 4 and cs == tr_s)
                        if is_tr and not best_is_tr:
                            best_k, best_is_tr, best_rk = k, True, cr
                        elif is_tr == best_is_tr:
                            if is_tr or cs == lead_s:
                                if cr > best_rk:
                                    best_k, best_rk = k, cr
                    win_seat = (trick_lead[i] + best_k) % 4
                    if win_seat == decl[i] or win_seat == dummy[i]:
                        decl_trks[i] += 1
                    else:
                        def_trks[i] += 1
                    to_play[i] = win_seat
                    trick_lead[i] = win_seat
                trick_pos = 0

        # Attach realized single-dummy tricks to all recorded mid-game snapshots
        if rec_sd_x:
            n_snaps = len(rec_sd_x)
            all_sd_x.append(np.concatenate(rec_sd_x, axis=0))
            all_sd_y.append(np.tile(decl_trks, n_snaps))
            all_sd_nt.append(np.tile(strain == 4, n_snaps))
            all_bids.append(np.tile(board_ids, n_snaps))

        if (b_start // batch_boards + 1) % 10 == 0 or (b_start + B) >= n_total:
            print(
                f"[playout] {b_start + B}/{n_total} boards | {time.time() - t0:.1f}s",
                flush=True,
            )

    sd_x = torch.from_numpy(np.concatenate(all_sd_x, axis=0))
    sd_y = torch.from_numpy(np.concatenate(all_sd_y, axis=0))
    sd_is_nt = torch.from_numpy(np.concatenate(all_sd_nt, axis=0))
    bids_t = torch.from_numpy(np.concatenate(all_bids, axis=0))
    print(f"[playout] total SD states={len(sd_y)} in {time.time() - t0:.1f}s", flush=True)
    return {"sd_x": sd_x, "sd_y": sd_y, "sd_is_nt": sd_is_nt, "board_ids": bids_t}


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Phase-2 true Single-Dummy playouts & Mid-SD calibration")
    ap.add_argument("--init-ckpt", required=True, help="Path to ben_split_v1.pt")
    ap.add_argument("--stage1-data", required=True, help="Path to bridge_llm_stage1_50k.pt")
    ap.add_argument("--out", required=True, help="Output calibrated checkpoint (ben_split_v2_sd.pt)")
    ap.add_argument("--boards", type=int, default=25000)
    ap.add_argument("--batch-boards", type=int, default=512)
    ap.add_argument("--sample-stride", type=int, default=2)
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--epochs", type=int, default=10)
    ap.add_argument("--batch-size", type=int, default=1024)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--device", default="auto")
    args = ap.parse_args(argv)

    t_start = time.time()
    torch.manual_seed(args.seed)
    dev = best_device() if args.device == "auto" else torch.device(args.device)
    print(f"Phase-2 Single-Dummy calibration on {dev}...", flush=True)

    engine = BENSplitEngine.from_checkpoint(args.init_ckpt, device=dev)
    packed = torch.load(args.stage1_data, map_location="cpu", weights_only=False)
    specs = extract_board_specs(packed, max_boards=args.boards)
    del packed

    sd_data = run_batched_sd_playouts(
        engine=engine,
        specs=specs,
        device=dev,
        batch_boards=args.batch_boards,
        sample_stride=args.sample_stride,
        temperature=args.temperature,
        seed=args.seed,
    )
    del specs

    # Fine-tune mid_suit and mid_nt on realized Single-Dummy tricks
    from train_ben_split import _train_mid_sd_mlp, board_split_mask  # noqa: E402

    val_mask = board_split_mask(sd_data["board_ids"], val_frac=0.08, seed=args.seed)
    sd_metrics: Dict[str, Dict[str, float]] = {}
    for is_nt_flag, name in ((False, "mid_suit"), (True, "mid_nt")):
        sel = torch.nonzero(sd_data["sd_is_nt"] == is_nt_flag, as_tuple=False).squeeze(-1)
        if len(sel) < 16 or name not in engine.sd_models:
            continue
        m = engine.sd_models[name].to(dev)
        sd_metrics[name] = _train_mid_sd_mlp(
            m,
            sd_data["sd_x"][sel],
            sd_data["sd_y"][sel],
            val_mask[sel],
            dev,
            epochs=args.epochs,
            batch_size=args.batch_size,
            lr=args.lr,
            label=f"{name}_sd_cal",
        )
        engine.sd_models[name] = m

    elapsed = round(time.time() - t_start, 1)
    engine.save_checkpoint(
        args.out,
        extra={
            "phase2_elapsed_sec": elapsed,
            "phase2_boards": args.boards,
            "phase2_states": int(len(sd_data["sd_y"])),
            "sd_calibrated": sd_metrics,
        },
    )
    print(f"Saved {args.out} in {elapsed:.1f}s | sd_calibrated={sd_metrics}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
