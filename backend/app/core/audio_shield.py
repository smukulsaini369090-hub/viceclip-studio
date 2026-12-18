"""
VICECLIP STUDIO — Broadcast Audio Mastering, Ducking & SFX Engine  (Pass 4 Stage A)
====================================================================================
Broadcast-grade audio pipeline for 9:16 mobile monetization & retention:
  1. Optional Demucs (`htdemucs`) stem separation wrapped strictly inside
     `VRAMManager.acquire_gpu(GPUStage.DEMUCS)` + immediate VRAM flush.
  2. Multi-cue SFX layering (`whoosh.wav` at opening hook, `riser.wav` before climax,
     `bass_hit.wav` at hook payoff & climax beat) + `sidechaincompress` ducking when a
     background music bed plays.
  3. Broadcast Voice Clarity & 2-Pass EBU R128 `-14.0 LUFS / -1.0 dBTP` Mastering:
     - 48kHz stereo, 80Hz highpass, 3.2kHz vocal presence boost, dynamic compression,
       optional transformative micro-pitch (`rubberband=pitch=1.015:tempo=1.0` keeping
       exact millisecond sync!), and two-pass linear `loudnorm`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.core.vram_manager import GPUStage, flush_gpu_memory, get_vram_manager

logger = logging.getLogger("viceclip.audio_shield")

_WIN_CREATE_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0
_LOUDNORM_JSON_RE = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)


def _run_cmd(cmd: list[str], timeout: int = 180, *, env: Optional[dict[str, str]] = None) -> subprocess.CompletedProcess:
    """Run subprocess silently at polite OS priority with process-tree cleanup."""
    from app.core.proc_utils import run_subprocess_safe

    return run_subprocess_safe(cmd, timeout=timeout, env=env, low_priority=True)


def apply_lightweight_vocal_shield_sync(input_audio_path: str, output_dir: str) -> str:
    """
    Fast, zero-VRAM FFmpeg vocal focus & EQ shield used on compact GPUs,
    8 GB Macs, and CPU-safe laptops instead of loading the 2+ GB Demucs model.
    """
    settings = get_settings()
    src = Path(input_audio_path).resolve()
    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    dst = out_path / f"{src.stem}_shield_lite.m4a"
    cmd = [
        settings.ffmpeg_path, "-y", "-loglevel", "error",
        "-i", str(src),
        "-vn",
        "-af",
        "aresample=48000,highpass=f=95,lowpass=f=12000,"
        "equalizer=f=2800:t=q:w=1.2:g=3.5,"
        "acompressor=threshold=-20dB:ratio=3:attack=5:release=60,alimiter=limit=0.95",
        "-ac", "2", "-ar", "48000",
        "-c:a", "aac", "-b:a", "192k",
        str(dst),
    ]
    res = _run_cmd(cmd, timeout=120)
    if res.returncode == 0 and dst.is_file() and dst.stat().st_size > 0:
        logger.info("Lightweight FFmpeg vocal shield applied: %s", dst.name)
        return str(dst)
    logger.warning("Lightweight vocal shield failed (%s) — keeping original audio", res.stderr)
    return str(src)


def separate_stems_sync(
    input_audio_path: str,
    output_dir: str,
    device: str = "cuda",
) -> tuple[str, str]:
    """Run Demucs `htdemucs` synchronously on CUDA, Apple MPS, or CPU."""
    settings = get_settings()
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    input_path = Path(input_audio_path).resolve()
    base_name = input_path.stem

    actual_device = device
    try:
        import torch

        if actual_device == "cuda" and not torch.cuda.is_available():
            actual_device = "cpu"
        elif actual_device == "mps":
            mps_mod = getattr(getattr(torch, "backends", None), "mps", None)
            if mps_mod is None or not mps_mod.is_available():
                actual_device = "cpu"
    except ImportError:
        actual_device = "cpu"

    logger.info("Running Demucs stem separation on %s (device=%s)", input_path.name, actual_device)

    run_env = os.environ.copy()
    if actual_device == "mps":
        run_env["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"

    cmd = [
        sys.executable, "-m", "demucs.separate",
        "-n", "htdemucs",
        "-d", actual_device,
        "--two-stems=vocals",
        "-o", str(out_path),
        str(input_path),
    ]

    res = _run_cmd(cmd, timeout=300, env=run_env)
    cleaned_audio_path = str(out_path / f"{base_name}_cleaned.wav")

    demucs_model_dir = out_path / "htdemucs" / base_name
    vocals_file = demucs_model_dir / "vocals.wav"
    no_vocals_file = demucs_model_dir / "no_vocals.wav"

    if vocals_file.is_file():
        logger.info("Demucs vocals stem isolated: %s", vocals_file)
        return str(vocals_file), str(no_vocals_file) if no_vocals_file.is_file() else ""

    v4 = demucs_model_dir / "vocals.wav"
    o4 = demucs_model_dir / "other.wav"
    if v4.is_file() and o4.is_file():
        mix_cmd = [
            settings.ffmpeg_path, "-y", "-loglevel", "error",
            "-i", str(v4),
            "-i", str(o4),
            "-filter_complex", "amix=inputs=2:duration=first:dropout_transition=2",
            cleaned_audio_path,
        ]
        _run_cmd(mix_cmd)
        return cleaned_audio_path, ""

    logger.warning("Demucs did not output expected stems (%s). Using original audio.", res.stderr)
    return str(input_path), ""


async def process_copyright_shield(
    input_audio_path: str,
    output_dir: str,
    *,
    force_demucs: bool = False,
) -> str:
    """
    Isolate vocals using the active HardwareProfile:
      - `tier_s` / `tier_a` NVIDIA -> sequential CUDA Demucs (`VRAMManager` locked)
      - `tier_s` Apple Silicon -> MPS Demucs (`PYTORCH_ENABLE_MPS_FALLBACK=1`)
      - `tier_b` / `tier_c` / 8 GB Mac -> lightweight zero-VRAM FFmpeg vocal shield
        unless `force_demucs=True` explicitly opts into CPU/MPS Demucs.
    """
    settings = get_settings()
    hp = settings.hardware_profile_dict
    shield_mode = str(hp.get("audio_shield_mode") or ("demucs_cuda" if settings.cuda_ok else "lightweight_ffmpeg"))
    demucs_dev = str(hp.get("demucs_device") or ("cuda" if settings.cuda_ok else "cpu"))

    if shield_mode == "lightweight_ffmpeg" and not force_demucs:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, apply_lightweight_vocal_shield_sync, input_audio_path, output_dir)

    mgr = get_vram_manager()
    async with mgr.acquire_gpu(GPUStage.DEMUCS):
        loop = asyncio.get_running_loop()
        cleaned_path, _ = await loop.run_in_executor(
            None,
            separate_stems_sync,
            input_audio_path,
            output_dir,
            demucs_dev,
        )
        flush_gpu_memory()

    return cleaned_path


def measure_audio_loudness_sync(media_path: str) -> Optional[dict]:
    """Measure integrated LUFS / true peak / LRA using FFmpeg EBU R128 `loudnorm`."""
    settings = get_settings()
    cmd = [
        settings.ffmpeg_path, "-y", "-hide_banner", "-nostats",
        "-i", str(Path(media_path).resolve()),
        "-af", "loudnorm=I=-14:TP=-1.0:LRA=9:print_format=json",
        "-f", "null", "-",
    ]
    res = _run_cmd(cmd, timeout=90)
    combined = (res.stderr or "") + "\n" + (res.stdout or "")
    matches = _LOUDNORM_JSON_RE.findall(combined)
    if not matches:
        return None
    try:
        return json.loads(matches[-1])
    except json.JSONDecodeError:
        return None


_RUBBERBAND_AVAILABLE: Optional[bool] = None


def _has_rubberband_filter(ffmpeg_bin: str) -> bool:
    global _RUBBERBAND_AVAILABLE
    if _RUBBERBAND_AVAILABLE is not None:
        return _RUBBERBAND_AVAILABLE
    res = _run_cmd([ffmpeg_bin, "-hide_banner", "-filters"], timeout=10)
    _RUBBERBAND_AVAILABLE = res.returncode == 0 and " rubberband " in (res.stdout or "")
    return _RUBBERBAND_AVAILABLE


def master_broadcast_audio_sync(
    input_audio_path: str,
    output_audio_path: str,
    target_lufs: float = -14.0,
    target_tp: float = -1.0,
    transformative_pitch_shift: bool = False,
) -> str:
    """
    Apply broadcast voice clarity EQ + dynamic compression + 2-pass linear
    EBU R128 loudnorm targeting `-14.0 LUFS` (-1.0 dBTP) at 48kHz stereo AAC.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path
    src = Path(input_audio_path).resolve()
    dst = Path(output_audio_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    use_pitch = transformative_pitch_shift and _has_rubberband_filter(ffmpeg_bin)
    pitch_stage = "rubberband=pitch=1.015:tempo=1.0," if use_pitch else ""
    pre_chain = (
        f"aresample=48000,{pitch_stage}"
        "highpass=f=80,"
        "equalizer=f=3200:t=q:w=1.2:g=3,"
        "acompressor=threshold=-18dB:ratio=3:attack=5:release=60"
    )

    # Pass 1: measure source loudness after voice EQ/compression
    pass1_cmd = [
        ffmpeg_bin, "-y", "-hide_banner", "-nostats",
        "-i", str(src),
        "-af", f"{pre_chain},loudnorm=I={target_lufs:.1f}:TP={target_tp:.1f}:LRA=9:print_format=json",
        "-f", "null", "-",
    ]
    res1 = _run_cmd(pass1_cmd, timeout=120)
    matches = _LOUDNORM_JSON_RE.findall((res1.stderr or "") + "\n" + (res1.stdout or ""))
    stats = None
    if matches:
        try:
            stats = json.loads(matches[-1])
        except json.JSONDecodeError:
            stats = None

    use_linear = False
    if stats and all(k in stats for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")):
        try:
            m_i = float(stats["input_i"])
            m_tp = float(stats["input_tp"])
            m_lra = float(stats["input_lra"])
            m_thr = float(stats["input_thresh"])
            m_off = float(stats["target_offset"])
            use_linear = (
                math.isfinite(m_i) and m_i > -90.0
                and math.isfinite(m_tp) and m_tp > -90.0
                and math.isfinite(m_lra) and m_lra >= 0.0
                and math.isfinite(m_thr) and m_thr > -99.0
                and math.isfinite(m_off) and abs(m_off) < 50.0
            )
        except (TypeError, ValueError):
            use_linear = False

    if use_linear and stats is not None:
        loud_filter = (
            f"loudnorm=I={target_lufs:.1f}:TP={target_tp:.1f}:LRA=9:linear=true:"
            f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
            f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}"
        )
    else:
        loud_filter = f"loudnorm=I={target_lufs:.1f}:TP={target_tp:.1f}:LRA=9"

    pass2_cmd = [
        ffmpeg_bin, "-y", "-loglevel", "error",
        "-i", str(src),
        "-af", f"{pre_chain},{loud_filter},aresample=48000",
        "-ac", "2", "-ar", "48000",
        "-c:a", "aac", "-b:a", "192k",
        str(dst),
    ]
    res2 = _run_cmd(pass2_cmd, timeout=180)
    if res2.returncode == 0 and dst.is_file() and dst.stat().st_size > 0:
        logger.info("Broadcast mastering complete (%s, target=%.1f LUFS)", dst.name, target_lufs)
        return str(dst)

    # Fallback without rubberband if pitch stage errored
    logger.warning("Broadcast master pass2 fallback (%s)", res2.stderr)
    fb_cmd = [
        ffmpeg_bin, "-y", "-loglevel", "error",
        "-i", str(src),
        "-af", f"aresample=48000,highpass=f=80,loudnorm=I={target_lufs:.1f}:TP={target_tp:.1f}:LRA=9",
        "-ac", "2", "-ar", "48000",
        "-c:a", "aac", "-b:a", "192k",
        str(dst),
    ]
    fb_res = _run_cmd(fb_cmd, timeout=120)
    if fb_res.returncode == 0 and dst.is_file() and dst.stat().st_size > 0:
        return str(dst)
    logger.warning("Broadcast master fallback also failed (%d) — keeping source audio", fb_res.returncode)
    return str(src)


def mix_soundtrack_and_sfx(
    primary_audio_path: str,
    output_mixed_path: str,
    target_duration_sec: float,
    enable_music_bed: bool = True,
    music_bed_path: Optional[str] = None,
    music_volume: float = 0.14,
    add_hook_whoosh: bool = True,
    add_bass_impact: bool = True,
    climax_timestamp_sec: Optional[float] = None,
    jump_cut_times_rel: Optional[list[float]] = None,
    apply_broadcast_master: bool = True,
    transformative_pitch_shift: bool = False,
) -> str:
    """
    Mixes primary speech/dialogue audio with optional sidechain-ducked synthwave bed
    and multi-cue retention SFX (`whoosh`, `riser`, `bass_hit`, plus `aevalsrc` micro-pops
    on top jump cuts), then masters unified mix cleanly to -14 LUFS.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path
    assets_dir = Path(settings.assets_dir)

    out_file = Path(output_mixed_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    raw_mix_path = str(out_file.with_name(f"{out_file.stem}_rawmix.m4a"))

    inputs: list[str] = ["-i", str(Path(primary_audio_path).resolve())]
    filter_complex_parts: list[str] = []
    mix_sources: list[str] = []
    current_input_idx = 1

    has_music = False
    chosen_music = music_bed_path or str(assets_dir / "music" / "default_synthwave_loop.wav")
    if enable_music_bed and os.path.isfile(chosen_music):
        has_music = True

    if has_music:
        filter_complex_parts.append("[0:a]aresample=48000,asplit=2[primary][primary_sc]")
        inputs.extend(["-stream_loop", "-1", "-i", str(Path(chosen_music).resolve())])
        filter_complex_parts.append(
            f"[{current_input_idx}:a]aresample=48000,volume={music_volume:.2f},"
            f"atrim=0:{target_duration_sec:.2f},asetpts=PTS-STARTPTS[bgmusic_raw]"
        )
        filter_complex_parts.append(
            "[bgmusic_raw][primary_sc]sidechaincompress=threshold=0.02:ratio=6:attack=25:release=350[bgmusic]"
        )
        mix_sources.extend(["[primary]", "[bgmusic]"])
        current_input_idx += 1
    else:
        filter_complex_parts.append("[0:a]aresample=48000,volume=1.0[primary]")
        mix_sources.append("[primary]")

    # Hook Opening Whoosh (t = 0.05s)
    whoosh_file = str(assets_dir / "sfx" / "whoosh.wav")
    if add_hook_whoosh and os.path.isfile(whoosh_file):
        inputs.extend(["-i", str(Path(whoosh_file).resolve())])
        filter_complex_parts.append(
            f"[{current_input_idx}:a]aresample=48000,volume=0.28,adelay=50|50[sfx_whoosh]"
        )
        mix_sources.append("[sfx_whoosh]")
        current_input_idx += 1

    # Hook Payoff Sub Impact (t = 1.15s)
    bass_file = str(assets_dir / "sfx" / "bass_hit.wav")
    if add_bass_impact and os.path.isfile(bass_file):
        inputs.extend(["-i", str(Path(bass_file).resolve())])
        filter_complex_parts.append(
            f"[{current_input_idx}:a]aresample=48000,volume=0.35,adelay=1150|1150[sfx_bass_open]"
        )
        mix_sources.append("[sfx_bass_open]")
        current_input_idx += 1

    # Climax Riser + Impact Cue when clip peak >= 4.0s and within bounds
    riser_file = str(assets_dir / "sfx" / "riser.wav")
    if climax_timestamp_sec is not None and 4.0 <= climax_timestamp_sec <= max(4.0, target_duration_sec - 1.0):
        climax_ms = int(climax_timestamp_sec * 1000)
        riser_ms = max(1800, climax_ms - 1400)
        if os.path.isfile(riser_file):
            inputs.extend(["-i", str(Path(riser_file).resolve())])
            filter_complex_parts.append(
                f"[{current_input_idx}:a]aresample=48000,volume=0.22,adelay={riser_ms}|{riser_ms}[sfx_riser]"
            )
            mix_sources.append("[sfx_riser]")
            current_input_idx += 1
        if add_bass_impact and os.path.isfile(bass_file):
            inputs.extend(["-i", str(Path(bass_file).resolve())])
            filter_complex_parts.append(
                f"[{current_input_idx}:a]aresample=48000,volume=0.32,adelay={climax_ms}|{climax_ms}[sfx_bass_climax]"
            )
            mix_sources.append("[sfx_bass_climax]")
            current_input_idx += 1

    # Subtle micro-pop SFX cues at top-3 dead-air jump cuts using RAM aevalsrc
    for idx_j, jc_t in enumerate((jump_cut_times_rel or [])[:3]):
        if 0.4 <= jc_t <= max(0.5, target_duration_sec - 0.3):
            jc_ms = int(jc_t * 1000)
            pop_lbl = f"[sfx_pop_{idx_j}]"
            filter_complex_parts.append(
                f"aevalsrc=exprs='sin(2*PI*(720-460*t/0.06)*t)*exp(-48*t)':d=0.06:s=48000,"
                f"aformat=sample_rates=48000:channel_layouts=stereo,volume=0.14,adelay={jc_ms}|{jc_ms}{pop_lbl}"
            )
            mix_sources.append(pop_lbl)

    pre_master_src = primary_audio_path
    total_inputs = len(mix_sources)
    if total_inputs > 1:
        mix_cmd_str = "".join(mix_sources) + f"amix=inputs={total_inputs}:duration=first:normalize=0:dropout_transition=2[aout]"
        filter_complex_parts.append(mix_cmd_str)
        cmd = [
            ffmpeg_bin, "-y", "-loglevel", "error",
            *inputs,
            "-filter_complex", ";".join(filter_complex_parts),
            "-map", "[aout]",
            "-ac", "2", "-ar", "48000",
            "-c:a", "aac", "-b:a", "192k",
            raw_mix_path,
        ]
        res = _run_cmd(cmd)
        if res.returncode == 0 and os.path.isfile(raw_mix_path):
            pre_master_src = raw_mix_path
        else:
            logger.warning("Audio SFX/sidechain mix failed (%s) — continuing with primary audio", res.stderr)

    if apply_broadcast_master:
        result_path = master_broadcast_audio_sync(
            input_audio_path=pre_master_src,
            output_audio_path=str(out_file),
            target_lufs=-14.0,
            target_tp=-1.0,
            transformative_pitch_shift=transformative_pitch_shift,
        )
    else:
        cmd_copy = [
            ffmpeg_bin, "-y", "-loglevel", "error",
            "-i", str(Path(pre_master_src).resolve()),
            "-ac", "2", "-ar", "48000",
            "-c:a", "aac", "-b:a", "192k",
            str(out_file),
        ]
        _run_cmd(cmd_copy)
        result_path = str(out_file)

    if raw_mix_path != result_path and os.path.isfile(raw_mix_path):
        try:
            os.remove(raw_mix_path)
        except OSError:
            pass

    return result_path
