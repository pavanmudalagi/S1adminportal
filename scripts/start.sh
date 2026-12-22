#!/usr/bin/env bash
# One-click launcher for the s1am web UI (macOS and Linux). On Windows use scripts\start.bat.
# Usage: ./scripts/start.sh [--port PORT] [--no-browser] [--features agents,churn|all]
# Only the Accounts pages show unless features are on: ./scripts/features.sh enable NAME (see README › Features).
#
# First run on a new computer: finds a Python 3.11+ built with OpenSSL, and on a Mac without one offers to install
# the official Python from python.org (checked against a pinned SHA-256 and the Python Software Foundation's Apple
# signature; needs your Mac password once). No Homebrew or Xcode needed. Then it creates .venv, installs the tested
# packages from requirements.lock and opens the browser. Later runs start straight away.
set -e

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_DIR"

# The python.org installer offered on a Mac without a suitable Python (the last 3.12 release with an installer).
PY_ORG_VERSION="3.12.10"
PY_ORG_PKG="python-${PY_ORG_VERSION}-macos11.pkg"
PY_ORG_URL="https://www.python.org/ftp/python/${PY_ORG_VERSION}/${PY_ORG_PKG}"
PY_ORG_SHA256="8373e58da4ea146b3eb1c1f9834f19a319440b6b679b06050b1f9ee3237aa8e4"
PY_ORG_SIGNER="Developer ID Installer: Python Software Foundation (BMM5U3QVKW)"

say()  { printf '  %s\n' "$*"; }
fail() { printf '\n  %s\n\n' "$*" >&2; exit 1; }

# A Python 3.11+ built with OpenSSL. The macOS Command Line Tools Python 3.9 uses LibreSSL 2.8, which has no TLS 1.3,
# so it cannot reach Prompt Security (uswest.prompt.security accepts TLS 1.3 only).
good_python() {
  "$1" -c 'import ssl, sys; sys.exit(0 if sys.version_info >= (3, 11) and "OpenSSL" in ssl.OPENSSL_VERSION else 1)' >/dev/null 2>&1
}

pick_python() {
  local c p
  for c in python3.13 python3.12 python3.11 \
           /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
           /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
    p="$(command -v "$c" 2>/dev/null)" || continue
    # On a Mac without the developer tools /usr/bin/python3 only pops up an install dialog, and it is 3.9 anyway.
    [ "$p" = "/usr/bin/python3" ] && [ "$(uname)" = "Darwin" ] && continue
    if good_python "$p"; then echo "$p"; return 0; fi
  done
  return 1
}

install_python_macos() {
  echo ""
  say "s1am needs Python 3.11 or newer (built with OpenSSL), and none was found on this Mac."
  say "It can install the official Python ${PY_ORG_VERSION} from python.org for you:"
  say "  ${PY_ORG_URL}"
  say "The download is checked (SHA-256 and the Python Software Foundation's Apple signature) before it is installed."
  say "macOS asks for your password to install it (like any installer)."
  echo ""
  if [ ! -t 0 ]; then
    fail "Run ./scripts/start.sh in Terminal to answer, or install Python from https://www.python.org/downloads/macos/ and run it again."
  fi
  read -r -p "  Install Python ${PY_ORG_VERSION} now? [Y/n] " answer
  case "${answer:-Y}" in [Yy]*) ;; *) fail "Not installed. Install Python 3.12 from https://www.python.org/downloads/macos/ and run ./scripts/start.sh again." ;; esac

  local tmp pkg
  tmp="$(mktemp -d)"; pkg="$tmp/$PY_ORG_PKG"
  say "Downloading ${PY_ORG_PKG} …"
  curl -fL --progress-bar -o "$pkg" "$PY_ORG_URL" || fail "Download failed. Check the internet connection (or proxy) and try again."
  [ "$(shasum -a 256 "$pkg" | cut -d' ' -f1)" = "$PY_ORG_SHA256" ] || { rm -rf "$tmp"; fail "The download does not match the expected SHA-256, so it was not installed."; }
  pkgutil --check-signature "$pkg" | grep -qF "$PY_ORG_SIGNER" || { rm -rf "$tmp"; fail "The download is not signed by the Python Software Foundation, so it was not installed."; }
  say "Verified. Installing (macOS asks for your password) …"
  sudo installer -pkg "$pkg" -target / || { rm -rf "$tmp"; fail "The installer did not finish. Install Python from https://www.python.org/downloads/macos/ and try again."; }
  rm -rf "$tmp"
  # python.org's Python brings its own OpenSSL; this links it to the certifi certificate bundle.
  local certs="/Applications/Python ${PY_ORG_VERSION%.*}/Install Certificates.command"
  [ -x "$certs" ] && "$certs" >/dev/null 2>&1 || true
  say "Python ${PY_ORG_VERSION} installed."
}

# ── Python ──────────────────────────────────────────────────────────────────
venv_python() { for p in .venv/bin/python venv/bin/python; do [ -x "$p" ] && { echo "$p"; return 0; }; done; return 1; }

VPY="$(venv_python || true)"
if [ -n "$VPY" ] && ! good_python "$VPY"; then
  # An environment from an older or LibreSSL Python: keep it aside and build a new one.
  old=".venv-old-$(date +%Y%m%d%H%M%S)"
  say "The existing $(dirname "$(dirname "$VPY")") uses $("$VPY" -c 'import ssl,sys; print(sys.version.split()[0], ssl.OPENSSL_VERSION)' 2>/dev/null || echo 'an unusable Python'); moving it to $old and building a new one."
  mv "$(dirname "$(dirname "$VPY")")" "$old"
  VPY=""
fi
if [ -z "$VPY" ]; then
  PY="$(pick_python || true)"
  if [ -z "$PY" ]; then
    case "$(uname)" in
      Darwin) install_python_macos; PY="$(pick_python || true)" ;;
      *) fail "Python 3.11 or newer is needed. Install it with your package manager, e.g.: sudo apt install python3.12 python3.12-venv  (or dnf install python3.12), then run ./scripts/start.sh again." ;;
    esac
    [ -n "$PY" ] || fail "Python is still not found. Open a new Terminal window and run ./scripts/start.sh again."
  fi
  say "Creating .venv with $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])')) …"
  "$PY" -m venv .venv || fail "Could not create .venv with $PY. On Linux install the venv package too (e.g. python3.12-venv)."
  VPY=".venv/bin/python"
fi

# ── Python path (src layout) ────────────────────────────────────────────────
export PYTHONPATH="$REPO_DIR/src${PYTHONPATH:+:$PYTHONPATH}"

# ── Dependencies ────────────────────────────────────────────────────────────
if ! "$VPY" -c "import flask, requests, openpyxl, pptx, simple_salesforce, msal" >/dev/null 2>&1; then
  say "Installing the packages s1am uses (first run only, about a minute) …"
  "$VPY" -m pip install -q --disable-pip-version-check -r requirements.lock \
    || "$VPY" -m pip install -q --disable-pip-version-check -r requirements.txt \
    || fail "Installing the packages failed. Check the internet connection (or proxy) and run ./scripts/start.sh again."
fi

# ── Launch ──────────────────────────────────────────────────────────────────
echo ""
echo "  ╔══════════════════════════════════════╗"
echo "  ║  s1am  —  SentinelOne Account Mgr   ║"
echo "  ╚══════════════════════════════════════╝"
echo ""
exec "$VPY" run_web.py "$@"
