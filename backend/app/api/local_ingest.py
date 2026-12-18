"""
VICECLIP STUDIO — Local Video Ingest API
==========================================
Hardened endpoints for:
  • Capabilities probe (`GET /api/capabilities`)
  • Loopback-only Windows File Explorer picker (`POST /api/ingest/local/pick`)
  • Per-session-locked chunked resumable upload (`init` / `PUT chunk` / `complete` / `DELETE`)
  • Staged preview thumbnail & Range-capable local video streaming
  • Allowlisted local video analysis (`POST /api/ingest/local/analyze`)
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.api.telemetry import broadcast_telemetry
from app.config import get_settings
from app.core.errors import classify_exception
from app.core.proc_utils import require_free_disk_space
from app.db.database import cache_get_video
from app.db.models import (
    LocalAnalyzeRequest,
    LocalCapabilitiesResponse,
    LocalUploadInitRequest,
    validate_safe_id,
)
from app.services.local_extractor import (
    MAX_UPLOAD_BYTES,
    SUPPORTED_LOCAL_EXTENSIONS,
    SUPPORTED_LOCAL_EXT_SET,
    SelectionEntry,
    cancel_upload_session,
    create_upload_session,
    finalize_upload_session,
    get_selection,
    get_upload_session,
    guess_video_mime_type,
    pick_local_video_native,
    touch_upload_session,
)

logger = logging.getLogger("viceclip.api.local_ingest")

router = APIRouter(prefix="/api", tags=["Local Video Ingest"])

_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_PICKER_BUSY = False
_UPLOAD_LOCKS: dict[str, asyncio.Lock] = {}
_ACTIVE_LOCAL_TOKENS: set[str] = set()
_MIN_ANALYSIS_FREE_BYTES = 200 * 1024 * 1024


def _get_upload_lock(upload_id: str) -> asyncio.Lock:
    lock = _UPLOAD_LOCKS.get(upload_id)
    if lock is None:
        lock = asyncio.Lock()
        _UPLOAD_LOCKS[upload_id] = lock
    return lock


def _is_strict_loopback_request(request: Request) -> bool:
    """
    Verify the request originates directly from local loopback with ZERO proxy forwarding headers.
    """
    for hdr in ("x-forwarded-for", "forwarded", "x-real-ip"):
        raw = (request.headers.get(hdr) or "").strip()
        if raw:
            return False

    client = request.client
    if client is None or not client.host:
        return False
    return client.host.strip().lower() in _LOOPBACK_HOSTS


def _serialize_selection(entry: SelectionEntry) -> dict:
    thumb_url: Optional[str] = None
    if entry.thumbnail_path and Path(entry.thumbnail_path).is_file():
        if entry.storage_mode == "uploaded":
            thumb_url = f"/cache/{entry.video_id}/cover_source.jpg"
        else:
            thumb_url = f"/api/ingest/local/staging-thumb/{entry.token}"

    return {
        "selection_token": entry.token,
        "video_id": entry.video_id,
        "filename": entry.filename,
        "storage_mode": entry.storage_mode,
        "size_bytes": entry.size_bytes,
        "media_metadata": entry.media_metadata.model_dump(),
        "preview_url": thumb_url,
    }


def _append_chunk_sync(part_path: Path, data: bytes) -> None:
    with open(part_path, "ab") as fh:
        fh.write(data)


def _truncate_sync(part_path: Path, size: int) -> None:
    try:
        if part_path.is_file():
            with open(part_path, "r+b") as fh:
                fh.truncate(size)
    except OSError as exc:
        logger.debug("Truncate rollback skipped for %s: %s", part_path.name, exc)


@router.get("/capabilities", response_model=LocalCapabilitiesResponse)
async def get_capabilities() -> LocalCapabilitiesResponse:
    """Expose OS-aware local ingest & hardware capability flags for frontend UI gating."""
    cfg = get_settings()
    caps = cfg.check_capabilities(force_refresh=False)
    hp = caps.get("hardware_profile") or {}
    return LocalCapabilitiesResponse(
        local_picker_available=cfg.local_picker_available,
        worker_mode=cfg.resolved_worker_mode,
        max_upload_mb=MAX_UPLOAD_BYTES // (1024 * 1024),
        supported_extensions=list(SUPPORTED_LOCAL_EXTENSIONS),
        os_name=str(caps.get("os_name") or "windows"),
        picker_label=str(caps.get("picker_label") or "Choose from File Explorer (Instant — No Copy)"),
        primary_encoder=str(caps.get("encoder") or "libx264"),
        verified_encoders=list(caps.get("verified_encoders") or ["libx264"]),
        performance_mode=cfg.performance_mode,  # type: ignore[arg-type]
        performance_tier=str(hp.get("tier") or "tier_c"),
        hardware_profile=hp,
    )


@router.post("/ingest/local/pick")
async def pick_local_video_endpoint(request: Request) -> dict:
    """
    Open the native Windows File Explorer or macOS Finder dialog (Zero-Copy Reference Mode).
    STRICTLY loopback-only, single-instance guarded, and disabled in Cloud/Docker mode.
    """
    global _PICKER_BUSY
    cfg = get_settings()
    if cfg.resolved_worker_mode == "cloud":
        raise HTTPException(
            status_code=403,
            detail="Native file picker is disabled in Cloud/Docker mode. Use Drag & Drop chunked upload instead.",
        )
    if not _is_strict_loopback_request(request):
        logger.warning("Blocked non-loopback request to /api/ingest/local/pick from %s", request.client)
        raise HTTPException(
            status_code=403,
            detail="Native file picker is restricted strictly to local loopback requests (127.0.0.1).",
        )
    if not cfg.local_picker_available:
        raise HTTPException(
            status_code=403,
            detail="Native file picker is only available on a local Windows or macOS desktop backend.",
        )
    if _PICKER_BUSY:
        raise HTTPException(
            status_code=409,
            detail="A file picker dialog is already open. Complete or cancel it first.",
        )

    _PICKER_BUSY = True
    try:
        entry = await pick_local_video_native()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("Native file picker failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not open system file picker.")
    finally:
        _PICKER_BUSY = False

    if entry is None:
        return {"success": True, "cancelled": True}

    return {"success": True, "cancelled": False, **_serialize_selection(entry)}


@router.post("/ingest/local/upload/init")
async def upload_init_endpoint(req: LocalUploadInitRequest) -> dict:
    """Initialize a confined chunked upload session with free-space pre-flight guard."""
    cfg = get_settings()
    require_free_disk_space(cfg.cache_dir, req.file_size_bytes + 64 * 1024 * 1024, "video upload")

    try:
        sess = await asyncio.to_thread(create_upload_session, req.filename, req.file_size_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "success": True,
        "upload_id": sess.upload_id,
        "video_id": sess.video_id,
        "filename": sess.original_filename,
        "expected_size_bytes": sess.expected_size,
        "chunk_size_bytes": 8 * 1024 * 1024,
    }


@router.put("/ingest/local/upload/{upload_id}/chunk")
async def upload_chunk_endpoint(
    upload_id: str,
    request: Request,
    offset: Optional[int] = Query(default=None, ge=0),
) -> dict:
    """
    Stream a raw binary chunk directly to disk under a per-session lock.
    Rolls back partial bytes on error/413/disconnect so retries remain clean.
    """
    try:
        clean_id = validate_safe_id(upload_id, "upload_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    lock = _get_upload_lock(clean_id)
    async with lock:
        sess = get_upload_session(clean_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Upload session not found or expired.")

        current_size = sess.part_path.stat().st_size if sess.part_path.is_file() else 0
        if offset is not None and offset != current_size:
            raise HTTPException(
                status_code=409,
                detail=f"Chunk offset mismatch: expected {current_size}, got {offset}.",
            )

        bytes_written = 0
        try:
            async for piece in request.stream():
                if not piece:
                    continue
                if current_size + bytes_written + len(piece) > sess.expected_size:
                    raise HTTPException(
                        status_code=413,
                        detail="Uploaded data exceeds declared file_size_bytes.",
                    )
                await asyncio.to_thread(_append_chunk_sync, sess.part_path, piece)
                bytes_written += len(piece)
        except HTTPException:
            await asyncio.to_thread(_truncate_sync, sess.part_path, current_size)
            raise
        except OSError as exc:
            await asyncio.to_thread(_truncate_sync, sess.part_path, current_size)
            logger.exception("Chunk write error for %s: %s", clean_id, exc)
            raise HTTPException(status_code=500, detail="Failed to write upload chunk to disk.")
        except BaseException:
            await asyncio.to_thread(_truncate_sync, sess.part_path, current_size)
            raise

        sess.received_bytes = current_size + bytes_written
        touch_upload_session(clean_id)
        return {
            "success": True,
            "upload_id": clean_id,
            "received_bytes": sess.received_bytes,
            "expected_size_bytes": sess.expected_size,
        }


@router.post("/ingest/local/upload/{upload_id}/complete")
async def upload_complete_endpoint(upload_id: str) -> dict:
    """Assemble uploaded video atomically off the event loop and probe via FFprobe."""
    try:
        clean_id = validate_safe_id(upload_id, "upload_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    lock = _get_upload_lock(clean_id)
    async with lock:
        try:
            entry = await asyncio.to_thread(finalize_upload_session, clean_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Upload session not found or expired.")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            logger.exception("Failed to finalize upload %s: %s", clean_id, exc)
            raise HTTPException(status_code=500, detail="Could not finalize uploaded video.")
        finally:
            _UPLOAD_LOCKS.pop(clean_id, None)

    return {"success": True, **_serialize_selection(entry)}


@router.delete("/ingest/local/upload/{upload_id}")
async def upload_cancel_endpoint(upload_id: str) -> dict:
    """Cancel an in-progress upload and delete all partial temporary chunks."""
    try:
        clean_id = validate_safe_id(upload_id, "upload_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    lock = _get_upload_lock(clean_id)
    async with lock:
        removed = await asyncio.to_thread(cancel_upload_session, clean_id)
        _UPLOAD_LOCKS.pop(clean_id, None)
    if not removed:
        raise HTTPException(status_code=404, detail="Upload session not found or already closed.")
    return {"success": True, "cancelled": True, "upload_id": clean_id}


@router.get("/ingest/local/staging-thumb/{token}")
async def get_staging_thumbnail(token: str) -> FileResponse:
    """Serve a staged preview thumbnail strictly from inside cache/_local_staging/."""
    if not _SAFE_TOKEN_RE.match(token or ""):
        raise HTTPException(status_code=400, detail="Invalid preview token.")
    entry = get_selection(token)
    if entry is None or not entry.thumbnail_path:
        raise HTTPException(status_code=404, detail="Preview thumbnail not found or expired.")

    cfg = get_settings()
    staging_root = (Path(cfg.cache_dir).resolve() / "_local_staging").resolve()
    thumb = Path(entry.thumbnail_path).resolve()
    if not thumb.is_file() or not thumb.is_relative_to(staging_root):
        raise HTTPException(status_code=404, detail="Preview thumbnail unavailable.")
    return FileResponse(str(thumb), media_type="image/jpeg")


@router.get("/ingest/local/stream/{video_id}")
async def stream_local_video(video_id: str) -> FileResponse:
    """
    Range-capable stream for a registered local project video.
    In cloud mode, strictly confines streaming to uploaded workspace files.
    """
    try:
        clean_id = validate_safe_id(video_id, "video_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    cached = await cache_get_video(clean_id)
    if not cached or cached.get("source_type") != "local_file":
        raise HTTPException(status_code=404, detail="Local video project not found.")

    cfg = get_settings()
    if cfg.resolved_worker_mode == "cloud" and cached.get("local_storage_mode") != "uploaded":
        raise HTTPException(status_code=403, detail="Reference file streaming is disabled in Cloud mode.")

    raw_path = (cached.get("local_file_path") or "").strip()
    if not raw_path:
        raise HTTPException(status_code=404, detail="Local source path missing.")
    target = Path(raw_path).resolve()
    if target.suffix.lower() not in SUPPORTED_LOCAL_EXT_SET:
        raise HTTPException(status_code=403, detail="Unsupported media extension.")
    if cached.get("local_storage_mode") == "uploaded":
        cache_root = Path(cfg.cache_dir).resolve()
        if not target.is_relative_to(cache_root):
            raise HTTPException(status_code=403, detail="Uploaded media path escaped workspace cache.")

    if not target.is_file() or not os.access(str(target), os.R_OK):
        raise HTTPException(
            status_code=404,
            detail="Source video file not found at original path. Please restore or re-import.",
        )

    return FileResponse(str(target), media_type=guess_video_mime_type(str(target)))


@router.post("/ingest/local/analyze")
async def analyze_local_video_endpoint(req: LocalAnalyzeRequest) -> dict:
    """
    Execute Pass 1 & Pass 2 analysis on a previously allowlisted local video (`selection_token`).
    """
    entry = get_selection(req.selection_token)
    if entry is None:
        raise HTTPException(
            status_code=404,
            detail="Selected video token is invalid or expired. Please choose or upload the video again.",
        )
    if entry.token in _ACTIVE_LOCAL_TOKENS:
        raise HTTPException(
            status_code=409,
            detail="Analysis is already running for this selected video.",
        )

    require_free_disk_space(get_settings().cache_dir, _MIN_ANALYSIS_FREE_BYTES, "local video analysis")

    from app.services.pipeline import run_local_analysis_pipeline

    _ACTIVE_LOCAL_TOKENS.add(entry.token)
    try:
        result = await run_local_analysis_pipeline(
            selection=entry,
            audio_track_mode=req.audio_track_mode,
            content_preset=req.content_preset,
            user_context_hint=req.user_context_hint,
            settings=req.settings,
            telemetry_cb=broadcast_telemetry,
        )
        return {"success": True, **result}
    except Exception as exc:
        mapped = classify_exception(exc, context="Local video analysis")
        if mapped.status_code >= 500:
            logger.exception("Local video analysis failed for %s: %s", entry.video_id, exc)
        else:
            logger.warning("Local video analysis rejected for %s (%s): %s", entry.video_id, mapped.error_code, exc)
        raise mapped
    finally:
        _ACTIVE_LOCAL_TOKENS.discard(entry.token)
