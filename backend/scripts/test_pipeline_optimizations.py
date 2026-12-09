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
from app.core.ass_captions import _build_viral_phrases, _escape_ass_text, _wrap_banner_lines, generate_ass_file
from app.core.audio_shield import master_broadcast_audio_sync, measure_audio_loudness_sync
from app.core.caption_linguist import _parse_power_tokens_and_clean, devanagari_to_hinglish
from app.core.dead_air import (
    KeepInterval,
    SilenceInterval,
    calculate_keep_intervals,
    process_dead_air_clip_synced,
    remap_segments_to_keep_intervals,
    remap_timestamps_to_keep_intervals,
)
from app.core.framing_engine import (
    BoundingBox,
    DynamicTrackPoint,
    _compute_safe_gameplay_bounds,
    compile_framing_filter,
    compile_pan_expression,
)
from app.core.heuristic_clips import generate_heuristic_clips
from app.core.nvenc_renderer import _build_pre_trim_stage, extract_cover_thumbnail_sync
from app.core.vision_zoom import ZoomTarget, build_post_production_video_fx_filter
from app.db.database import build_clip_media_urls
from app.db.models import AudioSpike, HeatmapPoint, RenderSettings, TranscriptSegment, VisualSpike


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

    def test_hinglish_transliteration_and_viral_ass_style(self) -> None:
        hinglish = devanagari_to_hinglish("भाई ट्रेन आगया गाईस GTA 6")
        self.assertNotRegex(hinglish, r"[\u0900-\u097F]")
        self.assertIn("bhai", hinglish.lower())
        self.assertIn("train", hinglish.lower())
        self.assertIn("guys", hinglish.lower())
        self.assertIn("GTA 6", hinglish)

        rs_hinglish = RenderSettings(caption_language="hinglish")
        rs_eng = RenderSettings(caption_language="english")
        self.assertEqual(rs_hinglish.caption_language, "hinglish")
        self.assertEqual(rs_eng.caption_language, "english")

        sample_words = [
            TranscriptSegment(text=w, start=i * 0.25, end=i * 0.25 + 0.22, confidence=0.95)
            for i, w in enumerate(["WAIT", "DID", "HE", "ACTUALLY", "STOP", "THE", "TRAIN"])
        ]
        phrases = _build_viral_phrases(sample_words, words_per_phrase=3, max_phrase_chars=18)
        self.assertGreaterEqual(len(phrases), 2)
        for p in phrases:
            self.assertLessEqual(len(p), 3)

        wrapped = _wrap_banner_lines("DID HE JUST ACTUALLY STOP THE TRAIN RIGHT NOW", max_chars_per_line=24)
        self.assertIn(r"\N", wrapped)

        with tempfile.TemporaryDirectory() as tmp:
            ass_file = Path(tmp) / "kinetic.ass"
            generate_ass_file(
                segments=sample_words,
                output_ass_path=str(ass_file),
                top_banner_text="TRAIN STOPPED",
                theme_name="vice_city_neon",
            )
            text = ass_file.read_text(encoding="utf-8")
            self.assertNotIn("{\\r}", text)
            self.assertIn("\\fscx118\\fscy118", text)

    def test_autopilot_tracking_zooms_and_broadcast_lufs(self) -> None:
        pts = [
            DynamicTrackPoint(t=0.0, cx=0.35, cy=0.5),
            DynamicTrackPoint(t=5.0, cx=0.65, cy=0.5),
        ]
        expr = compile_pan_expression(pts, axis="x")
        self.assertIn("if(lt(t,5.000)", expr)
        filt = compile_framing_filter(
            is_split_screen=False,
            facecam_box=None,
            gameplay_box=BoundingBox(x=0.3418, y=0.0, w=0.3164, h=1.0),
            track_points=pts,
            input_label="v_trimmed",
        )
        self.assertIn("[v_trimmed]", filt)
        self.assertIn("setsar=1[framed_v]", filt)
        self.assertIn("x='max(iw*0.0000,min(iw*0.6836", filt)

        post_fx = build_post_production_video_fx_filter(
            clip_duration_sec=12.0,
            enable_micro_zooms=True,
            zoom_target=ZoomTarget(x=0.3, y=0.4, w=0.25, h=0.25, description="detail", zoom_start_sec=2.0),
            spike_times_rel=[4.9, 9.5],
            enable_oled_pop=True,
            impact_flash_times=[5.2],
        )
        self.assertIn("eq=contrast=1.04", post_fx)
        self.assertIn("eval=frame", post_fx)
        self.assertIn("0.220*if(", post_fx)

        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            raw_wav = Path(tmp) / "quiet.wav"
            mastered_m4a = Path(tmp) / "mastered.m4a"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i", "sine=f=320:d=3:r=44100",
                    "-af", "volume=-28dB",
                    str(raw_wav),
                ],
                check=True,
            )
            out = master_broadcast_audio_sync(
                str(raw_wav),
                str(mastered_m4a),
                target_lufs=-14.0,
                transformative_pitch_shift=True,
            )
            self.assertTrue(Path(out).is_file())
            stats = measure_audio_loudness_sync(out)
            self.assertIsNotNone(stats)
            measured_lufs = float(stats["input_i"])
            self.assertGreaterEqual(measured_lufs, -16.0)
            self.assertLessEqual(measured_lufs, -12.0)

    def test_tier1_tier2_spike_remap_acrossfade_corner_clamp_power_and_cover(self) -> None:
        import asyncio
        import subprocess

        # 1. KeepInterval spike timestamp remapping (with 20ms crossfade delta)
        keeps = [KeepInterval(start=1.5, end=4.1), KeepInterval(start=5.9, end=11.5)]
        remapped_spikes = remap_timestamps_to_keep_intervals(
            [0.8, 3.0, 5.2], keeps, clip_offset_sec=1.5, crossfade_sec=0.020
        )
        self.assertEqual(len(remapped_spikes), 2)
        self.assertAlmostEqual(remapped_spikes[0], 0.8, places=2)
        self.assertAlmostEqual(remapped_spikes[1], 3.38, places=2)

        # 2. Corner-webcam safe exclusion + 2px amber split divider
        corner_face = BoundingBox(x=0.02, y=0.04, w=0.24, h=0.22)
        gbox, safe_min, safe_max = _compute_safe_gameplay_bounds(corner_face)
        self.assertGreaterEqual(safe_min, 0.25)
        self.assertAlmostEqual(safe_max, 1.0, places=2)
        self.assertGreaterEqual(gbox.x, safe_min)
        split_filt = compile_framing_filter(
            is_split_screen=True,
            facecam_box=corner_face,
            gameplay_box=gbox,
            input_label="v_trimmed",
            safe_min_x=safe_min,
            safe_max_x=safe_max,
            add_split_divider=True,
        )
        self.assertIn("drawbox=x=0:y=ih-2:w=iw:h=2:color=#F59E0B", split_filt)
        self.assertIn("setsar=1[facecam_s]", split_filt)
        self.assertIn("setsar=1[gameplay]", split_filt)

        # 3. Pre-trim concat stage synced with 20ms acrossfade
        pre_trim = _build_pre_trim_stage(1.5, 8.18, keep_intervals=keeps, crossfade_sec=0.020, target_fps=60)
        self.assertIn("end=4.080", pre_trim)
        self.assertIn("concat=n=2:v=1:a=0,fps=60", pre_trim)

        # 4. AI [POWER] token parsing + ASS \frz tilt flair + 1-Word Slam
        toks = _parse_power_tokens_and_clean("Wait [POWER]STOPPED[/POWER] the *TRAIN*!")
        self.assertEqual(toks, [("Wait", False), ("STOPPED", True), ("the", False), ("TRAIN!", True)])
        with tempfile.TemporaryDirectory() as tmp:
            ass_pwr = Path(tmp) / "power.ass"
            pwr_segs = [
                TranscriptSegment(text=t, start=i * 0.25, end=i * 0.25 + 0.22, confidence=0.95, is_power=p)
                for i, (t, p) in enumerate(toks)
            ]
            generate_ass_file(pwr_segs, str(ass_pwr), "HOOK TEST", words_per_phrase=1)
            ass_body = ass_pwr.read_text(encoding="utf-8")
            self.assertIn("\\fscx126\\fscy126", ass_body)
            self.assertIn("\\frz", ass_body)
            self.assertNotIn("{\\r}", ass_body)

            # 5. Click-free acrossfade dead-air splice on synthetic tone-silence-tone WAV
            gap_wav = Path(tmp) / "tone_gap_tone.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i", "sine=f=440:d=1.5:r=48000",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=1.2",
                    "-f", "lavfi", "-i", "sine=f=520:d=1.5:r=48000",
                    "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[outa]",
                    "-map", "[outa]",
                    str(gap_wav),
                ],
                check=True,
            )
            audio_out, new_dur, k_out, _, seams, trimmed_flag = asyncio.run(
                process_dead_air_clip_synced(
                    input_audio=str(gap_wav),
                    output_dir=tmp,
                    clip_id="tcut",
                    total_slice_duration=4.2,
                    clip_offset_sec=0.0,
                    clip_duration_sec=4.2,
                    segments=[],
                    min_silence_duration=0.35,
                    crossfade_sec=0.020,
                )
            )
            self.assertTrue(trimmed_flag)
            self.assertTrue(Path(audio_out).is_file())
            self.assertEqual(len(k_out), 2)
            self.assertLess(new_dur, 3.6)
            self.assertEqual(len(seams), 1)

            # 6. Laplacian sharpest cover extraction on synthetic test video
            syn_mp4 = Path(tmp) / "syn.mp4"
            cov_png = Path(tmp) / "cover.png"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc=size=320x480:rate=30:duration=2.5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    str(syn_mp4),
                ],
                check=True,
            )
            res_cov = extract_cover_thumbnail_sync(str(syn_mp4), str(cov_png), timestamp_sec=1.2, cover_title="SHARP COVER TEST")
            self.assertTrue(Path(res_cov).is_file())
            self.assertGreater(Path(res_cov).stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
