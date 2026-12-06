# ViceClip-Studio Architecture

## Stack & Ports
- **Frontend:** Next.js `14.2.18`, React `18.3`, Tailwind CSS `3.4` (`frontend/`, port `:3000`).
- **Backend:** FastAPI, Python `3.12` (`backend/`, `127.0.0.1:8000`, `.venv\Scripts\python.exe`).
- **Database:** Async SQLite (`aiosqlite`, WAL mode) at `cache/viceclip_studio.db` (`Settings.db_path` in `backend/app/config.py`).

## 4-Pass Pipeline & Hardware Rules
1. **Pass 1 (Ingest):** `yt-dlp` extraction, `faster-whisper` (CUDA), `librosa` audio spikes, OpenCV visual vectors.
2. **Pass 2 (Viral Brain):** `google-genai` (`gemini_brain.py`) with zero-cost web paste & heuristic fallback (`heuristic_clips.py`).
3. **Pass 3 (Framing & Audio):** Keyframe slicing, MediaPipe facecam tracking, ASS subtitles, `dead_air.py`, `edge-tts`, `demucs`.
4. **Pass 4 (Export):** NVIDIA NVENC `h264_nvenc` (`1080x1920@60fps`), A/B variants, cover PNGs.
- **6 GB VRAM Ceiling:** RTX 3050 sequential GPU lock via `backend/app/core/vram_manager.py` (`GPUStage` + `flush_gpu_memory()`).

## Security & Verification Gates
- **Secrets/Ignores:** `.env` stays local; `.gitignore`, `.geminiignore`, and `.antigravityignore` exclude `.env*`, `cache/`, `output/`, `*.db`, `*.mp4`.
- **Frontend Checks:** `frontend\node_modules\.bin\tsc.cmd -p frontend\tsconfig.json --noEmit` & `npm --prefix frontend run build`.
- **Backend Checks:** `.venv\Scripts\python.exe -m compileall -q backend/app`, `backend\scripts\test_url_parser.py`, `smoke_test.py`, `verify_api.py`.
