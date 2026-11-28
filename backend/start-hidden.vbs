' Launch backend starter without a console window (0 = hidden)
Dim sh
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "D:\TRAE\teae\backend"
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""D:\TRAE\teae\backend\start-backend.ps1""", 0, False
