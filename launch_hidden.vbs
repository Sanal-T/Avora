Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "D:\AVORA"
WshShell.Run "cmd.exe /c ""D:\AVORA\run_backend_supervisor.bat""", 0, false
WshShell.Run "cmd.exe /c ""D:\AVORA\run_frontend_supervisor.bat""", 0, false
