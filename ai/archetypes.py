"""
Archetype Knowledge Engine for Rush Royale.
Implements expert tactical models for the top meta decks:
1. Cultist: Cross formation (Center + 4 wings), sacrifice peripheral units, protect center.
2. Blade Dancer: Checkerboard positioning, anti-collision orthogonal rules, Knight Statue synergy.
3. Inquisitor: Threshold activation rule (1, 4, 7 for Light; solo 1 for Dark Inquisitor).
4. Monk: Column/Row intersection harmonics and sphere protection.
5. Demon Hunter: Total board rank aggregation toward 10, 20, and 40 milestones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Set, Tuple

from game.board import Board
from game.cell import Cell
from game.game_state import GameState


class DeckArchetype(str, Enum):
    CULTIST = "CULTIST"
    BLADE_DANCER = "BLADE_DANCER"
    INQUISITOR = "INQUISITOR"
    MONK = "MONK"
    DEMON_HUNTER = "DEMON_HUNTER"
    GENERAL = "GENERAL"


@dataclass
class ArchetypeEvaluation:
    archetype: DeckArchetype
    synergy_score_delta: float = 0.0
    why_reasons: List[str] = field(default_factory=list)
    critical_warning: Optional[str] = None
    protected_cells: Set[str] = field(default_factory=set)


class ArchetypeEngine:
    def __init__(self):
        pass

    @staticmethod
    def _norm(unit_type: Optional[str]) -> str:
        return (unit_type or "").strip().lower().replace("_", "").replace("-", "")

    def detect_archetype(self, state: GameState) -> DeckArchetype:
        """Identifies dominant deck archetype based on highest total rank/count of core DPS units."""
        scores: Dict[DeckArchetype, float] = {
            DeckArchetype.CULTIST: 0.0,
            DeckArchetype.BLADE_DANCER: 0.0,
            DeckArchetype.INQUISITOR: 0.0,
            DeckArchetype.MONK: 0.0,
            DeckArchetype.DEMON_HUNTER: 0.0,
        }
        for c in state.board.cells:
            if c.is_empty:
                continue
            u = self._norm(c.unit_type)
            weight = c.rank * 1.5 + 1.0
            if u == "cultist":
                scores[DeckArchetype.CULTIST] += weight
            elif u == "bladedancer":
                scores[DeckArchetype.BLADE_DANCER] += weight
            elif u == "inquisitor":
                scores[DeckArchetype.INQUISITOR] += weight
            elif u == "monk":
                scores[DeckArchetype.MONK] += weight
            elif u == "demonhunter":
                scores[DeckArchetype.DEMON_HUNTER] += weight

        best_arch, best_score = max(scores.items(), key=lambda item: item[1])
        if best_score > 0.0:
            return best_arch

        return DeckArchetype.GENERAL

    def find_protected_cells(self, state: GameState, archetype: DeckArchetype) -> Set[str]:
        """Identifies cells that should NEVER be merged away or replaced."""
        protected: Set[str] = set()
        board = state.board

        if archetype == DeckArchetype.CULTIST:
            for c in board.cells:
                if self._norm(c.unit_type) == "cultist" and board.is_center_cross_candidate(c):
                    adj_cultists = [
                        n for n in board.get_adjacent_cells(c)
                        if self._norm(n.unit_type) == "cultist"
                    ]
                    if len(adj_cultists) >= 2:
                        protected.add(c.label)

        elif archetype == DeckArchetype.BLADE_DANCER:
            for c in board.cells:
                u = self._norm(c.unit_type)
                if u in ("knightstatue", "grindstone"):
                    adj_bd = [
                        n for n in board.get_adjacent_cells(c)
                        if self._norm(n.unit_type) == "bladedancer"
                    ]
                    if len(adj_bd) >= 2:
                        protected.add(c.label)

        elif archetype == DeckArchetype.INQUISITOR:
            inq_cells = [c for c in board.cells if self._norm(c.unit_type) == "inquisitor"]
            # If exactly 1 (Solo Dark Inquisitor or single active Light Inquisitor)
            if len(inq_cells) == 1:
                protected.add(inq_cells[0].label)
            elif len(inq_cells) in (4, 7):
                # Highest rank Inquisitors are protected
                max_rank = max(c.rank for c in inq_cells)
                for c in inq_cells:
                    if c.rank == max_rank:
                        protected.add(c.label)

        elif archetype == DeckArchetype.MONK:
            # Monks at column and row intersections
            for c in board.cells:
                if self._norm(c.unit_type) == "monk":
                    row_monks = sum(1 for col in range(board.cols) if (board.get_cell(c.row, col) and self._norm(board.get_cell(c.row, col).unit_type) == "monk"))
                    col_monks = sum(1 for r in range(board.rows) if (board.get_cell(r, c.column) and self._norm(board.get_cell(r, c.column).unit_type) == "monk"))
                    if row_monks == board.cols and col_monks == board.rows:  # Active intersection!
                        protected.add(c.label)

        elif archetype == DeckArchetype.DEMON_HUNTER:
            dh_cells = [c for c in board.cells if self._norm(c.unit_type) == "demonhunter"]
            for c in dh_cells:
                if c.rank >= 4:  # High rank DHs provide core DPS
                    protected.add(c.label)

        return protected

    def evaluate_action_synergy(
        self,
        src_label: Optional[str],
        tgt_label: Optional[str],
        unit_type: Optional[str],
        rank: int,
        merge_kind: str,
        state: GameState,
        simulated_board: Optional[Board] = None,
    ) -> ArchetypeEvaluation:
        """
        Evaluates how a proposed action impacts the archetype's core formation.
        """
        board = state.board
        archetype = self.detect_archetype(state)
        protected = self.find_protected_cells(state, archetype)
        c_src = board.get_cell_by_label(src_label or "") if src_label else None
        c_tgt = board.get_cell_by_label(tgt_label or "") if tgt_label else None
        unit = self._norm(unit_type)
        if unit == "mime" and c_tgt and c_tgt.unit_type:
            tgt_norm = self._norm(c_tgt.unit_type)
            if tgt_norm != "mime":
                unit = tgt_norm

        eval_res = ArchetypeEvaluation(archetype=archetype, protected_cells=protected)

        is_dryad_upgrade = (
            merge_kind == "dryad_upgrade"
            or unit == "dryad"
            or bool(c_src and self._norm(c_src.unit_type) == "dryad")
        )
        breaks_src = bool(src_label and src_label in protected)
        breaks_tgt = bool(tgt_label and (tgt_label in protected) and not is_dryad_upgrade)
        if breaks_src or breaks_tgt:
            broken_cell = src_label if breaks_src else tgt_label
            eval_res.synergy_score_delta -= 14.0
            eval_res.critical_warning = f"BREAKS PROTECTED {archetype.value} KEYSTONE AT {broken_cell}"
            eval_res.why_reasons.append(f"- FATAL: destroys protected {archetype.value} keystone at {broken_cell}")
            if archetype == DeckArchetype.CULTIST:
                eval_res.why_reasons.append("- caution: breaks Cultist cross center")
            elif archetype == DeckArchetype.INQUISITOR:
                inq_cells = [c for c in board.cells if self._norm(c.unit_type) == "inquisitor"]
                eval_res.why_reasons.append(f"- FATAL: deactivates Inquisitor bonus (count drops to {len(inq_cells)-1})")
            return eval_res

        # --- CULTIST EVALUATION ---
        if archetype == DeckArchetype.CULTIST:
            if unit == "cultist":
                if c_src is not None and board.is_center_cross_candidate(c_src):
                    adj_c = [n for n in board.get_adjacent_cells(c_src) if self._norm(n.unit_type) == "cultist"]
                    if len(adj_c) >= 2:
                        eval_res.synergy_score_delta -= 10.0
                        eval_res.why_reasons.append("- caution: breaks Cultist cross center")
                elif c_src is not None and board.is_corner(c_src):
                    # Corners cannot be wings of central cross, good to merge/sacrifice!
                    eval_res.synergy_score_delta += 2.5
                    eval_res.why_reasons.append("+ merges peripheral corner Cultist")

                if c_tgt is not None and not board.is_corner(c_tgt):
                    eval_res.synergy_score_delta += 1.5
                    eval_res.why_reasons.append("+ builds Cultist synergy")

        # --- BLADE DANCER EVALUATION ---
        elif archetype == DeckArchetype.BLADE_DANCER:
            if unit == "bladedancer":
                if c_src is not None:
                    # Check if src was currently in an illegal orthogonal collision
                    adj_bd_src = [n for n in board.get_adjacent_cells(c_src) if self._norm(n.unit_type) == "bladedancer"]
                    if adj_bd_src:
                        eval_res.synergy_score_delta += 5.5
                        eval_res.why_reasons.append("+ resolves Blade Dancer collision")

                if c_tgt is not None:
                    adj_bd_tgt = [
                        n for n in board.get_adjacent_cells(c_tgt)
                        if n.label != (c_src.label if c_src else "") and self._norm(n.unit_type) == "bladedancer"
                    ]
                    if adj_bd_tgt:
                        eval_res.synergy_score_delta -= 7.0
                        eval_res.why_reasons.append("- caution: causes Blade Dancer collision")
                    else:
                        eval_res.synergy_score_delta += 2.0
                        eval_res.why_reasons.append("+ maintains Blade Dancer checkerboard")

            # Knight Statue aura preservation
            if unit in ("knightstatue", "grindstone") and c_src is not None:
                adj_bd = [n for n in board.get_adjacent_cells(c_src) if self._norm(n.unit_type) == "bladedancer"]
                if len(adj_bd) >= 2:
                    eval_res.synergy_score_delta -= 8.0
                    eval_res.why_reasons.append("- caution: breaks active Statue aura")

        # --- INQUISITOR EVALUATION ---
        elif archetype == DeckArchetype.INQUISITOR:
            current_inq_count = sum(1 for c in board.cells if self._norm(c.unit_type) == "inquisitor")
            if unit == "inquisitor":
                # Inquisitor active threshold rules: 1, 4, 7
                is_scrapper = merge_kind == "scrapper_consume"
                is_mime = merge_kind == "mime_merge"
                is_guaranteed = is_scrapper or is_mime

                if current_inq_count in (4, 7):
                    # Drops down to 3 or 6 -> DEACTIVATION!
                    eval_res.synergy_score_delta -= 12.0
                    eval_res.critical_warning = f"DEACTIVATES INQUISITOR (current count {current_inq_count})"
                    eval_res.why_reasons.append(f"- FATAL: deactivates Inquisitor bonus (current count {current_inq_count})")
                elif current_inq_count in (2, 5, 8):
                    if is_guaranteed:
                        eval_res.synergy_score_delta += 10.0
                        eval_res.why_reasons.append(f"+ ACTIVATES Inquisitors! (fixes count from {current_inq_count} -> {current_inq_count - 1})")
                    else:
                        # Merging two Inquisitors has 80% risk of losing both into a random unit,
                        # and 20% chance to roll an Inquisitor.
                        eval_res.synergy_score_delta -= 4.0
                        eval_res.why_reasons.append(
                            f"- high risk: standard merge has 80% chance to drop {current_inq_count} to {current_inq_count - 2} (losing Inquisitors), 20% to reach {current_inq_count - 1}"
                        )
                elif current_inq_count == 3:
                    if not is_guaranteed:
                        # Merging two Inquisitors: 80% chance drops count 3 -> 1 (ACTIVATES solo Inquisitor!)
                        eval_res.synergy_score_delta += 8.0
                        eval_res.why_reasons.append("+ 80% chance to reach solo Inquisitor (3 -> 1 via standard merge)")
                    else:
                        eval_res.synergy_score_delta -= 2.0
                        eval_res.why_reasons.append("- Inquisitor count drops to 2 (inactive)")

        # --- MONK EVALUATION ---
        elif archetype == DeckArchetype.MONK:
            if unit == "monk" and c_src is not None:
                # Check if src is in a complete column or row
                col_monks = sum(1 for r in range(board.rows) if (board.get_cell(r, c_src.column) and self._norm(board.get_cell(r, c_src.column).unit_type) == "monk"))
                row_monks = sum(1 for col in range(board.cols) if (board.get_cell(c_src.row, col) and self._norm(board.get_cell(c_src.row, col).unit_type) == "monk"))
                if col_monks == board.rows:
                    eval_res.synergy_score_delta -= 6.0
                    eval_res.why_reasons.append("- breaks completed Monk vertical line")
                if row_monks == board.cols:
                    eval_res.synergy_score_delta -= 5.0
                    eval_res.why_reasons.append("- breaks completed Monk horizontal line")

        # --- DEMON HUNTER EVALUATION ---
        elif archetype == DeckArchetype.DEMON_HUNTER:
            dh_cells = [c for c in board.cells if self._norm(c.unit_type) == "demonhunter"]
            total_rank = sum(c.rank for c in dh_cells)
            if unit == "demonhunter":
                # Merging rank R + rank R produces 1 unit of rank R+1 (net loss of R-1 total rank)
                # E.g. Rank 1 + Rank 1 -> Rank 2 (net rank stays 2)
                # Rank 2 + Rank 2 -> Rank 3 (net rank drops from 4 to 3!)
                if rank >= 2:
                    eval_res.synergy_score_delta -= 2.5
                    eval_res.why_reasons.append(f"- decreases Demon Hunter total rank sum ({total_rank} -> {total_rank - (rank - 1)})")
                else:
                    eval_res.synergy_score_delta += 1.0
                    eval_res.why_reasons.append("+ consolidates Demon Hunter power")

        # --- SPECIAL MERGE UNITS (DRYAD & HARLEQUIN) ---
        if merge_kind == "dryad_upgrade" or unit == "dryad":
            if tgt_label is not None:
                tgt_cell = board.get_cell_by_label(tgt_label)
                if tgt_cell and self._norm(tgt_cell.unit_type) in ("cultist", "bladedancer", "inquisitor", "monk", "demonhunter", "boreas"):
                    eval_res.synergy_score_delta += 6.5
                    eval_res.why_reasons.append(f"+ guaranteed core DPS promotion")
        elif merge_kind == "harlequin_copy" or unit == "harlequin":
            if tgt_label is not None:
                tgt_cell = board.get_cell_by_label(tgt_label)
                if tgt_cell and self._norm(tgt_cell.unit_type) in ("dryad", "summoner", "priestess"):
                    eval_res.synergy_score_delta += 4.5
                    eval_res.why_reasons.append(f"+ Harlequin duplicates high-value utility {tgt_cell.unit_type}")

        return eval_res
