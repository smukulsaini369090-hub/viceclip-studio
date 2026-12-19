"""Tests for 6 GB RTX 3050 VRAM lifecycle, OOM detection, and Ollama eviction."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from app.core.vram_manager import (
    GPUStage,
    VRAMManager,
    flush_gpu_memory,
    is_cuda_oom_error,
    unload_ollama_models,
)


def test_gpu_stages_include_whisperx_and_kokoro() -> None:
    """Sequential GPU stages include WhisperX alignment and Kokoro TTS."""
    assert GPUStage.WHISPERX.value == "whisperx_alignment"
    assert GPUStage.KOKORO_TTS.value == "kokoro_tts_synthesis"


def test_is_cuda_oom_error_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Detect real PyTorch CUDA OOM plus NVENC / cuBLAS allocation errors (works with or without torch)."""
    import sys
    import types

    try:
        import torch

        oom_cls = getattr(getattr(torch, "cuda", None), "OutOfMemoryError", RuntimeError)
    except ImportError:
        class _FakeCudaOOM(RuntimeError):
            pass

        fake_cuda = types.SimpleNamespace(OutOfMemoryError=_FakeCudaOOM)
        fake_torch = types.ModuleType("torch")
        fake_torch.__dict__["cuda"] = fake_cuda
        monkeypatch.setitem(sys.modules, "torch", fake_torch)
        oom_cls = _FakeCudaOOM

    assert is_cuda_oom_error(oom_cls("CUDA out of memory"))
    assert is_cuda_oom_error(RuntimeError("CUDA error: out of memory while allocating"))
    assert is_cuda_oom_error(RuntimeError("CUBLAS_STATUS_ALLOC_FAILED"))
    assert is_cuda_oom_error(RuntimeError("OpenEncodeSessionEx failed: NVENC out of sessions"))
    assert not is_cuda_oom_error(ValueError("Invalid JSON input"))


def test_unload_ollama_models_sends_keep_alive_zero() -> None:
    """Verify Ollama /api/ps polling and /api/generate keep_alive=0 eviction."""
    unloaded_payloads: list[dict[str, object]] = []

    class MockOllamaHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/api/ps":
                body = json.dumps({"models": [{"name": "llama3.1:8b"}, {"model": "qwen2.5:7b"}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self) -> None:
            if self.path == "/api/generate":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8")
                unloaded_payloads.append(json.loads(raw))
                body = b'{"done":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), MockOllamaHandler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        evicted = unload_ollama_models(base_url=f"http://127.0.0.1:{port}", timeout=2.0)
        assert evicted == ["llama3.1:8b", "qwen2.5:7b"]
        assert len(unloaded_payloads) == 2
        assert all(p.get("keep_alive") == 0 for p in unloaded_payloads)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.asyncio
async def test_vram_manager_serializes_stages_and_releases_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """VRAMManager allows only one active stage at a time and always releases lock."""
    flush_calls = 0

    def fake_flush(*, unload_ollama: bool = True) -> None:
        nonlocal flush_calls
        flush_calls += 1

    monkeypatch.setattr("app.core.vram_manager.flush_gpu_memory", fake_flush)
    mgr = VRAMManager()
    order: list[str] = []

    async def worker_a() -> None:
        async with mgr.acquire_gpu(GPUStage.WHISPER):
            order.append("a_enter")
            await asyncio.sleep(0.05)
            order.append("a_exit")

    async def worker_b() -> None:
        await asyncio.sleep(0.01)
        async with mgr.acquire_gpu(GPUStage.WHISPERX):
            order.append("b_enter")
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await asyncio.gather(worker_a(), worker_b())

    assert order == ["a_enter", "a_exit", "b_enter"]
    assert mgr.current_stage == GPUStage.IDLE
    assert not mgr.is_busy
    assert flush_calls >= 2
    flush_gpu_memory(unload_ollama=False)


def test_unload_ollama_models_handles_timeout_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    """ConnectTimeout / ConnectError from httpx must degrade to [] without raising."""
    import httpx

    class TimeoutClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            return None

        def __enter__(self) -> TimeoutClient:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get(self, *args: object, **kwargs: object) -> object:
            raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(httpx, "Client", TimeoutClient)
    assert unload_ollama_models(base_url="http://127.0.0.1:11434", timeout=0.1) == []
