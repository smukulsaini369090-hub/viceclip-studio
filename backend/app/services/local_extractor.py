"""
VICECLIP STUDIO — Local Media Engine (Pass 1 Local Ingest)
============================================================
Handles local PC video files (Zero-Copy Reference Mode + Chunked Upload Mode):
  • Safe extension & regular-file validation
  • FFprobe metadata inspection (duration, resolution, FPS, VFR detection, rotation,
    all multi-track audio streams for OBS/ShadowPlay recordings)
  • Fast preview thumbnail generation inside confined workspace cache
  • Multi-track audio extraction (`auto_mix` amix or selected stream index) + silent video synthesis
  • Local excitement heatmap curve generation from librosa/OpenCV signals
  • Loopback-only Windows native File Explorer picker (STA WinForms OpenFileDialog)
  • Short-lived server-side selection token registry (prevents arbitrary remote path access)
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import mimetypes
import os
import secrets
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.core.proc_utils import run_subprocess_safe
from app.db.models import (
    AudioSpike,
    HeatmapPoint,
    LocalAudioTrack,
    LocalMediaMetadata,
    VisualSpike,
    validate_safe_id,
)

logger = logging.getLogger("viceclip.local_extractor")

SUPPORTED_LOCAL_EXTENSIONS: tuple[str, ...] = (
    ".mp4",
    ".mkv",
    ".mov",
    ".webm",
    ".avi",
    ".flv",
    ".ts",
    ".m4v",
)
SUPPORTED_LOCAL_EXT_SET: frozenset[str] = frozenset(SUPPORTED_LOCAL_EXTENSIONS)
MAX_UPLOAD_BYTES: int = 20 * 1024 * 1024 * 1024  # 20 GiB ceiling
SELECTION_TTL_SEC: float = 2 * 3600.0
UPLOAD_TTL_SEC: float = 6 * 3600.0


# ═══════════════════════════════════════════════════════════════════════════════
# IN-MEMORY ALLOWLIST & UPLOAD REGISTRIES
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class SelectionEntry:
    """Short-lived server-side allowlisted local video selection."""

    token: str
    video_id: str
    canonical_path: str
    filename: str
    storage_mode: str  # "reference" | "uploaded"
    size_bytes: int
    media_metadata: LocalMediaMetadata
    thumbnail_path: str = ""
    staging_dir: str = ""
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + SELECTION_TTL_SEC)


@dataclass
class UploadSession:
    """Active chunked streaming upload session stored inside workspace temp cache."""

    upload_id: str
    video_id: str
    original_filename: str
    extension: str
    expected_size: int
    session_dir: Path
    part_path: Path
    received_bytes: int = 0
    created_at: float = field(default_factory=time.time)
    last_activity_at: float = field(default_factory=time.time)


_REGISTRY_LOCK = threading.Lock()
_SELECTION_STORE: dict[str, SelectionEntry] = {}
_UPLOAD_STORE: dict[str, UploadSession] = {}


def touch_upload_session(upload_id: str) -> None:
    """Refresh activity TTL timestamp for an active chunked upload."""
    with _REGISTRY_LOCK:
        sess = _UPLOAD_STORE.get(upload_id)
        if sess is not None:
            sess.last_activity_at = time.time()


def _staging_root() -> Path:
    cfg = get_settings()
    root = (Path(cfg.cache_dir).resolve() / "_local_staging").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _uploads_root() -> Path:
    cfg = get_settings()
    root = (Path(cfg.cache_dir).resolve() / "_local_uploads").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def purge_expired_sessions() -> None:
    """Remove expired selection tokens and stale upload sessions (never touches user originals)."""
    now = time.time()
    stale_staging: list[Path] = []
    stale_uploads: list[Path] = []

    with _REGISTRY_LOCK:
        for tok in [k for k, v in _SELECTION_STORE.items() if v.expires_at < now]:
            entry = _SELECTION_STORE.pop(tok, None)
            if entry and entry.staging_dir:
                stale_staging.append(Path(entry.staging_dir))
        for uid in [k for k, v in _UPLOAD_STORE.items() if (now - v.last_activity_at) > UPLOAD_TTL_SEC]:
            sess = _UPLOAD_STORE.pop(uid, None)
            if sess:
                stale_uploads.append(sess.session_dir)

    s_root = _staging_root()
    for d in stale_staging:
        try:
            rd = d.resolve()
            if rd.is_dir() and rd.is_relative_to(s_root) and rd != s_root:
                shutil.rmtree(rd, ignore_errors=True)
        except OSError:
            pass

    u_root = _uploads_root()
    for d in stale_uploads:
        try:
            rd = d.resolve()
            if rd.is_dir() and rd.is_relative_to(u_root) and rd != u_root:
                shutil.rmtree(rd, ignore_errors=True)
        except OSError:
            pass


def sweep_orphan_temp_dirs(max_age_sec: float = UPLOAD_TTL_SEC) -> int:
    """
    Startup/periodic disk GC strictly confined to `cache/_local_uploads/` and
    `cache/_local_staging/`. NEVER touches user originals or active sessions.
    """
    now = time.time()
    removed = 0
    with _REGISTRY_LOCK:
        active_uploads = {s.upload_id for s in _UPLOAD_STORE.values()}
        active_staging = {Path(e.staging_dir).name for e in _SELECTION_STORE.values() if e.staging_dir}

    for root, active_names in ((_uploads_root(), active_uploads), (_staging_root(), active_staging)):
        for child in list(root.iterdir()):
            if not child.is_dir() or child.name in active_names:
                continue
            try:
                resolved = child.resolve()
                if not resolved.is_relative_to(root) or resolved == root:
                    continue
                if (now - resolved.stat().st_mtime) >= max_age_sec:
                    shutil.rmtree(resolved, ignore_errors=True)
                    removed += 1
            except OSError as exc:
                logger.debug("Orphan GC skipped %s: %s", child.name, exc)
    if removed:
        logger.info("Orphan temp GC removed %d expired upload/staging dir(s).", removed)
    return removed


def register_selection(
    *,
    canonical_path: str,
    storage_mode: str,
    media_metadata: LocalMediaMetadata,
    video_id: Optional[str] = None,
    filename: Optional[str] = None,
    thumbnail_path: str = "",
    staging_dir: str = "",
) -> SelectionEntry:
    """Register a validated local file path inside the short-lived token allowlist."""
    purge_expired_sessions()
    if storage_mode not in ("reference", "uploaded"):
        raise ValueError("Invalid local_storage_mode")

    token = secrets.token_urlsafe(24)
    vid = validate_safe_id(video_id or f"local_{secrets.token_hex(8)}", "video_id")
    safe_name = Path(filename or canonical_path).name
    entry = SelectionEntry(
        token=token,
        video_id=vid,
        canonical_path=str(Path(canonical_path).resolve()),
        filename=safe_name,
        storage_mode=storage_mode,
        size_bytes=media_metadata.file_size_bytes,
        media_metadata=media_metadata,
        thumbnail_path=thumbnail_path,
        staging_dir=staging_dir,
    )
    with _REGISTRY_LOCK:
        _SELECTION_STORE[token] = entry
    return entry


def get_selection(token: str) -> Optional[SelectionEntry]:
    """Lookup a non-expired selection token from the server-side allowlist."""
    purge_expired_sessions()
    cleaned = (token or "").strip()
    if not cleaned:
        return None
    with _REGISTRY_LOCK:
        entry = _SELECTION_STORE.get(cleaned)
        if entry is None:
            return None
        if entry.expires_at < time.time():
            _SELECTION_STORE.pop(cleaned, None)
            return None
        return entry


def consume_selection_staging(token: str, target_video_dir: Path) -> str:
    """
    Copy staged thumbnail (never user original!) into project cache directory
    and return its relative `/cache/<video_id>/cover_source.jpg` URL if available.
    """
    entry = get_selection(token)
    if entry is None or not entry.thumbnail_path:
        return ""
    src_thumb = Path(entry.thumbnail_path).resolve()
    if not src_thumb.is_file():
        return ""
    target_video_dir.mkdir(parents=True, exist_ok=True)
    dest_thumb = (target_video_dir / "cover_source.jpg").resolve()
    if src_thumb != dest_thumb:
        shutil.copy2(src_thumb, dest_thumb)
    return f"/cache/{entry.video_id}/cover_source.jpg"


# ═══════════════════════════════════════════════════════════════════════════════
# CHUNKED RESUMABLE UPLOAD HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def validate_upload_filename(raw_name: str) -> tuple[str, str]:
    """Reject traversal/path separators and enforce supported video extensions."""
    raw = (raw_name or "").strip()
    if not raw or "/" in raw or "\\" in raw or "\x00" in raw or ".." in raw or raw in (".", ".."):
        raise ValueError("Invalid upload filename")
    cleaned = Path(raw).name.strip()
    if not cleaned or cleaned != raw or ".." in cleaned:
        raise ValueError("Invalid upload filename")
    ext = Path(cleaned).suffix.lower()
    if ext not in SUPPORTED_LOCAL_EXT_SET:
        raise ValueError(
            f"Unsupported video extension '{ext or '(none)'}'. Supported: {', '.join(SUPPORTED_LOCAL_EXTENSIONS)}"
        )
    return cleaned, ext


def create_upload_session(filename: str, file_size_bytes: int) -> UploadSession:
    """Allocate a confined temp upload session inside cache/_local_uploads/<upload_id>."""
    purge_expired_sessions()
    clean_name, ext = validate_upload_filename(filename)
    if file_size_bytes <= 0 or file_size_bytes > MAX_UPLOAD_BYTES:
        raise ValueError(f"File size must be between 1 byte and {MAX_UPLOAD_BYTES // (1024**3)} GB")

    upload_id = f"ul_{secrets.token_hex(8)}"
    video_id = f"local_{secrets.token_hex(8)}"
    u_root = _uploads_root()
    sess_dir = (u_root / upload_id).resolve()
    if not sess_dir.is_relative_to(u_root):
        raise ValueError("Invalid upload session path")
    sess_dir.mkdir(parents=True, exist_ok=True)
    part_path = (sess_dir / f"upload{ext}.part").resolve()
    if not part_path.is_relative_to(sess_dir):
        raise ValueError("Invalid upload part path")

    sess = UploadSession(
        upload_id=upload_id,
        video_id=video_id,
        original_filename=clean_name,
        extension=ext,
        expected_size=file_size_bytes,
        session_dir=sess_dir,
        part_path=part_path,
    )
    with _REGISTRY_LOCK:
        _UPLOAD_STORE[upload_id] = sess
    return sess


def get_upload_session(upload_id: str) -> Optional[UploadSession]:
    clean_id = validate_safe_id(upload_id, "upload_id")
    with _REGISTRY_LOCK:
        return _UPLOAD_STORE.get(clean_id)


def cancel_upload_session(upload_id: str) -> bool:
    """Cancel an upload session and delete partial temporary chunk files."""
    clean_id = validate_safe_id(upload_id, "upload_id")
    with _REGISTRY_LOCK:
        sess = _UPLOAD_STORE.pop(clean_id, None)
    if sess is None:
        return False
    u_root = _uploads_root()
    try:
        rd = sess.session_dir.resolve()
        if rd.is_dir() and rd.is_relative_to(u_root) and rd != u_root:
            shutil.rmtree(rd, ignore_errors=True)
    except OSError:
        pass
    return True


def finalize_upload_session(upload_id: str) -> SelectionEntry:
    """
    Atomically move completed upload into confined `cache/<video_id>/source<ext>`,
    probe with FFprobe, create thumbnail, clean temp dir, and register selection token.
    """
    clean_id = validate_safe_id(upload_id, "upload_id")
    with _REGISTRY_LOCK:
        sess = _UPLOAD_STORE.get(clean_id)
    if sess is None:
        raise KeyError(f"Upload session '{clean_id}' not found")
    if not sess.part_path.is_file() or sess.part_path.stat().st_size == 0:
        raise ValueError("Upload contains no data")
    if sess.expected_size and sess.part_path.stat().st_size != sess.expected_size:
        raise ValueError(
            f"Incomplete upload: received {sess.part_path.stat().st_size} bytes, expected {sess.expected_size}"
        )

    cfg = get_settings()
    cache_root = Path(cfg.cache_dir).resolve()
    proj_dir = (cache_root / sess.video_id).resolve()
    if not proj_dir.is_relative_to(cache_root):
        raise ValueError("Resolved project cache path escapes cache_dir")
    proj_dir.mkdir(parents=True, exist_ok=True)

    final_video = (proj_dir / f"source{sess.extension}").resolve()
    if not final_video.is_relative_to(proj_dir):
        raise ValueError("Resolved destination video escapes project directory")

    os.replace(str(sess.part_path), str(final_video))

    try:
        meta = probe_local_video(str(final_video))
        thumb_path = proj_dir / "cover_source.jpg"
        generate_local_thumbnail_sync(str(final_video), str(thumb_path), meta.duration_sec)
    except Exception:
        # Bad/corrupt upload: remove invalid assembled video and clean session
        try:
            shutil.rmtree(proj_dir, ignore_errors=True)
        except OSError:
            pass
        cancel_upload_session(clean_id)
        raise

    cancel_upload_session(clean_id)
    return register_selection(
        canonical_path=str(final_video),
        storage_mode="uploaded",
        media_metadata=meta,
        video_id=sess.video_id,
        filename=sess.original_filename,
        thumbnail_path=str(thumb_path) if thumb_path.is_file() else "",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# FFPROBE METADATA INSPECTION & THUMBNAIL GENERATION
# ═══════════════════════════════════════════════════════════════════════════════

def _parse_fps_ratio(raw: str) -> float:
    text = (raw or "").strip()
    if not text or text in ("0/0", "0"):
        return 0.0
    if "/" in text:
        parts = text.split("/", 1)
        try:
            num = float(parts[0])
            den = float(parts[1])
            return (num / den) if den > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def _extract_rotation(video_stream: dict) -> int:
    tags = video_stream.get("tags") or {}
    if "rotate" in tags:
        try:
            return int(float(tags["rotate"])) % 360
        except (TypeError, ValueError):
            pass
    for sd in video_stream.get("side_data_list") or []:
        if isinstance(sd, dict) and "rotation" in sd:
            try:
                return int(float(sd["rotation"])) % 360
            except (TypeError, ValueError):
                pass
    return 0


def probe_local_video(path: str) -> LocalMediaMetadata:
    """
    Validate and inspect a local video file via FFprobe.
    Raises ValueError if file is missing, unreadable, unsupported, or lacks a valid video stream.
    """
    raw_path = (path or "").strip()
    if not raw_path:
        raise ValueError("Video file path is empty")
    file_path = Path(raw_path).resolve()
    if not file_path.exists() or not file_path.is_file():
        raise ValueError(f"Video file not found: {file_path.name}")
    if not os.access(str(file_path), os.R_OK):
        raise ValueError(f"Video file is not readable: {file_path.name}")
    if file_path.suffix.lower() not in SUPPORTED_LOCAL_EXT_SET:
        raise ValueError(
            f"Unsupported video format '{file_path.suffix}'. Supported: {', '.join(SUPPORTED_LOCAL_EXTENSIONS)}"
        )

    size_bytes = file_path.stat().st_size
    if size_bytes <= 0:
        raise ValueError("Video file is empty (0 bytes)")

    settings = get_settings()
    ffprobe_bin = settings.resolved_ffprobe_path
    cmd = [
        ffprobe_bin,
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(file_path),
    ]
    res = run_subprocess_safe(cmd, timeout=30)
    if res.returncode != 0:
        raise ValueError(f"FFprobe could not inspect '{file_path.name}'. Ensure the file is a valid video.")

    try:
        payload = json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"FFprobe returned unreadable metadata for '{file_path.name}'") from exc

    streams = payload.get("streams") or []
    fmt = payload.get("format") or {}

    video_stream: Optional[dict] = None
    audio_tracks: list[LocalAudioTrack] = []
    audio_idx = 0

    for st in streams:
        ctype = (st.get("codec_type") or "").lower()
        if ctype == "video" and video_stream is None:
            disp = st.get("disposition") or {}
            if disp.get("attached_pic") == 1:
                continue
            video_stream = st
        elif ctype == "audio":
            tags = st.get("tags") or {}
            audio_tracks.append(
                LocalAudioTrack(
                    index=audio_idx,
                    stream_index=int(st.get("index", audio_idx)),
                    codec=str(st.get("codec_name") or "unknown"),
                    channels=int(st.get("channels") or 0),
                    language=str(tags.get("language") or ""),
                    title=str(tags.get("title") or tags.get("handler_name") or ""),
                )
            )
            audio_idx += 1

    if video_stream is None:
        raise ValueError(f"No valid video stream found inside '{file_path.name}'")

    coded_w = int(video_stream.get("width") or 0)
    coded_h = int(video_stream.get("height") or 0)
    if coded_w <= 0 or coded_h <= 0:
        raise ValueError(f"Invalid video dimensions ({coded_w}x{coded_h}) inside '{file_path.name}'")

    rotation = _extract_rotation(video_stream)
    if rotation in (90, 270):
        width, height = coded_h, coded_w
    else:
        width, height = coded_w, coded_h

    pix_fmt = str(video_stream.get("pix_fmt") or "yuv420p").lower()
    color_transfer = str(video_stream.get("color_transfer") or "").lower()
    color_primaries = str(video_stream.get("color_primaries") or "").lower()
    color_space = str(video_stream.get("color_space") or "").lower()
    sar = str(video_stream.get("sample_aspect_ratio") or "1:1")
    is_hdr = (
        "10le" in pix_fmt
        or "12le" in pix_fmt
        or "p010" in pix_fmt
        or "bt2020" in color_primaries
        or "bt2020" in color_space
        or color_transfer in ("smpte2084", "arib-std-b67")
    )

    raw_r_fps = str(video_stream.get("r_frame_rate") or "30/1")
    raw_avg_fps = str(video_stream.get("avg_frame_rate") or raw_r_fps)
    r_fps = _parse_fps_ratio(raw_r_fps)
    avg_fps = _parse_fps_ratio(raw_avg_fps)
    effective_fps = avg_fps if (math.isfinite(avg_fps) and avg_fps > 0) else (r_fps if (math.isfinite(r_fps) and r_fps > 0) else 30.0)
    is_vfr = False
    if r_fps > 0 and avg_fps > 0 and math.isfinite(r_fps) and math.isfinite(avg_fps):
        diff_ratio = abs(r_fps - avg_fps) / max(r_fps, avg_fps)
        is_vfr = diff_ratio > 0.03

    duration_sec = 0.0
    for cand_dur in (video_stream.get("duration"), fmt.get("duration")):
        if cand_dur is not None:
            try:
                val = float(cand_dur)
                if math.isfinite(val) and val > 0:
                    duration_sec = val
                    break
            except (TypeError, ValueError):
                pass
    if duration_sec <= 0 or not math.isfinite(duration_sec):
        raise ValueError(f"Could not determine positive duration for '{file_path.name}'")

    return LocalMediaMetadata(
        duration_sec=round(duration_sec, 3),
        width=width,
        height=height,
        fps=round(effective_fps, 3),
        r_frame_rate=raw_r_fps,
        avg_frame_rate=raw_avg_fps,
        video_codec=str(video_stream.get("codec_name") or "unknown"),
        file_size_bytes=size_bytes,
        rotation=rotation,
        is_vfr=is_vfr,
        pix_fmt=pix_fmt,
        color_transfer=color_transfer,
        color_primaries=color_primaries,
        color_space=color_space,
        is_hdr=is_hdr,
        sample_aspect_ratio=sar,
        coded_width=coded_w,
        coded_height=coded_h,
        audio_tracks=audio_tracks,
    )


def generate_local_thumbnail_sync(source_path: str, out_jpg_path: str, duration_sec: float = 0.0) -> bool:
    """Extract a crisp 640px-wide JPEG preview thumbnail inside workspace cache."""
    settings = get_settings()
    out_file = Path(out_jpg_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    seek_ts = min(max(0.0, duration_sec * 0.10), 5.0) if duration_sec > 1.0 else 0.0

    cmd = [
        settings.ffmpeg_path, "-y", "-loglevel", "error",
        "-ss", f"{seek_ts:.2f}",
        "-i", str(Path(source_path).resolve()),
        "-frames:v", "1",
        "-vf", "scale='min(640,iw)':-2",
        "-q:v", "3",
        str(out_file),
    ]
    res = run_subprocess_safe(cmd, timeout=30)
    if res.returncode == 0 and out_file.is_file() and out_file.stat().st_size > 0:
        return True

    # Retry at frame 0 for ultra-short videos where seek landed past last keyframe
    cmd_zero = [
        settings.ffmpeg_path, "-y", "-loglevel", "error",
        "-i", str(Path(source_path).resolve()),
        "-frames:v", "1",
        "-vf", "scale='min(640,iw)':-2",
        "-q:v", "3",
        str(out_file),
    ]
    res2 = run_subprocess_safe(cmd_zero, timeout=30)
    return res2.returncode == 0 and out_file.is_file() and out_file.stat().st_size > 0


# ═══════════════════════════════════════════════════════════════════════════════
# AUDIO TRACK EXTRACTION (MULTI-TRACK OBS + SILENT FALLBACK)
# ═══════════════════════════════════════════════════════════════════════════════

def build_audio_map_args(audio_tracks: list[LocalAudioTrack], audio_track_mode: str = "auto_mix") -> list[str]:
    """
    Build FFmpeg audio mapping / downmix arguments for local sources:
      - If specific track index selected and valid -> `-map 0:a:<idx>`
      - If `auto_mix` and multiple tracks exist -> `amix=inputs=N:duration=longest:normalize=0`
      - Otherwise -> `-map 0:a:0`
    """
    mode = (audio_track_mode or "auto_mix").strip().lower()
    if mode.isdigit():
        idx = int(mode)
        if 0 <= idx < len(audio_tracks):
            return ["-map", f"0:a:{idx}"]
        logger.warning("Requested audio track index %d out of range (%d tracks) — falling back to auto_mix", idx, len(audio_tracks))

    if len(audio_tracks) > 1:
        norm_chains = ";".join(
            f"[0:a:{i}]aformat=sample_rates=48000:channel_layouts=stereo[na{i}]"
            for i in range(len(audio_tracks))
        )
        inputs_tag = "".join(f"[na{i}]" for i in range(len(audio_tracks)))
        return [
            "-filter_complex",
            f"{norm_chains};{inputs_tag}amix=inputs={len(audio_tracks)}:duration=longest:normalize=1,alimiter=limit=0.95[a_mixed]",
            "-map", "[a_mixed]",
        ]
    return ["-map", "0:a:0"]


def extract_local_audio_sync(
    source_path: str,
    out_m4a_path: str,
    *,
    duration_sec: float,
    audio_tracks: list[LocalAudioTrack],
    audio_track_mode: str = "auto_mix",
) -> tuple[str, bool]:
    """
    Extract lightweight 48kHz stereo AAC analysis audio from a local video without copying video.
    If the video has NO audio tracks, generates a clean silent track so downstream stages never crash.

    Returns ``(audio_path, has_real_audio)``.
    """
    settings = get_settings()
    out_file = Path(out_m4a_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    src = str(Path(source_path).resolve())

    if not audio_tracks:
        logger.info("Local video has 0 audio tracks — synthesizing silent 48kHz AAC track")
        cmd_silent = [
            settings.ffmpeg_path, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
            "-t", f"{max(0.5, duration_sec):.3f}",
            "-c:a", "aac", "-b:a", "96k",
            str(out_file),
        ]
        res_s = run_subprocess_safe(cmd_silent, timeout=90)
        if res_s.returncode != 0 or not out_file.is_file():
            raise RuntimeError(f"Could not generate silent fallback audio: {res_s.stderr}")
        return str(out_file), False

    map_args = build_audio_map_args(audio_tracks, audio_track_mode)
    cmd = [
        settings.ffmpeg_path, "-y", "-loglevel", "error",
        "-i", src,
        "-vn",
        *map_args,
        "-ac", "2", "-ar", "48000",
        "-c:a", "aac", "-b:a", "128k",
        str(out_file),
    ]
    res = run_subprocess_safe(cmd, timeout=300)
    if res.returncode != 0 or not out_file.is_file() or out_file.stat().st_size == 0:
        raise RuntimeError(f"Local audio extraction failed for {Path(src).name}: {res.stderr}")
    return str(out_file), True


def build_local_heatmap_from_signals(
    audio_spikes: list[AudioSpike],
    visual_spikes: list[VisualSpike],
    duration_sec: float,
    bins: int = 40,
) -> list[HeatmapPoint]:
    """
    Construct a normalized local excitement curve (0..1) replacing YouTube Most Replayed
    heatmap so the Timeline Trimmer and Pass 2 Viral Brain receive dense signal peaks.
    """
    if duration_sec <= 0:
        return []
    n_bins = max(8, min(100, bins))
    bin_w = duration_sec / n_bins
    scores = [0.0] * n_bins

    for sp in audio_spikes:
        idx = min(n_bins - 1, max(0, int(sp.timestamp_sec / bin_w)))
        weight = max(0.15, min(1.0, (60.0 + sp.db_level) / 60.0))
        scores[idx] = max(scores[idx], weight)
        if idx > 0:
            scores[idx - 1] = max(scores[idx - 1], weight * 0.45)
        if idx + 1 < n_bins:
            scores[idx + 1] = max(scores[idx + 1], weight * 0.45)

    for vp in visual_spikes:
        idx = min(n_bins - 1, max(0, int(vp.timestamp_sec / bin_w)))
        weight = max(0.15, min(1.0, vp.velocity_score / 40.0))
        scores[idx] = max(scores[idx], weight)

    peak = max(scores)
    if peak <= 0:
        return []

    return [
        HeatmapPoint(
            start_sec=round(i * bin_w, 2),
            end_sec=round((i + 1) * bin_w, 2),
            intensity=round(min(1.0, scores[i] / peak), 3),
        )
        for i in range(n_bins)
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# LOOPBACK-ONLY NATIVE FILE PICKERS (WINDOWS EXPLORER + macOS FINDER)
# ═══════════════════════════════════════════════════════════════════════════════


def _build_macos_finder_command() -> list[str]:
    """Build non-blocking `osascript` command opening native macOS Finder file dialog."""
    ext_list = ", ".join(f'"{ext.lstrip(".")}"' for ext in SUPPORTED_LOCAL_EXTENSIONS)
    script = (
        'tell application "System Events"\n'
        "  activate\n"
        f'  set chosenFile to choose file with prompt "Select a video for ViceClip Studio" of type {{{ext_list}}}\n'
        "  return POSIX path of chosenFile\n"
        "end tell"
    )
    osascript_bin = shutil.which("osascript") or "/usr/bin/osascript"
    return [osascript_bin, "-e", script]


def _open_macos_file_dialog_sync() -> Optional[str]:
    """
    Open native macOS Finder file chooser via `osascript`.
    Returns selected UTF-8 POSIX path or None if user cancelled (AppleScript error -128).
    """
    if sys.platform != "darwin":
        raise RuntimeError("Native Finder picker is only available on macOS desktop")
    cmd = _build_macos_finder_command()
    res = run_subprocess_safe(cmd, timeout=300)
    if res.returncode != 0:
        err_text = (res.stderr or "").strip()
        if "-128" in err_text or "user canceled" in err_text.lower() or "user cancelled" in err_text.lower():
            return None
        raise RuntimeError(f"Finder picker dialog failed: {err_text}")
    chosen = (res.stdout or "").strip()
    return chosen or None


def _open_windows_file_dialog_sync() -> Optional[str]:
    """
    Open a topmost native Windows OpenFileDialog via PowerShell STA WinForms.
    Returns selected file path or None if user cancelled.
    """
    if sys.platform != "win32":
        raise RuntimeError("Native File Explorer picker is only available on Windows desktop")

    ps_script = (
        "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
        "Add-Type -AssemblyName System.Windows.Forms; "
        "[System.Windows.Forms.Application]::EnableVisualStyles(); "
        "$owner = $null; $dlg = $null; "
        "try { "
        "$owner = New-Object System.Windows.Forms.Form; "
        "$owner.TopMost = $true; $owner.StartPosition = 'CenterScreen'; "
        "$owner.Width = 0; $owner.Height = 0; $owner.ShowInTaskbar = $false; "
        "$owner.Opacity = 0; $owner.Show(); $owner.BringToFront(); $owner.Activate(); "
        "$dlg = New-Object System.Windows.Forms.OpenFileDialog; "
        "$dlg.Title = 'Select a Local Video for ViceClip Studio'; "
        "$dlg.Filter = 'Video Files (*.mp4;*.mkv;*.mov;*.webm;*.avi;*.flv;*.ts;*.m4v)|"
        "*.mp4;*.mkv;*.mov;*.webm;*.avi;*.flv;*.ts;*.m4v|All Files (*.*)|*.*'; "
        "$dlg.CheckFileExists = $true; $dlg.Multiselect = $false; "
        "if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { "
        "[Console]::Out.Write($dlg.FileName) } "
        "} finally { "
        "if ($dlg -ne $null) { $dlg.Dispose() }; "
        "if ($owner -ne $null) { $owner.Close(); $owner.Dispose() } }"
    )
    powershell_bin = shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"
    res = run_subprocess_safe(
        [powershell_bin, "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", ps_script],
        timeout=300,
    )
    if res.returncode != 0:
        raise RuntimeError(f"File picker dialog failed: {res.stderr.strip()}")
    chosen = (res.stdout or "").strip()
    return chosen or None


async def pick_local_video_native() -> Optional[SelectionEntry]:
    """Open native Windows File Explorer or macOS Finder dialog and register validated selection token."""
    loop = asyncio.get_running_loop()
    if sys.platform == "darwin":
        selected_path = await loop.run_in_executor(None, _open_macos_file_dialog_sync)
    elif sys.platform == "win32":
        selected_path = await loop.run_in_executor(None, _open_windows_file_dialog_sync)
    else:
        raise RuntimeError("Native file picker is only available on Windows or macOS desktop")
    if not selected_path:
        return None

    meta = await loop.run_in_executor(None, probe_local_video, selected_path)

    token_hint = secrets.token_hex(8)
    s_root = _staging_root()
    stage_dir = (s_root / token_hint).resolve()
    if not stage_dir.is_relative_to(s_root):
        raise ValueError("Invalid staging directory path")
    stage_dir.mkdir(parents=True, exist_ok=True)
    thumb_path = stage_dir / "cover_source.jpg"
    await loop.run_in_executor(None, generate_local_thumbnail_sync, selected_path, str(thumb_path), meta.duration_sec)

    entry = register_selection(
        canonical_path=selected_path,
        storage_mode="reference",
        media_metadata=meta,
        thumbnail_path=str(thumb_path) if thumb_path.is_file() else "",
        staging_dir=str(stage_dir),
    )
    return entry


def guess_video_mime_type(path: str) -> str:
    ext = Path(path).suffix.lower()
    mapping = {
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".mov": "video/quicktime",
        ".mkv": "video/x-matroska",
        ".webm": "video/webm",
        ".avi": "video/x-msvideo",
        ".flv": "video/x-flv",
        ".ts": "video/mp2t",
    }
    return mapping.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
