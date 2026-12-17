@echo off
rem Same as START_DEMO.bat but never touches the internet (uses saved data, clearly labelled CACHED / SIMULATED).
set DG_OFFLINE=1
cd /d "%~dp0dashboard"
netstat -ano | findstr /R /C:":8501 .*LISTENING" >nul
if errorlevel 1 (
  start "DriftGuard dashboard OFFLINE (close to stop)" /min "%~dp0.venv\Scripts\python.exe" -m streamlit run app.py --server.port 8501 --server.headless true
) else (
  echo NOTE: a dashboard is already running on port 8501; close its window first for a clean offline run.
)
powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){try{$c=New-Object Net.Sockets.TcpClient('127.0.0.1',8501);$c.Close();exit 0}catch{Start-Sleep -Milliseconds 500}};exit 1"
start "" "http://127.0.0.1:8501"
exit /b 0
