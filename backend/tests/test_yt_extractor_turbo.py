"""Unit tests for Hybrid Turbo YouTube downloader (aria2c, parallel chunks, progress hook, non-blocking comments)."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.core.yt_extractor import (
    YouTubeAuthRequiredError,
    _run_ydl_with_fallback,
    build_ytdlp_base_opts,
    fetch_comments_fast,
    make_progress_hook,
)


def _dummy_settings(**kwargs):
    defaults = {
        "resolved_youtube_cookies_file": None,
        "ytdlp_cookies_browser": "",
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_build_ytdlp_base_opts_with_and_without_aria2c():
    settings = _dummy_settings()

    with patch("app.core.yt_extractor.find_aria2c_binary", return_value="C:\\tools\\aria2c.exe"):
        opts = build_ytdlp_base_opts(settings, js_runtimes={"deno": {}}, use_aria2c=True)
        assert opts["concurrent_fragment_downloads"] == 8
        assert opts["http_chunk_size"] == 10_485_760
        assert opts["external_downloader"] == {"default": "C:\\tools\\aria2c.exe"}
        assert "-x" in opts["external_downloader_args"]["aria2c"]
        assert "16" in opts["external_downloader_args"]["aria2c"]
        assert opts["js_runtimes"] == {"deno": {}}

    with patch("app.core.yt_extractor.find_aria2c_binary", return_value=None):
        opts_native = build_ytdlp_base_opts(settings, use_aria2c=True)
        assert opts_native["concurrent_fragment_downloads"] == 8
        assert opts_native["http_chunk_size"] == 10_485_760
        assert "external_downloader" not in opts_native


@pytest.mark.asyncio
async def test_make_progress_hook_formats_speed_and_throttles():
    loop = asyncio.get_running_loop()
    events: list[tuple[str, float, str]] = []

    async def cb(label: str, pct: float, msg: str) -> None:
        events.append((label, pct, msg))

    hook = make_progress_hook(loop, cb, label="Downloading 1080p", base_pct=20.0, span_pct=20.0, min_interval_sec=0.5)

    hook(
        {
            "status": "downloading",
            "downloaded_bytes": 5 * 1024 * 1024,
            "total_bytes": 10 * 1024 * 1024,
            "speed": 12.5 * 1024 * 1024,
            "eta": 4,
        }
    )
    # Immediate second tick should be throttled out
    hook(
        {
            "status": "downloading",
            "downloaded_bytes": 6 * 1024 * 1024,
            "total_bytes": 10 * 1024 * 1024,
            "speed": 12.5 * 1024 * 1024,
            "eta": 3,
        }
    )
    hook({"status": "finished"})

    await asyncio.sleep(0.05)
    assert len(events) == 2
    assert events[0][0] == "Downloading 1080p"
    assert events[0][1] == 30.0
    assert "50%" in events[0][2]
    assert "12.5 MB/s" in events[0][2]
    assert "ETA 00:04" in events[0][2]
    assert events[1][1] == 40.0


def test_aria2_failure_falls_back_to_native_and_auth_raises_fast():
    attempts: list[bool] = []

    class FakeYdlFailAria2:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=True):
            use_aria2 = "external_downloader" in self.opts
            attempts.append(use_aria2)
            if use_aria2:
                raise RuntimeError("aria2c exited with code 1")
            return {"id": "O227bKXGRRY", "title": "Fallback OK"}

    fake_mod = SimpleNamespace(YoutubeDL=FakeYdlFailAria2)
    with patch("app.core.yt_extractor.find_aria2c_binary", return_value="C:\\aria2c.exe"):
        res = _run_ydl_with_fallback(
            fake_mod,
            lambda use_a: {"external_downloader": {"default": "aria2c"}} if use_a else {},
            "https://www.youtube.com/watch?v=O227bKXGRRY",
        )
    assert res["title"] == "Fallback OK"
    assert attempts == [True, False]

    class FakeYdlAuthFail:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=True):
            raise RuntimeError("Sign in to confirm you're not a bot")

    with patch("app.core.yt_extractor.find_aria2c_binary", return_value="C:\\aria2c.exe"):
        with pytest.raises(YouTubeAuthRequiredError):
            _run_ydl_with_fallback(
                SimpleNamespace(YoutubeDL=FakeYdlAuthFail),
                lambda use_a: {},
                "https://www.youtube.com/watch?v=O227bKXGRRY",
            )


@pytest.mark.asyncio
async def test_fetch_comments_fast_times_out_gracefully():
    class SlowCommentsYdl:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=False):
            time.sleep(0.5)
            return {"comments": []}

    with patch("yt_dlp.YoutubeDL", SlowCommentsYdl):
        comments = await fetch_comments_fast("O227bKXGRRY", timeout_sec=0.05)
    assert comments == []


def test_resolve_best_video_stream_blocks_non_http_and_prefers_highest():
    from app.core.yt_extractor import _resolve_best_video_stream

    info_bad = {"requested_formats": [{"vcodec": "avc1", "url": "file:///C:/secret.mp4"}]}
    assert _resolve_best_video_stream(info_bad) == ("", {})

    info_good = {
        "formats": [
            {"vcodec": "avc1", "height": 720, "tbr": 1500, "url": "https://cdn.example/720.mp4"},
            {"vcodec": "avc1", "height": 1080, "tbr": 4200, "url": "https://cdn.example/1080.mp4"},
        ],
        "http_headers": {"User-Agent": "TestUA"},
    }
    url, hdrs = _resolve_best_video_stream(info_good)
    assert url == "https://cdn.example/1080.mp4"
    assert hdrs == {"User-Agent": "TestUA"}


@pytest.mark.asyncio
async def test_download_clip_section_1080p_uses_http_seek_without_full_download(tmp_path):
    from app.core.yt_extractor import download_clip_section_1080p

    class FakeSectionYdl:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=False):
            assert download is False
            return {
                "requested_formats": [
                    {"vcodec": "avc1.640028", "height": 1080, "url": "https://cdn.example/video1080.mp4"}
                ]
            }

    out_mp4 = tmp_path / "clip_1_slice.mp4"

    def fake_ffmpeg_slice(ffmpeg_bin, url, headers, start_sec, end_sec, output_mp4):
        assert url == "https://cdn.example/video1080.mp4"
        assert start_sec == 60.0 and end_sec == 90.0
        with open(output_mp4, "wb") as fh:
            fh.write(b"fake-section-mp4")
        return True

    with patch("yt_dlp.YoutubeDL", FakeSectionYdl), patch(
        "app.core.yt_extractor._slice_remote_stream_ffmpeg_sync", side_effect=fake_ffmpeg_slice
    ):
        res_path = await download_clip_section_1080p("O227bKXGRRY", 60.0, 90.0, str(out_mp4))
    assert res_path == str(out_mp4.resolve())
    assert out_mp4.read_bytes() == b"fake-section-mp4"


def test_ydl_403_triggers_no_chunk_and_web_fallback():
    seen_profiles: list[tuple[bool, object]] = []

    class Fake403Ydl:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=True):
            has_chunk = "http_chunk_size" in self.opts
            pc = ((self.opts.get("extractor_args") or {}).get("youtube") or {}).get("player_client")
            seen_profiles.append((has_chunk, pc))
            if len(seen_profiles) < 3:
                raise RuntimeError("HTTP Error 403: Forbidden")
            return {"id": "OpZYAej0GEM", "title": "Recovered"}

    with patch("app.core.yt_extractor.find_aria2c_binary", return_value=None):
        res = _run_ydl_with_fallback(
            SimpleNamespace(YoutubeDL=Fake403Ydl),
            lambda use_a: {"http_chunk_size": 10_485_760},
            "https://www.youtube.com/watch?v=OpZYAej0GEM",
        )
    assert res["title"] == "Recovered"
    assert seen_profiles == [
        (True, None),
        (False, None),
        (False, ["web", "web_safari"]),
    ]
