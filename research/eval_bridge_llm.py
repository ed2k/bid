#!/usr/bin/env python3
"""Two-table duplicate IMP evaluation for BridgeLLM (neural & hybrid) vs baselines."""
from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bid.arena import BiddingArena  # noqa: E402
from bid.bridge_llm import BridgeLLMAgent, best_device  # noqa: E402
from bid.bridge_llm_hybrid import BridgeLLMHybridAgent  # noqa: E402
from bid.dds import DDSolver  # noqa: E402
from bid.eval_vs_dds import build_deals, load_bidding_system  # noqa: E402
from bid.models import Call, Card, Seat, Strain  # noqa: E402
from bid.play_hybrid import PlayContext, choose_card as hybrid_choose_card, completed_tricks  # noqa: E402
from bid.scoring import Vulnerability, calculate_contract_score, score_to_imp  # noqa: E402
from bid.seat_api import choose_card as heuristic_choose_card, contract_of, derive_play, legal_cards  # noqa: E402


class HeuristicPlayPlayer:
    """Fast legal heuristic card player using ``bid.seat_api.choose_card``."""

    def choose_card(
        self,
        hand: Sequence[Card],
        played: Sequence[Tuple[Seat, Card]],
        calls: Sequence[Call],
        to_play: Seat,
        dealer: Seat,
        declarer: Seat,
        level: int,
        strain: Strain,
        doubled: int = 0,
        vuln: int = 0,
        dummy_cards: Optional[Sequence[Card]] = None,
        viewer: Optional[Seat] = None,
    ) -> Tuple[Card, Dict[str, Any]]:
        played_list = list(played)
        _, trick = derive_play([c for _, c in played_list], declarer, strain)
        played_here = {c for s, c in played_list if s == to_play}
        avail = [c for c in hand if c not in played_here]
        card = heuristic_choose_card(avail, trick, to_play, strain, declarer)
        return card, {"source": "heuristic"}


class HybridPlayPlayer:
    """Likelihood-weighted PIMC + DDS card player (``bid.play_hybrid``)."""

    def __init__(self, num_worlds: int = 6, seed: int = 2024):
        self.num_worlds = int(num_worlds)
        self.seed = int(seed)

    def choose_card(
        self,
        hand: Sequence[Card],
        played: Sequence[Tuple[Seat, Card]],
        calls: Sequence[Call],
        to_play: Seat,
        dealer: Seat,
        declarer: Seat,
        level: int,
        strain: Strain,
        doubled: int = 0,
        vuln: int = 0,
        dummy_cards: Optional[Sequence[Card]] = None,
        viewer: Optional[Seat] = None,
    ) -> Tuple[Card, Dict[str, Any]]:
        played_list = list(played)
        played_by_seat: Dict[Seat, List[Card]] = {s: [] for s in Seat}
        for s, c in played_list:
            played_by_seat[s].append(c)

        avail = [c for c in hand if c not in set(played_by_seat[to_play])]
        _, trick = derive_play([c for _, c in played_list], declarer, strain)
        legal = legal_cards(avail, trick)
        if len(legal) <= 1:
            return legal[0], {"source": "hybrid_forced"}

        def _full13(vis: Sequence[Card], p_list: Sequence[Card]) -> List[Card]:
            out: List[Card] = []
            seen = set()
            for c in list(p_list) + list(vis):
                if c not in seen:
                    out.append(c)
                    seen.add(c)
            return out

        known_hands: Dict[Seat, List[Card]] = {}
        full_self = _full13(avail, played_by_seat[to_play])
        if len(full_self) == 13:
            known_hands[to_play] = full_self
            dummy_seat = declarer.partner
            other_seat = declarer if to_play == dummy_seat else (
                dummy_seat if (len(played_list) > 0 or to_play == declarer) else None
            )
            if other_seat is not None and dummy_cards is not None:
                full_other = _full13(dummy_cards, played_by_seat[other_seat])
                if len(full_other) == 13:
                    known_hands[other_seat] = full_other

        if known_hands:
            ctx = PlayContext(
                known_hands=known_hands,
                to_play=to_play,
                level=level,
                strain=strain,
                declarer=declarer,
                doubled=doubled,
                vuln=vuln,
                calls=list(calls),
                dealer=dealer,
                played=played_list,
                trick=trick,
            )
            res = hybrid_choose_card(
                ctx, num_worlds=self.num_worlds, seed=self.seed + len(played_list) * 19
            )
            if res is not None and res.card in legal:
                return res.card, {"source": "hybrid_pimc"}

        return heuristic_choose_card(avail, trick, to_play, strain, declarer), {
            "source": "heuristic_fallback"
        }


def play_full_board(
    deal: Any,
    ns_bidder: Any,
    ew_bidder: Any,
    ns_player: Any,
    ew_player: Any,
    arena: Optional[BiddingArena] = None,
) -> Dict[str, Any]:
    """Play a complete board (Auction + 52-card play) and score NS duplicate points."""
    ar = arena or BiddingArena(deterministic=True)
    calls, dd_ns_score = ar.play_board(deal, ns_bidder, ew_bidder)
    con = contract_of(calls, deal.dealer, deal.vuln)
    if con is None:
        return {
            "calls": calls,
            "contract": None,
            "declarer": None,
            "ns_score": 0,
            "dd_ns_score": 0,
            "realized_tricks": 0,
            "dd_tricks": 0,
            "played": [],
        }

    level, strain, declarer, doubled = con
    dummy_seat = declarer.partner
    hands_rem: Dict[Seat, List[Card]] = {s: list(deal.hands[s].cards) for s in Seat}
    played: List[Tuple[Seat, Card]] = []
    played_cards: List[Card] = []

    for _ in range(52):
        to_play, trick = derive_play(played_cards, declarer, strain)
        actor_player = ns_player if to_play in (Seat.NORTH, Seat.SOUTH) else ew_player
        shown_dummy: Optional[List[Card]] = None
        if to_play == dummy_seat:
            shown_dummy = list(deal.hands[declarer].cards)
        elif len(played) > 0:
            shown_dummy = list(deal.hands[dummy_seat].cards)

        card, _ = actor_player.choose_card(
            hand=hands_rem[to_play],
            played=played,
            calls=calls,
            to_play=to_play,
            dealer=deal.dealer,
            declarer=declarer,
            level=level,
            strain=strain,
            doubled=doubled,
            vuln=deal.vuln,
            dummy_cards=shown_dummy,
        )
        legal = legal_cards(hands_rem[to_play], trick)
        if card not in legal:
            raise ValueError(f"Illegal play {card} by {to_play.name}; legal={legal}")

        hands_rem[to_play].remove(card)
        played.append((to_play, card))
        played_cards.append(card)

    realized_tricks = completed_tricks(played, strain, declarer)
    dd_tricks = int(DDSolver.get_tricks(deal, strain, declarer))
    is_vul = Vulnerability.is_vulnerable(deal.vuln, declarer)
    decl_score = calculate_contract_score(
        level=level,
        strain=strain,
        doubled=doubled,
        is_vulnerable=is_vul,
        tricks_taken=realized_tricks,
    )
    ns_score = decl_score if declarer in (Seat.NORTH, Seat.SOUTH) else -decl_score
    return {
        "calls": calls,
        "contract": con,
        "declarer": declarer,
        "ns_score": int(ns_score),
        "dd_ns_score": int(round(dd_ns_score)),
        "realized_tricks": int(realized_tricks),
        "dd_tricks": int(dd_tricks),
        "played": played,
    }


def play_duplicate_board(
    deal: Any,
    cand_bidder: Any,
    cand_player: Any,
    base_bidder: Any,
    base_player: Any,
    arena: Optional[BiddingArena] = None,
) -> Dict[str, Any]:
    """Play Open (Cand NS vs Base EW) and Closed (Base NS vs Cand EW) rooms."""
    ar = arena or BiddingArena(deterministic=True)
    open_res = play_full_board(deal, cand_bidder, base_bidder, cand_player, base_player, arena=ar)
    closed_res = play_full_board(deal, base_bidder, cand_bidder, base_player, cand_player, arena=ar)
    par_score, _ = DDSolver.calculate_par(deal, deal.vuln)

    cand_imp = score_to_imp(open_res["ns_score"] - closed_res["ns_score"])
    dd_bid_imp = score_to_imp(open_res["dd_ns_score"] - closed_res["dd_ns_score"])
    return {
        "open": open_res,
        "closed": closed_res,
        "par_score": int(par_score),
        "cand_imp": int(cand_imp),
        "dd_bid_imp": int(dd_bid_imp),
    }


def evaluate_duplicate_match(
    deals: Sequence[Any],
    cand_bidder: Any,
    cand_player: Any,
    base_bidder: Any,
    base_player: Any,
) -> Dict[str, Any]:
    """Run a duplicate match across ``deals`` and aggregate IMP & trick metrics."""
    t0 = time.time()
    arena = BiddingArena(deterministic=True)
    total_imp = 0
    total_dd_bid_imp = 0
    open_par_regret = 0.0
    decl_trick_diffs: List[int] = []
    def_trick_diffs: List[int] = []
    wins = 0
    losses = 0
    ties = 0

    for deal in deals:
        rec = play_duplicate_board(
            deal, cand_bidder, cand_player, base_bidder, base_player, arena=arena
        )
        imp = rec["cand_imp"]
        total_imp += imp
        total_dd_bid_imp += rec["dd_bid_imp"]
        if imp > 0:
            wins += 1
        elif imp < 0:
            losses += 1
        else:
            ties += 1

        open_res = rec["open"]
        open_par_regret += float(open_res["dd_ns_score"] - rec["par_score"])
        if open_res["contract"] is not None:
            diff = open_res["realized_tricks"] - open_res["dd_tricks"]
            if open_res["declarer"] in (Seat.NORTH, Seat.SOUTH):
                decl_trick_diffs.append(diff)
            else:
                # Negative diff means defenders held declarer below DD
                def_trick_diffs.append(-diff)

    n = max(1, len(deals))
    return {
        "boards": len(deals),
        "total_imp": total_imp,
        "mean_imp": total_imp / n,
        "mean_dd_bid_imp": total_dd_bid_imp / n,
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "mean_open_par_regret": open_par_regret / n,
        "mean_cand_decl_trick_diff": (
            sum(decl_trick_diffs) / len(decl_trick_diffs) if decl_trick_diffs else 0.0
        ),
        "mean_cand_def_trick_saved": (
            sum(def_trick_diffs) / len(def_trick_diffs) if def_trick_diffs else 0.0
        ),
        "elapsed_sec": round(time.time() - t0, 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Duplicate IMP evaluation for BridgeLLM")
    ap.add_argument("--ckpt", required=True, help="Path to trained BridgeLLM checkpoint")
    ap.add_argument("--boards", type=int, default=32)
    ap.add_argument("--seed", type=int, default=777)
    ap.add_argument("--tdsl", default=os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"))
    ap.add_argument("--mode", choices=("neural", "hybrid", "both"), default="both")
    ap.add_argument("--baseline-play", choices=("heuristic", "hybrid"), default="heuristic")
    ap.add_argument("--hybrid-worlds", type=int, default=6)
    ap.add_argument("--oversample-mult", type=int, default=3)
    ap.add_argument("--belief-beta", type=float, default=0.35)
    ap.add_argument("--prior-weight", type=float, default=2.0)
    ap.add_argument("--entropy-threshold", type=float, default=0.0)
    ap.add_argument("--device", default="auto")
    args = ap.parse_args()

    dev = best_device() if args.device == "auto" else args.device
    deals = build_deals(args.boards, seed=args.seed, include_stratified=False)
    base_bidder = load_bidding_system(args.tdsl)
    base_player = (
        HybridPlayPlayer(num_worlds=args.hybrid_worlds)
        if args.baseline_play == "hybrid"
        else HeuristicPlayPlayer()
    )

    modes = ["neural", "hybrid"] if args.mode == "both" else [args.mode]
    neural_agent = BridgeLLMAgent.from_checkpoint(args.ckpt, device=dev)

    for m in modes:
        cand = (
            neural_agent
            if m == "neural"
            else BridgeLLMHybridAgent(
                neural=neural_agent,
                num_worlds=args.hybrid_worlds,
                oversample_mult=args.oversample_mult,
                belief_beta=args.belief_beta,
                prior_weight=args.prior_weight,
                entropy_threshold=args.entropy_threshold,
            )
        )
        res = evaluate_duplicate_match(
            deals=deals,
            cand_bidder=cand,
            cand_player=cand,
            base_bidder=base_bidder,
            base_player=base_player,
        )
        print(
            f"[{m:<6} vs TreeDSL+{args.baseline_play}] "
            f"boards={res['boards']} | mean_imp={res['mean_imp']:+.2f} "
            f"(tot={res['total_imp']:+d}, W/L/T={res['wins']}/{res['losses']}/{res['ties']}) | "
            f"dd_bid_imp={res['mean_dd_bid_imp']:+.2f} | "
            f"decl_trk_diff={res['mean_cand_decl_trick_diff']:+.2f} "
            f"def_trk_saved={res['mean_cand_def_trick_saved']:+.2f} | "
            f"{res['elapsed_sec']}s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
