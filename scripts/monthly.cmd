@echo off
rem The monthly update and push, for Windows Task Scheduler. What it did: logs\monthly.log
cd /d "%~dp0.."
py scripts\monthly.py --push
