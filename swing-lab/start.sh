#!/usr/bin/env bash
# Swing Lab – Start auf dem Mac (oder Linux). Einmal ausführbar machen: chmod +x start.sh
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8000}"

# Python 3.10+ suchen (Homebrew-Versionen bevorzugt)
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "❌ Python 3.10+ nicht gefunden. Installieren: brew install python@3.12   (oder https://www.python.org/downloads/)"
  exit 1
fi

if [ ! -d .venv ]; then
  echo "▶ Erstelle virtuelle Umgebung (.venv) mit $($PY --version) …"
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

if [ ! -f .venv/.deps-ok ] || [ requirements.txt -nt .venv/.deps-ok ] || [ requirements-pose.txt -nt .venv/.deps-ok ]; then
  echo "▶ Installiere Abhängigkeiten (beim ersten Mal 1–3 Minuten) …"
  python -m pip install -q --upgrade pip
  python -m pip install -q -r requirements.txt
  if ! python -m pip install -q -r requirements-pose.txt; then
    echo "⚠️  MediaPipe konnte nicht installiert werden → App läuft im MOCK-Tracking (siehe README)."
  fi
  touch .venv/.deps-ok
fi

IP="$( (ipconfig getifaddr en0 || ipconfig getifaddr en1 || hostname -I | awk '{print $1}') 2>/dev/null | head -n1 || true)"
echo ""
echo "⛳  Swing Lab läuft:"
echo "    Mac:     http://localhost:${PORT}"
[ -n "$IP" ] && echo "    iPhone:  http://${IP}:${PORT}   (gleiches WLAN)"
echo "    Beenden: Ctrl+C"
echo ""
cd backend
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT"
