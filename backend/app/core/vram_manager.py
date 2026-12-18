"""
VICECLIP STUDIO — VRAM Manager
================================
Thread-safe async singleton that orchestrates GPU stages **one at a time**
on the RTX 3050 Laptop (6 GB VRAM strict ceiling).
"""

from __future__ import annotations

import asyncio
import gc
import logging
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from enum import Enum
from typing import AsyncGenerator, Optional

from app.core.proc_utils import run_subprocess_safe

logger = logging.getLogger("viceclip.vram")

_NVML_LOCK = threading.Lock()
_VRAM_CACHE_LOCK = threading.Lock()
_VRAM_CACHE_TTL_SEC = 1.0
_VRAM_CACHE_TS = 0.0
_VRAM_CACHE_VAL: tuple[int, int] = (0, 6144)


# ═══════════════════════════════════════════════════════════════════════════════
# GPU STAGE ENUM
# ═══════════════════════════════════════════════════════════════════════════════


class GPUStage(str, Enum):
    """Named GPU pipeline stages (only one may hold the lock at a time)."""

    IDLE = "idle"
    WHISPER = "whisper_transcription"
    WHISPERX = "whisperx_alignment"
    DEMUCS = "demucs_music_separation"
    MEDIAPIPE = "mediapipe_face_detection"
    GEMINI_VISION = "gemini_vision_zoom"
    EDGE_TTS = "edge_tts_synthesis"
    KOKORO_TTS = "kokoro_tts_synthesis"
    NVENC_RENDER = "nvenc_gpu_render"


_CPU_ONLY_STAGES: frozenset[GPUStage] = frozenset(
    {GPUStage.GEMINI_VISION, GPUStage.EDGE_TTS, GPUStage.KOKORO_TTS}
)


# ═══════════════════════════════════════════════════════════════════════════════
# LOW-LEVEL GPU HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def is_cuda_oom_error(exc: BaseException) -> bool:
    """Return True if an exception represents a genuine CUDA / NVENC OOM or session exhaustion."""
    try:
        import torch

        oom_cls = getattr(getattr(torch, "cuda", None), "OutOfMemoryError", None)
        if oom_cls is not None and isinstance(exc, oom_cls):
            return True
    except ImportError:
        pass

    msg = str(exc).lower()
    oom_markers = (
        "out of memory",
        "cuda error: out of memory",
        "cuda_error_out_of_memory",
        "cublas_status_alloc_failed",
        "cufft_alloc_failed",
        "nvenc_err_out_of_memory",
        "openencodesessionex failed",
        "out of sessions",
        "incompatible client key",
        "max sessions",
        "no capable devices found",
    )
    return any(marker in msg for marker in oom_markers)


def unload_ollama_models(
    base_url: Optional[str] = None,
    timeout: float = 0.25,
) -> list[str]:
    """
    Evict any resident local Ollama models from VRAM using ``keep_alive: 0``.
    Safe no-op when Ollama is not running or unreachable.
    """
    import os

    target = (base_url or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").strip().rstrip("/")
    if not target.startswith(("http://", "https://")):
        target = f"http://{target}"

    unloaded: list[str] = []
    try:
        import httpx
    except ImportError:
        return unloaded

    try:
        with httpx.Client(timeout=timeout) as client:
            ps_resp = client.get(f"{target}/api/ps")
            if ps_resp.status_code != 200:
                return unloaded
            models = ps_resp.json().get("models") or []
            for entry in models:
                model_name = entry.get("model") or entry.get("name")
                if not model_name:
                    continue
                try:
                    gen_resp = client.post(
                        f"{target}/api/generate",
                        json={
                            "model": model_name,
                            "prompt": "",
                            "stream": False,
                            "keep_alive": 0,
                        },
                    )
                    if gen_resp.status_code == 200:
                        unloaded.append(str(model_name))
                except httpx.HTTPError:
                    continue
    except (httpx.HTTPError, OSError, RuntimeError, ValueError):
        return unloaded

    if unloaded:
        logger.info("Unloaded Ollama models from VRAM (keep_alive=0): %s", unloaded)
    return unloaded


def flush_gpu_memory(*, unload_ollama: bool = True) -> None:
    """Force-flush GPU memory (NVIDIA CUDA / Apple MPS), Python GC, and optional Ollama unload."""
    gc.collect()
    if unload_ollama:
        unload_ollama_models()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.synchronize()
            logger.debug("torch.cuda.empty_cache() + synchronize() done")
        mps_backend = getattr(getattr(torch, "backends", None), "mps", None)
        mps_mod = getattr(torch, "mps", None)
        if mps_backend is not None and mps_backend.is_available() and mps_mod is not None:
            mps_mod.empty_cache()
            logger.debug("torch.mps.empty_cache() done")
    except Exception as exc:
        logger.debug("GPU cache flush skipped: %s", exc)


def _probe_vram_usage_mb_raw() -> tuple[int, int]:
    """Uncached VRAM probe for GPU 0 (thread-safe NVML + safe nvidia-smi fallback)."""
    with _NVML_LOCK:
        initialized = False
        try:
            import pynvml

            pynvml.nvmlInit()
            initialized = True
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            used = int(info.used / (1024 * 1024))
            total = int(info.total / (1024 * 1024))
            return max(0, used), max(1, total)
        except Exception as exc:
            logger.debug("pynvml VRAM usage probe unavailable: %s", exc)
        finally:
            if initialized:
                try:
                    import pynvml

                    pynvml.nvmlShutdown()
                except Exception as exc:
                    logger.debug("pynvml shutdown skipped: %s", exc)

    try:
        result = run_subprocess_safe(
            [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            timeout=5,
            check=False,
            text=True,
        )
        if result.returncode == 0:
            lines = [ln.strip() for ln in result.stdout.splitlines() if ln.strip()]
            if lines:
                parts = lines[0].split(",")
                if len(parts) >= 2:
                    return max(0, int(parts[0].strip())), max(1, int(parts[1].strip()))
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError, ValueError):
        pass

    return 0, 6144


def get_vram_usage_mb(*, force_refresh: bool = False) -> tuple[int, int]:
    """Return cached ``(used_mb, total_mb)`` for GPU 0 (1s TTL prevents SSE storming)."""
    global _VRAM_CACHE_TS, _VRAM_CACHE_VAL
    now = time.monotonic()
    with _VRAM_CACHE_LOCK:
        if not force_refresh and (now - _VRAM_CACHE_TS) < _VRAM_CACHE_TTL_SEC:
            return _VRAM_CACHE_VAL
    val = _probe_vram_usage_mb_raw()
    with _VRAM_CACHE_LOCK:
        _VRAM_CACHE_TS = time.monotonic()
        _VRAM_CACHE_VAL = val
    return val


# ═══════════════════════════════════════════════════════════════════════════════
# VRAM MANAGER SINGLETON
# ═══════════════════════════════════════════════════════════════════════════════


class VRAMManager:
    """
    Async-safe VRAM orchestrator.

    * Only **one** GPU stage runs at a time (enforced by a loop-aware ``asyncio.Lock``).
    * VRAM is flushed off the event loop **before** and **after** every stage.
    * Nested ``try/finally`` guarantees lock release and IDLE reset even on errors/cancellation.
    """

    _instance: Optional[VRAMManager] = None

    def __new__(cls) -> VRAMManager:
        if cls._instance is None:
            inst = super().__new__(cls)
            inst._initialized = False
            cls._instance = inst
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return
        self._initialized = True
        self._gpu_lock: Optional[asyncio.Lock] = None
        self._gpu_lock_loop: Optional[asyncio.AbstractEventLoop] = None
        self._current_stage: GPUStage = GPUStage.IDLE
        self._stage_start_time: float = 0.0
        self._listeners: list[asyncio.Queue[dict]] = []
        logger.info("VRAMManager singleton initialised (hardware-adaptive GPU lock)")

    def _ensure_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._gpu_lock is None or self._gpu_lock_loop is not loop:
            self._gpu_lock = asyncio.Lock()
            self._gpu_lock_loop = loop
        return self._gpu_lock

    @property
    def current_stage(self) -> GPUStage:
        return self._current_stage

    @property
    def is_busy(self) -> bool:
        return self._current_stage != GPUStage.IDLE

    @property
    def stage_elapsed_seconds(self) -> float:
        if self._current_stage == GPUStage.IDLE:
            return 0.0
        return max(0.0, time.time() - self._stage_start_time)

    def _build_status(self, used_mb: int, total_mb: int) -> dict:
        free_mb = max(0, total_mb - used_mb)
        return {
            "used_mb": used_mb,
            "total_mb": total_mb,
            "free_mb": free_mb,
            "utilization_pct": round((used_mb / total_mb) * 100, 1) if total_mb > 0 else 0.0,
            "current_stage": self._current_stage.value,
            "stage_elapsed_sec": round(self.stage_elapsed_seconds, 1),
        }

    def get_vram_status(self, *, force_refresh: bool = False) -> dict:
        """Snapshot for telemetry / SSE."""
        used_mb, total_mb = get_vram_usage_mb(force_refresh=force_refresh)
        return self._build_status(used_mb, total_mb)

    async def get_vram_status_async(self, *, force_refresh: bool = False) -> dict:
        """Non-blocking snapshot safe for FastAPI async handlers and SSE ticks."""
        used_mb, total_mb = await asyncio.to_thread(get_vram_usage_mb, force_refresh=force_refresh)
        return self._build_status(used_mb, total_mb)

    def subscribe_telemetry(self) -> asyncio.Queue[dict]:
        """Add a listener queue for stage events."""
        q: asyncio.Queue[dict] = asyncio.Queue(maxsize=256)
        self._listeners.append(q)
        return q

    def unsubscribe_telemetry(self, q: asyncio.Queue[dict]) -> None:
        """Remove a listener queue."""
        try:
            self._listeners.remove(q)
        except ValueError:
            pass

    async def _notify(self, event: dict) -> None:
        dead: list[asyncio.Queue[dict]] = []
        for q in list(self._listeners):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            self.unsubscribe_telemetry(q)

    @asynccontextmanager
    async def acquire_gpu(
        self,
        stage: GPUStage,
        *,
        timeout_sec: float | None = None,
    ) -> AsyncGenerator[None, None]:
        """
        Acquire **exclusive** GPU access for *stage*.
        Guarantees lock release and IDLE state restoration even on flush/notify failures.
        """
        lock = self._ensure_lock()
        logger.info("[VRAM] Waiting for GPU lock — requested: %s", stage.value)

        if timeout_sec is not None:
            await asyncio.wait_for(lock.acquire(), timeout=timeout_sec)
        else:
            await lock.acquire()

        unload_ollama = stage not in _CPU_ONLY_STAGES
        started = False
        try:
            try:
                await asyncio.to_thread(flush_gpu_memory, unload_ollama=unload_ollama)
            except Exception as exc:
                logger.warning("[VRAM] Pre-flush warning for %s: %s", stage.value, exc)

            self._current_stage = stage
            self._stage_start_time = time.time()
            started = True

            status = await self.get_vram_status_async(force_refresh=True)
            if status["free_mb"] < 512 and unload_ollama:
                logger.warning(
                    "[VRAM] Low free VRAM before %s (%d MB free / %d MB total) — CPU fallback may engage",
                    stage.value,
                    status["free_mb"],
                    status["total_mb"],
                )
            logger.info(
                "[VRAM] ▶ %s — VRAM %d MB / %d MB (%s%%)",
                stage.value,
                status["used_mb"],
                status["total_mb"],
                status["utilization_pct"],
            )
            await self._notify({"type": "stage_start", "stage": stage.value, **status})

            yield
        finally:
            elapsed = (time.time() - self._stage_start_time) if started else 0.0
            try:
                if started:
                    logger.info("[VRAM] ■ %s finished in %.1fs — flushing", stage.value, elapsed)
                try:
                    await asyncio.to_thread(flush_gpu_memory, unload_ollama=unload_ollama)
                except Exception as exc:
                    logger.warning("[VRAM] Post-flush warning for %s: %s", stage.value, exc)
            finally:
                self._current_stage = GPUStage.IDLE
                self._stage_start_time = 0.0
                if lock.locked():
                    lock.release()

            if started:
                try:
                    post = await self.get_vram_status_async(force_refresh=True)
                    logger.info(
                        "[VRAM] Post-flush — VRAM %d MB / %d MB",
                        post["used_mb"],
                        post["total_mb"],
                    )
                    await self._notify(
                        {
                            "type": "stage_end",
                            "stage": stage.value,
                            "elapsed_sec": round(elapsed, 1),
                            **post,
                        }
                    )
                except Exception as exc:
                    logger.debug("[VRAM] Post-flush notify skipped: %s", exc)

    async def force_flush(self) -> dict:
        """Force an immediate VRAM flush when idle (rejects overlap while busy)."""
        if self.is_busy:
            logger.info("[VRAM] force_flush skipped while %s is active", self._current_stage.value)
            return await self.get_vram_status_async()
        await asyncio.to_thread(flush_gpu_memory)
        status = await self.get_vram_status_async(force_refresh=True)
        logger.info("[VRAM] Force flush — %d MB / %d MB", status["used_mb"], status["total_mb"])
        return status


def get_vram_manager() -> VRAMManager:
    """Return the VRAMManager singleton."""
    return VRAMManager()
