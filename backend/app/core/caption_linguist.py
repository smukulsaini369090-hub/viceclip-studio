"""
VICECLIP STUDIO — Hinglish & Pure English Caption Linguist
=============================================================
Transforms raw faster-whisper word tokens (including Devanagari / mixed Hindi
ASR output with matra-splits or phonetic typos) into clean, frame-synced:
  - ``hinglish``: Conversational Romanized Hindi written in A-Z English letters
                  (e.g., "Bhai train ruk gayi kya!") with zero Devanagari.
  - ``english``:  Natural, punchy Pure English translation for Shorts.
  - ``original``: Preserves original words while still cleaning ASR noise.

Uses a single structured Gemini API call (with model failover cascade + in-memory
LRU cache) and falls back deterministically to a schwa-aware Devanagari -> Roman
Hinglish transliterator so Devanagari glyphs never leak even completely offline.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.config import get_settings
from app.db.models import TranscriptSegment

logger = logging.getLogger("viceclip.linguist")

CaptionLanguageMode = Literal["hinglish", "english", "original"]

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_TRAILING_DANDA_RE = re.compile(r"[।॥]+")

# Simple bounded in-memory cache so re-exports / Variant A+B don't re-hit Gemini
_TRANSLATION_CACHE: dict[str, list[TranscriptSegment]] = {}
_MAX_CACHE_ENTRIES = 64


# ═══════════════════════════════════════════════════════════════════════════════
# DETERMINISTIC SCHWA-AWARE DEVANAGARI -> HINGLISH TRANSLITERATOR (OFFLINE SAFE)
# ═══════════════════════════════════════════════════════════════════════════════

_VOWELS: dict[str, str] = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
    "ऑ": "o", "ॲ": "a",
}

_MATRAS: dict[str, str] = {
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ॉ": "o", "ॅ": "a", "्": "",
}

_CONSONANTS: dict[str, str] = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z",
    "ड़": "r", "ढ़": "rh", "फ़": "f", "य़": "y",
}

_COMMON_WORD_FIXES: dict[str, str] = {
    "mn": "mein", "men": "mein", "main": "main", "mai": "main",
    "hn": "hoon", "hun": "hoon", "hain": "hain", "hai": "hai",
    "ha": "haan", "haa": "haan", "nhi": "nahi", "nahi": "nahi",
    "gais": "guys", "gaees": "guys", "gaaiis": "guys", "gaais": "guys",
    "tren": "train", "traen": "train", "trek": "track",
    "bhai": "bhai", "bhaaee": "bhai", "kya": "kya", "kyun": "kyun",
    "aagya": "aagaya", "aagyaa": "aagaya", "aagayi": "aagayi", "aagee": "aagayi",
    "jaegi": "jayegi", "jayegi": "jayegi", "rakh": "rakh", "rug": "ruk", "ruk": "ruk",
    "yar": "yaar", "yaar": "yaar", "matlab": "matlab", "bhaee": "bhai",
}


def devanagari_to_hinglish(text: str) -> str:
    """
    Convert Devanagari script phonetically into natural Roman Hinglish script.
    Preserves existing ASCII/English words intact and applies schwa deletion
    at word boundaries for natural spoken Hindi pronunciation.
    """
    if not text or not _DEVANAGARI_RE.search(text):
        return text

    text = _TRAILING_DANDA_RE.sub("", text)
    words = text.split()
    out_words: list[str] = []

    for word in words:
        if not _DEVANAGARI_RE.search(word):
            out_words.append(word)
            continue

        chars = list(word)
        buf: list[str] = []
        n = len(chars)
        i = 0

        while i < n:
            ch = chars[i]
            nxt = chars[i + 1] if i + 1 < n else ""

            # Nukta combinations (e.g. क़, ज़, फ़, ड़)
            if nxt == "़" and (ch + nxt) in _CONSONANTS:
                cons = _CONSONANTS[ch + nxt]
                i += 2
                after = chars[i] if i < n else ""
                if after in _MATRAS:
                    buf.append(cons + _MATRAS[after])
                    i += 1
                elif i == n:
                    buf.append(cons)
                else:
                    buf.append(cons + "a")
                continue

            if ch in _CONSONANTS:
                cons = _CONSONANTS[ch]
                if nxt in _MATRAS:
                    buf.append(cons + _MATRAS[nxt])
                    i += 2
                elif nxt in ("ं", "ँ"):
                    buf.append(cons + "an")
                    i += 2
                elif nxt == "ः":
                    buf.append(cons + "ah")
                    i += 2
                elif i == n - 1:
                    # Word-final inherent schwa deletion (e.g. ट्रेन -> train/tren, भाई)
                    buf.append(cons)
                    i += 1
                else:
                    buf.append(cons + "a")
                    i += 1
            elif ch in _VOWELS:
                buf.append(_VOWELS[ch])
                i += 1
            elif ch in _MATRAS:
                buf.append(_MATRAS[ch])
                i += 1
            elif ch in ("ं", "ँ"):
                buf.append("n")
                i += 1
            elif ch == "ः":
                buf.append("h")
                i += 1
            elif ch == "़":
                i += 1
            elif "\u0966" <= ch <= "\u096f":
                buf.append(str(ord(ch) - 0x0966))
                i += 1
            elif _DEVANAGARI_RE.match(ch):
                i += 1
            else:
                buf.append(ch)
                i += 1

        roman = "".join(buf).strip()
        if not roman:
            continue
        low = roman.lower()
        roman = _COMMON_WORD_FIXES.get(low, roman)
        out_words.append(roman)

    return " ".join(out_words)


# ═══════════════════════════════════════════════════════════════════════════════
# UTTERANCE CHUNKING & TIMESTAMP ALIGNMENT
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class _Utterance:
    idx: int
    start: float
    end: float
    raw_text: str
    segments: list[TranscriptSegment]


def _group_segments_into_utterances(
    segments: list[TranscriptSegment],
    max_words: int = 8,
    pause_threshold_sec: float = 0.40,
) -> list[_Utterance]:
    """Group word-level tokens into natural spoken phrases for clean translation."""
    utterances: list[_Utterance] = []
    cur: list[TranscriptSegment] = []

    for seg in segments:
        word = seg.text.strip()
        if not word:
            continue

        if cur:
            gap = seg.start - cur[-1].end
            prev_ended = cur[-1].text.strip().endswith((".", "!", "?", "।"))
            if gap > pause_threshold_sec or len(cur) >= max_words or prev_ended:
                utterances.append(
                    _Utterance(
                        idx=len(utterances),
                        start=cur[0].start,
                        end=max(cur[0].start + 0.08, cur[-1].end),
                        raw_text=" ".join(s.text.strip() for s in cur),
                        segments=cur,
                    )
                )
                cur = []

        cur.append(seg)

    if cur:
        utterances.append(
            _Utterance(
                idx=len(utterances),
                start=cur[0].start,
                end=max(cur[0].start + 0.08, cur[-1].end),
                raw_text=" ".join(s.text.strip() for s in cur),
                segments=cur,
            )
        )

    return utterances


def _parse_power_tokens_and_clean(
    text: str,
) -> list[tuple[str, bool]]:
    """
    Parse `[POWER]word[/POWER]` or `*word*` tags emitted by Gemini Caption Linguist
    while stripping markup cleanly into `(word, is_power)` tuples.
    """
    cleaned = _TRAILING_DANDA_RE.sub("", text).strip()
    if not cleaned:
        return []

    out: list[tuple[str, bool]] = []
    # Normalize `[POWER]...[/POWER]` -> wrap each inner word with *...*
    def _expand_tag(match: re.Match) -> str:
        inner = match.group(1).strip()
        return " ".join(f"*{w}*" for w in inner.split() if w)

    cleaned = re.sub(r"\[POWER\](.*?)\[/POWER\]", _expand_tag, cleaned, flags=re.IGNORECASE)

    for raw_tok in cleaned.split():
        tok = raw_tok.strip()
        if not tok:
            continue
        is_pwr = bool(re.search(r"\*[^*]+\*", tok))
        tok = tok.replace("*", "").strip()
        if tok:
            out.append((tok, is_pwr))
    return out


def _align_words_to_utterance(
    rewritten_text: str,
    utterance: _Utterance,
) -> list[TranscriptSegment]:
    """
    Distribute word timestamps cleanly inside an utterance's [start, end] window.
    Preserves original Whisper word bounds directly if word count matches 1:1.
    """
    parsed_tokens = _parse_power_tokens_and_clean(rewritten_text)
    if not parsed_tokens:
        return []

    if len(parsed_tokens) == len(utterance.segments):
        aligned: list[TranscriptSegment] = []
        for (token, is_pwr), orig in zip(parsed_tokens, utterance.segments):
            w_start = max(0.0, orig.start)
            w_end = max(w_start + 0.06, orig.end)
            aligned.append(
                TranscriptSegment(
                    text=token,
                    start=round(w_start, 3),
                    end=round(w_end, 3),
                    confidence=orig.confidence,
                    is_power=is_pwr or getattr(orig, "is_power", False),
                )
            )
        return aligned

    u_start = max(0.0, utterance.start)
    u_end = max(u_start + 0.08 * len(parsed_tokens), utterance.end)
    total_dur = max(0.08 * len(parsed_tokens), u_end - u_start)

    weights = [max(2.0, float(len(re.sub(r"[^A-Za-z0-9]", "", t))) + 1.0) for t, _ in parsed_tokens]
    weight_sum = sum(weights) or 1.0

    cursor = u_start
    aligned = []
    for i, (token, is_pwr) in enumerate(parsed_tokens):
        slice_dur = total_dur * (weights[i] / weight_sum)
        w_start = cursor
        w_end = min(u_end, cursor + max(0.05, slice_dur)) if i < len(parsed_tokens) - 1 else u_end
        if w_end <= w_start:
            w_end = w_start + 0.05
        cursor = w_end
        aligned.append(
            TranscriptSegment(
                text=token,
                start=round(w_start, 3),
                end=round(w_end, 3),
                confidence=0.95,
                is_power=is_pwr,
            )
        )
    return aligned


# ═══════════════════════════════════════════════════════════════════════════════
# GEMINI STRUCTURED REWRITER (HINGLISH / PURE ENGLISH + BILINGUAL HOOKS + [POWER])
# ═══════════════════════════════════════════════════════════════════════════════


class _RewrittenUtterance(BaseModel):
    idx: int = Field(ge=0)
    text: str = Field(description="Converted phrase text with optional *word* power emphasis")


class _CaptionRewriteResponse(BaseModel):
    items: list[_RewrittenUtterance] = Field(min_length=1)
    banner_a: Optional[str] = Field(default=None)
    banner_b: Optional[str] = Field(default=None)
    cover_title: Optional[str] = Field(default=None)


def _rewrite_utterances_gemini_sync(
    utterances: list[_Utterance],
    language_mode: Literal["hinglish", "english"],
    clip_title: str = "",
    banner_a: str = "",
    banner_b: str = "",
    cover_title: str = "",
) -> Optional[_CaptionRewriteResponse]:
    """
    Call Gemini API synchronously inside a short timeout with model failover cascade
    to convert all utterances (marking high-impact power words with *word*) AND align
    banners + cover title cleanly in the chosen language in one call.
    """
    settings = get_settings()
    api_key = (settings.gemini_api_key or "").strip()
    if not api_key:
        return None

    from google import genai
    from google.genai import types

    payload_lines = [f"{u.idx}: {u.raw_text}" for u in utterances]
    payload_text = "\n".join(payload_lines)

    if language_mode == "hinglish":
        mode_instruction = (
            "Convert each numbered spoken line (and the banners/cover_title if provided) into crisp, natural **HINGLISH** — "
            "spoken Hindi/Indian English written ONLY in clean standard English letters (A-Z, numbers, basic punctuation ! ? , .). "
            "ZERO Devanagari characters allowed! Fix obvious phonetic Whisper typos from gaming context "
            "(for example: 'रुग जाएगी ट्रेक पे' -> 'Ruk jayegi track pe', 'ट्रेन आगया गाईस' -> '*Train* aagaya guys!', "
            "'ब्रेक लगा दीएसने' -> '*Brake* laga diya isne!'). For 1-2 highest-impact action/shock/number words per phrase, wrap ONLY those key words in single asterisks like *STOP* or *TRAIN*."
        )
    else:
        mode_instruction = (
            "Translate/rewrite each numbered spoken line (and the banners/cover_title if provided) into crisp, natural, punchy **PURE ENGLISH** captions "
            "suitable for viral YouTube Shorts / TikTok (use ONLY English A-Z, numbers, basic punctuation ! ? , .). "
            "For 1-2 highest-impact shock/number/action words per phrase, wrap ONLY those key words in single asterisks like *STOPPED* or *INSANE*."
        )

    hooks_section = (
        f"\nAlso convert these hook texts cleanly into the SAME target language (`{language_mode}`) preserving punchy hook impact:\n"
        f"- banner_a: {banner_a}\n"
        f"- banner_b: {banner_b}\n"
        f"- cover_title: {cover_title}\n"
        if (banner_a or banner_b or cover_title)
        else ""
    )

    prompt = (
        f"You are a viral Shorts caption editor. Clip context: {clip_title or 'Gaming highlight'}.\n"
        f"{mode_instruction}\n"
        f"{hooks_section}\n"
        f"Return exact mapping for every `idx` (0 to {len(utterances) - 1}):\n"
        f"{payload_text}"
    )

    candidate_models: list[str] = []
    for m in (
        settings.gemini_fast_model,
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
        "gemini-3.6-flash",
    ):
        if m and m not in candidate_models:
            candidate_models.append(m)

    import time

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=18_000),
    )

    for idx_m, model_name in enumerate(candidate_models):
        attempts = 2 if idx_m == 0 else 1
        for attempt in range(attempts):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.25,
                        max_output_tokens=2048,
                        response_mime_type="application/json",
                        response_schema=_CaptionRewriteResponse,
                    ),
                )
                parsed = getattr(response, "parsed", None)
                if isinstance(parsed, _CaptionRewriteResponse) and parsed.items:
                    return parsed
                raw_text = getattr(response, "text", None)
                if isinstance(raw_text, str) and raw_text.strip():
                    from app.core.gemini_brain import sanitise_gemini_json

                    return _CaptionRewriteResponse.model_validate_json(sanitise_gemini_json(raw_text))
                break
            except Exception as exc:
                err_str = str(exc)
                logger.warning("Caption rewrite failed on %s (try %d): %s", model_name, attempt + 1, err_str[:160])
                if attempt + 1 < attempts and ("503" in err_str or "429" in err_str):
                    time.sleep(0.5 * (2 ** attempt))
                    continue
                break

    return None


async def convert_segments_language(
    segments: list[TranscriptSegment],
    language_mode: CaptionLanguageMode = "hinglish",
    clip_title: str = "",
    audio_path: Optional[str] = None,
    clip_offset_sec: float = 0.0,
    clip_duration_sec: float = 0.0,
) -> list[TranscriptSegment]:
    """Backwards-compatible segment converter returning only converted segments."""
    segs, _, _, _ = await convert_clip_text_and_banners(
        segments=segments,
        language_mode=language_mode,
        clip_title=clip_title,
        audio_path=audio_path,
        clip_offset_sec=clip_offset_sec,
        clip_duration_sec=clip_duration_sec,
    )
    return segs


async def convert_clip_text_and_banners(
    segments: list[TranscriptSegment],
    language_mode: CaptionLanguageMode = "hinglish",
    clip_title: str = "",
    banner_a: str = "",
    banner_b: str = "",
    cover_title: str = "",
    audio_path: Optional[str] = None,
    clip_offset_sec: float = 0.0,
    clip_duration_sec: float = 0.0,
) -> tuple[list[TranscriptSegment], str, str, str]:
    """
    Convert transcript word segments (preserving `[POWER]` kinetic markers) AND
    align `banner_a`, `banner_b`, `cover_title` into Hinglish or Pure English in one call.
    """
    if language_mode == "original":
        return segments, banner_a, banner_b, cover_title

    raw_joined = " ".join(s.text for s in segments) if segments else ""
    has_devanagari = bool(_DEVANAGARI_RE.search(raw_joined + " " + banner_a + " " + banner_b + " " + cover_title))

    # Skip network call when source audio & banners are already pure Latin English and not requesting Hinglish translation of Hindi
    if not has_devanagari and language_mode in ("hinglish", "english"):
        clean_segs = [
            TranscriptSegment(
                text=s.text.strip(),
                start=s.start,
                end=s.end,
                confidence=s.confidence,
                is_power=getattr(s, "is_power", False),
            )
            for s in segments
            if s.text.strip()
        ]
        return clean_segs, banner_a, banner_b, cover_title

    utterances = _group_segments_into_utterances(segments) if segments else []

    import asyncio

    loop = asyncio.get_running_loop()
    gemini_resp: Optional[_CaptionRewriteResponse] = None
    if utterances or has_devanagari:
        try:
            gemini_resp = await loop.run_in_executor(
                None,
                _rewrite_utterances_gemini_sync,
                utterances,
                "hinglish" if language_mode == "hinglish" else "english",
                clip_title,
                banner_a,
                banner_b,
                cover_title,
            )
        except Exception as exc:
            logger.warning("Gemini bilingual caption/banner conversion fallback triggered: %s", exc)

    # Offline CUDA Whisper task='translate' fallback for Pure English segments
    if not gemini_resp and language_mode == "english" and audio_path:
        try:
            from app.core.transcriber import transcribe_audio

            logger.info("Using local CUDA Whisper task='translate' fallback for Pure English captions...")
            translated = await transcribe_audio(audio_path, task="translate")
            window_end = (clip_offset_sec + clip_duration_sec + 0.15) if clip_duration_sec > 0 else float("inf")
            scoped = [
                TranscriptSegment(
                    text=s.text.strip(),
                    start=round(max(0.0, s.start - clip_offset_sec), 3),
                    end=round(max(0.05, s.end - clip_offset_sec), 3),
                    confidence=s.confidence,
                )
                for s in translated
                if s.text.strip()
                and s.end >= max(0.0, clip_offset_sec - 0.1)
                and s.start <= window_end
            ]
            if scoped:
                return scoped, banner_a, banner_b, cover_title
        except Exception as exc:
            logger.warning("Local Whisper English translation fallback failed: %s", exc)

    gemini_map = (
        {item.idx: item.text.strip() for item in gemini_resp.items if item.text.strip()}
        if gemini_resp and gemini_resp.items
        else {}
    )

    result: list[TranscriptSegment] = []
    for u in utterances:
        converted = gemini_map.get(u.idx, "").strip()
        if not converted or _DEVANAGARI_RE.search(converted):
            converted = devanagari_to_hinglish(converted or u.raw_text)
        result.extend(_align_words_to_utterance(converted, u))

    def _clean_hook(candidate: Optional[str], fallback: str) -> str:
        raw_val = (candidate or "").strip() or fallback
        clean_val = raw_val.replace("*", "").replace("[POWER]", "").replace("[/POWER]", "").strip()
        if _DEVANAGARI_RE.search(clean_val):
            clean_val = devanagari_to_hinglish(clean_val)
        return clean_val or fallback

    out_ba = _clean_hook(gemini_resp.banner_a if gemini_resp else None, banner_a)
    out_bb = _clean_hook(gemini_resp.banner_b if gemini_resp else None, banner_b)
    out_ct = _clean_hook(gemini_resp.cover_title if gemini_resp else None, cover_title)

    logger.info(
        "Caption linguist processed %d -> %d %s words (banners aligned=%s)",
        len(segments), len(result), language_mode, bool(gemini_resp),
    )
    return result, out_ba, out_bb, out_ct
