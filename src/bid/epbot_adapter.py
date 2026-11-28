"""EPBot (.bbsa / libEPBot) & BEN-21GF PyTorch Sparring Adapter.

Bridges two battle-tested components from `../ben` into `bid` cleanly and
portably (no hard-coded paths; gracefully degrades if `../ben` is absent):
  1. `BBSAConventionCard` & `EPBotAdapter`: Parses `.bbsa` convention cards,
     optionally loads native `libEPBot` via `ctypes` when ABI-compatible, and
     provides forcing-sequence checks, bid explanations, and RKCB
     (1430 / 0314) ace/keycard/queen constraint extraction.
  2. `BENPyTorchBidder`: Pure-PyTorch 3-layer LSTM+BatchNorm bidder matching
     BEN's `model_version=3` 193-dim sequence encoding so `bid` can spar offline
     against `BEN-21GF` without requiring TensorFlow or ONNX Runtime at runtime.
"""
from __future__ import annotations

import ctypes
import os
import platform
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

from bid.decision_net import DecisionNet
from bid.eval_vs_dds import parse_call
from bid.models import (
    ALL_STANDARD_CALLS,
    Call,
    CallType,
    Hand,
    Rank,
    Seat,
    Strain,
    Suit,
    auction_legality_flags,
    is_call_legal,
)
from bid.scoring import Vulnerability

# Canonical BEN bid vocabulary (size 40):
#   0=PAD_START, 1=PAD_END, 2=PASS, 3=X, 4=XX, 5..39 = 1C,1D,1H,1S,1N .. 7N
BEN_ID_TO_BID: List[str] = ["PAD_START", "PAD_END", "PASS", "X", "XX"] + [
    f"{lvl}{st}"
    for lvl in range(1, 8)
    for st in ("C", "D", "H", "S", "N")
]
BEN_BID_TO_ID: Dict[str, int] = {b: i for i, b in enumerate(BEN_ID_TO_BID)}


def _discover_ben_root() -> Optional[str]:
    """Return `../ben` or `$BEN_HOME` path if present on disk, else `None`."""
    candidates: List[str] = []
    env_home = os.getenv("BEN_HOME")
    if env_home:
        candidates.append(env_home)
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidates.append(os.path.abspath(os.path.join(repo_root, "..", "ben")))
    for cand in candidates:
        if cand and os.path.isdir(cand):
            return cand
    return None


def find_default_bbsa(filename: str = "BEN-21GF.bbsa") -> Optional[str]:
    """Locate a `.bbsa` convention card inside `$BEN_HOME/BBA/CC` or `../ben/BBA/CC`."""
    ben_root = _discover_ben_root()
    if ben_root is None:
        return None
    p = os.path.join(ben_root, "BBA", "CC", filename)
    return p if os.path.isfile(p) else None


def find_default_libepbot() -> Optional[str]:
    """Locate a native `libEPBot` shared library if explicitly configured or present in `BEN_HOME`."""
    env_lib = os.getenv("EPBOT_LIB_PATH")
    if env_lib and os.path.isfile(env_lib):
        return env_lib
    ben_root = _discover_ben_root()
    if ben_root is None:
        return None
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    if sys.platform == "win32":
        sub, lib_name = "windows", "EPBot.dll"
    elif sys.platform == "darwin":
        sub, lib_name = "macos", "libEPBot.dylib"
    else:
        sub, lib_name = "linux", "libEPBot.so"
    p = os.path.join(ben_root, "bin", "BBA", sub, arch, lib_name)
    return p if os.path.isfile(p) else None


def call_to_ben_str(call: Call) -> str:
    """Convert a `bid.models.Call` into BEN token format (`1NT` -> `1N`)."""
    s = str(call)
    return s.replace("NT", "N") if s.endswith("NT") else s


class BBSAConventionCard:
    """Parser and query helper for `.bbsa` Bridge Bidding Analyzer convention cards."""

    _DEFAULTS: Dict[str, Any] = {
        "System type": 0,  # 2/1 GF
        "1NT opening range 12-14": 0,
        "1NT opening range 13-15": 0,
        "1NT opening range 14-16": 0,
        "1NT opening range 15-17": 1,
        "1D opening with 4 cards": 0,
        "1N-2S Minor Suit Stayman": 0,
        "1N-2S transfer to clubs": 1,
        "1N-3C transfer to diamonds": 1,
        "1X-(1Y)-2Z strong": 1,
        "Blackwood 1430": 1,
        "Blackwood 0314": 0,
        "Blackwood 0123": 0,
        "Forcing 1NT": 1,
        "Jacoby 2NT": 1,
        "5NT pick a slam": 1,
    }

    def __init__(self, bbsa_path: Optional[str] = None):
        self.path = bbsa_path
        self.settings: Dict[str, Any] = dict(self._DEFAULTS)
        if bbsa_path and os.path.isfile(bbsa_path):
            self.load(bbsa_path)

    def load(self, bbsa_path: str) -> None:
        self.path = bbsa_path
        with open(bbsa_path, "r", encoding="utf-8", errors="ignore") as f:
            for raw in f:
                if "=" not in raw:
                    continue
                k, v = raw.split("=", 1)
                key = k.strip()
                val_s = v.strip()
                try:
                    self.settings[key] = int(val_s)
                except ValueError:
                    self.settings[key] = val_s

    @property
    def system_type(self) -> int:
        return int(self.settings.get("System type", 0))

    @property
    def is_21gf(self) -> bool:
        return self.system_type == 0

    @property
    def nt_range_str(self) -> str:
        for opt in ("12-14", "13-15", "14-16", "15-17"):
            if int(self.settings.get(f"1NT opening range {opt}", 0)) == 1:
                return opt
        return "15-17"

    @property
    def rkcb_style(self) -> str:
        if int(self.settings.get("Blackwood 0314", 0)) == 1:
            return "0314"
        if int(self.settings.get("Blackwood 0123", 0)) == 1:
            return "0123"
        return "1430"

    @property
    def forcing_1nt(self) -> bool:
        return int(self.settings.get("Forcing 1NT", 1)) == 1

    @property
    def jacoby_2nt(self) -> bool:
        return int(self.settings.get("Jacoby 2NT", 1)) == 1


class _NativeEPBotWrapper:
    """Thin optional `ctypes` binding to `libEPBot` when CPU ABI matches the host Python."""

    def __init__(self, lib_path: str):
        dll = ctypes.CDLL(lib_path)
        self._dll = dll
        p_int = ctypes.POINTER(ctypes.c_int)
        dll.epbot_create.restype = ctypes.c_void_p
        dll.epbot_destroy.argtypes = [ctypes.c_void_p]
        dll.epbot_version.argtypes = [ctypes.c_void_p]
        dll.epbot_version.restype = ctypes.c_int
        dll.epbot_new_hand.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ]
        dll.epbot_new_hand.restype = ctypes.c_int
        dll.epbot_set_system_type.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        dll.epbot_set_system_type.restype = ctypes.c_int
        dll.epbot_set_conventions.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int
        ]
        dll.epbot_set_conventions.restype = ctypes.c_int
        dll.epbot_set_arr_bids.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        dll.epbot_set_arr_bids.restype = ctypes.c_int
        dll.epbot_get_info_meaning.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int
        ]
        dll.epbot_get_info_meaning.restype = ctypes.c_int
        dll.epbot_get_info_alerting.argtypes = [ctypes.c_void_p, ctypes.c_int]
        dll.epbot_get_info_alerting.restype = ctypes.c_int
        dll.epbot_get_info_feature.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, p_int
        ]
        dll.epbot_get_info_feature.restype = ctypes.c_int

        self._handle = dll.epbot_create()
        if not self._handle:
            raise RuntimeError("epbot_create returned null handle")

    def __del__(self):
        if getattr(self, "_handle", None) and getattr(self, "_dll", None):
            try:
                self._dll.epbot_destroy(self._handle)
            except Exception:
                pass
            self._handle = None

    def configure(self, cc: BBSAConventionCard) -> None:
        self._dll.epbot_set_system_type(self._handle, 0, cc.system_type)
        self._dll.epbot_set_system_type(self._handle, 1, cc.system_type)
        for k, v in cc.settings.items():
            if k == "System type":
                continue
            try:
                self._dll.epbot_set_conventions(self._handle, 0, k.encode("utf-8"), int(bool(v)))
                self._dll.epbot_set_conventions(self._handle, 1, k.encode("utf-8"), int(bool(v)))
            except Exception:
                pass

    def explain_last_bid(self, history: Sequence[Call], dealer: Seat, vuln: int) -> Tuple[str, bool, int, int]:
        if not history:
            return "Pass", False, 0, 0
        pos = (dealer.value + len(history)) % 4
        # Empty placeholder hand when interpreting partner/opponent bids
        dummy_hand = b"AKQ\nJT9\n876\n5432"
        bba_vul = (1 if (vuln & Vulnerability.EW) else 0) + (2 if (vuln & Vulnerability.NS) else 0)
        self._dll.epbot_new_hand(self._handle, pos, dummy_hand, dealer.value, bba_vul, 0, 0)
        arr_bids: List[str] = []
        for c in history:
            bid_s = call_to_ben_str(c)
            bidid = BEN_BID_TO_ID.get(bid_s, 2)
            if bidid < 5:
                bidid = max(0, bidid - 2)
            arr_bids.append(f"{bidid:02d}")
        arr_bids.extend([""] * max(0, 64 - len(arr_bids)))
        self._dll.epbot_set_arr_bids(self._handle, "\n".join(arr_bids).encode("utf-8"))
        last_pos = (dealer.value + len(history) - 1) % 4
        buf = ctypes.create_string_buffer(4096)
        self._dll.epbot_get_info_meaning(self._handle, last_pos, buf, 4096)
        meaning = buf.value.decode("utf-8", "replace").strip()
        alert = bool(self._dll.epbot_get_info_alerting(self._handle, last_pos))
        feat_arr = (ctypes.c_int * 512)()
        cnt = ctypes.c_int(0)
        self._dll.epbot_get_info_feature(self._handle, last_pos, feat_arr, 512 * 4, ctypes.byref(cnt))
        gf = int(feat_arr[443]) if cnt.value > 443 else 0
        forcing = int(feat_arr[412]) if cnt.value > 412 else 0
        return meaning or str(history[-1]), alert, gf, forcing


class EPBotAdapter:
    """Convention interpreter, forcing validator, and RKCB extractor powered by
    native `libEPBot` (when ABI-compatible) and `.bbsa` rules.
    """

    def __init__(self, bbsa_path: Optional[str] = None, lib_path: Optional[str] = None):
        resolved_bbsa = bbsa_path if (bbsa_path is not None) else find_default_bbsa("BEN-21GF.bbsa")
        self.cc = BBSAConventionCard(resolved_bbsa)
        resolved_lib = lib_path if (lib_path is not None) else find_default_libepbot()
        self._native: Optional[_NativeEPBotWrapper] = None
        if resolved_lib and os.path.isfile(resolved_lib):
            try:
                nat = _NativeEPBotWrapper(resolved_lib)
                nat.configure(self.cc)
                self._native = nat
            except (OSError, RuntimeError):
                self._native = None

    @property
    def is_native_loaded(self) -> bool:
        return self._native is not None

    @staticmethod
    def _clean_tokens_with_seats(history: Sequence[Call], dealer: Seat) -> List[Tuple[Seat, Call, str]]:
        return [
            (Seat((dealer.value + idx) % 4), c, str(c))
            for idx, c in enumerate(history)
        ]

    @staticmethod
    def _agreed_or_last_trump(tokens: Sequence[Tuple[Seat, Call, str]], side: int) -> Optional[int]:
        """Infer trump suit (`0=C..3=S`) established prior to a `4NT` ask."""
        bid_suits_by_side: Dict[int, List[int]] = {0: [], 1: []}
        for seat, c, _ in tokens:
            if c.type == CallType.BID and c.strain is not None and c.strain != Strain.NT:
                st_idx = c.strain.value
                s_side = seat.value % 2
                if st_idx in bid_suits_by_side[s_side]:
                    # Repeated or raised suit is the agreed trump suit
                    return st_idx
                bid_suits_by_side[s_side].append(st_idx)
        side_suits = bid_suits_by_side[side]
        return side_suits[-1] if side_suits else None

    def explain_bid(self, history: Sequence[Call], dealer: Seat, vuln: int = 0) -> Tuple[str, bool]:
        """Return `(human_meaning, is_alert)` for the final call in `history`."""
        if self._native is not None and history:
            try:
                meaning, alert, gf, forcing = self._native.explain_last_bid(history, dealer, vuln)
                suffix = " (GF)" if gf else (" (Forcing)" if forcing else "")
                return f"{meaning}{suffix}", alert
            except Exception:
                pass

        if not history:
            return "Pass", False

        tokens = self._clean_tokens_with_seats(history, dealer)
        last_seat, last_call, last_s = tokens[-1]
        if last_call.type == CallType.PASS:
            return "Pass", False
        if last_call.type == CallType.DOUBLE:
            return "Double", False
        if last_call.type == CallType.REDOUBLE:
            return "Redouble", False

        non_pass_before = [(s, c, cs) for s, c, cs in tokens[:-1] if c.type != CallType.PASS]
        if not non_pass_before:
            if last_s == "1NT":
                return f"Opening 1NT ({self.cc.nt_range_str} HCP balanced)", False
            if last_s == "2C":
                return "Strong artificial 2C (22+ HCP; GF)", True
            if last_s == "2NT":
                return "Opening 2NT (20-21 HCP balanced)", False
            if last_s in ("2D", "2H", "2S"):
                return f"Weak Two in {last_s[1]} (5-10 HCP, 6+ suit)", False
            return f"Opening {last_s}", False

        # Find partner's previous non-pass bid
        partner_prev = [
            cs for s, c, cs in tokens[:-1] if s == last_seat.partner and c.type == CallType.BID
        ]
        opp_bid_any = any((s.value % 2) != (last_seat.value % 2) and c.type == CallType.BID for s, c, _ in tokens[:-1])
        p_prev = partner_prev[-1] if partner_prev else None

        if not opp_bid_any and p_prev == "1NT":
            if last_s == "2C":
                return "Stayman (4+ major ask; Forcing)", True
            if last_s == "2D":
                return "Jacoby Transfer to Hearts (5+ H; Forcing)", True
            if last_s == "2H":
                return "Jacoby Transfer to Spades (5+ S; Forcing)", True
            if last_s == "2S" and int(self.cc.settings.get("1N-2S transfer to clubs", 0)) == 1:
                return "Transfer to Clubs (Forcing)", True
            if last_s == "3C" and int(self.cc.settings.get("1N-3C transfer to diamonds", 0)) == 1:
                return "Transfer to Diamonds (Forcing)", True

        if not opp_bid_any and p_prev in ("1H", "1S") and last_s == "2NT" and self.cc.jacoby_2nt:
            return f"Jacoby 2NT (4+ {p_prev[1]} support; GF)", True

        if last_s == "4NT" and self._agreed_or_last_trump(tokens[:-1], last_seat.value % 2) is not None:
            return f"RKCB {self.cc.rkcb_style} keycard ask (Forcing)", True

        if last_s in ("5C", "5D", "5H", "5S") and p_prev == "4NT":
            return f"RKCB {self.cc.rkcb_style} response {last_s}", True

        if last_s == "5NT" and self._agreed_or_last_trump(tokens[:-1], last_seat.value % 2) is not None:
            return "RKCB King ask / Pick a slam (Forcing)", True

        if not opp_bid_any and p_prev in ("1D", "1H", "1S") and last_s in ("2C", "2D", "2H") and self.cc.is_21gf:
            return f"2/1 Game Forcing response {last_s} (GF)", False

        if not opp_bid_any and p_prev in ("1H", "1S") and last_s == "1NT" and self.cc.forcing_1nt:
            return "Forcing 1NT response (Forcing)", True

        return f"Bid {last_s}", False

    def is_forcing_partner_call(
        self,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int = 0,
    ) -> bool:
        """Return `True` when partner made a forcing bid below game and RHO passed
        (matching BEN's hard veto against `PASS` in forcing/GF auctions).
        """
        if len(history) < 2 or history[-1].type != CallType.PASS:
            return False

        partner_seat = my_seat.partner
        seat_prev = Seat((dealer.value + len(history) - 2) % 4)
        if seat_prev != partner_seat:
            return False

        last_p_call = history[-2]
        if last_p_call.type != CallType.BID or last_p_call.strain is None:
            return False

        # Never veto PASS if opponents intervened after partner's bid or partnership already reached game
        # Check highest bid up to partner's bid
        tokens = self._clean_tokens_with_seats(history[:-1], dealer)
        opp_intervened = any(
            (s.value % 2) != (my_seat.value % 2) and c.type in (CallType.BID, CallType.DOUBLE, CallType.REDOUBLE)
            for s, c, _ in tokens
        )
        if opp_intervened:
            return False

        lvl = last_p_call.level
        st = last_p_call.strain
        already_game = (
            (st == Strain.NT and lvl >= 3)
            or (st in (Strain.HEARTS, Strain.SPADES) and lvl >= 4)
            or (st in (Strain.CLUBS, Strain.DIAMONDS) and lvl >= 5)
        )
        p_s = str(last_p_call)
        # 4NT RKCB and 5NT king ask are forcing above 3NT
        if p_s in ("4NT", "5NT"):
            trump = self._agreed_or_last_trump(tokens[:-1], partner_seat.value % 2)
            if trump is not None:
                return True
            return False

        if already_game:
            return False

        meaning, _ = self.explain_bid(history[:-1], dealer, vuln=vuln)
        if "GF" in meaning or "Forcing" in meaning:
            return True

        # Check explicit 2C opening
        if p_s == "2C" and len([c for _, c, _ in tokens[:-1] if c.type != CallType.PASS]) == 0:
            return True

        return False

    def extract_rkcb_constraints(
        self,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
    ) -> Dict[Seat, Dict[str, Any]]:
        """Extract RKCB (`1430` / `0314`) keycard & trump-queen constraints for unseen seats."""
        constraints: Dict[Seat, Dict[str, Any]] = {}
        tokens = self._clean_tokens_with_seats(history, dealer)
        style = self.cc.rkcb_style

        # Scan for 4NT followed by responder's 5C/5D/5H/5S (skipping passes)
        for idx, (ask_seat, ask_call, ask_str) in enumerate(tokens):
            if ask_str != "4NT":
                continue
            trump = self._agreed_or_last_trump(tokens[:idx], ask_seat.value % 2)
            if trump is None:
                continue
            # Look for partner's response bid
            for r_idx in range(idx + 1, len(tokens)):
                r_seat, r_call, r_str = tokens[r_idx]
                if r_call.type == CallType.PASS:
                    continue
                if r_seat != ask_seat.partner:
                    break
                if r_str not in ("5C", "5D", "5H", "5S"):
                    break
                if r_seat == my_seat:
                    break
                if style == "0314":
                    kc_map = {"5C": (0, 3), "5D": (1, 4), "5H": (2,), "5S": (2,)}
                elif style == "0123":
                    kc_map = {"5C": (0, 3), "5D": (1, 4), "5H": (2, 5), "5S": (3,)}
                else:  # 1430
                    kc_map = {"5C": (1, 4), "5D": (0, 3), "5H": (2,), "5S": (2,)}
                q_map = {"5C": -1, "5D": -1, "5H": 0, "5S": 1}
                constraints[r_seat] = {
                    "trump": trump,
                    "keycards_allowed": kc_map[r_str],
                    "queen": q_map[r_str],
                }
                break

        return constraints


def hand_satisfies_rkcb(hand: Hand, rkcb_info: Dict[str, Any]) -> bool:
    """Return `True` if `hand` matches an extracted RKCB keycard & trump-queen count."""
    trump_idx = int(rkcb_info["trump"])
    trump_suit = Suit(trump_idx)
    keycards = sum(1 for c in hand.cards if c.rank == Rank.ACE)
    if any(c.suit == trump_suit and c.rank == Rank.KING for c in hand.cards):
        keycards += 1
    if keycards not in rkcb_info["keycards_allowed"]:
        return False
    q_req = int(rkcb_info["queen"])
    if q_req >= 0:
        has_q = 1 if any(c.suit == trump_suit and c.rank == Rank.QUEEN for c in hand.cards) else 0
        if has_q != q_req:
            return False
    return True


def hand_to_ben24(hand: Hand) -> torch.Tensor:
    """Encode `Hand` into BEN's 24-dim `AKQJTx` vector ordered `[Spades, Hearts, Diamonds, Clubs]`."""
    vec = torch.zeros(24, dtype=torch.float32)
    suit_order = (Suit.SPADES, Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS)
    rank_to_slot = {Rank.ACE: 0, Rank.KING: 1, Rank.QUEEN: 2, Rank.JACK: 3, Rank.TEN: 4}
    for s_i, su in enumerate(suit_order):
        base = s_i * 6
        for c in hand.by_suit[su]:
            slot = rank_to_slot.get(c.rank, 5)
            vec[base + slot] += 1.0
    return vec


def encode_ben_sequence(
    hand: Hand,
    history: Sequence[Call],
    my_seat: Seat,
    dealer: Seat,
    vuln: int,
    ns_sys: float = 1.0,
    ew_sys: float = 1.0,
) -> torch.Tensor:
    """Encode `(hand, history, my_seat, dealer, vuln)` into BEN `model_version=3`
    shape `(1, n_steps, 193)` float32 tensor.
    """
    padded = ["PAD_START"] * dealer.value + [call_to_ben_str(c) for c in history]
    start_i = my_seat.value
    while start_i < len(padded) and padded[start_i] == "PAD_START":
        start_i += 4

    # Current turn is at index len(padded) (after all past calls + dealer padding)
    cur_idx = len(padded)
    n_steps = max(1, 1 + (cur_idx - start_i) // 4)

    is_ns = (my_seat.value % 2) == 0
    sys0 = ns_sys if is_ns else ew_sys
    sys1 = ew_sys if is_ns else ns_sys
    ns_v = 1.0 if (vuln & Vulnerability.NS) else 0.0
    ew_v = 1.0 if (vuln & Vulnerability.EW) else 0.0
    v_we, v_them = (ns_v, ew_v) if is_ns else (ew_v, ns_v)

    hcp_norm = (float(hand.hcp) - 10.0) / 4.0
    # BEN uses S, H, D, C order for shape!
    shp_norm = torch.tensor(
        [(float(hand.length(su)) - 3.25) / 1.75 for su in (Suit.SPADES, Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS)],
        dtype=torch.float32,
    )
    h24 = hand_to_ben24(hand)

    X = torch.zeros((1, n_steps, 193), dtype=torch.float32)
    X[0, :, 0] = sys0
    X[0, :, 1] = sys1
    X[0, :, 2] = v_we
    X[0, :, 3] = v_them
    X[0, :, 4] = hcp_norm
    X[0, :, 5:9] = shp_norm
    X[0, :, 9:33] = h24

    bid_i = start_i
    for step_i in range(n_steps):
        rel_offsets = (-4, -3, -2, -1)
        for slot_i, off in enumerate(rel_offsets):
            idx = bid_i + off
            tok = padded[idx] if 0 <= idx < len(padded) else "PAD_START"
            bid_code = BEN_BID_TO_ID.get(tok, 0)
            X[0, step_i, 33 + slot_i * 40 + bid_code] = 1.0
        bid_i += 4

    return X


class BENPyTorchBidder(nn.Module):
    """Pure-PyTorch clone of BEN's 3-layer LSTM+BatchNorm bidder (`model_version=3`).

    Implements `.actions(...)` matching `DecisionNet` so `research/team_match.py`
    and `BiddingArena` can spar directly against `BEN-21GF`.
    """

    def __init__(self, name: str = "BEN-21GF", ns_sys: float = 1.0, ew_sys: float = 1.0):
        super().__init__()
        self.name = name
        self.ns_sys = float(ns_sys)
        self.ew_sys = float(ew_sys)
        self.lstm0 = nn.LSTM(193, 128, batch_first=True)
        self.bn0 = nn.BatchNorm1d(128, eps=1e-3, momentum=0.01)
        self.lstm1 = nn.LSTM(128, 128, batch_first=True)
        self.bn1 = nn.BatchNorm1d(128, eps=1e-3, momentum=0.01)
        self.lstm2 = nn.LSTM(128, 128, batch_first=True)
        self.bn2 = nn.BatchNorm1d(128, eps=1e-3, momentum=0.01)
        self.head = nn.Linear(128, 40)
        self.eval()

    @torch.no_grad()
    def forward_seq(self, x_seq: torch.Tensor) -> torch.Tensor:
        """Run 3-layer LSTM + BatchNorm + softmax over sequence `(B, T, 193) -> (B, T, 40)`."""
        h, _ = self.lstm0(x_seq)
        h = self.bn0(h.transpose(1, 2)).transpose(1, 2)
        h, _ = self.lstm1(h)
        h = self.bn1(h.transpose(1, 2)).transpose(1, 2)
        h, _ = self.lstm2(h)
        h = self.bn2(h.transpose(1, 2)).transpose(1, 2)
        logits = self.head(h)
        return F.softmax(logits, dim=-1)

    @torch.no_grad()
    def bid_probs(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
    ) -> Dict[str, float]:
        """Return `{call_str: probability}` sorted descending over legal calls."""
        x = encode_ben_sequence(
            hand, history, my_seat, dealer, vuln,
            ns_sys=self.ns_sys, ew_sys=self.ew_sys,
        )
        probs = self.forward_seq(x)[0, -1]
        last_bid, x_ok, xx_ok = auction_legality_flags(list(history), my_seat, dealer)
        out: Dict[str, float] = {}
        for idx, tok in enumerate(BEN_ID_TO_BID):
            if idx < 2:
                continue
            call_str = f"{tok}T" if tok.endswith("N") else tok
            c_obj = parse_call(call_str)
            if is_call_legal(c_obj, last_bid, x_ok, xx_ok):
                out[call_str] = float(probs[idx].item())
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))

    @torch.no_grad()
    def actions(
        self,
        hand: Hand,
        history: List[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = 0,
    ) -> List[Call]:
        """Return top legal call(s) compatible with `BiddingArena` / `DecisionNet`."""
        ranked = self.bid_probs(hand, history, my_seat, dealer, vuln)
        if not ranked:
            return [Call(CallType.PASS)]
        top_str = next(iter(ranked))
        return [parse_call(top_str)]

    @classmethod
    def from_checkpoint(
        cls,
        pt_path: str,
        name: str = "BEN-21GF",
        ns_sys: float = 1.0,
        ew_sys: float = 1.0,
    ) -> "BENPyTorchBidder":
        model = cls(name=name, ns_sys=ns_sys, ew_sys=ew_sys)
        try:
            sd = torch.load(pt_path, map_location="cpu", weights_only=True)
        except TypeError:
            sd = torch.load(pt_path, map_location="cpu")
        model.load_state_dict(sd, strict=True)
        model.eval()
        return model
