import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

# Add backend directory to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.api.analysis import router as analysis_router
from app.api.system import router as system_router
from app.config import get_settings
from app.core.yt_extractor import (
    YouTubeAuthRequiredError,
    _map_ytdlp_auth_error,
    apply_ytdlp_auth_options,
    normalize_video_id,
)


class TestUrlParser(unittest.TestCase):
    def test_standard_url(self):
        self.assertEqual(normalize_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")

    def test_shortened_url(self):
        self.assertEqual(normalize_video_id("https://youtu.be/dQw4w9WgXcQ"), "dQw4w9WgXcQ")

    def test_shorts_url(self):
        self.assertEqual(normalize_video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ"), "dQw4w9WgXcQ")

    def test_url_with_query_params(self):
        self.assertEqual(normalize_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s&feature=share"), "dQw4w9WgXcQ")

    def test_url_with_tracking_si(self):
        self.assertEqual(normalize_video_id("https://youtu.be/dQw4w9WgXcQ?si=abcdef1234567890"), "dQw4w9WgXcQ")

    def test_mobile_url(self):
        self.assertEqual(normalize_video_id("https://m.youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")

    def test_bare_id(self):
        self.assertEqual(normalize_video_id("dQw4w9WgXcQ"), "dQw4w9WgXcQ")

    def test_invalid_url(self):
        with self.assertRaises(ValueError):
            normalize_video_id("https://notyoutube.com/something")

    def test_ytdlp_auth_options_and_error_mapping(self):
        class _DummySettings:
            resolved_youtube_cookies_file = None
            ytdlp_cookies_browser = ""

        s = _DummySettings()
        # Default: no implicit browser scanning
        opts_default = apply_ytdlp_auth_options({}, s)
        self.assertNotIn("cookiefile", opts_default)
        self.assertNotIn("cookiesfrombrowser", opts_default)

        # Explicit browser selected
        s.ytdlp_cookies_browser = "firefox"
        opts_browser = apply_ytdlp_auth_options({}, s)
        self.assertEqual(opts_browser.get("cookiesfrombrowser"), ("firefox",))

        # User-supplied Netscape cookies.txt takes precedence when present
        with tempfile.TemporaryDirectory() as tmp:
            cf = Path(tmp) / "cookies.txt"
            cf.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tPREF\t1\n", encoding="utf-8")
            s.resolved_youtube_cookies_file = str(cf)
            opts_file = apply_ytdlp_auth_options({}, s)
            self.assertEqual(opts_file.get("cookiefile"), str(cf))
            self.assertNotIn("cookiesfrombrowser", opts_file)

        mapped_bot = _map_ytdlp_auth_error(RuntimeError("Sign in to confirm you're not a bot. Use --cookies"))
        self.assertIsInstance(mapped_bot, YouTubeAuthRequiredError)
        self.assertIn("Settings", str(mapped_bot))

        mapped_db = _map_ytdlp_auth_error(RuntimeError("Could not copy Chrome cookie database"))
        self.assertIsInstance(mapped_db, YouTubeAuthRequiredError)
        self.assertIn("cookies.txt", str(mapped_db))

    def test_settings_and_analysis_auth_contract(self):
        cfg = get_settings()
        orig_cache = cfg.cache_dir
        orig_cf = cfg.ytdlp_cookies_file
        orig_br = cfg.ytdlp_cookies_browser
        try:
            with tempfile.TemporaryDirectory() as tmp:
                cfg.cache_dir = tmp
                cfg.ytdlp_cookies_file = ""
                cfg.ytdlp_cookies_browser = ""

                app = FastAPI()
                app.include_router(system_router)
                app.include_router(analysis_router)
                client = TestClient(app)

                # Invalid browser rejected 422
                bad_br = client.post("/api/settings", json={"ytdlp_cookies_browser": "safari_invalid"})
                self.assertEqual(bad_br.status_code, 422)

                # Invalid cookies content rejected 422
                bad_ck = client.post("/api/settings", json={"youtube_cookies_text": "not valid netscape rows"})
                self.assertEqual(bad_ck.status_code, 422)

                # Valid Netscape cookies saved privately, only boolean status exposed
                netscape_sample = ".youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tSECRET_COOKIE_VAL\n"
                ok_ck = client.post("/api/settings", json={"youtube_cookies_text": netscape_sample, "ytdlp_cookies_browser": "firefox"})
                self.assertEqual(ok_ck.status_code, 200)
                got = client.get("/api/settings")
                self.assertEqual(got.status_code, 200)
                body = got.json()
                self.assertTrue(body["youtube_cookies_set"])
                self.assertEqual(body["youtube_cookies_browser"], "firefox")
                self.assertNotIn("SECRET_COOKIE_VAL", got.text)

                # Verify browser choice persisted across simulated restart & capability caching
                cfg.ytdlp_cookies_browser = ""
                cfg.load_persisted_ytdlp_auth()
                self.assertEqual(cfg.ytdlp_cookies_browser, "firefox")
                caps_cached = cfg.check_capabilities(force_refresh=False)
                self.assertIn("encoder", caps_cached)

                # Clear deletes cookie file & resets persisted auth cleanly
                clr = client.post("/api/settings", json={"clear_youtube_cookies": True})
                self.assertEqual(clr.status_code, 200)
                self.assertFalse(cfg.managed_cookies_path.is_file())
                self.assertFalse(client.get("/api/settings").json()["youtube_cookies_set"])
                self.assertEqual(client.get("/api/settings").json()["youtube_cookies_browser"], "")

                # YouTubeAuthRequiredError returns clean 401 with guidance
                with patch("app.api.analysis.run_analysis_pipeline", side_effect=YouTubeAuthRequiredError("Auth needed in Settings")):
                    r401 = client.post("/api/analyze", json={"url": "https://youtu.be/dQw4w9WgXcQ"})
                    self.assertEqual(r401.status_code, 401)
                    self.assertIn("Auth needed", r401.json()["detail"])
        finally:
            cfg.cache_dir = orig_cache
            cfg.ytdlp_cookies_file = orig_cf
            cfg.ytdlp_cookies_browser = orig_br

    def test_cloud_worker_mode_cors_and_token_guard(self):
        from app.main import app as main_app

        cfg = get_settings()
        orig_mode = cfg.worker_mode
        orig_cors = cfg.cors_origins
        orig_tok = cfg.worker_access_token
        try:
            cfg.worker_mode = "cloud"
            self.assertEqual(cfg.resolved_worker_mode, "cloud")

            cfg.cors_origins = "https://custom-studio.example.com, http://127.0.0.1:4000"
            cors = cfg.allowed_cors_origins
            self.assertIn("https://custom-studio.example.com", cors)
            self.assertIn("http://127.0.0.1:4000", cors)

            with TestClient(main_app) as client:
                # Open by default when no access token configured
                cfg.worker_access_token = ""
                r_open = client.get("/api/settings")
                self.assertEqual(r_open.status_code, 200)
                st_open = client.get("/api/status")
                self.assertEqual(st_open.status_code, 200)
                self.assertEqual(st_open.json().get("worker_mode"), "cloud")
                self.assertFalse(st_open.json().get("auth_required"))

                # Protected when access token is set
                cfg.worker_access_token = "secret-worker-token-123"
                self.assertEqual(client.get("/api/health").status_code, 200)
                st_auth = client.get("/api/status")
                self.assertEqual(st_auth.status_code, 200)
                self.assertTrue(st_auth.json().get("auth_required"))

                self.assertEqual(client.get("/api/settings").status_code, 401)
                self.assertEqual(client.get("/api/settings", headers={"X-Worker-Token": "wrong"}).status_code, 401)
                self.assertEqual(client.get("/api/settings", headers={"X-Worker-Token": "secret-worker-token-123"}).status_code, 200)
                self.assertEqual(client.get("/api/settings?token=secret-worker-token-123").status_code, 200)
                self.assertEqual(client.get("/api/settings", headers={"Authorization": "Bearer secret-worker-token-123"}).status_code, 200)
        finally:
            cfg.worker_mode = orig_mode
            cfg.cors_origins = orig_cors
            cfg.worker_access_token = orig_tok

    def test_single_port_webui_and_health_contract(self):
        from app.main import app as main_app

        with TestClient(main_app) as client:
            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json().get("status"), "healthy")

            root = client.get("/")
            self.assertEqual(root.status_code, 200)
            webui_index = Path(get_settings().workspace_dir) / "backend" / "webui" / "index.html"
            if webui_index.is_file():
                self.assertIn("text/html", root.headers.get("content-type", ""))
            else:
                self.assertEqual(root.json().get("status"), "worker_ready")

            # Unmatched /api/* route must always return JSON 404 (not WebUI 404.html)
            missing_api = client.get("/api/does-not-exist")
            self.assertEqual(missing_api.status_code, 404)
            self.assertEqual(missing_api.json().get("detail"), "Not Found")

            # HEAD download endpoint must return 200 with Content-Length / attachment header
            cfg = get_settings()
            orig_out = cfg.output_dir
            try:
                with tempfile.TemporaryDirectory() as tmp_out:
                    cfg.output_dir = tmp_out
                    clip_dir = Path(tmp_out) / "clips" / "dQw4w9WgXcQ"
                    clip_dir.mkdir(parents=True, exist_ok=True)
                    sample_mp4 = clip_dir / "clip_1_variant_A.mp4"
                    sample_mp4.write_bytes(b"ftypmp42" * 4)

                    head_resp = client.head("/api/render/download/dQw4w9WgXcQ/clip_1_variant_A.mp4")
                    self.assertEqual(head_resp.status_code, 200)
                    self.assertIn("attachment", head_resp.headers.get("content-disposition", ""))
                    self.assertEqual(head_resp.headers.get("content-length"), str(sample_mp4.stat().st_size))
            finally:
                cfg.output_dir = orig_out

    def test_persistent_facecam_spatial_cluster_filter(self):
        from app.core.framing_engine import BoundingBox, _select_persistent_facecam_cluster

        # 5 tight corner webcam hits + 1 stray center character -> locks on corner webcam
        webcam_frames = [
            [BoundingBox(x=0.04, y=0.58, w=0.18, h=0.31)],
            [BoundingBox(x=0.05, y=0.59, w=0.18, h=0.31), BoundingBox(x=0.58, y=0.35, w=0.14, h=0.25)],
            [BoundingBox(x=0.04, y=0.58, w=0.19, h=0.32)],
            [BoundingBox(x=0.03, y=0.57, w=0.18, h=0.30)],
            [BoundingBox(x=0.06, y=0.60, w=0.17, h=0.31)],
            [],
            [],
            [],
        ]
        found = _select_persistent_facecam_cluster(webcam_frames, sample_count=8)
        self.assertIsNotNone(found)
        self.assertLess(found.x, 0.10)
        self.assertGreater(found.y, 0.50)

        # Trailer / cinematic video where faces move across shots -> no persistent webcam
        trailer_frames = [
            [BoundingBox(x=0.12, y=0.35, w=0.14, h=0.25)],
            [BoundingBox(x=0.52, y=0.22, w=0.12, h=0.22)],
            [BoundingBox(x=0.72, y=0.68, w=0.07, h=0.12)],
            [BoundingBox(x=0.73, y=0.71, w=0.07, h=0.12)],
            [BoundingBox(x=0.31, y=0.41, w=0.15, h=0.26)],
            [],
            [],
            [],
        ]
        self.assertIsNone(_select_persistent_facecam_cluster(trailer_frames, sample_count=8))


if __name__ == "__main__":
    unittest.main()
