"""
VICECLIP STUDIO — Render API
==============================
Endpoints for triggering hardware-accelerated 1080x1920 Short renders
with custom crop overrides, trim adjustments, and dual-hook variants.
"""

from __future__ import annotations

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
from app.db.database import build_clip_media_urls
from app.db.models import CropOverride, RenderSettings, SAFE_ID_RE, TrimAdjustment, validate_safe_id
from app.services.pipeline import run_render_pipeline

logger = logging.getLogger("viceclip.api.render")

router = APIRouter(prefix="/api/render", tags=["Render"])

_SAFE_ID_RE = SAFE_ID_RE
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(?:mp4|png|jpg)$", re.IGNORECASE)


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
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logger.exception("Render failed for clip %s (%s): %s", clip_id, video_id, exc)
        raise HTTPException(status_code=500, detail="Render pipeline failed internally. Check server logs or clip parameters.")


@router.post("/batch")
async def render_multiple_endpoint(req: RenderMultipleRequest) -> dict:
    """Renders multiple candidate clips for a video sequentially."""
    try:
        video_id = validate_safe_id(req.video_id, "video_id")
        clean_clip_ids = [validate_safe_id(cid, "clip_id") for cid in req.clip_ids]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    results: list[dict] = []
    errors: list[dict] = []

    for cid in clean_clip_ids:
        try:
            res = await run_render_pipeline(
                video_id=video_id,
                clip_id=cid,
                settings=req.settings,
                telemetry_cb=broadcast_telemetry,
            )
            results.append(res)
        except ValueError as exc:
            errors.append({"clip_id": cid, "error": str(exc)})
        except Exception as exc:
            logger.error("Failed to render clip %s: %s", cid, exc)
            errors.append({"clip_id": cid, "error": "Render failed internally."})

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
    if not _SAFE_ID_RE.match(video_id) or not _SAFE_FILENAME_RE.match(filename):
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


@router.get("/outputs")
async def list_rendered_outputs(
    video_id: Optional[str] = Query(None, description="Optional YouTube video ID filter"),
) -> dict:
    """Lists rendered 1080x1920 Short MP4 outputs with browser preview and download URLs."""
    cfg = get_settings()
    clips_base = (Path(cfg.output_dir).resolve() / "clips").resolve()
    if not clips_base.is_dir():
        return {"success": True, "count": 0, "outputs": []}

    if video_id is not None and not _SAFE_ID_RE.match(video_id):
        raise HTTPException(status_code=400, detail="Invalid video_id")

    target_dirs = (
        [clips_base / video_id]
        if video_id
        else [d for d in clips_base.iterdir() if d.is_dir() and _SAFE_ID_RE.match(d.name)]
    )

    items: list[dict] = []
    for vid_dir in target_dirs:
        if not vid_dir.is_dir():
            continue
        vid = vid_dir.name
        for file_a in vid_dir.glob("*_variant_A.mp4"):
            clip_id = file_a.name[: -len("_variant_A.mp4")]
            file_b = vid_dir / f"{clip_id}_variant_B.mp4"
            file_cover = vid_dir / f"{clip_id}_cover.png"
            stat_a = file_a.stat()
            urls = build_clip_media_urls(
                vid,
                str(file_a),
                str(file_b) if file_b.is_file() else "",
                str(file_cover) if file_cover.is_file() else "",
            )
            items.append({
                "video_id": vid,
                "clip_id": clip_id,
                "size_mb": round(stat_a.st_size / (1024 * 1024), 2),
                "has_variant_b": file_b.is_file(),
                "modified_at": datetime.fromtimestamp(stat_a.st_mtime, tz=timezone.utc).isoformat(),
                **urls,
            })

    items.sort(key=lambda x: x["modified_at"], reverse=True)
    return {"success": True, "count": len(items), "outputs": items}
