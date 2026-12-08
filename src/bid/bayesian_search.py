"""Program 4: Test-Time Bayesian Single-Dummy Rollout Search (`BayesianSingleDummyBidder`).

Combines `DiffDSLNet` symbolic rule candidates with:
  1. Auction-Consistent Bayesian World Sampling (`K` unseen 39-card deals
     guided by 3-seat `seat_belief_net`, constructive AK-first dealing,
     RKCB ace/queen constraints, and partner/opponent-separated policy replay).
  2. Vectorized `BatchedAuctionEnv` continuation rollouts + exact 20-entry
     Double-Dummy (`DDSolver`) comparison with BEN-style rollout debiasing
     (penalty-`X` top-quartile trim, doubled-down passout guard, and level >= 5
     prior-bonus disabling) + posterior-weighted field round-robin IMP scoring.
  3. 100% Explainable Bid Output (`BidExplanation`) preserving the winning rule
     trace and attaching quantitative Single-Dummy EV (`E[ΔIMP]`).
"""
from __future__ import annotations

import json
import math
import os
import random
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

import torch

from bid import tensor_arena as ga
from bid.belief_bidder import BeliefStateBidder
from bid.belief_state import AuctionBeliefState
from bid.dds import DDSolver
from bid.decision_net import DecisionNet, DecisionNetRule
from bid.diff_dsl_net import AtomTrace, BidExplanation, DiffDSLNet
from bid.epbot_adapter import EPBotAdapter, hand_satisfies_rkcb
from bid.opp_policy_nn import OpponentPolicyNet, extract_recent_calls
from bid.single_dummy_nn import SingleDummyContractEvaluator
from bid.eval_vs_dds import load_decision_net_dsl, parse_call
from bid.tree_dsl import TreeDSL, load_tree_dsl
from bid.tree_gpu import TensorTreeDecisionNet
from bid.features import BridgeFeatures
from bid.models import (
    Call,
    CallType,
    Card,
    Hand,
    MAX_AUCTION_CALLS,
    Rank,
    Seat,
    Strain,
    Suit,
    auction_legality_flags,
    is_call_legal,
)
from bid.sampling import Deal
from bid.scoring import Vulnerability


def compute_weighted_round_robin_imps(
    cand_scores: Sequence[torch.Tensor],
    weights: Optional[torch.Tensor] = None,
) -> List[float]:
    """Posterior-weighted all-pairs round-robin IMP score per candidate
    (mirrors `../ben/src/calculate.py::_round_robin_score`).
    """
    m = len(cand_scores)
    if m == 0:
        return []
    if m == 1:
        return [0.0]

    scores_mat = torch.stack([s.to(torch.float32) for s in cand_scores], dim=0)  # (M, K)
    k_cnt = scores_mat.shape[1]
    if weights is None:
        w = torch.full((k_cnt,), 1.0 / max(1, k_cnt), dtype=torch.float32, device=scores_mat.device)
    else:
        w = weights.to(dtype=torch.float32, device=scores_mat.device).clamp(min=0.0)
        w_sum = float(w.sum().item())
        w = (w / w_sum) if w_sum > 1e-8 else torch.full_like(w, 1.0 / max(1, k_cnt))

    diff = scores_mat[:, None, :] - scores_mat[None, :, :]  # (M, M, K)
    signed = ga.points_to_imps_tensor(diff.reshape(-1)).reshape(m, m, k_cnt).to(torch.float32)
    eye = torch.eye(m, dtype=torch.bool, device=scores_mat.device).unsqueeze(-1)
    signed = signed.masked_fill(eye, 0.0)
    per_pair_w = (signed * w.view(1, 1, k_cnt)).sum(dim=-1)  # (M, M)
    rr = per_pair_w.sum(dim=1) / float(m - 1)
    return [float(x) for x in rr.tolist()]


class BayesianSingleDummyBidder:
    """Neuro-Symbolic `DiffDSLNet` enhanced with BEN-informed Test-Time Bayesian
    Single-Dummy Rollout Search.
    """

    def __init__(
        self,
        dsl_or_net: Union[str, DecisionNet, DiffDSLNet, TreeDSL],
        num_worlds: int = 20,
        pool_size: int = 240,
        min_imp_margin: float = 1.65,
        min_t_stat: float = 1.45,
        seed: int = 42,
        device: Union[str, torch.device] = "cpu",
        weights_path: Optional[str] = None,
        opp_dsl_or_net: Optional[Union[str, DecisionNet, DiffDSLNet, TreeDSL]] = "auto",
        min_sample_quality: float = 0.18,
        adjust_x_trim_frac: float = 0.25,
        epbot_adapter: Optional[EPBotAdapter] = None,
        eval_mode: str = "hybrid",
        sd_weights_path: Optional[str] = None,
        use_comp_constraints: bool = False,
        use_opp_nn: bool = False,
        opp_nn_rollout: bool = False,
        enable_early_comp_search: bool = False,
        use_belief_state: bool = False,
        use_belief_bidder: bool = False,
        belief_rule_flags: Optional[Dict[str, bool]] = None,
        use_belief_search: bool = False,
        use_belief_rollouts: bool = False,
        belief_rollout_stage_b_only: bool = True,
    ):
        repo_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.device = torch.device(device)
        self.tree_dsl: Optional[TreeDSL] = None
        if isinstance(dsl_or_net, TreeDSL) or (
            isinstance(dsl_or_net, str) and dsl_or_net.lower().endswith(".tdsl")
        ):
            self.tree_dsl = (
                dsl_or_net
                if isinstance(dsl_or_net, TreeDSL)
                else load_tree_dsl(dsl_or_net)
            )
            if self.tree_dsl.fallback_net is not None:
                self.decision_net = self.tree_dsl.fallback_net
            else:
                empty_net = DecisionNet(name=self.tree_dsl.name)
                empty_net.add_rule(DecisionNetRule("FALLBACK_PASS", Call(CallType.PASS), []))
                self.decision_net = empty_net
            self.diff_net = DiffDSLNet(self.decision_net, device=device)
        elif isinstance(dsl_or_net, DiffDSLNet):
            self.diff_net = dsl_or_net
            self.decision_net = dsl_or_net.to_decision_net()
        elif isinstance(dsl_or_net, DecisionNet):
            self.decision_net = dsl_or_net
            self.diff_net = DiffDSLNet(dsl_or_net, device=device)
        else:
            self.decision_net = load_decision_net_dsl(dsl_or_net)
            self.diff_net = DiffDSLNet(self.decision_net, device=device)

        need_default_weights = (
            weights_path is None
            and (
                self.tree_dsl is not None
                or (isinstance(dsl_or_net, str) and "brill_jps_diff" in os.path.basename(dsl_or_net))
            )
        )
        if need_default_weights:
            cand_w = (
                os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(dsl_or_net))), "data", "diff_dsl_jps.pt")
                if isinstance(dsl_or_net, str)
                else ""
            )
            repo_w = os.path.join(repo_dir, "data", "diff_dsl_jps.pt")
            if cand_w and os.path.exists(cand_w):
                weights_path = cand_w
            elif os.path.exists(repo_w):
                weights_path = repo_w
        if weights_path:
            self.diff_net.load_weights_if_available(weights_path)

        base_name = self.tree_dsl.name if self.tree_dsl is not None else self.diff_net.name
        self.name = f"{base_name}_bayes_sd"
        self.t_net = self.diff_net.to_tensor_decision_net()
        self.tree_t_net: Optional[TensorTreeDecisionNet] = (
            TensorTreeDecisionNet(
                self.tree_dsl,
                device=self.device,
                fallback_t_net=(self.t_net if self.tree_dsl.fallback_net is not None else None),
            )
            if self.tree_dsl is not None
            else None
        )
        self.opp_t_net: Optional[Union[ga.TensorDecisionNet, TensorTreeDecisionNet]] = None
        self.opp_t_nets: List[Union[ga.TensorDecisionNet, TensorTreeDecisionNet]] = []
        self._active_opp_t_net: Optional[Union[ga.TensorDecisionNet, TensorTreeDecisionNet]] = None
        self._opp_mode: Optional[str] = None
        self._active_opp_style: int = 0
        self.use_comp_constraints = bool(use_comp_constraints)
        self.use_opp_nn = bool(use_opp_nn)
        self.opp_nn_rollout = bool(opp_nn_rollout)
        self.enable_early_comp_search = bool(enable_early_comp_search)
        self.use_belief_state = bool(use_belief_state)
        self.use_belief_bidder = bool(use_belief_bidder)
        self.use_belief_search = bool(use_belief_search)
        self.use_belief_rollouts = bool(use_belief_rollouts)
        self.belief_rollout_stage_b_only = bool(belief_rollout_stage_b_only)
        self.belief_bidder: Optional[BeliefStateBidder] = (
            BeliefStateBidder(
                self.tree_dsl if self.tree_dsl is not None else self.diff_net,
                rule_flags=belief_rule_flags,
            )
            if self.use_belief_bidder
            else None
        )
        self.set_opponent(opp_dsl_or_net)
        self.comp_constraints: Dict[str, Dict[str, Any]] = {}
        if self.use_comp_constraints:
            cand_cc = os.path.join(repo_dir, "system", "brill_comp_constraints.json")
            if os.path.exists(cand_cc):
                with open(cand_cc, "r") as fh:
                    self.comp_constraints = json.load(fh)
        self.opp_nn: Optional[OpponentPolicyNet] = None
        if self.use_opp_nn and self._opp_mode in ("auto", "brill", "ben"):
            cand_nn = os.path.join(repo_dir, "data", "opp_policy_prior.pt")
            if os.path.exists(cand_nn):
                self.opp_nn = OpponentPolicyNet.from_checkpoint(cand_nn, device=self.device)
        self.epbot = epbot_adapter or EPBotAdapter()
        if eval_mode not in ("hybrid", "sd", "dd"):
            raise ValueError(f"Unsupported eval_mode={eval_mode!r}; expected 'hybrid', 'sd', or 'dd'")
        self.eval_mode = eval_mode
        if sd_weights_path is None:
            cand_sd = os.path.join(repo_dir, "data", "ben_sd_lead.pt")
            if os.path.exists(cand_sd):
                sd_weights_path = cand_sd
        self.sd_evaluator: Optional[SingleDummyContractEvaluator] = (
            SingleDummyContractEvaluator.from_checkpoint(sd_weights_path, device=self.device)
            if (sd_weights_path and os.path.exists(sd_weights_path))
            else None
        )
        self.num_worlds = int(num_worlds)
        self.pool_size = int(pool_size)
        self.min_imp_margin = float(min_imp_margin)
        self.min_t_stat = float(min_t_stat)
        self.min_sample_quality = float(min_sample_quality)
        self.adjust_x_trim_frac = float(adjust_x_trim_frac)
        self.base_seed = int(seed)
        self.last_explanation: Optional[BidExplanation] = None

    def set_opponent(self, opp_dsl_or_net: Optional[Union[str, DecisionNet, DiffDSLNet, TreeDSL]]) -> None:
        """Configure opponent prior policy (or `'auto'` multi-opponent pool) for LHO/RHO replay & rollouts."""
        self.opp_t_nets = []
        self._opp_mode = None
        if opp_dsl_or_net is None:
            self.opp_t_net = None
        elif isinstance(opp_dsl_or_net, str) and opp_dsl_or_net.lower() == "auto":
            self._opp_mode = "auto"
            repo_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            for fname in ("brill_distilled.dsl", "ben_21gf_distilled.dsl"):
                p = os.path.join(repo_dir, "system", fname)
                if os.path.exists(p):
                    net = load_decision_net_dsl(p)
                    self.opp_t_nets.append(ga.TensorDecisionNet(net, device=self.device))
            self.opp_t_net = self.opp_t_nets[0] if self.opp_t_nets else None
        elif isinstance(opp_dsl_or_net, TreeDSL) or (
            isinstance(opp_dsl_or_net, str) and opp_dsl_or_net.lower().endswith(".tdsl")
        ):
            if isinstance(opp_dsl_or_net, str):
                bname = os.path.basename(opp_dsl_or_net).lower()
                if "brill" in bname:
                    self._opp_mode = "brill"
                elif "ben" in bname:
                    self._opp_mode = "ben"
                opp_tree = load_tree_dsl(opp_dsl_or_net)
            else:
                opp_tree = opp_dsl_or_net
            t_o = TensorTreeDecisionNet(opp_tree, device=self.device)
            self.opp_t_nets = [t_o]
            self.opp_t_net = t_o
        elif isinstance(opp_dsl_or_net, DiffDSLNet):
            t_o = opp_dsl_or_net.to_tensor_decision_net()
            self.opp_t_nets = [t_o]
            self.opp_t_net = t_o
        elif isinstance(opp_dsl_or_net, DecisionNet):
            t_o = ga.TensorDecisionNet(opp_dsl_or_net, device=self.device)
            self.opp_t_nets = [t_o]
            self.opp_t_net = t_o
        else:
            bname = os.path.basename(str(opp_dsl_or_net)).lower()
            if "brill" in bname:
                self._opp_mode = "brill"
            elif "ben" in bname:
                self._opp_mode = "ben"
            opp_net = load_decision_net_dsl(opp_dsl_or_net)
            t_o = ga.TensorDecisionNet(opp_net, device=self.device)
            self.opp_t_nets = [t_o]
            self.opp_t_net = t_o
        self._active_opp_t_net = self.opp_t_net
        self._active_opp_style = 1 if self._opp_mode == "ben" else 0

    @staticmethod
    def _infer_seat_constraints(
        history: Sequence[Call],
        dealer: Seat,
        comp_constraints: Optional[Dict[str, Any]] = None,
    ) -> Dict[Seat, Dict[str, Any]]:
        """Infer conservative HCP bounds and minimum suit lengths for each seat from `history`."""
        cons: Dict[Seat, Dict[str, Any]] = {
            s: {"hcp_lo": 0, "hcp_hi": 37, "min_len": {0: 0, 1: 0, 2: 0, 3: 0}, "max_len": {0: 13, 1: 13, 2: 13, 3: 13}}
            for s in Seat
        }
        opening_bid: Optional[Call] = None
        opening_seat: Optional[Seat] = None
        opp_suits_by_side = {0: set(), 1: set()}

        for idx, call in enumerate(history):
            seat = Seat((dealer.value + idx) % 4)
            side = seat.value % 2
            opp_side = 1 - side
            sc = cons[seat]

            if call.type == CallType.PASS:
                if opening_bid is None:
                    sc["hcp_hi"] = min(sc["hcp_hi"], 11)
            elif call.type == CallType.DOUBLE:
                sc["hcp_lo"] = max(sc["hcp_lo"], 10)
            elif call.type == CallType.BID and call.strain is not None:
                lvl = call.level
                st = call.strain
                st_idx = st.value  # 0=C, 1=D, 2=H, 3=S, 4=NT

                if opening_bid is None:
                    opening_bid = call
                    opening_seat = seat
                    if st == Strain.NT:
                        if lvl == 1:
                            sc["hcp_lo"] = max(sc["hcp_lo"], 15)
                            sc["hcp_hi"] = min(sc["hcp_hi"], 17)
                        elif lvl == 2:
                            sc["hcp_lo"] = max(sc["hcp_lo"], 20)
                            sc["hcp_hi"] = min(sc["hcp_hi"], 21)
                    elif lvl == 1:
                        sc["hcp_lo"] = max(sc["hcp_lo"], 11)
                        sc["hcp_hi"] = min(sc["hcp_hi"], 21)
                        min_l = 5 if st in (Strain.HEARTS, Strain.SPADES) else 3
                        sc["min_len"][st_idx] = max(sc["min_len"][st_idx], min_l)
                    elif lvl == 2:
                        if st == Strain.CLUBS:
                            sc["hcp_lo"] = max(sc["hcp_lo"], 20)
                        else:
                            sc["hcp_lo"] = max(sc["hcp_lo"], 5)
                            sc["hcp_hi"] = min(sc["hcp_hi"], 10)
                            sc["min_len"][st_idx] = max(sc["min_len"][st_idx], 6)
                    elif lvl >= 3:
                        sc["hcp_lo"] = max(sc["hcp_lo"], 5)
                        sc["hcp_hi"] = min(sc["hcp_hi"], 11)
                        sc["min_len"][st_idx] = max(sc["min_len"][st_idx], 7)
                else:
                    if opening_seat == seat.partner and not opp_suits_by_side[opp_side]:
                        if call == Call(CallType.BID, 2, Strain.NT) and opening_bid.level == 1 and opening_bid.strain in (Strain.HEARTS, Strain.SPADES):
                            sc["hcp_lo"] = max(sc["hcp_lo"], 13)
                            sc["min_len"][opening_bid.strain.value] = max(sc["min_len"][opening_bid.strain.value], 4)
                        elif st != Strain.NT and st == opening_bid.strain:
                            sc["min_len"][st_idx] = max(sc["min_len"][st_idx], 3)
                            sc["hcp_lo"] = max(sc["hcp_lo"], 6 if lvl == 2 else 10)
                        elif lvl == 1:
                            sc["hcp_lo"] = max(sc["hcp_lo"], 6)
                            if st != Strain.NT:
                                sc["min_len"][st_idx] = max(sc["min_len"][st_idx], 4)
                        elif lvl == 2 and st != Strain.NT:
                            sc["hcp_lo"] = max(sc["hcp_lo"], 10)
                            sc["min_len"][st_idx] = max(sc["min_len"][st_idx], 4)
                    elif opening_seat is not None and (opening_seat.value % 2) != side:
                        if call == Call(CallType.BID, 2, Strain.NT) and opening_bid.level == 1 and opening_bid.strain != Strain.NT:
                            unbid = [s_i for s_i in range(4) if s_i != opening_bid.strain.value][:2]
                            for u_s in unbid:
                                sc["min_len"][u_s] = max(sc["min_len"][u_s], 5)
                            sc["hcp_lo"] = max(sc["hcp_lo"], 7)
                        elif st != Strain.NT:
                            if st_idx in opp_suits_by_side[opp_side] and lvl == 2:
                                sc["hcp_lo"] = max(sc["hcp_lo"], 8)
                            else:
                                sc["hcp_lo"] = max(sc["hcp_lo"], 7 if lvl == 1 else 9)
                                sc["min_len"][st_idx] = max(sc["min_len"][st_idx], 5 if lvl <= 2 else 6)

                if st != Strain.NT:
                    opp_suits_by_side[side].add(st_idx)

            if comp_constraints and call.type != CallType.PASS:
                p_toks = [str(c) for c in history[:idx]]
                while p_toks and p_toks[0] == "PASS":
                    p_toks.pop(0)
                if p_toks:
                    entry = comp_constraints.get(f"{'-'.join(p_toks)}|{str(call)}")
                    if entry is not None:
                        cand_lo = max(sc["hcp_lo"], int(entry.get("hcp_lo", 0)) - 1)
                        cand_hi = min(sc["hcp_hi"], int(entry.get("hcp_hi", 37)) + 1)
                        if cand_lo <= cand_hi:
                            sc["hcp_lo"] = cand_lo
                            sc["hcp_hi"] = cand_hi
                        e_mins = entry.get("min_len", (0, 0, 0, 0))
                        for su_i in range(4):
                            sc["min_len"][su_i] = max(sc["min_len"][su_i], int(e_mins[su_i]))

        return cons

    @staticmethod
    def _deal_constructive_ak_first(
        ak_cards: List[Card],
        small_cards: List[Card],
        exp_hcp: List[float],
        exp_shp: List[List[float]],
        rng: random.Random,
        hcp_reduction: float = 0.83,
        shp_reduction: float = 0.30,
    ) -> Tuple[List[Card], List[Card], List[Card]]:
        """BEN-style 2-stage constructive dealing: distribute unseen Aces/Kings weighted
        by `exp_hcp * exp_shp`, then distribute Q..2 weighted by remaining suit shape.
        """
        buckets: List[List[Card]] = [[], [], []]
        rem_hcp = [max(0.5, float(h)) for h in exp_hcp]
        rem_shp = [[max(0.25, float(v)) for v in row] for row in exp_shp]

        ak_pool = list(ak_cards)
        sm_pool = list(small_cards)
        rng.shuffle(ak_pool)
        rng.shuffle(sm_pool)

        def _pick_seat(w0: float, w1: float, w2: float) -> int:
            tot = w0 + w1 + w2
            r = rng.random() * tot
            if r < w0:
                return 0
            if r < w0 + w1:
                return 1
            return 2

        for c in ak_pool:
            su_i = c.suit.value
            w = [
                (max(0.1, rem_hcp[i]) * max(0.1, rem_shp[i][su_i])) if len(buckets[i]) < 13 else 0.0
                for i in range(3)
            ]
            recv = _pick_seat(w[0], w[1], w[2])
            buckets[recv].append(c)
            rem_hcp[recv] = max(0.2, rem_hcp[recv] - float(c.hcp) * hcp_reduction)
            rem_shp[recv][su_i] = max(0.1, rem_shp[recv][su_i] - shp_reduction)

        for c in sm_pool:
            su_i = c.suit.value
            w = [
                max(0.1, rem_shp[i][su_i]) if len(buckets[i]) < 13 else 0.0
                for i in range(3)
            ]
            recv = _pick_seat(w[0], w[1], w[2])
            buckets[recv].append(c)
            rem_shp[recv][su_i] = max(0.1, rem_shp[recv][su_i] - shp_reduction)

        return buckets[0], buckets[1], buckets[2]

    @staticmethod
    def _eval_tensor_policy(
        policy: Union[ga.TensorDecisionNet, TensorTreeDecisionNet],
        node_t: Optional[torch.Tensor],
        X: torch.Tensor,
        lmask: torch.Tensor,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        if isinstance(policy, TensorTreeDecisionNet):
            assert node_t is not None
            return policy.call_scores(X, node_t, lmask)
        return policy.call_scores(X, lmask)

    def _self_policy(self) -> Union[ga.TensorDecisionNet, TensorTreeDecisionNet]:
        return self.tree_t_net if self.tree_t_net is not None else self.t_net

    @staticmethod
    def _step_policy_node(
        policy: Optional[Union[ga.TensorDecisionNet, TensorTreeDecisionNet]],
        node_t: Optional[torch.Tensor],
        calls: torch.Tensor,
        active: Optional[torch.Tensor] = None,
    ) -> Optional[torch.Tensor]:
        if not isinstance(policy, TensorTreeDecisionNet) or node_t is None:
            return None
        nxt = policy.step_nodes(node_t, calls)
        return torch.where(active, nxt, node_t) if active is not None else nxt

    def _sample_consistent_worlds(
        self,
        my_seat: Seat,
        my_hand: Hand,
        history: Sequence[Call],
        dealer: Seat,
        vuln: int,
    ) -> Tuple[List[Deal], torch.Tensor, float]:
        """Sample `num_worlds` unseen 39-card deals consistent with `history`.

        Returns `(worlds, posterior_weights, scalar_quality)`.
        """
        my_cards = {(c.suit, c.rank) for c in my_hand.cards}
        unknown_cards = [
            Card(suit, rank)
            for suit in Suit
            for rank in Rank
            if (suit, rank) not in my_cards
        ]
        # Ordered strictly [LHO, Partner, RHO] to align with 15-dim seat_belief_net!
        other_seats = [
            Seat((my_seat.value + 1) % 4),
            my_seat.partner,
            Seat((my_seat.value + 3) % 4),
        ]
        if self.use_belief_state:
            belief = AuctionBeliefState.from_auction(history, dealer=dealer, vuln=vuln)
            cons = belief.to_seat_constraints(hcp_slack=1)
            if self.use_comp_constraints and self.comp_constraints:
                legacy_cons = self._infer_seat_constraints(
                    history,
                    dealer,
                    comp_constraints=self.comp_constraints,
                )
                for s_seat in Seat:
                    sc = cons[s_seat]
                    lc = legacy_cons[s_seat]
                    cand_lo = max(sc["hcp_lo"], lc["hcp_lo"])
                    cand_hi = min(sc["hcp_hi"], lc["hcp_hi"])
                    if cand_lo <= cand_hi:
                        sc["hcp_lo"], sc["hcp_hi"] = cand_lo, cand_hi
                    for su_i in range(4):
                        sc["min_len"][su_i] = max(sc["min_len"][su_i], lc["min_len"][su_i])
        else:
            cons = self._infer_seat_constraints(
                history,
                dealer,
                comp_constraints=(self.comp_constraints if self.use_comp_constraints else None),
            )
        rkcb_cons = self.epbot.extract_rkcb_constraints(history, my_seat, dealer)

        # Build prior expected HCP [3] & shape [3, 4] from symbolic constraints + calibrated 3-seat belief net
        missing_hcp = max(1.0, float(40 - my_hand.hcp))
        exp_hcp: List[float] = []
        exp_shp: List[List[float]] = []
        for s in other_seats:
            sc = cons[s]
            mid_h = 0.5 * (sc["hcp_lo"] + min(sc["hcp_hi"], 24))
            exp_hcp.append(max(2.0, mid_h))
            exp_shp.append([max(1.5, float(sc["min_len"][i]) + 0.5) for i in range(4)])

        pred_seat_belief: Optional[List[float]] = None
        if bool(self.diff_net.heads_calibrated.item()) and history:
            x_cur, _ = self._encode_single_state(my_hand, history, my_seat, dealer, vuln)
            sb_t, _, _, _ = self.diff_net.predict_heads(x_cur)
            pred_seat_belief = [float(v) for v in sb_t[0].tolist()]
            nn_hcps = []
            for k_i, s in enumerate(other_seats):
                sc = cons[s]
                raw_h = pred_seat_belief[k_i * 5] * 40.0
                nn_hcps.append(min(float(sc["hcp_hi"]), max(float(sc["hcp_lo"]), raw_h)))
                for su_i in range(4):
                    raw_l = pred_seat_belief[k_i * 5 + 1 + su_i] * 13.0
                    exp_shp[k_i][su_i] = max(float(sc["min_len"][su_i]), min(9.5, raw_l))
            tot_nn = sum(nn_hcps)
            if tot_nn > 1e-3:
                exp_hcp = [h * (missing_hcp / tot_nn) for h in nn_hcps]

        ak_cards = [c for c in unknown_cards if c.rank in (Rank.ACE, Rank.KING)]
        small_cards = [c for c in unknown_cards if c.rank not in (Rank.ACE, Rank.KING)]
        n_uniform = max(8, int(0.30 * self.pool_size))

        rng = random.Random(self.base_seed + len(history) * 131 + my_hand.hcp * 17)
        scored_pool: List[Tuple[float, int, Dict[Seat, Hand]]] = []

        for idx in range(self.pool_size):
            if idx < n_uniform:
                rng.shuffle(unknown_cards)
                c0, c1, c2 = unknown_cards[0:13], unknown_cards[13:26], unknown_cards[26:39]
            else:
                c0, c1, c2 = self._deal_constructive_ak_first(
                    ak_cards, small_cards, exp_hcp, exp_shp, rng
                )
            h_map: Dict[Seat, Hand] = {
                my_seat: my_hand,
                other_seats[0]: Hand(c0),
                other_seats[1]: Hand(c1),
                other_seats[2]: Hand(c2),
            }
            penalty = 0.0
            for s in other_seats:
                h = h_map[s]
                sc = cons[s]
                hcp = h.hcp
                if hcp < sc["hcp_lo"]:
                    penalty += (sc["hcp_lo"] - hcp) * 2.5
                elif hcp > sc["hcp_hi"]:
                    penalty += (hcp - sc["hcp_hi"]) * 2.5
                for su_idx, su in enumerate((Suit.CLUBS, Suit.DIAMONDS, Suit.HEARTS, Suit.SPADES)):
                    l_su = h.length(su)
                    min_l = sc["min_len"][su_idx]
                    if l_su < min_l:
                        penalty += (min_l - l_su) * 6.0
                if s in rkcb_cons and not hand_satisfies_rkcb(h, rkcb_cons[s]):
                    penalty += 50.0
            scored_pool.append((penalty, idx, h_map))

        scored_pool.sort(key=lambda t: (t[0], t[1]))
        short_n = max(self.num_worlds, min(len(scored_pool), self.num_worlds * 3))
        shortlist = [Deal(hands=h_map, dealer=dealer, vuln=vuln) for _, _, h_map in scored_pool[:short_n]]
        if not history or len(shortlist) <= self.num_worlds:
            k_ret = min(self.num_worlds, len(shortlist))
            return shortlist[:k_ret], torch.full((k_ret,), 1.0 / max(1, k_ret), device=self.device), 1.0

        # 3-seat neural belief penalty (LHO=1.0x, Partner=2.0x, RHO=1.0x)
        belief_penalty = torch.zeros(len(shortlist), dtype=torch.float32, device=self.device)
        if pred_seat_belief is not None:
            seat_weights = (1.0, 2.0, 1.0)
            suits_tuple = (Suit.CLUBS, Suit.DIAMONDS, Suit.HEARTS, Suit.SPADES)
            bp_vals: List[float] = []
            for d_w in shortlist:
                pen_i = 0.0
                for k_i, s in enumerate(other_seats):
                    sw = seat_weights[k_i]
                    h_s = d_w.hands[s]
                    p_hcp = pred_seat_belief[k_i * 5] * 40.0
                    len_err = sum(
                        abs(h_s.length(su) - pred_seat_belief[k_i * 5 + 1 + su_i] * 13.0)
                        for su_i, su in enumerate(suits_tuple)
                    )
                    pen_i += sw * (0.9 * abs(h_s.hcp - p_hcp) / 8.0 + 0.35 * len_err)
                bp_vals.append(pen_i)
            belief_penalty = torch.tensor(bp_vals, dtype=torch.float32, device=self.device)

        # Replay observed history using self policy for partner and best-matching opp policy for LHO/RHO
        sub_bundle = ga.DealBundle.from_deals(shortlist, compute_dd=False, device=self.device)
        env = ga.BatchedAuctionEnv(sub_bundle)
        env.passes_since_last_np = torch.zeros(env.B, dtype=torch.long, device=self.device)
        partner_hits = torch.zeros(len(shortlist), dtype=torch.float32, device=self.device)
        cand_opp_nets = self.opp_t_nets if self.opp_t_nets else ([self.opp_t_net] if self.opp_t_net is not None else [])
        n_opp_models = len(cand_opp_nets)
        opp_hits_list = [
            torch.zeros(len(shortlist), dtype=torch.float32, device=self.device)
            for _ in range(max(1, n_opp_models))
        ]
        opp_nonpass_score = [0.0 for _ in range(max(1, n_opp_models))]
        partner_turns = 0
        opp_turns = 0
        use_nn = self.use_opp_nn and self.opp_nn is not None and self._opp_mode in ("auto", "brill", "ben")
        nn_styles = ([0, 1] if self._opp_mode == "auto" else ([0] if self._opp_mode == "brill" else [1])) if use_nn else []
        nn_hits_by_style: Dict[int, torch.Tensor] = {
            s_id: torch.zeros(len(shortlist), dtype=torch.float32, device=self.device)
            for s_id in nn_styles
        }
        nn_nonpass: Dict[int, float] = {s_id: 0.0 for s_id in nn_styles}

        self_policy = self._self_policy()
        self_node = (
            torch.full((len(shortlist),), self_policy.root_idx, dtype=torch.long, device=self.device)
            if isinstance(self_policy, TensorTreeDecisionNet)
            else None
        )
        opp_nodes: List[Optional[torch.Tensor]] = [
            (
                torch.full((len(shortlist),), m.root_idx, dtype=torch.long, device=self.device)
                if isinstance(m, TensorTreeDecisionNet)
                else None
            )
            for m in cand_opp_nets
        ]

        for actual_call in history[:MAX_AUCTION_CALLS]:
            X_t, seat_t = env.build_features()
            lmask_t = env.legal_mask(seat_t)
            turn_s = int(seat_t[0].item())
            act_code = ga.CALL_TO_IDX.get(str(actual_call), ga.IDX_PASS)
            if turn_s != my_seat.value:
                is_partner_turn = turn_s == my_seat.partner.value
                if is_partner_turn:
                    cand_mask, best_c = self._eval_tensor_policy(self_policy, self_node, X_t, lmask_t)
                    step_hit = torch.where(
                        best_c == act_code,
                        torch.ones(len(shortlist), dtype=torch.float32, device=self.device),
                        (cand_mask[:, act_code] > 0.5).to(torch.float32) * 0.45,
                    )
                    partner_hits = partner_hits + step_hit
                    partner_turns += 1
                else:
                    opp_turns += 1
                    if n_opp_models == 0:
                        cand_mask, best_c = self._eval_tensor_policy(self_policy, self_node, X_t, lmask_t)
                        step_hit = torch.where(
                            best_c == act_code,
                            torch.ones(len(shortlist), dtype=torch.float32, device=self.device),
                            (cand_mask[:, act_code] > 0.5).to(torch.float32) * 0.45,
                        )
                        opp_hits_list[0] = opp_hits_list[0] + step_hit
                    else:
                        for m_i, opp_net_m in enumerate(cand_opp_nets):
                            cand_mask, best_c = self._eval_tensor_policy(opp_net_m, opp_nodes[m_i], X_t, lmask_t)
                            step_hit = torch.where(
                                best_c == act_code,
                                torch.ones(len(shortlist), dtype=torch.float32, device=self.device),
                                (cand_mask[:, act_code] > 0.5).to(torch.float32) * 0.45,
                            )
                            opp_hits_list[m_i] = opp_hits_list[m_i] + step_hit
                            if act_code != ga.IDX_PASS:
                                opp_nonpass_score[m_i] += float(step_hit.mean().item())
                    if use_nn and self.opp_nn is not None:
                        rc_t = extract_recent_calls(env, hist_len=self.opp_nn.hist_len)
                        for s_id in nn_styles:
                            nn_p, _ = self.opp_nn.predict_probs(X_t, lmask_t, rc_t, style_id=s_id)
                            nn_step = nn_p[:, act_code].clamp(0.02, 1.0).sqrt()
                            nn_hits_by_style[s_id] = nn_hits_by_style[s_id] + nn_step
                            if act_code != ga.IDX_PASS:
                                nn_nonpass[s_id] += float(nn_step.mean().item())
            step_c = torch.full((len(shortlist),), act_code, dtype=torch.long, device=self.device)
            self_node = self._step_policy_node(self_policy, self_node, step_c)
            for m_i, opp_net_m in enumerate(cand_opp_nets):
                opp_nodes[m_i] = self._step_policy_node(opp_net_m, opp_nodes[m_i], step_c)
            env.step(step_c)

        if n_opp_models > 1:
            best_m = max(range(n_opp_models), key=lambda m_i: (opp_nonpass_score[m_i], float(opp_hits_list[m_i].mean().item())))
            self._active_opp_t_net = cand_opp_nets[best_m]
            opp_hits = opp_hits_list[best_m]
        elif n_opp_models == 1:
            self._active_opp_t_net = cand_opp_nets[0]
            opp_hits = opp_hits_list[0]
        else:
            self._active_opp_t_net = None
            opp_hits = opp_hits_list[0]

        if use_nn and nn_styles and opp_turns > 0:
            best_st = max(nn_styles, key=lambda s_id: (nn_nonpass[s_id], float(nn_hits_by_style[s_id].mean().item())))
            self._active_opp_style = best_st
            opp_hits = 0.5 * opp_hits + 0.5 * nn_hits_by_style[best_st]
        else:
            self._active_opp_style = 1 if self._opp_mode == "ben" else 0

        denom = max(1.0, float(2 * partner_turns + opp_turns))
        consistency = (2.0 * partner_hits + opp_hits) / denom
        base_penalties = torch.tensor(
            [scored_pool[i][0] for i in range(len(shortlist))],
            dtype=torch.float32,
            device=self.device,
        )
        log_w = consistency * 4.0 - 0.15 * (base_penalties + belief_penalty)
        top_idx = torch.argsort(log_w, descending=True)[: self.num_worlds]
        top_list = top_idx.tolist()
        weights = torch.softmax(log_w[top_idx] * 1.5, dim=0)
        quality = float(consistency[top_idx].mean().item()) if (partner_turns + opp_turns) > 0 else 1.0
        return [shortlist[i] for i in top_list], weights, quality

    def _encode_single_state(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """Encode one decision state into `(X: (1, F), legal_mask: (1, 38))` on `self.device`."""
        feats = BridgeFeatures.extract_all(hand, list(history), my_seat, dealer, vuln)
        x_row = ga.encode_feature_dict(feats).to(self.device).unsqueeze(0)
        legal_set = self._legal_calls_set(history, my_seat, dealer)
        lmask = torch.zeros((1, 38), dtype=torch.bool, device=self.device)
        for c_i, c_name in enumerate(ga.CALL_NAMES):
            if parse_call(c_name) in legal_set:
                lmask[0, c_i] = True
        return x_row, lmask

    @staticmethod
    def _legal_calls_set(
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
    ) -> Set[Call]:
        last_bid, x_ok, xx_ok = auction_legality_flags(list(history), my_seat, dealer)
        return {
            parse_call(c_name)
            for c_name in ga.CALL_NAMES
            if is_call_legal(parse_call(c_name), last_bid, x_ok, xx_ok)
        }

    def _generate_candidates(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat,
        dealer: Seat,
        vuln: int,
        base_exp: BidExplanation,
        feats: Dict[str, Any],
    ) -> Tuple[List[Call], bool]:
        """Return `(candidate_calls, should_search)` for the current auction state."""
        legal_set = self._legal_calls_set(history, my_seat, dealer)
        default_call = parse_call(base_exp.call_str)
        if default_call not in legal_set:
            default_call = Call(CallType.PASS)

        is_open = bool(feats["is_opening"])
        opps_bid = bool(feats["opponents_bid"])
        conv_state = int(feats["conv_state"])
        last_lvl = int(feats["last_bid_level"])
        hcp = int(feats["hcp"])
        comb_hcp = int(feats["seq_combined_hcp_min"])
        comb_fit = int(feats["combined_fit_len_est"])
        eff_trump = str(feats["effective_trump"])

        belief_view: Optional[Dict[str, Any]] = None
        belief_slam_check = False
        belief_comp_check = False
        if self.use_belief_search and not is_open:
            b_state = AuctionBeliefState.from_auction(history, dealer=dealer, vuln=vuln)
            belief_view = b_state.for_seat(my_seat)
            b_partner = belief_view["partner"]
            b_max_fit = max(hand.length(Suit(s_i)) + int(b_partner.min_len[s_i]) for s_i in range(4))
            belief_slam_check = (
                (default_call == Call(CallType.BID, 4, Strain.NT) or default_call.level >= 5)
                and conv_state not in (5, 6, 7, 8)
            )
            belief_comp_check = (
                belief_view["opp_side"].bid_count > 0
                and last_lvl in (2, 3)
                and (b_max_fit >= 8 or (hcp + int(belief_view["partner_hcp_min"]) >= 21))
            )

        # Protect explicit Program 1/2 (>= 900) and Round-5 grafted (>= 800) convention rules
        if (
            (base_exp.priority >= 800.0 and not belief_slam_check and not belief_comp_check)
            or conv_state in (2, 3, 4, 5, 6, 7, 8, 13)
        ):
            return [default_call], False

        nt_unstopped_alert = (
            opps_bid
            and default_call.type == CallType.BID
            and default_call.strain == Strain.NT
            and int(feats.get("unstopped_opp_suits", 0)) >= 1
        )
        dd_slam_alert = False
        if bool(self.diff_net.heads_calibrated.item()) and not is_open:
            x_row, _ = self._encode_single_state(hand, history, my_seat, dealer, vuln)
            _, _, pred_dd_logits, pred_cliff_logits = self.diff_net.predict_heads(x_row)
            pred_dd = torch.sigmoid(pred_dd_logits[0]) * 13.0
            best_strain_dd = torch.maximum(pred_dd[:5], pred_dd[5:])
            cliffs = torch.sigmoid(pred_cliff_logits[0])  # (10, 5)
            best_cliffs = torch.maximum(cliffs[:5], cliffs[5:])  # (5, 5) -> [9,10,11,12,13]
            if (
                opps_bid
                and default_call.type == CallType.BID
                and default_call.strain == Strain.NT
                and default_call.level >= 3
                and (float(best_strain_dd[4].item()) < 8.5 or float(best_cliffs[4, 0].item()) < 0.42)
            ):
                nt_unstopped_alert = True
            if eff_trump in ("C", "D", "H", "S") and comb_hcp >= 27:
                st_idx = {"C": 0, "D": 1, "H": 2, "S": 3}[eff_trump]
                if float(best_strain_dd[st_idx].item()) >= 11.6 or float(best_cliffs[st_idx, 3].item()) >= 0.48:
                    dd_slam_alert = True

        comp_search_lvl2 = opps_bid and last_lvl == 2 and (comb_fit >= 8 or hcp >= 12)
        early_comp = (
            self.enable_early_comp_search
            and opps_bid
            and last_lvl in (1, 2)
            and (
                hcp >= 10
                or comb_fit >= 8
                or (bool(feats.get("is_balancing", False)) and hcp >= 9)
                or bool(feats.get("is_unusual_2nt_shape", False))
            )
        )
        if is_open or (
            last_lvl <= 2
            and not comp_search_lvl2
            and not early_comp
            and not bool(feats.get("is_power_double_hand", False))
            and not nt_unstopped_alert
            and not dd_slam_alert
            and not belief_slam_check
            and not belief_comp_check
        ):
            return [default_call], False

        cands: List[Call] = [default_call]
        partner_forcing = self.epbot.is_forcing_partner_call(history, my_seat, dealer, vuln=vuln)

        def _is_creeping_rescue(c_obj: Call) -> bool:
            if c_obj.type != CallType.BID or default_call.type != CallType.BID:
                return False
            d_s, c_s = str(default_call), str(c_obj)
            if not opps_bid and d_s in ("4H", "4S") and c_s in ("5H", "5S") and c_obj.strain == default_call.strain:
                return True
            if d_s == "3NT" and c_s in ("4NT", "5NT") and not dd_slam_alert and comb_hcp < 31:
                return True
            if d_s == "6NT" and c_s == "7NT" and int(feats["rkcb_keycards"]) < 4:
                return True
            return False

        def _add(c_str: str) -> None:
            c_obj = parse_call(c_str)
            if c_obj == Call(CallType.PASS) and partner_forcing:
                return
            if _is_creeping_rescue(c_obj):
                return
            if c_obj in legal_set and c_obj not in cands:
                cands.append(c_obj)

        # Avoid adding PASS when partner made an uncontested forcing bid
        if not is_open and not partner_forcing:
            _add("PASS")

        action_policy = self.tree_dsl if self.tree_dsl is not None else self.decision_net
        for c_obj in action_policy.actions(hand, list(history), my_seat, dealer, vuln)[:3]:
            if c_obj == Call(CallType.PASS) and partner_forcing:
                continue
            if _is_creeping_rescue(c_obj):
                continue
            if c_obj in legal_set and c_obj not in cands:
                cands.append(c_obj)

        # Neural DD & trick-cliff slam / stopper-aware game candidates
        if dd_slam_alert and eff_trump in ("C", "D", "H", "S"):
            if last_lvl <= 4:
                _add("4NT")
            _add(f"6{eff_trump}")
        if nt_unstopped_alert and eff_trump in ("C", "D", "H", "S") and comb_fit >= 8:
            _add(f"{4 if eff_trump in ('H', 'S') else 5}{eff_trump}")

        if eff_trump in ("H", "S") and comb_fit >= 8:
            for lvl in (2, 3, 4):
                if (lvl == 2 and comb_hcp >= 19) or (lvl == 3 and comb_hcp >= 22) or (lvl == 4 and comb_hcp >= 24):
                    _add(f"{lvl}{eff_trump}")
            if comb_hcp >= 30 and int(feats["rkcb_keycards"]) >= 2:
                _add(f"6{eff_trump}")

        if bool(feats.get("all_opp_suits_stopped", feats["has_stopper"])):
            if 22 <= comb_hcp <= 25:
                _add("2NT")
            if comb_hcp >= 25:
                _add("3NT")

        if not is_open and opps_bid:
            unbid_maj4 = (
                (int(feats["heart_len"]) >= 4 and not bool(feats["opp_bid_hearts"]))
                or (int(feats["spade_len"]) >= 4 and not bool(feats["opp_bid_spades"]))
            )
            if Call(CallType.DOUBLE) in legal_set and (unbid_maj4 or hcp >= 16):
                if hcp >= 12 or (self.enable_early_comp_search and hcp >= 10 and (bool(feats.get("is_balancing", False)) or last_lvl == 1)):
                    _add("X")
            if bool(feats.get("all_opp_suits_stopped", feats["has_stopper"])):
                if (15 <= hcp <= 18) or (bool(feats.get("is_balancing", False)) and 11 <= hcp <= 14):
                    _add("1NT")
            if bool(feats.get("is_unusual_2nt_shape", False)) and hcp >= 8:
                _add("2NT")
            p_st_comp = str(feats.get("partner_last_bid_strain", "NONE"))
            sup_len = int(feats.get("support_in_partner_suit", 0))
            if p_st_comp in ("H", "S") and sup_len >= 3:
                if hcp >= 6:
                    _add(f"2{p_st_comp}")
                if hcp >= 9 or (sup_len >= 4 and hcp >= 7):
                    _add(f"3{p_st_comp}")

            for su_str, su_key, opp_key, sh_pfx in (
                ("S", "spade_len", "opp_bid_spades", "s"),
                ("H", "heart_len", "opp_bid_hearts", "h"),
                ("D", "diamond_len", "opp_bid_diamonds", "d"),
                ("C", "club_len", "opp_bid_clubs", "c"),
            ):
                s_len = int(feats[su_key])
                if not bool(feats[opp_key]):
                    if s_len >= 5 and hcp >= 8:
                        _add(f"1{su_str}")
                    if (s_len >= 5 and hcp >= 10) or (s_len >= 6 and int(feats.get(f"{sh_pfx}_top3_honors", 0)) >= 2 and hcp >= 8):
                        _add(f"2{su_str}")

            # Expanded competitive game / sacrifice / penalty candidates
            if last_lvl in (2, 3) and (
                (eff_trump in ("H", "S") and comb_fit >= 8)
                or ((int(feats["spade_len"]) >= 6 or int(feats["heart_len"]) >= 6) and hcp >= 11)
            ):
                m_st = eff_trump if eff_trump in ("H", "S") else ("S" if int(feats["spade_len"]) >= int(feats["heart_len"]) else "H")
                _add(f"3{m_st}")
                _add(f"4{m_st}")
            if last_lvl == 4 and str(feats.get("last_bid_strain", "")) in ("H", "S"):
                if int(feats["spade_len"]) >= 5 and (comb_fit >= 8 or hcp >= 13):
                    _add("4S")
                if (eff_trump in ("C", "D") and comb_fit >= 9) or (
                    int(feats["longest_suit_len"]) >= 6
                    and int(feats["second_longest_len"]) >= 5
                    and not bool(feats.get("is_unfavorable_vuln", False))
                ):
                    min_st = "C" if int(feats["club_len"]) >= int(feats["diamond_len"]) else "D"
                    _add(f"5{min_st}")
                if hcp >= 13 and float(feats["quick_tricks"]) >= 2.0:
                    _add("X")

        if belief_view is not None:
            b_partner = belief_view["partner"]
            b_tr = belief_view["our_agreed_suit"]
            b_opp_nat = belief_view["opp_natural_suits"]
            _stop_k = ("c_stopper", "d_stopper", "h_stopper", "s_stopper")
            b_all_stopped = all(
                int(feats.get(_stop_k[s_i], 0)) > 0 or b_partner.stopper_shown[s_i]
                for s_i in b_opp_nat
            )
            if b_tr is not None:
                tr_sym = ("C", "D", "H", "S")[int(b_tr)]
                game_lvl = 4 if int(b_tr) in (2, 3) else 5
                _add(f"{game_lvl}{tr_sym}")
                if belief_slam_check:
                    _add(f"5{tr_sym}")
            else:
                for m_i, m_sym in ((3, "S"), (2, "H")):
                    if hand.length(Suit(m_i)) + int(b_partner.min_len[m_i]) >= 8:
                        _add(f"3{m_sym}")
                        _add(f"4{m_sym}")
            if b_all_stopped and hcp + int(b_partner.hcp_lo) >= 24:
                _add("3NT")
            if belief_comp_check and Call(CallType.DOUBLE) in legal_set:
                _add("X")

        should_search = len(cands) >= 2 and (opps_bid or last_lvl >= 2 or len(history) >= 2 or belief_slam_check)
        return cands[:6], should_search

    def _apply_rollout_bias_guardrails(
        self,
        my_sc: torch.Tensor,
        cand_call: Call,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat,
        vuln: int,
        feats: Dict[str, Any],
    ) -> torch.Tensor:
        """Apply BEN's empirical rollout debiasing adjustments (`botbidder.py`):
          - Assume doubled when going negative after balancing in the passout seat.
          - Trim top quartile of optimistic worlds on post-round-1 `X` and penalize
            speculative doubles lacking trump length or controls.
          - Conservatism margin on `XX`.
        """
        adj = my_sc.clone()
        k_cnt = adj.shape[0]
        my_ns = (my_seat.value % 2) == 0
        we_vul = bool(vuln & (Vulnerability.NS if my_ns else Vulnerability.EW))
        they_vul = bool(vuln & (Vulnerability.EW if my_ns else Vulnerability.NS))
        is_passout_seat = (
            len(history) >= 3
            and history[-1].type == CallType.PASS
            and history[-2].type == CallType.PASS
            and any(c.type == CallType.BID for c in history)
        )

        if cand_call.type == CallType.BID and is_passout_seat:
            adj = torch.where(adj < 0.0, adj * 1.5 - 50.0, adj)
        elif cand_call.type == CallType.DOUBLE:
            if len(history) >= 4 and k_cnt >= 4 and self.adjust_x_trim_frac > 0.0:
                q_cap = torch.quantile(adj, max(0.05, 1.0 - self.adjust_x_trim_frac))
                adj = torch.minimum(adj, q_cap)
            last_strain = str(feats.get("last_bid_strain", "NONE"))
            last_lvl = int(feats.get("last_bid_level", 0))
            if (is_passout_seat or last_lvl >= 3) and last_strain in ("C", "D", "H", "S"):
                su_obj = {"C": Suit.CLUBS, "D": Suit.DIAMONDS, "H": Suit.HEARTS, "S": Suit.SPADES}[last_strain]
                tr_len = hand.length(su_obj)
                penalty = 0.0
                if tr_len == 0:
                    penalty += 200.0
                elif tr_len == 1:
                    penalty += 100.0
                if hand.controls <= 1:
                    penalty += 150.0
                elif hand.controls <= 2 and is_passout_seat:
                    penalty += 75.0
                if is_passout_seat:
                    penalty += 200.0 if they_vul else 100.0
                if penalty > 0.0:
                    adj = adj - penalty
        elif cand_call.type == CallType.REDOUBLE:
            adj = adj - (200.0 if we_vul else 100.0)

        return adj

    def _rollout_candidates_batch(
        self,
        bundle_k: ga.DealBundle,
        worlds_k: Sequence[Deal],
        eval_cands: Sequence[Call],
        history: Sequence[Call],
        my_seat: Seat,
        opp_policy: Optional[ga.TensorDecisionNet],
        hand: Hand,
        vuln: int,
        feats: Dict[str, Any],
        use_sd: bool,
        use_dd: bool,
    ) -> List[torch.Tensor]:
        """Roll out `eval_cands` across `worlds_k` and score with SD, DD, or 50/50 hybrid."""
        K = bundle_k.num_boards
        my_side_is_ns = (my_seat.value % 2) == 0
        self_policy = self._self_policy()
        apply_belief_rollout = (
            self.use_belief_rollouts
            and self.belief_bidder is not None
            and (use_dd or not self.belief_rollout_stage_b_only)
        )
        adj_scores: List[torch.Tensor] = []

        for cand_call in eval_cands:
            env = ga.BatchedAuctionEnv(bundle_k)
            env.passes_since_last_np = torch.zeros(K, dtype=torch.long, device=self.device)
            cand_node = (
                torch.full((K,), self_policy.root_idx, dtype=torch.long, device=self.device)
                if isinstance(self_policy, TensorTreeDecisionNet)
                else None
            )
            opp_node = (
                torch.full((K,), opp_policy.root_idx, dtype=torch.long, device=self.device)
                if isinstance(opp_policy, TensorTreeDecisionNet)
                else None
            )
            for past_c in history[: MAX_AUCTION_CALLS - 1]:
                c_code = ga.CALL_TO_IDX.get(str(past_c), ga.IDX_PASS)
                step_t = torch.full((K,), c_code, dtype=torch.long, device=self.device)
                cand_node = self._step_policy_node(self_policy, cand_node, step_t)
                opp_node = self._step_policy_node(opp_policy, opp_node, step_t)
                env.step(step_t)
            cand_code = ga.CALL_TO_IDX.get(str(cand_call), ga.IDX_PASS)
            cand_t = torch.full((K,), cand_code, dtype=torch.long, device=self.device)
            cand_node = self._step_policy_node(self_policy, cand_node, cand_t)
            opp_node = self._step_policy_node(opp_policy, opp_node, cand_t)
            env.step(cand_t)
            world_hists: Optional[List[List[Call]]] = (
                [list(history[: MAX_AUCTION_CALLS - 1]) + [cand_call] for _ in range(K)]
                if apply_belief_rollout
                else None
            )

            for _ in range(max(0, MAX_AUCTION_CALLS - len(history) - 1)):
                if bool(env.done.all().item()):
                    break
                X_r, seat_r = env.build_features()
                lmask_r = env.legal_mask(seat_r)
                is_opp_turn = (int(seat_r[0].item()) % 2) != (my_seat.value % 2)
                if is_opp_turn:
                    if self.use_opp_nn and self.opp_nn_rollout and self.opp_nn is not None:
                        rc_r = extract_recent_calls(env, hist_len=self.opp_nn.hist_len)
                        _, next_calls = self.opp_nn.predict_probs(
                            X_r, lmask_r, rc_r, style_id=self._active_opp_style
                        )
                    elif opp_policy is not None:
                        _, next_calls = self._eval_tensor_policy(opp_policy, opp_node, X_r, lmask_r)
                    else:
                        _, next_calls = self._eval_tensor_policy(self_policy, cand_node, X_r, lmask_r)
                else:
                    _, next_calls = self._eval_tensor_policy(self_policy, cand_node, X_r, lmask_r)
                    if world_hists is not None and self.belief_bidder is not None:
                        done_flags = env.done.tolist()
                        next_codes = next_calls.tolist()
                        seat_codes = seat_r.tolist()
                        for w_i in range(K):
                            if done_flags[w_i]:
                                continue
                            act_seat = Seat(int(seat_codes[w_i]))
                            base_call = parse_call(ga.CALL_NAMES[int(next_codes[w_i])])
                            w_deal = worlds_k[w_i]
                            b_call = self.belief_bidder.choose_call_fast(
                                w_deal.hands[act_seat],
                                world_hists[w_i],
                                act_seat,
                                w_deal.dealer,
                                w_deal.vuln,
                                base_call,
                            )
                            next_codes[w_i] = ga.CALL_TO_IDX.get(str(b_call), ga.IDX_PASS)
                        next_calls = torch.tensor(next_codes, dtype=torch.long, device=self.device)
                if world_hists is not None:
                    done_flags = env.done.tolist()
                    step_codes = next_calls.tolist()
                    for w_i in range(K):
                        if not done_flags[w_i]:
                            world_hists[w_i].append(parse_call(ga.CALL_NAMES[int(step_codes[w_i])]))
                active = ~env.done
                cand_node = self._step_policy_node(self_policy, cand_node, next_calls, active=active)
                opp_node = self._step_policy_node(opp_policy, opp_node, next_calls, active=active)
                env.step(next_calls)

            if use_sd and self.sd_evaluator is not None:
                sd_ns_sc = self.sd_evaluator.evaluate_env_terminals(worlds_k, env)
                if use_dd:
                    ns_sc = 0.50 * sd_ns_sc + 0.50 * env.terminal_ns_scores()
                else:
                    ns_sc = sd_ns_sc
            else:
                ns_sc = env.terminal_ns_scores()

            my_sc = ns_sc if my_side_is_ns else -ns_sc
            adj_sc = self._apply_rollout_bias_guardrails(my_sc, cand_call, hand, history, my_seat, vuln, feats)
            adj_scores.append(adj_sc)
        return adj_scores

    @torch.no_grad()
    def decide_with_explanation(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = 0,
    ) -> Tuple[Call, BidExplanation]:
        """Select the best call using `DiffDSLNet` + two-stage BEN-informed Bayesian Search."""
        hist_list = list(history)
        if self.belief_bidder is not None:
            b_call, b_exp = self.belief_bidder.choose_call(hand, hist_list, my_seat, dealer, vuln)
            base_exp = b_exp.fallback_explanation or self.diff_net.explain_hand(
                hand, hist_list, my_seat, dealer, vuln
            )
            if b_exp.source == "belief_rule":
                c_str = str(b_call)
                exp = BidExplanation(
                    call_idx=ga.CALL_TO_IDX.get(c_str, ga.IDX_PASS),
                    call_str=c_str,
                    rule_idx=base_exp.rule_idx,
                    rule_id=b_exp.rule_id,
                    priority=950.0,
                    conditions=list(base_exp.conditions)
                    + [
                        AtomTrace(
                            atom_idx=-10,
                            feature="belief_rule",
                            op="==",
                            threshold=b_exp.rule_id,
                            actual_value=b_exp.reason,
                            satisfied=True,
                        )
                    ],
                    vetoed_rules=list(base_exp.vetoed_rules),
                    partner_hcp_est=float(b_exp.belief_state.seats[my_seat.partner].hcp_lo),
                    value_est_imps=base_exp.value_est_imps,
                )
                self.last_explanation = exp
                return b_call, exp
        else:
            base_exp = (
                self.tree_dsl.explain_hand(hand, hist_list, my_seat, dealer, vuln)
                if self.tree_dsl is not None
                else self.diff_net.explain_hand(hand, hist_list, my_seat, dealer, vuln)
            )

        feats = BridgeFeatures.extract_all(hand, hist_list, my_seat, dealer, vuln)
        cands, should_search = self._generate_candidates(
            hand, history, my_seat, dealer, vuln, base_exp, feats
        )
        if not should_search or len(cands) <= 1:
            self.last_explanation = base_exp
            return cands[0], base_exp

        worlds, weights, quality = self._sample_consistent_worlds(my_seat, hand, history, dealer, vuln)
        if not worlds or (len(history) >= 4 and quality < self.min_sample_quality):
            base_exp.value_est_imps = 0.0
            self.last_explanation = base_exp
            return cands[0], base_exp

        opp_policy = self._active_opp_t_net if self._active_opp_t_net is not None else self.opp_t_net
        K = len(worlds)

        if self.eval_mode == "hybrid" and self.sd_evaluator is not None and K >= 10:
            # Stage A: fast K-world neural-SD screen (0 DDSolver calls)
            bundle_sd = ga.DealBundle.from_deals(worlds, compute_dd=False, device=self.device)
            sd_adj_scores = self._rollout_candidates_batch(
                bundle_sd, worlds, cands, history, my_seat, opp_policy, hand, vuln, feats, use_sd=True, use_dd=False
            )
            sd_rr_imps = compute_weighted_round_robin_imps(sd_adj_scores, weights)
            sd_base = sd_adj_scores[0]
            max_sd_edge = -1e9
            for m_i in range(1, len(cands)):
                imp_v = ga.points_to_imps_tensor(sd_adj_scores[m_i] - sd_base).to(torch.float32)
                mean_sd_imp = float((imp_v * weights).sum().item())
                if mean_sd_imp > max_sd_edge:
                    max_sd_edge = mean_sd_imp
            stage_a_thresh = 0.65 if int(feats.get("last_bid_level", 0)) == 1 else 0.50
            if max_sd_edge < stage_a_thresh:
                base_exp.value_est_imps = 0.0
                self.last_explanation = base_exp
                return cands[0], base_exp

            # Stage B: compute exact DD tables only on top K_dd <= 12 worlds & top-3 finalists
            top2_ch = sorted(range(1, len(cands)), key=lambda idx: sd_rr_imps[idx], reverse=True)[:2]
            finalist_indices = [0] + top2_ch
            eval_cands = [cands[idx] for idx in finalist_indices]
            K_dd = min(K, 12)
            dd_idx = torch.topk(weights, k=K_dd).indices.tolist()
            worlds_eval = [worlds[j] for j in dd_idx]
            eval_weights = weights[dd_idx]
            eval_weights = eval_weights / eval_weights.sum().clamp(min=1e-8)
            bundle_dd = ga.DealBundle.from_deals(worlds_eval, compute_dd=True, device=self.device)
            adj_cand_scores = self._rollout_candidates_batch(
                bundle_dd, worlds_eval, eval_cands, history, my_seat, opp_policy, hand, vuln, feats, use_sd=True, use_dd=True
            )
        else:
            eval_cands = cands
            worlds_eval = worlds
            eval_weights = weights
            use_sd = (self.eval_mode in ("sd", "hybrid")) and (self.sd_evaluator is not None)
            need_dd = (self.eval_mode != "sd") or (self.sd_evaluator is None)
            bundle_k = ga.DealBundle.from_deals(worlds_eval, compute_dd=need_dd, device=self.device)
            adj_cand_scores = self._rollout_candidates_batch(
                bundle_k, worlds_eval, eval_cands, history, my_seat, opp_policy, hand, vuln, feats, use_sd=use_sd, use_dd=need_dd
            )

        rr_imps = compute_weighted_round_robin_imps(adj_cand_scores, eval_weights)
        base_sc = adj_cand_scores[0]
        opps_bid = bool(feats["opponents_bid"])
        k_eff = 1.0 / max(1e-6, float((eval_weights * eval_weights).sum().item()))

        best_idx = 0
        best_rr_imp = rr_imps[0]
        best_mean_imp = 0.0
        best_t_stat = 0.0

        for m_i in range(1, len(eval_cands)):
            diff_pts = adj_cand_scores[m_i] - base_sc
            imp_vec = ga.points_to_imps_tensor(diff_pts).to(torch.float32)
            mean_imp = float((imp_vec * eval_weights).sum().item())
            var_imp = float((((imp_vec - mean_imp) ** 2) * eval_weights).sum().item())
            se_imp = math.sqrt(var_imp / max(1.0, k_eff - 1.0)) if k_eff > 1.5 else 0.0
            t_val = (mean_imp / se_imp) if se_imp > 1e-5 else (10.0 if mean_imp > 0 else 0.0)

            # BEN's prior-trust bonus disabled at 5/6/7-level contracts
            high_lvl = eval_cands[0].level >= 5 or eval_cands[m_i].level >= 5
            last_lvl_f = int(feats.get("last_bid_level", 0))
            prior_hurdle = 0.0 if high_lvl else (0.30 if (opps_bid and last_lvl_f == 1) else (0.15 if opps_bid else 0.35))

            if (
                mean_imp >= (self.min_imp_margin + prior_hurdle)
                and t_val >= self.min_t_stat
                and rr_imps[m_i] > best_rr_imp
            ):
                best_idx = m_i
                best_rr_imp = rr_imps[m_i]
                best_mean_imp = mean_imp
                best_t_stat = t_val

        chosen_call = eval_cands[best_idx]
        if best_idx == 0:
            base_exp.value_est_imps = 0.0
            self.last_explanation = base_exp
            return chosen_call, base_exp

        chosen_str = str(chosen_call)
        chosen_code = ga.CALL_TO_IDX.get(chosen_str, ga.IDX_PASS)
        sd_exp = BidExplanation(
            call_idx=chosen_code,
            call_str=chosen_str,
            rule_idx=base_exp.rule_idx,
            rule_id=f"BAYES_SD_{chosen_str}_OVER_{base_exp.rule_id}",
            priority=max(960.0, base_exp.priority + 50.0),
            conditions=list(base_exp.conditions)
            + [
                AtomTrace(
                    atom_idx=-1,
                    feature="sd_rollout_ev_imp",
                    op=">=",
                    threshold=round(self.min_imp_margin, 2),
                    actual_value=round(best_mean_imp, 2),
                    satisfied=True,
                ),
                AtomTrace(
                    atom_idx=-2,
                    feature="sd_round_robin_imp",
                    op=">",
                    threshold=round(rr_imps[0], 2),
                    actual_value=round(best_rr_imp, 2),
                    satisfied=True,
                ),
                AtomTrace(
                    atom_idx=-3,
                    feature="sd_sample_quality",
                    op=">=",
                    threshold=round(self.min_sample_quality, 2),
                    actual_value=round(quality, 2),
                    satisfied=True,
                ),
                AtomTrace(
                    atom_idx=-4,
                    feature="sd_rollout_t_stat",
                    op=">=",
                    threshold=round(self.min_t_stat, 2),
                    actual_value=round(best_t_stat, 2),
                    satisfied=True,
                ),
            ],
            vetoed_rules=list(base_exp.vetoed_rules),
            partner_hcp_est=float(feats.get("seq_partner_hcp_min", 0)),
            value_est_imps=best_mean_imp,
        )
        self.last_explanation = sd_exp
        return chosen_call, sd_exp

    def actions(
        self,
        hand: Hand,
        history: List[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = 0,
    ) -> List[Call]:
        """Return single-element list `[chosen_call]` so `BiddingArena` / `PIDMEngine`
        executes `BayesianSingleDummyBidder`'s exact decision without random override.
        """
        call, _ = self.decide_with_explanation(hand, history, my_seat, dealer, vuln)
        return [call]

    def best_call(
        self,
        hand: Hand,
        history: List[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = 0,
    ) -> Call:
        call, _ = self.decide_with_explanation(hand, history, my_seat, dealer, vuln)
        return call

    def bid_with_explanation(
        self,
        hand: Hand,
        history: List[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = 0,
    ) -> Any:
        """Brill-style bid result for the Bayesian wrapper's chosen call."""
        from bid.bid_result import BidResultWithExplanation
        call, exp = self.decide_with_explanation(hand, history, my_seat, dealer, vuln)
        result = BidResultWithExplanation.from_explanation(exp)
        result.bid = str(call)
        return result
