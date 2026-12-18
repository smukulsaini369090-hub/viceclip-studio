"""
Programmatic Media Output Quality Gate (100% CPU-only, CI-safe, offline).

Runs real end-to-end rendering stages (slicer -> dead-air acrossfade trim ->
broadcast -14 LUFS mastering -> framing -> kinetic ASS captions -> Dual-Hook
render -> Laplacian cover extraction) on synthetic FFmpeg fixtures and asserts
institutional-grade YouTube Shorts deliverable specifications:
  1. 1080x1920 (SAR 1:1, DAR 9:16), H.264, yuv420p, bt709 (even from 10-bit HDR), CFR
  2. Streaming +faststart MP4 box order (`moov` strictly before `mdat`)
  3. 48 kHz stereo AAC, normalized loudness near -14 LUFS, true peak <= -0.5 dBTP
  4. Silent (no audio track) video graceful end-to-end handling
  5. Monotonic, in-bounds, properly escaped `.ass` captions inside Shorts safe margins
  6. Valid, non-black 1080x1920 `cover.png` + Dual-Hook A/B outputs + zero leftover `.tmp`
"""

from __future__ import annotations

import json
import math
import re
import shutil
import struct
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.config import get_settings
from app.core.ass_captions import generate_ass_file
from app.core.audio_shield import measure_audio_loudness_sync, mix_soundtrack_and_sfx
from app.core.dead_air import process_dead_air_clip_synced
from app.core.framing_engine import BoundingBox, compile_framing_filter
from app.core.nvenc_renderer import (
    extract_cover_thumbnail_sync,
    render_dual_hook_single_pass_sync,
    render_short_sync,
)
from app.core.slicer import slice_local_clip_sync
from app.db.models import TranscriptSegment
from app.services.local_extractor import probe_local_video


def _ff_bins() -> tuple[str, str]:
    cfg = get_settings()
    ff = cfg.ffmpeg_path if Path(cfg.ffmpeg_path).is_file() else (shutil.which("ffmpeg") or cfg.ffmpeg_path)
    fp = cfg.resolved_ffprobe_path if Path(cfg.resolved_ffprobe_path).is_file() else (shutil.which("ffprobe") or cfg.resolved_ffprobe_path)
    assert shutil.which(ff) or Path(ff).is_file(), "ffmpeg binary is required for media quality gate"
    assert shutil.which(fp) or Path(fp).is_file(), "ffprobe binary is required for media quality gate"
    return ff, fp


def _probe_json(ffprobe: str, media_path: Path) -> dict:
    res = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(media_path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def _parse_ratio(raw: str) -> float:
    text = (raw or "0/1").strip()
    if "/" in text:
        num, den = text.split("/", 1)
        d = float(den)
        return float(num) / d if d > 0 else 0.0
    return float(text)


def _top_level_mp4_boxes(mp4_path: Path) -> list[tuple[str, int]]:
    """Return `(fourcc, file_offset)` list of top-level ISO BMFF MP4 atoms."""
    size = mp4_path.stat().st_size
    boxes: list[tuple[str, int]] = []
    with mp4_path.open("rb") as fh:
        offset = 0
        while offset + 8 <= size:
            fh.seek(offset)
            hdr = fh.read(8)
            if len(hdr) < 8:
                break
            box_size, box_type_b = struct.unpack(">I4s", hdr)
            box_type = box_type_b.decode("latin-1", errors="replace")
            if box_size == 1:
                ext = fh.read(8)
                if len(ext) < 8:
                    break
                box_size = struct.unpack(">Q", ext)[0]
            elif box_size == 0:
                box_size = size - offset
            if box_size < 8:
                break
            boxes.append((box_type, offset))
            offset += box_size
    return boxes


def _parse_ass_time(ts: str) -> float:
    m = re.match(r"^(\d+):(\d{2}):(\d{2})\.(\d{2})$", ts.strip())
    assert m, f"Invalid ASS timestamp: {ts}"
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 100.0


def _measure_mean_volume_db(ffmpeg_bin: str, media_path: Path) -> float:
    res = subprocess.run(
        [ffmpeg_bin, "-v", "info", "-i", str(media_path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    combined = (res.stderr or "") + "\n" + (res.stdout or "")
    m = re.search(r"mean_volume:\s*([-+]?[0-9.]+)\s*dB", combined)
    assert m, f"volumedetect missing mean_volume: {combined[-400:]}"
    return float(m.group(1))


def _strip_ass_override_tags(text: str) -> str:
    return re.sub(r"\{[^{}]*\}", "", text)


@pytest.mark.asyncio
async def test_shorts_output_quality_gate_hdr_deadair_dualhook_and_cover(tmp_path: Path) -> None:
    ff, ffprobe = _ff_bins()
    cfg = get_settings()

    # Build a synthetic 10-bit HDR 16:9 fixture with bright moving pattern + speech-like tone bursts
    # separated by a real ~0.85s dead-air silence pause (t=1.6..2.45s)
    src_hdr = tmp_path / "hdr_source_with_pause.mp4"
    res = subprocess.run(
        [
            ff, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=duration=4.2:size=1280x720:rate=30",
            "-f", "lavfi", "-i", "aevalsrc='0.45*sin(2*PI*220*t)*(1+0.35*sin(2*PI*3*t))*if(between(t,1.60,2.45),0,1)':d=4.2:s=48000",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p10le",
            "-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc",
            "-ac", "2", "-ar", "48000", "-c:a", "aac", "-b:a", "192k",
            "-shortest", str(src_hdr),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, f"Could not create synthetic 10-bit HDR fixture: {res.stderr}"

    # 1. Probe HDR source metadata
    meta = probe_local_video(str(src_hdr))
    assert meta.is_hdr is True
    assert meta.width == 1280 and meta.height == 720

    # 2. Pass 3: CPU-safe normalized slice
    work_dir = tmp_path / "render_gate"
    sliced = slice_local_clip_sync(
        source_video=str(src_hdr),
        clip_id="gate_1",
        start_sec=0.0,
        end_sec=4.0,
        output_dir=str(work_dir),
        media_metadata=meta.model_dump(),
        pre_roll_sec=0.0,
        post_roll_sec=0.0,
        use_nvenc=False,
    )

    # 3. Pass 4A: Dead-air trim + timestamp sync (includes hostile ASS characters)
    raw_segments = [
        TranscriptSegment(text="WAIT", start=0.10, end=0.45, confidence=0.98, is_power=True),
        TranscriptSegment(text="{look}", start=0.50, end=0.95, confidence=0.95),
        TranscriptSegment(text=r"C:\secret", start=1.00, end=1.45, confidence=0.94),
        TranscriptSegment(text="STOP!", start=2.60, end=3.10, confidence=0.99, is_power=True),
        TranscriptSegment(text="NOW", start=3.15, end=3.65, confidence=0.97),
    ]
    audio_cut, final_dur, keep_intervals, synced_segs, _, audio_trimmed = await process_dead_air_clip_synced(
        input_audio=sliced.audio_path,
        output_dir=str(work_dir),
        clip_id="gate_1",
        total_slice_duration=sliced.total_slice_duration_sec,
        clip_offset_sec=sliced.relative_start_sec,
        clip_duration_sec=sliced.target_duration_sec,
        segments=raw_segments,
        min_silence_duration=0.35,
        crossfade_sec=0.020,
    )
    assert audio_trimmed is True, "Expected synthetic 0.85s pause to trigger dead-air acrossfade trim"
    assert final_dur < sliced.target_duration_sec - 0.3

    # 4. Pass 4B: Unified -14 LUFS broadcast mastering (no music bed)
    mastered_audio = str(work_dir / "gate_1_sfx_mixed.m4a")
    final_audio_path = mix_soundtrack_and_sfx(
        primary_audio_path=audio_cut,
        output_mixed_path=mastered_audio,
        target_duration_sec=final_dur,
        enable_music_bed=False,
        add_hook_whoosh=False,
        add_bass_impact=False,
        apply_broadcast_master=True,
    )

    # 5. Pass 4C: Framing + Kinetic ASS captions
    framing_filter = compile_framing_filter(
        is_split_screen=False,
        facecam_box=None,
        gameplay_box=BoundingBox(x=0.3418, y=0.0, w=0.3164, h=1.0),
        input_label="v_trimmed",
    )
    ass_a = Path(
        generate_ass_file(
            segments=synced_segs,
            output_ass_path=str(work_dir / "gate_1_subs_a.ass"),
            top_banner_text="WAIT FOR {THIS} END",
            theme_name="vice_city_neon",
            words_per_phrase=3,
        )
    )
    ass_b = Path(
        generate_ass_file(
            segments=synced_segs,
            output_ass_path=str(work_dir / "gate_1_subs_b.ass"),
            top_banner_text="DID YOU MISS THIS?",
            theme_name="rockstar_bold",
            words_per_phrase=1,
        )
    )

    # Verify ASS safe-zone margins, resolution, monotonic ordering, bounds & escaping
    ass_text = ass_a.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in ass_text
    assert "PlayResY: 1920" in ass_text
    default_style = next(ln for ln in ass_text.splitlines() if ln.startswith("Style: Default,"))
    style_fields = default_style.split(",")
    margin_l, margin_r, margin_v = int(style_fields[19]), int(style_fields[20]), int(style_fields[21])
    assert margin_l >= 60 and margin_r >= 60, f"Horizontal margins too tight: {margin_l}/{margin_r}"
    assert margin_v >= 400, f"Vertical caption margin collides with Shorts UI: {margin_v}"

    cap_starts: list[float] = []
    for line in ass_text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 9)
        layer = int(parts[0].split(":", 1)[1].strip())
        t_start = _parse_ass_time(parts[1])
        t_end = _parse_ass_time(parts[2])
        payload = parts[9]
        assert 0.0 <= t_start < t_end, f"Invalid caption interval: {parts[1]} -> {parts[2]}"
        if layer == 0:
            assert t_end <= final_dur + 0.35, f"Caption exceeds trimmed clip duration ({t_end} > {final_dur})"
            cap_starts.append(t_start)
            plain = _strip_ass_override_tags(payload)
            assert "{" not in plain and "}" not in plain, f"Unescaped brace leaked into caption: {plain}"
            assert "\\" not in plain, f"Unescaped backslash leaked into caption: {plain}"
    assert cap_starts == sorted(cap_starts) and len(cap_starts) >= 3

    # 6. Pass 4D: Single-pass Dual-Hook A/B render via libx264 (CI-safe)
    out_a = work_dir / "gate_1_variant_A.mp4"
    out_b = work_dir / "gate_1_variant_B.mp4"
    path_a, path_b, enc_used = render_dual_hook_single_pass_sync(
        input_video_path=sliced.video_path,
        input_audio_path=final_audio_path,
        ass_a_path=str(ass_a),
        ass_b_path=str(ass_b),
        output_a_mp4_path=str(out_a),
        output_b_mp4_path=str(out_b),
        framing_filter_str=framing_filter,
        relative_start_sec=sliced.relative_start_sec,
        clip_duration_sec=final_dur,
        encoder_name="libx264",
        target_fps=30,
        enable_retention_bar=True,
        enable_loop_bridge=True,
        keep_intervals=keep_intervals,
        audio_rel_start_sec=0.0,
    )
    assert enc_used == "libx264"
    assert not list(work_dir.glob("*_tmp.mp4")), "Stray _tmp.mp4 artifact left behind after Dual-Hook render"

    # 7. Verify BOTH Variant A and Variant B MP4 technical & streaming specs
    for variant_path in (Path(path_a), Path(path_b)):
        assert variant_path.is_file() and variant_path.stat().st_size > 10_000
        info = _probe_json(ffprobe, variant_path)
        v_stream = next(s for s in info["streams"] if s["codec_type"] == "video")
        a_stream = next(s for s in info["streams"] if s["codec_type"] == "audio")

        assert int(v_stream["width"]) == 1080
        assert int(v_stream["height"]) == 1920
        assert v_stream.get("sample_aspect_ratio") == "1:1"
        assert v_stream.get("display_aspect_ratio") == "9:16"
        assert v_stream["codec_name"] == "h264"
        assert v_stream["pix_fmt"] == "yuv420p"
        assert v_stream.get("color_primaries") == "bt709"
        assert v_stream.get("color_transfer") == "bt709"
        assert v_stream.get("color_space") == "bt709"

        r_fps = _parse_ratio(v_stream["r_frame_rate"])
        avg_fps = _parse_ratio(v_stream["avg_frame_rate"])
        assert r_fps > 0 and avg_fps > 0
        assert abs(r_fps - avg_fps) / max(r_fps, avg_fps) <= 0.02, f"VFR drift detected: {r_fps} vs {avg_fps}"

        dur = float(info["format"]["duration"])
        assert dur >= 1.5

        boxes = dict(_top_level_mp4_boxes(variant_path))
        assert "moov" in boxes and "mdat" in boxes, f"Missing MP4 atoms: {boxes}"
        assert boxes["moov"] < boxes["mdat"], f"+faststart violated: moov@{boxes['moov']} >= mdat@{boxes['mdat']}"

        assert a_stream["codec_name"] == "aac"
        assert int(a_stream["channels"]) == 2
        assert int(a_stream["sample_rate"]) == 48000

    # 8. Audio loudness & non-silence check on Variant A
    loud = measure_audio_loudness_sync(path_a)
    assert loud is not None, "ebur128/loudnorm measurement failed on Variant A"
    input_i = float(loud["input_i"])
    input_tp = float(loud["input_tp"])
    assert math.isfinite(input_i) and -17.5 <= input_i <= -11.0, f"Integrated loudness out of tolerance: {input_i} LUFS"
    assert math.isfinite(input_tp) and input_tp <= -0.5, f"True peak clipped: {input_tp} dBTP"
    mean_db = _measure_mean_volume_db(cfg.ffmpeg_path, Path(path_a))
    assert mean_db > -40.0, f"Audio unexpectedly silent: {mean_db} dB"

    # 9. Cover PNG validity, 1080x1920 size, and non-black luminance/variance check
    cover_png = Path(
        extract_cover_thumbnail_sync(
            path_a,
            str(work_dir / "gate_1_cover.png"),
            timestamp_sec=1.0,
            cover_title="STOPPED THE TRAIN!",
        )
    )
    assert cover_png.is_file() and cover_png.stat().st_size > 2048
    with Image.open(cover_png) as img:
        assert img.format == "PNG"
        assert img.size == (1080, 1920)
        arr = np.asarray(img.convert("L"), dtype=np.float32)
        mean_lum = float(arr.mean())
        std_lum = float(arr.std())
        assert mean_lum > 10.0, f"Cover appears solid black (mean luminance={mean_lum:.2f})"
        assert std_lum > 8.0, f"Cover lacks visual contrast (std dev={std_lum:.2f})"
    print(
        f"QUALITY_GATE_METRICS: res=1080x1920 pix_fmt=yuv420p color=bt709 "
        f"moov_offset={boxes['moov']} mdat_offset={boxes['mdat']} "
        f"lufs={input_i:.2f} tp_dbtp={input_tp:.2f} mean_db={mean_db:.2f} "
        f"cover_lum={mean_lum:.1f} cover_std={std_lum:.1f} "
        f"trimmed_dur={final_dur:.2f}s margins={margin_l}/{margin_r}/{margin_v}"
    )


def test_silent_video_renders_clean_1080x1920_mp4(tmp_path: Path) -> None:
    """Silent (0 audio track) input renders valid 1080x1920 H.264/AAC MP4 without crashing."""
    ff, ffprobe = _ff_bins()
    src_silent = tmp_path / "silent_game.mp4"
    subprocess.run(
        [
            ff, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=2.0:size=640x360:rate=30",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-an", str(src_silent),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    meta = probe_local_video(str(src_silent))
    assert meta.audio_tracks == []

    work_dir = tmp_path / "silent_out"
    sliced = slice_local_clip_sync(
        source_video=str(src_silent),
        clip_id="silent_1",
        start_sec=0.0,
        end_sec=1.5,
        output_dir=str(work_dir),
        media_metadata=meta.model_dump(),
        pre_roll_sec=0.0,
        post_roll_sec=0.0,
        use_nvenc=False,
    )
    ass_path = generate_ass_file(
        segments=[],
        output_ass_path=str(work_dir / "silent_1.ass"),
        top_banner_text="SILENT CLIP",
    )
    framing = compile_framing_filter(
        is_split_screen=False,
        facecam_box=None,
        gameplay_box=BoundingBox(x=0.3418, y=0.0, w=0.3164, h=1.0),
        input_label="v_trimmed",
    )
    out_mp4, enc_used = render_short_sync(
        input_video_path=sliced.video_path,
        input_audio_path=sliced.audio_path,
        ass_subtitles_path=ass_path,
        output_mp4_path=str(work_dir / "silent_1_variant_A.mp4"),
        framing_filter_str=framing,
        relative_start_sec=0.0,
        clip_duration_sec=1.5,
        encoder_name="libx264",
        target_fps=30,
        enable_retention_bar=False,
    )
    assert enc_used == "libx264"
    info = _probe_json(ffprobe, Path(out_mp4))
    v_stream = next(s for s in info["streams"] if s["codec_type"] == "video")
    a_stream = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert int(v_stream["width"]) == 1080 and int(v_stream["height"]) == 1920
    assert v_stream["pix_fmt"] == "yuv420p"
    assert a_stream["codec_name"] == "aac" and int(a_stream["sample_rate"]) == 48000
    boxes = dict(_top_level_mp4_boxes(Path(out_mp4)))
    assert boxes["moov"] < boxes["mdat"]
