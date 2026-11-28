$ErrorActionPreference = 'Stop'
$base = 'http://127.0.0.1:8899'
$adminUser = if ($env:SMOKE_ADMIN_USERNAME) { $env:SMOKE_ADMIN_USERNAME } else { 'local' }
$adminPass = $env:SMOKE_ADMIN_PASSWORD
if (-not $adminPass) { throw '请设置 SMOKE_ADMIN_PASSWORD 后再运行 smoke_task3.ps1' }
$loginBody = @{ username = $adminUser; password = $adminPass } | ConvertTo-Json
$login = Invoke-RestMethod -Method Post -Uri "$base/api/auth/login" -ContentType 'application/json' -Body $loginBody
$h = @{ Authorization = "Bearer $($login.token)" }

function Check($name, $cond) {
  if ($cond) { Write-Output "PASS $name" } else { Write-Output "FAIL $name" }
}
function StatusCode($block) {
  try { & $block | Out-Null; return 200 } catch { return [int]$_.Exception.Response.StatusCode }
}

# --- dimensions CRUD ---
$dim = Invoke-RestMethod -Method Post -Uri "$base/api/admin/dimensions" -Headers $h -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes('{"name":"smoke_dim","description":"d","scoring_standard":"s","weight_min":0,"weight_max":50}'))
Check 'dimension_create_201' ($dim.id -gt 0 -and $dim.name -eq 'smoke_dim')
$dupCode = StatusCode { Invoke-RestMethod -Method Post -Uri "$base/api/admin/dimensions" -Headers $h -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes('{"name":"smoke_dim"}')) }
Check 'dimension_duplicate_409' ($dupCode -eq 409)
$upd = Invoke-RestMethod -Method Put -Uri "$base/api/admin/dimensions/$($dim.id)" -Headers $h -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes('{"status":"disabled","weight_max":60}'))
Check 'dimension_update' ($upd.status -eq 'disabled' -and $upd.weight_max -eq 60)

# --- capability model referencing dim -> delete must 409 ---
$items = '[{"dimension_id":' + $dim.id + ',"name":"smoke_dim","weight":60},{"dimension_id":1,"name":"x","weight":40}]'
$model = Invoke-RestMethod -Method Post -Uri "$base/api/admin/capability-models" -Headers $h -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes('{"name":"smoke_model","job_family":"it","items":' + $items + '}'))
Check 'model_create_201' ($model.id -gt 0 -and $model.status -eq 'draft')
$delDimCode = StatusCode { Invoke-RestMethod -Method Delete -Uri "$base/api/admin/dimensions/$($dim.id)" -Headers $h }
Check 'dimension_delete_in_use_409' ($delDimCode -eq 409)

# --- weights not 100 -> 422 WEIGHTS_NOT_100 ---
try {
  Invoke-RestMethod -Method Post -Uri "$base/api/admin/capability-models" -Headers $h -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes('{"name":"bad","job_family":"it","items":[{"dimension_id":1,"weight":50}]}')) | Out-Null
  Check 'model_weights_422' $false
} catch {
  $body = $_.ErrorDetails.Message
  Check 'model_weights_422' (([int]$_.Exception.Response.StatusCode) -eq 422 -and $body -match 'WEIGHTS_NOT_100')
}

# --- model update version+1 / publish / delete-published-409 / offline / delete ---
$updM = Invoke-RestMethod -Method Put -Uri "$base/api/admin/capability-models/$($model.id)" -Headers $h -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes('{"name":"smoke_model_v2"}'))
Check 'model_update_version' ($updM.version -eq 2 -and $updM.name -eq 'smoke_model_v2')
$pub = Invoke-RestMethod -Method Post -Uri "$base/api/admin/capability-models/$($model.id)/publish" -Headers $h
Check 'model_publish' ($pub.status -eq 'published')
$delPubCode = StatusCode { Invoke-RestMethod -Method Delete -Uri "$base/api/admin/capability-models/$($model.id)" -Headers $h }
Check 'model_delete_published_409' ($delPubCode -eq 409)
$off = Invoke-RestMethod -Method Post -Uri "$base/api/admin/capability-models/$($model.id)/offline" -Headers $h
Check 'model_offline' ($off.status -eq 'offline')
$delM = Invoke-RestMethod -Method Delete -Uri "$base/api/admin/capability-models/$($model.id)" -Headers $h
Check 'model_delete' ($delM.deleted -eq $true)
$delD = Invoke-RestMethod -Method Delete -Uri "$base/api/admin/dimensions/$($dim.id)" -Headers $h
Check 'dimension_delete_after_unref' ($delD.deleted -eq $true)

# --- dicts admin CRUD + public query ---
$dict = Invoke-RestMethod -Method Post -Uri "$base/api/admin/dicts" -Headers $h -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes('{"dict_type":"smoke_type","dict_key":"k1","label":"L1","value":"v1","sort":1}'))
Check 'dict_create_201' ($dict.id -gt 0)
$dupDictCode = StatusCode { Invoke-RestMethod -Method Post -Uri "$base/api/admin/dicts" -Headers $h -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes('{"dict_type":"smoke_type","dict_key":"k1","label":"L1"}')) }
Check 'dict_duplicate_409' ($dupDictCode -eq 409)
$adminDicts = Invoke-RestMethod -Uri "$base/api/admin/dicts?dict_type=question_type" -Headers $h
Check 'admin_dicts_list' ($adminDicts.total -eq 4)
$pubDicts = Invoke-RestMethod -Uri "$base/api/dicts/question_type"
Check 'public_dicts_no_auth' ($pubDicts.Count -eq 4 -and $pubDicts[0].key -eq 'behavioral')
$pubSmoke = Invoke-RestMethod -Uri "$base/api/dicts/smoke_type"
Check 'public_dicts_new_type' ($pubSmoke.Count -eq 1 -and $pubSmoke[0].value -eq 'v1')
Invoke-RestMethod -Method Delete -Uri "$base/api/admin/dicts/$($dict.id)" -Headers $h | Out-Null
$pubSmoke2 = Invoke-RestMethod -Uri "$base/api/dicts/smoke_type"
Check 'public_dicts_after_delete' ($pubSmoke2.Count -eq 0)

# --- jobs ---
$jobs = Invoke-RestMethod -Uri "$base/api/admin/jobs" -Headers $h
Check 'jobs_list_4' ($jobs.Count -eq 4)
$jobId = $jobs[0].id
$toggled = Invoke-RestMethod -Method Post -Uri "$base/api/admin/jobs/$jobId/toggle" -Headers $h
Check 'job_toggle' ($toggled.enabled -eq (-not $jobs[0].enabled))
$toggled2 = Invoke-RestMethod -Method Post -Uri "$base/api/admin/jobs/$jobId/toggle" -Headers $h
Check 'job_toggle_back' ($toggled2.enabled -eq $jobs[0].enabled)
$run = Invoke-RestMethod -Method Post -Uri "$base/api/admin/jobs/$jobId/run" -Headers $h
Check 'job_run' ($run.result -eq 'success' -and $run.run_id -gt 0)
$runs = Invoke-RestMethod -Uri "$base/api/admin/jobs/$jobId/runs" -Headers $h
Check 'job_runs_list' ($runs.total -ge 1)

# --- ai-logs (fallback path produces rows when LLM key absent) ---
$ai = Invoke-RestMethod -Uri "$base/api/admin/ai-logs?days=1" -Headers $h
Write-Output ("INFO ai_logs_total=" + $ai.total)
Check 'ai_logs_query_ok' ($null -ne $ai.items)
$aiScene = Invoke-RestMethod -Uri "$base/api/admin/ai-logs?scene=scoring&status=success&days=30" -Headers $h
Check 'ai_logs_filter_ok' ($null -ne $aiScene.items)

# --- audit logs written ---
$audit = Invoke-RestMethod -Uri "$base/api/admin/audit-logs?action=dimension" -Headers $h
Check 'audit_dimension' ($audit.total -ge 2)
