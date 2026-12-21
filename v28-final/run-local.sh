#!/usr/bin/env bash
# Wi-Fi Check & Fix — Local Edition launcher (macOS / Linux)
set -u
cd "$(dirname "$0")"
PORT=8080
URL="http://localhost:${PORT}"

echo "============================================================"
echo "  Wi-Fi Check & Fix - Local Edition"
echo "  Starting a small local web server..."
echo "============================================================"

if command -v python3 >/dev/null 2>&1; then
  PY="python3"
elif command -v python >/dev/null 2>&1; then
  PY="python"
else
  echo "Python was not found. Install Python 3 (https://www.python.org/downloads/)"
  echo "or use any static server, e.g.:  npx serve -l ${PORT}"
  exit 1
fi

# Open the browser (best effort)
( sleep 1
  if command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1
  elif command -v open >/dev/null 2>&1; then open "$URL" >/dev/null 2>&1
  fi
) &

echo "Server: $URL  (Ctrl+C to stop)"
echo "IMPORTANT: use the $URL page. Do NOT open index.html directly -"
echo "opening the file (file://) can stop the hero video from playing."
if [ -f "./server.py" ]; then
  exec "$PY" server.py "$PORT"
else
  exec "$PY" -m http.server "$PORT"
fi
