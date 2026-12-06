@echo off
cd /d "%~dp0"
echo ===== %date% %time% ===== >> data\run.log
".venv\Scripts\python.exe" -u mailer.py >> data\run.log 2>&1
