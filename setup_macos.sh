#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ "$(uname -s)" != "Darwin" ]; then
  echo "[WARN] setup_macos.sh is designed for macOS (Apple Silicon & Intel). Delegating to ./setup.sh..."
  exec bash "$ROOT_DIR/setup.sh"
fi

ARCH="$(uname -m)"
echo "============================================================"
echo "  VICECLIP STUDIO — macOS 1-Click Setup ($ARCH)"
echo "============================================================"

# Ensure Homebrew paths are visible on both Apple Silicon and Intel Macs
if [ -d "/opt/homebrew/bin" ]; then
  export PATH="/opt/homebrew/bin:$PATH"
fi
if [ -d "/usr/local/bin" ]; then
  export PATH="/usr/local/bin:$PATH"
fi

HAS_PREBUILT_UI=0
if [ -f "$ROOT_DIR/backend/webui/index.html" ] || [ -f "$ROOT_DIR/frontend/out/index.html" ]; then
  HAS_PREBUILT_UI=1
fi

# 1. Check / prompt for Homebrew + dependencies
if ! command -v brew >/dev/null 2>&1; then
  echo "[INFO] Homebrew is recommended to install Python 3.12, FFmpeg, deno, and aria2."
  read -r -p "Install Homebrew now? [y/N]: " INSTALL_BREW
  if [[ "$INSTALL_BREW" =~ ^[Yy]$ ]]; then
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    if [ -x "/opt/homebrew/bin/brew" ]; then
      eval "$(/opt/homebrew/bin/brew shellenv)"
    elif [ -x "/usr/local/bin/brew" ]; then
      eval "$(/usr/local/bin/brew shellenv)"
    fi
  else
    echo "[WARN] Skipping Homebrew install. Ensure python@3.12 and ffmpeg are on PATH."
  fi
fi

if command -v brew >/dev/null 2>&1; then
  MISSING_PKGS=()
  command -v python3.12 >/dev/null 2>&1 || MISSING_PKGS+=("python@3.12")
  command -v ffmpeg >/dev/null 2>&1 || MISSING_PKGS+=("ffmpeg")
  command -v deno >/dev/null 2>&1 || MISSING_PKGS+=("deno")
  command -v aria2c >/dev/null 2>&1 || MISSING_PKGS+=("aria2")
  if [ "$HAS_PREBUILT_UI" -eq 0 ] && ! command -v node >/dev/null 2>&1; then
    MISSING_PKGS+=("node")
  fi
  if [ "${#MISSING_PKGS[@]}" -gt 0 ]; then
    echo "[*] Installing via Homebrew: ${MISSING_PKGS[*]}"
    brew install "${MISSING_PKGS[@]}"
  fi
fi

PY_BIN=""
for cand in python3.12 python3.11 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 python3; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c "import sys; assert sys.version_info >= (3, 11)" >/dev/null 2>&1; then
      PY_BIN="$(command -v "$cand")"
      break
    fi
  fi
done

if [ -z "$PY_BIN" ]; then
  echo "[ERROR] Python 3.11+ not found. Install via: brew install python@3.12"
  exit 1
fi
echo "[OK] Python: $PY_BIN ($("$PY_BIN" --version))"

# 2. Create .venv & install native macOS PyTorch (automatic MPS on Apple Silicon)
if [ ! -x "$ROOT_DIR/.venv/bin/python" ]; then
  "$PY_BIN" -m venv "$ROOT_DIR/.venv"
fi
VENV_PY="$ROOT_DIR/.venv/bin/python"
"$VENV_PY" -m pip install --upgrade pip setuptools wheel --quiet

echo "[*] Installing native macOS PyTorch (MPS enabled automatically on Apple Silicon)..."
"$VENV_PY" -m pip install torch torchvision torchaudio
"$VENV_PY" -m pip install -r "$ROOT_DIR/backend/requirements.txt"

# 3. Default audio assets & .env tuned safely for macOS (faster-whisper uses CPU int8, NEVER mps)
if [ -f "$ROOT_DIR/backend/scripts/generate_default_assets.py" ]; then
  PYTHONPATH=backend "$VENV_PY" "$ROOT_DIR/backend/scripts/generate_default_assets.py"
fi

if [ ! -f "$ROOT_DIR/.env" ] && [ -f "$ROOT_DIR/.env.example" ]; then
  cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
  sed -i '' 's/WHISPER_DEVICE=cuda/WHISPER_DEVICE=cpu/' "$ROOT_DIR/.env" 2>/dev/null || true
  sed -i '' 's/WHISPER_COMPUTE_TYPE=int8_float16/WHISPER_COMPUTE_TYPE=int8/' "$ROOT_DIR/.env" 2>/dev/null || true
fi

# 4. Prebuilt WebUI or source build
if [ "$HAS_PREBUILT_UI" -eq 1 ]; then
  echo "[OK] Prebuilt single-port Studio UI detected (skipping Node.js build)"
elif [ -d "$ROOT_DIR/frontend" ]; then
  if [ -f "$ROOT_DIR/frontend/package-lock.json" ]; then
    npm --prefix "$ROOT_DIR/frontend" ci
  else
    npm --prefix "$ROOT_DIR/frontend" install
  fi
  npm --prefix "$ROOT_DIR/frontend" run build
fi

# 5. Hardware self-check summary
echo ""
echo "[*] Running ViceClip Studio hardware self-check..."
PYTHONPATH=backend "$VENV_PY" - <<'PYEOF'
from app.core.hardware_profile import get_hardware_profile
profile = get_hardware_profile(force_refresh=True)
print(f"  Chip / CPU        : {profile.cpu_model} ({profile.physical_cores}P/{profile.logical_cores}L cores)")
print(f"  Unified / Sys RAM : {profile.ram_total_gb:.1f} GB total ({profile.ram_available_gb:.1f} GB free)")
print(f"  Verified Encoders : {', '.join(profile.verified_encoders)}")
print(f"  Primary Encoder   : {profile.primary_encoder}")
print(f"  PyTorch MPS       : {profile.mps_available}")
print(f"  Whisper Engine    : {profile.whisper_backend} / {profile.whisper_model_size} ({profile.whisper_device} {profile.whisper_compute_type}, {profile.whisper_cpu_threads} threads)")
print(f"  Audio Shield Mode : {profile.audio_shield_mode}")
print(f"  Assigned Tier     : {profile.tier.upper()} ({profile.badge_label})")
PYEOF

chmod +x "$ROOT_DIR/start_macos.command" "$ROOT_DIR/scripts/build_macos_app.sh" 2>/dev/null || true
echo ""
echo "[OK] macOS setup complete! Double-click 'start_macos.command' (or run ./start_macos.command)."
