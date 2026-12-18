"""
VICECLIP STUDIO — Telemetry & VRAM SSE Stream
===============================================
Streams real-time pipeline events, stage transitions, and live RTX 3050
VRAM telemetry using non-blocking Server-Sent Events (SSE).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncGenerator

from fastapi import APIRouter, Request
from sse_starlette.sse import EventSourceResponse

from app.core.proc_utils import redact_secrets
from app.core.vram_manager import get_vram_manager

logger = logging.getLogger("viceclip.api.telemetry")

router = APIRouter(prefix="/api/events", tags=["Telemetry"])

_MAX_SSE_CLIENTS = 64
_subscribers: list[asyncio.Queue[dict]] = []
_last_pipeline_event: dict | None = None
_event_seq = 0


def _sanitize_event(event: dict) -> dict:
    clean = dict(event)
    for key in ("log_message", "error", "stage_label"):
        if isinstance(clean.get(key), str):
            clean[key] = redact_secrets(clean[key])
    return clean


def broadcast_telemetry_sync(event: dict) -> None:
    """Non-async helper to broadcast event to all connected SSE clients."""
    global _last_pipeline_event, _event_seq
    safe_event = _sanitize_event(event)
    _event_seq += 1
    safe_event.setdefault("seq", _event_seq)
    _last_pipeline_event = safe_event
    for q in list(_subscribers):
        try:
            q.put_nowait(safe_event)
        except asyncio.QueueFull:
            # Drop oldest item so active clients stay fresh instead of wedging
            try:
                q.get_nowait()
                q.put_nowait(safe_event)
            except (asyncio.QueueEmpty, asyncio.QueueFull):
                pass


async def broadcast_telemetry(event: dict) -> None:
    """Async helper to broadcast event to all connected SSE clients."""
    broadcast_telemetry_sync(event)


def get_last_pipeline_event() -> dict | None:
    """Return latest telemetry snapshot for mid-job page-refresh re-hydration."""
    return _last_pipeline_event


@router.get("/stream")
async def event_stream(request: Request) -> EventSourceResponse:
    """Server-Sent Events endpoint streaming live pipeline telemetry and VRAM stats."""
    mgr = get_vram_manager()

    async def event_generator() -> AsyncGenerator[dict, None]:
        global _event_seq
        q: asyncio.Queue[dict] | None = None
        try:
            if len(_subscribers) >= _MAX_SSE_CLIENTS:
                logger.warning("SSE subscriber cap (%d) reached; rejecting extra stream.", _MAX_SSE_CLIENTS)
                return
            q = asyncio.Queue(maxsize=128)
            _subscribers.append(q)

            # Send immediate state snapshot + reconnect hint so page refresh re-hydrates instantly
            initial_vram = await mgr.get_vram_status_async()
            yield {
                "event": "vram_heartbeat",
                "retry": 3000,
                "id": str(_event_seq),
                "data": json.dumps(initial_vram, default=str),
            }
            if _last_pipeline_event and not _last_pipeline_event.get("is_complete"):
                yield {
                    "event": "pipeline_event",
                    "id": str(_last_pipeline_event.get("seq", _event_seq)),
                    "data": json.dumps(_last_pipeline_event, default=str),
                }

            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(q.get(), timeout=1.0)
                    yield {
                        "event": "pipeline_event",
                        "id": str(event.get("seq", _event_seq)),
                        "data": json.dumps(event, default=str),
                    }
                except asyncio.TimeoutError:
                    vram_stat = await mgr.get_vram_status_async()
                    yield {
                        "event": "vram_heartbeat",
                        "id": str(_event_seq),
                        "data": json.dumps(vram_stat, default=str),
                    }
        except asyncio.CancelledError:
            pass
        finally:
            if q is not None and q in _subscribers:
                _subscribers.remove(q)

    return EventSourceResponse(event_generator())
