# ViceClip Studio — Dual Deployment Guide (Cloud Browser SaaS + Universal 1-Click PC)

ViceClip Studio supports two seamless deployment modes with the **same codebase**:

---

## Mode 1: Browser-Only Cloud Worker + Vercel Frontend (Zero User Install)

Any user opens your Vercel link (`https://viceclip-studio.vercel.app`) on any laptop/phone, pastes a YouTube URL, and downloads rendered 9:16 Shorts directly in the browser.

### Option 1A — Serverless Cloud GPU on Modal (Recommended, Scale-to-Zero)
```bash
pip install modal
modal token new
modal secret create viceclip-secrets GEMINI_API_KEY="AIza..." WORKER_ACCESS_TOKEN="optional-secret"
modal deploy deploy/modal_app.py
```
Modal prints a live HTTPS URL (e.g. `https://<user>--viceclip-studio-worker-fastapi-app.modal.run`).
- **Share directly:** `https://viceclip-studio.vercel.app?worker=https://YOUR-MODAL-URL.modal.run`
- **Or bake as default on Vercel:** set `NEXT_PUBLIC_API_URL=https://YOUR-MODAL-URL.modal.run` in Vercel Project Environment Variables and redeploy.

### Option 1B — Docker GPU / CPU VM (RunPod, Railway, Fly, Render, AWS/GCP)
```bash
# GPU Host (NVIDIA Container Toolkit)
docker compose up --build -d

# CPU-only VM / VPS (uses libx264 + Whisper int8)
DOCKER_BASE_IMAGE=python:3.12-slim DOCKER_TORCH_INDEX=https://download.pytorch.org/whl/cpu WHISPER_DEVICE=cpu WHISPER_COMPUTE_TYPE=int8 docker compose up --build -d
```
- Also compatible with **Render** via [`render.yaml`](./render.yaml) (override Docker build args `BASE_IMAGE=python:3.12-slim` and `TORCH_INDEX=https://download.pytorch.org/whl/cpu` on CPU plans).
- Set `WORKER_ACCESS_TOKEN` if exposing a shared public worker, and users can enter the URL + token once inside the Studio UI **Connect Worker** card or **Settings**.

---

## Mode 2: 1-Click Free Local PC Setup (Windows / macOS / Linux)

Runs 100% locally on the user's own hardware (₹0 server costs; uses NVIDIA CUDA + `h264_nvenc` when present, or CPU `libx264` + Whisper `int8` automatically).

### Windows 10 / 11
1. Double-click **`setup.bat`** — automatically installs missing **Python 3.12**, **Node.js LTS**, and **FFmpeg** via built-in `winget`, sets up `.venv`, selects CUDA vs CPU PyTorch, generates audio assets, pre-builds the production UI, and places a **ViceClip Studio** shortcut on your Desktop.
2. Double-click **`start.bat`** (or the Desktop shortcut) — launches Backend + Production Frontend cleanly and opens `http://localhost:3000`.

### macOS / Linux
```bash
chmod +x setup.sh start.sh
./setup.sh
./start.sh
```

### Share Portable Zip Bundle
Build a clean distributable zip excluding local caches, `.venv`, and `.env` secrets:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1
```
Produces `dist/ViceClip-Studio-Portable.zip`.

---

## Note on YouTube Anti-Bot Verification
When YouTube shows `Sign in to confirm you're not a bot` (more common on cloud datacenter IPs), open **Settings -> YouTube Authentication** in the Studio UI to upload/paste a Netscape `cookies.txt` exported from a signed-in YouTube session (kept strictly local on your worker in git-ignored `cache/youtube_cookies.txt`).
