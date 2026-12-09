"""FastAPI 入口：注册 API、统一错误、MySQL 初始化与前端静态资源托管。"""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
)
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import (
    admin,
    admin_content,
    admin_positions_sync,
    admin_rbac,
    agent_public,
    analytics,
    asr,
    auth,
    batches,
    coverage,
    feedback,
    interviews,
    metrics as admin_metrics,
    notifications,
    positions,
    quality,
    question_feedback,
    recordings,
    resumes,
    screenings,
    share,
    templates,
    training,
    weekly,
    wrong_book,
    company_packs,
    tts,
    voice_ws,
)
from app.config import load_env
from app.db import (
    DATA_DIR,
    db_session,
    ensure_default_account,
    init_db,
    seed_reference_data,
)
from app.models import error_response
from app.services import content_guard, llm, metrics, retention, scheduler

load_env()

logger = logging.getLogger("app.main")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = PROJECT_ROOT / "frontend"
# Vue 3 前端（Vite 产物）同时托管在 / 与 /v2，保留迁移期链接。
WEB_DIST_DIR = PROJECT_ROOT / "web" / "dist"

init_db()
with db_session() as _conn:
    ensure_default_account(_conn)
templates.seed_builtin_templates()
seed_reference_data()
try:
    # 升级后首次启动：把历史报告中的敏感词命中补入待审队列。
    content_guard.backfill_moderation_queue()
except Exception:
    logger.exception("moderation_backfill_failed")

app = FastAPI(title="AI 求职面试官", version="1.0.0")

_cors_origins = [
    origin.strip()
    for origin in os.environ.get(
        "CORS_ORIGINS", "http://127.0.0.1:8010,http://localhost:8010"
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def request_context(request, call_next):
    """为每个请求生成 request_id，写入日志上下文并回写响应头，便于排障。"""
    request_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:16]
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


@app.middleware("http")
async def no_cache_static(request, call_next):
    """前端静态资源（html/js/css）每次回源校验，避免改版后浏览器用旧脚本。"""
    response = await call_next(request)
    path = request.url.path
    # / 与 /v2/ 都由 StaticFiles(html=True) 返回目录下的 index.html，
    # 路径本身不以 .html 结尾，需显式纳入 no-cache，否则发版后浏览器会用旧
    # index.html 引用已失效的 chunk 哈希，导致白屏。
    if path in ("/", "/v2", "/v2/", "/sw.js") or path.endswith((".html", ".js", ".css")):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


app.include_router(auth.router)
app.include_router(auth.me_router)
app.include_router(admin.router)
app.include_router(admin_content.router)
app.include_router(admin_content.public_router)
app.include_router(admin_positions_sync.router)
app.include_router(admin_rbac.router)
app.include_router(analytics.router)
app.include_router(resumes.router)
app.include_router(screenings.router)
app.include_router(interviews.router)
app.include_router(agent_public.router)
app.include_router(recordings.router)
app.include_router(training.router)
app.include_router(wrong_book.router)
app.include_router(weekly.router)
app.include_router(company_packs.router)
app.include_router(templates.router)
app.include_router(batches.router)
app.include_router(share.router)
app.include_router(positions.router)
app.include_router(notifications.router)
app.include_router(feedback.router)
# 比赛增强模块：行业覆盖（公共只读）、质量评测、健康度指标、题目级反馈。
app.include_router(coverage.router)
app.include_router(quality.router)
app.include_router(admin_metrics.router)
app.include_router(question_feedback.router)
# 服务端语音合成（可选）：未配置 TTS_PROVIDER 时接口返回 503，前端回退浏览器播报。
app.include_router(tts.router)
# 服务端语音识别（可选）：浏览器不支持语音识别时，前端录音上传后转写。
app.include_router(asr.router)
# 实时语音面试网关（P1）：WebSocket + 流式 LLM，文本回推。
app.include_router(voice_ws.router)


@app.on_event("startup")
def startup_retention_tasks():
    """启动时备份数据库并清理过期数据。"""
    try:
        retention.backup_db()
    except Exception:
        logger.exception("startup_backup_failed")
    try:
        retention.cleanup()
    except Exception:
        logger.exception("startup_cleanup_failed")
    try:
        scheduler.start()
    except Exception:
        logger.exception("startup_scheduler_failed")


@app.get("/api/health")
def health():
    """探活：同时校验数据库可读与磁盘余量，异常返回 503 便于监控告警。"""
    try:
        with db_session() as conn:
            conn.execute("SELECT 1").fetchone()
        disk = shutil.disk_usage(str(DATA_DIR))
        backups = sorted(retention.BACKUP_DIR.glob("*.sql"))
    except Exception:
        logger.exception("health_check_failed")
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "db": "error", "engine": llm.engine_name()},
        )
    return {
        "status": "ok",
        "engine": llm.engine_name(),
        "auth_required": True,
        "db": "ok",
        "disk_free_bytes": disk.free,
        "last_backup": backups[-1].name if backups else None,
    }


@app.get("/metrics")
def prometheus_metrics():
    """Prometheus 文本指标：进程存活时长与近 24 小时错误数。"""
    lines = [
        "# HELP teae_uptime_seconds 服务进程存活秒数",
        "# TYPE teae_uptime_seconds gauge",
        f"teae_uptime_seconds {metrics.uptime_seconds()}",
        "# HELP teae_errors_24h 近 24 小时服务端错误数",
        "# TYPE teae_errors_24h gauge",
        f"teae_errors_24h {metrics.error_count_24h()}",
    ]
    return PlainTextResponse("\n".join(lines) + "\n")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request, _exc: RequestValidationError):
    return error_response("INVALID_ARGUMENT", "请求参数不合法，请检查输入", 422)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request, exc: StarletteHTTPException):
    request_id = getattr(request.state, "request_id", "-")
    if exc.status_code == 401:
        return error_response("UNAUTHORIZED", str(exc.detail), 401)
    if exc.status_code == 403:
        return error_response("FORBIDDEN", str(exc.detail), 403)
    if exc.status_code == 404:
        return error_response("NOT_FOUND", "资源不存在", 404)
    if exc.status_code >= 500:
        metrics.record_error()
        logger.error(
            "http_error request_id=%s path=%s status=%s",
            request_id,
            request.url.path,
            exc.status_code,
        )
        return error_response("INTERNAL_ERROR", "服务器内部错误", exc.status_code)
    return error_response("INVALID_ARGUMENT", str(exc.detail), exc.status_code)


@app.exception_handler(auth.LegalConsentRequired)
async def legal_consent_handler(_request, _exc):
    """未同意《用户协议》《隐私政策》时，业务接口统一返回 403 TERMS_REQUIRED。"""
    return error_response(
        "TERMS_REQUIRED", "请先阅读并同意《用户协议》与《隐私政策》", 403
    )


@app.exception_handler(Exception)
async def unexpected_exception_handler(request, exc: Exception):
    metrics.record_error()
    logger.exception(
        "unhandled_error request_id=%s path=%s",
        getattr(request.state, "request_id", "-"),
        request.url.path,
        exc_info=exc,
    )
    return error_response("INTERNAL_ERROR", "服务器内部错误", 500)


@app.get("/")
def index():
    index_file = WEB_DIST_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return HTMLResponse(
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<title>AI 求职面试官</title></head><body>"
        "<h1>AI 求职面试官</h1>"
        "<p>后端已启动，前端页面尚未就绪。</p>"
        "<p>API 健康检查：<a href=\"/api/health\">/api/health</a></p>"
        "</body></html>"
    )


class SafeStaticFiles(StaticFiles):
    """前端目录尚未创建时，静态请求返回统一 404 而不是 500。"""

    async def check_config(self):
        if not os.path.isdir(self.directory):
            return
        await super().check_config()

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except RuntimeError:
            return error_response("NOT_FOUND", "资源不存在", 404)


if WEB_DIST_DIR.is_dir():
    app.mount(
        "/v2",
        SafeStaticFiles(directory=str(WEB_DIST_DIR), html=True, check_dir=False),
        name="frontend_v2",
    )

app.mount(
    "/",
    SafeStaticFiles(directory=str(WEB_DIST_DIR), html=True, check_dir=False),
    name="frontend",
)
