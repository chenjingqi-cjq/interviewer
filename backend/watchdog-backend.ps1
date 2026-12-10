# 后端健康巡检：每 5 分钟检查 /api/health，异常时重启 TeaeBackend 计划任务
$log = Join-Path $PSScriptRoot "watchdog.log"

function Write-Log([string]$msg) {
    Add-Content -Path $log -Value "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" -Encoding UTF8
}

function Test-Backend {
    try {
        $r = Invoke-RestMethod -Uri "http://127.0.0.1:8010/api/health" -TimeoutSec 5
        return ($r.status -eq "ok" -and $r.db -eq "ok")
    } catch {
        return $false
    }
}

if (Test-Backend) {
    exit 0
}

Write-Log "健康检查失败，开始重启后端"
Stop-ScheduledTask -TaskName TeaeBackend -ErrorAction SilentlyContinue

# 关键修复：Stop-ScheduledTask 只停计划任务，VBS 拉起的 powershell 循环是游离进程，
# 不会被停掉。先杀掉所有残留循环，否则每重启一次就多堆一个，几天就上百个。
$pidFile = Join-Path $PSScriptRoot "backend.pid"
if (Test-Path $pidFile) {
    $oldPid = Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($oldPid -and (Get-Process -Id $oldPid -ErrorAction SilentlyContinue)) {
        Stop-Process -Id $oldPid -Force -ErrorAction SilentlyContinue
        Write-Log ("清理残留循环 pid=" + $oldPid)
    }
}

# 清理残留监听，避免端口被占用导致重启失败
Get-NetTCPConnection -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
    Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Seconds 2
Start-ScheduledTask -TaskName TeaeBackend -ErrorAction SilentlyContinue

for ($i = 0; $i -lt 6; $i++) {
    Start-Sleep -Seconds 5
    if (Test-Backend) {
        Write-Log "后端已恢复"
        exit 0
    }
}

Write-Log "重启后后端仍不可用"
exit 1
