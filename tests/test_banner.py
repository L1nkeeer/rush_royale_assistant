import io
import os
import re
import shutil
from unittest.mock import patch

from app import banner
from app.skull_frames import SKULL_FRAMES


def _strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", text)


def test_skull_frames_geometry_and_contrast():
    assert len(SKULL_FRAMES) == 60
    for frame in SKULL_FRAMES:
        assert len(frame) == 26
        assert all(len(row) == 62 for row in frame)

    # Final resting pose must clearly show shaded skull + hollow dark sockets
    final_rows = SKULL_FRAMES[-1]
    joined = "\n".join(final_rows)
    assert "$" in joined and "S" in joined
    # Eye socket rows (around rows 8-12) should contain dark interior spaces inside the skull
    eye_band = final_rows[9:12]
    assert any("   " in row.strip() for row in eye_band)


def test_render_skull_frame_wide_and_narrow_terminals():
    with patch("shutil.get_terminal_size", return_value=os.terminal_size((120, 30))):
        out_wide = banner.render_skull_frame(frame_idx=-1, progress_pct=100, use_unicode=True)
        plain_wide = _strip_ansi(out_wide)
        lines_wide = plain_wide.splitlines()
        assert len(lines_wide) == 26
        assert max(len(l) for l in lines_wide) <= 115
        assert "SYSTEM ONLINE // READY" in plain_wide
        assert "[OK] TACTICAL ESP OVERLAY" in plain_wide
        assert "\033[38;2;248;250;255m" in out_wide

    with patch("shutil.get_terminal_size", return_value=os.terminal_size((80, 30))):
        out_narrow = banner.render_skull_frame(frame_idx=15, progress_pct=42, stage_idx=1, use_unicode=True)
        plain_narrow = _strip_ansi(out_narrow)
        lines_narrow = plain_narrow.splitlines()
        assert len(lines_narrow) == 27
        assert max(len(l) for l in lines_narrow) <= 75
        assert "42%" in plain_narrow


def test_play_startup_animation_ansi_and_fallback(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    class FakeTTY(io.StringIO):
        def isatty(self) -> bool:
            return True

    buf = FakeTTY()
    with (
        patch.object(banner.sys, "stdout", buf),
        patch.object(banner, "_enable_windows_ansi", return_value=True),
        patch.object(banner, "_supports_unicode", return_value=True),
        patch("shutil.get_terminal_size", return_value=os.terminal_size((120, 30))),
    ):
        banner.play_startup_animation(enabled=True, duration_scale=0.0)

    rendered = buf.getvalue()
    assert "\033[2J\033[H" in rendered
    assert "\033[?25h" in rendered
    assert "SYSTEM ONLINE // READY" in _strip_ansi(rendered)
    assert rendered.count("\033[H") >= 60

    # Non-TTY fallback prints plain static skull cleanly
    plain_buf = io.StringIO()
    with patch.object(banner.sys, "stdout", plain_buf):
        banner.play_startup_animation(enabled=True, duration_scale=0.0)
    assert "SYSTEM ONLINE // READY" in plain_buf.getvalue()
