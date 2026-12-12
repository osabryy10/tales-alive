@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m studio.worker >> data\autopilot_log.txt 2>&1
