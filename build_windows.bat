@echo off
setlocal enabledelayedexpansion
title Building Loda Tracker for Windows
cd /d "%~dp0"
echo.
echo === Loda Tracker: Windows build ===
echo This installs Python and Inno Setup if they're missing, then builds
echo dist-windows\Loda Tracker Setup.exe. Takes about 5 minutes.
echo.

rem ---- 1. Python 3.12 ----
set "PY="
py -3.12 --version >nul 2>&1 && set "PY=py -3.12"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY (
  echo [1/5] Installing Python 3.12 ...
  winget install -e --id Python.Python.3.12 --scope user
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)
if not defined PY (
  echo Could not find or install Python 3.12. Install it from python.org, then run this again.
  goto :fail
)
echo [1/5] Python: %PY%

rem ---- 2. build environment ----
echo [2/5] Setting up the build environment ...
if not exist .venv-win\Scripts\python.exe ( %PY% -m venv .venv-win || goto :fail )
set "VPY=%CD%\.venv-win\Scripts\python.exe"
"%VPY%" -m pip install --upgrade pip >nul
"%VPY%" -m pip install -r requirements.txt || goto :fail

rem ---- 3. icon ----
echo [3/5] Drawing the icon ...
"%VPY%" build\make_icon.py || goto :fail
"%VPY%" app\version.py || goto :fail

rem ---- 4. the app ----
echo [4/5] Packaging the app ...
"%VPY%" -m PyInstaller --noconfirm --clean --windowed --name "Loda Tracker" ^
  --icon "%CD%\build\icon.ico" ^
  --add-data "%CD%\app\ui;ui" --add-data "%CD%\web\dist;web" --add-data "%CD%\app\loda_page.js;." --add-data "%CD%\build\version.txt;." ^
  --hidden-import engine --hidden-import android --hidden-import store ^
  --hidden-import schedule --hidden-import autostart --hidden-import credentials --hidden-import single --hidden-import neon --hidden-import vercel --hidden-import loda --hidden-import lodaweb --hidden-import webview2 --hidden-import tidy --hidden-import version ^
  --paths "%CD%\app" --collect-all uiautomator2 --collect-all adbutils --collect-all webview --collect-all pystray ^
  --distpath build\dist --workpath build\work --specpath build ^
  app\main.py || goto :fail

rem ---- 5. the installer ----
echo [5/5] Building the installer ...
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo Installing Inno Setup ...
  winget install -e --id JRSoftware.InnoSetup --scope user
  if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
  if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
)
if not defined ISCC (
  echo Inno Setup isn't installed. The app itself is ready in build\dist\Loda Tracker\
  echo Install Inno Setup 6 from jrsoftware.org, then run this again for the installer.
  goto :fail
)
"%ISCC%" packaging\windows\LodaTracker.iss || goto :fail

echo.
echo === Done ===
echo Installer: %CD%\dist-windows\Loda Tracker Setup.exe
explorer dist-windows
pause
exit /b 0

:fail
echo.
echo === Build stopped ===
echo Take a screenshot of this window (scroll up to the first red/error line) and send it over.
pause
exit /b 1
