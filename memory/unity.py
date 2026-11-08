"""Is this managed object still a live Unity view?

Every reader here anchors on an il2cpp object (`GameScreen`, `PawnController`,
`PlayerHandPawn`, ...) and then reads its fields.  That works until the native
object is destroyed, because Unity keeps the *managed* wrapper alive: its strings
and numbers stay readable forever, frozen at the last value before the object
died.  A finished match therefore leaves behind a `GameScreen` that still says
`"Wave 1"` and still shows the mana it had when the match ended.

Measured in one live match, with 1444 `GameScreen` wrappers in the heap:

===============  ==========================================================
578              native pointer is null - the Unity object was destroyed
851              GameObject inactive - prefabs and screens of old matches
1                active, instantiated clone - the match being played
===============  ==========================================================

Reading "the first screen whose wave label is non-empty" picked a *destroyed*
wrapper and reported a frozen mana for minutes.  The reliable test is the native
side of the object:

    managed    + 0x10   ->  native object (0 once Unity destroyed it)
    native     + 0x20   ->  GameObject
    GameObject + 0x50   ->  char* name  ("GameScreen_PVE_Portrait(Clone)")
    GameObject + 0x47   ->  m_IsActive  (1 = active, 0 = prefab / hidden)

The offsets live in `offsets.json` ("unity" block) so a Unity upgrade is a config
change, not a code change.  `active` is reported as ``None`` when the byte cannot
be read at all - callers treat that as "unknown", never as "false", so a build
with a moved offset degrades to the old behaviour instead of going blind.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

# Fallbacks for an older offsets.json; names (not numbers) are configurable.
DEFAULTS: Dict[str, str] = {
    "native_ptr_offset": "0x10",
    "gameobject_offset": "0x20",
    "name_offset": "0x50",
    "active_offset": "0x47",
}

NAME_LIMIT = 128


def spec(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, int]:
    """Numeric offsets for the native side, merged from `cfg["unity"]`."""
    part = (cfg or {}).get("unity") if isinstance(cfg, dict) else None
    part = part if isinstance(part, dict) else {}
    out: Dict[str, int] = {}
    for key, default in DEFAULTS.items():
        raw = part.get(key, default)
        try:
            out[key] = int(str(raw), 0)
        except (TypeError, ValueError):
            out[key] = int(default, 0)
    return out


def _u64(ic: Any, addr: int) -> int:
    if not addr:
        return 0
    try:
        return int(ic.p.u64(addr) or 0)
    except Exception:
        return 0


def _byte(ic: Any, addr: int) -> Optional[int]:
    if not addr:
        return None
    try:
        data = ic.p.read(addr, 1)
    except Exception:
        return None
    return data[0] if data else None


def cstring(ic: Any, addr: int, limit: int = NAME_LIMIT) -> str:
    """UTF-8 C string at `addr`, or "" when it is not readable."""
    if not addr:
        return ""
    try:
        data = ic.p.read(addr, limit)
    except Exception:
        return ""
    raw = bytes(data or b"").split(b"\x00", 1)[0]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""


@dataclass(frozen=True)
class UnityObject:
    """What the native side of a managed object looks like right now."""

    native: int = 0
    gameobject: int = 0
    name: str = ""
    active: Optional[bool] = None

    @property
    def alive(self) -> bool:
        """The native object and its GameObject both exist."""
        return bool(self.native) and bool(self.gameobject)

    @property
    def live(self) -> bool:
        """Alive and not known to be inactive.

        ``active is None`` (unreadable flag) counts as live: refusing to read a
        match because one byte moved would be worse than the old heuristic.
        """
        return self.alive and self.active is not False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "native": self.native,
            "gameobject": self.gameobject,
            "name": self.name,
            "active": self.active,
            "live": self.live,
        }


def inspect(ic: Any, obj: int, cfg: Optional[Dict[str, Any]] = None) -> UnityObject:
    """Walk managed -> native -> GameObject for `obj`.  Never raises."""
    offs = spec(cfg)
    native = _u64(ic, obj + offs["native_ptr_offset"]) if obj else 0
    if not native:
        return UnityObject()
    gameobject = _u64(ic, native + offs["gameobject_offset"])
    if not gameobject:
        return UnityObject(native=native)
    name = cstring(ic, _u64(ic, gameobject + offs["name_offset"]))
    flag = _byte(ic, gameobject + offs["active_offset"])
    return UnityObject(
        native=native,
        gameobject=gameobject,
        name=name,
        active=None if flag is None else bool(flag),
    )


def is_live(ic: Any, obj: int, cfg: Optional[Dict[str, Any]] = None) -> bool:
    """True when `obj` is backed by a living, active Unity object."""
    return inspect(ic, obj, cfg).live


def is_destroyed(ic: Any, obj: int, cfg: Optional[Dict[str, Any]] = None) -> bool:
    """True when the managed wrapper outlived its native object."""
    return not inspect(ic, obj, cfg).alive
