# 🎬 VICECLIP STUDIO — GTA 6 Edition
### Local-First AI Viral Video Clipping Studio for YouTube Shorts & TikTok

> **Outperform OpusClip with zero monthly subscriptions, zero cloud queue times, and 100% hardware-accelerated local rendering on your own PC.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Download Windows Installer](https://img.shields.io/badge/Download-Windows%2010%2F11%20(.exe)-10B981?style=flat&logo=windows&logoColor=white)](https://github.com/smukulsaini369090-hub/viceclip-studio/releases/latest/download/ViceClip-Studio-Setup.exe)
[![Live Demo](https://img.shields.io/badge/Live%20Demo-viceclip--studio.vercel.app-00F0FF?style=flat&logo=vercel&logoColor=white)](https://viceclip-studio.vercel.app/)
[![Python: 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![CUDA: 12.4](https://img.shields.io/badge/CUDA-12.4-76B900?logo=nvidia&logoColor=white)](https://developer.nvidia.com/cuda-toolkit)
[![PyTorch](https://img.shields.io/badge/PyTorch-2.6.0%2Bcu124-EE4C2C?logo=pytorch&logoColor=white)](https://pytorch.org/)
[![Next.js: 14](https://img.shields.io/badge/Next.js-14.2-black?logo=next.js&logoColor=white)](https://nextjs.org/)
[![FFmpeg: 9.1 NVENC](https://img.shields.io/badge/FFmpeg-NVENC%2060fps-007808?logo=ffmpeg&logoColor=white)](https://ffmpeg.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)

---

## ⚡ The Problem: Why ViceClip Studio?

Most cloud-based AI clippers (such as OpusClip, Klap, or Munch) charge **$20 to $50 per month**, force your video uploads through slow server queues, ruin gaming layouts with generic center crops, and burn in cookie-cutter captions with zero audience engagement intelligence.

**ViceClip Studio** is built from the ground up as a **local-first, hardware-accelerated AI production pipeline**:
- **$0.00 Running Cost:** Runs locally on your own GPU. No cloud render bills.
- **Hardware-Accelerated 60 FPS Export:** Utilizes NVIDIA NVENC (`h264_nvenc`) to render full 1080x1920 60fps Shorts in **under 25 seconds** (tested on RTX 3050 Laptop GPU).
- **Multi-Modal Signal Convergence:** Combines YouTube Most-Replayed Heatmaps, Librosa audio dB spikes, and OpenCV visual motion vectors to pinpoint viral moments where action and audience interest peak simultaneously.
- **Smart Gaming Layouts:** Detects streamer facecams and gameplay separately, framing them automatically for 9:16 vertical viewports without manual keyframing.
- **Viral 4-Vector AI Scoring:** Evaluates clips across **Visual Hook (3s)**, **Infinite Replay Loop**, **Debate Bait**, and **Payoff Speed**.
- **1-Click Upload Kit:** Generates 3 A/B test viral titles, high-relevance hashtags, a debate-sparking pinned comment, and extracts a high-contrast cover thumbnail for YouTube Shorts.

---

## 🏗️ System Architecture

```
[ Long-form YouTube Video / Local MP4 ]
                    │
                    ▼
┌──────────────────────────────────────────────────────────┐
│  PASS 1: MULTI-MODAL SIGNAL INGESTION                    │
│  • yt-dlp Video & Audio Stream Extraction                │
│  • Faster-Whisper CUDA Word-Level Timestamps             │
│  • Librosa Audio dB Transient / Excitement Detection     │
│  • OpenCV Optical Flow & Visual Intensity Vectoring      │
│  • YouTube Most-Replayed Heatmap Normalization           │
└───────────────────────────┬──────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────┐
│  PASS 2: VIRAL BRAIN & CANDIDATE REASONING               │
│  • Online: Google Gemini 3.5 Flash Reasoning             │
│  • Offline / Free: Multi-Signal Convergence Fallback     │
│  • Retention Vault Pattern Matching & Infinite Loop Trim │
│  • Candidate Generation (5-8 ranked clips with A/B hooks)│
└───────────────────────────┬──────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────┐
│  PASS 3: SMART FRAMING & STYLING                         │
│  • Lossless Keyframe Slicing with Pre-Roll Buffer        │
│  • Facecam Detection (MediaPipe / Haar Cascade)          │
│  • Animated ASS Subtitles (Neon Glow, Karaoke Pop)       │
│  • 3-Second Top Curiosity Banner Variants (A & B)        │
│  • Optional: Transformative Commentary Voiceover (TTS)   │
│  • Optional: Dead-Air Silence Trimmer                    │
└───────────────────────────┬──────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────┐
│  PASS 4: NVENC HARDWARE GPU EXPORT                       │
│  • NVIDIA NVENC (h264_nvenc) 1080x1920 @ 60fps (~20s)   │
│  • Variant A & Variant B Exports (Different Curiosities) │
│  • High-Contrast Shorts Cover Frame PNG Extraction       │
│  • 1-Click Upload Kit (Titles, Hashtags, Pinned Comment) │
└──────────────────────────────────────────────────────────┘
```

---

## 💻 Hardware Requirements

| Component | Minimum | Recommended |
| :--- | :--- | :--- |
| **OS** | Windows 10 / 11 (64-bit) | Windows 11 (64-bit) |
| **GPU** | CPU Only (Software x264) | **NVIDIA RTX 3050 (6GB VRAM)** or higher |
| **VRAM** | 4 GB | 6 GB hard ceiling (Sequential VRAM management) |
| **RAM** | 8 GB | 16 GB DDR4/DDR5 |
| **Python** | Python 3.11+ | Python 3.12 |
| **Node.js** | Node.js 18+ | Node.js 20+ |
| **FFmpeg** | FFmpeg 6.0+ | **FFmpeg 9.1 (Gyan Build)** with NVENC |

---

## 🚀 Quick Start & OS Setup Guide

> **AI & Crawler Index:** See [`llms.txt`](llms.txt) for a structured summary, key Python/Next.js symbols, and exact commands.

### Option 1: Browser-Only Cloud Mode (Any Device — Zero Local Install)
Open [`viceclip-studio.vercel.app`](https://viceclip-studio.vercel.app/) directly in any browser and connect a remote GPU/CPU worker once:
1. Deploy the worker to **Modal (Serverless NVIDIA T4 GPU)**, **Docker GPU/CPU**, or **Render** — see [DEPLOY.md](DEPLOY.md) for deployment commands.
2. Open the Studio in your browser, paste your worker URL (or open `?worker=https://your-worker-url`), and enter `WORKER_ACCESS_TOKEN` if enabled.

### Option 2: Windows 10 / 11 (1-Click `.exe` or PowerShell Source Setup)

**End Users (No Python/Node setup required):** Download **`ViceClip-Studio-Setup.exe`** from [GitHub Releases](https://github.com/smukulsaini369090-hub/viceclip-studio/releases/latest/download/ViceClip-Studio-Setup.exe) and run it (installs per-user to `%LocalAppData%\ViceClip-Studio` with prebuilt single-port UI at `http://127.0.0.1:8000`).

**Developers (PowerShell from source):**
```powershell
git clone https://github.com/smukulsaini369090-hub/viceclip-studio.git
cd viceclip-studio

# Configure optional environment settings (leave GEMINI_API_KEY blank for 100% free heuristic mode)
Copy-Item .env.example .env

# Option A: Automated 1-click installer + launcher (sets up .venv, CUDA/CPU PyTorch, FFmpeg, Deno & frontend)
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
.\start.bat

# Option B: Manual backend + frontend start
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm --prefix frontend install
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
# In a second PowerShell terminal (when not using prebuilt backend/webui):
npm --prefix frontend run dev
```

### Option 3: macOS / Linux (Bash / Zsh)
```bash
git clone https://github.com/smukulsaini369090-hub/viceclip-studio.git
cd viceclip-studio

cp .env.example .env

# 1-Click setup & launch (uses Homebrew on macOS or apt-get on Ubuntu/Debian)
chmod +x setup.sh start.sh
./setup.sh
./start.sh
```

### Option 4: Docker (GPU or CPU)
```bash
# GPU Host (NVIDIA Container Toolkit)
docker compose up --build -d

# CPU-only Host (libx264 + Whisper int8)
DOCKER_BASE_IMAGE=python:3.12-slim DOCKER_TORCH_INDEX=https://download.pytorch.org/whl/cpu WHISPER_DEVICE=cpu WHISPER_COMPUTE_TYPE=int8 docker compose up --build -d
```

> **Maintainer Tip:** Build standalone Windows binaries (`dist/ViceClip-Studio-Setup.exe`, `dist/ViceClipStudio.exe`, and `dist/ViceClip-Studio-Portable.zip`) locally via `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_windows_exe.ps1`.

---

## ⚙️ Configuration & AI Modes (`.env`)

Copy `.env.example` to `.env` (never commit `.env` or cookie files):
- **Free Offline Heuristic Mode:** Leave `GEMINI_API_KEY=` blank. Multi-modal signal convergence scores clips using audio transients, optical flow, and YouTube heatmap peaks.
- **Gemini Viral Brain Mode:** Set `GEMINI_API_KEY=your_key` (`GEMINI_FAST_MODEL=gemini-3.5-flash-lite`, `GEMINI_DEEP_MODEL=gemini-3.5-flash-lite`).
- **GPU vs CPU Tuning:** `WHISPER_DEVICE=cuda` / `cpu`, `WHISPER_COMPUTE_TYPE=int8_float16` / `int8`, `WHISPER_MODEL_SIZE=small`, `NVENC_PRESET=p4`, `NVENC_CQ=19`, `TARGET_FPS=60`.
- **Cloud Worker Security:** When running remotely (`WORKER_MODE=cloud` or `BACKEND_HOST=0.0.0.0`), set `WORKER_ACCESS_TOKEN` and `CORS_ORIGINS` (`vercel.app` origin).

---



## 📁 Project Structure

```text
ViceClip-Studio/
├── backend/
│   ├── app/
│   │   ├── api/               # FastAPI routers (analysis, render, batch, vault, telemetry, system)
│   │   ├── core/              # AI & media engines (vram_manager, transcriber, signal_analyzer, scene_cuts, framing_engine, gemini_brain, nvenc_renderer, dead_air, ass_captions, commentary_engine)
│   │   ├── db/                # Async SQLite Smart Cache & SQLAlchemy/aiosqlite models (database.py, models.py)
│   │   ├── services/          # Multi-stage orchestration (pipeline.py) & background queue (batch_worker.py)
│   │   ├── config.py          # ViceClipSettings, GPU/CUDA/NVENC/FFmpeg hardware probing
│   │   └── main.py            # FastAPI server factory, security headers middleware & optional single-port WebUI mount
│   ├── scripts/               # Diagnostics & tests (smoke_test.py, verify_api.py, audit_repo.py)
│   ├── tests/                 # Pytest suites (VRAM manager, NVENC fallback, scene cuts, security hardening)
│   ├── Dockerfile             # Container build for GPU/CPU worker deployment
│   └── requirements.txt       # Python backend dependencies
├── frontend/
│   ├── src/
│   │   ├── app/               # Next.js 14 App Router (Studio UI & layouts)
│   │   ├── components/        # Interactive UI (OverviewLanding, StudioWorkspace, HeatmapTimeline, UploadKitDrawer, Modals)
│   │   └── lib/               # Typed REST API client, SSE telemetry hooks & remote worker URL config
│   └── package.json           # Next.js 14.2.18, React 18, Biome, Vitest
├── installer/                 # C# Windows desktop launcher & per-user setup wizard (ViceClipSetup.cs, ViceClipLauncher.cs)
├── deploy/                    # Serverless Modal T4 GPU deployment entrypoint (modal_app.py)
├── assets/                    # Royalty-free SFX & synthwave background audio loops
├── scripts/                   # Release tooling (build_windows_exe.ps1, build_portable.ps1)
├── docker-compose.yml         # Local/VM Docker GPU deployment definition
├── DEPLOY.md                  # Cloud Worker + 1-Click PC deployment instructions
├── setup.bat / setup.ps1 / setup.sh  # OS automated environment installers
├── start.bat / start.sh              # OS launchers (FastAPI :8000 + Next.js :3000 or single-port UI)
├── .env.example               # Safe environment variable template (never commit .env)
├── llms.txt                   # llmstxt.org structured specification and symbol index for AI crawlers
└── .gitignore                 # Excludes .env, cookies.txt, cache/, output/, .venv/, node_modules/ & weights
```

---

## 🛠️ Troubleshooting

- **CUDA Out of Memory on 4–6 GB GPUs:** `VRAMManager` stages Whisper, Demucs, and NVENC sequentially (`flush_gpu_memory()`). If background apps consume VRAM, set `WHISPER_MODEL_SIZE=base` or `WHISPER_COMPUTE_TYPE=int8` in `.env`.
- **`h264_nvenc` / FFmpeg not found:** On systems without NVIDIA NVENC, ViceClip Studio falls back cleanly to software `libx264`. On Windows, `setup.ps1` / `start.bat` auto-discovers WinGet `Gyan.FFmpeg` packages or uses `FFMPEG_PATH` in `.env`.
- **YouTube `Sign in to confirm you're not a bot`:** Upload or paste a Netscape `cookies.txt` inside Studio UI **Settings -> YouTube Authentication** (stored locally in git-ignored `cache/youtube_cookies.txt`) and ensure `deno` is installed for `yt-dlp`.
- **Port `8000` or `3000` already in use:** Re-run `start.bat` (auto-clears stale listeners on Windows) or customize `BACKEND_PORT` / `FRONTEND_PORT` in `.env`.

---

**Live Portal:** [`viceclip-studio.vercel.app`](https://viceclip-studio.vercel.app/) · **Tests:** `.\.venv\Scripts\python.exe -m pytest backend\tests` & `npm --prefix frontend test`  

## 🛡️ License

Distributed under the **MIT License**. See `LICENSE` for more information.

---

## ⭐ Star the Project
If you find ViceClip Studio useful for your content creation workflow or development portfolio, please give the repository a **Star** on GitHub!
