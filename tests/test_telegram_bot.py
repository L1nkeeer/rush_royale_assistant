"""End-to-end tests for TelegramBotService, config schema, SettingsDialog UI, and MainWindow integration."""

from __future__ import annotations

import io
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest

from app.config import AssistantConfig, MergeMode
from app.telegram_bot import TelegramBotService, _DIRECT_PROXY, _ENV_PROXY


# ---------------------------------------------------------------------------
# Local Mock Telegram Bot API HTTP Server
# ---------------------------------------------------------------------------
class _MockTelegramState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.updates_queue: list[dict] = []
        self.sent_messages: list[dict] = []
        self.sent_photos: list[dict] = []
        self.calls: list[str] = []
        self.fail_next_get_updates_code: int = 0
        self.unauthorized_token: str = ""
        self.bot_username: str = "rush_royale_test_bot"


def _start_mock_telegram_server():
    state = _MockTelegramState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0") or 0)
            return self.rfile.read(length) if length > 0 else b""

        def _send_json(self, code: int, payload: dict) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            self._handle()

        def do_POST(self):
            self._handle()

        def _handle(self):
            body = self._read_body()
            parts = self.path.strip("/").split("/")
            # Expected: bot<token>/<method>
            token = parts[0][3:] if parts and parts[0].startswith("bot") else ""
            method = parts[1] if len(parts) > 1 else ""

            with state.lock:
                state.calls.append(method)
                if state.unauthorized_token and token == state.unauthorized_token:
                    self._send_json(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
                    return

                if method == "getMe":
                    self._send_json(
                        200,
                        {"ok": True, "result": {"id": 1000, "is_bot": True, "username": state.bot_username}},
                    )
                    return

                if method == "getUpdates":
                    if state.fail_next_get_updates_code:
                        code = state.fail_next_get_updates_code
                        state.fail_next_get_updates_code = 0
                        self._send_json(
                            code,
                            {
                                "ok": False,
                                "error_code": code,
                                "description": f"Error {code}",
                                "parameters": {"retry_after": 1} if code == 429 else {},
                            },
                        )
                        return
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    offset = int(payload.get("offset", 0) or 0)
                    batch = [u for u in state.updates_queue if int(u.get("update_id", 0)) >= offset]
                    state.updates_queue = [
                        u for u in state.updates_queue if int(u.get("update_id", 0)) >= offset and u not in batch
                    ]
                    self._send_json(200, {"ok": True, "result": batch})
                    return

                if method == "sendMessage":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    state.sent_messages.append(payload)
                    self._send_json(200, {"ok": True, "result": {"message_id": len(state.sent_messages)}})
                    return

                if method == "answerCallbackQuery":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    state.calls.append(f"answerCallbackQuery:{payload.get('callback_query_id', '')}")
                    self._send_json(200, {"ok": True, "result": True})
                    return

                if method == "sendPhoto":
                    ctype = self.headers.get("Content-Type", "")
                    state.sent_photos.append({"content_type": ctype, "body": body})
                    self._send_json(200, {"ok": True, "result": {"message_id": len(state.sent_photos)}})
                    return

                self._send_json(404, {"ok": False, "error_code": 404, "description": "Not Found"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    return server, state, base_url


# ---------------------------------------------------------------------------
# Unit & Local HTTP Server Tests
# ---------------------------------------------------------------------------
def test_telegram_bot_command_parsing():
    actions = []

    bot = TelegramBotService(
        bot_token="test_token",
        chat_id="12345",
        get_status_callback=lambda: "Wave: 5 | Mana: 400",
        stop_farm_callback=lambda: actions.append("stop"),
        start_farm_callback=lambda: actions.append("start"),
        single_merge_callback=lambda: actions.append("merge"),
        single_summon_callback=lambda: actions.append("summon"),
        set_deck_archetype_callback=lambda val: actions.append(f"deck:{val}"),
    )

    assert "Wave: 5" in bot._handle_command("/status@MyBot")
    assert "ОСТАНОВКА" in bot._handle_command("/stop")
    assert "СТАРТ" in bot._handle_command("/resume")
    assert "ДЕЙСТВИЕ" in bot._handle_command("/merge")
    assert "ДЕЙСТВИЕ" in bot._handle_command("/summon")
    assert "CULTIST" in bot._handle_command("/deck культист")
    assert "MONK" in bot._handle_command("/deck monk")
    assert "BLADE_DANCER" in bot._handle_command("/deck танцовщица")
    assert "INQUISITOR" in bot._handle_command("/deck инкв")
    assert "DEMON_HUNTER" in bot._handle_command("/deck demon hunter")
    assert "GENERAL" in bot._handle_command("/deck универсал")
    assert "AUTO" in bot._handle_command("/deck авто")
    assert "КОМАНДЫ ПОМОЩИ" in bot._handle_command("/help")
    assert "НЕИЗВЕСТНО" in bot._handle_command("/foobar")

    assert actions == [
        "stop",
        "start",
        "merge",
        "summon",
        "deck:CULTIST",
        "deck:MONK",
        "deck:BLADE_DANCER",
        "deck:INQUISITOR",
        "deck:DEMON_HUNTER",
        "deck:GENERAL",
        "deck:AUTO",
    ]


def test_http_mock_polling_autobind_unauthorized_and_commands():
    server, state, base_url = _start_mock_telegram_server()
    bound_ids: list[str] = []
    actions: list[str] = []

    try:
        bot = TelegramBotService(
            bot_token="valid_tok",
            chat_id="",
            get_status_callback=lambda: "Режим: АВТО\nВолна: 3/10",
            get_screenshot_callback=lambda: b"\xff\xd8\xff\xe0FAKEJPEG",
            stop_farm_callback=lambda: actions.append("stop"),
            start_farm_callback=lambda: actions.append("start"),
            single_merge_callback=lambda: actions.append("merge"),
            single_summon_callback=lambda: actions.append("summon"),
            set_deck_archetype_callback=lambda v: actions.append(f"deck:{v}"),
            on_chat_id_bound=lambda cid: bound_ids.append(cid),
            proxy_url="",
            api_base_url=base_url,
        )

        # Queue: 1) first user auto-binds and triggers /status
        #        2) unauthorized user tries /stop (must be ignored)
        #        3) authorized user runs /screen, /stop, /resume, /merge, /summon, /deck инкв, /help
        with state.lock:
            state.updates_queue.extend(
                [
                    {"update_id": 10, "message": {"chat": {"id": 777001}, "text": "/status"}},
                    {"update_id": 11, "message": {"chat": {"id": 999999}, "text": "/stop"}},
                    {"update_id": 12, "message": {"chat": {"id": 777001}, "text": "/screen"}},
                    {"update_id": 13, "message": {"chat": {"id": 777001}, "text": "/stop"}},
                    {"update_id": 14, "message": {"chat": {"id": 777001}, "text": "/resume"}},
                    {"update_id": 15, "message": {"chat": {"id": 777001}, "text": "/merge"}},
                    {"update_id": 16, "message": {"chat": {"id": 777001}, "text": "/summon"}},
                    {"update_id": 17, "message": {"chat": {"id": 777001}, "text": "/deck инкв"}},
                    {"update_id": 18, "message": {"chat": {"id": 777001}, "text": "/help"}},
                ]
            )

        bot.start()
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            with state.lock:
                done = len(state.sent_messages) >= 9 and len(state.sent_photos) >= 1
            if done and len(actions) >= 5:
                break
            time.sleep(0.05)
        bot.stop()

        assert bot.chat_id == "777001"
        assert bound_ids == ["777001"]
        # Unauthorized /stop from 999999 was ignored -> only 1 stop (from 777001)
        assert actions == ["stop", "start", "merge", "summon", "deck:INQUISITOR"]

        with state.lock:
            msg_chats = {str(m["chat_id"]) for m in state.sent_messages}
            texts = [m["text"] for m in state.sent_messages]
            photos = list(state.sent_photos)

        assert msg_chats == {"777001"}
        assert any("[ПРИВЯЗКА]" in t and "777001" in t for t in texts)
        assert any("Волна: 3/10" in t for t in texts)
        assert any("[СКРИНШОТ] Отправлен." in t for t in texts)
        assert any("INQUISITOR" in t for t in texts)
        assert any("[КОМАНДЫ ПОМОЩИ]" in t for t in texts)

        # Verify multipart sendPhoto payload
        assert len(photos) == 1
        assert "multipart/form-data; boundary=" in photos[0]["content_type"]
        photo_body = photos[0]["body"]
        assert b'name="chat_id"\r\n\r\n777001\r\n' in photo_body
        assert b'filename="screen.jpg"' in photo_body
        assert b"Content-Type: image/jpeg" in photo_body
        assert b"\xff\xd8\xff\xe0FAKEJPEG" in photo_body
    finally:
        server.shutdown()
        server.server_close()


def test_send_photo_png_multipart_and_empty_guard():
    server, state, base_url = _start_mock_telegram_server()
    try:
        bot = TelegramBotService(bot_token="tok", chat_id="555", api_base_url=base_url)
        assert bot.send_photo(b"", caption="empty") is False
        png_bytes = b"\x89PNG\r\n\x1a\nFAKEPNGDATA"
        assert bot.send_photo(png_bytes, caption="png test") is True
        with state.lock:
            assert len(state.sent_photos) == 1
            body = state.sent_photos[0]["body"]
        assert b'filename="screen.png"' in body
        assert b"Content-Type: image/png" in body
        assert png_bytes in body
    finally:
        server.shutdown()
        server.server_close()


def test_http_errors_and_test_connection():
    server, state, base_url = _start_mock_telegram_server()
    try:
        state.unauthorized_token = "bad_tok"
        bot = TelegramBotService(bot_token="bad_tok", chat_id="1", api_base_url=base_url)
        ok, info = bot.test_connection()
        assert ok is False
        assert "401" in info
        assert "401" in bot.last_error

        bot.reconfigure(bot_token="good_tok", chat_id="1", proxy_url="")
        ok, info = bot.test_connection()
        assert ok is True
        assert info == "@rush_royale_test_bot"
        assert bot.last_error == ""
    finally:
        server.shutdown()
        server.server_close()


def test_proxy_handling_unset_and_fallback(monkeypatch):
    # 1) Unset proxy_url must NOT try hardcoded 127.0.0.1:9697
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {})
    bot_unset = TelegramBotService(bot_token="tok", chat_id="1", proxy_url="")
    assert bot_unset._proxy_candidates() == [_ENV_PROXY]
    assert "http://127.0.0.1:9697" not in bot_unset._proxy_candidates()

    # 2) Unset proxy_url with system proxy present falls back to _DIRECT_PROXY
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://10.0.0.1:8080"})
    assert bot_unset._proxy_candidates() == [_ENV_PROXY, _DIRECT_PROXY]

    # 3) Explicit proxy without scheme is normalized and falls back to _DIRECT_PROXY on transport failure
    bot_pxy = TelegramBotService(bot_token="tok", chat_id="1", proxy_url="127.0.0.1:9697")
    assert bot_pxy.proxy_url == "http://127.0.0.1:9697"

    tried_proxies: list[str] = []

    class _FakeResp:
        def __init__(self, data: dict):
            self._raw = json.dumps(data).encode("utf-8")

        def read(self):
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeOpener:
        def __init__(self, pxy: str):
            self.pxy = pxy

        def open(self, req, timeout=15.0):
            if self.pxy == "http://127.0.0.1:9697":
                raise urllib.error.URLError("Connection refused")
            return _FakeResp({"ok": True, "result": {"message_id": 1}})

    def _fake_get_opener(proxy=None):
        tried_proxies.append(proxy)
        return _FakeOpener(proxy)

    monkeypatch.setattr(bot_pxy, "_get_opener", _fake_get_opener)
    assert bot_pxy.send_message("hello") is True
    assert tried_proxies == ["http://127.0.0.1:9697", _DIRECT_PROXY]
    # Cooldown activated so next call goes direct first instead of stalling on dead proxy
    assert bot_pxy._proxy_candidates()[0] == _DIRECT_PROXY

    # 4) 401 HTTPError must NOT fall back across proxies
    tried_proxies.clear()
    bot_401 = TelegramBotService(bot_token="tok", chat_id="1", proxy_url="http://127.0.0.1:9697")

    class _ErrOpener:
        def open(self, req, timeout=15.0):
            raise urllib.error.HTTPError(
                req.full_url,
                401,
                "Unauthorized",
                {},
                io.BytesIO(b'{"ok": false, "error_code": 401, "description": "Unauthorized"}'),
            )

    monkeypatch.setattr(bot_401, "_get_opener", lambda proxy=None: tried_proxies.append(proxy) or _ErrOpener())
    assert bot_401.send_message("hello") is False
    assert tried_proxies == ["http://127.0.0.1:9697"]
    assert "401" in bot_401.last_error


def test_config_telegram_defaults_and_coercion(tmp_path):
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data", board_source="CV")
    assert cfg.telegram_bot_token == ""
    assert cfg.telegram_chat_id == ""
    assert cfg.telegram_proxy == ""
    assert cfg.telegram_notify_victories is True

    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(
        json.dumps(
            {
                "telegram_bot_token": "  123:ABC  ",
                "telegram_chat_id": 987654321,
                "telegram_proxy": " http://127.0.0.1:9697 ",
                "telegram_notify_victories": False,
            }
        ),
        encoding="utf-8",
    )
    loaded = AssistantConfig.load(cfg_path)
    assert loaded.telegram_bot_token == "123:ABC"
    assert loaded.telegram_chat_id == "987654321"
    assert loaded.telegram_proxy == "http://127.0.0.1:9697"
    assert loaded.telegram_notify_victories is False


# ---------------------------------------------------------------------------
# Qt UI & MainWindow Integration Tests (offscreen)
# ---------------------------------------------------------------------------
@pytest.fixture
def qt_main_window(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    cfg = AssistantConfig(base_dir=tmp_path, data_dir=tmp_path / "data", board_source="CV")
    cfg.save_on_close = True

    saved_configs: list[Path] = []
    orig_save = AssistantConfig.save

    def _safe_save(self, config_path=None):
        target = config_path or (tmp_path / "config.json")
        saved_configs.append(target)
        return orig_save(self, config_path=target)

    monkeypatch.setattr(AssistantConfig, "save", _safe_save)
    # Prevent actual network calls on startup
    monkeypatch.setattr(TelegramBotService, "start", lambda self: setattr(self, "_running", True))

    win = MainWindow(cfg)
    win._test_saved_configs = saved_configs
    yield win
    win._closing = True
    win.close()
    app.processEvents()


def test_settings_dialog_telegram_controls_and_apply(qt_main_window, monkeypatch):
    from ui.settings_dialog import TAB_SOURCE, SettingsDialog

    win = qt_main_window
    monkeypatch.setattr(win.recorder.board_source, "start", lambda: None)
    monkeypatch.setattr(win.recorder.board_source, "stop", lambda: None)
    reconfig_calls: list[tuple] = []
    monkeypatch.setattr(
        win.telegram_bot,
        "reconfigure",
        lambda bot_token=None, chat_id=None, proxy_url=None: reconfig_calls.append((bot_token, chat_id, proxy_url)),
    )

    dlg = SettingsDialog(win, win)
    dlg.open_tab(TAB_SOURCE)
    dlg.show()

    assert hasattr(dlg, "edit_tg_token")
    assert hasattr(dlg, "edit_tg_chat")
    assert hasattr(dlg, "edit_tg_proxy")
    assert hasattr(dlg, "chk_tg_notify")
    assert hasattr(dlg, "btn_tg_apply")
    assert hasattr(dlg, "btn_tg_test")

    dlg.btn_tg_show_token.setChecked(True)
    assert dlg.edit_tg_token.echoMode() == dlg.edit_tg_token.EchoMode.Normal
    dlg.btn_tg_show_token.setChecked(False)
    assert dlg.edit_tg_token.echoMode() == dlg.edit_tg_token.EchoMode.Password

    dlg.edit_tg_token.setText("999:XYZ")
    dlg.edit_tg_chat.setText("444555")
    dlg.edit_tg_proxy.setText("http://127.0.0.1:8888")
    dlg.chk_tg_notify.setChecked(False)
    dlg._apply_telegram_settings(force_restart=True)

    assert win.config.telegram_bot_token == "999:XYZ"
    assert win.config.telegram_chat_id == "444555"
    assert win.config.telegram_proxy == "http://127.0.0.1:8888"
    assert win.config.telegram_notify_victories is False
    assert reconfig_calls[-1] == ("999:XYZ", "444555", "http://127.0.0.1:8888")

    # Re-sync after background auto-bind updates chat_id
    win.config.telegram_chat_id = "777888"
    dlg._sync_from_config()
    assert dlg.edit_tg_chat.text() == "777888"
    dlg.close()


def test_mainwindow_telegram_callbacks_and_thread_safety(qt_main_window, monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from game.game_state import GameState

    win = qt_main_window
    app = QApplication.instance()

    # Prevent real recording/capture threads from launching during start_farm
    monkeypatch.setattr(win, "_start_recording", lambda: None)
    monkeypatch.setattr(win, "_begin_recording", lambda: None)

    # 1) Auto-bind persists chat_id back to config.json
    win.telegram_bot.on_chat_id_bound("321654")
    app.processEvents()
    assert win.config.telegram_chat_id == "321654"
    cfg_file = win.config.base_dir / "config.json"
    assert cfg_file.exists()
    persisted = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert persisted["telegram_chat_id"] == "321654"

    # 2) /start and /stop sync auto_farm.enabled, chk_auto_farm, and merge_mode
    res_start = win.telegram_bot._handle_command("/resume")
    assert "СТАРТ" in res_start
    assert win.auto_farm.enabled is True
    assert win.chk_auto_farm.isChecked() is True
    assert win.config.merge_mode == MergeMode.AUTO

    res_stop = win.telegram_bot._handle_command("/stop")
    assert "ОСТАНОВКА" in res_stop
    assert win.auto_farm.enabled is False
    assert win.chk_auto_farm.isChecked() is False
    assert win.config.merge_mode == MergeMode.MANUAL

    # 3) /status includes mode, auto_farm, wave, mana
    st = GameState(mana=350, wave=4, wave_total=10)
    win.latest_game_state = st
    status_text = win.telegram_bot._handle_command("/status")
    assert "Режим слияния: РУЧНОЙ" in status_text
    assert "Волна: 4/10" in status_text
    assert "Мана: 350" in status_text

    # 4) /screen uses latest_raw_frame (does NOT crash on missing capture.last_frame!)
    win.latest_raw_frame = np.zeros((120, 160, 3), dtype=np.uint8)
    sent_bytes: list[bytes] = []
    monkeypatch.setattr(
        win.telegram_bot,
        "send_photo",
        lambda data, caption="", chat_id=None: sent_bytes.append(data) or True,
    )
    scr_res = win.telegram_bot._handle_command("/screen")
    assert scr_res == "[СКРИНШОТ] Отправлен."
    assert len(sent_bytes) == 1
    assert sent_bytes[0].startswith(b"\xff\xd8")  # valid JPEG SOI

    # 5) /deck updates archetype
    deck_res = win.telegram_bot._handle_command("/deck культист")
    assert "CULTIST" in deck_res
    assert win.config.deck_archetype == "CULTIST"

    # 6) /merge and /summon handle inactive match honestly without throwing
    merge_res = win.telegram_bot._handle_command("/merge")
    summon_res = win.telegram_bot._handle_command("/summon")
    assert "ИНФО" in merge_res or "ДЕЙСТВИЕ" in merge_res
    assert "ИНФО" in summon_res or "ДЕЙСТВИЕ" in summon_res

    # 7) _on_farm_match_finished uses non-blocking send_message_async
    async_msgs: list[str] = []
    monkeypatch.setattr(
        win.telegram_bot,
        "send_message_async",
        lambda text, chat_id=None, parse_mode=None: async_msgs.append(text),
    )
    win.telegram_bot.bot_token = "tok"
    win._on_farm_match_finished(2, 125.0)
    assert len(async_msgs) == 1
    assert "Матч #2 завершён" in async_msgs[0]

    # 8) Cross-thread queued dispatch from a worker thread
    worker_out: list[str] = []

    def _worker():
        worker_out.append(win.telegram_bot._handle_command("/status"))

    t = threading.Thread(target=_worker)
    t.start()
    deadline = time.monotonic() + 3.0
    while t.is_alive() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    t.join(timeout=1.0)
    assert len(worker_out) == 1
    assert "Волна: 4/10" in worker_out[0]


def test_reconfigure_retires_stale_poll_generation(monkeypatch):
    """Rapid reconfigure/restart must retire earlier _poll_loop generations cleanly."""
    gate = threading.Event()
    calls: list[str] = []

    bot = TelegramBotService(bot_token="tok1", chat_id="123")

    def _fake_api(method, payload=None, timeout=15.0):
        calls.append(method)
        if method == "getUpdates":
            gate.wait(timeout=2.0)
            return {
                "ok": True,
                "result": [
                    {
                        "update_id": 10,
                        "message": {"chat": {"id": 123}, "text": "/status"},
                    }
                ],
            }
        return {"ok": True, "result": {"message_id": 1}}

    handled: list[str] = []
    bot.get_status_callback = lambda: handled.append("status") or "OK"
    monkeypatch.setattr(bot, "_api_request", _fake_api)

    bot.start()
    time.sleep(0.05)
    old_gen = bot._poll_gen
    # Simulate changing token/proxy while old getUpdates is mid-flight
    bot.reconfigure(bot_token="tok2", chat_id="123")
    assert bot._poll_gen > old_gen

    # Releasing the gate lets the superseded generation unwind cleanly: it must NOT call _handle_command
    gate.set()
    time.sleep(0.1)
    assert len(handled) == 1
    bot.stop()


def test_config_local_overrides_isolate_secrets(tmp_path):
    """config.local.json overrides config.json on load and keeps secrets out of config.json on save."""
    cfg_path = tmp_path / "config.json"
    local_path = tmp_path / "config.local.json"
    cfg_path.write_text(json.dumps({"telegram_bot_token": "", "telegram_chat_id": ""}), encoding="utf-8")
    local_path.write_text(
        json.dumps({"telegram_bot_token": "secret:tok", "telegram_chat_id": "123456789"}),
        encoding="utf-8",
    )

    loaded = AssistantConfig.load(cfg_path)
    assert loaded.telegram_bot_token == "secret:tok"
    assert loaded.telegram_chat_id == "123456789"

    loaded.telegram_chat_id = "999888"
    loaded.save(cfg_path)

    main_saved = json.loads(cfg_path.read_text(encoding="utf-8"))
    local_saved = json.loads(local_path.read_text(encoding="utf-8"))
    assert main_saved["telegram_bot_token"] == ""
    assert main_saved["telegram_chat_id"] == ""
    assert local_saved["telegram_bot_token"] == "secret:tok"
    assert local_saved["telegram_chat_id"] == "999888"


def test_remote_start_farm_without_game_window_does_not_popup_or_timeout(qt_main_window, monkeypatch):
    """Remote /start when WinRR.exe is unbound must skip blocking QMessageBox dialogs."""
    from PyQt6.QtWidgets import QMessageBox

    win = qt_main_window
    popped: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: popped.append("warning"))
    monkeypatch.setattr(win.recorder.capture, "get_diagnostics", lambda: {"target_process": "None"})

    reply = win.telegram_bot._handle_command("/start")
    assert "СТАРТ" in reply
    assert popped == []
    assert win.auto_farm.enabled is True
    assert win.chk_auto_farm.isChecked() is True
    assert win.config.merge_mode == MergeMode.AUTO



def test_telegram_inline_keyboards_and_callback_queries():
    """Inline keyboards are attached and callback_query taps invoke commands via mock HTTP server."""
    server, state, base_url = _start_mock_telegram_server()
    try:
        bot = TelegramBotService(
            bot_token="tok2",
            chat_id="555",
            get_status_callback=lambda: "Wave 5",
            get_report_callback=lambda: "[ОТЧЁТ ФАРМА]\nМатчей: 3",
            set_deck_archetype_callback=lambda arch: None,
            set_farm_mode_callback=lambda mode: f"[ФАРМ] Режим: {mode}",
            api_base_url=base_url,
        )

        # Bare /deck attaches deck inline keyboard; /menu attaches main inline keyboard
        assert TelegramBotService._command_reply_markup("/menu") is not None
        assert TelegramBotService._command_reply_markup("/deck") is not None
        assert TelegramBotService._command_reply_markup("/farm") is not None

        bot._process_updates([
            {"update_id": 100, "message": {"chat": {"id": 555}, "text": "/menu"}},
            {"update_id": 101, "callback_query": {"id": "cb1", "message": {"chat": {"id": 555}}, "data": "cmd:/report"}},
            {"update_id": 102, "callback_query": {"id": "cb2", "message": {"chat": {"id": 555}}, "data": "menu:deck"}},
            {"update_id": 103, "callback_query": {"id": "cb3", "message": {"chat": {"id": 555}}, "data": "deck:INQUISITOR"}},
            {"update_id": 104, "callback_query": {"id": "cb4", "message": {"chat": {"id": 555}}, "data": "farm:COOP_ENDLESS"}},
        ])

        assert "answerCallbackQuery:cb1" in state.calls
        assert "answerCallbackQuery:cb4" in state.calls
        assert len(state.sent_messages) == 5
        assert "inline_keyboard" in state.sent_messages[0]["reply_markup"]
        assert "[ОТЧЁТ ФАРМА]" in state.sent_messages[1]["text"]
        assert "Выбор" in state.sent_messages[2]["text"] or "КОЛОДЫ" in state.sent_messages[2]["text"]
        assert "INQUISITOR" in state.sent_messages[3]["text"]
        assert "COOP_ENDLESS" in state.sent_messages[4]["text"]
    finally:
        server.shutdown()
        server.server_close()


def test_telegram_report_farm_and_smart_alerts(qt_main_window, monkeypatch):
    """MainWindow /report, /farm mode sync, and cooldown-protected smart alerts."""
    from game.auto_farm import FarmMode, FarmState
    from ui.settings_dialog import TAB_SOURCE, SettingsDialog

    win = qt_main_window
    win.config.telegram_alerts_enabled = True
    win.telegram_bot.bot_token = "tok_live"
    win.telegram_bot.chat_id = "777"

    sent_alerts: list[str] = []
    monkeypatch.setattr(
        win.telegram_bot,
        "send_message_async",
        lambda text, chat_id=None, parse_mode=None, reply_markup=None: sent_alerts.append(text),
    )

    farm_reply = win.telegram_bot._handle_command("/farm бесконечный")
    assert "Бесконечный" in farm_reply
    assert win.auto_farm.farm_mode == FarmMode.COOP_ENDLESS
    assert win.config.auto_farm_mode == "COOP_ENDLESS"

    report_reply = win.telegram_bot._handle_command("/report")
    assert "[ОТЧЁТ ФАРМА]" in report_reply
    assert "COOP_ENDLESS" in report_reply

    # Smart alerts: farm stuck >= 120s triggers once, then respects 300s cooldown
    win.auto_farm.enabled = True
    win.auto_farm.state = FarmState.MATCHMAKING
    win.auto_farm._state_entered_time = time.monotonic() - 130.0
    win._check_telegram_alerts({"capture_fps": 30.0}, target_bound=True)
    win._check_telegram_alerts({"capture_fps": 30.0}, target_bound=True)
    assert len(sent_alerts) == 1
    assert "застрял" in sent_alerts[0]

    # Settings dialog exposes chk_tg_alerts cleanly
    dlg = SettingsDialog(win, win)
    dlg.open_tab(TAB_SOURCE)
    assert hasattr(dlg, "chk_tg_alerts")
    dlg.chk_tg_alerts.setChecked(False)
    assert win.config.telegram_alerts_enabled is False
    dlg.close()
