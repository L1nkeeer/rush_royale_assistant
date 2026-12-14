# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

spec_dir = Path(SPECPATH).resolve()
ROOT_DIR = spec_dir.parent if spec_dir.name.lower() == 'packaging' else spec_dir
STAGE_DIR = Path(os.environ['RUSHCODE_STAGE_DIR']).resolve() if os.environ.get('RUSHCODE_STAGE_DIR') else ROOT_DIR
_LIGHTWEIGHT_BUILD = os.environ.get('RR_LIGHTWEIGHT', '').strip().lower() in ('1', 'true', 'yes')
_NO_CV2_BUILD = os.environ.get('RR_NO_CV2', '').strip().lower() in ('1', 'true', 'yes')


def _staged_or_root(rel_path: str) -> Path:
    candidate = STAGE_DIR / rel_path
    return candidate if candidate.exists() else (ROOT_DIR / rel_path)


datas = [
    (str(_staged_or_root('config.json')), '.'),
    (str(ROOT_DIR / 'assets'), 'assets'),
    (str(_staged_or_root('memory/offsets.json')), 'memory'),
    (str(ROOT_DIR / 'ui' / 'styles'), 'ui/styles'),
]
if _LIGHTWEIGHT_BUILD:
    # Qt-free WebView2 shell + native ESP overlay: only the unit icon assets the
    # web UI requests over HTTP are needed.  CV models, training datasets and
    # replay samples stay out of the lightweight package.
    datas += [
        (str(_staged_or_root('dataset/game_assets/units')), 'dataset/game_assets/units'),
        (str(_staged_or_root('dataset/game_assets/units.json')), 'dataset/game_assets'),
    ]
else:
    datas += [
        (str(ROOT_DIR / 'vision' / 'rank_model.npz'), 'vision'),
        (str(_staged_or_root('dataset/game_assets')), 'dataset/game_assets'),
        (str(_staged_or_root('dataset/units')), 'dataset/units'),
        (str(_staged_or_root('dataset/real_samples')), 'dataset/real_samples'),
        (str(ROOT_DIR / 'models'), 'models'),
    ]
if (ROOT_DIR / 'ui' / 'web_dist').is_dir():
    datas.append((str(ROOT_DIR / 'ui' / 'web_dist'), 'ui/web_dist'))

binaries = []
for _pyd_rel, _pyd_dest in (('rr_core.pyd', '.'), ('memory/rr_core.pyd', 'memory')):
    _pyd_path = ROOT_DIR / _pyd_rel
    if not _pyd_path.is_file():
        raise FileNotFoundError(f'Missing compiled Rust extension: {_pyd_path}')
    binaries.append((str(_pyd_path), _pyd_dest))

# Modules the Qt-free lightweight shell (WebView2/HTTP + native Direct2D ESP +
# memory readers) actually imports; none of them touch PyQt6 or cv2.
_CORE_HIDDEN = [
    'win32ui', 'win32gui', 'win32api', 'win32con', 'win32timezone',
    'rr_core', 'memory.rr_core',
    'app.auto_update', 'app.banner', 'app.config', 'app.fast_json', 'app.main', 'app.skull_frames',
    'ai.archetypes', 'ai.merge_policy',
    'game.board', 'game.cell', 'game.game_state', 'game.state_quality', 'game.units',
    'memory.board_reader', 'memory.board_source', 'memory.damage_feed', 'memory.dps',
    'memory.enemy_health', 'memory.hand', 'memory.il2cpp', 'memory.live_source',
    'memory.signals', 'memory.winmem',
]
if _LIGHTWEIGHT_BUILD:
    hiddenimports = _CORE_HIDDEN + ['ui.lightweight_shell', 'ui.native_overlay']
else:
    hiddenimports = _CORE_HIDDEN + [
        'app.telegram_bot',
        'ai.board_simulator', 'ai.boss_advisor', 'ai.imitation_learner',
        'ai.learning_engine', 'ai.move_evaluator', 'ai.move_generator',
        'ai.player_model', 'ai.recommendation_engine', 'ai.rules_engine', 'ai.shadow_ai',
        'data.database', 'data.mappers', 'data.recorder', 'data.replay_buffer',
        'data.storage', 'data.training_logger', 'data.watchdog',
        'game.action', 'game.auto_controller', 'game.auto_farm',
        'game.combat_tracker', 'game.diff_tracker', 'game.match_session',
        'vision.board_detector', 'vision.calibration', 'vision.dataset_manager',
        'vision.dataset_provenance', 'vision.enemy_detector', 'vision.frame_buffer',
        'vision.frame_validator', 'vision.mana_detector', 'vision.mock_generator',
        'vision.rank_detector', 'vision.screen_capture', 'vision.self_capture_detector',
        'vision.unit_detector', 'vision.upgrade_detector', 'vision.wave_detector',
        'ui.asset_scanner_dialog', 'ui.autolabel_dialog', 'ui.calibration_dialog',
        'ui.debug_overlay', 'ui.game_preview_widget', 'ui.icons', 'ui.in_game_overlay',
        'ui.labeling_dialog', 'ui.main_window', 'ui.mini_hud_widget', 'ui.qt_image', 'ui.replay_view',
        'ui.settings_dialog', 'ui.theme', 'ui.video_background', 'ui.window_picker_dialog',
        'ui.hybrid_bridge', 'ui.hybrid_shell', 'ui.native_overlay', 'ui.lightweight_shell',
        'PyQt6.QtWebChannel', 'PyQt6.QtWebEngineCore', 'PyQt6.QtWebEngineWidgets',
    ]
    if not _NO_CV2_BUILD:
        tmp_ret = collect_all('bettercam')
        datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

_excludes = [
    'pytest', 'torch', 'torchvision', 'torchaudio',
    'IPython', 'jedi', 'matplotlib', 'scipy', 'pandas',
    'tkinter', '_tkinter', 'notebook', 'onnxruntime',
]
if _LIGHTWEIGHT_BUILD:
    _excludes += ['PyQt6', 'PyQt6.QtWebEngineCore', 'PyQt6.QtWebEngineWidgets', 'PyQt6.QtWebChannel']
if _NO_CV2_BUILD:
    _excludes += ['cv2']

a = Analysis(
    [str(ROOT_DIR / 'main.py')],
    pathex=[str(ROOT_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[] if _LIGHTWEIGHT_BUILD else [str(ROOT_DIR / 'packaging' / 'qt_runtime_hook.py')],
    excludes=_excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

_onefile = os.environ.get('RR_ONEFILE', '').strip().lower() in ('1', 'true', 'yes')
if _onefile:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name='Rushcode',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=[str(ROOT_DIR / 'assets' / 'ui' / 'app_icon.ico')],
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name='Rushcode',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=[str(ROOT_DIR / 'assets' / 'ui' / 'app_icon.ico')],
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=True,
        upx_exclude=[],
        name='Rushcode',
    )
