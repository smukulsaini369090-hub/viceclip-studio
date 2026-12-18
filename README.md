# ViceClip Studio (v2.0)

### Universal, Hardware-Adaptive Local-First AI Shorts Workstation

Turn long-form **YouTube URLs** or **local PC/Mac recordings** (OBS, ShadowPlay, mobile HDR, multi-track `.mkv`) into broadcast-mastered `1080×1920` H.264 Shorts with kinetic captions, smart facecam/gameplay framing, `-14.0 LUFS` audio mastering, and A/B curiosity hooks — with zero monthly cloud fees.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Download Windows EXE](https://img.shields.io/badge/Download-ViceClipStudio.exe-10B981?style=flat&logo=windows&logoColor=white)](https://github.com/smukulsaini369090-hub/viceclip-studio/releases/latest/download/ViceClipStudio.exe)
[![Live Demo](https://img.shields.io/badge/Web%20Portal-viceclip--studio.vercel.app-00F0FF?style=flat&logo=vercel&logoColor=white)](https://viceclip-studio.vercel.app/)
[![Python: 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Next.js: 14.2](https://img.shields.io/badge/Next.js-14.2-black?logo=next.js&logoColor=white)](https://nextjs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)

---

## Core Capabilities

- **Dual Video Ingest (YouTube + Local PC/Mac):**
  - **YouTube URL:** Turbo metadata/audio fetch + section-only 1080p HTTP range slicing (`yt-dlp`, optional `aria2c` & `deno`).
  - **Local Video Zero-Copy Reference Mode:** Native Windows File Explorer (`OpenFileDialog`) or macOS Finder (`osascript`) picker analyzes and slices straight from disk with **0 bytes copied** and **never modifies or deletes user originals**.
  - **8 MB Resumable Chunked Upload:** Universal drag-and-drop fallback supporting `.mp4`, `.mkv`, `.mov`, `.webm`, `.avi`, `.flv`, `.ts`, `.m4v`, **OBS multi-track audio** (`auto_mix` or single stream), **VFR → CFR locking**, **10-bit HDR → 8-bit SDR `bt709`**, **90°/270° rotation normalization**, and silent/no-audio videos.
- **4-Pass Production Pipeline:**
  1. **Pass 1 — Signal Ingest:** `faster-whisper` (CUDA `int8_float16` / CPU `int8`, or optional `mlx-whisper` on `arm64` macOS), audio dB spikes, OpenCV visual motion spikes, and YouTube Most-Replayed heatmaps (or local excitement curve).
  2. **Pass 2 — Viral Reasoning:** Optional Gemini API 4-vector scoring (`Visual Hook`, `Replay Loop`, `Debate Bait`, `Payoff Speed`), offline multi-signal heuristic engine, or free Manual Gemini Web Mode.
  3. **Pass 3 — Keyframe-Safe Slicing:** Pre-roll buffered cuts, PySceneDetect camera-cut snapping, VFR/HDR/SAR normalization, and atomic `.tmp` replacement.
  4. **Pass 4 — Broadcast Export:** Click-free `acrossfade` dead-air trim, optional Demucs/FFmpeg vocal EQ shield, optional Kokoro-ONNX / edge-tts commentary, unified 2-pass `-14.0 LUFS / -1.0 dBTP` mastering, MediaPipe/Haar dynamic framing + 35/65 split screen, kinetic ASS captions (Hinglish or Pure English), Dual-Hook A/B export (`+faststart` `moov`-before-`mdat`, `bt709`, `yuv420p`), Laplacian sharpest `cover.png`, and 1-Click Upload Kit.
- **Accessible Dark Workstation UI:** Single-port static bundle (`:8000`) & Vercel web frontend (`frontend/`), live Hardware Engine pill & specs popover, `Performance Mode` selector (`Auto | Quality | Balanced | Eco`), OS-aware picker label, keyboard shortcuts (`?`, `Space`, `J/K/L`, `I/O`, `←/→`), and consistent modal focus trapping (`Tab`/`Shift+Tab`/`Escape`).

---

## Universal Hardware-Adaptive Engine

At startup, `backend/app/core/hardware_profile.py` inspects OS, CPU arch/cores, RAM, GPU/VRAM, and runs cached parallel 1-frame `lavfi` FFmpeg test encodes (never trusting `ffmpeg -encoders` alone) to pick the fastest verified encoder ladder:

| OS | Probe Priority Order | Universal Fallback |
| :--- | :--- | :--- |
| **Windows** | `h264_nvenc` (if NVIDIA) → `h264_qsv` (Intel) → `h264_amf` (AMD) | `libx264` |
| **macOS** | `h264_videotoolbox` (Apple Silicon M1–M4 / Intel) | `libx264` |
| **Linux / Docker** | `h264_nvenc` → `h264_vaapi` (when `/dev/dri/renderD128` writable) | `libx264` |

| Tier | Machine Profile | Whisper Engine | Audio Shield Default | Video Encode Budget |
| :--- | :--- | :--- | :--- | :--- |
| **Tier S** | NVIDIA ≥ 8 GB VRAM **or** Apple Silicon ≥ 16 GB RAM | CUDA `large-v3-turbo`/`medium` · Mac `mlx-whisper` or `medium` (`cpu int8`) | Demucs CUDA / MPS | Primary HW encoder, 1080p@60fps |
| **Tier A** | NVIDIA 5–7.9 GB (e.g. RTX 3050 6GB) **or** Apple Silicon 8–15.9 GB | NVIDIA `medium` (`cuda int8_float16`, locked) · Mac `small` (`cpu int8`) | NVIDIA sequential Demucs CUDA · Mac lightweight FFmpeg EQ | Primary HW encoder, 1080p@60fps |
| **Tier B** | NVIDIA 2–4.9 GB (GTX 1650/RTX 3050 4GB) **or** AMD AMF / Intel QSV | `small` (`cuda int8` if ≥ 4 GB VRAM, else `cpu int8`) | Lightweight FFmpeg EQ | Primary HW encoder → `libx264`, up to 60fps |
| **Tier C** | CPU-only / ≤ 8 GB RAM / ≤ 4 physical cores | `base`/`small` (`cpu int8`, capped threads) | Lightweight FFmpeg EQ | `libx264 -preset veryfast`, smart 30fps cap |

> **Technical note:** CTranslate2 (`faster-whisper`) does **not** support PyTorch `mps` or AMD ROCm on Windows. ViceClip Studio never passes `device="mps"` to `faster-whisper`; Apple Silicon uses `cpu int8` (or optional `mlx-whisper` if installed) while PyTorch/Demucs uses `mps` with `PYTORCH_ENABLE_MPS_FALLBACK=1`.

Override tuning anytime via **Settings → Hardware Engine & Performance Mode** (`Auto`, `Quality`, `Balanced`, `Eco`), persisted across restarts.

---

## Quick Start

### 1. Windows 10 / 11 (1-Click Single EXE — Recommended)
Download **`ViceClipStudio.exe`** from [GitHub Releases](https://github.com/smukulsaini369090-hub/viceclip-studio/releases/latest/download/ViceClipStudio.exe) and run it:
- Installs per-user into `%LocalAppData%\ViceClip-Studio` (no admin password needed).
- Probes `nvidia-smi` VRAM: installs **CUDA 12.4 PyTorch** only on NVIDIA GPUs with ≥ 4 GB VRAM; otherwise installs the lightweight **CPU-only PyTorch wheel** (saves ~2.5 GB on Intel/AMD/2 GB/CPU laptops).
- Serves the bundled single-port Studio UI on `http://127.0.0.1:8000` with Win32 Job Object child cleanup.

Verify download integrity against `SHA256SUMS.txt`:
```powershell
Get-FileHash .\ViceClipStudio.exe -Algorithm SHA256
```

**Windows from source:**
```powershell
git clone https://github.com/smukulsaini369090-hub/viceclip-studio.git
cd viceclip-studio
Copy-Item .env.example .env
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
.\start.bat
```

### 2. macOS (Apple Silicon M1–M4 & Intel)
Download and unzip **`ViceClip-Studio-Portable.zip`** (or clone this repo):
```bash
chmod +x setup_macos.sh start_macos.command scripts/build_macos_app.sh
./setup_macos.sh
./start_macos.command
```
Optionally build a Finder-clickable launcher bundle (`dist/ViceClip Studio.app`):
```bash
./scripts/build_macos_app.sh
```

### 3. Linux / Docker / Cloud Worker
```bash
# Linux source setup
chmod +x setup.sh start.sh && ./setup.sh && ./start.sh

# Docker GPU
docker compose up --build -d

# Docker CPU-only
DOCKER_BASE_IMAGE=python:3.12-slim DOCKER_TORCH_INDEX=https://download.pytorch.org/whl/cpu \
  WHISPER_DEVICE=cpu WHISPER_COMPUTE_TYPE=int8 docker compose up --build -d
```
For connecting the hosted Vercel portal (`https://viceclip-studio.vercel.app/`) to a Modal/Render worker, see [DEPLOY.md](DEPLOY.md).

---

## Security & Privacy Guarantees

- **Local-First & Sacred Originals:** Files opened via Zero-Copy Reference Mode are read-only; error rollbacks, orphan GC, cache deletion, and temp cleanup never modify or delete user originals.
- **Loopback-Only Native Actions:** `/api/ingest/local/pick` and `/api/open-output-folder` strictly enforce direct `127.0.0.1`/`::1` callers and reject `X-Forwarded-For`, `Forwarded`, and `X-Real-IP` proxy headers.
- **Path & Media Confinement:** Strict `validate_safe_id`, `.is_relative_to(...)` workspace bounds, allowlisted `GET/HEAD /cache/{video_id}/{filename}` (blocking SQLite DB, WAL/SHM, cookies, and `_local_*` staging with `404`), and optional `WORKER_ACCESS_TOKEN` protection in cloud mode.
- **Secret Hygiene:** `repr=False` on sensitive Pydantic fields, `SecretRedactingFilter` on logs/SSE events, and raw `input` stripping on FastAPI `422` validation responses.

---

## Architecture & Repository Layout

```text
ViceClip-Studio/
├── backend/
│   ├── app/api/          # analysis, batch, local_ingest, render, system, telemetry, vault
│   ├── app/core/         # hardware_profile, video_encoder, vram_manager, proc_utils, errors,
│   │                     # slicer, dead_air, audio_shield, commentary_engine, framing_engine,
│   │                     # ass_captions, vision_zoom, transcriber, signal_analyzer, nvenc_renderer
│   ├── app/db/           # Async SQLite (WAL, busy_timeout=5000, idempotent migrations, indexes)
│   ├── app/services/     # pipeline.py, local_extractor.py, batch_worker.py
│   ├── webui/            # Prebuilt static Next.js export served on :8000
│   └── tests/            # Full CPU-safe pytest suite incl. 8-machine matrix & media quality gate
├── frontend/
│   ├── src/app/          # Next.js 14.2 App Router (Vercel + NEXT_EXPORT=1 static parity)
│   ├── src/components/   # StudioWorkspace, LocalVideoPanel, Header, SettingsModal, OverviewLanding, etc.
│   ├── src/hooks/        # useDialogFocusTrap (accessible Tab/Shift+Tab/Escape focus management)
│   └── tests/            # Vitest unit & accessibility tests
├── installer/            # Unified C# 5.0 ViceClipLauncher.cs + icon generator
├── scripts/              # build_windows_exe.ps1, build_portable.ps1, build_macos_app.sh
├── setup.ps1 / start.bat # Windows hardware-aware installer & launcher
├── setup_macos.sh / start_macos.command # macOS Apple Silicon & Intel setup & launcher
├── setup.sh / start.sh   # Linux/Unix setup & launcher
├── CHANGELOG.md          # Release history
└── RELEASE_NOTES_v2.0.0.md
```

---

## Verification Commands

```powershell
# Backend compile, lint, and full CPU-safe suite (incl. 8-machine matrix + media quality gate)
.\.venv\Scripts\python.exe -m compileall -q backend\app backend\scripts
ruff check backend/app backend/scripts --select E9,F63,F7,F82
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m pytest backend/tests -v

# Frontend typecheck, Vitest, standard build (Vercel), and static export (single-port EXE)
.\frontend\node_modules\.bin\tsc.cmd -p frontend\tsconfig.json --noEmit
npm --prefix frontend test -- --run
npm --prefix frontend run build
$env:NEXT_EXPORT = "1"; npm --prefix frontend run build

# Rebuild Windows single-EXE & portable archive
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\build_windows_exe.ps1
```

## License

MIT License — see [LICENSE](LICENSE).
