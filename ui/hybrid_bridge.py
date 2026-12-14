"""
Qt WebChannel bridge between the Python Rush Royale backend (MainWindow)
and the DeadCode/RUSHCODE React UI running inside QWebEngineView.
"""

from __future__ import annotations

import functools
import json
import logging
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from ai.archetypes import ArchetypeEngine
from app.config import BoardCalibration, MergeMode
from app.fast_json import dumps_json
from game.units import unit_slug

if TYPE_CHECKING:
    from ui.main_window import MainWindow

logger = logging.getLogger("HybridBridge")

_ARCHETYPE_TO_RU = {
    "AUTO": "Авто",
    "CULTIST": "Культист",
    "BLADE_DANCER": "Танцовщица",
    "INQUISITOR": "Инквизитор",
    "MONK": "Монах",
    "DEMON_HUNTER": "ДХ",
    "GENERAL": "Универсал",
}
_RU_TO_ARCHETYPE = {v: k for k, v in _ARCHETYPE_TO_RU.items()}

_FARM_TO_WEB = {
    "COOP_CHAPTER_6": "coop_ch6",
    "COOP_ENDLESS": "coop_endless",
    "PVP": "pvp",
}
_WEB_TO_FARM = {v: k for k, v in _FARM_TO_WEB.items()}

_BOARD_SOURCE_TO_WEB = {
    "MEMORY": "memory",
    "CV": "cv",
    "AUTO": "hybrid",
}
_WEB_TO_BOARD_SOURCE = {v: k for k, v in _BOARD_SOURCE_TO_WEB.items()}

_MERGE_MODE_TO_WEB = {
    MergeMode.MANUAL: "manual",
    MergeMode.SEMI_AUTO: "hotkey",
    MergeMode.AUTO: "autopilot",
}
_WEB_TO_MERGE_MODE = {v: k for k, v in _MERGE_MODE_TO_WEB.items()}

_UNIT_LABELS: Dict[str, tuple[str, str]] = {
    "cultist": ("cultist", "Культист"),
    "dryad": ("dryad", "Дриада"),
    "harlequin": ("harlequin", "Арлекин"),
    "scrapper": ("scrapper", "Утильщик"),
    "herodragon": ("scrapper", "Дракончик"),
    "dragon": ("scrapper", "Дракончик"),
    "pawnherodragon": ("scrapper", "Дракончик"),
    "sword": ("sword", "Мечник"),
    "enchantedsword": ("sword", "Мечник"),
    "shaman": ("shaman", "Шаман"),
    "mime": ("harlequin", "Мимик"),
    "demonologist": ("harlequin", "Демонолог"),
    "witch": ("harlequin", "Ведьма"),
    "clock": ("sword", "Часы Власти"),
    "stasis": ("sword", "Стазис"),
    "summoner": ("dryad", "Призыватель"),
    "priestess": ("dryad", "Жрица"),
    "portalkeeper": ("scrapper", "Портал-кипер"),
    "portal_keeper": ("scrapper", "Портал-кипер"),
    "inquisitor": ("cultist", "Инквизитор"),
    "monk": ("cultist", "Монах"),
    "bladedancer": ("cultist", "Танцовщица"),
    "blade_dancer": ("cultist", "Танцовщица"),
    "demonhunter": ("cultist", "Охотник на дем."),
    "demon_hunter": ("cultist", "Охотник на дем."),
    "chemist": ("shaman", "Химик"),
    "trapper": ("shaman", "Траппер"),
    "knightstatue": ("sword", "Статуя рыцаря"),
    "knight_statue": ("sword", "Статуя рыцаря"),
    "boreas": ("cultist", "Борей"),
    "bruiser": ("cultist", "Громила"),
    "banshee": ("cultist", "Банши"),
    "bard": ("cultist", "Бард"),
    "tesla": ("cultist", "Тесла"),
    "treant": ("cultist", "Энт"),
    "corsair": ("cultist", "Корсар"),
    "engineer": ("cultist", "Инженер"),
    "meteor": ("cultist", "Метеор"),
    "frost": ("shaman", "Мороз"),
    "coldmage": ("shaman", "Маг холода"),
    "reaper": ("shaman", "Жнец"),
    "pyrotechnic": ("cultist", "Пиротехник"),
    "executioner": ("cultist", "Палач"),
    "zealot": ("cultist", "Фанатик"),
    "alchemist": ("shaman", "Алхимик"),
    "crystalmancer": ("cultist", "Кристалмансер"),
    "vampire": ("shaman", "Вампир"),
    "redhood": ("cultist", "Кр. Шапочка"),
    "ridinghood": ("cultist", "Кр. Шапочка"),
    "gin": ("cultist", "Джинн"),
    "genie": ("cultist", "Джинн"),
    "robot": ("cultist", "Робот"),
}

_COORD_RE = re.compile(r"\b([A-C][1-5])\b", re.IGNORECASE)


_COORDS: tuple[str, ...] = tuple(
    f"{row}{col + 1}" for row in ("A", "B", "C") for col in range(5)
)
_COORD_INDEX: Dict[str, int] = {coord: idx for idx, coord in enumerate(_COORDS)}


@functools.lru_cache(maxsize=256)
def _map_unit(raw_unit: str) -> tuple[str, str]:
    raw_low = (raw_unit or "").strip().lower()
    if "dragon" in raw_low:
        return _UNIT_LABELS["herodragon"]
    slug = unit_slug(raw_unit or "")
    if not slug or slug in ("empty", "none", "unknown"):
        return ("empty", "Пусто")
    if slug in _UNIT_LABELS:
        return _UNIT_LABELS[slug]
    for key, pair in _UNIT_LABELS.items():
        if key in slug:
            return pair
    # Keep unknown valid pawn visually distinct using cultist tint with real name
    clean_name = raw_unit.strip() or slug
    return ("cultist", clean_name)


def _parse_timer_seconds(time_left: str) -> int:
    text = str(time_left or "").strip()
    if ":" in text:
        parts = text.split(":", 1)
        try:
            return max(0, int(parts[0]) * 60 + int(parts[1]))
        except ValueError:
            return 0
    try:
        return max(0, int(float(text)))
    except ValueError:
        return 0


def _arrow_kind(from_unit: str) -> str:
    slug = unit_slug(from_unit or "")
    if "dryad" in slug:
        return "dryad"
    if "harlequin" in slug or "mime" in slug:
        return "harlequin"
    if "scrapper" in slug or "dragon" in slug:
        return "scrapper"
    if "shaman" in slug:
        return "shaman"
    return "standard"


class HybridBridge(QObject):
    """QWebChannel object exposed to JS as `channel.objects.rushcodeBridge`."""

    snapshotUpdated = pyqtSignal(str)
    toastMessage = pyqtSignal(str)
    noticeRequested = pyqtSignal(str)

    def __init__(self, main_window: MainWindow, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._mw = main_window
        self._feed: deque[Dict[str, Any]] = deque(maxlen=40)
        self._recent_notices: deque[Dict[str, Any]] = deque(maxlen=20)
        self._error_count: int = 0
        self._dps_history: deque[int] = deque([0] * 10, maxlen=10)
        self._threat_history: deque[int] = deque([0] * 10, maxlen=10)
        self._agreement_history: deque[int] = deque([0] * 10, maxlen=10)
        self._last_hist_sec: int = 0
        self._active_calib_label: str = "По умолчанию"
        self._active_config_id: str = ""
        self._archetype_engine = ArchetypeEngine()
        self._arch_cache_key: Optional[tuple] = None
        self._arch_cache_val: tuple[list[str], str] = ([], "")

    def _list_windows(self) -> List[Dict[str, Any]]:
        cap = getattr(getattr(self._mw, "recorder", None), "capture", None)
        if cap is None or not hasattr(cap, "list_available_windows"):
            return []
        try:
            raw = cap.list_available_windows()
        except Exception:
            return []
        out: List[Dict[str, Any]] = []
        assistant_hwnd = int(getattr(cap, "assistant_hwnd", 0) or 0)
        for w in raw[:30]:
            proc = str(w.get("process", "") or "")
            title = str(w.get("title", "") or "")
            hwnd = int(w.get("hwnd", 0) or 0)
            if assistant_hwnd and hwnd == assistant_hwnd:
                continue
            title_l = title.lower()
            is_game = bool(
                cap.matches_target_process(proc)
                or ("rush royale" in title_l and "assistant" not in title_l and "rushcode" not in title_l)
            )
            out.append(
                {
                    "id": str(hwnd),
                    "hwnd": hwnd,
                    "title": title,
                    "exe": proc,
                    "pid": int(w.get("pid", 0) or 0),
                    "res": f"{int(w.get('width', 0) or 0)}×{int(w.get('height', 0) or 0)}",
                    "isGame": is_game,
                }
            )
        return out

    def _profiles_dir(self) -> Path:
        return Path(self._mw.config.data_dir) / "ui_profiles"

    def _list_saved_profiles(self) -> List[Dict[str, str]]:
        pdir = self._profiles_dir()
        if not pdir.is_dir():
            return []
        out: List[Dict[str, str]] = []
        try:
            files = sorted(pdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            for f in files[:20]:
                try:
                    raw = json.loads(f.read_text(encoding="utf-8"))
                    out.append(
                        {
                            "id": f.stem,
                            "name": str(raw.get("name", f.stem)),
                            "updated": str(raw.get("updated", "")),
                        }
                    )
                except Exception:
                    continue
        except Exception:
            return []
        return out

    def push_feed_event(
        self,
        text: str,
        detail: str = "",
        event_type: str = "system",
        actor: str = "Система",
    ) -> None:
        """Records a real action/event entry for the Analytics room feed."""
        if not text:
            return
        state = getattr(self._mw, "latest_game_state", None)
        wave_num = 0
        if state is not None and state.wave is not None:
            try:
                wave_num = int(float(state.wave))
            except (TypeError, ValueError):
                wave_num = 0
        self._feed.appendleft(
            {
                "id": f"py-{int(time.time() * 1000)}-{len(self._feed)}",
                "time": time.strftime("%H:%M:%S"),
                "wave": wave_num,
                "type": event_type,
                "actor": actor,
                "text": str(text)[:140],
                "detail": str(detail)[:160],
            }
        )

    def notify_window_state(self) -> None:
        """Pushes an immediate snapshot when maximize/restore state changes."""
        self.emit_snapshot(include_config=False)

    def emit_snapshot(self, include_config: bool = False) -> None:
        try:
            payload = self.build_snapshot(include_config=include_config)
            self.snapshotUpdated.emit(dumps_json(payload))
        except Exception:
            logger.debug("Failed to emit hybrid snapshot", exc_info=True)

    def emit_notice(self, notice: Dict[str, Any]) -> None:
        """Pushes a structured RUSHCODE modal notice to the React UI."""
        try:
            level = str(notice.get("level", "info") or "info").lower()
            if level not in ("error", "warning", "info", "success"):
                level = "info"
            payload: Dict[str, Any] = {
                "id": str(notice.get("id") or f"notice-{int(time.time() * 1000)}-{len(self._recent_notices)}"),
                "code": str(notice.get("code") or "SYSTEM_NOTICE"),
                "level": level,
                "titleRu": str(notice.get("titleRu") or "Системное уведомление"),
                "titleEn": str(notice.get("titleEn") or "System Notice"),
                "messageRu": str(notice.get("messageRu") or ""),
                "messageEn": str(notice.get("messageEn") or notice.get("messageRu") or ""),
                "detail": str(notice.get("detail") or ""),
                "actions": list(notice.get("actions") or [{"id": "dismiss", "labelRu": "Закрыть", "labelEn": "Close", "variant": "primary"}]),
                "timestamp": time.strftime("%H:%M:%S"),
            }
            if level in ("error", "warning"):
                self._error_count += 1
            self._recent_notices.appendleft(payload)
            feed_title = str(notice.get("feedTitle") or payload["titleRu"])
            feed_detail = str(notice.get("messageRu") or payload["detail"])
            self.push_feed_event(feed_title, feed_detail, "system")
            self.noticeRequested.emit(dumps_json(payload))
        except Exception:
            logger.debug("Failed to emit hybrid notice", exc_info=True)

    @pyqtSlot(result=str)
    def getInitialState(self) -> str:
        payload = self.build_snapshot(include_config=True)
        return dumps_json(payload)

    @pyqtSlot(str, str)
    def dispatchCommand(self, action: str, payload_json: str) -> None:
        try:
            data = json.loads(payload_json) if payload_json else {}
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}

        mw = self._mw
        cfg = mw.config

        try:
            if action == "set_session_state":
                target = str(data.get("sessionState", "paused"))
                if target == "running":
                    if mw.recorder.is_paused:
                        mw._resume_recording()
                    elif not mw.recorder.is_running:
                        cap = getattr(mw.recorder, "capture", None)
                        if not getattr(cfg, "is_mock", False) and cap is not None:
                            if not getattr(cap, "target_hwnd", 0) and hasattr(cap, "auto_bind_game_window"):
                                cap.auto_bind_game_window()
                        mw._start_recording()
                    else:
                        if hasattr(mw, "in_game_overlay"):
                            mw.in_game_overlay.set_session_active(True)
                        mw.update_in_game_overlay()
                elif target == "paused":
                    if mw.recorder.is_running and not mw.recorder.is_paused:
                        mw._pause_recording()
                elif target == "stopped":
                    if mw.recorder.is_running:
                        mw._stop_recording()
                self.push_feed_event(f"Сессия переведена в: {target}", "Ручное управление", "system")
                self.emit_snapshot(include_config=False)

            elif action == "refresh_windows":
                self.emit_snapshot(include_config=True)

            elif action == "bind_window":
                hwnd = int(data.get("hwnd", 0) or 0)
                cap = getattr(mw.recorder, "capture", None)
                if cap is not None and hasattr(cap, "bind_window_by_hwnd"):
                    ok = cap.bind_window_by_hwnd(hwnd)
                    if ok:
                        mw._update_real_game_pipeline_state()
                        if hasattr(mw, "in_game_overlay"):
                            mw.in_game_overlay.set_target_hwnd(hwnd)
                        title = str(getattr(cap, "target_window_title", "") or cfg.target_window_title)
                        self.push_feed_event(f"Окно привязано: {title}", f"HWND {hwnd}", "system")
                        self.toastMessage.emit(f"Окно привязано: {title}")
                    else:
                        err = str(getattr(cap, "last_error_message", "") or "Не удалось привязать окно")
                        self.toastMessage.emit(err)
                self.emit_snapshot(include_config=True)

            elif action == "auto_bind_window":
                cap = getattr(mw.recorder, "capture", None)
                if cap is not None and hasattr(cap, "auto_bind_game_window"):
                    ok = cap.auto_bind_game_window()
                    mw._update_real_game_pipeline_state()
                    thwnd = int(getattr(cap, "target_hwnd", 0) or 0)
                    if ok and thwnd and hasattr(mw, "in_game_overlay"):
                        mw.in_game_overlay.set_target_hwnd(thwnd)
                    self.toastMessage.emit(
                        f"Окно найдено: HWND {thwnd}" if ok else "Окно Rush Royale не найдено"
                    )
                self.emit_snapshot(include_config=True)

            elif action == "auto_bind_and_start":
                cap = getattr(mw.recorder, "capture", None)
                ok = False
                if cap is not None and hasattr(cap, "auto_bind_game_window"):
                    ok = cap.auto_bind_game_window()
                    mw._update_real_game_pipeline_state()
                    thwnd = int(getattr(cap, "target_hwnd", 0) or 0)
                    if ok and thwnd and hasattr(mw, "in_game_overlay"):
                        mw.in_game_overlay.set_target_hwnd(thwnd)
                self.emit_snapshot(include_config=True)
                if ok:
                    mw._start_recording()
                else:
                    self.toastMessage.emit("Окно Rush Royale не найдено — запустите игру или выберите окно вручную")

            elif action == "retry_start_recording":
                mw._start_recording()
                self.emit_snapshot(include_config=False)

            elif action == "retry_stop_recording":
                mw._stop_recording()
                self.emit_snapshot(include_config=False)

            elif action == "clear_errors":
                self._error_count = 0
                self.emit_snapshot(include_config=False)

            elif action == "execute_best_move":
                mw._execute_single_merge_now()
                self.push_feed_event("Выполнен рекомендованный ход", "По кнопке / UI", "merge", "Игрок")

            elif action == "summon_pawn":
                mw._execute_single_summon_now()
                self.push_feed_event("Запрошен призыв пешки", "По кнопке / UI", "summon", "Игрок")

            elif action == "emergency_stop":
                mw._emergency_stop_auto_merge()
                self.push_feed_event("АВАРИЙНЫЙ СТОП автоматизации", "Переведено в Ручной", "system")
                self.toastMessage.emit("Аварийный стоп: авто-пилот и авто-фарм остановлены")

            elif action == "set_merge_mode":
                mode = _WEB_TO_MERGE_MODE.get(str(data.get("mergeMode", "manual")), MergeMode.MANUAL)
                mw._apply_merge_mode(mode)
                self.push_feed_event(f"Режим слияния: {mode.value}", "", "system")
                self.emit_snapshot(include_config=False)

            elif action == "set_auto_summon":
                enabled = bool(data.get("enabled", True))
                if hasattr(mw, "chk_auto_summon"):
                    mw.chk_auto_summon.blockSignals(True)
                    mw.chk_auto_summon.setChecked(enabled)
                    mw.chk_auto_summon.blockSignals(False)
                mw._on_auto_summon_toggled(enabled)
                self.emit_snapshot(include_config=False)

            elif action == "set_auto_hero":
                enabled = bool(data.get("enabled", True))
                if hasattr(mw, "chk_auto_hero_ability"):
                    mw.chk_auto_hero_ability.blockSignals(True)
                    mw.chk_auto_hero_ability.setChecked(enabled)
                    mw.chk_auto_hero_ability.blockSignals(False)
                mw._on_auto_hero_ability_toggled(enabled)
                self.emit_snapshot(include_config=False)

            elif action == "set_auto_spell":
                enabled = bool(data.get("enabled", True))
                if hasattr(mw, "chk_auto_battle_spell"):
                    mw.chk_auto_battle_spell.blockSignals(True)
                    mw.chk_auto_battle_spell.setChecked(enabled)
                    mw.chk_auto_battle_spell.blockSignals(False)
                mw._on_auto_battle_spell_toggled(enabled)
                self.emit_snapshot(include_config=False)

            elif action == "set_auto_upgrade":
                cfg.auto_upgrade_enabled = bool(data.get("enabled", True))
                mw.persist_settings()
                self.emit_snapshot(include_config=False)

            elif action == "set_auto_modifier":
                cfg.auto_modifier_enabled = bool(data.get("enabled", True))
                mw.persist_settings()
                self.emit_snapshot(include_config=False)

            elif action == "set_event_barrel":
                cfg.event_barrel_enabled = bool(data.get("enabled", True))
                mw.persist_settings()
                self.emit_snapshot(include_config=False)

            elif action == "set_combat_tuning":
                if "autoUpgradeMaxLevel" in data:
                    cfg.auto_upgrade_max_level = max(1, min(5, int(data["autoUpgradeMaxLevel"])))
                if "upgradeManaReserve" in data:
                    cfg.upgrade_mana_reserve = max(0, min(2000, int(data["upgradeManaReserve"])))
                if "upgradePriority" in data:
                    prio = str(data["upgradePriority"]).strip().lower()
                    if prio in ("dps_only", "selected_slots", "dps_first", "cheapest", "even"):
                        cfg.upgrade_priority = prio
                if "upgradeSlots" in data and isinstance(data["upgradeSlots"], list):
                    cleaned_slots: list[int] = []
                    for item in data["upgradeSlots"]:
                        try:
                            si = int(item)
                            if 0 <= si < 5 and si not in cleaned_slots:
                                cleaned_slots.append(si)
                        except (TypeError, ValueError):
                            continue
                    cfg.upgrade_slots = sorted(cleaned_slots)
                if "heroMinCooldownSec" in data:
                    val = max(3.0, min(60.0, float(data["heroMinCooldownSec"])))
                    cfg.hero_min_cooldown_sec = val
                    if hasattr(mw, "auto_controller"):
                        mw.auto_controller.hero_ability_cooldown_seconds = val
                if "heroTriggerMode" in data:
                    hm = str(data["heroTriggerMode"]).strip().lower()
                    if hm in ("always", "danger_55", "boss_crit"):
                        cfg.hero_trigger_mode = hm
                if "spellThreatThreshold" in data:
                    cfg.spell_threat_threshold_pct = max(0, min(95, int(data["spellThreatThreshold"])))
                if "eventBarrelCooldownSec" in data:
                    cfg.event_barrel_cooldown_sec = max(1.5, min(15.0, float(data["eventBarrelCooldownSec"])))
                if "eventBarrelFullDelaySec" in data:
                    cfg.event_barrel_full_delay_sec = max(0.5, min(6.0, float(data["eventBarrelFullDelaySec"])))
                if "summonCooldownSec" in data:
                    sc = max(0.3, min(4.0, float(data["summonCooldownSec"])))
                    cfg.summon_cooldown_sec = sc
                    if hasattr(mw, "auto_controller"):
                        mw.auto_controller.summon_cooldown_seconds = sc
                if "minConfidencePct" in data:
                    mc = max(35, min(95, int(data["minConfidencePct"])))
                    cfg.min_confidence_pct = mc
                    if hasattr(mw, "auto_controller"):
                        mw.auto_controller.min_confidence_pct = mc
                mw.persist_settings()

            elif action == "set_deck_archetype":
                arch_ru = str(data.get("archetype", "Авто"))
                arch_code = _RU_TO_ARCHETYPE.get(arch_ru, "AUTO")
                mw.update_deck_archetype(arch_code)
                mw.persist_settings()
                self.push_feed_event(f"Профиль колоды: {arch_ru}", f"Код: {arch_code}", "system")
                self.emit_snapshot(include_config=False)

            elif action == "auto_detect_deck":
                from ai.archetypes import ArchetypeEngine

                state_cur = getattr(mw, "latest_game_state", None)
                detected_slugs = ArchetypeEngine.detect_live_deck(state_cur)
                if detected_slugs:
                    cfg.deck_units = detected_slugs
                mw.update_deck_archetype("AUTO")
                mw.persist_settings()
                det_enum = ArchetypeEngine().detect_archetype(state_cur, override="AUTO")
                det_ru = _ARCHETYPE_TO_RU.get(det_enum.value, "Авто") if detected_slugs else "Авто"
                self.push_feed_event(f"Авто-определение колоды: {det_ru}", ", ".join(detected_slugs), "system")
                self.toastMessage.emit(
                    f"Колода определена: {det_ru} ({len(detected_slugs)} карт)"
                    if detected_slugs
                    else "Режим Авто включён (ожидание карт в памяти)"
                )
                self.emit_snapshot(include_config=True)

            elif action == "set_esp_enabled":
                cfg.in_game_overlay_enabled = bool(data.get("enabled", True))
                mw.update_in_game_overlay()
                mw.persist_settings()
                self.emit_snapshot(include_config=False)

            elif action == "set_esp_layers":
                layers = data.get("layers")
                if isinstance(layers, dict):
                    cfg.in_game_overlay_animated_pulse = bool(
                        layers.get("mergeArrows", cfg.in_game_overlay_animated_pulse)
                    )
                    cfg.in_game_overlay_keystone_aura = bool(
                        layers.get("goldProtection", cfg.in_game_overlay_keystone_aura)
                    )
                    cfg.in_game_overlay_rank_preview = bool(
                        layers.get("nextRank", cfg.in_game_overlay_rank_preview)
                    )
                    cfg.in_game_overlay_dps_enabled = bool(
                        layers.get("cellDps", cfg.in_game_overlay_dps_enabled)
                    )
                    cfg.in_game_overlay_summon_counter = bool(
                        layers.get("summonCounter", cfg.in_game_overlay_summon_counter)
                    )
                    cfg.in_game_overlay_dodge_helper = bool(
                        layers.get("dodgeHelper", cfg.in_game_overlay_dodge_helper)
                    )
                    cfg.in_game_overlay_stacks_enabled = bool(
                        layers.get("stacks", cfg.in_game_overlay_stacks_enabled)
                    )
                    cfg.in_game_overlay_armor_shred = bool(
                        layers.get("armorShred", cfg.in_game_overlay_armor_shred)
                    )
                    cfg.in_game_overlay_boss_threat = bool(
                        layers.get("bossThreat", getattr(cfg, "in_game_overlay_boss_threat", True))
                    )
                    cfg.in_game_overlay_ability_rings = bool(
                        layers.get("abilityRings", getattr(cfg, "in_game_overlay_ability_rings", True))
                    )
                    cfg.in_game_overlay_dps_mvp = bool(
                        layers.get("dpsMvp", getattr(cfg, "in_game_overlay_dps_mvp", True))
                    )
                    cfg.in_game_overlay_mana_progress = bool(
                        layers.get("manaProgress", getattr(cfg, "in_game_overlay_mana_progress", True))
                    )
                    cfg.in_game_overlay_board_pressure = bool(
                        layers.get("boardPressure", getattr(cfg, "in_game_overlay_board_pressure", True))
                    )
                    cfg.in_game_overlay_opponent_hud = bool(
                        layers.get("opponentHud", getattr(cfg, "in_game_overlay_opponent_hud", True))
                    )
                    cfg.in_game_overlay_synergy_links = bool(
                        layers.get("synergyLinks", getattr(cfg, "in_game_overlay_synergy_links", True))
                    )
                    mw.update_in_game_overlay()
                    mw.persist_settings()
                self.emit_snapshot(include_config=False)

            elif action == "set_esp_style":
                if "lineWidth" in data:
                    cfg.in_game_overlay_line_width = max(1, min(12, int(round(float(data["lineWidth"])))))
                if "opacity" in data:
                    cfg.in_game_overlay_opacity = max(0.1, min(1.0, float(data["opacity"]) / 100.0))
                mw.update_in_game_overlay()
                mw.persist_settings()
                self.emit_snapshot(include_config=False)

            elif action == "set_mini_hud":
                visible = bool(data.get("visible", False))
                mw._toggle_mini_hud(visible)
                self.emit_snapshot(include_config=False)

            elif action == "set_farm_running":
                running = bool(data.get("running", False))
                if hasattr(mw, "chk_auto_farm"):
                    mw.chk_auto_farm.blockSignals(True)
                    mw.chk_auto_farm.setChecked(running)
                    mw.chk_auto_farm.blockSignals(False)
                mw._on_auto_farm_toggled(running)
                self.emit_snapshot(include_config=False)

            elif action == "set_farm_mode":
                mode_code = _WEB_TO_FARM.get(str(data.get("farmMode", "coop_ch6")), "COOP_CHAPTER_6")
                if hasattr(mw, "combo_farm_mode"):
                    idx = mw.combo_farm_mode.findData(mode_code)
                    if idx >= 0:
                        mw.combo_farm_mode.setCurrentIndex(idx)
                else:
                    cfg.auto_farm_mode = mode_code
                    if hasattr(mw, "auto_farm"):
                        mw.auto_farm.set_mode(mode_code)
                    mw.persist_settings()

            elif action == "set_farm_limit":
                limit = max(0, min(999, int(data.get("limit", 0))))
                if hasattr(mw, "spin_farm_max_matches"):
                    mw.spin_farm_max_matches.setValue(limit)
                else:
                    mw._on_farm_max_matches_changed(limit)

            elif action == "set_capture_source":
                src = _WEB_TO_BOARD_SOURCE.get(str(data.get("source", "hybrid")), "AUTO")
                mw.set_board_source(src)

            elif action == "set_disable_dxgi":
                disabled = bool(data.get("disabled", False))
                mw.set_capture_backend("PrintWindow" if disabled else "AUTO")

            elif action == "set_hotkeys":
                binds = data.get("moduleBinds")
                if isinstance(binds, dict):
                    if binds.get("LiveArena"):
                        cfg.hotkey_toggle_overlay = str(binds["LiveArena"])
                    if binds.get("AiAdvisor"):
                        cfg.hotkey_single_merge = str(binds["AiAdvisor"])
                    if binds.get("AutoMerge"):
                        cfg.hotkey_auto_merge = str(binds["AutoMerge"])
                    if binds.get("AutoSummon"):
                        cfg.hotkey_single_summon = str(binds["AutoSummon"])
                    if binds.get("HotkeysMap"):
                        cfg.hotkey_emergency_stop = str(binds["HotkeysMap"])
                    mw.update_hotkeys()
                    mw.persist_settings()

            elif action == "set_telegram":
                reinit = False
                if "token" in data:
                    cfg.telegram_bot_token = str(data["token"]).strip()
                    reinit = True
                if "chatId" in data:
                    cfg.telegram_chat_id = str(data["chatId"]).strip()
                    reinit = True
                if "proxy" in data:
                    cfg.telegram_proxy = str(data["proxy"]).strip()
                    reinit = True
                if "notifyMatches" in data:
                    cfg.telegram_notify_victories = bool(data["notifyMatches"])
                if "smartAlerts" in data:
                    cfg.telegram_alerts_enabled = bool(data["smartAlerts"])
                mw.persist_settings()
                if reinit and hasattr(mw, "_init_telegram_service"):
                    mw._init_telegram_service()

            elif action == "test_telegram":
                bot = getattr(mw, "telegram_bot", None)
                if bot is not None and getattr(bot, "is_configured", False):
                    def _send_test() -> None:
                        try:
                            bot.send_message_async("RUSHCODE Desktop: тест подключения успешен.")
                            self.toastMessage.emit("Тест Telegram отправлен")
                        except Exception as exc:
                            self.toastMessage.emit(f"Ошибка Telegram: {exc}")
                    threading.Thread(target=_send_test, daemon=True).start()
                else:
                    self.toastMessage.emit("Сначала укажите токен бота и ID чата")

            elif action == "save_gui_settings":
                current = dict(getattr(cfg, "gui_settings", {}) or {})
                current.update(data)
                cfg.gui_settings = current
                accent = current.get("themeAccent")
                if accent and hasattr(mw, "mini_hud") and hasattr(mw.mini_hud, "set_accent_color"):
                    mw.mini_hud.set_accent_color(str(accent))
                mw.persist_settings()

            elif action == "set_merge_delay":
                delay = max(0.1, min(2.0, float(data.get("delaySec", 0.6))))
                cfg.merge_delay_sec = delay
                if hasattr(mw, "auto_controller"):
                    mw.auto_controller.cooldown_seconds = delay
                mw.persist_settings()

            elif action == "set_preview_debug":
                mode = str(data.get("mode", "off"))
                cfg.display_debug_overlay = mode != "off"
                if hasattr(mw, "preview_widget") and hasattr(mw.preview_widget, "set_debug_overlay"):
                    try:
                        mw.preview_widget.set_debug_overlay(cfg.display_debug_overlay)
                    except Exception:
                        pass
                mw.persist_settings()

            elif action == "set_replay_buffer_cap":
                cap_val = max(100, min(5000, int(data.get("cap", 2000))))
                cfg.rolling_buffer_seconds = round(max(1.0, min(60.0, cap_val / 400.0)), 1)
                current = dict(getattr(cfg, "gui_settings", {}) or {})
                current["replayBufferCap"] = cap_val
                cfg.gui_settings = current
                mw.persist_settings()

            elif action == "select_calib_profile":
                prof_name = str(data.get("profile", "")).strip()
                self._active_calib_label = prof_name or "По умолчанию"
                prof_dict = (getattr(cfg, "calibration_profiles", {}) or {}).get(prof_name)
                if isinstance(prof_dict, dict):
                    cfg.calibration = BoardCalibration.from_dict(prof_dict)
                    det = getattr(getattr(mw, "recorder", None), "detector", None)
                    if det is not None and hasattr(det, "set_calibration"):
                        det.set_calibration(cfg.calibration)
                    mw.persist_settings()
                    self.toastMessage.emit(f"Калибровка переключена: {prof_name}")

            elif action == "save_config_profile":
                safe_id = f"profile-{int(time.time())}"
                arch_ru = _ARCHETYPE_TO_RU.get(getattr(cfg, "deck_archetype", "AUTO"), "Авто")
                name = str(data.get("name") or f"Профиль {arch_ru} ({time.strftime('%H:%M')})")
                pdir = self._profiles_dir()
                pdir.mkdir(parents=True, exist_ok=True)
                payload = {
                    "id": safe_id,
                    "name": name,
                    "updated": time.strftime("%d.%m %H:%M"),
                    "deck_archetype": getattr(cfg, "deck_archetype", "AUTO"),
                    "merge_mode": getattr(cfg, "merge_mode", MergeMode.MANUAL).value,
                    "auto_summon_enabled": bool(getattr(cfg, "auto_summon_enabled", True)),
                    "auto_hero_ability_enabled": bool(getattr(cfg, "auto_hero_ability_enabled", True)),
                    "auto_battle_spell_enabled": bool(getattr(cfg, "auto_battle_spell_enabled", True)),
                    "auto_upgrade_enabled": bool(getattr(cfg, "auto_upgrade_enabled", True)),
                    "auto_modifier_enabled": bool(getattr(cfg, "auto_modifier_enabled", True)),
                    "event_barrel_enabled": bool(getattr(cfg, "event_barrel_enabled", True)),
                    "auto_upgrade_max_level": int(getattr(cfg, "auto_upgrade_max_level", 5) or 5),
                    "upgrade_mana_reserve": int(getattr(cfg, "upgrade_mana_reserve", 0) or 0),
                    "upgrade_priority": str(getattr(cfg, "upgrade_priority", "dps_first") or "dps_first"),
                    "hero_min_cooldown_sec": float(getattr(cfg, "hero_min_cooldown_sec", 15.0) or 15.0),
                    "hero_trigger_mode": str(getattr(cfg, "hero_trigger_mode", "always") or "always"),
                    "spell_threat_threshold_pct": int(getattr(cfg, "spell_threat_threshold_pct", 0) or 0),
                    "event_barrel_cooldown_sec": float(getattr(cfg, "event_barrel_cooldown_sec", 4.0) or 4.0),
                    "event_barrel_full_delay_sec": float(getattr(cfg, "event_barrel_full_delay_sec", 1.5) or 1.5),
                    "summon_cooldown_sec": float(getattr(cfg, "summon_cooldown_sec", 1.0) or 1.0),
                    "min_confidence_pct": int(getattr(cfg, "min_confidence_pct", 60) or 60),
                    "in_game_overlay_enabled": bool(getattr(cfg, "in_game_overlay_enabled", True)),
                    "gui_settings": dict(getattr(cfg, "gui_settings", {}) or {}),
                }
                (pdir / f"{safe_id}.json").write_text(
                    json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                self._active_config_id = safe_id
                self.toastMessage.emit(f"Конфиг сохранён: {name}")
                self.emit_snapshot(include_config=True)

            elif action == "load_config_profile":
                pid = re.sub(r"[^a-zA-Z0-9_-]", "", str(data.get("id", "")))
                pfile = self._profiles_dir() / f"{pid}.json"
                if pfile.is_file():
                    raw = json.loads(pfile.read_text(encoding="utf-8"))
                    mw.update_deck_archetype(str(raw.get("deck_archetype", cfg.deck_archetype)))
                    mm_raw = str(raw.get("merge_mode", cfg.merge_mode.value))
                    try:
                        mw._apply_merge_mode(MergeMode(mm_raw))
                    except Exception:
                        pass
                    cfg.auto_summon_enabled = bool(raw.get("auto_summon_enabled", cfg.auto_summon_enabled))
                    cfg.auto_hero_ability_enabled = bool(raw.get("auto_hero_ability_enabled", cfg.auto_hero_ability_enabled))
                    cfg.auto_battle_spell_enabled = bool(raw.get("auto_battle_spell_enabled", cfg.auto_battle_spell_enabled))
                    cfg.auto_upgrade_enabled = bool(raw.get("auto_upgrade_enabled", getattr(cfg, "auto_upgrade_enabled", True)))
                    cfg.auto_modifier_enabled = bool(raw.get("auto_modifier_enabled", getattr(cfg, "auto_modifier_enabled", True)))
                    cfg.event_barrel_enabled = bool(raw.get("event_barrel_enabled", getattr(cfg, "event_barrel_enabled", True)))
                    cfg.auto_upgrade_max_level = max(1, min(5, int(raw.get("auto_upgrade_max_level", getattr(cfg, "auto_upgrade_max_level", 5)))))
                    cfg.upgrade_mana_reserve = max(0, min(2000, int(raw.get("upgrade_mana_reserve", getattr(cfg, "upgrade_mana_reserve", 0)))))
                    cfg.upgrade_priority = str(raw.get("upgrade_priority", getattr(cfg, "upgrade_priority", "dps_first")))
                    cfg.hero_min_cooldown_sec = max(3.0, min(60.0, float(raw.get("hero_min_cooldown_sec", getattr(cfg, "hero_min_cooldown_sec", 15.0)))))
                    cfg.hero_trigger_mode = str(raw.get("hero_trigger_mode", getattr(cfg, "hero_trigger_mode", "always")))
                    cfg.spell_threat_threshold_pct = max(0, min(95, int(raw.get("spell_threat_threshold_pct", getattr(cfg, "spell_threat_threshold_pct", 0)))))
                    cfg.event_barrel_cooldown_sec = max(1.5, min(15.0, float(raw.get("event_barrel_cooldown_sec", getattr(cfg, "event_barrel_cooldown_sec", 4.0)))))
                    cfg.event_barrel_full_delay_sec = max(0.5, min(6.0, float(raw.get("event_barrel_full_delay_sec", getattr(cfg, "event_barrel_full_delay_sec", 1.5)))))
                    cfg.summon_cooldown_sec = max(0.3, min(4.0, float(raw.get("summon_cooldown_sec", getattr(cfg, "summon_cooldown_sec", 1.0)))))
                    cfg.min_confidence_pct = max(35, min(95, int(raw.get("min_confidence_pct", getattr(cfg, "min_confidence_pct", 60)))))
                    if hasattr(mw, "auto_controller"):
                        mw.auto_controller.hero_ability_cooldown_seconds = cfg.hero_min_cooldown_sec
                        mw.auto_controller.summon_cooldown_seconds = cfg.summon_cooldown_sec
                        mw.auto_controller.min_confidence_pct = cfg.min_confidence_pct
                    cfg.in_game_overlay_enabled = bool(raw.get("in_game_overlay_enabled", cfg.in_game_overlay_enabled))
                    if isinstance(raw.get("gui_settings"), dict):
                        cfg.gui_settings = dict(raw["gui_settings"])
                        accent = cfg.gui_settings.get("themeAccent")
                        if accent and hasattr(mw, "mini_hud") and hasattr(mw.mini_hud, "set_accent_color"):
                            mw.mini_hud.set_accent_color(str(accent))
                    mw.update_in_game_overlay()
                    mw.persist_settings()
                    self._active_config_id = pid
                    self.toastMessage.emit(f"Загружен конфиг: {raw.get('name', pid)}")
                    self.emit_snapshot(include_config=True)

            elif action == "open_calibration":
                mw._open_calibration()
            elif action == "open_window_picker":
                mw._open_window_picker()
            elif action == "open_autolabel":
                mw._open_autolabel()
            elif action == "open_replay":
                mw._open_replay()
            elif action == "open_asset_scanner":
                mw._open_asset_scanner()
            elif action == "train_ai":
                mw._train_ai_from_replays()
            elif action == "capture_snapshot":
                mw._capture_dataset_snapshot()
            elif action == "save_raw_frame":
                mw._save_raw_frame()
        except Exception as exc:
            logger.exception("Error dispatching hybrid UI command %s: %s", action, exc)
            self.toastMessage.emit(f"Ошибка команды {action}: {exc}")

    @pyqtSlot()
    def windowMinimize(self) -> None:
        self._mw.showMinimized()

    @pyqtSlot()
    def windowToggleMaximize(self) -> None:
        self._mw._toggle_maximize()
        self.notify_window_state()

    @pyqtSlot()
    def windowClose(self) -> None:
        self._mw.close()

    @pyqtSlot()
    def startWindowDrag(self) -> None:
        mw = self._mw
        if mw.isMaximized():
            return
        handle = mw.windowHandle()
        if handle is not None and hasattr(handle, "startSystemMove"):
            handle.startSystemMove()

    def _build_farm_stats_payload(self, farm: Any, current_wave: int, elapsed_sec: int) -> Dict[str, Any]:
        raw = farm.get_stats(current_wave=current_wave) if (farm is not None and hasattr(farm, "get_stats")) else None
        if isinstance(raw, dict):
            return {
                "battles": int(raw.get("battles", 0) or 0),
                "wins": int(raw.get("wins", 0) or 0),
                "gold": int(raw.get("gold", 0) or 0),
                "avgWave": float(raw.get("avgWave", 0.0) or 0.0),
                "wavesCleared": int(raw.get("wavesCleared", 0) or 0),
                "endlessMin": float(raw.get("endlessMin", 0.0) or 0.0),
                "elapsedMin": int(raw.get("elapsedMin", elapsed_sec // 60) or 0),
            }
        endless_sec = float(getattr(farm, "endless_time_sec", 0.0) or 0.0) if farm else 0.0
        return {
            "battles": int(getattr(farm, "matches_played", 0) or 0) if farm else 0,
            "wins": int(getattr(farm, "matches_won", 0) or 0) if farm else 0,
            "gold": 0,
            "avgWave": float(current_wave),
            "wavesCleared": int(getattr(farm, "total_waves_cleared", 0) or 0) if farm else 0,
            "endlessMin": round(endless_sec / 60.0, 1),
            "elapsedMin": elapsed_sec // 60,
        }

    def build_snapshot(self, include_config: bool = False) -> Dict[str, Any]:
        mw = self._mw
        cfg = mw.config
        rec = getattr(mw, "recorder", None)
        state = getattr(mw, "latest_game_state", None)

        is_running = bool(rec and getattr(rec, "is_running", False))
        is_paused = bool(rec and getattr(rec, "is_paused", False))
        if is_running and not is_paused:
            session_state = "running"
        elif is_running and is_paused:
            session_state = "paused"
        else:
            session_state = "stopped"

        danger_pct = 0
        if state is not None and getattr(state, "danger_known", False) and state.danger_level is not None:
            danger_pct = max(0, min(100, int(round(float(state.danger_level) * 100))))

        merge_mode_str = _MERGE_MODE_TO_WEB.get(
            getattr(cfg, "merge_mode", MergeMode.MANUAL), "manual"
        )
        if not is_running:
            scenario = "idle"
        elif danger_pct >= 70:
            scenario = "threat"
        elif merge_mode_str == "autopilot":
            scenario = "autopilot"
        else:
            scenario = "recording"

        # Honest connection label
        fps_val = int(round(float(getattr(mw, "preview_fps", 0.0) or 0.0)))
        if not is_running:
            conn_label = "ожидание запуска"
        elif getattr(cfg, "is_mock", False):
            conn_label = f"Mock · {fps_val} FPS" if fps_val > 0 else "Mock · активен"
        else:
            thwnd = getattr(getattr(rec, "capture", None), "target_hwnd", 0) if rec else 0
            if thwnd:
                conn_label = f"WinRR.exe · {fps_val} FPS" if fps_val > 0 else "WinRR.exe · подключено"
            else:
                conn_label = "окно не в сети"

        # Map 15 board cells (A1..C5)
        board_out: List[Dict[str, Any]] = []
        total_board_dps = 0
        pawn_damage = getattr(state, "pawn_damage", {}) if state is not None else {}
        pawn_stacks = getattr(state, "pawn_stacks", {}) if state is not None else {}

        board_cells = None
        if state is not None:
            board_obj = getattr(state, "board", None)
            if board_obj is not None:
                board_cells = getattr(board_obj, "cells", None)
        cells_by_coord: Dict[str, Any] = {}
        standard_layout = False
        board_sig: Optional[tuple] = None
        if board_cells is not None and len(board_cells) == 15:
            c0 = board_cells[0]
            standard_layout = getattr(c0, "row", -1) == 0 and getattr(c0, "column", -1) == 0
        if not standard_layout and board_cells:
            for c in board_cells:
                cells_by_coord[getattr(c, "label", "")] = c
            board_sig = tuple(
                (str(getattr(c, "unit_type", "") or ""), int(getattr(c, "rank", 0) or 0))
                if not getattr(c, "is_empty", True)
                else ("", 0)
                for c in board_cells
            )

        sig_parts: List[tuple[str, int]] = []
        for r in range(3):
            for col in range(5):
                coord = _COORDS[r * 5 + col]
                c = board_cells[r * 5 + col] if standard_layout else cells_by_coord.get(coord)
                if c is None or getattr(c, "is_empty", True):
                    if standard_layout:
                        sig_parts.append(("", 0))
                    board_out.append(
                        {
                            "coord": coord,
                            "row": r,
                            "col": col,
                            "unit": "empty",
                            "name": "Пусто",
                            "rank": 0,
                            "dps": 0,
                            "confidence": 100,
                        }
                    )
                else:
                    raw_unit_text = str(getattr(c, "unit_type", "") or "").strip().lower()
                    raw_slug = "herodragon" if "dragon" in raw_unit_text else unit_slug(raw_unit_text)
                    u_kind, u_name = _map_unit(raw_unit_text)
                    dps_val = int(round(float(pawn_damage.get(coord, 0) or 0)))
                    total_board_dps += dps_val
                    stacks_val = int(pawn_stacks.get(coord, getattr(c, "stacks", 0)) or 0)
                    rank_val = int(getattr(c, "rank", 1) or 1)
                    if standard_layout:
                        sig_parts.append((raw_unit_text, rank_val))
                    cell_dict: Dict[str, Any] = {
                        "coord": coord,
                        "row": r,
                        "col": col,
                        "unit": u_kind,
                        "slug": raw_slug or u_kind,
                        "name": u_name,
                        "rank": rank_val,
                        "dps": dps_val,
                        "confidence": round(float(getattr(c, "confidence", 0.0) or 0.0) * 100.0, 1),
                        "protected": rank_val >= 3,
                        "bossTarget": bool(getattr(c, "is_targeted", False)),
                    }
                    if stacks_val > 0:
                        cell_dict["stacks"] = stacks_val
                    board_out.append(cell_dict)
        if standard_layout:
            board_sig = tuple(sig_parts)

        damage_rate = getattr(state, "damage_rate", None) if state is not None else None
        if damage_rate is not None and float(damage_rate) > 0:
            total_board_dps = int(round(float(damage_rate)))

        # Map ShadowAI recommendation & ESP arrows (deduplicated symmetric pairs, max 2)
        exp = getattr(mw, "_last_explanation", None)
        recs = list(getattr(mw, "_last_recommendations", []) or [])
        arrows_out: List[Dict[str, Any]] = []
        seen_arrow_pairs: set[frozenset[str]] = set()
        for idx, rec_obj in enumerate(recs[:6]):
            if len(arrows_out) >= 2:
                break
            src = getattr(rec_obj, "from_cell", None) or getattr(rec_obj, "source_cell", None)
            dst = getattr(rec_obj, "to_cell", None) or getattr(rec_obj, "target_cell", None)
            if not (src and dst):
                desc = str(getattr(rec_obj, "description", "") or getattr(rec_obj, "action", "") or "")
                found = _COORD_RE.findall(desc)
                if len(found) >= 2:
                    src, dst = found[0].upper(), found[1].upper()
            if src and dst:
                src_u = str(src).strip().upper()
                dst_u = str(dst).strip().upper()
                if src_u != dst_u:
                    pair_id = frozenset((src_u, dst_u))
                    if pair_id in seen_arrow_pairs:
                        continue
                    seen_arrow_pairs.add(pair_id)
                    from_c = (
                        board_cells[_COORD_INDEX[src_u]]
                        if standard_layout and src_u in _COORD_INDEX
                        else cells_by_coord.get(src_u)
                    )
                    arrows_out.append(
                        {
                            "id": f"py-arr-{idx}",
                            "from": src_u,
                            "to": dst_u,
                            "kind": _arrow_kind(getattr(from_c, "unit_type", "") if from_c else ""),
                            "label": str(getattr(rec_obj, "reason", "") or f"{src_u} → {dst_u}")[:60],
                        }
                    )

        best_title = "Ожидание состояния"
        conf_pct = 0
        reasons: List[str] = ["Ожидаю стабильные данные с поля боя 3×5."]
        alternatives: List[Dict[str, str]] = []
        if exp is not None:
            best_title = str(getattr(exp, "best_action", None) or best_title)
            conf_pct = int(getattr(exp, "confidence_pct", 0) or 0)
            why_pts = list(getattr(exp, "why_points", []) or [])
            if why_pts:
                reasons = [str(x) for x in why_pts[:4]]
            for alt in list(getattr(exp, "alternatives", []) or [])[:3]:
                if isinstance(alt, dict):
                    alternatives.append(
                        {
                            "label": str(alt.get("action", alt.get("label", ""))),
                            "score": str(alt.get("score", "")),
                        }
                    )
                else:
                    alternatives.append({"label": str(alt), "score": ""})

        # Hero cooldown / readiness
        hero_ready_sec = 0
        if state is not None:
            if getattr(state, "hero_ability_ready", None) is True:
                hero_ready_sec = 0
            elif getattr(state, "my_hero_cooldown_sec", None) is not None:
                hero_ready_sec = max(0, int(round(float(state.my_hero_cooldown_sec))))

        opp_hero = "—"
        if state is not None:
            if getattr(state, "opponent_hero_ready", None) is True:
                opp_hero = "Готов"
            elif getattr(state, "opponent_hero_cooldown_sec", None) is not None:
                opp_hero = f"КД {int(round(float(state.opponent_hero_cooldown_sec)))}с"

        wave_val = 0
        if state is not None and state.wave is not None:
            try:
                wave_val = max(0, int(float(state.wave)))
            except (TypeError, ValueError):
                wave_val = 0

        # Update 1 Hz trend buffers
        now_sec = int(time.time())
        if now_sec != self._last_hist_sec:
            self._last_hist_sec = now_sec
            self._dps_history.append(total_board_dps)
            self._threat_history.append(danger_pct)
            self._agreement_history.append(conf_pct)

        elapsed_sec = 0
        if getattr(mw, "match_start_time", None):
            elapsed_sec = max(0, int(time.time() - float(mw.match_start_time)))
        auto_ctrl = getattr(mw, "auto_controller", None)
        farm = getattr(mw, "auto_farm", None)

        if state is not None:
            arch_key = (
                tuple(getattr(state, "hand_units", None) or ()),
                tuple(getattr(state, "deck_units", None) or ()),
                board_sig,
            )
            if arch_key != self._arch_cache_key:
                live = ArchetypeEngine.detect_live_deck(state)
                arch_ru = ""
                if live:
                    det_arch = self._archetype_engine.detect_archetype(state, override="AUTO")
                    arch_ru = _ARCHETYPE_TO_RU.get(det_arch.value, "Универсал")
                self._arch_cache_key = arch_key
                self._arch_cache_val = (live, arch_ru)
            live_deck_slugs, detected_arch_ru = self._arch_cache_val
        else:
            live_deck_slugs, detected_arch_ru = [], ""
        if not live_deck_slugs:
            live_deck_slugs = [
                unit_slug(str(u))
                for u in (getattr(cfg, "deck_units", []) or [])
                if u and unit_slug(str(u)) not in ("", "empty", "unknown", "none")
            ][:5]
        detected_deck_out = [
            {"slug": s, "name": _map_unit(s)[1]} for s in live_deck_slugs
        ]
        boss_armor_shred = (
            max(0, int(round(float(getattr(state, "boss_armor_broken_pct", 0.0) or 0.0))))
            if state is not None
            else 0
        )

        snap: Dict[str, Any] = {
            "isDesktop": True,
            "windowMaximized": bool(mw.isMaximized()),
            "connectionLabel": conn_label,
            "sessionState": session_state,
            "scenario": scenario,
            "mergeMode": merge_mode_str,
            "detectedDeck": detected_deck_out,
            "detectedArchetype": detected_arch_ru,
            "bossArmorShred": boss_armor_shred,
            "wave": wave_val,
            "waveTimerSec": _parse_timer_seconds(getattr(state, "time_left", "") if state else ""),
            "upcomingBoss": str(getattr(state, "upcoming_boss", "") or "") if state else "",
            "mana": int(getattr(state, "mana", 0) or 0) if state else 0,
            "summonCost": int(getattr(state, "summon_cost", 10) or 10) if state else 10,
            "threatPct": danger_pct,
            "recognitionConf": round(float(getattr(state, "overall_confidence", 0.0) or 0.0) * 100.0, 1)
            if state
            else 0.0,
            "totalDps": total_board_dps,
            "heroReadyInSec": hero_ready_sec,
            "opponentMana": int(getattr(state, "opponent_mana", 0) or 0) if state else 0,
            "opponentHero": opp_hero,
            "enemyHpRatio": 100 if (state and getattr(state, "enemy_hp_total", None)) else 0,
            "board": board_out,
            "arrows": arrows_out,
            "recommendation": {
                "id": "py-live-rec",
                "actionType": "merge" if recs else "hold",
                "title": best_title,
                "confidence": conf_pct,
                "reasons": reasons,
                "alternatives": alternatives,
                "lastMoveEval": {
                    "move": str(getattr(mw, "last_event_text", "Ожидание")),
                    "verdict": "Отлично" if conf_pct >= 80 else "Норма",
                    "agreementPct": conf_pct,
                },
            },
            "feed": list(self._feed),
            "errorsCount": int(self._error_count),
            "lastNotice": self._recent_notices[0] if self._recent_notices else None,
            "dpsHistory": list(self._dps_history),
            "threatHistory": list(self._threat_history),
            "agreementHistory": list(self._agreement_history),
            "matchStats": {
                "durationSec": elapsed_sec,
                "statesCount": int(getattr(rec, "frames_processed", 0) or 0) if rec else 0,
                "actionsCount": int(getattr(auto_ctrl, "total_merges_executed", 0) or 0)
                + int(getattr(auto_ctrl, "total_summons_executed", 0) or 0),
                "mergesCount": int(getattr(auto_ctrl, "total_merges_executed", 0) or 0),
                "upgradesCount": 0,
                "abilitiesCount": 0,
                "replayBuffer": int(getattr(mw, "snapshots_captured_count", 0) or 0),
                "dbQueue": 0,
                "dbErrors": 0,
            },
            "farmRunning": bool(farm and getattr(farm, "enabled", False)),
            "farmStats": self._build_farm_stats_payload(farm, int(wave_val), elapsed_sec),
        }

        if include_config:
            cap = getattr(rec, "capture", None) if rec else None
            bound_hwnd = int(getattr(cap, "target_hwnd", 0) or 0) if cap else 0
            bound_title = str(
                getattr(cap, "target_window_title", "") or getattr(cfg, "target_window_title", "")
            )
            calib_keys = list((getattr(cfg, "calibration_profiles", {}) or {}).keys())
            if self._active_calib_label and self._active_calib_label not in calib_keys:
                calib_keys.insert(0, self._active_calib_label)
            if not calib_keys:
                calib_keys = ["По умолчанию"]

            model_ver = "ShadowAI · готова к обучению"
            db = getattr(mw, "db", None)
            if db is not None and hasattr(db, "get_observation_statistics"):
                try:
                    obs = db.get_observation_statistics() or {}
                    matches_n = int(obs.get("matches", obs.get("total_matches", 0)) or 0)
                    states_n = int(obs.get("states", obs.get("total_states", 0)) or 0)
                    model_ver = f"ShadowAI · {matches_n} матчей · {states_n} сост."
                except Exception:
                    pass

            gui_dict = dict(getattr(cfg, "gui_settings", {}) or {})
            snap.update(
                {
                    "boundHwnd": bound_hwnd,
                    "boundWindowTitle": bound_title,
                    "availableWindows": self._list_windows(),
                    "calibrationProfiles": calib_keys,
                    "calibProfile": self._active_calib_label or calib_keys[0],
                    "mergeDelaySec": round(
                        float(getattr(auto_ctrl, "cooldown_seconds", 0.6) or 0.6), 2
                    ),
                    "previewDebug": "detailed" if getattr(cfg, "display_debug_overlay", True) else "off",
                    "replayBufferCap": int(
                        gui_dict.get("replayBufferCap", 2000) or 2000
                    ),
                    "savedConfigs": self._list_saved_profiles(),
                    "activeConfigId": self._active_config_id,
                    "modelVersion": model_ver,
                    "deckArchetype": _ARCHETYPE_TO_RU.get(
                        getattr(cfg, "deck_archetype", "AUTO"), "Авто"
                    ),
                    "autoSummon": bool(getattr(cfg, "auto_summon_enabled", True)),
                    "autoHero": bool(getattr(cfg, "auto_hero_ability_enabled", True)),
                    "autoSpell": bool(getattr(cfg, "auto_battle_spell_enabled", True)),
                    "autoUpgrade": bool(getattr(cfg, "auto_upgrade_enabled", True)),
                    "autoModifier": bool(getattr(cfg, "auto_modifier_enabled", True)),
                    "eventBarrel": bool(getattr(cfg, "event_barrel_enabled", True)),
                    "autoUpgradeMaxLevel": int(getattr(cfg, "auto_upgrade_max_level", 5) or 5),
                    "upgradeManaReserve": int(getattr(cfg, "upgrade_mana_reserve", 0) or 0),
                    "upgradePriority": str(getattr(cfg, "upgrade_priority", "dps_only") or "dps_only"),
                    "upgradeSlots": [
                        int(s) for s in (getattr(cfg, "upgrade_slots", []) or [])
                        if isinstance(s, int) and 0 <= s < 5
                    ],
                    "heroMinCooldownSec": round(float(getattr(cfg, "hero_min_cooldown_sec", 15.0) or 15.0), 1),
                    "heroTriggerMode": str(getattr(cfg, "hero_trigger_mode", "always") or "always"),
                    "spellThreatThreshold": int(getattr(cfg, "spell_threat_threshold_pct", 0) or 0),
                    "eventBarrelCooldownSec": round(float(getattr(cfg, "event_barrel_cooldown_sec", 4.0) or 4.0), 1),
                    "eventBarrelFullDelaySec": round(float(getattr(cfg, "event_barrel_full_delay_sec", 1.5) or 1.5), 1),
                    "summonCooldownSec": round(float(getattr(auto_ctrl, "summon_cooldown_seconds", getattr(cfg, "summon_cooldown_sec", 1.0)) or 1.0), 2),
                    "minConfidencePct": int(getattr(auto_ctrl, "min_confidence_pct", getattr(cfg, "min_confidence_pct", 60)) or 60),
                    "espEnabled": bool(getattr(cfg, "in_game_overlay_enabled", True)),
                    "espLayers": {
                        "mergeArrows": bool(getattr(cfg, "in_game_overlay_animated_pulse", True)),
                        "goldProtection": bool(getattr(cfg, "in_game_overlay_keystone_aura", True)),
                        "nextRank": bool(getattr(cfg, "in_game_overlay_rank_preview", True)),
                        "cellDps": bool(getattr(cfg, "in_game_overlay_dps_enabled", True)),
                        "summonCounter": bool(getattr(cfg, "in_game_overlay_summon_counter", True)),
                        "dodgeHelper": bool(getattr(cfg, "in_game_overlay_dodge_helper", True)),
                        "stacks": bool(getattr(cfg, "in_game_overlay_stacks_enabled", True)),
                        "armorShred": bool(getattr(cfg, "in_game_overlay_armor_shred", True)),
                        "bossThreat": bool(getattr(cfg, "in_game_overlay_boss_threat", True)),
                        "abilityRings": bool(getattr(cfg, "in_game_overlay_ability_rings", True)),
                        "dpsMvp": bool(getattr(cfg, "in_game_overlay_dps_mvp", True)),
                        "manaProgress": bool(getattr(cfg, "in_game_overlay_mana_progress", True)),
                        "boardPressure": bool(getattr(cfg, "in_game_overlay_board_pressure", True)),
                        "opponentHud": bool(getattr(cfg, "in_game_overlay_opponent_hud", True)),
                        "synergyLinks": bool(getattr(cfg, "in_game_overlay_synergy_links", True)),
                    },
                    "espLineWidth": float(getattr(cfg, "in_game_overlay_line_width", 3)),
                    "espOpacity": int(round(float(getattr(cfg, "in_game_overlay_opacity", 0.85)) * 100)),
                    "miniHudVisible": bool(getattr(cfg, "mini_hud_enabled", False)),
                    "farmMode": _FARM_TO_WEB.get(
                        getattr(cfg, "auto_farm_mode", "COOP_CHAPTER_6"), "coop_ch6"
                    ),
                    "farmBattleLimit": int(getattr(cfg, "auto_farm_max_matches", 0) or 0),
                    "captureSource": _BOARD_SOURCE_TO_WEB.get(
                        getattr(cfg, "board_source", "MEMORY"), "hybrid"
                    ),
                    "disableDxgi": str(getattr(cfg, "capture_backend", "AUTO")).lower() == "printwindow",
                    "tgToken": str(getattr(cfg, "telegram_bot_token", "")),
                    "tgChatId": str(getattr(cfg, "telegram_chat_id", "")),
                    "tgProxy": str(getattr(cfg, "telegram_proxy", "")),
                    "tgNotifyMatches": bool(getattr(cfg, "telegram_notify_victories", True)),
                    "tgSmartAlerts": bool(getattr(cfg, "telegram_alerts_enabled", True)),
                    "guiSettings": gui_dict,
                }
            )
            # Reflect configured hotkeys inside moduleBinds unless customized in gui_settings
            gui_binds = dict(snap["guiSettings"].get("moduleBinds") or {})
            gui_binds.setdefault("LiveArena", str(getattr(cfg, "hotkey_toggle_overlay", "F6")))
            gui_binds.setdefault("AiAdvisor", str(getattr(cfg, "hotkey_single_merge", "F8")))
            gui_binds.setdefault("AutoMerge", str(getattr(cfg, "hotkey_auto_merge", "F9")))
            gui_binds.setdefault("AutoSummon", str(getattr(cfg, "hotkey_single_summon", "F7")))
            gui_binds.setdefault("HotkeysMap", str(getattr(cfg, "hotkey_emergency_stop", "F10")))
            snap["guiSettings"]["moduleBinds"] = gui_binds

        return snap
