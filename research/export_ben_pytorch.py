#!/usr/bin/env python3
"""Export BEN TensorFlow/Keras models (`BEN-21GF`, `Lead-Suit`, `Lead-NT`, `SD`)
into pure-PyTorch `.pt` checkpoints and verify TensorFlow numerical parity.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile

import numpy as np
import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bid.epbot_adapter import BENPyTorchBidder, _discover_ben_root
from bid.single_dummy_nn import SingleDummyContractEvaluator


def _find_ben_tf_python(ben_root: str) -> str:
    for cand in (
        os.path.join(ben_root, ".venv311", "bin", "python"),
        os.path.join(ben_root, ".venv312", "bin", "python"),
        os.path.join(ben_root, ".venv", "bin", "python"),
    ):
        if os.path.isfile(cand):
            return cand
    raise FileNotFoundError(f"Could not find Python virtualenv inside {ben_root}")


def export_sd_and_lead(
    ben_root: str,
    out_pt: str,
) -> SingleDummyContractEvaluator:
    """Export `Lead-Suit`, `Lead-NT`, and `SD` from `../ben/models/TF2models`."""
    tf_py = _find_ben_tf_python(ben_root)
    tf_dir = os.path.join(ben_root, "models", "TF2models")
    ls_path = os.path.join(tf_dir, "Lead-Suit_2024-11-04-E200.keras")
    ln_path = os.path.join(tf_dir, "Lead-NT_2024-11-04-E200.keras")
    sd_path = os.path.join(tf_dir, "SD_2024-07-08-E20.keras")

    with tempfile.NamedTemporaryFile(suffix=".npz") as tmp:
        tf_script = (
            "import numpy as np, tensorflow as tf\n"
            f"ls = tf.keras.models.load_model({ls_path!r}, compile=False)\n"
            f"ln = tf.keras.models.load_model({ln_path!r}, compile=False)\n"
            f"sd = tf.keras.models.load_model({sd_path!r}, compile=False)\n"
            "out = {}\n"
            "for pfx, m in (('ls', ls), ('ln', ln), ('sd', sd)):\n"
            "    for i, w in enumerate(m.weights):\n"
            "        out[f'{pfx}_{i}'] = w.numpy()\n"
            "rng = np.random.default_rng(17)\n"
            "x_l = rng.uniform(0, 1, (8, 42)).astype(np.float16)\n"
            "b_l = rng.normal(0, 0.5, (8, 15)).astype(np.float16)\n"
            "x_s = rng.uniform(0, 1, (8, 165)).astype(np.float32)\n"
            "out['x_l'] = x_l.astype(np.float32)\n"
            "out['b_l'] = b_l.astype(np.float32)\n"
            "out['x_s'] = x_s\n"
            "out['tf_ls'] = ls([x_l, b_l], training=False).numpy()\n"
            "out['tf_ln'] = ln([x_l, b_l], training=False).numpy()\n"
            "out['tf_sd'] = sd(x_s, training=False).numpy()\n"
            f"np.savez({tmp.name!r}, **out)\n"
        )
        subprocess.run([tf_py, "-c", tf_script], check=True)
        d = np.load(tmp.name)

    model = SingleDummyContractEvaluator()
    sd = {}
    for pfx, attr in (("ls", "lead_suit"), ("ln", "lead_nt")):
        for fc_i in range(3):
            sd[f"{attr}.fc{fc_i}.weight"] = torch.from_numpy(d[f"{pfx}_{2*fc_i}"].T.copy()).float()
            sd[f"{attr}.fc{fc_i}.bias"] = torch.from_numpy(d[f"{pfx}_{2*fc_i+1}"].copy()).float()
        sd[f"{attr}.head.weight"] = torch.from_numpy(d[f"{pfx}_6"].T.copy()).float()
        sd[f"{attr}.head.bias"] = torch.from_numpy(d[f"{pfx}_7"].copy()).float()

    for fc_i in range(4):
        sd[f"sd_net.fc{fc_i}.weight"] = torch.from_numpy(d[f"sd_{2*fc_i}"].T.copy()).float()
        sd[f"sd_net.fc{fc_i}.bias"] = torch.from_numpy(d[f"sd_{2*fc_i+1}"].copy()).float()
    sd["sd_net.head.weight"] = torch.from_numpy(d["sd_8"].T.copy()).float()
    sd["sd_net.head.bias"] = torch.from_numpy(d["sd_9"].copy()).float()

    model.load_state_dict(sd, strict=True)
    model.eval()

    with torch.no_grad():
        xl = torch.from_numpy(d["x_l"]).float()
        bl = torch.from_numpy(d["b_l"]).float()
        xs = torch.from_numpy(d["x_s"]).float()
        pt_ls = model.lead_suit(xl, bl).numpy()
        pt_ln = model.lead_nt(xl, bl).numpy()
        pt_sd = model.sd_net(xs).numpy()

    for lbl, pt_arr, tf_arr in (
        ("Lead-Suit", pt_ls, d["tf_ls"]),
        ("Lead-NT", pt_ln, d["tf_ln"]),
        ("SD", pt_sd, d["tf_sd"]),
    ):
        err = float(np.max(np.abs(pt_arr - tf_arr)))
        arg_ok = int(np.sum(np.argmax(pt_arr, axis=-1) == np.argmax(tf_arr, axis=-1)))
        print(f"Parity [{lbl}]: max_abs_diff={err:.6e}, argmax={arg_ok}/{pt_arr.shape[0]}")
        if err >= 5e-3 or arg_ok != pt_arr.shape[0]:
            raise RuntimeError(f"Parity check failed for {lbl}: err={err}, argmax={arg_ok}")

    os.makedirs(os.path.dirname(os.path.abspath(out_pt)), exist_ok=True)
    torch.save(model.state_dict(), out_pt)
    print(f"Saved PyTorch SingleDummy + Lead checkpoint -> {out_pt}")
    return model


def export_bidder(ben_root: str, out_pt: str) -> BENPyTorchBidder:
    """Export `BEN-21GF-8730` LSTM bidder into `out_pt`."""
    tf_py = _find_ben_tf_python(ben_root)
    keras_path = os.path.join(ben_root, "models", "TF2models", "BEN-21GF-8730_2025-04-18-E30.keras")
    with tempfile.NamedTemporaryFile(suffix=".npz") as tmp:
        tf_script = (
            "import numpy as np, tensorflow as tf\n"
            f"m = tf.keras.models.load_model({keras_path!r}, compile=False)\n"
            "w = {f'w_{i}': arr.numpy() for i, arr in enumerate(m.weights)}\n"
            f"np.savez({tmp.name!r}, **w)\n"
        )
        subprocess.run([tf_py, "-c", tf_script], check=True)
        d = np.load(tmp.name)

    sd = {}
    for layer_i, base in enumerate((0, 7, 14)):
        sd[f"lstm{layer_i}.weight_ih_l0"] = torch.from_numpy(d[f"w_{base}"].T.copy()).float()
        sd[f"lstm{layer_i}.weight_hh_l0"] = torch.from_numpy(d[f"w_{base+1}"].T.copy()).float()
        sd[f"lstm{layer_i}.bias_ih_l0"] = torch.from_numpy(d[f"w_{base+2}"].copy()).float()
        sd[f"lstm{layer_i}.bias_hh_l0"] = torch.zeros_like(sd[f"lstm{layer_i}.bias_ih_l0"])
        sd[f"bn{layer_i}.weight"] = torch.from_numpy(d[f"w_{base+3}"].copy()).float()
        sd[f"bn{layer_i}.bias"] = torch.from_numpy(d[f"w_{base+4}"].copy()).float()
        sd[f"bn{layer_i}.running_mean"] = torch.from_numpy(d[f"w_{base+5}"].copy()).float()
        sd[f"bn{layer_i}.running_var"] = torch.from_numpy(d[f"w_{base+6}"].copy()).float()
    sd["head.weight"] = torch.from_numpy(d["w_21"].T.copy()).float()
    sd["head.bias"] = torch.from_numpy(d["w_22"].copy()).float()

    os.makedirs(os.path.dirname(os.path.abspath(out_pt)), exist_ok=True)
    torch.save(sd, out_pt)
    print(f"Saved PyTorch BEN-21GF bidder -> {out_pt}")
    return BENPyTorchBidder.from_checkpoint(out_pt)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ben-root", default=None)
    ap.add_argument("--out-sd", default=os.path.join(REPO_ROOT, "data", "ben_sd_lead.pt"))
    ap.add_argument("--out-bidder", default=os.path.join(REPO_ROOT, "data", "ben_21gf_bidder.pt"))
    ap.add_argument("--include-bidder", action="store_true")
    args = ap.parse_args()

    ben_root = args.ben_root or _discover_ben_root()
    if not ben_root:
        raise FileNotFoundError("Could not locate ../ben or $BEN_HOME")
    export_sd_and_lead(ben_root, args.out_sd)
    if args.include_bidder:
        export_bidder(ben_root, args.out_bidder)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
