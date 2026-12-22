@echo off
REM Show or change which pages the s1am web UI shows (Windows). Same as scripts/features.sh on a Mac.
REM   scripts\features.bat                       what is on (only Accounts by default)
REM   scripts\features.bat enable agents churn   switch features on (or: enable all)
REM   scripts\features.bat disable churn         switch a feature off
REM   scripts\features.bat reset                 back to Accounts only
REM Refresh the browser afterwards. Switching a feature off only hides its pages; its data is kept.
setlocal
set "REPO=%~dp0.."
if not exist "%REPO%\.venv\Scripts\python.exe" (
  echo No virtual environment yet. Run scripts\start.bat once to create it, then try again.
  exit /b 1
)
set "PYTHONPATH=%REPO%\src;%PYTHONPATH%"
"%REPO%\.venv\Scripts\python.exe" -W ignore -m s1am features %*
