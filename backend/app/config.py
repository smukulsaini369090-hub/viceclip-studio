"""
VICECLIP STUDIO — Application Configuration
==============================================
Pydantic v2 Settings with:
  • Windows-safe path normalization & FFmpeg filter escaping
  • NVENC hardware capability check (synthetic encode test)
  • CUDA / pynvml VRAM detection with nvidia-smi fallback
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings

from app.core.proc_utils import WIN_CREATE_NO_WINDOW, atomic_write_text, run_subprocess_safe

logger = logging.getLogger("viceclip.config")

_WIN_CREATE_NO_WINDOW: int = WIN_CREATE_NO_WINDOW
_NVML_LOCK = threading.Lock()
_ENV_FILE_PATH: Path = Path(__file__).resolve().parents[2] / ".env"


# ═══════════════════════════════════════════════════════════════════════════════
# HARDWARE CAPABILITY PROBES
# ═══════════════════════════════════════════════════════════════════════════════


def _run_silent(cmd: list[str], timeout: int = 15) -> subprocess.CompletedProcess:
    """Run a subprocess with no visible console window and safe tree cleanup."""
    return run_subprocess_safe(cmd, timeout=timeout, check=False, text=True)


def check_ffmpeg_available(ffmpeg_path: str = "ffmpeg") -> bool:
    """Return True if FFmpeg is reachable."""
    try:
        return _run_silent([ffmpeg_path, "-version"]).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def check_nvenc_available(ffmpeg_path: str = "ffmpeg") -> bool:
    """
    Return True only if h264_nvenc is listed **and** a real 1-frame encode succeeds.
    This catches driver / NVENC session-limit issues that a simple -encoders check misses.
    """
    try:
        result = _run_silent([ffmpeg_path, "-encoders"])
        if "h264_nvenc" not in result.stdout:
            return False

        test_cmd = [
            ffmpeg_path, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=black:s=192x192:d=0.1:r=1",
            "-frames:v", "1",
            "-c:v", "h264_nvenc", "-preset", "p1",
            "-f", "null", "-",
        ]
        return _run_silent(test_cmd).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def check_cuda_available() -> bool:
    """Return True if PyTorch reports CUDA availability."""
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False


def get_cuda_device_name() -> Optional[str]:
    """Return the CUDA device name, or None."""
    try:
        import torch
        if torch.cuda.is_available():
            return torch.cuda.get_device_name(0)
    except ImportError:
        pass
    return None


def get_vram_total_mb() -> int:
    """
    Total GPU VRAM in MB.  Tries pynvml first, falls back to nvidia-smi,
    then defaults to 6144 (RTX 3050 Laptop).
    """
    with _NVML_LOCK:
        initialized = False
        try:
            import pynvml

            pynvml.nvmlInit()
            initialized = True
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            return int(info.total / (1024 * 1024))
        except Exception as exc:
            logger.debug("pynvml total VRAM probe unavailable: %s", exc)
        finally:
            if initialized:
                try:
                    import pynvml

                    pynvml.nvmlShutdown()
                except Exception as exc:
                    logger.debug("pynvml shutdown skipped: %s", exc)

    try:
        result = _run_silent(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"]
        )
        if result.returncode == 0:
            lines = [ln.strip() for ln in result.stdout.splitlines() if ln.strip()]
            if lines:
                return int(lines[0].split(",")[0].strip())
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError, ValueError):
        pass

    return 6144  # safe default for RTX 3050 Laptop


# ═══════════════════════════════════════════════════════════════════════════════
# SETTINGS MODEL
# ═══════════════════════════════════════════════════════════════════════════════


class ViceClipSettings(BaseSettings):
    """Central configuration loaded from ``.env`` with sane Windows defaults."""

    # ── Gemini API ────────────────────────────────────────────────────────────
    gemini_api_key: str = Field(default="", description="Gemini API key", repr=False)
    gemini_fast_model: str = Field(default="gemini-3.5-flash-lite")
    gemini_deep_model: str = Field(default="gemini-3.5-flash-lite")

    # ── Paths ────────────────────────────────────────────────────────────────
    workspace_dir: str = Field(default="")
    output_dir: str = Field(default="")
    cache_dir: str = Field(default="")
    assets_dir: str = Field(default="")

    # ── FFmpeg / Encoding ────────────────────────────────────────────────────
    ffmpeg_path: str = Field(default="ffmpeg")
    ffprobe_path: str = Field(default="ffprobe")
    nvenc_preset: str = Field(default="p4")
    nvenc_cq: int = Field(default=19, ge=0, le=51)
    nvenc_bitrate: str = Field(default="10M")
    target_fps: int = Field(default=60, ge=24, le=120)
    default_caption_theme: str = Field(default="vice_city_neon")

    # ── Whisper ──────────────────────────────────────────────────────────────
    whisper_model_size: str = Field(default="small")
    whisper_compute_type: str = Field(default="int8_float16")
    whisper_device: str = Field(default="cuda")

    # ── YouTube Authentication (Optional, User-Supplied Only) ────────────────
    ytdlp_cookies_file: str = Field(default="", description="Optional path to user-exported Netscape cookies.txt")
    ytdlp_cookies_browser: str = Field(default="", description="Optional user-selected browser name for yt-dlp")

    # ── Server & Cloud Worker Configuration ───────────────────────────────────
    backend_host: str = Field(default="127.0.0.1")
    backend_port: int = Field(default=8000, ge=1, le=65535)
    frontend_port: int = Field(default=3000, ge=1, le=65535)
    worker_mode: str = Field(default="auto", description="auto | local | cloud")
    cors_origins: str = Field(default="", description="Comma-separated extra CORS origins for cloud UIs")
    worker_access_token: str = Field(default="", description="Optional bearer/header token protecting public cloud API routes", repr=False)

    # ── Runtime capabilities (populated by check_capabilities) ───────────────
    _capabilities_scanned: bool = False
    _ffmpeg_available: bool = False
    _nvenc_available: bool = False
    _cuda_available: bool = False
    _cuda_device_name: Optional[str] = None
    _vram_total_mb: int = 6144

    model_config = {
        "env_file": str(_ENV_FILE_PATH),
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }

    # ── post-init: resolve default paths ─────────────────────────────────────

    def model_post_init(self, __context: object) -> None:
        import os, shutil

        ws = Path(self.workspace_dir).resolve() if self.workspace_dir else Path(__file__).resolve().parent.parent.parent

        if not self.workspace_dir:
            self.workspace_dir = str(ws)
        if not self.output_dir:
            self.output_dir = str(ws / "output")
        if not self.cache_dir:
            self.cache_dir = str(ws / "cache")
        if not self.assets_dir:
            self.assets_dir = str(ws / "assets")

        for d in [
            self.output_dir,
            self.cache_dir,
            self.assets_dir,
            str(Path(self.assets_dir) / "music"),
            str(Path(self.assets_dir) / "sfx"),
            str(Path(self.output_dir) / "clips"),
            str(Path(self.output_dir) / "covers"),
        ]:
            Path(d).mkdir(parents=True, exist_ok=True)

        # Auto-discover FFmpeg if default or unreachable
        if not check_ffmpeg_available(self.ffmpeg_path):
            found = shutil.which("ffmpeg")
            if found and check_ffmpeg_available(found):
                self.ffmpeg_path = found
            else:
                winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Packages"
                if winget.is_dir():
                    for p in winget.glob("**/ffmpeg.exe"):
                        if check_ffmpeg_available(str(p)):
                            self.ffmpeg_path = str(p)
                            break
                if not check_ffmpeg_available(self.ffmpeg_path):
                    for common in [
                        r"C:\ffmpeg\bin\ffmpeg.exe",
                        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
                    ]:
                        if check_ffmpeg_available(common):
                            self.ffmpeg_path = common
                            break

        # If valid FFmpeg binary was discovered, prepend its directory to PATH
        if check_ffmpeg_available(self.ffmpeg_path):
            ffmpeg_dir = str(Path(self.ffmpeg_path).resolve().parent)
            current_path = os.environ.get("PATH", "")
            if ffmpeg_dir.lower() not in current_path.lower():
                os.environ["PATH"] = ffmpeg_dir + os.pathsep + current_path

        # Restore persisted non-secret yt-dlp auth metadata & scan hardware once
        self.load_persisted_ytdlp_auth()
        self.check_capabilities(force_refresh=True)

    # ── hardware capability scanner ──────────────────────────────────────────

    def check_capabilities(self, force_refresh: bool = False) -> dict:
        """
        Return hardware capabilities; runs full FFmpeg/NVENC probes once at startup
        (or when `force_refresh=True`) to avoid spawning NVENC test processes on `/api/status` polls.
        """
        import os, shutil

        if self._capabilities_scanned and not force_refresh:
            return {
                "ffmpeg": self._ffmpeg_available,
                "nvenc": self._nvenc_available,
                "cuda": self._cuda_available,
                "cuda_device": self._cuda_device_name,
                "vram_total_mb": self._vram_total_mb,
                "encoder": self.encoder,
            }

        self._ffmpeg_available = check_ffmpeg_available(self.ffmpeg_path)
        if not self._ffmpeg_available:
            found = shutil.which("ffmpeg")
            if found and check_ffmpeg_available(found):
                self.ffmpeg_path = found
                self._ffmpeg_available = True
            else:
                winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Packages"
                if winget.is_dir():
                    for p in winget.glob("**/ffmpeg.exe"):
                        if check_ffmpeg_available(str(p)):
                            self.ffmpeg_path = str(p)
                            self._ffmpeg_available = True
                            break
        if self._ffmpeg_available:
            ffmpeg_dir = str(Path(self.ffmpeg_path).resolve().parent)
            current_path = os.environ.get("PATH", "")
            if ffmpeg_dir.lower() not in current_path.lower():
                os.environ["PATH"] = ffmpeg_dir + os.pathsep + current_path

        self._nvenc_available = (
            check_nvenc_available(self.ffmpeg_path) if self._ffmpeg_available else False
        )
        self._cuda_available = check_cuda_available()
        self._cuda_device_name = get_cuda_device_name()
        self._vram_total_mb = get_vram_total_mb()
        self._capabilities_scanned = True

        caps = {
            "ffmpeg": self._ffmpeg_available,
            "nvenc": self._nvenc_available,
            "cuda": self._cuda_available,
            "cuda_device": self._cuda_device_name,
            "vram_total_mb": self._vram_total_mb,
            "encoder": self.encoder,
        }
        logger.info("VICECLIP STUDIO capabilities: %s", caps)
        return caps

    # ── convenience properties ───────────────────────────────────────────────

    @property
    def ffmpeg_ok(self) -> bool:
        return self._ffmpeg_available

    @property
    def nvenc_ok(self) -> bool:
        return self._nvenc_available

    @property
    def cuda_ok(self) -> bool:
        return self._cuda_available

    @property
    def encoder(self) -> str:
        return "h264_nvenc" if self._nvenc_available else "libx264"

    @property
    def resolved_ffprobe_path(self) -> str:
        """Resolve ffprobe adjacent to discovered ffmpeg_path, falling back to PATH."""
        import shutil

        if self.ffprobe_path and self.ffprobe_path != "ffprobe" and Path(self.ffprobe_path).is_file():
            return str(Path(self.ffprobe_path).resolve())
        found = shutil.which(self.ffprobe_path or "ffprobe")
        if found:
            return found
        if self.ffmpeg_path:
            ff_p = Path(self.ffmpeg_path)
            if ff_p.is_file():
                sibling_name = "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
                sibling = ff_p.resolve().parent / sibling_name
                if sibling.is_file():
                    return str(sibling)
        return self.ffprobe_path or "ffprobe"

    @property
    def local_picker_available(self) -> bool:
        """True only when running on a local Windows desktop backend (never Docker/cloud)."""
        return sys.platform == "win32" and self.resolved_worker_mode != "cloud"

    @property
    def encoder_params(self) -> list[str]:
        """FFmpeg encoder CLI flags for the best available encoder."""
        if self._nvenc_available:
            return [
                "-c:v", "h264_nvenc",
                "-preset", self.nvenc_preset,
                "-rc", "vbr",
                "-cq", str(self.nvenc_cq),
                "-b:v", self.nvenc_bitrate,
            ]
        return ["-c:v", "libx264", "-preset", "medium", "-crf", "19"]

    @property
    def db_path(self) -> Path:
        return Path(self.cache_dir) / "viceclip_studio.db"

    @property
    def resolved_worker_mode(self) -> str:
        """Resolve whether this backend runs as a local desktop worker or hosted cloud worker."""
        import os

        explicit = (self.worker_mode or "").strip().lower()
        if explicit in ("local", "cloud"):
            return explicit
        is_container_or_cloud = (
            os.path.exists("/.dockerenv")
            or bool(os.environ.get("MODAL_ENVIRONMENT"))
            or bool(os.environ.get("RENDER"))
            or bool(os.environ.get("RAILWAY_ENVIRONMENT"))
            or (sys.platform != "win32" and bool(os.environ.get("PORT")))
        )
        return "cloud" if is_container_or_cloud else "local"

    @property
    def allowed_cors_origins(self) -> list[str]:
        """Combine local Studio URLs with validated explicit CORS_ORIGINS (no wildcards)."""
        from urllib.parse import urlparse

        origins = [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ]
        for raw in (self.cors_origins or "").split(","):
            val = raw.strip().rstrip("/")
            if not val or "*" in val:
                continue
            parsed = urlparse(val)
            if parsed.scheme.lower() in ("http", "https") and parsed.netloc and not parsed.username and not parsed.password:
                clean = f"{parsed.scheme.lower()}://{parsed.netloc}"
                if clean not in origins:
                    origins.append(clean)
        return origins

    @property
    def managed_cookies_path(self) -> Path:
        """Git-ignored cache location for user-supplied Netscape YouTube cookies."""
        return (Path(self.cache_dir).resolve() / "youtube_cookies.txt").resolve()

    @property
    def managed_auth_meta_path(self) -> Path:
        """Git-ignored cache metadata file persisting selected yt-dlp browser option."""
        return (Path(self.cache_dir).resolve() / "ytdlp_auth.json").resolve()

    def load_persisted_ytdlp_auth(self) -> None:
        """Load persisted non-secret user prefs & browser choice from cache metadata."""
        import json

        meta = self.managed_auth_meta_path
        if meta.is_file():
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
                browser = str(data.get("ytdlp_cookies_browser", "") or "").strip().lower()
                if browser and not self.ytdlp_cookies_browser:
                    self.ytdlp_cookies_browser = browser
                theme = str(data.get("default_caption_theme", "") or "").strip()
                if theme in ("vice_city_neon", "rockstar_bold", "clean_minimal"):
                    self.default_caption_theme = theme
            except (OSError, ValueError) as exc:
                logger.debug("Could not read persisted auth/prefs metadata: %s", exc)

    def save_persisted_ytdlp_auth(self) -> None:
        """Atomically persist non-secret browser selection & caption theme."""
        import json

        payload = {
            "ytdlp_cookies_browser": (self.ytdlp_cookies_browser or "").strip().lower(),
            "default_caption_theme": self.default_caption_theme,
        }
        atomic_write_text(
            self.managed_auth_meta_path,
            json.dumps(payload),
            encoding="utf-8",
            posix_mode=0o600,
        )

    @property
    def resolved_youtube_cookies_file(self) -> Optional[str]:
        """Return resolved Netscape cookies file path if explicitly configured and non-empty."""
        raw = (self.ytdlp_cookies_file or "").strip()
        candidates = [Path(raw).expanduser().resolve()] if raw else []
        candidates.append(self.managed_cookies_path)
        for cand in candidates:
            if cand.is_file() and cand.stat().st_size > 0:
                return str(cand)
        return None

    @property
    def workspace_path(self) -> Path:
        return Path(self.workspace_dir).resolve()

    @property
    def models_dir(self) -> Path:
        """Git-ignored local model weights directory (Kokoro ONNX, WhisperX cache, etc.)."""
        import os

        override = (os.environ.get("VICECLIP_MODELS_DIR") or "").strip()
        if override:
            return Path(override).expanduser().resolve()
        return (Path(__file__).resolve().parents[2] / "models").resolve()

    @property
    def kokoro_model_path(self) -> Path:
        """Path to local Kokoro-82M ONNX model weights."""
        import os

        override = (os.environ.get("VICECLIP_KOKORO_MODEL_PATH") or "").strip()
        if override:
            return Path(override).expanduser().resolve()
        return self.models_dir / "kokoro-v1.0.onnx"

    @property
    def kokoro_voices_path(self) -> Path:
        """Path to local Kokoro voice embeddings bundle."""
        import os

        override = (os.environ.get("VICECLIP_KOKORO_VOICES_PATH") or "").strip()
        if override:
            return Path(override).expanduser().resolve()
        return self.models_dir / "voices-v1.0.bin"

    # ── FFmpeg path helpers ──────────────────────────────────────────────────

    def ffmpeg_safe_path(self, path: str | Path) -> str:
        """
        Escape a filesystem path safely for FFmpeg filtergraph arguments (`ass=`, `subtitles=`).
        Handles Windows drive colons, Unicode paths, quotes, brackets, commas, semicolons, and `=`.
        """
        s = str(Path(path).resolve()).replace("\\", "/")
        for ch in (":", "'", ",", ";", "[", "]", "="):
            s = s.replace(ch, f"\\{ch}")
        return s

    def ffmpeg_ass_path(self, path: str | Path) -> str:
        """
        Return a path safe for use inside ``ass=`` or ``subtitles=`` filter.
        Same as ffmpeg_safe_path but wrapped in single quotes for the filter.
        """
        return f"'{self.ffmpeg_safe_path(path)}'"


# ═══════════════════════════════════════════════════════════════════════════════
# SINGLETON ACCESSOR
# ═══════════════════════════════════════════════════════════════════════════════


@lru_cache(maxsize=1)
def get_settings() -> ViceClipSettings:
    """Return the singleton ViceClipSettings instance."""
    return ViceClipSettings()
