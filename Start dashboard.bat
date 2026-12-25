@echo off
rem Starts the PL Capital ICICI Pru dashboard and opens it in your browser.
rem Keep this window open while you use the dashboard; closing it stops the app.
cd /d "%~dp0"
echo Starting the dashboard... it opens at http://localhost:8517
py -m streamlit run app.py --server.port 8517 --server.address 127.0.0.1 --server.headless false
pause
