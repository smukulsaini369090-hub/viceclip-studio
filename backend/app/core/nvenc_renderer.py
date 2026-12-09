"""
VICECLIP STUDIO — NVENC GPU Renderer & Dual-Hook A/B Exporter  (Pass 4 Stage E)
==================================================================================
Hardware-accelerated rendering pipeline engineered specifically for RTX 3050 (6 GB VRAM):
  1. NVIDIA `h264_nvenc` GPU encoding (1080x1920 @ 60fps, `-preset p4 -rc vbr -cq 19 -b:v 10M`).
  2. Safe Windows path escaping for FFmpeg `ass` filter (`ass='C\\:/...'` format).
  3. Automatic CPU fallback to `libx264` if NVENC sessions are exhausted or unsupported.
  4. Dual-Hook A/B Export: Automatically renders Variant A and Variant B with different
     curiosity hook banners for the #1 ranked clip.
  5. Shorts Cover Frame: Extracts high-contrast 1080x1920 thumbnail PNG at optimal timestamp.
  6. GPU lock orchestration via `VRAMManager.acquire_gpu(GPUStage.NVENC_RENDER)`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.core.ass_captions import generate_ass_file
from app.core.vram_manager import GPUStage, flush_gpu_memory, get_vram_manager
from app.db.models import TranscriptSegment

logger = logging.getLogger("viceclip.renderer")

_WIN_CREATE_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0


@dataclass
class RenderOutput:
    """Paths to rendered assets."""
    clip_id: str
    variant_a_path: str
    variant_b_path: Optional[str]
    cover_image_path: str
    duration_sec: float
    encoder_used: str


def _run_cmd(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    """Run subprocess silently on Windows."""
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=_WIN_CREATE_NO_WINDOW,
    )


def extract_cover_thumbnail_sync(
    video_path: str,
    output_png_path: str,
    timestamp_sec: float = 1.5,
) -> str:
    """Extracts a sharp 1080x1920 cover image for YouTube Shorts."""
    settings = get_settings()
    out_file = Path(output_png_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    safe_ts = max(0.1, float(timestamp_sec))

    cmd = [
        settings.ffmpeg_path, "-y", "-loglevel", "error",
        "-ss", f"{safe_ts:.3f}",
        "-i", str(Path(video_path).resolve()),
        "-frames:v", "1",
        "-q:v", "2",
        str(out_file),
    ]

    res = _run_cmd(cmd, timeout=30)
    if res.returncode != 0 or not out_file.is_file():
        logger.warning("Cover extraction failed: %s. Retrying at t=0.5s...", res.stderr)
        cmd[3] = "0.500"
        _run_cmd(cmd, timeout=30)

    return str(out_file)


def _build_encoder_args(encoder_name: str, target_fps: int) -> list[str]:
    """Return consistent FFmpeg video encoder CLI flags."""
    settings = get_settings()
    if encoder_name == "h264_nvenc":
        return [
            "-c:v", "h264_nvenc",
            "-preset", settings.nvenc_preset,
            "-rc", "vbr",
            "-cq", str(settings.nvenc_cq),
            "-b:v", settings.nvenc_bitrate,
            "-pix_fmt", "yuv420p",
            "-r", str(target_fps),
        ]
    return [
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-r", str(target_fps),
    ]


def render_dual_hook_single_pass_sync(
    input_video_path: str,
    input_audio_path: str,
    ass_a_path: str,
    ass_b_path: str,
    output_a_mp4_path: str,
    output_b_mp4_path: str,
    framing_filter_str: str,
    relative_start_sec: float,
    clip_duration_sec: float,
    encoder_name: str = "h264_nvenc",
    target_fps: int = 60,
) -> tuple[str, str, str]:
    """
    Encodes BOTH Dual-Hook Variant A and Variant B in a single FFmpeg pass,
    decoding and framing the 1080p stream once before branching ASS banners.
    Falls back automatically to sequential render_short_sync if concurrent
    NVENC sessions fail on driver limits.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path

    out_a = Path(output_a_mp4_path).resolve()
    out_b = Path(output_b_mp4_path).resolve()
    out_a.parent.mkdir(parents=True, exist_ok=True)
    out_b.parent.mkdir(parents=True, exist_ok=True)

    safe_ass_a = settings.ffmpeg_ass_path(ass_a_path)
    safe_ass_b = settings.ffmpeg_ass_path(ass_b_path)

    filter_complex = (
        f"{framing_filter_str};"
        f"[framed_v]trim=start={relative_start_sec:.3f}:duration={clip_duration_sec:.3f},"
        f"setpts=PTS-STARTPTS,split=2[v_a_in][v_b_in];"
        f"[v_a_in]ass={safe_ass_a}[vout_a];"
        f"[v_b_in]ass={safe_ass_b}[vout_b];"
        f"[1:a]atrim=start={relative_start_sec:.3f}:duration={clip_duration_sec:.3f},"
        f"asetpts=PTS-STARTPTS,asplit=2[aout_a][aout_b]"
    )

    enc_args_a = _build_encoder_args(encoder_name, target_fps)
    enc_args_b = _build_encoder_args(encoder_name, target_fps)

    cmd = [
        ffmpeg_bin, "-y", "-loglevel", "error", "-threads", "0",
        "-i", str(Path(input_video_path).resolve()),
        "-i", str(Path(input_audio_path).resolve()),
        "-filter_complex", filter_complex,
        "-map", "[vout_a]", "-map", "[aout_a]",
        *enc_args_a,
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(out_a),
        "-map", "[vout_b]", "-map", "[aout_b]",
        *enc_args_b,
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(out_b),
    ]

    logger.info("Executing single-pass Dual-Hook encode (%s) -> %s + %s", encoder_name, out_a.name, out_b.name)
    res = _run_cmd(cmd, timeout=420)
    if res.returncode == 0 and out_a.is_file() and out_b.is_file():
        logger.info(
            "Single-pass Dual-Hook complete: %s (%.1f MB) + %s (%.1f MB)",
            out_a.name, out_a.stat().st_size / (1024 * 1024),
            out_b.name, out_b.stat().st_size / (1024 * 1024),
        )
        return str(out_a), str(out_b), encoder_name

    logger.warning(
        "Single-pass Dual-Hook encode fell back (%d): %s — using sequential export",
        res.returncode, res.stderr,
    )
    path_a, actual_enc = render_short_sync(
        input_video_path, input_audio_path, ass_a_path, output_a_mp4_path,
        framing_filter_str, relative_start_sec, clip_duration_sec,
        encoder_name, target_fps,
    )
    path_b, _ = render_short_sync(
        input_video_path, input_audio_path, ass_b_path, output_b_mp4_path,
        framing_filter_str, relative_start_sec, clip_duration_sec,
        actual_enc, target_fps,
    )
    return path_a, path_b, actual_enc


def render_short_sync(
    input_video_path: str,
    input_audio_path: str,
    ass_subtitles_path: str,
    output_mp4_path: str,
    framing_filter_str: str,
    relative_start_sec: float,
    clip_duration_sec: float,
    encoder_name: str = "h264_nvenc",
    target_fps: int = 60,
) -> tuple[str, str]:
    """
    Renders a single 1080x1920 @ 60fps MP4 using FFmpeg.
    Returns: (output_path, actual_encoder_used)
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path

    out_file = Path(output_mp4_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    # Windows-safe path escaping for ASS subtitles filter:
    # Example: 'C\:/Users/mukul/Downloads/ViceClip-Studio/...'
    safe_ass_arg = settings.ffmpeg_ass_path(ass_subtitles_path)

    # Composite video filter chain:
    # [0:v] Framing Layout -> [framed_v] -> Trim relative pre-roll -> Burn ASS subtitles -> [vout]
    # Note: relative_start_sec cuts off the 1.5s pre-roll cleanly on an exact frame!
    filter_complex = (
        f"{framing_filter_str};"
        f"[framed_v]trim=start={relative_start_sec:.3f}:duration={clip_duration_sec:.3f},"
        f"setpts=PTS-STARTPTS,"
        f"ass={safe_ass_arg}[vout]"
    )

    # Audio filter chain: trim audio to exact clip bounds
    audio_filter = f"atrim=start={relative_start_sec:.3f}:duration={clip_duration_sec:.3f},asetpts=PTS-STARTPTS"

    # Configure video encoder flags using shared builder
    actual_encoder = encoder_name
    encoder_args = _build_encoder_args(encoder_name, target_fps)

    cmd = [
        ffmpeg_bin, "-y", "-loglevel", "error", "-threads", "0",
        "-i", str(Path(input_video_path).resolve()),
        "-i", str(Path(input_audio_path).resolve()),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "1:a",
        "-af", audio_filter,
        *encoder_args,
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_file),
    ]

    logger.info("Executing GPU encode (%s) -> %s", actual_encoder, out_file.name)
    res = _run_cmd(cmd, timeout=360)

    # Automatic fallback to libx264 if NVENC fails
    if res.returncode != 0:
        if actual_encoder == "h264_nvenc":
            logger.warning("h264_nvenc failed (%d): %s. Falling back to CPU libx264...", res.returncode, res.stderr)
            actual_encoder = "libx264"
            cmd_fallback = [
                ffmpeg_bin, "-y", "-loglevel", "error",
                "-i", str(Path(input_video_path).resolve()),
                "-i", str(Path(input_audio_path).resolve()),
                "-filter_complex", filter_complex,
                "-map", "[vout]",
                "-map", "1:a",
                "-af", audio_filter,
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-r", str(target_fps),
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(out_file),
            ]
            res_fb = _run_cmd(cmd_fallback, timeout=480)
            if res_fb.returncode != 0:
                raise RuntimeError(f"FFmpeg render failed with both NVENC and libx264: {res_fb.stderr}")
        else:
            raise RuntimeError(f"FFmpeg render failed: {res.stderr}")

    logger.info("Render complete: %s (%.1f MB, encoder=%s)", out_file.name, out_file.stat().st_size / (1024 * 1024), actual_encoder)
    return str(out_file), actual_encoder


async def export_clip_with_dual_hook(
    clip_id: str,
    input_video_path: str,
    input_audio_path: str,
    framing_filter_str: str,
    relative_start_sec: float,
    clip_duration_sec: float,
    segments: list[TranscriptSegment],
    output_dir: str,
    top_banner_text_a: str,
    top_banner_text_b: str = "",
    caption_theme: str = "vice_city_neon",
    enable_dual_hook: bool = True,
    best_cover_sec: float = 1.5,
) -> RenderOutput:
    """
    Renders Variant A, optional Variant B (for Dual-Hook A/B testing),
    and the high-contrast Shorts cover thumbnail PNG.
    """
    settings = get_settings()
    mgr = get_vram_manager()

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    variant_a_mp4 = str(out_dir / f"{clip_id}_variant_A.mp4")
    variant_b_mp4 = str(out_dir / f"{clip_id}_variant_B.mp4") if (enable_dual_hook and top_banner_text_b) else None
    cover_png = str(out_dir / f"{clip_id}_cover.png")

    # Generate ASS subtitle files
    ass_a = generate_ass_file(
        segments=segments,
        output_ass_path=str(out_dir / f"{clip_id}_subs_a.ass"),
        top_banner_text=top_banner_text_a,
        theme_name=caption_theme,
    )

    ass_b: Optional[str] = None
    if variant_b_mp4:
        ass_b = generate_ass_file(
            segments=segments,
            output_ass_path=str(out_dir / f"{clip_id}_subs_b.ass"),
            top_banner_text=top_banner_text_b,
            theme_name=caption_theme,
        )

    encoder_choice = settings.encoder  # h264_nvenc if supported, else libx264
    final_encoder = encoder_choice

    async with mgr.acquire_gpu(GPUStage.NVENC_RENDER):
        loop = asyncio.get_running_loop()

        if variant_b_mp4 and ass_b:
            _, _, final_encoder = await loop.run_in_executor(
                None,
                render_dual_hook_single_pass_sync,
                input_video_path,
                input_audio_path,
                ass_a,
                ass_b,
                variant_a_mp4,
                variant_b_mp4,
                framing_filter_str,
                relative_start_sec,
                clip_duration_sec,
                encoder_choice,
                settings.target_fps,
            )
        else:
            _, final_encoder = await loop.run_in_executor(
                None,
                render_short_sync,
                input_video_path,
                input_audio_path,
                ass_a,
                variant_a_mp4,
                framing_filter_str,
                relative_start_sec,
                clip_duration_sec,
                encoder_choice,
                settings.target_fps,
            )

        # Extract Cover PNG from Variant A with safe timestamp bounds
        safe_cover_ts = max(0.1, min(best_cover_sec, max(0.2, clip_duration_sec - 0.3)))
        await loop.run_in_executor(
            None,
            extract_cover_thumbnail_sync,
            variant_a_mp4,
            cover_png,
            safe_cover_ts,
        )

        flush_gpu_memory()

    return RenderOutput(
        clip_id=clip_id,
        variant_a_path=variant_a_mp4,
        variant_b_path=variant_b_mp4,
        cover_image_path=cover_png,
        duration_sec=clip_duration_sec,
        encoder_used=final_encoder,
    )
