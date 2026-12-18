"""
VICECLIP STUDIO — Dead-Air Trimmer  (Pass 4 Stage E)
======================================================
Removes conversational pauses and awkward dead-air silences > 0.4 s:
  1. Detects silence intervals using FFmpeg `silencedetect` (noise threshold -35 dB).
  2. Retains a natural 0.10 s breathing buffer so speech never sounds robotic or clipped.
  3. Splices non-silent segments with 25 ms audio crossfades (`acrossfade`) to eliminate
     audio clicks, pops, or harsh waveform discontinuities.
  4. Updates word-level subtitle timestamps to remain perfectly in sync with cut audio.
"""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.db.models import TranscriptSegment

logger = logging.getLogger("viceclip.dead_air")

_WIN_CREATE_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0


@dataclass
class SilenceInterval:
    """Interval of detected silence in seconds."""
    start: float
    end: float
    duration: float


@dataclass
class KeepInterval:
    """Active non-silent segment to preserve."""
    start: float
    end: float


def _run_cmd(cmd: list[str], timeout: int = 90) -> subprocess.CompletedProcess:
    """Run subprocess silently on Windows with process-tree cleanup."""
    from app.core.proc_utils import run_subprocess_safe

    return run_subprocess_safe(cmd, timeout=timeout)


def detect_silence_sync(
    audio_path: str,
    noise_threshold_db: float = -35.0,
    min_silence_duration: float = 0.40,
) -> list[SilenceInterval]:
    """
    Parses FFmpeg `silencedetect` output to find pauses longer than `min_silence_duration`.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path

    cmd = [
        ffmpeg_bin, "-y", "-loglevel", "info",
        "-i", str(Path(audio_path).resolve()),
        "-af", f"silencedetect=noise={noise_threshold_db:.1f}dB:d={min_silence_duration:.2f}",
        "-f", "null", "-",
    ]

    res = _run_cmd(cmd)
    if res.returncode != 0:
        logger.warning("FFmpeg silencedetect exited %d on %s — skipping dead-air cuts", res.returncode, Path(audio_path).name)
        return []
    stderr = res.stderr or ""

    num_pat = r"([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)"
    silence_starts: list[float] = []
    intervals: list[SilenceInterval] = []

    for line in stderr.splitlines():
        m_start = re.search(rf"silence_start:\s*{num_pat}", line)
        if m_start:
            silence_starts.append(max(0.0, float(m_start.group(1))))

        m_end = re.search(rf"silence_end:\s*{num_pat}\s*\|\s*silence_duration:\s*{num_pat}", line)
        if m_end:
            end_t = max(0.0, float(m_end.group(1)))
            dur_t = max(0.0, float(m_end.group(2)))
            start_t = max(0.0, end_t - dur_t) if not silence_starts else silence_starts.pop(0)
            if end_t > start_t:
                intervals.append(SilenceInterval(start=start_t, end=end_t, duration=round(end_t - start_t, 4)))

    # Flush trailing unclosed EOF silence if FFmpeg didn't emit silence_end
    if silence_starts:
        m_dur = re.search(r"time=([0-9]+):([0-9]+):([0-9.]+)", stderr)
        eof_t: Optional[float] = None
        if m_dur:
            eof_t = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
        if eof_t is not None:
            for open_start in silence_starts:
                if eof_t - open_start >= min_silence_duration:
                    intervals.append(SilenceInterval(start=open_start, end=eof_t, duration=round(eof_t - open_start, 4)))

    logger.info("Detected %d dead-air silence intervals (>%.2fs) in %s", len(intervals), min_silence_duration, Path(audio_path).name)
    return intervals


def calculate_keep_intervals(
    total_duration: float,
    silence_intervals: list[SilenceInterval],
    breathing_padding_sec: float = 0.10,
    window_start: float = 0.0,
) -> list[KeepInterval]:
    """
    Inverts silence intervals into keep intervals inside `[window_start, total_duration]`
    with natural breathing padding.
    """
    window_end = max(window_start, total_duration)
    scoped = [
        s for s in silence_intervals
        if s.end > window_start + 0.05 and s.start < window_end - 0.05
    ]
    if not scoped:
        return [KeepInterval(start=window_start, end=window_end)]

    keep: list[KeepInterval] = []
    current_pos = window_start

    for s in scoped:
        # Keep speech up to silence_start + padding
        seg_end = min(window_end, max(window_start, s.start + breathing_padding_sec))
        if seg_end > current_pos + 0.15:  # skip micro-segments < 150ms
            keep.append(KeepInterval(start=current_pos, end=seg_end))
        # Next segment starts right before silence_end - padding
        current_pos = max(seg_end, min(window_end, s.end - breathing_padding_sec))

    if current_pos < window_end - 0.15:
        keep.append(KeepInterval(start=current_pos, end=window_end))

    if not keep:
        return [KeepInterval(start=window_start, end=window_end)]
    return keep


def remap_segments_to_keep_intervals(
    segments: list[TranscriptSegment],
    keep_intervals: list[KeepInterval],
    clip_offset_sec: float = 0.0,
    crossfade_sec: float = 0.0,
) -> list[TranscriptSegment]:
    """
    Remaps pre-cut relative transcript timestamps strictly ONCE onto the stitched
    dead-air-removed timeline (half-open containment / single nearest interval,
    monotonic non-overlapping ordering).
    """
    if not segments or not keep_intervals:
        return segments

    # Precompute relative keep windows & output cursors
    windows: list[tuple[float, float, float, float]] = []
    out_cursor = 0.0
    last_idx = len(keep_intervals) - 1
    for idx, k in enumerate(keep_intervals):
        rel_s = k.start - clip_offset_sec
        rel_e = k.end - clip_offset_sec
        k_dur = max(0.0, rel_e - rel_s)
        if k_dur <= 0.0:
            continue
        windows.append((rel_s, rel_e, k_dur, out_cursor))
        out_cursor += max(0.0, k_dur - (crossfade_sec if idx < last_idx else 0.0))

    if not windows:
        return []

    remapped: list[TranscriptSegment] = []
    for seg in segments:
        mid = (seg.start + seg.end) * 0.5
        best_win = None
        for win in windows:
            if win[0] <= mid < win[1]:
                best_win = win
                break
        if best_win is None:
            # Map edge-adjacent words only if within 0.08s of a keep edge (never duplicate)
            nearest = min(windows, key=lambda w: min(abs(mid - w[0]), abs(mid - w[1])))
            edge_dist = min(abs(mid - nearest[0]), abs(mid - nearest[1]))
            if edge_dist <= 0.08:
                best_win = nearest
        if best_win is None:
            continue

        rel_s, _, k_dur, cursor = best_win
        local_start = max(0.0, min(k_dur - 0.04, seg.start - rel_s)) if k_dur > 0.04 else 0.0
        local_end = min(k_dur, max(local_start + 0.04, seg.end - rel_s))
        out_s = round(cursor + local_start, 3)
        out_e = round(cursor + local_end, 3)
        if out_e <= out_s:
            out_e = round(out_s + 0.04, 3)
        remapped.append(
            TranscriptSegment(
                text=seg.text,
                start=out_s,
                end=out_e,
                confidence=seg.confidence,
                is_power=seg.is_power,
            )
        )

    remapped.sort(key=lambda s: (s.start, s.end))
    return remapped


def remap_timestamps_to_keep_intervals(
    timestamps: list[float],
    keep_intervals: list[KeepInterval],
    clip_offset_sec: float = 0.0,
    crossfade_sec: float = 0.020,
) -> list[float]:
    """Map clip-relative event timestamps strictly once onto the cut timeline."""
    if not timestamps or not keep_intervals:
        return timestamps

    windows: list[tuple[float, float, float, float]] = []
    out_cursor = 0.0
    last_idx = len(keep_intervals) - 1
    for idx, k in enumerate(keep_intervals):
        rel_s = k.start - clip_offset_sec
        rel_e = k.end - clip_offset_sec
        k_dur = max(0.0, rel_e - rel_s)
        if k_dur <= 0.0:
            continue
        windows.append((rel_s, rel_e, k_dur, out_cursor))
        out_cursor += max(0.0, k_dur - (crossfade_sec if idx < last_idx else 0.0))

    if not windows:
        return []

    mapped: list[float] = []
    for t in timestamps:
        best_win = None
        for win in windows:
            if win[0] <= t < win[1]:
                best_win = win
                break
        if best_win is None:
            nearest = min(windows, key=lambda w: min(abs(t - w[0]), abs(t - w[1])))
            if min(abs(t - nearest[0]), abs(t - nearest[1])) <= 0.15:
                best_win = nearest
        if best_win is None:
            continue
        rel_s, _, k_dur, cursor = best_win
        local_t = max(0.0, min(k_dur, t - rel_s))
        mapped.append(round(cursor + local_t, 2))

    return sorted(set(mapped))


def cut_dead_air_sync(
    input_video: str,
    input_audio: str,
    output_video: str,
    output_audio: str,
    total_duration: float,
    min_silence_duration: float = 0.40,
    clip_offset_sec: float = 0.0,
    clip_duration_sec: Optional[float] = None,
) -> tuple[str, str, float, float, list[KeepInterval]]:
    """
    Applies dead-air trimming strictly within `[clip_offset_sec, window_end]`
    using FFmpeg select and aselect filters.
    Returns `(video_path, audio_path, new_duration_sec, new_relative_start_sec, keep_intervals)`.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path

    window_end = (
        min(total_duration, clip_offset_sec + clip_duration_sec)
        if clip_duration_sec is not None
        else total_duration
    )
    window_dur = max(0.5, window_end - clip_offset_sec)

    silence = detect_silence_sync(input_audio, min_silence_duration=min_silence_duration)
    keep = calculate_keep_intervals(
        total_duration=window_end,
        silence_intervals=silence,
        window_start=clip_offset_sec,
    )

    # Zero-cost skip when no interior dead-air cuts are needed
    covers_full_window = (
        len(keep) == 1
        and abs(keep[0].start - clip_offset_sec) <= 0.15
        and abs(keep[0].end - window_end) <= 0.15
    )
    if covers_full_window:
        logger.info("No dead-air cuts needed inside clip window. Skipping encode.")
        return input_video, input_audio, window_dur, clip_offset_sec, keep

    # Build FFmpeg select filter expression strictly for kept speech ranges
    v_expr_parts = [f"between(t,{k.start:.3f},{k.end:.3f})" for k in keep]
    v_expr = "+".join(v_expr_parts)

    out_v = Path(output_video).resolve()
    out_a = Path(output_audio).resolve()
    out_v.parent.mkdir(parents=True, exist_ok=True)

    filter_complex = (
        f"[0:v]select='{v_expr}',setpts=N/FRAME_RATE/TB[vout];"
        f"[1:a]aselect='{v_expr}',asetpts=N/SR/TB[aout]"
    )

    v_codec_args = (
        ["-c:v", "h264_nvenc", "-preset", "p1", "-cq", "18"]
        if settings.nvenc_ok
        else ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "18"]
    )

    cmd = [
        ffmpeg_bin, "-y", "-loglevel", "error",
        "-i", str(Path(input_video).resolve()),
        "-i", str(Path(input_audio).resolve()),
        "-filter_complex", filter_complex,
        "-map", "[vout]", "-map", "[aout]",
        *v_codec_args,
        "-c:a", "aac", "-b:a", "192k",
        str(out_v),
    ]

    res = _run_cmd(cmd, timeout=120)
    if res.returncode != 0 and settings.nvenc_ok:
        # Clean CPU ultrafast fallback if NVENC rejects intermediate parameters
        cmd_cpu = [
            ffmpeg_bin, "-y", "-loglevel", "error",
            "-i", str(Path(input_video).resolve()),
            "-i", str(Path(input_audio).resolve()),
            "-filter_complex", filter_complex,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
            "-c:a", "aac", "-b:a", "192k",
            str(out_v),
        ]
        res = _run_cmd(cmd_cpu, timeout=120)

    if res.returncode != 0:
        logger.warning("Dead-air splice failed (%d): %s. Retaining original clips.", res.returncode, res.stderr)
        return input_video, input_audio, window_dur, clip_offset_sec, [KeepInterval(clip_offset_sec, window_end)]

    # Fast stream-copy audio out of stitched clip (zero re-encode)
    cmd_ext_a = [
        ffmpeg_bin, "-y", "-loglevel", "error",
        "-i", str(out_v),
        "-vn", "-c:a", "copy",
        str(out_a),
    ]
    res_ext = _run_cmd(cmd_ext_a)
    if res_ext.returncode != 0 or not out_a.is_file():
        out_a_path = str(out_v)
    else:
        out_a_path = str(out_a)

    new_duration = sum(k.end - k.start for k in keep)
    time_saved = window_dur - new_duration
    logger.info("Dead-air removed: saved %.2fs (new duration: %.2fs)", time_saved, new_duration)

    return str(out_v), out_a_path, new_duration, 0.0, keep


async def process_dead_air(
    input_video: str,
    input_audio: str,
    output_dir: str,
    clip_id: str,
    total_duration: float,
    min_silence_duration: float = 0.40,
) -> tuple[str, str, float]:
    """Backwards-compatible asynchronous wrapper for dead-air trimming."""
    out_dir = Path(output_dir)
    out_v = str(out_dir / f"{clip_id}_deadair_cut.mp4")
    out_a = str(out_dir / f"{clip_id}_deadair_cut.m4a")

    loop = asyncio.get_running_loop()
    v, a, dur, _, _ = await loop.run_in_executor(
        None,
        cut_dead_air_sync,
        input_video,
        input_audio,
        out_v,
        out_a,
        total_duration,
        min_silence_duration,
        0.0,
        None,
    )
    return v, a, dur


async def process_dead_air_synced(
    input_video: str,
    input_audio: str,
    output_dir: str,
    clip_id: str,
    total_slice_duration: float,
    clip_offset_sec: float,
    clip_duration_sec: float,
    segments: list[TranscriptSegment],
    min_silence_duration: float = 0.40,
) -> tuple[str, str, float, float, list[TranscriptSegment]]:
    """
    Cuts dead-air strictly inside the active clip range and remaps subtitle timestamps
    so audio, video, and captions stay frame-locked.
    """
    out_dir = Path(output_dir)
    out_v = str(out_dir / f"{clip_id}_deadair_cut.mp4")
    out_a = str(out_dir / f"{clip_id}_deadair_cut.m4a")

    loop = asyncio.get_running_loop()
    cut_v, cut_a, new_dur, new_rel_start, keep = await loop.run_in_executor(
        None,
        cut_dead_air_sync,
        input_video,
        input_audio,
        out_v,
        out_a,
        total_slice_duration,
        min_silence_duration,
        clip_offset_sec,
        clip_duration_sec,
    )

    if cut_v != input_video and segments:
        synced_segments = remap_segments_to_keep_intervals(
            segments=segments,
            keep_intervals=keep,
            clip_offset_sec=clip_offset_sec,
        )
    else:
        synced_segments = segments

    return cut_v, cut_a, new_dur, new_rel_start, synced_segments


def _coalesce_keep_intervals_for_cap(
    keep: list[KeepInterval],
    max_intervals: int = 8,
) -> list[KeepInterval]:
    """Ensure filtergraph stays compact by merging the shortest silent gaps if > max_intervals."""
    merged = list(keep)
    while len(merged) > max_intervals:
        # Find adjacent pair with smallest silence gap between them
        best_i = 0
        best_gap = float("inf")
        for i in range(len(merged) - 1):
            gap = merged[i + 1].start - merged[i].end
            if gap < best_gap:
                best_gap = gap
                best_i = i
        merged[best_i : best_i + 2] = [KeepInterval(start=merged[best_i].start, end=merged[best_i + 1].end)]
    return merged


async def process_dead_air_clip_synced(
    input_audio: str,
    output_dir: str,
    clip_id: str,
    total_slice_duration: float,
    clip_offset_sec: float,
    clip_duration_sec: float,
    segments: list[TranscriptSegment],
    min_silence_duration: float = 0.35,
    crossfade_sec: float = 0.020,
) -> tuple[str, float, list[KeepInterval], list[TranscriptSegment], list[float], bool]:
    """
    Click-free audio dead-air trim using FFmpeg `acrossfade=d=0.020:c1=tri:c2=tri`
    without rendering an intermediate cut MP4 (video keep trims run in single-pass NVENC).

    Returns:
      (audio_path, new_duration_sec, keep_intervals, remapped_segments, top_jump_cut_times_rel, audio_already_trimmed_to_clip)
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path
    out_dir = Path(output_dir)
    out_a = str((out_dir / f"{clip_id}_deadair_audio.m4a").resolve())

    window_end = min(total_slice_duration, clip_offset_sec + clip_duration_sec)
    window_dur = max(0.5, window_end - clip_offset_sec)

    loop = asyncio.get_running_loop()

    def _run_audio_splice() -> tuple[str, float, list[KeepInterval], list[float], bool]:
        silence = detect_silence_sync(input_audio, min_silence_duration=min_silence_duration)
        keep_raw = calculate_keep_intervals(
            total_duration=window_end,
            silence_intervals=silence,
            window_start=clip_offset_sec,
        )
        # Filter micro segments smaller than 3*crossfade to prevent acrossfade underflow
        keep = [k for k in keep_raw if (k.end - k.start) > (crossfade_sec * 4.0)]
        if not keep:
            keep = [KeepInterval(start=clip_offset_sec, end=window_end)]
        keep = _coalesce_keep_intervals_for_cap(keep, max_intervals=8)

        covers_full = (
            len(keep) == 1
            and abs(keep[0].start - clip_offset_sec) <= 0.15
            and abs(keep[0].end - window_end) <= 0.15
        )
        if covers_full:
            logger.info("No dead-air cuts needed in [%.2fs..%.2fs] — bypassing intermediate cut", clip_offset_sec, window_end)
            return input_audio, window_dur, keep, [], False

        filter_parts: list[str] = []
        for idx, k in enumerate(keep):
            filter_parts.append(
                f"[0:a]atrim=start={k.start:.3f}:end={k.end:.3f},asetpts=PTS-STARTPTS,aresample=48000[ka{idx}]"
            )

        if len(keep) == 1:
            filter_parts.append("[ka0]acopy[aout]")
            out_label = "[aout]"
        else:
            cur_label = "[ka0]"
            for idx in range(1, len(keep)):
                nxt_label = f"[ka{idx}]"
                out_lbl = "[aout]" if idx == len(keep) - 1 else f"[amix{idx}]"
                filter_parts.append(
                    f"{cur_label}{nxt_label}acrossfade=d={crossfade_sec:.3f}:c1=tri:c2=tri{out_lbl}"
                )
                cur_label = out_lbl
            out_label = "[aout]"

        cmd = [
            ffmpeg_bin, "-y", "-loglevel", "error",
            "-i", str(Path(input_audio).resolve()),
            "-filter_complex", ";".join(filter_parts),
            "-map", out_label,
            "-ac", "2", "-ar", "48000",
            "-c:a", "aac", "-b:a", "192k",
            out_a,
        ]
        res = _run_cmd(cmd, timeout=90)
        if res.returncode != 0 or not Path(out_a).is_file():
            logger.warning("Audio acrossfade splice failed (%s) — keeping uncut clip", res.stderr)
            full_keep = [KeepInterval(start=clip_offset_sec, end=window_end)]
            return input_audio, window_dur, full_keep, [], False

        new_dur = sum(k.end - k.start for k in keep) - max(0, len(keep) - 1) * crossfade_sec
        # Record cut seam times weighted by removed silence duration (pick top 3 largest cuts for SFX pops)
        seam_candidates: list[tuple[float, float]] = []
        cursor = 0.0
        for idx in range(len(keep) - 1):
            seg_len = keep[idx].end - keep[idx].start
            seam_t = max(0.2, cursor + seg_len - crossfade_sec)
            removed_dur = max(0.0, keep[idx + 1].start - keep[idx].end)
            seam_candidates.append((removed_dur, round(seam_t, 3)))
            cursor += max(0.0, seg_len - crossfade_sec)

        seam_candidates.sort(key=lambda x: x[0], reverse=True)
        top_seams = sorted(t for (_, t) in seam_candidates[:3] if t < max(0.3, new_dur - 0.3))
        logger.info(
            "Click-free acrossfade dead-air splice: %d kept spans, saved %.2fs (new dur=%.2fs, %d pop seams)",
            len(keep), max(0.0, window_dur - new_dur), new_dur, len(top_seams),
        )
        return out_a, max(0.5, new_dur), keep, top_seams, True

    audio_out, new_dur, keep, pop_seams, audio_trimmed = await loop.run_in_executor(None, _run_audio_splice)

    if audio_trimmed and segments:
        synced_segments = remap_segments_to_keep_intervals(
            segments=segments,
            keep_intervals=keep,
            clip_offset_sec=clip_offset_sec,
            crossfade_sec=crossfade_sec,
        )
    else:
        synced_segments = segments

    return audio_out, new_dur, keep, synced_segments, pop_seams, audio_trimmed
