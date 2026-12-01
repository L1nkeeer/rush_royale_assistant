@echo off
setlocal
cd /d "%~dp0"
set "APP_EXE=%~dp0dist\Rushcode\Rushcode.exe"
if not exist "%APP_EXE%" set "APP_EXE=%~dp0dist\Rushcode.exe"
if not exist "%APP_EXE%" set "APP_EXE=%~dp0Rushcode.exe"
if not exist "%APP_EXE%" (
  echo Rushcode.exe was not found.
  exit /b 1
)
start "" "%APP_EXE%" %*
