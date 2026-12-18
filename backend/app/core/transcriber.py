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

import logging
import os
import subprocess
import unicodedata
from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.core.vram_manager import GPUStage, get_vram_manager, flush_gpu_memory
from app.db.models import TranscriptSegment

logger = logging.getLogger("viceclip.transcriber")
_WIN_CREATE_NO_WINDOW: int = 0x08000000 if os.name == "nt" else 0


def _decode_audio_ffmpeg_16k(audio_path: str):
    """
    Decode audio/video file to 16 kHz mono float32 NumPy waveform via FFmpeg.
    Prevents faster-whisper PyAV decode_audio compatibility errors across av >= 19.
    """
    import numpy as np

    src = str(Path(audio_path).resolve())
    ffmpeg_bin = get_settings().ffmpeg_path
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-loglevel", "error",
        "-threads", "0",
        "-i", src,
        "-f", "f32le",
        "-acodec", "pcm_f32le",
        "-ac", "1",
        "-ar", "16000",
        "-",
    ]
    from app.core.proc_utils import run_subprocess_safe

    res = run_subprocess_safe(cmd, timeout=240, check=True, text=False)
    audio_np = np.frombuffer(res.stdout or b"", dtype=np.float32).copy()
    if audio_np.size == 0:
        raise RuntimeError(f"FFmpeg decoded 0 audio samples from {audio_path}")
    return audio_np


def _group_segments_for_whisperx(
    segments: list[TranscriptSegment],
    max_words_per_block: int = 16,
    max_gap_sec: float = 0.85,
) -> list[dict[str, object]]:
    """Group word-level TranscriptSegments into phrase utterances for WhisperX Wav2Vec2 alignment."""
    if not segments:
        return []
    blocks: list[dict[str, object]] = []
    cur_words: list[str] = []
    cur_start = float(segments[0].start)
    cur_end = float(segments[0].end)

    for seg in segments:
        word = (seg.text or "").strip()
        if not word:
            continue
        gap = float(seg.start) - cur_end
        if cur_words and (len(cur_words) >= max_words_per_block or gap > max_gap_sec):
            blocks.append({"text": " ".join(cur_words), "start": cur_start, "end": max(cur_end, cur_start + 0.05)})
            cur_words = [word]
            cur_start = float(seg.start)
            cur_end = float(seg.end)
        else:
            if not cur_words:
                cur_start = float(seg.start)
            cur_words.append(word)
            cur_end = max(cur_end, float(seg.end))

    if cur_words:
        blocks.append({"text": " ".join(cur_words), "start": cur_start, "end": max(cur_end, cur_start + 0.05)})
    return blocks


def _run_whisperx_align_sync(
    audio_path: str | Path,
    segments: list[TranscriptSegment],
    language_code: str = "en",
    device: str = "cuda",
) -> list[TranscriptSegment]:
    """
    Run opt-in WhisperX Wav2Vec2 forced word-level alignment (zero pyannote/HF token).
    Guarantees immediate VRAM unload and deterministic CPU fallback on CUDA OOM.
    """
    from app.core.vram_manager import flush_gpu_memory, is_cuda_oom_error

    if not segments:
        return segments

    try:
        import whisperx
    except ImportError:
        logger.debug("whisperx not installed; keeping faster-whisper word timings")
        return segments

    utterances = _group_segments_for_whisperx(segments)
    if not utterances:
        return segments

    power_lookup = {
        (s.text or "").strip().lower(): s.is_power for s in segments if s.is_power
    }
    lang = (language_code or "en").split("-")[0].strip().lower() or "en"
    run_device = device

    for attempt_device in ([run_device, "cpu"] if run_device != "cpu" else ["cpu"]):
        model_a = None
        metadata = None
        try:
            audio = whisperx.load_audio(str(audio_path))
            model_a, metadata = whisperx.load_align_model(
                language_code=lang,
                device=attempt_device,
            )
            aligned = whisperx.align(
                utterances,
                model_a,
                metadata,
                audio,
                attempt_device,
                return_char_alignments=False,
            )
            out: list[TranscriptSegment] = []
            aligned_segments = aligned.get("segments") or []
            for seg_dict in aligned_segments:
                seg_start = float(seg_dict.get("start", 0.0))
                seg_end = float(seg_dict.get("end", seg_start + 0.1))
                words = seg_dict.get("words") or []
                if not words:
                    continue
                n_words = len(words)
                seg_span = max(0.05, seg_end - seg_start)
                prev_end = seg_start
                for idx, w in enumerate(words):
                    word_txt = str(w.get("word") or "").strip()
                    if not word_txt:
                        continue
                    w_start = w.get("start")
                    w_end = w.get("end")
                    if w_start is None or w_end is None:
                        est_start = prev_end
                        est_end = seg_start + seg_span * ((idx + 1) / n_words)
                        w_start = est_start
                        w_end = max(est_start + 0.04, est_end)
                    w_start_f = round(max(0.0, float(w_start)), 3)
                    w_end_f = round(max(w_start_f + 0.02, float(w_end)), 3)
                    prev_end = w_end_f
                    raw_score = w.get("score")
                    conf = round(max(0.0, min(1.0, float(raw_score))), 3) if raw_score is not None else 0.85
                    out.append(
                        TranscriptSegment(
                            text=word_txt,
                            start=w_start_f,
                            end=w_end_f,
                            confidence=conf,
                            is_power=power_lookup.get(word_txt.lower(), False),
                        )
                    )
            if out:
                logger.info(
                    "WhisperX aligned %d words on %s (lang=%s)",
                    len(out),
                    attempt_device,
                    lang,
                )
                return out
            return segments
        except Exception as exc:
            if attempt_device != "cpu" and is_cuda_oom_error(exc):
                logger.warning("WhisperX alignment CUDA OOM on %s; retrying on CPU", attempt_device)
                continue
            logger.warning("WhisperX alignment skipped (%s); keeping faster-whisper timings", exc)
            return segments
        finally:
            if model_a is not None:
                del model_a
            if metadata is not None:
                del metadata
            flush_gpu_memory()

    return segments


async def transcribe_audio(
    audio_path: str | Path,
    *,
    model_size: Optional[str] = None,
    compute_type: Optional[str] = None,
    language: Optional[str] = None,
    task: str = "transcribe",
    use_whisperx: bool = False,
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

    from app.core.vram_manager import flush_gpu_memory, is_cuda_oom_error

    async with mgr.acquire_gpu(GPUStage.WHISPER):
        loop = asyncio.get_running_loop()
        try:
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
        except Exception as exc:
            if device != "cpu" and is_cuda_oom_error(exc):
                logger.warning("Whisper CUDA OOM; flushing VRAM and retrying on CPU int8")
                flush_gpu_memory()
                segments_out = await loop.run_in_executor(
                    None,
                    _run_whisper_sync,
                    audio_path,
                    model_size,
                    "int8",
                    "cpu",
                    language,
                    task,
                )
            else:
                raise

    if use_whisperx and segments_out:
        async with mgr.acquire_gpu(GPUStage.WHISPERX):
            loop = asyncio.get_running_loop()
            segments_out = await loop.run_in_executor(
                None,
                _run_whisperx_align_sync,
                audio_path,
                segments_out,
                language or "en",
                device,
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

        # ── Decode audio via FFmpeg 16kHz PCM (avoids PyAV metadata_errors mismatch) ─
        try:
            whisper_input = _decode_audio_ffmpeg_16k(audio_path)
        except Exception as dec_exc:
            logger.debug("FFmpeg 16kHz pre-decode skipped (%s) — passing path to faster-whisper", dec_exc)
            whisper_input = audio_path

        # ── Transcribe with Silero VAD + word-level timestamps ───────────────
        try:
            raw_segments, info = model.transcribe(
                whisper_input,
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
                whisper_input,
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
                    w_prob = max(0.0, min(1.0, round(float(word.probability or 0.0), 4)))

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
                    import math

                    seg_conf = 0.0
                    if segment.avg_logprob is not None and math.isfinite(segment.avg_logprob):
                        seg_conf = max(0.0, min(1.0, round(math.exp(float(segment.avg_logprob)), 4)))
                    segments_out.append(
                        TranscriptSegment(
                            text=seg_text,
                            start=round(segment.start, 3),
                            end=max(round(segment.start, 3) + 0.05, round(segment.end, 3)),
                            confidence=seg_conf,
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
