"""
VICECLIP STUDIO — YouTube Extractor  (Pass 1)
================================================
Downloads video + audio, extracts YouTube "Most Replayed" heatmap and
top-50 comments via ``yt-dlp``.  Gracefully handles videos where heatmap
or comments are missing / disabled without crashing.

Comment timestamps (``MM:SS`` or ``H:MM:SS``) are regex-parsed into
exact seconds so the Viral Brain can correlate fan-flagged moments.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Awaitable, Callable, Optional

from app.config import get_settings
from app.db.models import HeatmapPoint, TimestampedComment

logger = logging.getLogger("viceclip.extractor")
_WIN_CREATE_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0
_ALLOWED_COOKIE_BROWSERS = {"chrome", "brave", "edge", "firefox", "opera", "vivaldi"}


class YouTubeAuthRequiredError(RuntimeError):
    """Raised cleanly when YouTube requires user sign-in / anti-bot cookie verification."""


def apply_ytdlp_auth_options(opts: dict, settings: object) -> dict:
    """
    Attach sanctioned, user-configured cookie authentication (`cookiefile` or explicit
    `cookiesfrombrowser`) to a yt-dlp options dict when configured by the user.
    """
    cookie_file = getattr(settings, "resolved_youtube_cookies_file", None)
    if cookie_file and os.path.isfile(cookie_file):
        opts["cookiefile"] = cookie_file
        return opts

    browser = (getattr(settings, "ytdlp_cookies_browser", "") or "").strip().lower()
    if browser in _ALLOWED_COOKIE_BROWSERS:
        opts["cookiesfrombrowser"] = (browser,)
    return opts


def _map_ytdlp_auth_error(exc: Exception) -> Optional[YouTubeAuthRequiredError]:
    """Translate raw yt-dlp bot/cookie errors into concise actionable UI guidance."""
    msg = str(exc)
    low = msg.lower()
    if (
        "could not copy chrome cookie database" in low
        or "failed to decrypt" in low
        or "cookie database" in low
        or "dpapi" in low
    ):
        return YouTubeAuthRequiredError(
            "Chromium browsers on Windows (Chrome/Brave/Edge) lock and encrypt cookie databases while running (and often after closing on recent versions). Export cookies.txt from your YouTube tab (e.g. 'Get cookies.txt LOCALLY') and upload/paste it in Settings -> YouTube Authentication, or select Firefox."
        )
    if (
        "sign in to confirm you're not a bot" in low
        or "confirm you’re not a bot" in low
        or "confirm you are not a bot" in low
        or "use --cookies" in low
        or "cookies-from-browser" in low
    ):
        return YouTubeAuthRequiredError(
            "YouTube requires account sign-in verification for this video. Open Settings (top-right gear) -> YouTube Authentication to upload/paste a Netscape cookies.txt file or select your signed-in browser, or complete YouTube sign-in in your browser first."
        )
    return None

# ═══════════════════════════════════════════════════════════════════════════════
# VIDEO-ID NORMALISATION
# ═══════════════════════════════════════════════════════════════════════════════

_YT_ID_RE = re.compile(
    r"""(?:youtube\.com/(?:watch\?.*?v=|embed/|v/|shorts/|live/)
        |youtu\.be/)
        (?P<id>[A-Za-z0-9_-]{11})""",
    re.VERBOSE,
)
_BARE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


_YT_ALLOWED_HOSTS = {"youtube.com", "youtu.be", "youtube-nocookie.com"}


def _is_youtube_hostname(host: str) -> bool:
    clean = (host or "").strip().lower().rstrip(".")
    return any(clean == dom or clean.endswith(f".{dom}") for dom in _YT_ALLOWED_HOSTS)


def normalize_video_id(url_or_id: str) -> str:
    """
    Extract the 11-character YouTube video ID from any URL variant,
    or return the string as-is if it already looks like a bare ID.

    Raises ``ValueError`` if no valid ID can be found or hostname is not YouTube.
    """
    from urllib.parse import urlparse

    url_or_id = url_or_id.strip()
    if not url_or_id or len(url_or_id) > 2048:
        raise ValueError("Empty or oversized YouTube URL")
    if _BARE_ID_RE.match(url_or_id):
        return url_or_id

    candidate = url_or_id
    if "://" not in candidate and ("/" in candidate or "." in candidate):
        candidate = f"https://{candidate}"
    if "://" in candidate:
        parsed = urlparse(candidate)
        if parsed.scheme.lower() not in ("http", "https") or not _is_youtube_hostname(parsed.hostname or ""):
            raise ValueError(f"URL must point to a valid youtube.com or youtu.be host: {url_or_id!r}")

    m = _YT_ID_RE.search(url_or_id)
    if m:
        return m.group("id")
    raise ValueError(f"Cannot extract YouTube video ID from: {url_or_id!r}")


# ═══════════════════════════════════════════════════════════════════════════════
# TIMESTAMP PARSING FROM COMMENT TEXT
# ═══════════════════════════════════════════════════════════════════════════════

_TS_RE = re.compile(r"\b(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\b")


def parse_comment_timestamps(text: str) -> list[float]:
    """
    Find every ``MM:SS`` or ``H:MM:SS`` timestamp in *text* and return
    them as a list of seconds.
    """
    results: list[float] = []
    for m in _TS_RE.finditer(text):
        hours = int(m.group(1)) if m.group(1) else 0
        minutes = int(m.group(2))
        seconds = int(m.group(3))
        total = hours * 3600 + minutes * 60 + seconds
        results.append(float(total))
    return results


# ═══════════════════════════════════════════════════════════════════════════════
# HEATMAP EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════


def _extract_heatmap(info: dict) -> list[HeatmapPoint]:
    """
    Pull the Most Replayed heatmap from yt-dlp's ``info_dict``.
    Returns an empty list (never crashes) if the video has no heatmap.
    """
    raw = info.get("heatmap")
    if not raw:
        logger.info("No Most Replayed heatmap available for this video")
        return []

    points: list[HeatmapPoint] = []
    for entry in raw:
        try:
            points.append(
                HeatmapPoint(
                    start_sec=float(entry.get("start_time", entry.get("start", 0))),
                    end_sec=float(entry.get("end_time", entry.get("end", 0))),
                    intensity=float(entry.get("value", entry.get("intensity", 0))),
                )
            )
        except (TypeError, ValueError) as exc:
            logger.debug("Skipping malformed heatmap entry %s: %s", entry, exc)
    logger.info("Extracted %d heatmap segments", len(points))
    return points


# ═══════════════════════════════════════════════════════════════════════════════
# COMMENT EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════


def _extract_comments(info: dict, max_comments: int = 50) -> list[TimestampedComment]:
    """
    Pull top comments from yt-dlp's ``info_dict``, regex-parse any
    ``MM:SS`` / ``H:MM:SS`` timestamps, and return only comments that
    contain at least one timestamp.

    Returns an empty list if comments are disabled / unavailable.
    """
    raw_comments = info.get("comments")
    if not raw_comments:
        logger.info("No comments available for this video")
        return []

    timestamped: list[TimestampedComment] = []
    for c in raw_comments[:max_comments * 3]:
        text = c.get("text", "")
        if not text:
            continue
        timestamps = parse_comment_timestamps(text)
        if not timestamps:
            continue
        likes = int(c.get("like_count", 0) or 0)
        for ts in timestamps:
            timestamped.append(
                TimestampedComment(text=text, timestamp_sec=ts, likes=likes)
            )

    timestamped.sort(key=lambda x: x.likes, reverse=True)
    result = timestamped[:max_comments]
    logger.info(
        "Extracted %d timestamped comments (from %d total)",
        len(result),
        len(raw_comments),
    )
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════


class ExtractionResult:
    """Container for all data returned by ``extract_video``."""

    __slots__ = (
        "video_id",
        "url",
        "title",
        "channel",
        "duration_sec",
        "thumbnail_url",
        "video_path",
        "audio_path",
        "heatmap",
        "comments",
        "info_dict",
    )

    def __init__(
        self,
        video_id: str,
        url: str,
        title: str,
        channel: str,
        duration_sec: float,
        thumbnail_url: str,
        video_path: str,
        audio_path: str,
        heatmap: list[HeatmapPoint],
        comments: list[TimestampedComment],
        info_dict: dict,
    ) -> None:
        self.video_id = video_id
        self.url = url
        self.title = title
        self.channel = channel
        self.duration_sec = duration_sec
        self.thumbnail_url = thumbnail_url
        self.video_path = video_path
        self.audio_path = audio_path
        self.heatmap = heatmap
        self.comments = comments
        self.info_dict = info_dict

    def to_cache_dict(self) -> dict:
        """Serialise to a dict suitable for ``cache_upsert_video``."""
        return {
            "video_id": self.video_id,
            "url": self.url,
            "title": self.title,
            "channel": self.channel,
            "duration_sec": self.duration_sec,
            "thumbnail_url": self.thumbnail_url,
            "transcript_json": "[]",
            "heatmap_json": [hp.model_dump() for hp in self.heatmap],
            "comments_json": [tc.model_dump() for tc in self.comments],
            "audio_spikes_json": "[]",
            "visual_spikes_json": "[]",
            "download_path": self.video_path,
            "audio_path": self.audio_path,
        }


ProgressCallback = Optional[Callable[[str, float, str], Awaitable[None]]]


def find_aria2c_binary() -> Optional[str]:
    """Locate aria2c executable on PATH or common Windows WinGet package locations."""
    found = shutil.which("aria2c")
    if found:
        return found
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            winget_pkgs = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
            if winget_pkgs.is_dir():
                for candidate in winget_pkgs.glob("aria2.aria2*/**/aria2c.exe"):
                    if candidate.is_file():
                        return str(candidate)
    return None


def _detect_js_runtimes() -> dict:
    js_runtimes: dict = {}
    if shutil.which("deno"):
        js_runtimes["deno"] = {}
    if shutil.which("node"):
        js_runtimes["node"] = {}
    return js_runtimes


def _format_speed(speed_bps: Optional[float]) -> str:
    if not speed_bps or speed_bps <= 0:
        return ""
    mbps = speed_bps / (1024.0 * 1024.0)
    if mbps >= 1.0:
        return f"{mbps:.1f} MB/s"
    return f"{speed_bps / 1024.0:.0f} KB/s"


def _format_eta(eta_sec: Optional[float]) -> str:
    if eta_sec is None or eta_sec < 0:
        return ""
    secs = int(eta_sec)
    mins, rem = divmod(secs, 60)
    return f"{mins:02d}:{rem:02d}"


def make_progress_hook(
    loop: asyncio.AbstractEventLoop,
    progress_cb: ProgressCallback,
    *,
    label: str = "Downloading Media",
    base_pct: float = 15.0,
    span_pct: float = 25.0,
    min_interval_sec: float = 0.35,
):
    """Build a thread-safe yt-dlp progress_hook throttled to avoid WebSocket spam."""
    last_emit = 0.0

    def _dispatch(pct: float, msg: str) -> None:
        if progress_cb is None:
            return
        try:
            task = asyncio.ensure_future(progress_cb(label, pct, msg))
            task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
        except Exception:
            pass

    def _hook(d: dict) -> None:
        nonlocal last_emit
        if progress_cb is None or loop.is_closed():
            return
        status = d.get("status")
        if status == "downloading":
            now = time.monotonic()
            if now - last_emit < min_interval_sec:
                return
            last_emit = now

            downloaded = float(d.get("downloaded_bytes") or 0.0)
            total = float(d.get("total_bytes") or d.get("total_bytes_estimate") or 0.0)
            frac = min(1.0, max(0.0, downloaded / total)) if total > 0 else 0.0
            pct = round(base_pct + frac * span_pct, 1)

            parts = [f"{label}: {frac * 100:.0f}%"] if total > 0 else [f"{label}..."]
            spd = _format_speed(d.get("speed"))
            if spd:
                parts.append(spd)
            eta = _format_eta(d.get("eta"))
            if eta:
                parts.append(f"ETA {eta}")
            msg = " · ".join(parts)

            try:
                loop.call_soon_threadsafe(_dispatch, pct, msg)
            except RuntimeError:
                pass
        elif status == "finished":
            pct = round(base_pct + span_pct, 1)
            try:
                loop.call_soon_threadsafe(_dispatch, pct, f"{label}: Stream ready")
            except RuntimeError:
                pass

    return _hook


def build_ytdlp_base_opts(
    settings: object,
    *,
    js_runtimes: Optional[dict] = None,
    use_aria2c: bool = True,
    progress_hooks: Optional[list] = None,
) -> dict:
    """Build tuned yt-dlp options with parallel fragments, 10MB chunks, and optional aria2c."""
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "overwrites": False,
        "retries": 5,
        "fragment_retries": 5,
        "file_access_retries": 3,
        "extractor_retries": 3,
        "socket_timeout": 15,
        "concurrent_fragment_downloads": 8,
        "http_chunk_size": 10_485_760,
        "postprocessors": [],
    }
    if js_runtimes:
        opts["js_runtimes"] = js_runtimes
    if progress_hooks:
        opts["progress_hooks"] = progress_hooks
    if use_aria2c:
        aria2_bin = find_aria2c_binary()
        if aria2_bin:
            opts["external_downloader"] = {"default": aria2_bin}
            opts["external_downloader_args"] = {
                "aria2c": [
                    "-x", "16",
                    "-s", "16",
                    "-k", "4M",
                    "--min-split-size=1M",
                    "--summary-interval=0",
                    "--console-log-level=warn",
                ]
            }
    apply_ytdlp_auth_options(opts, settings)
    return opts


def _run_ydl_with_fallback(yt_dlp_mod, opts_factory: Callable[[bool], dict], canonical_url: str, *, download: bool = True) -> dict:
    """
    Run yt-dlp with aria2c acceleration when available, automatically falling back to:
      1) native yt-dlp concurrency (no aria2c),
      2) fresh extraction without http_chunk_size (bypasses DASH range 403s),
      3) web/web_safari player client fallback on transient YouTube 403/format blocks.
    """
    aria2_available = bool(find_aria2c_binary())
    strategies: list[tuple[bool, str]] = []
    if aria2_available:
        strategies.append((True, "default"))
    strategies.extend([(False, "default"), (False, "no_chunk"), (False, "web_fallback")])

    last_exc: Optional[Exception] = None
    for idx, (attempt_aria2, profile) in enumerate(strategies):
        opts = opts_factory(attempt_aria2)
        if profile == "no_chunk":
            opts.pop("http_chunk_size", None)
            opts["overwrites"] = True
        elif profile == "web_fallback":
            opts.pop("http_chunk_size", None)
            opts["overwrites"] = True
            ext_args = dict(opts.get("extractor_args") or {})
            yt_args = dict(ext_args.get("youtube") or {})
            yt_args["player_client"] = ["web", "web_safari"]
            ext_args["youtube"] = yt_args
            opts["extractor_args"] = ext_args

        try:
            with yt_dlp_mod.YoutubeDL(opts) as ydl:
                return ydl.extract_info(canonical_url, download=download)
        except Exception as exc:
            last_exc = exc
            mapped = _map_ytdlp_auth_error(exc)
            if mapped is not None:
                raise mapped from exc

            low = str(exc).lower()
            if "video is unavailable" in low or "private video" in low or "video unavailable" in low:
                raise

            is_transient_403 = ("403" in low or "forbidden" in low or "requested format" in low)
            has_next = idx + 1 < len(strategies)
            if attempt_aria2 and has_next:
                logger.warning("aria2c download attempt failed (%s) — falling back to native yt-dlp concurrency", exc)
                continue
            if is_transient_403 and has_next:
                logger.warning("YouTube transient %s during '%s' — retrying with fallback profile", exc, profile)
                continue
            raise

    if last_exc is not None:
        raise last_exc
    return {}


async def extract_audio_and_meta(
    url: str,
    *,
    progress_cb: ProgressCallback = None,
) -> dict:
    """
    Stage 1 (Fast Audio + Metadata):
    Downloads only the audio stream (`bestaudio[ext=m4a]`) plus title/heatmap/duration
    WITHOUT slow comment pagination so Whisper CUDA can start within seconds.
    """
    import yt_dlp

    settings = get_settings()
    video_id = normalize_video_id(url)
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    cache_dir = Path(settings.cache_dir) / video_id
    cache_dir.mkdir(parents=True, exist_ok=True)

    existing_audio = ""
    for ext in (".m4a", ".webm", ".opus", ".mp3"):
        cand = cache_dir / f"{video_id}{ext}"
        if cand.is_file() and cand.stat().st_size > 0:
            existing_audio = str(cand)
            break

    js_runtimes = _detect_js_runtimes()
    loop = asyncio.get_running_loop()
    hooks = [
        make_progress_hook(
            loop,
            progress_cb,
            label="Fetching Audio",
            base_pct=10.0,
            span_pct=8.0,
        )
    ] if (progress_cb and not existing_audio) else None

    def _opts_factory(use_aria2: bool) -> dict:
        opts = build_ytdlp_base_opts(
            settings,
            js_runtimes=js_runtimes,
            use_aria2c=use_aria2 and not bool(existing_audio),
            progress_hooks=hooks,
        )
        opts.update(
            {
                "format": "bestaudio[ext=m4a]/bestaudio/best",
                "outtmpl": str(cache_dir / f"{video_id}.%(ext)s"),
                "getcomments": False,
                "skip_download": bool(existing_audio),
            }
        )
        return opts

    logger.info("Turbo Stage 1 (Audio + Meta): %s", canonical_url)
    info = await loop.run_in_executor(
        None,
        lambda: _run_ydl_with_fallback(yt_dlp, _opts_factory, canonical_url, download=not bool(existing_audio)),
    )

    actual_audio = existing_audio
    if not actual_audio:
        for ext in (".m4a", ".webm", ".opus", ".mp3", ".mp4"):
            cand = cache_dir / f"{video_id}{ext}"
            if cand.is_file() and cand.stat().st_size > 0:
                actual_audio = str(cand)
                break

    if not actual_audio:
        raise RuntimeError(f"Audio stream download produced no output file for {video_id}")

    title = info.get("title", info.get("fulltitle", ""))
    channel = info.get("uploader", info.get("channel", ""))
    duration = float(info.get("duration", 0) or 0)
    thumb = info.get("thumbnail", "")
    heatmap = _extract_heatmap(info)

    return {
        "video_id": video_id,
        "url": canonical_url,
        "title": title,
        "channel": channel,
        "duration_sec": duration,
        "thumbnail_url": thumb,
        "heatmap": heatmap,
        "audio_path": actual_audio,
        "cache_dir": cache_dir,
        "info_dict": info,
    }


def _mux_video_and_audio_sync(
    ffmpeg_bin: str,
    video_only_path: str,
    audio_path: str,
    out_mp4_path: str,
) -> bool:
    """Fast lossless container mux with +faststart for instant browser Trimmer seeking."""
    from app.core.proc_utils import run_subprocess_safe

    cmd_mux = [
        ffmpeg_bin, "-y", "-loglevel", "error",
        "-i", str(Path(video_only_path).resolve()),
        "-i", str(Path(audio_path).resolve()),
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-c", "copy",
        "-movflags", "+faststart",
        str(Path(out_mp4_path).resolve()),
    ]
    res = run_subprocess_safe(cmd_mux, timeout=120)
    if res.returncode == 0 and os.path.isfile(out_mp4_path) and os.path.getsize(out_mp4_path) > 0:
        return True

    # Fallback: copy stream as-is in case video file already embeds audio
    cmd_remux = [
        ffmpeg_bin, "-y", "-loglevel", "error",
        "-i", str(Path(video_only_path).resolve()),
        "-c", "copy",
        "-movflags", "+faststart",
        str(Path(out_mp4_path).resolve()),
    ]
    res2 = run_subprocess_safe(cmd_remux, timeout=120)
    return res2.returncode == 0 and os.path.isfile(out_mp4_path) and os.path.getsize(out_mp4_path) > 0


async def download_video_1080p(
    video_id: str,
    cache_dir: Path,
    *,
    audio_path: str = "",
    max_resolution: int = 1080,
    progress_cb: ProgressCallback = None,
) -> str:
    """
    Stage 2 (Parallel 1080p Video Stream + Lossless Faststart Mux):
    Runs concurrently with Whisper CUDA so full 1080p H.264 is ready without serial stall.
    """
    import yt_dlp

    settings = get_settings()
    final_mp4 = cache_dir / f"{video_id}.mp4"
    if final_mp4.is_file() and final_mp4.stat().st_size > 0:
        if progress_cb:
            await progress_cb("Downloading 1080p Video", 42.0, "Using cached 1080p MP4")
        return str(final_mp4)

    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    js_runtimes = _detect_js_runtimes()
    loop = asyncio.get_running_loop()
    hooks = [
        make_progress_hook(
            loop,
            progress_cb,
            label="Downloading 1080p Video",
            base_pct=18.0,
            span_pct=24.0,
        )
    ] if progress_cb else None

    vonly_prefix = f"{video_id}_vonly"

    def _opts_factory(use_aria2: bool) -> dict:
        opts = build_ytdlp_base_opts(
            settings,
            js_runtimes=js_runtimes,
            use_aria2c=use_aria2,
            progress_hooks=hooks,
        )
        opts.update(
            {
                "format": (
                    f"bestvideo[height<={max_resolution}][ext=mp4][vcodec^=avc1]/"
                    f"bestvideo[height<={max_resolution}][ext=mp4]/"
                    f"best[height<={max_resolution}][ext=mp4]/best"
                ),
                "outtmpl": str(cache_dir / f"{vonly_prefix}.%(ext)s"),
                "getcomments": False,
                "overwrites": True,
            }
        )
        return opts

    logger.info("Turbo Stage 2 (1080p Video Stream): %s", canonical_url)
    await loop.run_in_executor(
        None,
        lambda: _run_ydl_with_fallback(yt_dlp, _opts_factory, canonical_url, download=True),
    )

    vonly_path = ""
    for f in cache_dir.iterdir():
        if f.stem == vonly_prefix and f.is_file() and f.stat().st_size > 0:
            vonly_path = str(f)
            break

    if not vonly_path:
        raise RuntimeError(f"1080p video download produced no output for {video_id}")

    try:
        if audio_path and os.path.isfile(audio_path):
            ok = await loop.run_in_executor(
                None,
                lambda: _mux_video_and_audio_sync(settings.ffmpeg_path, vonly_path, audio_path, str(final_mp4)),
            )
            if ok:
                return str(final_mp4)
        shutil.move(vonly_path, str(final_mp4))
        vonly_path = ""
        return str(final_mp4)
    finally:
        if vonly_path and os.path.isfile(vonly_path):
            try:
                os.remove(vonly_path)
            except OSError:
                pass


def _resolve_best_video_stream(info: dict) -> tuple[str, dict]:
    """Select direct HTTPS video stream URL and optional headers from yt-dlp info_dict."""
    from urllib.parse import urlparse

    candidates = []
    req = info.get("requested_formats")
    if isinstance(req, list):
        candidates.extend([f for f in req if (f.get("vcodec") or "none") != "none"])
    if info.get("url") and (info.get("vcodec") or "none") != "none":
        candidates.append(info)
    fmts = info.get("formats")
    if isinstance(fmts, list) and not candidates:
        video_only = [
            f for f in fmts
            if (f.get("vcodec") or "none") != "none" and f.get("url")
        ]
        if video_only:
            video_only.sort(key=lambda f: (int(f.get("height") or 0), int(f.get("tbr") or 0)), reverse=True)
            candidates.append(video_only[0])

    for cand in candidates:
        raw_url = str(cand.get("url") or "").strip()
        if not raw_url:
            continue
        parsed = urlparse(raw_url)
        if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
            headers = cand.get("http_headers") or info.get("http_headers") or {}
            return raw_url, headers
    return "", {}


def _slice_remote_stream_ffmpeg_sync(
    ffmpeg_bin: str,
    stream_url: str,
    http_headers: dict,
    start_sec: float,
    end_sec: float,
    output_mp4: str,
) -> bool:
    """
    Fetch ONLY [start_sec, end_sec] from remote HTTPS DASH stream via coarse HTTP Range seek
    + accurate fine cut, encoding crisp ultrafast libx264 on CPU (zero VRAM contention).
    """
    from app.core.proc_utils import run_subprocess_safe

    safe_start = max(0.0, float(start_sec))
    dur = max(0.5, float(end_sec) - safe_start)
    coarse = max(0.0, safe_start - 5.0)
    fine = safe_start - coarse

    cmd = [ffmpeg_bin, "-y", "-loglevel", "error", "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "2"]
    if isinstance(http_headers, dict) and http_headers:
        ua = http_headers.get("User-Agent")
        if ua:
            cmd.extend(["-user_agent", str(ua)])
        extra_hdrs = [
            f"{k}: {v}"
            for k, v in http_headers.items()
            if k.lower() != "user-agent" and "\r" not in str(v) and "\n" not in str(v)
        ]
        if extra_hdrs:
            cmd.extend(["-headers", "\r\n".join(extra_hdrs) + "\r\n"])
    cmd.extend([
        "-ss", f"{coarse:.3f}",
        "-i", stream_url,
        "-ss", f"{fine:.3f}",
        "-t", f"{dur:.3f}",
        "-map", "0:v:0",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
        "-pix_fmt", "yuv420p", "-an",
        str(Path(output_mp4).resolve()),
    ])
    res = run_subprocess_safe(cmd, timeout=90)
    return res.returncode == 0 and os.path.isfile(output_mp4) and os.path.getsize(output_mp4) > 0


async def download_clip_section_1080p(
    video_id: str,
    start_sec: float,
    end_sec: float,
    output_mp4_path: str,
    *,
    max_resolution: int = 1080,
) -> str:
    """
    Zero-Full-Download Section Fetcher:
    Resolves the 1080p DASH stream URL and pulls ONLY `[start_sec, end_sec]` over HTTP Range,
    falling back to yt-dlp `download_sections` if direct FFmpeg seek is unavailable.
    """
    import yt_dlp
    from yt_dlp.utils import download_range_func

    settings = get_settings()
    clean_id = normalize_video_id(video_id)
    canonical_url = f"https://www.youtube.com/watch?v={clean_id}"
    js_runtimes = _detect_js_runtimes()
    safe_start = max(0.0, float(start_sec))
    safe_end = max(safe_start + 1.0, float(end_sec))

    out_path = str(Path(output_mp4_path).resolve())
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    if os.path.isfile(out_path):
        os.remove(out_path)

    fmt = (
        f"bestvideo[height<={max_resolution}][ext=mp4][vcodec^=avc1]/"
        f"bestvideo[height<={max_resolution}][ext=mp4]/"
        f"best[height<={max_resolution}][ext=mp4]/best"
    )

    def _get_stream_info() -> dict:
        opts = build_ytdlp_base_opts(settings, js_runtimes=js_runtimes, use_aria2c=False)
        opts.update({"format": fmt, "getcomments": False, "skip_download": True})
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(canonical_url, download=False) or {}
        except Exception as exc:
            mapped = _map_ytdlp_auth_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise

    loop = asyncio.get_running_loop()
    info = await loop.run_in_executor(None, _get_stream_info)
    stream_url, headers = _resolve_best_video_stream(info)

    if stream_url:
        logger.info("Fetching section-only 1080p slice [%.1fs - %.1fs] via HTTP range seek for %s", safe_start, safe_end, clean_id)
        ok = await loop.run_in_executor(
            None,
            lambda: _slice_remote_stream_ffmpeg_sync(
                settings.ffmpeg_path,
                stream_url,
                headers,
                safe_start,
                safe_end,
                out_path,
            ),
        )
        if ok:
            return out_path
        logger.warning("Direct HTTP range seek failed for %s — trying yt-dlp download_sections", clean_id)

    # Fallback: yt-dlp download_sections + force keyframes at cuts
    out_prefix = str(Path(out_path).with_suffix(""))

    def _run_sections() -> None:
        opts = build_ytdlp_base_opts(settings, js_runtimes=js_runtimes, use_aria2c=False)
        opts.update(
            {
                "format": fmt,
                "outtmpl": f"{out_prefix}.%(ext)s",
                "getcomments": False,
                "overwrites": True,
                "download_ranges": download_range_func(None, [(safe_start, safe_end)]),
                "force_keyframes_at_cuts": True,
            }
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([canonical_url])
        except Exception as exc:
            mapped = _map_ytdlp_auth_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise

    await loop.run_in_executor(None, _run_sections)
    if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
        return out_path
    for ext in (".mp4", ".mkv", ".webm"):
        cand = Path(f"{out_prefix}{ext}")
        if cand.is_file() and cand.stat().st_size > 0:
            if str(cand) != out_path:
                shutil.move(str(cand), out_path)
            return out_path
    raise RuntimeError(f"Section-only 1080p download produced no output for {clean_id} [{safe_start:.1f}-{safe_end:.1f}s]")


async def fetch_comments_fast(
    video_id: str,
    *,
    max_comments: int = 50,
    timeout_sec: float = 12.0,
) -> list[TimestampedComment]:
    """
    Non-blocking top-comments fetcher bounded by timeout_sec so slow YouTube comment pagination
    never delays Whisper or rendering.
    """
    import yt_dlp

    settings = get_settings()
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    js_runtimes = _detect_js_runtimes()

    def _run_comments() -> list[TimestampedComment]:
        opts = build_ytdlp_base_opts(settings, js_runtimes=js_runtimes, use_aria2c=False)
        opts.update(
            {
                "skip_download": True,
                "getcomments": True,
                "extractor_args": {
                    "youtube": {
                        "comment_sort": ["top"],
                        "max_comments": [str(max_comments * 3), "0", "0", "0"],
                    }
                },
            }
        )
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(canonical_url, download=False)
        return _extract_comments(info or {}, max_comments=max_comments)

    loop = asyncio.get_running_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(None, _run_comments), timeout=timeout_sec)
    except asyncio.TimeoutError:
        logger.warning("Comment fetch timed out after %.1fs for %s — continuing without comments", timeout_sec, video_id)
        return []
    except Exception as exc:
        logger.warning("Non-fatal comment fetch error for %s: %s", video_id, exc)
        return []


async def extract_video(
    url: str,
    *,
    max_comments: int = 50,
    max_resolution: int = 1080,
    progress_cb: ProgressCallback = None,
) -> ExtractionResult:
    """
    Hybrid Turbo extractor:
      1) Downloads audio + metadata first (fast start, zero comment blocking).
      2) Downloads 1080p video + top timestamped comments concurrently, then stream-muxes.
    """
    meta = await extract_audio_and_meta(url, progress_cb=progress_cb)
    video_id = meta["video_id"]
    cache_dir = meta["cache_dir"]
    duration = meta["duration_sec"]

    video_path, comments = await asyncio.gather(
        download_video_1080p(
            video_id,
            cache_dir,
            audio_path=meta["audio_path"],
            max_resolution=max_resolution,
            progress_cb=progress_cb,
        ),
        fetch_comments_fast(video_id, max_comments=max_comments, timeout_sec=12.0),
    )

    if duration > 0:
        comments = [c for c in comments if 0.0 <= c.timestamp_sec <= duration]

    result = ExtractionResult(
        video_id=video_id,
        url=meta["url"],
        title=meta["title"],
        channel=meta["channel"],
        duration_sec=duration,
        thumbnail_url=meta["thumbnail_url"],
        video_path=video_path,
        audio_path=meta["audio_path"],
        heatmap=meta["heatmap"],
        comments=comments,
        info_dict=meta["info_dict"],
    )

    logger.info(
        "Turbo Extraction complete: '%s' by %s (%.0fs) — %d heatmap pts, %d comments",
        meta["title"],
        meta["channel"],
        duration,
        len(meta["heatmap"]),
        len(comments),
    )
    return result
