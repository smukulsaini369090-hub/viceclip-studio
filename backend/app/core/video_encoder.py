"""
VICECLIP STUDIO — Universal Hardware Video Encoder Engine
===========================================================
Unified FFmpeg H.264 encoder builder & automatic runtime fallback ladder shared by:
  • Pass 3 local/fallback slicing (`slicer.py`)
  • Pass 4 final 1080x1920 vertical rendering (`nvenc_renderer.py`)

Supports verified encoders across Windows, macOS, and Linux/Docker:
  - `h264_nvenc` (NVIDIA CUDA GPUs)
  - `h264_videotoolbox` (Apple Silicon M1–M4 & Intel Macs — NO `-crf`/`-cq`)
  - `h264_qsv` (Intel Iris Xe / UHD / Arc — `nv12`, crash-safe flags)
  - `h264_amf` (AMD Radeon discrete & iGPU)
  - `h264_vaapi` (Linux DRM render node + `format=nv12,hwupload`)
  - `libx264` (Universal guaranteed CPU floor)
"""

from __future__ import annotations

import logging
from typing import Callable, Optional, Sequence

logger = logging.getLogger("viceclip.encoder")

_HW_ENCODER_NAMES: frozenset[str] = frozenset(
    {"h264_nvenc", "h264_videotoolbox", "h264_qsv", "h264_amf", "h264_vaapi"}
)

ENCODER_LABELS: dict[str, str] = {
    "h264_nvenc": "NVENC",
    "h264_videotoolbox": "VideoToolbox",
    "h264_qsv": "QuickSync",
    "h264_amf": "AMF",
    "h264_vaapi": "VAAPI",
    "libx264": "libx264",
}

NoticeCallback = Optional[Callable[[str], None]]


def encoder_display_name(encoder_name: str) -> str:
    return ENCODER_LABELS.get(encoder_name, encoder_name)


def is_hardware_encoder(encoder_name: str) -> bool:
    return encoder_name in _HW_ENCODER_NAMES


def build_encoder_ladder(
    requested_encoder: str,
    verified_encoders: Optional[Sequence[str]] = None,
) -> list[str]:
    """
    Build deduplicated runtime fallback ladder starting with `requested_encoder`,
    stepping through remaining verified hardware encoders, always ending in `libx264`.
    """
    ladder: list[str] = []
    primary = (requested_encoder or "libx264").strip()
    if primary:
        ladder.append(primary)
    for enc in verified_encoders or ():
        clean = (enc or "").strip()
        if clean and clean not in ladder:
            ladder.append(clean)
    if "libx264" not in ladder:
        ladder.append("libx264")
    return ladder


def build_vaapi_pre_input_args(encoder_name: str, vaapi_device: Optional[str] = None) -> list[str]:
    """Return `-vaapi_device ...` pre-input flags when using `h264_vaapi`."""
    if encoder_name == "h264_vaapi":
        return ["-vaapi_device", vaapi_device or "/dev/dri/renderD128"]
    return []


def build_encoder_filter_suffix(encoder_name: str) -> str:
    """Return any encoder-required pixel format / upload filter suffix (no leading comma)."""
    if encoder_name == "h264_vaapi":
        return "format=nv12,hwupload"
    if encoder_name == "h264_qsv":
        return "format=nv12"
    return ""


def build_encoder_args(
    encoder_name: str,
    target_fps: int = 60,
    *,
    performance_mode: str = "auto",
    nvenc_preset: str = "p4",
    nvenc_cq: int = 21,
    safe_cpu_threads: int = 0,
    purpose: str = "render",
    include_r_flag: bool = True,
) -> list[str]:
    """
    Return valid, battle-tested FFmpeg video encoder CLI flags for each supported H.264 encoder.
    """
    mode = (performance_mode or "auto").strip().lower()
    is_slice = purpose == "slice"
    r_args = ["-r", str(max(24, min(120, int(target_fps))))] if include_r_flag else []

    if encoder_name == "h264_nvenc":
        if is_slice:
            preset = "p3"
            cq_val = 19
            rate_args = ["-rc", "vbr", "-cq", str(cq_val)]
        else:
            preset = "p5" if mode == "quality" else ("p3" if mode == "eco" else nvenc_preset)
            cq_val = 19 if mode == "quality" else (24 if mode == "eco" else max(21, int(nvenc_cq)))
            rate_args = ["-rc", "vbr", "-cq", str(cq_val), "-b:v", "8M", "-maxrate", "11M", "-bufsize", "16M"]
        return [
            "-c:v", "h264_nvenc",
            "-preset", preset,
            *rate_args,
            "-pix_fmt", "yuv420p",
            *r_args,
        ]

    if encoder_name == "h264_videotoolbox":
        # VideoToolbox rejects -crf / -cq; use bitrate + high profile + allow_sw + bt709 tags
        bitrate = "10M" if mode == "quality" else ("6M" if mode == "eco" else "8M")
        maxrate = "13M" if mode == "quality" else ("8M" if mode == "eco" else "11M")
        bufsize = "18M" if mode == "quality" else ("12M" if mode == "eco" else "16M")
        return [
            "-c:v", "h264_videotoolbox",
            "-profile:v", "high",
            "-b:v", bitrate,
            "-maxrate", maxrate,
            "-bufsize", bufsize,
            "-pix_fmt", "yuv420p",
            "-allow_sw", "1",
            "-realtime", "0",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-colorspace", "bt709",
            *r_args,
        ]

    if encoder_name == "h264_qsv":
        # Intel Iris Xe / UHD / Arc — omit lookahead flags that crash older drivers
        qsv_preset = "medium" if mode == "quality" else ("veryfast" if mode == "eco" else "fast")
        gq = 20 if (is_slice or mode == "quality") else (24 if mode == "eco" else 22)
        return [
            "-c:v", "h264_qsv",
            "-preset", qsv_preset,
            "-global_quality", str(gq),
            "-pix_fmt", "nv12",
            *r_args,
        ]

    if encoder_name == "h264_amf":
        amf_quality = "quality" if mode == "quality" else ("speed" if mode == "eco" else "balanced")
        qp_i = 19 if (is_slice or mode == "quality") else (23 if mode == "eco" else 21)
        qp_p = qp_i + 1
        return [
            "-c:v", "h264_amf",
            "-quality", amf_quality,
            "-rc", "cqp",
            "-qp_i", str(qp_i),
            "-qp_p", str(qp_p),
            "-pix_fmt", "yuv420p",
            *r_args,
        ]

    if encoder_name == "h264_vaapi":
        qp = 20 if (is_slice or mode == "quality") else (24 if mode == "eco" else 22)
        return [
            "-c:v", "h264_vaapi",
            "-qp", str(qp),
            *r_args,
        ]

    # Universal CPU fallback: libx264 (veryfast default ensures responsive laptops & CI parity)
    x264_preset = "faster" if mode == "quality" else ("superfast" if mode == "eco" else "veryfast")
    crf = "18" if is_slice else ("19" if mode == "quality" else ("23" if mode == "eco" else "20"))
    thread_args = ["-threads", str(safe_cpu_threads)] if safe_cpu_threads > 0 else []
    return [
        "-c:v", "libx264",
        "-preset", x264_preset,
        "-crf", crf,
        *thread_args,
        "-pix_fmt", "yuv420p",
        *r_args,
    ]
