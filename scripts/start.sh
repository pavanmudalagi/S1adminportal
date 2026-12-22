#!/usr/bin/env bash
# One-click launcher for the s1am web UI.
# Usage: ./scripts/start.sh [--port PORT] [--no-browser] [--features agents,churn|all]
# Only the Accounts pages show unless features are on: python -m s1am features enable NAME (see README › Features).
set -e

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_DIR"

# ── Virtual environment ────────────────────────────────────────────────────
# A Python 3.11+ built with OpenSSL: the macOS Command Line Tools Python 3.9 uses LibreSSL 2.8, which has no
# TLS 1.3, so it cannot reach Prompt Security (uswest.prompt.security accepts TLS 1.3 only).
pick_python() {
  for p in python3.13 python3.12 python3.11 /opt/homebrew/bin/python3 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import ssl,sys; sys.exit(0 if sys.version_info >= (3, 11) and "OpenSSL" in ssl.OPENSSL_VERSION else 1)' 2>/dev/null; then
      command -v "$p"; return 0
    fi
  done
  return 1
}
if [ -d ".venv" ]; then
  source .venv/bin/activate
elif [ -d "venv" ]; then
  source venv/bin/activate
else
  echo "No virtual environment found. Creating .venv …"
  PY="$(pick_python)" || { echo "Python 3.11 or newer built with OpenSSL is needed (e.g. brew install python@3.12)."; exit 1; }
  "$PY" -m venv .venv
  source .venv/bin/activate
fi

# ── Python path (src layout) ────────────────────────────────────────────────
export PYTHONPATH="$REPO_DIR/src${PYTHONPATH:+:$PYTHONPATH}"

# ── Dependencies ────────────────────────────────────────────────────────────
python3 -c "import flask, pptx" 2>/dev/null || {
  echo "Installing dependencies …"
  pip install -q -r requirements.txt
}

# ── Launch ──────────────────────────────────────────────────────────────────
echo ""
echo "  ╔══════════════════════════════════════╗"
echo "  ║  s1am  —  SentinelOne Account Mgr   ║"
echo "  ╚══════════════════════════════════════╝"
echo ""

python3 -c 'import ssl, sys; sys.exit(0 if "OpenSSL" in ssl.OPENSSL_VERSION else 1)' 2>/dev/null || {
  echo "  Warning: this Python uses $(python3 -c 'import ssl; print(ssl.OPENSSL_VERSION)'), which cannot reach Prompt Security."
  echo "  Rebuild the environment with Python 3.12:  mv .venv .venv-old && /opt/homebrew/bin/python3.12 -m venv .venv && ./scripts/start.sh"
  echo ""
}
exec python3 run_web.py "$@"
