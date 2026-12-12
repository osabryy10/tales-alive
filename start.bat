@echo off
set "HERE=%~dp0"
rem Very long folder paths break the video libraries on Windows, so use a short drive letter.
if not "%HERE:~90,1%"=="" (
  subst V: /D >nul 2>&1
  subst V: "%HERE:~0,-1%"
  cd /d V:\
) else (
  cd /d "%HERE%"
)
if not exist .venv (
  echo First run: installing... this takes several minutes.
  python -m venv .venv
  .venv\Scripts\pip install -r requirements.txt
)
start "" http://localhost:8501
.venv\Scripts\python -m streamlit run app.py --server.headless true --browser.gatherUsageStats false
