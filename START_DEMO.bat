@echo off
rem DriftGuard one-click demo launcher. Double-click this file.
rem Starts the dashboard (minimised window - close it to stop) and opens it in your default browser.
cd /d "%~dp0dashboard"
echo Refreshing offline pack (prices, contract size, example)...
"%~dp0.venv\Scripts\python.exe" tools\make_offline_pack.py >nul 2>&1
netstat -ano | findstr /R /C:":8501 .*LISTENING" >nul
if errorlevel 1 (
  start "DriftGuard dashboard (close to stop)" /min "%~dp0.venv\Scripts\python.exe" -m streamlit run app.py --server.port 8501 --server.headless true
)
echo Waiting for the dashboard to start...
powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){try{$c=New-Object Net.Sockets.TcpClient('127.0.0.1',8501);$c.Close();exit 0}catch{Start-Sleep -Milliseconds 500}};exit 1"
start "" "http://127.0.0.1:8501"
exit /b 0
