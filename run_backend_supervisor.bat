@echo off
if not exist "D:\AVORA\logs" mkdir "D:\AVORA\logs"
cd /d "D:\AVORA\backend"
set SYNC_EMBEDDED=true
:loop
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >> "D:\AVORA\logs\backend_stdout.log" 2>> "D:\AVORA\logs\backend_stderr.log"
echo. >> "D:\AVORA\logs\backend_stderr.log"
echo [Supervisor Loop] Avora backend crashed or exited. Restarting in 5 seconds... >> "D:\AVORA\logs\backend_stderr.log"
ping 127.0.0.1 -n 6 >nul
goto loop
