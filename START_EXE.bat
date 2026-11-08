@echo off
setlocal
cd /d "%~dp0"
set "APP_EXE=%~dp0dist\RushRoyaleAI\RushRoyaleAI.exe"
if not exist "%APP_EXE%" set "APP_EXE=%~dp0dist\RushRoyaleAI.exe"
if not exist "%APP_EXE%" set "APP_EXE=%~dp0RushRoyaleAI.exe"
if not exist "%APP_EXE%" (
  echo RushRoyaleAI.exe was not found.
  exit /b 1
)
start "" "%APP_EXE%" %*
