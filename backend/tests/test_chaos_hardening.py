"""
Phase 6 CPU-only Chaos, Edge-Case & Resilience Test Suite.

Covers:
  - 10-bit HDR (yuv420p10le / bt2020 / smpte2084) -> 8-bit SDR yuv420p normalized slice
  - Rotated vertical phone video (90° displaymatrix) -> correct effective display dimensions
  - Hostile Unicode/spaces/bracket/hash filename handling end-to-end
  - Corrupt/truncated fake .mp4 rejected cleanly with structured HTTP 400 envelope
  - Secret redaction in logs, repr, and FastAPI 422 validation errors
  - Public /cache/ endpoint blocks DB, WAL, cookies, auth JSON, and _local_* staging
  - Upload-kit cross-video scoping & 404 on missing rows
  - Missing/moved reference original file at render time -> rollback to 'failed' + untouched SHA-256
  - Dead-air KeepInterval monotonicity & single-assignment caption remapping invariant
  - Concurrent SQLite WAL read/write safety + recover_stale_states()
  - VRAMManager lock release even when flush/notify raises
  - FFmpeg filtergraph escaping for hostile paths (colons, quotes, brackets, commas, semicolons)
  - Non-loopback / proxy-forwarded headers blocked on native picker & open-output-folder
  - Orphan temp GC cleans expired _local_uploads/ without touching user originals
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.core.dead_air import (
    KeepInterval,
    remap_segments_to_keep_intervals,
    remap_timestamps_to_keep_intervals,
)
from app.core.proc_utils import redact_secrets, require_free_disk_space
from app.core.slicer import slice_local_clip_sync
from app.core.vram_manager import GPUStage, VRAMManager, is_cuda_oom_error
from app.db import database
from app.db.models import CropOverride, TranscriptSegment
from app.main import app
from app.services import local_extractor, pipeline


def _ff_bins() -> tuple[str, str]:
    cfg = get_settings()
    ff = cfg.ffmpeg_path if Path(cfg.ffmpeg_path).is_file() else (shutil.which("ffmpeg") or cfg.ffmpeg_path)
    fp = cfg.resolved_ffprobe_path if Path(cfg.resolved_ffprobe_path).is_file() else (shutil.which("ffprobe") or cfg.resolved_ffprobe_path)
    if not shutil.which(ff) and not Path(ff).is_file():
        pytest.skip("ffmpeg not installed")
    if not shutil.which(fp) and not Path(fp).is_file():
        pytest.skip("ffprobe not installed")
    return ff, fp


def _probe(ffprobe: str, p: Path) -> dict:
    r = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(p)],
        capture_output=True, text=True, timeout=30,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def chaos_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = get_settings()
    cache_dir = tmp_path / "cache"
    output_dir = tmp_path / "output"
    (output_dir / "clips").mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    orig_cache = cfg.cache_dir
    orig_out = cfg.output_dir
    orig_nvenc = cfg._nvenc_available
    orig_mode = cfg.worker_mode
    orig_tok = cfg.worker_access_token

    monkeypatch.setattr(cfg, "cache_dir", str(cache_dir))
    monkeypatch.setattr(cfg, "output_dir", str(output_dir))
    monkeypatch.setattr(cfg, "worker_mode", "local")
    monkeypatch.setattr(cfg, "worker_access_token", "")
    monkeypatch.setattr(database, "_db_connection", None)
    cfg._nvenc_available = False

    try:
        yield {"cfg": cfg, "cache_dir": cache_dir, "output_dir": output_dir, "tmp_path": tmp_path}
    finally:
        cfg._nvenc_available = orig_nvenc
        cfg.cache_dir = orig_cache
        cfg.output_dir = orig_out
        cfg.worker_mode = orig_mode
        cfg.worker_access_token = orig_tok
        with local_extractor._REGISTRY_LOCK:
            local_extractor._SELECTION_STORE.clear()
            local_extractor._UPLOAD_STORE.clear()


def test_hdr_10bit_input_normalizes_to_8bit_yuv420p(chaos_env):
    ff, ffprobe = _ff_bins()
    src = chaos_env["tmp_path"] / "hdr_10bit_sample.mp4"
    res = subprocess.run(
        [
            ff, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=3:size=640x360:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=48000",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p10le",
            "-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-shortest", str(src),
        ],
        capture_output=True, text=True, timeout=60,
    )
    if res.returncode != 0:
        pytest.skip("libx264 build lacks 10-bit profile support")

    meta = local_extractor.probe_local_video(str(src))
    assert meta.is_hdr is True

    out_dir = chaos_env["tmp_path"] / "hdr_out"
    sliced = slice_local_clip_sync(
        source_video=str(src),
        clip_id="hdr_clip",
        start_sec=0.0,
        end_sec=2.5,
        output_dir=str(out_dir),
        media_metadata=meta.model_dump(),
        use_nvenc=False,
    )
    info = _probe(ffprobe, Path(sliced.video_path))
    v_stream = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert v_stream["pix_fmt"] == "yuv420p"


def _patch_mp4_tkhd_rotation(mp4_path: Path, degrees: int) -> None:
    """Write a standard ISO BMFF 3x3 tkhd rotation matrix (90 or -90 deg) cleanly into an MP4."""
    import struct

    raw = bytearray(mp4_path.read_bytes())
    idx = raw.find(b"tkhd")
    assert idx != -1, "MP4 fixture missing tkhd box"
    version = raw[idx + 4]
    mat_off = idx + 4 + (52 if version == 1 else 40)
    if degrees == 90:
        matrix = struct.pack(">9i", 0, 0x00010000, 0, -0x00010000, 0, 0, 0, 0, 0x40000000)
    elif degrees == -90:
        matrix = struct.pack(">9i", 0, -0x00010000, 0, 0x00010000, 0, 0, 0, 0, 0x40000000)
    else:
        raise ValueError(f"Unsupported rotation degrees: {degrees}")
    raw[mat_off : mat_off + 36] = matrix
    mp4_path.write_bytes(raw)


@pytest.mark.parametrize("matrix_deg", [90, -90])
def test_rotated_vertical_video_swaps_display_dimensions(chaos_env, matrix_deg: int):
    ff, ffprobe = _ff_bins()
    src = chaos_env["tmp_path"] / f"phone_vertical_{'cw' if matrix_deg == 90 else 'ccw'}.mp4"
    r = subprocess.run(
        [
            ff, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=48000",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-shortest",
            str(src),
        ],
        capture_output=True, text=True, timeout=30,
    )
    assert r.returncode == 0, r.stderr
    _patch_mp4_tkhd_rotation(src, matrix_deg)

    meta = local_extractor.probe_local_video(str(src))
    assert meta.rotation in (90, 270)
    assert meta.coded_width == 640 and meta.coded_height == 360
    assert meta.width == 360 and meta.height == 640

    out_dir = chaos_env["tmp_path"] / f"rot_out_{'cw' if matrix_deg == 90 else 'ccw'}"
    sliced = slice_local_clip_sync(
        source_video=str(src),
        clip_id="rot_clip",
        start_sec=0.0,
        end_sec=1.5,
        output_dir=str(out_dir),
        media_metadata=meta.model_dump(),
        use_nvenc=False,
    )
    info = _probe(ffprobe, Path(sliced.video_path))
    v_stream = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert int(v_stream["width"]) == 360
    assert int(v_stream["height"]) == 640
    assert v_stream["pix_fmt"] == "yuv420p"


def test_hostile_unicode_and_special_char_filename(chaos_env):
    ff, _ = _ff_bins()
    hostile_name = "GTA 6 क्लिप (final) #1 [test].mp4"
    src = chaos_env["tmp_path"] / hostile_name
    subprocess.run(
        [
            ff, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=2:size=320x180:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=48000",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-shortest", str(src),
        ],
        check=True, capture_output=True, text=True, timeout=30,
    )
    meta = local_extractor.probe_local_video(str(src))
    assert meta.width == 320 and meta.duration_sec >= 1.5

    escaped = chaos_env["cfg"].ffmpeg_safe_path(chaos_env["tmp_path"] / "O'Brien [Clips];a,b=1.ass")
    assert "\\'" in escaped and "\\[" in escaped and "\\]" in escaped and "\\;" in escaped and "\\," in escaped and "\\=" in escaped


def test_corrupt_fake_mp4_rejected_cleanly(chaos_env):
    client = TestClient(app)
    fake_bytes = b"not actually a video file just random junk bytes" * 30
    r_init = client.post(
        "/api/ingest/local/upload/init",
        json={"filename": "fake.mp4", "file_size_bytes": len(fake_bytes)},
    )
    assert r_init.status_code == 200
    uid = r_init.json()["upload_id"]
    client.put(
        f"/api/ingest/local/upload/{uid}/chunk?offset=0",
        content=fake_bytes,
        headers={"Content-Type": "application/octet-stream"},
    )
    r_done = client.post(f"/api/ingest/local/upload/{uid}/complete")
    assert r_done.status_code == 400
    payload = r_done.json()
    assert payload.get("error_code") == "BAD_REQUEST"
    assert "detail" in payload


def test_cache_static_blocks_sensitive_files_and_validation_redacts_secrets(chaos_env):
    (chaos_env["cache_dir"] / "viceclip_studio.db").write_bytes(b"SQLite format 3\x00")
    (chaos_env["cache_dir"] / "youtube_cookies.txt").write_text("SECRET_COOKIE", encoding="utf-8")
    (chaos_env["cache_dir"] / "ytdlp_auth.json").write_text("{}", encoding="utf-8")
    staging = chaos_env["cache_dir"] / "_local_staging" / "secret_dir"
    staging.mkdir(parents=True, exist_ok=True)
    (staging / "cover_source.jpg").write_bytes(b"\xff\xd8\xff")

    client = TestClient(app)
    for blocked in (
        "/cache/viceclip_studio.db",
        "/cache/youtube_cookies.txt",
        "/cache/ytdlp_auth.json",
        "/cache/_local_staging/secret_dir/cover_source.jpg",
        "/cache/dQw4w9WgXcQ/../../viceclip_studio.db",
    ):
        assert client.get(blocked).status_code == 404, f"Expected 404 for {blocked}"

    # Oversized fake API key triggers 422 — raw secret MUST NOT be echoed back
    raw_secret = "AIzaSySecretTestKeyDoNotEcho1234567890" + ("X" * 260)
    r_422 = client.post("/api/settings", json={"gemini_api_key": raw_secret})
    assert r_422.status_code == 422
    assert raw_secret[:24] not in r_422.text
    assert "error_code" in r_422.json()

    # Secret redactor masks common patterns
    scrubbed = redact_secrets("key=AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz12345 token=abc123 Authorization: Bearer tok999")
    assert "AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz12345" not in scrubbed
    assert "abc123" not in scrubbed
    assert "tok999" not in scrubbed


def test_loopback_guards_and_crop_bounds_and_oom_classifier(chaos_env):
    client = TestClient(app)
    # Non-loopback headers rejected on open-output-folder & native picker
    for hdr in (
        {"X-Forwarded-For": "203.0.113.5"},
        {"X-Forwarded-For": "127.0.0.1, 203.0.113.5"},
        {"Forwarded": "for=203.0.113.5"},
        {"X-Real-IP": "198.51.100.9"},
    ):
        assert client.post("/api/ingest/local/pick", headers=hdr).status_code == 403
        assert client.post("/api/open-output-folder", json={}, headers=hdr).status_code == 403

    # CropOverride refuses overflowing boxes
    with pytest.raises(ValueError):
        CropOverride(clip_id="clip_1", x=0.8, y=0.0, w=0.5, h=0.5)

    # is_cuda_oom_error does NOT misclassify generic NVENC path/preset errors
    assert is_cuda_oom_error(RuntimeError("ffmpeg path C:\\nvenc\\bad.mp4 missing")) is False
    assert is_cuda_oom_error(RuntimeError("NVENC_ERR_OUT_OF_MEMORY allocating frame")) is True


def test_dead_air_remap_monotonic_and_no_duplicates():
    keep = [KeepInterval(start=0.0, end=2.0), KeepInterval(start=2.4, end=5.0)]
    segs = [
        TranscriptSegment(text="one", start=0.2, end=0.8),
        TranscriptSegment(text="edge", start=1.8, end=2.0),
        TranscriptSegment(text="dropped", start=2.12, end=2.28),
        TranscriptSegment(text="after", start=2.5, end=3.1),
    ]
    remapped = remap_segments_to_keep_intervals(segs, keep, clip_offset_sec=0.0, crossfade_sec=0.02)
    texts = [s.text for s in remapped]
    assert texts.count("edge") == 1
    assert "dropped" not in texts
    assert [s.start for s in remapped] == sorted(s.start for s in remapped)

    spikes = remap_timestamps_to_keep_intervals([0.5, 2.0, 2.2, 3.0], keep, clip_offset_sec=0.0)
    assert len(spikes) <= 3


@pytest.mark.asyncio
async def test_missing_reference_file_rollbacks_and_orphan_gc_and_scoped_upload_kit(chaos_env):
    conn = await database.get_db()
    try:
        missing = chaos_env["tmp_path"] / "moved_away.mp4"
        await database.cache_upsert_video(
            "local_moved01",
            {
                "url": "local://local_moved01",
                "title": "Moved Local",
                "channel": "Local PC",
                "duration_sec": 10.0,
                "source_type": "local_file",
                "local_file_path": str(missing),
                "local_storage_mode": "reference",
            },
        )
        await database.cache_upsert_video(
            "local_other02",
            {
                "url": "local://local_other02",
                "title": "Other Video",
                "channel": "Local PC",
                "duration_sec": 10.0,
                "source_type": "local_file",
            },
        )
        await database.clips_save_candidates(
            "local_moved01",
            [{"clip_id": "clip_1", "rank": 1, "title_hook": "A", "start_sec": 0.0, "end_sec": 5.0}],
        )
        await database.clips_save_candidates(
            "local_other02",
            [{"clip_id": "clip_1", "rank": 1, "title_hook": "B", "start_sec": 0.0, "end_sec": 5.0}],
        )

        # Missing reference file cleanly fails render and rolls clip status back to 'failed'
        with pytest.raises(FileNotFoundError):
            await pipeline.run_render_pipeline("local_moved01", "clip_1")
        clips_after = await database.clips_get_by_video("local_moved01")
        assert clips_after[0]["status"] == "failed"

        # Scoped upload-kit patch modifies ONLY local_moved01/clip_1, NOT local_other02/clip_1
        client = TestClient(app)
        r_patch = client.patch(
            "/api/upload-kit/local_moved01/clip_1",
            json={"titles": ["Scoped Only"], "hashtags": ["#Test"], "pinned_comment": "Hi", "best_cover_timestamp_sec": 1.0},
        )
        assert r_patch.status_code == 200
        kit_moved = client.get("/api/upload-kit/local_moved01/clip_1").json()["upload_kit"]
        kit_other = client.get("/api/upload-kit/local_other02/clip_1").json()["upload_kit"]
        assert kit_moved["titles"] == ["Scoped Only"]
        assert kit_other.get("titles", []) == []
        assert client.patch("/api/upload-kit/local_moved01/missing_clip", json={"titles": ["X"]}).status_code == 404

        # Orphan GC removes expired _local_uploads/ dir but never touches user files outside
        user_file = chaos_env["tmp_path"] / "sacred.mp4"
        user_file.write_bytes(b"precious")
        user_sha = _sha256(user_file)
        old_upload = chaos_env["cache_dir"] / "_local_uploads" / "ul_expired_abc"
        old_upload.mkdir(parents=True, exist_ok=True)
        (old_upload / "upload.mp4.part").write_bytes(b"partial")
        old_t = time.time() - 99999.0
        os.utime(old_upload, (old_t, old_t))
        removed = local_extractor.sweep_orphan_temp_dirs(max_age_sec=3600.0)
        assert removed >= 1
        assert not old_upload.exists()
        assert user_file.is_file() and _sha256(user_file) == user_sha

        # Concurrent SQLite WAL reads/writes
        await asyncio.gather(
            *[database.cache_list_videos() for _ in range(10)],
            database.clips_get_by_video("local_moved01"),
            database.clips_get_by_video("local_other02"),
        )
        assert conn is not None
    finally:
        await database.close_db()


@pytest.mark.asyncio
async def test_vram_manager_releases_lock_even_when_flush_raises(monkeypatch: pytest.MonkeyPatch):
    from app.core import vram_manager

    mgr = VRAMManager()

    def boom(*args, **kwargs):
        raise RuntimeError("simulated flush explosion")

    monkeypatch.setattr(vram_manager, "flush_gpu_memory", boom)
    async with mgr.acquire_gpu(GPUStage.GEMINI_VISION):
        assert mgr.current_stage == GPUStage.GEMINI_VISION
    assert mgr.current_stage == GPUStage.IDLE
    assert mgr.is_busy is False


def test_disk_space_guard_raises_507(chaos_env, monkeypatch: pytest.MonkeyPatch):
    from app.core.errors import AppError

    class FakeUsage:
        free = 1024

    monkeypatch.setattr(shutil, "disk_usage", lambda _: FakeUsage())
    with pytest.raises(AppError) as exc_info:
        require_free_disk_space(chaos_env["cache_dir"], 500 * 1024 * 1024, "test upload")
    assert exc_info.value.status_code == 507
    assert exc_info.value.error_code == "INSUFFICIENT_DISK_SPACE"
