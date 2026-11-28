' Launch backend health watchdog without a console window (0 = hidden)
Dim sh
Set sh = CreateObject("WScript.Shell")
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""D:\TRAE\teae\backend\watchdog-backend.ps1""", 0, False
