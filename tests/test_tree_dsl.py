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

from bid import tensor_arena as ga  # noqa: E402
from bid.arena import BiddingArena  # noqa: E402
from bid.eval_vs_dds import build_deals, parse_call  # noqa: E402
from bid.models import Call, Hand, MAX_AUCTION_CALLS, Seat  # noqa: E402
from bid.tree_dsl import (  # noqa: E402
    FALLBACK_NODE_NAME,
    TreeDSL,
    load_tree_dsl,
    parse_tree_dsl,
    save_tree_dsl,
)
from bid.tree_gpu import TensorTreeDecisionNet, play_tree_boards_batched, play_tree_match_gpu  # noqa: E402
from gpu_evolve_dsl import slice_bundle  # noqa: E402
import tree_jps as tjps  # noqa: E402


def _calls(*toks: str):
    return [parse_call(t) for t in toks]


class TestTreeDSLAndGPUJPS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tdsl_path = os.path.join(REPO_ROOT, "system", "brill_jps_diff.tdsl")
        cls.tree = load_tree_dsl(cls.tdsl_path)
        cls.deals32 = build_deals(32, seed=17, include_stratified=False)
        cls.bundle32 = ga.DealBundle.from_deals(cls.deals32, compute_dd=True, device="cpu")

    def test_roundtrip_serialization_and_dag_sharing(self):
        with tempfile.NamedTemporaryFile(suffix=".tdsl") as tf:
            save_tree_dsl(self.tree, tf.name)
            reloaded = load_tree_dsl(tf.name)

        self.assertEqual(reloaded.name, self.tree.name)
        self.assertEqual(set(reloaded.nodes.keys()), set(self.tree.nodes.keys()))
        for n_name, orig_node in self.tree.nodes.items():
            rel_node = reloaded.nodes[n_name]
            self.assertEqual(rel_node.transitions, orig_node.transitions)
            self.assertEqual(
                [r.to_line() for r in rel_node.rules],
                [r.to_line() for r in orig_node.rules],
            )

        # Verify ON PASS: GOTO root keeps unpassed 2nd/3rd/4th seats on root
        for hist in ([], _calls("PASS"), _calls("PASS", "PASS"), _calls("PASS", "PASS", "PASS")):
            n_id, _ = reloaded.trace_node(hist)
            self.assertEqual(n_id, "root")

        # 1NT - 2C is now natively covered; missing higher transitions route to __fallback__
        nt_2c_node, _ = reloaded.trace_node(_calls("1NT", "2C"))
        self.assertNotEqual(nt_2c_node, FALLBACK_NODE_NAME)
        fb_node, _ = reloaded.trace_node(_calls("1NT", "3H"))
        self.assertEqual(fb_node, FALLBACK_NODE_NAME)

    def test_explainable_traces_on_openings_stayman_jacoby_and_fallback(self):
        # 1. Opening 1NT
        h_1nt = Hand.from_string("SAQ4 HKQ3 DJT82 CKT5")
        c_open, e_open = self.tree.choose_call(h_1nt, [], Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(c_open), "1NT")
        self.assertEqual(e_open.source, "tree_rule")
        self.assertEqual(e_open.node_name, "root")
        self.assertIn("RULE OPEN_1NT", e_open.to_trace())

        # 2. 1NT - PASS - 2C (Stayman) - PASS - 2H - PASS - 4H
        h_resp = Hand.from_string("SKJ42 HQT94 D95 CA72")
        c1, e1 = self.tree.choose_call(h_resp, _calls("1NT", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual((str(c1), e1.source), ("2C", "tree_rule"))
        h_op_4h = Hand.from_string("SAQ4 HAKJ3 DJT8 CK65")
        c2, e2 = self.tree.choose_call(h_op_4h, _calls("1NT", "PASS", "2C", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual((str(c2), e2.source), ("2H", "tree_rule"))
        c3, e3 = self.tree.choose_call(
            h_resp, _calls("1NT", "PASS", "2C", "PASS", "2H", "PASS"), Seat.SOUTH, Seat.NORTH
        )
        self.assertEqual((str(c3), e3.source), ("4H", "tree_rule"))
        self.assertIn("1NT -> PASS -> 2C -> PASS -> 2H -> PASS", e3.to_trace())

        # 3. 1NT - PASS - 2D - PASS - 2H - PASS - PASS (Jacoby weak signoff)
        h_xfer_weak = Hand.from_string("S842 HJT9632 D74 C93")
        cx1, _ = self.tree.choose_call(h_xfer_weak, _calls("1NT", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual(str(cx1), "2D")
        cx2, _ = self.tree.choose_call(h_1nt, _calls("1NT", "PASS", "2D", "PASS"), Seat.NORTH, Seat.NORTH)
        self.assertEqual(str(cx2), "2H")
        cx3, ex3 = self.tree.choose_call(
            h_xfer_weak, _calls("1NT", "PASS", "2D", "PASS", "2H", "PASS"), Seat.SOUTH, Seat.NORTH
        )
        self.assertEqual((str(cx3), ex3.source), ("PASS", "tree_rule"))

        # 4. Contested 1NT-2D is now natively covered; deeper unmapped auction defaults cleanly (no flat .dsl FALLBACK)
        c_2d, e_2d = self.tree.choose_call(h_resp, _calls("1NT", "2D"), Seat.SOUTH, Seat.NORTH)
        self.assertIsNotNone(c_2d)
        self.assertEqual(e_2d.source, "tree_rule")
        c_fb, e_fb = self.tree.choose_call(h_resp, _calls("1NT", "3H"), Seat.SOUTH, Seat.NORTH)
        self.assertIsNotNone(c_fb)
        self.assertEqual(e_fb.source, "tree_default_pass")
        self.assertEqual(e_fb.node_name, FALLBACK_NODE_NAME)

    def test_preempt_and_rkcb_use_full_suit_longest_features(self):
        # 8-card spade preempt depends on `spade_is_longest`, the bridge TDSL
        # spelling of the feature (our short alias is `s_is_longest`).
        h_preempt = Hand.from_string("SAKQJT987 H2 D32 C32")
        call, expl = self.tree.choose_call(h_preempt, [], Seat.NORTH,
                                           Seat.NORTH)
        self.assertEqual((str(call), expl.rule_id), ("4S", "OPEN_4S_8"))

        # Heart RKCB 1430 step responses use the new rkcb_h_kc feature.
        rkcb_prefix = _calls("1D", "PASS", "1H", "PASS", "3H", "PASS",
                             "4NT", "PASS")
        h_two = Hand.from_string("SK HAK32 DQ432 C5432")       # 2, no HQ
        c_two, e_two = self.tree.choose_call(h_two, rkcb_prefix,
                                             Seat.NORTH, Seat.NORTH)
        self.assertEqual((str(c_two), e_two.rule_id), ("5H", "RKCB_H_5H_2"))
        h_two_q = Hand.from_string("SK HAKQ2 DQ432 C5432")     # 2 + HQ
        c_q, e_q = self.tree.choose_call(h_two_q, rkcb_prefix,
                                         Seat.NORTH, Seat.NORTH)
        self.assertEqual((str(c_q), e_q.rule_id), ("5S", "RKCB_H_5S_2Q"))

    def test_exact_bit_for_bit_cpu_vs_gpu_parity(self):
        t_tree = TensorTreeDecisionNet(self.tree, device="cpu")

        # GPU self-play
        gpu_hist_mat, gpu_ns_scores = play_tree_boards_batched(self.bundle32, t_tree, t_tree)

        # CPU self-play via BiddingArena on exact same 32 deals
        arena = BiddingArena(deterministic=True)
        cpu_hist_all = []
        cpu_scores = []
        for b_i, d in enumerate(self.deals32):
            hist, sc = arena.play_board(d, self.tree, self.tree)
            cpu_hist_all.append(hist)
            cpu_scores.append(sc)

        total_turns = 0
        mismatches = 0
        for b_i, cpu_hist in enumerate(cpu_hist_all):
            g_codes = [int(x) for x in gpu_hist_mat[b_i].tolist() if x >= 0]
            g_strs = [ga.CALL_NAMES[c] for c in g_codes]
            c_strs = [str(c) for c in cpu_hist]
            total_turns += len(c_strs)
            if g_strs != c_strs:
                mismatches += 1
            self.assertEqual(g_strs, c_strs, f"Board {b_i} auction mismatch: GPU={g_strs} vs CPU={c_strs}")
            self.assertEqual(float(gpu_ns_scores[b_i].item()), float(cpu_scores[b_i]), f"Score mismatch board {b_i}")

        self.assertGreater(total_turns, 120)
        self.assertEqual(mismatches, 0)

    def test_node_scoped_negative_veto_and_isolation(self):
        src = """
SYSTEM veto_test
NODE root:
  RULE R_DEFAULT_PASS: PRIORITY 1 IF TRUE -> PASS
  ON 1H:
    ON PASS:
      RULE VETO_2H: PRIORITY 50 NOT IF hcp <= 8 -> 2H
      RULE BID_2H: PRIORITY 40 IF heart_len >= 3 -> 2H
      RULE FALLBACK_1NT: PRIORITY 10 IF TRUE -> 1NT
  ON 1S:
    ON PASS:
      RULE BID_2H_IN_1S: PRIORITY 40 IF heart_len >= 3 -> 2H
"""
        t_sys = parse_tree_dsl(src, load_fallback=False)
        gpu_sys = TensorTreeDecisionNet(t_sys, device="cpu")
        hand = Hand.from_string("SQJ4 H9632 DT84 C853")  # 5 HCP, 4H

        # Under 1H - PASS, VETO_2H blocks 2H -> bids 1NT
        c_1h, e_1h = t_sys.choose_call(hand, _calls("1H", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual((str(c_1h), e_1h.rule_id), ("1NT", "FALLBACK_1NT"))

        # Under 1S - PASS, VETO_2H is in another node and cannot leak into 1S!
        c_1s, e_1s = t_sys.choose_call(hand, _calls("1S", "PASS"), Seat.SOUTH, Seat.NORTH)
        self.assertEqual((str(c_1s), e_1s.rule_id), ("2H", "BID_2H_IN_1S"))

        # Verify GPU node isolation matches
        d0 = build_deals(1, seed=1, include_stratified=False)[0]
        from bid.sampling import Deal as DealModel
        deal_test = DealModel(
            hands={Seat.NORTH: self.deals32[0].hands[Seat.NORTH], Seat.SOUTH: hand, Seat.EAST: self.deals32[0].hands[Seat.EAST], Seat.WEST: self.deals32[0].hands[Seat.WEST]},
            dealer=Seat.NORTH,
            vuln=0,
        )
        b_small = ga.DealBundle.from_deals([deal_test], compute_dd=False, device="cpu")
        env = ga.BatchedAuctionEnv(b_small)
        env.passes_since_last_np = torch.zeros(1, dtype=torch.long)
        nid = torch.tensor([gpu_sys.root_idx], dtype=torch.long)
        for tok in ("1H", "PASS"):
            c_idx = ga.CALL_TO_IDX[tok]
            c_t = torch.tensor([c_idx], dtype=torch.long)
            nid = gpu_sys.step_nodes(nid, c_t)
            env.step(c_t)
        X, seat = env.build_features()
        lmask = env.legal_mask(seat)
        _, g_call = gpu_sys.call_scores(X, nid, lmask)
        self.assertEqual(ga.CALL_NAMES[int(g_call[0].item())], "1NT")

    def test_tree_jps_attribution_coupled_pairs_and_export(self):
        t_tree = TensorTreeDecisionNet(self.tree, device="cpu")
        opp_net = t_tree.fallback_t_net or t_tree
        stats = tjps.analyze_tree_on_bundle(self.bundle32, t_tree, opp_net)
        self.assertEqual(int(stats["imps"].shape[0]), 32)
        self.assertGreater(len(stats["node_rows"]), 0)
        self.assertGreater(len(stats["rule_rows"]), 0)

        tr_b = slice_bundle(self.bundle32, torch.arange(0, 20))
        val_b = slice_bundle(self.bundle32, torch.arange(20, 32))
        out_tree, summary = tjps.run_tree_jps(
            self.tree,
            tr_b,
            opp_net,
            val_bundle=val_b,
            device="cpu",
            max_single_rules=5,
            max_coupled_pairs=3,
            min_active_boards=2,
            verbose=False,
        )
        self.assertIn("train_before", summary)
        self.assertIn("train_after", summary)
        with tempfile.NamedTemporaryFile(suffix=".tdsl") as tf:
            save_tree_dsl(out_tree, tf.name)
            reloaded = load_tree_dsl(tf.name)
            self.assertEqual(reloaded.name, self.tree.name)


if __name__ == "__main__":
    unittest.main()
