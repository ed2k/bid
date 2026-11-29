"""Batched PyTorch Opponent Policy Prior (`OpponentPolicyNet`).

Learns opponent call distributions `P(call | features_158, recent_8_calls, style_id)`
across `style_id in {0: Brill, 1: BEN-21GF}` for improved Bayesian world-weighting
and optional opponent continuation rollouts inside `BayesianSingleDummyBidder`.
"""
from __future__ import annotations

import os
from typing import Optional, Sequence, Tuple, Union

import torch
import torch.nn as nn
import torch.nn.functional as F

from bid import tensor_arena as ga
from bid.models import MAX_AUCTION_CALLS

PAD_CALL_ID: int = 38


def extract_recent_calls(
    env: ga.BatchedAuctionEnv,
    hist_len: int = 8,
) -> torch.Tensor:
    """Vectorized extraction of the last `hist_len` call indices `(B, hist_len)`.

    Positions before auction start are filled with `PAD_CALL_ID` (`38`).
    """
    dev = env.device
    B = env.B
    offs = torch.arange(-hist_len, 0, dtype=torch.long, device=dev)  # (-hist_len..-1)
    pos = env.history_len[:, None] + offs[None, :]  # (B, hist_len)
    valid = (pos >= 0) & (pos < MAX_AUCTION_CALLS)
    gathered = env.history_calls.gather(1, pos.clamp(0, MAX_AUCTION_CALLS - 1))
    valid = valid & (gathered >= 0) & (gathered < PAD_CALL_ID)
    out = torch.where(
        valid,
        gathered,
        torch.full((B, hist_len), PAD_CALL_ID, dtype=torch.long, device=dev),
    )
    return out


def extract_recent_calls_from_indices(
    call_indices: Sequence[int],
    hist_len: int = 8,
    device: Union[str, torch.device] = "cpu",
) -> torch.Tensor:
    """Scalar-list helper returning `(1, hist_len)` recent call indices padded with `38`."""
    tail = [int(c) if 0 <= int(c) < PAD_CALL_ID else PAD_CALL_ID for c in call_indices[-hist_len:]]
    padded = [PAD_CALL_ID] * (hist_len - len(tail)) + tail
    return torch.tensor(padded, dtype=torch.long, device=device).unsqueeze(0)


class OpponentPolicyNet(nn.Module):
    """Lightweight neural opponent prior over 38 standard bridge calls."""

    def __init__(
        self,
        num_features: int = ga.NUM_FEATURES,
        hist_len: int = 8,
        num_styles: int = 2,
        hidden_dim: int = 256,
    ):
        super().__init__()
        self.num_features = int(num_features)
        self.hist_len = int(hist_len)
        self.num_styles = int(num_styles)
        self.feat_norm = nn.LayerNorm(self.num_features)
        self.call_emb = nn.Embedding(PAD_CALL_ID + 1, 16)
        self.style_emb = nn.Embedding(self.num_styles, 8)
        in_dim = self.num_features + self.hist_len * 16 + 8
        self.net = nn.Sequential(
            nn.Linear(in_dim, hidden_dim),
            nn.SiLU(),
            nn.LayerNorm(hidden_dim),
            nn.Linear(hidden_dim, hidden_dim),
            nn.SiLU(),
            nn.Linear(hidden_dim, 38),
        )

    def forward_logits(
        self,
        X: torch.Tensor,
        recent_calls: torch.Tensor,
        style_id: Union[int, torch.Tensor] = 0,
    ) -> torch.Tensor:
        """Compute raw `(B, 38)` logits for `(X, recent_calls, style_id)`."""
        B = X.shape[0]
        x_n = self.feat_norm(X.to(torch.float32))
        c_e = self.call_emb(recent_calls.clamp(0, PAD_CALL_ID)).reshape(B, -1)
        if isinstance(style_id, int):
            st_t = torch.full((B,), style_id, dtype=torch.long, device=X.device)
        else:
            st_t = style_id.to(dtype=torch.long, device=X.device).reshape(-1)
            if st_t.shape[0] == 1 and B > 1:
                st_t = st_t.expand(B)
        s_e = self.style_emb(st_t.clamp(0, self.num_styles - 1))
        h = torch.cat([x_n, c_e, s_e], dim=-1)
        return self.net(h)

    @torch.no_grad()
    def predict_probs(
        self,
        X: torch.Tensor,
        legal_mask: torch.Tensor,
        recent_calls: torch.Tensor,
        style_id: Union[int, torch.Tensor] = 0,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """Return `(probs: (B, 38), argmax_calls: (B,))` masked strictly to legal calls."""
        logits = self.forward_logits(X, recent_calls, style_id=style_id)
        masked = logits.masked_fill(~legal_mask, -1e9)
        probs = F.softmax(masked, dim=-1)
        best_c = masked.argmax(dim=-1)
        return probs, best_c

    @classmethod
    def from_checkpoint(
        cls,
        pt_path: str,
        device: Union[str, torch.device] = "cpu",
    ) -> "OpponentPolicyNet":
        try:
            ckpt = torch.load(pt_path, map_location="cpu", weights_only=True)
        except TypeError:
            ckpt = torch.load(pt_path, map_location="cpu")
        if isinstance(ckpt, dict) and "state_dict" in ckpt:
            meta = ckpt
            sd = ckpt["state_dict"]
        else:
            meta = {}
            sd = ckpt
        model = cls(
            num_features=int(meta.get("num_features", ga.NUM_FEATURES)),
            hist_len=int(meta.get("hist_len", 8)),
            num_styles=int(meta.get("num_styles", 2)),
            hidden_dim=int(meta.get("hidden_dim", 256)),
        )
        model.load_state_dict(sd, strict=True)
        model = model.to(device)
        model.eval()
        return model
