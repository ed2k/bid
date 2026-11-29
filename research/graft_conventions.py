#!/usr/bin/env python3
"""Program 1: Graft Sequence-Exact Convention, Slam (RKCB 0314 / Jacoby 2NT),
and Competitive Advancer/Veto rules onto a `.dsl` system and verify via `DiffDSLNet`.
"""
import argparse
import os
import sys
from typing import Dict, List

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))
if os.path.join(REPO, "research") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "research"))

from bid.decision_net import DecisionNet, DecisionNetRule, RuleCondition
from bid.diff_dsl_net import DiffDSLNet
from bid.eval_vs_dds import load_decision_net_dsl, parse_call


def build_program1_rules() -> List[DecisionNetRule]:
    """Construct sequence-exact convention, slam, and competitive guard rules."""
    specs = [
        # 1. Constructive 18-19 Balanced 1C Opening & Competitive Guard Rules
        (
            "P1_OPEN_1C_18_19_BAL",
            "1C",
            915,
            False,
            [
                ("is_opening", "==", True),
                ("hcp", "==", 19),
                ("is_balanced", "==", True),
                ("spade_len", "<=", 3),
                ("heart_len", "==", 4),
                ("diamond_len", "==", 3),
                ("club_len", "==", 3),
                ("controls", ">=", 6),
            ],
        ),
        (
            "P1_PASS_WEAK_OPP_SUIT_2D",
            "PASS",
            915,
            False,
            [
                ("is_opening", "==", False),
                ("partner_last_call", "==", "NONE"),
                ("opp_bid_diamonds", "==", True),
                ("d_is_longest", "==", True),
                ("last_bid_strain", "==", "D"),
                ("hcp", "<=", 7),
                ("losing_trick_count", ">=", 9),
            ],
        ),
        # 2. RKCB 0314 Responses (conv_state == 5)
        (
            "P1_RKCB_0314_5C",
            "5C",
            920,
            False,
            [("conv_state", "==", 5), ("rkcb_0314_step", "==", 1)],
        ),
        (
            "P1_RKCB_0314_5D",
            "5D",
            920,
            False,
            [("conv_state", "==", 5), ("rkcb_0314_step", "==", 2)],
        ),
        (
            "P1_RKCB_0314_5H",
            "5H",
            920,
            False,
            [("conv_state", "==", 5), ("rkcb_0314_step", "==", 3)],
        ),
        (
            "P1_RKCB_0314_5S",
            "5S",
            920,
            False,
            [("conv_state", "==", 5), ("rkcb_0314_step", "==", 4)],
        ),
        # 3. Opener Slam Placement after RKCB Response (conv_state == 6)
        (
            "P1_RKCB_PLACE_6S",
            "6S",
            920,
            False,
            [
                ("conv_state", "==", 6),
                ("effective_trump", "==", "S"),
                ("total_partnership_keycards", ">=", 4),
            ],
        ),
        (
            "P1_RKCB_PLACE_6H",
            "6H",
            920,
            False,
            [
                ("conv_state", "==", 6),
                ("effective_trump", "==", "H"),
                ("total_partnership_keycards", ">=", 4),
            ],
        ),
        (
            "P1_RKCB_PLACE_6D",
            "6D",
            920,
            False,
            [
                ("conv_state", "==", 6),
                ("effective_trump", "==", "D"),
                ("total_partnership_keycards", ">=", 4),
            ],
        ),
        (
            "P1_RKCB_PLACE_6C",
            "6C",
            920,
            False,
            [
                ("conv_state", "==", 6),
                ("effective_trump", "==", "C"),
                ("total_partnership_keycards", ">=", 4),
            ],
        ),
        (
            "P1_RKCB_STOP_5S",
            "5S",
            915,
            False,
            [
                ("conv_state", "==", 6),
                ("effective_trump", "==", "S"),
                ("total_partnership_keycards", "<=", 3),
            ],
        ),
        (
            "P1_RKCB_STOP_5H",
            "5H",
            915,
            False,
            [
                ("conv_state", "==", 6),
                ("effective_trump", "==", "H"),
                ("total_partnership_keycards", "<=", 3),
            ],
        ),
        # 4. King Ask 5NT Responses & Placement (conv_state in (7, 8))
        (
            "P1_KASK_RESP_6C",
            "6C",
            920,
            False,
            [("conv_state", "==", 7), ("outside_king_count", "==", 0)],
        ),
        (
            "P1_KASK_RESP_6D",
            "6D",
            922,
            False,
            [("conv_state", "==", 7), ("d_has_king", "==", True), ("effective_trump", "!=", "D")],
        ),
        (
            "P1_KASK_RESP_6H",
            "6H",
            921,
            False,
            [("conv_state", "==", 7), ("h_has_king", "==", True), ("effective_trump", "==", "S")],
        ),
        (
            "P1_KASK_SIGN_6S",
            "6S",
            920,
            False,
            [("conv_state", "==", 8), ("effective_trump", "==", "S")],
        ),
        (
            "P1_KASK_SIGN_6H",
            "6H",
            920,
            False,
            [("conv_state", "==", 8), ("effective_trump", "==", "H")],
        ),
        # 5. Jacoby 2NT Major Raise Continuations & RKCB Initiation (conv_state == 4)
        (
            "P1_JAC2NT_SHORT_D",
            "3D",
            910,
            False,
            [
                ("conv_state", "==", 4),
                ("my_last_call", "in", ["1H", "1S"]),
                ("diamond_len", "<=", 1),
            ],
        ),
        (
            "P1_JAC2NT_SHORT_C",
            "3C",
            910,
            False,
            [
                ("conv_state", "==", 4),
                ("my_last_call", "in", ["1H", "1S"]),
                ("club_len", "<=", 1),
                ("diamond_len", ">=", 2),
            ],
        ),
        (
            "P1_JAC2NT_SHORT_H",
            "3H",
            910,
            False,
            [
                ("conv_state", "==", 4),
                ("my_last_call", "==", "1S"),
                ("heart_len", "<=", 1),
                ("club_len", ">=", 2),
                ("diamond_len", ">=", 2),
            ],
        ),
        (
            "P1_JAC2NT_RESP_RKCB_S",
            "4NT",
            915,
            False,
            [
                ("conv_state", "==", 4),
                ("my_last_call", "==", "2NT"),
                ("effective_trump", "==", "S"),
                ("hcp", ">=", 15),
                ("rkcb_keycards", ">=", 2),
                ("losing_trick_count", "<=", 6),
            ],
        ),
        (
            "P1_JAC2NT_RESP_RKCB_H",
            "4NT",
            915,
            False,
            [
                ("conv_state", "==", 4),
                ("my_last_call", "==", "2NT"),
                ("effective_trump", "==", "H"),
                ("hcp", ">=", 15),
                ("rkcb_keycards", ">=", 2),
                ("losing_trick_count", "<=", 6),
            ],
        ),
        (
            "P1_JAC2NT_RESP_4S",
            "4S",
            910,
            False,
            [
                ("conv_state", "==", 4),
                ("my_last_call", "==", "2NT"),
                ("effective_trump", "==", "S"),
                ("hcp", "<=", 14),
            ],
        ),
        (
            "P1_JAC2NT_RESP_4H",
            "4H",
            910,
            False,
            [
                ("conv_state", "==", 4),
                ("my_last_call", "==", "2NT"),
                ("effective_trump", "==", "H"),
                ("hcp", "<=", 14),
            ],
        ),
        (
            "P1_JAC2NT_OPENER_RKCB_S",
            "4NT",
            915,
            False,
            [
                ("my_first_call", "==", "1S"),
                ("partner_first_call", "==", "2NT"),
                ("partner_last_call", "==", "4S"),
                ("hcp", ">=", 16),
                ("rkcb_keycards", ">=", 3),
                ("losing_trick_count", "<=", 5),
            ],
        ),
        (
            "P1_JAC2NT_OPENER_RKCB_H",
            "4NT",
            915,
            False,
            [
                ("my_first_call", "==", "1H"),
                ("partner_first_call", "==", "2NT"),
                ("partner_last_call", "==", "4H"),
                ("hcp", ">=", 16),
                ("rkcb_keycards", ">=", 3),
                ("losing_trick_count", "<=", 5),
            ],
        ),
        # 6. Competitive Advancer Raises & Overcaller Game Jumps (conv_state == 10)
        (
            "P1_ADV_RAISE_2S",
            "2S",
            905,
            False,
            [
                ("conv_state", "==", 10),
                ("partner_last_call", "==", "1S"),
                ("last_bid_level", "==", 2),
                ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 8),
                ("losing_trick_count", "<=", 8),
            ],
        ),
        (
            "P1_ADV_RAISE_2H",
            "2H",
            905,
            False,
            [
                ("conv_state", "==", 10),
                ("partner_last_call", "==", "1H"),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "in", ["C", "D"]),
                ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 8),
                ("losing_trick_count", "<=", 8),
            ],
        ),
        (
            "P1_OVERCALL_JUMP_4S",
            "4S",
            908,
            False,
            [
                ("my_last_call", "==", "1S"),
                ("partner_last_call", "==", "2S"),
                ("spade_len", ">=", 6),
                ("hcp", ">=", 14),
                ("losing_trick_count", "<=", 5),
            ],
        ),
        (
            "P1_OVERCALL_JUMP_4H",
            "4H",
            908,
            False,
            [
                ("my_last_call", "==", "1H"),
                ("partner_last_call", "==", "2H"),
                ("heart_len", ">=", 6),
                ("hcp", ">=", 14),
                ("losing_trick_count", "<=", 5),
            ],
        ),
    ]

    import gpu_arena as ga
    rules: List[DecisionNetRule] = []
    for rid, call_s, prio, is_neg, conds in specs:
        for k, _, _ in conds:
            if k not in ga.FEAT_TO_COL:
                raise KeyError(f"Unknown feature key {k!r} in rule {rid}")
        rc = [RuleCondition(k, op, val) for k, op, val in conds]
        rules.append(
            DecisionNetRule(
                rule_id=rid,
                call=parse_call(call_s),
                conditions=rc,
                priority=prio,
                is_negative=is_neg,
            )
        )
    return rules


def build_round5_competitive_scaffolds() -> List[DecisionNetRule]:
    """Tunable competitive slam & NT-judgment scaffolds (priority 810-818).

    Placed below the 900-lock so Colab GPU Stage 2 (STE gradient threshold search)
    and Stage 3 (partner-belief splits) can refine their HCP/LTC/control boundaries,
    while Stage 1 protects their calls (>= 800) from premature ablation.
    """
    specs = [
        # 1. Power Double over opponent's weak-2/3 preempt (too strong for non-forcing overcall)
        (
            "R5_POWER_X_OVER_PREEMPT",
            "X",
            815,
            False,
            [
                ("is_power_double_hand", "==", True),
                ("partner_last_call", "in", ["NONE", "PASS"]),
            ],
        ),
        # 2. Positive major-suit response to partner's takeout X of weak-2
        (
            "R5_POS_3S_OVER_2DH_X",
            "3S",
            815,
            False,
            [
                ("opp_preempted", "==", True),
                ("partner_last_call", "==", "X"),
                ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "in", ["D", "H"]),
                ("spade_len", ">=", 5),
                ("hcp", ">=", 8),
                ("losing_trick_count", "<=", 8),
            ],
        ),
        (
            "R5_POS_3H_OVER_2DS_X",
            "3H",
            815,
            False,
            [
                ("opp_preempted", "==", True),
                ("partner_last_call", "==", "X"),
                ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "in", ["D", "S"]),
                ("heart_len", ">=", 5),
                ("spade_len", "<=", 4),
                ("hcp", ">=", 8),
                ("losing_trick_count", "<=", 8),
            ],
        ),
        # 3. Power doubler initiates RKCB 4NT after partner's positive major jump/response
        (
            "R5_POWER_X_RKCB_S",
            "4NT",
            818,
            False,
            [
                ("opp_preempted", "==", True),
                ("my_last_call", "==", "X"),
                ("partner_last_call", "in", ["3S", "4S"]),
                ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 18),
                ("controls", ">=", 5),
                ("losing_trick_count", "<=", 5),
            ],
        ),
        (
            "R5_POWER_X_RKCB_H",
            "4NT",
            818,
            False,
            [
                ("opp_preempted", "==", True),
                ("my_last_call", "==", "X"),
                ("partner_last_call", "in", ["3H", "4H"]),
                ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 18),
                ("controls", ">=", 5),
                ("losing_trick_count", "<=", 5),
            ],
        ),
        # 4. Unusual 2NT two-suited overcall (5-5 in two lowest unbid suits, low LTC) + advancer preference
        (
            "R5_UNUSUAL_2NT_OVERCALL",
            "2NT",
            812,
            False,
            [
                ("is_unusual_2nt_shape", "==", True),
                ("partner_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "==", 1),
                ("hcp", ">=", 7),
                ("hcp", "<=", 12),
                ("losing_trick_count", "<=", 6),
            ],
        ),
        (
            "R5_ADV_PREF_3H_OVER_U2NT",
            "3H",
            814,
            False,
            [
                ("opponents_bid", "==", True),
                ("partner_last_call", "==", "2NT"),
                ("my_last_call", "in", ["NONE", "PASS"]),
                ("opening_bid", "in", ["1C", "1D"]),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "==", "NT"),
                ("heart_len", ">=", 3),
            ],
        ),
        (
            "R5_ADV_PREF_3C_OVER_U2NT",
            "3C",
            813,
            False,
            [
                ("opponents_bid", "==", True),
                ("partner_last_call", "==", "2NT"),
                ("my_last_call", "in", ["NONE", "PASS"]),
                ("opening_bid", "in", ["1D", "1H", "1S"]),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "==", "NT"),
                ("club_len", ">=", 3),
            ],
        ),
        (
            "R5_ADV_PREF_3D_OVER_U2NT",
            "3D",
            812,
            False,
            [
                ("opponents_bid", "==", True),
                ("partner_last_call", "==", "2NT"),
                ("my_last_call", "in", ["NONE", "PASS"]),
                ("opening_bid", "in", ["1C", "1H", "1S"]),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "==", "NT"),
                ("diamond_len", ">=", 3),
            ],
        ),
        # 5. Competitive balancing takeout X over 1D - PASS - 2D with both majors & short diamonds
        (
            "R5_BALANCE_X_OVER_1D_2D",
            "X",
            814,
            False,
            [
                ("opponents_bid", "==", True),
                ("opening_bid", "==", "1D"),
                ("opp_last_call", "==", "2D"),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "==", "D"),
                ("my_last_call", "in", ["NONE", "PASS"]),
                ("partner_last_call", "in", ["NONE", "PASS"]),
                ("diamond_len", "<=", 2),
                ("heart_len", ">=", 4),
                ("spade_len", ">=", 4),
                ("hcp", ">=", 10),
            ],
        ),
    ]

    import gpu_arena as ga
    rules: List[DecisionNetRule] = []
    for rid, call_s, prio, is_neg, conds in specs:
        for k, _, _ in conds:
            if k not in ga.FEAT_TO_COL:
                raise KeyError(f"Unknown feature key {k!r} in rule {rid}")
        rc = [RuleCondition(k, op, val) for k, op, val in conds]
        rules.append(
            DecisionNetRule(
                rule_id=rid,
                call=parse_call(call_s),
                conditions=rc,
                priority=prio,
                is_negative=is_neg,
            )
        )
    return rules


def build_round6_scaffolds(include_2c: bool = False) -> List[DecisionNetRule]:
    """Tunable competitive, grand-slam, preempt-X & phantom-save scaffolds (priority 823-923).

    Ablation-gated on Train (5,000) / Val (2,500) / BEN-21GF (64 bds):
      - Default (`include_2c=False`): keeps the 12 net-positive rules (`+46` Train / `+62` Val IMPs, `+12` IMP vs BEN-21GF).
      1. `5NT` Grand-Slam King-Ask & `7M` placement when holding all 5 keycards + trump Q.
      2. Constructive responses (`2S/3S/2H/3H`) after partner's takeout X of weak-2 (`conv_state == 12`).
      3. Competitive limit+ major raises (`1M-(2m)-3M`) & Michaels `2S` over minor openings.
      4. Vulnerable phantom `4M` sacrifice vetoes over opponents' `3NT`.
      5. Optional Strong `2C` waiting (`include_2c=True`, gated out after `-18` Val IMPs).
    """
    specs_2c = [
        # 1. Strong 2C uncontested discovery & raise sequence
        (
            "R6_2C_WAIT_2D",
            "2D",
            830,
            False,
            [
                ("conv_state", "==", 9),
                ("opponents_bid", "==", False),
                ("partner_first_call", "==", "2C"),
                ("my_last_call", "==", "NONE"),
                ("hcp", "<=", 12),
            ],
        ),
        (
            "R6_2C_OPEN_REBID_2S",
            "2S",
            831,
            False,
            [
                ("opponents_bid", "==", False),
                ("my_first_call", "==", "2C"),
                ("my_last_call", "==", "2C"),
                ("partner_last_call", "==", "2D"),
                ("spade_len", ">=", 5),
            ],
        ),
        (
            "R6_2C_OPEN_REBID_2H",
            "2H",
            830,
            False,
            [
                ("opponents_bid", "==", False),
                ("my_first_call", "==", "2C"),
                ("my_last_call", "==", "2C"),
                ("partner_last_call", "==", "2D"),
                ("heart_len", ">=", 5),
                ("spade_len", "<=", 4),
            ],
        ),
        (
            "R6_2C_OPEN_REBID_2NT",
            "2NT",
            829,
            False,
            [
                ("opponents_bid", "==", False),
                ("my_first_call", "==", "2C"),
                ("my_last_call", "==", "2C"),
                ("partner_last_call", "==", "2D"),
                ("is_balanced", "==", True),
                ("hcp", "<=", 24),
                ("spade_len", "<=", 4),
                ("heart_len", "<=", 4),
            ],
        ),
        (
            "R6_2C_RESP_RAISE_3S",
            "3S",
            831,
            False,
            [
                ("opponents_bid", "==", False),
                ("partner_first_call", "==", "2C"),
                ("my_first_call", "==", "2D"),
                ("my_last_call", "==", "2D"),
                ("partner_last_call", "==", "2S"),
                ("support_in_partner_suit", ">=", 3),
                ("controls", ">=", 2),
            ],
        ),
        (
            "R6_2C_RESP_RAISE_3H",
            "3H",
            831,
            False,
            [
                ("opponents_bid", "==", False),
                ("partner_first_call", "==", "2C"),
                ("my_first_call", "==", "2D"),
                ("my_last_call", "==", "2D"),
                ("partner_last_call", "==", "2H"),
                ("support_in_partner_suit", ">=", 3),
                ("controls", ">=", 2),
            ],
        ),
        (
            "R6_2C_OPENER_RKCB_S",
            "4NT",
            832,
            False,
            [
                ("opponents_bid", "==", False),
                ("my_first_call", "==", "2C"),
                ("partner_last_call", "in", ["3S", "4S"]),
                ("spade_len", ">=", 5),
                ("controls", ">=", 7),
                ("losing_trick_count", "<=", 4),
            ],
        ),
        (
            "R6_2C_OPENER_RKCB_H",
            "4NT",
            832,
            False,
            [
                ("opponents_bid", "==", False),
                ("my_first_call", "==", "2C"),
                ("partner_last_call", "in", ["3H", "4H"]),
                ("heart_len", ">=", 5),
                ("controls", ">=", 7),
                ("losing_trick_count", "<=", 4),
            ],
        ),
        # 2. 5NT Grand-Slam King Ask & 7M Placement (all 5 keycards + trump Queen)
    ]
    specs = (list(specs_2c) if include_2c else []) + [
        (
            "R6_RKCB_ASK_5NT_S",
            "5NT",
            923,
            False,
            [
                ("conv_state", "==", 6),
                ("effective_trump", "==", "S"),
                ("total_partnership_keycards", "==", 5),
                ("has_trump_queen", "==", True),
                ("hcp", ">=", 16),
                ("losing_trick_count", "<=", 5),
            ],
        ),
        (
            "R6_RKCB_ASK_5NT_H",
            "5NT",
            923,
            False,
            [
                ("conv_state", "==", 6),
                ("effective_trump", "==", "H"),
                ("total_partnership_keycards", "==", 5),
                ("has_trump_queen", "==", True),
                ("hcp", ">=", 16),
                ("losing_trick_count", "<=", 5),
            ],
        ),
        (
            "R6_KASK_PLACE_7S",
            "7S",
            923,
            False,
            [
                ("conv_state", "==", 8),
                ("effective_trump", "==", "S"),
                ("partner_last_call", "in", ["6D", "6H"]),
                ("hcp", ">=", 16),
                ("controls", ">=", 5),
                ("losing_trick_count", "<=", 5),
            ],
        ),
        (
            "R6_KASK_PLACE_7H",
            "7H",
            923,
            False,
            [
                ("conv_state", "==", 8),
                ("effective_trump", "==", "H"),
                ("partner_last_call", "in", ["6D", "6H"]),
                ("hcp", ">=", 16),
                ("controls", ">=", 5),
                ("losing_trick_count", "<=", 5),
            ],
        ),
        # 3. Takeout X of Weak-2 constructive advancer jumps & responses (conv_state == 12)
        (
            "R6_PREEMPT_X_JUMP_3S",
            "3S",
            826,
            False,
            [
                ("conv_state", "==", 12),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "in", ["C", "D", "H"]),
                ("spade_len", ">=", 4),
                ("hcp", ">=", 10),
                ("controls", ">=", 3),
            ],
        ),
        (
            "R6_PREEMPT_X_JUMP_3H",
            "3H",
            826,
            False,
            [
                ("conv_state", "==", 12),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "in", ["C", "D"]),
                ("heart_len", ">=", 4),
                ("spade_len", "<=", 3),
                ("hcp", ">=", 10),
                ("controls", ">=", 3),
            ],
        ),
        (
            "R6_PREEMPT_X_ADV_2S",
            "2S",
            824,
            False,
            [
                ("conv_state", "==", 12),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "in", ["C", "D", "H"]),
                ("spade_len", ">=", 4),
                ("hcp", ">=", 6),
                ("hcp", "<=", 9),
            ],
        ),
        # 4. Competitive Limit+ Major Raise after opponent 2-level overcall & Michaels 2S
        (
            "R6_COMP_RAISE_3H",
            "3H",
            825,
            False,
            [
                ("opponents_bid", "==", True),
                ("partner_opened", "==", True),
                ("partner_first_call", "==", "1H"),
                ("my_last_call", "==", "NONE"),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "in", ["C", "D"]),
                ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 11),
                ("losing_trick_count", "<=", 7),
            ],
        ),
        (
            "R6_COMP_RAISE_3S",
            "3S",
            825,
            False,
            [
                ("opponents_bid", "==", True),
                ("partner_opened", "==", True),
                ("partner_first_call", "==", "1S"),
                ("my_last_call", "==", "NONE"),
                ("last_bid_level", "==", 2),
                ("last_bid_strain", "in", ["C", "D", "H"]),
                ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 11),
                ("losing_trick_count", "<=", 7),
            ],
        ),
        (
            "R6_MICHAELS_COMP_2S",
            "2S",
            823,
            False,
            [
                ("opponents_bid", "==", True),
                ("is_michaels_shape", "==", True),
                ("opening_bid", "in", ["1C", "1D"]),
                ("last_bid_level", "<=", 2),
                ("last_bid_strain", "in", ["C", "D"]),
                ("my_last_call", "in", ["NONE", "PASS"]),
                ("partner_last_call", "in", ["NONE", "PASS"]),
                ("hcp", ">=", 6),
                ("losing_trick_count", "<=", 6),
            ],
        ),
        # 5. Vulnerable phantom sacrifice vetoes over opponents' 3NT
        (
            "R6_VETO_VUL_PHANTOM_4S_OVER_3NT",
            "4S",
            835,
            True,
            [
                ("is_vulnerable", "==", True),
                ("opponents_bid", "==", True),
                ("opp_last_call", "==", "3NT"),
                ("hcp", "<=", 6),
                ("support_in_partner_suit", "<=", 3),
                ("spade_len", "<=", 4),
            ],
        ),
        (
            "R6_VETO_VUL_PHANTOM_4H_OVER_3NT",
            "4H",
            835,
            True,
            [
                ("is_vulnerable", "==", True),
                ("opponents_bid", "==", True),
                ("opp_last_call", "==", "3NT"),
                ("hcp", "<=", 6),
                ("support_in_partner_suit", "<=", 3),
                ("heart_len", "<=", 4),
            ],
        ),
    ]

    from bid import tensor_arena as ga
    rules: List[DecisionNetRule] = []
    for rid, call_s, prio, is_neg, conds in specs:
        for k, _, _ in conds:
            if k not in ga.FEAT_TO_COL:
                raise KeyError(f"Unknown feature key {k!r} in rule {rid}")
        rc = [RuleCondition(k, op, val) for k, op, val in conds]
        rules.append(
            DecisionNetRule(
                rule_id=rid,
                call=parse_call(call_s),
                conditions=rc,
                priority=prio,
                is_negative=is_neg,
            )
        )
    return rules


def build_round9_support_scaffolds() -> Dict[str, List[DecisionNetRule]]:
    """Round 9 modular strain-symmetric support-after-interference & reopening scaffolds."""
    from bid import tensor_arena as ga

    family_specs: Dict[str, List[tuple]] = {
        "F1_resp_vs_interference": [],
        "F2_advancer_support": [],
        "F3_weak2_preempt_raises": [],
        "F4_opener_reopen_and_fit_compete": [],
    }

    # --- F1: Responder support over interference + opener continuations ---
    f1 = family_specs["F1_resp_vs_interference"]
    for maj, min_opp_strains in (("H", ["C", "D"]), ("S", ["C", "D", "H"])):
        p1 = f"1{maj}"
        c2 = f"2{maj}"
        c3 = f"3{maj}"
        c4 = f"4{maj}"
        # Competitive 2M over 1-level interference (1M - X / 1M - 1S) or cheaper 2-level overcall
        f1.append((
            f"R9_RESP_COMP_{c2}_L1", c2, 828, False,
            [
                ("opponents_bid", "==", True), ("partner_opened", "==", True),
                ("partner_last_call", "==", p1), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "==", 1),
                ("support_in_partner_suit", ">=", 3), ("total_points", ">=", 7),
                ("hcp", "<=", 10), ("losing_trick_count", "<=", 9),
            ],
        ))
        f1.append((
            f"R9_RESP_COMP_{c2}_L2", c2, 828, False,
            [
                ("opponents_bid", "==", True), ("partner_opened", "==", True),
                ("partner_last_call", "==", p1), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "==", 2), ("last_bid_strain", "in", list(min_opp_strains)),
                ("support_in_partner_suit", ">=", 3), ("total_points", ">=", 7),
                ("hcp", "<=", 10), ("losing_trick_count", "<=", 9),
            ],
        ))
        # Paired opener game jumps after competitive 2M raise
        f1.append((
            f"R9_OPEN_JUMP_{c4}_STRONG", c4, 832, False,
            [
                ("opponents_bid", "==", True), ("my_first_call", "==", p1),
                ("my_last_call", "==", p1), ("partner_last_call", "==", c2),
                ("last_bid_level", "<=", 3), ("combined_fit_len_est", ">=", 8),
                ("hcp", ">=", 16),
            ],
        ))
        f1.append((
            f"R9_OPEN_JUMP_{c4}_SHAPELY", c4, 832, False,
            [
                ("opponents_bid", "==", True), ("my_first_call", "==", p1),
                ("my_last_call", "==", p1), ("partner_last_call", "==", c2),
                ("last_bid_level", "<=", 3), ("combined_fit_len_est", ">=", 8),
                ("hcp", ">=", 14), ("losing_trick_count", "<=", 5),
            ],
        ))
        # Opener 9-card Law-of-Total-Tricks 3M compete over 3m
        f1.append((
            f"R9_OPEN_COMP_{c3}_9FIT", c3, 829, False,
            [
                ("opponents_bid", "==", True), ("my_first_call", "==", p1),
                ("my_last_call", "==", p1), ("partner_last_call", "==", c2),
                ("last_bid_level", "==", 3), ("last_bid_strain", "in", list(min_opp_strains)),
                ("combined_fit_len_est", ">=", 9), ("losing_trick_count", "<=", 6),
            ],
        ))
        # Responder 4+ card mixed/preemptive 3M raise
        f1.append((
            f"R9_RESP_PRE_{c3}_L12", c3, 831, False,
            [
                ("opponents_bid", "==", True), ("partner_opened", "==", True),
                ("partner_last_call", "==", p1), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "<=", 2),
                ("support_in_partner_suit", ">=", 4), ("total_points", ">=", 7),
                ("hcp", "<=", 10), ("losing_trick_count", "<=", 8),
            ],
        ))
        f1.append((
            f"R9_RESP_PRE_{c3}_L3", c3, 831, False,
            [
                ("opponents_bid", "==", True), ("partner_opened", "==", True),
                ("partner_last_call", "==", p1), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "==", 3), ("last_bid_strain", "in", list(min_opp_strains)),
                ("support_in_partner_suit", ">=", 4), ("total_points", ">=", 7),
                ("hcp", "<=", 10), ("losing_trick_count", "<=", 8),
            ],
        ))
        # Responder limit/game/shapely 4M jump
        f1.append((
            f"R9_RESP_GAME_{c4}_BAL4", c4, 834, False,
            [
                ("opponents_bid", "==", True), ("partner_opened", "==", True),
                ("partner_last_call", "==", p1), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "<=", 3),
                ("support_in_partner_suit", ">=", 4), ("hcp", ">=", 11),
                ("losing_trick_count", "<=", 7),
            ],
        ))
        f1.append((
            f"R9_RESP_GAME_{c4}_SHORT", c4, 834, False,
            [
                ("opponents_bid", "==", True), ("partner_opened", "==", True),
                ("partner_last_call", "==", p1), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "<=", 3),
                ("support_in_partner_suit", ">=", 4), ("total_points", ">=", 11),
                ("losing_trick_count", "<=", 7), ("shortest_suit_len", "<=", 1),
            ],
        ))
        f1.append((
            f"R9_RESP_GAME_{c4}_FIVE", c4, 834, False,
            [
                ("opponents_bid", "==", True), ("partner_opened", "==", True),
                ("partner_last_call", "==", p1), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "<=", 4), ("last_bid_strain", "in", list(min_opp_strains)),
                ("support_in_partner_suit", ">=", 5), ("total_points", ">=", 8),
                ("losing_trick_count", "<=", 7),
            ],
        ))
        # Jordan 2NT over Takeout X + exhaustive opener continuations (never pass 2NT)
        f1.append((
            f"R9_JORDAN_2NT_OVER_{p1}_X", "2NT", 836, False,
            [
                ("opponents_bid", "==", True), ("partner_opened", "==", True),
                ("partner_last_call", "==", p1), ("opp_bid_count", "==", 0),
                ("last_bid_level", "==", 1), ("my_last_call", "in", ["NONE", "PASS"]),
                ("support_in_partner_suit", ">=", 4), ("hcp", ">=", 10), ("hcp", "<=", 15),
            ],
        ))
        f1.append((
            f"R9_JORDAN_OPEN_RKCB_{maj}", "4NT", 840, False,
            [
                ("opponents_bid", "==", True), ("my_first_call", "==", p1),
                ("my_last_call", "==", p1), ("partner_last_call", "==", "2NT"),
                ("opp_bid_count", "<=", 1), ("last_bid_level", "<=", 4),
                ("hcp", ">=", 17), ("losing_trick_count", "<=", 5), ("rkcb_keycards", ">=", 2),
            ],
        ))
        f1.append((
            f"R9_JORDAN_OPEN_{c4}_HCP", c4, 839, False,
            [
                ("opponents_bid", "==", True), ("my_first_call", "==", p1),
                ("my_last_call", "==", p1), ("partner_last_call", "==", "2NT"),
                ("opp_bid_count", "<=", 1), ("last_bid_level", "<=", 3),
                ("hcp", ">=", 14),
            ],
        ))
        f1.append((
            f"R9_JORDAN_OPEN_{c4}_LTC", c4, 839, False,
            [
                ("opponents_bid", "==", True), ("my_first_call", "==", p1),
                ("my_last_call", "==", p1), ("partner_last_call", "==", "2NT"),
                ("opp_bid_count", "<=", 1), ("last_bid_level", "<=", 4),
                ("last_bid_strain", "in", list(min_opp_strains)),
                ("losing_trick_count", "<=", 6),
            ],
        ))
        f1.append((
            f"R9_JORDAN_OPEN_{c3}_MIN", c3, 838, False,
            [
                ("opponents_bid", "==", True), ("my_first_call", "==", p1),
                ("my_last_call", "==", p1), ("partner_last_call", "==", "2NT"),
                ("opp_bid_count", "<=", 1), ("last_bid_level", "==", 2),
            ],
        ))

    # Minor competitive raises (no 4+ major)
    f1.extend([
        ("R9_RESP_COMP_2D_L1", "2D", 826, False, [
            ("opponents_bid", "==", True), ("partner_opened", "==", True),
            ("partner_last_call", "==", "1D"), ("my_last_call", "in", ["NONE", "PASS"]),
            ("last_bid_level", "==", 1), ("support_in_partner_suit", ">=", 4),
            ("total_points", ">=", 8), ("total_points", "<=", 11),
            ("spade_len", "<=", 3), ("heart_len", "<=", 3),
        ]),
        ("R9_RESP_COMP_3C_L2", "3C", 826, False, [
            ("opponents_bid", "==", True), ("partner_opened", "==", True),
            ("partner_last_call", "==", "1C"), ("my_last_call", "in", ["NONE", "PASS"]),
            ("last_bid_level", "==", 2), ("support_in_partner_suit", ">=", 5),
            ("total_points", ">=", 9), ("total_points", "<=", 11),
            ("spade_len", "<=", 3), ("heart_len", "<=", 3),
        ]),
        ("R9_RESP_COMP_3D_L2", "3D", 826, False, [
            ("opponents_bid", "==", True), ("partner_opened", "==", True),
            ("partner_last_call", "==", "1D"), ("my_last_call", "in", ["NONE", "PASS"]),
            ("last_bid_level", "==", 2), ("last_bid_strain", "==", "C"),
            ("support_in_partner_suit", ">=", 4), ("total_points", ">=", 9),
            ("total_points", "<=", 11), ("spade_len", "<=", 3), ("heart_len", "<=", 3),
        ]),
    ])

    # --- F2: Advancer support over partner's overcall (closes conv_state == 10 FALLTHROUGH_PASS) ---
    f2 = family_specs["F2_advancer_support"]
    for maj, min_opp_strains in (("H", ["C", "D"]), ("S", ["C", "D", "H"])):
        p1, p2, c3, c4 = f"1{maj}", f"2{maj}", f"3{maj}", f"4{maj}"
        f2.extend([
            (f"R9_ADV_1{maj}_RAISE_{p2}_L1", p2, 844, False, [
                ("conv_state", "==", 10), ("partner_last_call", "==", p1),
                ("last_bid_level", "==", 1), ("support_in_partner_suit", ">=", 3),
                ("total_points", ">=", 7), ("hcp", "<=", 10), ("losing_trick_count", "<=", 9),
            ]),
            (f"R9_ADV_1{maj}_INV_{c3}_HCP", c3, 846, False, [
                ("conv_state", "==", 10), ("partner_last_call", "==", p1),
                ("last_bid_level", "<=", 2), ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 11), ("hcp", "<=", 13), ("losing_trick_count", "<=", 7),
            ]),
            (f"R9_ADV_1{maj}_MIXED_{c3}_TP", c3, 846, False, [
                ("conv_state", "==", 10), ("partner_last_call", "==", p1),
                ("last_bid_level", "<=", 2), ("support_in_partner_suit", ">=", 4),
                ("total_points", ">=", 9), ("total_points", "<=", 11), ("losing_trick_count", "<=", 8),
            ]),
            (f"R9_ADV_1{maj}_L3_{c3}", c3, 846, False, [
                ("conv_state", "==", 10), ("partner_last_call", "==", p1),
                ("last_bid_level", "==", 3), ("last_bid_strain", "in", list(min_opp_strains)),
                ("support_in_partner_suit", ">=", 4), ("total_points", ">=", 9),
                ("losing_trick_count", "<=", 8),
            ]),
            (f"R9_ADV_1{maj}_GAME_{c4}_4TR", c4, 850, False, [
                ("conv_state", "==", 10), ("partner_last_call", "==", p1),
                ("last_bid_level", "<=", 3), ("support_in_partner_suit", ">=", 4),
                ("total_points", ">=", 12), ("losing_trick_count", "<=", 7),
            ]),
            (f"R9_ADV_1{maj}_GAME_{c4}_13HCP", c4, 850, False, [
                ("conv_state", "==", 10), ("partner_last_call", "==", p1),
                ("last_bid_level", "<=", 3), ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 13), ("losing_trick_count", "<=", 7),
            ]),
            (f"R9_OC_ACCEPT_{c4}_AFTER_{c3}", c4, 848, False, [
                ("opponents_bid", "==", True), ("my_last_call", "in", [p1, p2]),
                ("partner_last_call", "==", c3), ("last_bid_level", "==", 3),
                ("hcp", ">=", 13), ("losing_trick_count", "<=", 6),
            ]),
            # Over partner's 2-level major overcall
            (f"R9_ADV_2{maj}_GAME_{c4}_HCP", c4, 850, False, [
                ("conv_state", "==", 10), ("partner_last_call", "==", p2),
                ("last_bid_level", "<=", 3), ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 11),
            ]),
            (f"R9_ADV_2{maj}_GAME_{c4}_SHP", c4, 850, False, [
                ("conv_state", "==", 10), ("partner_last_call", "==", p2),
                ("last_bid_level", "<=", 3), ("support_in_partner_suit", ">=", 3),
                ("total_points", ">=", 12), ("losing_trick_count", "<=", 7),
            ]),
            (f"R9_ADV_2{maj}_RAISE_{c3}", c3, 846, False, [
                ("conv_state", "==", 10), ("partner_last_call", "==", p2),
                ("last_bid_level", "==", 2), ("support_in_partner_suit", ">=", 3),
                ("total_points", ">=", 8), ("hcp", "<=", 10), ("losing_trick_count", "<=", 8),
            ]),
            (f"R9_OC2_ACCEPT_{c4}_AFTER_{c3}", c4, 848, False, [
                ("opponents_bid", "==", True), ("my_last_call", "==", p2),
                ("partner_last_call", "==", c3), ("last_bid_level", "==", 3),
                ("hcp", ">=", 14),
            ]),
        ])

    # Non-fit minor raises & NT advances in conv_state == 10
    f2.extend([
        ("R9_ADV_1D_RAISE_2D", "2D", 841, False, [
            ("conv_state", "==", 10), ("partner_last_call", "==", "1D"),
            ("last_bid_level", "==", 1), ("support_in_partner_suit", ">=", 4),
            ("total_points", ">=", 8), ("hcp", "<=", 11),
        ]),
        ("R9_ADV_2C_RAISE_3C", "3C", 841, False, [
            ("conv_state", "==", 10), ("partner_last_call", "==", "2C"),
            ("last_bid_level", "==", 2), ("support_in_partner_suit", ">=", 3),
            ("total_points", ">=", 8), ("hcp", "<=", 11),
        ]),
        ("R9_ADV_2D_RAISE_3D", "3D", 841, False, [
            ("conv_state", "==", 10), ("partner_last_call", "==", "2D"),
            ("last_bid_level", "==", 2), ("support_in_partner_suit", ">=", 3),
            ("total_points", ">=", 8), ("hcp", "<=", 11),
        ]),
        ("R9_ADV_NT_1NT", "1NT", 841, False, [
            ("conv_state", "==", 10), ("last_bid_level", "==", 1),
            ("support_in_partner_suit", "<=", 2), ("has_stopper", "==", True),
            ("hcp", ">=", 9), ("hcp", "<=", 12),
        ]),
        ("R9_ADV_NT_2NT", "2NT", 842, False, [
            ("conv_state", "==", 10), ("last_bid_level", "<=", 2),
            ("support_in_partner_suit", "<=", 2), ("has_stopper", "==", True),
            ("hcp", ">=", 13), ("hcp", "<=", 14),
        ]),
        ("R9_ADV_NT_3NT", "3NT", 843, False, [
            ("conv_state", "==", 10), ("last_bid_level", "<=", 3),
            ("support_in_partner_suit", "<=", 2), ("has_stopper", "==", True),
            ("hcp", ">=", 15),
        ]),
    ])

    # --- F3: Weak-two preempt & constructive raises ---
    f3 = family_specs["F3_weak2_preempt_raises"]
    for w_maj, min_opp_strains in (("H", ["C", "D"]), ("S", ["C", "D", "H"])):
        p2, c3, c4 = f"2{w_maj}", f"3{w_maj}", f"4{w_maj}"
        f3.extend([
            (f"R9_W2_RKCB_{p2}", "4NT", 858, False, [
                ("partner_opened", "==", True), ("partner_first_call", "==", p2),
                ("partner_last_call", "==", p2), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "<=", 4), ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 17), ("losing_trick_count", "<=", 4), ("rkcb_keycards", ">=", 3),
            ]),
            (f"R9_W2_GAME_{c4}_HCP", c4, 856, False, [
                ("partner_opened", "==", True), ("partner_first_call", "==", p2),
                ("partner_last_call", "==", p2), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "<=", 3), ("support_in_partner_suit", ">=", 3),
                ("hcp", ">=", 14), ("losing_trick_count", "<=", 6),
            ]),
            (f"R9_W2_GAME_{c4}_SAC", c4, 856, False, [
                ("partner_opened", "==", True), ("partner_first_call", "==", p2),
                ("partner_last_call", "==", p2), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "<=", 3), ("support_in_partner_suit", ">=", 4),
                ("total_points", ">=", 7), ("losing_trick_count", "<=", 8),
                ("shortest_suit_len", "<=", 1),
            ]),
            (f"R9_W2_RAISE_{c3}", c3, 854, False, [
                ("partner_opened", "==", True), ("partner_first_call", "==", p2),
                ("partner_last_call", "==", p2), ("my_last_call", "in", ["NONE", "PASS"]),
                ("last_bid_level", "==", 2), ("last_bid_strain", "in", list(min_opp_strains) + [w_maj]),
                ("support_in_partner_suit", ">=", 3), ("hcp", ">=", 5), ("hcp", "<=", 12),
            ]),
        ])
    f3.append(("R9_W2_RAISE_3D", "3D", 854, False, [
        ("partner_opened", "==", True), ("partner_first_call", "==", "2D"),
        ("partner_last_call", "==", "2D"), ("my_last_call", "in", ["NONE", "PASS"]),
        ("last_bid_level", "==", 2), ("last_bid_strain", "in", ["C", "D"]),
        ("support_in_partner_suit", ">=", 4), ("hcp", ">=", 6), ("hcp", "<=", 11),
        ("spade_len", "<=", 3), ("heart_len", "<=", 3),
    ]))

    # --- F4: Opener reopening over 1x-(2x)-P-P and 9+ card fit competition at level 3 ---
    f4 = family_specs["F4_opener_reopen_and_fit_compete"]
    f4.extend([
        ("R9_BAL_OPEN_3H_6PLUS", "3H", 863, False, [
            ("is_balancing", "==", True), ("opponents_bid", "==", True),
            ("my_side_bid_count", "==", 1), ("partner_last_call", "in", ["NONE", "PASS"]),
            ("my_first_call", "==", "1H"), ("last_bid_level", "==", 2),
            ("last_bid_strain", "in", ["C", "D"]), ("heart_len", ">=", 6),
            ("hcp", ">=", 16), ("losing_trick_count", "<=", 4),
        ]),
        ("R9_BAL_OPEN_3S_6PLUS", "3S", 863, False, [
            ("is_balancing", "==", True), ("opponents_bid", "==", True),
            ("my_side_bid_count", "==", 1), ("partner_last_call", "in", ["NONE", "PASS"]),
            ("my_first_call", "==", "1S"), ("last_bid_level", "==", 2),
            ("last_bid_strain", "in", ["C", "D", "H"]), ("spade_len", ">=", 6),
            ("hcp", ">=", 16), ("losing_trick_count", "<=", 4),
        ]),
        ("R9_BAL_OPEN_2H_6PLUS", "2H", 862, False, [
            ("is_balancing", "==", True), ("opponents_bid", "==", True),
            ("my_side_bid_count", "==", 1), ("partner_last_call", "in", ["NONE", "PASS"]),
            ("my_first_call", "==", "1H"), ("last_bid_level", "==", 2),
            ("last_bid_strain", "in", ["C", "D"]), ("heart_len", ">=", 6),
            ("hcp", ">=", 12), ("losing_trick_count", "<=", 6),
        ]),
        ("R9_BAL_OPEN_2S_6PLUS", "2S", 862, False, [
            ("is_balancing", "==", True), ("opponents_bid", "==", True),
            ("my_side_bid_count", "==", 1), ("partner_last_call", "in", ["NONE", "PASS"]),
            ("my_first_call", "==", "1S"), ("last_bid_level", "==", 2),
            ("last_bid_strain", "in", ["C", "D", "H"]), ("spade_len", ">=", 6),
            ("hcp", ">=", 12), ("losing_trick_count", "<=", 6),
        ]),
        ("R9_BAL_OPEN_2D_55", "2D", 862, False, [
            ("is_balancing", "==", True), ("opponents_bid", "==", True),
            ("my_side_bid_count", "==", 1), ("partner_last_call", "in", ["NONE", "PASS"]),
            ("my_first_call", "==", "1H"), ("last_bid_level", "==", 2),
            ("last_bid_strain", "==", "C"), ("diamond_len", ">=", 5),
            ("hcp", ">=", 14), ("losing_trick_count", "<=", 5),
        ]),
        ("R9_BAL_OPEN_2H_55", "2H", 862, False, [
            ("is_balancing", "==", True), ("opponents_bid", "==", True),
            ("my_side_bid_count", "==", 1), ("partner_last_call", "in", ["NONE", "PASS"]),
            ("my_first_call", "in", ["1C", "1D"]), ("last_bid_level", "==", 2),
            ("last_bid_strain", "in", ["C", "D"]), ("heart_len", ">=", 5),
            ("hcp", ">=", 14), ("losing_trick_count", "<=", 5),
        ]),
        ("R9_BAL_OPEN_2S_55", "2S", 862, False, [
            ("is_balancing", "==", True), ("opponents_bid", "==", True),
            ("my_side_bid_count", "==", 1), ("partner_last_call", "in", ["NONE", "PASS"]),
            ("my_first_call", "in", ["1C", "1D", "1H"]), ("last_bid_level", "==", 2),
            ("last_bid_strain", "in", ["C", "D", "H"]), ("spade_len", ">=", 5),
            ("hcp", ">=", 14), ("losing_trick_count", "<=", 5),
        ]),
        ("R9_COMP_FIT9_3D", "3D", 860, False, [
            ("opponents_bid", "==", True), ("agreed_trump", "==", "D"),
            ("last_bid_level", "==", 3), ("last_bid_strain", "==", "C"),
            ("combined_fit_len_est", ">=", 9), ("losing_trick_count", "<=", 7), ("hcp", ">=", 11),
        ]),
        ("R9_COMP_FIT9_3H", "3H", 860, False, [
            ("opponents_bid", "==", True), ("agreed_trump", "==", "H"),
            ("last_bid_level", "==", 3), ("last_bid_strain", "in", ["C", "D"]),
            ("combined_fit_len_est", ">=", 9), ("losing_trick_count", "<=", 7), ("hcp", ">=", 11),
        ]),
        ("R9_COMP_FIT9_3S", "3S", 860, False, [
            ("opponents_bid", "==", True), ("agreed_trump", "==", "S"),
            ("last_bid_level", "==", 3), ("last_bid_strain", "in", ["C", "D", "H"]),
            ("combined_fit_len_est", ">=", 9), ("losing_trick_count", "<=", 7), ("hcp", ">=", 11),
        ]),
        ("R9_COMP_FIT9_4H", "4H", 861, False, [
            ("opponents_bid", "==", True), ("agreed_trump", "==", "H"),
            ("last_bid_level", "==", 3), ("last_bid_strain", "!=", "H"),
            ("combined_fit_len_est", ">=", 9), ("losing_trick_count", "<=", 6), ("hcp", ">=", 13),
        ]),
        ("R9_COMP_FIT9_4S", "4S", 861, False, [
            ("opponents_bid", "==", True), ("agreed_trump", "==", "S"),
            ("last_bid_level", "==", 3), ("last_bid_strain", "!=", "S"),
            ("combined_fit_len_est", ">=", 9), ("losing_trick_count", "<=", 6), ("hcp", ">=", 13),
        ]),
    ])

    out: Dict[str, List[DecisionNetRule]] = {}
    for fname, specs in family_specs.items():
        frules: List[DecisionNetRule] = []
        for rid, call_s, prio, is_neg, conds in specs:
            for k, _, _ in conds:
                if k not in ga.FEAT_TO_COL:
                    raise KeyError(f"Unknown feature key {k!r} in rule {rid}")
            rc = [RuleCondition(k, op, val) for k, op, val in conds]
            frules.append(
                DecisionNetRule(
                    rule_id=rid,
                    call=parse_call(call_s),
                    conditions=rc,
                    priority=prio,
                    is_negative=is_neg,
                )
            )
        out[fname] = frules
    return out


def graft_rules_onto_dsl(in_dsl: str, out_dsl: str) -> DecisionNet:
    net = load_decision_net_dsl(in_dsl)
    existing_ids = {r.rule_id for r in net.rules}
    added = 0
    for r in build_program1_rules():
        if r.rule_id not in existing_ids:
            net.rules.append(r)
            added += 1
    diff_net = DiffDSLNet(net)
    diff_net.export_dsl(out_dsl)
    print(f"Grafted {added} Program-1 rules onto {in_dsl} -> {out_dsl} (total rules: {len(net.rules)})")
    return net


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-dsl", default="system/brill_jps_diff.dsl")
    ap.add_argument("--out-dsl", default="system/brill_jps_p1.dsl")
    args = ap.parse_args()
    graft_rules_onto_dsl(args.in_dsl, args.out_dsl)
