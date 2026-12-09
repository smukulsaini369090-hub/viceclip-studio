"""
VICECLIP STUDIO — Modal Serverless Cloud GPU Deployment
=========================================================
Gives any user a public HTTPS GPU backend URL with scale-to-zero idle billing:
  1. pip install modal
  2. modal token new
  3. modal secret create viceclip-secrets GEMINI_API_KEY="AIza..." WORKER_ACCESS_TOKEN="optional-secret"
  4. modal deploy deploy/modal_app.py
  5. Open https://viceclip-studio.vercel.app?worker=<printed-modal-url>
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import modal

ROOT_DIR = Path(__file__).resolve().parent.parent
REQ_FILE = ROOT_DIR / "backend" / "requirements.txt"

_REQUIREMENTS = (
    [
        ln.strip()
        for ln in REQ_FILE.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    if REQ_FILE.is_file()
    else []
)

app = modal.App("viceclip-studio-worker")
data_volume = modal.Volume.from_name("viceclip-studio-data", create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "nodejs", "libgl1", "libglib2.0-0", "libsndfile1", "curl")
    .pip_install("torch", "torchvision", "torchaudio", extra_index_url="https://download.pytorch.org/whl/cu124")
    .pip_install(*_REQUIREMENTS)
    .add_local_dir(
        str(ROOT_DIR / "backend"),
        remote_path="/app/backend",
        ignore=["__pycache__/**", "*.pyc"],
    )
)


@app.function(
    image=image,
    gpu="T4",
    volumes={"/data": data_volume},
    secrets=[modal.Secret.from_name("viceclip-secrets")],
    timeout=900,
    scaledown_window=300,
    env={
        "PYTHONPATH": "/app/backend",
        "WORKSPACE_DIR": "/app",
        "CACHE_DIR": "/data/cache",
        "OUTPUT_DIR": "/data/output",
        "ASSETS_DIR": "/app/assets",
        "WORKER_MODE": "cloud",
        "WHISPER_DEVICE": "cuda",
        "WHISPER_COMPUTE_TYPE": "int8_float16",
    },
)
@modal.concurrent(max_inputs=16)
@modal.asgi_app()
def fastapi_app():
    if "/app/backend" not in sys.path:
        sys.path.insert(0, "/app/backend")
    os.makedirs("/app/assets/music", exist_ok=True)
    os.makedirs("/app/assets/sfx", exist_ok=True)
    os.makedirs("/data/cache", exist_ok=True)
    os.makedirs("/data/output/clips", exist_ok=True)
    os.makedirs("/data/output/covers", exist_ok=True)

    from scripts.generate_default_assets import main as gen_assets  # type: ignore

    gen_assets()
    from app.main import app as viceclip_fastapi_app

    return viceclip_fastapi_app
