Set-Location $PSScriptRoot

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
$log = "$backendRoot\uvicorn-run.log"
Set-Location $backendRoot

# 常驻守护：进程退出后立即重启，并记录退出码，便于定位异常终止原因
while ($true) {
    Add-Content -Path $log -Value "===== [$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] starting uvicorn =====" -Encoding UTF8
    & $pythonExe -m uvicorn app.main:app --app-dir $backendRoot --host 127.0.0.1 --port 8010 *>> $log
    $code = $LASTEXITCODE
    Add-Content -Path $log -Value "===== [$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] uvicorn exited code=$code, restart in 3s =====" -Encoding UTF8
    Start-Sleep -Seconds 3
}
