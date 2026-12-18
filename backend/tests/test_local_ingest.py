"""
CPU-only automated test suite for Local Video Integration (Zero-Copy Reference + Chunked Upload).

All tests generate tiny synthetic fixtures on the fly via `ffmpeg -f lavfi`, require zero
network/YouTube access, and strictly force CPU `libx264` rendering so CI runs cleanly.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import aiosqlite
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.core.heuristic_clips import generate_heuristic_clips
from app.core.prompt_builder import build_viral_brain_prompt
from app.core.slicer import slice_local_clip_sync
from app.db import database
from app.db.models import AudioSpike, RenderSettings, TranscriptSegment, VisualSpike
from app.main import app
from app.services import local_extractor, pipeline


def _ffmpeg_and_ffprobe() -> tuple[str, str]:
    cfg = get_settings()
    ff = cfg.ffmpeg_path if Path(cfg.ffmpeg_path).is_file() else (shutil.which("ffmpeg") or cfg.ffmpeg_path)
    fp = cfg.resolved_ffprobe_path if Path(cfg.resolved_ffprobe_path).is_file() else (shutil.which("ffprobe") or cfg.resolved_ffprobe_path)
    if not shutil.which(ff) and not Path(ff).is_file():
        pytest.skip("ffmpeg not installed in test environment")
    if not shutil.which(fp) and not Path(fp).is_file():
        pytest.skip("ffprobe not installed in test environment")
    return ff, fp


def _run_ffmpeg(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"FFmpeg failed: {' '.join(cmd)}\nstderr:\n{proc.stderr}"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@pytest.fixture(scope="module")
def synthetic_videos(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    ff, _ = _ffmpeg_and_ffprobe()
    base = tmp_path_factory.mktemp("viceclip_local_synth")

    # 1. Standard 16:9 MP4 with audio (6 seconds, 640x360, 30 fps)
    mp4_path = base / "sample_16x9.mp4"
    _run_ffmpeg(
        [
            ff, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=6:size=640x360:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=6:sample_rate=48000",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
            "-shortest", str(mp4_path),
        ]
    )

    # 2. Multi-track MKV simulating OBS Game + Mic tracks (2 audio tracks)
    mkv_path = base / "sample_multitrack.mkv"
    _run_ffmpeg(
        [
            ff, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=6:size=640x360:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=6:sample_rate=48000",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=6:sample_rate=48000",
            "-map", "0:v:0", "-map", "1:a:0", "-map", "2:a:0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
            "-metadata:s:a:0", "title=GameAudio",
            "-metadata:s:a:1", "title=Microphone",
            "-shortest", str(mkv_path),
        ]
    )

    # 3. Silent MP4 (0 audio tracks)
    silent_path = base / "sample_silent.mp4"
    _run_ffmpeg(
        [
            ff, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=5:size=640x360:rate=30",
            "-an",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(silent_path),
        ]
    )

    return {"mp4": mp4_path, "mkv": mkv_path, "silent": silent_path}


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolate cache_dir, output_dir, SQLite connection, and disable NVENC for CPU-only safety."""
    cfg = get_settings()
    cache_dir = tmp_path / "cache"
    output_dir = tmp_path / "output"
    (output_dir / "clips").mkdir(parents=True, exist_ok=True)
    (output_dir / "covers").mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    orig_cache_dir = cfg.cache_dir
    orig_output_dir = cfg.output_dir
    orig_nvenc = cfg._nvenc_available
    orig_worker_mode = cfg.worker_mode
    orig_token = cfg.worker_access_token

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
        cfg.cache_dir = orig_cache_dir
        cfg.output_dir = orig_output_dir
        cfg.worker_mode = orig_worker_mode
        cfg.worker_access_token = orig_token
        with local_extractor._REGISTRY_LOCK:
            local_extractor._SELECTION_STORE.clear()
            local_extractor._UPLOAD_STORE.clear()


def _probe_json(ffprobe: str, path: Path) -> dict:
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"ffprobe failed for {path}: {proc.stderr}"
    return json.loads(proc.stdout)


def test_probe_local_video_metadata_and_multitrack(synthetic_videos: dict[str, Path]):
    meta_mp4 = local_extractor.probe_local_video(str(synthetic_videos["mp4"]))
    assert meta_mp4.width == 640
    assert meta_mp4.height == 360
    assert meta_mp4.duration_sec >= 5.5
    assert abs(meta_mp4.fps - 30.0) < 0.5
    assert len(meta_mp4.audio_tracks) == 1

    meta_mkv = local_extractor.probe_local_video(str(synthetic_videos["mkv"]))
    assert meta_mkv.width == 640
    assert len(meta_mkv.audio_tracks) == 2
    assert meta_mkv.audio_tracks[0].index == 0
    assert meta_mkv.audio_tracks[1].index == 1

    meta_silent = local_extractor.probe_local_video(str(synthetic_videos["silent"]))
    assert meta_silent.width == 640
    assert len(meta_silent.audio_tracks) == 0

    with pytest.raises(ValueError):
        local_extractor.probe_local_video(str(synthetic_videos["mp4"].parent / "does_not_exist.mp4"))


@pytest.mark.asyncio
async def test_legacy_db_schema_migration_idempotent(tmp_path: Path):
    db_path = tmp_path / "legacy.db"
    conn = await aiosqlite.connect(str(db_path))
    await conn.executescript(
        """
        CREATE TABLE video_cache (
            video_id TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO video_cache (video_id, url, title) VALUES ('legacy_yt1', 'https://youtu.be/abc12345678', 'Old Video');
        """
    )
    await conn.commit()
    try:
        # Run twice to prove idempotency
        await database._migrate_schema(conn)
        await database._migrate_schema(conn)

        cur = await conn.execute("PRAGMA table_info(video_cache)")
        cols = {row[1] for row in await cur.fetchall()}
        expected = {
            "source_type",
            "local_file_path",
            "local_storage_mode",
            "file_size_bytes",
            "media_metadata_json",
            "audio_track_mode",
            "content_preset",
            "user_context_hint",
        }
        assert expected.issubset(cols)

        cur_row = await conn.execute("SELECT source_type, audio_track_mode, content_preset FROM video_cache WHERE video_id='legacy_yt1'")
        row = await cur_row.fetchone()
        assert row == ("youtube", "auto_mix", "auto")
    finally:
        await conn.close()


def test_chunked_upload_lifecycle_and_cancel(synthetic_videos: dict[str, Path], isolated_env):
    client = TestClient(app)
    raw = synthetic_videos["mp4"].read_bytes()
    split_at = len(raw) // 2

    # 1. Init -> mismatch offset 409 -> chunk 1 -> chunk 2 -> complete
    r_init = client.post(
        "/api/ingest/local/upload/init",
        json={"filename": "my_recording.mp4", "file_size_bytes": len(raw)},
    )
    assert r_init.status_code == 200, r_init.text
    init_data = r_init.json()
    upload_id = init_data["upload_id"]

    r_bad_off = client.put(
        f"/api/ingest/local/upload/{upload_id}/chunk?offset=123",
        content=raw[:split_at],
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r_bad_off.status_code == 409

    r_c1 = client.put(
        f"/api/ingest/local/upload/{upload_id}/chunk?offset=0",
        content=raw[:split_at],
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r_c1.status_code == 200
    assert r_c1.json()["received_bytes"] == split_at

    r_c2 = client.put(
        f"/api/ingest/local/upload/{upload_id}/chunk?offset={split_at}",
        content=raw[split_at:],
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r_c2.status_code == 200
    assert r_c2.json()["received_bytes"] == len(raw)

    r_done = client.post(f"/api/ingest/local/upload/{upload_id}/complete")
    assert r_done.status_code == 200, r_done.text
    done = r_done.json()
    assert done["storage_mode"] == "uploaded"
    assert done["selection_token"]
    assert done["media_metadata"]["width"] == 640

    # Ensure part file was cleaned/moved away
    temp_dir = isolated_env["cache_dir"] / "_local_uploads" / upload_id
    assert not temp_dir.exists()

    # 2. Cancel removes partial chunk directory
    r_init2 = client.post(
        "/api/ingest/local/upload/init",
        json={"filename": "cancel_me.mp4", "file_size_bytes": len(raw)},
    )
    uid2 = r_init2.json()["upload_id"]
    client.put(
        f"/api/ingest/local/upload/{uid2}/chunk?offset=0",
        content=raw[:1024],
        headers={"Content-Type": "application/octet-stream"},
    )
    r_cancel = client.delete(f"/api/ingest/local/upload/{uid2}")
    assert r_cancel.status_code == 200
    assert r_cancel.json()["cancelled"] is True
    assert not (isolated_env["cache_dir"] / "_local_uploads" / uid2).exists()
    assert client.post(f"/api/ingest/local/upload/{uid2}/complete").status_code == 404


def test_local_ingest_security_boundaries(isolated_env, monkeypatch: pytest.MonkeyPatch):
    client = TestClient(app)

    # Capabilities endpoint works
    r_cap = client.get("/api/capabilities")
    assert r_cap.status_code == 200
    assert "local_picker_available" in r_cap.json()

    # Reject path traversal and bad extensions
    for bad_name in ("../evil.mp4", "..\\evil.mp4", "malware.exe", "notes.txt", "clip.mp4.bat"):
        r = client.post(
            "/api/ingest/local/upload/init",
            json={"filename": bad_name, "file_size_bytes": 1024},
        )
        assert r.status_code == 400, f"Expected 400 for {bad_name}, got {r.status_code}"

    # Reject traversal upload_id
    r_trav = client.delete("/api/ingest/local/upload/bad..id")
    assert r_trav.status_code == 400

    # Reject unregistered selection_token
    r_analyze = client.post(
        "/api/ingest/local/analyze",
        json={"selection_token": "unregistered_token_12345678"},
    )
    assert r_analyze.status_code == 404

    # Reject non-loopback forwarded headers on native File Explorer picker
    r_xff = client.post(
        "/api/ingest/local/pick",
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert r_xff.status_code == 403

    r_xri = client.post(
        "/api/ingest/local/pick",
        headers={"X-Real-IP": "198.51.100.7"},
    )
    assert r_xri.status_code == 403

    # Reject cloud worker mode on native picker even on loopback
    monkeypatch.setattr(isolated_env["cfg"], "worker_mode", "cloud")
    r_cloud = client.post("/api/ingest/local/pick")
    assert r_cloud.status_code == 403


def test_prompt_builder_local_vs_youtube_and_heuristic_no_gta():
    transcript = [TranscriptSegment(start=0.0, end=4.0, text="Welcome back to the engineering podcast.")]
    audio = [AudioSpike(timestamp_sec=2.0, db_level=-4.0, spike_type="volume_peak")]
    visual = [VisualSpike(timestamp_sec=2.5, velocity_score=0.8, description="Motion peak")]
    heatmap = local_extractor.build_local_heatmap_from_signals(audio, visual, duration_sec=10.0)

    local_prompt = build_viral_brain_prompt(
        video_title="Founder Deep Dive",
        video_channel="Local Video File",
        video_duration_sec=10.0,
        transcript_segments=transcript,
        heatmap=heatmap,
        comments=[],
        audio_spikes=audio,
        visual_spikes=visual,
        retention_vault_winners=[],
        source_type="local_file",
        content_preset="podcast",
        user_context_hint="Highlight contrarian advice",
    )
    assert "LOCAL EXCITEMENT CURVE" in local_prompt
    assert "Highlight contrarian advice" in local_prompt
    assert "Most Replayed" not in local_prompt
    assert "GTA 6" not in local_prompt

    clips = generate_heuristic_clips(
        video_id="local_test1234",
        video_title="Founder Deep Dive",
        duration_sec=10.0,
        transcript=transcript,
        audio_spikes=audio,
        visual_spikes=visual,
        heatmap=heatmap,
        source_type="local_file",
        content_preset="podcast",
    )
    assert len(clips) >= 1
    assert clips[0].end_sec > clips[0].start_sec
    combined = json.dumps([c.model_dump() for c in clips])
    assert "GTA 6" not in combined
    assert "#GTA6" not in combined


def test_slice_local_clip_multitrack_and_silent(synthetic_videos: dict[str, Path], isolated_env):
    _, ffprobe = _ffmpeg_and_ffprobe()
    out_dir = isolated_env["tmp_path"] / "slices"
    out_dir.mkdir(parents=True, exist_ok=True)

    meta_mkv = local_extractor.probe_local_video(str(synthetic_videos["mkv"]))
    # Multi-track auto_mix
    s_mix = slice_local_clip_sync(
        source_video=str(synthetic_videos["mkv"]),
        clip_id="mkv_mix",
        start_sec=0.5,
        end_sec=4.5,
        output_dir=str(out_dir),
        media_metadata=meta_mkv.model_dump(),
        audio_track_mode="auto_mix",
        snap_to_scenes=False,
        use_nvenc=False,
    )
    assert Path(s_mix.video_path).is_file()
    assert Path(s_mix.audio_path).is_file()
    info_mix_v = _probe_json(ffprobe, Path(s_mix.video_path))
    assert any(st["codec_type"] == "video" for st in info_mix_v["streams"])
    info_mix_a = _probe_json(ffprobe, Path(s_mix.audio_path))
    assert any(st["codec_type"] == "audio" and st.get("sample_rate") == "48000" for st in info_mix_a["streams"])

    # Multi-track single track index '1'
    s_t1 = slice_local_clip_sync(
        source_video=str(synthetic_videos["mkv"]),
        clip_id="mkv_track1",
        start_sec=0.5,
        end_sec=4.5,
        output_dir=str(out_dir),
        media_metadata=meta_mkv.model_dump(),
        audio_track_mode="1",
        snap_to_scenes=False,
        use_nvenc=False,
    )
    assert Path(s_t1.video_path).is_file()
    assert Path(s_t1.audio_path).is_file()
    info_t1_a = _probe_json(ffprobe, Path(s_t1.audio_path))
    assert any(st["codec_type"] == "audio" and st.get("sample_rate") == "48000" for st in info_t1_a["streams"])

    # Silent video (0 audio tracks -> synthesized silent 48kHz stereo AAC)
    meta_silent = local_extractor.probe_local_video(str(synthetic_videos["silent"]))
    s_sil = slice_local_clip_sync(
        source_video=str(synthetic_videos["silent"]),
        clip_id="silent_clip",
        start_sec=0.5,
        end_sec=4.0,
        output_dir=str(out_dir),
        media_metadata=meta_silent.model_dump(),
        audio_track_mode="auto_mix",
        snap_to_scenes=False,
        use_nvenc=False,
    )
    assert Path(s_sil.video_path).is_file()
    assert Path(s_sil.audio_path).is_file()
    info_sil = _probe_json(ffprobe, Path(s_sil.audio_path))
    assert any(st["codec_type"] == "audio" and st.get("sample_rate") == "48000" for st in info_sil["streams"])


@pytest.mark.asyncio
async def test_end_to_end_local_pipeline_reference_safety_and_cpu_render(
    synthetic_videos: dict[str, Path],
    isolated_env,
    monkeypatch: pytest.MonkeyPatch,
):
    ff, _ = _ffmpeg_and_ffprobe()

    # Place a user-owned original OUTSIDE cache_dir / output_dir
    user_dir = isolated_env["tmp_path"] / "user_originals"
    user_dir.mkdir(parents=True, exist_ok=True)
    user_original = user_dir / "obs_recording.mp4"
    shutil.copy2(synthetic_videos["mp4"], user_original)
    orig_size = user_original.stat().st_size
    orig_sha = _sha256_file(user_original)

    meta = local_extractor.probe_local_video(str(user_original))
    selection = local_extractor.register_selection(
        canonical_path=str(user_original.resolve()),
        filename=user_original.name,
        storage_mode="reference",
        media_metadata=meta,
    )

    # Mock Whisper + Gemini so tests run deterministically offline on CPU
    async def fake_transcribe(audio_path: str, use_whisperx: bool = False):
        return [
            TranscriptSegment(start=0.2, end=2.5, text="This clutch play saved the entire match!"),
            TranscriptSegment(start=2.6, end=5.4, text="Wait until you see the final shot."),
        ]

    async def fake_gemini_fail(*args, **kwargs):
        raise RuntimeError("No API key in CPU test")

    monkeypatch.setattr(pipeline, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(pipeline, "run_viral_brain_api", fake_gemini_fail)

    try:
        analysis = await pipeline.run_local_analysis_pipeline(
            selection=selection,
            audio_track_mode="auto_mix",
            content_preset="podcast",
            user_context_hint="Focus on the payoff",
            settings=RenderSettings(enable_dual_hook=False, enable_demucs=False, enable_commentary=False),
        )
        video_id = analysis["video_id"]
        assert analysis["source_type"] == "local_file"
        assert analysis["local_storage_mode"] == "reference"
        assert analysis["stream_url"] == f"/api/ingest/local/stream/{video_id}"
        assert len(analysis["clips"]) >= 1
        clip_id = analysis["clips"][0]["clip_id"]

        # Range-capable preview stream endpoint serves bytes directly from DB reference
        client = TestClient(app)
        r_stream = client.get(
            f"/api/ingest/local/stream/{video_id}",
            headers={"Range": "bytes=0-1023"},
        )
        assert r_stream.status_code in (200, 206)
        assert len(r_stream.content) > 0

        # Full Pass 3 + Pass 4 CPU render
        render_res = await pipeline.run_render_pipeline(
            video_id=video_id,
            clip_id=clip_id,
            settings=RenderSettings(
                autopilot_pro_edit=False,
                enable_demucs=False,
                enable_commentary=False,
                enable_easter_egg_zoom=False,
                enable_dead_air_cut=False,
                enable_dual_hook=False,
                enable_auto_tracking=False,
                enable_micro_zooms=False,
                enable_audio_mastering=True,
                enable_retention_bar=True,
                enable_loop_bridge=False,
                enable_music_bed=False,
                enable_scene_detect=False,
                layout_mode="pure_916",
                caption_language="english",
            ),
        )
        out_mp4 = Path(render_res["variant_a_path"])
        assert out_mp4.is_file()
        assert out_mp4.stat().st_size > 10_000

        # Verify output decodes cleanly with zero FFmpeg errors
        dec = subprocess.run(
            [ff, "-v", "error", "-i", str(out_mp4), "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert dec.returncode == 0, f"Output decode failed: {dec.stderr}"

        # CRITICAL SAFETY: delete project from cache DB and confirm user original is UNTOUCHED
        await database.cache_delete_video(video_id)
        assert user_original.is_file(), "User original file in reference mode was deleted!"
        assert user_original.stat().st_size == orig_size
        assert _sha256_file(user_original) == orig_sha
    finally:
        await database.close_db()


@pytest.mark.asyncio
async def test_recover_stale_states_local_project(isolated_env):
    conn = await database.get_db()
    try:
        await database.cache_upsert_video(
            "local_deadbeef",
            {
                "url": "local://local_deadbeef",
                "title": "Crash Test Local",
                "channel": "Local PC",
                "duration_sec": 12.0,
                "source_type": "local_file",
                "local_file_path": str(isolated_env["tmp_path"] / "missing.mp4"),
                "local_storage_mode": "reference",
            },
        )
        await conn.execute(
            """
            INSERT INTO clip_candidates (video_id, clip_id, rank, title_hook, start_sec, end_sec, status)
            VALUES ('local_deadbeef', 'clip_1', 1, 'Test', 0.0, 5.0, 'rendering')
            """
        )
        await conn.commit()

        res = await database.recover_stale_states()
        assert res["clips_reset"] == 1

        cur = await conn.execute(
            "SELECT status FROM clip_candidates WHERE video_id='local_deadbeef' AND clip_id='clip_1'"
        )
        assert (await cur.fetchone())[0] == "failed"

        still_there = await database.cache_get_video("local_deadbeef")
        assert still_there is not None
        assert still_there["source_type"] == "local_file"
    finally:
        await database.close_db()
