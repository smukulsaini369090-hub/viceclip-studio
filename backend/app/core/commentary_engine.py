"""
VICECLIP STUDIO — Transformative Commentary Engine  (Pass 4 Stage D)
=====================================================================
Transforms raw gameplay clips into monetisation-safe YouTube Shorts:
  1. Synthesises energetic AI voiceover scripts via `edge-tts`.
  2. WINDOWS 11 HARDENING: Executes `edge-tts` via dedicated isolated subprocess calls
     (`python -m edge_tts`) to completely bypass Windows ProactorEventLoop
     `RuntimeError: Event loop is closed` or conflict bugs with FastAPI.
  3. Automatically ducks background gameplay audio to -18 dB and mixes commentary voiceover.
  4. Generates timed word boundaries so dynamic captions sync directly to commentary.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.core.gemini_brain import run_commentary_api
from app.db.models import TranscriptSegment

logger = logging.getLogger("viceclip.commentary")

_WIN_CREATE_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0

AVAILABLE_VOICES: dict[str, str] = {
    "en-US-GuyNeural": "Energetic Male (Default)",
    "en-US-ChristopherNeural": "Hype Broadcaster Male",
    "en-US-JennyNeural": "Energetic Female",
    "en-US-AriaNeural": "Fast-Paced News Female",
    "en-GB-RyanNeural": "British Gaming Commentary Male",
}


@dataclass
class CommentaryResult:
    """Result of commentary generation and synthesis."""
    script_text: str
    voice_audio_path: str
    mixed_audio_path: str
    duration_sec: float
    segments: list[TranscriptSegment]


def _run_cmd(cmd: list[str], timeout: int = 60, input_data: str | None = None) -> subprocess.CompletedProcess:
    """Run subprocess silently on Windows with process-tree cleanup."""
    from app.core.proc_utils import run_subprocess_safe

    return run_subprocess_safe(cmd, timeout=timeout, input_data=input_data)


KOKORO_VOICE_MAP: dict[str, str] = {
    "en-US-GuyNeural": "am_michael",
    "en-US-AndrewNeural": "am_adam",
    "en-US-BrianNeural": "am_echo",
    "en-US-AriaNeural": "af_heart",
    "en-US-JennyNeural": "af_bella",
    "en-GB-RyanNeural": "bm_george",
    "en-GB-SoniaNeural": "bf_emma",
}


def resolve_kokoro_voice(voice: str) -> str:
    """Map an edge-tts or Kokoro voice identifier to a Kokoro-82M voice name."""
    if voice in KOKORO_VOICE_MAP:
        return KOKORO_VOICE_MAP[voice]
    lower = (voice or "").strip()
    if lower.startswith(("af_", "am_", "bf_", "bm_", "ef_", "em_", "jf_", "jm_", "zf_", "zm_")):
        return lower
    return "am_michael"


def synthesize_kokoro_sync(
    text: str,
    output_audio_path: str,
    voice: str = "en-US-GuyNeural",
    speed: float = 1.1,
) -> Optional[str]:
    """
    Synthesize commentary locally on CPU via Kokoro-ONNX (<0.5 GB RAM, ₹0)
    when local model weights (`kokoro-v1.0.onnx` + `voices-v1.0.bin`) exist.
    Returns `output_audio_path` on success, or `None` so caller falls back to edge-tts.
    """
    import gc
    import tempfile
    from pathlib import Path

    from app.config import get_settings

    clean_text = (text or "").strip()
    if not clean_text:
        return None

    settings = get_settings()
    model_path = settings.kokoro_model_path
    voices_path = settings.kokoro_voices_path
    if not (model_path.is_file() and voices_path.is_file()):
        logger.debug(
            "Kokoro weights missing (%s, %s); falling back to edge-tts",
            model_path,
            voices_path,
        )
        return None

    kokoro = None
    tmp_wav: Optional[Path] = None
    try:
        import soundfile as sf
        from kokoro_onnx import Kokoro

        kokoro = Kokoro(str(model_path), str(voices_path))
        kokoro_voice = resolve_kokoro_voice(voice)
        samples, sample_rate = kokoro.create(
            clean_text,
            voice=kokoro_voice,
            speed=max(0.5, min(2.0, float(speed))),
            lang="en-us",
        )
        out_path = Path(output_audio_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.suffix.lower() == ".wav":
            sf.write(str(out_path), samples, sample_rate)
        else:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_wav = Path(tf.name)
            sf.write(str(tmp_wav), samples, sample_rate)
            res = _run_cmd(
                [
                    settings.ffmpeg_path,
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(tmp_wav),
                    "-c:a",
                    "libmp3lame" if out_path.suffix.lower() == ".mp3" else "aac",
                    "-q:a",
                    "3",
                    str(out_path),
                ],
                timeout=60,
            )
            if res.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
                logger.warning("FFmpeg conversion of Kokoro WAV failed: %s", res.stderr[:200])
                return None
        return str(out_path)
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        logger.warning("Kokoro-ONNX synthesis failed (%s); falling back to edge-tts", exc)
        return None
    finally:
        if kokoro is not None:
            del kokoro
        gc.collect()
        if tmp_wav is not None and tmp_wav.exists():
            try:
                tmp_wav.unlink()
            except OSError:
                pass


def synthesize_speech_isolated_sync(
    text: str,
    output_audio_path: str,
    voice: str = "en-US-GuyNeural",
    rate: str = "+10%",
    pitch: str = "+0Hz",
    use_kokoro: bool = True,
) -> str:
    """
    Synthesize commentary speech cleanly:
      1. Prefer offline local Kokoro-ONNX (<0.5 GB RAM, ₹0) when weights exist.
      2. Fall back to `edge-tts` in an isolated Python subprocess with stdin JSON
         payload (no raw string interpolation into `-c` and zero Proactor loop issues).
    """
    out_file = Path(output_audio_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    if use_kokoro:
        kokoro_out = synthesize_kokoro_sync(
            text=text,
            output_audio_path=str(out_file),
            voice=voice,
        )
        if kokoro_out and Path(kokoro_out).is_file() and Path(kokoro_out).stat().st_size > 0:
            logger.info(
                "Synthesized commentary via Kokoro-ONNX: %s (%.1f KB)",
                out_file.name,
                out_file.stat().st_size / 1024,
            )
            return kokoro_out

    clean_text = (text or "").replace("\n", " ").strip()
    if not clean_text:
        raise ValueError("Commentary script text is empty")

    payload = json.dumps(
        {
            "text": clean_text,
            "voice": voice,
            "rate": rate,
            "pitch": pitch,
            "out": str(out_file),
        }
    )
    runner = (
        "import asyncio, edge_tts, json, sys\n"
        "cfg = json.loads(sys.stdin.read())\n"
        "async def main():\n"
        "    tts = edge_tts.Communicate(cfg['text'], voice=cfg['voice'], rate=cfg['rate'], pitch=cfg['pitch'])\n"
        "    await tts.save(cfg['out'])\n"
        "asyncio.run(main())\n"
    )

    cmd = [sys.executable, "-c", runner]
    res = _run_cmd(cmd, timeout=90, input_data=payload)

    if res.returncode != 0 or not out_file.is_file() or out_file.stat().st_size == 0:
        logger.error("edge-tts subprocess failed (code %d): %s", res.returncode, res.stderr)
        raise RuntimeError(f"edge-tts synthesis failed: {res.stderr}")

    logger.info("Synthesized commentary via edge-tts: %s (%.1f KB)", out_file.name, out_file.stat().st_size / 1024)
    return str(out_file)


def mix_commentary_with_gameplay_sync(
    commentary_audio_path: str,
    gameplay_audio_path: str,
    output_audio_path: str,
    gameplay_duck_db: float = -18.0,
) -> str:
    """
    Composites commentary voiceover with gameplay audio ducked to -18 dB.
    Uses FFmpeg `volume` filter + `amix`.
    """
    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path

    out_file = Path(output_audio_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    # Gameplay volume lowered to specified ducking dB (e.g. -18dB ~= 0.125 volume)
    # Commentary voice kept clean at 1.0 (0 dB)
    duck_factor = 10.0 ** (gameplay_duck_db / 20.0)

    cmd = [
        ffmpeg_bin, "-y", "-loglevel", "error",
        "-i", str(Path(commentary_audio_path).resolve()),
        "-i", str(Path(gameplay_audio_path).resolve()),
        "-filter_complex",
        f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=1.1[voice];"
        f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={duck_factor:.3f}[gameplay];"
        f"[voice][gameplay]amix=inputs=2:duration=longest:dropout_transition=2:normalize=0,alimiter=limit=0.95[aout]",
        "-map", "[aout]",
        "-c:a", "aac", "-b:a", "192k",
        str(out_file),
    ]

    res = _run_cmd(cmd, timeout=60)
    if res.returncode != 0 or not out_file.is_file() or out_file.stat().st_size == 0:
        logger.warning("FFmpeg ducking mix failed (%d): %s. Falling back to voice only.", res.returncode, res.stderr)
        cmd_fb = [
            ffmpeg_bin, "-y", "-loglevel", "error",
            "-i", str(Path(commentary_audio_path).resolve()),
            "-ac", "2", "-ar", "48000",
            "-c:a", "aac", "-b:a", "192k",
            str(out_file),
        ]
        res_fb = _run_cmd(cmd_fb)
        if res_fb.returncode != 0 or not out_file.is_file() or out_file.stat().st_size == 0:
            return str(Path(gameplay_audio_path).resolve())

    return str(out_file)


async def generate_transformative_commentary(
    clip_title: str,
    clip_transcript: str,
    clip_duration_sec: float,
    video_title: str,
    gameplay_audio_path: str,
    output_dir: str,
    clip_id: str,
    voice: str = "en-US-GuyNeural",
    script_override: Optional[str] = None,
    use_kokoro: bool = True,
) -> CommentaryResult:
    """
    Orchestrates transformative commentary:
      1. Generates voiceover script via Gemini (or uses manual script override).
      2. Synthesizes voiceover safely using isolated edge-tts worker.
      3. Mixes audio ducking original gameplay to -18 dB.
      4. Transcribes the new commentary to produce word-level timestamps.
    """
    from app.db.models import SAFE_VOICE_RE, validate_safe_id

    clip_id = validate_safe_id(clip_id, "clip_id")
    if not SAFE_VOICE_RE.match((voice or "").strip()):
        raise ValueError("Invalid commentary voice identifier")

    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Script Generation
    if script_override and script_override.strip():
        script_text = script_override.strip()
    else:
        try:
            script_text = await run_commentary_api(
                clip_title=clip_title,
                clip_transcript=clip_transcript,
                clip_duration_sec=clip_duration_sec,
                video_title=video_title,
            )
        except Exception as exc:
            logger.warning("Gemini commentary generation failed: %s. Using context-aware fallback script.", exc)
            safe_clip = (clip_title or "Watch what happens right here").strip()
            safe_video = (video_title or "this highlight").strip()
            script_text = (
                f"{safe_clip}! Notice the detail inside {safe_video} right here — "
                f"most viewers completely miss this moment before the big payoff!"
            )

    voice_audio = str(out_dir / f"{clip_id}_commentary_voice.wav")
    mixed_audio = str(out_dir / f"{clip_id}_commentary_mixed.m4a")

    loop = asyncio.get_running_loop()

    # 2. Isolated speech synthesis (Kokoro-ONNX primary when weights exist, else edge-tts)
    from functools import partial

    synth_fn = partial(
        synthesize_speech_isolated_sync,
        script_text,
        voice_audio,
        voice,
        "+10%",
        "+0Hz",
        use_kokoro=use_kokoro,
    )
    await loop.run_in_executor(None, synth_fn)

    # 3. Audio ducking mix
    await loop.run_in_executor(
        None,
        mix_commentary_with_gameplay_sync,
        voice_audio,
        gameplay_audio_path,
        mixed_audio,
        -18.0,
    )

    # 4. Transcribe commentary voiceover with Whisper for exact subtitle sync
    from app.core.transcriber import transcribe_audio
    commentary_segments = await transcribe_audio(voice_audio)

    # Get actual synthesized duration
    duration_sec = clip_duration_sec
    if commentary_segments:
        duration_sec = max(clip_duration_sec, commentary_segments[-1].end)

    return CommentaryResult(
        script_text=script_text,
        voice_audio_path=voice_audio,
        mixed_audio_path=mixed_audio,
        duration_sec=duration_sec,
        segments=commentary_segments,
    )
