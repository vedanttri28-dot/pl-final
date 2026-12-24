@echo off
rem The daily check and push, for Windows Task Scheduler. What it did: logs\monthly.log
cd /d "%~dp0.."
py scripts\monthly.py --daily --push
