"""Tests for Kokoro-ONNX offline primary synthesis and safe edge-tts JSON fallback."""

from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest
from app.config import get_settings
from app.core.commentary_engine import (
    resolve_kokoro_voice,
    synthesize_kokoro_sync,
    synthesize_speech_isolated_sync,
)


def test_resolve_kokoro_voice_mapping() -> None:
    """Edge-TTS neural voice IDs map cleanly to Kokoro-82M voices."""
    assert resolve_kokoro_voice("en-US-GuyNeural") == "am_michael"
    assert resolve_kokoro_voice("en-US-AriaNeural") == "af_heart"
    assert resolve_kokoro_voice("bf_emma") == "bf_emma"
    assert resolve_kokoro_voice("unknown-voice") == "am_michael"


def test_synthesize_kokoro_returns_none_when_weights_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing ONNX/voices files must gracefully return None for edge-tts fallback."""
    monkeypatch.setenv("VICECLIP_MODELS_DIR", str(tmp_path / "missing_models"))
    monkeypatch.delenv("VICECLIP_KOKORO_MODEL_PATH", raising=False)
    monkeypatch.delenv("VICECLIP_KOKORO_VOICES_PATH", raising=False)
    assert synthesize_kokoro_sync("Hello ViceClip", str(tmp_path / "voice.wav")) is None


def test_synthesize_kokoro_primary_and_ffmpeg_conversion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With Kokoro weights present, local synthesis emits valid WAV and transcoded M4A."""
    cfg = get_settings()
    if not cfg.ffmpeg_ok:
        cfg.scan_capabilities()

    model_file = tmp_path / "kokoro-v1.0.onnx"
    voices_file = tmp_path / "voices-v1.0.bin"
    model_file.write_bytes(b"mock-onnx-weights")
    voices_file.write_bytes(b"mock-voices-bundle")
    monkeypatch.setenv("VICECLIP_KOKORO_MODEL_PATH", str(model_file))
    monkeypatch.setenv("VICECLIP_KOKORO_VOICES_PATH", str(voices_file))

    created_calls: list[tuple[str, str, float]] = []

    class FakeKokoro:
        def __init__(self, m_path: str, v_path: str) -> None:
            assert m_path == str(model_file.resolve())
            assert v_path == str(voices_file.resolve())

        def create(self, text: str, voice: str = "am_michael", speed: float = 1.0, lang: str = "en-us"):
            created_calls.append((text, voice, speed))
            t = np.linspace(0, 0.25, 6000, endpoint=False, dtype=np.float32)
            samples = 0.2 * np.sin(2 * np.pi * 440.0 * t).astype(np.float32)
            return samples, 24000

    fake_mod = types.ModuleType("kokoro_onnx")
    fake_mod.__dict__["Kokoro"] = FakeKokoro
    monkeypatch.setitem(sys.modules, "kokoro_onnx", fake_mod)

    wav_out = tmp_path / "commentary.wav"
    res_wav = synthesize_speech_isolated_sync(
        "Quote \"test\" and\nnewline safety!",
        str(wav_out),
        voice="en-US-AriaNeural",
        use_kokoro=True,
    )
    assert res_wav == str(wav_out.resolve())
    assert wav_out.is_file() and wav_out.stat().st_size > 1000
    assert created_calls[0][1] == "af_heart"

    m4a_out = tmp_path / "commentary.m4a"
    res_m4a = synthesize_kokoro_sync("Testing AAC conversion", str(m4a_out), voice="en-US-GuyNeural")
    assert res_m4a == str(m4a_out)
    assert m4a_out.is_file() and m4a_out.stat().st_size > 500


def test_edge_tts_fallback_uses_safe_stdin_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When Kokoro is disabled/missing, edge-tts receives stdin JSON payload instead of interpolated code."""
    captured: dict[str, object] = {}

    def fake_run_cmd(
        cmd: list[str],
        timeout: int = 60,
        input_data: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        captured["cmd"] = cmd
        captured["input_data"] = input_data
        payload = json.loads(input_data or "{}")
        Path(payload["out"]).write_bytes(b"RIFFmockwavdata")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.core.commentary_engine._run_cmd", fake_run_cmd)
    out_wav = tmp_path / "fallback.wav"
    tricky_text = "Don't break '''triple quotes''' or \"double quotes\"\nacross lines!"
    res = synthesize_speech_isolated_sync(
        tricky_text,
        str(out_wav),
        voice="en-US-GuyNeural",
        use_kokoro=False,
    )
    assert res == str(out_wav.resolve())
    payload = json.loads(str(captured["input_data"]))
    assert payload["voice"] == "en-US-GuyNeural"
    assert "triple quotes" in payload["text"]
