Set-Location $PSScriptRoot

# --- single instance guard -------------------------------------------------
# Only one supervisor loop may run. A duplicate exits immediately instead of
# fighting over port 8010. This was the cause of ~190 stacked processes.
$mtx = New-Object System.Threading.Mutex($false, 'Global\TeaeBackendLoop')
if (-not $mtx.WaitOne(0)) { exit 0 }

# Publish our PID so the watchdog can replace exactly this loop, not others.
$pidFile = Join-Path $PSScriptRoot 'backend.pid'
try { Set-Content -Path $pidFile -Value $PID -Encoding ASCII } catch { }

# If a healthy backend already answers, do not start a second loop.
try {
    $h = Invoke-RestMethod -Uri "http://127.0.0.1:8010/api/health" -TimeoutSec 3
    if ($h.status -eq 'ok') { exit 0 }
} catch { }

$backendRoot = if ($env:TEAE_BACKEND_ROOT) { $env:TEAE_BACKEND_ROOT } else { $PSScriptRoot }
$pythonExe = if ($env:PYTHON_EXE) { $env:PYTHON_EXE } else { "python" }
$log = "$backendRoot\uvicorn-run.log"
Set-Location $backendRoot

# The old version killed whatever listened on 8010 at startup. Two supervisors
# then killed each other's child every few seconds, forever. Port cleanup now
# belongs to the watchdog only.
while ($true) {
    Add-Content -Path $log -Value "===== [$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] starting uvicorn =====" -Encoding UTF8
    & $pythonExe -m uvicorn app.main:app --app-dir $backendRoot --host 127.0.0.1 --port 8010 *>> $log
    $code = $LASTEXITCODE
    Add-Content -Path $log -Value "===== [$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] uvicorn exited code=$code, restart in 3s =====" -Encoding UTF8
    Start-Sleep -Seconds 3
}
