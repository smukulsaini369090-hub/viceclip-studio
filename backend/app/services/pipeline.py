"""
VICECLIP STUDIO — Full Pipeline Orchestrator
==============================================
Coordinates Pass 1 through Pass 4 operations with real-time SSE telemetry:
  1. Smart Cache check (instant reload by YouTube Video ID).
  2. Pass 1: Extraction, Whisper CUDA transcription, Librosa/OpenCV signal spikes.
  3. Pass 2: GTA 6 Lore & Retention Vault prompt assembly -> Gemini Brain (API or Manual mode).
  4. Pass 3: Lossless keyframe-safe clip isolation (pre-roll buffer).
  5. Pass 4: VRAM-safe sequential GPU stages:
     - Copyright Music Shield (Demucs) + SFX/music bed
     - Transformative commentary voiceover (edge-tts)
     - Silence dead-air removal (FFmpeg silencedetect)
     - Smart gaming framing (MediaPipe split-screen or 9:16 crop)
     - God-Mode Easter-egg zoom (Gemini Vision)
     - GPU render (NVENC) + Dual-Hook A/B export + Shorts cover PNG
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Callable, Coroutine, Optional

from app.config import get_settings
from app.core.audio_shield import mix_soundtrack_and_sfx, process_copyright_shield
from app.core.caption_linguist import convert_clip_text_and_banners
from app.core.commentary_engine import generate_transformative_commentary
from app.core.dead_air import (
    KeepInterval,
    process_dead_air_clip_synced,
    remap_timestamps_to_keep_intervals,
)
from app.core.framing_engine import analyze_framing
from app.core.gemini_brain import get_manual_prompt, run_viral_brain_api
from app.core.nvenc_renderer import export_clip_with_dual_hook
from app.core.signal_analyzer import analyse_signals, detect_audio_spikes, detect_visual_spikes
from app.core.slicer import SlicedClip, slice_clip_sync, slice_local_clip_sync
from app.core.transcriber import transcribe_audio
from app.core.vision_zoom import (
    ZoomTarget,
    build_post_production_video_fx_filter,
    detect_easter_egg_coordinates,
    extract_keyframe_sync,
)
from app.core.vram_manager import GPUStage, get_vram_manager
from app.core.yt_extractor import (
    ExtractionResult,
    YouTubeAuthRequiredError,
    download_clip_section_1080p,
    download_video_1080p,
    extract_audio_and_meta,
    extract_video,
    fetch_comments_fast,
    normalize_video_id,
)
from app.db.database import (
    build_clip_media_urls,
    cache_get_video,
    cache_update_download_path,
    cache_upsert_video,
    clips_get_by_video,
    clips_save_candidates,
    clips_update_status,
    vault_get_top_winners,
)
from app.db.models import (
    AudioSpike,
    CropOverride,
    HeatmapPoint,
    RenderSettings,
    TimestampedComment,
    TranscriptSegment,
    TrimAdjustment,
    VisualSpike,
    validate_safe_id,
)

logger = logging.getLogger("viceclip.pipeline")

TelemetryCallback = Optional[Callable[[dict], Coroutine[None, None, None]]]


def _extract_audio_window_sync(
    input_audio_path: str,
    output_audio_path: str,
    start_sec: float,
    duration_sec: float,
) -> str:
    """Trim source audio slice strictly to clip window `[0 .. duration_sec]` at 48kHz stereo."""
    cfg = get_settings()
    out_file = Path(output_audio_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cfg.ffmpeg_path, "-y", "-loglevel", "error",
        "-ss", f"{max(0.0, start_sec):.3f}",
        "-t", f"{max(0.2, duration_sec):.3f}",
        "-i", str(Path(input_audio_path).resolve()),
        "-vn", "-ac", "2", "-ar", "48000",
        "-c:a", "aac", "-b:a", "192k",
        str(out_file),
    ]
    from app.core.proc_utils import run_subprocess_safe

    res = run_subprocess_safe(cmd, timeout=60)
    if res.returncode == 0 and out_file.is_file() and out_file.stat().st_size > 0:
        return str(out_file)
    logger.warning("Audio window extraction fallback (%s)", res.stderr)
    return str(input_audio_path)


async def _emit(telemetry_cb: TelemetryCallback, stage: str, label: str, progress: float, msg: str, **kwargs) -> None:
    """Helper to dispatch telemetry event."""
    if telemetry_cb:
        mgr = get_vram_manager()
        v_stat = mgr.get_vram_status()
        payload = {
            "stage": stage,
            "stage_label": label,
            "progress_pct": progress,
            "log_message": msg,
            "vram_used_mb": v_stat["used_mb"],
            "vram_total_mb": v_stat["total_mb"],
            "vram_pct": v_stat["utilization_pct"],
            **kwargs,
        }
        await telemetry_cb(payload)


# ═══════════════════════════════════════════════════════════════════════════════
# PASS 1 & PASS 2: ANALYZE VIDEO
# ═══════════════════════════════════════════════════════════════════════════════

async def run_analysis_pipeline(
    url: str,
    settings: Optional[RenderSettings] = None,
    telemetry_cb: TelemetryCallback = None,
) -> dict:
    """
    Executes Pass 1 & Pass 2 analysis:
      - Checks SQLite Smart Cache first.
      - If uncached: downloads, transcribes, analyzes audio/visual signals, and queries Gemini.
      - Returns analysis results, candidate clips, and manual prompt if manual mode is enabled.
    """
    opts = settings or RenderSettings()
    video_id = normalize_video_id(url)

    await _emit(telemetry_cb, "smart_cache", "Checking Smart Cache", 5.0, f"Checking cache for video ID: {video_id}")

    cached = await cache_get_video(video_id)
    if cached and cached.get("transcript_json") != "[]":
        logger.info("Found video %s in SQLite Smart Cache! Loading instantly.", video_id)
        await _emit(telemetry_cb, "smart_cache", "Smart Cache Hit", 100.0, "Loaded video intelligence from cache.")

        existing_clips = await clips_get_by_video(video_id)
        manual_prompt = None

        raw_t = json.loads(cached.get("transcript_json", "[]"))
        transcript = [TranscriptSegment(**s) for s in raw_t]
        raw_hm = json.loads(cached.get("heatmap_json", "[]"))
        heatmap = [HeatmapPoint(**h) for h in raw_hm]
        raw_c = json.loads(cached.get("comments_json", "[]"))
        comments = [TimestampedComment(**c) for c in raw_c]
        raw_a = json.loads(cached.get("audio_spikes_json", "[]"))
        audio_spikes = [AudioSpike(**a) for a in raw_a]
        raw_v = json.loads(cached.get("visual_spikes_json", "[]"))
        visual_spikes = [VisualSpike(**v) for v in raw_v]
        top_winners = await vault_get_top_winners(limit=5)

        if opts.manual_gemini_mode:
            manual_prompt = get_manual_prompt(
                video_title=cached.get("title", ""),
                video_channel=cached.get("channel", ""),
                video_duration_sec=cached.get("duration_sec", 0),
                transcript_segments=transcript,
                heatmap=heatmap,
                comments=comments,
                audio_spikes=audio_spikes,
                visual_spikes=visual_spikes,
                retention_vault_winners=top_winners,
            )
        elif not existing_clips:
            try:
                await _emit(telemetry_cb, "viral_brain", "Gemini Viral Reasoning", 80.0, "Scoring viral hooks and detecting Easter eggs via Gemini API...")
                brain_response = await run_viral_brain_api(
                    video_title=cached.get("title", ""),
                    video_channel=cached.get("channel", ""),
                    video_duration_sec=cached.get("duration_sec", 0),
                    transcript_segments=transcript,
                    heatmap=heatmap,
                    comments=comments,
                    audio_spikes=audio_spikes,
                    visual_spikes=visual_spikes,
                    retention_vault_winners=top_winners,
                )
                clips_dicts = [c.model_dump() for c in brain_response.clips]
                await clips_save_candidates(video_id, clips_dicts)
                existing_clips = await clips_get_by_video(video_id)
            except Exception as exc:
                logger.error("Gemini API call failed for cached video: %s. Using heuristic signal fallback & generating manual prompt.", exc)
                from app.core.heuristic_clips import generate_heuristic_clips
                heuristic_candidates = generate_heuristic_clips(
                    video_id=video_id,
                    video_title=cached.get("title", ""),
                    duration_sec=cached.get("duration_sec", 0),
                    transcript=transcript,
                    audio_spikes=audio_spikes,
                    visual_spikes=visual_spikes,
                    heatmap=heatmap,
                )
                clips_dicts = [c.model_dump() for c in heuristic_candidates]
                await clips_save_candidates(video_id, clips_dicts)
                existing_clips = await clips_get_by_video(video_id)
                manual_prompt = get_manual_prompt(
                    video_title=cached.get("title", ""),
                    video_channel=cached.get("channel", ""),
                    video_duration_sec=cached.get("duration_sec", 0),
                    transcript_segments=transcript,
                    heatmap=heatmap,
                    comments=comments,
                    audio_spikes=audio_spikes,
                    visual_spikes=visual_spikes,
                    retention_vault_winners=top_winners,
                )

        return {
            "cached": True,
            "video_id": video_id,
            "title": cached.get("title", ""),
            "channel": cached.get("channel", ""),
            "duration_sec": cached.get("duration_sec", 0),
            "thumbnail_url": cached.get("thumbnail_url", ""),
            "download_path": cached.get("download_path", ""),
            "audio_path": cached.get("audio_path", ""),
            "clips": existing_clips,
            "manual_prompt": manual_prompt,
        }

    # 1. Zero-Full-Download Pass 1: Fetch Audio + Metadata only (~2-5s, no full MP4)
    async def _dl_progress(label: str, pct: float, msg: str) -> None:
        await _emit(telemetry_cb, "extracting", label, pct, msg)

    await _emit(telemetry_cb, "extracting", "Turbo Fetching Audio", 10.0, "Fetching audio stream & heatmap (zero full-video download)...")
    meta = await extract_audio_and_meta(url, progress_cb=_dl_progress)

    # 2. Overlap Whisper (adaptive backend/device) + Audio Spikes + Bounded Comments concurrently
    hp = get_settings().hardware_profile_dict
    w_label = "Whisper CUDA" if hp.get("whisper_device") == "cuda" else (
        "MLX Whisper" if hp.get("whisper_backend") == "mlx-whisper" else "Whisper CPU int8"
    )
    await _emit(
        telemetry_cb,
        "whisper_gpu",
        f"{w_label} + Signal Analysis",
        28.0,
        f"Transcribing audio ({hp.get('whisper_model_size', 'small')}) while scanning audio spikes & top comments...",
    )
    transcript, audio_spikes, comments = await asyncio.gather(
        transcribe_audio(meta["audio_path"], use_whisperx=opts.enable_whisperx),
        detect_audio_spikes(meta["audio_path"]),
        fetch_comments_fast(video_id, max_comments=50, timeout_sec=12.0),
    )

    duration_sec = meta["duration_sec"]
    if duration_sec > 0:
        comments = [c for c in comments if 0.0 <= c.timestamp_sec <= duration_sec]

    # Full 1080p video is fetched strictly on Render for selected 30-60s clips
    visual_spikes: list[VisualSpike] = []

    extraction = ExtractionResult(
        video_id=video_id,
        url=meta["url"],
        title=meta["title"],
        channel=meta["channel"],
        duration_sec=duration_sec,
        thumbnail_url=meta["thumbnail_url"],
        video_path="",
        audio_path=meta["audio_path"],
        heatmap=meta["heatmap"],
        comments=comments,
        info_dict=meta["info_dict"],
    )

    # Save initial intelligence to SQLite Smart Cache
    cache_entry = extraction.to_cache_dict()
    cache_entry["transcript_json"] = [s.model_dump() if hasattr(s, "model_dump") else s for s in transcript]
    cache_entry["audio_spikes_json"] = [s.model_dump() if hasattr(s, "model_dump") else s for s in audio_spikes]
    cache_entry["visual_spikes_json"] = [s.model_dump() if hasattr(s, "model_dump") else s for s in visual_spikes]
    await cache_upsert_video(video_id, cache_entry)

    # 4. Fetch Retention Vault Winners for prompt injection
    top_winners = await vault_get_top_winners(limit=5)

    # 5. Pass 2: Gemini Viral Brain
    manual_prompt = None
    clips_list: list[dict] = []

    if opts.manual_gemini_mode:
        await _emit(telemetry_cb, "manual_gemini", "Manual Web Mode Active", 90.0, "Compiled analysis prompt for gemini.google.com")
        manual_prompt = get_manual_prompt(
            video_title=extraction.title,
            video_channel=extraction.channel,
            video_duration_sec=extraction.duration_sec,
            transcript_segments=transcript,
            heatmap=extraction.heatmap,
            comments=extraction.comments,
            audio_spikes=audio_spikes,
            visual_spikes=visual_spikes,
            retention_vault_winners=top_winners,
        )
    else:
        await _emit(telemetry_cb, "viral_brain", "Gemini Viral Reasoning", 80.0, "Scoring viral hooks and detecting Easter eggs via Gemini API...")
        try:
            brain_response = await run_viral_brain_api(
                video_title=extraction.title,
                video_channel=extraction.channel,
                video_duration_sec=extraction.duration_sec,
                transcript_segments=transcript,
                heatmap=extraction.heatmap,
                comments=extraction.comments,
                audio_spikes=audio_spikes,
                visual_spikes=visual_spikes,
                retention_vault_winners=top_winners,
            )
            clips_dicts = [c.model_dump() for c in brain_response.clips]
            await clips_save_candidates(video_id, clips_dicts)
            clips_list = await clips_get_by_video(video_id)
        except Exception as exc:
            logger.error("Gemini API call failed: %s. Using heuristic signal fallback & generating manual prompt.", exc)
            from app.core.heuristic_clips import generate_heuristic_clips
            heuristic_candidates = generate_heuristic_clips(
                video_id=video_id,
                video_title=extraction.title,
                duration_sec=extraction.duration_sec,
                transcript=transcript,
                audio_spikes=audio_spikes,
                visual_spikes=visual_spikes,
                heatmap=extraction.heatmap,
            )
            clips_dicts = [c.model_dump() for c in heuristic_candidates]
            await clips_save_candidates(video_id, clips_dicts)
            clips_list = await clips_get_by_video(video_id)
            manual_prompt = get_manual_prompt(
                video_title=extraction.title,
                video_channel=extraction.channel,
                video_duration_sec=extraction.duration_sec,
                transcript_segments=transcript,
                heatmap=extraction.heatmap,
                comments=extraction.comments,
                audio_spikes=audio_spikes,
                visual_spikes=visual_spikes,
                retention_vault_winners=top_winners,
            )

    await _emit(telemetry_cb, "complete", "Analysis Complete", 100.0, f"Analysis ready: {len(clips_list)} candidate clips found.")

    return {
        "cached": False,
        "video_id": video_id,
        "title": extraction.title,
        "channel": extraction.channel,
        "duration_sec": extraction.duration_sec,
        "thumbnail_url": extraction.thumbnail_url,
        "download_path": extraction.video_path,
        "audio_path": extraction.audio_path,
        "clips": clips_list,
        "manual_prompt": manual_prompt,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# PASS 1 & PASS 2: ANALYZE LOCAL VIDEO FILE
# ═══════════════════════════════════════════════════════════════════════════════

async def run_local_analysis_pipeline(
    *,
    selection,
    audio_track_mode: str = "auto_mix",
    content_preset: str = "auto",
    user_context_hint: Optional[str] = None,
    settings: Optional[RenderSettings] = None,
    telemetry_cb: TelemetryCallback = None,
) -> dict:
    """
    Executes Pass 1 & Pass 2 for a local PC video file with zero YouTube / yt-dlp calls:
      - Verifies source file still exists and is readable.
      - Extracts lightweight analysis audio (`auto_mix` amix or selected stream index; silent fallback).
      - Runs CUDA Whisper (skipped if silent) + librosa audio spikes + OpenCV visual spikes concurrently.
      - Generates a normalized local excitement curve replacing YouTube Most Replayed heatmap.
      - Calls Pass 2 Gemini Viral Brain (with heuristic + Manual Gemini Web fallbacks).
    """
    from app.services.local_extractor import (
        build_local_heatmap_from_signals,
        consume_selection_staging,
        extract_local_audio_sync,
    )

    opts = settings or RenderSettings()
    cfg = get_settings()
    video_id = validate_safe_id(selection.video_id, "video_id")
    src_path = Path(selection.canonical_path).resolve()
    if not src_path.is_file() or not os.access(str(src_path), os.R_OK):
        raise FileNotFoundError(
            "Source video file not found at original path. Please restore or re-import."
        )

    cache_root = Path(cfg.cache_dir).resolve()
    proj_cache_dir = (cache_root / video_id).resolve()
    if not proj_cache_dir.is_relative_to(cache_root):
        raise ValueError("Resolved project cache path escapes cache_dir")
    proj_cache_dir.mkdir(parents=True, exist_ok=True)

    meta = selection.media_metadata
    duration_sec = float(meta.duration_sec)
    title = Path(selection.filename).stem or src_path.stem

    await _emit(telemetry_cb, "extracting", "Preparing Local Video", 12.0, f"Inspecting & preparing audio from '{selection.filename}'...")

    thumb_url = consume_selection_staging(selection.token, proj_cache_dir)
    if not thumb_url and (proj_cache_dir / "cover_source.jpg").is_file():
        thumb_url = f"/cache/{video_id}/cover_source.jpg"

    analysis_audio_target = str((proj_cache_dir / "analysis_audio.m4a").resolve())
    loop = asyncio.get_running_loop()
    analysis_audio_path, has_real_audio = await loop.run_in_executor(
        None,
        lambda: extract_local_audio_sync(
            str(src_path),
            analysis_audio_target,
            duration_sec=duration_sec,
            audio_tracks=meta.audio_tracks,
            audio_track_mode=audio_track_mode,
        ),
    )

    # Pass 1 on local video: hardware-adaptive telemetry label
    hp_local = cfg.hardware_profile_dict
    w_local_lbl = "Whisper CUDA" if hp_local.get("whisper_device") == "cuda" else (
        "MLX Whisper" if hp_local.get("whisper_backend") == "mlx-whisper" else "Whisper CPU int8"
    )
    await _emit(
        telemetry_cb,
        "whisper_gpu",
        f"{w_local_lbl} + Signal Analysis" if has_real_audio else "Visual Action Analysis (Silent Video)",
        35.0,
        f"Transcribing local audio ({hp_local.get('whisper_model_size', 'small')}) & scanning audio/visual excitement spikes..."
        if has_real_audio
        else "No audio track detected — scanning visual motion spikes...",
    )

    if has_real_audio:
        transcript, audio_spikes, visual_spikes = await asyncio.gather(
            transcribe_audio(analysis_audio_path, use_whisperx=opts.enable_whisperx),
            detect_audio_spikes(analysis_audio_path),
            detect_visual_spikes(str(src_path)),
        )
    else:
        transcript = []
        audio_spikes = []
        visual_spikes = await detect_visual_spikes(str(src_path))

    heatmap = build_local_heatmap_from_signals(audio_spikes, visual_spikes, duration_sec)
    comments: list[TimestampedComment] = []

    cache_entry = {
        "video_id": video_id,
        "url": f"local://{video_id}",
        "title": title,
        "channel": "Local PC",
        "duration_sec": duration_sec,
        "thumbnail_url": thumb_url,
        "transcript_json": [s.model_dump() if hasattr(s, "model_dump") else s for s in transcript],
        "heatmap_json": [h.model_dump() if hasattr(h, "model_dump") else h for h in heatmap],
        "comments_json": [],
        "audio_spikes_json": [a.model_dump() if hasattr(a, "model_dump") else a for a in audio_spikes],
        "visual_spikes_json": [v.model_dump() if hasattr(v, "model_dump") else v for v in visual_spikes],
        "download_path": "",
        "audio_path": analysis_audio_path,
        "source_type": "local_file",
        "local_file_path": str(src_path),
        "local_storage_mode": selection.storage_mode,
        "file_size_bytes": meta.file_size_bytes,
        "media_metadata_json": meta.model_dump(),
        "audio_track_mode": audio_track_mode,
        "content_preset": content_preset,
        "user_context_hint": (user_context_hint or "").strip() or None,
    }
    await cache_upsert_video(video_id, cache_entry)

    top_winners = await vault_get_top_winners(limit=5)
    manual_prompt = None
    clips_list: list[dict] = []

    if opts.manual_gemini_mode:
        await _emit(telemetry_cb, "manual_gemini", "Manual Web Mode Active", 90.0, "Compiled local video analysis prompt for gemini.google.com")
        manual_prompt = get_manual_prompt(
            video_title=title,
            video_channel="Local Video File",
            video_duration_sec=duration_sec,
            transcript_segments=transcript,
            heatmap=heatmap,
            comments=comments,
            audio_spikes=audio_spikes,
            visual_spikes=visual_spikes,
            retention_vault_winners=top_winners,
            source_type="local_file",
            content_preset=content_preset,
            user_context_hint=user_context_hint,
        )
    else:
        await _emit(telemetry_cb, "viral_brain", "Gemini Viral Reasoning", 80.0, "Scoring viral highlights for your local video...")
        try:
            brain_response = await run_viral_brain_api(
                video_title=title,
                video_channel="Local Video File",
                video_duration_sec=duration_sec,
                transcript_segments=transcript,
                heatmap=heatmap,
                comments=comments,
                audio_spikes=audio_spikes,
                visual_spikes=visual_spikes,
                retention_vault_winners=top_winners,
                source_type="local_file",
                content_preset=content_preset,
                user_context_hint=user_context_hint,
            )
            clips_dicts = [c.model_dump() for c in brain_response.clips]
            await clips_save_candidates(video_id, clips_dicts)
            clips_list = await clips_get_by_video(video_id)
        except Exception as exc:
            logger.error("Gemini API call failed for local video %s (%s). Using heuristic signal fallback.", video_id, exc)
            from app.core.heuristic_clips import generate_heuristic_clips

            heuristic_candidates = generate_heuristic_clips(
                video_id=video_id,
                video_title=title,
                duration_sec=duration_sec,
                transcript=transcript,
                audio_spikes=audio_spikes,
                visual_spikes=visual_spikes,
                heatmap=heatmap,
                source_type="local_file",
                content_preset=content_preset,
            )
            clips_dicts = [c.model_dump() for c in heuristic_candidates]
            await clips_save_candidates(video_id, clips_dicts)
            clips_list = await clips_get_by_video(video_id)
            manual_prompt = get_manual_prompt(
                video_title=title,
                video_channel="Local Video File",
                video_duration_sec=duration_sec,
                transcript_segments=transcript,
                heatmap=heatmap,
                comments=comments,
                audio_spikes=audio_spikes,
                visual_spikes=visual_spikes,
                retention_vault_winners=top_winners,
                source_type="local_file",
                content_preset=content_preset,
                user_context_hint=user_context_hint,
            )

    await _emit(telemetry_cb, "complete", "Analysis Complete", 100.0, f"Local analysis ready: {len(clips_list)} candidate clips found.")

    return {
        "cached": False,
        "video_id": video_id,
        "source_type": "local_file",
        "local_storage_mode": selection.storage_mode,
        "title": title,
        "channel": "Local PC",
        "duration_sec": duration_sec,
        "thumbnail_url": thumb_url,
        "download_path": "",
        "audio_path": analysis_audio_path,
        "stream_url": f"/api/ingest/local/stream/{video_id}",
        "media_metadata": meta.model_dump(),
        "clips": clips_list,
        "manual_prompt": manual_prompt,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# PASS 3 & PASS 4: RENDER CLIP
# ═══════════════════════════════════════════════════════════════════════════════

async def run_render_pipeline(
    video_id: str,
    clip_id: str,
    settings: Optional[RenderSettings] = None,
    custom_crop: Optional[CropOverride] = None,
    trim: Optional[TrimAdjustment] = None,
    telemetry_cb: TelemetryCallback = None,
) -> dict:
    """
    Executes Pass 3 & Pass 4 render pipeline for a single selected candidate clip:
      - Keyframe slice with pre-roll.
      - Optional Demucs stem stripping + SFX mix.
      - Optional Transformative Commentary voiceover.
      - Optional silence dead-air trimming.
      - Smart gaming framing (facecam/gameplay).
      - Optional Easter-egg auto-zoom callout.
      - NVENC GPU export (Variant A & Variant B) + Shorts cover frame.
    """
    cfg = get_settings()
    opts = settings or RenderSettings()
    video_id = validate_safe_id(video_id, "video_id")
    clip_id = validate_safe_id(clip_id, "clip_id")

    cached = await cache_get_video(video_id)
    if not cached:
        raise ValueError(f"Video {video_id} not found in cache. Analyze it first.")

    clips = await clips_get_by_video(video_id)
    target_clip = next((c for c in clips if c["clip_id"] == clip_id), None)
    if not target_clip:
        raise ValueError(f"Clip {clip_id} not found for video {video_id}")

    # Determine timing
    start_sec = trim.start_sec if trim else target_clip["start_sec"]
    end_sec = trim.end_sec if trim else target_clip["end_sec"]
    clip_db_id = target_clip["id"]

    clips_base = (Path(cfg.output_dir).resolve() / "clips").resolve()
    clip_out_dir = (clips_base / video_id).resolve()
    if not clip_out_dir.is_relative_to(clips_base):
        raise ValueError("Resolved clip output directory escapes output_dir root")
    clip_out_dir.mkdir(parents=True, exist_ok=True)

    await clips_update_status(clip_db_id, "rendering")

    is_local_source = cached.get("source_type") == "local_file"
    protected_original: Optional[Path] = None
    if is_local_source and cached.get("local_storage_mode") == "reference" and cached.get("local_file_path"):
        try:
            protected_original = Path(cached["local_file_path"]).resolve()
        except OSError:
            protected_original = None

    # 1. Pass 3: Local Zero-Copy Slice (if local_file) OR YouTube Cache/Section Slice
    try:
        if is_local_source:
            local_src = (cached.get("local_file_path") or "").strip()
            if not local_src or not Path(local_src).is_file():
                raise FileNotFoundError(
                    "Source video file not found at original path. Please restore or re-import."
                )
            await _emit(
                telemetry_cb,
                "lossless_slice",
                "Slicing Local Video",
                10.0,
                f"Slicing [{start_sec:.1f}s - {end_sec:.1f}s] directly from local file (CFR normalized)...",
            )
            raw_meta = cached.get("media_metadata_json") or "{}"
            parsed_meta = json.loads(raw_meta) if isinstance(raw_meta, str) else raw_meta
            audio_mode = str(cached.get("audio_track_mode") or "auto_mix")
            slice_loop = asyncio.get_running_loop()

            from app.core.video_encoder import is_hardware_encoder

            use_hw_enc = is_hardware_encoder(cfg.encoder)
            if use_hw_enc:
                async with get_vram_manager().acquire_gpu(GPUStage.NVENC_RENDER):
                    slice_data = await slice_loop.run_in_executor(
                        None,
                        lambda: slice_local_clip_sync(
                            source_video=local_src,
                            clip_id=clip_id,
                            start_sec=start_sec,
                            end_sec=end_sec,
                            output_dir=str(clip_out_dir),
                            media_metadata=parsed_meta if isinstance(parsed_meta, dict) else None,
                            audio_track_mode=audio_mode,
                            pre_roll_sec=1.5,
                            post_roll_sec=1.0,
                            snap_to_scenes=opts.enable_scene_detect,
                            use_nvenc=True,
                        ),
                    )
            else:
                slice_data = await slice_loop.run_in_executor(
                    None,
                    lambda: slice_local_clip_sync(
                        source_video=local_src,
                        clip_id=clip_id,
                        start_sec=start_sec,
                        end_sec=end_sec,
                        output_dir=str(clip_out_dir),
                        media_metadata=parsed_meta if isinstance(parsed_meta, dict) else None,
                        audio_track_mode=audio_mode,
                        pre_roll_sec=1.5,
                        post_roll_sec=1.0,
                        snap_to_scenes=opts.enable_scene_detect,
                        use_nvenc=False,
                    ),
                )
        else:
            cached_dl = (cached.get("download_path") or "").strip()
            disk_mp4 = str((Path(cfg.cache_dir) / video_id / f"{video_id}.mp4").resolve())
            full_source_video = cached_dl if (cached_dl and os.path.isfile(cached_dl)) else (
                disk_mp4 if os.path.isfile(disk_mp4) else ""
            )

            if full_source_video:
                await _emit(telemetry_cb, "lossless_slice", "Lossless Keyframe Slicing", 10.0, f"Extracting clip interval [{start_sec:.1f}s - {end_sec:.1f}s] from local cache...")
                slice_data = slice_clip_sync(
                    source_video=full_source_video,
                    source_audio=cached["audio_path"],
                    clip_id=clip_id,
                    start_sec=start_sec,
                    end_sec=end_sec,
                    output_dir=str(clip_out_dir),
                    pre_roll_sec=1.5,
                    post_roll_sec=1.0,
                    snap_to_scenes=opts.enable_scene_detect,
                )
            else:
                slice_start = max(0.0, float(start_sec) - 1.5)
                slice_end = float(end_sec) + 1.0
                total_slice_dur = max(1.0, slice_end - slice_start)
                section_mp4 = str((clip_out_dir / f"{clip_id}_slice.mp4").resolve())
                section_m4a = str((clip_out_dir / f"{clip_id}_slice.m4a").resolve())

                await _emit(
                    telemetry_cb,
                    "lossless_slice",
                    "Downloading 1080p Clip Section",
                    10.0,
                    f"Fetching only [{slice_start:.1f}s - {slice_end:.1f}s] in 1080p (zero full download)...",
                )
                section_ok = False
                try:
                    await download_clip_section_1080p(video_id, slice_start, slice_end, section_mp4)
                    section_ok = os.path.isfile(section_mp4) and os.path.getsize(section_mp4) > 0
                except YouTubeAuthRequiredError:
                    raise
                except Exception as sec_exc:
                    logger.warning(
                        "Section-only 1080p fetch failed for %s (%s) — falling back to multi-connection cached 1080p download",
                        video_id,
                        sec_exc,
                    )

                if section_ok:
                    cached_audio = (cached.get("audio_path") or "").strip()
                    audio_src = cached_audio if (cached_audio and os.path.isfile(cached_audio)) else section_mp4
                    audio_offset = slice_start if audio_src != section_mp4 else 0.0
                    _extract_audio_window_sync(audio_src, section_m4a, audio_offset, total_slice_dur)

                    slice_data = SlicedClip(
                        clip_id=clip_id,
                        video_path=section_mp4,
                        audio_path=section_m4a,
                        source_start_sec=float(start_sec),
                        source_end_sec=float(end_sec),
                        slice_start_sec=slice_start,
                        relative_start_sec=float(start_sec) - slice_start,
                        relative_end_sec=float(end_sec) - slice_start,
                        target_duration_sec=max(1.0, float(end_sec) - float(start_sec)),
                        total_slice_duration_sec=total_slice_dur,
                    )
                else:
                    await _emit(
                        telemetry_cb,
                        "lossless_slice",
                        "Caching 1080p Source Fallback",
                        12.0,
                        "Section range blocked by remote server — caching 1080p source once for instant multi-clip slicing...",
                    )
                    fallback_mp4 = await download_video_1080p(
                        video_id,
                        (Path(cfg.cache_dir) / video_id).resolve(),
                        audio_path=(cached.get("audio_path") or "").strip(),
                    )
                    await cache_update_download_path(video_id, fallback_mp4)
                    slice_data = slice_clip_sync(
                        source_video=fallback_mp4,
                        source_audio=cached["audio_path"],
                        clip_id=clip_id,
                        start_sec=start_sec,
                        end_sec=end_sec,
                        output_dir=str(clip_out_dir),
                        pre_roll_sec=1.5,
                        post_roll_sec=1.0,
                        snap_to_scenes=opts.enable_scene_detect,
                    )
    except Exception as slice_exc:
        await clips_update_status(clip_db_id, "failed")
        await _emit(telemetry_cb, "error", "Slice / Section Fetch Failed", 0.0, str(slice_exc)[:200] or "Could not prepare video slice for render.")
        raise

    current_audio = slice_data.audio_path
    current_duration = slice_data.target_duration_sec

    # Parse word segments for this clip using snapped scene boundaries
    eff_start = slice_data.source_start_sec
    eff_end = slice_data.source_end_sec
    raw_transcript = json.loads(cached.get("transcript_json", "[]"))
    clip_segments = [
        TranscriptSegment(**s) for s in raw_transcript
        if s.get("start", 0) >= (eff_start - 0.5) and s.get("end", 0) <= (eff_end + 0.5)
    ]
    # Re-normalize segment timestamps relative to clip start (t=0 at actual clip start)
    rel_segments = [
        TranscriptSegment(
            text=s.text,
            start=max(0.0, s.start - eff_start),
            end=max(0.1, s.end - eff_start),
            confidence=s.confidence,
        )
        for s in clip_segments
    ]

    # Compute clip-relative energy peaks for dynamic zooms, SFX cues, and CTR cover frame
    raw_audio_spikes = json.loads(cached.get("audio_spikes_json", "[]") or "[]")
    raw_visual_spikes = json.loads(cached.get("visual_spikes_json", "[]") or "[]")
    rel_spikes = sorted(
        round(float(sp.get("timestamp_sec", 0)) - eff_start, 2)
        for sp in (raw_audio_spikes + raw_visual_spikes)
        if eff_start + 1.0 <= float(sp.get("timestamp_sec", 0)) <= eff_end - 0.8
    )
    climax_rel_sec: Optional[float] = None
    best_visual_spike: Optional[float] = None
    mid_cand = [s for s in rel_spikes if 3.5 <= s <= max(4.0, current_duration - 1.0)]
    if mid_cand:
        climax_rel_sec = mid_cand[len(mid_cand) // 2]
    vis_in_clip = [
        round(float(sp.get("timestamp_sec", 0)) - eff_start, 2)
        for sp in raw_visual_spikes
        if eff_start + 0.5 <= float(sp.get("timestamp_sec", 0)) <= eff_end - 0.5
    ]
    if vis_in_clip:
        best_visual_spike = vis_in_clip[0]

    use_autopilot = bool(opts.autopilot_pro_edit)
    enable_tracking = use_autopilot or opts.enable_auto_tracking
    enable_zooms = use_autopilot or opts.enable_micro_zooms
    enable_mastering = use_autopilot or opts.enable_audio_mastering
    enable_ret_bar = use_autopilot or opts.enable_retention_bar
    enable_loop_tail = use_autopilot or opts.enable_loop_bridge
    if not opts.enable_auto_tracking:
        enable_tracking = False
    if not opts.enable_micro_zooms:
        enable_zooms = False
    if not opts.enable_audio_mastering:
        enable_mastering = False
    if not opts.enable_retention_bar:
        enable_ret_bar = False
    if not opts.enable_loop_bridge:
        enable_loop_tail = False

    try:
        loop = asyncio.get_running_loop()

        # 2. Stage A (First): Click-Free Dead-Air Silence Trim & Timestamp Remap on Clean Dialogue
        keep_intervals: list[KeepInterval] = [
            KeepInterval(
                start=slice_data.relative_start_sec,
                end=min(slice_data.total_slice_duration_sec, slice_data.relative_start_sec + current_duration),
            )
        ]
        jump_cut_seams_rel: list[float] = []
        audio_trimmed = False

        if opts.enable_dead_air_cut:
            await _emit(telemetry_cb, "dead_air", "Auto Dead-Air Trimmer", 20.0, "Detecting silences for click-free acrossfade trim & caption/spike resync...")
            cut_a, new_dur, keep_intervals, synced_segments, jump_cut_seams_rel, audio_trimmed = await process_dead_air_clip_synced(
                input_audio=current_audio,
                output_dir=str(clip_out_dir),
                clip_id=clip_id,
                total_slice_duration=slice_data.total_slice_duration_sec,
                clip_offset_sec=slice_data.relative_start_sec,
                clip_duration_sec=current_duration,
                segments=rel_segments,
                min_silence_duration=0.35 if enable_loop_tail else 0.40,
                crossfade_sec=0.020,
            )
            current_audio = cut_a
            current_duration = new_dur
            rel_segments = synced_segments

            if audio_trimmed and keep_intervals:
                rel_spikes = remap_timestamps_to_keep_intervals(
                    rel_spikes, keep_intervals, clip_offset_sec=slice_data.relative_start_sec, crossfade_sec=0.020
                )
                if climax_rel_sec is not None:
                    c_remapped = remap_timestamps_to_keep_intervals(
                        [climax_rel_sec], keep_intervals, clip_offset_sec=slice_data.relative_start_sec, crossfade_sec=0.020
                    )
                    climax_rel_sec = c_remapped[0] if c_remapped else None
                if best_visual_spike is not None:
                    v_remapped = remap_timestamps_to_keep_intervals(
                        [best_visual_spike], keep_intervals, clip_offset_sec=slice_data.relative_start_sec, crossfade_sec=0.020
                    )
                    best_visual_spike = v_remapped[0] if v_remapped else None

        # Normalize clip audio window strictly to t=0..current_duration so Commentary, SFX & Music align cleanly
        if not audio_trimmed:
            active_audio_path = str(clip_out_dir / f"{clip_id}_active_audio.m4a")
            extracted_audio = await loop.run_in_executor(
                None,
                _extract_audio_window_sync,
                current_audio,
                active_audio_path,
                slice_data.relative_start_sec,
                current_duration,
            )
            if extracted_audio == active_audio_path:
                current_audio = active_audio_path
                audio_rel_start = 0.0
            else:
                audio_rel_start = slice_data.relative_start_sec
        else:
            audio_rel_start = 0.0

        # 3. Stage B: Optional Demucs Copyright Stem Separation (or lightweight FFmpeg shield on low-spec hosts)
        if opts.enable_demucs:
            hp = cfg.hardware_profile_dict
            if hp.get("audio_shield_mode") == "lightweight_ffmpeg":
                await _emit(
                    telemetry_cb,
                    "demucs_gpu",
                    "Audio Vocal Shield",
                    34.0,
                    "Running lightweight vocal EQ shield (safe mode) — opting into Demucs stem separation...",
                )
            else:
                await _emit(
                    telemetry_cb,
                    "demucs_gpu",
                    "Demucs Stem Separation",
                    34.0,
                    "Isolating clean vocal/SFX stems and stripping copyrighted music...",
                )
            current_audio = await process_copyright_shield(current_audio, str(clip_out_dir), force_demucs=True)

        # 4. Stage C: Transformative Commentary Voiceover (before unified -14 LUFS mastering)
        if opts.enable_commentary:
            tts_engine_label = "Kokoro-ONNX / edge-tts" if opts.enable_kokoro_tts else "edge-tts"
            await _emit(telemetry_cb, "commentary_tts", "Transformative Commentary", 46.0, f"Synthesizing AI breakdown commentary via {tts_engine_label}...")
            full_clip_text = " ".join(s.text for s in rel_segments) or " ".join(s.text for s in clip_segments)
            commentary = await generate_transformative_commentary(
                clip_title=target_clip.get("title_hook", ""),
                clip_transcript=full_clip_text,
                clip_duration_sec=current_duration,
                video_title=cached.get("title", ""),
                gameplay_audio_path=current_audio,
                output_dir=str(clip_out_dir),
                clip_id=clip_id,
                voice=opts.commentary_voice,
                use_kokoro=opts.enable_kokoro_tts,
            )
            current_audio = commentary.mixed_audio_path
            if commentary.segments:
                rel_segments = commentary.segments

        # 5. Stage D: Unified Broadcast Mastering (-14 LUFS) + Standalone Sidechain Music Bed + Jump-Cut Pops
        want_music_bed = bool(getattr(opts, "enable_music_bed", False))
        await _emit(
            telemetry_cb,
            "audio_mastering",
            "Mastering Audio (-14 LUFS)",
            58.0,
            "Applying voice EQ, sidechain SFX/music mix & 2-pass -14 LUFS broadcast mastering...",
        )
        mixed_audio = str(clip_out_dir / f"{clip_id}_sfx_mixed.m4a")
        current_audio = await loop.run_in_executor(
            None,
            mix_soundtrack_and_sfx,
            current_audio,
            mixed_audio,
            current_duration,
            want_music_bed,
            None,
            0.14,
            True,
            True,
            climax_rel_sec,
            jump_cut_seams_rel,
            enable_mastering,
            bool(opts.enable_demucs or opts.enable_commentary),
        )

        # 6. Stage E: Smart Dynamic Subject & Scene-Cut Framing ([v_trimmed] pre-trim + Corner Webcam Clamp)
        await _emit(telemetry_cb, "subject_tracking", "Tracking Subject & Framing", 72.0, "Tracking faces & scene cuts with corner-safe 9:16 virtual camera motion...")
        allow_split = opts.layout_mode in ("split", "auto")
        use_blur = opts.layout_mode == "blurred"
        framing = await analyze_framing(
            video_path=slice_data.video_path,
            custom_crop=custom_crop,
            allow_split_screen=allow_split,
            use_blurred_backdrop=use_blur,
            enable_auto_tracking=enable_tracking,
            clip_offset_sec=slice_data.relative_start_sec,
            clip_duration_sec=current_duration,
            keep_intervals=keep_intervals,
            input_label="v_trimmed",
            add_split_divider=True,
        )

        # 7. Stage F: Pattern-Interrupt Micro-Zooms + Vision Cascade + 0.12s OLED Impact Flash
        vision_zoom_target: Optional[ZoomTarget] = None
        needs_zoom = bool(target_clip.get("needs_easter_egg_zoom", 0)) and opts.enable_easter_egg_zoom
        if needs_zoom:
            await _emit(telemetry_cb, "vision_zoom", "Easter-Egg & Micro-Zooms", 82.0, "Detecting focal coordinates for dynamic zoom keyframes...")
            egg_desc = target_clip.get("easter_egg_description", "Notable screen detail")
            kf_path = str(clip_out_dir / f"{clip_id}_keyframe.png")
            try:
                first_k = keep_intervals[0]
                kf_ts = min(max(first_k.start + 0.3, first_k.end - 0.25), first_k.start + 1.8)
                extract_keyframe_sync(slice_data.video_path, kf_ts, kf_path)
                vision_zoom_target = await detect_easter_egg_coordinates(kf_path, egg_desc, zoom_start_sec=1.5)
            except Exception as exc:
                logger.warning("Easter egg coordinate detection skipped: %s", exc)

        impact_flashes = sorted(
            set((jump_cut_seams_rel or []) + ([round(climax_rel_sec, 2)] if climax_rel_sec is not None else []))
        )
        post_fx_filter = build_post_production_video_fx_filter(
            clip_duration_sec=current_duration,
            enable_micro_zooms=enable_zooms,
            zoom_target=vision_zoom_target,
            spike_times_rel=rel_spikes,
            enable_oled_pop=use_autopilot,
            impact_flash_times=impact_flashes,
        )

        # 8. Stage G: Bilingual Hook Banners, Cover Title & Kinetic Captions + AI [POWER] Flair
        banner_a = str(target_clip.get("banner_text_a") or target_clip.get("top_banner_text_a") or "")
        banner_b = str(target_clip.get("banner_text_b") or target_clip.get("top_banner_text_b") or "")
        cover_title = str(target_clip.get("title_hook", "") or banner_a)

        caption_lang = getattr(opts, "caption_language", "hinglish") or "hinglish"
        if caption_lang != "original" and (rel_segments or banner_a or banner_b or cover_title):
            await _emit(
                telemetry_cb,
                "kinetic_captions",
                "Syncing Kinetic Captions",
                88.0,
                f"Formatting viral kinetic captions & hooks ({caption_lang.title()})...",
            )
            rel_segments, banner_a, banner_b, cover_title = await convert_clip_text_and_banners(
                segments=rel_segments,
                language_mode=caption_lang,
                clip_title=str(target_clip.get("title_hook", "")),
                banner_a=banner_a,
                banner_b=banner_b,
                cover_title=cover_title,
                audio_path=current_audio,
                clip_offset_sec=audio_rel_start,
                clip_duration_sec=current_duration,
            )

        enc_label = cfg.encoder
        await _emit(
            telemetry_cb,
            "nvenc_render",
            f"Rendering ({enc_label})",
            92.0,
            f"Encoding single-pass 1080x1920 MP4 via {enc_label}...",
        )

        try:
            upload_kit_data = json.loads(target_clip.get("upload_kit_json") or "{}")
            if not isinstance(upload_kit_data, dict):
                upload_kit_data = {}
        except (TypeError, json.JSONDecodeError):
            upload_kit_data = {}
        raw_cover_ts = upload_kit_data.get("best_cover_timestamp_sec")
        try:
            cover_ts_num = float(raw_cover_ts) if raw_cover_ts is not None else float(best_visual_spike or 1.5)
        except (TypeError, ValueError):
            cover_ts_num = float(best_visual_spike or 1.5)
        # Convert absolute source timestamps cleanly into clip-relative seconds
        if cover_ts_num > current_duration and eff_start > 0 and cover_ts_num >= eff_start:
            cover_ts_num = cover_ts_num - eff_start
        best_cover_time = max(0.1, min(cover_ts_num, max(0.2, current_duration - 0.3)))
        words_per_phrase = 1 if getattr(opts, "caption_density", "opus_3") == "slam_1" else 3

        render_result = await export_clip_with_dual_hook(
            clip_id=clip_id,
            input_video_path=slice_data.video_path,
            input_audio_path=current_audio,
            framing_filter_str=framing.ffmpeg_filter,
            relative_start_sec=slice_data.relative_start_sec,
            clip_duration_sec=current_duration,
            segments=rel_segments,
            output_dir=str(clip_out_dir),
            top_banner_text_a=banner_a,
            top_banner_text_b=banner_b,
            caption_theme=opts.caption_theme,
            enable_dual_hook=opts.enable_dual_hook,
            best_cover_sec=best_cover_time,
            post_fx_filter_str=post_fx_filter,
            enable_retention_bar=enable_ret_bar,
            enable_loop_bridge=enable_loop_tail,
            cover_title=cover_title,
            is_split_screen=framing.is_split_screen,
            keep_intervals=keep_intervals,
            audio_rel_start_sec=audio_rel_start,
            words_per_phrase=words_per_phrase,
        )

        # Update database
        await clips_update_status(
            clip_db_id=clip_db_id,
            status="completed",
            output_a=render_result.variant_a_path,
            output_b=render_result.variant_b_path or "",
            cover=render_result.cover_image_path,
        )

        await _emit(telemetry_cb, "complete", "Clip Exported Successfully", 100.0, f"Render finished: {Path(render_result.variant_a_path).name}")

        media_urls = build_clip_media_urls(
            video_id,
            render_result.variant_a_path,
            render_result.variant_b_path or "",
            render_result.cover_image_path,
        )

        return {
            "clip_id": clip_id,
            "status": "completed",
            "variant_a_path": render_result.variant_a_path,
            "variant_b_path": render_result.variant_b_path,
            "cover_image_path": render_result.cover_image_path,
            "duration_sec": render_result.duration_sec,
            "encoder_used": render_result.encoder_used,
            **media_urls,
        }
    except Exception:
        await clips_update_status(clip_db_id, "failed")
        await _emit(telemetry_cb, "error", "Render Failed", 0.0, "Clip export encountered an error. You can retry anytime.")
        raise
    finally:
        # Strict allowlist cleanup for THIS clip only (never collides across prefix-matching clip IDs
        # and NEVER touches a user's reference original source file).
        from app.core.proc_utils import safe_unlink_retry

        intermediate_names = {
            f"{clip_id}_slice.mp4",
            f"{clip_id}_slice.m4a",
            f"{clip_id}_active_audio.m4a",
            f"{clip_id}_active_audio_shield_lite.m4a",
            f"{clip_id}_commentary_voice.wav",
            f"{clip_id}_commentary_voice.mp3",
            f"{clip_id}_commentary_mixed.m4a",
            f"{clip_id}_sfx_mixed.m4a",
            f"{clip_id}_mastered.m4a",
            f"{clip_id}_subs_a.ass",
            f"{clip_id}_subs_b.ass",
            f"{clip_id}_deadair_cut.mp4",
            f"{clip_id}_deadair_cut.m4a",
            f".{clip_id}_slice.mp4.tmp.mp4",
            f".{clip_id}_slice.m4a.tmp.m4a",
        }
        try:
            for name in intermediate_names:
                cand = clip_out_dir / name
                if not cand.is_file():
                    continue
                if protected_original is not None:
                    try:
                        if cand.resolve() == protected_original:
                            continue
                    except OSError:
                        continue
                safe_unlink_retry(cand)
        except OSError as exc:
            logger.debug("Cleanup scan skipped for %s: %s", clip_id, exc)
