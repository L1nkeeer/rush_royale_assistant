"""
Rush Royale AI Game Assistant - Merge Policy & Rules Engine.
Defines role policies, guard ranks, and merge legality checks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Mapping, Optional, Tuple

from game.units import ANIMATION_ALIASES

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

MAX_MERGE_RANK = 7
ATTACK_SHARE_THRESHOLD = 0.50
DANGER_VETO_LEVEL = 0.80


class Role(str, Enum):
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
    guard_veto: bool = False


RANK_FLEX_WILDCARDS = frozenset({"scrapper", "dragon", "herodragon", "pawnherodragon"})
RANK_LOCKED_WILDCARDS = frozenset({"dryad", "harlequin", "mime"})

_DEFAULT_POLICY = UnitPolicy(role=Role.DPS, guard_rank=5, guard_veto=True)

ROLE_TABLE: Dict[str, UnitPolicy] = {
    "witch": UnitPolicy(role=Role.DPS, guard_rank=5, dryad_priority=1, guard_veto=True),
    "clock": UnitPolicy(role=Role.SUPPORT, guard_rank=2, dryad_priority=0, guard_veto=False),
    "coldmage": UnitPolicy(role=Role.CONTROL, guard_rank=None, dryad_priority=0, guard_veto=False),
    "priestess": UnitPolicy(role=Role.ECONOMY, guard_rank=None, dryad_priority=0, guard_veto=False),
    "vampire": UnitPolicy(role=Role.ECONOMY, guard_rank=None, dryad_priority=0, guard_veto=False),
    "shaman": UnitPolicy(role=Role.SUPPORT, guard_rank=None, dryad_priority=0, guard_veto=False),
    "summoner": UnitPolicy(role=Role.SUPPORT, guard_rank=None, dryad_priority=0, guard_veto=False),
    "knightstatue": UnitPolicy(role=Role.SUPPORT, guard_rank=4, dryad_priority=0, guard_veto=False),
    "chemist": UnitPolicy(role=Role.SUPPORT, guard_rank=None, dryad_priority=0, guard_veto=False),
    "trapper": UnitPolicy(role=Role.CONTROL, guard_rank=None, dryad_priority=0, guard_veto=False),
    "portalkeeper": UnitPolicy(role=Role.SUPPORT, guard_rank=None, dryad_priority=0, guard_veto=False),
    "grindstone": UnitPolicy(role=Role.SUPPORT, guard_rank=None, dryad_priority=0, guard_veto=False),
    "bombardier": UnitPolicy(role=Role.CONTROL, guard_rank=None, dryad_priority=0, guard_veto=False),
    "sharpshooter": UnitPolicy(role=Role.SUPPORT, guard_rank=None, dryad_priority=0, guard_veto=False),
    "dryad": UnitPolicy(role=Role.SPECIAL, guard_rank=None, dryad_priority=1, guard_veto=False),
    "harlequin": UnitPolicy(role=Role.SPECIAL, guard_rank=None, dryad_priority=0, guard_veto=False),
    "mime": UnitPolicy(role=Role.SPECIAL, guard_rank=None, dryad_priority=0, guard_veto=False),
    "scrapper": UnitPolicy(role=Role.SPECIAL, guard_rank=None, dryad_priority=0, guard_veto=False),
    "sword": UnitPolicy(role=Role.SPECIAL, guard_rank=None, dryad_priority=0, guard_veto=False),
    "mysticalsword": UnitPolicy(role=Role.SPECIAL, guard_rank=None, dryad_priority=0, guard_veto=False),
    "demonhunter": UnitPolicy(role=Role.DPS, guard_rank=5, dryad_priority=0, guard_veto=True),
    "inquisitor": UnitPolicy(role=Role.DPS, guard_rank=5, dryad_priority=0, guard_veto=True),
    "cultist": UnitPolicy(role=Role.DPS, guard_rank=5, dryad_priority=0, guard_veto=True),
    "monk": UnitPolicy(role=Role.DPS, guard_rank=5, dryad_priority=0, guard_veto=True),
    "bladedancer": UnitPolicy(role=Role.DPS, guard_rank=5, dryad_priority=0, guard_veto=True),
    "genie": UnitPolicy(role=Role.DPS, guard_rank=3, dryad_priority=1, guard_veto=True),
    "boreas": UnitPolicy(role=Role.DPS, guard_rank=5, dryad_priority=0, guard_veto=True),
    "bruiser": UnitPolicy(role=Role.DPS, guard_rank=5, dryad_priority=0, guard_veto=True),
    "engineer": UnitPolicy(role=Role.DPS, guard_rank=5, dryad_priority=0, guard_veto=True),
}

_UNIT_ALIASES: Dict[str, str] = {
    "clockofpower": "clock",
    "witchdoctor": "shaman",
    "magecold": "coldmage",
    "herodragon": "scrapper",
    "dragon": "scrapper",
    "pawnherodragon": "scrapper",
    "дракончик": "scrapper",
    "дракон": "scrapper",
    "утильщик": "scrapper",
    "скраппер": "scrapper",
    "dance": "bladedancer",
    "blade_dancer": "bladedancer",
    "танцовщица": "bladedancer",
    "танец": "bladedancer",
    "культист": "cultist",
    "монах": "monk",
    "инквизитор": "inquisitor",
    "инк": "inquisitor",
    "дх": "demonhunter",
    "охотник": "demonhunter",
    "охотникнадемонов": "demonhunter",
    "demon_hunter": "demonhunter",
    "дриада": "dryad",
    "арлекин": "harlequin",
    "мим": "mime",
    "джин": "genie",
    "джинн": "genie",
    "призыватель": "summoner",
    "суммонер": "summoner",
    "статуя": "knightstatue",
    "химик": "chemist",
    "траппер": "trapper",
}
for k, v in ANIMATION_ALIASES.items():
    _UNIT_ALIASES.setdefault(k.lower(), v.lower())


_NORM_CACHE: Dict[str, str] = {}


def norm_unit(name: Optional[str]) -> str:
    if not name:
        return ""
    if isinstance(name, str):
        cached = _NORM_CACHE.get(name)
        if cached is not None:
            return cached
        clean = name.strip().lower().replace("_", "").replace("-", "").replace(" ", "")
        res = _UNIT_ALIASES.get(clean, clean)
        if len(_NORM_CACHE) < 4096:
            _NORM_CACHE[name] = res
        return res
    clean = str(name).strip().lower().replace("_", "").replace("-", "").replace(" ", "")
    return _UNIT_ALIASES.get(clean, clean)


def get_policy(unit_name: Optional[str]) -> UnitPolicy:
    key = norm_unit(unit_name)
    return ROLE_TABLE.get(key, _DEFAULT_POLICY)


@dataclass(frozen=True)
class DamageView:
    shares: Mapping[str, float] = field(default_factory=dict)
    known: bool = False
    active_dps_cells: frozenset[str] = field(default_factory=frozenset)

    def share_of(self, cell_label: str) -> Optional[float]:
        return self.shares.get(cell_label)


def damage_view_from_state(state: Any) -> DamageView:
    raw = getattr(state, "pawn_damage", None) or {}
    if not raw:
        return DamageView(shares={}, known=False)

    values = {}
    for lbl, val in raw.items():
        try:
            fv = float(val)
            if fv >= 0.0:
                # Keep explicit zero measurements. Omitting them would make a
                # measured idle pawn indistinguishable from a missing label.
                values[lbl] = fv
        except (TypeError, ValueError):
            pass

    total = sum(values.values())
    if total <= 0.0:
        return DamageView(shares={}, known=False)

    shares = {lbl: val / total for lbl, val in values.items()}
    active = frozenset(lbl for lbl, sh in shares.items() if sh >= 0.20)
    return DamageView(shares=shares, known=True, active_dps_cells=active)


def is_attacking(view: DamageView, cell_label: str) -> bool:
    sh = view.share_of(cell_label)
    return (sh is not None and sh >= 0.20) or (cell_label in view.active_dps_cells)


def copy_surplus(board: Any, unit_type: str) -> int:
    policy = get_policy(unit_type)
    if policy.max_copies is None:
        return 0
    key = norm_unit(unit_type)
    count = sum(
        1 for c in getattr(board, "cells", [])
        if not getattr(c, "is_empty", True) and norm_unit(getattr(c, "unit_type", "")) == key
    )
    return max(0, count - policy.max_copies)


def dryad_bonus(target_cell: Any, view: Optional[DamageView] = None) -> float:
    if target_cell is None:
        return 0.0
    if getattr(target_cell, "is_empty", False):
        return 0.0

    unit_type = getattr(target_cell, "unit_type", None) or (target_cell if isinstance(target_cell, str) else "")
    policy = get_policy(unit_type)
    if policy.role == Role.DPS or policy.dryad_priority > 0:
        return 3.0

    if view is not None:
        lbl = getattr(target_cell, "label", "")
        share = view.share_of(lbl)
        if share is not None and share >= 0.20:
            return 2.5
    return 0.0


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str


def _cell(board: Any, cell_ref: Any) -> Optional[Any]:
    if hasattr(cell_ref, "label"):
        return cell_ref
    if isinstance(cell_ref, str) and hasattr(board, "get_cell_by_label"):
        return board.get_cell_by_label(cell_ref)
    return None


def _guard_veto(src: Any, tgt: Any) -> Optional[Verdict]:
    for cell in (src, tgt):
        u = getattr(cell, "unit_type", "")
        pol = get_policy(u)
        r = int(getattr(cell, "rank", 0) or 0)
        if pol.guard_veto and pol.guard_rank is not None and r >= pol.guard_rank:
            lbl = getattr(cell, "label", "?")
            return Verdict(False, f"guard rank {pol.guard_rank} reached for {u} on {lbl}; not merged")
    return None


def _danger_veto(src: Any, tgt: Any, danger: Optional[float]) -> Optional[Verdict]:
    if danger is None or danger < DANGER_VETO_LEVEL:
        return None
    for cell in (src, tgt):
        u = getattr(cell, "unit_type", "")
        pol = get_policy(u)
        if pol.role == Role.SPECIAL:
            continue
        if pol.role in (Role.DPS, Role.CONTROL):
            lbl = getattr(cell, "label", "?")
            return Verdict(False, f"cannot merge {pol.role.value} {u} on {lbl} at high danger ({danger:.2f})")
    return None


def damage_signature(state: Any) -> Tuple[Any, ...]:
    view = damage_view_from_state(state)
    if not view.known:
        return ("damage", "unknown")
    shares_tuple = tuple(sorted((k, round(v, 2)) for k, v in view.shares.items()))
    return ("damage", "known", shares_tuple)


KNOWN_KINDS = frozenset({"standard", "dryad_upgrade", "harlequin_copy", "scrapper_consume", "dragon_consume", "mime_merge", "portal_swap"})


def check_merge(
    board: Any,
    source_cell: Any,
    target_cell: Any,
    merge_kind: str = "standard",
    view: Optional[DamageView] = None,
    danger: Optional[float] = None,
) -> Verdict:
    src = _cell(board, source_cell)
    tgt = _cell(board, target_cell)
    if not src or not tgt:
        return Verdict(False, "cell outside the board")
    if getattr(src, "is_empty", True) or getattr(tgt, "is_empty", True):
        return Verdict(False, "cell is empty")

    kind = (merge_kind or "standard").lower()
    if kind not in KNOWN_KINDS:
        return Verdict(False, f"unknown merge kind: {merge_kind}")

    src_unit = norm_unit(getattr(src, "unit_type", ""))
    tgt_unit = norm_unit(getattr(tgt, "unit_type", ""))
    src_rank = int(getattr(src, "rank", 0) or 0)
    tgt_rank = int(getattr(tgt, "rank", 0) or 0)
    v_view = view or DamageView()

    # Special case: dragon_consume (food into Flicker dragon)
    if kind == "dragon_consume":
        raw_t = str(getattr(tgt, "unit_type", "")).lower()
        is_dragon_tgt = any(x in raw_t for x in ("dragon", "herodragon", "scrapper")) or tgt_unit == "scrapper"
        if not is_dragon_tgt:
            return Verdict(False, "dragon must be the consume target")
        if src_unit in ("dryad", "harlequin"):
            return Verdict(False, f"cannot sacrifice wildcard {src_unit} to dragon")
        if src_unit == "genie" and src_rank >= 4:
            return Verdict(False, f"cannot feed high rank genie ({src_rank}) to dragon")
        return Verdict(True, "dragon consume")

    # Dryad upgrade
    if kind == "dryad_upgrade":
        if src_unit != "dryad" or tgt_unit == "dryad":
            return Verdict(False, "dryad must be the merge source")
        if not (1 <= src_rank < MAX_MERGE_RANK):
            return Verdict(False, f"dryad rank {src_rank} cannot merge")
        if not (1 <= tgt_rank < MAX_MERGE_RANK):
            return Verdict(False, f"target rank {tgt_rank} cannot be upgraded")
        if src_rank != tgt_rank:
            return Verdict(False, f"same merge rank required ({src_rank} vs {tgt_rank})")
        return Verdict(True, "dryad upgrade")

    # Scrapper consume (supports both Scrapper -> Food and Food -> Scrapper)
    if kind == "scrapper_consume":
        raw_s = str(getattr(src, "unit_type", "")).lower()
        raw_t = str(getattr(tgt, "unit_type", "")).lower()
        s_is_scrapper = src_unit == "scrapper" or any(x in raw_s for x in ("scrapper", "dragon", "herodragon"))
        t_is_scrapper = tgt_unit == "scrapper" or any(x in raw_t for x in ("scrapper", "dragon", "herodragon"))

        if not s_is_scrapper and not t_is_scrapper:
            return Verdict(False, "scrapper must be one of the cells")

        if s_is_scrapper and t_is_scrapper:
            if src_rank == tgt_rank:
                return Verdict(False, "scrapper can only consume lower rank scrapper")
            scrapper_rank = max(src_rank, tgt_rank)
            food_rank = min(src_rank, tgt_rank)
            food_cell = tgt if src_rank > tgt_rank else src
        elif s_is_scrapper:
            scrapper_rank = src_rank
            food_rank = tgt_rank
            food_cell = tgt
        else:
            scrapper_rank = tgt_rank
            food_rank = src_rank
            food_cell = src

        if not (1 <= scrapper_rank < MAX_MERGE_RANK) or not (1 <= food_rank < MAX_MERGE_RANK):
            return Verdict(False, "rank out of merge range")
        if food_rank > scrapper_rank:
            return Verdict(False, f"scrapper rank {scrapper_rank} cannot consume higher rank {food_rank}")

        food_u = norm_unit(getattr(food_cell, "unit_type", ""))
        if food_u in ("dryad", "harlequin"):
            return Verdict(False, f"cannot sacrifice essential wildcard {food_u} to scrapper")

        food_pol = get_policy(food_u)
        if food_pol.guard_veto and food_pol.guard_rank is not None and food_rank >= food_pol.guard_rank:
            return Verdict(False, f"cannot consume guarded {food_u} at rank {food_rank}")

        food_share = v_view.share_of(getattr(food_cell, "label", ""))
        if food_share is not None and food_share >= ATTACK_SHARE_THRESHOLD:
            return Verdict(False, f"attacking {getattr(food_cell, 'label', '?')} deals {int(food_share * 100)}% damage")

        return Verdict(True, "scrapper consume")

    # Harlequin copy
    if kind == "harlequin_copy":
        if src_unit != "harlequin" or tgt_unit == "harlequin":
            return Verdict(False, "harlequin must be the copy source")
        if src_rank != tgt_rank:
            return Verdict(False, f"same merge rank required ({src_rank} vs {tgt_rank})")
        return Verdict(True, "harlequin copy")

    # Portal Keeper swap (any matching rank 1..7)
    if kind == "portal_swap":
        is_pk = src_unit in ("portalkeeper", "portal_keeper") or tgt_unit in ("portalkeeper", "portal_keeper")
        if not is_pk:
            return Verdict(False, "portal_swap requires Portal Keeper")
        if src_rank != tgt_rank or not (1 <= src_rank <= 7):
            return Verdict(False, f"same rank required for portal_swap ({src_rank} vs {tgt_rank})")
        return Verdict(True, "portal keeper swap")

    # Mime wildcard merge
    if kind == "mime_merge" or src_unit == "mime" or tgt_unit == "mime":
        if src_rank != tgt_rank:
            return Verdict(False, f"same merge rank required ({src_rank} vs {tgt_rank})")
        return Verdict(True, "mime merge")

    # Standard merge
    if src_unit != tgt_unit:
        return Verdict(False, f"cannot merge different units ({src_unit} vs {tgt_unit})")
    if src_rank != tgt_rank:
        return Verdict(False, f"same merge rank required ({src_rank} vs {tgt_rank})")
    if not (1 <= src_rank < MAX_MERGE_RANK):
        return Verdict(False, f"rank {src_rank} out of merge range")

    v_guard = _guard_veto(src, tgt)
    if v_guard:
        return v_guard

    v_danger = _danger_veto(src, tgt, danger)
    if v_danger:
        return v_danger

    return Verdict(True, "standard merge")
