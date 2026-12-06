# ViceClip-Studio Project Rules

Local-first AI Shorts clipper (Windows 11, RTX 3050 6 GB VRAM, FFmpeg `h264_nvenc`).

## Stack & Ports
- **Frontend:** Next.js 14.2 (`frontend/`, `:3000`)
- **Backend:** FastAPI Python 3.12 (`backend/`, `127.0.0.1:8000`, `.venv\Scripts\python.exe`)

## Run & Verify Commands
- **Full App:** `start.bat`
- **Backend:** `.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000`
- **Frontend Dev:** `npm --prefix frontend run dev`
- **Frontend Gate:** `frontend\node_modules\.bin\tsc.cmd -p frontend\tsconfig.json --noEmit`; `npm --prefix frontend run lint`; `npm --prefix frontend run build`
- **Backend Checks:** `.venv\Scripts\python.exe backend\scripts\smoke_test.py`, `verify_api.py`, `test_url_parser.py`

## Guardrails
- Keep sequential 6 GB VRAM flush (`backend/app/core/vram_manager.py`).
- Never commit `.env`, `cache/`, `output/`, `*.mp4`, `*.m4a`, or `*.wav`.
