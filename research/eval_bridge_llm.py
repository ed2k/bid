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
from bid.belief_bidder import BeliefStateBidder  # noqa: E402
from bid.brill import BrillClient  # noqa: E402
from bid.brill.convert import auction_ctx, parse_call, parse_card  # noqa: E402
from bid.bridge_llm import BridgeLLMAgent, best_device  # noqa: E402
from bid.bridge_llm_hybrid import BridgeLLMHybridAgent, _full_13_cards  # noqa: E402
from bid.dds import DDSolver  # noqa: E402
from bid.eval_vs_dds import build_deals, load_bidding_system  # noqa: E402
from bid.models import Call, CallType, Card, Hand, Seat, Strain  # noqa: E402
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

    def __init__(
        self,
        num_worlds: int = 6,
        seed: int = 2024,
        use_suitc: bool = True,
        use_quirk: bool = False,
        adaptive_worlds: bool = False,
        sd_evaluator: Optional[Any] = None,
        sd_lead_weight: float = 0.0,
        ben_split_engine: Optional[Any] = None,
        ben_bayes_beta: float = 0.0,
        ben_bayes_partner_only: bool = False,
        ben_play_prior: float = 0.0,
        ben_sd_blend: float = 0.0,
        use_dd_trap_fix: bool = True,
        two_phase_pimc: bool = False,
    ):
        self.num_worlds = int(num_worlds)
        self.seed = int(seed)
        self.use_suitc = bool(use_suitc)
        self.use_quirk = bool(use_quirk)
        self.adaptive_worlds = bool(adaptive_worlds)
        self.sd_evaluator = sd_evaluator
        self.sd_lead_weight = float(sd_lead_weight)
        self.ben_split_engine = ben_split_engine
        self.ben_bayes_beta = float(ben_bayes_beta)
        self.ben_bayes_partner_only = bool(ben_bayes_partner_only)
        self.ben_play_prior = float(ben_play_prior)
        self.ben_sd_blend = float(ben_sd_blend)
        self.use_dd_trap_fix = bool(use_dd_trap_fix)
        self.two_phase_pimc = bool(two_phase_pimc)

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
                ctx,
                num_worlds=self.num_worlds,
                seed=self.seed + len(played_list) * 19,
                use_suitc=self.use_suitc,
                use_quirk=self.use_quirk,
                adaptive_worlds=self.adaptive_worlds,
                sd_evaluator=self.sd_evaluator,
                sd_lead_weight=self.sd_lead_weight,
                ben_split_engine=self.ben_split_engine,
                ben_bayes_beta=self.ben_bayes_beta,
                ben_bayes_partner_only=self.ben_bayes_partner_only,
                ben_play_prior=self.ben_play_prior,
                ben_sd_blend=self.ben_sd_blend,
                use_dd_trap_fix=self.use_dd_trap_fix,
                two_phase_pimc=self.two_phase_pimc,
            )
            if res is not None and res.card in legal:
                return res.card, {"source": "hybrid_pimc"}

        return heuristic_choose_card(avail, trick, to_play, strain, declarer), {
            "source": "heuristic_fallback"
        }


class RemoteBrillBidder:
    """Adapter presenting live ``BrillClient.bid`` as a ``DecisionNet`` bidder."""

    def __init__(self, client: BrillClient, delay: float = 0.05):
        self.client = client
        self.delay = float(delay)
        self.name = "remote_brill"
        self.recorded_results: Dict[Tuple[str, str], Any] = {}

    def actions(
        self,
        hand: Any,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
    ) -> List[Call]:
        ctx_str = auction_ctx(history)
        res = self.client.bid(
            hand,
            ctx=ctx_str,
            seat=my_seat,
            dealer=dealer,
            vul=vuln,
        )
        if self.delay > 0 and self.client.cache_misses > 0:
            time.sleep(self.delay)
        if res is not None:
            self.recorded_results[(ctx_str, my_seat.name)] = res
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


class RemoteBrillPlayer:
    """Adapter calling live ``BrillClient.lead`` / ``BrillClient.play``."""

    def __init__(self, client: BrillClient, delay: float = 0.05):
        self.client = client
        self.delay = float(delay)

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
        played_cards = [c for _, c in played_list]
        played_by_seat: Dict[Seat, List[Card]] = {s: [] for s in Seat}
        for s, c in played_list:
            played_by_seat[s].append(c)

        avail = [c for c in hand if c not in set(played_by_seat[to_play])]
        _, trick = derive_play(played_cards, declarer, strain)
        legal = legal_cards(avail, trick)
        if len(legal) <= 1:
            return legal[0], {"source": "remote_brill_forced"}

        dummy_seat = declarer.partner
        actor = declarer if to_play == dummy_seat else to_play
        if to_play == dummy_seat:
            if dummy_cards is None:
                raise ValueError("RemoteBrillPlayer needs declarer cards when dummy plays")
            actor_full = _full_13_cards(dummy_cards, played_by_seat[declarer])
            dummy_full = _full_13_cards(avail, played_by_seat[dummy_seat])
        else:
            actor_full = _full_13_cards(avail, played_by_seat[actor])
            dummy_full = (
                _full_13_cards(dummy_cards, played_by_seat[dummy_seat])
                if dummy_cards is not None
                else None
            )

        try:
            if not played_list:
                res = self.client.lead(
                    Hand(actor_full),
                    ctx=auction_ctx(calls),
                    seat=actor,
                    dealer=dealer,
                    vul=vuln,
                )
            else:
                res = self.client.play(
                    Hand(actor_full),
                    played=played_cards,
                    dummy=Hand(dummy_full) if dummy_full is not None else None,
                    ctx=auction_ctx(calls),
                    seat=actor,
                    dealer=dealer,
                    vul=vuln,
                )
            if self.delay > 0:
                time.sleep(self.delay)
            card = parse_card(res.card)
            if card in legal:
                return card, {"source": "remote_brill"}
            print(
                f"  [warn] remote_brill returned illegal {card} vs {legal}; fallback",
                file=sys.stderr,
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            print(
                f"  [warn] remote_brill play error ({exc}); fallback",
                file=sys.stderr,
                flush=True,
            )

        return heuristic_choose_card(avail, trick, to_play, strain, declarer), {
            "source": "remote_brill_fallback"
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
    from bid.bid_result import check_auction_consistency

    ar = arena or BiddingArena(deterministic=True)
    calls, dd_ns_score = ar.play_board(deal, ns_bidder, ew_bidder)

    def _explanations_for_side(bidder: Any, seats_set: Tuple[Seat, ...]) -> Optional[List[Any]]:
        rec = getattr(bidder, "recorded_results", None)
        if not rec:
            return None
        out_exps: List[Any] = [None] * len(calls)
        for i in range(len(calls)):
            s = Seat((deal.dealer.value + i) % 4)
            if s in seats_set:
                out_exps[i] = rec.get((auction_ctx(calls[:i]), s.name))
        return out_exps

    ew_exps = _explanations_for_side(ew_bidder, (Seat.EAST, Seat.WEST))
    ns_exps = _explanations_for_side(ns_bidder, (Seat.NORTH, Seat.SOUTH))
    ew_consistency = check_auction_consistency(
        deal.hands, calls, dealer=deal.dealer, vuln=deal.vuln,
        explanations=ew_exps, seats=(Seat.EAST, Seat.WEST), hcp_slack=1,
    ).to_dict()
    ns_consistency = check_auction_consistency(
        deal.hands, calls, dealer=deal.dealer, vuln=deal.vuln,
        explanations=ns_exps, seats=(Seat.NORTH, Seat.SOUTH), hcp_slack=1,
    ).to_dict()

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
            "ew_consistency": ew_consistency,
            "ns_consistency": ns_consistency,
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
        "ew_consistency": ew_consistency,
        "ns_consistency": ns_consistency,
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


def _fmt_con(room: Dict[str, Any]) -> str:
    con = room.get("contract")
    if con is None:
        return "PASS"
    lvl, st, decl, dbl = con
    st_ch = ("C", "D", "H", "S", "NT")[int(st.value)]
    x_s = "XX" if dbl == 2 else ("X" if dbl == 1 else "")
    return f"{lvl}{st_ch}{x_s}({decl.name[0]})"


def evaluate_duplicate_match(
    deals: Sequence[Any],
    cand_bidder: Any,
    cand_player: Any,
    base_bidder: Any,
    base_player: Any,
    verbose_boards: bool = False,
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

    opp_cons_checked = 0
    opp_cons_ok = 0
    opp_cons_issues = 0
    for idx, deal in enumerate(deals, start=1):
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
        closed_res = rec["closed"]
        for side_c in (open_res.get("ew_consistency"), closed_res.get("ns_consistency")):
            if side_c:
                opp_cons_checked += int(side_c.get("total_calls_checked", 0))
                opp_cons_ok += int(side_c.get("consistent_calls", 0))
                opp_cons_issues += len(side_c.get("issues", []))
        if verbose_boards:
            print(
                f"  bd {idx:2d} | open={_fmt_con(open_res):<8} "
                f"({open_res['realized_tricks']:2d}/{open_res['dd_tricks']:2d} trk, ns={open_res['ns_score']:+5d}) | "
                f"closed={_fmt_con(closed_res):<8} "
                f"({closed_res['realized_tricks']:2d}/{closed_res['dd_tricks']:2d} trk, ns={closed_res['ns_score']:+5d}) | "
                f"bid_imp={rec['dd_bid_imp']:+3d} play_imp={imp - rec['dd_bid_imp']:+3d} tot_imp={imp:+3d}",
                flush=True,
            )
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
        "opp_consistency_rate": (
            opp_cons_ok / opp_cons_checked if opp_cons_checked > 0 else 1.0
        ),
        "opp_consistency_calls": opp_cons_checked,
        "opp_consistency_issues": opp_cons_issues,
        "elapsed_sec": round(time.time() - t0, 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Duplicate IMP evaluation for BridgeLLM")
    ap.add_argument("--candidate", choices=("llm", "belief-tdsl"), default="llm")
    ap.add_argument("--ckpt", default=None, help="Path to trained BridgeLLM checkpoint")
    ap.add_argument(
        "--fallback-bidder",
        choices=("none", "llm", "llm-hybrid", "bayes"),
        default="none",
        help="Optional fallback bidder when --candidate belief-tdsl has no matching TDSL rule",
    )
    ap.add_argument("--boards", type=int, default=32)
    ap.add_argument("--seed", type=int, default=777)
    ap.add_argument("--tdsl", default=os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl"))
    ap.add_argument("--baseline", choices=("tdsl", "remote-brill"), default="tdsl")
    ap.add_argument("--brill-cache", default=os.path.join(REPO_ROOT, "data", "brill_full_match_cache.json"))
    ap.add_argument("--delay", type=float, default=0.05)
    ap.add_argument("--mode", choices=("neural", "hybrid", "both"), default="both")
    ap.add_argument(
        "--play-agent",
        choices=("auto", "hybrid", "llm-hybrid", "heuristic"),
        default="auto",
        help="Card player for --candidate belief-tdsl (auto follows --mode)",
    )
    ap.add_argument("--baseline-play", choices=("heuristic", "hybrid"), default="heuristic")
    ap.add_argument("--hybrid-worlds", type=int, default=6)
    ap.add_argument("--use-suitc", action="store_true",
                    help="Enable SuitC single-dummy suit-combination advisor for declarer leads in HybridPlayPlayer")
    ap.add_argument("--use-quirk", action="store_true",
                    help="Enable QUIRK Pareto-front lookahead on declarer leads in HybridPlayPlayer")
    ap.add_argument("--adaptive-worlds", action="store_true",
                    help="Scale PIMC worlds to >=24 on early tricks of 3NT/slam contracts for count rectification")
    ap.add_argument("--base-worlds", type=int, default=None,
                    help="PIMC worlds for baseline hybrid player (defaults to --hybrid-worlds)")
    ap.add_argument("--oversample-mult", type=int, default=1)
    ap.add_argument("--belief-beta", type=float, default=0.0)
    ap.add_argument("--bayes-bid-beta", type=float, default=0.0,
                    help="Generative Bayes' rule bid log-likelihood weight for world reweighting (0 disables)")
    ap.add_argument("--bayes-max-ply", type=int, default=8,
                    help="Max played-card ply at which Bayes reweighting runs during play (<0 = all plies)")
    ap.add_argument("--jepa-beta", type=float, default=0.0,
                    help="Joint 4-hand JEPA deal-embedding similarity weight for PIMC world reweighting (0 disables)")
    default_sd_ckpt = os.path.join(REPO_ROOT, "data", "ben_sd_lead.pt")
    default_sd_ckpt = default_sd_ckpt if os.path.exists(default_sd_ckpt) else None
    ap.add_argument("--sd-ckpt", default=default_sd_ckpt,
                    help="Path to BEN Single-Dummy checkpoint (default: data/ben_sd_lead.pt if present; 'none' disables)")
    ap.add_argument("--sd-blend", type=float, default=1.0,
                    help="Blend weight of SD vs DD EV in bid rollouts (1.0 = pure SD, 0.0 = pure DD)")
    ap.add_argument("--sd-lead-weight", type=float, default=0.5,
                    help="Weight for SD opening-lead bonus at ply 0 (default: 0.5; 0 disables)")
    ap.add_argument("--ben-split-ckpt", default=None,
                    help="Optional path to BEN-style split models bundle (data/ben_split_v1.pt)")
    ap.add_argument("--ben-bayes-beta", type=float, default=0.0,
                    help="Fast BENBidderLSTM Bayes auction-likelihood world reweighting beta (0 disables)")
    ap.add_argument("--ben-bayes-partner-only", action="store_true",
                    help="Score only partner's bids in BENBidderLSTM Bayes reweighting (MicroBridge Team Match mode)")
    ap.add_argument("--two-phase-pimc", action="store_true",
                    help="Enable MicroBridge two-phase PIMC pruning + USEINFO=0 stress-test")
    ap.add_argument("--no-dd-trap-fix", action="store_true",
                    help="Disable MicroBridge two-way finesse alternating-side penalty")
    ap.add_argument("--ben-play-prior", type=float, default=0.0,
                    help="Split BENPlayMLP utility tie-break weight inside HybridPlayPlayer (0 disables)")
    ap.add_argument("--ben-sd-blend", type=float, default=0.0,
                    help="Blend weight for 2-ply Single-Dummy lookahead (BENPlayMLP + BENMidSDMLP) on ply<36 (0 disables)")
    ap.add_argument("--prior-weight", type=float, default=0.0)
    ap.add_argument("--entropy-threshold", type=float, default=0.0)
    ap.add_argument("--bid-worlds", type=int, default=0,
                    help="Sampled worlds for entropy-gated top-K EV bid rollout (0 disables)")
    ap.add_argument("--bid-top-k", type=int, default=3,
                    help="Top neural candidate bids to roll out when --bid-worlds > 0")
    ap.add_argument("--bid-entropy-threshold", type=float, default=0.35,
                    help="Policy entropy gate below which confident bids bypass EV rollout")
    ap.add_argument("--verbose-boards", action="store_true")
    ap.add_argument("--device", default="auto")
    args = ap.parse_args()

    if args.candidate == "llm" and not args.ckpt:
        raise ValueError("--ckpt is required when --candidate llm")

    dev = best_device() if args.device == "auto" else args.device
    deals = build_deals(args.boards, seed=args.seed, include_stratified=False)
    base_w = args.hybrid_worlds if args.base_worlds is None else args.base_worlds
    sd_evaluator: Optional[Any] = None
    if args.sd_ckpt and str(args.sd_ckpt).strip().lower() != "none":
        from bid.single_dummy_nn import SingleDummyContractEvaluator
        sd_evaluator = SingleDummyContractEvaluator.from_checkpoint(args.sd_ckpt, device=dev)
    ben_split_engine: Optional[Any] = None
    if args.ben_split_ckpt and str(args.ben_split_ckpt).strip().lower() != "none":
        from bid.ben_split_models import BENSplitEngine
        ben_split_engine = BENSplitEngine.from_checkpoint(args.ben_split_ckpt, device=dev)

    brill_client: Optional[BrillClient] = None
    if args.baseline == "remote-brill":
        brill_client = BrillClient(cache_path=args.brill_cache)
        base_bidder = RemoteBrillBidder(client=brill_client, delay=args.delay)
        base_player = RemoteBrillPlayer(client=brill_client, delay=args.delay)
        base_label = "RemoteBrill"
    else:
        base_bidder = load_bidding_system(args.tdsl)
        base_player = (
            HybridPlayPlayer(num_worlds=base_w)
            if args.baseline_play == "hybrid"
            else HeuristicPlayPlayer()
        )
        base_label = f"TreeDSL+{args.baseline_play}"

    try:
        if args.candidate == "belief-tdsl":
            neural_agent_shared: Optional[BridgeLLMAgent] = None
            llm_hybrid_shared: Optional[BridgeLLMHybridAgent] = None

            def _get_neural() -> BridgeLLMAgent:
                nonlocal neural_agent_shared
                if neural_agent_shared is None:
                    if not args.ckpt:
                        raise ValueError("--ckpt is required for llm/llm-hybrid fallback or --play-agent llm-hybrid")
                    neural_agent_shared = BridgeLLMAgent.from_checkpoint(args.ckpt, device=dev)
                return neural_agent_shared

            def _get_llm_hybrid() -> BridgeLLMHybridAgent:
                nonlocal llm_hybrid_shared
                if llm_hybrid_shared is None:
                    cont = (
                        BeliefStateBidder(args.tdsl, fallback_bidder=_get_neural())
                        if args.bid_worlds > 0
                        else None
                    )
                    llm_hybrid_shared = BridgeLLMHybridAgent(
                        neural=_get_neural(),
                        num_worlds=args.hybrid_worlds,
                        oversample_mult=args.oversample_mult,
                        belief_beta=args.belief_beta,
                        bayes_bid_beta=args.bayes_bid_beta,
                        bayes_max_ply=args.bayes_max_ply,
                        jepa_beta=args.jepa_beta,
                        prior_weight=args.prior_weight,
                        entropy_threshold=args.entropy_threshold,
                        bid_worlds=args.bid_worlds,
                        bid_top_k=args.bid_top_k,
                        bid_entropy_threshold=args.bid_entropy_threshold,
                        continuation_bidder=cont,
                        sd_evaluator=sd_evaluator,
                        sd_blend=args.sd_blend,
                        sd_lead_weight=args.sd_lead_weight,
                        use_suitc=args.use_suitc,
                        use_quirk=args.use_quirk,
                        adaptive_worlds=args.adaptive_worlds,
                    )
                return llm_hybrid_shared

            fb_bidder: Optional[Any] = None
            if args.fallback_bidder == "llm":
                fb_bidder = _get_neural()
            elif args.fallback_bidder == "llm-hybrid":
                fb_bidder = _get_llm_hybrid()
            elif args.fallback_bidder == "bayes":
                from bid.bayesian_search import BayesianSingleDummyBidder
                fb_bidder = BayesianSingleDummyBidder(
                    args.tdsl, num_worlds=max(8, args.hybrid_worlds), pool_size=80
                )
            cand_bidder = BeliefStateBidder(args.tdsl, fallback_bidder=fb_bidder)

            play_choice = args.play_agent
            if play_choice == "auto":
                play_choice = "hybrid" if args.mode in ("hybrid", "both") else "heuristic"
            if play_choice == "llm-hybrid":
                cand_player: Any = _get_llm_hybrid()
                p_tag = "llm-hybrid"
            elif play_choice == "hybrid":
                cand_player = HybridPlayPlayer(
                    num_worlds=args.hybrid_worlds,
                    use_suitc=args.use_suitc,
                    use_quirk=args.use_quirk,
                    adaptive_worlds=args.adaptive_worlds,
                    sd_evaluator=sd_evaluator,
                    sd_lead_weight=args.sd_lead_weight,
                    ben_split_engine=ben_split_engine,
                    ben_bayes_beta=args.ben_bayes_beta,
                    ben_bayes_partner_only=args.ben_bayes_partner_only,
                    ben_play_prior=args.ben_play_prior,
                    ben_sd_blend=args.ben_sd_blend,
                    use_dd_trap_fix=not args.no_dd_trap_fix,
                    two_phase_pimc=args.two_phase_pimc,
                )
                tags = ["hybrid"]
                if args.use_quirk:
                    tags.append("quirk")
                if args.adaptive_worlds:
                    tags.append("adapt")
                if args.use_suitc:
                    tags.append("suitc")
                if args.two_phase_pimc:
                    tags.append("2ph")
                if args.no_dd_trap_fix:
                    tags.append("notrap")
                if sd_evaluator is not None and args.sd_lead_weight > 0.0:
                    tags.append(f"sd{args.sd_lead_weight:g}")
                if ben_split_engine is not None and args.ben_bayes_beta > 0.0:
                    tags.append(
                        f"benb{args.ben_bayes_beta:g}{'p' if args.ben_bayes_partner_only else ''}"
                    )
                if ben_split_engine is not None and args.ben_play_prior > 0.0:
                    tags.append(f"benp{args.ben_play_prior:g}")
                if ben_split_engine is not None and args.ben_sd_blend > 0.0:
                    tags.append(f"bensd{args.ben_sd_blend:g}")
                p_tag = "+".join(tags)
            else:
                cand_player = HeuristicPlayPlayer()
                p_tag = "heuristic"

            res = evaluate_duplicate_match(
                deals=deals,
                cand_bidder=cand_bidder,
                cand_player=cand_player,
                base_bidder=base_bidder,
                base_player=base_player,
                verbose_boards=args.verbose_boards,
            )
            fb_tag = f"+fb:{args.fallback_bidder}(n={cand_bidder.fallback_bid_count})" if fb_bidder is not None else ""
            print(
                f"[belief-tdsl{fb_tag}+{p_tag} vs {base_label}] "
                f"boards={res['boards']} | mean_imp={res['mean_imp']:+.2f} "
                f"(tot={res['total_imp']:+d}, W/L/T={res['wins']}/{res['losses']}/{res['ties']}) | "
                f"dd_bid_imp={res['mean_dd_bid_imp']:+.2f} | "
                f"decl_trk_diff={res['mean_cand_decl_trick_diff']:+.2f} "
                f"def_trk_saved={res['mean_cand_def_trick_saved']:+.2f} | "
                f"{res['elapsed_sec']}s"
            )
            return 0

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
                    bayes_bid_beta=args.bayes_bid_beta,
                    bayes_max_ply=args.bayes_max_ply,
                    jepa_beta=args.jepa_beta,
                    prior_weight=args.prior_weight,
                    entropy_threshold=args.entropy_threshold,
                    bid_worlds=args.bid_worlds,
                    bid_top_k=args.bid_top_k,
                    bid_entropy_threshold=args.bid_entropy_threshold,
                    sd_evaluator=sd_evaluator,
                    sd_blend=args.sd_blend,
                    sd_lead_weight=args.sd_lead_weight,
                )
            )
            res = evaluate_duplicate_match(
                deals=deals,
                cand_bidder=cand,
                cand_player=cand,
                base_bidder=base_bidder,
                base_player=base_player,
                verbose_boards=args.verbose_boards,
            )
            print(
                f"[{m:<6} vs {base_label}] "
                f"boards={res['boards']} | mean_imp={res['mean_imp']:+.2f} "
                f"(tot={res['total_imp']:+d}, W/L/T={res['wins']}/{res['losses']}/{res['ties']}) | "
                f"dd_bid_imp={res['mean_dd_bid_imp']:+.2f} | "
                f"decl_trk_diff={res['mean_cand_decl_trick_diff']:+.2f} "
                f"def_trk_saved={res['mean_cand_def_trick_saved']:+.2f} | "
                f"{res['elapsed_sec']}s"
            )
    finally:
        if brill_client is not None:
            brill_client.flush_cache()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
