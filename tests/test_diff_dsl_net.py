import os
import sys
import tempfile
import unittest

import torch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
if os.path.join(REPO_ROOT, "research") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "research"))

import gpu_arena as ga
import jps_search as jps
from bid.diff_dsl_net import BidExplanation, DiffDSLNet
from bid.eval_vs_dds import build_deals


class TestDiffDSLNetAndJPS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dsl_path = os.path.join(REPO_ROOT, "system", "brill_gpu_evolved.dsl")
        cls.deals = build_deals(16, seed=7, include_stratified=False)
        full_bundle = ga.DealBundle.load(os.path.join(REPO_ROOT, "data", "colab_bundle_500.pt"), device="cpu")
        cls.bundle = jps.slice_bundle(full_bundle, torch.arange(16))

    def test_exact_parity_with_tensor_decision_net(self):
        t_net = ga.TensorDecisionNet.from_dsl(self.dsl_path, device="cpu")
        d_net = DiffDSLNet.from_dsl(self.dsl_path, device="cpu")

        env = ga.BatchedAuctionEnv(self.bundle)
        env.passes_since_last_np = torch.zeros(env.B, dtype=torch.long)
        total = 0
        mismatches = 0
        for _ in range(20):
            if bool(env.done.all().item()):
                break
            X, seat = env.build_features()
            lmask = env.legal_mask(seat)
            _, tc = t_net.call_scores(X, lmask)
            _, dc = d_net.call_scores(X, lmask, soft=False)
            active = ~env.done
            total += int(active.sum().item())
            mismatches += int((tc[active] != dc[active]).sum().item())
            env.step(dc)
        self.assertGreater(total, 50)
        self.assertEqual(mismatches, 0)

    def test_every_bid_is_explainable(self):
        d_net = DiffDSLNet.from_dsl(self.dsl_path, device="cpu")
        env = ga.BatchedAuctionEnv(self.bundle)
        env.passes_since_last_np = torch.zeros(env.B, dtype=torch.long)
        X, seat = env.build_features()
        lmask = env.legal_mask(seat)
        _, calls = d_net.call_scores(X, lmask, soft=False)
        exps = d_net.explain_batch(X, lmask)

        self.assertEqual(len(exps), self.bundle.num_boards)
        for b, ex in enumerate(exps):
            self.assertIsInstance(ex, BidExplanation)
            self.assertEqual(ex.call_idx, int(calls[b].item()))
            cot = ex.to_cot_str()
            self.assertTrue(cot.startswith("EXPLANATION "))
            self.assertTrue(cot.endswith(f"-> BID {ex.call_str}"))
            for atom_trace in ex.conditions:
                self.assertTrue(atom_trace.satisfied)

        # Single-hand explainability check
        deal0 = self.deals[0]
        hand_ex = d_net.explain_hand(
            deal0.hands[deal0.dealer], [], deal0.dealer, deal0.dealer, deal0.vuln
        )
        self.assertEqual(hand_ex.call_str, exps[0].call_str)
        self.assertEqual(hand_ex.rule_id, exps[0].rule_id)

    def test_ste_gradients_and_round_trip_dsl_export(self):
        d_net = DiffDSLNet.from_dsl(self.dsl_path, device="cpu")
        env = ga.BatchedAuctionEnv(self.bundle)
        env.passes_since_last_np = torch.zeros(env.B, dtype=torch.long)
        X, seat = env.build_features()
        lmask = env.legal_mask(seat)

        out = d_net.forward(X, lmask, soft=True)
        loss = -out["pi"][:, 1:10].sum() + out["v"].sum()
        loss.backward()
        self.assertIsNotNone(d_net.atom_val.grad)
        self.assertIsNotNone(d_net.rule_call_logits.grad)
        self.assertGreater(float(d_net.atom_val.grad.abs().sum().item()), 0.0)
        self.assertGreater(float(d_net.rule_call_logits.grad.abs().sum().item()), 0.0)

        with tempfile.NamedTemporaryFile(suffix=".dsl") as tf:
            d_net.export_dsl(tf.name)
            reloaded = ga.TensorDecisionNet.from_dsl(tf.name, device="cpu")
            orig = ga.TensorDecisionNet.from_dsl(self.dsl_path, device="cpu")
            _, s_orig = ga.play_boards_batched(self.bundle, orig, orig)
            _, s_rel = ga.play_boards_batched(self.bundle, reloaded, reloaded)
            self.assertTrue(torch.equal(s_orig, s_rel))

    def test_jps_coupled_override_and_shrinkage(self):
        t_net = ga.TensorDecisionNet.from_dsl(self.dsl_path, device="cpu")
        s1, s2, active_mask, pair_tensors = jps.record_jps_coupling_and_baseline(
            self.bundle, t_net, t_net
        )
        self.assertEqual(s1.shape[0], self.bundle.num_boards)
        self.assertEqual(active_mask.shape, (self.bundle.num_boards, t_net.num_rules))

        shrunk_small = jps.jps_shrink_edge(20.0, cnt=2, total_boards=100, lambda_shrink=15.0)
        shrunk_large = jps.jps_shrink_edge(20.0, cnt=50, total_boards=100, lambda_shrink=15.0)
        self.assertGreater(shrunk_large, shrunk_small)

    def test_program1_to_4_features_and_bayesian_search(self):
        from bid.bayesian_search import BayesianSingleDummyBidder
        from bid.eval_vs_dds import parse_call
        from bid.models import Seat

        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        bidder = BayesianSingleDummyBidder(jps_dsl, num_worlds=4, pool_size=40)
        deal9 = self.deals[9]  # Board 10 (seed=7): 1S - P - 2NT - P - 3D - P - 4S - P - 4NT
        hist = [parse_call(c) for c in ("1S", "PASS", "2NT", "PASS", "3D", "PASS", "4S", "PASS")]
        call, exp = bidder.decide_with_explanation(
            deal9.hands[Seat.NORTH], hist, Seat.NORTH, deal9.dealer, deal9.vuln
        )
        self.assertEqual(str(call), "4NT")
        self.assertTrue(exp.to_cot_str().endswith("-> BID 4NT"))

    def test_tensor_arena_batch_dds_compaction_and_head_invariance(self):
        from bid import tensor_arena as ta
        from bid.bayesian_search import BayesianSingleDummyBidder
        from bid.conventions_fsm import CONV_CONTROL_CUEBID, CONV_LEBENSOHL_2NT, CONV_PREEMPT_X_RESP, CONV_TWO_SUITED_ADV
        from bid.dds import DDSolver
        from bid.decision_net import RuleCondition
        from bid.diff_dsl_net import simplify_rule_conditions

        # 1. Clean batch CalcAllTablesPBN parity with single-board solve_dd_table
        batch_deals = self.deals[:6]
        for d in batch_deals:
            d._dd_table = None
        batch_tables = DDSolver.solve_dd_tables_batch(batch_deals)
        for d, bt in zip(batch_deals, batch_tables):
            d._dd_table = None
            single_t = DDSolver.solve_dd_table(d)
            self.assertEqual(bt, single_t)

        # 2. Condition simplification & contradiction detection
        conds = [
            RuleCondition("hcp", "<=", 21),
            RuleCondition("hcp", "<=", 10.5),
            RuleCondition("hcp", ">=", 6),
            RuleCondition("hcp", ">=", 8),
        ]
        simp, bad = simplify_rule_conditions(conds)
        self.assertFalse(bad)
        self.assertEqual([(c.op, c.value) for c in simp], [("<=", 10.5), (">=", 8)])

        _, bad_contra = simplify_rule_conditions([
            RuleCondition("hcp", ">=", 15),
            RuleCondition("hcp", "<=", 12),
        ])
        self.assertTrue(bad_contra)

        # 3. Rule-count invariance of DiffDSLNet fixed-width heads across split mutations
        d_net = DiffDSLNet.from_dsl(self.dsl_path, device="cpu")
        pt_tmp = os.path.join(REPO_ROOT, "data", "diff_dsl_jps.pt")
        if os.path.exists(pt_tmp):
            d_net.load_weights_if_available(pt_tmp)
        r_new = d_net.clone_and_split_rule(0, "TEST_SPLIT_RULE", "hcp", ">=", 10.0, ga.IDX_PASS)
        self.assertEqual(r_new, d_net.num_rules - 1)
        env = ta.BatchedAuctionEnv(self.bundle)
        X, seat = env.build_features()
        lmask = env.legal_mask(seat)
        out = d_net.forward(X, lmask, soft=True)
        self.assertEqual(out["pred_dd_tricks"].shape, (self.bundle.num_boards, 10))
        self.assertEqual(out["infer_partner"].shape, (self.bundle.num_boards, 5))
        self.assertEqual(out["v"].shape, (self.bundle.num_boards, 1))

        # 4. Calibrated BayesianSingleDummyBidder initializes cleanly
        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        bidder = BayesianSingleDummyBidder(jps_dsl, num_worlds=4, pool_size=24)
        self.assertIsInstance(bool(bidder.diff_net.heads_calibrated.item()), bool)

    def test_three_seat_belief_and_dd_cliff_heads(self):
        d_net = DiffDSLNet.from_dsl(os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl"), device="cpu")
        pt_tmp = os.path.join(REPO_ROOT, "data", "diff_dsl_jps.pt")
        if os.path.exists(pt_tmp):
            d_net.load_weights_if_available(pt_tmp)
        env = ga.BatchedAuctionEnv(self.bundle)
        X, seat = env.build_features()
        lmask = env.legal_mask(seat)
        out = d_net.forward(X, lmask, soft=True)

        self.assertEqual(out["infer_partner"].shape, (self.bundle.num_boards, 5))
        self.assertEqual(out["infer_seats"].shape, (self.bundle.num_boards, 15))
        self.assertEqual(out["pred_dd_tricks"].shape, (self.bundle.num_boards, 10))
        self.assertEqual(out["pred_dd_cliffs"].shape, (self.bundle.num_boards, 10, 5))
        self.assertTrue(torch.equal(out["infer_partner"], out["infer_seats"][:, 5:10]))

        # Loss backward through 3-seat belief + cliff head
        loss = out["infer_seats"].sum() + out["pred_dd_cliffs"].sum()
        loss.backward()
        self.assertGreater(float(d_net.seat_belief_net[0].weight.grad.abs().sum().item()), 0.0)
        self.assertGreater(float(d_net.dd_cliff_head[0].weight.grad.abs().sum().item()), 0.0)

    def test_ben_inspired_bayesian_search_and_round_robin(self):
        from bid.bayesian_search import BayesianSingleDummyBidder, compute_weighted_round_robin_imps
        from bid.eval_vs_dds import parse_call
        from bid.models import Seat

        # 1. Exact posterior-weighted round-robin IMPs
        c0 = torch.tensor([420.0, 420.0, 420.0, 420.0])
        c1 = torch.tensor([980.0, 980.0, 420.0, -50.0])
        c2 = torch.tensor([-100.0, -100.0, -100.0, -100.0])
        rr_even = compute_weighted_round_robin_imps([c0, c1, c2], torch.tensor([0.25, 0.25, 0.25, 0.25]))
        rr_slam_heavy = compute_weighted_round_robin_imps([c0, c1, c2], torch.tensor([0.45, 0.45, 0.05, 0.05]))
        self.assertEqual(len(rr_even), 3)
        self.assertGreater(rr_slam_heavy[1], rr_even[1])
        self.assertLess(rr_even[2], rr_even[0])

        # 2. Constructive sampling, opponent separation, RKCB & penalty-X guardrails
        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        opp_dsl = os.path.join(REPO_ROOT, "system", "brill.dsl")
        bidder = BayesianSingleDummyBidder(
            jps_dsl,
            num_worlds=4,
            pool_size=36,
            opp_dsl_or_net=opp_dsl if os.path.exists(opp_dsl) else None,
        )
        deal0 = self.deals[0]
        hist = [parse_call(c) for c in ("1S", "PASS", "2NT", "PASS")]
        worlds, weights, quality = bidder._sample_consistent_worlds(
            deal0.dealer, deal0.hands[deal0.dealer], hist, deal0.dealer, deal0.vuln
        )
        self.assertEqual(len(worlds), 4)
        self.assertAlmostEqual(float(weights.sum().item()), 1.0, places=4)
        self.assertGreaterEqual(quality, 0.0)
        self.assertLessEqual(quality, 1.0)

        call, exp = bidder.decide_with_explanation(
            self.deals[1].hands[Seat.SOUTH],
            [parse_call(c) for c in ("1H", "1S", "2H", "2S")],
            Seat.SOUTH,
            self.deals[1].dealer,
            self.deals[1].vuln,
        )
        self.assertTrue(exp.to_cot_str().endswith(f"-> BID {call}"))

    def test_epbot_adapter_ben_pytorch_and_par_swing_miner(self):
        from bid.decision_net import DecisionNet
        from bid.epbot_adapter import (
            BBSAConventionCard,
            BENPyTorchBidder,
            EPBotAdapter,
            hand_satisfies_rkcb,
        )
        from bid.eval_vs_dds import load_decision_net_dsl, parse_call
        from bid.models import Hand, Seat
        import par_swing_miner as psm

        cc = BBSAConventionCard()
        self.assertEqual(cc.rkcb_style, "1430")
        adapter = EPBotAdapter(bbsa_path="")
        # Forcing check: 1S - P - 2NT (Jacoby) - P -> must NOT pass
        hist_j2nt = [parse_call(c) for c in ("1S", "PASS", "2NT", "PASS")]
        self.assertTrue(adapter.is_forcing_partner_call(hist_j2nt, Seat.NORTH, Seat.NORTH))
        # Quantitative 1NT - P - 4NT - P is NOT forcing
        hist_quant = [parse_call(c) for c in ("1NT", "PASS", "4NT", "PASS")]
        self.assertFalse(adapter.is_forcing_partner_call(hist_quant, Seat.NORTH, Seat.NORTH))
        # RKCB extraction: 1S - P - 2NT - P - 4NT - P - 5S -> 2 keycards + SQ
        hist_rkcb = [parse_call(c) for c in ("1S", "PASS", "2NT", "PASS", "4NT", "PASS", "5S", "PASS")]
        rkcb = adapter.extract_rkcb_constraints(hist_rkcb, Seat.NORTH, Seat.NORTH)
        self.assertIn(Seat.SOUTH, rkcb)
        self.assertEqual(rkcb[Seat.SOUTH]["queen"], 1)
        h_2kc_sq = Hand.from_string("SKQ543 HA54 D432 C32")
        self.assertTrue(hand_satisfies_rkcb(h_2kc_sq, rkcb[Seat.SOUTH]))

        # BENPyTorchBidder test (loaded checkpoint if present)
        ben_pt = os.path.join(REPO_ROOT, "data", "ben_21gf_bidder.pt")
        if os.path.exists(ben_pt):
            ben = BENPyTorchBidder.from_checkpoint(ben_pt)
            deal0 = self.deals[0]
            acts = ben.actions(deal0.hands[deal0.dealer], [], deal0.dealer, deal0.dealer, deal0.vuln)
            self.assertEqual(len(acts), 1)

        # Par-swing miner smoke check on 4 boards
        net = load_decision_net_dsl(os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl"))
        rep = psm.mine_par_swings(self.deals[:4], net, net, deterministic=True)
        self.assertEqual(rep["n_boards"], 4)
        self.assertEqual(sum(rep["buckets"].values()), 4)

    def test_single_dummy_nn_and_round6_integrity(self):
        from bid.bayesian_search import BayesianSingleDummyBidder
        from bid.eval_vs_dds import load_decision_net_dsl, parse_call
        from bid.models import Seat, Strain
        from bid.single_dummy_nn import SingleDummyContractEvaluator, hand_to_ben32

        vec32 = hand_to_ben32(self.deals[0].hands[Seat.SOUTH])
        self.assertEqual(tuple(vec32.shape), (32,))
        self.assertAlmostEqual(float(vec32.sum().item()), 13.0, places=5)

        sd_pt = os.path.join(REPO_ROOT, "data", "ben_sd_lead.pt")
        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        if os.path.exists(sd_pt):
            sd_eval = SingleDummyContractEvaluator.from_checkpoint(sd_pt, device="cpu")
            leads, probs = sd_eval.predict_lead_and_tricks(
                self.deals[:4],
                [3, 4, 4, 2],
                [Strain.NT, Strain.SPADES, Strain.HEARTS, Strain.CLUBS],
                [Seat.SOUTH, Seat.NORTH, Seat.EAST, Seat.WEST],
                [0, 0, 1, 0],
            )
            self.assertEqual(tuple(leads.shape), (4,))
            self.assertTrue(bool(((leads >= 0) & (leads < 32)).all().item()))
            self.assertEqual(tuple(probs.shape), (4, 14))
            self.assertTrue(torch.allclose(probs.sum(dim=-1), torch.ones(4), atol=1e-4))

            # Verify SD evaluator scores batched auction terminals
            t_jps = ga.TensorDecisionNet.from_dsl(jps_dsl, device="cpu")
            env_sd = ga.BatchedAuctionEnv(self.bundle)
            for _ in range(25):
                if bool(env_sd.done.all().item()):
                    break
                X, seat = env_sd.build_features()
                _, act = t_jps.call_scores(X, env_sd.legal_mask(seat))
                env_sd.step(act)
            sd_scores = sd_eval.evaluate_env_terminals(self.deals[:16], env_sd)
            self.assertEqual(tuple(sd_scores.shape), (16,))
            self.assertTrue(bool(torch.isfinite(sd_scores).all().item()))

            # Verify BayesianSingleDummyBidder in both "sd" and "hybrid" modes
            hist = [parse_call(c) for c in ("1H", "1S", "2H", "2S")]
            for mode in ("sd", "hybrid"):
                bidder = BayesianSingleDummyBidder(
                    jps_dsl,
                    num_worlds=4,
                    pool_size=24,
                    eval_mode=mode,
                    sd_weights_path=sd_pt,
                )
                call, exp = bidder.decide_with_explanation(
                    self.deals[1].hands[Seat.SOUTH],
                    hist,
                    Seat.SOUTH,
                    self.deals[1].dealer,
                    self.deals[1].vuln,
                )
                self.assertTrue(exp.to_cot_str().endswith(f"-> BID {call}"))

        # Verify Round 6 distilled BEN opponent DSL compiles
        ben_dsl = os.path.join(REPO_ROOT, "system", "ben_21gf_distilled.dsl")
        ben_net = ga.TensorDecisionNet.from_dsl(ben_dsl, device="cpu")
        self.assertGreaterEqual(ben_net.num_rules, 400)

        # Verify Round 6 high-priority conventions (>=61 rules with prio >= 900) and 0-mismatch parity
        raw_jps_net = load_decision_net_dsl(jps_dsl)
        self.assertGreaterEqual(len([r for r in raw_jps_net.rules if r.priority >= 900]), 61)
        t_net = ga.TensorDecisionNet.from_dsl(jps_dsl, device="cpu")
        d_net = DiffDSLNet.from_dsl(jps_dsl, device="cpu")

        env = ga.BatchedAuctionEnv(self.bundle)
        env.passes_since_last_np = torch.zeros(env.B, dtype=torch.long)
        mismatches = 0
        total = 0
        for _ in range(25):
            if bool(env.done.all().item()):
                break
            X, seat = env.build_features()
            lmask = env.legal_mask(seat)
            _, tc = t_net.call_scores(X, lmask)
            _, dc = d_net.call_scores(X, lmask, soft=False)
            active = ~env.done
            total += int(active.sum().item())
            mismatches += int((tc[active] != dc[active]).sum().item())
            env.step(dc)
        self.assertGreater(total, 40)
        self.assertEqual(mismatches, 0)

    def test_tracks_1_to_4_subslice_beam2_and_two_stage_bayes(self):
        import subslice_distill as ssd
        import team_match as tm
        from bid.bayesian_search import BayesianSingleDummyBidder
        from bid.eval_vs_dds import load_decision_net_dsl
        from bid.features import BridgeFeatures
        from bid.models import Call, CallType, Seat, Strain

        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        t_net = ga.TensorDecisionNet.from_dsl(jps_dsl, device="cpu")

        # Track 1: 16 sub-slice masks have 0 pairwise overlap across non-opening states
        env = ga.BatchedAuctionEnv(self.bundle)
        env.passes_since_last_np = torch.zeros(env.B, dtype=torch.long)
        x_batches = []
        for _ in range(10):
            if bool(env.done.all().item()):
                break
            x_cur, seat = env.build_features()
            active = ~env.done
            if bool(active.any().item()):
                x_batches.append(x_cur[active])
            lmask = env.legal_mask(seat)
            _, tc = t_net.call_scores(x_cur, lmask)
            env.step(tc)
        x_all = torch.cat(x_batches, dim=0)
        masks = ssd.build_subslice_masks(x_all)
        self.assertEqual(len(masks), 16)
        stacked = torch.stack([masks[k].to(torch.long) for k in sorted(masks.keys())], dim=0)
        self.assertEqual(int((stacked.sum(dim=0) > 1).sum().item()), 0)
        self.assertGreater(int(stacked.sum().item()), 10)

        # Verify scalar classify_subslice_dict agrees with tensor build_subslice_masks
        single_b = jps.slice_bundle(self.bundle, torch.arange(1))
        sample_auctions = [
            ([Call(CallType.BID, 2, Strain.HEARTS)], "S04_over_weak2"),
            ([Call(CallType.BID, 1, Strain.HEARTS), Call(CallType.PASS)], "S14_uncont_resp_1M"),
            ([Call(CallType.BID, 1, Strain.HEARTS), Call(CallType.BID, 2, Strain.CLUBS)], "S08_resp_vs_interference"),
        ]
        dealer0 = Seat(int(single_b.dealers[0].item()))
        for hist, expected_slice in sample_auctions:
            turn_seat = Seat((dealer0.value + len(hist)) % 4)
            env1 = ga.BatchedAuctionEnv(single_b)
            env1.passes_since_last_np = torch.zeros(1, dtype=torch.long)
            for c_hist in hist:
                c_code = ga.CALL_TO_IDX[str(c_hist)]
                env1.step(torch.tensor([c_code], dtype=torch.long))
            x1, _ = env1.build_features()
            m1 = ssd.build_subslice_masks(x1)
            hit_slices = [k for k, v in m1.items() if bool(v[0].item())]
            self.assertEqual(hit_slices, [expected_slice])
            deal0 = self.deals[0]
            feats = BridgeFeatures.extract_all(deal0.hands[turn_seat], hist, turn_seat, dealer0, deal0.vuln)
            self.assertEqual(ssd.classify_subslice_dict(feats), expected_slice)

        # Track 4: clone_and_split_rule_multi + DSL round-trip + Stage 3b beam2 search
        d_small = DiffDSLNet.from_dsl(self.dsl_path, device="cpu")
        parent_idx = next(
            i for i in range(d_small.num_rules)
            if not bool(d_small.rule_neg[i].item()) and float(d_small.rule_prio_param[i].item()) < 900.0
        )
        new_call_idx = ga.CALL_TO_IDX["PASS"]
        if int(d_small.rule_call[parent_idx].item()) == new_call_idx:
            new_call_idx = ga.CALL_TO_IDX["1NT"]
        new_idx = d_small.clone_and_split_rule_multi(
            parent_idx,
            "UT_BEAM2_SPLIT",
            [("hcp", ">=", 9.0), ("controls", ">=", 2.0)],
            new_call_idx,
            prio_bump=1.5,
        )
        self.assertEqual(d_small.rule_ids[new_idx], "UT_BEAM2_SPLIT")
        with tempfile.TemporaryDirectory() as td:
            tmp_dsl = os.path.join(td, "beam2_roundtrip.dsl")
            d_small.export_dsl(tmp_dsl)
            t_rt = ga.TensorDecisionNet.from_dsl(tmp_dsl, device="cpu")
            d_rt = DiffDSLNet.from_dsl(tmp_dsl, device="cpu")
            self.assertIn("UT_BEAM2_SPLIT", d_rt.rule_ids)
            env_rt = ga.BatchedAuctionEnv(self.bundle)
            env_rt.passes_since_last_np = torch.zeros(env_rt.B, dtype=torch.long)
            rt_mismatches = 0
            for _ in range(12):
                if bool(env_rt.done.all().item()):
                    break
                xr, sr = env_rt.build_features()
                lm = env_rt.legal_mask(sr)
                _, tc_r = t_rt.call_scores(xr, lm)
                _, dc_r = d_rt.call_scores(xr, lm, soft=False)
                act_r = ~env_rt.done
                rt_mismatches += int((tc_r[act_r] != dc_r[act_r]).sum().item())
                env_rt.step(dc_r)
            self.assertEqual(rt_mismatches, 0)

        opp_small = ga.TensorDecisionNet.from_dsl(self.dsl_path, device="cpu")
        beam2_res = jps.search_jps_beam2_splits_on_diff_net(
            self.bundle,
            self.bundle,
            d_small,
            [opp_small],
            min_train_gain=0.1,
            min_train_t=0.1,
            beam_width=3,
            gen_idx=99,
        )
        self.assertIsInstance(beam2_res, list)

        # Track 3: two-stage K=12 Bayesian bidder with auto opponent pool
        sd_pt = os.path.join(REPO_ROOT, "data", "ben_sd_lead.pt")
        if os.path.exists(sd_pt):
            bayes_auto = BayesianSingleDummyBidder(
                jps_dsl,
                num_worlds=12,
                pool_size=48,
                opp_dsl_or_net="auto",
                eval_mode="hybrid",
                sd_weights_path=sd_pt,
            )
            self.assertGreaterEqual(len(bayes_auto.opp_t_nets), 2)
            cont_hist = [
                Call(CallType.BID, 1, Strain.HEARTS),
                Call(CallType.BID, 2, Strain.CLUBS),
                Call(CallType.BID, 2, Strain.HEARTS),
                Call(CallType.BID, 3, Strain.CLUBS),
            ]
            dealer0 = Seat.NORTH
            my_seat = Seat((dealer0.value + len(cont_hist)) % 4)
            b_call, b_exp = bayes_auto.decide_with_explanation(
                self.deals[0].hands[my_seat],
                cont_hist,
                my_seat,
                dealer0,
                self.deals[0].vuln,
            )
            self.assertIsInstance(b_exp, BidExplanation)
            self.assertTrue(b_exp.to_cot_str().endswith(f"-> BID {b_call}"))

        # team_match two-table OR contested helper + final brill_jps_diff invariants
        uncont_h = [Call(CallType.BID, 1, Strain.HEARTS), Call(CallType.PASS), Call(CallType.BID, 2, Strain.HEARTS), Call(CallType.PASS)]
        cont_h = [Call(CallType.BID, 1, Strain.HEARTS), Call(CallType.BID, 2, Strain.CLUBS), Call(CallType.PASS), Call(CallType.PASS)]
        self.assertFalse(tm.contested(uncont_h, Seat.NORTH) or tm.contested(uncont_h, Seat.NORTH))
        self.assertTrue(tm.contested(uncont_h, Seat.NORTH) or tm.contested(cont_h, Seat.NORTH))

        from bid.decision_net import DecisionNet, DecisionNetRule, RuleCondition

        final_net = load_decision_net_dsl(jps_dsl)
        self.assertGreaterEqual(len([r for r in final_net.rules if r.priority >= 900]), 61)
        self.assertEqual(len([r for r in final_net.rules if r.rule_id.startswith("T1_") and str(r.call) == "X"]), 0)
        self.assertGreaterEqual(len([r for r in final_net.rules if r.rule_id.startswith("T1_")]), 2)

        # Verify Track 1 per-opponent non-regression gate rejects rules hurting one opponent
        bad_rule = DecisionNetRule(
            "UT_BAD_OPP_DROP",
            Call(CallType.BID, 2, Strain.CLUBS),
            [RuleCondition("hcp", ">=", 0)],
            priority=450,
            is_negative=False,
        )
        orig_delta = ssd._sparse_rule_delta_sum
        fake_seq = iter([
            (40.0, torch.empty(0, dtype=torch.long)),
            (40.0, torch.empty(0, dtype=torch.long)),
            (30.0, torch.empty(0, dtype=torch.long)),
            (-15.0, torch.empty(0, dtype=torch.long)),
        ])
        ssd._sparse_rule_delta_sum = lambda *a, **kw: next(fake_seq)
        try:
            _, acc_bad = ssd.gate_rules_multi_opponent(
                final_net,
                [(1.0, bad_rule, {"n_leaf": 20, "n_changed": 10, "t_stat": 2.0})],
                self.bundle,
                self.bundle,
                [t_net, t_net],
                min_train_gain=1.0,
                max_opp_val_drop=2.0,
            )
            self.assertEqual(len(acc_bad), 0)
        finally:
            ssd._sparse_rule_delta_sum = orig_delta

    def test_round8_sd_bundle_brill_comp_early_bayes_and_opp_nn(self):
        import json
        import brill_to_dsl
        from bid.bayesian_search import BayesianSingleDummyBidder
        from bid.eval_vs_dds import load_decision_net_dsl
        from bid.models import Call, CallType, Seat, Strain
        from bid.opp_policy_nn import OpponentPolicyNet, extract_recent_calls
        from bid.single_dummy_nn import SingleDummyContractEvaluator

        # 1. SD-bundle trick probability precomputation, slicing & score blending
        sd_pt = os.path.join(REPO_ROOT, "data", "ben_sd_lead.pt")
        self.assertTrue(os.path.exists(sd_pt))
        sd_eval = SingleDummyContractEvaluator.from_checkpoint(sd_pt, device="cpu")
        sd_probs = sd_eval.precompute_bundle_sd_trick_probs(self.bundle)
        self.assertEqual(tuple(sd_probs.shape), (self.bundle.num_boards, 4, 5, 14))
        self.assertEqual(sd_probs.dtype, torch.float16)
        self.assertTrue(bool(torch.isfinite(sd_probs).all().item()))
        row_sums = sd_probs.to(torch.float32).sum(dim=-1)
        self.assertTrue(bool(((row_sums >= 0.99) & (row_sums <= 1.01)).all().item()))

        b0 = jps.slice_bundle(self.bundle, torch.arange(8))
        b1 = jps.slice_bundle(self.bundle, torch.arange(8))
        b0.sd_trick_probs = sd_probs[:8]
        b0.eval_sd_weight = 0.0
        b1.sd_trick_probs = sd_probs[:8]
        b1.eval_sd_weight = 0.5
        b_sub = jps.slice_bundle(b1, torch.arange(4))
        self.assertIsNotNone(b_sub.sd_trick_probs)
        self.assertEqual(tuple(b_sub.sd_trick_probs.shape), (4, 4, 5, 14))
        self.assertAlmostEqual(float(b_sub.eval_sd_weight), 0.5, places=6)

        env0 = ga.BatchedAuctionEnv(b0)
        env1 = ga.BatchedAuctionEnv(b1)
        for cid in (ga.CALL_TO_IDX["1NT"], ga.CALL_TO_IDX["PASS"], ga.CALL_TO_IDX["PASS"], ga.CALL_TO_IDX["PASS"]):
            act = torch.full((8,), cid, dtype=torch.long)
            env0.step(act)
            env1.step(act)
        self.assertTrue(bool(env0.done.all().item()))
        self.assertGreater(float((env0.terminal_ns_scores() - env1.terminal_ns_scores()).abs().max().item()), 1.0)

        # 2. Exact depth-1..4 Brill auction context & sound competitive constraints
        ctx3 = brill_to_dsl.auction_context_exact("1C-1D-1H")
        self.assertIn(("opening_bid", "==", "1C"), ctx3)
        self.assertIn(("partner_last_call", "==", "1D"), ctx3)
        self.assertIn(("opp_last_call", "==", "1H"), ctx3)
        ctx4 = brill_to_dsl.auction_context_exact("1C-P-1H-1S")
        self.assertIn(("my_last_call", "==", "1C"), ctx4)

        comp_path = os.path.join(REPO_ROOT, "system", "brill_comp_constraints.json")
        self.assertTrue(os.path.exists(comp_path))
        with open(comp_path, "r") as f:
            comp_c = json.load(f)
        self.assertGreaterEqual(len(comp_c), 1000)

        hist_1nt_oc = [
            Call(CallType.BID, 1, Strain.CLUBS),
            Call(CallType.BID, 1, Strain.DIAMONDS),
            Call(CallType.BID, 1, Strain.HEARTS),
            Call(CallType.BID, 1, Strain.NT),
        ]
        cons_none = BayesianSingleDummyBidder._infer_seat_constraints(hist_1nt_oc, Seat.NORTH, comp_constraints=None)
        cons_with = BayesianSingleDummyBidder._infer_seat_constraints(hist_1nt_oc, Seat.NORTH, comp_constraints=comp_c)
        self.assertGreater(cons_with[Seat.WEST]["hcp_lo"], cons_none[Seat.WEST]["hcp_lo"])
        self.assertLess(cons_with[Seat.WEST]["hcp_hi"], cons_none[Seat.WEST]["hcp_hi"])

        # 3. Batched PyTorch OpponentPolicyNet prior
        opp_pt = os.path.join(REPO_ROOT, "data", "opp_policy_prior.pt")
        self.assertTrue(os.path.exists(opp_pt))
        opp_nn = OpponentPolicyNet.from_checkpoint(opp_pt, device="cpu")
        env_nn = ga.BatchedAuctionEnv(b0)
        env_nn.step(torch.full((8,), ga.CALL_TO_IDX["1D"], dtype=torch.long))
        X_nn, seat_nn = env_nn.build_features()
        lmask_nn = env_nn.legal_mask(seat_nn)
        rc_nn = extract_recent_calls(env_nn, hist_len=8)
        probs_nn, best_nn = opp_nn.predict_probs(X_nn, lmask_nn, rc_nn, style_id=0)
        self.assertEqual(tuple(probs_nn.shape), (8, 38))
        self.assertEqual(tuple(best_nn.shape), (8,))
        self.assertTrue(bool(torch.isfinite(probs_nn).all().item()))
        self.assertTrue(bool(((probs_nn.sum(dim=-1) - 1.0).abs() < 1e-4).all().item()))
        self.assertLess(float(probs_nn[~lmask_nn].max().item()), 1e-6)

        # 4. Early-round competitive Bayesian search (opt-in) & S0 pinned defaults + DSL invariants
        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        bayes_def = BayesianSingleDummyBidder(jps_dsl, num_worlds=12, pool_size=48, opp_dsl_or_net=None, eval_mode="dd")
        self.assertFalse(bayes_def.use_comp_constraints)
        self.assertFalse(bayes_def.use_opp_nn)
        self.assertFalse(bayes_def.opp_nn_rollout)
        self.assertFalse(bayes_def.enable_early_comp_search)

        bayes_r8 = BayesianSingleDummyBidder(
            jps_dsl,
            num_worlds=12,
            pool_size=48,
            opp_dsl_or_net="auto",
            eval_mode="hybrid",
            use_comp_constraints=True,
            use_opp_nn=True,
            enable_early_comp_search=True,
        )
        self.assertIsNotNone(bayes_r8.opp_nn)
        self.assertGreaterEqual(len(bayes_r8.comp_constraints), 1000)
        early_hist = [Call(CallType.BID, 1, Strain.DIAMONDS), Call(CallType.BID, 1, Strain.SPADES)]
        c_r8, exp_r8 = bayes_r8.decide_with_explanation(
            self.deals[0].hands[Seat.SOUTH],
            early_hist,
            Seat.SOUTH,
            Seat.NORTH,
            self.deals[0].vuln,
        )
        self.assertIsInstance(exp_r8, BidExplanation)
        self.assertTrue(exp_r8.to_cot_str().endswith(f"-> BID {c_r8}"))

        final_net = load_decision_net_dsl(jps_dsl)
        self.assertGreaterEqual(len([r for r in final_net.rules if r.priority >= 900]), 61)
        self.assertEqual(len([r for r in final_net.rules if r.rule_id.startswith("T1_") and str(r.call) == "X"]), 0)
        self.assertGreaterEqual(len([r for r in final_net.rules if r.rule_id.startswith("BR_COMP_")]), 10)

        t_final = ga.TensorDecisionNet.from_dsl(jps_dsl, device="cpu")
        d_final = DiffDSLNet.from_dsl(jps_dsl, device="cpu")
        env_p = ga.BatchedAuctionEnv(self.bundle)
        mismatches_final = 0
        for _ in range(20):
            if bool(env_p.done.all().item()):
                break
            Xp, sp = env_p.build_features()
            lmp = env_p.legal_mask(sp)
            _, tc_p = t_final.call_scores(Xp, lmp)
            _, dc_p = d_final.call_scores(Xp, lmp, soft=False)
            act_p = ~env_p.done
            mismatches_final += int((tc_p[act_p] != dc_p[act_p]).sum().item())
            env_p.step(dc_p)
        self.assertEqual(mismatches_final, 0)

    def test_partner_opened_tracks_first_bid_seat(self):
        from bid.brill.convert import parse_call
        from bid.eval_vs_dds import load_decision_net_dsl
        from bid.features import BridgeFeatures
        from bid.models import Call, CallType, Hand, Seat, Strain
        from bid.sampling import Deal

        deal = Deal(
            {
                Seat.NORTH: Hand.from_string("ST9 HAKQ52 DQ75 CKT9"),
                Seat.EAST: Hand.from_string("S7543 HJT3 DK98 C843"),
                Seat.SOUTH: Hand.from_string("SQ82 H9 DJT632 CQJ72"),
                Seat.WEST: Hand.from_string("SAKJ6 H8764 DA4 CA65"),
            },
            dealer=Seat.NORTH,
            vuln=0,
        )
        bundle = ga.DealBundle.from_deals([deal], compute_dd=False, device="cpu")
        cases = [
            (["1H", "1S", "PASS"], Seat.WEST, False),
            (["1H", "1S", "X"], Seat.WEST, False),
            (["PASS", "PASS", "1H", "1S"], Seat.NORTH, True),
        ]
        for calls, seat, expected in cases:
            history = [parse_call(call) for call in calls]
            feats = BridgeFeatures.extract_auction_features(history, seat, Seat.NORTH, 0)
            self.assertEqual(feats["partner_opened"], expected, calls)

            env = ga.BatchedAuctionEnv(bundle)
            for call in calls:
                env.step(torch.full((1,), ga.CALL_TO_IDX[call], dtype=torch.long))
            X, current_seats = env.build_features()
            self.assertEqual(int(current_seats[0].item()), seat.value)
            self.assertEqual(
                float(X[0, ga.FEAT_TO_COL["partner_opened"]].item()),
                float(expected),
                calls,
            )

        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        net = load_decision_net_dsl(jps_dsl)
        history = [
            Call(CallType.BID, 1, Strain.HEARTS),
            Call(CallType.BID, 1, Strain.SPADES),
            Call(CallType.DOUBLE),
        ]
        call = net.best_call(deal.hands[Seat.WEST], history, Seat.WEST, Seat.NORTH, 0)
        self.assertNotEqual(str(call), "4S")

    def test_strong_2nt_opener_asks_blackwood_after_partner_3nt(self):
        from bid.brill.convert import parse_call
        from bid.eval_vs_dds import load_decision_net_dsl
        from bid.models import Seat

        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        net = load_decision_net_dsl(jps_dsl)
        diff = DiffDSLNet.from_dsl(jps_dsl, device="cpu")
        deals = build_deals(96, seed=505, include_stratified=False)
        history = [parse_call(call) for call in ("2NT", "PASS", "3NT", "PASS")]

        for board in (9, 58):
            deal = deals[board]
            call = net.best_call(
                deal.hands[Seat.NORTH], history, Seat.NORTH, deal.dealer, deal.vuln
            )
            self.assertEqual(str(call), "4NT", board)
            exp = diff.explain_hand(
                deal.hands[Seat.NORTH], history, Seat.NORTH, deal.dealer, deal.vuln
            )
            self.assertEqual(exp.rule_id, "R11_2NT_3NT_STRONG_6NT")

        negative_cases = (
            (68, Seat.SOUTH, ("PASS", "PASS", "2NT", "PASS", "3NT", "PASS")),
            (33, Seat.WEST, ("PASS", "PASS", "PASS", "2NT", "PASS", "3NT", "PASS")),
        )
        for board, seat, calls in negative_cases:
            deal = deals[board]
            hist = [parse_call(call) for call in calls]
            call = net.best_call(deal.hands[seat], hist, seat, deal.dealer, deal.vuln)
            self.assertEqual(str(call), "PASS", board)
            exp = diff.explain_hand(
                deal.hands[seat], hist, seat, deal.dealer, deal.vuln
            )
            self.assertNotEqual(exp.rule_id, "R11_2NT_3NT_STRONG_6NT")

        deal = deals[9]
        bundle = ga.DealBundle.from_deals([deal], compute_dd=False, device="cpu")
        env = ga.BatchedAuctionEnv(bundle)
        for call in ("2NT", "PASS", "3NT", "PASS"):
            env.step(torch.full((1,), ga.CALL_TO_IDX[call], dtype=torch.long))
        X, seats = env.build_features()
        legal = env.legal_mask(seats)
        tensor_net = ga.TensorDecisionNet.from_dsl(jps_dsl, device="cpu")
        _, tensor_call = tensor_net.call_scores(X, legal)
        _, diff_call = diff.call_scores(X, legal, soft=False)
        self.assertTrue(torch.equal(tensor_call, diff_call))
        self.assertEqual(int(diff_call[0].item()), ga.CALL_TO_IDX["4NT"])

    def test_partner_3h_overcall_raises_to_game_with_five_card_support(self):
        from bid.brill.convert import parse_call
        from bid.eval_vs_dds import load_decision_net_dsl
        from bid.models import Hand, Seat

        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        net = load_decision_net_dsl(jps_dsl)
        diff = DiffDSLNet.from_dsl(jps_dsl, device="cpu")
        deal = build_deals(96, seed=606, include_stratified=False)[92]
        history = [parse_call(call) for call in ("PASS", "1H", "1S", "3H", "PASS")]

        call = net.best_call(
            deal.hands[Seat.EAST], history, Seat.EAST, deal.dealer, deal.vuln
        )
        self.assertEqual(str(call), "4H")
        exp = diff.explain_hand(
            deal.hands[Seat.EAST], history, Seat.EAST, deal.dealer, deal.vuln
        )
        self.assertEqual(exp.rule_id, "R12_PARTNER_3H_RAISE_4H")

        four_hearts = Hand.from_string("S432 H7654 DKQ8 C6")
        call = net.best_call(four_hearts, history, Seat.EAST, Seat.NORTH, 0)
        self.assertEqual(str(call), "PASS")
        exp = diff.explain_hand(four_hearts, history, Seat.EAST, Seat.NORTH, 0)
        self.assertNotEqual(exp.rule_id, "R12_PARTNER_3H_RAISE_4H")

        bundle = ga.DealBundle.from_deals([deal], compute_dd=False, device="cpu")
        env = ga.BatchedAuctionEnv(bundle)
        for call in ("PASS", "1H", "1S", "3H", "PASS"):
            env.step(torch.full((1,), ga.CALL_TO_IDX[call], dtype=torch.long))
        X, seats = env.build_features()
        legal = env.legal_mask(seats)
        tensor_net = ga.TensorDecisionNet.from_dsl(jps_dsl, device="cpu")
        _, tensor_call = tensor_net.call_scores(X, legal)
        _, diff_call = diff.call_scores(X, legal, soft=False)
        self.assertTrue(torch.equal(tensor_call, diff_call))
        self.assertEqual(int(diff_call[0].item()), ga.CALL_TO_IDX["4H"])

    def test_four_heart_contract_uses_4nt_with_diamond_length(self):
        from bid.brill.convert import parse_call
        from bid.eval_vs_dds import load_decision_net_dsl
        from bid.models import Hand, Seat

        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        net = load_decision_net_dsl(jps_dsl)
        diff = DiffDSLNet.from_dsl(jps_dsl, device="cpu")
        deal = build_deals(96, seed=606, include_stratified=False)[23]
        history = [
            parse_call(call)
            for call in ("PASS", "2C", "PASS", "2H", "PASS", "4H", "PASS")
        ]

        call = net.best_call(
            deal.hands[Seat.WEST], history, Seat.WEST, deal.dealer, deal.vuln
        )
        self.assertEqual(str(call), "4NT")
        exp = diff.explain_hand(
            deal.hands[Seat.WEST], history, Seat.WEST, deal.dealer, deal.vuln
        )
        self.assertEqual(exp.rule_id, "R12_4H_DIAMOND_SLAM_TRY_4NT")

        no_diamond_length = Hand.from_string("S432 H7654 DKQ8 C6")
        call = net.best_call(no_diamond_length, history, Seat.WEST, Seat.NORTH, 0)
        self.assertEqual(str(call), "PASS")
        exp = diff.explain_hand(no_diamond_length, history, Seat.WEST, Seat.NORTH, 0)
        self.assertNotEqual(exp.rule_id, "R12_4H_DIAMOND_SLAM_TRY_4NT")

        bundle = ga.DealBundle.from_deals([deal], compute_dd=False, device="cpu")
        env = ga.BatchedAuctionEnv(bundle)
        for call in ("PASS", "2C", "PASS", "2H", "PASS", "4H", "PASS"):
            env.step(torch.full((1,), ga.CALL_TO_IDX[call], dtype=torch.long))
        X, seats = env.build_features()
        legal = env.legal_mask(seats)
        tensor_net = ga.TensorDecisionNet.from_dsl(jps_dsl, device="cpu")
        _, tensor_call = tensor_net.call_scores(X, legal)
        _, diff_call = diff.call_scores(X, legal, soft=False)
        self.assertTrue(torch.equal(tensor_call, diff_call))
        self.assertEqual(int(diff_call[0].item()), ga.CALL_TO_IDX["4NT"])

    def test_two_diamond_two_heart_sequence_invites_with_2nt(self):
        from bid.brill.convert import parse_call
        from bid.eval_vs_dds import load_decision_net_dsl
        from bid.models import Hand, Seat

        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        net = load_decision_net_dsl(jps_dsl)
        diff = DiffDSLNet.from_dsl(jps_dsl, device="cpu")
        deal = build_deals(96, seed=606, include_stratified=False)[54]
        history = [
            parse_call(call)
            for call in ("PASS", "PASS", "1NT", "PASS", "2D", "PASS", "2H", "PASS")
        ]

        call = net.best_call(
            deal.hands[Seat.NORTH], history, Seat.NORTH, deal.dealer, deal.vuln
        )
        self.assertEqual(str(call), "2NT")
        exp = diff.explain_hand(
            deal.hands[Seat.NORTH], history, Seat.NORTH, deal.dealer, deal.vuln
        )
        self.assertEqual(exp.rule_id, "R12_2D_2H_INVITE_2NT")

        too_strong = Hand.from_string("S432 H7654 DKQ8 C6")
        call = net.best_call(too_strong, history, Seat.NORTH, Seat.NORTH, 0)
        exp = diff.explain_hand(too_strong, history, Seat.NORTH, Seat.NORTH, 0)
        self.assertNotEqual(exp.rule_id, "R12_2D_2H_INVITE_2NT")

        bundle = ga.DealBundle.from_deals([deal], compute_dd=False, device="cpu")
        env = ga.BatchedAuctionEnv(bundle)
        for call in ("PASS", "PASS", "1NT", "PASS", "2D", "PASS", "2H", "PASS"):
            env.step(torch.full((1,), ga.CALL_TO_IDX[call], dtype=torch.long))
        X, seats = env.build_features()
        legal = env.legal_mask(seats)
        tensor_net = ga.TensorDecisionNet.from_dsl(jps_dsl, device="cpu")
        _, tensor_call = tensor_net.call_scores(X, legal)
        _, diff_call = diff.call_scores(X, legal, soft=False)
        self.assertTrue(torch.equal(tensor_call, diff_call))
        self.assertEqual(int(diff_call[0].item()), ga.CALL_TO_IDX["2NT"])

    def test_round9_support_interference_parity_and_scaffolds(self):
        import json
        import subslice_distill as ssd
        from bid.eval_vs_dds import load_decision_net_dsl
        from bid.features import BridgeFeatures
        from bid.models import Call, CallType, Hand, Seat, Strain

        # 1. CPU == GPU 158-feature parity on cue-bid & Jordan 2NT auctions + effective_trump fix
        b_par = ga.DealBundle.from_deals(self.deals[:2], compute_dd=False, device="cpu")
        seqs = [
            (["1H", "2C", "3C", "PASS"], "H"),
            (["1D", "1S", "PASS", "2D", "PASS"], "S"),
            (["1H", "X", "2NT", "PASS"], "H"),
        ]
        from bid.brill.convert import parse_call
        tok_map = {"PASS": ga.IDX_PASS, "X": ga.CALL_TO_IDX["X"]}
        for seq, expected_trump in seqs:
            hist = [parse_call(t) for t in seq]
            env = ga.BatchedAuctionEnv(b_par)
            for tok in seq:
                cid = tok_map.get(tok, ga.CALL_TO_IDX.get(tok))
                env.step(torch.full((2,), cid, dtype=torch.long))
            X, _ = env.build_features()
            for bi in range(2):
                d = self.deals[bi]
                s_py = Seat((d.dealer.value + len(hist)) % 4)
                feats = BridgeFeatures.extract_all(d.hands[s_py], hist, s_py, d.dealer, d.vuln)
                self.assertEqual(feats["effective_trump"], expected_trump)
                self.assertGreaterEqual(feats["seq_partner_hcp_min"], 10)
                self.assertGreaterEqual(feats["combined_fit_len_est"], 3)
                for fk, col in ga.FEAT_TO_COL.items():
                    self.assertAlmostEqual(
                        float(ga.encode_feature_value(fk, feats[fk])),
                        float(X[bi, col].item()),
                        places=4,
                        msg=f"Feature {fk} mismatch on {seq}",
                    )

        # 2. Sub-slice partition preserves 16 disjoint masks & strain-split support
        self.assertEqual(len(ssd.SUBSLICE_GUARDS), 16)
        self.assertIn("S06_advancer_over_overcall", ssd._STRAIN_SPLIT_SLICES)
        self.assertIn("S08_resp_vs_interference", ssd._STRAIN_SPLIT_SLICES)
        env_m = ga.BatchedAuctionEnv(self.bundle)
        env_m.passes_since_last_np = torch.zeros(env_m.B, dtype=torch.long)
        x_m, _ = env_m.build_features()
        masks_m = ssd.build_subslice_masks(x_m)
        self.assertEqual(len(masks_m), 16)
        stacked_m = torch.stack([masks_m[k].to(torch.long) for k in sorted(masks_m.keys())], dim=0)
        self.assertEqual(int((stacked_m.sum(dim=0) > 1).sum().item()), 0)

        # 3. Adopted system/brill_jps_diff.dsl bids competitive raises (not PASS) + invariants + 0 parity diff
        jps_dsl = os.path.join(REPO_ROOT, "system", "brill_jps_diff.dsl")
        d_final = DiffDSLNet.from_dsl(jps_dsl, device="cpu")
        t_final = ga.TensorDecisionNet.from_dsl(jps_dsl, device="cpu")
        final_net = load_decision_net_dsl(jps_dsl)
        self.assertGreaterEqual(len([r for r in final_net.rules if r.priority >= 900]), 61)
        self.assertEqual(len([r for r in final_net.rules if r.rule_id.startswith("T1_") and str(r.call) == "X"]), 0)
        self.assertGreaterEqual(len([r for r in final_net.rules if r.rule_id.startswith("BR_COMP_")]), 10)
        self.assertGreaterEqual(len([r for r in final_net.rules if r.rule_id.startswith("R9_")]), 40)

        with open(os.path.join(REPO_ROOT, "system", "brill_comp_constraints.json"), "r") as fh:
            self.assertGreaterEqual(len(json.load(fh)), 1200)

        # Responder competitive 2H over 1H-(2C) with 6 HCP / 7 TP, 3 hearts (was BD PASS)
        resp_h = Hand.from_string("S432 HQJ8 DK9843 C54")
        exp_resp = d_final.explain_hand(
            resp_h,
            [Call(CallType.BID, 1, Strain.HEARTS), Call(CallType.BID, 2, Strain.CLUBS)],
            Seat.SOUTH,
            Seat.NORTH,
            0,
        )
        self.assertEqual(exp_resp.call_str, "2H")
        self.assertTrue(exp_resp.rule_id.startswith("R9_"))

        # Advancer competitive 2S over (1D)-1S-(PASS) with 10 HCP, 3 spades (was FALLTHROUGH_PASS)
        adv_h = Hand.from_string("SKQ8 H543 DKQ843 C42")
        exp_adv = d_final.explain_hand(
            adv_h,
            [Call(CallType.BID, 1, Strain.DIAMONDS), Call(CallType.BID, 1, Strain.SPADES), Call(CallType.PASS)],
            Seat.WEST,
            Seat.NORTH,
            0,
        )
        self.assertEqual(exp_adv.call_str, "2S")
        self.assertTrue(exp_adv.rule_id.startswith("R9_"))

        env_p = ga.BatchedAuctionEnv(self.bundle)
        mismatches_final = 0
        for _ in range(20):
            if bool(env_p.done.all().item()):
                break
            Xp, sp = env_p.build_features()
            lmp = env_p.legal_mask(sp)
            _, tc_p = t_final.call_scores(Xp, lmp)
            _, dc_p = d_final.call_scores(Xp, lmp, soft=False)
            act_p = ~env_p.done
            mismatches_final += int((tc_p[act_p] != dc_p[act_p]).sum().item())
            env_p.step(dc_p)
        self.assertEqual(mismatches_final, 0)


if __name__ == "__main__":
    unittest.main()

