@echo off
if not exist "D:\AVORA\logs" mkdir "D:\AVORA\logs"
cd /d "D:\AVORA"
set PATH=C:\Program Files\nodejs;%PATH%
:loop
call npm run dev >> "D:\AVORA\logs\frontend_stdout.log" 2>> "D:\AVORA\logs\frontend_stderr.log"
echo. >> "D:\AVORA\logs\frontend_stderr.log"
echo [Supervisor Loop] Avora frontend crashed or exited. Restarting in 5 seconds... >> "D:\AVORA\logs\frontend_stderr.log"
ping 127.0.0.1 -n 6 >nul
goto loop
