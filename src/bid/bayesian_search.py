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

import math
import os
import random
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

import torch

from bid import tensor_arena as ga
from bid.dds import DDSolver
from bid.decision_net import DecisionNet
from bid.diff_dsl_net import AtomTrace, BidExplanation, DiffDSLNet
from bid.epbot_adapter import EPBotAdapter, hand_satisfies_rkcb
from bid.single_dummy_nn import SingleDummyContractEvaluator
from bid.eval_vs_dds import load_decision_net_dsl, parse_call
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
        dsl_or_net: Union[str, DecisionNet, DiffDSLNet],
        num_worlds: int = 8,
        pool_size: int = 160,
        min_imp_margin: float = 2.25,
        min_t_stat: float = 1.85,
        seed: int = 42,
        device: Union[str, torch.device] = "cpu",
        weights_path: Optional[str] = None,
        opp_dsl_or_net: Optional[Union[str, DecisionNet, DiffDSLNet]] = None,
        min_sample_quality: float = 0.18,
        adjust_x_trim_frac: float = 0.25,
        epbot_adapter: Optional[EPBotAdapter] = None,
        eval_mode: str = "hybrid",
        sd_weights_path: Optional[str] = None,
    ):
        if isinstance(dsl_or_net, DiffDSLNet):
            self.diff_net = dsl_or_net
            self.decision_net = dsl_or_net.to_decision_net()
        elif isinstance(dsl_or_net, DecisionNet):
            self.decision_net = dsl_or_net
            self.diff_net = DiffDSLNet(dsl_or_net, device=device)
        else:
            self.decision_net = load_decision_net_dsl(dsl_or_net)
            self.diff_net = DiffDSLNet(self.decision_net, device=device)

        if weights_path is None and isinstance(dsl_or_net, str) and "brill_jps_diff" in os.path.basename(dsl_or_net):
            cand_w = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(dsl_or_net))),
                "data",
                "diff_dsl_jps.pt",
            )
            if os.path.exists(cand_w):
                weights_path = cand_w
        if weights_path:
            self.diff_net.load_weights_if_available(weights_path)

        self.name = f"{self.diff_net.name}_bayes_sd"
        self.device = torch.device(device)
        self.t_net = self.diff_net.to_tensor_decision_net()
        self.opp_t_net: Optional[ga.TensorDecisionNet] = None
        self.set_opponent(opp_dsl_or_net)
        self.epbot = epbot_adapter or EPBotAdapter()
        if eval_mode not in ("hybrid", "sd", "dd"):
            raise ValueError(f"Unsupported eval_mode={eval_mode!r}; expected 'hybrid', 'sd', or 'dd'")
        self.eval_mode = eval_mode
        if sd_weights_path is None:
            repo_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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

    def set_opponent(self, opp_dsl_or_net: Optional[Union[str, DecisionNet, DiffDSLNet]]) -> None:
        """Configure optional opponent policy used for LHO/RHO replay & rollouts."""
        if opp_dsl_or_net is None:
            self.opp_t_net = None
        elif isinstance(opp_dsl_or_net, DiffDSLNet):
            self.opp_t_net = opp_dsl_or_net.to_tensor_decision_net()
        elif isinstance(opp_dsl_or_net, DecisionNet):
            self.opp_t_net = ga.TensorDecisionNet(opp_dsl_or_net, device=self.device)
        else:
            opp_net = load_decision_net_dsl(opp_dsl_or_net)
            self.opp_t_net = ga.TensorDecisionNet(opp_net, device=self.device)

    @staticmethod
    def _infer_seat_constraints(
        history: Sequence[Call],
        dealer: Seat,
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
        cons = self._infer_seat_constraints(history, dealer)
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

        # Replay observed history using self policy for partner and opp policy for LHO/RHO
        sub_bundle = ga.DealBundle.from_deals(shortlist, compute_dd=False, device=self.device)
        env = ga.BatchedAuctionEnv(sub_bundle)
        env.passes_since_last_np = torch.zeros(env.B, dtype=torch.long, device=self.device)
        partner_hits = torch.zeros(len(shortlist), dtype=torch.float32, device=self.device)
        opp_hits = torch.zeros(len(shortlist), dtype=torch.float32, device=self.device)
        partner_turns = 0
        opp_turns = 0

        for actual_call in history[:MAX_AUCTION_CALLS]:
            X_t, seat_t = env.build_features()
            lmask_t = env.legal_mask(seat_t)
            turn_s = int(seat_t[0].item())
            act_code = ga.CALL_TO_IDX.get(str(actual_call), ga.IDX_PASS)
            if turn_s != my_seat.value:
                is_partner_turn = turn_s == my_seat.partner.value
                policy = self.t_net if (is_partner_turn or self.opp_t_net is None) else self.opp_t_net
                cand_mask, best_c = policy.call_scores(X_t, lmask_t)
                step_hit = torch.where(
                    best_c == act_code,
                    torch.ones(len(shortlist), dtype=torch.float32, device=self.device),
                    (cand_mask[:, act_code] > 0.5).to(torch.float32) * 0.45,
                )
                if is_partner_turn:
                    partner_hits = partner_hits + step_hit
                    partner_turns += 1
                else:
                    opp_hits = opp_hits + step_hit
                    opp_turns += 1
            step_c = torch.full((len(shortlist),), act_code, dtype=torch.long, device=self.device)
            env.step(step_c)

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

        # Protect explicit Program 1/2 (>= 900) and Round-5 grafted (>= 800) convention rules
        if base_exp.priority >= 800.0 or conv_state in (2, 3, 4, 5, 6, 7, 8, 13):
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

        if is_open or (
            last_lvl <= 2
            and not bool(feats.get("is_power_double_hand", False))
            and not nt_unstopped_alert
            and not dd_slam_alert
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

        for c_obj in self.decision_net.actions(hand, list(history), my_seat, dealer, vuln)[:3]:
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
            if hcp >= 12:
                _add("X")
            if hcp >= 10:
                for su_str, su_key, opp_key in (
                    ("S", "spade_len", "opp_bid_spades"),
                    ("H", "heart_len", "opp_bid_hearts"),
                    ("D", "diamond_len", "opp_bid_diamonds"),
                    ("C", "club_len", "opp_bid_clubs"),
                ):
                    if int(feats[su_key]) >= 5 and not bool(feats[opp_key]):
                        _add(f"1{su_str}")
                        if int(feats[su_key]) >= 6 or hcp >= 12:
                            _add(f"2{su_str}")

        should_search = len(cands) >= 2 and (opps_bid or last_lvl >= 2 or len(history) >= 2)
        return cands[:5], should_search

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

    @torch.no_grad()
    def decide_with_explanation(
        self,
        hand: Hand,
        history: Sequence[Call],
        my_seat: Seat = Seat.SOUTH,
        dealer: Seat = Seat.NORTH,
        vuln: int = 0,
    ) -> Tuple[Call, BidExplanation]:
        """Select the best call using `DiffDSLNet` + BEN-informed Bayesian Single-Dummy Search."""
        base_exp = self.diff_net.explain_hand(hand, list(history), my_seat, dealer, vuln)
        feats = BridgeFeatures.extract_all(hand, list(history), my_seat, dealer, vuln)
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

        need_dd = (self.eval_mode != "sd") or (self.sd_evaluator is None)
        bundle_k = ga.DealBundle.from_deals(worlds, compute_dd=need_dd, device=self.device)
        K = bundle_k.num_boards
        my_side_is_ns = (my_seat.value % 2) == 0

        # Evaluate each candidate across all K consistent worlds via BatchedAuctionEnv rollout
        adj_cand_scores: List[torch.Tensor] = []
        for cand_call in cands:
            env = ga.BatchedAuctionEnv(bundle_k)
            env.passes_since_last_np = torch.zeros(K, dtype=torch.long, device=self.device)
            for past_c in history[: MAX_AUCTION_CALLS - 1]:
                c_code = ga.CALL_TO_IDX.get(str(past_c), ga.IDX_PASS)
                env.step(torch.full((K,), c_code, dtype=torch.long, device=self.device))
            cand_code = ga.CALL_TO_IDX.get(str(cand_call), ga.IDX_PASS)
            env.step(torch.full((K,), cand_code, dtype=torch.long, device=self.device))

            for _ in range(max(0, MAX_AUCTION_CALLS - len(history) - 1)):
                if bool(env.done.all().item()):
                    break
                X_r, seat_r = env.build_features()
                lmask_r = env.legal_mask(seat_r)
                if self.opp_t_net is not None and ((int(seat_r[0].item()) % 2) != (my_seat.value % 2)):
                    _, next_calls = self.opp_t_net.call_scores(X_r, lmask_r)
                else:
                    _, next_calls = self.t_net.call_scores(X_r, lmask_r)
                env.step(next_calls)

            if self.sd_evaluator is not None and self.eval_mode in ("sd", "hybrid"):
                sd_ns_sc = self.sd_evaluator.evaluate_env_terminals(worlds, env)
                if self.eval_mode == "sd":
                    ns_sc = sd_ns_sc
                else:
                    ns_sc = 0.50 * sd_ns_sc + 0.50 * env.terminal_ns_scores()
            else:
                ns_sc = env.terminal_ns_scores()
            my_sc = ns_sc if my_side_is_ns else -ns_sc
            adj_sc = self._apply_rollout_bias_guardrails(my_sc, cand_call, hand, history, my_seat, vuln, feats)
            adj_cand_scores.append(adj_sc)

        rr_imps = compute_weighted_round_robin_imps(adj_cand_scores, weights)
        base_sc = adj_cand_scores[0]
        opps_bid = bool(feats["opponents_bid"])
        k_eff = 1.0 / max(1e-6, float((weights * weights).sum().item()))

        best_idx = 0
        best_rr_imp = rr_imps[0]
        best_mean_imp = 0.0
        best_t_stat = 0.0

        for m_i in range(1, len(cands)):
            diff_pts = adj_cand_scores[m_i] - base_sc
            imp_vec = ga.points_to_imps_tensor(diff_pts).to(torch.float32)
            mean_imp = float((imp_vec * weights).sum().item())
            var_imp = float((((imp_vec - mean_imp) ** 2) * weights).sum().item())
            se_imp = math.sqrt(var_imp / max(1.0, k_eff - 1.0)) if k_eff > 1.5 else 0.0
            t_val = (mean_imp / se_imp) if se_imp > 1e-5 else (10.0 if mean_imp > 0 else 0.0)

            # BEN's prior-trust bonus disabled at 5/6/7-level contracts
            high_lvl = cands[0].level >= 5 or cands[m_i].level >= 5
            prior_hurdle = 0.0 if high_lvl else (0.20 if opps_bid else 0.50)

            if (
                mean_imp >= (self.min_imp_margin + prior_hurdle)
                and t_val >= self.min_t_stat
                and rr_imps[m_i] > best_rr_imp
            ):
                best_idx = m_i
                best_rr_imp = rr_imps[m_i]
                best_mean_imp = mean_imp
                best_t_stat = t_val

        chosen_call = cands[best_idx]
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
