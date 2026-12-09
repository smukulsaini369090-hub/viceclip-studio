#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

echo "============================================================"
echo "  VICECLIP STUDIO — Universal macOS / Linux 1-Click Setup"
echo "============================================================"

# 1. Check / install base tools on macOS (Homebrew) or Debian/Ubuntu
if ! command -v python3 >/dev/null 2>&1 || ! command -v node >/dev/null 2>&1 || ! command -v ffmpeg >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "[*] Installing missing tools via Homebrew..."
    brew install python@3.12 node ffmpeg || true
  elif command -v apt-get >/dev/null 2>&1 && command -v sudo >/dev/null 2>&1; then
    echo "[*] Installing missing tools via apt-get..."
    sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip nodejs npm ffmpeg libsndfile1 || true
  fi
fi

PY_BIN=""
for cand in python3.12 python3.11 python3; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c "import sys; assert sys.version_info >= (3, 11)" >/dev/null 2>&1; then
      PY_BIN="$(command -v "$cand")"
      break
    fi
  fi
done

if [ -z "$PY_BIN" ]; then
  echo "[ERROR] Python 3.11+ is required."
  exit 1
fi
echo "[OK] Python: $PY_BIN ($($PY_BIN --version))"

if ! command -v node >/dev/null 2>&1; then
  echo "[ERROR] Node.js 18+ is required."
  exit 1
fi
echo "[OK] Node.js: $(node --version)"

# 2. Create .venv & install backend
if [ ! -x "$ROOT_DIR/.venv/bin/python" ]; then
  "$PY_BIN" -m venv "$ROOT_DIR/.venv"
fi
VENV_PY="$ROOT_DIR/.venv/bin/python"
"$VENV_PY" -m pip install --upgrade pip setuptools wheel --quiet

HAS_NVIDIA=0
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi --query-gpu=name --format=csv,noheader >/dev/null 2>&1; then
  HAS_NVIDIA=1
  echo "[OK] NVIDIA GPU detected"
  "$VENV_PY" -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124
else
  echo "[INFO] No NVIDIA GPU detected — installing CPU PyTorch fallback"
  "$VENV_PY" -m pip install torch torchvision torchaudio
fi

"$VENV_PY" -m pip install -r "$ROOT_DIR/backend/requirements.txt"

# 3. Audio assets & .env
if [ -f "$ROOT_DIR/backend/scripts/generate_default_assets.py" ]; then
  PYTHONPATH=backend "$VENV_PY" "$ROOT_DIR/backend/scripts/generate_default_assets.py"
fi

if [ ! -f "$ROOT_DIR/.env" ] && [ -f "$ROOT_DIR/.env.example" ]; then
  cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
  if [ "$HAS_NVIDIA" -eq 0 ]; then
    sed -i.bak 's/WHISPER_DEVICE=cuda/WHISPER_DEVICE=cpu/' "$ROOT_DIR/.env" 2>/dev/null || true
    sed -i.bak 's/WHISPER_COMPUTE_TYPE=int8_float16/WHISPER_COMPUTE_TYPE=int8/' "$ROOT_DIR/.env" 2>/dev/null || true
    rm -f "$ROOT_DIR/.env.bak"
  fi
fi

# 4. Frontend production build
if [ -d "$ROOT_DIR/frontend" ]; then
  if [ -f "$ROOT_DIR/frontend/package-lock.json" ]; then
    npm --prefix "$ROOT_DIR/frontend" ci
  else
    npm --prefix "$ROOT_DIR/frontend" install
  fi
  npm --prefix "$ROOT_DIR/frontend" run build
fi

echo ""
echo "[OK] Setup complete! Run ./start.sh to launch ViceClip Studio."
