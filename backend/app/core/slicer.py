"""
VICECLIP STUDIO — Keyframe-Safe Slicer  (Pass 3)
==================================================
Extracts ONLY the selected candidate clips from the full-length source video
using FFmpeg fast seek + lossless stream-copy (`-c copy`) with a pre-roll buffer
(default 1.5 s).

Why Pre-Roll?
  Stream-copy seeking snaps to the nearest keyframe (I-frame). If seeking
  directly to `start_sec`, players or decoders can show frozen frames or audio
  desync until the next I-frame arrives.
  By extracting with a 1.5 s pre-roll buffer before `start_sec` and recording
  the exact `relative_start_sec`, downstream GPU render stages (NVENC) can
  trim precisely on an exact frame boundary without any frozen starting frames.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from app.config import get_settings
from app.db.models import validate_safe_id

logger = logging.getLogger("viceclip.slicer")

_WIN_CREATE_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0


@dataclass
class SlicedClip:
    """Metadata describing an isolated candidate clip slice."""
    clip_id: str
    video_path: str
    audio_path: str
    source_start_sec: float
    source_end_sec: float
    slice_start_sec: float       # actual start time in source video where slice begins
    relative_start_sec: float    # offset from slice start to intended clip start (e.g., ~1.5s)
    relative_end_sec: float      # offset from slice start to intended clip end
    target_duration_sec: float   # intended clip duration (end_sec - start_sec)
    total_slice_duration_sec: float  # full slice duration including pre/post roll


def _run_cmd(cmd: list[str], timeout: int = 60, *, low_priority: bool = True) -> subprocess.CompletedProcess:
    """Execute subprocess silently with polite priority and process-tree cleanup."""
    from app.core.proc_utils import run_subprocess_safe

    return run_subprocess_safe(cmd, timeout=timeout, low_priority=low_priority)


def slice_clip_sync(
    source_video: str,
    source_audio: str,
    clip_id: str,
    start_sec: float,
    end_sec: float,
    output_dir: str,
    pre_roll_sec: float = 1.5,
    post_roll_sec: float = 1.0,
    snap_to_scenes: bool = False,
) -> SlicedClip:
    """
    Synchronously slices a single candidate clip with pre-roll buffer.
    Uses FFmpeg `-ss ... -i ... -t ... -c copy` for near-instant lossless extraction,
    and optionally snaps cut boundaries onto CPU PySceneDetect camera cuts.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path
    clip_id = validate_safe_id(clip_id, "clip_id")

    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    orig_duration = max(0.5, end_sec - start_sec)
    if snap_to_scenes:
        from app.core.scene_cuts import detect_scene_boundaries_sync, snap_boundaries_to_scene_cuts

        cuts = detect_scene_boundaries_sync(
            source_video,
            start_sec=max(0.0, start_sec - 2.5),
            end_sec=end_sec + 2.5,
        )
        if cuts:
            new_start, new_end, snapped = snap_boundaries_to_scene_cuts(
                start_sec,
                end_sec,
                cuts,
                min_duration_sec=max(1.0, orig_duration * 0.6),
                max_duration_sec=max(65.0, orig_duration + 4.0),
            )
            if snapped:
                logger.info(
                    "PySceneDetect snapped '%s' bounds [%.2f, %.2f] -> [%.2f, %.2f]",
                    clip_id,
                    start_sec,
                    end_sec,
                    new_start,
                    new_end,
                )
                start_sec, end_sec = new_start, new_end

    target_duration = max(0.5, end_sec - start_sec)

    # Calculate padded slice boundaries
    slice_start = max(0.0, start_sec - pre_roll_sec)
    actual_pre_roll = start_sec - slice_start
    slice_duration = target_duration + actual_pre_roll + post_roll_sec

    relative_start = actual_pre_roll
    relative_end = relative_start + target_duration

    sliced_video_path = (out_dir / f"{clip_id}_slice.mp4").resolve()
    sliced_audio_path = (out_dir / f"{clip_id}_slice.m4a").resolve()
    if not sliced_video_path.is_relative_to(out_dir) or not sliced_audio_path.is_relative_to(out_dir):
        raise ValueError("Resolved slice output path escapes target directory")
    sliced_video = str(sliced_video_path)
    sliced_audio = str(sliced_audio_path)

    logger.info(
        "Slicing clip '%s': source [%.2fs - %.2fs] -> slice [%.2fs + %.2fs dur]",
        clip_id, start_sec, end_sec, slice_start, slice_duration
    )

    # 1. Slice video (lossless copy)
    cmd_video = [
        ffmpeg_bin, "-y", "-loglevel", "error",
        "-ss", f"{slice_start:.3f}",
        "-i", str(Path(source_video).resolve()),
        "-t", f"{slice_duration:.3f}",
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        sliced_video,
    ]
    res_v = _run_cmd(cmd_video)
    if res_v.returncode != 0:
        logger.warning(
            "Lossless video copy failed for '%s' (code %d): %s. Retrying with ultra-fast encode...",
            clip_id, res_v.returncode, res_v.stderr
        )
        # Fallback to fast transcode if stream copy fails on malformed keyframe
        cmd_video_fallback = [
            ffmpeg_bin, "-y", "-loglevel", "error",
            "-ss", f"{slice_start:.3f}",
            "-i", str(Path(source_video).resolve()),
            "-t", f"{slice_duration:.3f}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
            "-c:a", "copy",
            "-avoid_negative_ts", "make_zero",
            sliced_video,
        ]
        res_v_fb = _run_cmd(cmd_video_fallback, timeout=120)
        if res_v_fb.returncode != 0:
            raise RuntimeError(f"FFmpeg video slice failed for {clip_id}: {res_v_fb.stderr}")

    # 2. Slice audio (lossless copy or extract from video if separate audio not present)
    audio_source = source_audio if (source_audio and os.path.isfile(source_audio)) else source_video
    cmd_audio = [
        ffmpeg_bin, "-y", "-loglevel", "error",
        "-ss", f"{slice_start:.3f}",
        "-i", str(Path(audio_source).resolve()),
        "-t", f"{slice_duration:.3f}",
        "-vn",
        "-c:a", "aac", "-b:a", "192k",
        sliced_audio,
    ]
    res_a = _run_cmd(cmd_audio)
    if res_a.returncode != 0:
        raise RuntimeError(f"FFmpeg audio slice failed for {clip_id}: {res_a.stderr}")

    return SlicedClip(
        clip_id=clip_id,
        video_path=sliced_video,
        audio_path=sliced_audio,
        source_start_sec=start_sec,
        source_end_sec=end_sec,
        slice_start_sec=slice_start,
        relative_start_sec=relative_start,
        relative_end_sec=relative_end,
        target_duration_sec=target_duration,
        total_slice_duration_sec=slice_duration,
    )


async def slice_candidates(
    source_video: str,
    source_audio: str,
    candidates: list[dict],
    output_dir: str,
    pre_roll_sec: float = 1.5,
    post_roll_sec: float = 1.0,
) -> list[SlicedClip]:
    """
    Asynchronously extracts all candidate clips in parallel/sequential batches
    without blocking the FastAPI event loop.
    """
    loop = asyncio.get_running_loop()
    sliced_clips: list[SlicedClip] = []

    for c in candidates:
        clip_id = str(c.get("clip_id", "clip_1"))
        start_sec = float(c.get("start_sec", 0.0))
        end_sec = float(c.get("end_sec", 0.0))

        if end_sec <= start_sec:
            logger.warning("Skipping invalid clip interval [%.2f - %.2f] for %s", start_sec, end_sec, clip_id)
            continue

        clip = await loop.run_in_executor(
            None,
            slice_clip_sync,
            source_video,
            source_audio,
            clip_id,
            start_sec,
            end_sec,
            output_dir,
            pre_roll_sec,
            post_roll_sec,
        )
        sliced_clips.append(clip)

    logger.info("Successfully sliced %d candidate clips into %s", len(sliced_clips), output_dir)
    return sliced_clips


def slice_local_clip_sync(
    *,
    source_video: str,
    clip_id: str,
    start_sec: float,
    end_sec: float,
    output_dir: str,
    media_metadata: dict | None = None,
    audio_track_mode: str = "auto_mix",
    pre_roll_sec: float = 1.5,
    post_roll_sec: float = 1.0,
    snap_to_scenes: bool = False,
    use_nvenc: bool = True,
) -> SlicedClip:
    """
    Slice a local video directly from the user's PC with zero full-file copying:
      • Verifies original source file exists and is readable (clear error if moved/deleted).
      • Normalizes VFR -> CFR (60fps if source >= 50fps, else 30fps) for zero A/V desync.
      • Scales >1080p (1440p / 4K) cleanly down to 1080p preserving aspect ratio (16:9 / 21:9 / 9:16).
      • Applies multi-track `audio_track_mode` (`auto_mix` amix or selected stream index) or
        synthesizes clean 48kHz stereo silence if source has 0 audio tracks.
      • Encodes via h264_nvenc when requested & available, automatically falling back to libx264 veryfast.
    """
    from app.db.models import LocalAudioTrack
    from app.services.local_extractor import build_audio_map_args, probe_local_video

    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path
    clip_id = validate_safe_id(clip_id, "clip_id")

    src_path = Path((source_video or "").strip()).resolve()
    if not src_path.is_file() or not os.access(str(src_path), os.R_OK):
        raise FileNotFoundError(
            "Source video file not found at original path. Please restore or re-import."
        )

    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    sliced_video_path = (out_dir / f"{clip_id}_slice.mp4").resolve()
    sliced_audio_path = (out_dir / f"{clip_id}_slice.m4a").resolve()
    if not sliced_video_path.is_relative_to(out_dir) or not sliced_audio_path.is_relative_to(out_dir):
        raise ValueError("Resolved slice output path escapes target directory")

    # Inspect metadata if not supplied
    if isinstance(media_metadata, dict) and media_metadata.get("duration_sec"):
        duration_sec = float(media_metadata.get("duration_sec", 0.0))
        src_w = int(media_metadata.get("width") or 1920)
        src_h = int(media_metadata.get("height") or 1080)
        src_fps = float(media_metadata.get("fps") or 30.0)
        is_hdr = bool(media_metadata.get("is_hdr", False))
        color_trc_raw = str(media_metadata.get("color_transfer") or "").lower()
        sar_raw = str(media_metadata.get("sample_aspect_ratio") or "1:1")
        raw_tracks = media_metadata.get("audio_tracks") or []
        audio_tracks = [
            LocalAudioTrack(**t) if isinstance(t, dict) else t for t in raw_tracks
        ]
    else:
        probed = probe_local_video(str(src_path))
        duration_sec = probed.duration_sec
        src_w, src_h, src_fps = probed.width, probed.height, probed.fps
        is_hdr = probed.is_hdr
        color_trc_raw = str(probed.color_transfer or "").lower()
        sar_raw = probed.sample_aspect_ratio
        audio_tracks = probed.audio_tracks

    safe_start = max(0.0, float(start_sec))
    safe_end = min(duration_sec, float(end_sec)) if duration_sec > 0 else float(end_sec)
    if safe_end <= safe_start:
        safe_end = min(duration_sec, safe_start + 1.0) if duration_sec > safe_start else safe_start + 1.0

    orig_duration = max(0.5, safe_end - safe_start)
    if snap_to_scenes and duration_sec >= 8.0:
        from app.core.scene_cuts import detect_scene_boundaries_sync, snap_boundaries_to_scene_cuts

        cuts = detect_scene_boundaries_sync(
            str(src_path),
            start_sec=max(0.0, safe_start - 2.5),
            end_sec=min(duration_sec, safe_end + 2.5),
        )
        if cuts:
            new_start, new_end, snapped = snap_boundaries_to_scene_cuts(
                safe_start,
                safe_end,
                cuts,
                min_duration_sec=max(1.0, orig_duration * 0.6),
                max_duration_sec=max(65.0, orig_duration + 4.0),
            )
            if snapped:
                safe_start, safe_end = max(0.0, new_start), min(duration_sec, new_end)

    target_duration = max(0.5, safe_end - safe_start)
    slice_start = max(0.0, safe_start - pre_roll_sec)
    slice_end = min(duration_sec, safe_end + post_roll_sec) if duration_sec > 0 else (safe_end + post_roll_sec)
    actual_pre_roll = safe_start - slice_start
    slice_duration = max(0.5, slice_end - slice_start)
    relative_start = actual_pre_roll
    relative_end = relative_start + target_duration

    # VFR -> CFR conversion target honoring host HardwareProfile FPS budget
    hp = settings.hardware_profile_dict
    profile_max_fps = int(hp.get("max_fps") or 60)
    smart_30_cap = bool(hp.get("smart_30fps_cap", False))
    if smart_30_cap and src_fps < 55.0:
        cfr_fps = 30
    else:
        cfr_fps = 60 if (src_fps >= 50.0 and profile_max_fps >= 60) else 30

    # Build video normalization filters: CFR lock + non-square SAR fix + >1080p scale + 10-bit HDR->8-bit SDR BT.709
    vf_parts = [f"fps={cfr_fps}"]
    if sar_raw not in ("", "1:1", "0:1", "N/A"):
        vf_parts.append("scale=trunc(iw*sar/2)*2:ih,setsar=1")
    else:
        vf_parts.append("setsar=1")
    if src_w >= src_h and src_h > 1080:
        vf_parts.append("scale=-2:1080")
    elif src_h > src_w and src_w > 1080:
        vf_parts.append("scale=1080:-2")

    hdr_trc = "arib-std-b67" if "arib" in color_trc_raw else "smpte2084"
    hdr_sdr_chain = (
        f"setparams=color_primaries=bt2020:color_trc={hdr_trc}:colorspace=bt2020nc,"
        f"zscale=tin={hdr_trc}:pin=bt2020:min=bt2020nc:t=linear:npl=100,format=gbrpf32le,"
        "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
        "zscale=t=bt709:m=bt709:r=tv,"
        "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv,format=yuv420p"
    )
    sdr_tags = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
    vf_candidates = (
        [
            ",".join(vf_parts + [hdr_sdr_chain]),
            ",".join(vf_parts + ["setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv,format=yuv420p"]),
        ]
        if is_hdr
        else [",".join(vf_parts + ["setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv,format=yuv420p"])]
    )

    tmp_video_path = sliced_video_path.with_name(f".{sliced_video_path.name}.tmp.mp4")
    tmp_audio_path = sliced_audio_path.with_name(f".{sliced_audio_path.name}.tmp.m4a")

    from app.core.video_encoder import (
        build_encoder_args,
        build_encoder_filter_suffix,
        build_encoder_ladder,
        build_vaapi_pre_input_args,
    )

    verified = settings.verified_encoders
    safe_threads = int(hp.get("safe_cpu_threads") or 0)
    vaapi_dev = hp.get("vaapi_device")
    if use_nvenc:
        encoders_to_try = build_encoder_ladder(settings.encoder, verified)
    else:
        encoders_to_try = ["libx264"]

    sliced_video_ok = False
    last_err = ""
    try:
        for enc in encoders_to_try:
            enc_args = build_encoder_args(
                enc,
                cfr_fps,
                performance_mode=settings.performance_mode,
                nvenc_preset=settings.nvenc_preset,
                nvenc_cq=settings.nvenc_cq,
                safe_cpu_threads=safe_threads,
                purpose="slice",
                include_r_flag=False,
            )
            pre_args = build_vaapi_pre_input_args(enc, vaapi_dev)
            enc_suffix = build_encoder_filter_suffix(enc)
            for vf_base in vf_candidates:
                vf_str = f"{vf_base},{enc_suffix}" if enc_suffix else vf_base
                cmd_video = [
                    ffmpeg_bin, "-y", "-loglevel", "error",
                    *pre_args,
                    "-ss", f"{slice_start:.3f}",
                    "-i", str(src_path),
                    "-t", f"{slice_duration:.3f}",
                    "-map", "0:v:0",
                    "-vf", vf_str,
                    *enc_args,
                    *sdr_tags,
                    "-an",
                    "-movflags", "+faststart",
                    str(tmp_video_path),
                ]
                res_v = _run_cmd(cmd_video, timeout=240)
                if res_v.returncode == 0 and tmp_video_path.is_file() and tmp_video_path.stat().st_size > 0:
                    os.replace(str(tmp_video_path), str(sliced_video_path))
                    sliced_video_ok = True
                    logger.info(
                        "Local slice '%s' ready via %s (CFR=%dfps, hdr=%s, [%.2fs..%.2fs])",
                        clip_id, enc, cfr_fps, is_hdr, slice_start, slice_end,
                    )
                    break
                last_err = res_v.stderr or f"exit {res_v.returncode}"
                logger.warning("Local slice video encode failed via %s (%s) — trying fallback", enc, last_err[:200])
            if sliced_video_ok:
                break

        if not sliced_video_ok:
            raise RuntimeError(f"FFmpeg local video slice failed for {clip_id}: {last_err}")

        # Slice & normalize audio track(s) to 48kHz stereo AAC atomically (or synthesize silence if 0 tracks)
        if not audio_tracks:
            cmd_audio = [
                ffmpeg_bin, "-y", "-loglevel", "error",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                "-t", f"{slice_duration:.3f}",
                "-c:a", "aac", "-b:a", "192k",
                str(tmp_audio_path),
            ]
        else:
            map_args = build_audio_map_args(audio_tracks, audio_track_mode)
            cmd_audio = [
                ffmpeg_bin, "-y", "-loglevel", "error",
                "-ss", f"{slice_start:.3f}",
                "-i", str(src_path),
                "-t", f"{slice_duration:.3f}",
                "-vn",
                *map_args,
                "-ac", "2", "-ar", "48000",
                "-c:a", "aac", "-b:a", "192k",
                str(tmp_audio_path),
            ]
        res_a = _run_cmd(cmd_audio, timeout=180)
        if res_a.returncode != 0 or not tmp_audio_path.is_file() or tmp_audio_path.stat().st_size == 0:
            raise RuntimeError(f"FFmpeg local audio slice failed for {clip_id}: {res_a.stderr}")
        os.replace(str(tmp_audio_path), str(sliced_audio_path))
    finally:
        for leftover in (tmp_video_path, tmp_audio_path):
            if leftover.exists():
                try:
                    leftover.unlink(missing_ok=True)
                except OSError:
                    pass

    return SlicedClip(
        clip_id=clip_id,
        video_path=str(sliced_video_path),
        audio_path=str(sliced_audio_path),
        source_start_sec=safe_start,
        source_end_sec=safe_end,
        slice_start_sec=slice_start,
        relative_start_sec=relative_start,
        relative_end_sec=relative_end,
        target_duration_sec=target_duration,
        total_slice_duration_sec=slice_duration,
    )
