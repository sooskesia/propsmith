@echo off
title Propsmith
cd /d "%~dp0"
if not exist "propsmith\app.py" goto unzip
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul
if not errorlevel 1 goto run
echo Installing uv, a small tool that fetches Python and Blender for this folder...
powershell -NoProfile -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
where uv >nul 2>nul
if errorlevel 1 goto nouv
:run
echo The first start downloads Blender (about 350 MB). Later starts are quick.
uv run --no-project propsmith\app.py
pause
exit /b
:unzip
echo Right-click the zip, choose Extract All, then run start.bat from the extracted folder.
pause
exit /b 1
:nouv
echo uv could not be installed. Get it from https://docs.astral.sh/uv and run this again.
pause
exit /b 1
