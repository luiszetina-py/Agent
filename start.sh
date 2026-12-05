#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

echo "[STRATA] Checking configuration..."
if [[ ! -f "$BACKEND_DIR/.env" ]]; then
  echo "[STRATA] ERROR: $BACKEND_DIR/.env not found."
  echo "Copy $BACKEND_DIR/.env.example to $BACKEND_DIR/.env and set your GROQ_API_KEY."
  exit 1
fi

if [[ ! -x "$BACKEND_DIR/.venv/bin/python" ]]; then
  echo "[STRATA] Setting up Python virtualenv in backend/.venv..."
  python3 -m venv "$BACKEND_DIR/.venv"
  "$BACKEND_DIR/.venv/bin/pip" install -r "$BACKEND_DIR/requirements.txt"
fi

if [[ ! -d "$FRONTEND_DIR/node_modules" ]]; then
  echo "[STRATA] Installing frontend npm dependencies..."
  (cd "$FRONTEND_DIR" && npm install)
fi

cleanup() {
  echo ""
  echo "[STRATA] Shutting down backend and frontend..."
  [[ -n "${BACKEND_PID:-}" ]] && kill "$BACKEND_PID" 2>/dev/null || true
  [[ -n "${FRONTEND_PID:-}" ]] && kill "$FRONTEND_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "[STRATA] Starting FastAPI backend on 0.0.0.0:8000..."
(cd "$BACKEND_DIR" && "$BACKEND_DIR/.venv/bin/uvicorn" main:app --host 0.0.0.0 --port 8000) &
BACKEND_PID=$!

# Wait briefly for backend health
for _ in $(seq 1 20); do
  if curl -sf http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

echo "[STRATA] Starting Vite frontend on 0.0.0.0:5173 (proxying /api -> 127.0.0.1:8000)..."
(cd "$FRONTEND_DIR" && npm run dev -- --host 0.0.0.0 --port 5173) &
FRONTEND_PID=$!

echo "[STRATA] Workbench active -> http://0.0.0.0:5173 (API on http://0.0.0.0:8000)"
wait "$BACKEND_PID" "$FRONTEND_PID"
