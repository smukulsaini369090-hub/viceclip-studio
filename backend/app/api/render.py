"""
VICECLIP STUDIO — Render API
==============================
Endpoints for triggering hardware-accelerated 1080x1920 Short renders
with custom crop overrides, trim adjustments, and dual-hook variants.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.telemetry import broadcast_telemetry
from app.config import get_settings
from app.core.errors import classify_exception
from app.core.proc_utils import require_free_disk_space
from app.core.yt_extractor import YouTubeAuthRequiredError
from app.db.database import build_clip_media_urls
from app.db.models import CropOverride, RenderSettings, SAFE_ID_RE, TrimAdjustment, validate_safe_id
from app.services.pipeline import run_render_pipeline

logger = logging.getLogger("viceclip.api.render")

router = APIRouter(prefix="/api/render", tags=["Render"])

_SAFE_FILENAME_RE = re.compile(r"^(?!.*\.\.)[A-Za-z0-9_.-]+\.(?:mp4|png|jpg)$", re.IGNORECASE)
_ACTIVE_RENDERS: set[tuple[str, str]] = set()
_MIN_RENDER_FREE_BYTES = 300 * 1024 * 1024


class RenderClipRequest(BaseModel):
    """Payload to trigger export for a single candidate clip."""
    video_id: str = Field(description="YouTube Video ID")
    clip_id: str = Field(description="Candidate Clip ID")
    settings: Optional[RenderSettings] = None
    trim: Optional[TrimAdjustment] = None
    custom_crop: Optional[CropOverride] = None


class RenderMultipleRequest(BaseModel):
    """Payload to render multiple candidate clips sequentially."""
    video_id: str
    clip_ids: list[str] = Field(min_length=1, max_length=20)
    settings: Optional[RenderSettings] = None


@router.post("/clip")
async def render_clip_endpoint(req: RenderClipRequest) -> dict:
    """
    Renders a studio-grade 1080x1920 YouTube Short:
      - Uses h264_nvenc GPU encoding (or libx264 CPU fallback).
      - Applies 9:16 layout (Facecam/Gameplay split or action crop).
      - Renders animated ASS subtitles in selected theme.
      - Exports Variant A & Variant B for dual-hook testing.
      - Extracts high-contrast Shorts cover PNG frame.
    """
    try:
        video_id = validate_safe_id(req.video_id, "video_id")
        clip_id = validate_safe_id(req.clip_id, "clip_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if req.trim and req.trim.clip_id != clip_id:
        raise HTTPException(status_code=400, detail="trim.clip_id must match clip_id")
    if req.custom_crop and req.custom_crop.clip_id != clip_id:
        raise HTTPException(status_code=400, detail="custom_crop.clip_id must match clip_id")

    cfg = get_settings()
    require_free_disk_space(cfg.output_dir, _MIN_RENDER_FREE_BYTES, "clip render")

    render_key = (video_id, clip_id)
    if render_key in _ACTIVE_RENDERS:
        raise HTTPException(
            status_code=409,
            detail=f"Clip {clip_id} is already rendering. Please wait for it to finish.",
        )

    _ACTIVE_RENDERS.add(render_key)
    try:
        result = await run_render_pipeline(
            video_id=video_id,
            clip_id=clip_id,
            settings=req.settings,
            custom_crop=req.custom_crop,
            trim=req.trim,
            telemetry_cb=broadcast_telemetry,
        )
        return {"success": True, **result}
    except YouTubeAuthRequiredError as exc:
        logger.warning("YouTube authentication required during render of %s (%s): %s", clip_id, video_id, exc)
        raise HTTPException(status_code=401, detail=str(exc))
    except FileNotFoundError as exc:
        mapped = classify_exception(exc, context="Render")
        raise mapped
    except ValueError as exc:
        status_code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=status_code, detail=str(exc))
    except Exception as exc:
        mapped = classify_exception(exc, context="Render pipeline")
        if mapped.status_code >= 500:
            logger.exception("Render failed for clip %s (%s): %s", clip_id, video_id, exc)
        else:
            logger.warning("Render rejected for %s (%s): %s", clip_id, video_id, exc)
        raise mapped
    finally:
        _ACTIVE_RENDERS.discard(render_key)


@router.post("/batch")
async def render_multiple_endpoint(req: RenderMultipleRequest) -> dict:
    """Renders multiple deduplicated candidate clips for a video sequentially."""
    try:
        video_id = validate_safe_id(req.video_id, "video_id")
        clean_clip_ids = list(dict.fromkeys(validate_safe_id(cid, "clip_id") for cid in req.clip_ids))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    require_free_disk_space(get_settings().output_dir, _MIN_RENDER_FREE_BYTES, "batch clip render")

    results: list[dict] = []
    errors: list[dict] = []

    for cid in clean_clip_ids:
        render_key = (video_id, cid)
        if render_key in _ACTIVE_RENDERS:
            errors.append({"clip_id": cid, "error": "Clip is already rendering."})
            continue
        _ACTIVE_RENDERS.add(render_key)
        try:
            res = await run_render_pipeline(
                video_id=video_id,
                clip_id=cid,
                settings=req.settings,
                telemetry_cb=broadcast_telemetry,
            )
            results.append(res)
        except YouTubeAuthRequiredError as exc:
            errors.append({"clip_id": cid, "error": str(exc), "error_code": "YOUTUBE_AUTH_REQUIRED"})
        except ValueError as exc:
            errors.append({"clip_id": cid, "error": str(exc)})
        except Exception as exc:
            mapped = classify_exception(exc, context="Batch render")
            logger.error("Failed to render clip %s: %s", cid, exc)
            errors.append({"clip_id": cid, "error": mapped.message, "error_code": mapped.error_code})
        finally:
            _ACTIVE_RENDERS.discard(render_key)

    return {
        "success": len(errors) == 0,
        "rendered_count": len(results),
        "results": results,
        "errors": errors,
    }


@router.api_route("/download/{video_id}/{filename}", methods=["GET", "HEAD"])
async def download_rendered_media(
    video_id: str,
    filename: str,
    inline: bool = Query(False, description="Serve inline for browser video/image preview instead of attachment download"),
) -> FileResponse:
    """
    Streams or triggers a direct browser download for a rendered Short MP4 or cover PNG.
    Enforces strict single-segment path confinement under ``output/clips/<video_id>/``.
    """
    if not SAFE_ID_RE.match(video_id) or not _SAFE_FILENAME_RE.match(filename):
        raise HTTPException(status_code=400, detail="Invalid media identifier")

    cfg = get_settings()
    clips_root = (Path(cfg.output_dir).resolve() / "clips" / video_id).resolve()
    target = (clips_root / filename).resolve()

    if not target.is_relative_to(clips_root):
        raise HTTPException(status_code=400, detail="Invalid media path")
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"Rendered file not found: {filename}")

    ext = target.suffix.lower()
    if ext == ".mp4":
        media_type = "video/mp4"
    elif ext == ".png":
        media_type = "image/png"
    else:
        media_type = "image/jpeg"

    return FileResponse(
        path=str(target),
        media_type=media_type,
        filename=target.name,
        content_disposition_type="inline" if inline else "attachment",
    )


def _scan_rendered_outputs_sync(clips_base: Path, video_id: Optional[str]) -> list[dict]:
    target_dirs = (
        [(clips_base / video_id).resolve()]
        if video_id
        else [d.resolve() for d in clips_base.iterdir() if d.is_dir() and SAFE_ID_RE.match(d.name)]
    )

    items: list[dict] = []
    for vid_dir in target_dirs:
        if not vid_dir.is_dir() or not vid_dir.is_relative_to(clips_base):
            continue
        vid = vid_dir.name
        for file_a in vid_dir.glob("*_variant_A.mp4"):
            resolved_a = file_a.resolve()
            if not resolved_a.is_relative_to(vid_dir) or not resolved_a.is_file():
                continue
            clip_id = file_a.name[: -len("_variant_A.mp4")]
            file_b = vid_dir / f"{clip_id}_variant_B.mp4"
            file_cover = vid_dir / f"{clip_id}_cover.png"
            stat_a = resolved_a.stat()
            urls = build_clip_media_urls(
                vid,
                str(resolved_a),
                str(file_b) if file_b.is_file() else "",
                str(file_cover) if file_cover.is_file() else "",
            )
            items.append(
                {
                    "video_id": vid,
                    "clip_id": clip_id,
                    "size_mb": round(stat_a.st_size / (1024 * 1024), 2),
                    "has_variant_b": file_b.is_file(),
                    "modified_at": datetime.fromtimestamp(stat_a.st_mtime, tz=timezone.utc).isoformat(),
                    **urls,
                }
            )
    items.sort(key=lambda x: x["modified_at"], reverse=True)
    return items


@router.get("/outputs")
async def list_rendered_outputs(
    video_id: Optional[str] = Query(None, description="Optional YouTube video ID filter"),
) -> dict:
    """Lists rendered 1080x1920 Short MP4 outputs with browser preview and download URLs."""
    cfg = get_settings()
    clips_base = (Path(cfg.output_dir).resolve() / "clips").resolve()
    if not clips_base.is_dir():
        return {"success": True, "count": 0, "outputs": []}

    if video_id is not None and not SAFE_ID_RE.match(video_id):
        raise HTTPException(status_code=400, detail="Invalid video_id")

    items = await asyncio.to_thread(_scan_rendered_outputs_sync, clips_base, video_id)
    return {"success": True, "count": len(items), "outputs": items}
