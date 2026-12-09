"""
VICECLIP STUDIO — Kinetic Viral ASS Subtitles & Top Hook Banner  (Pass 4 Stage E)
===================================================================================
Generates top-performing OpusClip / Hormozi / Submagic style .ass subtitles for
1080x1920 YouTube Shorts:
  1. Three crisp creator-tested styles:
     - `vice_city_neon` ("Opus Pop"): Pure white bold Arial Black + electric Volt
       Yellow / Neon Cyan active-word kinetic bounce and thick 8px obsidian stroke.
     - `rockstar_bold` ("Hormozi Slam"): Heavy Impact + Neon Green / Gold alternating
       power highlights and 9px stroke + deep shadow.
     - `clean_minimal` ("Submagic Pill"): Crisp Segoe UI Bold inside a translucent
       dark pill backdrop (BorderStyle=3) with vibrant cyan active highlights.
  2. Smart Phrase Chunking (1-3 punchy words / <=18 chars per burst, pause-aware)
     with smooth `\t()` kinetic bounce on every active spoken word and zero `{\r}` bugs.
  3. Safe-zone calibrated `MarginV=470` so captions stay clear of Shorts/TikTok UI.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from app.db.models import TranscriptSegment

logger = logging.getLogger("viceclip.captions")


@dataclass
class CaptionTheme:
    """Styling parameters for viral ASS subtitle render."""

    name: str
    font_name: str
    font_size: int
    primary_color: str       # ASS format &HAABBGGRR
    highlight_color: str     # Primary active-word color
    secondary_highlight: str # Alternating emphasis color
    outline_color: str       # Outline color (or box fill when border_style=3)
    back_color: str          # Shadow color
    border_style: int        # 1 = outline+shadow, 3 = pill box background
    outline_width: int
    shadow_depth: int
    bold: int
    banner_bg_color: str     # ASS Box fill color (&HAABBGGRR)
    banner_text_color: str


# ASS Color Format: &H<Alpha><Blue><Green><Red> (Hex)
# Pure White      #FFFFFF -> &H00FFFFFF
# Volt Yellow     #FFEA00 -> &H0000EAFF
# Neon Green      #39FF54 -> &H0054FF39
# Electric Cyan   #00F0FF -> &H00FFF000
# Hot Pink        #FF2E93 -> &H00932EFF
THEMES: dict[str, CaptionTheme] = {
    "vice_city_neon": CaptionTheme(
        name="Vice City Neon",
        font_name="Arial Black",
        font_size=74,
        primary_color="&H00FFFFFF",        # Pure Crisp White base
        highlight_color="&H0000EAFF",      # Electric Volt Gold active word
        secondary_highlight="&H00FFF000",  # Electric Cyan accent on emphasis
        outline_color="&H00000000",        # Thick Obsidian Stroke
        back_color="&H90000000",           # Deep drop shadow
        border_style=1,
        outline_width=8,
        shadow_depth=5,
        bold=1,
        banner_bg_color="&H280B0D12",      # Frosted dark pill
        banner_text_color="&H0000EAFF",    # Electric Volt Gold text
    ),
    "rockstar_bold": CaptionTheme(
        name="Rockstar Bold",
        font_name="Impact",
        font_size=82,
        primary_color="&H00FFFFFF",        # Pure Crisp White base
        highlight_color="&H0054FF39",      # Hormozi Neon Green active word
        secondary_highlight="&H0000E5FF",  # Alternating Power Yellow
        outline_color="&H00000000",        # Extra-heavy Black Outline
        back_color="&H99000000",
        border_style=1,
        outline_width=9,
        shadow_depth=6,
        bold=1,
        banner_bg_color="&H20000000",
        banner_text_color="&H0054FF39",
    ),
    "clean_minimal": CaptionTheme(
        name="Clean Minimal",
        font_name="Segoe UI",
        font_size=66,
        primary_color="&H00FFFFFF",        # Crisp White
        highlight_color="&H00FFF000",      # Cyan Pop
        secondary_highlight="&H0000EAFF",  # Gold Pop
        outline_color="&H38101218",        # Translucent Dark Matte Pill Box (BorderStyle=3)
        back_color="&H70000000",
        border_style=3,
        outline_width=14,
        shadow_depth=3,
        bold=1,
        banner_bg_color="&H38101218",
        banner_text_color="&H00FFFFFF",
    ),
}


_POWER_WORDS_RE = re.compile(
    r"(?:\d+|%|\$|!|\?|^(?:WAIT|STOP|STOPPED|NEVER|ACTUALLY|SECRET|INSANE|CRAZY|OMG|BRO|BHAI|RUK|PAKKA|TRAIN|DEAD|KILL|WTF|LOOK|WATCH|BOOM|FIRST|MILLION|REAL|HUGE|FINAL|WARNING|SHOCKING)$)"
)


def _is_power_word(upper_word: str) -> bool:
    """Detect numbers, exclamation/question emphasis, and high-retention hype tokens."""
    stripped = upper_word.strip(".,'\"()[]")
    return bool(_POWER_WORDS_RE.search(stripped)) or upper_word.endswith(("!", "?"))


def _escape_ass_text(text: str) -> str:
    """Escape ASS control braces and line breaks so raw transcript words never corrupt styles."""
    return (
        text.replace("{", "(")
        .replace("}", ")")
        .replace("\\", "")
        .replace("\r", " ")
        .replace("\n", " ")
        .strip()
    )


def _wrap_banner_lines(text: str, max_chars_per_line: int = 24) -> str:
    """Wrap hook banner text cleanly into at most two balanced ASS lines using \\N."""
    words = text.split()
    if len(text) <= max_chars_per_line or len(words) <= 2:
        return text

    lines: list[str] = []
    cur: list[str] = []
    for w in words:
        candidate = " ".join(cur + [w])
        if cur and len(candidate) > max_chars_per_line and len(lines) == 0:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return r"\N".join(lines[:2])


def _format_ass_time(seconds: float) -> str:
    """Format seconds into ASS timestamp: H:MM:SS.cs"""
    seconds = max(0.0, seconds)
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    csecs = int(round((seconds - int(seconds)) * 100))
    if csecs >= 100:
        csecs = 99
    return f"{hrs}:{mins:02d}:{secs:02d}.{csecs:02d}"


def _build_viral_phrases(
    segments: list[TranscriptSegment],
    words_per_phrase: int = 3,
    max_phrase_chars: int = 18,
    pause_gap_sec: float = 0.32,
) -> list[list[TranscriptSegment]]:
    """
    Split word-level segments into crisp 1-3 word visual bursts (OpusClip/Hormozi rhythm).
    Respects character width limits, punctuation pauses, and natural audio gaps.
    """
    phrases: list[list[TranscriptSegment]] = []
    current_phrase: list[TranscriptSegment] = []
    current_chars = 0

    for seg in segments:
        cleaned = _escape_ass_text(seg.text)
        if not cleaned:
            continue

        if current_phrase:
            prev = current_phrase[-1]
            gap = seg.start - prev.end
            projected_chars = current_chars + 1 + len(cleaned)
            if (
                gap > pause_gap_sec
                or len(current_phrase) >= words_per_phrase
                or projected_chars > max_phrase_chars
            ):
                phrases.append(current_phrase)
                current_phrase = []
                current_chars = 0

        current_phrase.append(seg)
        current_chars += (1 if current_chars > 0 else 0) + len(cleaned)

        if cleaned.endswith((".", "!", "?", "।")):
            phrases.append(current_phrase)
            current_phrase = []
            current_chars = 0

    if current_phrase:
        phrases.append(current_phrase)

    return phrases


def generate_ass_file(
    segments: list[TranscriptSegment],
    output_ass_path: str,
    top_banner_text: str = "",
    theme_name: str = "vice_city_neon",
    canvas_width: int = 1080,
    canvas_height: int = 1920,
    words_per_phrase: int = 3,
    is_split_screen: bool = False,
) -> str:
    """
    Assembles a complete, studio-grade OpusClip/Hormozi .ass subtitle script.
    """
    theme = THEMES.get(theme_name, THEMES["vice_city_neon"])
    out_file = Path(output_ass_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    banner_margin_v = 626 if is_split_screen else 190

    header = f"""[Script Info]
Title: ViceClip Studio Kinetic Subtitles
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709
PlayResX: {canvas_width}
PlayResY: {canvas_height}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{theme.font_name},{theme.font_size},{theme.primary_color},&H000000FF,{theme.outline_color},{theme.back_color},{theme.bold},0,0,0,100,100,1,0,{theme.border_style},{theme.outline_width},{theme.shadow_depth},2,70,70,470,1
Style: TopBanner,Arial Black,46,{theme.banner_text_color},&H000000FF,{theme.banner_bg_color},&H80000000,1,0,0,0,100,100,1,0,3,14,4,8,60,60,{banner_margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    events: list[str] = []

    # 1. 3-Second Top Curiosity Banner (sleek pill box in upper safe zone)
    if top_banner_text and top_banner_text.strip():
        banner_clean = _escape_ass_text(top_banner_text).upper()
        banner_wrapped = _wrap_banner_lines(banner_clean, max_chars_per_line=24)
        banner_event = (
            f"Dialogue: 1,0:00:00.00,0:00:03.00,TopBanner,,0,0,0,,"
            f"{{\\fad(120,160)\\fscx88\\fscy88\\t(0,150,\\fscx100\\fscy100)}}{banner_wrapped}"
        )
        events.append(banner_event)

    # 2. Kinetic Phrase Bursts with Non-Overlapping Word-Pop Highlighting
    if segments:
        phrases = _build_viral_phrases(segments, words_per_phrase=words_per_phrase)
        flat_words = [w for p in phrases for w in p]
        word_cursor = 0

        for phrase_idx, phrase in enumerate(phrases):
            if not phrase:
                continue

            # Alternate accent color cleanly on punch words / phrases for visual rhythm
            phrase_highlight = (
                theme.highlight_color if phrase_idx % 2 == 0 else theme.secondary_highlight
            )

            for i, target_word in enumerate(phrase):
                next_word_start = (
                    flat_words[word_cursor + 1].start
                    if word_cursor + 1 < len(flat_words)
                    else target_word.end + 0.12
                )
                w_start_sec = max(0.0, target_word.start)
                w_end_sec = min(
                    max(w_start_sec + 0.04, target_word.end),
                    max(w_start_sec + 0.04, next_word_start),
                )
                w_start = _format_ass_time(w_start_sec)
                w_end = _format_ass_time(w_end_sec)
                word_cursor += 1

                # Subtle punch-in bounce only when a new phrase chunk appears
                line_prefix = (
                    r"{\fscx92\fscy92\t(0,60,\fscx100\fscy100)}" if i == 0 else ""
                )

                text_parts: list[str] = []
                for j, word_seg in enumerate(phrase):
                    word_str = _escape_ass_text(word_seg.text).upper()
                    if word_str.startswith("-") and len(word_str) > 1 and word_str[1].isalpha():
                        word_str = word_str.lstrip("-")
                    if not word_str:
                        continue
                    if i == j:
                        is_pwr = bool(getattr(word_seg, "is_power", False)) or _is_power_word(word_str)
                        active_col = theme.secondary_highlight if is_pwr else phrase_highlight
                        peak_scale = 126 if is_pwr else 118
                        hold_scale = 112 if is_pwr else 108
                        # Tier-3 kinetic flair: subtle tilt bounce on AI/NLP [POWER] impact words
                        tilt_tag = (
                            f"\\frz{('-2' if word_cursor % 2 == 1 else '2')}\\t(65,160,\\frz0)"
                            if is_pwr
                            else ""
                        )
                        tilt_reset = "\\frz0" if is_pwr else ""
                        text_parts.append(
                            f"{{\\c{active_col}\\fscx105\\fscy105"
                            f"\\t(0,65,\\fscx{peak_scale}\\fscy{peak_scale})"
                            f"\\t(65,160,\\fscx{hold_scale}\\fscy{hold_scale}){tilt_tag}}}"
                            f"{word_str}{{\\c{theme.primary_color}\\fscx100\\fscy100{tilt_reset}}}"
                        )
                    else:
                        text_parts.append(f"{{\\c{theme.primary_color}}}{word_str}")

                if text_parts:
                    rendered_phrase = line_prefix + " ".join(text_parts)
                    events.append(f"Dialogue: 0,{w_start},{w_end},Default,,0,0,0,,{rendered_phrase}")

    with open(out_file, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")

    logger.info(
        "Generated kinetic ASS captions at %s (%d events, theme=%s)",
        out_file.name,
        len(events),
        theme_name,
    )
    return str(out_file)
