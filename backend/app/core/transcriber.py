"""
VICECLIP STUDIO — Transcriber  (Pass 1)
=========================================
Word-level transcription via ``faster-whisper`` on CUDA (``int8_float16``).

* Runs **strictly inside** ``VRAMManager.acquire_gpu(GPUStage.WHISPER)``
  so only one GPU stage is active at a time.
* Immediately unloads the model on exit (``del model``, ``gc.collect()``,
  ``torch.cuda.empty_cache()``) to free VRAM for subsequent stages.
* Falls back to CPU transparently if CUDA is unavailable.
"""

from __future__ import annotations

import gc
import logging
import unicodedata
from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.core.vram_manager import GPUStage, get_vram_manager, flush_gpu_memory
from app.db.models import TranscriptSegment

logger = logging.getLogger("viceclip.transcriber")


async def transcribe_audio(
    audio_path: str | Path,
    *,
    model_size: Optional[str] = None,
    compute_type: Optional[str] = None,
    language: Optional[str] = None,
    task: str = "transcribe",
) -> list[TranscriptSegment]:
    """
    Transcribe an audio file and return word-level segments.

    Parameters
    ----------
    audio_path : str | Path
        Path to the audio file (m4a, wav, mp3, etc.).
    model_size : str, optional
        Whisper model size (``tiny``, ``base``, ``small``, ``medium``).
        Defaults to ``settings.whisper_model_size``.
    compute_type : str, optional
        Quantisation type. Defaults to ``settings.whisper_compute_type``.
    language : str, optional
        ISO 639-1 language code (``en``). ``None`` = auto-detect.

    Returns
    -------
    list[TranscriptSegment]
        Flattened word-level segments with timestamps and confidence.
    """
    import asyncio

    settings = get_settings()
    mgr = get_vram_manager()

    model_size = model_size or settings.whisper_model_size
    compute_type = compute_type or settings.whisper_compute_type
    device = settings.whisper_device

    audio_path = str(Path(audio_path).resolve())
    if not Path(audio_path).is_file():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    logger.info(
        "Transcribing: %s  (model=%s, device=%s, compute=%s)",
        audio_path, model_size, device, compute_type,
    )

    segments_out: list[TranscriptSegment] = []

    async with mgr.acquire_gpu(GPUStage.WHISPER):
        loop = asyncio.get_running_loop()
        segments_out = await loop.run_in_executor(
            None,
            _run_whisper_sync,
            audio_path,
            model_size,
            compute_type,
            device,
            language,
            task,
        )

    logger.info("Transcription complete: %d word segments", len(segments_out))
    return segments_out


def _run_whisper_sync(
    audio_path: str,
    model_size: str,
    compute_type: str,
    device: str,
    language: Optional[str],
    task: str = "transcribe",
) -> list[TranscriptSegment]:
    """
    Synchronous whisper transcription — runs inside a thread executor
    while the VRAMManager GPU lock is held.

    The model is loaded, used, and **immediately destroyed** to free VRAM.
    """
    from faster_whisper import WhisperModel

    model: Optional[WhisperModel] = None

    try:
        # ── Determine device ─────────────────────────────────────────────────
        actual_device = device
        actual_compute = compute_type

        if actual_device == "cuda":
            try:
                import torch
                if not torch.cuda.is_available():
                    logger.warning("CUDA requested but unavailable — falling back to CPU")
                    actual_device = "cpu"
                    actual_compute = "int8"
            except ImportError:
                logger.warning("PyTorch not installed — falling back to CPU")
                actual_device = "cpu"
                actual_compute = "int8"

        # ── Load model ───────────────────────────────────────────────────────
        logger.info(
            "Loading faster-whisper model: %s (device=%s, compute=%s)",
            model_size, actual_device, actual_compute,
        )
        model = WhisperModel(
            model_size,
            device=actual_device,
            compute_type=actual_compute,
        )

        # ── Transcribe with Silero VAD + word-level timestamps ───────────────
        try:
            raw_segments, info = model.transcribe(
                audio_path,
                word_timestamps=True,
                language=language,
                task=task,
                beam_size=2,
                vad_filter=True,
                vad_parameters=dict(
                    min_silence_duration_ms=300,
                    speech_pad_ms=200,
                ),
            )
            segments_list = list(raw_segments)
        except Exception as vad_exc:
            logger.warning("Silero VAD pass failed (%s) — retrying without VAD", vad_exc)
            raw_segments, info = model.transcribe(
                audio_path,
                word_timestamps=True,
                language=language,
                task=task,
                beam_size=2,
                vad_filter=False,
            )
            segments_list = list(raw_segments)

        logger.info(
            "Whisper detected language: %s (probability=%.2f)",
            info.language,
            info.language_probability,
        )

        # ── Flatten & merge subword tokens into clean whole words ─────────────
        segments_out: list[TranscriptSegment] = []

        for segment in segments_list:
            if segment.words:
                for word in segment.words:
                    raw_tok = word.word or ""
                    clean_tok = raw_tok.strip()
                    if not clean_tok:
                        continue
                    w_start = round(word.start, 3)
                    w_end = max(w_start + 0.04, round(word.end, 3))
                    w_prob = round(word.probability, 4)

                    starts_combining = unicodedata.category(clean_tok[0]) in ("Mn", "Mc")
                    no_leading_space = bool(raw_tok) and not raw_tok[0].isspace()
                    if segments_out and (starts_combining or no_leading_space):
                        prev = segments_out[-1]
                        prev.text = f"{prev.text}{clean_tok}"
                        prev.end = max(prev.end, w_end)
                        prev.confidence = round((prev.confidence + w_prob) / 2.0, 4)
                    else:
                        segments_out.append(
                            TranscriptSegment(
                                text=clean_tok,
                                start=w_start,
                                end=w_end,
                                confidence=w_prob,
                            )
                        )
            else:
                seg_text = (segment.text or "").strip()
                if seg_text:
                    segments_out.append(
                        TranscriptSegment(
                            text=seg_text,
                            start=round(segment.start, 3),
                            end=max(round(segment.start, 3) + 0.05, round(segment.end, 3)),
                            confidence=min(1.0, max(0.0, round(segment.avg_logprob, 4))) if segment.avg_logprob else 0.0,
                        )
                    )

        return segments_out

    finally:
        # ── CRITICAL: unload model immediately ──────────────────────────────
        if model is not None:
            logger.info("Unloading Whisper model from VRAM ...")
            del model
        flush_gpu_memory()
        logger.info("Whisper model unloaded — VRAM freed")


def segments_to_text(segments: list[TranscriptSegment]) -> str:
    """Join word segments into a single readable transcript string."""
    return " ".join(seg.text for seg in segments)


def segments_to_timed_blocks(
    segments: list[TranscriptSegment],
    block_duration_sec: float = 10.0,
) -> list[dict]:
    """
    Group word segments into timed blocks for structured prompt input.

    Returns a list of ``{start, end, text}`` dicts, each covering
    roughly *block_duration_sec* of audio.
    """
    if not segments:
        return []

    blocks: list[dict] = []
    block_start = segments[0].start
    block_words: list[str] = []

    for seg in segments:
        block_words.append(seg.text)
        if seg.end - block_start >= block_duration_sec:
            blocks.append({
                "start": round(block_start, 2),
                "end": round(seg.end, 2),
                "text": " ".join(block_words),
            })
            block_start = seg.end
            block_words = []

    if block_words:
        blocks.append({
            "start": round(block_start, 2),
            "end": round(segments[-1].end, 2),
            "text": " ".join(block_words),
        })

    return blocks
