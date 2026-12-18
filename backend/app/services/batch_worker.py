"""
VICECLIP STUDIO — Batch Watchlist Worker
==========================================
Background async service with atomic job claiming, cooperative cancellation,
per-clip failure resilience, and live SSE telemetry broadcasts.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from app.api.telemetry import broadcast_telemetry
from app.core.proc_utils import redact_secrets
from app.db.database import (
    clips_get_by_video,
    job_claim_next_pending,
    job_exists,
    job_update_status,
)
from app.db.models import RenderSettings
from app.services.pipeline import run_analysis_pipeline, run_render_pipeline

logger = logging.getLogger("viceclip.batch_worker")

_worker_task: Optional[asyncio.Task] = None
_stop_event: Optional[asyncio.Event] = None
_stop_event_loop: Optional[asyncio.AbstractEventLoop] = None


def _ensure_stop_event() -> asyncio.Event:
    global _stop_event, _stop_event_loop
    loop = asyncio.get_running_loop()
    if _stop_event is None or _stop_event_loop is not loop:
        _stop_event = asyncio.Event()
        _stop_event_loop = loop
    return _stop_event


async def _process_single_job(job: dict) -> None:
    """Processes a single atomically claimed job through analysis and clip export."""
    job_id = int(job["id"])
    video_url = str(job["video_url"])
    settings_raw = job.get("settings_json", "{}")
    stop_evt = _ensure_stop_event()

    try:
        settings_dict = json.loads(settings_raw) if isinstance(settings_raw, str) else (settings_raw or {})
        settings = RenderSettings(**settings_dict)
    except Exception as exc:
        logger.warning("Batch Job #%d had invalid settings_json (%s); using defaults.", job_id, exc)
        settings = RenderSettings()

    if settings.manual_gemini_mode:
        await job_update_status(
            job_id,
            "failed",
            stage="Manual Mode Unsupported",
            progress=0.0,
            error="Unattended batch queue requires API or heuristic mode (disable Manual Gemini Web Mode).",
        )
        return

    logger.info("Batch worker started Job #%d: %s", job_id, redact_secrets(video_url))
    await job_update_status(job_id, "processing", stage="Analyzing Video", progress=5.0)

    try:
        analysis_res = await run_analysis_pipeline(
            video_url,
            settings=settings,
            telemetry_cb=broadcast_telemetry,
        )
        if stop_evt.is_set() or not await job_exists(job_id):
            logger.info("Batch Job #%d cancelled after analysis.", job_id)
            return

        video_id = analysis_res["video_id"]
        await job_update_status(job_id, "processing", stage="Selecting Clips", progress=50.0)

        clips = await clips_get_by_video(video_id)
        clips_to_render = clips[:3]

        if not clips_to_render:
            logger.warning("No candidate clips found for Job #%d (%s)", job_id, video_id)
            await job_update_status(job_id, "completed", stage="Completed (No Clips)", progress=100.0)
            return

        total_clips = len(clips_to_render)
        rendered_ok = 0
        clip_errors: list[str] = []
        last_pct = 50.0

        for idx, clip in enumerate(clips_to_render):
            if stop_evt.is_set() or not await job_exists(job_id):
                logger.info("Batch Job #%d cancelled before clip %d/%d.", job_id, idx + 1, total_clips)
                return
            clip_id = clip["clip_id"]
            last_pct = round(50.0 + ((idx + 1) / total_clips) * 45.0, 1)
            await job_update_status(
                job_id,
                "processing",
                stage=f"Rendering Clip {idx + 1}/{total_clips} ({clip_id})",
                progress=last_pct,
            )
            try:
                await run_render_pipeline(
                    video_id=video_id,
                    clip_id=clip_id,
                    settings=settings,
                    telemetry_cb=broadcast_telemetry,
                )
                rendered_ok += 1
            except asyncio.CancelledError:
                raise
            except Exception as clip_exc:
                logger.error("Batch Job #%d failed clip %s: %s", job_id, clip_id, redact_secrets(str(clip_exc)))
                clip_errors.append(f"{clip_id}: {type(clip_exc).__name__}")

        if rendered_ok == 0 and clip_errors:
            await job_update_status(
                job_id,
                "failed",
                stage="Error",
                progress=last_pct,
                error=f"All clips failed ({'; '.join(clip_errors[:3])}).",
            )
        elif clip_errors:
            await job_update_status(
                job_id,
                "completed",
                stage=f"Done ({rendered_ok}/{total_clips} clips)",
                progress=100.0,
                error=f"Partial warnings: {'; '.join(clip_errors[:3])}",
            )
        else:
            await job_update_status(job_id, "completed", stage="Done", progress=100.0)
            logger.info("Batch worker completed Job #%d (%d/%d clips).", job_id, rendered_ok, total_clips)

    except asyncio.CancelledError:
        try:
            if await job_exists(job_id):
                await job_update_status(job_id, "failed", stage="Cancelled", error="Interrupted by shutdown.")
        except Exception as db_exc:
            logger.debug("Batch Job #%d cancellation status update skipped: %s", job_id, db_exc)
        raise
    except Exception as exc:
        logger.exception("Batch worker failed on Job #%d: %s", job_id, exc)
        safe_err = f"{type(exc).__name__}: Batch job failed. Check server logs for details."
        if await job_exists(job_id):
            await job_update_status(job_id, "failed", stage="Error", progress=0.0, error=safe_err)


async def _worker_loop() -> None:
    """Continuous polling loop using loop-safe stop event."""
    stop_evt = _ensure_stop_event()
    logger.info("Batch Watchlist background worker started.")
    while not stop_evt.is_set():
        try:
            job = await job_claim_next_pending()
            if job:
                await _process_single_job(job)
            else:
                try:
                    await asyncio.wait_for(stop_evt.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("Unexpected error in batch worker loop: %s", exc)
            try:
                await asyncio.wait_for(stop_evt.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass

    logger.info("Batch Watchlist background worker stopped cleanly.")


def start_batch_worker() -> None:
    """Launches the background worker task bound to the active event loop."""
    global _worker_task
    stop_evt = _ensure_stop_event()
    stop_evt.clear()
    if _worker_task is None or _worker_task.done():
        _worker_task = asyncio.create_task(_worker_loop())


async def stop_batch_worker() -> None:
    """Signals and awaits graceful worker termination."""
    global _worker_task
    if _stop_event is not None and _stop_event_loop is asyncio.get_running_loop():
        _stop_event.set()
    if _worker_task and not _worker_task.done():
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass
    _worker_task = None
