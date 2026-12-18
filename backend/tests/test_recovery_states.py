"""Unit tests for startup stale-state crash recovery in SQLite."""

import aiosqlite
import pytest

from app.db import database


@pytest.mark.asyncio
async def test_recover_stale_states_resets_orphaned_renders_and_jobs(tmp_path, monkeypatch):
    db_path = tmp_path / "test_recovery.db"
    conn = await aiosqlite.connect(str(db_path))
    conn.row_factory = aiosqlite.Row
    await conn.executescript(
        """
        CREATE TABLE clip_candidates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clip_id TEXT NOT NULL,
            status TEXT DEFAULT 'pending'
        );
        CREATE TABLE job_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            status TEXT DEFAULT 'queued',
            error_message TEXT DEFAULT '',
            completed_at TEXT
        );
        INSERT INTO clip_candidates (clip_id, status) VALUES ('c1', 'rendering'), ('c2', 'completed'), ('c3', 'pending');
        INSERT INTO job_queue (url, status, error_message) VALUES
            ('https://youtu.be/abc12345678', 'processing', ''),
            ('https://youtu.be/def12345678', 'completed', ''),
            ('https://youtu.be/ghi12345678', 'queued', '');
        """
    )
    await conn.commit()

    async def fake_get_db():
        return conn

    monkeypatch.setattr(database, "get_db", fake_get_db)
    try:
        res = await database.recover_stale_states()
        assert res == {"clips_reset": 1, "jobs_reset": 1}

        cur = await conn.execute("SELECT clip_id, status FROM clip_candidates ORDER BY id")
        clips_rows = {r["clip_id"]: r["status"] for r in await cur.fetchall()}
        assert clips_rows == {"c1": "failed", "c2": "completed", "c3": "pending"}

        cur_j = await conn.execute("SELECT url, status, error_message FROM job_queue ORDER BY id")
        jobs = [dict(r) for r in await cur_j.fetchall()]
        assert jobs[0]["status"] == "failed"
        assert "restart" in jobs[0]["error_message"].lower()
        assert jobs[1]["status"] == "completed"
        assert jobs[2]["status"] == "queued"
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_cache_update_download_path_persists(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cache_upd.db"
    conn = await aiosqlite.connect(str(db_path))
    await conn.executescript(
        """
        CREATE TABLE video_cache (
            video_id TEXT PRIMARY KEY,
            download_path TEXT DEFAULT '',
            updated_at TEXT
        );
        INSERT INTO video_cache (video_id, download_path) VALUES ('O227bKXGRRY', '');
        """
    )
    await conn.commit()

    async def fake_get_db():
        return conn

    monkeypatch.setattr(database, "get_db", fake_get_db)
    try:
        await database.cache_update_download_path("O227bKXGRRY", "C:/cache/O227bKXGRRY.mp4")
        cur = await conn.execute("SELECT download_path FROM video_cache WHERE video_id='O227bKXGRRY'")
        row = await cur.fetchone()
        assert row[0] == "C:/cache/O227bKXGRRY.mp4"
    finally:
        await conn.close()
