"""
VICECLIP STUDIO — Pydantic v2 Data Models
===========================================
Strongly-typed schemas for:
  • API request / response payloads
  • Gemini Viral Brain input → output validation
  • 4-Vector Virality Scorecard
  • Pipeline telemetry SSE events
  • System hardware status
"""

from __future__ import annotations

import json
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SAFE_VOICE_RE = re.compile(r"^[A-Za-z0-9_-]{2,64}$")
SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{2,128}$")


def validate_safe_id(value: str, field_name: str = "identifier") -> str:
    """Enforce single-segment alphanumeric/dash/underscore identifiers to prevent path traversal."""
    cleaned = (value or "").strip()
    if not SAFE_ID_RE.match(cleaned):
        raise ValueError(f"Invalid {field_name}: must match ^[A-Za-z0-9_-]{{1,64}}$")
    return cleaned


# ═══════════════════════════════════════════════════════════════════════════════
# VIRALITY SCORECARD
# ═══════════════════════════════════════════════════════════════════════════════


class ViralityScorecard(BaseModel):
    """4-Vector virality scoring (each axis 0–100)."""

    three_second_visual_hook: float = Field(
        default=0, ge=0, le=100,
        description="Strength of the opening 3-second visual hook",
    )
    replay_loop_factor: float = Field(
        default=0, ge=0, le=100,
        description="How well the ending loops seamlessly into the opening",
    )
    debate_comment_bait_potential: float = Field(
        default=0, ge=0, le=100,
        description="Likelihood of sparking comments / debate / saves",
    )
    payoff_speed: float = Field(
        default=0, ge=0, le=100,
        description="How quickly the clip delivers its payoff",
    )

    @property
    def weighted_overall(self) -> float:
        """Weighted composite score (0–100)."""
        return round(
            self.three_second_visual_hook * 0.30
            + self.replay_loop_factor * 0.25
            + self.debate_comment_bait_potential * 0.25
            + self.payoff_speed * 0.20,
            1,
        )


# ═══════════════════════════════════════════════════════════════════════════════
# UPLOAD KIT
# ═══════════════════════════════════════════════════════════════════════════════


class UploadKit(BaseModel):
    """YouTube Shorts upload metadata for one clip."""

    titles: list[str] = Field(
        default_factory=lambda: ["", "", ""],
        min_length=1,
        max_length=5,
        description="3 viral title options",
    )
    hashtags: list[str] = Field(default_factory=list)
    pinned_comment: str = Field(default="", description="Debate-sparking pinned comment")
    best_cover_timestamp_sec: float = Field(default=0, ge=0)


# ═══════════════════════════════════════════════════════════════════════════════
# CLIP CANDIDATE (Gemini output schema)
# ═══════════════════════════════════════════════════════════════════════════════


class ClipCandidate(BaseModel):
    """A single clip candidate from the Viral Brain."""

    clip_id: str = Field(description="Unique clip identifier")
    title_hook: str = Field(description="Punchy hook title for the clip")
    start_sec: float = Field(ge=0, description="Clip start in seconds")
    end_sec: float = Field(ge=0, description="Clip end in seconds")
    virality: ViralityScorecard = Field(default_factory=ViralityScorecard)
    top_banner_text_a: str = Field(default="", description="A/B variant A banner")
    top_banner_text_b: str = Field(default="", description="A/B variant B banner")
    needs_easter_egg_zoom: bool = Field(default=False)
    easter_egg_description: str = Field(default="")
    upload_kit: UploadKit = Field(default_factory=UploadKit)

    @property
    def duration_sec(self) -> float:
        return round(self.end_sec - self.start_sec, 1)

    @field_validator("clip_id")
    @classmethod
    def _validate_clip_id(cls, v: str) -> str:
        return validate_safe_id(v, "clip_id")

    @field_validator("end_sec")
    @classmethod
    def _end_after_start(cls, v: float, info: object) -> float:
        data = getattr(info, "data", {})
        start = data.get("start_sec", 0)
        if v <= start:
            raise ValueError(f"end_sec ({v}) must be > start_sec ({start})")
        return v


class ViralBrainResponse(BaseModel):
    """Complete validated response from the Gemini Viral Brain."""

    clips: list[ClipCandidate] = Field(min_length=1, max_length=10)
    analysis_summary: str = Field(default="")
    video_type: str = Field(
        default="gameplay",
        description="gameplay | trailer | breakdown | review",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PASS-1 SIGNAL MODELS
# ═══════════════════════════════════════════════════════════════════════════════


class TranscriptSegment(BaseModel):
    """Word-level transcription segment from faster-whisper."""

    text: str
    start: float
    end: float
    confidence: float = Field(default=0.0, ge=0, le=1)
    is_power: bool = Field(default=False, description="AI/NLP semantic hype/impact emphasis marker")


class AudioSpike(BaseModel):
    """An audio excitement spike detected by librosa."""

    timestamp_sec: float
    db_level: float
    spike_type: str = Field(
        default="generic",
        description="gunshot | explosion | scream | music_hit | generic",
    )


class VisualSpike(BaseModel):
    """A visual action spike detected by opencv optical-flow sampling."""

    timestamp_sec: float
    velocity_score: float
    description: str = Field(default="")


class HeatmapPoint(BaseModel):
    """One segment of the YouTube 'Most Replayed' heatmap."""

    start_sec: float
    end_sec: float
    intensity: float = Field(ge=0, le=1)


class TimestampedComment(BaseModel):
    """A YouTube comment with an extracted ``MM:SS`` timestamp."""

    text: str
    timestamp_sec: float
    likes: int = Field(default=0)


# ═══════════════════════════════════════════════════════════════════════════════
# API REQUEST / RESPONSE PAYLOADS
# ═══════════════════════════════════════════════════════════════════════════════


class RenderSettings(BaseModel):
    """User-configurable per-job render settings."""

    autopilot_pro_edit: bool = Field(
        default=True,
        description="Autonomous Pro Edit 1-click full post-production pipeline",
    )
    enable_demucs: bool = Field(default=False, description="Strip copyrighted music")
    enable_commentary: bool = Field(default=False, description="Transformative commentary via edge-tts")
    enable_easter_egg_zoom: bool = Field(default=True, description="Auto-zoom Easter eggs")
    enable_dead_air_cut: bool = Field(default=True, description="Cut silence > 0.35s")
    enable_dual_hook: bool = Field(default=True, description="A/B hook variant export")
    enable_auto_tracking: bool = Field(default=True, description="Dynamic subject/saliency camera pan tracking")
    enable_micro_zooms: bool = Field(default=True, description="Rhythmic pattern-interrupt micro-zooms & OLED pop")
    enable_audio_mastering: bool = Field(default=True, description="-14 LUFS broadcast voice mastering & retention SFX")
    enable_retention_bar: bool = Field(default=True, description="Dynamic top retention progress bar")
    enable_loop_bridge: bool = Field(default=True, description="Seamless loop-bridge end crossfade")
    enable_music_bed: bool = Field(default=False, description="Sidechain-ducked background synthwave music bed")
    caption_theme: Literal["vice_city_neon", "rockstar_bold", "clean_minimal"] = Field(
        default="vice_city_neon",
        description="vice_city_neon | rockstar_bold | clean_minimal",
    )
    caption_language: Literal["hinglish", "english", "original"] = Field(
        default="hinglish",
        description="Rendered caption language: hinglish (Roman Hindi) | english (Pure English) | original",
    )
    caption_density: Literal["slam_1", "opus_3"] = Field(
        default="opus_3",
        description="Caption phrase pacing: slam_1 (1-word slam) | opus_3 (2-3 word Opus pop)",
    )
    layout_mode: Literal["auto", "split", "pure_916", "blurred"] = Field(
        default="auto",
        description="9:16 vertical composition layout mode",
    )
    manual_gemini_mode: bool = Field(default=False, description="Manual copy-paste Gemini web mode")
    commentary_voice: str = Field(default="en-US-GuyNeural", description="edge-tts voice name")

    @field_validator("commentary_voice")
    @classmethod
    def _validate_voice(cls, v: str) -> str:
        cleaned = (v or "").strip()
        if not SAFE_VOICE_RE.match(cleaned):
            raise ValueError("Invalid commentary_voice identifier")
        return cleaned
    custom_crop: Optional[dict] = Field(default=None, description="Custom 9:16 crop box {x, y, w, h}")
    enable_scene_detect: bool = Field(
        default=True,
        description="Snap clip start/end cleanly to CPU PySceneDetect camera cuts",
    )
    enable_kokoro_tts: bool = Field(
        default=True,
        description="Prefer local offline Kokoro-ONNX voice synthesis with edge-tts fallback",
    )
    enable_whisperx: bool = Field(
        default=False,
        description="Opt-in sequential WhisperX forced word-level caption alignment",
    )


class AnalyzeRequest(BaseModel):
    """Request body to start analysing a YouTube video."""

    url: str = Field(min_length=5, max_length=2048, description="YouTube video URL")
    settings: Optional[RenderSettings] = None


class BatchQueueRequest(BaseModel):
    """Request body to add multiple URLs to the batch watchlist."""

    urls: list[str] = Field(min_length=1, max_length=10)
    settings: Optional[RenderSettings] = None


class ManualGeminiInput(BaseModel):
    """
    User-pasted JSON response from the Gemini Web app.
    The ``parse_clips`` method validates against ViralBrainResponse.
    """

    json_text: str = Field(min_length=2, max_length=500_000, description="Raw JSON pasted from gemini.google.com")

    def parse_clips(self) -> ViralBrainResponse:
        def _reject_non_finite(val: str) -> None:
            raise ValueError(f"Invalid non-finite JSON constant: {val}")

        raw = json.loads(self.json_text, parse_constant=_reject_non_finite)
        return ViralBrainResponse.model_validate(raw)


class TrimAdjustment(BaseModel):
    """Frontend 0.1s precision trim nudge for a clip."""

    clip_id: str
    start_sec: float = Field(ge=0)
    end_sec: float = Field(ge=0)

    @field_validator("clip_id")
    @classmethod
    def _validate_trim_clip_id(cls, v: str) -> str:
        return validate_safe_id(v, "clip_id")

    @model_validator(mode="after")
    def _validate_trim_bounds(self) -> "TrimAdjustment":
        if self.end_sec <= self.start_sec:
            raise ValueError(f"end_sec ({self.end_sec}) must be > start_sec ({self.start_sec})")
        return self


class CropOverride(BaseModel):
    """Frontend custom 9:16 crop box override."""

    clip_id: str
    x: float = Field(ge=0, le=1, description="Normalised x offset")
    y: float = Field(ge=0, le=1, description="Normalised y offset")
    w: float = Field(gt=0, le=1, description="Normalised width")
    h: float = Field(gt=0, le=1, description="Normalised height")

    @field_validator("clip_id")
    @classmethod
    def _validate_crop_clip_id(cls, v: str) -> str:
        return validate_safe_id(v, "clip_id")

    @model_validator(mode="after")
    def _validate_crop_fits(self) -> "CropOverride":
        if self.x + self.w > 1.001 or self.y + self.h > 1.001:
            raise ValueError("CropOverride box exceeds normalized frame bounds (x+w <= 1, y+h <= 1)")
        return self


# ═══════════════════════════════════════════════════════════════════════════════
# RETENTION VAULT PAYLOADS
# ═══════════════════════════════════════════════════════════════════════════════


class RetentionVaultEntry(BaseModel):
    """Full retention vault row for creation."""

    clip_id: str
    video_id: str
    title_hook: str = Field(default="", max_length=300)
    views_48h: int = Field(default=0, ge=0)
    avd_pct: float = Field(default=0, ge=0, le=100)
    viewed_pct: float = Field(default=0, ge=0, le=100)
    swiped_pct: float = Field(default=0, ge=0, le=100)
    hook_formula: str = Field(default="", max_length=200)
    clip_pattern: str = Field(default="", max_length=200)
    banner_text: str = Field(default="", max_length=300)
    notes: str = Field(default="", max_length=2000)

    @field_validator("clip_id")
    @classmethod
    def _validate_vault_clip_id(cls, v: str) -> str:
        return validate_safe_id(v, "clip_id")

    @field_validator("video_id")
    @classmethod
    def _validate_vault_video_id(cls, v: str) -> str:
        return validate_safe_id(v, "video_id")


class RetentionVaultUpdate(BaseModel):
    """Partial update for a retention vault entry."""

    views_48h: Optional[int] = Field(default=None, ge=0)
    avd_pct: Optional[float] = Field(default=None, ge=0, le=100)
    viewed_pct: Optional[float] = Field(default=None, ge=0, le=100)
    swiped_pct: Optional[float] = Field(default=None, ge=0, le=100)
    hook_formula: Optional[str] = Field(default=None, max_length=200)
    clip_pattern: Optional[str] = Field(default=None, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=2000)


# ═══════════════════════════════════════════════════════════════════════════════
# TELEMETRY & STATUS
# ═══════════════════════════════════════════════════════════════════════════════


class PipelineTelemetry(BaseModel):
    """Real-time pipeline status pushed via SSE."""

    job_id: int = 0
    video_id: str = ""
    stage: str = "idle"
    stage_label: str = "Idle"
    progress_pct: float = 0
    eta_seconds: float = 0
    vram_used_mb: int = 0
    vram_total_mb: int = 6144
    vram_pct: float = 0
    log_message: str = ""
    is_complete: bool = False
    error: Optional[str] = None


class SystemStatus(BaseModel):
    """Hardware + capability snapshot returned by /api/status."""

    ffmpeg_available: bool = False
    nvenc_available: bool = False
    cuda_available: bool = False
    cuda_device: Optional[str] = None
    vram_total_mb: int = 6144
    encoder: str = "libx264"
    verified_encoders: list[str] = Field(default_factory=lambda: ["libx264"])
    python_version: str = ""
    workspace_dir: str = ""
    worker_mode: str = "local"
    auth_required: bool = False
    local_picker_available: bool = False
    os_name: str = "windows"
    picker_label: str = "Choose from File Explorer (Instant — No Copy)"
    performance_mode: Literal["auto", "quality", "balanced", "eco"] = "auto"
    performance_tier: str = "tier_c"
    hardware_profile: dict = Field(default_factory=dict)


# ═══════════════════════════════════════════════════════════════════════════════
# LOCAL VIDEO INGEST MODELS
# ═══════════════════════════════════════════════════════════════════════════════

ContentPresetLiteral = Literal["auto", "gaming", "podcast", "vlog", "tutorial"]


class LocalAudioTrack(BaseModel):
    """Metadata describing one audio stream inside a local video file."""

    index: int = Field(ge=0, description="Zero-based audio stream index (for FFmpeg 0:a:<index>)")
    stream_index: int = Field(ge=0, description="Container-wide stream index")
    codec: str = Field(default="unknown")
    channels: int = Field(default=2, ge=0)
    language: str = Field(default="")
    title: str = Field(default="")


class LocalMediaMetadata(BaseModel):
    """Normalized FFprobe inspection summary for a local video file."""

    duration_sec: float = Field(ge=0)
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    fps: float = Field(gt=0)
    r_frame_rate: str = Field(default="30/1")
    avg_frame_rate: str = Field(default="30/1")
    video_codec: str = Field(default="unknown")
    file_size_bytes: int = Field(ge=0)
    rotation: int = Field(default=0)
    is_vfr: bool = Field(default=False)
    pix_fmt: str = Field(default="yuv420p")
    color_transfer: str = Field(default="")
    color_primaries: str = Field(default="")
    color_space: str = Field(default="")
    is_hdr: bool = Field(default=False)
    sample_aspect_ratio: str = Field(default="1:1")
    coded_width: int = Field(default=0, ge=0)
    coded_height: int = Field(default=0, ge=0)
    audio_tracks: list[LocalAudioTrack] = Field(default_factory=list)


class LocalCapabilitiesResponse(BaseModel):
    """Capabilities response for local video ingest & OS-aware UI gating."""

    local_picker_available: bool = False
    worker_mode: str = "local"
    max_upload_mb: int = 20480
    supported_extensions: list[str] = Field(default_factory=list)
    os_name: str = "windows"
    picker_label: str = "Choose from File Explorer (Instant — No Copy)"
    primary_encoder: str = "libx264"
    verified_encoders: list[str] = Field(default_factory=lambda: ["libx264"])
    performance_mode: Literal["auto", "quality", "balanced", "eco"] = "auto"
    performance_tier: str = "tier_c"
    hardware_profile: dict = Field(default_factory=dict)


class LocalUploadInitRequest(BaseModel):
    """Initialize a chunked resumable upload session."""

    filename: str = Field(min_length=1, max_length=255)
    file_size_bytes: int = Field(gt=0, le=20 * 1024 * 1024 * 1024)
    content_type: Optional[str] = Field(default=None, max_length=128)


class LocalAnalyzeRequest(BaseModel):
    """Start Pass 1/2 analysis for a previously picked or uploaded local video."""

    selection_token: str = Field(min_length=8, max_length=128)
    audio_track_mode: str = Field(default="auto_mix", max_length=16)
    content_preset: ContentPresetLiteral = Field(default="auto")
    user_context_hint: Optional[str] = Field(default=None, max_length=500)
    settings: Optional[RenderSettings] = None

    @field_validator("audio_track_mode")
    @classmethod
    def _validate_audio_track_mode(cls, v: str) -> str:
        cleaned = (v or "auto_mix").strip().lower()
        if cleaned == "auto_mix" or (cleaned.isdigit() and 0 <= int(cleaned) <= 32):
            return cleaned
        raise ValueError("audio_track_mode must be 'auto_mix' or a non-negative track index")


class GeminiTestResult(BaseModel):
    """Result of the 'Test Gemini Connection' endpoint."""

    success: bool
    model_name: str = ""
    available_models: list[str] = Field(default_factory=list)
    error: Optional[str] = None
    response_preview: str = ""


class SettingsResponse(BaseModel):
    """Safe-to-expose subset of current application settings."""

    gemini_api_key_set: bool = False
    gemini_fast_model: str = ""
    gemini_deep_model: str = ""
    whisper_model_size: str = "small"
    nvenc_preset: str = "p4"
    target_fps: int = 60
    caption_theme: str = "vice_city_neon"
    performance_mode: Literal["auto", "quality", "balanced", "eco"] = "auto"
    output_dir: str = ""
    youtube_cookies_set: bool = False
    youtube_cookies_browser: str = ""
