"""
Rush Royale AI Game Assistant - Telegram Remote Bot Service.
Standard library only: urllib.request, urllib.error, json, threading, time, uuid.
Zero emojis in messages and UI.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
import uuid
from typing import Callable, List, Optional, Tuple

logger = logging.getLogger("TelegramBot")

_DIRECT_PROXY = "__DIRECT__"
_ENV_PROXY = "__ENV__"

_DECK_ALIASES = {
    "cultist": "CULTIST",
    "культист": "CULTIST",
    "dancer": "BLADE_DANCER",
    "blade_dancer": "BLADE_DANCER",
    "bladedancer": "BLADE_DANCER",
    "танцовщица": "BLADE_DANCER",
    "танец": "BLADE_DANCER",
    "bd": "BLADE_DANCER",
    "monk": "MONK",
    "монах": "MONK",
    "inquisitor": "INQUISITOR",
    "inquis": "INQUISITOR",
    "инквизитор": "INQUISITOR",
    "инк": "INQUISITOR",
    "инкв": "INQUISITOR",
    "dh": "DEMON_HUNTER",
    "demon_hunter": "DEMON_HUNTER",
    "demonhunter": "DEMON_HUNTER",
    "дх": "DEMON_HUNTER",
    "охотник": "DEMON_HUNTER",
    "universal": "GENERAL",
    "general": "GENERAL",
    "универсал": "GENERAL",
    "auto": "AUTO",
    "авто": "AUTO",
    "автовыбор": "AUTO",
    "автоопределение": "AUTO",
}


_FARM_ALIASES = {
    "coop6": "COOP_CHAPTER_6",
    "chapter6": "COOP_CHAPTER_6",
    "chapter_6": "COOP_CHAPTER_6",
    "coop_chapter_6": "COOP_CHAPTER_6",
    "глава6": "COOP_CHAPTER_6",
    "глава_6": "COOP_CHAPTER_6",
    "6": "COOP_CHAPTER_6",
    "endless": "COOP_ENDLESS",
    "coop_endless": "COOP_ENDLESS",
    "бесконечный": "COOP_ENDLESS",
    "беск": "COOP_ENDLESS",
    "pvp": "PVP",
    "пвп": "PVP",
}

_FARM_MODE_LABELS = {
    "COOP_CHAPTER_6": "Кооп: Глава 6",
    "COOP_ENDLESS": "Кооп: Бесконечный",
    "PVP": "PvP: Обычный бой",
}


class TelegramBotService:
    def __init__(
        self,
        bot_token: str = "",
        chat_id: str = "",
        get_status_callback: Optional[Callable[[], str]] = None,
        get_screenshot_callback: Optional[Callable[[], Optional[bytes]]] = None,
        stop_farm_callback: Optional[Callable[[], None]] = None,
        start_farm_callback: Optional[Callable[[], None]] = None,
        single_merge_callback: Optional[Callable[[], None]] = None,
        single_summon_callback: Optional[Callable[[], None]] = None,
        set_deck_archetype_callback: Optional[Callable[[str], None]] = None,
        get_report_callback: Optional[Callable[[], str]] = None,
        set_farm_mode_callback: Optional[Callable[[str], str]] = None,
        on_chat_id_bound: Optional[Callable[[str], None]] = None,
        proxy_url: Optional[str] = "",
        api_base_url: str = "https://api.telegram.org",
    ):
        self.bot_token = (bot_token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self.proxy_url = self._normalize_proxy(proxy_url)
        self.api_base_url = (api_base_url or "https://api.telegram.org").rstrip("/")

        self.get_status_callback = get_status_callback
        self.get_screenshot_callback = get_screenshot_callback
        self.stop_farm_callback = stop_farm_callback
        self.start_farm_callback = start_farm_callback
        self.single_merge_callback = single_merge_callback
        self.single_summon_callback = single_summon_callback
        self.set_deck_archetype_callback = set_deck_archetype_callback
        self.get_report_callback = get_report_callback
        self.set_farm_mode_callback = set_farm_mode_callback
        self.on_chat_id_bound = on_chat_id_bound

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._poll_stop_event = threading.Event()
        self._poll_gen = 0
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_update_id = 0
        self._proxy_cooldown_until = 0.0
        self._retry_after = 0.0

        self.bot_username: str = ""
        self.last_error: str = ""
        self.is_connected: bool = False

    @staticmethod
    def _normalize_proxy(raw: Optional[str]) -> str:
        text = (raw or "").strip()
        if not text:
            return ""
        if "://" not in text:
            return f"http://{text}"
        return text

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token)

    @property
    def is_running(self) -> bool:
        return self._running

    def _get_opener(self, proxy: Optional[str] = None) -> urllib.request.OpenerDirector:
        target_proxy = self.proxy_url if proxy is None else proxy
        if target_proxy == _DIRECT_PROXY:
            return urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if not target_proxy or target_proxy == _ENV_PROXY:
            return urllib.request.build_opener()
        handler = urllib.request.ProxyHandler({"http": target_proxy, "https": target_proxy})
        return urllib.request.build_opener(handler)

    def _proxy_candidates(self) -> List[str]:
        with self._lock:
            explicit = self.proxy_url
            cooldown_until = self._proxy_cooldown_until

        has_env_proxy = False
        try:
            has_env_proxy = bool(urllib.request.getproxies())
        except Exception:
            has_env_proxy = False

        if explicit:
            if time.monotonic() < cooldown_until:
                candidates = [_DIRECT_PROXY, explicit]
            else:
                candidates = [explicit, _DIRECT_PROXY]
            if has_env_proxy:
                candidates.append(_ENV_PROXY)
            return candidates

        candidates = [_ENV_PROXY]
        if has_env_proxy:
            candidates.append(_DIRECT_PROXY)
        return candidates

    def _send_http_request(
        self,
        method: str,
        data: Optional[bytes] = None,
        headers: Optional[dict] = None,
        timeout: float = 15.0,
    ) -> Optional[dict]:
        with self._lock:
            token = self.bot_token
            explicit_proxy = self.proxy_url
        if not token:
            return None

        url = f"{self.api_base_url}/bot{token}/{method}"
        req_headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept": "application/json",
        }
        if headers:
            req_headers.update(headers)

        candidates = self._proxy_candidates()
        last_err = ""

        for pxy in candidates:
            try:
                opener = self._get_opener(pxy)
                req = urllib.request.Request(url, data=data, headers=req_headers)
                with opener.open(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and parsed.get("ok"):
                        with self._lock:
                            self.last_error = ""
                            self.is_connected = True
                            self._retry_after = 0.0
                            if explicit_proxy and pxy != explicit_proxy:
                                self._proxy_cooldown_until = time.monotonic() + 60.0
                            elif explicit_proxy and pxy == explicit_proxy:
                                self._proxy_cooldown_until = 0.0
                        return parsed
                    desc = parsed.get("description", "Telegram API error") if isinstance(parsed, dict) else "Invalid response"
                    with self._lock:
                        self.last_error = str(desc)
                        self.is_connected = False
                    logger.warning("Telegram API %s returned ok=false: %s", method, desc)
                    return None
            except urllib.error.HTTPError as e:
                err_body = ""
                try:
                    err_body = e.read().decode("utf-8", errors="replace")
                except Exception:
                    pass
                desc = f"HTTP {e.code}"
                retry_after = 0.0
                if err_body:
                    try:
                        err_json = json.loads(err_body)
                        if isinstance(err_json, dict):
                            desc = f"HTTP {e.code}: {err_json.get('description', err_body)}"
                            params = err_json.get("parameters") or {}
                            if isinstance(params, dict) and params.get("retry_after"):
                                retry_after = float(params["retry_after"])
                    except Exception:
                        desc = f"HTTP {e.code}: {err_body[:160]}"
                with self._lock:
                    self.last_error = desc
                    self.is_connected = False
                    if e.code == 429 and retry_after > 0:
                        self._retry_after = retry_after
                if 400 <= e.code < 500 and e.code != 429:
                    logger.warning("Telegram API %s rejected request: %s", method, desc)
                    return None
                last_err = desc
                logger.debug("Telegram API %s failed via %r: %s", method, pxy, desc)
            except Exception as e:
                last_err = str(e)
                logger.debug("Telegram API %s failed via %r: %s", method, pxy, e)

        if last_err:
            with self._lock:
                self.last_error = last_err
                self.is_connected = False
        return None

    def _api_request(self, method: str, payload: Optional[dict] = None, timeout: float = 15.0) -> Optional[dict]:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json; charset=utf-8"} if payload is not None else None
        return self._send_http_request(method, data=data, headers=headers, timeout=timeout)

    def test_connection(self) -> Tuple[bool, str]:
        """Verifies the bot token via getMe and returns (ok, display_info)."""
        if not self.bot_token:
            return False, "Токен бота не указан"
        res = self._api_request("getMe", timeout=10.0)
        if res and isinstance(res.get("result"), dict):
            username = str(res["result"].get("username") or "").strip()
            with self._lock:
                self.bot_username = username
            label = f"@{username}" if username else "OK"
            return True, label
        return False, self.last_error or "Не удалось подключиться к api.telegram.org"

    def send_message(
        self,
        text: str,
        chat_id: Optional[str] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[dict] = None,
    ) -> bool:
        target_chat = (chat_id or self.chat_id).strip()
        if not target_chat or not self.bot_token:
            return False
        payload: dict = {"chat_id": target_chat, "text": text}
        if parse_mode is None and any(tag in text for tag in ("<b>", "</b>", "<i>", "</i>", "<code>", "</code>", "<pre>")):
            parse_mode = "HTML"
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        res = self._api_request("sendMessage", payload)
        return res is not None

    def send_message_async(
        self,
        text: str,
        chat_id: Optional[str] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[dict] = None,
    ) -> None:
        """Non-blocking variant of send_message for GUI callbacks."""
        if not self.bot_token or not (chat_id or self.chat_id).strip():
            return
        t = threading.Thread(
            target=self.send_message,
            args=(text, chat_id, parse_mode, reply_markup),
            daemon=True,
            name="TelegramNotify",
        )
        t.start()

    def answer_callback_query(self, callback_query_id: str, text: str = "") -> bool:
        if not callback_query_id or not self.bot_token:
            return False
        payload: dict = {"callback_query_id": str(callback_query_id)}
        if text:
            payload["text"] = text[:180]
        res = self._api_request("answerCallbackQuery", payload, timeout=8.0)
        return res is not None

    @staticmethod
    def _main_menu_keyboard() -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "Статус", "callback_data": "cmd:/status"},
                    {"text": "Скриншот", "callback_data": "cmd:/screen"},
                    {"text": "Отчёт", "callback_data": "cmd:/report"},
                ],
                [
                    {"text": "Старт фарма", "callback_data": "cmd:/resume"},
                    {"text": "Стоп", "callback_data": "cmd:/stop"},
                ],
                [
                    {"text": "Слить", "callback_data": "cmd:/merge"},
                    {"text": "Призыв", "callback_data": "cmd:/summon"},
                ],
                [
                    {"text": "Выбор колоды", "callback_data": "menu:deck"},
                    {"text": "Режим фарма", "callback_data": "menu:farm"},
                ],
            ]
        }

    @staticmethod
    def _deck_keyboard() -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "Культист", "callback_data": "deck:CULTIST"},
                    {"text": "Монах", "callback_data": "deck:MONK"},
                ],
                [
                    {"text": "Танцовщица", "callback_data": "deck:BLADE_DANCER"},
                    {"text": "Инквизитор", "callback_data": "deck:INQUISITOR"},
                ],
                [
                    {"text": "ДХ", "callback_data": "deck:DEMON_HUNTER"},
                    {"text": "Универсал", "callback_data": "deck:GENERAL"},
                ],
                [
                    {"text": "Авто", "callback_data": "deck:AUTO"},
                    {"text": "Назад", "callback_data": "menu:main"},
                ],
            ]
        }

    @staticmethod
    def _farm_mode_keyboard() -> dict:
        return {
            "inline_keyboard": [
                [{"text": "Кооп: Глава 6", "callback_data": "farm:COOP_CHAPTER_6"}],
                [{"text": "Кооп: Бесконечный", "callback_data": "farm:COOP_ENDLESS"}],
                [
                    {"text": "PvP", "callback_data": "farm:PVP"},
                    {"text": "Назад", "callback_data": "menu:main"},
                ],
            ]
        }

    def send_photo(self, photo_bytes: bytes, caption: str = "", chat_id: Optional[str] = None) -> bool:
        target_chat = (chat_id or self.chat_id).strip()
        if not target_chat or not self.bot_token or not photo_bytes:
            return False

        is_png = photo_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        filename = "screen.png" if is_png else "screen.jpg"
        content_type = "image/png" if is_png else "image/jpeg"

        boundary = f"----RushRoyaleBoundary{uuid.uuid4().hex}"
        lines = [
            f"--{boundary}\r\n".encode("utf-8"),
            b'Content-Disposition: form-data; name="chat_id"\r\n\r\n',
            f"{target_chat}\r\n".encode("utf-8"),
        ]

        if caption:
            lines.extend(
                [
                    f"--{boundary}\r\n".encode("utf-8"),
                    b'Content-Disposition: form-data; name="caption"\r\n\r\n',
                    f"{caption}\r\n".encode("utf-8"),
                ]
            )

        lines.extend(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                (
                    f'Content-Disposition: form-data; name="photo"; filename="{filename}"\r\n'
                    f"Content-Type: {content_type}\r\n\r\n"
                ).encode("utf-8"),
                photo_bytes,
                b"\r\n",
                f"--{boundary}--\r\n".encode("utf-8"),
            ]
        )
        body = b"".join(lines)
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        res = self._send_http_request("sendPhoto", data=body, headers=headers, timeout=30.0)
        return res is not None

    def _normalize_deck_archetype(self, raw_arg: str) -> Optional[str]:
        arg = raw_arg.strip().lower().replace("-", "_").replace(" ", "_")
        while "__" in arg:
            arg = arg.replace("__", "_")
        if not arg:
            return None
        return _DECK_ALIASES.get(arg)

    @staticmethod
    def _normalize_farm_mode(raw_arg: str) -> Optional[str]:
        arg = raw_arg.strip().lower().replace("-", "_").replace(" ", "_")
        while "__" in arg:
            arg = arg.replace("__", "_")
        if not arg:
            return None
        return _FARM_ALIASES.get(arg)

    @classmethod
    def _command_reply_markup(cls, text: str) -> Optional[dict]:
        parts = text.strip().split(maxsplit=1)
        base_cmd = parts[0].lower() if parts else ""
        if "@" in base_cmd:
            base_cmd = base_cmd.split("@")[0]
        arg = parts[1].strip() if len(parts) > 1 else ""
        if base_cmd in (
            "/menu", "меню",
            "/help", "помощь",
            "/status", "статус",
            "/report", "отчёт", "отчет",
            "/stop", "стоп",
            "/resume", "/start", "старт", "пуск",
        ):
            return cls._main_menu_keyboard()
        if base_cmd in ("/deck", "колода") and not arg:
            return cls._deck_keyboard()
        if base_cmd in ("/farm", "фарм") and not arg:
            return cls._farm_mode_keyboard()
        return None

    def _handle_command(self, text: str, chat_id: Optional[str] = None) -> str:
        cmd = text.strip()
        parts = cmd.split(maxsplit=1)
        base_cmd = parts[0].lower() if parts else ""
        arg = parts[1].strip() if len(parts) > 1 else ""

        if "@" in base_cmd:
            base_cmd = base_cmd.split("@")[0]

        if base_cmd in ("/menu", "меню"):
            return "[МЕНЮ] Управление ассистентом:"

        if base_cmd in ("/status", "статус"):
            if self.get_status_callback:
                try:
                    return f"[СТАТУС]\n{self.get_status_callback()}"
                except Exception as e:
                    return f"[ОШИБКА] Не удалось получить статус: {e}"
            return "[ИНФО] Получение статуса недоступно."

        if base_cmd in ("/report", "отчёт", "отчет"):
            if self.get_report_callback:
                try:
                    return str(self.get_report_callback())
                except Exception as e:
                    return f"[ОШИБКА] Не удалось сформировать отчёт: {e}"
            return "[ИНФО] Отчёт фарма недоступен."

        if base_cmd in ("/stop", "стоп"):
            if self.stop_farm_callback:
                try:
                    res = self.stop_farm_callback()
                    return str(res) if isinstance(res, str) and res.strip() else "[ОСТАНОВКА] Авто-фарм и авто-слияния остановлены."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка при остановке: {e}"
            return "[ИНФО] Остановка недоступна."

        if base_cmd in ("/resume", "/start", "старт", "пуск"):
            if self.start_farm_callback:
                try:
                    res = self.start_farm_callback()
                    return str(res) if isinstance(res, str) and res.strip() else "[СТАРТ] Авто-фарм и авто-слияния запущены."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка при запуске: {e}"
            return "[ИНФО] Запуск недоступен."

        if base_cmd in ("/merge", "слить"):
            if self.single_merge_callback:
                try:
                    res = self.single_merge_callback()
                    return str(res) if isinstance(res, str) and res.strip() else "[ДЕЙСТВИЕ] Выполнено одиночное слияние."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка слияния: {e}"
            return "[ИНФО] Одиночное слияние недоступно."

        if base_cmd in ("/summon", "призыв"):
            if self.single_summon_callback:
                try:
                    res = self.single_summon_callback()
                    return str(res) if isinstance(res, str) and res.strip() else "[ДЕЙСТВИЕ] Выполнен одиночный призыв."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка призыва: {e}"
            return "[ИНФО] Одиночный призыв недоступен."

        if base_cmd in ("/screen", "скрин", "экран"):
            if self.get_screenshot_callback:
                try:
                    data = self.get_screenshot_callback()
                    if data:
                        ok = self.send_photo(data, caption="[СКРИНШОТ]", chat_id=chat_id)
                        return "[СКРИНШОТ] Отправлен." if ok else "[ОШИБКА] Сбой отправки фото."
                    return "[ОШИБКА] Кадр игры недоступен."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка скриншота: {e}"
            return "[ИНФО] Скриншоты недоступны."

        if base_cmd in ("/farm", "фарм"):
            if not arg:
                return (
                    "[ФАРМ] Укажите режим фарма:\n"
                    "/farm глава6\n"
                    "/farm бесконечный\n"
                    "/farm пвп"
                )
            mode = self._normalize_farm_mode(arg)
            if mode and self.set_farm_mode_callback:
                try:
                    res = self.set_farm_mode_callback(mode)
                    label = _FARM_MODE_LABELS.get(mode, mode)
                    return str(res) if isinstance(res, str) and res.strip() else f"[ФАРМ] Режим установлен: {label}"
                except Exception as e:
                    return f"[ОШИБКА] Сбой смены режима фарма: {e}"
            elif mode:
                return f"[ФАРМ] Режим: {_FARM_MODE_LABELS.get(mode, mode)}"
            return f"[ОШИБКА] Неизвестный режим '{arg}'. Доступны: глава6, бесконечный, пвп."

        if base_cmd in ("/deck", "колода"):
            if not arg:
                return (
                    "[КОЛОДЫ] Укажите архетип:\n"
                    "/deck культист\n"
                    "/deck монах\n"
                    "/deck танцовщица\n"
                    "/deck инквизитор\n"
                    "/deck дх\n"
                    "/deck универсал\n"
                    "/deck авто"
                )
            arch = self._normalize_deck_archetype(arg)
            if arch and self.set_deck_archetype_callback:
                try:
                    self.set_deck_archetype_callback(arch)
                    return f"[КОЛОДА] Установлен архетип: {arch}"
                except Exception as e:
                    return f"[ОШИБКА] Сбой смены колоды: {e}"
            elif arch:
                return f"[КОЛОДА] Архетип: {arch}"
            return (
                f"[ОШИБКА] Неизвестный архетип '{arg}'. "
                "Доступны: культист, монах, танцовщица, инквизитор, дх, универсал, авто."
            )

        if base_cmd in ("/help", "помощь"):
            return (
                "[КОМАНДЫ ПОМОЩИ]\n"
                "/menu - Кнопочное меню управления\n"
                "/status - Текущий статус матча и фарма\n"
                "/report - Сводка и статистика фарма\n"
                "/screen - Скриншот игры\n"
                "/stop - Остановить фарм и авто-слияния\n"
                "/resume - Возобновить авто-фарм и авто-слияния\n"
                "/merge - Выполнить одно слияние\n"
                "/summon - Выполнить один призыв\n"
                "/deck <тип> - Выбор колоды (культист, монах, танцовщица, инквизитор, дх, универсал, авто)\n"
                "/farm <режим> - Режим фарма (глава6, бесконечный, пвп)\n"
                "/help - Список команд"
            )

        return f"[НЕИЗВЕСТНО] Команда '{cmd}' не распознана. Введите /help"

    def _is_active_generation(self, gen: Optional[int], stop_event: Optional[threading.Event]) -> bool:
        if stop_event is not None and stop_event.is_set():
            return False
        if gen is None:
            return self._running
        with self._lock:
            return self._running and self._poll_gen == gen

    def _authorize_or_bind_chat(self, cid: str) -> str:
        with self._lock:
            authorized_cid = self.chat_id
            just_bound = False
            if not authorized_cid:
                self.chat_id = cid
                authorized_cid = cid
                just_bound = True

        if just_bound:
            if self.on_chat_id_bound:
                try:
                    self.on_chat_id_bound(cid)
                except Exception as e:
                    logger.warning("on_chat_id_bound callback failed: %s", e)
            self.send_message(
                f"[ПРИВЯЗКА] Chat ID {cid} успешно привязан для управления.",
                chat_id=cid,
                reply_markup=self._main_menu_keyboard(),
            )
        return authorized_cid

    def _process_updates(
        self,
        updates: list,
        gen: Optional[int] = None,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        for update in updates:
            if stop_event is not None and stop_event.is_set():
                break
            if gen is not None and not self._is_active_generation(gen, stop_event):
                break
            if not isinstance(update, dict):
                continue

            uid = int(update.get("update_id", 0) or 0)
            with self._lock:
                if uid and uid <= self._last_update_id:
                    continue
                if uid > self._last_update_id:
                    self._last_update_id = uid

            cq = update.get("callback_query")
            if isinstance(cq, dict):
                cq_id = str(cq.get("id") or "").strip()
                cq_msg = cq.get("message")
                chat = (cq_msg.get("chat") or {}) if isinstance(cq_msg, dict) else {}
                cid = str(chat.get("id", "")).strip()
                data = str(cq.get("data") or "").strip()
                if not cid:
                    continue
                authorized_cid = self._authorize_or_bind_chat(cid)
                if cq_id:
                    self.answer_callback_query(cq_id)
                if not authorized_cid or cid != authorized_cid or not data:
                    continue
                if data == "menu:main":
                    self.send_message(
                        "[МЕНЮ] Управление ассистентом:",
                        chat_id=cid,
                        reply_markup=self._main_menu_keyboard(),
                    )
                elif data == "menu:deck":
                    self.send_message(
                        "[КОЛОДЫ] Выберите архетип:",
                        chat_id=cid,
                        reply_markup=self._deck_keyboard(),
                    )
                elif data == "menu:farm":
                    self.send_message(
                        "[ФАРМ] Выберите режим фарма:",
                        chat_id=cid,
                        reply_markup=self._farm_mode_keyboard(),
                    )
                elif data.startswith("cmd:"):
                    sub_cmd = data[4:].strip()
                    reply = self._handle_command(sub_cmd, chat_id=cid)
                    if reply:
                        self.send_message(
                            reply,
                            chat_id=cid,
                            reply_markup=self._command_reply_markup(sub_cmd),
                        )
                elif data.startswith("deck:"):
                    arch = data[5:].strip()
                    reply = self._handle_command(f"/deck {arch}", chat_id=cid)
                    if reply:
                        self.send_message(reply, chat_id=cid, reply_markup=self._main_menu_keyboard())
                elif data.startswith("farm:"):
                    mode = data[5:].strip()
                    reply = self._handle_command(f"/farm {mode}", chat_id=cid)
                    if reply:
                        self.send_message(reply, chat_id=cid, reply_markup=self._main_menu_keyboard())
                continue

            msg = update.get("message")
            if not isinstance(msg, dict):
                continue

            chat = msg.get("chat") or {}
            cid = str(chat.get("id", "")).strip()
            text = (msg.get("text") or "").strip()
            if not cid:
                continue

            authorized_cid = self._authorize_or_bind_chat(cid)

            if authorized_cid and cid == authorized_cid and text:
                reply = self._handle_command(text, chat_id=cid)
                if reply:
                    self.send_message(
                        reply,
                        chat_id=cid,
                        reply_markup=self._command_reply_markup(text),
                    )

    def _poll_loop(self, gen: Optional[int] = None, stop_event: Optional[threading.Event] = None) -> None:
        ev = stop_event or self._stop_event
        if gen is None:
            with self._lock:
                gen = self._poll_gen
        logger.info("Telegram bot polling started (gen=%s).", gen)
        while self._is_active_generation(gen, ev):
            wait_sec = 0.25
            try:
                res = self._api_request(
                    "getUpdates",
                    {
                        "offset": self._last_update_id + 1,
                        "timeout": 3,
                        "allowed_updates": ["message", "callback_query"],
                    },
                    timeout=8.0,
                )
                if not self._is_active_generation(gen, ev):
                    break
                if res and isinstance(res.get("result"), list):
                    self._process_updates(res["result"], gen=gen, stop_event=ev)
                elif self._retry_after > 0:
                    wait_sec = min(30.0, self._retry_after)
                elif res is None:
                    err_text = self.last_error or ""
                    wait_sec = 3.0 if "HTTP 409" in err_text else 2.0
            except Exception as e:
                logger.debug("Error in telegram poll loop: %s", e)
                wait_sec = 2.0
            if not self._is_active_generation(gen, ev):
                break
            ev.wait(timeout=wait_sec)
        logger.info("Telegram bot polling exited (gen=%s).", gen)

    def start(self) -> None:
        with self._lock:
            if self._running or not self.is_configured:
                return
            self._poll_gen += 1
            gen = self._poll_gen
            gen_stop = threading.Event()
            self._poll_stop_event = gen_stop
            self._stop_event = gen_stop
            self._running = True
            self._thread = threading.Thread(
                target=self._poll_loop,
                args=(gen, gen_stop),
                daemon=True,
                name=f"TelegramBotWorker-{gen}",
            )
            self._thread.start()
        logger.info("TelegramBotService background thread launched (gen=%s).", gen)

    def stop(self) -> None:
        with self._lock:
            self._running = False
            self._poll_gen += 1
            self._stop_event.set()
            self._poll_stop_event.set()
            thread = self._thread
            self._thread = None
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=4.5)
        logger.info("TelegramBotService stopped.")

    def reconfigure(
        self,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        proxy_url: Optional[str] = None,
    ) -> None:
        """Applies updated credentials/proxy; restarts polling only when transport/token changed."""
        with self._lock:
            new_token = self.bot_token if bot_token is None else bot_token.strip()
            new_chat = self.chat_id if chat_id is None else chat_id.strip()
            new_proxy = self.proxy_url if proxy_url is None else self._normalize_proxy(proxy_url)

            token_changed = new_token != self.bot_token
            proxy_changed = new_proxy != self.proxy_url
            was_running = self._running
            thread_alive = self._thread is not None and self._thread.is_alive()

        if was_running and (token_changed or proxy_changed or not new_token):
            self.stop()

        with self._lock:
            if token_changed:
                self.bot_token = new_token
                self._last_update_id = 0
                self.bot_username = ""
            if chat_id is not None:
                self.chat_id = new_chat
            if proxy_url is not None and proxy_changed:
                self.proxy_url = new_proxy
                self._proxy_cooldown_until = 0.0
            if token_changed or proxy_changed or not was_running:
                self.last_error = ""
                self.is_connected = False

        if self.is_configured and (not was_running or not thread_alive or token_changed or proxy_changed):
            self.start()
