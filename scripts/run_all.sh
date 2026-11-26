#!/usr/bin/env bash
# Starts every implemented CEMF service and the frontend in the background.
# Usage, from the project root:   bash scripts/run_all.sh
# Press Ctrl+C to stop everything.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -f venv/bin/activate ]; then
  # shellcheck disable=SC1091
  source venv/bin/activate
elif [ -f venv/Scripts/activate ]; then   # Git Bash on Windows
  # shellcheck disable=SC1091
  source venv/Scripts/activate
else
  echo "Virtual environment not found. Run: python3 -m venv venv && pip install -r requirements.txt"
  exit 1
fi

pids=()
cleanup() {
  echo "Stopping services..."
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT INT TERM

start() {
  local name=$1 port=$2
  if [ ! -f "services/$name/main.py" ]; then
    echo "[skip]  $name (not implemented yet)"
    return
  fi
  uvicorn "services.$name.main:app" --reload --port "$port" &
  pids+=($!)
  echo "[start] $name -> http://localhost:$port/docs"
}

start club_service 8001
start event_service 8002
start registration_service 8003
start attendance_service 8004
start feedback_service 8005
start resource_service 8006

python -m http.server 5500 --directory frontend &
pids+=($!)
echo "[start] frontend -> http://localhost:5500"

wait
