"""
Rush Royale AI Game Assistant - Telegram Remote Bot Service.
Standard library only: urllib.request, json, threading, time.
Zero emojis in messages and UI.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from typing import Callable, Optional

logger = logging.getLogger("TelegramBot")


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
        proxy_url: Optional[str] = "http://127.0.0.1:9697",
    ):
        self.bot_token = (bot_token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self.proxy_url = proxy_url.strip() if proxy_url else ""
        self.get_status_callback = get_status_callback
        self.get_screenshot_callback = get_screenshot_callback
        self.stop_farm_callback = stop_farm_callback
        self.start_farm_callback = start_farm_callback
        self.single_merge_callback = single_merge_callback
        self.single_summon_callback = single_summon_callback
        self.set_deck_archetype_callback = set_deck_archetype_callback

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_update_id = 0

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token)

    def _get_opener(self, proxy: Optional[str] = None) -> urllib.request.OpenerDirector:
        target_proxy = proxy if proxy is not None else self.proxy_url
        if target_proxy:
            handler = urllib.request.ProxyHandler({"http": target_proxy, "https": target_proxy})
            return urllib.request.build_opener(handler)
        return urllib.request.build_opener()

    def _api_request(self, method: str, payload: Optional[dict] = None, timeout: float = 15.0) -> Optional[dict]:
        if not self.bot_token:
            return None
        url = f"https://api.telegram.org/bot{self.bot_token}/{method}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload else None
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept": "application/json",
        }
        if payload is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"

        proxies_to_try = [self.proxy_url]
        if self.proxy_url:
            proxies_to_try.append("")  # fallback to direct connection
        else:
            proxies_to_try.append("http://127.0.0.1:9697")  # fallback to local proxy

        for pxy in proxies_to_try:
            try:
                opener = self._get_opener(pxy)
                req = urllib.request.Request(url, data=data, headers=headers)
                with opener.open(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    parsed = json.loads(raw)
                    if parsed.get("ok"):
                        return parsed
            except Exception as e:
                logger.debug("Telegram API request %s failed via proxy %r: %s", method, pxy, e)
        return None

    def send_message(self, text: str, chat_id: Optional[str] = None, parse_mode: Optional[str] = None) -> bool:
        target_chat = chat_id or self.chat_id
        if not target_chat:
            return False
        payload: dict = {"chat_id": target_chat, "text": text}
        if parse_mode is None and any(tag in text for tag in ("<b>", "</b>", "<i>", "</i>", "<code>", "</code>", "<pre>")):
            parse_mode = "HTML"
        if parse_mode:
            payload["parse_mode"] = parse_mode
        res = self._api_request("sendMessage", payload)
        return res is not None

    def send_photo(self, photo_bytes: bytes, caption: str = "", chat_id: Optional[str] = None) -> bool:
        target_chat = chat_id or self.chat_id
        if not target_chat or not self.bot_token:
            return False

        boundary = "----RushRoyaleBoundary" + str(int(time.time() * 1000))
        lines = []

        # chat_id field
        lines.append(f"--{boundary}\r\n".encode("utf-8"))
        lines.append(b'Content-Disposition: form-data; name="chat_id"\r\n\r\n')
        lines.append(f"{target_chat}\r\n".encode("utf-8"))

        # caption field
        if caption:
            lines.append(f"--{boundary}\r\n".encode("utf-8"))
            lines.append(b'Content-Disposition: form-data; name="caption"\r\n\r\n')
            lines.append(f"{caption}\r\n".encode("utf-8"))

        # photo file
        lines.append(f"--{boundary}\r\n".encode("utf-8"))
        lines.append(
            b'Content-Disposition: form-data; name="photo"; filename="screen.jpg"\r\n'
            b"Content-Type: image/jpeg\r\n\r\n"
        )
        lines.append(photo_bytes)
        lines.append(b"\r\n")

        lines.append(f"--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(lines)

        url = f"https://api.telegram.org/bot{self.bot_token}/sendPhoto"
        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        }

        proxies_to_try = [self.proxy_url]
        if self.proxy_url:
            proxies_to_try.append("")
        else:
            proxies_to_try.append("http://127.0.0.1:9697")

        for pxy in proxies_to_try:
            try:
                opener = self._get_opener(pxy)
                req = urllib.request.Request(url, data=body, headers=headers)
                with opener.open(req, timeout=30.0) as resp:
                    raw = resp.read().decode("utf-8")
                    parsed = json.loads(raw)
                    if parsed.get("ok"):
                        return True
            except Exception as e:
                logger.debug("Telegram sendPhoto failed via %r: %s", pxy, e)
        return False

    def _normalize_deck_archetype(self, raw_arg: str) -> Optional[str]:
        arg = raw_arg.strip().lower()
        if not arg:
            return None
        deck_map = {
            "cultist": "CULTIST",
            "культист": "CULTIST",
            "dancer": "BLADE_DANCER",
            "blade_dancer": "BLADE_DANCER",
            "bladedancer": "BLADE_DANCER",
            "танцовщица": "BLADE_DANCER",
            "танец": "BLADE_DANCER",
            "monk": "MONK",
            "монах": "MONK",
            "inquisitor": "INQUISITOR",
            "инквизитор": "INQUISITOR",
            "инк": "INQUISITOR",
            "dh": "DEMON_HUNTER",
            "demon_hunter": "DEMON_HUNTER",
            "дх": "DEMON_HUNTER",
            "охотник": "DEMON_HUNTER",
            "universal": "GENERAL",
            "general": "GENERAL",
            "универсал": "GENERAL",
            "auto": "AUTO",
            "авто": "AUTO",
            "автовыбор": "AUTO",
        }
        return deck_map.get(arg)

    def _handle_command(self, text: str) -> str:
        cmd = text.strip()
        parts = cmd.split(maxsplit=1)
        base_cmd = parts[0].lower() if parts else ""
        arg = parts[1].strip() if len(parts) > 1 else ""

        # Remove @BotName suffix if present
        if "@" in base_cmd:
            base_cmd = base_cmd.split("@")[0]

        if base_cmd in ("/status", "статус"):
            if self.get_status_callback:
                try:
                    return f"[СТАТУС]\n{self.get_status_callback()}"
                except Exception as e:
                    return f"[ОШИБКА] Не удалось получить статус: {e}"
            return "[ИНФО] Получение статуса недоступно."

        if base_cmd in ("/stop", "стоп"):
            if self.stop_farm_callback:
                try:
                    self.stop_farm_callback()
                    return "[ОСТАНОВКА] Авто-фарм и авто-слияния остановлены."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка при остановке: {e}"
            return "[ИНФО] Остановка недоступна."

        if base_cmd in ("/resume", "/start", "старт", "пуск"):
            if self.start_farm_callback:
                try:
                    self.start_farm_callback()
                    return "[СТАРТ] Авто-фарм и авто-слияния запущены."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка при запуске: {e}"
            return "[ИНФО] Запуск недоступен."

        if base_cmd in ("/merge", "слить"):
            if self.single_merge_callback:
                try:
                    self.single_merge_callback()
                    return "[ДЕЙСТВИЕ] Выполнено одиночное слияние."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка слияния: {e}"
            return "[ИНФО] Одиночное слияние недоступно."

        if base_cmd in ("/summon", "призыв"):
            if self.single_summon_callback:
                try:
                    self.single_summon_callback()
                    return "[ДЕЙСТВИЕ] Выполнен одиночный призыв."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка призыва: {e}"
            return "[ИНФО] Одиночный призыв недоступен."

        if base_cmd in ("/screen", "скрин", "экран"):
            if self.get_screenshot_callback:
                try:
                    data = self.get_screenshot_callback()
                    if data:
                        ok = self.send_photo(data, caption="[СКРИНШОТ]")
                        return "[СКРИНШОТ] Отправлен." if ok else "[ОШИБКА] Сбой отправки фото."
                    return "[ОШИБКА] Кадр игры недоступен."
                except Exception as e:
                    return f"[ОШИБКА] Ошибка скриншота: {e}"
            return "[ИНФО] Скриншоты недоступны."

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
            return f"[ОШИБКА] Неизвестный архетип '{arg}'. Доступны: культист, монах, танцовщица, инквизитор, дх, универсал, авто."

        if base_cmd in ("/help", "помощь"):
            return (
                "[КОМАНДЫ ПОМОЩИ]\n"
                "/status - Текущий статус матча и фарма\n"
                "/screen - Скриншот игры\n"
                "/stop - Остановить фарм и слияния\n"
                "/resume - Возобновить авто-фарм\n"
                "/merge - Одно слияние\n"
                "/summon - Один призыв\n"
                "/deck <тип> - Выбор колоды (культист, монах, авто)\n"
                "/help - Список команд"
            )

        return f"[НЕИЗВЕСТНО] Команда '{cmd}' не распознана. Введите /help"

    def _poll_loop(self) -> None:
        logger.info("Telegram bot polling started.")
        while self._running:
            try:
                res = self._api_request(
                    "getUpdates",
                    {"offset": self._last_update_id + 1, "timeout": 10, "allowed_updates": ["message"]},
                    timeout=20.0,
                )
                if res and "result" in res:
                    for update in res["result"]:
                        uid = update.get("update_id", 0)
                        if uid > self._last_update_id:
                            self._last_update_id = uid

                        msg = update.get("message")
                        if not msg:
                            continue

                        chat = msg.get("chat", {})
                        cid = str(chat.get("id", ""))
                        text = (msg.get("text") or "").strip()

                        # Auto-bind chat_id if not set
                        if not self.chat_id and cid:
                            self.chat_id = cid
                            self.send_message(
                                f"[ПРИВЯЗКА] Chat ID {cid} успешно привязан для управления.", chat_id=cid
                            )

                        # Process command if authorized or if chat_id just bound
                        if self.chat_id and cid == self.chat_id and text:
                            reply = self._handle_command(text)
                            if reply:
                                self.send_message(reply, chat_id=cid)
            except Exception as e:
                logger.debug("Error in telegram poll loop: %s", e)
            time.sleep(1.0)

    def start(self) -> None:
        if self._running or not self.is_configured:
            return
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True, name="TelegramBotWorker")
        self._thread.start()
        logger.info("TelegramBotService background thread launched.")

    def stop(self) -> None:
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        logger.info("TelegramBotService stopped.")
