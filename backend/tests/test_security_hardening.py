"""Security regression suite covering path confinement, SSRF/domain checks, CORS, token guards, and error sanitization."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.core.slicer import slice_clip_sync
from app.core.yt_extractor import normalize_video_id
from app.db.models import RenderSettings, validate_safe_id
from app.main import app


def test_validate_safe_id_rejects_traversal_and_special_chars() -> None:
    assert validate_safe_id("clip_1", "clip_id") == "clip_1"
    assert validate_safe_id("dQw4w9WgXcQ", "video_id") == "dQw4w9WgXcQ"
    for bad in ("../etc/passwd", "..\\Windows", "clip/1", "clip 1", "", "a" * 65, "clip;rm"):
        with pytest.raises(ValueError):
            validate_safe_id(bad, "id")


def test_normalize_video_id_blocks_spoofed_domains() -> None:
    assert normalize_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    for bad in (
        "https://evil.com/youtube.com/watch?v=dQw4w9WgXcQ",
        "https://notyoutube.com/youtu.be/dQw4w9WgXcQ",
        "javascript:alert(1)",
        "",
    ):
        with pytest.raises(ValueError):
            normalize_video_id(bad)


def test_path_traversal_rejected_across_api_routes() -> None:
    with TestClient(app) as client:
        r_folder_v = client.post("/api/open-output-folder", json={"video_id": "../../Windows"})
        assert r_folder_v.status_code == 400

        r_folder_c = client.post("/api/open-output-folder", json={"video_id": "dQw4w9WgXcQ", "clip_id": "../evil"})
        assert r_folder_c.status_code == 400

        r_render_c = client.post("/api/render/clip", json={"video_id": "dQw4w9WgXcQ", "clip_id": "../evil"})
        assert r_render_c.status_code == 400

        r_render_b = client.post("/api/render/batch", json={"video_id": "../../bad", "clip_ids": ["clip_1"]})
        assert r_render_b.status_code == 400

        r_parse = client.post(
            "/api/manual-gemini/parse?video_id=../bad",
            json={"json_text": json.dumps({"clips": []})},
        )
        assert r_parse.status_code == 400

        r_kit_get = client.get("/api/upload-kit/bad..id")
        assert r_kit_get.status_code == 400

        r_kit_patch = client.patch("/api/upload-kit/bad..id", json={"titles": ["Test"]})
        assert r_kit_patch.status_code == 400

        r_cache_del = client.delete("/api/cache/bad.id!")
        assert r_cache_del.status_code == 400


def test_slicer_rejects_unsafe_clip_id(tmp_path: Path) -> None:
    src = tmp_path / "source.mp4"
    src.write_bytes(b"fake")
    with pytest.raises(ValueError):
        slice_clip_sync(
            source_video=str(src),
            source_audio="",
            clip_id="../escape",
            start_sec=0.0,
            end_sec=5.0,
            output_dir=str(tmp_path / "out"),
        )


def test_settings_and_batch_and_voice_validation() -> None:
    with pytest.raises(ValueError):
        RenderSettings(commentary_voice="en-US-Guy;rm -rf /")

    with TestClient(app) as client:
        assert client.post("/api/settings", json={"target_fps": 5}).status_code == 422
        assert client.post("/api/settings", json={"target_fps": 240}).status_code == 422
        assert client.post("/api/settings", json={"nvenc_preset": "p99"}).status_code == 422
        assert client.post("/api/settings", json={"whisper_model_size": "../../bin"}).status_code == 422
        assert client.post("/api/settings", json={"gemini_fast_model": "model;whoami"}).status_code == 422
        assert client.post("/api/batch/add", json={"urls": ["https://evil.com/nope"]}).status_code == 400


def test_error_sanitization_and_cloud_path_redaction() -> None:
    cfg = get_settings()
    orig_mode = cfg.worker_mode
    try:
        cfg.worker_mode = "cloud"
        with TestClient(app) as client:
            st = client.get("/api/status").json()
            assert st["workspace_dir"] == "cloud-sandbox"
            settings_res = client.get("/api/settings").json()
            assert settings_res["output_dir"] == "output"

            # Verify HTTP security headers are attached
            status_resp = client.get("/api/status")
            assert status_resp.headers.get("x-content-type-options") == "nosniff"
            assert status_resp.headers.get("x-frame-options") == "DENY"

            with patch(
                "app.api.analysis.run_analysis_pipeline",
                side_effect=RuntimeError("SECRET_INTERNAL_PATH C:\\Users\\mukul\\db.sqlite"),
            ):
                r_err = client.post("/api/analyze", json={"url": "https://youtu.be/dQw4w9WgXcQ"})
                assert r_err.status_code == 500
                assert "SECRET_INTERNAL_PATH" not in r_err.json()["detail"]

            with patch(
                "app.api.render.run_render_pipeline",
                side_effect=RuntimeError("SECRET_FFMPEG_FAILURE /private/secret.key"),
            ):
                r_rerr = client.post("/api/render/clip", json={"video_id": "dQw4w9WgXcQ", "clip_id": "clip_1"})
                assert r_rerr.status_code == 500
                assert "SECRET_FFMPEG_FAILURE" not in r_rerr.json()["detail"]
    finally:
        cfg.worker_mode = orig_mode


def test_strict_cors_and_static_media_token_guard() -> None:
    cfg = get_settings()
    orig_mode = cfg.worker_mode
    orig_tok = cfg.worker_access_token
    orig_out = cfg.output_dir
    try:
        with tempfile.TemporaryDirectory() as tmp_out:
            cfg.output_dir = tmp_out
            sample_dir = Path(tmp_out) / "clips" / "dQw4w9WgXcQ"
            sample_dir.mkdir(parents=True, exist_ok=True)
            (sample_dir / "clip_1_cover.png").write_bytes(b"\x89PNG\r\n\x1a\n")

            cfg.worker_mode = "cloud"
            cfg.worker_access_token = "strict-test-token-456"
            with TestClient(app) as client:
                # Allowed Vercel origin passes without allow-credentials
                preflight_ok = client.options(
                    "/api/settings",
                    headers={
                        "Origin": "https://viceclip-studio.vercel.app",
                        "Access-Control-Request-Method": "GET",
                    },
                )
                assert preflight_ok.headers.get("access-control-allow-origin") == "https://viceclip-studio.vercel.app"

                preflight_put = client.options(
                    "/api/ingest/local/upload/ul_test123/chunk?offset=0",
                    headers={
                        "Origin": "http://127.0.0.1:3000",
                        "Access-Control-Request-Method": "PUT",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )
                assert preflight_put.status_code == 200
                assert preflight_put.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
                assert "PUT" in (preflight_put.headers.get("access-control-allow-methods") or "")
                assert preflight_ok.headers.get("access-control-allow-credentials") != "true"

                # Third-party arbitrary .vercel.app and domain-suffix spoofing are rejected
                for bad_origin in (
                    "https://attacker-phish.vercel.app",
                    "https://viceclip-studio.vercel.app.attacker.com",
                ):
                    preflight_bad = client.options(
                        "/api/settings",
                        headers={
                            "Origin": bad_origin,
                            "Access-Control-Request-Method": "GET",
                        },
                    )
                    assert preflight_bad.headers.get("access-control-allow-origin") is None

                # Media routes enforce token when WORKER_ACCESS_TOKEN is enabled
                assert client.get("/output/clips/dQw4w9WgXcQ/clip_1_cover.png").status_code == 401
                assert client.get("/cache/dQw4w9WgXcQ/missing.mp4").status_code == 401
                assert (
                    client.get(
                        "/api/render/download/dQw4w9WgXcQ/clip_1_cover.png",
                        headers={"X-Worker-Token": "strict-test-token-456"},
                    ).status_code
                    == 200
                )
    finally:
        cfg.worker_mode = orig_mode
        cfg.worker_access_token = orig_tok
        cfg.output_dir = orig_out


def test_cache_endpoint_clears_missing_media_paths_without_deleting_history(monkeypatch):
    from fastapi.testclient import TestClient

    from app.api import analysis as analysis_mod
    from app.main import app

    async def fake_get_video(vid: str):
        return {
            "video_id": vid,
            "source_type": "youtube",
            "title": "Orphaned Demo",
            "download_path": "",
            "audio_path": r"C:\nonexistent\missing_dir\audio.m4a",
        }

    async def fake_get_clips(vid: str):
        return [
            {
                "clip_id": "clip_1",
                "video_id": vid,
                "status": "completed",
                "output_path_a": r"C:\nonexistent\missing_dir\clip_1_variant_A.mp4",
                "output_path_b": r"C:\nonexistent\missing_dir\clip_1_variant_B.mp4",
                "cover_path": r"C:\nonexistent\missing_dir\clip_1_cover.png",
            }
        ]

    monkeypatch.setattr(analysis_mod, "cache_get_video", fake_get_video)
    monkeypatch.setattr(analysis_mod, "clips_get_by_video", fake_get_clips)

    with TestClient(app) as client:
        res = client.get("/api/cache/RjjynfWtLMw")
        assert res.status_code == 200
        body = res.json()
        assert body["video"]["audio_path"] == ""
        c = body["clips"][0]
        assert c["status"] == "pending"
        assert c["media_missing"] is True
        assert c["output_path_a"] == ""
        assert c["output_path_b"] == ""
        assert c["cover_path"] == ""
        assert c["variant_a_url"] is None
        assert c["cover_image_url"] is None
