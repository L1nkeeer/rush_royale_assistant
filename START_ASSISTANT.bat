@echo off
setlocal
set "APP_EXE=%~dp0dist\RushRoyaleAI\RushRoyaleAI.exe"
set "APP_DIR=%~dp0dist\RushRoyaleAI"
if not exist "%APP_EXE%" (
  set "APP_EXE=%~dp0dist\RushRoyaleAI.exe"
  set "APP_DIR=%~dp0dist"
)
if not exist "%APP_EXE%" (
  set "APP_EXE=%~dp0RushRoyaleAI.exe"
  set "APP_DIR=%~dp0"
)
if exist "%APP_EXE%" (
  if exist "%APP_DIR%\_internal\PyQt6\Qt6\bin" set "PATH=%APP_DIR%\_internal\PyQt6\Qt6\bin;%APP_DIR%\_internal;%PATH%"
  start "" /D "%APP_DIR%" /wait "%APP_EXE%" %*
  if not errorlevel 1 exit /b 0
  echo EXE failed to start. Falling back to Python...
)
echo EXE was not found. Starting main.py instead...
set "SOURCE_DIR=%~dp0"
if not exist "%SOURCE_DIR%main.py" set "SOURCE_DIR=%~dp0..\.."
cd /d "%SOURCE_DIR%"
python main.py %*
