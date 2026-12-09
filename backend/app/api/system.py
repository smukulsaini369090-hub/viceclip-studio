"""
VICECLIP STUDIO — System, Settings & Explorer API
===================================================
Hardware status, Gemini connection testing, settings management,
Upload Kit retrieval, and Windows Explorer folder opener.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.core.gemini_brain import test_gemini_connection
from app.core.vram_manager import get_vram_usage_mb
from app.db.database import build_clip_media_urls, get_db
from app.db.models import (
    GeminiTestResult,
    SettingsResponse,
    SystemStatus,
    UploadKit,
)

logger = logging.getLogger("viceclip.api.system")

router = APIRouter(prefix="/api", tags=["System & Settings"])


ALLOWED_COOKIE_BROWSERS = {"", "chrome", "brave", "edge", "firefox", "opera", "vivaldi"}


class UpdateSettingsRequest(BaseModel):
    """Payload to update application settings."""
    gemini_api_key: Optional[str] = None
    gemini_fast_model: Optional[str] = None
    gemini_deep_model: Optional[str] = None
    whisper_model_size: Optional[str] = None
    nvenc_preset: Optional[str] = None
    target_fps: Optional[int] = None
    caption_theme: Optional[str] = None
    youtube_cookies_text: Optional[str] = None
    ytdlp_cookies_browser: Optional[str] = None
    clear_youtube_cookies: bool = False


class OpenFolderRequest(BaseModel):
    """Payload to launch Windows Explorer."""
    clip_id: Optional[str] = None
    video_id: Optional[str] = None


@router.get("/status", response_model=SystemStatus)
async def get_system_status() -> SystemStatus:
    """Returns live hardware capabilities, encoder status, and VRAM capacity."""
    cfg = get_settings()
    caps = cfg.check_capabilities(force_refresh=False)
    used_mb, total_mb = get_vram_usage_mb()

    return SystemStatus(
        ffmpeg_available=caps["ffmpeg"],
        nvenc_available=caps["nvenc"],
        cuda_available=caps["cuda"],
        cuda_device=caps["cuda_device"],
        vram_total_mb=total_mb,
        encoder=caps["encoder"],
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        workspace_dir=cfg.workspace_dir,
        worker_mode=cfg.resolved_worker_mode,
        auth_required=bool((cfg.worker_access_token or "").strip()),
    )


@router.get("/settings", response_model=SettingsResponse)
async def get_settings_endpoint() -> SettingsResponse:
    """Returns safe current configuration options without exposing secret tokens or cookie contents."""
    cfg = get_settings()
    return SettingsResponse(
        gemini_api_key_set=bool(cfg.gemini_api_key),
        gemini_fast_model=cfg.gemini_fast_model,
        gemini_deep_model=cfg.gemini_deep_model,
        whisper_model_size=cfg.whisper_model_size,
        nvenc_preset=cfg.nvenc_preset,
        target_fps=cfg.target_fps,
        caption_theme="vice_city_neon",
        output_dir=cfg.output_dir,
        youtube_cookies_set=bool(cfg.resolved_youtube_cookies_file),
        youtube_cookies_browser=cfg.ytdlp_cookies_browser or "",
    )


def _validate_netscape_cookies_text(raw_text: str) -> str:
    """Verify user-pasted cookies text looks like Netscape cookies.txt (non-empty tabbed entries)."""
    lines = [ln.rstrip("\r") for ln in raw_text.splitlines()]
    cookie_rows = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#") and "\t" in ln]
    if not cookie_rows:
        raise HTTPException(
            status_code=422,
            detail="Invalid Netscape cookies.txt format: expected tab-separated cookie rows (export using 'Get cookies.txt LOCALLY').",
        )
    # Normalize with canonical Netscape header if omitted
    body = "\n".join(ln for ln in lines if ln.strip())
    if not body.lstrip().startswith("# Netscape HTTP Cookie File"):
        body = "# Netscape HTTP Cookie File\n" + body
    return body + "\n"


@router.post("/settings")
async def update_settings_endpoint(req: UpdateSettingsRequest) -> dict:
    """Updates runtime configuration settings cleanly."""
    cfg = get_settings()
    if req.gemini_api_key is not None:
        cfg.gemini_api_key = req.gemini_api_key.strip()
    if req.gemini_fast_model:
        cfg.gemini_fast_model = req.gemini_fast_model.strip()
    if req.gemini_deep_model:
        cfg.gemini_deep_model = req.gemini_deep_model.strip()
    if req.whisper_model_size:
        cfg.whisper_model_size = req.whisper_model_size.strip()
    if req.nvenc_preset:
        cfg.nvenc_preset = req.nvenc_preset.strip()
    if req.target_fps:
        cfg.target_fps = req.target_fps

    if req.clear_youtube_cookies:
        cfg.ytdlp_cookies_file = ""
        cfg.ytdlp_cookies_browser = ""
        managed = cfg.managed_cookies_path
        if managed.is_file():
            managed.unlink()
        cfg.save_persisted_ytdlp_auth()

    if req.ytdlp_cookies_browser is not None:
        browser = req.ytdlp_cookies_browser.strip().lower()
        if browser not in ALLOWED_COOKIE_BROWSERS:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported browser '{browser}'. Choose one of: {sorted(b for b in ALLOWED_COOKIE_BROWSERS if b)}",
            )
        cfg.ytdlp_cookies_browser = browser
        cfg.save_persisted_ytdlp_auth()

    if req.youtube_cookies_text is not None and req.youtube_cookies_text.strip():
        clean_cookies = _validate_netscape_cookies_text(req.youtube_cookies_text)
        managed = cfg.managed_cookies_path
        managed.parent.mkdir(parents=True, exist_ok=True)
        managed.write_text(clean_cookies, encoding="utf-8")
        cfg.ytdlp_cookies_file = str(managed)

    return {"success": True, "message": "Settings updated successfully"}


@router.get("/gemini/test", response_model=GeminiTestResult)
async def test_gemini_endpoint() -> GeminiTestResult:
    """Validates the configured Gemini API key and enumerates available models."""
    return await test_gemini_connection()


@router.post("/open-output-folder")
async def open_output_folder_endpoint(req: OpenFolderRequest) -> dict:
    """
    Opens Windows Explorer / OS file browser locally, or returns hosted download hint in cloud mode.
    """
    cfg = get_settings()
    target_path = Path(cfg.output_dir).resolve()

    if req.video_id:
        clip_dir = target_path / "clips" / req.video_id
        if clip_dir.is_dir():
            target_path = clip_dir

    if cfg.resolved_worker_mode == "cloud":
        return {
            "success": True,
            "hosted": True,
            "path": str(target_path),
            "message": "Cloud worker active — use Download MP4 to save clips to your device.",
        }

    if req.clip_id and req.video_id:
        variant_a = target_path / f"{req.clip_id}_variant_A.mp4"
        if variant_a.is_file():
            if sys.platform == "win32":
                subprocess.Popen(["explorer.exe", f"/select,{str(variant_a)}"])
                return {"success": True, "hosted": False, "path": str(variant_a)}

    if sys.platform == "win32":
        subprocess.Popen(["explorer.exe", str(target_path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target_path)])
    else:
        logger.info("Linux local worker output path: %s", target_path)

    return {"success": True, "hosted": False, "path": str(target_path)}


@router.get("/upload-kit/{clip_id}")
async def get_upload_kit_endpoint(clip_id: str) -> dict:
    """Retrieves 1-Click Upload Kit metadata for a specific clip."""
    db = await get_db()
    cursor = await db.execute("SELECT * FROM clip_candidates WHERE clip_id = ?", (clip_id,))
    row = await cursor.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Clip {clip_id} not found")

    clip = dict(row)
    upload_kit_raw = clip.get("upload_kit_json", "{}")
    if isinstance(upload_kit_raw, str):
        try:
            kit_data = json.loads(upload_kit_raw) if upload_kit_raw.strip() else {}
        except json.JSONDecodeError:
            kit_data = {}
    elif isinstance(upload_kit_raw, dict):
        kit_data = upload_kit_raw
    else:
        kit_data = {}

    vid = str(clip.get("video_id", "") or "")
    out_a = str(clip.get("output_path_a", "") or "")
    out_b = str(clip.get("output_path_b", "") or "")
    cover = str(clip.get("cover_path", "") or "")

    return {
        "success": True,
        "clip_id": clip_id,
        "title_hook": clip.get("title_hook", ""),
        "upload_kit": kit_data,
        "cover_path": cover,
        "output_path_a": out_a,
        "output_path_b": out_b,
        **build_clip_media_urls(vid, out_a, out_b, cover),
    }


@router.patch("/upload-kit/{clip_id}")
async def update_upload_kit_endpoint(clip_id: str, kit: UploadKit) -> dict:
    """Updates custom titles, hashtags, or pinned comment for a clip."""
    db = await get_db()
    await db.execute(
        "UPDATE clip_candidates SET upload_kit_json = ? WHERE clip_id = ?",
        (json.dumps(kit.model_dump()), clip_id),
    )
    await db.commit()
    return {"success": True, "message": f"Upload Kit for {clip_id} updated"}
