"""Unified Multi-Head Bridge Transformer (Method 2 Backbone).

Supports configurable capacity presets via ``BridgeLLMConfig.from_preset``:
  - ``tiny``   (~2M):   4 layers x 192,  6 heads  (unit tests & tiny sanity checks)
  - ``small``  (~8M):   6 layers x 320,  8 heads  (fast local MPS iteration)
  - ``medium`` (~15M):  8 layers x 384,  8 heads  (recommended full-game starter)
  - ``large``  (~60M): 12 layers x 640, 10 heads  (Colab L4/A100 scale-up target)

Architecture uses RMSNorm, real-valued RoPE (MPS-safe, no complex ops),
SwiGLU MLP, and fused causal ``F.scaled_dot_product_attention``.

Multi-head outputs from the final valid token state:
  - ``policy_logits``:      ``[B, 90]``     (38 calls + 52 cards, masked at inference/loss)
  - ``belief_logits``:      ``[B, 52, 4]``  (relative seat 0=me, 1=LHO, 2=partner, 3=RHO)
  - ``value_trick_logits``: ``[B, 14]``     (declarer trick distribution 0..13)
  - ``value_imp``:          ``[B]``         (expected duplicate IMP value)
  - optional ``lm_logits``: ``[B, T, V]``   (weight-tied CoT / alert token prediction)
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

from bid.bridge_tokenizer import NUM_ACTIONS, PAD_ID, VOCAB_SIZE


HONOR_RANK_START = 8  # card_to_id52 % 13 in 8..12 corresponds to T, J, Q, K, A
BELIEF_WEIGHTING_MODES = ("uniform", "honor", "hcp")


def honor_card_mask(device: Optional[torch.device | str] = None) -> torch.Tensor:
    """Boolean mask ``[52]`` that is True for ``AKQJT`` honor cards."""
    return (torch.arange(52, device=device) % 13) >= HONOR_RANK_START


def belief_card_weights(
    mode: str = "hcp",
    device: Optional[torch.device | str] = None,
    dtype: torch.dtype = torch.float32,
) -> torch.Tensor:
    """Return ``[52]`` per-card loss/metric weights aligned with ``card_to_id52``.

    Modes:
      - ``"uniform"``: equal ``1.0`` across all 52 cards
      - ``"honor"``:   ``1.0`` for ``2..9``, ``3.0`` for ``AKQJT``
      - ``"hcp"``:     ``0.5`` for ``2..9``, ``1.5/2.0/2.5/3.5/4.0`` for ``T/J/Q/K/A``
    """
    key = mode.lower().strip()
    if key == "uniform":
        per_rank = [1.0] * 13
    elif key == "honor":
        per_rank = [1.0] * 8 + [3.0] * 5
    elif key == "hcp":
        per_rank = [0.5] * 8 + [1.5, 2.0, 2.5, 3.5, 4.0]
    else:
        raise ValueError(
            f"Unknown belief weighting mode {mode!r}; choose from {BELIEF_WEIGHTING_MODES}"
        )
    return torch.tensor(per_rank, device=device, dtype=dtype).repeat(4)


def belief_cross_entropy(
    belief_logits: torch.Tensor,
    belief_targets: torch.Tensor,
    belief_mask: Optional[torch.Tensor] = None,
    card_weights: Optional[torch.Tensor] = None,
) -> torch.Tensor:
    """Weighted cross-entropy over ``[B, 52, 4]`` card-location belief logits."""
    per_card = F.cross_entropy(
        belief_logits.view(-1, 4),
        belief_targets.to(belief_logits.device).view(-1),
        reduction="none",
    ).view(-1, 52)
    if card_weights is None:
        w = torch.ones_like(per_card)
    else:
        w = card_weights.to(device=per_card.device, dtype=per_card.dtype).unsqueeze(0).expand_as(per_card)
    if belief_mask is not None:
        w = w * belief_mask.to(device=per_card.device, dtype=per_card.dtype)
    return (per_card * w).sum() / w.sum().clamp_min(1.0)


def policy_cross_entropy(
    masked_logits: torch.Tensor,
    action_targets: torch.Tensor,
    legal_mask: torch.Tensor,
    optimal_action_mask: Optional[torch.Tensor] = None,
) -> torch.Tensor:
    """Cross-entropy over legal action logits, supporting soft multi-optimal targets."""
    tgt = action_targets.to(masked_logits.device)
    if optimal_action_mask is None:
        return F.cross_entropy(masked_logits, tgt)
    opt = (optimal_action_mask.to(masked_logits.device) & legal_mask.to(masked_logits.device)).float()
    empty = opt.sum(dim=-1, keepdim=True) <= 0.0
    if empty.any():
        one_hot = F.one_hot(tgt, num_classes=masked_logits.size(-1)).float()
        opt = torch.where(empty, one_hot, opt)
    target_dist = opt / opt.sum(dim=-1, keepdim=True)
    log_probs = F.log_softmax(masked_logits, dim=-1)
    terms = torch.where(target_dist > 0.0, target_dist * log_probs, torch.zeros_like(log_probs))
    return -terms.sum(dim=-1).mean()


def vicreg_demand_loss(z: torch.Tensor) -> torch.Tensor:
    """Zero-mean + variance + off-diagonal covariance demand regularizer D(Z) in float32."""
    zf = z.float()
    bsz, dim = zf.shape
    if bsz < 2:
        return zf.new_zeros(())
    mu = zf.mean(dim=0, keepdim=True)
    l_mean = mu.pow(2).mean()
    zc = zf - mu
    std = torch.sqrt(zc.var(dim=0, unbiased=False) + 1e-4)
    l_var = F.relu(1.0 - std).mean()
    cov = (zc.T @ zc) / float(max(1, bsz - 1))
    off_diag = cov - torch.diag(torch.diag(cov))
    l_cov = off_diag.pow(2).sum() / float(max(1, dim))
    return l_mean + l_var + 0.04 * l_cov


def _excitation_score(x: torch.Tensor) -> torch.Tensor:
    """Measure sample-dependent variance energy and normalized effective rank in (0, 1]."""
    xf = x.float()
    bsz, dim = xf.shape
    if bsz < 2:
        return xf.new_ones(())
    xc = xf - xf.mean(dim=0, keepdim=True)
    energy_ratio = xc.pow(2).sum() / (xf.pow(2).sum() + 1e-6)
    gram = xc @ xc.T
    tr1 = gram.diagonal().sum()
    tr2 = gram.pow(2).sum()
    erank = (tr1.pow(2) / (tr2 + 1e-6)) / float(max(1, min(bsz, dim)))
    return torch.sqrt((energy_ratio * erank).clamp(max=1.0) + 1e-6)


def _transmission_score(h: torch.Tensor, z_det: torch.Tensor, max_rows: int = 64) -> torch.Tensor:
    """Scale-invariant dual ridge-CCA transmission score k_tr(H, sg(Z)) in (0, 1]."""
    if h.size(0) > max_rows:
        hf = h[:max_rows].float()
        zf = z_det[:max_rows].detach().float()
    else:
        hf = h.float()
        zf = z_det.detach().float()
    bsz, _ = hf.shape
    if bsz < 2:
        return hf.new_ones(())
    hc = hf - hf.mean(dim=0, keepdim=True)
    zc = zf - zf.mean(dim=0, keepdim=True)
    raw_gram = hc @ hc.T
    scale = raw_gram.diagonal().mean() + 1e-8
    gram = raw_gram / scale
    eye = torch.eye(bsz, device=hf.device, dtype=torch.float32)
    alpha = torch.linalg.solve(gram + 0.05 * eye, zc)
    z_hat = gram @ alpha
    # Explained variance ratio of ridge projection; always in (0, 1] with smooth gradients
    res_ratio = (zc - z_hat).pow(2).sum() / (zc.pow(2).sum() + 1e-6)
    return F.softplus(1.0 - res_ratio, beta=10.0).clamp(max=1.0) + 1e-6


def sadl_loss(
    h: torch.Tensor,
    z: torch.Tensor,
    demand_loss: torch.Tensor,
    eps: float = 1e-4,
) -> Tuple[torch.Tensor, Dict[str, float]]:
    """One-sided Supply And Demand Loss S(H, sg(Z)) from arXiv:2611.21596.

    Penalizes encoder H only when supply k = min(k_exc, k_tr) falls short of
    detached endpoint demand q = sqrt(q_reg * q_exc).
    """
    if h.size(0) < 2:
        zero = h.float().new_zeros(())
        return zero, {"sadl_q": 1.0, "sadl_k": 1.0, "sadl_k_exc": 1.0, "sadl_k_tr": 1.0}
    z_det = z.detach().float()
    q_reg = torch.exp(-demand_loss.detach().float().clamp(min=0.0, max=10.0))
    q_exc = _excitation_score(z_det).detach()
    q = (q_reg * q_exc).clamp(min=1e-6)

    k_exc = _excitation_score(h)
    k_tr = _transmission_score(h, z_det)
    k = torch.minimum(k_exc, k_tr)
    penalty = F.relu(torch.log(q + eps) - torch.log(k + eps)).pow(2)
    stats = {
        "sadl_q": float(q.item()),
        "sadl_k": float(k.item()),
        "sadl_k_exc": float(k_exc.item()),
        "sadl_k_tr": float(k_tr.item()),
    }
    return penalty, stats


@dataclass
class BridgeLLMConfig:
    vocab_size: int = VOCAB_SIZE
    num_actions: int = NUM_ACTIONS
    max_seq_len: int = 384
    n_layer: int = 8
    n_head: int = 8
    d_model: int = 384
    d_ff: int = 1024
    dropout: float = 0.0
    rope_theta: float = 10000.0
    preset_name: str = "medium"
    use_auto_alerts: bool = False
    use_jepa: bool = False
    jepa_dim: int = 128

    @classmethod
    def from_preset(cls, name: str = "medium", **overrides: Any) -> "BridgeLLMConfig":
        presets = {
            "tiny": dict(n_layer=4, n_head=6, d_model=192, d_ff=512),
            "small": dict(n_layer=6, n_head=8, d_model=320, d_ff=896),
            "medium": dict(n_layer=8, n_head=8, d_model=384, d_ff=1024),
            "large": dict(n_layer=12, n_head=10, d_model=640, d_ff=1728),
        }
        key = name.lower().strip()
        if key not in presets:
            raise ValueError(f"Unknown preset {name!r}; choose from {tuple(presets)}")
        cfg_kwargs = {**presets[key], "preset_name": key, **overrides}
        return cls(**cfg_kwargs)


class RMSNorm(nn.Module):
    def __init__(self, dim: int, eps: float = 1e-6):
        super().__init__()
        self.eps = eps
        self.weight = nn.Parameter(torch.ones(dim))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        norm = x.float().pow(2).mean(dim=-1, keepdim=True).add(self.eps).rsqrt()
        return (x.float() * norm).to(x.dtype) * self.weight


def _build_rope_cache(
    max_seq_len: int,
    head_dim: int,
    theta: float = 10000.0,
) -> Tuple[torch.Tensor, torch.Tensor]:
    half = head_dim // 2
    inv_freq = 1.0 / (theta ** (torch.arange(0, half, dtype=torch.float32) * 2.0 / head_dim))
    pos = torch.arange(max_seq_len, dtype=torch.float32)
    freqs = torch.outer(pos, inv_freq)  # [T, half]
    return freqs.cos(), freqs.sin()


def _apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    """Apply real-valued RoPE on `[B, H, T, D]` without complex tensors."""
    seq_len = x.size(2)
    c = cos[:seq_len].unsqueeze(0).unsqueeze(0).to(dtype=x.dtype, device=x.device)
    s = sin[:seq_len].unsqueeze(0).unsqueeze(0).to(dtype=x.dtype, device=x.device)
    x1, x2 = x.chunk(2, dim=-1)
    return torch.cat((x1 * c - x2 * s, x1 * s + x2 * c), dim=-1)


class CausalSelfAttention(nn.Module):
    def __init__(self, cfg: BridgeLLMConfig):
        super().__init__()
        if cfg.d_model % cfg.n_head != 0:
            raise ValueError(f"d_model ({cfg.d_model}) must divide by n_head ({cfg.n_head})")
        head_dim = cfg.d_model // cfg.n_head
        if head_dim % 2 != 0:
            raise ValueError(f"head_dim ({head_dim}) must be even for RoPE")
        self.n_head = cfg.n_head
        self.head_dim = head_dim
        self.dropout = float(cfg.dropout)

        self.wqkv = nn.Linear(cfg.d_model, 3 * cfg.d_model, bias=False)
        self.wo = nn.Linear(cfg.d_model, cfg.d_model, bias=False)

    def forward(
        self,
        x: torch.Tensor,
        rope_cos: torch.Tensor,
        rope_sin: torch.Tensor,
    ) -> torch.Tensor:
        bsz, seq_len, dim = x.shape
        qkv = self.wqkv(x).view(bsz, seq_len, 3, self.n_head, self.head_dim)
        q, k, v = qkv.unbind(dim=2)
        q = q.transpose(1, 2)  # [B, H, T, D]
        k = k.transpose(1, 2)
        v = v.transpose(1, 2)

        q = _apply_rope(q, rope_cos, rope_sin)
        k = _apply_rope(k, rope_cos, rope_sin)

        drop_p = self.dropout if self.training else 0.0
        y = F.scaled_dot_product_attention(q, k, v, dropout_p=drop_p, is_causal=True)
        y = y.transpose(1, 2).contiguous().view(bsz, seq_len, dim)
        return self.wo(y)


class SwiGLUFFN(nn.Module):
    def __init__(self, cfg: BridgeLLMConfig):
        super().__init__()
        self.w_gate_up = nn.Linear(cfg.d_model, 2 * cfg.d_ff, bias=False)
        self.w_down = nn.Linear(cfg.d_ff, cfg.d_model, bias=False)
        self.drop = nn.Dropout(cfg.dropout) if cfg.dropout > 0 else nn.Identity()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        gate, up = self.w_gate_up(x).chunk(2, dim=-1)
        return self.drop(self.w_down(F.silu(gate) * up))


class TransformerBlock(nn.Module):
    def __init__(self, cfg: BridgeLLMConfig):
        super().__init__()
        self.norm1 = RMSNorm(cfg.d_model)
        self.attn = CausalSelfAttention(cfg)
        self.norm2 = RMSNorm(cfg.d_model)
        self.ffn = SwiGLUFFN(cfg)

    def forward(
        self,
        x: torch.Tensor,
        rope_cos: torch.Tensor,
        rope_sin: torch.Tensor,
    ) -> torch.Tensor:
        x = x + self.attn(self.norm1(x), rope_cos, rope_sin)
        x = x + self.ffn(self.norm2(x))
        return x


class BridgeLLM(nn.Module):
    """Unified Bidding + Card-Play Multi-Head Transformer."""

    def __init__(self, cfg: Optional[BridgeLLMConfig] = None):
        super().__init__()
        self.cfg = cfg or BridgeLLMConfig.from_preset("medium")
        head_dim = self.cfg.d_model // self.cfg.n_head

        self.tok_emb = nn.Embedding(self.cfg.vocab_size, self.cfg.d_model, padding_idx=PAD_ID)
        self.drop = nn.Dropout(self.cfg.dropout) if self.cfg.dropout > 0 else nn.Identity()
        self.blocks = nn.ModuleList([TransformerBlock(self.cfg) for _ in range(self.cfg.n_layer)])
        self.norm_f = RMSNorm(self.cfg.d_model)

        # Multi-task decision heads pooled from the final valid token state
        self.policy_head = nn.Linear(self.cfg.d_model, self.cfg.num_actions, bias=False)
        self.belief_head = nn.Linear(self.cfg.d_model, 52 * 4)
        self.value_trick_head = nn.Linear(self.cfg.d_model, 14)
        self.value_imp_head = nn.Linear(self.cfg.d_model, 1)

        # Optional JEPA partial->full-deal predictor + 4-hand deal target encoder
        if self.cfg.use_jepa:
            jdim = int(self.cfg.jepa_dim)
            self.jepa_predictor = nn.Sequential(
                nn.Linear(self.cfg.d_model, self.cfg.d_model),
                nn.LayerNorm(self.cfg.d_model),
                nn.GELU(),
                nn.Linear(self.cfg.d_model, jdim),
            )
            self.deal_encoder = nn.Sequential(
                nn.Linear(52 * 4, 256),
                nn.LayerNorm(256),
                nn.GELU(),
                nn.Linear(256, jdim),
            )
        else:
            self.jepa_predictor = None
            self.deal_encoder = None

        # Optional CoT / alert LM head weight-tied to tok_emb
        self.lm_head = nn.Linear(self.cfg.d_model, self.cfg.vocab_size, bias=False)
        self.lm_head.weight = self.tok_emb.weight

        cos, sin = _build_rope_cache(self.cfg.max_seq_len, head_dim, self.cfg.rope_theta)
        self.register_buffer("rope_cos", cos, persistent=False)
        self.register_buffer("rope_sin", sin, persistent=False)

        self.apply(self._init_weights)

    @staticmethod
    def _init_weights(module: nn.Module) -> None:
        if isinstance(module, nn.Linear):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)
            if module.bias is not None:
                nn.init.zeros_(module.bias)
        elif isinstance(module, nn.Embedding):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)
            if module.padding_idx is not None:
                with torch.no_grad():
                    module.weight[module.padding_idx].zero_()

    def count_parameters(self, trainable_only: bool = True) -> int:
        seen = set()
        total = 0
        for p in self.parameters():
            if trainable_only and not p.requires_grad:
                continue
            pid = id(p)
            if pid not in seen:
                seen.add(pid)
                total += p.numel()
        return total

    def encode_sequence(self, input_ids: torch.Tensor) -> torch.Tensor:
        seq_len = input_ids.size(1)
        if seq_len > self.cfg.max_seq_len:
            raise ValueError(f"Sequence length {seq_len} exceeds max_seq_len {self.cfg.max_seq_len}")
        x = self.drop(self.tok_emb(input_ids))
        for blk in self.blocks:
            x = blk(x, self.rope_cos, self.rope_sin)
        return self.norm_f(x)

    def encode_deal(self, belief_targets: torch.Tensor) -> torch.Tensor:
        """Encode full 4-hand deal ``belief_targets [B, 52]`` (0=ME..3=RHO) into ``[B, jepa_dim]``."""
        if self.deal_encoder is None:
            raise RuntimeError("BridgeLLM was initialized with use_jepa=False")
        dev = next(self.deal_encoder.parameters()).device
        bt = belief_targets.to(dev).long().clamp(0, 3)
        oh = F.one_hot(bt, num_classes=4).float().view(bt.size(0), 52 * 4)
        return self.deal_encoder(oh)

    def forward(
        self,
        input_ids: torch.Tensor,
        seq_lens: Optional[torch.Tensor] = None,
        return_lm: bool = False,
        return_pooled: bool = False,
    ) -> Dict[str, torch.Tensor]:
        """Forward pass from right-padded `input_ids [B, T]`.

        Causal self-attention guarantees position `seq_lens[b] - 1` depends only
        on real tokens `0 .. seq_lens[b] - 1`, never on right-padding.
        """
        hidden = self.encode_sequence(input_ids)  # [B, T, D]
        bsz, seq_len, _ = hidden.shape
        if seq_lens is None:
            pooled = hidden[:, -1, :]
        else:
            idx = (seq_lens.to(hidden.device) - 1).clamp(min=0, max=seq_len - 1)
            pooled = hidden[torch.arange(bsz, device=hidden.device), idx]

        out: Dict[str, torch.Tensor] = {
            "policy_logits": self.policy_head(pooled),                  # [B, 90]
            "belief_logits": self.belief_head(pooled).view(bsz, 52, 4), # [B, 52, 4]
            "value_trick_logits": self.value_trick_head(pooled),        # [B, 14]
            "value_imp": self.value_imp_head(pooled).squeeze(-1),       # [B]
        }
        if self.jepa_predictor is not None:
            out["jepa_pred"] = self.jepa_predictor(pooled)              # [B, jepa_dim]
        if return_pooled:
            out["pooled"] = pooled
        if return_lm:
            out["lm_logits"] = self.lm_head(hidden)                     # [B, T, V]
        return out

    @staticmethod
    def mask_policy_logits(policy_logits: torch.Tensor, legal_mask: torch.Tensor) -> torch.Tensor:
        """Mask illegal action logits cleanly to `-1e9` without NaN gradients."""
        if legal_mask.dtype != torch.bool:
            legal_mask = legal_mask.bool()
        neg_inf = -1e9 if policy_logits.dtype == torch.float32 else -1e4
        return policy_logits.masked_fill(~legal_mask.to(policy_logits.device), neg_inf)

    @torch.no_grad()
    def select_action(
        self,
        input_ids: torch.Tensor,
        legal_mask: torch.Tensor,
        seq_lens: Optional[torch.Tensor] = None,
        temperature: float = 0.0,
    ) -> Tuple[torch.Tensor, Dict[str, torch.Tensor]]:
        """Run System-1 policy inference enforcing strict legality."""
        was_training = self.training
        self.eval()
        try:
            out = self.forward(input_ids, seq_lens=seq_lens, return_lm=False)
            masked_logits = self.mask_policy_logits(out["policy_logits"], legal_mask)
            probs = F.softmax(masked_logits, dim=-1)
            if temperature <= 0.0:
                actions = masked_logits.argmax(dim=-1)
            else:
                scaled = F.softmax(masked_logits / float(temperature), dim=-1)
                actions = torch.multinomial(scaled, num_samples=1).squeeze(-1)
            out["policy_probs"] = probs
            out["entropy"] = -(probs * probs.clamp(min=1e-12).log()).sum(dim=-1)
            return actions, out
        finally:
            if was_training:
                self.train()

    def compute_loss(
        self,
        input_ids: torch.Tensor,
        legal_mask: torch.Tensor,
        action_targets: torch.Tensor,
        seq_lens: Optional[torch.Tensor] = None,
        belief_targets: Optional[torch.Tensor] = None,
        belief_mask: Optional[torch.Tensor] = None,
        trick_targets: Optional[torch.Tensor] = None,
        imp_targets: Optional[torch.Tensor] = None,
        lm_targets: Optional[torch.Tensor] = None,
        w_policy: float = 1.0,
        w_belief: float = 0.5,
        w_trick: float = 0.25,
        w_imp: float = 0.1,
        w_lm: float = 0.25,
        w_jepa: float = 0.0,
        w_sadl: float = 0.0,
        w_demand: float = 0.0,
        belief_weights: Optional[torch.Tensor] = None,
        optimal_action_mask: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, Dict[str, float]]:
        """Compute multi-task supervised loss over policy, belief, value, optional LM, and JEPA+SADL."""
        use_jepa_loss = (
            self.cfg.use_jepa
            and belief_targets is not None
            and (w_jepa > 0.0 or w_sadl > 0.0 or w_demand > 0.0)
        )
        out = self.forward(
            input_ids,
            seq_lens=seq_lens,
            return_lm=(lm_targets is not None),
            return_pooled=use_jepa_loss,
        )
        device = input_ids.device

        masked_logits = self.mask_policy_logits(out["policy_logits"], legal_mask)
        loss_policy = policy_cross_entropy(
            masked_logits,
            action_targets,
            legal_mask,
            optimal_action_mask=optimal_action_mask,
        )
        total_loss = w_policy * loss_policy
        metrics: Dict[str, float] = {"policy_loss": float(loss_policy.item())}

        if belief_targets is not None:
            loss_belief = belief_cross_entropy(
                out["belief_logits"],
                belief_targets,
                belief_mask=belief_mask,
                card_weights=belief_weights,
            )
            total_loss = total_loss + w_belief * loss_belief
            metrics["belief_loss"] = float(loss_belief.item())

        if trick_targets is not None:
            loss_trick = F.cross_entropy(out["value_trick_logits"], trick_targets.to(device))
            total_loss = total_loss + w_trick * loss_trick
            metrics["trick_loss"] = float(loss_trick.item())

        if imp_targets is not None:
            loss_imp = F.smooth_l1_loss(out["value_imp"], imp_targets.to(device).float())
            total_loss = total_loss + w_imp * loss_imp
            metrics["imp_loss"] = float(loss_imp.item())

        if lm_targets is not None and "lm_logits" in out:
            lm_logits = out["lm_logits"]
            loss_lm = F.cross_entropy(
                lm_logits.view(-1, lm_logits.size(-1)),
                lm_targets.to(device).view(-1),
                ignore_index=PAD_ID,
            )
            total_loss = total_loss + w_lm * loss_lm
            metrics["lm_loss"] = float(loss_lm.item())

        if use_jepa_loss and "jepa_pred" in out and "pooled" in out:
            z_pred = out["jepa_pred"].float()
            z_tgt = self.encode_deal(belief_targets).float()
            # Raw standardized MSE (prevents uncentered cosine bias shortcut when paired with D(Z))
            loss_jepa = (
                0.5 * F.mse_loss(z_pred, z_tgt.detach())
                + 0.5 * F.mse_loss(z_pred.detach(), z_tgt)
            )
            loss_demand = 0.5 * (vicreg_demand_loss(z_pred) + vicreg_demand_loss(z_tgt))
            loss_sadl, sadl_stats = sadl_loss(out["pooled"], z_pred, loss_demand)
            zp_n = F.normalize(z_pred.detach(), dim=-1)
            zt_n = F.normalize(z_tgt.detach(), dim=-1)
            cos_sim = (zp_n * zt_n).sum(dim=-1).mean()
            if z_pred.size(0) >= 2:
                bsz_j = z_pred.size(0)
                cross_cos = (zp_n @ zt_n.T).fill_diagonal_(0.0).sum() / float(bsz_j * (bsz_j - 1))
            else:
                cross_cos = cos_sim.new_zeros(())
            total_loss = (
                total_loss
                + w_jepa * loss_jepa
                + w_demand * loss_demand
                + w_sadl * loss_sadl
            )
            metrics["jepa_loss"] = float(loss_jepa.item())
            metrics["jepa_cos"] = float(cos_sim.item())
            metrics["jepa_margin"] = float((cos_sim - cross_cos).item())
            metrics["demand_loss"] = float(loss_demand.item())
            metrics["sadl_loss"] = float(loss_sadl.item())
            metrics.update(sadl_stats)

        metrics["total_loss"] = float(total_loss.item())
        return total_loss, metrics

    def save_checkpoint(self, path: str, extra: Optional[Dict[str, Any]] = None) -> None:
        payload = {
            "config": asdict(self.cfg),
            "state_dict": self.state_dict(),
            "extra": extra or {},
        }
        torch.save(payload, path)

    @classmethod
    def load_checkpoint(
        cls,
        path: str,
        device: Optional[torch.device | str] = None,
        enable_jepa: bool = False,
        jepa_dim: int = 128,
    ) -> Tuple["BridgeLLM", Dict[str, Any]]:
        ckpt = torch.load(path, map_location="cpu", weights_only=False)
        cfg_dict = dict(ckpt["config"])
        upgrading_jepa = bool(enable_jepa and not cfg_dict.get("use_jepa", False))
        if upgrading_jepa:
            cfg_dict["use_jepa"] = True
            cfg_dict["jepa_dim"] = int(jepa_dim)
        cfg = BridgeLLMConfig(**cfg_dict)
        model = cls(cfg)
        if upgrading_jepa:
            missing, unexpected = model.load_state_dict(ckpt["state_dict"], strict=False)
            bad_missing = [
                k for k in missing
                if not (k.startswith("jepa_predictor.") or k.startswith("deal_encoder."))
            ]
            if bad_missing or unexpected:
                raise RuntimeError(
                    f"Unexpected state_dict mismatch upgrading to JEPA: "
                    f"missing={bad_missing}, unexpected={unexpected}"
                )
        else:
            model.load_state_dict(ckpt["state_dict"], strict=True)
        if device is not None:
            model = model.to(device)
        return model, ckpt.get("extra", {})


def best_device() -> torch.device:
    """Return best available PyTorch backend (CUDA > MPS > CPU)."""
    if torch.cuda.is_available():
        return torch.device("cuda")
    if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


class BridgeLLMAgent:
    """Inference wrapper for unified Bidding + Card-Play with a trained ``BridgeLLM``."""

    def __init__(
        self,
        model: BridgeLLM,
        device: Optional[torch.device | str] = None,
        temperature: float = 0.0,
        name: str = "BridgeLLM",
    ):
        self.device = torch.device(device) if device is not None else next(model.parameters()).device
        self.model = model.to(self.device)
        self.model.eval()
        self.temperature = float(temperature)
        self.name = name

    @classmethod
    def from_checkpoint(
        cls,
        path: str,
        device: Optional[torch.device | str] = None,
        temperature: float = 0.0,
    ) -> "BridgeLLMAgent":
        dev = best_device() if device is None else torch.device(device)
        model, _ = BridgeLLM.load_checkpoint(path, device=dev)
        return cls(model=model, device=dev, temperature=temperature)

    @torch.no_grad()
    def _infer(self, token_ids: list[int], legal_mask: torch.Tensor) -> Tuple[int, Dict[str, Any]]:
        inp = torch.tensor([token_ids], dtype=torch.long, device=self.device)
        seq_lens = torch.tensor([len(token_ids)], dtype=torch.long, device=self.device)
        mask_b = legal_mask.unsqueeze(0).to(self.device)
        acts, out = self.model.select_action(
            inp, mask_b, seq_lens=seq_lens, temperature=self.temperature
        )
        aid = int(acts[0].item())
        trick_probs = F.softmax(out["value_trick_logits"][0], dim=-1)
        bins = torch.arange(14, dtype=torch.float32, device=self.device)
        exp_tricks = float((trick_probs * bins).sum().item())
        info = {
            "source": "bridge_llm",
            "action_id": aid,
            "entropy": float(out["entropy"][0].item()),
            "prob": float(out["policy_probs"][0, aid].item()),
            "policy_probs": out["policy_probs"][0].cpu(),
            "expected_tricks": exp_tricks,
            "expected_imp": float(out["value_imp"][0].item()),
            "belief_probs": F.softmax(out["belief_logits"][0], dim=-1).cpu(),
        }
        if "jepa_pred" in out:
            info["jepa_pred"] = F.normalize(out["jepa_pred"][0].float(), dim=-1).cpu()
        return aid, info

    def choose_call(
        self,
        hand: Any,
        history: Any,
        seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> Tuple[Any, Dict[str, Any]]:
        from bid.bridge_tokenizer import (
            action_id_to_call,
            encode_bidding_state,
            legal_bidding_mask,
        )
        use_alerts = bool(getattr(self.model.cfg, "use_auto_alerts", False))
        toks = encode_bidding_state(
            hand=hand, history=list(history), seat=seat, dealer=dealer, vuln=vuln,
            auto_alerts=use_alerts,
            max_seq_len=self.model.cfg.max_seq_len,
        )
        mask = legal_bidding_mask(list(history), seat, dealer)
        aid, info = self._infer(toks, mask)
        return action_id_to_call(aid), info

    def actions(
        self,
        hand: Any,
        history: Any,
        my_seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> list[Any]:
        """DecisionNet compatibility wrapper for BiddingArena/PIDMEngine."""
        call, _ = self.choose_call(hand, history, my_seat, dealer, vuln)
        return [call]

    def best_action(
        self,
        hand: Any,
        history: Any,
        my_seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> Any:
        """Return highest-priority legal bid matching DecisionNet.best_action."""
        return self.actions(hand, history, my_seat, dealer, vuln)[0]

    def bid_with_explanation(
        self,
        hand: Any,
        history: Any,
        my_seat: Any,
        dealer: Any,
        vuln: int = 0,
    ) -> Any:
        """Return a Brill-syntax `BidResultWithExplanation` for `choose_call`."""
        from bid.bid_result import BidResultWithExplanation

        hist_list = list(history)
        call, info = self.choose_call(hand, hist_list, my_seat, dealer, vuln)
        return BidResultWithExplanation.from_auction_meaning(
            call,
            hist_list,
            my_seat,
            dealer=dealer,
            vuln=vuln,
            rule_id="BRIDGE_LLM",
            extra_raw={
                "source": info.get("source"),
                "action_id": info.get("action_id"),
                "prob": info.get("prob"),
                "expected_imp": info.get("expected_imp"),
                "entropy": info.get("entropy"),
            },
        )

    def choose_card(
        self,
        hand: Any,
        played: Any,
        calls: Any,
        to_play: Any,
        dealer: Any,
        declarer: Any,
        level: int,
        strain: Any,
        doubled: int = 0,
        vuln: int = 0,
        dummy_cards: Any = None,
        viewer: Any = None,
    ) -> Tuple[Any, Dict[str, Any]]:
        from bid.bridge_tokenizer import (
            action_id_to_card,
            encode_play_state,
            legal_play_mask,
        )
        from bid.seat_api import derive_play

        played_list = list(played)
        played_by_to_play = {c for s, c in played_list if s == to_play}
        raw_cards = hand.cards if hasattr(hand, "cards") else list(hand)
        rem_cards = [c for c in raw_cards if c not in played_by_to_play]

        _, trick = derive_play([c for _, c in played_list], declarer, strain)
        use_alerts = bool(getattr(self.model.cfg, "use_auto_alerts", False))
        toks = encode_play_state(
            hand=rem_cards,
            played=played_list,
            calls=list(calls),
            to_play=to_play,
            dealer=dealer,
            declarer=declarer,
            level=level,
            strain=strain,
            doubled=doubled,
            vuln=vuln,
            dummy_cards=dummy_cards,
            viewer=viewer,
            auto_alerts=use_alerts,
            max_seq_len=self.model.cfg.max_seq_len,
        )
        mask = legal_play_mask(rem_cards, trick)
        aid, info = self._infer(toks, mask)
        return action_id_to_card(aid), info
