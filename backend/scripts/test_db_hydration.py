"""
VICECLIP STUDIO — Isolated Unit Tests for DB Hydration & Contracts
===================================================================
Verifies SQLite candidate hydration, Pydantic validation rules, and
FFmpeg filter compilation without mutating the workspace production DB.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from pydantic import ValidationError

from app.config import get_settings
from app.core.framing_engine import BoundingBox, compile_framing_filter
from app.db import database as db_mod
from app.db.models import RenderSettings, TrimAdjustment


class TestDbHydrationAndContracts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._cfg = get_settings()
        self._orig_cache_dir = self._cfg.cache_dir
        self._cfg.cache_dir = self._tmp.name
        await db_mod.close_db()

    async def asyncTearDown(self) -> None:
        await db_mod.close_db()
        self._cfg.cache_dir = self._orig_cache_dir
        self._tmp.cleanup()

    async def test_clip_candidates_round_trip_hydration(self) -> None:
        await db_mod.cache_upsert_video("vid_test_1", {
            "url": "https://youtu.be/vid_test_1",
            "title": "Hydration Regression Test Video",
            "channel": "Test Channel",
            "duration_sec": 120.0,
        })

        sample_candidate = {
            "clip_id": "clip_hyd_1",
            "rank": 1,
            "title_hook": "Secret Vice City Detail",
            "start_sec": 10.0,
            "end_sec": 42.0,
            "virality": {
                "three_second_visual_hook": 94,
                "replay_loop_factor": 89,
                "debate_comment_bait_potential": 91,
                "payoff_speed": 87,
            },
            "top_banner_text_a": "DID YOU CATCH THIS?",
            "top_banner_text_b": "ROCKSTAR HID THIS DETAIL",
            "needs_easter_egg_zoom": True,
            "easter_egg_description": "License plate number in frame",
            "upload_kit": {
                "titles": ["Title One", "Title Two", "Title Three"],
                "hashtags": ["#GTA6", "#ViceCity"],
                "pinned_comment": "Spot the plate at 0:04!",
                "best_cover_timestamp_sec": 14.5,
            },
        }

        await db_mod.clips_save_candidates("vid_test_1", [sample_candidate])
        loaded = await db_mod.clips_get_by_video("vid_test_1")

        self.assertEqual(len(loaded), 1)
        clip = loaded[0]
        self.assertEqual(clip["virality"]["three_second_visual_hook"], 94)
        self.assertEqual(clip["virality"]["replay_loop_factor"], 89)
        self.assertEqual(clip["virality"]["debate_comment_bait_potential"], 91)
        self.assertEqual(clip["virality"]["payoff_speed"], 87)
        self.assertEqual(clip["upload_kit"]["titles"], ["Title One", "Title Two", "Title Three"])
        self.assertEqual(clip["upload_kit"]["hashtags"], ["#GTA6", "#ViceCity"])
        self.assertEqual(clip["upload_kit"]["pinned_comment"], "Spot the plate at 0:04!")
        self.assertIs(clip["needs_easter_egg_zoom"], True)
        self.assertEqual(clip["top_banner_text_a"], "DID YOU CATCH THIS?")

    async def test_corrupt_upload_kit_json_graceful_fallback(self) -> None:
        await db_mod.cache_upsert_video("vid_corrupt_1", {
            "url": "https://youtu.be/vid_corrupt_1",
            "title": "Corrupt JSON Video",
        })
        db = await db_mod.get_db()
        await db.execute(
            """INSERT INTO clip_candidates (
                video_id, clip_id, rank, title_hook, start_sec, end_sec,
                score_visual_hook, upload_kit_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            ("vid_corrupt_1", "clip_bad", 1, "Bad JSON", 0.0, 15.0, 77, "{not-valid-json"),
        )
        await db.commit()

        loaded = await db_mod.clips_get_by_video("vid_corrupt_1")
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["upload_kit"], {})
        self.assertEqual(loaded[0]["virality"]["three_second_visual_hook"], 77)

    def test_validation_models_and_blurred_even_height_filter(self) -> None:
        with self.assertRaises(ValidationError):
            TrimAdjustment(clip_id="c1", start_sec=20.0, end_sec=20.0)

        with self.assertRaises(ValidationError):
            TrimAdjustment(clip_id="c1", start_sec=25.0, end_sec=10.0)

        valid_trim = TrimAdjustment(clip_id="c1", start_sec=5.0, end_sec=35.0)
        self.assertEqual(valid_trim.end_sec, 35.0)

        for mode in ("split", "pure_916", "blurred"):
            rs = RenderSettings(layout_mode=mode)  # type: ignore[arg-type]
            self.assertEqual(rs.layout_mode, mode)

        with self.assertRaises(ValidationError):
            RenderSettings(layout_mode="invalid")  # type: ignore[arg-type]

        blur_filter = compile_framing_filter(
            is_split_screen=False,
            facecam_box=None,
            gameplay_box=BoundingBox(x=0.0, y=0.0, w=1.0, h=1.0),
            use_blurred_backdrop=True,
        )
        self.assertIn("scale=1080:-2,setsar=1[fg]", blur_filter)


if __name__ == "__main__":
    unittest.main()
