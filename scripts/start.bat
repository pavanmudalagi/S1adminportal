@echo off
REM One-click launcher for the s1am web UI (Windows). Double-click it, or run: scripts\start.bat [--port PORT] [--no-browser] [--features NAMES]
REM The work is done by start.ps1 (finds or installs Python, builds .venv, installs packages, starts the UI).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 pause
