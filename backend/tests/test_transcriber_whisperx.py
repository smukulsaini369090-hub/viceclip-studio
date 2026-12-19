"""Tests for Whisper CUDA OOM -> CPU recovery and sequential WhisperX alignment lifecycle."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import numpy as np
import pytest
from app.core.transcriber import (
    _group_segments_for_whisperx,
    _run_whisperx_align_sync,
    transcribe_audio,
)
from app.core.vram_manager import GPUStage, get_vram_manager
from app.db.models import TranscriptSegment


def test_group_segments_for_whisperx() -> None:
    """Consecutive word segments coalesce cleanly into utterance blocks."""
    segs = [
        TranscriptSegment(text="Hello", start=0.0, end=0.3, confidence=0.9),
        TranscriptSegment(text="world", start=0.35, end=0.7, confidence=0.92),
        TranscriptSegment(text="next", start=2.5, end=2.8, confidence=0.88),
    ]
    blocks = _group_segments_for_whisperx(segs, max_words_per_block=10, max_gap_sec=0.8)
    assert len(blocks) == 2
    assert blocks[0]["text"] == "Hello world"
    assert blocks[1]["text"] == "next"


@pytest.mark.asyncio
async def test_transcribe_audio_cuda_oom_recovers_on_cpu_and_runs_sequential_whisperx(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CUDA OOM falls back to CPU int8, releases WHISPER lock, and runs opt-in WHISPERX alignment."""
    audio_file = tmp_path / "audio.wav"
    audio_file.write_bytes(b"RIFF0000WAVE")

    mgr = get_vram_manager()
    whisper_calls: list[tuple[str, str]] = []
    stages_seen: list[GPUStage] = []

    def fake_whisper_sync(
        audio_path: str | Path,
        model_size: str,
        compute_type: str,
        device: str,
        language: str | None,
        task: str,
    ) -> list[TranscriptSegment]:
        stages_seen.append(mgr.current_stage)
        whisper_calls.append((compute_type, device))
        if device == "cuda":
            raise RuntimeError("CUDA out of memory while allocating faster-whisper buffer")
        return [
            TranscriptSegment(text="GTA", start=0.1, end=0.4, confidence=0.91, is_power=True),
            TranscriptSegment(text="six", start=0.5, end=0.8, confidence=0.9),
        ]

    def fake_align_sync(
        audio_path: str | Path,
        segments: list[TranscriptSegment],
        language_code: str = "en",
        device: str = "cuda",
    ) -> list[TranscriptSegment]:
        stages_seen.append(mgr.current_stage)
        return [
            TranscriptSegment(text="GTA", start=0.12, end=0.38, confidence=0.97, is_power=True),
            TranscriptSegment(text="six", start=0.42, end=0.79, confidence=0.95, is_power=False),
        ]

    monkeypatch.setattr("app.config.ViceClipSettings.cuda_ok", property(lambda self: True))
    monkeypatch.setattr(
        "app.config.ViceClipSettings.hardware_profile_dict",
        property(
            lambda self: {
                "whisper_backend": "faster-whisper",
                "whisper_model_size": "small",
                "whisper_compute_type": "int8_float16",
                "whisper_device": "cuda",
                "whisper_cpu_threads": 2,
                "whisper_beam_size": 2,
            }
        ),
    )
    monkeypatch.setattr("app.core.transcriber._run_whisper_sync", fake_whisper_sync)
    monkeypatch.setattr("app.core.transcriber._run_whisperx_align_sync", fake_align_sync)
    monkeypatch.setattr("app.core.vram_manager.flush_gpu_memory", lambda **kw: None)

    out = await transcribe_audio(audio_file, use_whisperx=True)
    assert whisper_calls == [("int8_float16", "cuda"), ("int8", "cpu")]
    assert stages_seen == [GPUStage.WHISPER, GPUStage.WHISPER, GPUStage.WHISPERX]
    assert mgr.current_stage == GPUStage.IDLE
    assert out[0].start == 0.12 and out[0].is_power is True


def test_run_whisperx_align_sync_oom_cpu_fallback_and_unaligned_word_interpolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WhisperX alignment retries on CPU if GPU align OOMs and safely interpolates unaligned tokens."""
    audio_file = tmp_path / "audio.wav"
    audio_file.write_bytes(b"RIFF0000WAVE")
    align_devices: list[str] = []

    fake_wx = types.ModuleType("whisperx")
    fake_wx.__dict__["load_audio"] = lambda p: np.zeros(16000, dtype=np.float32)
    fake_wx.__dict__["load_align_model"] = lambda language_code, device: (object(), {"language": language_code})

    def fake_align(utterances, model_a, metadata, audio, device, return_char_alignments=False):
        align_devices.append(device)
        if device == "cuda":
            raise RuntimeError("CUDA out of memory in wav2vec2")
        return {
            "segments": [
                {
                    "start": 1.0,
                    "end": 2.0,
                    "text": "100 percent",
                    "words": [
                        {"word": "100"},  # Missing start/end numeric token
                        {"word": "percent", "start": 1.4, "end": 1.9, "score": 0.96},
                    ],
                }
            ]
        }

    fake_wx.__dict__["align"] = fake_align
    monkeypatch.setitem(sys.modules, "whisperx", fake_wx)
    monkeypatch.setattr("app.core.vram_manager.flush_gpu_memory", lambda **kw: None)

    input_segs = [
        TranscriptSegment(text="100", start=1.0, end=1.3, confidence=0.8),
        TranscriptSegment(text="percent", start=1.35, end=2.0, confidence=0.9, is_power=True),
    ]
    aligned = _run_whisperx_align_sync(audio_file, input_segs, language_code="en", device="cuda")
    assert align_devices == ["cuda", "cpu"]
    assert len(aligned) == 2
    assert aligned[0].text == "100" and aligned[0].start >= 1.0 and aligned[0].end > aligned[0].start
    assert aligned[1].text == "percent" and aligned[1].start == 1.4 and aligned[1].is_power is True
