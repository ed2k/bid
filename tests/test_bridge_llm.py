"""Unit and MPS smoke tests for Method 2's unified BridgeLLM & tokenizer."""

import tempfile
import unittest

import torch

from bid.bridge_llm import BridgeLLM, BridgeLLMConfig, best_device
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


if __name__ == "__main__":
    unittest.main()
