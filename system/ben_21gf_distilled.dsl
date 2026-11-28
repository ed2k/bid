# Exported from DiffDSLNet (ben_21gf_distilled) — 511 active rules

RULE BEN21GF_open_uncont_P0:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: rule20_total <= 18.5
  CONDITION: my_seat == 'S'
  CONDITION: c_has_queen <= 0.5

RULE BEN21GF_open_uncont_P1:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: rule20_total <= 18.5
  CONDITION: my_seat == 'S'
  CONDITION: c_has_queen > 0.5
  CONDITION: long_suit_hcp <= 2.0

RULE BEN21GF_open_uncont_P2:
  PRIORITY: 50
  CALL: 2H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: rule20_total <= 18.5
  CONDITION: my_seat == 'S'
  CONDITION: c_has_queen > 0.5
  CONDITION: long_suit_hcp > 2.0

RULE BEN21GF_open_uncont_P3:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: rule20_total <= 18.5
  CONDITION: my_seat != 'S'

RULE BEN21GF_open_uncont_P4:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: rule20_total > 18.5
  CONDITION: diamond_len <= 1.5
  CONDITION: h_has_ace <= 0.5

RULE BEN21GF_open_uncont_P5:
  PRIORITY: 50
  CALL: 1S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: rule20_total > 18.5
  CONDITION: diamond_len <= 1.5
  CONDITION: h_has_ace > 0.5

RULE BEN21GF_open_uncont_P6:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: rule20_total > 18.5
  CONDITION: diamond_len > 1.5
  CONDITION: h_is_longest <= 0.5

RULE BEN21GF_open_uncont_P7:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: rule20_total > 18.5
  CONDITION: diamond_len > 1.5
  CONDITION: h_is_longest > 0.5
  CONDITION: vuln_pressure == 'equal'

RULE BEN21GF_open_uncont_P8:
  PRIORITY: 50
  CALL: 1H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: rule20_total > 18.5
  CONDITION: diamond_len > 1.5
  CONDITION: h_is_longest > 0.5
  CONDITION: vuln_pressure != 'equal'

RULE BEN21GF_open_uncont_P9:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: h_has_ace <= 0.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: long_suit_hcp <= 0.5
  CONDITION: total_points <= 11.5

RULE BEN21GF_open_uncont_P10:
  PRIORITY: 50
  CALL: 1C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: h_has_ace > 0.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: long_suit_hcp <= 0.5
  CONDITION: total_points <= 11.5

RULE BEN21GF_open_uncont_P11:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: long_suit_hcp <= 0.5
  CONDITION: total_points > 11.5
  CONDITION: club_hcp <= 3.5

RULE BEN21GF_open_uncont_P12:
  PRIORITY: 50
  CALL: 1C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: long_suit_hcp <= 0.5
  CONDITION: total_points > 11.5
  CONDITION: club_hcp > 3.5

RULE BEN21GF_open_uncont_P13:
  PRIORITY: 50
  CALL: 1S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: long_suit_hcp > 0.5
  CONDITION: c_stopper <= 0.5

RULE BEN21GF_open_uncont_P14:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: long_suit_hcp > 0.5
  CONDITION: c_stopper > 0.5

RULE BEN21GF_open_uncont_P15:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: h_is_longest > 0.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: long_suit_hcp > 0.5
  CONDITION: controls <= 2.5

RULE BEN21GF_open_uncont_P16:
  PRIORITY: 50
  CALL: 1H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: h_is_longest > 0.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: long_suit_hcp > 0.5
  CONDITION: controls > 2.5

RULE BEN21GF_open_uncont_P17:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest > 0.5
  CONDITION: quick_tricks <= 2.25
  CONDITION: combined_hcp_min <= 11.5
  CONDITION: controls <= 3.5

RULE BEN21GF_open_uncont_P18:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest > 0.5
  CONDITION: quick_tricks <= 2.25
  CONDITION: combined_hcp_min <= 11.5
  CONDITION: controls > 3.5

RULE BEN21GF_open_uncont_P19:
  PRIORITY: 50
  CALL: 1D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: d_is_longest > 0.5
  CONDITION: quick_tricks <= 2.25
  CONDITION: combined_hcp_min > 11.5

RULE BEN21GF_open_uncont_P20:
  PRIORITY: 50
  CALL: 1D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: c_has_queen <= 0.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest > 0.5
  CONDITION: quick_tricks > 2.25

RULE BEN21GF_open_uncont_P21:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len <= 5.5
  CONDITION: c_has_queen > 0.5
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest > 0.5
  CONDITION: quick_tricks > 2.25

RULE BEN21GF_open_uncont_P22:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: diamond_len <= 6.5
  CONDITION: minor_hcp <= 4.5

RULE BEN21GF_open_uncont_P23:
  PRIORITY: 50
  CALL: 2D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: diamond_len <= 6.5
  CONDITION: minor_hcp > 4.5

RULE BEN21GF_open_uncont_P24:
  PRIORITY: 50
  CALL: 3D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: diamond_len > 6.5
  CONDITION: heart_len <= 3.5

RULE BEN21GF_open_uncont_P25:
  PRIORITY: 50
  CALL: 4D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: diamond_len > 6.5
  CONDITION: heart_len > 3.5

RULE BEN21GF_open_uncont_P26:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: c_is_best_minor > 0.5
  CONDITION: club_len <= 6.5
  CONDITION: long_suit_intermediates <= 2.5

RULE BEN21GF_open_uncont_P27:
  PRIORITY: 50
  CALL: 1C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: c_is_best_minor > 0.5
  CONDITION: club_len <= 6.5
  CONDITION: long_suit_intermediates > 2.5

RULE BEN21GF_open_uncont_P28:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: c_is_best_minor > 0.5
  CONDITION: club_len > 6.5
  CONDITION: ace_count <= 0.5

RULE BEN21GF_open_uncont_P29:
  PRIORITY: 50
  CALL: 3C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: c_is_best_minor > 0.5
  CONDITION: club_len > 6.5
  CONDITION: ace_count > 0.5

RULE BEN21GF_open_uncont_P30:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest > 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 6.5
  CONDITION: h_top3_honors <= 0.5

RULE BEN21GF_open_uncont_P31:
  PRIORITY: 50
  CALL: 2H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest > 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 6.5
  CONDITION: h_top3_honors > 0.5
  CONDITION: spade_len <= 3.5

RULE BEN21GF_open_uncont_P32:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest > 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 6.5
  CONDITION: h_top3_honors > 0.5
  CONDITION: spade_len > 3.5

RULE BEN21GF_open_uncont_P33:
  PRIORITY: 50
  CALL: 3H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: h_is_longest > 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 6.5

RULE BEN21GF_open_uncont_P34:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest > 0.5
  CONDITION: combined_hcp_min <= 5.5
  CONDITION: spade_hcp <= 2.5

RULE BEN21GF_open_uncont_P35:
  PRIORITY: 50
  CALL: 2S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: s_is_longest > 0.5
  CONDITION: combined_hcp_min <= 5.5
  CONDITION: spade_hcp > 2.5

RULE BEN21GF_open_uncont_P36:
  PRIORITY: 50
  CALL: 2S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: heart_len <= 3.5
  CONDITION: s_is_longest > 0.5
  CONDITION: combined_hcp_min > 5.5
  CONDITION: longest_suit_len <= 6.5

RULE BEN21GF_open_uncont_P37:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: heart_len > 3.5
  CONDITION: s_is_longest > 0.5
  CONDITION: combined_hcp_min > 5.5
  CONDITION: longest_suit_len <= 6.5

RULE BEN21GF_open_uncont_P38:
  PRIORITY: 50
  CALL: 3S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: s_is_longest > 0.5
  CONDITION: combined_hcp_min > 5.5
  CONDITION: longest_suit_len > 6.5

RULE BEN21GF_open_uncont_P39:
  PRIORITY: 50
  CALL: 1D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min <= 14.5

RULE BEN21GF_open_uncont_P40:
  PRIORITY: 50
  CALL: 1C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: controls <= 2.5
  CONDITION: c_is_best_minor > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min <= 14.5

RULE BEN21GF_open_uncont_P41:
  PRIORITY: 50
  CALL: 1C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: controls > 2.5
  CONDITION: c_is_best_minor > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min <= 14.5

RULE BEN21GF_open_uncont_P42:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: rule20_total <= 24.5

RULE BEN21GF_open_uncont_P43:
  PRIORITY: 50
  CALL: 1C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: rule20_total > 24.5

RULE BEN21GF_open_uncont_P44:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: total_points <= 21.5

RULE BEN21GF_open_uncont_P45:
  PRIORITY: 50
  CALL: 2C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: total_points > 21.5

RULE BEN21GF_open_uncont_P46:
  PRIORITY: 50
  CALL: 2H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5

RULE BEN21GF_open_uncont_P47:
  PRIORITY: 50
  CALL: 1H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: heart_len > 4.5
  CONDITION: club_len <= 6.0

RULE BEN21GF_open_uncont_P48:
  PRIORITY: 50
  CALL: 1C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: heart_len > 4.5
  CONDITION: club_len > 6.0

RULE BEN21GF_open_uncont_P49:
  PRIORITY: 50
  CALL: 1H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: heart_len > 4.5
  CONDITION: losing_trick_count <= 5.5

RULE BEN21GF_open_uncont_P50:
  PRIORITY: 50
  CALL: 2C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: heart_len > 4.5
  CONDITION: losing_trick_count <= 5.5

RULE BEN21GF_open_uncont_P51:
  PRIORITY: 50
  CALL: 1H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: heart_len > 4.5
  CONDITION: losing_trick_count > 5.5
  CONDITION: doubleton_count <= 0.5

RULE BEN21GF_open_uncont_P52:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: heart_len > 4.5
  CONDITION: losing_trick_count > 5.5
  CONDITION: doubleton_count > 0.5

RULE BEN21GF_open_uncont_P53:
  PRIORITY: 50
  CALL: 1S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len > 4.5
  CONDITION: club_len <= 5.5
  CONDITION: h_has_jack <= 0.5

RULE BEN21GF_open_uncont_P54:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len > 4.5
  CONDITION: club_len <= 5.5
  CONDITION: h_has_jack > 0.5

RULE BEN21GF_open_uncont_P55:
  PRIORITY: 50
  CALL: 1S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min > 10.5
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: spade_len > 4.5
  CONDITION: club_len <= 5.5

RULE BEN21GF_open_uncont_P56:
  PRIORITY: 50
  CALL: 1S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: spade_len > 4.5
  CONDITION: club_len <= 5.5

RULE BEN21GF_open_uncont_P57:
  PRIORITY: 50
  CALL: 1C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: spade_len > 4.5
  CONDITION: club_len > 5.5

RULE BEN21GF_open_uncont_P58:
  PRIORITY: 50
  CALL: 2C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: spade_len > 4.5
  CONDITION: is_semi_balanced <= 0.5

RULE BEN21GF_open_uncont_P59:
  PRIORITY: 50
  CALL: 2C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: spade_len > 4.5
  CONDITION: is_semi_balanced > 0.5
  CONDITION: heart_hcp <= 3.5

RULE BEN21GF_open_uncont_P60:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: spade_len > 4.5
  CONDITION: is_semi_balanced > 0.5
  CONDITION: heart_hcp > 3.5

RULE BEN21GF_open_uncont_P61:
  PRIORITY: 50
  CALL: 1D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: controls <= 2.5
  CONDITION: d_is_longest > 0.5
  CONDITION: ace_count <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: second_longest_len <= 4.5

RULE BEN21GF_open_uncont_P62:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: controls <= 2.5
  CONDITION: d_is_longest > 0.5
  CONDITION: ace_count > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: second_longest_len <= 4.5

RULE BEN21GF_open_uncont_P63:
  PRIORITY: 50
  CALL: 1D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: controls > 2.5
  CONDITION: d_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: second_longest_len <= 4.5

RULE BEN21GF_open_uncont_P64:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest <= 0.5
  CONDITION: d_is_longest > 0.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: second_longest_len > 4.5
  CONDITION: long_suit_hcp <= 6.5

RULE BEN21GF_open_uncont_P65:
  PRIORITY: 50
  CALL: 1D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest <= 0.5
  CONDITION: d_is_longest > 0.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: second_longest_len > 4.5
  CONDITION: long_suit_hcp > 6.5

RULE BEN21GF_open_uncont_P66:
  PRIORITY: 50
  CALL: 1H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest > 0.5
  CONDITION: d_is_longest > 0.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: second_longest_len > 4.5

RULE BEN21GF_open_uncont_P67:
  PRIORITY: 50
  CALL: 1S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: s_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 14.5
  CONDITION: second_longest_len > 4.5

RULE BEN21GF_open_uncont_P68:
  PRIORITY: 50
  CALL: 1D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: losing_trick_count <= 5.5

RULE BEN21GF_open_uncont_P69:
  PRIORITY: 50
  CALL: 1S
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: losing_trick_count <= 5.5
  CONDITION: spade_len > 4.5

RULE BEN21GF_open_uncont_P70:
  PRIORITY: 50
  CALL: 1H
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: heart_len > 4.5
  CONDITION: losing_trick_count <= 5.5

RULE BEN21GF_open_uncont_P71:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: losing_trick_count <= 5.5
  CONDITION: rule20_total <= 29.5

RULE BEN21GF_open_uncont_P72:
  PRIORITY: 50
  CALL: 2C
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: losing_trick_count <= 5.5
  CONDITION: rule20_total > 29.5

RULE BEN21GF_open_uncont_P73:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: losing_trick_count > 5.5
  CONDITION: has_singleton <= 0.5
  CONDITION: combined_hcp_min <= 17.5

RULE BEN21GF_open_uncont_P74:
  PRIORITY: 50
  CALL: 1D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: losing_trick_count > 5.5
  CONDITION: has_singleton <= 0.5
  CONDITION: combined_hcp_min > 17.5

RULE BEN21GF_open_uncont_P75:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: losing_trick_count > 5.5
  CONDITION: has_singleton <= 0.5

RULE BEN21GF_open_uncont_P76:
  PRIORITY: 50
  CALL: 1D
  CONDITION: is_opening == True
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: rule20_total > 19.5
  CONDITION: combined_hcp_min > 14.5
  CONDITION: losing_trick_count > 5.5
  CONDITION: has_singleton > 0.5

RULE BEN21GF_resp_first_uncont_P0:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: combined_fit_len_est <= 2.0

RULE BEN21GF_resp_first_uncont_P1:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: combined_fit_len_est <= 2.0

RULE BEN21GF_resp_first_uncont_P2:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: combined_fit_len_est > 2.0
  CONDITION: controls <= 5.5
  CONDITION: rkcb_keycards <= 2.5

RULE BEN21GF_resp_first_uncont_P3:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: combined_fit_len_est > 2.0
  CONDITION: controls <= 5.5
  CONDITION: rkcb_keycards > 2.5

RULE BEN21GF_resp_first_uncont_P4:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: combined_fit_len_est > 2.0
  CONDITION: controls > 5.5

RULE BEN21GF_resp_first_uncont_P5:
  PRIORITY: 50
  CALL: 1H
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest <= 0.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: combined_hcp_max > 24.5
  CONDITION: c_is_longest <= 0.5

RULE BEN21GF_resp_first_uncont_P6:
  PRIORITY: 50
  CALL: 1D
  CONDITION: opponents_bid == False
  CONDITION: d_is_longest > 0.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: combined_hcp_max > 24.5
  CONDITION: c_is_longest <= 0.5

RULE BEN21GF_resp_first_uncont_P7:
  PRIORITY: 50
  CALL: 1S
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: combined_hcp_max > 24.5
  CONDITION: c_is_longest > 0.5
  CONDITION: controls <= 0.5

RULE BEN21GF_resp_first_uncont_P8:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: combined_hcp_max > 24.5
  CONDITION: c_is_longest > 0.5
  CONDITION: controls > 0.5

RULE BEN21GF_resp_first_uncont_P9:
  PRIORITY: 50
  CALL: 3S
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: major_hcp <= 4.0
  CONDITION: c_has_king <= 0.5
  CONDITION: combined_hcp_max <= 11.5

RULE BEN21GF_resp_first_uncont_P10:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: major_hcp <= 4.0
  CONDITION: c_has_king <= 0.5
  CONDITION: combined_hcp_max > 11.5
  CONDITION: short_suit_wasted_hcp <= 1.5

RULE BEN21GF_resp_first_uncont_P11:
  PRIORITY: 50
  CALL: 3C
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: major_hcp <= 4.0
  CONDITION: c_has_king <= 0.5
  CONDITION: combined_hcp_max > 11.5
  CONDITION: short_suit_wasted_hcp > 1.5

RULE BEN21GF_resp_first_uncont_P12:
  PRIORITY: 50
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: major_hcp <= 4.0
  CONDITION: c_has_king > 0.5

RULE BEN21GF_resp_first_uncont_P13:
  PRIORITY: 50
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: major_hcp > 4.0

RULE BEN21GF_resp_first_uncont_P14:
  PRIORITY: 50
  CALL: 3H
  CONDITION: opponents_bid == False
  CONDITION: c_is_best_minor > 0.5
  CONDITION: combined_hcp_min <= 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: major_hcp > 4.0

RULE BEN21GF_resp_first_uncont_P15:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: h_is_best_major <= 0.5

RULE BEN21GF_resp_first_uncont_P16:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: c_is_best_minor > 0.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: h_is_best_major <= 0.5

RULE BEN21GF_resp_first_uncont_P17:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: h_has_ace <= 0.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: h_is_best_major > 0.5
  CONDITION: auction_len <= 2.5

RULE BEN21GF_resp_first_uncont_P18:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: h_has_ace <= 0.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: h_is_best_major > 0.5
  CONDITION: auction_len > 2.5

RULE BEN21GF_resp_first_uncont_P19:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: h_has_ace > 0.5
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: h_is_best_major > 0.5

RULE BEN21GF_resp_first_uncont_P20:
  PRIORITY: 50
  CALL: 3C
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_hcp_max > 24.5
  CONDITION: c_has_king <= 0.5
  CONDITION: club_len <= 4.5
  CONDITION: total_points <= 10.5

RULE BEN21GF_resp_first_uncont_P21:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_hcp_max > 24.5
  CONDITION: c_has_king > 0.5
  CONDITION: club_len <= 4.5
  CONDITION: total_points <= 10.5

RULE BEN21GF_resp_first_uncont_P22:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_hcp_max > 24.5
  CONDITION: club_len <= 4.5
  CONDITION: total_points > 10.5
  CONDITION: auction_altitude <= 2.5

RULE BEN21GF_resp_first_uncont_P23:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_hcp_max > 24.5
  CONDITION: club_len <= 4.5
  CONDITION: total_points > 10.5
  CONDITION: auction_altitude > 2.5

RULE BEN21GF_resp_first_uncont_P24:
  PRIORITY: 50
  CALL: 3NT
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 4.5
  CONDITION: combined_hcp_min > 19.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: combined_hcp_max > 24.5
  CONDITION: club_len > 4.5

RULE BEN21GF_resp_first_uncont_P25:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min > 19.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: losing_trick_count <= 7.5

RULE BEN21GF_resp_first_uncont_P26:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: combined_hcp_min > 19.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: losing_trick_count > 7.5

RULE BEN21GF_resp_first_uncont_P27:
  PRIORITY: 50
  CALL: 1D
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: opening_bid == '1C'

RULE BEN21GF_resp_first_uncont_P28:
  PRIORITY: 50
  CALL: 3D
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: opening_bid != '1C'
  CONDITION: losing_trick_count <= 6.5

RULE BEN21GF_resp_first_uncont_P29:
  PRIORITY: 50
  CALL: 3C
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: c_is_best_minor > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: opening_bid != '1C'
  CONDITION: losing_trick_count <= 6.5

RULE BEN21GF_resp_first_uncont_P30:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: opening_bid != '1C'
  CONDITION: losing_trick_count > 6.5
  CONDITION: effective_trump == 'S'

RULE BEN21GF_resp_first_uncont_P31:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: opening_bid != '1C'
  CONDITION: losing_trick_count > 6.5
  CONDITION: effective_trump != 'S'

RULE BEN21GF_resp_first_uncont_P32:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: effective_trump == 'S'
  CONDITION: quick_tricks <= 2.75
  CONDITION: rule20_total <= 17.5

RULE BEN21GF_resp_first_uncont_P33:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: effective_trump == 'S'
  CONDITION: quick_tricks <= 2.75
  CONDITION: rule20_total > 17.5

RULE BEN21GF_resp_first_uncont_P34:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: auction_len <= 2.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: effective_trump == 'S'
  CONDITION: quick_tricks > 2.75

RULE BEN21GF_resp_first_uncont_P35:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: auction_len > 2.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: effective_trump == 'S'
  CONDITION: quick_tricks > 2.75

RULE BEN21GF_resp_first_uncont_P36:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: effective_trump != 'S'
  CONDITION: effective_trump == 'H'
  CONDITION: combined_hcp_max <= 30.0

RULE BEN21GF_resp_first_uncont_P37:
  PRIORITY: 50
  CALL: 3S
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: effective_trump != 'S'
  CONDITION: effective_trump == 'H'
  CONDITION: combined_hcp_max > 30.0

RULE BEN21GF_resp_first_uncont_P38:
  PRIORITY: 50
  CALL: 1H
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: effective_trump != 'S'
  CONDITION: effective_trump != 'H'
  CONDITION: total_points <= 13.5

RULE BEN21GF_resp_first_uncont_P39:
  PRIORITY: 50
  CALL: 1D
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min <= 23.5
  CONDITION: effective_trump != 'S'
  CONDITION: effective_trump != 'H'
  CONDITION: total_points > 13.5

RULE BEN21GF_resp_first_uncont_P40:
  PRIORITY: 50
  CALL: 1D
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest <= 0.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: c_is_longest <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: effective_trump == 'C'

RULE BEN21GF_resp_first_uncont_P41:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest <= 0.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: c_is_longest <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: effective_trump != 'C'

RULE BEN21GF_resp_first_uncont_P42:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest > 0.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: c_is_longest <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: major_hcp <= 6.0

RULE BEN21GF_resp_first_uncont_P43:
  PRIORITY: 50
  CALL: 1H
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest > 0.5
  CONDITION: s_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: c_is_longest <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: major_hcp > 6.0

RULE BEN21GF_resp_first_uncont_P44:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: c_is_longest > 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: auction_altitude <= 1.5
  CONDITION: has_void <= 0.5

RULE BEN21GF_resp_first_uncont_P45:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: c_is_longest > 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: auction_altitude <= 1.5
  CONDITION: has_void > 0.5

RULE BEN21GF_resp_first_uncont_P46:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: c_is_longest > 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: auction_altitude > 1.5

RULE BEN21GF_resp_first_uncont_P47:
  PRIORITY: 50
  CALL: 4C
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: losing_trick_count <= 6.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: combined_hcp_max <= 28.5

RULE BEN21GF_resp_first_uncont_P48:
  PRIORITY: 50
  CALL: 3NT
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: losing_trick_count > 6.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: combined_hcp_max <= 28.5

RULE BEN21GF_resp_first_uncont_P49:
  PRIORITY: 50
  CALL: 4C
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: combined_hcp_max > 28.5
  CONDITION: combined_hcp_max <= 33.5

RULE BEN21GF_resp_first_uncont_P50:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: combined_hcp_max > 33.5

RULE BEN21GF_resp_first_uncont_P51:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: third_longest_len <= 2.5
  CONDITION: heart_len <= 5.5

RULE BEN21GF_resp_first_uncont_P52:
  PRIORITY: 50
  CALL: 4D
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: third_longest_len <= 2.5
  CONDITION: heart_len > 5.5

RULE BEN21GF_resp_first_uncont_P53:
  PRIORITY: 50
  CALL: 3C
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: third_longest_len > 2.5
  CONDITION: quick_tricks <= 1.75

RULE BEN21GF_resp_first_uncont_P54:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: combined_hcp_min > 23.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: third_longest_len > 2.5
  CONDITION: quick_tricks > 1.75

RULE BEN21GF_resp_first_uncont_P55:
  PRIORITY: 50
  CALL: 1S
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: h_is_best_major <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: spade_hcp <= 6.5

RULE BEN21GF_resp_first_uncont_P56:
  PRIORITY: 50
  CALL: 1S
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: h_is_best_major <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: spade_hcp > 6.5

RULE BEN21GF_resp_first_uncont_P57:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: h_is_best_major <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: combined_fit_len_est <= 8.5
  CONDITION: d_top3_honors <= 0.5

RULE BEN21GF_resp_first_uncont_P58:
  PRIORITY: 50
  CALL: 1S
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: h_is_best_major <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: combined_fit_len_est <= 8.5
  CONDITION: d_top3_honors > 0.5

RULE BEN21GF_resp_first_uncont_P59:
  PRIORITY: 50
  CALL: 1H
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: h_is_best_major > 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: combined_fit_len_est <= 8.5

RULE BEN21GF_resp_first_uncont_P60:
  PRIORITY: 50
  CALL: 1S
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: h_is_best_major > 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: combined_fit_len_est <= 8.5

RULE BEN21GF_resp_first_uncont_P61:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: combined_fit_len_est > 8.5
  CONDITION: is_equal_non_vuln <= 0.5
  CONDITION: losing_trick_count <= 8.5
  CONDITION: combined_hcp_max <= 29.0

RULE BEN21GF_resp_first_uncont_P62:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: combined_fit_len_est > 8.5
  CONDITION: is_equal_non_vuln <= 0.5
  CONDITION: losing_trick_count <= 8.5
  CONDITION: combined_hcp_max > 29.0

RULE BEN21GF_resp_first_uncont_P63:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: combined_fit_len_est > 8.5
  CONDITION: is_equal_non_vuln <= 0.5
  CONDITION: losing_trick_count > 8.5

RULE BEN21GF_resp_first_uncont_P64:
  PRIORITY: 50
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: auction_len <= 2.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: combined_fit_len_est > 8.5
  CONDITION: is_equal_non_vuln > 0.5

RULE BEN21GF_resp_first_uncont_P65:
  PRIORITY: 50
  CALL: 3H
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: auction_len > 2.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: partner_hcp_min <= 13.0
  CONDITION: combined_fit_len_est > 8.5
  CONDITION: is_equal_non_vuln > 0.5

RULE BEN21GF_resp_first_uncont_P66:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: long_suit_hcp <= 0.5
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: d_has_queen <= 0.5

RULE BEN21GF_resp_first_uncont_P67:
  PRIORITY: 50
  CALL: 3H
  CONDITION: opponents_bid == False
  CONDITION: long_suit_hcp <= 0.5
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: d_has_queen > 0.5

RULE BEN21GF_resp_first_uncont_P68:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: long_suit_hcp > 0.5
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: d_has_ten <= 0.5

RULE BEN21GF_resp_first_uncont_P69:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: long_suit_hcp > 0.5
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: combined_hcp_max > 26.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: d_has_ten > 0.5

RULE BEN21GF_resp_first_uncont_P70:
  PRIORITY: 50
  CALL: 3H
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: h_is_best_major <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: auction_altitude > 1.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: combined_fit_len_est <= 2.5

RULE BEN21GF_resp_first_uncont_P71:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: h_is_best_major <= 0.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: auction_altitude > 1.5
  CONDITION: partner_hcp_min > 13.0
  CONDITION: combined_fit_len_est > 2.5

RULE BEN21GF_resp_first_uncont_P72:
  PRIORITY: 50
  CALL: 3C
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: h_is_best_major > 0.5
  CONDITION: auction_len <= 2.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: auction_altitude > 1.5
  CONDITION: partner_hcp_min > 13.0

RULE BEN21GF_resp_first_uncont_P73:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call == 'NONE'
  CONDITION: h_is_best_major > 0.5
  CONDITION: auction_len > 2.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: auction_altitude > 1.5
  CONDITION: partner_hcp_min > 13.0

RULE BEN21GF_later_uncont_low_P0:
  PRIORITY: 50
  CALL: 1D
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest <= 0.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain == 'C'
  CONDITION: c_has_ace <= 0.5

RULE BEN21GF_later_uncont_low_P1:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest <= 0.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain == 'C'
  CONDITION: c_has_ace > 0.5

RULE BEN21GF_later_uncont_low_P2:
  PRIORITY: 50
  CALL: 1H
  CONDITION: opponents_bid == False
  CONDITION: h_is_longest > 0.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain == 'C'

RULE BEN21GF_later_uncont_low_P3:
  PRIORITY: 50
  CALL: 3D
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 3.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain != 'C'
  CONDITION: partner_last_bid_strain == 'D'
  CONDITION: c_has_jack <= 0.5

RULE BEN21GF_later_uncont_low_P4:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 3.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain != 'C'
  CONDITION: partner_last_bid_strain == 'D'
  CONDITION: c_has_jack > 0.5

RULE BEN21GF_later_uncont_low_P5:
  PRIORITY: 50
  CALL: 1H
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain != 'C'
  CONDITION: partner_last_bid_strain == 'D'
  CONDITION: competition_level <= 1.5

RULE BEN21GF_later_uncont_low_P6:
  PRIORITY: 50
  CALL: XX
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain != 'C'
  CONDITION: partner_last_bid_strain == 'D'
  CONDITION: competition_level > 1.5

RULE BEN21GF_later_uncont_low_P7:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: controls <= 5.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain != 'C'
  CONDITION: partner_last_bid_strain != 'D'
  CONDITION: partner_last_bid_strain == 'NONE'

RULE BEN21GF_later_uncont_low_P8:
  PRIORITY: 50
  CALL: XX
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: controls > 5.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain != 'C'
  CONDITION: partner_last_bid_strain != 'D'
  CONDITION: partner_last_bid_strain == 'NONE'

RULE BEN21GF_later_uncont_low_P9:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain != 'C'
  CONDITION: partner_last_bid_strain != 'D'
  CONDITION: partner_last_bid_strain != 'NONE'
  CONDITION: passes_since_last_bid <= 0.5

RULE BEN21GF_later_uncont_low_P10:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min <= 21.5
  CONDITION: partner_last_bid_strain != 'C'
  CONDITION: partner_last_bid_strain != 'D'
  CONDITION: partner_last_bid_strain != 'NONE'
  CONDITION: passes_since_last_bid > 0.5

RULE BEN21GF_later_uncont_low_P11:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: is_balanced <= 0.5
  CONDITION: club_len <= 3.5
  CONDITION: diamond_len <= 5.5
  CONDITION: rule20_total <= 26.5

RULE BEN21GF_later_uncont_low_P12:
  PRIORITY: 50
  CALL: 3D
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: is_balanced <= 0.5
  CONDITION: club_len <= 3.5
  CONDITION: diamond_len <= 5.5
  CONDITION: rule20_total > 26.5

RULE BEN21GF_later_uncont_low_P13:
  PRIORITY: 50
  CALL: 3NT
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: effective_trump == 'C'
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: is_balanced <= 0.5
  CONDITION: club_len <= 3.5
  CONDITION: diamond_len > 5.5

RULE BEN21GF_later_uncont_low_P14:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: effective_trump != 'C'
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: is_balanced <= 0.5
  CONDITION: club_len <= 3.5
  CONDITION: diamond_len > 5.5

RULE BEN21GF_later_uncont_low_P15:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: is_balanced <= 0.5
  CONDITION: club_len > 3.5
  CONDITION: rule20_total <= 25.5
  CONDITION: seq_partner_hcp_min <= 11.5

RULE BEN21GF_later_uncont_low_P16:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: is_balanced <= 0.5
  CONDITION: club_len > 3.5
  CONDITION: rule20_total <= 25.5
  CONDITION: seq_partner_hcp_min > 11.5

RULE BEN21GF_later_uncont_low_P17:
  PRIORITY: 50
  CALL: 3C
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: is_balanced <= 0.5
  CONDITION: club_len > 3.5
  CONDITION: rule20_total > 25.5
  CONDITION: h_top2_honors <= 1.5

RULE BEN21GF_later_uncont_low_P18:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: is_balanced <= 0.5
  CONDITION: club_len > 3.5
  CONDITION: rule20_total > 25.5
  CONDITION: h_top2_honors > 1.5

RULE BEN21GF_later_uncont_low_P19:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: seq_partner_hcp_min <= 11.5
  CONDITION: is_balanced > 0.5
  CONDITION: combined_hcp_max <= 37.0
  CONDITION: effective_trump_len <= 3.5

RULE BEN21GF_later_uncont_low_P20:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: seq_partner_hcp_min <= 11.5
  CONDITION: is_balanced > 0.5
  CONDITION: combined_hcp_max <= 37.0
  CONDITION: effective_trump_len > 3.5

RULE BEN21GF_later_uncont_low_P21:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: seq_partner_hcp_min <= 11.5
  CONDITION: is_balanced > 0.5
  CONDITION: effective_trump_len <= 3.5
  CONDITION: combined_hcp_max > 37.0

RULE BEN21GF_later_uncont_low_P22:
  PRIORITY: 50
  CALL: 3H
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: seq_partner_hcp_min <= 11.5
  CONDITION: is_balanced > 0.5
  CONDITION: effective_trump_len > 3.5
  CONDITION: combined_hcp_max > 37.0

RULE BEN21GF_later_uncont_low_P23:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: h_has_ace <= 0.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: seq_partner_hcp_min > 11.5
  CONDITION: is_balanced > 0.5
  CONDITION: s_is_best_major <= 0.5

RULE BEN21GF_later_uncont_low_P24:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: h_has_ace <= 0.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: seq_partner_hcp_min > 11.5
  CONDITION: is_balanced > 0.5
  CONDITION: s_is_best_major > 0.5

RULE BEN21GF_later_uncont_low_P25:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: h_has_ace > 0.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: seq_partner_hcp_min > 11.5
  CONDITION: is_balanced > 0.5
  CONDITION: club_len <= 2.5

RULE BEN21GF_later_uncont_low_P26:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: h_has_ace > 0.5
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: combined_hcp_min > 21.5
  CONDITION: seq_partner_hcp_min > 11.5
  CONDITION: is_balanced > 0.5
  CONDITION: club_len > 2.5

RULE BEN21GF_later_uncont_low_P27:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max <= 32.5
  CONDITION: longest_suit_len <= 4.5
  CONDITION: partner_first_call == '1NT'
  CONDITION: d_has_ace <= 0.5

RULE BEN21GF_later_uncont_low_P28:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max <= 32.5
  CONDITION: longest_suit_len <= 4.5
  CONDITION: partner_first_call == '1NT'
  CONDITION: d_has_ace > 0.5

RULE BEN21GF_later_uncont_low_P29:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: longest_suit_len <= 4.5
  CONDITION: partner_first_call != '1NT'
  CONDITION: combined_hcp_max <= 31.5

RULE BEN21GF_later_uncont_low_P30:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max <= 32.5
  CONDITION: longest_suit_len <= 4.5
  CONDITION: partner_first_call != '1NT'
  CONDITION: combined_hcp_max > 31.5

RULE BEN21GF_later_uncont_low_P31:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 18.5
  CONDITION: heart_len <= 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max <= 32.5
  CONDITION: longest_suit_len > 4.5

RULE BEN21GF_later_uncont_low_P32:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: rule20_total > 18.5
  CONDITION: heart_len <= 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max <= 32.5
  CONDITION: longest_suit_len > 4.5

RULE BEN21GF_later_uncont_low_P33:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max <= 32.5
  CONDITION: longest_suit_len > 4.5
  CONDITION: c_top3_honors <= 0.5

RULE BEN21GF_later_uncont_low_P34:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max <= 32.5
  CONDITION: longest_suit_len > 4.5
  CONDITION: c_top3_honors > 0.5

RULE BEN21GF_later_uncont_low_P35:
  PRIORITY: 50
  CALL: 3S
  CONDITION: opponents_bid == False
  CONDITION: c_has_queen <= 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max > 32.5
  CONDITION: combined_hcp_max <= 34.5

RULE BEN21GF_later_uncont_low_P36:
  PRIORITY: 50
  CALL: 3C
  CONDITION: opponents_bid == False
  CONDITION: c_has_queen > 0.5
  CONDITION: heart_len <= 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max > 32.5
  CONDITION: combined_hcp_max <= 34.5

RULE BEN21GF_later_uncont_low_P37:
  PRIORITY: 50
  CALL: 3D
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: c_has_king <= 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max > 34.5

RULE BEN21GF_later_uncont_low_P38:
  PRIORITY: 50
  CALL: 3NT
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: c_has_king > 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max > 34.5

RULE BEN21GF_later_uncont_low_P39:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max > 32.5
  CONDITION: h_has_queen <= 0.5

RULE BEN21GF_later_uncont_low_P40:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max <= 19.0
  CONDITION: combined_hcp_max > 32.5
  CONDITION: h_has_queen > 0.5

RULE BEN21GF_later_uncont_low_P41:
  PRIORITY: 50
  CALL: 2C
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: competition_level <= 1.5
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: d_top3_honors <= 1.5

RULE BEN21GF_later_uncont_low_P42:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: competition_level > 1.5
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: d_top3_honors <= 1.5
  CONDITION: combined_hcp_max <= 35.5

RULE BEN21GF_later_uncont_low_P43:
  PRIORITY: 50
  CALL: 3S
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: competition_level > 1.5
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: d_top3_honors <= 1.5
  CONDITION: combined_hcp_max > 35.5

RULE BEN21GF_later_uncont_low_P44:
  PRIORITY: 50
  CALL: 3S
  CONDITION: opponents_bid == False
  CONDITION: c_has_queen <= 0.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: d_top3_honors > 1.5

RULE BEN21GF_later_uncont_low_P45:
  PRIORITY: 50
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: c_has_queen > 0.5
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: d_top3_honors > 1.5

RULE BEN21GF_later_uncont_low_P46:
  PRIORITY: 50
  CALL: 1S
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: h_is_best_major <= 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: combined_hcp_max <= 38.5

RULE BEN21GF_later_uncont_low_P47:
  PRIORITY: 50
  CALL: 1S
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: h_is_best_major <= 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: combined_hcp_max <= 38.5

RULE BEN21GF_later_uncont_low_P48:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: h_is_best_major <= 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: combined_hcp_max > 38.5
  CONDITION: long_suit_hcp <= 1.5

RULE BEN21GF_later_uncont_low_P49:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: h_is_best_major <= 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: combined_hcp_max > 38.5
  CONDITION: long_suit_hcp > 1.5

RULE BEN21GF_later_uncont_low_P50:
  PRIORITY: 50
  CALL: 1H
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: h_is_best_major > 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: combined_fit_len_est <= 7.0
  CONDITION: ace_count <= 1.5

RULE BEN21GF_later_uncont_low_P51:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: h_is_best_major > 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: combined_fit_len_est <= 7.0
  CONDITION: ace_count > 1.5

RULE BEN21GF_later_uncont_low_P52:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: h_is_best_major > 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: combined_fit_len_est > 7.0
  CONDITION: combined_hcp_max <= 35.0

RULE BEN21GF_later_uncont_low_P53:
  PRIORITY: 50
  CALL: 3H
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: h_is_best_major > 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_hcp_max > 19.0
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: combined_fit_len_est > 7.0
  CONDITION: combined_hcp_max > 35.0

RULE BEN21GF_later_uncont_low_P54:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: rule20_total <= 19.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: opening_bid == '1C'
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len <= 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: seq_combined_hcp_min <= 32.5

RULE BEN21GF_later_uncont_low_P55:
  PRIORITY: 50
  CALL: 4NT
  CONDITION: opponents_bid == False
  CONDITION: rule20_total > 19.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: opening_bid == '1C'
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len <= 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: seq_combined_hcp_min <= 32.5

RULE BEN21GF_later_uncont_low_P56:
  PRIORITY: 50
  CALL: 3S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: opening_bid != '1C'
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len <= 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: seq_combined_hcp_min <= 32.5
  CONDITION: my_first_call == '1NT'

RULE BEN21GF_later_uncont_low_P57:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: opening_bid != '1C'
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len <= 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: seq_combined_hcp_min <= 32.5
  CONDITION: my_first_call != '1NT'

RULE BEN21GF_later_uncont_low_P58:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len <= 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: seq_combined_hcp_min > 32.5
  CONDITION: my_first_call == '1D'

RULE BEN21GF_later_uncont_low_P59:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len <= 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: seq_combined_hcp_min > 32.5
  CONDITION: my_first_call != '1D'

RULE BEN21GF_later_uncont_low_P60:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len <= 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: seq_combined_hcp_min > 32.5
  CONDITION: conv_state <= 1.0

RULE BEN21GF_later_uncont_low_P61:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len <= 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: seq_combined_hcp_min > 32.5
  CONDITION: conv_state > 1.0

RULE BEN21GF_later_uncont_low_P62:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: c_has_queen <= 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len > 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: hcp <= 13.5
  CONDITION: last_bid_seat == 'N'

RULE BEN21GF_later_uncont_low_P63:
  PRIORITY: 50
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: c_has_queen > 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len > 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: hcp <= 13.5
  CONDITION: last_bid_seat == 'N'

RULE BEN21GF_later_uncont_low_P64:
  PRIORITY: 50
  CALL: 3C
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len > 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: hcp <= 13.5
  CONDITION: last_bid_seat != 'N'
  CONDITION: c_has_ten <= 0.5

RULE BEN21GF_later_uncont_low_P65:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len > 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: hcp <= 13.5
  CONDITION: last_bid_seat != 'N'
  CONDITION: c_has_ten > 0.5

RULE BEN21GF_later_uncont_low_P66:
  PRIORITY: 50
  CALL: 2D
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len > 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: hcp > 13.5

RULE BEN21GF_later_uncont_low_P67:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len > 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: hcp > 13.5
  CONDITION: ace_count <= 2.5

RULE BEN21GF_later_uncont_low_P68:
  PRIORITY: 50
  CALL: 3D
  CONDITION: opponents_bid == False
  CONDITION: s_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: club_len > 3.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: hcp > 13.5
  CONDITION: ace_count > 2.5

RULE BEN21GF_later_uncont_low_P69:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: effective_trump == 'H'
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: partner_hcp_max <= 13.5
  CONDITION: major_hcp <= 4.5

RULE BEN21GF_later_uncont_low_P70:
  PRIORITY: 50
  CALL: 2H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: effective_trump == 'H'
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: partner_hcp_max <= 13.5
  CONDITION: major_hcp > 4.5

RULE BEN21GF_later_uncont_low_P71:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: effective_trump != 'H'
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: partner_hcp_max <= 13.5

RULE BEN21GF_later_uncont_low_P72:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: effective_trump != 'H'
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: partner_hcp_max <= 13.5

RULE BEN21GF_later_uncont_low_P73:
  PRIORITY: 50
  CALL: 3D
  CONDITION: opponents_bid == False
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: conv_state <= 1.0
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: partner_hcp_max > 13.5

RULE BEN21GF_later_uncont_low_P74:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: c_is_best_minor > 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: conv_state <= 1.0
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: partner_hcp_max > 13.5

RULE BEN21GF_later_uncont_low_P75:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: combined_hcp_max <= 26.5
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: conv_state > 1.0
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: partner_hcp_max > 13.5

RULE BEN21GF_later_uncont_low_P76:
  PRIORITY: 50
  CALL: 3NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 2.5
  CONDITION: combined_hcp_max > 26.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: conv_state > 1.0
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: partner_hcp_max > 13.5

RULE BEN21GF_later_uncont_low_P77:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: seq_combined_hcp_min <= 21.5
  CONDITION: keycard_count_agreed <= 0.5

RULE BEN21GF_later_uncont_low_P78:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: seq_combined_hcp_min <= 21.5
  CONDITION: keycard_count_agreed > 0.5

RULE BEN21GF_later_uncont_low_P79:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: opponents_bid == False
  CONDITION: h_has_jack <= 0.5
  CONDITION: is_opening == False
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: seq_combined_hcp_min > 21.5

RULE BEN21GF_later_uncont_low_P80:
  PRIORITY: 50
  CALL: 3H
  CONDITION: opponents_bid == False
  CONDITION: h_has_jack > 0.5
  CONDITION: is_opening == False
  CONDITION: combined_hcp_max <= 24.5
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: seq_combined_hcp_min > 21.5

RULE BEN21GF_later_uncont_low_P81:
  PRIORITY: 50
  CALL: 3C
  CONDITION: opponents_bid == False
  CONDITION: is_semi_balanced <= 0.5
  CONDITION: is_opening == False
  CONDITION: combined_hcp_max > 24.5
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: diamond_len <= 3.5

RULE BEN21GF_later_uncont_low_P82:
  PRIORITY: 50
  CALL: 3D
  CONDITION: opponents_bid == False
  CONDITION: is_semi_balanced <= 0.5
  CONDITION: is_opening == False
  CONDITION: combined_hcp_max > 24.5
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: diamond_len > 3.5

RULE BEN21GF_later_uncont_low_P83:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_semi_balanced > 0.5
  CONDITION: is_opening == False
  CONDITION: combined_hcp_max > 24.5
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: conv_state <= 2.5

RULE BEN21GF_later_uncont_low_P84:
  PRIORITY: 50
  CALL: 2S
  CONDITION: opponents_bid == False
  CONDITION: is_semi_balanced > 0.5
  CONDITION: is_opening == False
  CONDITION: combined_hcp_max > 24.5
  CONDITION: auction_altitude <= 2.5
  CONDITION: auction_altitude > 1.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: conv_state > 2.5

RULE BEN21GF_later_uncont_low_P85:
  PRIORITY: 50
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit <= 4.5
  CONDITION: agreed_trump == 'S'
  CONDITION: jack_count <= 1.5
  CONDITION: auction_len <= 8.5

RULE BEN21GF_later_uncont_low_P86:
  PRIORITY: 50
  CALL: 4C
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit <= 4.5
  CONDITION: agreed_trump == 'S'
  CONDITION: jack_count <= 1.5
  CONDITION: auction_len > 8.5

RULE BEN21GF_later_uncont_low_P87:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit <= 4.5
  CONDITION: agreed_trump == 'S'
  CONDITION: jack_count > 1.5

RULE BEN21GF_later_uncont_low_P88:
  PRIORITY: 50
  CALL: 4C
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit <= 4.5
  CONDITION: agreed_trump != 'S'
  CONDITION: partner_last_bid_strain == 'H'
  CONDITION: agreed_trump == 'H'

RULE BEN21GF_later_uncont_low_P89:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit <= 4.5
  CONDITION: agreed_trump != 'S'
  CONDITION: partner_last_bid_strain == 'H'
  CONDITION: agreed_trump != 'H'

RULE BEN21GF_later_uncont_low_P90:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit <= 4.5
  CONDITION: agreed_trump != 'S'
  CONDITION: partner_last_bid_strain != 'H'
  CONDITION: second_round_controls <= 1.5

RULE BEN21GF_later_uncont_low_P91:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit <= 4.5
  CONDITION: agreed_trump != 'S'
  CONDITION: partner_last_bid_strain != 'H'
  CONDITION: second_round_controls > 1.5

RULE BEN21GF_later_uncont_low_P92:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: heart_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit > 4.5

RULE BEN21GF_later_uncont_low_P93:
  PRIORITY: 50
  CALL: 6H
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit > 4.5
  CONDITION: agreed_trump == 'NONE'

RULE BEN21GF_later_uncont_low_P94:
  PRIORITY: 50
  CALL: 4NT
  CONDITION: opponents_bid == False
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: last_bid_strain == 'NT'
  CONDITION: support_in_partner_suit > 4.5
  CONDITION: agreed_trump != 'NONE'

RULE BEN21GF_later_uncont_low_P95:
  PRIORITY: 50
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: h_top3_honors <= 1.5
  CONDITION: seq_combined_hcp_min <= 24.5
  CONDITION: h_top2_honors <= 0.5

RULE BEN21GF_later_uncont_low_P96:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: h_top3_honors <= 1.5
  CONDITION: seq_combined_hcp_min <= 24.5
  CONDITION: h_top2_honors > 0.5

RULE BEN21GF_later_uncont_low_P97:
  PRIORITY: 50
  CALL: 3NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: ace_count <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: h_top3_honors <= 1.5
  CONDITION: seq_combined_hcp_min > 24.5

RULE BEN21GF_later_uncont_low_P98:
  PRIORITY: 50
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: ace_count > 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: h_top3_honors <= 1.5
  CONDITION: seq_combined_hcp_min > 24.5

RULE BEN21GF_later_uncont_low_P99:
  PRIORITY: 50
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: controls <= 3.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: h_top3_honors > 1.5

RULE BEN21GF_later_uncont_low_P100:
  PRIORITY: 50
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: controls > 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: h_top3_honors > 1.5

RULE BEN21GF_later_uncont_low_P101:
  PRIORITY: 50
  CALL: 4C
  CONDITION: opponents_bid == False
  CONDITION: controls > 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain == 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: h_top3_honors > 1.5

RULE BEN21GF_later_uncont_low_P102:
  PRIORITY: 50
  CALL: 3NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: h_top3_honors <= 1.5
  CONDITION: my_last_call == '2NT'
  CONDITION: minor_hcp <= 9.5

RULE BEN21GF_later_uncont_low_P103:
  PRIORITY: 50
  CALL: 3S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: h_top3_honors > 1.5
  CONDITION: my_last_call == '2NT'
  CONDITION: minor_hcp <= 9.5

RULE BEN21GF_later_uncont_low_P104:
  PRIORITY: 50
  CALL: 4NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: my_last_call == '2NT'
  CONDITION: minor_hcp > 9.5
  CONDITION: opening_bid == '2S'

RULE BEN21GF_later_uncont_low_P105:
  PRIORITY: 50
  CALL: 3S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: my_last_call == '2NT'
  CONDITION: minor_hcp > 9.5
  CONDITION: opening_bid != '2S'

RULE BEN21GF_later_uncont_low_P106:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: my_last_call != '2NT'
  CONDITION: seq_combined_hcp_min <= 30.5
  CONDITION: last_bid_strain == 'H'

RULE BEN21GF_later_uncont_low_P107:
  PRIORITY: 50
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: my_last_call != '2NT'
  CONDITION: seq_combined_hcp_min <= 30.5
  CONDITION: last_bid_strain != 'H'

RULE BEN21GF_later_uncont_low_P108:
  PRIORITY: 50
  CALL: 4NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: s_is_best_major <= 0.5
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: my_last_call != '2NT'
  CONDITION: seq_combined_hcp_min > 30.5

RULE BEN21GF_later_uncont_low_P109:
  PRIORITY: 50
  CALL: 3NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 2.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level <= 3
  CONDITION: s_is_best_major > 0.5
  CONDITION: partner_last_bid_strain != 'S'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: my_last_call != '2NT'
  CONDITION: seq_combined_hcp_min > 30.5

RULE BEN21GF_later_uncont_high_P0:
  PRIORITY: 60
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_seat == 'N'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call == '4C'
  CONDITION: king_count <= 2.5
  CONDITION: major_hcp <= 6.5

RULE BEN21GF_later_uncont_high_P1:
  PRIORITY: 60
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_seat != 'N'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call == '4C'
  CONDITION: king_count <= 2.5
  CONDITION: major_hcp <= 6.5
  CONDITION: my_last_call == '1S'

RULE BEN21GF_later_uncont_high_P2:
  PRIORITY: 60
  CALL: 4D
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_seat != 'N'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call == '4C'
  CONDITION: king_count <= 2.5
  CONDITION: major_hcp <= 6.5
  CONDITION: my_last_call != '1S'

RULE BEN21GF_later_uncont_high_P3:
  PRIORITY: 60
  CALL: 4D
  CONDITION: opponents_bid == False
  CONDITION: diamond_len <= 1.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call == '4C'
  CONDITION: king_count <= 2.5
  CONDITION: major_hcp > 6.5
  CONDITION: is_unfavorable_vuln <= 0.5

RULE BEN21GF_later_uncont_high_P4:
  PRIORITY: 60
  CALL: 5C
  CONDITION: opponents_bid == False
  CONDITION: diamond_len > 1.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: c_has_ace <= 0.5
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call == '4C'
  CONDITION: king_count <= 2.5
  CONDITION: major_hcp > 6.5
  CONDITION: is_unfavorable_vuln <= 0.5

RULE BEN21GF_later_uncont_high_P5:
  PRIORITY: 60
  CALL: 4NT
  CONDITION: opponents_bid == False
  CONDITION: diamond_len > 1.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: c_has_ace > 0.5
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call == '4C'
  CONDITION: king_count <= 2.5
  CONDITION: major_hcp > 6.5
  CONDITION: is_unfavorable_vuln <= 0.5

RULE BEN21GF_later_uncont_high_P6:
  PRIORITY: 60
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call == '4C'
  CONDITION: king_count <= 2.5
  CONDITION: major_hcp > 6.5
  CONDITION: is_unfavorable_vuln > 0.5
  CONDITION: outside_king_count <= 0.5

RULE BEN21GF_later_uncont_high_P7:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call == '4C'
  CONDITION: king_count <= 2.5
  CONDITION: major_hcp > 6.5
  CONDITION: is_unfavorable_vuln > 0.5
  CONDITION: outside_king_count > 0.5

RULE BEN21GF_later_uncont_high_P8:
  PRIORITY: 60
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call == '4C'
  CONDITION: king_count > 2.5

RULE BEN21GF_later_uncont_high_P9:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: is_equal_non_vuln <= 0.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call == '4D'
  CONDITION: auction_len <= 9.5
  CONDITION: agreed_trump_len <= 5.0
  CONDITION: combined_hcp_max <= 23.0

RULE BEN21GF_later_uncont_high_P10:
  PRIORITY: 60
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: is_equal_non_vuln <= 0.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call == '4D'
  CONDITION: auction_len <= 9.5
  CONDITION: agreed_trump_len <= 5.0
  CONDITION: combined_hcp_max > 23.0

RULE BEN21GF_later_uncont_high_P11:
  PRIORITY: 60
  CALL: 4NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: is_equal_non_vuln > 0.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call == '4D'
  CONDITION: auction_len <= 9.5
  CONDITION: agreed_trump_len <= 5.0

RULE BEN21GF_later_uncont_high_P12:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call == '4D'
  CONDITION: auction_len <= 9.5
  CONDITION: agreed_trump_len > 5.0

RULE BEN21GF_later_uncont_high_P13:
  PRIORITY: 60
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: controls <= 5.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call == '4D'
  CONDITION: auction_len > 9.5
  CONDITION: my_last_call == '4C'
  CONDITION: combined_fit_len_est <= 6.5

RULE BEN21GF_later_uncont_high_P14:
  PRIORITY: 60
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: controls <= 5.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call == '4D'
  CONDITION: auction_len > 9.5
  CONDITION: my_last_call == '4C'
  CONDITION: combined_fit_len_est > 6.5

RULE BEN21GF_later_uncont_high_P15:
  PRIORITY: 60
  CALL: 4NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: controls > 5.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call == '4D'
  CONDITION: auction_len > 9.5
  CONDITION: my_last_call == '4C'

RULE BEN21GF_later_uncont_high_P16:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call == '4D'
  CONDITION: auction_len > 9.5
  CONDITION: my_last_call != '4C'
  CONDITION: minor_hcp <= 6.0

RULE BEN21GF_later_uncont_high_P17:
  PRIORITY: 60
  CALL: 4NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call == '4D'
  CONDITION: auction_len > 9.5
  CONDITION: my_last_call != '4C'
  CONDITION: minor_hcp > 6.0

RULE BEN21GF_later_uncont_high_P18:
  PRIORITY: 60
  CALL: 5C
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude <= 4.5
  CONDITION: my_first_call == '4C'
  CONDITION: combined_hcp_min <= 26.5

RULE BEN21GF_later_uncont_high_P19:
  PRIORITY: 60
  CALL: 6NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude <= 4.5
  CONDITION: my_first_call == '4C'
  CONDITION: combined_hcp_min > 26.5

RULE BEN21GF_later_uncont_high_P20:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude <= 4.5
  CONDITION: my_first_call != '4C'
  CONDITION: agreed_trump_len <= 1.5
  CONDITION: combined_hcp_min <= 24.5

RULE BEN21GF_later_uncont_high_P21:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude <= 4.5
  CONDITION: my_first_call != '4C'
  CONDITION: agreed_trump_len <= 1.5
  CONDITION: combined_hcp_min > 24.5

RULE BEN21GF_later_uncont_high_P22:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude <= 4.5
  CONDITION: my_first_call != '4C'
  CONDITION: agreed_trump_len > 1.5
  CONDITION: quick_tricks <= 3.25

RULE BEN21GF_later_uncont_high_P23:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude <= 4.5
  CONDITION: my_first_call != '4C'
  CONDITION: agreed_trump_len > 1.5
  CONDITION: quick_tricks > 3.25

RULE BEN21GF_later_uncont_high_P24:
  PRIORITY: 60
  CALL: 6C
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: ace_count <= 1.5
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude > 4.5
  CONDITION: auction_altitude <= 5.5
  CONDITION: my_last_call == '5D'

RULE BEN21GF_later_uncont_high_P25:
  PRIORITY: 60
  CALL: 5NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: ace_count > 1.5
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude > 4.5
  CONDITION: auction_altitude <= 5.5
  CONDITION: my_last_call == '5D'

RULE BEN21GF_later_uncont_high_P26:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: hcp <= 13.5
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude > 4.5
  CONDITION: auction_altitude <= 5.5
  CONDITION: my_last_call != '5D'

RULE BEN21GF_later_uncont_high_P27:
  PRIORITY: 60
  CALL: 6C
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: hcp > 13.5
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude > 4.5
  CONDITION: auction_altitude <= 5.5
  CONDITION: my_last_call != '5D'

RULE BEN21GF_later_uncont_high_P28:
  PRIORITY: 60
  CALL: 7S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude > 5.5
  CONDITION: combined_fit_len_est <= 4.0

RULE BEN21GF_later_uncont_high_P29:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: ace_count <= 2.5
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude > 5.5
  CONDITION: combined_fit_len_est > 4.0

RULE BEN21GF_later_uncont_high_P30:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: ace_count > 2.5
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state <= 4.5
  CONDITION: partner_last_call != '4C'
  CONDITION: partner_last_call != '4D'
  CONDITION: auction_altitude > 5.5
  CONDITION: combined_fit_len_est > 4.0

RULE BEN21GF_later_uncont_high_P31:
  PRIORITY: 60
  CALL: 5C
  CONDITION: opponents_bid == False
  CONDITION: controls <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: diamond_len <= 5.5
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls <= 1.5
  CONDITION: king_count <= 0.5

RULE BEN21GF_later_uncont_high_P32:
  PRIORITY: 60
  CALL: 5C
  CONDITION: opponents_bid == False
  CONDITION: controls <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: diamond_len <= 5.5
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls <= 1.5
  CONDITION: king_count > 0.5

RULE BEN21GF_later_uncont_high_P33:
  PRIORITY: 60
  CALL: 5D
  CONDITION: opponents_bid == False
  CONDITION: controls <= 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: diamond_len > 5.5
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls <= 1.5

RULE BEN21GF_later_uncont_high_P34:
  PRIORITY: 60
  CALL: 5C
  CONDITION: opponents_bid == False
  CONDITION: controls > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_len <= 9.5
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls <= 1.5
  CONDITION: hcp <= 16.5

RULE BEN21GF_later_uncont_high_P35:
  PRIORITY: 60
  CALL: 5H
  CONDITION: opponents_bid == False
  CONDITION: controls > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_len > 9.5
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls <= 1.5
  CONDITION: hcp <= 16.5

RULE BEN21GF_later_uncont_high_P36:
  PRIORITY: 60
  CALL: 6NT
  CONDITION: opponents_bid == False
  CONDITION: controls > 3.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls <= 1.5
  CONDITION: hcp > 16.5

RULE BEN21GF_later_uncont_high_P37:
  PRIORITY: 60
  CALL: 5H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: losing_trick_count <= 7.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls > 1.5
  CONDITION: major_hcp <= 8.5
  CONDITION: has_trump_queen <= 0.5

RULE BEN21GF_later_uncont_high_P38:
  PRIORITY: 60
  CALL: 6NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 7.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls > 1.5
  CONDITION: major_hcp <= 8.5
  CONDITION: has_trump_queen <= 0.5

RULE BEN21GF_later_uncont_high_P39:
  PRIORITY: 60
  CALL: 5S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls > 1.5
  CONDITION: major_hcp <= 8.5
  CONDITION: has_trump_queen > 0.5

RULE BEN21GF_later_uncont_high_P40:
  PRIORITY: 60
  CALL: 5S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: controls <= 5.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls > 1.5
  CONDITION: major_hcp > 8.5

RULE BEN21GF_later_uncont_high_P41:
  PRIORITY: 60
  CALL: 5D
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: controls > 5.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: minor_hcp <= 9.5
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls > 1.5
  CONDITION: major_hcp > 8.5

RULE BEN21GF_later_uncont_high_P42:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: controls > 5.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: minor_hcp > 9.5
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude <= 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: first_round_controls > 1.5
  CONDITION: major_hcp > 8.5

RULE BEN21GF_later_uncont_high_P43:
  PRIORITY: 60
  CALL: 5H
  CONDITION: opponents_bid == False
  CONDITION: doubleton_count <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: h_top3_honors <= 1.5
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len <= 4.5
  CONDITION: total_partnership_keycards <= 3.5

RULE BEN21GF_later_uncont_high_P44:
  PRIORITY: 60
  CALL: 5S
  CONDITION: opponents_bid == False
  CONDITION: doubleton_count <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: h_top3_honors > 1.5
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len <= 4.5
  CONDITION: total_partnership_keycards <= 3.5

RULE BEN21GF_later_uncont_high_P45:
  PRIORITY: 60
  CALL: 5S
  CONDITION: opponents_bid == False
  CONDITION: doubleton_count > 0.5
  CONDITION: is_opening == False
  CONDITION: effective_trump == 'C'
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len <= 4.5
  CONDITION: total_partnership_keycards <= 3.5

RULE BEN21GF_later_uncont_high_P46:
  PRIORITY: 60
  CALL: 6H
  CONDITION: opponents_bid == False
  CONDITION: doubleton_count > 0.5
  CONDITION: is_opening == False
  CONDITION: effective_trump != 'C'
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len <= 4.5
  CONDITION: total_partnership_keycards <= 3.5

RULE BEN21GF_later_uncont_high_P47:
  PRIORITY: 60
  CALL: 6S
  CONDITION: opponents_bid == False
  CONDITION: longest_suit_len <= 5.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len <= 4.5
  CONDITION: total_partnership_keycards > 3.5
  CONDITION: d_has_jack <= 0.5

RULE BEN21GF_later_uncont_high_P48:
  PRIORITY: 60
  CALL: 5H
  CONDITION: opponents_bid == False
  CONDITION: longest_suit_len <= 5.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len <= 4.5
  CONDITION: total_partnership_keycards > 3.5
  CONDITION: d_has_jack > 0.5

RULE BEN21GF_later_uncont_high_P49:
  PRIORITY: 60
  CALL: 6H
  CONDITION: opponents_bid == False
  CONDITION: longest_suit_len > 5.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: club_len <= 2.5
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len <= 4.5
  CONDITION: total_partnership_keycards > 3.5

RULE BEN21GF_later_uncont_high_P50:
  PRIORITY: 60
  CALL: 5S
  CONDITION: opponents_bid == False
  CONDITION: longest_suit_len > 5.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: club_len > 2.5
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len <= 4.5
  CONDITION: total_partnership_keycards > 3.5

RULE BEN21GF_later_uncont_high_P51:
  PRIORITY: 60
  CALL: 6D
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len > 4.5
  CONDITION: agreed_trump == 'D'

RULE BEN21GF_later_uncont_high_P52:
  PRIORITY: 60
  CALL: 6H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: agreed_trump == 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len > 4.5
  CONDITION: agreed_trump != 'D'
  CONDITION: d_has_king <= 0.5

RULE BEN21GF_later_uncont_high_P53:
  PRIORITY: 60
  CALL: 6C
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: agreed_trump == 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len > 4.5
  CONDITION: agreed_trump != 'D'
  CONDITION: d_has_king > 0.5

RULE BEN21GF_later_uncont_high_P54:
  PRIORITY: 60
  CALL: 6S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: agreed_trump != 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len > 4.5
  CONDITION: agreed_trump != 'D'
  CONDITION: combined_hcp_max <= 27.5

RULE BEN21GF_later_uncont_high_P55:
  PRIORITY: 60
  CALL: 6C
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: agreed_trump != 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: auction_altitude > 4.5
  CONDITION: conv_state > 4.5
  CONDITION: conv_state <= 7.5
  CONDITION: agreed_trump_len > 4.5
  CONDITION: agreed_trump != 'D'
  CONDITION: combined_hcp_max > 27.5

RULE BEN21GF_later_uncont_high_P56:
  PRIORITY: 60
  CALL: 4D
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_strain == 'C'
  CONDITION: agreed_trump == 'S'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state > 7.5

RULE BEN21GF_later_uncont_high_P57:
  PRIORITY: 60
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: c_has_ace <= 0.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: agreed_trump != 'S'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state > 7.5

RULE BEN21GF_later_uncont_high_P58:
  PRIORITY: 60
  CALL: 6D
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: c_has_ace > 0.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: agreed_trump != 'S'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state > 7.5

RULE BEN21GF_later_uncont_high_P59:
  PRIORITY: 60
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_strain != 'C'
  CONDITION: agreed_trump == 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state > 7.5

RULE BEN21GF_later_uncont_high_P60:
  PRIORITY: 60
  CALL: PASS
  CONDITION: opponents_bid == False
  CONDITION: c_is_best_minor > 0.5
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: last_bid_strain != 'C'
  CONDITION: agreed_trump == 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state > 7.5

RULE BEN21GF_later_uncont_high_P61:
  PRIORITY: 60
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: d_has_queen <= 0.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: combined_hcp_max <= 34.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: agreed_trump != 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state > 7.5

RULE BEN21GF_later_uncont_high_P62:
  PRIORITY: 60
  CALL: 4H
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: d_has_queen > 0.5
  CONDITION: my_last_call != 'NONE'
  CONDITION: combined_hcp_max <= 34.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: agreed_trump != 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state > 7.5

RULE BEN21GF_later_uncont_high_P63:
  PRIORITY: 60
  CALL: 4S
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: combined_hcp_max > 34.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: diamond_len <= 3.5
  CONDITION: agreed_trump != 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state > 7.5

RULE BEN21GF_later_uncont_high_P64:
  PRIORITY: 60
  CALL: 4NT
  CONDITION: opponents_bid == False
  CONDITION: is_opening == False
  CONDITION: my_last_call != 'NONE'
  CONDITION: combined_hcp_max > 34.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: diamond_len > 3.5
  CONDITION: agreed_trump != 'H'
  CONDITION: last_bid_level >= 4
  CONDITION: conv_state > 7.5

RULE BEN21GF_later_cont_low_P0:
  PRIORITY: 50
  CALL: 2H
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'X'
  CONDITION: rule20_total <= 15.5
  CONDITION: opening_bid == '1S'

RULE BEN21GF_later_cont_low_P1:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'X'
  CONDITION: rule20_total <= 15.5
  CONDITION: opening_bid != '1S'

RULE BEN21GF_later_cont_low_P2:
  PRIORITY: 50
  CALL: 1H
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: diamond_len <= 3.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'X'
  CONDITION: rule20_total > 15.5

RULE BEN21GF_later_cont_low_P3:
  PRIORITY: 50
  CALL: 1NT
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: diamond_len > 3.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'X'
  CONDITION: rule20_total > 15.5

RULE BEN21GF_later_cont_low_P4:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: passes_since_last_bid <= 0.5
  CONDITION: c_has_ten <= 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'X'

RULE BEN21GF_later_cont_low_P5:
  PRIORITY: 50
  CALL: 3C
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: passes_since_last_bid <= 0.5
  CONDITION: c_has_ten > 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'X'

RULE BEN21GF_later_cont_low_P6:
  PRIORITY: 50
  CALL: 2NT
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: passes_since_last_bid > 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'X'
  CONDITION: opp_bid_diamonds <= 0.5

RULE BEN21GF_later_cont_low_P7:
  PRIORITY: 50
  CALL: 2H
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: passes_since_last_bid > 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'X'
  CONDITION: opp_bid_diamonds > 0.5

RULE BEN21GF_later_cont_low_P8:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'X'
  CONDITION: opp_last_call == '1C'
  CONDITION: diamond_len <= 4.5

RULE BEN21GF_later_cont_low_P9:
  PRIORITY: 50
  CALL: 1D
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'X'
  CONDITION: opp_last_call == '1C'
  CONDITION: diamond_len > 4.5

RULE BEN21GF_later_cont_low_P10:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 5.5
  CONDITION: total_points <= 11.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'X'
  CONDITION: opp_last_call != '1C'

RULE BEN21GF_later_cont_low_P11:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 5.5
  CONDITION: total_points > 11.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'X'
  CONDITION: opp_last_call != '1C'

RULE BEN21GF_later_cont_low_P12:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: competition_level <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'X'
  CONDITION: combined_hcp_min <= 8.5

RULE BEN21GF_later_cont_low_P13:
  PRIORITY: 50
  CALL: 1H
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: competition_level <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'X'
  CONDITION: combined_hcp_min > 8.5

RULE BEN21GF_later_cont_low_P14:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: competition_level > 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'X'
  CONDITION: opp_last_call == '1D'

RULE BEN21GF_later_cont_low_P15:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 5.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: competition_level > 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'X'
  CONDITION: opp_last_call != '1D'

RULE BEN21GF_later_cont_low_P16:
  PRIORITY: 50
  CALL: 3D
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: longest_suit_len <= 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_first_call == 'X'

RULE BEN21GF_later_cont_low_P17:
  PRIORITY: 50
  CALL: PASS
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: longest_suit_len <= 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_first_call != 'X'

RULE BEN21GF_later_cont_low_P18:
  PRIORITY: 50
  CALL: PASS
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: longest_suit_len <= 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5

RULE BEN21GF_later_cont_low_P19:
  PRIORITY: 50
  CALL: PASS
  CONDITION: h_is_longest <= 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: longest_suit_len <= 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: auction_altitude > 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5

RULE BEN21GF_later_cont_low_P20:
  PRIORITY: 50
  CALL: PASS
  CONDITION: h_is_longest > 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: longest_suit_len <= 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: opening_bid == '1S'

RULE BEN21GF_later_cont_low_P21:
  PRIORITY: 50
  CALL: 2H
  CONDITION: h_is_longest > 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: longest_suit_len <= 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: opening_bid != '1S'

RULE BEN21GF_later_cont_low_P22:
  PRIORITY: 50
  CALL: PASS
  CONDITION: h_is_longest > 0.5
  CONDITION: longest_suit_len > 5.5
  CONDITION: longest_suit_len <= 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5

RULE BEN21GF_later_cont_low_P23:
  PRIORITY: 50
  CALL: 3D
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: longest_suit_len > 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5

RULE BEN21GF_later_cont_low_P24:
  PRIORITY: 50
  CALL: PASS
  CONDITION: c_is_best_minor <= 0.5
  CONDITION: longest_suit_len > 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5

RULE BEN21GF_later_cont_low_P25:
  PRIORITY: 50
  CALL: 2C
  CONDITION: c_is_best_minor > 0.5
  CONDITION: longest_suit_len > 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: last_bid_strain == 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5

RULE BEN21GF_later_cont_low_P26:
  PRIORITY: 50
  CALL: 3C
  CONDITION: c_is_best_minor > 0.5
  CONDITION: longest_suit_len > 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5

RULE BEN21GF_later_cont_low_P27:
  PRIORITY: 50
  CALL: 2H
  CONDITION: c_has_queen <= 0.5
  CONDITION: longest_suit_len > 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: auction_len <= 1.5

RULE BEN21GF_later_cont_low_P28:
  PRIORITY: 50
  CALL: 3H
  CONDITION: c_has_queen <= 0.5
  CONDITION: longest_suit_len > 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: auction_len > 1.5

RULE BEN21GF_later_cont_low_P29:
  PRIORITY: 50
  CALL: 4H
  CONDITION: c_has_queen > 0.5
  CONDITION: longest_suit_len > 6.5
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5

RULE BEN21GF_later_cont_low_P30:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: passes_since_last_bid <= 0.5
  CONDITION: major_hcp <= 6.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len <= 5.5
  CONDITION: combined_hcp_min <= 7.5

RULE BEN21GF_later_cont_low_P31:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: passes_since_last_bid <= 0.5
  CONDITION: major_hcp > 6.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len <= 5.5
  CONDITION: combined_hcp_min <= 7.5

RULE BEN21GF_later_cont_low_P32:
  PRIORITY: 50
  CALL: 1S
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: passes_since_last_bid > 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len <= 5.5
  CONDITION: combined_hcp_min <= 7.5

RULE BEN21GF_later_cont_low_P33:
  PRIORITY: 50
  CALL: PASS
  CONDITION: total_points <= 11.5
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain == 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len <= 5.5
  CONDITION: combined_hcp_min > 7.5

RULE BEN21GF_later_cont_low_P34:
  PRIORITY: 50
  CALL: 2S
  CONDITION: total_points > 11.5
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain == 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len <= 5.5
  CONDITION: combined_hcp_min > 7.5

RULE BEN21GF_later_cont_low_P35:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len <= 5.5
  CONDITION: combined_hcp_min > 7.5
  CONDITION: last_bid_strain == 'S'

RULE BEN21GF_later_cont_low_P36:
  PRIORITY: 50
  CALL: 1S
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len <= 5.5
  CONDITION: combined_hcp_min > 7.5
  CONDITION: last_bid_strain != 'S'

RULE BEN21GF_later_cont_low_P37:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 6.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: d_has_king <= 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len > 5.5
  CONDITION: major_hcp <= 2.5

RULE BEN21GF_later_cont_low_P38:
  PRIORITY: 50
  CALL: 2H
  CONDITION: longest_suit_len <= 6.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: d_has_king > 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len > 5.5
  CONDITION: major_hcp <= 2.5

RULE BEN21GF_later_cont_low_P39:
  PRIORITY: 50
  CALL: PASS
  CONDITION: longest_suit_len <= 6.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len > 5.5
  CONDITION: major_hcp > 2.5
  CONDITION: d_is_best_minor <= 0.5

RULE BEN21GF_later_cont_low_P40:
  PRIORITY: 50
  CALL: 2S
  CONDITION: longest_suit_len <= 6.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len > 5.5
  CONDITION: major_hcp > 2.5
  CONDITION: d_is_best_minor > 0.5

RULE BEN21GF_later_cont_low_P41:
  PRIORITY: 50
  CALL: 3S
  CONDITION: longest_suit_len > 6.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len > 5.5
  CONDITION: competition_level <= 2.5
  CONDITION: controls <= 4.5

RULE BEN21GF_later_cont_low_P42:
  PRIORITY: 50
  CALL: 1S
  CONDITION: longest_suit_len > 6.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len > 5.5
  CONDITION: competition_level <= 2.5
  CONDITION: controls > 4.5

RULE BEN21GF_later_cont_low_P43:
  PRIORITY: 50
  CALL: 2S
  CONDITION: longest_suit_len > 6.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: spade_len > 5.5
  CONDITION: competition_level > 2.5

RULE BEN21GF_later_cont_low_P44:
  PRIORITY: 50
  CALL: 2S
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: competition_level <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'PASS'
  CONDITION: all_opp_suits_stopped <= 0.5

RULE BEN21GF_later_cont_low_P45:
  PRIORITY: 50
  CALL: X
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: competition_level <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'PASS'
  CONDITION: all_opp_suits_stopped > 0.5
  CONDITION: heart_len <= 1.5

RULE BEN21GF_later_cont_low_P46:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: competition_level <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'PASS'
  CONDITION: all_opp_suits_stopped > 0.5
  CONDITION: heart_len > 1.5

RULE BEN21GF_later_cont_low_P47:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: competition_level > 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call == 'PASS'

RULE BEN21GF_later_cont_low_P48:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_seat == 'N'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'PASS'

RULE BEN21GF_later_cont_low_P49:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: c_has_king <= 0.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_seat != 'N'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: last_bid_strain == 'S'
  CONDITION: partner_last_call != 'PASS'

RULE BEN21GF_later_cont_low_P50:
  PRIORITY: 50
  CALL: 2S
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: c_has_king <= 0.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_seat != 'N'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: last_bid_strain != 'S'
  CONDITION: partner_last_call != 'PASS'

RULE BEN21GF_later_cont_low_P51:
  PRIORITY: 50
  CALL: 2D
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: c_has_king > 0.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_seat != 'N'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min <= 11.5
  CONDITION: partner_last_call != 'PASS'

RULE BEN21GF_later_cont_low_P52:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: combined_fit_len_est <= 8.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp <= 6.5
  CONDITION: total_points <= 6.5
  CONDITION: opp_last_call == '1S'

RULE BEN21GF_later_cont_low_P53:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: combined_fit_len_est <= 8.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp <= 6.5
  CONDITION: total_points <= 6.5
  CONDITION: opp_last_call != '1S'

RULE BEN21GF_later_cont_low_P54:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len <= 4.5
  CONDITION: club_len <= 5.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: combined_fit_len_est <= 8.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp <= 6.5
  CONDITION: total_points > 6.5

RULE BEN21GF_later_cont_low_P55:
  PRIORITY: 50
  CALL: 2S
  CONDITION: spade_len <= 4.5
  CONDITION: club_len > 5.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: combined_fit_len_est <= 8.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp <= 6.5
  CONDITION: total_points > 6.5

RULE BEN21GF_later_cont_low_P56:
  PRIORITY: 50
  CALL: 3H
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: controls <= 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: combined_fit_len_est > 8.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp <= 6.5
  CONDITION: partner_first_call == '1H'

RULE BEN21GF_later_cont_low_P57:
  PRIORITY: 50
  CALL: 4H
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: controls > 0.5
  CONDITION: auction_altitude <= 1.5
  CONDITION: combined_fit_len_est > 8.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp <= 6.5
  CONDITION: partner_first_call == '1H'

RULE BEN21GF_later_cont_low_P58:
  PRIORITY: 50
  CALL: 3S
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: combined_fit_len_est > 8.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp <= 6.5
  CONDITION: partner_first_call != '1H'
  CONDITION: is_vulnerable <= 0.5

RULE BEN21GF_later_cont_low_P59:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: combined_fit_len_est > 8.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp <= 6.5
  CONDITION: partner_first_call != '1H'
  CONDITION: is_vulnerable > 0.5

RULE BEN21GF_later_cont_low_P60:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: diamond_len <= 5.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp > 6.5
  CONDITION: effective_trump_len <= 2.5

RULE BEN21GF_later_cont_low_P61:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: diamond_len <= 5.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp > 6.5
  CONDITION: effective_trump_len > 2.5

RULE BEN21GF_later_cont_low_P62:
  PRIORITY: 50
  CALL: 1D
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: diamond_len > 5.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp > 6.5

RULE BEN21GF_later_cont_low_P63:
  PRIORITY: 50
  CALL: 2D
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: diamond_len > 5.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp > 6.5

RULE BEN21GF_later_cont_low_P64:
  PRIORITY: 50
  CALL: 2H
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain == 'S'
  CONDITION: competition_level <= 2.5
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp > 6.5

RULE BEN21GF_later_cont_low_P65:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain == 'S'
  CONDITION: competition_level > 2.5
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp > 6.5

RULE BEN21GF_later_cont_low_P66:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain == 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain != 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp > 6.5

RULE BEN21GF_later_cont_low_P67:
  PRIORITY: 50
  CALL: 1H
  CONDITION: spade_len <= 4.5
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain != 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: hcp > 6.5

RULE BEN21GF_later_cont_low_P68:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain == 'NT'
  CONDITION: d_has_jack <= 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: major_hcp <= 11.5
  CONDITION: competition_level <= 3.5

RULE BEN21GF_later_cont_low_P69:
  PRIORITY: 50
  CALL: 2D
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain == 'NT'
  CONDITION: d_has_jack > 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: major_hcp <= 11.5
  CONDITION: competition_level <= 3.5

RULE BEN21GF_later_cont_low_P70:
  PRIORITY: 50
  CALL: 2H
  CONDITION: ace_count <= 0.5
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain == 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: major_hcp <= 11.5
  CONDITION: competition_level > 3.5

RULE BEN21GF_later_cont_low_P71:
  PRIORITY: 50
  CALL: 2S
  CONDITION: ace_count > 0.5
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain == 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: major_hcp <= 11.5
  CONDITION: competition_level > 3.5

RULE BEN21GF_later_cont_low_P72:
  PRIORITY: 50
  CALL: X
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain == 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: major_hcp > 11.5

RULE BEN21GF_later_cont_low_P73:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: h_has_jack <= 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain == 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: support_in_partner_suit <= 2.5

RULE BEN21GF_later_cont_low_P74:
  PRIORITY: 50
  CALL: 2H
  CONDITION: spade_len > 4.5
  CONDITION: h_has_jack > 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain == 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: support_in_partner_suit <= 2.5

RULE BEN21GF_later_cont_low_P75:
  PRIORITY: 50
  CALL: 4S
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain == 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: support_in_partner_suit > 2.5
  CONDITION: club_hcp <= 0.5

RULE BEN21GF_later_cont_low_P76:
  PRIORITY: 50
  CALL: XX
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain == 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: support_in_partner_suit > 2.5
  CONDITION: club_hcp > 0.5

RULE BEN21GF_later_cont_low_P77:
  PRIORITY: 50
  CALL: PASS
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: effective_trump == 'H'
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain != 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: is_michaels_shape <= 0.5

RULE BEN21GF_later_cont_low_P78:
  PRIORITY: 50
  CALL: 1S
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: effective_trump != 'H'
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain != 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: is_michaels_shape <= 0.5

RULE BEN21GF_later_cont_low_P79:
  PRIORITY: 50
  CALL: 2D
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain == 'D'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain != 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: is_michaels_shape > 0.5

RULE BEN21GF_later_cont_low_P80:
  PRIORITY: 50
  CALL: 2H
  CONDITION: spade_len > 4.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude <= 1.5
  CONDITION: last_bid_strain != 'D'
  CONDITION: last_bid_strain != 'NT'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: last_bid_strain != 'S'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: is_michaels_shape > 0.5

RULE BEN21GF_later_cont_low_P81:
  PRIORITY: 50
  CALL: 2S
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: partner_last_call == 'X'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: combined_hcp_min <= 30.5
  CONDITION: hcp <= 8.5

RULE BEN21GF_later_cont_low_P82:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: partner_last_call != 'X'
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: combined_hcp_min <= 30.5
  CONDITION: hcp <= 8.5

RULE BEN21GF_later_cont_low_P83:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: h_is_best_major <= 0.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: combined_hcp_min <= 30.5
  CONDITION: hcp > 8.5

RULE BEN21GF_later_cont_low_P84:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: h_is_best_major > 0.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: combined_hcp_min <= 30.5
  CONDITION: hcp > 8.5

RULE BEN21GF_later_cont_low_P85:
  PRIORITY: 50
  CALL: 2H
  CONDITION: heart_hcp <= 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: combined_hcp_min > 30.5
  CONDITION: short_suit_wasted_hcp <= 0.5

RULE BEN21GF_later_cont_low_P86:
  PRIORITY: 50
  CALL: 2D
  CONDITION: heart_hcp <= 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: combined_hcp_min > 30.5
  CONDITION: short_suit_wasted_hcp > 0.5

RULE BEN21GF_later_cont_low_P87:
  PRIORITY: 50
  CALL: 2D
  CONDITION: heart_hcp > 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: combined_hcp_min > 30.5
  CONDITION: opp_bid_spades <= 0.5

RULE BEN21GF_later_cont_low_P88:
  PRIORITY: 50
  CALL: PASS
  CONDITION: heart_hcp > 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: combined_hcp_min > 30.5
  CONDITION: opp_bid_spades > 0.5

RULE BEN21GF_later_cont_low_P89:
  PRIORITY: 50
  CALL: 2S
  CONDITION: c_has_queen <= 0.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: effective_trump == 'S'
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: major_hcp <= 7.5

RULE BEN21GF_later_cont_low_P90:
  PRIORITY: 50
  CALL: PASS
  CONDITION: c_has_queen > 0.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: effective_trump == 'S'
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: major_hcp <= 7.5

RULE BEN21GF_later_cont_low_P91:
  PRIORITY: 50
  CALL: 3C
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: effective_trump == 'S'
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: major_hcp > 7.5
  CONDITION: opp_fit_shown <= 0.5

RULE BEN21GF_later_cont_low_P92:
  PRIORITY: 50
  CALL: 2S
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: effective_trump == 'S'
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: major_hcp > 7.5
  CONDITION: opp_fit_shown > 0.5

RULE BEN21GF_later_cont_low_P93:
  PRIORITY: 50
  CALL: 3C
  CONDITION: heart_len <= 3.5
  CONDITION: doubleton_count <= 0.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: effective_trump != 'S'
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5

RULE BEN21GF_later_cont_low_P94:
  PRIORITY: 50
  CALL: 2D
  CONDITION: heart_len <= 3.5
  CONDITION: doubleton_count > 0.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: effective_trump != 'S'
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5

RULE BEN21GF_later_cont_low_P95:
  PRIORITY: 50
  CALL: 2H
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: effective_trump != 'S'
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: d_has_jack <= 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5

RULE BEN21GF_later_cont_low_P96:
  PRIORITY: 50
  CALL: 3H
  CONDITION: heart_len > 3.5
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: effective_trump != 'S'
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: d_has_jack > 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5

RULE BEN21GF_later_cont_low_P97:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: opp_bid_diamonds <= 0.5
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_count <= 1.5
  CONDITION: opp_suit_stoppers <= 0.75

RULE BEN21GF_later_cont_low_P98:
  PRIORITY: 50
  CALL: 2H
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: opp_bid_diamonds <= 0.5
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_count <= 1.5
  CONDITION: opp_suit_stoppers > 0.75

RULE BEN21GF_later_cont_low_P99:
  PRIORITY: 50
  CALL: 2H
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_seat == 'N'
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: opp_bid_diamonds > 0.5
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_count <= 1.5

RULE BEN21GF_later_cont_low_P100:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_seat != 'N'
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: opp_bid_diamonds > 0.5
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_count <= 1.5

RULE BEN21GF_later_cont_low_P101:
  PRIORITY: 50
  CALL: 2S
  CONDITION: ace_count <= 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_count > 1.5
  CONDITION: hcp <= 1.5

RULE BEN21GF_later_cont_low_P102:
  PRIORITY: 50
  CALL: PASS
  CONDITION: ace_count <= 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_count > 1.5
  CONDITION: hcp > 1.5

RULE BEN21GF_later_cont_low_P103:
  PRIORITY: 50
  CALL: PASS
  CONDITION: ace_count > 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: diamond_len <= 4.5
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_count > 1.5

RULE BEN21GF_later_cont_low_P104:
  PRIORITY: 50
  CALL: PASS
  CONDITION: ace_count > 0.5
  CONDITION: is_opening == False
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain == 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: diamond_len > 4.5
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_count > 1.5

RULE BEN21GF_later_cont_low_P105:
  PRIORITY: 50
  CALL: PASS
  CONDITION: h_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: club_len <= 4.5
  CONDITION: losing_trick_count <= 6.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5

RULE BEN21GF_later_cont_low_P106:
  PRIORITY: 50
  CALL: PASS
  CONDITION: h_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: club_len <= 4.5
  CONDITION: losing_trick_count <= 6.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5

RULE BEN21GF_later_cont_low_P107:
  PRIORITY: 50
  CALL: 3C
  CONDITION: is_opening == False
  CONDITION: club_len > 4.5
  CONDITION: losing_trick_count <= 6.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: is_power_double_hand <= 0.5

RULE BEN21GF_later_cont_low_P108:
  PRIORITY: 50
  CALL: 4C
  CONDITION: is_opening == False
  CONDITION: club_len > 4.5
  CONDITION: losing_trick_count <= 6.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: is_power_double_hand > 0.5

RULE BEN21GF_later_cont_low_P109:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_hearts <= 0.5
  CONDITION: opp_contract_level <= 1.5

RULE BEN21GF_later_cont_low_P110:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_hearts <= 0.5
  CONDITION: opp_contract_level > 1.5

RULE BEN21GF_later_cont_low_P111:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: last_bid_strain == 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_hearts > 0.5

RULE BEN21GF_later_cont_low_P112:
  PRIORITY: 50
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: auction_altitude > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: last_bid_strain != 'D'
  CONDITION: last_bid_strain != 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level <= 2
  CONDITION: seq_combined_hcp_min > 11.5
  CONDITION: opp_bid_hearts > 0.5

RULE BEN21GF_later_cont_high_P0:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call == 'PASS'
  CONDITION: minor_hcp <= 11.5
  CONDITION: long_suit_hcp <= 4.5

RULE BEN21GF_later_cont_high_P1:
  PRIORITY: 60
  CALL: X
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: competition_level <= 3.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call == 'PASS'
  CONDITION: minor_hcp <= 11.5
  CONDITION: long_suit_hcp > 4.5
  CONDITION: opp_last_call == '4D'

RULE BEN21GF_later_cont_high_P2:
  PRIORITY: 60
  CALL: X
  CONDITION: is_opening == False
  CONDITION: opening_bid == '2S'
  CONDITION: opponents_bid == True
  CONDITION: competition_level <= 3.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call == 'PASS'
  CONDITION: minor_hcp <= 11.5
  CONDITION: long_suit_hcp > 4.5
  CONDITION: opp_last_call != '4D'

RULE BEN21GF_later_cont_high_P3:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: opening_bid != '2S'
  CONDITION: opponents_bid == True
  CONDITION: competition_level <= 3.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call == 'PASS'
  CONDITION: minor_hcp <= 11.5
  CONDITION: long_suit_hcp > 4.5
  CONDITION: opp_last_call != '4D'

RULE BEN21GF_later_cont_high_P4:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: competition_level > 3.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call == 'PASS'
  CONDITION: minor_hcp <= 11.5
  CONDITION: long_suit_hcp > 4.5

RULE BEN21GF_later_cont_high_P5:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call == 'PASS'
  CONDITION: minor_hcp > 11.5

RULE BEN21GF_later_cont_high_P6:
  PRIORITY: 60
  CALL: X
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min <= 16.5
  CONDITION: is_balancing <= 0.5
  CONDITION: my_last_call == '1C'

RULE BEN21GF_later_cont_high_P7:
  PRIORITY: 60
  CALL: PASS
  CONDITION: long_suit_intermediates <= 2.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min <= 16.5
  CONDITION: is_balancing <= 0.5
  CONDITION: my_last_call != '1C'

RULE BEN21GF_later_cont_high_P8:
  PRIORITY: 60
  CALL: PASS
  CONDITION: long_suit_intermediates > 2.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min <= 16.5
  CONDITION: is_balancing <= 0.5
  CONDITION: my_last_call != '1C'

RULE BEN21GF_later_cont_high_P9:
  PRIORITY: 60
  CALL: X
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min <= 16.5
  CONDITION: is_balancing > 0.5
  CONDITION: opening_bid == '3D'

RULE BEN21GF_later_cont_high_P10:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min <= 16.5
  CONDITION: is_balancing > 0.5
  CONDITION: opening_bid != '3D'
  CONDITION: heart_hcp <= 5.5

RULE BEN21GF_later_cont_high_P11:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min <= 16.5
  CONDITION: is_balancing > 0.5
  CONDITION: opening_bid != '3D'
  CONDITION: heart_hcp > 5.5

RULE BEN21GF_later_cont_high_P12:
  PRIORITY: 60
  CALL: 4C
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min > 16.5
  CONDITION: my_last_call == '1D'

RULE BEN21GF_later_cont_high_P13:
  PRIORITY: 60
  CALL: PASS
  CONDITION: spade_len <= 3.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min > 16.5
  CONDITION: my_last_call != '1D'

RULE BEN21GF_later_cont_high_P14:
  PRIORITY: 60
  CALL: 3S
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: c_has_king <= 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min > 16.5
  CONDITION: my_last_call == '2S'

RULE BEN21GF_later_cont_high_P15:
  PRIORITY: 60
  CALL: PASS
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: c_has_king > 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min > 16.5
  CONDITION: my_last_call == '2S'

RULE BEN21GF_later_cont_high_P16:
  PRIORITY: 60
  CALL: 3S
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min > 16.5
  CONDITION: my_last_call != '2S'
  CONDITION: opp_last_call == '3C'

RULE BEN21GF_later_cont_high_P17:
  PRIORITY: 60
  CALL: PASS
  CONDITION: spade_len > 3.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points <= 14.5
  CONDITION: combined_hcp_min > 16.5
  CONDITION: my_last_call != '2S'
  CONDITION: opp_last_call != '3C'

RULE BEN21GF_later_cont_high_P18:
  PRIORITY: 60
  CALL: 4D
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: competition_level <= 2.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points > 14.5
  CONDITION: opening_bid == '3S'

RULE BEN21GF_later_cont_high_P19:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: competition_level <= 2.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points > 14.5
  CONDITION: opening_bid != '3S'
  CONDITION: opening_bid == '1D'

RULE BEN21GF_later_cont_high_P20:
  PRIORITY: 60
  CALL: X
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: competition_level <= 2.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points > 14.5
  CONDITION: opening_bid != '3S'
  CONDITION: opening_bid != '1D'

RULE BEN21GF_later_cont_high_P21:
  PRIORITY: 60
  CALL: PASS
  CONDITION: heart_len <= 3.5
  CONDITION: club_len <= 6.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: competition_level > 2.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points > 14.5
  CONDITION: my_side_bid_count <= 1.5

RULE BEN21GF_later_cont_high_P22:
  PRIORITY: 60
  CALL: PASS
  CONDITION: heart_len > 3.5
  CONDITION: club_len <= 6.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: competition_level > 2.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points > 14.5
  CONDITION: my_side_bid_count <= 1.5

RULE BEN21GF_later_cont_high_P23:
  PRIORITY: 60
  CALL: PASS
  CONDITION: club_len <= 6.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: competition_level > 2.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points > 14.5
  CONDITION: my_side_bid_count > 1.5
  CONDITION: last_bid_seat == 'E'

RULE BEN21GF_later_cont_high_P24:
  PRIORITY: 60
  CALL: PASS
  CONDITION: club_len <= 6.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: competition_level > 2.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points > 14.5
  CONDITION: my_side_bid_count > 1.5
  CONDITION: last_bid_seat != 'E'

RULE BEN21GF_later_cont_high_P25:
  PRIORITY: 60
  CALL: PASS
  CONDITION: club_len > 6.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: opp_bid_diamonds <= 0.5
  CONDITION: competition_level > 2.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points > 14.5

RULE BEN21GF_later_cont_high_P26:
  PRIORITY: 60
  CALL: 4C
  CONDITION: club_len > 6.5
  CONDITION: is_opening == False
  CONDITION: opponents_bid == True
  CONDITION: opp_bid_diamonds > 0.5
  CONDITION: competition_level > 2.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call == 'PASS'
  CONDITION: my_last_call != 'PASS'
  CONDITION: total_points > 14.5

RULE BEN21GF_later_cont_high_P27:
  PRIORITY: 60
  CALL: 4H
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call == '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: combined_hcp_max <= 20.5

RULE BEN21GF_later_cont_high_P28:
  PRIORITY: 60
  CALL: 3S
  CONDITION: my_seat == 'S'
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call == '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: combined_hcp_max > 20.5
  CONDITION: jack_count <= 0.5

RULE BEN21GF_later_cont_high_P29:
  PRIORITY: 60
  CALL: 4S
  CONDITION: my_seat == 'S'
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call == '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: combined_hcp_max > 20.5
  CONDITION: jack_count > 0.5

RULE BEN21GF_later_cont_high_P30:
  PRIORITY: 60
  CALL: 3S
  CONDITION: my_seat != 'S'
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: club_hcp <= 0.5
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call == '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: combined_hcp_max > 20.5

RULE BEN21GF_later_cont_high_P31:
  PRIORITY: 60
  CALL: PASS
  CONDITION: my_seat != 'S'
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: club_hcp > 0.5
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call == '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: combined_hcp_max > 20.5

RULE BEN21GF_later_cont_high_P32:
  PRIORITY: 60
  CALL: PASS
  CONDITION: h_has_ace <= 0.5
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call != '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: conv_state <= 11.0
  CONDITION: combined_hcp_max <= 25.5

RULE BEN21GF_later_cont_high_P33:
  PRIORITY: 60
  CALL: PASS
  CONDITION: h_has_ace > 0.5
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call != '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: conv_state <= 11.0
  CONDITION: combined_hcp_max <= 25.5

RULE BEN21GF_later_cont_high_P34:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call != '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: conv_state <= 11.0
  CONDITION: combined_hcp_max > 25.5
  CONDITION: heart_hcp <= 0.5

RULE BEN21GF_later_cont_high_P35:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call != '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: conv_state <= 11.0
  CONDITION: combined_hcp_max > 25.5
  CONDITION: heart_hcp > 0.5

RULE BEN21GF_later_cont_high_P36:
  PRIORITY: 60
  CALL: 4H
  CONDITION: d_is_longest <= 0.5
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call != '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: conv_state > 11.0
  CONDITION: passes_since_last_bid <= 2.0

RULE BEN21GF_later_cont_high_P37:
  PRIORITY: 60
  CALL: PASS
  CONDITION: d_is_longest > 0.5
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call != '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: conv_state > 11.0
  CONDITION: passes_since_last_bid <= 2.0

RULE BEN21GF_later_cont_high_P38:
  PRIORITY: 60
  CALL: 3S
  CONDITION: is_opening == False
  CONDITION: total_points <= 10.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: my_last_call != '2S'
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: conv_state > 11.0
  CONDITION: passes_since_last_bid > 2.0

RULE BEN21GF_later_cont_high_P39:
  PRIORITY: 60
  CALL: 4S
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: partner_last_bid_strain == 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: minor_hcp <= 8.5
  CONDITION: my_first_call == '1S'

RULE BEN21GF_later_cont_high_P40:
  PRIORITY: 60
  CALL: PASS
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: partner_last_bid_strain == 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: minor_hcp <= 8.5
  CONDITION: my_first_call != '1S'

RULE BEN21GF_later_cont_high_P41:
  PRIORITY: 60
  CALL: 3H
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: last_bid_strain == 'D'
  CONDITION: partner_last_bid_strain == 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: minor_hcp > 8.5

RULE BEN21GF_later_cont_high_P42:
  PRIORITY: 60
  CALL: 4H
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: last_bid_strain != 'D'
  CONDITION: partner_last_bid_strain == 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: minor_hcp > 8.5

RULE BEN21GF_later_cont_high_P43:
  PRIORITY: 60
  CALL: PASS
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: partner_last_bid_strain != 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: opp_contract_level <= 2.5
  CONDITION: opp_suit_stoppers <= 1.5

RULE BEN21GF_later_cont_high_P44:
  PRIORITY: 60
  CALL: PASS
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: partner_last_bid_strain != 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: opp_contract_level <= 2.5
  CONDITION: opp_suit_stoppers > 1.5

RULE BEN21GF_later_cont_high_P45:
  PRIORITY: 60
  CALL: X
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: partner_last_bid_strain != 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: opp_contract_level > 2.5
  CONDITION: auction_len <= 3.5

RULE BEN21GF_later_cont_high_P46:
  PRIORITY: 60
  CALL: PASS
  CONDITION: heart_len <= 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: partner_last_bid_strain != 'H'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: opp_contract_level > 2.5
  CONDITION: auction_len > 3.5

RULE BEN21GF_later_cont_high_P47:
  PRIORITY: 60
  CALL: 3H
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: ace_count <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: auction_len <= 5.5
  CONDITION: king_count <= 1.5

RULE BEN21GF_later_cont_high_P48:
  PRIORITY: 60
  CALL: PASS
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: ace_count <= 1.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: auction_len <= 5.5
  CONDITION: king_count > 1.5

RULE BEN21GF_later_cont_high_P49:
  PRIORITY: 60
  CALL: 3H
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: ace_count > 1.5
  CONDITION: last_bid_strain == 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: auction_len <= 5.5

RULE BEN21GF_later_cont_high_P50:
  PRIORITY: 60
  CALL: 4H
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: ace_count > 1.5
  CONDITION: last_bid_strain != 'C'
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: auction_len <= 5.5

RULE BEN21GF_later_cont_high_P51:
  PRIORITY: 60
  CALL: PASS
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: combined_hcp_max <= 32.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: auction_len > 5.5
  CONDITION: s_has_king <= 0.5

RULE BEN21GF_later_cont_high_P52:
  PRIORITY: 60
  CALL: 3NT
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: combined_hcp_max <= 32.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: auction_len > 5.5
  CONDITION: s_has_king > 0.5

RULE BEN21GF_later_cont_high_P53:
  PRIORITY: 60
  CALL: PASS
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: d_has_ace <= 0.5
  CONDITION: combined_hcp_max > 32.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: auction_len > 5.5

RULE BEN21GF_later_cont_high_P54:
  PRIORITY: 60
  CALL: 4H
  CONDITION: heart_len > 4.5
  CONDITION: is_opening == False
  CONDITION: total_points > 10.5
  CONDITION: d_has_ace > 0.5
  CONDITION: combined_hcp_max > 32.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude <= 3.5
  CONDITION: auction_len > 5.5

RULE BEN21GF_later_cont_high_P55:
  PRIORITY: 60
  CALL: 5C
  CONDITION: is_opening == False
  CONDITION: losing_trick_count <= 6.5
  CONDITION: combined_hcp_min <= 26.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: partner_first_call == '4C'

RULE BEN21GF_later_cont_high_P56:
  PRIORITY: 60
  CALL: X
  CONDITION: is_opening == False
  CONDITION: losing_trick_count <= 6.5
  CONDITION: combined_hcp_min <= 26.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: partner_first_call != '4C'
  CONDITION: s_top3_honors <= 2.5
  CONDITION: my_last_call == '4H'

RULE BEN21GF_later_cont_high_P57:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count <= 6.5
  CONDITION: combined_hcp_min <= 26.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: partner_first_call != '4C'
  CONDITION: s_top3_honors <= 2.5
  CONDITION: my_last_call != '4H'

RULE BEN21GF_later_cont_high_P58:
  PRIORITY: 60
  CALL: 4H
  CONDITION: is_opening == False
  CONDITION: losing_trick_count <= 6.5
  CONDITION: combined_hcp_min <= 26.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: partner_first_call != '4C'
  CONDITION: s_top3_honors > 2.5

RULE BEN21GF_later_cont_high_P59:
  PRIORITY: 60
  CALL: 4NT
  CONDITION: is_opening == False
  CONDITION: losing_trick_count <= 6.5
  CONDITION: agreed_trump == 'NONE'
  CONDITION: combined_hcp_min > 26.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5

RULE BEN21GF_later_cont_high_P60:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count <= 6.5
  CONDITION: agreed_trump != 'NONE'
  CONDITION: combined_hcp_min > 26.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5

RULE BEN21GF_later_cont_high_P61:
  PRIORITY: 60
  CALL: 5H
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: opponents_bid == True
  CONDITION: d_is_best_minor <= 0.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king <= 0.5
  CONDITION: partner_last_call == '3H'

RULE BEN21GF_later_cont_high_P62:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: opponents_bid == True
  CONDITION: d_is_best_minor <= 0.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king <= 0.5
  CONDITION: partner_last_call != '3H'
  CONDITION: opp_is_in_game <= 0.5

RULE BEN21GF_later_cont_high_P63:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: opponents_bid == True
  CONDITION: d_is_best_minor <= 0.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king <= 0.5
  CONDITION: partner_last_call != '3H'
  CONDITION: opp_is_in_game > 0.5

RULE BEN21GF_later_cont_high_P64:
  PRIORITY: 60
  CALL: 5C
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: opponents_bid == True
  CONDITION: d_is_best_minor > 0.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king <= 0.5
  CONDITION: my_last_call == '4D'

RULE BEN21GF_later_cont_high_P65:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: opponents_bid == True
  CONDITION: d_is_best_minor > 0.5
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king <= 0.5
  CONDITION: my_last_call != '4D'

RULE BEN21GF_later_cont_high_P66:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est <= 7.5
  CONDITION: losing_trick_count > 6.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king > 0.5
  CONDITION: opp_first_bid_level <= 2.5
  CONDITION: conv_state <= 12.0

RULE BEN21GF_later_cont_high_P67:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: combined_fit_len_est > 7.5
  CONDITION: losing_trick_count > 6.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king > 0.5
  CONDITION: opp_first_bid_level <= 2.5
  CONDITION: conv_state <= 12.0

RULE BEN21GF_later_cont_high_P68:
  PRIORITY: 60
  CALL: 4H
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king > 0.5
  CONDITION: opp_first_bid_level <= 2.5
  CONDITION: conv_state > 12.0

RULE BEN21GF_later_cont_high_P69:
  PRIORITY: 60
  CALL: 4S
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: d_has_ace <= 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king > 0.5
  CONDITION: opp_first_bid_level > 2.5
  CONDITION: club_len <= 1.5

RULE BEN21GF_later_cont_high_P70:
  PRIORITY: 60
  CALL: PASS
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: d_has_ace <= 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king > 0.5
  CONDITION: opp_first_bid_level > 2.5
  CONDITION: club_len > 1.5

RULE BEN21GF_later_cont_high_P71:
  PRIORITY: 60
  CALL: 4S
  CONDITION: is_opening == False
  CONDITION: losing_trick_count > 6.5
  CONDITION: d_has_ace > 0.5
  CONDITION: opponents_bid == True
  CONDITION: last_bid_level >= 3
  CONDITION: partner_first_call != 'PASS'
  CONDITION: auction_altitude > 3.5
  CONDITION: h_has_king > 0.5
  CONDITION: opp_first_bid_level > 2.5
