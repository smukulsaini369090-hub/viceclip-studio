"""
VICECLIP STUDIO — Cross-Platform Hardware Profiler & 4-Tier Auto-Tuning Engine
================================================================================
Detects real host hardware capabilities across Windows (`win32`), macOS (`darwin`
`arm64` Apple Silicon & `x86_64` Intel), and Linux/Docker without blocking or crashing:
  • OS, CPU arch, physical & logical CPU cores
  • Total & available RAM (`psutil` optional; OS-native fallbacks via ctypes / sysctl / /proc)
  • NVIDIA (NVML / CUDA / nvidia-smi), Apple Silicon (M1–M4 + MPS), Windows AMD / Intel iGPU
  • Real 1-frame `lavfi` FFmpeg hardware encoder ladder probe (parallel, <=3s timeout, cached)
  • Deterministic 4-Tier Performance Matrix (`tier_s`, `tier_a`, `tier_b`, `tier_c`)
  • Technical accuracy: NEVER passes `device="mps"` to `faster-whisper` (CTranslate2).
"""

from __future__ import annotations

import concurrent.futures
import ctypes
import importlib.util
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional, Sequence

from app.core.proc_utils import run_subprocess_safe

logger = logging.getLogger("viceclip.hardware")

PerformanceMode = Literal["auto", "quality", "balanced", "eco"]
HardwareTier = Literal["tier_s", "tier_a", "tier_b", "tier_c"]
ALLOWED_PERFORMANCE_MODES: frozenset[str] = frozenset({"auto", "quality", "balanced", "eco"})

_ENCODER_SHORT_LABELS: dict[str, str] = {
    "h264_nvenc": "NVENC",
    "h264_videotoolbox": "VideoToolbox",
    "h264_qsv": "QuickSync",
    "h264_amf": "AMF",
    "h264_vaapi": "VAAPI",
    "libx264": "libx264",
}

_TIER_LABELS: dict[str, str] = {
    "tier_s": "Tier S",
    "tier_a": "Tier A",
    "tier_b": "Tier B",
    "tier_c": "Tier C",
}

_CACHE_LOCK = threading.Lock()
_CACHED_RAW_INFO: Optional[dict[str, Any]] = None
_CACHED_ENCODER_PROBE: Optional[tuple[str, list[str]]] = None


# ═══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class HardwareProfile:
    """Computed hardware profile & runtime auto-tuning parameters for this host."""

    os_name: str  # "windows" | "macos" | "linux"
    platform_raw: str
    arch: str
    cpu_model: str
    physical_cores: int
    logical_cores: int
    ram_total_gb: float
    ram_available_gb: float
    gpu_vendor: str  # "nvidia" | "apple" | "intel" | "amd" | "cpu"
    gpu_name: str
    vram_total_mb: int
    vram_free_mb: int
    cuda_available: bool
    mps_available: bool
    mlx_whisper_available: bool
    apple_silicon: bool
    vaapi_device: Optional[str]
    verified_encoders: list[str]
    primary_encoder: str
    base_tier: HardwareTier
    tier: HardwareTier
    performance_mode: PerformanceMode
    whisper_backend: str  # "faster-whisper" | "mlx-whisper"
    whisper_model_size: str
    whisper_device: str  # "cuda" | "cpu" (NEVER "mps" for faster-whisper)
    whisper_compute_type: str  # "float16" | "int8_float16" | "int8"
    whisper_cpu_threads: int
    whisper_beam_size: int
    audio_shield_mode: str  # "demucs_cuda" | "demucs_mps" | "lightweight_ffmpeg"
    demucs_device: str  # "cuda" | "mps" | "cpu"
    max_fps: int
    smart_30fps_cap: bool
    safe_cpu_threads: int
    low_priority_workers: bool
    badge_label: str
    tier_reason: str
    picker_label: str
    gpu_adapters: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ═══════════════════════════════════════════════════════════════════════════════
# CROSS-PLATFORM BINARY DISCOVERY
# ═══════════════════════════════════════════════════════════════════════════════


def _extra_binary_dirs() -> list[str]:
    dirs: list[str] = []
    if sys.platform == "darwin":
        dirs.extend(["/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin"])
    elif sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        user_profile = os.environ.get("USERPROFILE", "")
        if local_app:
            dirs.append(str(Path(local_app) / "Microsoft" / "WinGet" / "Links"))
            dirs.append(str(Path(local_app) / "Programs" / "deno"))
        if user_profile:
            dirs.append(str(Path(user_profile) / ".deno" / "bin"))
        dirs.extend([r"C:\ffmpeg\bin", r"C:\Program Files\ffmpeg\bin"])
    else:
        dirs.extend(["/usr/local/bin", "/usr/bin"])
        home = os.environ.get("HOME", "")
        if home:
            dirs.append(str(Path(home) / ".deno" / "bin"))
    return dirs


def discover_binary(name: str, extra_dirs: Sequence[str] = ()) -> Optional[str]:
    """Locate a CLI binary (`ffmpeg`, `ffprobe`, `deno`, `aria2c`, `yt-dlp`) across OS paths."""
    found = shutil.which(name)
    if found:
        return found

    exe_names = [f"{name}.exe", name] if sys.platform == "win32" else [name]
    search_dirs = list(extra_dirs) + _extra_binary_dirs()
    for base in search_dirs:
        if not base:
            continue
        base_path = Path(base)
        if not base_path.is_dir():
            continue
        for exe in exe_names:
            cand = base_path / exe
            if cand.is_file() and os.access(str(cand), os.X_OK):
                return str(cand.resolve())

    if sys.platform == "win32" and name.lower() in ("ffmpeg", "ffprobe", "aria2c", "deno"):
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            winget_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
            if winget_root.is_dir():
                for match in winget_root.glob(f"**/{name}.exe"):
                    if match.is_file():
                        return str(match.resolve())
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# OS, CPU & MEMORY DISCOVERY (ZERO REQUIRED THIRD-PARTY DEPENDENCIES)
# ═══════════════════════════════════════════════════════════════════════════════


def normalize_os_name(platform_str: Optional[str] = None) -> str:
    raw = (platform_str or sys.platform).lower()
    if raw.startswith("win"):
        return "windows"
    if raw == "darwin" or "mac" in raw:
        return "macos"
    return "linux"


def get_picker_label_for_os(os_name: str) -> str:
    if os_name == "macos":
        return "Choose from Finder (Instant — No Copy)"
    return "Choose from File Explorer (Instant — No Copy)"


def _run_probe(cmd: list[str], timeout: float = 3.0) -> Optional[subprocess.CompletedProcess[str]]:
    try:
        return run_subprocess_safe(cmd, timeout=max(1, int(round(timeout))), check=False, text=True)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


def _detect_cpu_cores_and_model() -> tuple[int, int, str]:
    logical = max(1, os.cpu_count() or 1)
    physical = max(1, logical // 2) if logical >= 2 else 1
    cpu_model = (platform.processor() or "").strip()

    try:
        import psutil  # type: ignore[import-untyped]

        p_count = psutil.cpu_count(logical=False)
        l_count = psutil.cpu_count(logical=True)
        if p_count and p_count > 0:
            physical = int(p_count)
        if l_count and l_count > 0:
            logical = int(l_count)
    except ImportError:
        pass

    if sys.platform == "darwin":
        res_phys = _run_probe(["sysctl", "-n", "hw.physicalcpu"], timeout=2)
        if res_phys and res_phys.returncode == 0 and res_phys.stdout.strip().isdigit():
            physical = max(1, int(res_phys.stdout.strip()))
        res_brand = _run_probe(["sysctl", "-n", "machdep.cpu.brand_string"], timeout=2)
        if res_brand and res_brand.returncode == 0 and res_brand.stdout.strip():
            cpu_model = res_brand.stdout.strip()
    elif sys.platform == "linux":
        try:
            text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
            pairs: set[tuple[str, str]] = set()
            phys_id = "0"
            for line in text.splitlines():
                if line.startswith("physical id"):
                    phys_id = line.split(":", 1)[-1].strip()
                elif line.startswith("core id"):
                    pairs.add((phys_id, line.split(":", 1)[-1].strip()))
                elif not cpu_model and line.startswith("model name"):
                    cpu_model = line.split(":", 1)[-1].strip()
            if pairs:
                physical = len(pairs)
        except OSError:
            pass
    elif sys.platform == "win32" and not cpu_model:
        cpu_model = os.environ.get("PROCESSOR_IDENTIFIER", "").strip()

    if physical > logical:
        physical = logical
    return physical, logical, cpu_model or platform.machine() or "Unknown CPU"


def _detect_ram_gb() -> tuple[float, float]:
    try:
        import psutil  # type: ignore[import-untyped]

        vm = psutil.virtual_memory()
        return round(vm.total / (1024**3), 2), round(vm.available / (1024**3), 2)
    except ImportError:
        pass

    if sys.platform == "win32":
        try:
            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return round(stat.ullTotalPhys / (1024**3), 2), round(stat.ullAvailPhys / (1024**3), 2)
        except Exception as exc:
            logger.debug("GlobalMemoryStatusEx probe unavailable: %s", exc)
    elif sys.platform == "darwin":
        total_gb = 8.0
        avail_gb = 4.0
        res_mem = _run_probe(["sysctl", "-n", "hw.memsize"], timeout=2)
        if res_mem and res_mem.returncode == 0 and res_mem.stdout.strip().isdigit():
            total_gb = round(int(res_mem.stdout.strip()) / (1024**3), 2)
            avail_gb = round(total_gb * 0.5, 2)
        res_vm = _run_probe(["vm_stat"], timeout=2)
        if res_vm and res_vm.returncode == 0:
            ps_match = re.search(r"page size of (\d+) bytes", res_vm.stdout)
            page_size = int(ps_match.group(1)) if ps_match else 4096
            pages = 0
            for label in ("Pages free", "Pages inactive", "Pages speculative"):
                m = re.search(rf"{label}:\s+(\d+)\.", res_vm.stdout)
                if m:
                    pages += int(m.group(1))
            if pages > 0:
                avail_gb = round((pages * page_size) / (1024**3), 2)
        return total_gb, min(total_gb, avail_gb)
    else:
        try:
            mem_text = Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace")
            m_tot = re.search(r"^MemTotal:\s+(\d+)\s+kB", mem_text, re.MULTILINE)
            m_av = re.search(r"^MemAvailable:\s+(\d+)\s+kB", mem_text, re.MULTILINE)
            if m_tot:
                total_gb = round(int(m_tot.group(1)) / (1024**2), 2)
                avail_gb = round(int(m_av.group(1)) / (1024**2), 2) if m_av else round(total_gb * 0.5, 2)
                return total_gb, min(total_gb, avail_gb)
        except OSError:
            pass

    return 8.0, 4.0


# ═══════════════════════════════════════════════════════════════════════════════
# GPU & ACCELERATOR DISCOVERY
# ═══════════════════════════════════════════════════════════════════════════════


def _detect_nvidia_gpu() -> tuple[bool, str, int, int, bool]:
    """Return `(present, name, total_mb, free_mb, cuda_available)` preferring NVML for canonical MB parity."""
    cuda_ok = False
    name = ""
    total_mb = 0
    free_mb = 0

    # 1. Prefer pynvml (canonical source shared with vram_manager.py — avoids 6143 vs 6144 MB mismatch)
    nvml_lock = _CACHE_LOCK
    with nvml_lock:
        initialized = False
        try:
            import pynvml  # type: ignore[import-untyped]

            pynvml.nvmlInit()
            initialized = True
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            total_mb = int(info.total / (1024 * 1024))
            free_mb = int(info.free / (1024 * 1024))
            raw_name = pynvml.nvmlDeviceGetName(handle)
            name = raw_name.decode("utf-8", errors="replace") if isinstance(raw_name, bytes) else str(raw_name)
        except Exception as exc:
            logger.debug("pynvml hardware profile probe unavailable: %s", exc)
        finally:
            if initialized:
                try:
                    import pynvml  # type: ignore[import-untyped]

                    pynvml.nvmlShutdown()
                except Exception:
                    pass

    # 2. Check PyTorch CUDA availability (and fallback VRAM/name if NVML was unavailable)
    try:
        import torch

        cuda_ok = bool(torch.cuda.is_available())
        if cuda_ok:
            if not name:
                name = str(torch.cuda.get_device_name(0) or "")
            if total_mb <= 0:
                props = torch.cuda.get_device_properties(0)
                total_mb = int(props.total_memory / (1024 * 1024))
                try:
                    free_b, total_b = torch.cuda.mem_get_info(0)
                    free_mb = int(free_b / (1024 * 1024))
                    total_mb = int(total_b / (1024 * 1024))
                except Exception:
                    free_mb = max(0, total_mb // 2)
    except ImportError:
        pass
    except Exception as exc:
        logger.debug("torch CUDA probe skipped: %s", exc)

    # 3. Final fallback to nvidia-smi if neither NVML nor PyTorch supplied VRAM/name
    if total_mb <= 0 or not name:
        res = _run_probe(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            timeout=3,
        )
        if res and res.returncode == 0 and res.stdout.strip():
            first_line = res.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            if len(parts) >= 3:
                name = name or parts[0]
                try:
                    if total_mb <= 0:
                        total_mb = int(float(parts[1]))
                        free_mb = int(float(parts[2]))
                except ValueError:
                    pass

    present = bool(name or total_mb > 0 or cuda_ok)
    return present, name, max(0, total_mb), max(0, free_mb), cuda_ok


def _detect_windows_gpu_adapters() -> list[str]:
    if sys.platform != "win32":
        return []
    ps_bin = shutil.which("powershell.exe") or shutil.which("powershell")
    if not ps_bin:
        return []
    res = _run_probe(
        [
            ps_bin,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
        ],
        timeout=5,
    )
    if not res or res.returncode != 0:
        return []
    return [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]


def _detect_mps_available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        import torch

        mps_mod = getattr(getattr(torch, "backends", None), "mps", None)
        return bool(mps_mod is not None and mps_mod.is_available())
    except Exception:
        return False


def _detect_mlx_whisper_available(apple_silicon: bool) -> bool:
    if not apple_silicon:
        return False
    try:
        return importlib.util.find_spec("mlx_whisper") is not None
    except (ImportError, ValueError):
        return False


def _detect_vaapi_device() -> Optional[str]:
    if sys.platform != "linux":
        return None
    for cand in ("/dev/dri/renderD128", "/dev/dri/renderD129"):
        if os.path.exists(cand) and os.access(cand, os.R_OK | os.W_OK):
            return cand
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# REAL 1-FRAME LAVFI FFMPEG ENCODER LADDER PROBE
# ═══════════════════════════════════════════════════════════════════════════════


def _list_ffmpeg_encoders(ffmpeg_path: str) -> set[str]:
    res = _run_probe([ffmpeg_path, "-hide_banner", "-encoders"], timeout=5)
    if not res or res.returncode != 0:
        return set()
    found: set[str] = set()
    for line in (res.stdout or "").splitlines():
        m = re.match(r"^\s*V[A-Z\.]{5}\s+([A-Za-z0-9_]+)\s", line)
        if m:
            found.add(m.group(1))
    return found


def _build_probe_cmd(ffmpeg_path: str, encoder: str, vaapi_device: Optional[str]) -> list[str]:
    base = [
        ffmpeg_path,
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=black:s=256x256:d=0.1:r=30",
        "-frames:v",
        "1",
    ]
    if encoder == "h264_nvenc":
        return [*base, "-c:v", "h264_nvenc", "-preset", "p1", "-pix_fmt", "yuv420p", "-f", "null", "-"]
    if encoder == "h264_videotoolbox":
        return [*base, "-c:v", "h264_videotoolbox", "-allow_sw", "0", "-pix_fmt", "yuv420p", "-f", "null", "-"]
    if encoder == "h264_qsv":
        return [*base, "-vf", "format=nv12", "-c:v", "h264_qsv", "-preset", "veryfast", "-f", "null", "-"]
    if encoder == "h264_amf":
        return [*base, "-c:v", "h264_amf", "-quality", "speed", "-pix_fmt", "yuv420p", "-f", "null", "-"]
    if encoder == "h264_vaapi":
        dev = vaapi_device or "/dev/dri/renderD128"
        return [
            ffmpeg_path,
            "-y",
            "-loglevel",
            "error",
            "-vaapi_device",
            dev,
            "-f",
            "lavfi",
            "-i",
            "color=black:s=256x256:d=0.1:r=30",
            "-vf",
            "format=nv12,hwupload",
            "-frames:v",
            "1",
            "-c:v",
            "h264_vaapi",
            "-f",
            "null",
            "-",
        ]
    return [*base, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-f", "null", "-"]


def _probe_single_encoder(ffmpeg_path: str, encoder: str, vaapi_device: Optional[str]) -> bool:
    cmd = _build_probe_cmd(ffmpeg_path, encoder, vaapi_device)
    try:
        res = run_subprocess_safe(cmd, timeout=3, check=False, text=True)
        return res.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def probe_verified_encoders(
    ffmpeg_path: str,
    *,
    os_name: str,
    nvidia_present: bool = False,
    vaapi_device: Optional[str] = None,
    force_refresh: bool = False,
) -> list[str]:
    """
    Probe OS-relevant FFmpeg H.264 encoders in parallel using real 1-frame `lavfi` encodes
    (<=3s timeout per probe, cached per FFmpeg binary path). Always ends with `libx264`.
    """
    global _CACHED_ENCODER_PROBE
    with _CACHE_LOCK:
        if not force_refresh and _CACHED_ENCODER_PROBE is not None and _CACHED_ENCODER_PROBE[0] == ffmpeg_path:
            return list(_CACHED_ENCODER_PROBE[1])

    listed = _list_ffmpeg_encoders(ffmpeg_path)
    if os_name == "macos":
        candidates = ["h264_videotoolbox"]
    elif os_name == "windows":
        candidates = []
        if nvidia_present:
            candidates.append("h264_nvenc")
        candidates.extend(["h264_qsv", "h264_amf"])
    else:
        candidates = ["h264_nvenc"]
        if vaapi_device:
            candidates.append("h264_vaapi")

    to_probe = [enc for enc in candidates if enc in listed]
    passed: dict[str, bool] = {}
    if to_probe:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(to_probe))) as pool:
            futures = {
                pool.submit(_probe_single_encoder, ffmpeg_path, enc, vaapi_device): enc
                for enc in to_probe
            }
            for fut in concurrent.futures.as_completed(futures):
                enc = futures[fut]
                try:
                    passed[enc] = bool(fut.result())
                except Exception:
                    passed[enc] = False

    verified = [enc for enc in candidates if passed.get(enc)]
    if "libx264" not in verified:
        verified.append("libx264")

    with _CACHE_LOCK:
        _CACHED_ENCODER_PROBE = (ffmpeg_path, list(verified))
    return verified


# ═══════════════════════════════════════════════════════════════════════════════
# RAW HOST DISCOVERY & CACHING
# ═══════════════════════════════════════════════════════════════════════════════


def collect_raw_hardware_info(ffmpeg_path: str = "ffmpeg", *, force_refresh: bool = False) -> dict[str, Any]:
    """Gather OS, CPU, RAM, GPU, and verified encoder data (cached after first scan)."""
    global _CACHED_RAW_INFO
    with _CACHE_LOCK:
        if not force_refresh and _CACHED_RAW_INFO is not None:
            return dict(_CACHED_RAW_INFO)

    os_name = normalize_os_name(sys.platform)
    arch = (platform.machine() or "x86_64").lower()
    apple_silicon = os_name == "macos" and arch in ("arm64", "aarch64")

    physical_cores, logical_cores, cpu_model = _detect_cpu_cores_and_model()
    ram_total_gb, ram_available_gb = _detect_ram_gb()
    nvidia_present, nvidia_name, vram_total_mb, vram_free_mb, cuda_available = _detect_nvidia_gpu()
    mps_available = _detect_mps_available()
    mlx_whisper_available = _detect_mlx_whisper_available(apple_silicon)
    vaapi_device = _detect_vaapi_device()
    win_adapters = _detect_windows_gpu_adapters() if os_name == "windows" else []

    verified_encoders = probe_verified_encoders(
        ffmpeg_path,
        os_name=os_name,
        nvidia_present=nvidia_present,
        vaapi_device=vaapi_device,
        force_refresh=force_refresh,
    )

    gpu_vendor = "cpu"
    gpu_name = "CPU Only"
    if nvidia_present:
        gpu_vendor = "nvidia"
        gpu_name = nvidia_name or "NVIDIA GPU"
    elif apple_silicon:
        gpu_vendor = "apple"
        gpu_name = cpu_model if "apple" in cpu_model.lower() else "Apple Silicon"
    elif win_adapters:
        amd_match = next((a for a in win_adapters if any(k in a.lower() for k in ("amd", "radeon"))), None)
        intel_match = next((a for a in win_adapters if any(k in a.lower() for k in ("intel", "iris", "arc", "uhd"))), None)
        if "h264_qsv" in verified_encoders and intel_match:
            gpu_vendor = "intel"
            gpu_name = intel_match
        elif "h264_amf" in verified_encoders and amd_match:
            gpu_vendor = "amd"
            gpu_name = amd_match
        elif amd_match:
            gpu_vendor = "amd"
            gpu_name = amd_match
        elif intel_match:
            gpu_vendor = "intel"
            gpu_name = intel_match
        else:
            gpu_name = win_adapters[0]
    elif os_name == "macos":
        gpu_vendor = "intel"
        gpu_name = "Intel Mac"

    info: dict[str, Any] = {
        "os_name": os_name,
        "platform_raw": sys.platform,
        "arch": arch,
        "cpu_model": cpu_model,
        "physical_cores": physical_cores,
        "logical_cores": logical_cores,
        "ram_total_gb": ram_total_gb,
        "ram_available_gb": ram_available_gb,
        "gpu_vendor": gpu_vendor,
        "gpu_name": gpu_name,
        "gpu_adapters": win_adapters,
        "vram_total_mb": vram_total_mb,
        "vram_free_mb": vram_free_mb,
        "cuda_available": cuda_available,
        "mps_available": mps_available,
        "mlx_whisper_available": mlx_whisper_available,
        "apple_silicon": apple_silicon,
        "vaapi_device": vaapi_device,
        "verified_encoders": verified_encoders,
    }
    with _CACHE_LOCK:
        _CACHED_RAW_INFO = dict(info)
    return info


# ═══════════════════════════════════════════════════════════════════════════════
# DETERMINISTIC 4-TIER AUTO-TUNING MATRIX
# ═══════════════════════════════════════════════════════════════════════════════


def _short_gpu_label(gpu_name: str, gpu_vendor: str, vram_total_mb: int) -> str:
    clean = (gpu_name or "").strip()
    if gpu_vendor == "cpu" or not clean or clean.lower() == "cpu only":
        return "CPU Safe Mode"
    clean = re.sub(r"^NVIDIA\s+GeForce\s+", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\s+Laptop\s+GPU$", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\s+Graphics$", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\(R\)|\(TM\)", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\s+", " ", clean).strip()
    if gpu_vendor == "nvidia" and vram_total_mb >= 1000 and "gb" not in clean.lower():
        gb = max(1, round(vram_total_mb / 1024))
        clean = f"{clean} {gb}GB"
    return clean[:28]


def _normalize_perf_mode(mode: Optional[str]) -> PerformanceMode:
    cleaned = (mode or "auto").strip().lower()
    if cleaned in ALLOWED_PERFORMANCE_MODES:
        return cleaned  # type: ignore[return-value]
    return "auto"


def compute_hardware_profile(
    raw: dict[str, Any],
    *,
    performance_mode: Optional[str] = "auto",
) -> HardwareProfile:
    """
    Deterministically map raw host hardware metrics + `performance_mode` override
    to a concrete `HardwareProfile` with safe AI models, encoders, and thread budgets.
    """
    os_name = normalize_os_name(str(raw.get("os_name") or raw.get("platform_raw") or "linux"))
    arch = str(raw.get("arch") or "x86_64").lower()
    apple_silicon = bool(raw.get("apple_silicon", os_name == "macos" and arch in ("arm64", "aarch64")))
    physical_cores = max(1, int(raw.get("physical_cores") or 2))
    logical_cores = max(physical_cores, int(raw.get("logical_cores") or physical_cores))
    ram_total_gb = max(1.0, float(raw.get("ram_total_gb") or 8.0))
    ram_available_gb = max(0.5, min(ram_total_gb, float(raw.get("ram_available_gb") or ram_total_gb * 0.5)))

    gpu_vendor = str(raw.get("gpu_vendor") or "cpu").lower()
    gpu_name = str(raw.get("gpu_name") or ("Apple Silicon" if apple_silicon else "CPU Only"))
    gpu_adapters = [str(a) for a in (raw.get("gpu_adapters") or [])]
    vram_total_mb = max(0, int(raw.get("vram_total_mb") or 0))
    vram_free_mb = max(0, int(raw.get("vram_free_mb") or 0))
    cuda_available = bool(raw.get("cuda_available", False))
    mps_available = bool(raw.get("mps_available", False)) and apple_silicon
    mlx_whisper_available = bool(raw.get("mlx_whisper_available", False)) and apple_silicon
    vaapi_device = raw.get("vaapi_device") or None

    raw_encoders = [str(e) for e in (raw.get("verified_encoders") or []) if str(e).strip()]
    verified_encoders: list[str] = []
    for enc in raw_encoders:
        if enc not in verified_encoders:
            verified_encoders.append(enc)
    if "libx264" not in verified_encoders:
        verified_encoders.append("libx264")
    primary_encoder = verified_encoders[0]

    # ── Assign base hardware tier ─────────────────────────────────────────────
    is_nvidia = gpu_vendor == "nvidia"
    if is_nvidia and cuda_available and vram_total_mb >= 7500:
        base_tier: HardwareTier = "tier_s"
    elif apple_silicon and ram_total_gb >= 15.0:
        base_tier = "tier_s"
    elif is_nvidia and cuda_available and vram_total_mb >= 5000:
        base_tier = "tier_a"
    elif apple_silicon and ram_total_gb >= 7.5:
        base_tier = "tier_a"
    elif is_nvidia and vram_total_mb >= 2000:
        base_tier = "tier_b"
    elif primary_encoder in ("h264_amf", "h264_qsv", "h264_vaapi") and ram_total_gb >= 7.5:
        base_tier = "tier_b"
    else:
        base_tier = "tier_c"

    mode = _normalize_perf_mode(performance_mode)
    tier: HardwareTier = base_tier

    # ── Thread budget leaving 1–2 cores free so OS stays responsive ───────────
    if logical_cores <= 2:
        safe_cpu_threads = 1
    elif logical_cores <= 4:
        safe_cpu_threads = max(1, logical_cores - 1)
    else:
        safe_cpu_threads = max(2, physical_cores - 1)

    whisper_cpu_threads = safe_cpu_threads
    if base_tier == "tier_c" and physical_cores <= 2:
        whisper_cpu_threads = max(1, logical_cores - 1)

    # ── Base Whisper / Demucs / FPS config per tier ───────────────────────────
    # CRITICAL INVARIANT: faster-whisper NEVER receives device="mps"!
    whisper_backend = "faster-whisper"
    whisper_model_size = "base"
    whisper_device = "cpu"
    whisper_compute_type = "int8"
    whisper_beam_size = 1
    audio_shield_mode = "lightweight_ffmpeg"
    demucs_device = "cpu"
    max_fps = 60
    smart_30fps_cap = False

    if base_tier == "tier_s":
        if is_nvidia and cuda_available:
            whisper_model_size = "large-v3-turbo" if vram_total_mb >= 10000 else "medium"
            whisper_device = "cuda"
            whisper_compute_type = "float16" if vram_total_mb >= 10000 else "int8_float16"
            whisper_beam_size = 2
            audio_shield_mode = "demucs_cuda"
            demucs_device = "cuda"
        else:
            # Apple Silicon >= 16 GB unified memory
            if mlx_whisper_available:
                whisper_backend = "mlx-whisper"
                whisper_model_size = "medium"
            else:
                whisper_model_size = "medium"
            whisper_device = "cpu"
            whisper_compute_type = "int8"
            whisper_beam_size = 2
            audio_shield_mode = "demucs_mps" if mps_available else "lightweight_ffmpeg"
            demucs_device = "mps" if mps_available else "cpu"
        max_fps = 60
        smart_30fps_cap = False
    elif base_tier == "tier_a":
        if is_nvidia and cuda_available:
            whisper_model_size = "medium"
            whisper_device = "cuda"
            whisper_compute_type = "int8_float16"
            whisper_beam_size = 2
            audio_shield_mode = "demucs_cuda"
            demucs_device = "cuda"
        else:
            # Apple Silicon 8 GB unified memory (memory-safe defaults)
            if mlx_whisper_available:
                whisper_backend = "mlx-whisper"
            whisper_model_size = "small"
            whisper_device = "cpu"
            whisper_compute_type = "int8"
            whisper_beam_size = 1
            audio_shield_mode = "lightweight_ffmpeg"
            demucs_device = "mps" if mps_available else "cpu"
        max_fps = 60
        smart_30fps_cap = False
    elif base_tier == "tier_b":
        if is_nvidia and cuda_available and vram_total_mb >= 3800:
            whisper_model_size = "small"
            whisper_device = "cuda"
            whisper_compute_type = "int8"
            whisper_beam_size = 2
        else:
            whisper_model_size = "small"
            whisper_device = "cpu"
            whisper_compute_type = "int8"
            whisper_beam_size = 1
        audio_shield_mode = "lightweight_ffmpeg"
        demucs_device = "cpu"
        max_fps = 60
        smart_30fps_cap = False
    else:
        # tier_c: CPU-safe low-spec laptop
        whisper_model_size = "base" if (ram_total_gb <= 8.5 or physical_cores <= 2) else "small"
        whisper_device = "cpu"
        whisper_compute_type = "int8"
        whisper_beam_size = 1
        audio_shield_mode = "lightweight_ffmpeg"
        demucs_device = "cpu"
        max_fps = 30 if (ram_total_gb <= 8.5 and physical_cores <= 2) else 60
        smart_30fps_cap = True

    # ── Apply user Performance Mode override safely (respecting hard ceilings) ─
    mode_note = f"Auto-tuned for {_TIER_LABELS[base_tier]}"
    if mode == "quality":
        if base_tier == "tier_a" and is_nvidia and cuda_available:
            whisper_model_size = "large-v3-turbo"
            whisper_beam_size = 3
            mode_note = "Quality mode stepped Whisper up (sequential VRAM lock enforced)"
        elif base_tier == "tier_a" and apple_silicon:
            whisper_model_size = "medium"
            whisper_beam_size = 2
            mode_note = "Quality mode stepped Apple Silicon Whisper to medium (CPU int8)"
        elif base_tier == "tier_b":
            whisper_model_size = "medium" if ram_total_gb >= 12.0 else "small"
            whisper_beam_size = 2
            mode_note = "Quality mode increased Whisper accuracy inside RAM/VRAM limits"
        elif base_tier == "tier_c":
            whisper_model_size = "small" if ram_total_gb >= 7.5 else "base"
            whisper_beam_size = 2
            smart_30fps_cap = False
            mode_note = "Quality mode enabled higher accuracy while protecting CPU headroom"
        else:
            whisper_beam_size = min(4, whisper_beam_size + 1)
            mode_note = "Quality mode enabled maximum beam accuracy"
    elif mode == "balanced":
        if base_tier == "tier_s":
            whisper_model_size = "medium"
            tier = "tier_a"
        smart_30fps_cap = base_tier == "tier_c"
        mode_note = "Balanced mode prioritizing crisp quality and smooth system responsiveness"
    elif mode == "eco":
        whisper_model_size = "small" if whisper_device == "cuda" else "base"
        whisper_beam_size = 1
        whisper_cpu_threads = max(1, physical_cores // 2)
        safe_cpu_threads = max(1, physical_cores // 2)
        audio_shield_mode = "lightweight_ffmpeg"
        demucs_device = "cpu"
        smart_30fps_cap = True
        max_fps = 30
        tier = "tier_c" if base_tier in ("tier_b", "tier_c") else "tier_b"
        mode_note = "Eco mode lowers CPU/power draw for quiet fans and battery life"

    # Hard safety invariant: CTranslate2 faster-whisper NEVER receives "mps"
    if whisper_backend == "faster-whisper" and whisper_device not in ("cuda", "cpu"):
        whisper_device = "cpu"

    enc_short = _ENCODER_SHORT_LABELS.get(primary_encoder, primary_encoder)
    gpu_short = _short_gpu_label(gpu_name, gpu_vendor, vram_total_mb)
    badge_label = f"{gpu_short} · {enc_short} · {_TIER_LABELS[tier]}"

    tier_reason = (
        f"{mode_note}: {whisper_model_size} ({whisper_backend if whisper_backend == 'mlx-whisper' else f'{whisper_device} {whisper_compute_type}'}) "
        f"+ {enc_short} ({safe_cpu_threads} threads)"
    )

    return HardwareProfile(
        os_name=os_name,
        platform_raw=str(raw.get("platform_raw") or sys.platform),
        arch=arch,
        cpu_model=str(raw.get("cpu_model") or arch),
        physical_cores=physical_cores,
        logical_cores=logical_cores,
        ram_total_gb=round(ram_total_gb, 2),
        ram_available_gb=round(ram_available_gb, 2),
        gpu_vendor=gpu_vendor,
        gpu_name=gpu_name,
        gpu_adapters=gpu_adapters,
        vram_total_mb=vram_total_mb,
        vram_free_mb=vram_free_mb,
        cuda_available=cuda_available,
        mps_available=mps_available,
        mlx_whisper_available=mlx_whisper_available,
        apple_silicon=apple_silicon,
        vaapi_device=vaapi_device,
        verified_encoders=verified_encoders,
        primary_encoder=primary_encoder,
        base_tier=base_tier,
        tier=tier,
        performance_mode=mode,
        whisper_backend=whisper_backend,
        whisper_model_size=whisper_model_size,
        whisper_device=whisper_device,
        whisper_compute_type=whisper_compute_type,
        whisper_cpu_threads=whisper_cpu_threads,
        whisper_beam_size=whisper_beam_size,
        audio_shield_mode=audio_shield_mode,
        demucs_device=demucs_device,
        max_fps=max_fps,
        smart_30fps_cap=smart_30fps_cap,
        safe_cpu_threads=safe_cpu_threads,
        low_priority_workers=True,
        badge_label=badge_label,
        tier_reason=tier_reason,
        picker_label=get_picker_label_for_os(os_name),
    )


def get_hardware_profile(
    ffmpeg_path: Optional[str] = None,
    *,
    performance_mode: Optional[str] = None,
    force_refresh: bool = False,
) -> HardwareProfile:
    """Return the active host `HardwareProfile` using cached raw discovery & encoder probes."""
    resolved_ff = ffmpeg_path or discover_binary("ffmpeg") or "ffmpeg"
    if performance_mode is None:
        try:
            from app.config import get_settings

            performance_mode = getattr(get_settings(), "performance_mode", "auto")
        except Exception:
            performance_mode = "auto"
    raw = collect_raw_hardware_info(resolved_ff, force_refresh=force_refresh)
    return compute_hardware_profile(raw, performance_mode=performance_mode)
