"""
VICECLIP STUDIO — FastAPI Server
==================================
The local-first AI viral video clipping studio engineered for GTA 6 YouTube Shorts.
Outperforms OpusClip in clip detection, gaming layout framing, export speed,
and monetization safety.
"""

from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.analysis import router as analysis_router
from app.api.batch import router as batch_router
from app.api.render import router as render_router
from app.api.system import router as system_router
from app.api.telemetry import router as telemetry_router
from app.api.vault import router as vault_router
from app.config import get_settings
from app.db.database import close_db, get_db
from app.services.batch_worker import start_batch_worker, stop_batch_worker

# ═══════════════════════════════════════════════════════════════════════════════
# LOGGING CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("viceclip.server")


# ═══════════════════════════════════════════════════════════════════════════════
# LIFESPAN CONTEXT MANAGER
# ═══════════════════════════════════════════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manages server startup and graceful shutdown."""
    cfg = get_settings()

    logger.info("=" * 64)
    logger.info("  VICECLIP STUDIO — Booting Backend Server")
    logger.info("  Workspace: %s", cfg.workspace_dir)
    logger.info("=" * 64)

    # 1. Capability & Hardware Check
    caps = cfg.check_capabilities()
    logger.info(
        "Hardware: NVENC=%s, CUDA=%s, Device=%s, Encoder=%s",
        caps["nvenc"], caps["cuda"], caps["cuda_device"], caps["encoder"]
    )
    if cfg.resolved_worker_mode == "cloud" and not (cfg.worker_access_token or "").strip():
        logger.warning(
            "[SECURITY] WORKER_MODE=cloud is running without WORKER_ACCESS_TOKEN; "
            "configure WORKER_ACCESS_TOKEN before exposing this endpoint publicly."
        )

    # 2. Initialize Database & Tables
    await get_db()

    # 3. Start Unattended Batch Watchlist Worker
    start_batch_worker()

    yield

    # Shutdown
    logger.info("Shutting down VICECLIP STUDIO services...")
    await stop_batch_worker()
    await close_db()
    logger.info("Shutdown complete.")


# ═══════════════════════════════════════════════════════════════════════════════
# APPLICATION FACTORY
# ═══════════════════════════════════════════════════════════════════════════════

app = FastAPI(
    title="VICECLIP STUDIO",
    version="1.0.0",
    description="Local-first AI viral video clipping studio engineered for GTA 6 YouTube Shorts",
    lifespan=lifespan,
)


@app.middleware("http")
async def _security_headers_middleware(request: Request, call_next):
    """Apply baseline defensive HTTP headers to API and static responses."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


@app.middleware("http")
async def _optional_worker_token_guard(request: Request, call_next):
    """
    When WORKER_ACCESS_TOKEN is configured (shared cloud worker deployments), protect
    `/api/*`, `/output/*`, and `/cache/*` while keeping health/status checks and CORS preflight open.
    """
    if request.method == "OPTIONS":
        return await call_next(request)
    path = request.url.path
    is_protected = (
        (path.startswith("/api/") and path not in ("/api/health", "/api/status"))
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
                    content={"detail": "Worker access token required. Add it in Settings -> Editing Engine."},
                )
    return await call_next(request)


# CORS: Allow local Studio origins, explicit CORS_ORIGINS, and verified ViceClip Vercel previews only
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().allowed_cors_origins,
    allow_origin_regex=r"^https://viceclip-studio(?:-[a-z0-9-]+)?\.vercel\.app$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Worker-Token", "Range", "Accept"],
    expose_headers=["Content-Disposition", "Content-Length", "Content-Range"],
)

# Mount Routers
app.include_router(telemetry_router)
app.include_router(analysis_router)
app.include_router(render_router)
app.include_router(vault_router)
app.include_router(batch_router)
app.include_router(system_router)

# Mount Static Directories for Video Streaming in Frontend
cfg = get_settings()
output_path = Path(cfg.output_dir).resolve()
cache_path = Path(cfg.cache_dir).resolve()

output_path.mkdir(parents=True, exist_ok=True)
cache_path.mkdir(parents=True, exist_ok=True)

app.mount("/output", StaticFiles(directory=str(output_path)), name="output")
app.mount("/cache", StaticFiles(directory=str(cache_path)), name="cache")


# ═══════════════════════════════════════════════════════════════════════════════
# HEALTHCHECK ROOT
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/api/health", tags=["System & Settings"])
async def health_check() -> dict:
    """Returns basic healthcheck status."""
    return {
        "status": "healthy",
        "app": "VICECLIP STUDIO",
        "version": "1.0.0",
    }


# Serve prebuilt static Web UI on the same single port (:8000) when bundled,
# eliminating Node.js/Next.js setup overhead on end-user machines.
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
    """Serve prebuilt frontend assets while keeping unmatched `/api/*` responses strictly JSON."""

    async def get_response(self, path: str, scope) -> Response:
        clean = path.replace("\\", "/").strip("/")
        if clean == "api" or clean.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return await super().get_response(path, scope)


if _webui_dir is not None:
    app.mount("/", _WebUIStaticFiles(directory=str(_webui_dir), html=True), name="webui")
else:
    @app.get("/", include_in_schema=False)
    async def root_worker_info() -> dict:
        return {"app": "VICECLIP STUDIO", "status": "worker_ready", "health": "/api/health"}
