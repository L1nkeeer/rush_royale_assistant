"""
Side-by-side live E2E parity verifier comparing:
  1. Standalone Web UI (`web_reference/RUSHCODE_UI_reference.html` in headless Chrome CDP)
  2. Hybrid Desktop App (`MainWindow` + `HybridWebShell` in PyQt6 QWebEngineView)

Exits 0 only if all shared UI structures, shader canvases, ASCII Reaper,
Config.py -> Menu cards, presets, and intentional Desktop/Web boundary checks pass.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

os.environ["RR_FORCE_HYBRID_UI"] = "1"
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.hybrid_shell import register_hybrid_scheme  # noqa: E402

register_hybrid_scheme()

from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from app.config import AssistantConfig, CaptureSource  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

CHROME_EXE = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
STANDALONE_URL = (ROOT / "web_reference" / "RUSHCODE_UI_reference.html").resolve().as_uri()
CDP_PORT = 9235
CHROME_PROFILE = (
    Path.home()
    / ".gemini"
    / "antigravity"
    / "brain"
    / "b73b8f9f-968b-4e58-97d5-11afa8b00d1f"
    / "scratch"
    / "chrome_prof_parity"
)

PROBE_JS = {
    "collectBase": """(() => {
      const files = Array.from(document.querySelectorAll('aside button'))
        .map(b => (b.textContent || '').trim())
        .map(t => { const m = t.match(/([A-Za-z0-9_]+\\.py)/); return m ? m[1] : null; })
        .filter(Boolean);
      const canvases = Array.from(document.querySelectorAll('canvas'))
        .map(c => ({ w: c.width, h: c.height }));
      const selects = document.querySelectorAll('select').length;
      const body = document.body.innerText || '';
      const hasCloseBtn = Boolean(document.querySelector('[aria-label="Закрыть окно"]'));
      const hasMinBtn = Boolean(document.querySelector('[aria-label="Свернуть окно"]'));
      const isDesktopFlag = Boolean(window.__RUSHCODE_DESKTOP__);
      return {
        files,
        canvasesCount: canvases.length,
        canvasesNonZero: canvases.every(c => c.w > 0 && c.h > 0),
        selects,
        hasDemoText: body.toLowerCase().includes('демо-матч'),
        hasStandFooter: body.toLowerCase().includes('стенд:'),
        hasStartCapture: body.includes('Запустить захват'),
        hasCloseBtn,
        hasMinBtn,
        isDesktopFlag,
      };
    })()""",
    "openAutoHero": """(() => {
      const combat = Array.from(document.querySelectorAll('aside button'))
        .find(b => (b.textContent || '').includes('Combat.py'));
      if (combat) combat.click();
      return true;
    })()""",
    "clickAutoHeroRow": """(() => {
      const row = Array.from(document.querySelectorAll('button, [role="button"]'))
        .find(b => (b.textContent || '').includes('AutoHero'));
      if (!row) return false;
      row.click();
      return true;
    })()""",
    "checkReaper": """(() => {
      const t = document.body.innerText || '';
      return { hasNoSettingsText: t.includes('У этого модуля нет настроек') };
    })()""",
    "openConfig": """(() => {
      const btn = Array.from(document.querySelectorAll('aside button'))
        .find(b => (b.textContent || '').includes('Config.py'));
      if (!btn) return false;
      btn.click();
      return true;
    })()""",
    "checkMenuCards": """(() => {
      const wanted = ['ОБЩЕЕ','АТМОСФЕРА И ФОН','АНИМАЦИИ И ГЛИТЧИ','ИНТЕРФЕЙС И ПРОИЗВОДИТЕЛЬНОСТЬ'];
      const found = [...new Set(
        Array.from(document.querySelectorAll('*'))
          .map(e => (e.textContent || '').trim())
          .filter(t => wanted.includes(t))
      )].sort();
      return found;
    })()""",
    "clickPresetQuiet": """(() => {
      const btn = Array.from(document.querySelectorAll('button'))
        .find(b => (b.textContent || '').includes('Тихий UI (0 анимаций)'));
      if (!btn) return false;
      btn.click();
      return true;
    })()""",
    "checkPresetQuiet": """(() => ({
      ecgSvgNull: document.querySelector('footer .dc-ecg-pulse') === null,
      tint: getComputedStyle(document.documentElement).getPropertyValue('--dc-tint').trim(),
      decodeChecked: document.querySelector('[aria-label="Дешифровка при смене"]')?.getAttribute('aria-checked'),
    }))()""",
    "clickPresetMax": """(() => {
      const btn = Array.from(document.querySelectorAll('button'))
        .find(b => (b.textContent || '').includes('Максимум эффектов'));
      if (!btn) return false;
      btn.click();
      return true;
    })()""",
    "checkPresetMax": """(() => ({
      ecgSvgPresent: document.querySelector('footer .dc-ecg-pulse') !== null,
      animSpeed: getComputedStyle(document.documentElement).getPropertyValue('--dc-anim-speed').trim(),
      decodeChecked: document.querySelector('[aria-label="Дешифровка при смене"]')?.getAttribute('aria-checked'),
    }))()""",
    "clickPresetStd": """(() => {
      const btn = Array.from(document.querySelectorAll('button'))
        .find(b => (b.textContent || '').includes('Стандарт Rushcode'));
      if (!btn) return false;
      btn.click();
      return true;
    })()""",
    "checkPresetStd": """(() => ({
      ecgSvgPresent: document.querySelector('footer .dc-ecg-pulse') !== null,
      animSpeed: getComputedStyle(document.documentElement).getPropertyValue('--dc-anim-speed').trim(),
      decodeChecked: document.querySelector('[aria-label="Дешифровка при смене"]')?.getAttribute('aria-checked'),
    }))()""",
}


def wait_qt(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def qt_eval(view, expr: str):
    box = {"done": False, "val": None}
    loop = QEventLoop()

    def _cb(res):
        box["val"] = res
        box["done"] = True
        loop.quit()

    view.page().runJavaScript(expr, _cb)
    QTimer.singleShot(5000, loop.quit)
    if not box["done"]:
        loop.exec()
    return box["val"]


def run_desktop_probe() -> dict:
    app = QApplication.instance() or QApplication(sys.argv)
    cfg = AssistantConfig.load()
    cfg.capture_source = CaptureSource.REAL_GAME
    cfg.use_hybrid_ui = True
    cfg.save_on_close = False
    cfg.gui_settings = {}

    mw = MainWindow(cfg)
    assert getattr(mw, "hybrid_shell", None) is not None, "HybridWebShell missing"
    mw.resize(1280, 800)
    mw.show()
    shell = mw.hybrid_shell

    for _ in range(40):
        wait_qt(200)
        if qt_eval(shell.view, "Boolean(window.__RUSHCODE_DESKTOP__ && document.querySelectorAll('aside button').length >= 10)"):
            break

    wait_qt(500)
    qt_eval(
        shell.view,
        """window.__dcJsErrors = [];
        window.addEventListener('error', e => window.__dcJsErrors.push(String(e.message || e)));
        window.addEventListener('unhandledrejection', e => window.__dcJsErrors.push(String(e.reason || e)));""",
    )

    out: dict = {"base": qt_eval(shell.view, PROBE_JS["collectBase"])}

    # Reaper check via Combat.py -> AutoHero
    qt_eval(shell.view, PROBE_JS["openAutoHero"])
    wait_qt(250)
    qt_eval(shell.view, PROBE_JS["clickAutoHeroRow"])
    wait_qt(350)
    out["reaper"] = qt_eval(shell.view, PROBE_JS["checkReaper"])

    # Config.py -> Menu cards + presets
    qt_eval(shell.view, PROBE_JS["openConfig"])
    wait_qt(450)
    out["menuCards"] = qt_eval(shell.view, PROBE_JS["checkMenuCards"])

    qt_eval(shell.view, PROBE_JS["clickPresetQuiet"])
    wait_qt(300)
    out["presetQuiet"] = qt_eval(shell.view, PROBE_JS["checkPresetQuiet"])

    qt_eval(shell.view, PROBE_JS["clickPresetMax"])
    wait_qt(300)
    out["presetMax"] = qt_eval(shell.view, PROBE_JS["checkPresetMax"])

    qt_eval(shell.view, PROBE_JS["clickPresetStd"])
    wait_qt(300)
    out["presetStd"] = qt_eval(shell.view, PROBE_JS["checkPresetStd"])

    # Tools.py real windows check
    qt_eval(
        shell.view,
        """(() => {
          const btn = Array.from(document.querySelectorAll('aside button'))
            .find(b => (b.textContent || '').includes('Tools.py'));
          if (btn) btn.click();
        })()""",
    )
    wait_qt(450)
    out["toolsHwnds"] = qt_eval(
        shell.view,
        "((document.body.innerText || '').match(/HWND\\s+\\d+/g) || []).length",
    )
    out["jsErrors"] = qt_eval(shell.view, "window.__dcJsErrors || []")

    mw.close()
    wait_qt(200)
    return out


def run_web_chrome_probe() -> dict:
    assert CHROME_EXE.is_file(), f"Chrome not found at {CHROME_EXE}"
    CHROME_PROFILE.mkdir(parents=True, exist_ok=True)

    chrome = subprocess.Popen(
        [
            str(CHROME_EXE),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            f"--remote-debugging-port={CDP_PORT}",
            f"--user-data-dir={CHROME_PROFILE}",
            "--window-size=1280,800",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        ws_url = ""
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            try:
                raw = opener.open(f"http://127.0.0.1:{CDP_PORT}/json/list", timeout=1.0).read().decode("utf-8")
                targets = json.loads(raw)
                page = next((t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
                if page:
                    ws_url = str(page["webSocketDebuggerUrl"])
                    break
            except Exception:
                pass
            time.sleep(0.2)

        if not ws_url:
            err_tail = ""
            if chrome.stderr is not None and chrome.poll() is not None:
                err_tail = chrome.stderr.read()[-400:]
            raise RuntimeError(f"Timed out waiting for Chrome CDP page target ({err_tail})")

        node_script = r"""
const WS_URL = process.env.WS_URL;
const TARGET_URL = process.env.STANDALONE_URL;
const PROBES = JSON.parse(process.env.PROBES_JSON);

function connect(wsUrl) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(wsUrl);
    let nextId = 1;
    const pending = new Map();
    const consoleErrors = [];
    const pageExceptions = [];
    ws.addEventListener("open", () => resolve({
      send(method, params = {}) {
        const id = nextId++;
        return new Promise((res, rej) => {
          pending.set(id, { res, rej });
          ws.send(JSON.stringify({ id, method, params }));
        });
      },
      eval(expr) {
        return this.send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true })
          .then(r => r.result?.value);
      },
      close() { try { ws.close(); } catch {} },
      consoleErrors,
      pageExceptions,
    }));
    ws.addEventListener("error", reject);
    ws.addEventListener("message", ev => {
      const m = JSON.parse(String(ev.data));
      if (m.id) {
        const p = pending.get(m.id);
        if (p) { pending.delete(m.id); m.error ? p.rej(new Error(JSON.stringify(m.error))) : p.res(m.result); }
        return;
      }
      if (m.method === "Runtime.consoleAPICalled" && m.params?.type === "error") {
        consoleErrors.push(JSON.stringify(m.params.args));
      } else if (m.method === "Runtime.exceptionThrown") {
        pageExceptions.push(JSON.stringify(m.params?.exceptionDetails));
      }
    });
  });
}

(async () => {
  let cdp;
  try {
    cdp = await connect(WS_URL);
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await cdp.send("Page.navigate", { url: TARGET_URL });
    await new Promise(r => setTimeout(r, 1500));

    const out = {};
    out.base = await cdp.eval(PROBES.collectBase);
    await cdp.eval(PROBES.openAutoHero);
    await new Promise(r => setTimeout(r, 250));
    await cdp.eval(PROBES.clickAutoHeroRow);
    await new Promise(r => setTimeout(r, 350));
    out.reaper = await cdp.eval(PROBES.checkReaper);

    await cdp.eval(PROBES.openConfig);
    await new Promise(r => setTimeout(r, 450));
    out.menuCards = await cdp.eval(PROBES.checkMenuCards);

    await cdp.eval(PROBES.clickPresetQuiet);
    await new Promise(r => setTimeout(r, 300));
    out.presetQuiet = await cdp.eval(PROBES.checkPresetQuiet);

    await cdp.eval(PROBES.clickPresetMax);
    await new Promise(r => setTimeout(r, 300));
    out.presetMax = await cdp.eval(PROBES.checkPresetMax);

    await cdp.eval(PROBES.clickPresetStd);
    await new Promise(r => setTimeout(r, 300));
    out.presetStd = await cdp.eval(PROBES.checkPresetStd);

    out.jsErrors = [...cdp.consoleErrors, ...cdp.pageExceptions];
    console.log(JSON.stringify(out));
  } finally {
    if (cdp) cdp.close();
  }
})().catch(e => { console.error(e); process.exit(1); });
"""
        env = dict(os.environ)
        env.update(
            {
                "WS_URL": ws_url,
                "STANDALONE_URL": STANDALONE_URL,
                "PROBES_JSON": json.dumps(PROBE_JS),
            }
        )
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            env=env,
            timeout=45,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Web probe failed (rc={proc.returncode}): {proc.stderr}\n{proc.stdout}")
        return json.loads(proc.stdout.strip().splitlines()[-1])
    finally:
        try:
            chrome.kill()
            chrome.wait(timeout=3)
        except Exception:
            pass


def main() -> int:
    web = run_web_chrome_probe()
    desktop = run_desktop_probe()

    report = {
        "files_match": desktop["base"]["files"] == web["base"]["files"],
        "desktop_files_count": len(desktop["base"]["files"]),
        "web_files_count": len(web["base"]["files"]),
        "desktop_canvases_ok": desktop["base"]["canvasesCount"] >= 1 and desktop["base"]["canvasesNonZero"],
        "web_canvases_ok": web["base"]["canvasesCount"] >= 1 and web["base"]["canvasesNonZero"],
        "zero_native_selects_both": desktop["base"]["selects"] == 0 and web["base"]["selects"] == 0,
        "reaper_parity": desktop["reaper"] == web["reaper"] and desktop["reaper"]["hasNoSettingsText"],
        "menu_cards_parity": desktop["menuCards"] == web["menuCards"] and len(desktop["menuCards"]) == 4,
        "preset_quiet_parity": desktop["presetQuiet"] == web["presetQuiet"] and desktop["presetQuiet"]["ecgSvgNull"],
        "preset_max_parity": desktop["presetMax"] == web["presetMax"] and desktop["presetMax"]["ecgSvgPresent"] and desktop["presetMax"]["decodeChecked"] == "true",
        "preset_std_parity": desktop["presetStd"] == web["presetStd"] and desktop["presetStd"]["ecgSvgPresent"] and desktop["presetStd"]["decodeChecked"] == "false",
        "desktop_has_no_demo": not desktop["base"]["hasDemoText"] and not desktop["base"]["hasStandFooter"] and desktop["base"]["hasStartCapture"],
        "desktop_window_controls": desktop["base"]["isDesktopFlag"] and desktop["base"]["hasCloseBtn"] and desktop["base"]["hasMinBtn"],
        "web_no_window_controls": not web["base"]["isDesktopFlag"] and not web["base"]["hasCloseBtn"],
        "desktop_real_windows_count": desktop["toolsHwnds"],
        "desktop_js_errors": desktop["jsErrors"],
        "web_js_errors": web["jsErrors"],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    failures = [
        k
        for k in (
            "files_match",
            "desktop_canvases_ok",
            "web_canvases_ok",
            "zero_native_selects_both",
            "reaper_parity",
            "menu_cards_parity",
            "preset_quiet_parity",
            "preset_max_parity",
            "preset_std_parity",
            "desktop_has_no_demo",
            "desktop_window_controls",
            "web_no_window_controls",
        )
        if not report[k]
    ]
    if report["desktop_real_windows_count"] <= 0:
        failures.append("desktop_real_windows_count")
    if report["desktop_js_errors"] or report["web_js_errors"]:
        failures.append("js_errors")

    if failures:
        print(f"PARITY FAILED: {failures}", file=sys.stderr)
        return 1
    print("WEB_DESKTOP_PARITY_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
