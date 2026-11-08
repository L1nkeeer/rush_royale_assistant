@echo off
setlocal
cd /d "%~dp0"

echo Building single-file RushRoyaleAI.exe...
python -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --windowed ^
  --onefile ^
  --name RushRoyaleAI ^
  --icon "assets\ui\app_icon.ico" ^
  --runtime-hook packaging\qt_runtime_hook.py ^
  --hidden-import win32ui ^
  --hidden-import win32gui ^
  --hidden-import win32api ^
  --hidden-import win32con ^
  --hidden-import win32timezone ^
  --collect-all bettercam ^
  --add-data "config.json;." ^
  --add-data "assets;assets" ^
  --add-data "memory\offsets.json;memory" ^
  --add-data "ui\styles;ui\styles" ^
  --add-data "vision\rank_model.npz;vision" ^
  --add-data "dataset\game_assets;dataset\game_assets" ^
  --add-data "dataset\units;dataset\units" ^
  --add-data "dataset\real_samples;dataset\real_samples" ^
  --add-data "models;models" ^
  --exclude-module pytest ^
  main.py

if errorlevel 1 (
  echo.
  echo Build failed.
  exit /b 1
)

if exist "RushRoyaleAI.spec" move /Y "RushRoyaleAI.spec" "packaging\RushRoyaleAI.spec" >nul
copy /Y "dist\RushRoyaleAI.exe" "RushRoyaleAI.exe" >nul
echo.
echo Single-file build complete:
echo %~dp0dist\RushRoyaleAI.exe
