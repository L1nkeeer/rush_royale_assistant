"""
Rush Royale AI Game Assistant - Archetypes Strategy Engine.
Detects player deck archetypes (Cultist, Blade Dancer, Inquisitor, Monk, Demon Hunter)
and protects keystone formations from destructive merges.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Set

from game.game_state import GameState

try:
    import rr_core as _rr_core
    _HAVE_RR_CORE = True
except ImportError:
    try:
        from memory import rr_core as _rr_core
        _HAVE_RR_CORE = True
    except ImportError:
        _rr_core = None
        _HAVE_RR_CORE = False

_CELL_LABELS = (
    "A1", "A2", "A3", "A4", "A5",
    "B1", "B2", "B3", "B4", "B5",
    "C1", "C2", "C3", "C4", "C5",
)


class DeckArchetype(str, Enum):
    CULTIST = "CULTIST"
    BLADE_DANCER = "BLADE_DANCER"
    INQUISITOR = "INQUISITOR"
    MONK = "MONK"
    DEMON_HUNTER = "DEMON_HUNTER"
    GENERAL = "GENERAL"
    AUTO = "AUTO"


@dataclass
class ArchetypeEvaluation:
    archetype: DeckArchetype
    synergy_score_delta: float = 0.0
    why_reasons: List[str] = field(default_factory=list)
    critical_warning: Optional[str] = None


class ArchetypeEngine:
    def __init__(self):
        pass

    @staticmethod
    def _norm(unit_type: Optional[str]) -> str:
        if not unit_type:
            return ""
        return unit_type.strip().lower().replace("_", "").replace("-", "")

    @staticmethod
    def detect_live_deck(state: Optional[GameState]) -> List[str]:
        """Extracts up to 5 normalized unique unit slugs from hand_units, deck_units, and board."""
        if state is None:
            return []
        from game.units import unit_slug

        out: List[str] = []
        seen: Set[str] = set()

        def _add(raw_u: Optional[str]) -> None:
            if not raw_u:
                return
            low = str(raw_u).strip().lower()
            if "dragon" in low:
                return
            slug = unit_slug(low)
            if not slug or slug in ("empty", "none", "unknown", "herodragon", "dragon"):
                return
            if slug not in seen:
                seen.add(slug)
                out.append(slug)

        for hu in getattr(state, "hand_units", None) or []:
            _add(hu)
            if len(out) >= 5:
                return out[:5]
        for du in getattr(state, "deck_units", None) or []:
            _add(du)
            if len(out) >= 5:
                return out[:5]
        board = getattr(state, "board", None)
        if board and getattr(board, "cells", None):
            for c in board.cells:
                if getattr(c, "is_empty", True):
                    continue
                _add(getattr(c, "unit_type", None))
                if len(out) >= 5:
                    return out[:5]
        return out[:5]

    def _score_unit(self, scores: dict, unit_type: Optional[str], weight: float) -> None:
        u = self._norm(unit_type)
        if not u:
            return
        if "cultist" in u:
            scores[DeckArchetype.CULTIST] += weight
        elif "dancer" in u or "bladedancer" in u:
            scores[DeckArchetype.BLADE_DANCER] += weight
        elif "inquisitor" in u or "inq" in u:
            scores[DeckArchetype.INQUISITOR] += weight
        elif "monk" in u:
            scores[DeckArchetype.MONK] += weight
        elif "demonhunter" in u or u == "dh":
            scores[DeckArchetype.DEMON_HUNTER] += weight

    def detect_archetype(self, state: Optional[GameState], override: Optional[str] = None) -> DeckArchetype:
        if override:
            clean = override.strip().upper()
            if clean and clean != "AUTO":
                try:
                    return DeckArchetype[clean]
                except KeyError:
                    pass

        if state is None:
            return DeckArchetype.GENERAL

        board = getattr(state, "board", None)
        cells = getattr(board, "cells", None) if board else None
        if (
            _HAVE_RR_CORE
            and hasattr(_rr_core, "evaluate_archetype_state_py")
            and cells is not None
            and len(cells) == 15
        ):
            board_units = [
                (
                    str(getattr(c, "unit_type", "") or "") if not getattr(c, "is_empty", True) else "",
                    int(getattr(c, "rank", 0) or 0) if not getattr(c, "is_empty", True) else 0,
                )
                for c in cells
            ]
            hand_u = [str(u) for u in (getattr(state, "hand_units", None) or []) if u]
            deck_u = [str(u) for u in (getattr(state, "deck_units", None) or []) if u]
            arch_str, _mask = _rr_core.evaluate_archetype_state_py(hand_u, deck_u, board_units, override)
            return DeckArchetype[arch_str]

        scores = {
            DeckArchetype.CULTIST: 0.0,
            DeckArchetype.BLADE_DANCER: 0.0,
            DeckArchetype.INQUISITOR: 0.0,
            DeckArchetype.MONK: 0.0,
            DeckArchetype.DEMON_HUNTER: 0.0,
        }

        for hu in getattr(state, "hand_units", None) or []:
            self._score_unit(scores, hu, 4.0)
        for du in getattr(state, "deck_units", None) or []:
            self._score_unit(scores, du, 3.0)

        board = getattr(state, "board", None)
        if board and getattr(board, "cells", None):
            for c in board.cells:
                if getattr(c, "is_empty", True):
                    continue
                r = getattr(c, "rank", 1) or 1
                self._score_unit(scores, getattr(c, "unit_type", ""), float(r) * 3.0)

        best_arch, best_score = max(scores.items(), key=lambda item: item[1])
        if best_score >= 1.0:
            return best_arch
        return DeckArchetype.GENERAL

    def find_protected_cells(self, state: GameState, archetype: DeckArchetype) -> Set[str]:
        protected: Set[str] = set()
        board = getattr(state, "board", None)
        if not board or not getattr(board, "cells", None):
            return protected

        if (
            _HAVE_RR_CORE
            and hasattr(_rr_core, "evaluate_archetype_state_py")
            and len(board.cells) == 15
            and archetype != DeckArchetype.AUTO
        ):
            board_units = [
                (
                    str(getattr(c, "unit_type", "") or "") if not getattr(c, "is_empty", True) else "",
                    int(getattr(c, "rank", 0) or 0) if not getattr(c, "is_empty", True) else 0,
                )
                for c in board.cells
            ]
            _arch_str, mask = _rr_core.evaluate_archetype_state_py([], [], board_units, archetype.value)
            if mask:
                for i in range(15):
                    if mask & (1 << i):
                        protected.add(board.cells[i].label)
            return protected

        if archetype == DeckArchetype.CULTIST:
            # Cultist cross: center at row r, col c has cultists at (r-1, c), (r+1, c), (r, c-1), (r, c+1)
            # Both the center and the 4 wings must be protected!
            for c in board.cells:
                if getattr(c, "is_empty", True):
                    continue
                if self._norm(getattr(c, "unit_type", "")) == "cultist":
                    r, col = c.row, c.column
                    top = board.get_cell(r - 1, col)
                    bot = board.get_cell(r + 1, col)
                    left = board.get_cell(r, col - 1)
                    right = board.get_cell(r, col + 1)

                    def _is_c(cell) -> bool:
                        return bool(
                            cell and not cell.is_empty and self._norm(getattr(cell, "unit_type", "")) == "cultist"
                        )

                    # Check for partial or full cross
                    is_full_cross = _is_c(top) and _is_c(bot) and _is_c(left) and _is_c(right)
                    if is_full_cross:
                        protected.add(c.label)
                        protected.add(top.label)
                        protected.add(bot.label)
                        protected.add(left.label)
                        protected.add(right.label)
                    elif (r, col) in ((1, 1), (1, 2), (1, 3)):  # center candidates B2, B3, B4
                        # If center has at least 2 wings, protect them as emerging cross
                        wings = [_c for _c in (top, bot, left, right) if _is_c(_c)]
                        if len(wings) >= 2:
                            protected.add(c.label)
                            for w in wings:
                                protected.add(w.label)

        elif archetype == DeckArchetype.MONK:
            # Protect Monks in full rows or full columns (intersections)
            monk_cells = [
                c for c in board.cells if not c.is_empty and self._norm(getattr(c, "unit_type", "")) == "monk"
            ]
            rows_count = {}
            cols_count = {}
            for c in monk_cells:
                rows_count[c.row] = rows_count.get(c.row, 0) + 1
                cols_count[c.column] = cols_count.get(c.column, 0) + 1

            for c in monk_cells:
                # Full row (5) or full col (3)
                if rows_count.get(c.row, 0) == board.cols or cols_count.get(c.column, 0) == board.rows:
                    protected.add(c.label)

        elif archetype == DeckArchetype.BLADE_DANCER:
            # Protect Blade Dancers positioned in checkered/flower formation
            bd_cells = [
                c
                for c in board.cells
                if not c.is_empty and ("dancer" in self._norm(getattr(c, "unit_type", "")))
            ]
            for c in bd_cells:
                # Solitary BDs with adjacent statue
                if getattr(c, "rank", 1) >= 2:
                    protected.add(c.label)

        elif archetype == DeckArchetype.INQUISITOR:
            # Active counts are 1, 4, 7, 10
            inq_cells = [
                c for c in board.cells if not c.is_empty and "inq" in self._norm(getattr(c, "unit_type", ""))
            ]
            if len(inq_cells) in (1, 4, 7, 10):
                for c in inq_cells:
                    if getattr(c, "rank", 1) >= 2:
                        protected.add(c.label)

        elif archetype == DeckArchetype.DEMON_HUNTER:
            # Protect high-rank DHs
            for c in board.cells:
                if not c.is_empty and ("demonhunter" in self._norm(c.unit_type) or self._norm(c.unit_type) == "dh"):
                    if getattr(c, "rank", 1) >= 3:
                        protected.add(c.label)

        return protected

    def evaluate_action_synergy(
        self,
        src_label: str,
        tgt_label: str,
        unit_type: str,
        rank: int,
        merge_kind: str,
        state: GameState,
        override_archetype: Optional[str] = None,
    ) -> ArchetypeEvaluation:
        board = getattr(state, "board", None)
        if (
            _HAVE_RR_CORE
            and hasattr(_rr_core, "evaluate_archetype_state_py")
            and board is not None
            and getattr(board, "cells", None) is not None
            and len(board.cells) == 15
        ):
            board_units = [
                (
                    str(getattr(c, "unit_type", "") or "") if not getattr(c, "is_empty", True) else "",
                    int(getattr(c, "rank", 0) or 0) if not getattr(c, "is_empty", True) else 0,
                )
                for c in board.cells
            ]
            hand_u = [str(u) for u in (getattr(state, "hand_units", None) or []) if u]
            deck_u = [str(u) for u in (getattr(state, "deck_units", None) or []) if u]
            arch_str, mask = _rr_core.evaluate_archetype_state_py(hand_u, deck_u, board_units, override_archetype)
            archetype = DeckArchetype[arch_str]
            protected = {board.cells[i].label for i in range(15) if mask & (1 << i)}
        else:
            archetype = self.detect_archetype(state, override=override_archetype)
            protected = self.find_protected_cells(state, archetype)

        c_tgt = board.get_cell_by_label(tgt_label) if (board and tgt_label) else None

        why = []
        warning = None
        delta = 0.0

        if src_label in protected:
            warning = f"FATAL: destroys protected {archetype.value} keystone at {src_label} (BREAKS PROTECTED)"
            why.append(warning)
            delta -= 25.0

        if tgt_label in protected and merge_kind not in ("dryad_upgrade",):
            warning = f"FATAL: destroys protected {archetype.value} keystone at {tgt_label} (BREAKS PROTECTED)"
            why.append(warning)
            delta -= 25.0

        if merge_kind == "dryad_upgrade" and c_tgt and not getattr(c_tgt, "is_empty", True):
            tgt_norm = self._norm(getattr(c_tgt, "unit_type", ""))
            if tgt_norm in ("inquisitor", "cultist", "monk", "bladedancer", "demonhunter", "genie", "witch", "boreas", "bruiser"):
                why.append(f"+ guaranteed core DPS promotion: upgrades {c_tgt.unit_type} at {tgt_label} to rank {c_tgt.rank + 1}")
                delta += 8.0

        # Inquisitor threshold synergy (only when the action actually alters Inquisitor count)
        if archetype == DeckArchetype.INQUISITOR and board:
            c_src_inq = board.get_cell_by_label(src_label) if src_label else None
            s_norm = self._norm(getattr(c_src_inq, "unit_type", "")) if c_src_inq else self._norm(unit_type)
            t_norm = self._norm(getattr(c_tgt, "unit_type", "")) if c_tgt else ""
            involves_inq = ("inq" in s_norm) or ("inq" in t_norm)
            if merge_kind != "dryad_upgrade" and involves_inq:
                inq_count = sum(1 for _c in board.cells if not _c.is_empty and "inq" in self._norm(getattr(_c, "unit_type", "")))
                if inq_count == 2:
                    if merge_kind == "mime_merge":
                        delta += 15.0
                        why.append("+ ACTIVATES Inquisitors threshold (2 -> 1)")
                    elif merge_kind == "standard":
                        delta -= 12.0
                        why.append("- high risk: standard merge risks dropping Inquisitor count to 0")
                elif inq_count in (1, 4, 7, 10):
                    delta -= 15.0
                    why.append(f"- deactivates Inquisitor bonus (drops from active threshold {inq_count})")

        # Monk horizontal / vertical line protection
        if archetype == DeckArchetype.MONK and board:
            src_c = board.get_cell_by_label(src_label)
            if src_c and "monk" in self._norm(getattr(src_c, "unit_type", "")):
                r, col = src_c.row, src_c.column
                row_monks = sum(1 for _c in board.cells if not _c.is_empty and _c.row == r and "monk" in self._norm(getattr(_c, "unit_type", "")))
                col_monks = sum(1 for _c in board.cells if not _c.is_empty and _c.column == col and "monk" in self._norm(getattr(_c, "unit_type", "")))
                if row_monks >= board.cols:
                    why.append("- breaks completed Monk horizontal line")
                    delta -= 20.0
                if col_monks >= board.rows:
                    why.append("- breaks completed Monk vertical line")
                    delta -= 20.0

        return ArchetypeEvaluation(
            archetype=archetype,
            synergy_score_delta=delta,
            why_reasons=why,
            critical_warning=warning,
        )
