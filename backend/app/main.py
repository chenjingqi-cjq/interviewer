"""FastAPI 入口：注册 API、统一错误、MySQL 初始化与前端静态资源托管。"""

from __future__ import annotations

import logging
import os
import secrets
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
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
    catalog,
    classes,
    coverage,
    feedback,
    interviews,
    localize,
    metrics as admin_metrics,
    notifications,
    positions,
    push,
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
    db_session,
    ensure_default_account,
    init_db,
    seed_reference_data,
)
from app.models import error_response
from app.services import content_guard, metrics, perf, report_worker, retention, scheduler

load_env()
# 静态资源长缓存开关：STATIC_CACHE=0 时全部退回 no-cache，便于紧急回滚。
_STATIC_CACHE_ENABLED = os.environ.get("STATIC_CACHE", "1") != "0"
_MAX_JSON_REQUEST_BYTES = 1024 * 1024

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

app = FastAPI(
    title="AI 求职面试官",
    version="1.0.0",
    # 生产环境不暴露 OpenAPI 文档与 schema，减少接口面指纹信息。
    docs_url="/docs" if os.environ.get("DEBUG") == "1" else None,
    redoc_url=None,
    openapi_url="/openapi.json" if os.environ.get("DEBUG") == "1" else None,
)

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
# 静态资源压缩：前端 JS/CSS 未压缩时首屏要传 480KB，开启 gzip 后约 150KB。
app.add_middleware(GZipMiddleware, minimum_size=1024)

@app.middleware("http")
async def request_context(request, call_next):
    """为每个请求生成 request_id，写入日志上下文并回写响应头，便于排障。"""
    request_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:16]
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    return response


@app.middleware("http")
async def security_headers(request, call_next):
    """基础安全响应头：防嗅探、防嵌套、限制设备权限与 Referrer 泄露。"""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(self), microphone=(self), geolocation=()"
    )
    return response


@app.middleware("http")
async def limit_json_body(request, call_next):
    """JSON 请求先按 Content-Length 拒超大包；上传走 multipart 并有各自限额。"""
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if content_type == "application/json" and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        try:
            content_length = int(request.headers.get("content-length") or "0")
        except ValueError:
            content_length = 0
        if content_length > _MAX_JSON_REQUEST_BYTES:
            return error_response("PAYLOAD_TOO_LARGE", "请求内容过大", 413)
    return await call_next(request)


@app.middleware("http")
async def no_cache_static(request, call_next):
    """静态资源缓存：带内容哈希的 /assets 长缓存，其余（html/js/sw）每次回源校验。

    发版后浏览器必须拿到新的 index.html，否则会引用已失效的 chunk 哈希导致白屏；
    只有 Vite 产物里的哈希文件才允许 immutable。静态缓存可用 STATIC_CACHE=0 全局关闭。
    """
    response = await call_next(request)
    path = request.url.path
    if _STATIC_CACHE_ENABLED and path.startswith(("/assets/", "/v2/assets/")):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
    if path in ("/", "/v2", "/v2/", "/sw.js") or path.endswith((".html", ".js", ".css")):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


@app.middleware("http")
async def record_latency(request, call_next):
    """记录接口耗时到内存样本，供运营后台只读展示；不写库、不阻塞请求。"""
    started = time.perf_counter()
    response = await call_next(request)
    elapsed = (time.perf_counter() - started) * 1000
    perf.record_request(request.url.path, request.method, elapsed)
    if os.environ.get("DEBUG") == "1":
        response.headers["X-Elapsed-Ms"] = f"{elapsed:.1f}"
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
app.include_router(localize.router)
app.include_router(agent_public.router)
app.include_router(recordings.router)
app.include_router(training.router)
app.include_router(wrong_book.router)
app.include_router(weekly.router)
app.include_router(company_packs.router)
app.include_router(templates.router)
app.include_router(batches.router)
app.include_router(classes.router)
app.include_router(share.router)
app.include_router(positions.router)
app.include_router(notifications.router)
app.include_router(push.router)
app.include_router(feedback.router)
# 比赛增强模块：行业覆盖（公共只读）、质量评测、健康度指标、题目级反馈。
app.include_router(coverage.router)
app.include_router(catalog.router)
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
        # 报告由进程内后台线程生成；上次进程退出时还在 generating 的报告需要重跑。
        report_worker.resume_interrupted_generations()
    except Exception:
        logger.exception("startup_report_recovery_failed")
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
    except Exception:
        logger.exception("health_check_failed")
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "db": "error"},
        )
    # 公开探活只暴露存活与数据库状态；引擎、模型、磁盘与备份信息由管理端接口提供。
    return {
        "status": "ok",
        "auth_required": True,
        "db": "ok",
    }


@app.get("/metrics")
def prometheus_metrics(request: Request):
    """Prometheus 文本指标：配置 METRICS_TOKEN 后需带 X-Metrics-Token 访问。"""
    expected = (os.getenv("METRICS_TOKEN") or "").strip()
    host = request.client.host if request.client else ""
    if expected:
        provided = (request.headers.get("X-Metrics-Token") or "").strip()
        if not secrets.compare_digest(provided, expected):
            return PlainTextResponse("not found", status_code=404)
    elif host not in {"127.0.0.1", "::1"}:
        return PlainTextResponse("not found", status_code=404)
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
