@echo off
setlocal
cd /d "%~dp0"
if not exist app_icon.ico (
  echo Please put app_icon.ico in the project root before building.
  exit /b 1
)
.venv\Scripts\python.exe -m PyInstaller --noconfirm --workpath "%TEMP%\RawSift-PyInstaller" build.spec
if errorlevel 1 exit /b %errorlevel%
echo Build output: dist\RawSift\RawSift.exe
