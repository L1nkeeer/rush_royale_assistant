"""
Cell representation for Rush Royale 3x5 grid.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple

ROW_LETTERS = ["A", "B", "C"]


@dataclass
class Cell:
    row: int  # 0, 1, 2
    column: int  # 0, 1, 2, 3, 4
    occupied: bool = False
    unit_type: str = "EMPTY"  # e.g., "DemonHunter", "Inquisitor", "Dryad", "Harlequin", "Chemist", "UNKNOWN", "EMPTY"
    rank: int = 0  # 0 if empty, 1..7 (dots/stars)
    upgrade_level: int = 1  # 1..5 mana upgrade level
    confidence: float = 1.0  # 0.0 to 1.0
    bbox: Tuple[int, int, int, int] = (0, 0, 0, 0)  # (x, y, w, h) in pixels
    reference_asset: Optional[str] = None
    match_method: str = "none"
    library_version: str = "v1.0.0-RR"

    @property
    def label(self) -> str:
        """Returns standard notation: A1..C5 (Row Letter + Column Number)."""
        letter = ROW_LETTERS[self.row] if 0 <= self.row < len(ROW_LETTERS) else f"R{self.row}"
        return f"{letter}{self.column + 1}"

    @property
    def is_empty(self) -> bool:
        return not self.occupied or self.unit_type in ("EMPTY", "NONE", "")

    @property
    def is_known(self) -> bool:
        return self.unit_type not in ("UNKNOWN", "?") and self.confidence >= 0.70

    def is_mergeable_with(self, other: Cell) -> bool:
        """
        In Rush Royale, two units are mergeable if:
        1. Both are occupied, known, and not empty.
        2. They are distinct cells.
        3. Both have the same rank (and rank < 7, as rank 7 cannot merge).
        4. Either they are the exact same unit_type, OR one of them is a wildcard (e.g., Harlequin/Mime).
        """
        if self == other:
            return False
        if self.is_empty or other.is_empty:
            return False
        if not self.is_known or not other.is_known:
            return False
        if self.rank != other.rank or self.rank < 1 or self.rank >= 7:
            return False

        # Wildcard / special merger units in Rush Royale:
        # Mime (wildcard merge), Harlequin (copy), Dryad (targeted upgrade), Scrapper (consume)
        wildcards = {"mime", "harlequin", "dryad", "scrapper"}
        u1 = self.unit_type.strip().lower().replace("_", "").replace("-", "")
        u2 = other.unit_type.strip().lower().replace("_", "").replace("-", "")
        if u1 in wildcards or u2 in wildcards:
            return True

        return u1 == u2

    def to_dict(self) -> dict:
        return {
            "row": self.row,
            "column": self.column,
            "label": self.label,
            "occupied": self.occupied,
            "unit_type": self.unit_type,
            "rank": self.rank,
            "upgrade_level": self.upgrade_level,
            "confidence": round(self.confidence, 4),
            "bbox": list(self.bbox),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Cell:
        return cls(
            row=data["row"],
            column=data["column"],
            occupied=data.get("occupied", False),
            unit_type=data.get("unit_type", "EMPTY"),
            rank=data.get("rank", 0),
            upgrade_level=data.get("upgrade_level", 1),
            confidence=data.get("confidence", 1.0),
            bbox=tuple(data.get("bbox", (0, 0, 0, 0))),
        )
