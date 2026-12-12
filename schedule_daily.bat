@echo off
rem Makes Windows run one autopilot shift every day at 15:00.
cd /d "%~dp0"
(
  echo @echo off
  echo cd /d "%~dp0"
  echo .venv\Scripts\python.exe -m studio.worker ^>^> data\autopilot_log.txt 2^>^&1
) > run_autopilot.bat
schtasks /Create /F /SC DAILY /ST 15:00 /TN "Viral Studio Autopilot" /TR "\"%~dp0run_autopilot.bat\""
echo Done. Log: data\autopilot_log.txt
pause
