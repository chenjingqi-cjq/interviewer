﻿﻿﻿﻿﻿﻿﻿﻿﻿Set-Location $PSScriptRoot

# 端口被残留进程占用时先清理，避免启动即失败、后端无人值守
$existing = Get-NetTCPConnection -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    foreach ($conn in $existing) {
        Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
}

$backendRoot = "D:\TRAE\teae\backend"
$pythonExe = "C:\Users\Lenovo\AppData\Local\Programs\Python\Python312\python.exe"
Set-Location $backendRoot
& $pythonExe -m uvicorn app.main:app --app-dir $backendRoot --host 127.0.0.1 --port 8010 *>> "$backendRoot\uvicorn-run.log"
