@echo off
setlocal
cd /d "%~dp0"

echo Building RushRoyaleAI.exe...
python -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --windowed ^
  --onedir ^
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
copy /Y "config.json" "dist\RushRoyaleAI\config.json" >nul
copy /Y "START_ASSISTANT.bat" "dist\RushRoyaleAI\START_ASSISTANT.bat" >nul
copy /Y "docs\README_EXE.txt" "dist\RushRoyaleAI\README_EXE.txt" >nul

echo.
echo Build complete:
echo %~dp0dist\RushRoyaleAI\RushRoyaleAI.exe
