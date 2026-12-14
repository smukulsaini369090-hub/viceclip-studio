"""
VICECLIP STUDIO — God-Mode Easter-Egg Auto-Zoom  (Pass 4 Stage C)
==================================================================
Identifies hidden GTA 6 details and generates smooth 1.3x zoom callouts:
  1. Extracts 2 keyframes at the Easter-egg timestamp.
  2. Queries Gemini Vision (`gemini-4-neon` / fast model) with the image to detect
     normalized (x, y, w, h) coordinates of the hidden object or secret.
  3. Safe fallback: If Vision API is unavailable or in Manual mode, defaults to
     high-salience center-detail coordinates.
  4. Compiles smooth FFmpeg `zoompan` filter with a 3-second animated neon cyan/pink
     callout highlight box.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.config import get_settings

logger = logging.getLogger("viceclip.vision_zoom")

_WIN_CREATE_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0


@dataclass
class ZoomTarget:
    """Normalized coordinates of an Easter egg detail [0.0 - 1.0]."""
    x: float
    y: float
    w: float
    h: float
    description: str
    zoom_start_sec: float
    zoom_duration_sec: float = 3.0


def _run_cmd(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    """Run subprocess silently on Windows with process-tree cleanup."""
    from app.core.proc_utils import run_subprocess_safe

    return run_subprocess_safe(cmd, timeout=timeout)


def extract_keyframe_sync(
    video_path: str,
    timestamp_sec: float,
    output_image_path: str,
) -> str:
    """Extracts a single high-quality PNG keyframe at the target timestamp."""
    settings = get_settings()
    out_file = Path(output_image_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        settings.ffmpeg_path, "-y", "-loglevel", "error",
        "-ss", f"{timestamp_sec:.3f}",
        "-i", str(Path(video_path).resolve()),
        "-frames:v", "1",
        "-q:v", "2",
        str(out_file),
    ]

    res = _run_cmd(cmd)
    if res.returncode != 0 or not out_file.is_file():
        raise RuntimeError(f"Keyframe extraction failed at {timestamp_sec:.2f}s: {res.stderr}")

    return str(out_file)


async def detect_easter_egg_coordinates(
    image_path: str,
    easter_egg_description: str,
    zoom_start_sec: float,
) -> ZoomTarget:
    """
    Asynchronously queries Gemini Vision to locate the Easter-egg detail in the frame.
    Returns normalized bounding box (x, y, w, h).
    """
    settings = get_settings()

    # Default fallback: center-detail box
    fallback = ZoomTarget(
        x=0.35,
        y=0.35,
        w=0.30,
        h=0.30,
        description=easter_egg_description,
        zoom_start_sec=zoom_start_sec,
    )

    if not settings.gemini_api_key:
        logger.info("No Gemini API key set — using calibrated center zoom for Easter egg")
        return fallback

    prompt = (
        f"You are a computer vision detector for GTA 6 Easter eggs. Locate this detail: '{easter_egg_description}'. "
        f"Return ONLY a JSON object with normalized coordinates between 0.0 and 1.0 in this exact format: "
        f'{{"x": 0.35, "y": 0.40, "w": 0.25, "h": 0.25}}'
    )

    loop = asyncio.get_running_loop()

    def _call_vision_sync() -> ZoomTarget:
        from google import genai
        from google.genai import types
        from PIL import Image

        client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(timeout=12_000),
        )
        candidate_models: list[str] = []
        for m in (
            settings.gemini_fast_model,
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash",
            "gemini-3.1-flash-lite",
            "gemini-3.6-flash",
        ):
            if m and m not in candidate_models:
                candidate_models.append(m)

        with Image.open(image_path) as raw_img:
            img = raw_img.convert("RGB")
        img.thumbnail((640, 360))

        gen_cfg = types.GenerateContentConfig(
            temperature=0.2,
            max_output_tokens=256,
            response_mime_type="application/json",
        )

        for model_name in candidate_models:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[prompt, img],
                    config=gen_cfg,
                )
                raw_text = getattr(response, "text", None)
                text = raw_text if isinstance(raw_text, str) else ""
                match = re.search(r"\{.*?\}", text, re.DOTALL)
                if match:
                    data = json.loads(match.group(0))
                    x = max(0.0, min(0.8, float(data.get("x", 0.35))))
                    y = max(0.0, min(0.8, float(data.get("y", 0.35))))
                    w = max(0.1, min(0.6, float(data.get("w", 0.30))))
                    h = max(0.1, min(0.6, float(data.get("h", 0.30))))

                    logger.info("Gemini Vision (%s) detected Easter-egg coordinates: x=%.2f, y=%.2f, w=%.2f, h=%.2f", model_name, x, y, w, h)
                    return ZoomTarget(
                        x=x, y=y, w=w, h=h,
                        description=easter_egg_description,
                        zoom_start_sec=zoom_start_sec,
                    )
            except Exception as exc:
                logger.warning("Gemini Vision failed on %s (%s): failing over", model_name, str(exc)[:120])

        return fallback

    return await loop.run_in_executor(None, _call_vision_sync)


def build_zoompan_filter(
    zoom_target: ZoomTarget,
    fps: int = 60,
    zoom_factor: float = 1.30,
) -> str:
    """
    Compiles an FFmpeg `zoompan` or dynamic crop filter that smoothly scales
    into the Easter-egg detail for 3 seconds, then zooms smoothly back out.

    Targeting 1080x1920 canvas.
    """
    start_f = int(zoom_target.zoom_start_sec * fps)
    dur_f = int(zoom_target.zoom_duration_sec * fps)
    end_f = start_f + dur_f

    # Center of zoom target in pixels
    cx = zoom_target.x + (zoom_target.w / 2.0)
    cy = zoom_target.y + (zoom_target.h / 2.0)

    # Clean FFmpeg zoom expression:
    # Zoom ramps from 1.0 to 1.3 over first 30 frames, holds, ramps down over last 30 frames
    filter_expr = (
        f"zoompan=z='if(between(on,{start_f},{end_f}),"
        f"if(lt(on-{start_f},30),1.0+(on-{start_f})*(0.30/30),"
        f"if(gt(on,{end_f}-30),1.0+({end_f}-on)*(0.30/30),{zoom_factor:.2f})),1.0)':"
        f"x='(iw*({cx:.4f})-(iw/zoom/2))':"
        f"y='(ih*({cy:.4f})-(ih/zoom/2))':"
        f"d=1:s=1080x1920:fps={fps}"
    )

    return filter_expr


def build_post_production_video_fx_filter(
    clip_duration_sec: float,
    enable_micro_zooms: bool = True,
    zoom_target: Optional[ZoomTarget] = None,
    spike_times_rel: Optional[list[float]] = None,
    enable_oled_pop: bool = True,
    impact_flash_times: Optional[list[float]] = None,
    width: int = 1080,
    height: int = 1920,
) -> str:
    """
    Build a high-speed GPU-friendly FFmpeg post-production filter chain applied after
    pre-trimmed framing:
      1. Mobile OLED visual polish + 0.12s opening/climax impact brightness flash.
      2. Smooth pattern-interrupt micro-zoom pulses (`1.00 -> 1.07`) every ~4.5s
         synced to peak energy beats + optional 1.24x Easter-Egg Vision zoom callout,
         preserving native 60fps PTS cleanly via `scale(..., eval=frame) + crop=1080:1920`.
    """
    dur = max(1.0, clip_duration_sec)
    parts: list[str] = []

    if enable_oled_pop:
        flash_terms: list[str] = []
        valid_flashes = [0.04]
        for ft in (impact_flash_times or []):
            if 1.0 <= ft <= max(1.2, dur - 0.5):
                valid_flashes.append(ft)
        for ft in valid_flashes[:2]:
            flash_terms.append(f"(0.100*if(gt(t,{ft:.2f})*lt(t,{ft + 0.12:.2f}),1-(t-{ft:.2f})/0.12,0))")
        bright_expr = "0.01+" + "+".join(flash_terms)
        parts.append(
            f"eq=contrast=1.04:saturation=1.10:brightness='{bright_expr}':eval=frame,unsharp=5:5:0.45:5:5:0.0"
        )

    pulse_terms: list[str] = []

    if enable_micro_zooms:
        pulses: list[tuple[float, float, float]] = [(0.05, 0.90, 0.06)]  # opening hook punch
        # Anchor up to 3 evenly spaced rhythmic pattern-interrupt pulses inside the clip
        for t_anchor in (4.8, 10.5, 16.5, 22.5):
            if t_anchor + 1.2 < dur:
                # Snap to nearest spike within +-1.2s if provided
                chosen = t_anchor
                if spike_times_rel:
                    near = [s for s in spike_times_rel if abs(s - t_anchor) <= 1.5]
                    if near:
                        chosen = max(1.2, min(dur - 1.2, near[0]))
                pulses.append((chosen, 1.35, 0.065))

        for (t0, p_dur, amp) in pulses[:4]:
            t1 = min(dur, t0 + p_dur)
            pulse_terms.append(
                f"({amp:.3f}*if(gt(t,{t0:.2f})*lt(t,{t1:.2f}),sin(PI*(t-{t0:.2f})/{p_dur:.2f}),0))"
            )

    cx = 0.5
    cy = 0.5
    if zoom_target is not None:
        z0 = max(0.3, min(dur - 1.0, zoom_target.zoom_start_sec))
        z_dur = min(zoom_target.zoom_duration_sec, max(1.0, dur - z0))
        z1 = z0 + z_dur
        pulse_terms.append(
            f"(0.220*if(gt(t,{z0:.2f})*lt(t,{z1:.2f}),sin(PI*(t-{z0:.2f})/{z_dur:.2f}),0))"
        )
        cx = max(0.25, min(0.75, zoom_target.x + zoom_target.w * 0.5))
        cy = max(0.25, min(0.75, zoom_target.y + zoom_target.h * 0.5))

    if pulse_terms:
        zoom_expr = "1.0+" + "+".join(pulse_terms)
        parts.append(
            f"scale=w='trunc(iw*({zoom_expr})/2)*2':h='trunc(ih*({zoom_expr})/2)*2':eval=frame,"
            f"crop={width}:{height}:'max(0,min(iw-{width},iw*{cx:.3f}-{width // 2}))':'max(0,min(ih-{height},ih*{cy:.3f}-{height // 2}))'"
        )

    return ",".join(parts) if parts else "null"
