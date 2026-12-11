#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR"

if [ ! -d ".venv" ]; then
  echo ".venv が見つかりません。/opt/homebrew/bin/python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt を実行してください。"
  exit 1
fi

export PYTHONPATH="$ROOT_DIR"
export API_BASE_URL="${API_BASE_URL:-http://127.0.0.1:8000}"

cleanup() {
  if [ -n "${BACKEND_PID:-}" ] && kill -0 "$BACKEND_PID" 2>/dev/null; then
    kill "$BACKEND_PID" 2>/dev/null || true
    wait "$BACKEND_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "Starting FastAPI backend on http://127.0.0.1:8000 ..."
.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!

# Wait briefly for backend health check
for _ in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    break
  fi
  sleep 0.3
done

echo "Starting Streamlit frontend on http://127.0.0.1:8501 ..."
exec .venv/bin/streamlit run frontend/app.py --server.port 8501
