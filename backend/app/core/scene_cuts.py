"""
ViceClip Studio — Content-Aware Shot Boundary Detection (CPU / OpenCV)
======================================================================
Integrates PySceneDetect (`AdaptiveDetector`) cleanly on CPU (0 GPU VRAM)
so Shorts clip start/end boundaries snap onto actual camera shot cuts
instead of slicing awkwardly a few frames before or after a scene switch.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger("viceclip.scene_cuts")


def detect_scene_boundaries_sync(
    video_path: str | Path,
    *,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    adaptive_threshold: float = 3.0,
    min_scene_len_frames: int = 15,
) -> list[float]:
    """
    Detect camera shot-cut timestamps (in seconds) within [start_sec, end_sec].
    Runs strictly on CPU via OpenCV/PySceneDetect (0 VRAM). Returns `[]` cleanly
    if PySceneDetect is unavailable or the video cannot be decoded.
    """
    path = Path(video_path)
    if not path.is_file() or os.path.getsize(path) == 0:
        return []

    try:
        from scenedetect import detect
        from scenedetect.detectors import AdaptiveDetector
    except ImportError:
        logger.debug("scenedetect not installed; skipping content-aware shot detection")
        return []

    detector = AdaptiveDetector(
        adaptive_threshold=adaptive_threshold,
        min_scene_len=max(1, int(min_scene_len_frames)),
    )
    start_arg: float | None = float(start_sec) if start_sec > 0.0 else None
    end_arg: float | None = float(end_sec) if (end_sec is not None and end_sec > start_sec) else None

    try:
        scene_list = detect(
            str(path),
            detector=detector,
            start_time=start_arg,
            end_time=end_arg,
            show_progress=False,
            backend="opencv",
        )
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        logger.warning("PySceneDetect failed on %s: %s", path.name, exc)
        return []

    if not scene_list or len(scene_list) <= 1:
        return []

    # Cut points are the start timestamps of each subsequent shot after the first.
    cuts: list[float] = []
    for scene_start, _scene_end in scene_list[1:]:
        sec = round(float(scene_start.seconds), 3)
        if not cuts or abs(sec - cuts[-1]) > 0.05:
            cuts.append(sec)
    return cuts


def snap_boundaries_to_scene_cuts(
    desired_start: float,
    desired_end: float,
    scene_cuts: list[float],
    *,
    video_duration: float | None = None,
    max_shift_sec: float = 2.0,
    min_duration_sec: float = 12.0,
    max_duration_sec: float = 65.0,
) -> tuple[float, float, bool]:
    """
    Snap clip start and end times onto nearby camera shot boundaries while
    preserving safe clip duration bounds (`[min_duration_sec, max_duration_sec]`).

    Returns `(snapped_start, snapped_end, changed)`.
    """
    orig_start = max(0.0, float(desired_start))
    orig_end = float(desired_end)
    if video_duration is not None and video_duration > 0:
        orig_end = min(orig_end, float(video_duration))

    if not scene_cuts or orig_end <= orig_start or max_shift_sec <= 0.0:
        return round(orig_start, 3), round(orig_end, 3), False

    valid_cuts = sorted(c for c in scene_cuts if c >= 0.0)
    if not valid_cuts:
        return round(orig_start, 3), round(orig_end, 3), False

    def _nearest_cut(target: float) -> float | None:
        near = [c for c in valid_cuts if abs(c - target) <= max_shift_sec]
        if not near:
            return None
        return min(near, key=lambda c: abs(c - target))

    cand_start = _nearest_cut(orig_start)
    cand_end = _nearest_cut(orig_end)

    new_start = cand_start if cand_start is not None else orig_start
    new_end = cand_end if cand_end is not None else orig_end
    if video_duration is not None and video_duration > 0:
        new_end = min(new_end, float(video_duration))

    duration = new_end - new_start
    if duration < min_duration_sec or duration > max_duration_sec:
        # Try keeping just one snapped boundary before giving up.
        if cand_start is not None and min_duration_sec <= (orig_end - cand_start) <= max_duration_sec:
            new_start, new_end = cand_start, orig_end
        elif cand_end is not None and min_duration_sec <= (cand_end - orig_start) <= max_duration_sec:
            new_start, new_end = orig_start, cand_end
        else:
            return round(orig_start, 3), round(orig_end, 3), False

    changed = abs(new_start - orig_start) > 0.01 or abs(new_end - orig_end) > 0.01
    return round(new_start, 3), round(new_end, 3), changed
