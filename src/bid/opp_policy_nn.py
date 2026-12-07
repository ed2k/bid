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

# Feature columns added to `BridgeFeatures` after the released opponent-policy
# checkpoints were trained (they store `num_features=158` without a key list).
# Old checkpoints are mapped onto the current canonical layout by name so the
# wider feature vector keeps working; the extra columns are simply not fed to
# the pretrained first layer.
_POST_CHECKPOINT_FEATURES = frozenset({
    "club_is_longest",
    "diamond_is_longest",
    "heart_is_longest",
    "spade_is_longest",
    "rkcb_h_kc",
    "rkcb_s_kc",
})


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
        input_feature_keys: Optional[Sequence[str]] = None,
    ):
        super().__init__()
        self.num_features = int(num_features)
        self.hist_len = int(hist_len)
        self.num_styles = int(num_styles)
        self.input_feature_keys = (
            tuple(input_feature_keys) if input_feature_keys is not None else None
        )
        self._input_index: Optional[torch.Tensor] = None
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
        X = self._select_input_features(X)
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

    def _select_input_features(self, X: torch.Tensor) -> torch.Tensor:
        """Map the current canonical feature matrix onto the checkpoint layout."""
        if self.input_feature_keys is None or X.shape[-1] == self.num_features:
            return X
        if self._input_index is None or self._input_index.device != X.device:
            missing = [k for k in self.input_feature_keys if k not in ga.FEAT_TO_COL]
            if missing:
                raise KeyError(
                    f"checkpoint feature keys no longer exist: {missing}"
                )
            self._input_index = torch.tensor(
                [ga.FEAT_TO_COL[k] for k in self.input_feature_keys],
                dtype=torch.long,
                device=X.device,
            )
        return X.index_select(-1, self._input_index)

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
        feature_keys = meta.get("feature_keys")
        if feature_keys is None and model.num_features != ga.NUM_FEATURES:
            # Legacy checkpoint without a key list: derive the layout it was
            # trained on by removing the features added since.
            legacy = [k for k in ga.FEATURE_KEYS
                      if k not in _POST_CHECKPOINT_FEATURES]
            if len(legacy) == model.num_features:
                feature_keys = legacy
        if feature_keys is not None and tuple(feature_keys) != tuple(ga.FEATURE_KEYS):
            model.input_feature_keys = tuple(feature_keys)
        model.load_state_dict(sd, strict=True)
        model = model.to(device)
        model.eval()
        return model
