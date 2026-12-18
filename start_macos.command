#!/usr/bin/env bash
set -euo pipefail

# Double-clickable macOS Finder launcher for ViceClip Studio (no hardcoded paths)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ -d "/opt/homebrew/bin" ]; then
  export PATH="/opt/homebrew/bin:$PATH"
fi
if [ -d "/usr/local/bin" ]; then
  export PATH="/usr/local/bin:$PATH"
fi

if [ ! -x "$SCRIPT_DIR/.venv/bin/python" ]; then
  echo "[INFO] First-time setup required (.venv not found). Running setup_macos.sh..."
  bash "$SCRIPT_DIR/setup_macos.sh"
fi

# Check whether ViceClip Studio or another process already owns port 8000
HEALTH_JSON="$(curl -fsS --max-time 2 http://127.0.0.1:8000/api/health 2>/dev/null || true)"
if printf '%s' "$HEALTH_JSON" | grep -q "VICECLIP STUDIO"; then
  echo "[OK] ViceClip Studio is already running at http://127.0.0.1:8000"
  open "http://127.0.0.1:8000" >/dev/null 2>&1 || true
  exit 0
fi

if command -v lsof >/dev/null 2>&1 && lsof -iTCP:8000 -sTCP:LISTEN -t >/dev/null 2>&1; then
  echo "[ERROR] Port 8000 is already occupied by another application."
  echo "Close the conflicting app on port 8000 and double-click start_macos.command again."
  exit 1
fi

BACKEND_PID=""
FRONTEND_PID=""
cleanup() {
  echo ""
  echo "Shutting down ViceClip Studio..."
  if [ -n "$FRONTEND_PID" ]; then
    kill "$FRONTEND_PID" >/dev/null 2>&1 || true
    wait "$FRONTEND_PID" >/dev/null 2>&1 || true
  fi
  if [ -n "$BACKEND_PID" ]; then
    kill "$BACKEND_PID" >/dev/null 2>&1 || true
    wait "$BACKEND_PID" >/dev/null 2>&1 || true
  fi
}
trap cleanup INT TERM EXIT

OPEN_URL="http://127.0.0.1:8000"
HAS_PREBUILT_UI=0
if [ -f "$SCRIPT_DIR/backend/webui/index.html" ] || [ -f "$SCRIPT_DIR/frontend/out/index.html" ]; then
  HAS_PREBUILT_UI=1
fi

echo "[START] Launching ViceClip Studio backend on http://127.0.0.1:8000 ..."
PYTHONPATH=backend "$SCRIPT_DIR/.venv/bin/python" -m uvicorn app.main:app \
  --app-dir backend --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!

READY=0
for _ in $(seq 1 30); do
  if curl -fsS --max-time 2 http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 1
done

if [ "$READY" -ne 1 ]; then
  echo "[ERROR] Backend did not become ready on port 8000 within 30 seconds."
  exit 1
fi

if [ "$HAS_PREBUILT_UI" -eq 0 ] && [ -f "$SCRIPT_DIR/frontend/package.json" ]; then
  OPEN_URL="http://localhost:3000"
  if [ ! -f "$SCRIPT_DIR/frontend/.next/BUILD_ID" ]; then
    npm --prefix "$SCRIPT_DIR/frontend" run build
  fi
  npm --prefix "$SCRIPT_DIR/frontend" run start &
  FRONTEND_PID=$!
  sleep 2
fi

open "$OPEN_URL" >/dev/null 2>&1 || true
echo "[LIVE] ViceClip Studio is ready at $OPEN_URL (press Ctrl+C or close window to stop)"
wait "$BACKEND_PID"
