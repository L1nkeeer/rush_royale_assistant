"""
Cell representation for Rush Royale 3x5 grid.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from game.units import unit_slug

ROW_LETTERS = ["A", "B", "C", "D", "E"]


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
    # False when the rank was a fallback (e.g. an unreadable memory label).
    # Not serialised: it exists so quality/decisions can tell a read from a guess.
    rank_known: bool = True
    stacks: int = 0  # Sword / Scrapper / charge stacks
    is_targeted: bool = False  # Targeted by boss or debuff
    debuff_type: str = ""  # "assassin", "mage", "priest", etc.
    armor_shred: float = 0.0  # armor reduction inflicted (e.g. 54%) or debuff penalty (-35%)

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

        u1 = unit_slug(self.unit_type)
        u2 = unit_slug(other.unit_type)

        # Hero summons and obstacles (e.g. strawdummy, anvil) cannot be merged.
        # Note: Scrapper's internal Unity prefab is PawnHeroDragon, which maps to "scrapper" and is valid.
        is_obstacle_1 = (u1.startswith("hero") and u1 not in ("scrapper", "herodragon", "dragon", "pawnherodragon")) or u1 in ("strawdummy", "dummy", "anvil")
        is_obstacle_2 = (u2.startswith("hero") and u2 not in ("scrapper", "herodragon", "dragon", "pawnherodragon")) or u2 in ("strawdummy", "dummy", "anvil")
        if is_obstacle_1 or is_obstacle_2:
            return False

        # Wildcards act across ranks per game mechanics, so a rank mismatch
        # must not veto a Scrapper pair before the wildcard check runs.
        # Mirrors ai.merge_policy.RANK_FLEX_WILDCARDS / RANK_LOCKED_WILDCARDS,
        # kept local here to avoid a game -> ai import cycle.  Dryad is NOT
        # rank-flex: it stays a wildcard pair, but only at equal ranks (client
        # string gameplay_error_merge_pawn_level).
        rank_flex = {"scrapper"}
        rank_locked = {"mime", "harlequin", "dryad"}
        any_flex = u1 in rank_flex or u2 in rank_flex

        if not any_flex:
            # Rank-locked wildcards (Mime / Harlequin / Dryad) and plain
            # same-unit merges still require equal ranks, 1..6.
            if self.rank != other.rank:
                return False
            if self.rank < 1 or self.rank >= 7:
                return False

        # Rank range still applies to both cells regardless of wildcard.
        if self.rank < 1 or self.rank >= 7 or other.rank < 1 or other.rank >= 7:
            return False

        if u1 in rank_flex or u2 in rank_flex or u1 in rank_locked or u2 in rank_locked:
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
            "stacks": self.stacks,
            "is_targeted": self.is_targeted,
            "debuff_type": self.debuff_type,
            "armor_shred": round(self.armor_shred, 1),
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
            stacks=data.get("stacks", 0),
            is_targeted=data.get("is_targeted", False),
            debuff_type=data.get("debuff_type", ""),
            armor_shred=float(data.get("armor_shred", 0.0)),
        )
