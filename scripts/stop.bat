@echo off
REM Stop the s1am web UI started from this folder (Windows): scripts\stop.bat [--port PORT] [--force]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1" %*
