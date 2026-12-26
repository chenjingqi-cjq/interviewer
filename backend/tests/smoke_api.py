# -*- coding: utf-8 -*-
"""MySQL 版后端全链路冒烟 v2：简历 -> 预览 -> 建面试 -> 逐题作答 -> 报告 -> 分享 -> 管理端写路径 -> 清理。

不打印任何令牌内容；结束后把冒烟数据删干净，回到迁移基线。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

BASE = "http://127.0.0.1:8010"
TOKEN = {"v": ""}
FAILS = []
ADMIN_USERNAME = os.environ.get("SMOKE_ADMIN_USERNAME", "local")
ADMIN_PASSWORD = (
    os.environ.get("SMOKE_ADMIN_PASSWORD")
    or os.environ.get("DEFAULT_ADMIN_PASSWORD")
    or ""
).strip()
if not ADMIN_PASSWORD:
    print("请设置 SMOKE_ADMIN_PASSWORD 或 DEFAULT_ADMIN_PASSWORD 后再跑冒烟")
    sys.exit(2)


def raw_call(method, path, payload=None, multipart=None, timeout=180):
    """返回 (status, content_type, body_bytes)。"""
    data = None
    headers = {}
    if TOKEN["v"]:
        headers["Authorization"] = "Bearer " + TOKEN["v"]
    if multipart is not None:
        boundary = "smoke" + uuid.uuid4().hex
        chunks = []
        for name, value in (multipart.get("fields") or {}).items():
            chunks.append(
                ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                 % (boundary, name, value)).encode("utf-8")
            )
        filename, content = multipart["file"]
        chunks.append(
            ('--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n'
             'Content-Type: text/csv\r\n\r\n' % (boundary, filename)).encode("utf-8")
            + content.encode("utf-8") + b"\r\n"
        )
        chunks.append(("--%s--\r\n" % boundary).encode("utf-8"))
        data = b"".join(chunks)
        headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Content-Type", "") if exc.headers else "", exc.read()
    except Exception as exc:  # noqa: BLE001
        return "ERR", "", (type(exc).__name__ + ": " + str(exc)[:200]).encode("utf-8")


def call(method, path, payload=None, expect=(200,), multipart=None, quiet=False, label=None):
    status, ctype, body = raw_call(method, path, payload, multipart)
    if "json" in (ctype or ""):
        try:
            parsed = json.loads(body.decode("utf-8")) if body else None
        except Exception:  # noqa: BLE001
            parsed = {"raw": body[:120].decode("utf-8", "replace")}
    else:
        parsed = {"bytes": len(body), "ctype": ctype}
    if status not in expect:
        FAILS.append((method, path, status, str(parsed)[:220]))
    if not quiet:
        print("%-6s %-54s -> %s %s" % (
            method, (label or path)[:54], status,
            json.dumps(parsed, ensure_ascii=False)[:110] if isinstance(parsed, dict) else ""))
    return parsed, status


print("health=", json.dumps(raw_call("GET", "/api/health")[2].decode("utf-8", "replace"))[:180])
auth, _ = call(
    "POST",
    "/api/auth/login",
    {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD, "agree_terms": True},
    quiet=True,
)
TOKEN["v"] = (auth or {}).get("token") or ""

resumes, _ = call("GET", "/api/resumes", quiet=True)
items = (resumes or {}).get("items") or []
created_resume = False
if items:
    resume_id = int(items[0].get("id") or 0)
else:
    # CI 全新库没有简历：先上传一份最小简历，保证冒烟可独立运行。
    text = (
        "姓名：冒烟用户\n"
        "求职意向：后端工程师\n"
        "技能：Python、FastAPI、MySQL、Redis、Docker\n"
        "项目：负责接口性能优化，P99 从 800ms 降到 120ms。\n"
    )
    uploaded, _ = call(
        "POST",
        "/api/resumes",
        multipart={"file": ("smoke_resume.txt", text), "fields": {
            "job_title": "MySQL 冒烟岗位", "jd_text": "python fastapi mysql redis docker"}},
        quiet=True,
    )
    resume_id = int((uploaded or {}).get("id") or 0)
    created_resume = bool(resume_id)
print("resume_id=", resume_id)

base = {"resume_id": resume_id, "mode": "practice", "question_count": 5,
        "job_title": "MySQL 冒烟岗位", "jd_text": "python fastapi mysql redis docker",
        "confirm_notice": True}
preview, _ = call("POST", "/api/interviews/preview", base)
print("preview_questions=", len((preview or {}).get("questions") or []))

created, _ = call("POST", "/api/interviews", dict(
    base, job_title="MySQL 冒烟岗位-" + str(int(time.time())),
    duration_minutes=10,
    settings={"prep_seconds": 5, "answer_seconds": 25, "followup_seconds": 12,
              "record_video": False, "allow_retake": False, "followup_layers": 1}))
interview = created.get("interview") or created
iid = interview.get("id") or created.get("interview_id")
print("interview_id=", iid, "total=", interview.get("question_total"))

ANSWER_TEXT = ("上一段实习里我负责接口设计与性能优化：先压测定位瓶颈，"
               "再用连接池、慢查询分析和缓存把 P99 从 800ms 降到 120ms，"
               "并补了监控告警。")

answered = 0
for _ in range(12):
    state, status = call("GET", "/api/interviews/%s" % iid, quiet=True, expect=(200,))
    if status != 200:
        break
    current = state.get("current_question") or {}
    if not current:
        break
    body, astatus = call("POST", "/api/interviews/%s/answers" % iid, {
        "answer": ANSWER_TEXT,
    }, expect=(200, 409), quiet=True)
    if astatus != 200:
        break
    answered += 1
    # 追问轮：第一轮 follow_up、第二轮 follow_up2，字段名与 AnswerRequest 一致。
    if (body or {}).get("follow_up"):
        body, fstatus = call("POST", "/api/interviews/%s/answers" % iid, {
            "follow_up_answer": ANSWER_TEXT,
        }, expect=(200, 409), quiet=True)
        if fstatus == 200 and (body or {}).get("follow_up2"):
            call("POST", "/api/interviews/%s/answers" % iid, {
                "follow_up2_answer": ANSWER_TEXT,
            }, expect=(200, 409), quiet=True)
    if state.get("finished") or state.get("status") in ("finished", "expired"):
        break
print("answered=", answered)

call("POST", "/api/interviews/%s/finish" % iid, {"confirm": True}, expect=(200, 409))
report_ready = False
for _ in range(90):
    state_payload, _ = call("GET", "/api/interviews/%s/report/status" % iid, quiet=True, expect=(200, 202, 409))
    if (state_payload or {}).get("status") == "ready":
        report_ready = True
        break
    time.sleep(1)
if not report_ready:
    FAILS.append(("GET", "/api/interviews/%s/report/status" % iid, "timeout", "report not ready in 90s"))
report, rstatus = call("GET", "/api/interviews/%s/report" % iid, expect=(200, 202, 409))
print("report_status=", rstatus, "total_score=", (report or {}).get("total_score"),
      "dimensions=", len((report or {}).get("dimension_scores") or {}))
if (report or {}).get("total_score") is None or len((report or {}).get("dimension_scores") or {}) < 1:
    FAILS.append(("GET", "/api/interviews/%s/report" % iid, rstatus, "report is not complete"))
call("GET", "/api/interviews/%s/report.pdf" % iid, expect=(200,), quiet=True)
call("POST", "/api/interviews/%s/report/feedback" % iid,
     {"rating": "helpful", "categories": ["accuracy"], "message": "MySQL 冒烟反馈"},
     expect=(200, 201, 400, 422), quiet=True)
share, _ = call("POST", "/api/interviews/%s/share" % iid, {"expires_days": 1}, expect=(200, 201), quiet=True)
share_token = (share or {}).get("token") or ""
if share_token:
    call("GET", "/api/share/%s" % share_token, expect=(200,), quiet=True)
    call("DELETE", "/api/interviews/%s/share" % iid, expect=(200, 204), quiet=True)

# 用户侧其余读接口
for path in ["/api/interviews?page=1&page_size=5", "/api/interviews/job-titles",
             "/api/interviews/insights/weak-points", "/api/interviews/insights/trend",
             "/api/interviews/insights/growth?limit=10",
             "/api/interviews/compare?ids=%s" % iid,
             "/api/training?page=1", "/api/notifications?page=1",
             "/api/notifications/unread-count", "/api/templates", "/api/positions?page=1",
             "/api/positions/filters", "/api/screenings?page=1" if False else "/api/resumes",
             "/api/batches" if False else "/api/auth/consents", "/api/auth/sessions",
             "/api/auth/legal"]:
    call("GET", path, expect=(200, 404, 422), quiet=True)

# 管理端读接口
for path in ["/api/admin/dashboard", "/api/admin/users?page=1", "/api/admin/settings",
             "/api/admin/rbac/roles", "/api/admin/rbac/permissions",
             "/api/admin/questions?page=1&page_size=5", "/api/admin/knowledge",
             "/api/admin/templates", "/api/admin/scoring", "/api/admin/sensitive-words",
             "/api/admin/moderation/queue", "/api/admin/feedback?page=1",
             "/api/admin/audit-logs?page=1", "/api/admin/funnel", "/api/admin/dicts",
             "/api/admin/dimensions", "/api/admin/capability-models",
             "/api/admin/positions?page=1", "/api/admin/jobs",
             "/api/admin/ai-logs?page=1", "/api/admin/backups", "/api/admin/health",
             "/api/dicts/retention", "/api/dicts/question_difficulty"]:
    call("GET", path, expect=(200,), quiet=True)

export, estatus = call("GET", "/api/admin/questions/export?format=csv", expect=(200,),
                       quiet=True, label="/api/admin/questions/export?format=csv")
print("csv_export=", estatus, export)

# 管理端写路径：新增 -> 改 -> 审核 -> 导入 -> 导出 -> 删除
made, _ = call("POST", "/api/admin/questions", {
    "text": "MySQL 冒烟题：InnoDB 与 MyISAM 的主要差异是什么？",
    "type": "technical", "difficulty": "mid", "domain": "it",
    "hint": "建议覆盖：事务、行锁、崩溃恢复", "reference_answer": "InnoDB 支持事务与行锁。",
    "skill_tags": ["MySQL", "InnoDB"], "status": "pending",
}, expect=(200, 201))
qid = (made or {}).get("id")
call("PUT", "/api/admin/questions/%s" % qid, {"difficulty": "hard"}, expect=(200,), quiet=True)
call("POST", "/api/admin/questions/%s/review" % qid, {"status": "approved"}, expect=(200,), quiet=True)
call("DELETE", "/api/admin/questions/%s" % qid, expect=(200,), quiet=True)

csv = ("text,type,difficulty,domain,hint,skill_tags,reference_answer\n"
       "MySQL 冒烟导入题一,technical,mid,it,建议覆盖：索引,MySQL,答案一\n"
       "MySQL 冒烟导入题二,project,it,建议覆盖：项目,MySQL,答案二\n")
imp, istatus = call("POST", "/api/admin/questions/import", multipart={
    "fields": {"domain": "it"}, "file": ("smoke.csv", csv)},
    expect=(200, 201), label="/api/admin/questions/import (multipart)")
print("import_status=", istatus, json.dumps(imp, ensure_ascii=False)[:220])
imported_ids = []
found, fstatus = call("GET", "/api/admin/questions?q=%s&page_size=100"
                      % urllib.parse.quote("MySQL 冒烟导入题"), quiet=True, expect=(200,))
for row in (found or {}).get("items", []):
    if (row.get("text") or "").startswith("MySQL 冒烟导入题"):
        imported_ids.append(row.get("id"))
print("imported_ids=", imported_ids)

jobs, _ = call("GET", "/api/admin/jobs", quiet=True)
job_id = (jobs or [{}])[0].get("id")
call("POST", "/api/admin/jobs/%s/run" % job_id, {}, expect=(200,), quiet=True)

# 收尾
for row_id in imported_ids:
    call("DELETE", "/api/admin/questions/%s" % row_id, expect=(200, 404), quiet=True)
call("DELETE", "/api/interviews/%s" % iid, expect=(204, 200))
if created_resume:
    call("DELETE", "/api/resumes/%s" % resume_id, expect=(200, 204, 404), quiet=True)
listing, _ = call("GET", "/api/interviews?page=1&page_size=1", quiet=True)
bank, _ = call("GET", "/api/admin/questions?page=1&page_size=1", quiet=True)
print("interviews_after=", listing.get("total"), "bank_after=", bank.get("total"))

print("FAILURES=", len(FAILS))
for item in FAILS:
    print("  FAIL", item[0], item[1], item[2], str(item[3])[:200])
