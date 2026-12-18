"""Tests for deterministic NVENC -> CPU libx264 (-preset veryfast) fallback."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from app.core.nvenc_renderer import (
    render_dual_hook_single_pass_sync,
    render_short_sync,
)


def test_render_short_sync_falls_back_to_libx264_veryfast_on_nvenc_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When h264_nvenc fails, render_short_sync must deterministically fall back to libx264 -preset veryfast."""
    vid = tmp_path / "in.mp4"
    aud = tmp_path / "in.m4a"
    ass = tmp_path / "sub.ass"
    out_mp4 = tmp_path / "out.mp4"
    for p in (vid, aud, ass):
        p.write_bytes(b"stub")

    cmds_seen: list[list[str]] = []

    def fake_run_cmd(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess[str]:
        cmds_seen.append(cmd)
        if "h264_nvenc" in cmd:
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=1,
                stdout="",
                stderr="Cannot load nvEncodeAPI64.dll / NVENC init failed",
            )
        target_out = Path(cmd[-1])
        target_out.write_bytes(b"ftypmp42mockdata")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.config.ViceClipSettings.verified_encoders", property(lambda self: ["h264_nvenc", "libx264"]))
    monkeypatch.setattr("app.core.nvenc_renderer._run_cmd", fake_run_cmd)
    monkeypatch.setattr("app.core.nvenc_renderer._verify_mp4_decodable", lambda p, ff: p.is_file())

    out_path, enc_used = render_short_sync(
        input_video_path=str(vid),
        input_audio_path=str(aud),
        ass_subtitles_path=str(ass),
        output_mp4_path=str(out_mp4),
        framing_filter_str="scale=1080:1920",
        relative_start_sec=0.0,
        clip_duration_sec=5.0,
        encoder_name="h264_nvenc",
    )

    assert enc_used == "libx264"
    assert Path(out_path).is_file()
    assert len(cmds_seen) == 2
    assert "h264_nvenc" in cmds_seen[0]
    fb_cmd = cmds_seen[1]
    assert "libx264" in fb_cmd
    assert "veryfast" in fb_cmd


def test_dual_hook_nvenc_failure_falls_back_directly_to_libx264(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When Dual-Hook single-pass NVENC fails, sequential fallback forces libx264 directly."""
    vid = tmp_path / "in.mp4"
    aud = tmp_path / "in.m4a"
    ass_a = tmp_path / "a.ass"
    ass_b = tmp_path / "b.ass"
    out_a = tmp_path / "a.mp4"
    out_b = tmp_path / "b.mp4"
    for p in (vid, aud, ass_a, ass_b):
        p.write_bytes(b"stub")

    encoders_requested: list[str] = []

    def fake_run_cmd(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=1,
            stdout="",
            stderr="OpenEncodeSessionEx failed: incompatible NVENC driver",
        )

    def fake_render_short(
        input_video_path: str,
        input_audio_path: str,
        ass_subtitles_path: str,
        output_mp4_path: str,
        framing_filter_str: str,
        relative_start_sec: float,
        duration_sec: float,
        encoder_name: str,
        *args: object,
    ) -> tuple[str, str]:
        encoders_requested.append(encoder_name)
        Path(output_mp4_path).write_bytes(b"ftypmp42mockdata")
        return output_mp4_path, encoder_name

    monkeypatch.setattr("app.core.nvenc_renderer._run_cmd", fake_run_cmd)
    monkeypatch.setattr("app.core.nvenc_renderer.render_short_sync", fake_render_short)

    pa, pb, enc = render_dual_hook_single_pass_sync(
        input_video_path=str(vid),
        input_audio_path=str(aud),
        ass_a_path=str(ass_a),
        ass_b_path=str(ass_b),
        output_a_mp4_path=str(out_a),
        output_b_mp4_path=str(out_b),
        framing_filter_str="scale=1080:1920",
        relative_start_sec=0.0,
        clip_duration_sec=5.0,
        encoder_name="h264_nvenc",
    )

    assert enc == "libx264"
    assert encoders_requested == ["libx264", "libx264"]
    assert Path(pa).is_file() and Path(pb).is_file()
