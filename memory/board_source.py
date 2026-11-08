"""Memory-backed board source: same output shape as the vision pipeline.

Wired next to the CV path; nothing here touches the game, it only reads.
"""

from __future__ import annotations

import re
from typing import List, Optional

from game.board import Board
from game.units import DISPLAY_NAMES, unit_slug
from memory.board_reader import BoardMemory, MemUnit


def _word_variants(name: str) -> List[str]:
    """`MageCold` -> `ColdMage`: the game flips word order in a few prefabs."""
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z]*|[a-z]+|\d+", name)
    if len(words) < 2:
        return []
    return ["".join(reversed(words))]


def display_name(type_id: str) -> str:
    raw = str(type_id or "").strip()
    if not raw or raw.startswith("id_"):
        return raw or "UNKNOWN"
    for candidate in (raw, *_word_variants(raw)):
        slug = unit_slug(candidate)
        if slug in DISPLAY_NAMES:
            return DISPLAY_NAMES[slug]
    return raw


class BoardMemorySource:
    """Drop-in replacement for the CV board read.

        src = BoardMemorySource()
        src.connect()
        board = src.update(Board())
    """

    def __init__(self, config=None):
        self.mem = BoardMemory(config) if config else BoardMemory()
        self.last_units: List[MemUnit] = []

    def connect(self) -> None:
        self.mem.connect()

    def read_units(self) -> List[MemUnit]:
        self.last_units = self.mem.read_units()
        return self.last_units

    def update(self, board: Board, clear_empty: bool = True) -> Board:
        units = self.read_units()
        seen = set()
        for u in units:
            idx = u.row * board.cols + u.column
            if 0 <= idx < len(board.cells):
                board.set_cell(
                    idx,
                    display_name(u.type_id),
                    rank=max(1, min(7, int(u.rank))),
                    confidence=1.0,
                    upgrade_level=max(1, int(u.upgrade)),
                )
                board.cells[idx].match_method = "memory"
                seen.add(idx)
        if clear_empty and self.mem.last_ok:
            for idx, cell in enumerate(board.cells):
                if idx not in seen:
                    cell.unit_type = "EMPTY"
                    cell.rank = 0
                    cell.occupied = False
                    cell.match_method = "memory"
        return board

    def snapshot(self) -> str:
        return self.mem.snapshot(display_name)
