---
trigger: always_on
description: "ViceClip-Studio repo-specific rules preserved from GEMINI.md and HANDOFF.md: 6 GB RTX 3050 sequential VRAM, FastAPI :8000 / Next.js :3000 ports, and CPU-only CI parity."
---

# ViceClip-Studio Project Guardrails

1. **Stack & Local Ports:** FastAPI backend runs via `.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000`; Next.js `14.2` frontend runs in `frontend/` (`:3000`, `npm --prefix frontend run build` and `NEXT_EXPORT=1` static `backend/webui/` mode).
2. **Strict 6 GB VRAM Ceiling:** Never bypass `backend/app/core/vram_manager.py` sequential GPU stage flushing. Always release models/tensors before switching between `faster-whisper` / `whisperX`, `demucs`, `mediapipe`, and `h264_nvenc`.
3. **Media & Secret Hygiene:** Never commit `.env`, `cookies.txt`, `models/`, `cache/`, `output/`, `*.onnx`, `*.bin`, `*.pt`, `*.mp4`, `*.m4a`, or `*.wav`.
4. **CPU-Only CI Parity:** `.github/workflows/ci.yml` runs on `ubuntu-latest` without CUDA/PyTorch/NVENC wheels—keep `scenedetect`, `kokoro-onnx`, `whisperX`, and `torch` imports cleanly guarded with deterministic CPU fallbacks and optional import boundaries.
