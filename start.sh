#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ ! -x "$ROOT_DIR/.venv/bin/python" ]; then
  echo "[INFO] .venv not found — running ./setup.sh first..."
  bash "$ROOT_DIR/setup.sh"
fi

OPEN_URL="http://127.0.0.1:8000"
HAS_PREBUILT_UI=0
if [ -f "$ROOT_DIR/backend/webui/index.html" ] || [ -f "$ROOT_DIR/frontend/out/index.html" ]; then
  HAS_PREBUILT_UI=1
fi

if [ "$HAS_PREBUILT_UI" -eq 0 ] && [ ! -f "$ROOT_DIR/frontend/.next/BUILD_ID" ]; then
  npm --prefix "$ROOT_DIR/frontend" run build
fi

BACKEND_PID=""
FRONTEND_PID=""
cleanup() {
  echo ""
  echo "Shutting down ViceClip Studio..."
  [ -n "$FRONTEND_PID" ] && kill "$FRONTEND_PID" >/dev/null 2>&1 || true
  [ -n "$BACKEND_PID" ] && kill "$BACKEND_PID" >/dev/null 2>&1 || true
}
trap cleanup INT TERM EXIT

PYTHONPATH=backend "$ROOT_DIR/.venv/bin/python" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!

for _ in $(seq 1 25); do
  if curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

if [ "$HAS_PREBUILT_UI" -eq 0 ]; then
  OPEN_URL="http://localhost:3000"
  npm --prefix "$ROOT_DIR/frontend" run start &
  FRONTEND_PID=$!
  sleep 2
fi

if command -v open >/dev/null 2>&1; then
  open "$OPEN_URL" >/dev/null 2>&1 || true
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$OPEN_URL" >/dev/null 2>&1 || true
fi

echo "[LIVE] Studio: $OPEN_URL  |  Backend: http://127.0.0.1:8000 (Ctrl+C to stop)"
wait
