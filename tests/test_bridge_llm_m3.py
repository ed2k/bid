"""Tests for Milestone 3: BridgeLLMHybridAgent, duplicate IMP eval, and Stage-3 RL."""
from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
RESEARCH_DIR = os.path.join(REPO_ROOT, "research")
for _p in (SRC_DIR, RESEARCH_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bid.bridge_llm import BridgeLLM, BridgeLLMAgent, BridgeLLMConfig, best_device  # noqa: E402
from bid.bridge_llm_hybrid import (  # noqa: E402
    BridgeLLMHybridAgent,
    _infer_shown_voids,
    _sample_void_consistent_worlds,
    bayes_bid_reweight_worlds,
)
from bid.eval_vs_dds import build_deals  # noqa: E402
from bid.models import Call, CallType, Seat, Strain, Suit  # noqa: E402
from bid.play_hybrid import PlayContext  # noqa: E402
from bid.seat_api import derive_play, legal_cards  # noqa: E402
from eval_bridge_llm import evaluate_duplicate_match  # noqa: E402
from rl_bridge_llm import collect_duplicate_rollout, train_rl_selfplay  # noqa: E402


class TestBridgeLLMMilestone3(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(7)
        self.device = best_device()
        self.cfg = BridgeLLMConfig.from_preset("tiny", max_seq_len=384)
        self.model = BridgeLLM(self.cfg).to(self.device)
        self.neural = BridgeLLMAgent(self.model, device=self.device, temperature=0.0)

    def test_hybrid_agent_belief_reweight_and_full_rollout(self):
        hybrid = BridgeLLMHybridAgent(
            neural=self.neural,
            num_worlds=4,
            belief_beta=0.35,
            prior_weight=10.0,
            entropy_threshold=0.0,
        )
        deal = build_deals(1, seed=212, include_stratified=False)[0]
        calls = [Call(CallType.BID, 3, Strain.NT)]
        level, strain, declarer, doubled = 3, Strain.NT, deal.dealer, 0
        dummy_seat = declarer.partner

        hands_rem = {s: list(deal.hands[s].cards) for s in Seat}
        played = []
        played_cards = []
        sources = []

        for _ in range(52):
            to_play, trick = derive_play(played_cards, declarer, strain)
            shown_dummy = None
            if to_play == dummy_seat:
                shown_dummy = list(deal.hands[declarer].cards)
            elif len(played) > 0:
                shown_dummy = list(deal.hands[dummy_seat].cards)

            card, info = hybrid.choose_card(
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
            self.assertIn(card, legal)
            sources.append(info["source"])
            hands_rem[to_play].remove(card)
            played.append((to_play, card))
            played_cards.append(card)

        self.assertIn("bridge_llm_hybrid", sources)
        self.assertEqual(len(played), 52)

    def test_duplicate_match_symmetry(self):
        deals = build_deals(4, seed=303, include_stratified=False)
        res = evaluate_duplicate_match(
            deals=deals,
            cand_bidder=self.neural,
            cand_player=self.neural,
            base_bidder=self.neural,
            base_player=self.neural,
        )
        self.assertEqual(res["boards"], 4)
        self.assertEqual(res["total_imp"], 0)
        self.assertEqual(res["mean_imp"], 0.0)
        self.assertEqual(res["mean_dd_bid_imp"], 0.0)
        self.assertEqual(res["ties"], 4)

    def test_stage3_rl_selfplay_step(self):
        with tempfile.TemporaryDirectory() as td:
            sft_ckpt = os.path.join(td, "tiny_sft.pt")
            rl_ckpt = os.path.join(td, "tiny_rl.pt")
            self.model.save_checkpoint(sft_ckpt, extra={"tag": "test"})

            init_weight = self.model.policy_head.weight.detach().clone().cpu()
            res = train_rl_selfplay(
                sft_ckpt=sft_ckpt,
                iters=2,
                boards_per_iter=4,
                ppo_epochs=2,
                batch_size=32,
                lr=5e-4,
                kl_beta=0.04,
                out_path=rl_ckpt,
                verbose=False,
            )
            self.assertTrue(os.path.exists(rl_ckpt))
            hist = res["history"]
            self.assertEqual(len(hist), 2)
            for rec in hist:
                self.assertGreater(rec["examples"], 0)
                self.assertTrue(math.isfinite(rec["total_loss"]))
                self.assertTrue(math.isfinite(rec["kl"]))
                self.assertGreaterEqual(rec["kl"], -1e-5)

            loaded, extra = BridgeLLM.load_checkpoint(rl_ckpt, device="cpu")
            self.assertIn("rl_history", extra)
            delta = (loaded.policy_head.weight.detach() - init_weight).abs().max().item()
            self.assertGreater(delta, 0.0)

    def test_hybrid_fallback_rl_selfplay(self):
        tdsl_path = os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
        if not os.path.exists(tdsl_path):
            self.skipTest("brill_jps_diff.tdsl not present")
        deals = build_deals(4, seed=42, include_stratified=False)
        full_recs, _ = collect_duplicate_rollout(
            deals=deals,
            policy_agent=self.neural,
            opp_agent=self.neural,
            include_play=False,
            hybrid_fallback=False,
        )
        fb_recs, _ = collect_duplicate_rollout(
            deals=deals,
            policy_agent=self.neural,
            opp_agent=self.neural,
            include_play=False,
            tdsl_path=tdsl_path,
            hybrid_fallback=True,
        )
        self.assertGreater(len(full_recs), 0)
        self.assertLess(len(fb_recs), len(full_recs))

        with tempfile.TemporaryDirectory() as td:
            sft_ckpt = os.path.join(td, "tiny_sft.pt")
            rl_ckpt = os.path.join(td, "tiny_hyb_rl.pt")
            self.model.save_checkpoint(sft_ckpt)
            res = train_rl_selfplay(
                sft_ckpt=sft_ckpt,
                iters=1,
                boards_per_iter=4,
                ppo_epochs=1,
                batch_size=16,
                lr=5e-4,
                kl_beta=0.04,
                include_play=False,
                tdsl_path=tdsl_path,
                hybrid_fallback=True,
                out_path=rl_ckpt,
                verbose=False,
            )
            self.assertTrue(os.path.exists(rl_ckpt))
            self.assertEqual(len(res["history"]), 1)

    def test_shown_voids_respected_by_hybrid_sampler(self):
        deal = build_deals(1, seed=212, include_stratified=False)[0]
        w_card = deal.hands[Seat.WEST].cards[0]
        led_suit = w_card.suit
        n_card = deal.hands[Seat.NORTH].cards[0]
        # Construct an off-suit discard by East on West's lead to signal a void.
        e_card = next(c for c in deal.hands[Seat.EAST].cards if c.suit != led_suit)
        s_card = deal.hands[Seat.SOUTH].cards[0]
        played = [
            (Seat.WEST, w_card),
            (Seat.NORTH, n_card),
            (Seat.EAST, e_card),
            (Seat.SOUTH, s_card),
        ]
        voids = _infer_shown_voids(played)
        self.assertEqual(voids[Seat.EAST], {led_suit})

        ctx = PlayContext(
            known_hands={
                Seat.NORTH: list(deal.hands[Seat.NORTH].cards),
                Seat.SOUTH: list(deal.hands[Seat.SOUTH].cards),
            },
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
            played=played,
            trick=[],
        )
        worlds = _sample_void_consistent_worlds(ctx, num_worlds=8, voids=voids, seed=99)
        self.assertEqual(len(worlds), 8)
        for world, _ in worlds:
            self.assertEqual(len(world[Seat.EAST]), 13)
            self.assertEqual(len(world[Seat.WEST]), 13)
            unseen_east = [c for c in world[Seat.EAST] if c != e_card]
            self.assertFalse(any(c.suit == led_suit for c in unseen_east))

    def test_hybrid_bid_ev_rollout_picks_higher_ev_call(self):
        from unittest import mock
        from bid.bridge_tokenizer import call_to_action_id
        from bid.dds import DDSolver

        deal = build_deals(1, seed=212, include_stratified=False)[0]
        # Contested auction: North opened 1S, East passed, South raised 2S, West passed, North to act.
        pass_c = Call(CallType.PASS)
        s4_c = Call(CallType.BID, 4, Strain.SPADES)
        pass_id = call_to_action_id(pass_c)
        s4_id = call_to_action_id(s4_c)

        probs_close = torch.zeros(90, dtype=torch.float32)
        probs_close[pass_id] = 0.45
        probs_close[s4_id] = 0.42
        belief_uniform = torch.full((52, 4), 0.25, dtype=torch.float32)

        class _MockNeural:
            def __init__(self, probs, top_call, top_p, ent):
                self._probs = probs
                self._top_call = top_call
                self._top_p = top_p
                self._ent = ent

            def choose_call(self, hand, history, seat, dealer, vuln=0):
                return self._top_call, {
                    "source": "bridge_llm",
                    "action_id": call_to_action_id(self._top_call),
                    "entropy": self._ent,
                    "prob": self._top_p,
                    "policy_probs": self._probs,
                    "expected_tricks": 9.0,
                    "expected_imp": 0.0,
                    "belief_probs": belief_uniform,
                }

            def best_action(self, hand, history, seat, dealer, vuln=0):
                return self._top_call

        class _PassCont:
            def best_call(self, hand, history, seat, dealer, vuln=0):
                return Call(CallType.PASS)

        hist = [Call(CallType.BID, 1, Strain.SPADES), Call(CallType.PASS), Call(CallType.BID, 2, Strain.SPADES), Call(CallType.PASS)]
        hybrid = BridgeLLMHybridAgent(
            neural=_MockNeural(probs_close, pass_c, 0.45, 0.85),
            bid_worlds=4,
            bid_top_k=2,
            bid_entropy_threshold=0.35,
            continuation_bidder=_PassCont(),
            seed=77,
        )
        # Mock DD tricks = 10 -> 4S scores +420/+620 while 2S scores +170 (4S clearly higher EV IMP)
        with mock.patch.object(DDSolver, "get_tricks", return_value=10):
            chosen, info = hybrid.choose_call(deal.hands[Seat.NORTH], hist, Seat.NORTH, Seat.NORTH, vuln=0)
        self.assertEqual(chosen, s4_c)
        self.assertEqual(info["source"], "bridge_llm_bid_ev")
        self.assertGreater(info["bid_ev"]["4S"]["ev_imp"], 0.0)
        self.assertEqual(info["bid_ev"]["4S"]["win_rate"], 1.0)

        # High confidence bypasses rollout cleanly
        probs_hi = torch.zeros(90, dtype=torch.float32)
        probs_hi[pass_id] = 0.95
        probs_hi[s4_id] = 0.05
        hybrid_conf = BridgeLLMHybridAgent(
            neural=_MockNeural(probs_hi, pass_c, 0.95, 0.15),
            bid_worlds=4,
            bid_top_k=2,
            bid_entropy_threshold=0.35,
            continuation_bidder=_PassCont(),
        )
        with mock.patch.object(DDSolver, "get_tricks", side_effect=AssertionError("should bypass")):
            c_hi, info_hi = hybrid_conf.choose_call(deal.hands[Seat.NORTH], hist, Seat.NORTH, Seat.NORTH, vuln=0)
        self.assertEqual(c_hi, pass_c)
        self.assertEqual(info_hi["source"], "bridge_llm")

    def test_bayes_bid_reweight_worlds_prefers_consistent_hand(self):
        from bid.bridge_tokenizer import call_to_action_id

        deal = build_deals(1, seed=212, include_stratified=False)[0]
        # East is hidden; auction: North 1S, East 2H (observed)
        calls = [Call(CallType.BID, 1, Strain.SPADES), Call(CallType.BID, 2, Strain.HEARTS)]
        h2_id = call_to_action_id(calls[1])
        pass_id = call_to_action_id(Call(CallType.PASS))

        w_good = {s: list(deal.hands[s].cards) for s in Seat}
        # Swap East/West hands to form a distinct second candidate world
        w_bad = {
            Seat.NORTH: list(deal.hands[Seat.NORTH].cards),
            Seat.SOUTH: list(deal.hands[Seat.SOUTH].cards),
            Seat.EAST: list(deal.hands[Seat.WEST].cards),
            Seat.WEST: list(deal.hands[Seat.EAST].cards),
        }
        good_hcp = deal.hands[Seat.EAST].hcp
        good_tok = None
        from bid.bridge_tokenizer import TOKEN_TO_ID
        good_tok = TOKEN_TO_ID[f"HCP:{good_hcp}"]

        class _MockBayesModel:
            def __init__(self):
                self.training = False
                self.cfg = BridgeLLMConfig.from_preset("tiny", max_seq_len=384)

            def eval(self):
                self.training = False
                return self

            def train(self):
                self.training = True
                return self

            @staticmethod
            def mask_policy_logits(logits, mask):
                return BridgeLLM.mask_policy_logits(logits, mask)

            def forward(self, inp, seq_lens=None, return_lm=False):
                bsz = inp.size(0)
                logits = torch.full((bsz, 90), -2.0, dtype=torch.float32)
                for i in range(bsz):
                    # High probability for observed 2H when world matches good_hcp token
                    if good_tok in inp[i].tolist():
                        logits[i, h2_id] = 6.0
                    else:
                        logits[i, pass_id] = 6.0
                return {"policy_logits": logits}

        class _MockNeuralWrap:
            def __init__(self):
                self.model = _MockBayesModel()
                self.device = torch.device("cpu")

        ctx = PlayContext(
            known_hands={
                Seat.NORTH: list(deal.hands[Seat.NORTH].cards),
                Seat.SOUTH: list(deal.hands[Seat.SOUTH].cards),
            },
            to_play=Seat.SOUTH,
            level=2,
            strain=Strain.HEARTS,
            declarer=Seat.EAST,
            calls=calls,
            dealer=Seat.NORTH,
        )
        # Put bad world first with equal symbolic prior; Bayes should flip good world to #1
        out = bayes_bid_reweight_worlds(
            _MockNeuralWrap(),
            ctx,
            [(w_bad, 1.0), (w_good, 1.0)],
            num_worlds=2,
            bayes_bid_beta=1.0,
        )
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0][0][Seat.EAST], w_good[Seat.EAST])
        self.assertAlmostEqual(out[0][1], 1.0, places=5)
        self.assertLess(out[1][1], out[0][1])

        # With beta=0.0, order is preserved unchanged
        out_zero = bayes_bid_reweight_worlds(
            _MockNeuralWrap(),
            ctx,
            [(w_bad, 1.0), (w_good, 1.0)],
            num_worlds=2,
            bayes_bid_beta=0.0,
        )
        self.assertEqual(out_zero[0][0][Seat.EAST], w_bad[Seat.EAST])

    def test_single_dummy_ev_bid_rollout_and_opening_lead(self):
        from unittest import mock
        from bid.bridge_tokenizer import call_to_action_id
        from bid.dds import DDSolver
        from bid.single_dummy_nn import SingleDummyContractEvaluator

        sd_path = os.path.join(REPO_ROOT, "data", "ben_sd_lead.pt")
        if not os.path.exists(sd_path):
            self.skipTest("data/ben_sd_lead.pt not present")
        sd_eval = SingleDummyContractEvaluator.from_checkpoint(sd_path, device="cpu")
        deal = build_deals(1, seed=212, include_stratified=False)[0]

        # Direct test of predict_tricks_for_leads
        lead_hand = list(deal.hands[Seat.WEST].cards)
        cands = lead_hand[:3]
        probs = sd_eval.predict_tricks_for_leads(
            [deal] * len(cands),
            [Strain.NT] * len(cands),
            [Seat.SOUTH] * len(cands),
            cands,
        )
        self.assertEqual(tuple(probs.shape), (3, 14))
        for row in probs:
            self.assertAlmostEqual(float(row.sum().item()), 1.0, places=4)

        # Bid EV rollout with sd_blend=1.0 skips DDSolver.get_tricks
        pass_c = Call(CallType.PASS)
        s4_c = Call(CallType.BID, 4, Strain.SPADES)
        pass_id = call_to_action_id(pass_c)
        s4_id = call_to_action_id(s4_c)
        probs_close = torch.zeros(90, dtype=torch.float32)
        probs_close[pass_id] = 0.45
        probs_close[s4_id] = 0.42
        belief_uniform = torch.full((52, 4), 0.25, dtype=torch.float32)

        class _MockNeural:
            def choose_call(self, hand, history, seat, dealer, vuln=0):
                return pass_c, {
                    "source": "bridge_llm",
                    "action_id": pass_id,
                    "entropy": 0.85,
                    "prob": 0.45,
                    "policy_probs": probs_close,
                    "expected_tricks": 9.0,
                    "expected_imp": 0.0,
                    "belief_probs": belief_uniform,
                }

        class _PassCont:
            def best_call(self, hand, history, seat, dealer, vuln=0):
                return Call(CallType.PASS)

        hist = [
            Call(CallType.BID, 1, Strain.SPADES),
            Call(CallType.PASS),
            Call(CallType.BID, 2, Strain.SPADES),
            Call(CallType.PASS),
        ]
        hybrid_sd = BridgeLLMHybridAgent(
            neural=_MockNeural(),
            bid_worlds=4,
            bid_top_k=2,
            bid_entropy_threshold=0.35,
            continuation_bidder=_PassCont(),
            sd_evaluator=sd_eval,
            sd_blend=1.0,
            seed=77,
        )
        with mock.patch.object(DDSolver, "get_tricks", side_effect=AssertionError("SD should skip DD")):
            chosen, info = hybrid_sd.choose_call(
                deal.hands[Seat.NORTH], hist, Seat.NORTH, Seat.NORTH, vuln=0
            )
        self.assertIn(chosen, (pass_c, s4_c))
        self.assertEqual(info["source"], "bridge_llm_bid_ev")
        self.assertIn("PASS", info["bid_ev"])
        self.assertIn("4S", info["bid_ev"])

        # Opening lead evaluation at ply == 0 attaches sd_lead_ev and returns legal card
        hybrid_lead = BridgeLLMHybridAgent(
            neural=self.neural,
            num_worlds=4,
            sd_evaluator=sd_eval,
            sd_lead_weight=0.5,
            entropy_threshold=0.0,
            seed=77,
        )
        lead_card, lead_info = hybrid_lead.choose_card(
            hand=deal.hands[Seat.WEST].cards,
            played=[],
            calls=[Call(CallType.BID, 3, Strain.NT)],
            to_play=Seat.WEST,
            dealer=Seat.SOUTH,
            declarer=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            doubled=0,
            vuln=deal.vuln,
            dummy_cards=None,
        )
        self.assertIn(lead_card, deal.hands[Seat.WEST].cards)
        self.assertEqual(lead_info["source"], "bridge_llm_hybrid")
        self.assertIn("sd_lead_ev", lead_info)
        self.assertGreater(len(lead_info["sd_lead_ev"]), 0)

    def test_jepa_reweight_worlds_prefers_matching_deal_embedding(self):
        from bid.bridge_llm_hybrid import jepa_reweight_worlds
        from bid.bridge_tokenizer import card_to_id52

        cfg = BridgeLLMConfig.from_preset("tiny", max_seq_len=128, use_jepa=True, jepa_dim=64)
        model = BridgeLLM(cfg).to("cpu")
        neural = BridgeLLMAgent(model, device="cpu", temperature=0.0)
        deal = build_deals(1, seed=212, include_stratified=False)[0]
        w_true = {s: list(deal.hands[s].cards) for s in Seat}
        w_swap = {
            Seat.NORTH: list(deal.hands[Seat.NORTH].cards),
            Seat.SOUTH: list(deal.hands[Seat.SOUTH].cards),
            Seat.EAST: list(deal.hands[Seat.WEST].cards),
            Seat.WEST: list(deal.hands[Seat.EAST].cards),
        }
        # Set jepa_pred equal to true deal's encoded embedding (viewed from SOUTH)
        bt = torch.zeros((1, 52), dtype=torch.long)
        for s, cards in w_true.items():
            rel = (int(s.value) - int(Seat.SOUTH.value)) % 4
            for c in cards:
                bt[0, card_to_id52(c)] = rel
        with torch.no_grad():
            jepa_pred = model.encode_deal(bt)[0]

        ctx = PlayContext(
            known_hands={Seat.SOUTH: list(deal.hands[Seat.SOUTH].cards)},
            to_play=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            declarer=Seat.SOUTH,
        )
        out = jepa_reweight_worlds(
            neural,
            ctx,
            [(w_swap, 1.0), (w_true, 1.0)],
            num_worlds=2,
            jepa_pred=jepa_pred,
            jepa_beta=2.0,
        )
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0][0][Seat.EAST], w_true[Seat.EAST])
        self.assertAlmostEqual(out[0][1], 1.0, places=5)
        self.assertLess(out[1][1], out[0][1])


if __name__ == "__main__":
    unittest.main()
