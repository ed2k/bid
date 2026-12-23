"""Unit and MPS smoke tests for Method 2's unified BridgeLLM & tokenizer."""

import tempfile
import unittest

import torch
import torch.nn.functional as F

from bid.bridge_llm import (
    BridgeLLM,
    BridgeLLMConfig,
    belief_card_weights,
    belief_cross_entropy,
    best_device,
    honor_card_mask,
    policy_cross_entropy,
)
from bid.bridge_tokenizer import (
    NUM_ACTIONS,
    NUM_CALL_ACTIONS,
    PAD_ID,
    TOKEN_TO_ID,
    VOCAB_SIZE,
    action_id_to_call,
    action_id_to_card,
    call_to_action_id,
    card_to_action_id,
    card_to_id52,
    compute_ltc,
    decode_ids_to_tokens,
    encode_belief_targets,
    encode_bidding_state,
    encode_play_state,
    id52_to_card,
    legal_bidding_mask,
    legal_play_mask,
    pad_token_batch,
)
from bid.eval_vs_dds import build_deals
from bid.models import ALL_STANDARD_CALLS, Call, CallType, Card, Rank, Seat, Strain, Suit


class TestBridgeTokenizer(unittest.TestCase):
    def test_90_action_roundtrip_and_vocab_sanity(self):
        self.assertEqual(NUM_CALL_ACTIONS, 38)
        self.assertEqual(NUM_ACTIONS, 90)
        self.assertGreater(VOCAB_SIZE, 200)

        for idx, call in enumerate(ALL_STANDARD_CALLS):
            aid = call_to_action_id(call)
            self.assertEqual(aid, idx)
            self.assertEqual(action_id_to_call(aid), call)

        seen_cards = set()
        for suit in Suit:
            for rank in Rank:
                c = Card(suit, rank)
                aid = card_to_action_id(c)
                self.assertGreaterEqual(aid, 38)
                self.assertLess(aid, 90)
                self.assertEqual(action_id_to_card(aid), c)
                self.assertEqual(id52_to_card(card_to_id52(c)), c)
                seen_cards.add(aid)
        self.assertEqual(len(seen_cards), 52)

    def test_legality_masks_bidding_and_play(self):
        # Empty auction: PASS + all 35 bids legal, X/XX illegal
        m0 = legal_bidding_mask([], Seat.NORTH, Seat.NORTH)
        self.assertTrue(m0[0].item())   # PASS
        self.assertFalse(m0[1].item())  # X
        self.assertFalse(m0[2].item())  # XX
        self.assertEqual(int(m0.sum().item()), 36)
        self.assertFalse(m0[38:].any().item())

        # Opponent opened 1NT -> X legal, XX illegal, 2C+ legal, 1NT illegal
        c_1nt = Call(CallType.BID, 1, Strain.NT)
        m1 = legal_bidding_mask([c_1nt], Seat.EAST, Seat.NORTH)
        self.assertTrue(m1[call_to_action_id(Call(CallType.DOUBLE))].item())
        self.assertFalse(m1[call_to_action_id(Call(CallType.REDOUBLE))].item())
        self.assertFalse(m1[call_to_action_id(c_1nt)].item())
        self.assertTrue(m1[call_to_action_id(Call(CallType.BID, 2, Strain.CLUBS))].item())

        # Card play: follow suit enforced when holding led suit, else all cards legal
        hand = [
            Card(Suit.SPADES, Rank.ACE),
            Card(Suit.SPADES, Rank.KING),
            Card(Suit.HEARTS, Rank.TWO),
        ]
        m_follow = legal_play_mask(hand, [(Seat.WEST, Card(Suit.SPADES, Rank.QUEEN))])
        self.assertFalse(m_follow[:38].any().item())
        self.assertTrue(m_follow[card_to_action_id(Card(Suit.SPADES, Rank.ACE))].item())
        self.assertTrue(m_follow[card_to_action_id(Card(Suit.SPADES, Rank.KING))].item())
        self.assertFalse(m_follow[card_to_action_id(Card(Suit.HEARTS, Rank.TWO))].item())

        m_void = legal_play_mask(hand, [(Seat.WEST, Card(Suit.DIAMONDS, Rank.TEN))])
        self.assertEqual(int(m_void.sum().item()), 3)

    def test_encoders_and_belief_targets(self):
        deal = build_deals(1, seed=7, include_stratified=False)[0]
        north = deal.hands[Seat.NORTH]
        bids = [Call(CallType.BID, 1, Strain.NT), Call(CallType.PASS)]

        bid_ids = encode_bidding_state(north, bids, Seat.SOUTH, Seat.NORTH, vuln=1)
        bid_toks = decode_ids_to_tokens(bid_ids)
        self.assertEqual(bid_toks[0], "<bos>")
        self.assertEqual(bid_toks[-1], "<sep>")
        self.assertIn(f"HCP:{north.hcp}", bid_toks)
        self.assertIn(f"LTC:{compute_ltc(north)}", bid_toks)
        self.assertIn("<auction>", bid_toks)

        # Card play state with inferred void on East (discarded a Club on West's Spade lead)
        w_lead = deal.hands[Seat.WEST].cards[0]
        n_play = next((c for c in north.cards if c.suit == w_lead.suit), north.cards[0])
        # Pick any off-suit card for East to verify inferred void token
        e_off = next(c for c in deal.hands[Seat.EAST].cards if c.suit != w_lead.suit)
        played = [(Seat.WEST, w_lead), (Seat.NORTH, n_play), (Seat.EAST, e_off)]

        play_ids = encode_play_state(
            hand=deal.hands[Seat.SOUTH],
            played=played,
            calls=bids + [Call(CallType.BID, 3, Strain.NT), Call(CallType.PASS), Call(CallType.PASS), Call(CallType.PASS)],
            to_play=Seat.SOUTH,
            dealer=Seat.NORTH,
            declarer=Seat.SOUTH,
            level=3,
            strain=Strain.NT,
            dummy_cards=north.cards,
            viewer=Seat.SOUTH,
        )
        play_toks = decode_ids_to_tokens(play_ids)
        self.assertIn("<phase:play>", play_toks)
        self.assertIn("<dummy>", play_toks)
        self.assertIn("REMAIN_RHO:12", play_toks)  # East is South's RHO and played 1 card
        self.assertIn("REMAIN_LHO:12", play_toks)  # West is South's LHO and played 1 card
        self.assertIn("REMAIN_PART:12", play_toks)
        self.assertIn(f"VOID_RHO:{w_lead.suit}", play_toks)

        # Belief targets: South sees own (13) + North dummy (13) + East's played card (1) = 27 known, 25 hidden!
        # Wait: West's lead card (w_lead) is also in played_cards -> 13 + 13 + 2 (West, East; North was already in dummy) = 28 known, 24 hidden!
        targets, hidden_mask = encode_belief_targets(
            deal.hands,
            viewer=Seat.SOUTH,
            dummy_seat=Seat.NORTH,
            played_cards=[c for _, c in played],
        )
        self.assertEqual(int(hidden_mask.sum().item()), 24)
        for c in deal.hands[Seat.SOUTH].cards:
            self.assertFalse(hidden_mask[card_to_id52(c)].item())
            self.assertEqual(int(targets[card_to_id52(c)].item()), 0)
        for c in deal.hands[Seat.WEST].cards:
            if c not in (w_lead,):
                self.assertEqual(int(targets[card_to_id52(c)].item()), 1)  # West is South's LHO


class TestBridgeLLM(unittest.TestCase):
    def test_preset_parameter_budgets(self):
        counts = {}
        for name in ("tiny", "small", "medium", "large"):
            m = BridgeLLM(BridgeLLMConfig.from_preset(name))
            counts[name] = m.count_parameters()
        self.assertTrue(1_500_000 <= counts["tiny"] <= 3_000_000, counts)
        self.assertTrue(7_000_000 <= counts["small"] <= 10_000_000, counts)
        self.assertTrue(13_000_000 <= counts["medium"] <= 18_000_000, counts)
        self.assertTrue(55_000_000 <= counts["large"] <= 68_000_000, counts)

    def test_forward_masking_and_checkpoint_roundtrip(self):
        cfg = BridgeLLMConfig.from_preset("tiny")
        model = BridgeLLM(cfg)
        deal = build_deals(2, seed=11, include_stratified=False)

        s1 = encode_bidding_state(deal[0].hands[Seat.NORTH], [], Seat.NORTH, Seat.NORTH)
        s2 = encode_play_state(
            deal[1].hands[Seat.WEST], [], [Call(CallType.BID, 1, Strain.NT)],
            Seat.WEST, Seat.NORTH, Seat.NORTH, 1, Strain.NT,
        )
        input_ids, seq_lens = pad_token_batch([s1, s2])
        masks = torch.stack([
            legal_bidding_mask([], Seat.NORTH, Seat.NORTH),
            legal_play_mask(deal[1].hands[Seat.WEST], ()),
        ])

        out = model(input_ids, seq_lens=seq_lens, return_lm=True)
        self.assertEqual(out["policy_logits"].shape, (2, 90))
        self.assertEqual(out["belief_logits"].shape, (2, 52, 4))
        self.assertEqual(out["value_trick_logits"].shape, (2, 14))
        self.assertEqual(out["value_imp"].shape, (2,))
        self.assertEqual(out["lm_logits"].shape, (2, input_ids.size(1), VOCAB_SIZE))

        actions, sel = model.select_action(input_ids, masks, seq_lens=seq_lens, temperature=0.8)
        for b in range(2):
            self.assertTrue(masks[b, int(actions[b].item())].item())
        self.assertTrue((sel["entropy"] >= 0).all().item())

        with tempfile.NamedTemporaryFile(suffix=".pt") as tf:
            model.save_checkpoint(tf.name, extra={"stage": "unit"})
            reloaded, extra = BridgeLLM.load_checkpoint(tf.name)
            self.assertEqual(extra["stage"], "unit")
            reloaded.eval()
            model.eval()
            with torch.no_grad():
                o1 = model(input_ids, seq_lens=seq_lens)
                o2 = reloaded(input_ids, seq_lens=seq_lens)
                self.assertTrue(torch.allclose(o1["policy_logits"], o2["policy_logits"]))
                self.assertTrue(torch.allclose(o1["belief_logits"], o2["belief_logits"]))
                self.assertTrue(torch.allclose(o1["value_trick_logits"], o2["value_trick_logits"]))

    def test_mps_or_cpu_overfit_and_medium_step(self):
        dev = best_device()
        deals = build_deals(16, seed=99, include_stratified=False)

        seqs = []
        masks = []
        act_tgts = []
        b_tgts = []
        b_masks = []
        t_tgts = []
        imp_tgts = []

        for i, d in enumerate(deals):
            if i % 2 == 0:
                # Bidding example
                h = d.hands[Seat.NORTH]
                seqs.append(encode_bidding_state(h, [], Seat.NORTH, Seat.NORTH))
                masks.append(legal_bidding_mask([], Seat.NORTH, Seat.NORTH))
                target_call = (
                    Call(CallType.BID, 1, Strain.NT) if 15 <= h.hcp <= 17
                    else Call(CallType.PASS)
                )
                act_tgts.append(call_to_action_id(target_call))
                bt, bm = encode_belief_targets(d.hands, viewer=Seat.NORTH)
                b_tgts.append(bt)
                b_masks.append(bm)
                t_tgts.append(8)
                imp_tgts.append(0.5 if h.hcp >= 12 else -0.5)
            else:
                # Opening lead example
                h = d.hands[Seat.WEST]
                seqs.append(encode_play_state(
                    h, [], [Call(CallType.BID, 1, Strain.NT)],
                    Seat.WEST, Seat.NORTH, Seat.SOUTH, 1, Strain.NT,
                ))
                masks.append(legal_play_mask(h, ()))
                act_tgts.append(card_to_action_id(h.cards[0]))
                bt, bm = encode_belief_targets(d.hands, viewer=Seat.WEST)
                b_tgts.append(bt)
                b_masks.append(bm)
                t_tgts.append(7)
                imp_tgts.append(-0.2)

        input_ids, seq_lens = pad_token_batch(seqs, device=dev)
        legal_mask = torch.stack(masks).to(dev)
        action_targets = torch.tensor(act_tgts, dtype=torch.long, device=dev)
        belief_targets = torch.stack(b_tgts).to(dev)
        belief_mask = torch.stack(b_masks).to(dev)
        trick_targets = torch.tensor(t_tgts, dtype=torch.long, device=dev)
        imp_targets = torch.tensor(imp_tgts, dtype=torch.float32, device=dev)

        tiny = BridgeLLM(BridgeLLMConfig.from_preset("tiny")).to(dev)
        opt = torch.optim.AdamW(tiny.parameters(), lr=1e-3, weight_decay=0.0)
        tiny.train()

        _, m0 = tiny.compute_loss(
            input_ids, legal_mask, action_targets, seq_lens=seq_lens,
            belief_targets=belief_targets, belief_mask=belief_mask,
            trick_targets=trick_targets, imp_targets=imp_targets,
        )
        for _ in range(35):
            opt.zero_grad()
            loss, _ = tiny.compute_loss(
                input_ids, legal_mask, action_targets, seq_lens=seq_lens,
                belief_targets=belief_targets, belief_mask=belief_mask,
                trick_targets=trick_targets, imp_targets=imp_targets,
            )
            loss.backward()
            opt.step()

        _, m_end = tiny.compute_loss(
            input_ids, legal_mask, action_targets, seq_lens=seq_lens,
            belief_targets=belief_targets, belief_mask=belief_mask,
            trick_targets=trick_targets, imp_targets=imp_targets,
        )
        self.assertLess(m_end["policy_loss"], m0["policy_loss"] * 0.3)
        self.assertLess(m_end["belief_loss"], m0["belief_loss"] * 0.7)
        self.assertLess(m_end["total_loss"], m0["total_loss"] * 0.4)

        preds, _ = tiny.select_action(input_ids, legal_mask, seq_lens=seq_lens, temperature=0.0)
        acc = float((preds == action_targets).float().mean().item())
        self.assertGreaterEqual(acc, 0.85)

        # Verify default `medium` (~15M) preset runs forward + backward cleanly on `dev`
        medium = BridgeLLM(BridgeLLMConfig.from_preset("medium")).to(dev)
        m_loss, _ = medium.compute_loss(
            input_ids[:4], legal_mask[:4], action_targets[:4], seq_lens=seq_lens[:4],
            belief_targets=belief_targets[:4], belief_mask=belief_mask[:4],
        )
        m_loss.backward()

    def test_infer_auction_alerts_and_auto_alerts_encoding(self):
        from bid.bridge_tokenizer import (
            TOKEN_TO_ID,
            encode_bidding_state,
            encode_play_state,
            infer_auction_alerts,
        )
        from bid.eval_vs_dds import build_deals
        from bid.models import Call, CallType, Seat, Strain

        deal = build_deals(1, seed=99, include_stratified=False)[0]
        # 1NT - Pass - 2C (Stayman) - X (Comp/TKO)
        calls = [
            Call(CallType.BID, 1, Strain.NT),
            Call(CallType.PASS),
            Call(CallType.BID, 2, Strain.CLUBS),
            Call(CallType.DOUBLE),
        ]
        alerts = infer_auction_alerts(calls, dealer=Seat.NORTH, vuln=0)
        self.assertEqual(len(alerts), 4)
        self.assertEqual(alerts[2], "ALERT:STAYMAN")
        self.assertIsNotNone(alerts[3])

        toks_no = encode_bidding_state(
            deal.hands[Seat.NORTH], calls, Seat.NORTH, Seat.NORTH, auto_alerts=False
        )
        toks_yes = encode_bidding_state(
            deal.hands[Seat.NORTH], calls, Seat.NORTH, Seat.NORTH, auto_alerts=True
        )
        self.assertIn(TOKEN_TO_ID["ALERT:STAYMAN"], toks_yes)
        self.assertNotIn(TOKEN_TO_ID["ALERT:STAYMAN"], toks_no)

        play_yes = encode_play_state(
            hand=deal.hands[Seat.EAST],
            played=[],
            calls=calls,
            to_play=Seat.EAST,
            dealer=Seat.NORTH,
            declarer=Seat.NORTH,
            level=1,
            strain=Strain.NT,
            auto_alerts=True,
        )
        self.assertIn(TOKEN_TO_ID["ALERT:STAYMAN"], play_yes)

    def test_honor_mask_and_hcp_belief_weighting(self):
        h_mask = honor_card_mask()
        self.assertEqual(h_mask.shape, (52,))
        self.assertEqual(h_mask.dtype, torch.bool)
        self.assertEqual(int(h_mask.sum().item()), 20)

        honor_ranks = {Rank.TEN, Rank.JACK, Rank.QUEEN, Rank.KING, Rank.ACE}
        for s in Suit:
            for r in Rank:
                cid = card_to_id52(Card(s, r))
                self.assertEqual(bool(h_mask[cid].item()), r in honor_ranks)

        w_hcp = belief_card_weights("hcp")
        self.assertEqual(w_hcp.shape, (52,))
        expected_by_rank = {
            Rank.TEN: 1.5,
            Rank.JACK: 2.0,
            Rank.QUEEN: 2.5,
            Rank.KING: 3.5,
            Rank.ACE: 4.0,
        }
        for s in Suit:
            for r in Rank:
                cid = card_to_id52(Card(s, r))
                exp_w = expected_by_rank.get(r, 0.5)
                self.assertAlmostEqual(float(w_hcp[cid].item()), exp_w, places=6)

        with self.assertRaises(ValueError):
            belief_card_weights("invalid_mode")

        # Uniform belief_cross_entropy must match flat F.cross_entropy
        torch.manual_seed(0)
        logits = torch.randn(3, 52, 4)
        targets = torch.randint(0, 4, (3, 52))
        mask = torch.rand(3, 52) > 0.3
        ce_ref = F.cross_entropy(logits.view(-1, 4)[mask.view(-1)], targets.view(-1)[mask.view(-1)])
        ce_none = belief_cross_entropy(logits, targets, belief_mask=mask, card_weights=None)
        ce_uni = belief_cross_entropy(
            logits, targets, belief_mask=mask, card_weights=belief_card_weights("uniform")
        )
        self.assertAlmostEqual(float(ce_none.item()), float(ce_ref.item()), places=5)
        self.assertAlmostEqual(float(ce_uni.item()), float(ce_ref.item()), places=5)

        # Empty mask returns finite 0.0 without NaN
        empty_loss = belief_cross_entropy(
            logits, targets, belief_mask=torch.zeros_like(mask), card_weights=w_hcp
        )
        self.assertTrue(torch.isfinite(empty_loss).item())
        self.assertEqual(float(empty_loss.item()), 0.0)

        # Mispredicting an Ace costs more than mispredicting a Two under "hcp"
        flat_logits = torch.zeros(1, 52, 4)
        flat_targets = torch.zeros(1, 52, dtype=torch.long)
        ace_cid = card_to_id52(Card(Suit.SPADES, Rank.ACE))
        two_cid = card_to_id52(Card(Suit.SPADES, Rank.TWO))

        # Both cards visible except one unmasked at a time; both have same per-card CE
        bad_logits = flat_logits.clone()
        bad_logits[0, ace_cid, 1] = 3.0
        bad_logits[0, two_cid, 1] = 3.0

        # Mix one correctly predicted card and one mispredicted card so weighted average reflects relative weight
        other_cid = card_to_id52(Card(Suit.CLUBS, Rank.FIVE))
        bad_logits[0, other_cid, 0] = 6.0  # near-zero loss on other_cid

        m_ace = torch.zeros(1, 52, dtype=torch.bool)
        m_ace[0, ace_cid] = True
        m_ace[0, other_cid] = True
        m_two = torch.zeros(1, 52, dtype=torch.bool)
        m_two[0, two_cid] = True
        m_two[0, other_cid] = True

        loss_ace = belief_cross_entropy(bad_logits, flat_targets, belief_mask=m_ace, card_weights=w_hcp)
        loss_two = belief_cross_entropy(bad_logits, flat_targets, belief_mask=m_two, card_weights=w_hcp)
        self.assertGreater(float(loss_ace.item()), float(loss_two.item()))

    def test_soft_policy_cross_entropy(self):
        torch.manual_seed(11)
        logits = torch.randn(4, 90)
        legal = torch.zeros(4, 90, dtype=torch.bool)
        legal[:, :10] = True
        masked = torch.where(legal, logits, torch.full_like(logits, -1e9))
        targets = torch.tensor([0, 2, 4, 6], dtype=torch.long)

        # Matches F.cross_entropy when one-hot or None
        ce_none = policy_cross_entropy(masked, targets, legal, optimal_action_mask=None)
        ce_ref = F.cross_entropy(masked, targets)
        self.assertAlmostEqual(float(ce_none.item()), float(ce_ref.item()), places=5)

        one_hot = F.one_hot(targets, num_classes=90).bool()
        ce_one = policy_cross_entropy(masked, targets, legal, optimal_action_mask=one_hot)
        self.assertAlmostEqual(float(ce_one.item()), float(ce_ref.item()), places=5)

        # No NaN on -inf illegal logits
        masked_inf = torch.where(legal, logits, torch.full_like(logits, float("-inf")))
        ce_inf = policy_cross_entropy(masked_inf, targets, legal, optimal_action_mask=one_hot)
        self.assertTrue(torch.isfinite(ce_inf).item())

        # Splitting probability across two tied optimal cards yields lower loss than predicting wrong card
        tied = torch.zeros(1, 90, dtype=torch.bool)
        tied[0, 38] = True
        tied[0, 39] = True
        l1 = torch.zeros(1, 90, dtype=torch.bool)
        l1[0, 38:42] = True
        good_logits = torch.full((1, 90), float("-inf"))
        good_logits[0, 38] = 2.0
        good_logits[0, 39] = 2.0
        good_logits[0, 40] = -4.0
        good_logits[0, 41] = -4.0
        bad_logits = torch.full((1, 90), float("-inf"))
        bad_logits[0, 38] = -4.0
        bad_logits[0, 39] = -4.0
        bad_logits[0, 40] = 4.0
        bad_logits[0, 41] = -4.0
        tgt1 = torch.tensor([38], dtype=torch.long)
        self.assertLess(
            float(policy_cross_entropy(good_logits, tgt1, l1, optimal_action_mask=tied).item()),
            float(policy_cross_entropy(bad_logits, tgt1, l1, optimal_action_mask=tied).item()),
        )

        # Empty optimal mask falls back to action_targets without NaN
        empty_opt = torch.zeros_like(one_hot)
        ce_fallback = policy_cross_entropy(masked_inf, targets, legal, optimal_action_mask=empty_opt)
        self.assertAlmostEqual(float(ce_fallback.item()), float(F.cross_entropy(masked_inf, targets).item()), places=5)

    def test_jepa_sadl_loss_and_checkpoint_upgrade(self):
        import os
        from bid.bridge_llm import sadl_loss, vicreg_demand_loss

        torch.manual_seed(17)
        # 1. SADL is strictly one-sided: near-collapsed H triggers positive penalty, full-rank H does not
        z_rich = torch.randn(32, 64)
        d_loss = vicreg_demand_loss(z_rich)
        h_collapsed = torch.ones(32, 128) * 5.0 + 1e-3 * torch.randn(32, 128)
        h_collapsed.requires_grad_(True)
        pen_bad, st_bad = sadl_loss(h_collapsed, z_rich, d_loss)
        self.assertGreater(float(pen_bad.item()), 0.0)
        self.assertLess(st_bad["sadl_k"], st_bad["sadl_q"])
        pen_bad.backward()
        self.assertIsNotNone(h_collapsed.grad)
        self.assertGreater(float(h_collapsed.grad.abs().sum().item()), 0.0)

        h_good = torch.randn(32, 64)
        z_from_h = h_good.detach()
        pen_good, st_good = sadl_loss(h_good, z_from_h, vicreg_demand_loss(z_from_h))
        self.assertAlmostEqual(float(pen_good.item()), 0.0, places=5)
        self.assertGreaterEqual(st_good["sadl_k"], st_good["sadl_q"] - 1e-3)

        # 2. Non-JEPA checkpoint upgrades cleanly with enable_jepa=True and runs compute_loss with finite grads
        base_cfg = BridgeLLMConfig.from_preset("tiny", max_seq_len=64, use_jepa=False)
        base_model = BridgeLLM(base_cfg)
        with tempfile.TemporaryDirectory() as td:
            ckpt_p = os.path.join(td, "base.pt")
            base_model.save_checkpoint(ckpt_p)
            jepa_model, _ = BridgeLLM.load_checkpoint(ckpt_p, device="cpu", enable_jepa=True, jepa_dim=64)
            self.assertTrue(jepa_model.cfg.use_jepa)
            self.assertEqual(jepa_model.cfg.jepa_dim, 64)
            self.assertIsNotNone(jepa_model.jepa_predictor)
            self.assertIsNotNone(jepa_model.deal_encoder)

            inp = torch.randint(1, 50, (8, 24))
            lmask = torch.ones(8, 90, dtype=torch.bool)
            atgt = torch.randint(0, 38, (8,))
            btgt = torch.randint(0, 4, (8, 52))
            loss, metrics = jepa_model.compute_loss(
                inp,
                lmask,
                atgt,
                belief_targets=btgt,
                w_jepa=0.25,
                w_sadl=0.25,
                w_demand=0.1,
            )
            self.assertTrue(torch.isfinite(loss).item())
            for k in ("jepa_loss", "jepa_cos", "demand_loss", "sadl_loss", "sadl_q", "sadl_k"):
                self.assertIn(k, metrics)
            loss.backward()
            self.assertGreater(float(jepa_model.jepa_predictor[0].weight.grad.abs().sum().item()), 0.0)
            self.assertGreater(float(jepa_model.deal_encoder[0].weight.grad.abs().sum().item()), 0.0)

            jepa_ckpt = os.path.join(td, "jepa.pt")
            jepa_model.save_checkpoint(jepa_ckpt)
            reloaded, _ = BridgeLLM.load_checkpoint(jepa_ckpt, device="cpu")
            self.assertTrue(reloaded.cfg.use_jepa)
            self.assertEqual(reloaded.cfg.jepa_dim, 64)


if __name__ == "__main__":
    unittest.main()
