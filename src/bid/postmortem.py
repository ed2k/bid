"""Automated Bid & Card-Play Postmortem Engine.

Evaluates single-room and two-table duplicate boards end-to-end:
- Bidding postmortem: Par comparison, DD table strain comparison,
  ``MISSED_GAME`` / ``MISSED_SLAM`` / ``OVERBID`` / ``WRONG_STRAIN`` / ``GOOD_SACRIFICE``
  tags, plus Brill-syntax explanation vs. actual-hand consistency checks.
- Trick-by-trick play postmortem: steps through all 52 plies with exact libdds
  ``SolveBoardPBN`` evaluations to pinpoint every trick-losing card, attribute it
  by role (``OPENING_LEAD``, ``DECL``, ``DUMMY``, ``DEF``), quantify exact IMP cost,
  list DD-optimal alternatives, and optionally cross-check declarer side-suit
  leads against ``SuitCSolver``.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from bid.bid_result import check_auction_consistency
from bid.dds import DDSolver
from bid.models import Card, Rank, Seat, Strain, Suit
from bid.play_hybrid import trick_winner
from bid.scoring import Vulnerability, calculate_contract_score, diff_to_imps, score_to_imp
from bid.seat_api import contract_of, legal_cards
from bid.suitc import SuitCSolver

__all__ = [
    "PlayMistake",
    "RoomPostmortem",
    "BoardPostmortem",
    "MatchPostmortem",
    "analyze_room_play",
    "analyze_duplicate_board",
    "analyze_duplicate_match",
]

_DDS_STRAIN: Dict[Strain, int] = {
    Strain.SPADES: 0,
    Strain.HEARTS: 1,
    Strain.DIAMONDS: 2,
    Strain.CLUBS: 3,
    Strain.NT: 4,
}


def _fmt_card(card: Card) -> str:
    return f"{card.suit}{card.rank}"


def _fmt_contract(con: Optional[Tuple[int, Strain, Seat, int]]) -> str:
    if con is None:
        return "PASS"
    level, strain, _, doubled = con
    dbl = "XX" if doubled == 2 else ("X" if doubled == 1 else "")
    return f"{level}{strain}{dbl}"


def _is_game_contract(level: int, strain: Strain) -> bool:
    if strain == Strain.NT:
        return level >= 3
    if strain in (Strain.HEARTS, Strain.SPADES):
        return level >= 4
    return level >= 5


def _best_makeable_score(dd_tricks: int, strain: Strain, is_vul: bool) -> Tuple[int, bool]:
    """Highest positive score declarer can claim in ``strain`` given ``dd_tricks``."""
    if dd_tricks < 7:
        return 0, False
    best_lvl = min(7, dd_tricks - 6)
    # Check grand slam (7), small slam (6), game (3/4/5), or highest partscore.
    candidates = [best_lvl]
    game_lvl = 3 if strain == Strain.NT else (4 if strain in (Strain.HEARTS, Strain.SPADES) else 5)
    if best_lvl >= game_lvl:
        candidates.append(game_lvl)
    if best_lvl >= 6:
        candidates.append(6)
    best_sc = 0
    best_is_game = False
    for lvl in candidates:
        sc = calculate_contract_score(
            level=lvl,
            strain=strain,
            doubled=0,
            is_vulnerable=is_vul,
            tricks_taken=dd_tricks,
        )
        if sc > best_sc:
            best_sc = sc
            best_is_game = _is_game_contract(lvl, strain)
    return best_sc, best_is_game


def _suit_holding_str(cards: Sequence[Card], suit: Suit) -> str:
    ranks = sorted((c.rank.value for c in cards if c.suit == suit), reverse=True)
    if not ranks:
        return "."
    return "".join(str(Rank(r)) for r in ranks)


def _suitc_declarer_lead_note(
    deal: Any,
    hands_rem: Dict[Seat, List[Card]],
    declarer: Seat,
    seat: Seat,
    played_card: Card,
) -> Optional[str]:
    """Cross-check a declarer/dummy side-suit lead against single-dummy SuitC."""
    if not SuitCSolver.is_available():
        return None
    suit = played_card.suit
    dummy = declarer.partner
    # Align SuitC North = dummy, South = declarer so leader is 'n' or 's'.
    n_cards = _suit_holding_str(hands_rem[dummy], suit)
    s_cards = _suit_holding_str(hands_rem[declarer], suit)
    ew_cards = SuitCSolver.complement_cards(n_cards, s_cards)
    if (n_cards == "." and s_cards == ".") or ew_cards == ".":
        return None
    leader_ch = "s" if seat == declarer else "n"
    try:
        opt_ranks, exp_trk = SuitCSolver.optimal_lead_ranks(
            n_cards, s_cards, ew_cards, leader=leader_ch
        )
    except Exception:
        return None
    if not opt_ranks:
        return None
    played_rank = str(played_card.rank)
    if played_rank not in opt_ranks:
        return f"SuitC opt lead from {seat.name[0]} in {suit}: {'/'.join(opt_ranks)} (exp {exp_trk:.2f})"
    return None


@dataclass
class PlayMistake:
    ply: int
    trick_num: int
    pos_in_trick: int
    seat: str
    role: str
    side: str
    card_played: str
    dd_before: int
    dd_after: int
    trick_loss: int
    imp_cost: int
    optimal_cards: List[str]
    trick_so_far: List[str]
    category: str
    suitc_note: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RoomPostmortem:
    room_name: str
    contract_str: str
    declarer: Optional[str]
    calls: List[str]
    par_score: int
    par_contract: str
    realized_tricks: int
    dd_tricks: int
    ns_score: int
    dd_ns_score: int
    mistakes: List[PlayMistake] = field(default_factory=list)
    ns_consistency: Optional[Dict[str, Any]] = None
    ew_consistency: Optional[Dict[str, Any]] = None
    bidding_tags: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "room_name": self.room_name,
            "contract_str": self.contract_str,
            "declarer": self.declarer,
            "calls": list(self.calls),
            "par_score": int(self.par_score),
            "par_contract": self.par_contract,
            "realized_tricks": int(self.realized_tricks),
            "dd_tricks": int(self.dd_tricks),
            "ns_score": int(self.ns_score),
            "dd_ns_score": int(self.dd_ns_score),
            "mistakes": [m.to_dict() for m in self.mistakes],
            "ns_consistency": self.ns_consistency,
            "ew_consistency": self.ew_consistency,
            "bidding_tags": list(self.bidding_tags),
        }


@dataclass
class BoardPostmortem:
    board_num: int
    dealer: str
    vuln: int
    par_score: int
    par_contract: str
    open_room: RoomPostmortem
    closed_room: RoomPostmortem
    total_imp: int
    dd_bid_imp: int
    play_imp: int
    cand_opening_lead_imp_loss: int
    cand_decl_imp_loss: int
    cand_def_imp_loss: int
    root_causes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "board_num": int(self.board_num),
            "dealer": self.dealer,
            "vuln": int(self.vuln),
            "par_score": int(self.par_score),
            "par_contract": self.par_contract,
            "open_room": self.open_room.to_dict(),
            "closed_room": self.closed_room.to_dict(),
            "total_imp": int(self.total_imp),
            "dd_bid_imp": int(self.dd_bid_imp),
            "play_imp": int(self.play_imp),
            "cand_opening_lead_imp_loss": int(self.cand_opening_lead_imp_loss),
            "cand_decl_imp_loss": int(self.cand_decl_imp_loss),
            "cand_def_imp_loss": int(self.cand_def_imp_loss),
            "root_causes": list(self.root_causes),
        }


@dataclass
class MatchPostmortem:
    boards: List[BoardPostmortem]
    num_boards: int
    total_imp: int
    mean_imp: float
    total_bid_imp: int
    mean_bid_imp: float
    total_play_imp: int
    mean_play_imp: float
    wins: int
    losses: int
    ties: int
    cand_opening_lead_mistakes: int
    cand_opening_lead_imp_loss: int
    cand_decl_mistakes: int
    cand_decl_imp_loss: int
    cand_def_mistakes: int
    cand_def_imp_loss: int
    bidding_tag_counts: Dict[str, int]
    cand_consistency_checked: int
    cand_consistency_violations: int
    opp_consistency_checked: int
    opp_consistency_violations: int
    top_losing_boards: List[int]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "num_boards": int(self.num_boards),
            "total_imp": int(self.total_imp),
            "mean_imp": float(self.mean_imp),
            "total_bid_imp": int(self.total_bid_imp),
            "mean_bid_imp": float(self.mean_bid_imp),
            "total_play_imp": int(self.total_play_imp),
            "mean_play_imp": float(self.mean_play_imp),
            "wins": int(self.wins),
            "losses": int(self.losses),
            "ties": int(self.ties),
            "cand_opening_lead_mistakes": int(self.cand_opening_lead_mistakes),
            "cand_opening_lead_imp_loss": int(self.cand_opening_lead_imp_loss),
            "cand_decl_mistakes": int(self.cand_decl_mistakes),
            "cand_decl_imp_loss": int(self.cand_decl_imp_loss),
            "cand_def_mistakes": int(self.cand_def_mistakes),
            "cand_def_imp_loss": int(self.cand_def_imp_loss),
            "bidding_tag_counts": dict(self.bidding_tag_counts),
            "cand_consistency_checked": int(self.cand_consistency_checked),
            "cand_consistency_violations": int(self.cand_consistency_violations),
            "opp_consistency_checked": int(self.opp_consistency_checked),
            "opp_consistency_violations": int(self.opp_consistency_violations),
            "top_losing_boards": list(self.top_losing_boards),
            "boards": [b.to_dict() for b in self.boards],
        }

    def render_markdown(self, top_n: int = 10) -> str:
        lines: List[str] = [
            "# Duplicate Bid & Card-Play Postmortem Report",
            "",
            "## Match Summary",
            "",
            f"- **Boards**: {self.num_boards} (`W/L/T = {self.wins}/{self.losses}/{self.ties}`)",
            f"- **Total IMPs**: `{self.total_imp:+d}` (`{self.mean_imp:+.2f}` / board)",
            f"- **DD Bidding IMPs**: `{self.total_bid_imp:+d}` (`{self.mean_bid_imp:+.2f}` / board)",
            f"- **Card-Play IMPs**: `{self.total_play_imp:+d}` (`{self.mean_play_imp:+.2f}` / board)",
            "",
            "## Candidate Play Mistakes Breakdown",
            "",
            "| Category | Mistakes | Gross IMP Cost |",
            "| --- | ---: | ---: |",
            f"| Opening Lead | {self.cand_opening_lead_mistakes} | {self.cand_opening_lead_imp_loss} |",
            f"| Declarer / Dummy | {self.cand_decl_mistakes} | {self.cand_decl_imp_loss} |",
            f"| Defense (excl. lead) | {self.cand_def_mistakes} | {self.cand_def_imp_loss} |",
            "",
            "## Candidate Bidding Diagnostic Tags",
            "",
        ]
        if self.bidding_tag_counts:
            for tag, count in sorted(self.bidding_tag_counts.items(), key=lambda kv: (-kv[1], kv[0])):
                lines.append(f"- `{tag}`: {count}")
        else:
            lines.append("- None flagged")

        lines.extend([
            "",
            "## Explanation vs. Hand Consistency",
            "",
            f"- **Candidate calls checked**: {self.cand_consistency_checked}, violations: {self.cand_consistency_violations}",
            f"- **Opponent calls checked**: {self.opp_consistency_checked}, violations: {self.opp_consistency_violations}",
            "",
            "## Board-by-Board Breakdown",
            "",
            "| Bd | Par | Open (Cand NS) | Closed (Cand EW) | Bid IMP | Play IMP | Total IMP | Root Causes |",
            "| ---: | --- | --- | --- | ---: | ---: | ---: | --- |",
        ])
        for b in self.boards:
            o = b.open_room
            c = b.closed_room
            o_str = f"{o.contract_str}/{o.declarer or '-'} ({o.realized_tricks}/{o.dd_tricks})"
            c_str = f"{c.contract_str}/{c.declarer or '-'} ({c.realized_tricks}/{c.dd_tricks})"
            rc_str = "; ".join(b.root_causes[:2]) if b.root_causes else "-"
            lines.append(
                f"| {b.board_num} | {b.par_score:+d} ({b.par_contract}) | {o_str} | {c_str} | "
                f"{b.dd_bid_imp:+d} | {b.play_imp:+d} | {b.total_imp:+d} | {rc_str} |"
            )

        losing = [b for b in self.boards if b.total_imp < 0]
        losing.sort(key=lambda b: (b.total_imp, b.board_num))
        if losing and top_n > 0:
            lines.extend(["", f"## Deep Dive: Top {min(top_n, len(losing))} Losing Boards", ""])
            for b in losing[:top_n]:
                lines.append(
                    f"### Board {b.board_num} (`{b.total_imp:+d}` IMP = Bid `{b.dd_bid_imp:+d}` + Play `{b.play_imp:+d}`, "
                    f"Par `{b.par_score:+d}` {b.par_contract}, Dealer {b.dealer}, Vuln {b.vuln})"
                )
                lines.append("")
                for r in (b.open_room, b.closed_room):
                    tags = ", ".join(r.bidding_tags) if r.bidding_tags else "none"
                    lines.append(
                        f"- **{r.room_name}**: `{r.contract_str}` by `{r.declarer or '-'}` | "
                        f"tricks `{r.realized_tricks}/{r.dd_tricks}` | NS score `{r.ns_score:+d}` "
                        f"(DD `{r.dd_ns_score:+d}`) | tags: `{tags}`"
                    )
                    lines.append(f"  - Auction: `{' '.join(r.calls)}`")
                    for side_lbl, cons in (("NS", r.ns_consistency), ("EW", r.ew_consistency)):
                        if cons and cons.get("issues"):
                            lines.append(
                                f"  - {side_lbl} consistency issues ({len(cons['issues'])}): "
                                + "; ".join(str(x) for x in cons["issues"][:3])
                            )
                    if r.mistakes:
                        lines.append(f"  - Play mistakes ({len(r.mistakes)}):")
                        for m in r.mistakes:
                            opt = ", ".join(m.optimal_cards[:4])
                            note = f" | {m.suitc_note}" if m.suitc_note else ""
                            lines.append(
                                f"    - T{m.trick_num}.{m.pos_in_trick + 1} `{m.seat}` ({m.role}/{m.side}, {m.category}): "
                                f"played `{m.card_played}`, lost `{m.trick_loss}` trk (`{m.dd_before}->{m.dd_after}`, "
                                f"`-{m.imp_cost}` IMP); opt: `{opt}`{note}"
                            )
                lines.append("")

        return "\n".join(lines)


def _bidding_tags_for_room(
    deal: Any,
    con: Optional[Tuple[int, Strain, Seat, int]],
    dd_tricks: int,
    dd_ns_score: int,
    par_score: int,
) -> List[str]:
    if con is None:
        return ["PASSED_OUT_BELOW_PAR"] if abs(par_score) >= 110 else []

    level, strain, declarer, doubled = con
    tags: List[str] = []
    target = 6 + level
    is_vul = Vulnerability.is_vulnerable(deal.vuln, declarer)
    decl_is_ns = declarer in (Seat.NORTH, Seat.SOUTH)
    dd_decl_score = dd_ns_score if decl_is_ns else -dd_ns_score
    par_decl_score = par_score if decl_is_ns else -par_score

    if dd_tricks < target:
        if dd_decl_score > par_decl_score:
            tags.append("GOOD_SACRIFICE")
        elif doubled > 0 and dd_tricks <= target - 2:
            tags.append("DOUBLED_OVERBID")
        else:
            tags.append("OVERBID")

    game_tricks = 9 if strain == Strain.NT else (10 if strain in (Strain.HEARTS, Strain.SPADES) else 11)
    if not _is_game_contract(level, strain) and dd_tricks >= game_tricks:
        tags.append("MISSED_GAME")
    if level < 6 and dd_tricks >= 12:
        tags.append("MISSED_SLAM")

    try:
        dd_table = DDSolver.solve_dd_table(deal)
    except Exception:
        dd_table = {}

    if dd_table:
        best_other_score = dd_decl_score
        best_other_tricks = dd_tricks
        best_other_game = _is_game_contract(level, strain)
        for st in (Strain.CLUBS, Strain.DIAMONDS, Strain.HEARTS, Strain.SPADES, Strain.NT):
            if st == strain:
                continue
            tr_pair = max(
                int(dd_table.get((st, declarer), 0)),
                int(dd_table.get((st, declarer.partner), 0)),
            )
            sc_other, other_is_game = _best_makeable_score(tr_pair, st, is_vul)
            if sc_other > best_other_score:
                best_other_score = sc_other
                best_other_tricks = tr_pair
                best_other_game = other_is_game
        if best_other_score >= dd_decl_score + 60 and (
            best_other_tricks > dd_tricks or (best_other_game and not _is_game_contract(level, strain))
        ):
            tags.append("WRONG_STRAIN")

    return tags


def analyze_room_play(
    deal: Any,
    calls: Sequence[Any],
    played: Sequence[Tuple[Seat, Card]],
    *,
    room_name: str = "OPEN",
    ns_explanations: Optional[Sequence[Any]] = None,
    ew_explanations: Optional[Sequence[Any]] = None,
    ns_consistency: Optional[Dict[str, Any]] = None,
    ew_consistency: Optional[Dict[str, Any]] = None,
    check_suitc: bool = True,
) -> RoomPostmortem:
    """Analyze one room's auction + trick-by-trick play against exact DDS."""
    par_score, par_contract = DDSolver.calculate_par(deal, deal.vuln)

    if ns_consistency is None:
        ns_consistency = check_auction_consistency(
            deal.hands, calls, dealer=deal.dealer, vuln=deal.vuln,
            explanations=ns_explanations, seats=(Seat.NORTH, Seat.SOUTH), hcp_slack=1,
        ).to_dict()
    if ew_consistency is None:
        ew_consistency = check_auction_consistency(
            deal.hands, calls, dealer=deal.dealer, vuln=deal.vuln,
            explanations=ew_explanations, seats=(Seat.EAST, Seat.WEST), hcp_slack=1,
        ).to_dict()

    call_strs = [str(c) for c in calls]
    con = contract_of(calls, deal.dealer, deal.vuln)
    if con is None:
        return RoomPostmortem(
            room_name=room_name,
            contract_str="PASS",
            declarer=None,
            calls=call_strs,
            par_score=int(par_score),
            par_contract=str(par_contract),
            realized_tricks=0,
            dd_tricks=0,
            ns_score=0,
            dd_ns_score=0,
            mistakes=[],
            ns_consistency=ns_consistency,
            ew_consistency=ew_consistency,
            bidding_tags=_bidding_tags_for_room(deal, None, 0, 0, int(par_score)),
        )

    level, strain, declarer, doubled = con
    is_vul = Vulnerability.is_vulnerable(deal.vuln, declarer)
    dd_tricks = int(DDSolver.get_tricks(deal, strain, declarer))
    dd_decl_score = calculate_contract_score(
        level=level,
        strain=strain,
        doubled=doubled,
        is_vulnerable=is_vul,
        tricks_taken=dd_tricks,
    )
    dd_ns_score = dd_decl_score if declarer in (Seat.NORTH, Seat.SOUTH) else -dd_decl_score

    hands_rem: Dict[Seat, List[Card]] = {s: list(deal.hands[s].cards) for s in Seat}
    cur_trick: List[Tuple[Seat, Card]] = []
    cur_decl_won = 0
    trump_dds = _DDS_STRAIN[strain]
    dummy_seat = declarer.partner
    mistakes: List[PlayMistake] = []

    for ply, (seat, card) in enumerate(played):
        legal = legal_cards(hands_rem[seat], cur_trick)
        if len(legal) > 1:
            first_seat_val = cur_trick[0][0].value if cur_trick else seat.value
            solved = DDSolver.solve_board_cards(hands_rem, trump_dds, first_seat_val, cur_trick)
            if solved:
                best_sc = max(sc for _, _, sc in solved)
                target_suit = 3 - int(card.suit.value)
                target_rank = int(card.rank.value)
                played_sc: Optional[int] = None
                for s_idx, r_val, sc in solved:
                    if s_idx == target_suit and r_val == target_rank:
                        played_sc = sc
                        break

                if played_sc is not None and best_sc > played_sc:
                    rem_tricks = 13 - (ply // 4)
                    is_decl_side = seat in (declarer, dummy_seat)
                    dd_before = cur_decl_won + (best_sc if is_decl_side else (rem_tricks - best_sc))
                    dd_after = cur_decl_won + (played_sc if is_decl_side else (rem_tricks - played_sc))
                    trick_loss = int(best_sc - played_sc)

                    score_before = calculate_contract_score(
                        level=level,
                        strain=strain,
                        doubled=doubled,
                        is_vulnerable=is_vul,
                        tricks_taken=dd_before,
                    )
                    score_after = calculate_contract_score(
                        level=level,
                        strain=strain,
                        doubled=doubled,
                        is_vulnerable=is_vul,
                        tricks_taken=dd_after,
                    )
                    pts_lost = (score_before - score_after) if is_decl_side else (score_after - score_before)
                    imp_cost = diff_to_imps(max(0, pts_lost))

                    pos_in_trick = ply % 4
                    if ply == 0:
                        role = "OPENING_LEAD"
                        category = "OPENING_LEAD"
                    elif seat == declarer:
                        role = "DECL"
                        category = "DECL_LEAD" if pos_in_trick == 0 else "DECL_PLAY"
                    elif seat == dummy_seat:
                        role = "DUMMY"
                        category = "DECL_LEAD" if pos_in_trick == 0 else "DECL_PLAY"
                    else:
                        role = "DEF"
                        if pos_in_trick == 0:
                            category = "DEF_SWITCH"
                        else:
                            led_suit = cur_trick[0][1].suit
                            is_trump = strain != Strain.NT and card.suit == Suit(strain.value)
                            category = (
                                "DEF_DISCARD" if (card.suit != led_suit and not is_trump) else "DEF_PLAY"
                            )

                    opt_cards: List[Card] = []
                    for s_idx, r_val, sc in solved:
                        if sc == best_sc:
                            opt_cards.append(Card(Suit(3 - s_idx), Rank(r_val)))
                    opt_cards.sort(key=lambda c: (c.suit.value, -c.rank.value))
                    opt_strs = [_fmt_card(c) for c in opt_cards[:6]]

                    suitc_note: Optional[str] = None
                    if (
                        check_suitc
                        and category == "DECL_LEAD"
                        and (strain == Strain.NT or card.suit != Suit(strain.value))
                    ):
                        suitc_note = _suitc_declarer_lead_note(deal, hands_rem, declarer, seat, card)

                    mistakes.append(
                        PlayMistake(
                            ply=ply,
                            trick_num=(ply // 4) + 1,
                            pos_in_trick=pos_in_trick,
                            seat=seat.name,
                            role=role,
                            side="NS" if seat in (Seat.NORTH, Seat.SOUTH) else "EW",
                            card_played=_fmt_card(card),
                            dd_before=int(dd_before),
                            dd_after=int(dd_after),
                            trick_loss=trick_loss,
                            imp_cost=int(imp_cost),
                            optimal_cards=opt_strs,
                            trick_so_far=[f"{s.name[0]}:{_fmt_card(c)}" for s, c in cur_trick],
                            category=category,
                            suitc_note=suitc_note,
                        )
                    )

        hands_rem[seat].remove(card)
        cur_trick.append((seat, card))
        if len(cur_trick) == 4:
            if trick_winner(cur_trick, strain) in (declarer, dummy_seat):
                cur_decl_won += 1
            cur_trick = []

    realized_tricks = cur_decl_won
    realized_decl_score = calculate_contract_score(
        level=level,
        strain=strain,
        doubled=doubled,
        is_vulnerable=is_vul,
        tricks_taken=realized_tricks,
    )
    ns_score = realized_decl_score if declarer in (Seat.NORTH, Seat.SOUTH) else -realized_decl_score
    bidding_tags = _bidding_tags_for_room(deal, con, dd_tricks, int(dd_ns_score), int(par_score))

    return RoomPostmortem(
        room_name=room_name,
        contract_str=_fmt_contract(con),
        declarer=declarer.name,
        calls=call_strs,
        par_score=int(par_score),
        par_contract=str(par_contract),
        realized_tricks=int(realized_tricks),
        dd_tricks=int(dd_tricks),
        ns_score=int(ns_score),
        dd_ns_score=int(dd_ns_score),
        mistakes=mistakes,
        ns_consistency=ns_consistency,
        ew_consistency=ew_consistency,
        bidding_tags=bidding_tags,
    )


def analyze_duplicate_board(
    board_num: int,
    deal: Any,
    open_res: Dict[str, Any],
    closed_res: Dict[str, Any],
    *,
    check_suitc: bool = True,
) -> BoardPostmortem:
    """Analyze a played two-table duplicate board (Open=Cand NS, Closed=Cand EW)."""
    open_pm = analyze_room_play(
        deal,
        open_res["calls"],
        open_res.get("played", ()),
        room_name="OPEN",
        ns_consistency=open_res.get("ns_consistency"),
        ew_consistency=open_res.get("ew_consistency"),
        check_suitc=check_suitc,
    )
    closed_pm = analyze_room_play(
        deal,
        closed_res["calls"],
        closed_res.get("played", ()),
        room_name="CLOSED",
        ns_consistency=closed_res.get("ns_consistency"),
        ew_consistency=closed_res.get("ew_consistency"),
        check_suitc=check_suitc,
    )

    total_imp = int(score_to_imp(open_pm.ns_score - closed_pm.ns_score))
    dd_bid_imp = int(score_to_imp(open_pm.dd_ns_score - closed_pm.dd_ns_score))
    play_imp = total_imp - dd_bid_imp

    cand_mistakes: List[Tuple[str, PlayMistake]] = (
        [("Open", m) for m in open_pm.mistakes if m.side == "NS"]
        + [("Closed", m) for m in closed_pm.mistakes if m.side == "EW"]
    )
    lead_loss = sum(m.imp_cost for _, m in cand_mistakes if m.category == "OPENING_LEAD")
    decl_loss = sum(m.imp_cost for _, m in cand_mistakes if m.role in ("DECL", "DUMMY"))
    def_loss = sum(
        m.imp_cost for _, m in cand_mistakes if m.role == "DEF" and m.category != "OPENING_LEAD"
    )

    root_causes: List[str] = []
    if abs(dd_bid_imp) >= 3:
        tags = sorted(set(open_pm.bidding_tags + closed_pm.bidding_tags))
        tag_str = f"; tags: {', '.join(tags)}" if tags else ""
        root_causes.append(
            f"Bid {dd_bid_imp:+d} IMP ({open_pm.contract_str}/{open_pm.declarer or '-'} vs "
            f"{closed_pm.contract_str}/{closed_pm.declarer or '-'}{tag_str})"
        )
    if abs(play_imp) >= 3 or cand_mistakes:
        top_m = sorted(cand_mistakes, key=lambda pair: (-pair[1].imp_cost, -pair[1].trick_loss, pair[1].ply))
        if top_m:
            rm, m = top_m[0]
            opt = "/".join(m.optimal_cards[:2])
            root_causes.append(
                f"Play {play_imp:+d} IMP — {rm} T{m.trick_num} {m.category} {m.card_played} "
                f"(-{m.trick_loss} trk, -{m.imp_cost} IMP; opt {opt})"
            )
        elif abs(play_imp) >= 3:
            root_causes.append(f"Play {play_imp:+d} IMP (baseline edge)")

    return BoardPostmortem(
        board_num=int(board_num),
        dealer=deal.dealer.name,
        vuln=int(deal.vuln),
        par_score=open_pm.par_score,
        par_contract=open_pm.par_contract,
        open_room=open_pm,
        closed_room=closed_pm,
        total_imp=total_imp,
        dd_bid_imp=dd_bid_imp,
        play_imp=play_imp,
        cand_opening_lead_imp_loss=int(lead_loss),
        cand_decl_imp_loss=int(decl_loss),
        cand_def_imp_loss=int(def_loss),
        root_causes=root_causes,
    )


def analyze_duplicate_match(
    board_records: Sequence[Tuple[int, Any, Dict[str, Any]]],
    *,
    check_suitc: bool = True,
) -> MatchPostmortem:
    """Aggregate board postmortems from ``(board_num, deal, play_duplicate_board_result)``."""
    boards: List[BoardPostmortem] = []
    for board_num, deal, dup_res in board_records:
        boards.append(
            analyze_duplicate_board(
                board_num,
                deal,
                dup_res["open"],
                dup_res["closed"],
                check_suitc=check_suitc,
            )
        )

    n = len(boards)
    denom = max(1, n)
    tot_imp = sum(b.total_imp for b in boards)
    tot_bid = sum(b.dd_bid_imp for b in boards)
    tot_play = sum(b.play_imp for b in boards)
    wins = sum(1 for b in boards if b.total_imp > 0)
    losses = sum(1 for b in boards if b.total_imp < 0)
    ties = sum(1 for b in boards if b.total_imp == 0)

    lead_m = decl_m = def_m = 0
    lead_imp = decl_imp = def_imp = 0
    tag_counts: Dict[str, int] = {}
    cand_checked = cand_viol = opp_checked = opp_viol = 0

    for b in boards:
        lead_imp += b.cand_opening_lead_imp_loss
        decl_imp += b.cand_decl_imp_loss
        def_imp += b.cand_def_imp_loss

        for m in b.open_room.mistakes:
            if m.side == "NS":
                if m.category == "OPENING_LEAD":
                    lead_m += 1
                elif m.role in ("DECL", "DUMMY"):
                    decl_m += 1
                else:
                    def_m += 1
        for m in b.closed_room.mistakes:
            if m.side == "EW":
                if m.category == "OPENING_LEAD":
                    lead_m += 1
                elif m.role in ("DECL", "DUMMY"):
                    decl_m += 1
                else:
                    def_m += 1

        # Candidate bidding tags: rooms/contracts where candidate played or overcalled?
        # Track both Open (cand NS) and Closed (cand EW) room tags for candidate-declarer or overbid signals.
        for room, cand_side_seats in (
            (b.open_room, ("NORTH", "SOUTH")),
            (b.closed_room, ("EAST", "WEST")),
        ):
            if room.declarer is None or room.declarer in cand_side_seats:
                for t in room.bidding_tags:
                    tag_counts[t] = tag_counts.get(t, 0) + 1

        # Consistency: Candidate = Open NS + Closed EW; Opponent = Open EW + Closed NS
        for cons in (b.open_room.ns_consistency, b.closed_room.ew_consistency):
            if cons:
                cand_checked += int(cons.get("total_calls_checked", 0))
                cand_viol += len(cons.get("issues", []))
        for cons in (b.open_room.ew_consistency, b.closed_room.ns_consistency):
            if cons:
                opp_checked += int(cons.get("total_calls_checked", 0))
                opp_viol += len(cons.get("issues", []))

    losing_sorted = sorted(
        (b for b in boards if b.total_imp < 0),
        key=lambda b: (b.total_imp, b.board_num),
    )

    return MatchPostmortem(
        boards=boards,
        num_boards=n,
        total_imp=tot_imp,
        mean_imp=tot_imp / denom,
        total_bid_imp=tot_bid,
        mean_bid_imp=tot_bid / denom,
        total_play_imp=tot_play,
        mean_play_imp=tot_play / denom,
        wins=wins,
        losses=losses,
        ties=ties,
        cand_opening_lead_mistakes=lead_m,
        cand_opening_lead_imp_loss=lead_imp,
        cand_decl_mistakes=decl_m,
        cand_decl_imp_loss=decl_imp,
        cand_def_mistakes=def_m,
        cand_def_imp_loss=def_imp,
        bidding_tag_counts=tag_counts,
        cand_consistency_checked=cand_checked,
        cand_consistency_violations=cand_viol,
        opp_consistency_checked=opp_checked,
        opp_consistency_violations=opp_viol,
        top_losing_boards=[b.board_num for b in losing_sorted],
    )
