"""Tests for CPU PySceneDetect camera shot boundary detection and slicer snapping."""

from __future__ import annotations

from pathlib import Path

from app.config import get_settings
from app.core.proc_utils import run_subprocess_safe
from app.core.scene_cuts import (
    detect_scene_boundaries_sync,
    snap_boundaries_to_scene_cuts,
)
from app.core.slicer import slice_clip_sync


def test_snap_boundaries_math_and_duration_guards() -> None:
    """Snap boundaries within max_shift_sec while honoring duration bounds."""
    cuts = [9.4, 29.8, 52.0]
    start, end, changed = snap_boundaries_to_scene_cuts(
        desired_start=10.0,
        desired_end=30.3,
        scene_cuts=cuts,
        video_duration=60.0,
        max_shift_sec=1.5,
        min_duration_sec=12.0,
        max_duration_sec=40.0,
    )
    assert changed is True
    assert start == 9.4
    assert end == 29.8

    # Must not snap when closest cut exceeds max_shift_sec
    u_start, u_end, u_changed = snap_boundaries_to_scene_cuts(
        desired_start=15.0,
        desired_end=40.0,
        scene_cuts=cuts,
        max_shift_sec=1.0,
    )
    assert (u_start, u_end, u_changed) == (15.0, 40.0, False)

    # Must revert snap that violates min_duration_sec
    s2, e2, ch2 = snap_boundaries_to_scene_cuts(
        desired_start=10.0,
        desired_end=22.0,
        scene_cuts=[11.9, 20.1],
        max_shift_sec=2.0,
        min_duration_sec=12.0,
    )
    assert ch2 is False
    assert (s2, e2) == (10.0, 22.0)


def test_pyscenedetect_real_synthetic_multishot_and_slicer(tmp_path: Path) -> None:
    """Generate a real 2-shot MP4 + WAV via FFmpeg, detect the t=2.5s cut, and slice onto it."""
    cfg = get_settings()
    if not cfg.ffmpeg_ok:
        cfg.scan_capabilities()
    ffmpeg_bin = cfg.ffmpeg_path

    shot_a = tmp_path / "shot_a.mp4"
    shot_b = tmp_path / "shot_b.mp4"
    merged_mp4 = tmp_path / "multishot.mp4"
    src_m4a = tmp_path / "multishot.m4a"
    concat_txt = tmp_path / "concat.txt"

    # Build 2.5s bright red shot + 2.5s bright blue shot (30fps, high visual contrast cut at 2.5s)
    run_subprocess_safe(
        [ffmpeg_bin, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=320x180:r=30:d=2.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(shot_a)],
        timeout=30,
        check=True,
    )
    run_subprocess_safe(
        [ffmpeg_bin, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=30:d=2.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(shot_b)],
        timeout=30,
        check=True,
    )
    concat_txt.write_text(f"file '{shot_a.as_posix()}'\nfile '{shot_b.as_posix()}'\n", encoding="utf-8")
    run_subprocess_safe(
        [ffmpeg_bin, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(merged_mp4)],
        timeout=30,
        check=True,
    )
    run_subprocess_safe(
        [ffmpeg_bin, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=5.0", "-c:a", "aac", str(src_m4a)],
        timeout=30,
        check=True,
    )

    cuts = detect_scene_boundaries_sync(merged_mp4, adaptive_threshold=2.0, min_scene_len_frames=10)
    assert any(2.0 <= c <= 3.0 for c in cuts), f"Expected cut near 2.5s, got {cuts}"

    sliced = slice_clip_sync(
        source_video=str(merged_mp4),
        source_audio=str(src_m4a),
        clip_id="scene_test_1",
        start_sec=2.1,
        end_sec=4.6,
        output_dir=str(tmp_path / "out"),
        pre_roll_sec=0.5,
        post_roll_sec=0.2,
        snap_to_scenes=True,
    )
    assert abs(sliced.source_start_sec - 2.5) <= 0.3
    assert Path(sliced.video_path).is_file() and Path(sliced.video_path).stat().st_size > 0
    assert Path(sliced.audio_path).is_file() and Path(sliced.audio_path).stat().st_size > 0
