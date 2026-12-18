"""
VICECLIP STUDIO — System, Settings & Explorer API
===================================================
Hardware status, Gemini connection testing, settings management,
Upload Kit retrieval, and Windows Explorer folder opener.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from app.config import get_settings
from app.core.gemini_brain import test_gemini_connection
from app.core.proc_utils import atomic_write_text, safe_unlink_retry
from app.core.vram_manager import get_vram_manager
from app.db.database import build_clip_media_urls, clip_get_upload_kit, clip_update_upload_kit
from app.db.models import (
    GeminiTestResult,
    SAFE_MODEL_RE,
    SettingsResponse,
    SystemStatus,
    UploadKit,
    validate_safe_id,
)

logger = logging.getLogger("viceclip.api.system")

router = APIRouter(prefix="/api", tags=["System & Settings"])


ALLOWED_COOKIE_BROWSERS = {"", "chrome", "brave", "edge", "firefox", "opera", "vivaldi"}
ALLOWED_WHISPER_MODELS = {"tiny", "tiny.en", "base", "base.en", "small", "small.en", "medium", "medium.en", "large-v2", "large-v3", "large-v3-turbo", "turbo"}
ALLOWED_NVENC_PRESETS = {"p1", "p2", "p3", "p4", "p5", "p6", "p7"}
ALLOWED_CAPTION_THEMES = {"vice_city_neon", "rockstar_bold", "clean_minimal"}
ALLOWED_PERFORMANCE_MODES = {"auto", "quality", "balanced", "eco"}
MAX_COOKIES_BYTES = 512_000


class UpdateSettingsRequest(BaseModel):
    """Payload to update application settings."""
    gemini_api_key: Optional[str] = Field(default=None, max_length=256, repr=False)
    gemini_fast_model: Optional[str] = Field(default=None, max_length=128)
    gemini_deep_model: Optional[str] = Field(default=None, max_length=128)
    whisper_model_size: Optional[str] = None
    nvenc_preset: Optional[str] = None
    target_fps: Optional[int] = Field(default=None, ge=24, le=120)
    caption_theme: Optional[str] = None
    performance_mode: Optional[str] = None
    youtube_cookies_text: Optional[str] = Field(default=None, max_length=MAX_COOKIES_BYTES, repr=False)
    ytdlp_cookies_browser: Optional[str] = Field(default=None, max_length=32)
    clear_youtube_cookies: bool = False

    @field_validator("gemini_fast_model", "gemini_deep_model")
    @classmethod
    def _validate_model_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if cleaned and not SAFE_MODEL_RE.match(cleaned):
            raise ValueError("Invalid Gemini model identifier")
        return cleaned

    @field_validator("whisper_model_size")
    @classmethod
    def _validate_whisper_size(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if cleaned and cleaned not in ALLOWED_WHISPER_MODELS:
            raise ValueError(f"Unsupported whisper_model_size '{cleaned}'")
        return cleaned

    @field_validator("nvenc_preset")
    @classmethod
    def _validate_nvenc_preset(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if cleaned and cleaned not in ALLOWED_NVENC_PRESETS:
            raise ValueError(f"Unsupported nvenc_preset '{cleaned}' (choose p1-p7)")
        return cleaned

    @field_validator("caption_theme")
    @classmethod
    def _validate_caption_theme(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if cleaned and cleaned not in ALLOWED_CAPTION_THEMES:
            raise ValueError("Unsupported caption_theme")
        return cleaned

    @field_validator("performance_mode")
    @classmethod
    def _validate_performance_mode(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if cleaned and cleaned not in ALLOWED_PERFORMANCE_MODES:
            raise ValueError("Unsupported performance_mode (choose auto, quality, balanced, or eco)")
        return cleaned


class OpenFolderRequest(BaseModel):
    """Payload to launch Windows Explorer."""
    clip_id: Optional[str] = None
    video_id: Optional[str] = None


@router.get("/status", response_model=SystemStatus)
async def get_system_status() -> SystemStatus:
    """Returns live hardware capabilities, verified encoder ladder, tier & VRAM capacity."""
    cfg = get_settings()
    caps = cfg.check_capabilities(force_refresh=False)
    vram = await get_vram_manager().get_vram_status_async()
    mode = cfg.resolved_worker_mode
    hp = dict(caps.get("hardware_profile") or {})
    canonical_vram_mb = int(vram["total_mb"])
    if hp.get("gpu_vendor") == "nvidia" and canonical_vram_mb > 0:
        hp["vram_total_mb"] = canonical_vram_mb

    return SystemStatus(
        ffmpeg_available=caps["ffmpeg"],
        nvenc_available=caps["nvenc"],
        cuda_available=caps["cuda"],
        cuda_device=caps["cuda_device"],
        vram_total_mb=canonical_vram_mb,
        encoder=caps["encoder"],
        verified_encoders=list(caps.get("verified_encoders") or [caps["encoder"]]),
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        workspace_dir="cloud-sandbox" if mode == "cloud" else cfg.workspace_dir,
        worker_mode=mode,
        auth_required=bool((cfg.worker_access_token or "").strip()),
        local_picker_available=cfg.local_picker_available,
        os_name=str(caps.get("os_name") or "windows"),
        picker_label=str(caps.get("picker_label") or "Choose from File Explorer (Instant — No Copy)"),
        performance_mode=cfg.performance_mode,  # type: ignore[arg-type]
        performance_tier=str(hp.get("tier") or "tier_c"),
        hardware_profile=hp,
    )


@router.get("/settings", response_model=SettingsResponse)
async def get_settings_endpoint() -> SettingsResponse:
    """Returns safe current configuration options without exposing secret tokens or cookie contents."""
    cfg = get_settings()
    mode = cfg.resolved_worker_mode
    return SettingsResponse(
        gemini_api_key_set=bool(cfg.gemini_api_key),
        gemini_fast_model=cfg.gemini_fast_model,
        gemini_deep_model=cfg.gemini_deep_model,
        whisper_model_size=cfg.whisper_model_size,
        nvenc_preset=cfg.nvenc_preset,
        target_fps=cfg.target_fps,
        caption_theme=cfg.default_caption_theme,
        performance_mode=cfg.performance_mode,  # type: ignore[arg-type]
        output_dir="output" if mode == "cloud" else cfg.output_dir,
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
    """Validates ALL fields first, then applies runtime settings atomically."""
    cfg = get_settings()

    # Validate before mutating live settings or touching disk
    next_browser: Optional[str] = None
    if req.ytdlp_cookies_browser is not None:
        browser = req.ytdlp_cookies_browser.strip().lower()
        if browser not in ALLOWED_COOKIE_BROWSERS:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported browser '{browser}'. Choose one of: {sorted(b for b in ALLOWED_COOKIE_BROWSERS if b)}",
            )
        next_browser = browser

    clean_cookies: Optional[str] = None
    if req.youtube_cookies_text is not None and req.youtube_cookies_text.strip():
        clean_cookies = _validate_netscape_cookies_text(req.youtube_cookies_text)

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
    if req.caption_theme:
        cfg.default_caption_theme = req.caption_theme.strip()
    if req.performance_mode:
        cfg.performance_mode = req.performance_mode.strip().lower()
        cfg.refresh_hardware_profile(force_probe=False)

    prefs_dirty = bool(req.caption_theme or req.performance_mode)
    if req.clear_youtube_cookies:
        cfg.ytdlp_cookies_file = ""
        cfg.ytdlp_cookies_browser = ""
        managed = cfg.managed_cookies_path
        await asyncio.to_thread(safe_unlink_retry, managed)
        prefs_dirty = True

    if next_browser is not None:
        cfg.ytdlp_cookies_browser = next_browser
        prefs_dirty = True

    if clean_cookies is not None:
        managed = cfg.managed_cookies_path
        await asyncio.to_thread(atomic_write_text, managed, clean_cookies, encoding="utf-8", posix_mode=0o600)
        cfg.ytdlp_cookies_file = str(managed)

    if prefs_dirty:
        await asyncio.to_thread(cfg.save_persisted_ytdlp_auth)

    return {"success": True, "message": "Settings updated successfully"}


@router.get("/gemini/test", response_model=GeminiTestResult)
async def test_gemini_endpoint() -> GeminiTestResult:
    """Validates the configured Gemini API key and enumerates available models."""
    return await test_gemini_connection()


def _is_loopback_request(request: Request) -> bool:
    for hdr in ("x-forwarded-for", "forwarded", "x-real-ip"):
        raw = (request.headers.get(hdr) or "").strip()
        if raw:
            return False
    client = request.client
    if client is None or not client.host:
        return False
    return client.host.strip().lower() in ("127.0.0.1", "::1", "localhost", "testclient")


@router.post("/open-output-folder")
async def open_output_folder_endpoint(req: OpenFolderRequest, request: Request) -> dict:
    """
    Opens Windows Explorer / OS file browser strictly for loopback local desktop requests.
    Enforces strict ID and path confinement under ``cfg.output_dir``.
    """
    cfg = get_settings()
    output_root = Path(cfg.output_dir).resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    target_path = output_root

    clean_video_id: Optional[str] = None
    clean_clip_id: Optional[str] = None
    if req.video_id:
        try:
            clean_video_id = validate_safe_id(req.video_id, "video_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if req.clip_id:
        try:
            clean_clip_id = validate_safe_id(req.clip_id, "clip_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    if clean_video_id:
        clip_dir = (output_root / "clips" / clean_video_id).resolve()
        if not clip_dir.is_relative_to(output_root):
            raise HTTPException(status_code=400, detail="Invalid video_id path")
        if clip_dir.is_dir():
            target_path = clip_dir

    if cfg.resolved_worker_mode == "cloud":
        return {
            "success": True,
            "hosted": True,
            "opened": False,
            "path": "output",
            "message": "Cloud worker active — use Download MP4 to save clips to your device.",
        }

    if not _is_loopback_request(request):
        raise HTTPException(
            status_code=403,
            detail="Opening local folders is restricted strictly to local loopback requests.",
        )

    if clean_clip_id and clean_video_id:
        variant_a = (target_path / f"{clean_clip_id}_variant_A.mp4").resolve()
        if variant_a.is_relative_to(output_root) and variant_a.is_file() and sys.platform == "win32":
            try:
                subprocess.Popen(
                    ["explorer.exe", f"/select,{str(variant_a)}"],
                    stdin=subprocess.DEVNULL,
                )
                return {"success": True, "hosted": False, "opened": True, "path": str(variant_a)}
            except OSError as exc:
                logger.warning("Failed to open Explorer for %s: %s", variant_a.name, exc)
                raise HTTPException(status_code=500, detail="Could not launch File Explorer.")

    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer.exe", str(target_path)], stdin=subprocess.DEVNULL)
            return {"success": True, "hosted": False, "opened": True, "path": str(target_path)}
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(target_path)], stdin=subprocess.DEVNULL)
            return {"success": True, "hosted": False, "opened": True, "path": str(target_path)}
        import shutil

        xdg = shutil.which("xdg-open")
        if xdg:
            subprocess.Popen([xdg, str(target_path)], stdin=subprocess.DEVNULL)
            return {"success": True, "hosted": False, "opened": True, "path": str(target_path)}
    except OSError as exc:
        logger.warning("Failed to open OS file browser: %s", exc)
        raise HTTPException(status_code=500, detail="Could not open system file browser.")

    return {"success": True, "hosted": False, "opened": False, "path": str(target_path)}


async def _get_upload_kit_impl(clip_id: str, video_id: Optional[str]) -> dict:
    try:
        clean_clip_id = validate_safe_id(clip_id, "clip_id")
        clean_video_id = validate_safe_id(video_id, "video_id") if video_id else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    clip = await clip_get_upload_kit(clean_clip_id, clean_video_id)
    if not clip:
        raise HTTPException(status_code=404, detail=f"Clip {clean_clip_id} not found")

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
    is_cloud = get_settings().resolved_worker_mode == "cloud"

    return {
        "success": True,
        "video_id": vid,
        "clip_id": clean_clip_id,
        "title_hook": clip.get("title_hook", ""),
        "upload_kit": kit_data,
        "cover_path": "" if is_cloud else cover,
        "output_path_a": "" if is_cloud else out_a,
        "output_path_b": "" if is_cloud else out_b,
        **build_clip_media_urls(vid, out_a, out_b, cover),
    }


@router.get("/upload-kit/{clip_id}")
async def get_upload_kit_endpoint(
    clip_id: str,
    video_id: Optional[str] = Query(default=None),
) -> dict:
    """Retrieves 1-Click Upload Kit metadata (pass `video_id` for unambiguous scoping)."""
    return await _get_upload_kit_impl(clip_id, video_id)


@router.get("/upload-kit/{video_id}/{clip_id}")
async def get_upload_kit_scoped_endpoint(video_id: str, clip_id: str) -> dict:
    """Retrieves 1-Click Upload Kit metadata strictly scoped by `(video_id, clip_id)`."""
    return await _get_upload_kit_impl(clip_id, video_id)


@router.patch("/upload-kit/{clip_id}")
async def update_upload_kit_endpoint(
    clip_id: str,
    kit: UploadKit,
    video_id: Optional[str] = Query(default=None),
) -> dict:
    """Updates custom titles, hashtags, or pinned comment for a clip (returns 404 if missing)."""
    try:
        clean_clip_id = validate_safe_id(clip_id, "clip_id")
        clean_video_id = validate_safe_id(video_id, "video_id") if video_id else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    updated = await clip_update_upload_kit(clean_clip_id, json.dumps(kit.model_dump()), clean_video_id)
    if updated == 0:
        raise HTTPException(status_code=404, detail=f"Clip {clean_clip_id} not found")
    return {"success": True, "message": f"Upload Kit for {clean_clip_id} updated"}


@router.patch("/upload-kit/{video_id}/{clip_id}")
async def update_upload_kit_scoped_endpoint(video_id: str, clip_id: str, kit: UploadKit) -> dict:
    """Updates Upload Kit strictly scoped by `(video_id, clip_id)`."""
    try:
        clean_video_id = validate_safe_id(video_id, "video_id")
        clean_clip_id = validate_safe_id(clip_id, "clip_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    updated = await clip_update_upload_kit(clean_clip_id, json.dumps(kit.model_dump()), clean_video_id)
    if updated == 0:
        raise HTTPException(status_code=404, detail=f"Clip {clean_clip_id} not found")
    return {"success": True, "message": f"Upload Kit for {clean_clip_id} updated"}
