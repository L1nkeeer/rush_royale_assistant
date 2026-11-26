"""
Board representation for Rush Royale (3 rows x 5 columns = 15 cells).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from game.cell import Cell, ROW_LETTERS


@dataclass
class Board:
    rows: int = 3
    cols: int = 5
    cells: List[Cell] = field(default_factory=list)

    def __post_init__(self):
        if not self.cells:
            self.cells = [
                Cell(row=r, column=c)
                for r in range(self.rows)
                for c in range(self.cols)
            ]

    @property
    def total_cells(self) -> int:
        return self.rows * self.cols

    def set_cell(
        self,
        idx: int,
        unit_type: str,
        rank: int = 1,
        confidence: float = 1.0,
        upgrade_level: int = 1,
    ) -> None:
        if 0 <= idx < len(self.cells):
            cell = self.cells[idx]
            cell.unit_type = unit_type
            cell.rank = rank
            cell.confidence = confidence
            cell.upgrade_level = upgrade_level
            cell.occupied = unit_type not in ("EMPTY", "NONE", "") and rank > 0

    def get_cell(self, row: int, col: int) -> Optional[Cell]:
        if 0 <= row < self.rows and 0 <= col < self.cols:
            idx = row * self.cols + col
            if idx < len(self.cells):
                return self.cells[idx]
        return None

    def get_cell_by_label(self, label: str) -> Optional[Cell]:
        if not label or not isinstance(label, str):
            return None
        label = label.strip().upper()
        if len(label) < 2:
            return None
        row_char = label[0]
        try:
            col_idx = int(label[1:]) - 1
            if col_idx >= 0 and row_char in ROW_LETTERS:
                row_idx = ROW_LETTERS.index(row_char)
                return self.get_cell(row_idx, col_idx)
        except ValueError:
            pass
        return None

    @property
    def occupied_count(self) -> int:
        return sum(1 for c in self.cells if c.occupied and not c.is_empty)

    @property
    def free_cells(self) -> List[Cell]:
        return [c for c in self.cells if c.is_empty]

    @property
    def free_cells_count(self) -> int:
        return len(self.free_cells)

    def find_available_merges(self) -> List[Tuple[Cell, Cell]]:
        """
        Finds all unordered pairs of cells that can be merged together.
        Returns a list of tuples (cell_a, cell_b) where cell_a.label < cell_b.label.
        """
        merges = []
        occupied = [c for c in self.cells if not c.is_empty and c.is_known and c.rank < 7]
        n = len(occupied)
        for i in range(n):
            for j in range(i + 1, n):
                c1 = occupied[i]
                c2 = occupied[j]
                if c1.is_mergeable_with(c2):
                    merges.append((c1, c2))
        return merges

    def get_adjacent_cells(self, cell: Cell) -> List[Cell]:
        """Returns orthogonal neighbors (Up, Down, Left, Right) within board bounds."""
        neighbors = []
        for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
            neighbor = self.get_cell(cell.row + dr, cell.column + dc)
            if neighbor is not None:
                neighbors.append(neighbor)
        return neighbors

    def get_diagonal_cells(self, cell: Cell) -> List[Cell]:
        """Returns 4 diagonal neighbors within board bounds."""
        diagonals = []
        for dr, dc in [(-1, -1), (-1, 1), (1, -1), (1, 1)]:
            diag = self.get_cell(cell.row + dr, cell.column + dc)
            if diag is not None:
                diagonals.append(diag)
        return diagonals

    def is_corner(self, cell: Cell) -> bool:
        """Returns True if cell is at one of the 4 outer corners (A1, A5, C1, C5)."""
        return cell.row in (0, self.rows - 1) and cell.column in (0, self.cols - 1)

    def is_center_row(self, cell: Cell) -> bool:
        """Returns True if cell is in the middle row (Row B)."""
        return cell.row == 1

    def is_center_cross_candidate(self, cell: Cell) -> bool:
        """
        Returns True if cell can form a full 4-way orthogonal cross (Cultist/Knight Statue).
        """
        return 1 <= cell.row <= max(1, self.rows - 2) and 1 <= cell.column <= max(1, self.cols - 2)

    def count_units_by_type(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for c in self.cells:
            if not c.is_empty:
                counts[c.unit_type] = counts.get(c.unit_type, 0) + 1
        return counts

    def count_ranks(self) -> Dict[int, int]:
        ranks: Dict[int, int] = {}
        for c in self.cells:
            if not c.is_empty and c.rank > 0:
                ranks[c.rank] = ranks.get(c.rank, 0) + 1
        return ranks

    def average_rank(self) -> float:
        occupied = [c for c in self.cells if not c.is_empty and c.rank > 0]
        if not occupied:
            return 0.0
        return sum(c.rank for c in occupied) / len(occupied)

    def to_dict(self) -> dict:
        return {
            "rows": self.rows,
            "cols": self.cols,
            "cells": [c.to_dict() for c in self.cells],
            "occupied_count": self.occupied_count,
            "free_count": self.free_cells_count,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Board:
        cells = [Cell.from_dict(c) for c in data.get("cells", [])]
        return cls(
            rows=data.get("rows", 3),
            cols=data.get("cols", 5),
            cells=cells,
        )

    def ascii_representation(self) -> str:
        """Returns readable terminal/debug layout of the board."""
        lines = []
        header = "  " + "".join(f"   {c + 1}     " for c in range(self.cols))
        sep = "  +" + "+".join("--------" for _ in range(self.cols)) + "+"
        lines.append(header)
        lines.append(sep)
        for r in range(self.rows):
            row_letter = ROW_LETTERS[r] if r < len(ROW_LETTERS) else f"R{r}"
            row_cells = [self.get_cell(r, c) for c in range(self.cols)]
            
            # Line 1: Unit name
            cell_strs = []
            for c in row_cells:
                if c and not c.is_empty:
                    name = (c.unit_type[:6] + "..") if len(c.unit_type) > 8 else c.unit_type
                    cell_strs.append(f"{name:^8}")
                else:
                    cell_strs.append("  ----  ")
            lines.append(f"{row_letter} |" + "|".join(cell_strs) + "|")

            # Line 2: Rank & Confidence
            rank_strs = []
            for c in row_cells:
                if c and not c.is_empty:
                    rank_str = f"R{c.rank} {int(c.confidence*100)}%"
                    rank_strs.append(f"{rank_str:^8}")
                else:
                    rank_strs.append("        ")
            lines.append(f"  |" + "|".join(rank_strs) + "|")
            lines.append("  +--------+--------+--------+--------+--------+")
        return "\n".join(lines)
