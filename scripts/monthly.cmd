@echo off
rem The daily check and push, for Windows Task Scheduler. What it did: logs\monthly.log; a crash: logs\last_run.log
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
if not exist logs mkdir logs
py scripts\monthly.py --daily --push > logs\last_run.log 2>&1
