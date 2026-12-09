"""
VICECLIP STUDIO — Unit Tests for Speed, Accuracy & Stability Upgrades
======================================================================
Verifies dead-air subtitle timestamp remapping, windowed keep intervals,
ASS escaping & non-overlapping caption events, and multi-modal convergence scoring.
"""

import sys
import tempfile
import unittest
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.render import router as render_router
from app.config import get_settings
from app.core.ass_captions import _escape_ass_text, generate_ass_file
from app.core.dead_air import (
    KeepInterval,
    SilenceInterval,
    calculate_keep_intervals,
    remap_segments_to_keep_intervals,
)
from app.core.heuristic_clips import generate_heuristic_clips
from app.db.database import build_clip_media_urls
from app.db.models import AudioSpike, HeatmapPoint, TranscriptSegment, VisualSpike


class TestPipelineOptimizations(unittest.TestCase):
    def test_windowed_keep_intervals_and_subtitle_remapping(self) -> None:
        # Simulate slice [0.0 .. 12.5] with clip starting at 1.5s (clip duration = 10.0s -> [1.5 .. 11.5])
        # Silence in pre-roll [0.0 .. 1.0] must be ignored; silence in clip [4.0 .. 6.0] must cut cleanly.
        silences = [
            SilenceInterval(start=0.0, end=1.0, duration=1.0),
            SilenceInterval(start=4.0, end=6.0, duration=2.0),
        ]
        keep = calculate_keep_intervals(
            total_duration=11.5,
            silence_intervals=silences,
            breathing_padding_sec=0.10,
            window_start=1.5,
        )
        # Expect [1.5 .. 4.1] (dur 2.6s) and [5.9 .. 11.5] (dur 5.6s)
        self.assertEqual(len(keep), 2)
        self.assertAlmostEqual(keep[0].start, 1.5, places=2)
        self.assertAlmostEqual(keep[0].end, 4.1, places=2)
        self.assertAlmostEqual(keep[1].start, 5.9, places=2)
        self.assertAlmostEqual(keep[1].end, 11.5, places=2)

        # Segments relative to clip start (clip_offset = 1.5s):
        # Word 1 at rel [0.5 .. 1.0] (inside first kept span)
        # Word 2 at rel [5.0 .. 5.5] (inside second kept span: slice time 6.5..7.0)
        segs = [
            TranscriptSegment(text="First", start=0.5, end=1.0, confidence=0.95),
            TranscriptSegment(text="Second", start=5.0, end=5.5, confidence=0.96),
        ]
        synced = remap_segments_to_keep_intervals(segs, keep, clip_offset_sec=1.5)
        self.assertEqual(len(synced), 2)
        self.assertAlmostEqual(synced[0].start, 0.5, places=2)
        # Second kept span starts at out_cursor=2.6s; rel_k_start=5.9-1.5=4.4s -> 2.6 + (5.0 - 4.4) = 3.2s
        self.assertAlmostEqual(synced[1].start, 3.2, places=2)
        self.assertAlmostEqual(synced[1].end, 3.7, places=2)

    def test_ass_escaping_and_monotonic_timings(self) -> None:
        self.assertEqual(_escape_ass_text("hello {world}\n\\tag"), "hello (world) tag")

        with tempfile.TemporaryDirectory() as tmp:
            ass_path = Path(tmp) / "test.ass"
            segs = [
                TranscriptSegment(text="Word{1}", start=1.0, end=1.8, confidence=0.9),
                TranscriptSegment(text="Word2", start=1.4, end=2.0, confidence=0.9),
            ]
            generate_ass_file(
                segments=segs,
                output_ass_path=str(ass_path),
                top_banner_text="CHECK {THIS}\nOUT!",
                theme_name="vice_city_neon",
            )
            content = ass_path.read_text(encoding="utf-8")
            self.assertIn("MarginL, MarginR, MarginV, Encoding", content)
            self.assertIn(",470,1", content)
            self.assertIn("CHECK (THIS) OUT!", content)
            self.assertNotIn("WORD{1}", content)
            # First word Dialogue ends cleanly at 0:00:01.40 (next word start) instead of overlapping to 1.80
            self.assertIn("Dialogue: 0,0:00:01.00,0:00:01.40", content)

    def test_heuristic_multimodal_convergence_boost(self) -> None:
        audio = [
            AudioSpike(timestamp_sec=30.0, db_level=-12.0, spike_type="explosion"),
            AudioSpike(timestamp_sec=80.0, db_level=-10.0, spike_type="generic"),
        ]
        visual = [
            VisualSpike(timestamp_sec=31.0, velocity_score=8.5, description="extreme_action"),
        ]
        heatmap = [
            HeatmapPoint(start_sec=28.0, end_sec=34.0, intensity=0.92),
        ]
        clips = generate_heuristic_clips(
            video_id="vid_conv",
            video_title="Convergence Test",
            duration_sec=120.0,
            transcript=[],
            audio_spikes=audio,
            visual_spikes=visual,
            heatmap=heatmap,
            target_count=3,
        )
        self.assertGreaterEqual(len(clips), 2)
        for c in clips:
            self.assertGreater(c.end_sec, c.start_sec)
            self.assertLessEqual(c.end_sec, 120.0)

    def test_download_and_media_urls_contract(self) -> None:
        cfg = get_settings()
        orig_out = cfg.output_dir
        try:
            with tempfile.TemporaryDirectory() as tmp:
                cfg.output_dir = tmp
                vid_dir = Path(tmp) / "clips" / "O227bKXGRRY"
                vid_dir.mkdir(parents=True, exist_ok=True)
                file_a = vid_dir / "clip_1_variant_A.mp4"
                file_b = vid_dir / "clip_1_variant_B.mp4"
                file_cov = vid_dir / "clip_1_cover.png"
                file_a.write_bytes(b"ftypmp42testA")
                file_b.write_bytes(b"ftypmp42testB")
                file_cov.write_bytes(b"\x89PNG\r\n\x1a\n")

                urls = build_clip_media_urls(
                    "O227bKXGRRY", str(file_a), str(file_b), str(file_cov)
                )
                self.assertEqual(urls["variant_a_url"], "/output/clips/O227bKXGRRY/clip_1_variant_A.mp4")
                self.assertEqual(urls["variant_a_download_url"], "/api/render/download/O227bKXGRRY/clip_1_variant_A.mp4")
                self.assertEqual(urls["variant_b_download_url"], "/api/render/download/O227bKXGRRY/clip_1_variant_B.mp4")
                self.assertEqual(urls["cover_image_url"], "/output/clips/O227bKXGRRY/clip_1_cover.png")

                app = FastAPI()
                app.include_router(render_router)
                client = TestClient(app)

                dl = client.get("/api/render/download/O227bKXGRRY/clip_1_variant_A.mp4")
                self.assertEqual(dl.status_code, 200)
                self.assertIn("attachment", dl.headers.get("content-disposition", ""))
                self.assertEqual(dl.content, b"ftypmp42testA")

                inl = client.get("/api/render/download/O227bKXGRRY/clip_1_variant_A.mp4?inline=true")
                self.assertEqual(inl.status_code, 200)
                self.assertIn("inline", inl.headers.get("content-disposition", ""))

                bad = client.get("/api/render/download/O227bKXGRRY/..%5Csecret.txt")
                self.assertIn(bad.status_code, (400, 404))

                missing = client.get("/api/render/download/O227bKXGRRY/does_not_exist.mp4")
                self.assertEqual(missing.status_code, 404)

                listing = client.get("/api/render/outputs?video_id=O227bKXGRRY")
                self.assertEqual(listing.status_code, 200)
                data = listing.json()
                self.assertEqual(data["count"], 1)
                self.assertEqual(data["outputs"][0]["clip_id"], "clip_1")
                self.assertTrue(data["outputs"][0]["has_variant_b"])
        finally:
            cfg.output_dir = orig_out


if __name__ == "__main__":
    unittest.main()
