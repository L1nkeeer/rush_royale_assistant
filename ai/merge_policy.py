"""Merge policy: single source of truth for what may be merged and why.

Pure functions, no Qt/UI imports.  Everything here is strategy ("house rules")
unless a rule cites the game mechanics:

- Game mechanics (verified against the client's own strings, 2026-10-30):
  * two same-unit pawns of the same merge rank always merge (the only way to
    upgrade), max merge rank is 7 (rank 8 does not exist);
  * every merge requires EQUAL merge rank.  The client rejects a rank
    mismatch with `gameplay_error_merge_pawn_level`
    ("Возможно объединять пешки одного уровня слияния." / "Only units with the
    same merge level can be merged."), and a different unit with
    `gameplay_error_merge_pawn_type`;
  * Dryad upgrades the unit it is dragged onto by +1 rank and does not attack.
    It follows the same-rank rule: only a Dryad talent (Golden Fairy,
    `pawn_dryad_talent_description_4`) can "increase the merge rank of a Pawn
    of any rank", which proves the base unit cannot;
  * Scrapper absorbs an allied pawn.  Since update 24.0 a talent lets it take
    units BELOW its own rank, so ranks may differ here;
  * Harlequin copies a unit of the SAME merge rank;
  * Mime merges with a unit of the SAME merge rank.
- House rules (owner decisions, 2026-10-30):
  * attacking pawns (DPS role or a damage share >= ATTACK_SHARE_THRESHOLD)
    are not merged once they reached rank 5 (guard rank);
  * under danger, standard merges of attacking/CONTROL pawns are vetoed
    (dryad upgrades stay allowed).

VETO is separate from scoring: a vetoed move never becomes a candidate, and
no score can revive it.  The controller re-runs `check_merge` on the freshest
state before clicking.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Mapping, Optional, Tuple

from game.units import ANIMATION_ALIASES

MAX_MERGE_RANK = 7  # game rule: rank 7 pawns cannot merge further, rank 8 does not exist

# Damage share (relative to the best pawn) at or above which a pawn counts as
# "attacking".  The evaluator already used 0.05 as its "copy deals nothing"
# cut-off, so the policy stays consistent with existing scoring.
ATTACK_SHARE_THRESHOLD = 0.05

# Danger level at which the house rule "do not merge under pressure" kicks in.
DANGER_VETO_LEVEL = 0.5


class Role(Enum):
    DPS = "DPS"
    SUPPORT = "SUPPORT"
    CONTROL = "CONTROL"
    ECONOMY = "ECONOMY"
    SPECIAL = "SPECIAL"


@dataclass(frozen=True)
class UnitPolicy:
    role: Role
    max_copies: Optional[int] = None
    guard_rank: Optional[int] = None
    dryad_priority: int = 0
    # True when guard_rank is a hard veto (owner rule for attackers);
    # False when the guard is expressed through scoring only (e.g. Clock).
    guard_veto: bool = False


# Wildcards that may merge across ranks per game mechanics.  Directional
# legality (scrapper may be either side) is enforced in move_generator /
# auto_controller.  Dryad is NOT here: the base unit needs an equal-rank
# partner, only its Golden Fairy talent lifts that restriction.
RANK_FLEX_WILDCARDS = frozenset({"scrapper"})
# Wildcards that require the same merge rank per game mechanics.
RANK_LOCKED_WILDCARDS = frozenset({"mime", "harlequin"})

_DEFAULT_POLICY = UnitPolicy(role=Role.DPS, guard_rank=5, guard_veto=True)

# Prefab/asset spellings that must resolve to the same policy entry.  The
# client names some pawns after their artwork, not after the unit
# (`PawnMasterDial` is Clock of Power).  `game.units` already owns that mapping
# for the memory/CV readers, so reuse it instead of keeping a second copy that
# can drift; only the localized display name is added here.
_UNIT_ALIASES: Dict[str, str] = {
    **{str(k).strip().lower(): v for k, v in ANIMATION_ALIASES.items()},
    "clockofpower": "clock",
    "дракончик": "scrapper",
    "дракон": "scrapper",
    "утильщик": "scrapper",
    "скраппер": "scrapper",
    "джинн": "genie",
    "джин": "genie",
    "призыватель": "summoner",
    "меч": "sword",
    "дриада": "dryad",
    "арлекин": "harlequin",
}

ROLE_TABLE: Dict[str, UnitPolicy] = {
    # --- Genie Deck (Deck 4) ---
    # Genie: core hyper-carry DPS.
    # Owner rule: R1 and R2 can merge to trigger vortices and stacks;
    # R3 and above must NEVER merge with each other (guard_rank=3, guard_veto=True).
    # Highest Dryad priority (dryad_priority=2) to level up Genie carry to Rank 5-6.
    "genie": UnitPolicy(role=Role.DPS, guard_rank=3, guard_veto=True, dryad_priority=2),
    # Summoner: economy battery. Freely merge at any rank to spawn bonus pawns.
    "summoner": UnitPolicy(role=Role.ECONOMY, guard_rank=None, guard_veto=False),
    # --- Co-op Support deck (Deck 3) ---
    # Witch: confirmed damage unit ("When merging, the Witch curses an
    # opponent's unit in PvP").  Owner rule 2026-10-30: do not merge
    # attackers at rank >= 5.
    "witch": UnitPolicy(role=Role.DPS, guard_rank=5, guard_veto=True, dryad_priority=1),
    # Clock of Power: attack-speed buff/debuff passive, keep high ranks.
    # guard stays scoring-only so two r2 clocks can still upgrade to r3.
    "clock": UnitPolicy(role=Role.SUPPORT, guard_rank=2, guard_veto=False),
    # Cold Mage: crowd control / slow. Owner rule 2026-11-07: no copy limit,
    # merge freely without hoarding copies on the board.
    "coldmage": UnitPolicy(role=Role.CONTROL, max_copies=None),
    # Priestess: economy battery. Owner rule 2026-11-07: merge whenever pairs
    # exist to generate instant mana (no guard rank veto).
    "priestess": UnitPolicy(role=Role.ECONOMY, guard_rank=None, guard_veto=False),
    # Shaman: support boost. Owner rule 2026-11-07: highest priority merge
    # whenever pairs exist (no guard rank veto).
    "shaman": UnitPolicy(role=Role.SUPPORT, guard_rank=None, guard_veto=False),
    # --- special units (game mechanics) ---
    "dryad": UnitPolicy(role=Role.SPECIAL, dryad_priority=1),
    "harlequin": UnitPolicy(role=Role.SPECIAL),
    "mime": UnitPolicy(role=Role.SPECIAL),
    "scrapper": UnitPolicy(role=Role.SPECIAL),
    # Sword / Enchanted Sword: a merge-buff pawn - merging it is the whole
    # point ("Merging a Sword increases the damage of the player's units or
    # reduces the damage of the enemy's units").  SPECIAL keeps it out of the
    # danger/guard vetoes; it never attacks, so no guard rank is needed.
    "sword": UnitPolicy(role=Role.SPECIAL),
    "mysticalsword": UnitPolicy(role=Role.SPECIAL),
    # --- meta damage units (not in the current deck, same owner rule) ---
    "demonhunter": UnitPolicy(role=Role.DPS, guard_rank=5, guard_veto=True),
    "inquisitor": UnitPolicy(role=Role.DPS, guard_rank=5, guard_veto=True),
    "cultist": UnitPolicy(role=Role.DPS, guard_rank=5, guard_veto=True),
    "monk": UnitPolicy(role=Role.DPS, guard_rank=5, guard_veto=True),
    "bladedancer": UnitPolicy(role=Role.DPS, guard_rank=5, guard_veto=True),
}


def norm_unit(unit_type: Optional[str]) -> str:
    """Canonical unit key: case, spaces, '_' and '-' never matter.

    The client, the CV labels and `config.json` spell the same unit in different
    ways ("ColdMage", "cold_mage", "MageCold", "Clock of Power").  Every
    comparison in the AI goes through this function so a spelling difference
    cannot silently disable a policy or a scoring branch.
    """
    key = (
        (unit_type or "")
        .strip()
        .lower()
        .replace("_", "")
        .replace("-", "")
        .replace(" ", "")
    )
    return _UNIT_ALIASES.get(key, key)


def get_policy(unit_type: Optional[str]) -> UnitPolicy:
    """Policy for a unit; unknown units are treated as attackers (conservative)."""
    return ROLE_TABLE.get(norm_unit(unit_type), _DEFAULT_POLICY)


@dataclass(frozen=True)
class DamageView:
    """Per-pawn damage shares plus a flag telling whether any numbers exist."""

    shares: Mapping[str, float] = field(default_factory=dict)
    known: bool = False

    def share_of(self, label: str) -> Optional[float]:
        """Share for a cell label; None when the map has no number for it."""
        if not self.known:
            return None
        return self.shares.get(label)


def damage_view_from_state(state: Any) -> DamageView:
    """Build a DamageView from GameState.pawn_damage (label -> damage).

    An empty map means the memory reader has no numbers at all (CV pipeline /
    mock): `known` stays False and decisions fall back to unit roles.  A
    non-empty map where a fresh pawn has no entry yet reads as 0 - it really
    has not dealt damage yet, which is exactly what the evaluator tests pin.
    """
    raw = getattr(state, "pawn_damage", None) or {}
    if not raw:
        return DamageView(shares={}, known=False)
    values: Dict[str, float] = {}
    for label, value in raw.items():
        try:
            values[str(label)] = float(value or 0.0)
        except (TypeError, ValueError):
            continue
    best = max(values.values(), default=0.0)
    if best <= 0.0:
        # All zeros carry no information: every pawn reads 0 before the first
        # attack, that must not mark anyone as "attacking" or "useless".
        return DamageView(shares={k: 0.0 for k in values}, known=True)
    shares = {label: value / best for label, value in values.items()}
    return DamageView(shares=shares, known=True)


def is_attacking(cell: Any, view: DamageView) -> bool:
    """A pawn is attacking when its damage share reaches the threshold.

    Unknown damage -> decide by role; a unit without a table entry is treated
    as attacking (conservative).
    """
    policy = get_policy(getattr(cell, "unit_type", ""))
    share = view.share_of(getattr(cell, "label", ""))
    if share is not None:
        return share >= ATTACK_SHARE_THRESHOLD
    return policy.role == Role.DPS


def copy_surplus(board: Any, unit_type: str) -> int:
    """How many copies of `unit_type` exceed its max_copies limit (0 if none)."""
    policy = get_policy(unit_type)
    if policy.max_copies is None:
        return 0
    key = norm_unit(unit_type)
    count = sum(
        1
        for c in getattr(board, "cells", [])
        if not getattr(c, "is_empty", True) and norm_unit(getattr(c, "unit_type", "")) == key
    )
    return max(0, count - policy.max_copies)


def dryad_bonus(target_cell: Any, view: DamageView) -> float:
    """+3.0 only when the promotion target is worth it (DPS or dryad priority)."""
    if target_cell is None or getattr(target_cell, "is_empty", True):
        return 0.0
    policy = get_policy(getattr(target_cell, "unit_type", ""))
    if policy.role == Role.DPS or policy.dryad_priority > 0:
        return 3.0
    share = view.share_of(getattr(target_cell, "label", ""))
    if share is not None and share >= ATTACK_SHARE_THRESHOLD:
        return 3.0
    return 0.0


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str = ""


def _cell(board: Any, label: Optional[str]) -> Any:
    if not label:
        return None
    return board.get_cell_by_label(label)


def check_merge(
    board: Any,
    source_cell: Optional[str],
    target_cell: Optional[str],
    merge_kind: str,
    view: DamageView,
    danger: float = 0.0,
) -> Verdict:
    """Policy verdict for a merge move.  Pure and deterministic.

    Game-mechanics legality (rank equality for harlequin/mime, direction for
    dryad, rank ceiling) is enforced here as well as the house-rule vetoes,
    so the generator, the evaluator and the controller all answer through
    this single function.
    """
    src = _cell(board, source_cell)
    tgt = _cell(board, target_cell)
    if src is None or tgt is None:
        return Verdict(False, "cell outside the board")
    if getattr(src, "is_empty", True) or getattr(tgt, "is_empty", True):
        return Verdict(False, "cell is empty")
    kind = (merge_kind or "standard").lower()

    src_unit = norm_unit(getattr(src, "unit_type", ""))
    tgt_unit = norm_unit(getattr(tgt, "unit_type", ""))
    src_rank = int(getattr(src, "rank", 0) or 0)
    tgt_rank = int(getattr(tgt, "rank", 0) or 0)

    # --- R1: dryad is always the source of its own upgrade ---
    if kind == "dryad_upgrade":
        if src_unit != "dryad" or tgt_unit == "dryad":
            return Verdict(False, "dryad must be the merge source")
        if not (1 <= src_rank < MAX_MERGE_RANK):
            return Verdict(False, f"dryad rank {src_rank} cannot merge")
        if not (1 <= tgt_rank < MAX_MERGE_RANK):
            return Verdict(False, f"target rank {tgt_rank} cannot be upgraded")
        # Game rule: the merge itself still needs equal ranks.  The game
        # answers a mismatch with gameplay_error_merge_pawn_level; only the
        # Golden Fairy talent may promote "a Pawn of any rank".
        if src_rank != tgt_rank:
            return Verdict(
                False,
                f"same merge rank required ({src_rank} vs {tgt_rank})",
            )
        return Verdict(True, "dryad upgrade")

    if kind == "scrapper_consume":
        if src_unit != "scrapper":
            return Verdict(False, "scrapper must be the drag source")
        if not (1 <= src_rank < MAX_MERGE_RANK) or not (1 <= tgt_rank < MAX_MERGE_RANK):
            return Verdict(False, "rank out of merge range")

        if tgt_unit == "scrapper":
            if src_rank <= tgt_rank:
                return Verdict(False, "scrapper can only consume lower rank scrapper")
            scrapper_rank = src_rank
            food_rank = tgt_rank
            food_cell = tgt
        else:
            scrapper_rank = src_rank
            food_rank = tgt_rank
            food_cell = tgt

        if food_rank > scrapper_rank:
            return Verdict(
                False,
                f"scrapper rank {scrapper_rank} cannot consume higher rank {food_rank}",
            )

        food_u = norm_unit(getattr(food_cell, "unit_type", ""))
        if food_u in ("dryad", "harlequin"):
            return Verdict(
                False,
                f"cannot sacrifice essential wildcard {food_u} to scrapper",
            )

        # Owner guard: do not feed an attacker that reached the guard rank or deals major damage.
        food_policy = get_policy(getattr(food_cell, "unit_type", ""))
        food_share = view.share_of(getattr(food_cell, "label", ""))
        if food_share is not None and food_share >= 0.5:
            return Verdict(
                False,
                f"attacking {getattr(food_cell, 'label', '?')} deals {int(food_share * 100)}% "
                f"of top damage; cannot feed primary DPS carry",
            )
        if (
            food_policy.guard_veto
            and food_policy.guard_rank is not None
            and food_rank >= food_policy.guard_rank
        ):
            return Verdict(
                False,
                f"attacking {getattr(food_cell, 'label', '?')} at rank "
                f"{food_rank} is protected (guard {food_policy.guard_rank})",
            )
        return Verdict(True, "scrapper consume")

    if kind in ("harlequin_copy", "mime_merge"):
        # Game rule: harlequin copies and mime merges require the same rank.
        if "harlequin" in (src_unit, tgt_unit) and kind == "harlequin_copy":
            src_n = norm_unit(getattr(src, "unit_type", ""))
            if kind == "harlequin_copy" and src_n != "harlequin":
                return Verdict(False, "harlequin must be the merge source")
        if src_rank != tgt_rank:
            return Verdict(False, f"same merge rank required ({src_rank} vs {tgt_rank})")
        if not (1 <= src_rank < MAX_MERGE_RANK):
            return Verdict(False, f"rank {src_rank} cannot merge")
        # Owner guard applies to mime merges as well (they promote the target).
        if kind == "mime_merge":
            verdict = _guard_veto(src, tgt, view)
            if not verdict.allowed:
                return verdict
            verdict = _danger_veto(src, tgt, view, danger)
            if not verdict.allowed:
                return verdict
        return Verdict(True, kind)

    if kind != "standard":
        return Verdict(False, f"unknown merge kind: {kind}")

    # --- standard merge: game mechanics first ---
    if src_unit != tgt_unit:
        return Verdict(False, f"different units ({src_unit or '?'} vs {tgt_unit or '?'})")
    if src_rank != tgt_rank:
        return Verdict(False, f"ranks differ ({src_rank} vs {tgt_rank})")
    if not (1 <= src_rank < MAX_MERGE_RANK):
        return Verdict(False, f"rank {src_rank} cannot merge")

    # --- owner guard: attackers at rank >= guard_rank are not merged ---
    verdict = _guard_veto(src, tgt, view)
    if not verdict.allowed:
        return verdict

    # --- house rule: no standard merges of attacking/CONTROL pawns under danger ---
    # SPECIAL pawns (dryad, scrapper, mime, harlequin, swords) are exempt:
    # `_danger_veto` only looks at DPS/CONTROL roles or attacking pawns.
    verdict = _danger_veto(src, tgt, view, danger)
    if not verdict.allowed:
        return verdict

    return Verdict(True, "standard merge")


def _guard_veto(src: Any, tgt: Any, view: DamageView) -> Verdict:
    for cell in (src, tgt):
        policy = get_policy(getattr(cell, "unit_type", ""))
        if (
            policy.guard_veto
            and policy.guard_rank is not None
            and int(getattr(cell, "rank", 0) or 0) >= policy.guard_rank
            and is_attacking(cell, view)
        ):
            return Verdict(
                False,
                f"attacking {getattr(cell, 'label', '?')} ({getattr(cell, 'unit_type', '?')}) "
                f"at rank {getattr(cell, 'rank', 0)} is not merged (owner rule, guard {policy.guard_rank})",
            )
    return Verdict(True)


def _danger_veto(src: Any, tgt: Any, view: DamageView, danger: float) -> Verdict:
    if danger is None or danger < DANGER_VETO_LEVEL:
        return Verdict(True)
    for cell in (src, tgt):
        policy = get_policy(getattr(cell, "unit_type", ""))
        # SPECIAL pawns are exempt: their merges are utility (dryad promote,
        # scrapper consume, sword buff), never a loss of board damage.
        if policy.role == Role.SPECIAL:
            continue
        if policy.role in (Role.DPS, Role.CONTROL) or is_attacking(cell, view):
            return Verdict(
                False,
                f"danger {danger:.2f}: {getattr(cell, 'label', '?')} "
                f"({policy.role.value}) is not merged under pressure",
            )
    return Verdict(True)


def damage_signature(state: Any) -> Tuple[Any, ...]:
    """Cache-key component for per-pawn damage.

    Board hash already covers danger_level, so only damage goes here.  Shares
    are rounded to 10% so tiny DPS jitter does not invalidate the cache every
    frame; the `known` flag distinguishes "no numbers" from "all zeros".
    """
    view = damage_view_from_state(state)
    if not view.known:
        return ("damage", "unknown")
    rounded = tuple(sorted((label, round(share, 1)) for label, share in view.shares.items()))
    return ("damage", "known", rounded)
