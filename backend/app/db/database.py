"""
VICECLIP STUDIO — SQLite Database Manager
===========================================
Async SQLite via ``aiosqlite`` for:
  • Smart Cache (video metadata, transcripts, heatmaps, signals)
  • Clip Candidates (Viral Brain output with virality scores)
  • Retention Vault (post-upload AVD / view metrics for self-learning)
  • Job Queue (batch watchlist processing)

All tables are created on first connection (idempotent).
WAL journal mode is enabled for concurrent reads during renders.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Optional

import aiosqlite

from app.config import get_settings

logger = logging.getLogger("viceclip.db")

_db_connection: Optional[aiosqlite.Connection] = None
_db_lock: Optional[asyncio.Lock] = None
_db_lock_loop: Optional[asyncio.AbstractEventLoop] = None


def _ensure_db_lock() -> asyncio.Lock:
    global _db_lock, _db_lock_loop
    loop = asyncio.get_running_loop()
    if _db_lock is None or _db_lock_loop is not loop:
        _db_lock = asyncio.Lock()
        _db_lock_loop = loop
    return _db_lock


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMA DDL
# ═══════════════════════════════════════════════════════════════════════════════

_SCHEMA_SQL = """
-- ─── Smart Cache ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS video_cache (
    video_id          TEXT PRIMARY KEY,
    url               TEXT    NOT NULL,
    title             TEXT    NOT NULL DEFAULT '',
    channel           TEXT    NOT NULL DEFAULT '',
    duration_sec      REAL    NOT NULL DEFAULT 0,
    thumbnail_url     TEXT    NOT NULL DEFAULT '',
    transcript_json   TEXT    NOT NULL DEFAULT '[]',
    heatmap_json      TEXT    NOT NULL DEFAULT '[]',
    comments_json     TEXT    NOT NULL DEFAULT '[]',
    audio_spikes_json TEXT    NOT NULL DEFAULT '[]',
    visual_spikes_json TEXT   NOT NULL DEFAULT '[]',
    download_path     TEXT    NOT NULL DEFAULT '',
    audio_path        TEXT    NOT NULL DEFAULT '',
    source_type       TEXT    NOT NULL DEFAULT 'youtube',
    local_file_path   TEXT,
    local_storage_mode TEXT,
    file_size_bytes   INTEGER,
    media_metadata_json TEXT,
    audio_track_mode  TEXT    DEFAULT 'auto_mix',
    content_preset    TEXT    DEFAULT 'auto',
    user_context_hint TEXT,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- ─── Clip Candidates ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS clip_candidates (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id                TEXT    NOT NULL,
    clip_id                 TEXT    NOT NULL,
    rank                    INTEGER NOT NULL DEFAULT 0,
    title_hook              TEXT    NOT NULL DEFAULT '',
    start_sec               REAL    NOT NULL,
    end_sec                 REAL    NOT NULL,
    virality_score          REAL    NOT NULL DEFAULT 0,
    score_visual_hook       REAL    NOT NULL DEFAULT 0,
    score_replay_loop       REAL    NOT NULL DEFAULT 0,
    score_debate_bait       REAL    NOT NULL DEFAULT 0,
    score_payoff_speed      REAL    NOT NULL DEFAULT 0,
    banner_text_a           TEXT    NOT NULL DEFAULT '',
    banner_text_b           TEXT    NOT NULL DEFAULT '',
    needs_easter_egg_zoom   INTEGER NOT NULL DEFAULT 0,
    easter_egg_description  TEXT    NOT NULL DEFAULT '',
    upload_kit_json         TEXT    NOT NULL DEFAULT '{}',
    gemini_raw_json         TEXT    NOT NULL DEFAULT '{}',
    status                  TEXT    NOT NULL DEFAULT 'pending',
    output_path_a           TEXT    NOT NULL DEFAULT '',
    output_path_b           TEXT    NOT NULL DEFAULT '',
    cover_path              TEXT    NOT NULL DEFAULT '',
    created_at              TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (video_id) REFERENCES video_cache(video_id) ON DELETE CASCADE
);

-- ─── Retention Vault ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS retention_vault (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    clip_id         TEXT    NOT NULL,
    video_id        TEXT    NOT NULL,
    title_hook      TEXT    NOT NULL DEFAULT '',
    views_48h       INTEGER NOT NULL DEFAULT 0,
    avd_pct         REAL    NOT NULL DEFAULT 0,
    viewed_pct      REAL    NOT NULL DEFAULT 0,
    swiped_pct      REAL    NOT NULL DEFAULT 0,
    hook_formula    TEXT    NOT NULL DEFAULT '',
    clip_pattern    TEXT    NOT NULL DEFAULT '',
    banner_text     TEXT    NOT NULL DEFAULT '',
    notes           TEXT    NOT NULL DEFAULT '',
    logged_at       TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (video_id) REFERENCES video_cache(video_id) ON DELETE CASCADE
);

-- ─── Job Queue ──────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS job_queue (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    video_url       TEXT    NOT NULL,
    video_id        TEXT    NOT NULL DEFAULT '',
    status          TEXT    NOT NULL DEFAULT 'queued',
    priority        INTEGER NOT NULL DEFAULT 0,
    settings_json   TEXT    NOT NULL DEFAULT '{}',
    progress_pct    REAL    NOT NULL DEFAULT 0,
    current_stage   TEXT    NOT NULL DEFAULT '',
    error_message   TEXT    NOT NULL DEFAULT '',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    started_at      TEXT,
    completed_at    TEXT
);

-- ─── Indexes ────────────────────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_clip_video     ON clip_candidates(video_id);
CREATE INDEX IF NOT EXISTS idx_clip_video_rk  ON clip_candidates(video_id, rank);
CREATE INDEX IF NOT EXISTS idx_clip_id        ON clip_candidates(clip_id);
CREATE INDEX IF NOT EXISTS idx_clip_status    ON clip_candidates(status);
CREATE INDEX IF NOT EXISTS idx_cache_updated  ON video_cache(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_retention_avd  ON retention_vault(avd_pct DESC);
CREATE INDEX IF NOT EXISTS idx_retention_log  ON retention_vault(logged_at DESC);
CREATE INDEX IF NOT EXISTS idx_retention_vid  ON retention_vault(video_id);
CREATE INDEX IF NOT EXISTS idx_job_status     ON job_queue(status, priority DESC, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_job_created    ON job_queue(created_at DESC);
"""


# ═══════════════════════════════════════════════════════════════════════════════
# CONNECTION MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════


_VIDEO_CACHE_MIGRATIONS: list[tuple[str, str]] = [
    ("source_type", "ALTER TABLE video_cache ADD COLUMN source_type TEXT NOT NULL DEFAULT 'youtube'"),
    ("local_file_path", "ALTER TABLE video_cache ADD COLUMN local_file_path TEXT"),
    ("local_storage_mode", "ALTER TABLE video_cache ADD COLUMN local_storage_mode TEXT"),
    ("file_size_bytes", "ALTER TABLE video_cache ADD COLUMN file_size_bytes INTEGER"),
    ("media_metadata_json", "ALTER TABLE video_cache ADD COLUMN media_metadata_json TEXT"),
    ("audio_track_mode", "ALTER TABLE video_cache ADD COLUMN audio_track_mode TEXT DEFAULT 'auto_mix'"),
    ("content_preset", "ALTER TABLE video_cache ADD COLUMN content_preset TEXT DEFAULT 'auto'"),
    ("user_context_hint", "ALTER TABLE video_cache ADD COLUMN user_context_hint TEXT"),
]


async def _migrate_schema(conn: aiosqlite.Connection) -> None:
    """Apply idempotent ALTER TABLE & index migrations for existing local SQLite databases."""
    cursor = await conn.execute("PRAGMA table_info(video_cache)")
    existing_cols = {row[1] for row in await cursor.fetchall()}
    for col_name, alter_sql in _VIDEO_CACHE_MIGRATIONS:
        if col_name not in existing_cols:
            logger.info("Migrating SQLite video_cache: adding column %s", col_name)
            await conn.execute(alter_sql)

    # Ensure composite uniqueness on clip_candidates(video_id, clip_id) safely
    cur_tbl = await conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='clip_candidates'"
    )
    if await cur_tbl.fetchone():
        await conn.execute(
            "DELETE FROM clip_candidates WHERE id NOT IN ("
            "SELECT MAX(id) FROM clip_candidates GROUP BY video_id, clip_id)"
        )
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_clip_video_clip "
            "ON clip_candidates(video_id, clip_id)"
        )
    await conn.commit()


async def get_db() -> aiosqlite.Connection:
    """Return (or create) the singleton async database connection under a loop-aware lock."""
    global _db_connection

    lock = _ensure_db_lock()
    async with lock:
        if _db_connection is not None:
            try:
                await _db_connection.execute("SELECT 1")
                return _db_connection
            except Exception:
                old = _db_connection
                _db_connection = None
                try:
                    await old.close()
                except Exception as close_exc:
                    logger.debug("Stale SQLite handle close warning: %s", close_exc)

        settings = get_settings()
        db_path = settings.db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)

        logger.info("Opening SQLite database: %s", db_path)
        conn = await aiosqlite.connect(str(db_path))
        conn.row_factory = aiosqlite.Row

        # Set busy_timeout FIRST so concurrent startup WAL transitions wait cleanly
        await conn.execute("PRAGMA busy_timeout=5000")
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA synchronous=NORMAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.executescript(_SCHEMA_SQL)
        await _migrate_schema(conn)
        await conn.commit()

        _db_connection = conn
        logger.info("Database ready — all tables created")
        return _db_connection


async def close_db() -> None:
    """Cleanly close the database connection and always reset handle."""
    global _db_connection
    conn = _db_connection
    _db_connection = None
    if conn is not None:
        try:
            await conn.close()
            logger.info("Database connection closed")
        except Exception as exc:
            logger.debug("Database close warning: %s", exc)


# ═══════════════════════════════════════════════════════════════════════════════
# SMART CACHE CRUD
# ═══════════════════════════════════════════════════════════════════════════════


async def cache_get_video(video_id: str) -> Optional[dict]:
    """Retrieve a cached video analysis by normalised video ID."""
    db = await get_db()
    cursor = await db.execute("SELECT * FROM video_cache WHERE video_id = ?", (video_id,))
    row = await cursor.fetchone()
    return dict(row) if row else None


async def cache_upsert_video(video_id: str, data: dict) -> None:
    """Insert or update a video cache entry (upsert on video_id conflict)."""
    db = await get_db()

    columns = [
        "video_id", "url", "title", "channel", "duration_sec", "thumbnail_url",
        "transcript_json", "heatmap_json", "comments_json",
        "audio_spikes_json", "visual_spikes_json",
        "download_path", "audio_path",
        "source_type", "local_file_path", "local_storage_mode",
        "file_size_bytes", "media_metadata_json", "audio_track_mode",
        "content_preset", "user_context_hint",
    ]
    values: list[object] = []
    for col in columns:
        if col == "video_id":
            values.append(video_id)
        elif col == "source_type":
            values.append(data.get("source_type") or "youtube")
        elif col == "audio_track_mode":
            values.append(data.get("audio_track_mode") or "auto_mix")
        elif col == "content_preset":
            values.append(data.get("content_preset") or "auto")
        elif col == "media_metadata_json":
            raw_meta = data.get("media_metadata_json")
            if isinstance(raw_meta, (dict, list)):
                values.append(json.dumps(raw_meta))
            else:
                values.append(raw_meta)
        elif col in ("local_file_path", "local_storage_mode", "file_size_bytes", "user_context_hint"):
            values.append(data.get(col))
        elif col == "duration_sec":
            values.append(float(data.get(col) or 0.0))
        elif col.endswith("_json"):
            raw = data.get(col, data.get(col.replace("_json", ""), []))
            values.append(json.dumps(raw) if not isinstance(raw, str) else raw)
        else:
            values.append(data.get(col, ""))

    sql = (
        "INSERT INTO video_cache ("
        "video_id, url, title, channel, duration_sec, thumbnail_url, "
        "transcript_json, heatmap_json, comments_json, "
        "audio_spikes_json, visual_spikes_json, "
        "download_path, audio_path, "
        "source_type, local_file_path, local_storage_mode, "
        "file_size_bytes, media_metadata_json, audio_track_mode, "
        "content_preset, user_context_hint"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(video_id) DO UPDATE SET "
        "url = excluded.url, title = excluded.title, channel = excluded.channel, "
        "duration_sec = excluded.duration_sec, thumbnail_url = excluded.thumbnail_url, "
        "transcript_json = excluded.transcript_json, heatmap_json = excluded.heatmap_json, "
        "comments_json = excluded.comments_json, audio_spikes_json = excluded.audio_spikes_json, "
        "visual_spikes_json = excluded.visual_spikes_json, "
        "download_path = excluded.download_path, audio_path = excluded.audio_path, "
        "source_type = excluded.source_type, local_file_path = excluded.local_file_path, "
        "local_storage_mode = excluded.local_storage_mode, "
        "file_size_bytes = excluded.file_size_bytes, "
        "media_metadata_json = excluded.media_metadata_json, "
        "audio_track_mode = excluded.audio_track_mode, "
        "content_preset = excluded.content_preset, "
        "user_context_hint = excluded.user_context_hint, "
        "updated_at = datetime('now')"
    )
    await db.execute(sql, values)
    await db.commit()


async def cache_list_videos(limit: int = 50) -> list[dict]:
    """Return cached videos ordered by most-recently updated."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT video_id, url, title, channel, duration_sec, thumbnail_url, "
        "source_type, local_storage_mode, file_size_bytes, content_preset, "
        "created_at, updated_at FROM video_cache ORDER BY updated_at DESC LIMIT ?",
        (limit,),
    )
    return [dict(r) for r in await cursor.fetchall()]


async def cache_delete_video(video_id: str) -> bool:
    """
    Delete a cached video and cascade-delete its clips.
    Safety invariant: NEVER deletes a user's original source file when
    ``local_storage_mode == 'reference'``. Fails safe on OSError when
    verifying reference path.
    """
    import shutil

    db = await get_db()
    cursor = await db.execute(
        "SELECT source_type, local_file_path, local_storage_mode FROM video_cache WHERE video_id = ?",
        (video_id,),
    )
    row = await cursor.fetchone()
    if row is None:
        return False

    is_reference = row["local_storage_mode"] == "reference"
    ref_original: Optional[Path] = None
    ref_verify_failed = False
    if is_reference and row["local_file_path"]:
        try:
            ref_original = Path(row["local_file_path"]).resolve()
        except OSError:
            ref_verify_failed = True

    cur_del = await db.execute("DELETE FROM video_cache WHERE video_id = ?", (video_id,))
    await db.commit()
    deleted = int(cur_del.rowcount or 0) > 0

    # Remove ONLY confined per-project workspace cache directory — never touch user original files
    if _SAFE_MEDIA_ID_RE.match(video_id):
        cache_root = Path(get_settings().cache_dir).resolve()
        proj_cache = (cache_root / video_id).resolve()
        if proj_cache.is_dir() and proj_cache.is_relative_to(cache_root) and proj_cache != cache_root:
            if ref_verify_failed:
                logger.warning("Skipping cache removal for %s because reference path could not be verified", video_id)
            elif ref_original is not None and (ref_original == proj_cache or ref_original.is_relative_to(proj_cache)):
                logger.warning("Skipping cache directory removal for %s because reference original resides inside it", video_id)
            else:
                shutil.rmtree(proj_cache, ignore_errors=False) if not is_reference else None
                if is_reference:
                    try:
                        shutil.rmtree(proj_cache)
                    except OSError as rm_exc:
                        logger.warning("Partial cache cleanup for %s (locked handle): %s", video_id, rm_exc)
    return deleted


# ═══════════════════════════════════════════════════════════════════════════════
# CLIP CANDIDATES CRUD
# ═══════════════════════════════════════════════════════════════════════════════


async def clips_save_candidates(video_id: str, candidates: list[dict]) -> None:
    """Atomically replace all clip candidates for a video with rollback safety."""
    db = await get_db()
    lock = _ensure_db_lock()
    async with lock:
        try:
            await db.execute("DELETE FROM clip_candidates WHERE video_id = ?", (video_id,))

            seen_ids: set[str] = set()
            for idx, c in enumerate(candidates):
                raw_cid = str(c.get("clip_id") or f"clip_{idx + 1}")
                if raw_cid in seen_ids:
                    raw_cid = f"{raw_cid}_{idx + 1}"
                seen_ids.add(raw_cid)

                virality = c.get("virality") if isinstance(c.get("virality"), dict) else {}
                upload_kit = c.get("upload_kit") if isinstance(c.get("upload_kit"), dict) else {}

                s_vh = float(virality.get("three_second_visual_hook") or c.get("score_visual_hook") or 0.0)
                s_rl = float(virality.get("replay_loop_factor") or c.get("score_replay_loop") or 0.0)
                s_db = float(virality.get("debate_comment_bait_potential") or c.get("score_debate_bait") or 0.0)
                s_ps = float(virality.get("payoff_speed") or c.get("score_payoff_speed") or 0.0)
                v_score = (
                    (s_vh * 0.30 + s_rl * 0.25 + s_db * 0.25 + s_ps * 0.20)
                    if virality
                    else float(c.get("virality_score") or 0.0)
                )

                await db.execute(
                    """INSERT INTO clip_candidates (
                        video_id, clip_id, rank, title_hook, start_sec, end_sec,
                        virality_score,
                        score_visual_hook, score_replay_loop,
                        score_debate_bait, score_payoff_speed,
                        banner_text_a, banner_text_b,
                        needs_easter_egg_zoom, easter_egg_description,
                        upload_kit_json, gemini_raw_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        video_id,
                        raw_cid,
                        int(c.get("rank") or (idx + 1)),
                        str(c.get("title_hook") or ""),
                        float(c.get("start_sec") or 0.0),
                        float(c.get("end_sec") or 0.0),
                        v_score,
                        s_vh,
                        s_rl,
                        s_db,
                        s_ps,
                        str(c.get("top_banner_text_a", c.get("banner_text_a", "")) or ""),
                        str(c.get("top_banner_text_b", c.get("banner_text_b", "")) or ""),
                        1 if c.get("needs_easter_egg_zoom", False) else 0,
                        str(c.get("easter_egg_description") or ""),
                        json.dumps(upload_kit),
                        json.dumps(c) if isinstance(c, dict) else "{}",
                    ),
                )
            await db.commit()
        except BaseException:
            await db.rollback()
            raise


_SAFE_MEDIA_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SAFE_MEDIA_FILE_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(?:mp4|png|jpg)$", re.IGNORECASE)


def _resolve_existing_clip_file(video_id: str, raw_path: str) -> Optional[str]:
    """Return safe filename inside ``output/clips/<video_id>/`` if it exists on disk."""
    if not video_id or not raw_path or not _SAFE_MEDIA_ID_RE.match(video_id):
        return None
    name = Path(raw_path).name
    if not name or not _SAFE_MEDIA_FILE_RE.match(name):
        return None
    cfg = get_settings()
    clip_dir = (Path(cfg.output_dir).resolve() / "clips" / video_id).resolve()
    candidate = (clip_dir / name).resolve()
    if not candidate.is_relative_to(clip_dir) or not candidate.is_file():
        return None
    return name


def build_clip_media_urls(
    video_id: str,
    output_a: str = "",
    output_b: str = "",
    cover: str = "",
) -> dict[str, Optional[str]]:
    """Build HTTP stream and attachment-download URLs for rendered Short outputs."""
    file_a = _resolve_existing_clip_file(video_id, output_a)
    file_b = _resolve_existing_clip_file(video_id, output_b)
    file_cover = _resolve_existing_clip_file(video_id, cover)

    return {
        "variant_a_url": f"/output/clips/{video_id}/{file_a}" if file_a else None,
        "variant_b_url": f"/output/clips/{video_id}/{file_b}" if file_b else None,
        "variant_a_download_url": f"/api/render/download/{video_id}/{file_a}" if file_a else None,
        "variant_b_download_url": f"/api/render/download/{video_id}/{file_b}" if file_b else None,
        "cover_image_url": f"/output/clips/{video_id}/{file_cover}" if file_cover else None,
    }


def _hydrate_clip_row(row: aiosqlite.Row) -> dict:
    """Hydrate nested virality, banners, upload_kit, and media URLs from a SQLite clip row."""
    d = dict(row)
    kit_raw = d.get("upload_kit_json", "{}")
    if isinstance(kit_raw, str):
        try:
            kit_parsed = json.loads(kit_raw) if kit_raw.strip() else {}
        except json.JSONDecodeError:
            kit_parsed = {}
    elif isinstance(kit_raw, dict):
        kit_parsed = kit_raw
    else:
        kit_parsed = {}
    d["upload_kit"] = kit_parsed if isinstance(kit_parsed, dict) else {}

    d["virality"] = {
        "three_second_visual_hook": d.get("score_visual_hook", 0),
        "replay_loop_factor": d.get("score_replay_loop", 0),
        "debate_comment_bait_potential": d.get("score_debate_bait", 0),
        "payoff_speed": d.get("score_payoff_speed", 0),
    }

    if not d.get("top_banner_text_a"):
        d["top_banner_text_a"] = d.get("banner_text_a", "")
    if not d.get("top_banner_text_b"):
        d["top_banner_text_b"] = d.get("banner_text_b", "")
    d["needs_easter_egg_zoom"] = bool(d.get("needs_easter_egg_zoom", 0))
    d.update(
        build_clip_media_urls(
            str(d.get("video_id", "")),
            str(d.get("output_path_a", "") or ""),
            str(d.get("output_path_b", "") or ""),
            str(d.get("cover_path", "") or ""),
        )
    )
    return d


async def clips_get_by_video(video_id: str) -> list[dict]:
    """Get all clip candidates for a video, ordered by rank."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT * FROM clip_candidates WHERE video_id = ? ORDER BY rank ASC",
        (video_id,),
    )
    return [_hydrate_clip_row(r) for r in await cursor.fetchall()]


async def clips_update_status(
    clip_db_id: int,
    status: str,
    output_a: str = "",
    output_b: str = "",
    cover: str = "",
) -> None:
    """Update a clip's render status and output file paths."""
    db = await get_db()
    await db.execute(
        "UPDATE clip_candidates SET status=?, output_path_a=?, output_path_b=?, cover_path=? WHERE id=?",
        (status, output_a, output_b, cover, clip_db_id),
    )
    await db.commit()


# ═══════════════════════════════════════════════════════════════════════════════
# RETENTION VAULT CRUD
# ═══════════════════════════════════════════════════════════════════════════════


def _require_lastrowid(cursor: aiosqlite.Cursor, table_name: str) -> int:
    """Return cursor.lastrowid or raise if SQLite did not assign a row ID."""
    row_id = cursor.lastrowid
    if row_id is None:
        raise RuntimeError(f"SQLite INSERT into '{table_name}' did not produce lastrowid")
    return row_id


async def vault_log_performance(data: dict) -> int:
    """Log post-upload performance metrics. Returns the new row ID."""
    db = await get_db()
    cursor = await db.execute(
        """INSERT INTO retention_vault (
            clip_id, video_id, title_hook, views_48h, avd_pct,
            viewed_pct, swiped_pct, hook_formula, clip_pattern,
            banner_text, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            data.get("clip_id", ""),
            data.get("video_id", ""),
            data.get("title_hook", ""),
            data.get("views_48h", 0),
            data.get("avd_pct", 0),
            data.get("viewed_pct", 0),
            data.get("swiped_pct", 0),
            data.get("hook_formula", ""),
            data.get("clip_pattern", ""),
            data.get("banner_text", ""),
            data.get("notes", ""),
        ),
    )
    await db.commit()
    return _require_lastrowid(cursor, "retention_vault")


async def vault_get_top_winners(limit: int = 5) -> list[dict]:
    """
    Top performers by AVD% — injected into future Viral Brain prompts
    for self-learning hook formula refinement.
    """
    db = await get_db()
    cursor = await db.execute(
        "SELECT clip_id, title_hook, avd_pct, views_48h, hook_formula, "
        "clip_pattern, banner_text "
        "FROM retention_vault WHERE avd_pct > 0 ORDER BY avd_pct DESC LIMIT ?",
        (limit,),
    )
    return [dict(r) for r in await cursor.fetchall()]


async def vault_list_all(limit: int = 100) -> list[dict]:
    """List all retention vault entries, newest first."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT * FROM retention_vault ORDER BY logged_at DESC LIMIT ?",
        (limit,),
    )
    return [dict(r) for r in await cursor.fetchall()]


async def clip_get_upload_kit(clip_id: str, video_id: Optional[str] = None) -> Optional[dict]:
    """Fetch a clip's row scoped by video_id when provided (latest match otherwise)."""
    db = await get_db()
    if video_id:
        cur = await db.execute(
            "SELECT * FROM clip_candidates WHERE video_id = ? AND clip_id = ? LIMIT 1",
            (video_id, clip_id),
        )
    else:
        cur = await db.execute(
            "SELECT * FROM clip_candidates WHERE clip_id = ? ORDER BY id DESC LIMIT 1",
            (clip_id,),
        )
    row = await cur.fetchone()
    return dict(row) if row else None


async def clip_update_upload_kit(
    clip_id: str,
    upload_kit_json: str,
    video_id: Optional[str] = None,
) -> int:
    """Update upload_kit_json strictly scoped to video_id when supplied; returns rowcount."""
    db = await get_db()
    if video_id:
        cur = await db.execute(
            "UPDATE clip_candidates SET upload_kit_json = ? WHERE video_id = ? AND clip_id = ?",
            (upload_kit_json, video_id, clip_id),
        )
    else:
        cur = await db.execute(
            "UPDATE clip_candidates SET upload_kit_json = ? WHERE id = ("
            "SELECT id FROM clip_candidates WHERE clip_id = ? ORDER BY id DESC LIMIT 1)",
            (upload_kit_json, clip_id),
        )
    await db.commit()
    return int(cur.rowcount or 0)


async def vault_update_entry(entry_id: int, data: dict) -> int:
    """Atomic single-statement partial update using static parameterized SQL. Returns rowcount."""
    if not any(
        k in data
        for k in ("views_48h", "avd_pct", "viewed_pct", "swiped_pct", "hook_formula", "clip_pattern", "notes")
    ):
        return 0
    db = await get_db()
    cur = await db.execute(
        """
        UPDATE retention_vault SET
            views_48h    = COALESCE(?, views_48h),
            avd_pct      = COALESCE(?, avd_pct),
            viewed_pct   = COALESCE(?, viewed_pct),
            swiped_pct   = COALESCE(?, swiped_pct),
            hook_formula = COALESCE(?, hook_formula),
            clip_pattern = COALESCE(?, clip_pattern),
            notes        = COALESCE(?, notes)
        WHERE id = ?
        """,
        (
            data.get("views_48h"),
            data.get("avd_pct"),
            data.get("viewed_pct"),
            data.get("swiped_pct"),
            data.get("hook_formula"),
            data.get("clip_pattern"),
            data.get("notes"),
            entry_id,
        ),
    )
    await db.commit()
    return int(cur.rowcount or 0)


async def vault_delete_entry(entry_id: int) -> int:
    """Delete a retention vault row. Returns rowcount."""
    db = await get_db()
    cur = await db.execute("DELETE FROM retention_vault WHERE id = ?", (entry_id,))
    await db.commit()
    return int(cur.rowcount or 0)


# ═══════════════════════════════════════════════════════════════════════════════
# JOB QUEUE CRUD
# ═══════════════════════════════════════════════════════════════════════════════


async def job_enqueue(
    url: str,
    video_id: str = "",
    settings_json: str = "{}",
    priority: int = 0,
) -> int:
    """Add a video URL to the batch processing queue. Returns the job ID."""
    db = await get_db()
    cursor = await db.execute(
        "INSERT INTO job_queue (video_url, video_id, settings_json, priority) VALUES (?, ?, ?, ?)",
        (url, video_id, settings_json, priority),
    )
    await db.commit()
    return _require_lastrowid(cursor, "job_queue")


async def job_get_next_pending() -> Optional[dict]:
    """Dequeue the highest-priority oldest queued job."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT * FROM job_queue WHERE status = 'queued' "
        "ORDER BY priority DESC, created_at ASC LIMIT 1"
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def job_claim_next_pending() -> Optional[dict]:
    """Atomically claim the highest-priority oldest queued job."""
    db = await get_db()
    lock = _ensure_db_lock()
    async with lock:
        cur = await db.execute(
            "SELECT * FROM job_queue WHERE status = 'queued' "
            "ORDER BY priority DESC, created_at ASC LIMIT 1"
        )
        row = await cur.fetchone()
        if not row:
            return None
        job_id = row["id"]
        upd = await db.execute(
            "UPDATE job_queue SET status = 'processing', started_at = COALESCE(started_at, datetime('now')) "
            "WHERE id = ? AND status = 'queued'",
            (job_id,),
        )
        await db.commit()
        if not (upd.rowcount or 0):
            return None
        return dict(row)


async def job_update_status(
    job_id: int,
    status: str,
    stage: str = "",
    progress: float = 0,
    error: str = "",
) -> None:
    """Update a job's processing status and progress fields."""
    db = await get_db()

    if status == "processing":
        await db.execute(
            "UPDATE job_queue SET status=?, current_stage=?, progress_pct=?, "
            "error_message=?, started_at = COALESCE(started_at, datetime('now')) WHERE id=?",
            (status, stage, progress, error, job_id),
        )
    elif status in ("completed", "failed", "cancelled"):
        await db.execute(
            "UPDATE job_queue SET status=?, current_stage=?, progress_pct=?, "
            "error_message=?, completed_at = datetime('now') WHERE id=?",
            (status, stage, progress, error, job_id),
        )
    else:
        await db.execute(
            "UPDATE job_queue SET status=?, current_stage=?, progress_pct=?, "
            "error_message=? WHERE id=?",
            (status, stage, progress, error, job_id),
        )
    await db.commit()


async def job_exists(job_id: int) -> bool:
    """Check whether a job still exists in job_queue (supports cooperative cancellation)."""
    db = await get_db()
    cur = await db.execute("SELECT 1 FROM job_queue WHERE id = ? LIMIT 1", (job_id,))
    return (await cur.fetchone()) is not None


async def job_list_all(limit: int = 50) -> list[dict]:
    """List all jobs, newest first."""
    db = await get_db()
    cursor = await db.execute(
        "SELECT * FROM job_queue ORDER BY created_at DESC LIMIT ?", (limit,)
    )
    return [dict(r) for r in await cursor.fetchall()]


async def job_delete(job_id: int) -> int:
    """Remove a job from the queue. Returns rowcount."""
    db = await get_db()
    cur = await db.execute("DELETE FROM job_queue WHERE id = ?", (job_id,))
    await db.commit()
    return int(cur.rowcount or 0)


async def recover_stale_states() -> dict[str, int]:
    """
    Reset any orphaned active states left behind by an unexpected shutdown/crash:
      - clip_candidates with status='rendering' -> 'failed'
      - job_queue with status='processing' -> 'failed'
    """
    db = await get_db()
    cur_clips = await db.execute(
        "UPDATE clip_candidates SET status = 'failed' WHERE status = 'rendering'"
    )
    clips_reset = int(cur_clips.rowcount or 0)
    cur_jobs = await db.execute(
        "UPDATE job_queue SET status = 'failed', "
        "error_message = COALESCE(NULLIF(error_message, ''), 'Interrupted by server restart'), "
        "completed_at = datetime('now') "
        "WHERE status = 'processing'"
    )
    jobs_reset = int(cur_jobs.rowcount or 0)
    if clips_reset or jobs_reset:
        await db.commit()
    logger.info(
        "Startup stale-state recovery complete (clips_reset=%d, jobs_reset=%d)",
        clips_reset,
        jobs_reset,
    )
    return {"clips_reset": clips_reset, "jobs_reset": jobs_reset}


async def cache_update_download_path(video_id: str, download_path: str) -> None:
    """Update cached local MP4 path once downloaded on disk."""
    db = await get_db()
    await db.execute(
        "UPDATE video_cache SET download_path = ?, updated_at = datetime('now') WHERE video_id = ?",
        (download_path, video_id),
    )
    await db.commit()
