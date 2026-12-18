"""
VICECLIP STUDIO — Analysis & Smart Cache API
==============================================
Endpoints for video intelligence analysis, Gemini manual JSON parsing,
and SQLite Smart Cache management.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import ValidationError

from app.api.telemetry import broadcast_telemetry
from app.config import get_settings
from app.core.errors import classify_exception
from app.core.gemini_brain import parse_manual_response
from app.core.proc_utils import redact_secrets, require_free_disk_space
from app.core.yt_extractor import YouTubeAuthRequiredError, normalize_video_id
from app.db.database import (
    cache_delete_video,
    cache_get_video,
    cache_list_videos,
    clips_get_by_video,
    clips_save_candidates,
)
from app.db.models import AnalyzeRequest, ManualGeminiInput, validate_safe_id
from app.services.pipeline import run_analysis_pipeline

logger = logging.getLogger("viceclip.api.analysis")

router = APIRouter(prefix="/api", tags=["Analysis & Cache"])
_ACTIVE_ANALYSES: set[str] = set()
_MIN_ANALYSIS_FREE_BYTES = 250 * 1024 * 1024


@router.post("/analyze")
async def analyze_video_endpoint(req: AnalyzeRequest) -> dict:
    """
    Analyzes a YouTube video via Pass 1 & Pass 2 with disk pre-flight,
    duplicate-job conflict protection, and structured error mapping.
    """
    cfg = get_settings()
    require_free_disk_space(cfg.cache_dir, _MIN_ANALYSIS_FREE_BYTES, "video analysis")

    lock_id: str | None = None
    try:
        lock_id = normalize_video_id(req.url)
    except ValueError:
        lock_id = None

    if lock_id and lock_id in _ACTIVE_ANALYSES:
        raise HTTPException(
            status_code=409,
            detail="Analysis is already running for this video. Wait for it to finish.",
        )

    if lock_id:
        _ACTIVE_ANALYSES.add(lock_id)
    try:
        result = await run_analysis_pipeline(
            url=req.url,
            settings=req.settings,
            telemetry_cb=broadcast_telemetry,
        )
        return {"success": True, **result}
    except YouTubeAuthRequiredError as exc:
        logger.warning("YouTube authentication/verification required for %s: %s", redact_secrets(req.url), exc)
        raise HTTPException(status_code=401, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        mapped = classify_exception(exc, context="Video analysis")
        if mapped.status_code >= 500:
            logger.exception("Analysis pipeline failed for %s: %s", redact_secrets(req.url), exc)
        else:
            logger.warning("Analysis pipeline rejected %s (%s): %s", redact_secrets(req.url), mapped.error_code, exc)
        raise mapped
    finally:
        if lock_id:
            _ACTIVE_ANALYSES.discard(lock_id)


@router.post("/manual-gemini/parse")
async def parse_manual_gemini_endpoint(
    video_id: str = Query(..., description="Target YouTube Video ID"),
    payload: ManualGeminiInput = ...,
) -> dict:
    """
    Parses and validates raw JSON response pasted from `gemini.google.com`:
      - Automatically strips markdown fences, conversational prose, and trailing commas.
      - Validates against Pydantic ViralBrainResponse schema.
      - Saves candidate clips into SQLite Smart Cache.
    """
    try:
        clean_video_id = validate_safe_id(video_id, "video_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    cached = await cache_get_video(clean_video_id)
    if not cached:
        raise HTTPException(status_code=404, detail=f"Video {clean_video_id} not found in cache")

    try:
        parsed_response = parse_manual_response(payload.json_text)
        clips_dicts = [c.model_dump() for c in parsed_response.clips]
    except (ValueError, ValidationError) as exc:
        logger.warning("Invalid manual Gemini JSON for %s: %s", clean_video_id, exc)
        raise HTTPException(
            status_code=400,
            detail="Invalid Gemini JSON format. Ensure the full JSON object matching the prompt schema is pasted.",
        )

    await clips_save_candidates(clean_video_id, clips_dicts)
    saved_clips = await clips_get_by_video(clean_video_id)

    logger.info("Successfully parsed and saved %d clips for %s from Gemini Web JSON", len(saved_clips), clean_video_id)
    return {
        "success": True,
        "video_id": clean_video_id,
        "clips": saved_clips,
        "analysis_summary": parsed_response.analysis_summary,
        "video_type": parsed_response.video_type,
    }


@router.get("/cache")
async def list_cache_endpoint(limit: int = Query(50, ge=1, le=100)) -> dict:
    """Returns list of previously analyzed videos from SQLite Smart Cache."""
    videos = await cache_list_videos(limit=limit)
    return {"success": True, "count": len(videos), "videos": videos}


@router.get("/cache/{video_id}")
async def get_cached_video_endpoint(video_id: str) -> dict:
    """Retrieves full cached intelligence and candidate clips for a single video."""
    try:
        clean_video_id = validate_safe_id(video_id, "video_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    video = dict(await cache_get_video(clean_video_id) or {})
    if not video:
        raise HTTPException(status_code=404, detail=f"Video {clean_video_id} not found in cache")

    raw_clips = await clips_get_by_video(clean_video_id)

    # Hydrate truthfully against actual disk existence so removed/cleaned media
    # never triggers dead 404 video players, audio fetches, or broken cover icons.
    if video.get("source_type") != "local_file":
        for media_key in ("download_path", "audio_path"):
            p = video.get(media_key)
            if p and not Path(p).is_file():
                video[media_key] = ""

    clips: list[dict] = []
    for raw_clip in raw_clips:
        c = dict(raw_clip)
        path_a = c.get("output_path_a") or ""
        path_b = c.get("output_path_b") or ""
        cover_p = c.get("cover_path") or ""
        missing_a = bool(path_a) and not Path(path_a).is_file()
        missing_b = bool(path_b) and not Path(path_b).is_file()
        missing_cover = bool(cover_p) and not Path(cover_p).is_file()
        if missing_a:
            c["output_path_a"] = ""
            c["variant_a_url"] = None
            c["variant_a_download_url"] = None
            if c.get("status") == "completed":
                c["status"] = "pending"
                c["media_missing"] = True
        if missing_b:
            c["output_path_b"] = ""
            c["variant_b_url"] = None
            c["variant_b_download_url"] = None
        if missing_cover:
            c["cover_path"] = ""
            c["cover_image_url"] = None
        clips.append(c)

    if get_settings().resolved_worker_mode == "cloud":
        for path_key in ("download_path", "audio_path", "local_file_path"):
            if path_key in video and video[path_key]:
                video[path_key] = ""
    return {
        "success": True,
        "video": video,
        "clips": clips,
    }


@router.delete("/cache/{video_id}")
async def delete_cached_video_endpoint(video_id: str) -> dict:
    """Deletes a video and all its candidate clips from the SQLite Smart Cache."""
    try:
        clean_video_id = validate_safe_id(video_id, "video_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    deleted = await cache_delete_video(clean_video_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Video {clean_video_id} not found in cache")
    return {"success": True, "message": f"Video {clean_video_id} removed from cache"}
