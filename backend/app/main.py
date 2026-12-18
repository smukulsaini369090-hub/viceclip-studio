"""
VICECLIP STUDIO — FastAPI Server
==================================
The local-first AI viral video clipping studio engineered for high-retention Shorts.
"""

from __future__ import annotations

import logging
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.analysis import router as analysis_router
from app.api.batch import router as batch_router
from app.api.local_ingest import router as local_ingest_router
from app.api.render import router as render_router
from app.api.system import router as system_router
from app.api.telemetry import router as telemetry_router
from app.api.vault import router as vault_router
from app.config import get_settings
from app.core.errors import AppError, classify_exception, classify_http_status, format_error_payload
from app.core.proc_utils import cleanup_active_subprocesses, install_secret_redaction_filter
from app.db.database import close_db, get_db, recover_stale_states
from app.services.batch_worker import start_batch_worker, stop_batch_worker

# ═══════════════════════════════════════════════════════════════════════════════
# LOGGING CONFIGURATION (WITH SECRET REDACTION)
# ═══════════════════════════════════════════════════════════════════════════════

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
install_secret_redaction_filter()
logger = logging.getLogger("viceclip.server")

_SAFE_CACHE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SAFE_CACHE_FILE_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(?:mp4|m4a|mp3|wav|png|jpg|jpeg|webp)$", re.IGNORECASE)
_CACHE_MIME_MAP = {
    ".mp4": "video/mp4",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_WEBUI_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob: https://i.ytimg.com https://*.ytimg.com https://*.googleusercontent.com http://127.0.0.1:8000 http://localhost:8000; "
    "media-src 'self' blob: data: http://127.0.0.1:8000 http://localhost:8000; "
    "connect-src 'self' http://127.0.0.1:8000 http://localhost:8000 https:; "
    "font-src 'self' data:; "
    "frame-ancestors 'none'; base-uri 'self'"
)


# ═══════════════════════════════════════════════════════════════════════════════
# LIFESPAN CONTEXT MANAGER
# ═══════════════════════════════════════════════════════════════════════════════


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manages server startup, orphan cleanup, and graceful shutdown."""
    install_secret_redaction_filter()
    cfg = get_settings()

    logger.info("=" * 64)
    logger.info("  VICECLIP STUDIO — Booting Backend Server")
    logger.info("  Workspace: %s", cfg.workspace_dir if cfg.resolved_worker_mode != "cloud" else "cloud-sandbox")
    logger.info("=" * 64)

    # 1. Capability & Hardware Check
    caps = cfg.check_capabilities()
    hp = caps.get("hardware_profile") or {}
    logger.info(
        "Hardware: OS=%s, Tier=%s, Encoder=%s, Ladder=%s, CUDA=%s, Device=%s",
        caps.get("os_name", "unknown"),
        hp.get("tier", "unknown"),
        caps["encoder"],
        caps.get("verified_encoders", [caps["encoder"]]),
        caps["cuda"],
        hp.get("gpu_name") or caps["cuda_device"],
    )
    if cfg.resolved_worker_mode == "cloud" and not (cfg.worker_access_token or "").strip():
        logger.warning(
            "[SECURITY] WORKER_MODE=cloud is running without WORKER_ACCESS_TOKEN; "
            "configure WORKER_ACCESS_TOKEN before exposing this endpoint publicly."
        )

    # 2. Initialize Database & Tables + Recover orphaned active jobs/renders
    await get_db()
    await recover_stale_states()

    # 3. Sweep expired/orphaned temp upload & staging dirs (never touches reference originals)
    try:
        from app.services.local_extractor import sweep_orphan_temp_dirs

        sweep_orphan_temp_dirs()
    except Exception as exc:
        logger.warning("Orphan temp cleanup skipped: %s", exc)

    # 4. Start Unattended Batch Watchlist Worker
    start_batch_worker()

    yield

    # Shutdown
    logger.info("Shutting down VICECLIP STUDIO services...")
    await stop_batch_worker()
    killed = cleanup_active_subprocesses()
    if killed:
        logger.info("Terminated %d active child subprocess(es) on shutdown.", killed)
    await close_db()
    logger.info("Shutdown complete.")


# ═══════════════════════════════════════════════════════════════════════════════
# APPLICATION FACTORY & GLOBAL ERROR HANDLERS
# ═══════════════════════════════════════════════════════════════════════════════

app = FastAPI(
    title="VICECLIP STUDIO",
    version="2.0.0",
    description="Local-first AI viral video clipping studio engineered for viral Shorts",
    lifespan=lifespan,
)


@app.exception_handler(AppError)
async def _app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_payload())


@app.exception_handler(StarletteHTTPException)
async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=classify_http_status(exc.status_code, exc.detail),
    )


@app.exception_handler(RequestValidationError)
async def _validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Strip raw `input` values so secrets (API keys, cookies, tokens) are NEVER echoed in 422 JSON
    safe_errors: list[dict] = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", []) if p != "body")
        safe_errors.append({"loc": loc, "msg": str(err.get("msg", "Invalid value")), "type": str(err.get("type", "value_error"))})
    summary = "; ".join(f"{e['loc']}: {e['msg']}" if e["loc"] else e["msg"] for e in safe_errors) or "Invalid request payload."
    return JSONResponse(
        status_code=422,
        content=format_error_payload(
            error_code="VALIDATION_ERROR",
            title="Invalid Input",
            message=summary,
            recovery_action="Check the highlighted fields and submit again.",
            retryable=False,
        ),
    )


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception on %s %s: %s", request.method, request.url.path, exc)
    mapped = classify_exception(exc, context="Request")
    return JSONResponse(status_code=mapped.status_code, content=mapped.to_payload())


@app.middleware("http")
async def _security_headers_middleware(request: Request, call_next):
    """Apply defensive HTTP headers including compatible CSP for static WebUI documents."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    ctype = (response.headers.get("content-type") or "").lower()
    if "text/html" in ctype:
        response.headers.setdefault("Content-Security-Policy", _WEBUI_CSP)
    return response


@app.middleware("http")
async def _optional_worker_token_guard(request: Request, call_next):
    """
    When WORKER_ACCESS_TOKEN is configured (shared cloud worker deployments), protect
    `/api/*`, `/output/*`, and `/cache/*` while keeping health/status/capabilities and preflight open.
    """
    if request.method == "OPTIONS":
        return await call_next(request)
    path = request.url.path
    is_protected = (
        (path.startswith("/api/") and path not in ("/api/health", "/api/status", "/api/capabilities"))
        or path.startswith("/output/")
        or path.startswith("/cache/")
    )
    if is_protected:
        expected = (get_settings().worker_access_token or "").strip()
        if expected:
            auth_hdr = request.headers.get("authorization", "")
            bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
            provided = (
                request.headers.get("x-worker-token", "").strip()
                or bearer
                or request.query_params.get("token", "").strip()
            )
            if not provided or not secrets.compare_digest(provided, expected):
                return JSONResponse(
                    status_code=401,
                    content=format_error_payload(
                        error_code="UNAUTHORIZED",
                        title="Worker Token Required",
                        message="Worker access token required. Add it in Settings -> Editing Engine.",
                        recovery_action="Enter your Worker Access Token in Settings and reconnect.",
                        retryable=False,
                    ),
                )
    return await call_next(request)


# CORS: Allow local Studio origins, explicit CORS_ORIGINS, and verified ViceClip Vercel previews only
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().allowed_cors_origins,
    allow_origin_regex=r"^https://viceclip-studio(?:-[a-z0-9-]+)?\.vercel\.app$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Worker-Token", "Range", "Accept"],
    expose_headers=["Content-Disposition", "Content-Length", "Content-Range"],
)

# Mount Routers
app.include_router(telemetry_router)
app.include_router(analysis_router)
app.include_router(local_ingest_router)
app.include_router(render_router)
app.include_router(vault_router)
app.include_router(batch_router)
app.include_router(system_router)

# Mount Output Static Directory (rendered clips & covers only)
cfg = get_settings()
output_path = Path(cfg.output_dir).resolve()
cache_path = Path(cfg.cache_dir).resolve()
output_path.mkdir(parents=True, exist_ok=True)
cache_path.mkdir(parents=True, exist_ok=True)

app.mount("/output", StaticFiles(directory=str(output_path)), name="output")


# Strictly allowlisted /cache/{video_id}/{filename} media route — NEVER exposes
# SQLite DB, -wal/-shm, cookies.txt, ytdlp_auth.json, _local_uploads/, or _local_staging/
@app.api_route("/cache/{video_id}/{filename}", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_cache_media(video_id: str, filename: str):
    if (
        video_id.startswith("_")
        or not _SAFE_CACHE_ID_RE.match(video_id)
        or ".." in filename
        or not _SAFE_CACHE_FILE_RE.match(filename)
    ):
        return JSONResponse(
            status_code=404,
            content=format_error_payload(
                error_code="NOT_FOUND",
                title="Media Not Found",
                message="Requested cache media asset is not available.",
                retryable=False,
            ),
        )
    cache_root = Path(get_settings().cache_dir).resolve()
    target = (cache_root / video_id / filename).resolve()
    if not target.is_relative_to(cache_root / video_id) or not target.is_file():
        return JSONResponse(
            status_code=404,
            content=format_error_payload(
                error_code="NOT_FOUND",
                title="Media Not Found",
                message="Requested cache media asset does not exist.",
                retryable=False,
            ),
        )
    media_type = _CACHE_MIME_MAP.get(target.suffix.lower(), "application/octet-stream")
    return FileResponse(str(target), media_type=media_type)


# ═══════════════════════════════════════════════════════════════════════════════
# HEALTHCHECK ROOT
# ═══════════════════════════════════════════════════════════════════════════════


@app.get("/api/health", tags=["System & Settings"])
async def health_check() -> dict:
    """Returns basic healthcheck status and runtime binary availability."""
    s = get_settings()
    return {
        "status": "healthy",
        "app": "VICECLIP STUDIO",
        "version": "2.0.0",
        "ffmpeg_available": s.ffmpeg_ok,
        "encoder": s.encoder,
    }


# Serve prebuilt static Web UI on the same single port (:8000) when bundled
_workspace_root = Path(cfg.workspace_dir).resolve()
_webui_dir = next(
    (
        cand
        for cand in (_workspace_root / "backend" / "webui", _workspace_root / "frontend" / "out")
        if cand.is_dir() and (cand / "index.html").is_file()
    ),
    None,
)


class _WebUIStaticFiles(StaticFiles):
    """Serve prebuilt frontend assets while keeping unmatched `/api/*` and `/cache/*` strictly JSON."""

    async def get_response(self, path: str, scope) -> Response:
        clean = path.replace("\\", "/").strip("/")
        if clean in ("api", "cache") or clean.startswith(("api/", "cache/")):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return await super().get_response(path, scope)


if _webui_dir is not None:
    app.mount("/", _WebUIStaticFiles(directory=str(_webui_dir), html=True), name="webui")
else:
    @app.get("/", include_in_schema=False)
    async def root_worker_info() -> dict:
        return {"app": "VICECLIP STUDIO", "status": "worker_ready", "health": "/api/health"}
