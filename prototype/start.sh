#!/usr/bin/env bash
# Start the whole prototype with one command and open it in the browser.
#
#   ./start.sh               demo page + voice notes
#   ./start.sh --extension   also let the Chrome extension use it on any website
#   ./start.sh --notes       open the voice notes page instead of the demo page
#
# It does, in order: Python setup (first run only) -> Ollama (if it isn't running) -> the server
# -> opens the page once the server answers. Ctrl+C stops the server, and Ollama if it started it.
set -euo pipefail
cd "$(dirname "$0")"

PORT="${PORT:-8765}"
PAGE="/"
for arg in "$@"; do
  case "$arg" in
    --extension) export ALLOWED_ORIGINS="*" ;;
    --notes) PAGE="/notes" ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)"; exit 1 ;;
  esac
done
URL="http://localhost:${PORT}${PAGE}"

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }

# 1. Python packages (first run only).
if [ ! -x .venv/bin/python ]; then
  say "First run: setting up Python (a few minutes)"
  python3 -m venv .venv
  .venv/bin/pip install -q -r server/requirements.txt
fi

# 2. Ollama, the local AI that cleans up text and fills in records.
OLLAMA_PID=""
if curl -s -o /dev/null "http://127.0.0.1:11434/api/tags"; then
  say "Ollama is already running"
elif command -v ollama >/dev/null; then
  say "Starting Ollama"
  ollama serve >/tmp/ollama-prototype.log 2>&1 &
  OLLAMA_PID=$!
  for _ in $(seq 30); do
    curl -s -o /dev/null "http://127.0.0.1:11434/api/tags" && break
    sleep 0.5
  done
else
  say "Ollama is not installed: speech-to-text works, cleanup and records are skipped"
fi

# 3. The server. Stop what this script started when it ends.
if curl -s -o /dev/null "http://localhost:${PORT}/"; then
  say "Something is already running on port ${PORT}; opening it"
  OPEN_ONLY=1
fi

open_page() {
  # WSL: hand the link to Windows. Plain Linux: xdg-open.
  if command -v cmd.exe >/dev/null; then
    cmd.exe /c start "" "$URL" >/dev/null 2>&1
  elif command -v xdg-open >/dev/null; then
    xdg-open "$URL" >/dev/null 2>&1
  else
    echo "Open $URL in your browser."
  fi
}

if [ "${OPEN_ONLY:-}" = 1 ]; then
  open_page
  exit 0
fi

SERVER_PID=""
cleanup() {
  [ -n "$SERVER_PID" ] && kill "$SERVER_PID" 2>/dev/null || true
  [ -n "$OLLAMA_PID" ] && kill "$OLLAMA_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

say "Starting the server (the first start downloads speech models and takes longer)"
.venv/bin/python server/server.py &
SERVER_PID=$!

# 4. Open the page as soon as the server answers.
for _ in $(seq 240); do
  if curl -s -o /dev/null "http://localhost:${PORT}/"; then
    say "Ready: $URL   (Ctrl+C to stop)"
    open_page
    break
  fi
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    say "The server stopped while starting; see the messages above"
    exit 1
  fi
  sleep 0.5
done

wait "$SERVER_PID"
