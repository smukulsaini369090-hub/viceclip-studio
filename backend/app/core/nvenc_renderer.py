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
    """Run subprocess silently at polite OS priority with process-tree cleanup."""
    from app.core.proc_utils import run_subprocess_safe

    return run_subprocess_safe(cmd, timeout=timeout, low_priority=True)


def extract_cover_thumbnail_sync(
    video_path: str,
    output_png_path: str,
    timestamp_sec: float = 1.5,
    cover_title: str = "",
    is_split_screen: bool = False,
) -> str:
    """Extracts a sharp 1080x1920 High-CTR cover image via Laplacian sharpness scoring + CTR badge."""
    settings = get_settings()
    resolved_video = str(Path(video_path).resolve())
    out_file = Path(output_png_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    safe_ts = max(0.15, float(timestamp_sec))

    # Tier-2 upgrade: evaluate 5 candidate frames around timestamp_sec via OpenCV Laplacian variance
    extracted_sharp = False
    try:
        import cv2
        from PIL import Image

        cap = cv2.VideoCapture(resolved_video)
        try:
            if cap.isOpened():
                fps = cap.get(cv2.CAP_PROP_FPS) or 60.0
                if fps <= 0 or not (fps == fps):
                    fps = 60.0
                total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                dur = (total_frames / fps) if total_frames > 0 else max(safe_ts + 1.0, 3.0)
                candidates_t = [
                    max(0.15, min(max(0.20, dur - 0.15), safe_ts + offset))
                    for offset in (-0.60, -0.30, 0.0, 0.30, 0.60)
                ]
                best_score = -1.0
                best_frame = None
                for ct in candidates_t:
                    cap.set(cv2.CAP_PROP_POS_MSEC, ct * 1000.0)
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        continue
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
                    if sharpness > best_score:
                        best_score = sharpness
                        best_frame = frame
                if best_frame is not None:
                    Image.fromarray(cv2.cvtColor(best_frame, cv2.COLOR_BGR2RGB)).save(out_file, format="PNG")
                    extracted_sharp = out_file.is_file()
                    logger.info("Laplacian sharpest cover selected (score=%.1f around %.2fs)", best_score, safe_ts)
        finally:
            cap.release()
    except Exception as exc:
        logger.debug("Laplacian cover scoring fallback to single-frame FFmpeg: %s", exc)

    if not extracted_sharp:
        cmd = [
            settings.ffmpeg_path, "-y", "-loglevel", "error",
            "-ss", f"{safe_ts:.3f}",
            "-i", resolved_video,
            "-frames:v", "1",
            "-q:v", "2",
            str(out_file),
        ]

        res = _run_cmd(cmd, timeout=30)
        if res.returncode != 0 or not out_file.is_file():
            logger.warning("Cover extraction failed: %s. Retrying at t=0.5s...", res.stderr)
            retry_cmd = [
                settings.ffmpeg_path, "-y", "-loglevel", "error",
                "-ss", "0.500",
                "-i", resolved_video,
                "-frames:v", "1",
                "-q:v", "2",
                str(out_file),
            ]
            _run_cmd(retry_cmd, timeout=30)

    # Subtle high-contrast CTR cover title badge when title is supplied
    if cover_title and cover_title.strip() and out_file.is_file():
        try:
            from PIL import Image, ImageDraw, ImageFont

            img = Image.open(out_file).convert("RGBA")
            overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            text = cover_title.strip().upper()[:54]
            font = None
            for font_path in (
                "C:/Windows/Fonts/ariblk.ttf",
                "C:/Windows/Fonts/impact.ttf",
                "C:/Windows/Fonts/segoeuib.ttf",
                "/System/Library/Fonts/Supplemental/Arial Black.ttf",
                "/System/Library/Fonts/Supplemental/Impact.ttf",
                "/Library/Fonts/Arial Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            ):
                if os.path.isfile(font_path):
                    font = ImageFont.truetype(font_path, 48)
                    break
            if font is None:
                font = ImageFont.load_default()

            # Word-wrap cleanly across max 2 lines
            words = text.split()
            lines: list[str] = []
            cur: list[str] = []
            for w in words:
                cand = " ".join(cur + [w])
                if cur and len(cand) > 22 and len(lines) == 0:
                    lines.append(" ".join(cur))
                    cur = [w]
                else:
                    cur.append(w)
            if cur:
                lines.append(" ".join(cur))
            wrapped = "\n".join(lines[:2])

            bbox = draw.multiline_textbbox((0, 0), wrapped, font=font, align="center", spacing=10)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            cx = img.width // 2
            top_y = (int(img.height * 0.35) - th // 2) if is_split_screen else 190
            pad_x, pad_y = 36, 26
            box_rect = [
                max(28, cx - tw // 2 - pad_x),
                top_y - pad_y,
                min(img.width - 28, cx + tw // 2 + pad_x),
                top_y + th + pad_y,
            ]
            draw.rounded_rectangle(box_rect, radius=20, fill=(11, 12, 14, 225), outline=(245, 158, 11, 245), width=4)
            draw.multiline_text(
                (cx - tw // 2 - bbox[0], top_y - bbox[1]),
                wrapped,
                font=font,
                fill=(255, 234, 0, 255),
                align="center",
                spacing=10,
            )
            composited = Image.alpha_composite(img, overlay).convert("RGB")
            composited.save(out_file, format="PNG")
        except Exception as exc:
            logger.debug("Cover title badge skipped: %s", exc)

    return str(out_file)


def _build_pre_trim_stage(
    relative_start_sec: float,
    clip_duration_sec: float,
    keep_intervals: Optional[list] = None,
    crossfade_sec: float = 0.020,
    target_fps: int = 60,
) -> str:
    """
    Pre-trim [0:v] -> [v_trimmed] BEFORE dynamic framing so pan expressions start at t=0
    and dead-air KeepIntervals concatenate without intermediate MP4 re-encodes.
    """
    dur = max(0.2, clip_duration_sec)
    if keep_intervals and len(keep_intervals) > 1:
        parts: list[str] = []
        concat_inputs: list[str] = []
        n = len(keep_intervals)
        for idx, k in enumerate(keep_intervals):
            k_start = float(getattr(k, "start", 0.0))
            k_end = float(getattr(k, "end", k_start + 0.2))
            v_end = max(k_start + 0.04, k_end - crossfade_sec) if idx < n - 1 else max(k_start + 0.04, k_end)
            parts.append(f"[0:v]trim=start={k_start:.3f}:end={v_end:.3f},setpts=PTS-STARTPTS[kv{idx}]")
            concat_inputs.append(f"[kv{idx}]")
        parts.append(f"{''.join(concat_inputs)}concat=n={n}:v=1:a=0,fps={target_fps},setpts=PTS-STARTPTS[v_trimmed]")
        return ";".join(parts)

    if keep_intervals and len(keep_intervals) == 1:
        k0 = keep_intervals[0]
        s0 = float(getattr(k0, "start", relative_start_sec))
        e0 = max(s0 + 0.2, float(getattr(k0, "end", s0 + dur)))
        return f"[0:v]trim=start={s0:.3f}:end={e0:.3f},fps={target_fps},setpts=PTS-STARTPTS[v_trimmed]"

    return f"[0:v]trim=start={relative_start_sec:.3f}:duration={dur:.3f},fps={target_fps},setpts=PTS-STARTPTS[v_trimmed]"


def _build_video_fx_and_bar_stage(
    framing_filter_str: str,
    relative_start_sec: float,
    clip_duration_sec: float,
    post_fx_filter_str: str = "",
    enable_retention_bar: bool = True,
    target_fps: int = 60,
    width: int = 1080,
    keep_intervals: Optional[list] = None,
) -> str:
    """Assemble [0:v] pre-trim -> [v_trimmed] -> framing -> OLED/zoom FX -> retention bar -> `[v_pre_ass]`."""
    dur = max(0.2, clip_duration_sec)
    pre_trim = _build_pre_trim_stage(
        relative_start_sec=relative_start_sec,
        clip_duration_sec=dur,
        keep_intervals=keep_intervals,
        target_fps=target_fps,
    )
    normalized_framing = framing_filter_str.strip()
    if "[0:v]" in normalized_framing:
        normalized_framing = normalized_framing.replace("[0:v]", "[v_trimmed]")

    has_fx = bool(post_fx_filter_str and post_fx_filter_str.strip() not in ("", "null"))
    fx_chain = post_fx_filter_str.strip() if has_fx else "null"
    core = f"{pre_trim};{normalized_framing};[framed_v]{fx_chain}"

    if enable_retention_bar:
        return (
            f"{core}[v_fx];"
            f"color=c=#F59E0B:s={width}x5:d={dur:.3f}:r={target_fps}[rbar];"
            f"[v_fx][rbar]overlay=x='-W+(W*min(t,{dur:.3f})/{dur:.3f})':y=0:shortest=1[v_pre_ass]"
        )
    return f"{core}[v_pre_ass]"


def _build_audio_trim_stage(
    relative_start_sec: float,
    clip_duration_sec: float,
    enable_loop_bridge: bool = True,
) -> str:
    """Trim clip audio cleanly to 48kHz stereo with optional smooth loop-bridge fade tails."""
    dur = max(0.2, clip_duration_sec)
    fade_out_start = max(0.05, dur - 0.060)
    fades = (
        f",afade=t=in:st=0:d=0.020,afade=t=out:st={fade_out_start:.3f}:d=0.060"
        if enable_loop_bridge
        else ""
    )
    return (
        f"atrim=start={relative_start_sec:.3f}:duration={dur:.3f},"
        f"asetpts=PTS-STARTPTS,aresample=48000{fades}"
    )


def _emit_encoder_fallback_notice(failed_enc: str, next_enc: str) -> None:
    """Log and emit non-blocking SSE notice when seamlessly stepping down the encoder ladder."""
    from app.core.video_encoder import encoder_display_name

    msg = (
        f"Hardware encoder ({encoder_display_name(failed_enc)}) busy/unsupported "
        f"— switching seamlessly to {encoder_display_name(next_enc)}"
    )
    logger.warning(msg)
    try:
        from app.api.telemetry import broadcast_telemetry_sync

        broadcast_telemetry_sync(
            {
                "stage": "encoder_fallback",
                "stage_label": f"Switching to {encoder_display_name(next_enc)}",
                "progress_pct": 92.0,
                "log_message": msg,
            }
        )
    except Exception:
        pass


def _build_encoder_args(encoder_name: str, target_fps: int) -> list[str]:
    """Return consistent FFmpeg video encoder CLI flags across NVENC, VideoToolbox, QSV, AMF, VAAPI, and libx264."""
    from app.core.video_encoder import build_encoder_args

    settings = get_settings()
    hp = settings.hardware_profile_dict
    safe_threads = int(hp.get("safe_cpu_threads") or 0)
    return build_encoder_args(
        encoder_name,
        target_fps,
        performance_mode=settings.performance_mode,
        nvenc_preset=settings.nvenc_preset,
        nvenc_cq=settings.nvenc_cq,
        safe_cpu_threads=safe_threads,
        purpose="render",
    )


def _verify_mp4_decodable(mp4_path: Path, ffmpeg_bin: str) -> bool:
    """Quick header + 0.5s frame decode sanity gate so malformed MP4 moov atoms never ship."""
    if not mp4_path.is_file() or mp4_path.stat().st_size < 4096:
        return False
    res = _run_cmd(
        [ffmpeg_bin, "-v", "error", "-i", str(mp4_path), "-t", "0.5", "-f", "null", "-"],
        timeout=30,
    )
    if res.returncode != 0:
        return False
    err = res.stderr or ""
    return "Invalid NAL" not in err and "moov atom not found" not in err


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
    post_fx_filter_str: str = "",
    enable_retention_bar: bool = True,
    enable_loop_bridge: bool = True,
    keep_intervals: Optional[list] = None,
    audio_rel_start_sec: Optional[float] = None,
) -> tuple[str, str, str]:
    """
    Encodes BOTH Dual-Hook Variant A and Variant B in a single FFmpeg pass,
    pre-trimming and framing once before branching ASS banners.
    Falls back automatically to sequential render_short_sync if concurrent
    NVENC sessions fail on driver limits.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path

    out_a = Path(output_a_mp4_path).resolve()
    out_b = Path(output_b_mp4_path).resolve()
    out_a.parent.mkdir(parents=True, exist_ok=True)
    out_b.parent.mkdir(parents=True, exist_ok=True)
    tmp_a = out_a.with_name(f"{out_a.stem}_tmp.mp4")
    tmp_b = out_b.with_name(f"{out_b.stem}_tmp.mp4")
    for stale in (tmp_a, tmp_b):
        if stale.exists():
            stale.unlink()

    safe_ass_a = settings.ffmpeg_ass_path(ass_a_path)
    safe_ass_b = settings.ffmpeg_ass_path(ass_b_path)
    audio_start = relative_start_sec if audio_rel_start_sec is None else max(0.0, float(audio_rel_start_sec))

    video_stage = _build_video_fx_and_bar_stage(
        framing_filter_str=framing_filter_str,
        relative_start_sec=relative_start_sec,
        clip_duration_sec=clip_duration_sec,
        post_fx_filter_str=post_fx_filter_str,
        enable_retention_bar=enable_retention_bar,
        target_fps=target_fps,
        keep_intervals=keep_intervals,
    )
    audio_stage = _build_audio_trim_stage(
        relative_start_sec=audio_start,
        clip_duration_sec=clip_duration_sec,
        enable_loop_bridge=enable_loop_bridge,
    )

    from app.core.video_encoder import build_encoder_filter_suffix, build_vaapi_pre_input_args

    hp = settings.hardware_profile_dict
    vaapi_dev = hp.get("vaapi_device")
    enc_suffix = build_encoder_filter_suffix(encoder_name)
    pre_args = build_vaapi_pre_input_args(encoder_name, vaapi_dev)
    # Pin explicit BT.709 color parameters inside the filtergraph so H.264 VUI & MP4 colr boxes always match
    setparams_bt709 = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
    ass_suffix = f",{setparams_bt709},{enc_suffix}" if enc_suffix else f",{setparams_bt709}"
    safe_threads = int(hp.get("safe_cpu_threads") or 0)
    thread_flag = str(safe_threads) if safe_threads > 0 else "0"

    filter_complex = (
        f"{video_stage};"
        f"[v_pre_ass]split=2[v_a_in][v_b_in];"
        f"[v_a_in]ass={safe_ass_a}{ass_suffix}[vout_a];"
        f"[v_b_in]ass={safe_ass_b}{ass_suffix}[vout_b];"
        f"[1:a]{audio_stage},asplit=2[aout_a][aout_b]"
    )

    enc_args_a = _build_encoder_args(encoder_name, target_fps)
    enc_args_b = _build_encoder_args(encoder_name, target_fps)

    sdr_color_tags = [
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-colorspace", "bt709",
        "-color_range", "tv",
    ]

    cmd = [
        ffmpeg_bin, "-y", "-loglevel", "error", "-threads", thread_flag,
        *pre_args,
        "-i", str(Path(input_video_path).resolve()),
        "-i", str(Path(input_audio_path).resolve()),
        "-filter_complex", filter_complex,
        "-map", "[vout_a]", "-map", "[aout_a]",
        "-map_metadata", "-1",
        *enc_args_a,
        *sdr_color_tags,
        "-ac", "2", "-ar", "48000", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(tmp_a),
        "-map", "[vout_b]", "-map", "[aout_b]",
        "-map_metadata", "-1",
        *enc_args_b,
        *sdr_color_tags,
        "-ac", "2", "-ar", "48000", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(tmp_b),
    ]

    logger.info("Executing single-pass Dual-Hook encode (%s) -> %s + %s", encoder_name, out_a.name, out_b.name)
    res = _run_cmd(cmd, timeout=420)
    if (
        res.returncode == 0
        and _verify_mp4_decodable(tmp_a, ffmpeg_bin)
        and _verify_mp4_decodable(tmp_b, ffmpeg_bin)
    ):
        os.replace(tmp_a, out_a)
        os.replace(tmp_b, out_b)
        logger.info(
            "Single-pass Dual-Hook complete: %s (%.1f MB) + %s (%.1f MB)",
            out_a.name, out_a.stat().st_size / (1024 * 1024),
            out_b.name, out_b.stat().st_size / (1024 * 1024),
        )
        return str(out_a), str(out_b), encoder_name

    for stale in (tmp_a, tmp_b):
        if stale.exists():
            stale.unlink()

    from app.core.video_encoder import is_hardware_encoder
    from app.core.vram_manager import is_cuda_oom_error

    err_lower = (res.stderr or "").lower()
    logger.warning(
        "Single-pass Dual-Hook encode fell back (%d): %s — using sequential export",
        res.returncode, res.stderr,
    )
    hw_driver_error = is_hardware_encoder(encoder_name) and (
        is_cuda_oom_error(RuntimeError(res.stderr or ""))
        or any(tok in err_lower for tok in ("nvenc", "qsv", "amf", "videotoolbox", "vaapi", "encoder", "init failed", "device"))
    )
    seq_encoder = "libx264" if hw_driver_error else encoder_name
    if seq_encoder != encoder_name:
        _emit_encoder_fallback_notice(encoder_name, seq_encoder)
    path_a, actual_enc = render_short_sync(
        input_video_path, input_audio_path, ass_a_path, output_a_mp4_path,
        framing_filter_str, relative_start_sec, clip_duration_sec,
        seq_encoder, target_fps, post_fx_filter_str, enable_retention_bar, enable_loop_bridge,
        keep_intervals, audio_start,
    )
    path_b, _ = render_short_sync(
        input_video_path, input_audio_path, ass_b_path, output_b_mp4_path,
        framing_filter_str, relative_start_sec, clip_duration_sec,
        actual_enc, target_fps, post_fx_filter_str, enable_retention_bar, enable_loop_bridge,
        keep_intervals, audio_start,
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
    post_fx_filter_str: str = "",
    enable_retention_bar: bool = True,
    enable_loop_bridge: bool = True,
    keep_intervals: Optional[list] = None,
    audio_rel_start_sec: Optional[float] = None,
) -> tuple[str, str]:
    """
    Renders a single 1080x1920 @ 60fps MP4 using FFmpeg with metadata wash (-map_metadata -1).
    Returns: (output_path, actual_encoder_used)
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path

    out_file = Path(output_mp4_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = out_file.with_name(f"{out_file.stem}_tmp.mp4")
    if tmp_file.exists():
        tmp_file.unlink()

    safe_ass_arg = settings.ffmpeg_ass_path(ass_subtitles_path)
    audio_start = relative_start_sec if audio_rel_start_sec is None else max(0.0, float(audio_rel_start_sec))

    video_stage = _build_video_fx_and_bar_stage(
        framing_filter_str=framing_filter_str,
        relative_start_sec=relative_start_sec,
        clip_duration_sec=clip_duration_sec,
        post_fx_filter_str=post_fx_filter_str,
        enable_retention_bar=enable_retention_bar,
        target_fps=target_fps,
        keep_intervals=keep_intervals,
    )
    audio_filter = _build_audio_trim_stage(
        relative_start_sec=audio_start,
        clip_duration_sec=clip_duration_sec,
        enable_loop_bridge=enable_loop_bridge,
    )

    from app.core.video_encoder import (
        build_encoder_args,
        build_encoder_filter_suffix,
        build_encoder_ladder,
        build_vaapi_pre_input_args,
    )

    hp = settings.hardware_profile_dict
    vaapi_dev = hp.get("vaapi_device")
    safe_threads = int(hp.get("safe_cpu_threads") or 0)
    thread_flag = str(safe_threads) if safe_threads > 0 else "0"
    verified_pool = settings.verified_encoders if encoder_name in settings.verified_encoders else ["libx264"]
    ladder = build_encoder_ladder(encoder_name, verified_pool)

    last_err = ""
    last_code = -1
    for idx, candidate_enc in enumerate(ladder):
        if tmp_file.exists():
            tmp_file.unlink()
        enc_suffix = build_encoder_filter_suffix(candidate_enc)
        setparams_bt709 = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
        ass_suffix = f",{setparams_bt709},{enc_suffix}" if enc_suffix else f",{setparams_bt709}"
        filter_complex = f"{video_stage};[v_pre_ass]ass={safe_ass_arg}{ass_suffix}[vout]"
        pre_args = build_vaapi_pre_input_args(candidate_enc, vaapi_dev)

        if idx == 0:
            encoder_args = _build_encoder_args(candidate_enc, target_fps)
        elif candidate_enc == "libx264":
            encoder_args = build_encoder_args(
                "libx264",
                target_fps,
                performance_mode="balanced",
                safe_cpu_threads=safe_threads,
                purpose="render",
            )
        else:
            encoder_args = _build_encoder_args(candidate_enc, target_fps)

        sdr_color_tags = [
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-colorspace", "bt709",
            "-color_range", "tv",
        ]
        cmd = [
            ffmpeg_bin, "-y", "-loglevel", "error", "-threads", thread_flag,
            *pre_args,
            "-i", str(Path(input_video_path).resolve()),
            "-i", str(Path(input_audio_path).resolve()),
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-map", "1:a",
            "-map_metadata", "-1",
            "-af", audio_filter,
            *encoder_args,
            *sdr_color_tags,
            "-ac", "2", "-ar", "48000",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(tmp_file),
        ]

        logger.info("Executing encode (%s) -> %s", candidate_enc, out_file.name)
        res = _run_cmd(cmd, timeout=480 if candidate_enc == "libx264" else 360)
        if res.returncode == 0 and _verify_mp4_decodable(tmp_file, ffmpeg_bin):
            os.replace(tmp_file, out_file)
            logger.info(
                "Render complete: %s (%.1f MB, encoder=%s)",
                out_file.name,
                out_file.stat().st_size / (1024 * 1024),
                candidate_enc,
            )
            return str(out_file), candidate_enc

        last_code = res.returncode
        last_err = res.stderr or f"exit {res.returncode}"
        if tmp_file.exists():
            tmp_file.unlink()
        if idx + 1 < len(ladder):
            next_enc = ladder[idx + 1]
            _emit_encoder_fallback_notice(candidate_enc, next_enc)

    raise RuntimeError(f"FFmpeg render failed across encoder ladder {ladder} (last exit {last_code}): {last_err}")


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
    post_fx_filter_str: str = "",
    enable_retention_bar: bool = True,
    enable_loop_bridge: bool = True,
    cover_title: str = "",
    is_split_screen: bool = False,
    keep_intervals: Optional[list] = None,
    audio_rel_start_sec: Optional[float] = None,
    words_per_phrase: int = 3,
) -> RenderOutput:
    """
    Renders Variant A, optional Variant B (for Dual-Hook A/B testing),
    and the High-CTR Shorts cover thumbnail PNG.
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
        words_per_phrase=words_per_phrase,
        is_split_screen=is_split_screen,
    )

    ass_b: Optional[str] = None
    if variant_b_mp4:
        ass_b = generate_ass_file(
            segments=segments,
            output_ass_path=str(out_dir / f"{clip_id}_subs_b.ass"),
            top_banner_text=top_banner_text_b,
            theme_name=caption_theme,
            words_per_phrase=words_per_phrase,
            is_split_screen=is_split_screen,
        )

    hp = settings.hardware_profile_dict
    profile_max_fps = int(hp.get("max_fps") or 60)
    render_fps = min(int(settings.target_fps), profile_max_fps)
    if hp.get("smart_30fps_cap") and render_fps > 30:
        render_fps = 30

    encoder_choice = settings.encoder  # verified best encoder on this host (ends with libx264)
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
                render_fps,
                post_fx_filter_str,
                enable_retention_bar,
                enable_loop_bridge,
                keep_intervals,
                audio_rel_start_sec,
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
                render_fps,
                post_fx_filter_str,
                enable_retention_bar,
                enable_loop_bridge,
                keep_intervals,
                audio_rel_start_sec,
            )

        # Extract Cover PNG from Variant A with safe timestamp bounds + CTR headline badge
        safe_cover_ts = max(0.1, min(float(best_cover_sec or 1.5), max(0.2, clip_duration_sec - 0.3)))
        await loop.run_in_executor(
            None,
            extract_cover_thumbnail_sync,
            variant_a_mp4,
            cover_png,
            safe_cover_ts,
            cover_title or top_banner_text_a,
            is_split_screen,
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
