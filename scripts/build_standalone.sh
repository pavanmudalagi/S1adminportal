#!/usr/bin/env bash
# Build a standalone s1am binary for the current OS/architecture.
# Usage: ./scripts/build_standalone.sh [--output-dir DIR]
#
# Cross-platform notes:
#   macOS arm64  — run on Apple Silicon Mac
#   macOS x86_64 — run on Intel Mac
#   Linux x86_64 — run on Linux (or in CI on ubuntu-latest)
#   Windows      — run in Git Bash / WSL; output is s1am.exe
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# ── Detect platform label ────────────────────────────────────────────────────
OS="$(uname -s | tr '[:upper:]' '[:lower:]')"
ARCH="$(uname -m)"
case "$OS" in
  darwin)  PLATFORM="macos-${ARCH}" ;;
  linux)   PLATFORM="linux-${ARCH}" ;;
  mingw*|msys*|cygwin*) PLATFORM="windows-${ARCH}" ;;
  *)       PLATFORM="${OS}-${ARCH}" ;;
esac

# ── Optional --output-dir override ──────────────────────────────────────────
OUTPUT_DIR="release"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --output-dir) OUTPUT_DIR="$2"; shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 1 ;;
  esac
done

echo "==> Building s1am for $PLATFORM → $OUTPUT_DIR/"

# ── Virtual env ─────────────────────────────────────────────────────────────
# Python 3.11+ built with OpenSSL: the macOS Command Line Tools 3.9 (LibreSSL) cannot reach Prompt Security
# and pins old urllib3 releases with known advisories.
pick_python() {
  for p in python3.13 python3.12 python3.11 /opt/homebrew/bin/python3 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import ssl,sys; sys.exit(0 if sys.version_info >= (3, 11) and "OpenSSL" in ssl.OPENSSL_VERSION else 1)' 2>/dev/null; then
      command -v "$p"; return 0
    fi
  done
  return 1
}
if [[ -x .venv-build/bin/python ]] && ! .venv-build/bin/python -c 'import ssl,sys; sys.exit(0 if sys.version_info >= (3, 11) and "OpenSSL" in ssl.OPENSSL_VERSION else 1)' 2>/dev/null; then
  echo "==> .venv-build uses an old Python or LibreSSL; recreating it"
  rm -rf .venv-build
fi
if [[ ! -d .venv-build ]]; then
  PY="$(pick_python)" || { echo "Python 3.11 or newer built with OpenSSL is needed (e.g. brew install python@3.12)." >&2; exit 1; }
  "$PY" -m venv .venv-build
fi

# Activate (bash/zsh on Unix; use Scripts/activate on Windows)
if [[ -f .venv-build/bin/activate ]]; then
  source .venv-build/bin/activate
elif [[ -f .venv-build/Scripts/activate ]]; then
  source .venv-build/Scripts/activate
fi

python -m pip install --upgrade pip --quiet
python -m pip install -r requirements.txt pyinstaller --quiet

# ── PyInstaller ─────────────────────────────────────────────────────────────
# --add-data uses ';' between source and destination on Windows and ':' elsewhere.
case "$PLATFORM" in windows-*) DATA_SEP=";" ;; *) DATA_SEP=":" ;; esac
# The shared console list (names and Base URLs, never tokens) goes inside the binary next to the s1am package,
# so --profile USEA1 works there too; each user still saves their own token in ~/.config/s1am/config.
pyinstaller \
  --clean \
  --noconfirm \
  --onefile \
  --collect-data pptx \
  --add-data "src/s1am/shared_consoles.json${DATA_SEP}s1am" \
  --paths src \
  --name s1am \
  run_s1am.py

# ── Assemble release folder ──────────────────────────────────────────────────
mkdir -p "$OUTPUT_DIR"

# Binary (Windows gets .exe automatically from PyInstaller)
if [[ -f dist/s1am.exe ]]; then
  BIN_NAME="s1am-${PLATFORM}.exe"
  cp dist/s1am.exe "$OUTPUT_DIR/$BIN_NAME"
  cp dist/s1am.exe "$OUTPUT_DIR/s1am.exe"
else
  BIN_NAME="s1am-${PLATFORM}"
  cp dist/s1am "$OUTPUT_DIR/$BIN_NAME"
  cp dist/s1am "$OUTPUT_DIR/s1am"
  chmod +x "$OUTPUT_DIR/s1am" "$OUTPUT_DIR/$BIN_NAME"
fi

# Docs
cp README.md          "$OUTPUT_DIR/README.md"
cp .env.example       "$OUTPUT_DIR/.env.example"
cp RELEASE_NOTES.md   "$OUTPUT_DIR/RELEASE_NOTES.md"
cp docs/USER_MANUAL.md "$OUTPUT_DIR/USER_MANUAL.md"

# Shell completion scripts
mkdir -p "$OUTPUT_DIR/completions"
cp scripts/s1am-completion.bash "$OUTPUT_DIR/completions/"
cp scripts/s1am-completion.zsh  "$OUTPUT_DIR/completions/"

cat > "$OUTPUT_DIR/QUICKSTART.txt" << EOF
s1am standalone binary ($PLATFORM)
====================================

Quick start:
  export S1_BASE_URL="https://your-tenant.sentinelone.net"
  export S1_API_TOKEN="your_token"
  ./s1am list-accounts --format table

Shell completion:
  # bash
  source completions/s1am-completion.bash
  # zsh
  cp completions/s1am-completion.zsh /usr/local/share/zsh/site-functions/_s1am

Security:
  - Never put real credentials into .env.example
  - Enter token at runtime (hidden prompt) or use a named profile
  - See USER_MANUAL.md and RELEASE_NOTES.md for full details
EOF

# ── Optional zip ─────────────────────────────────────────────────────────────
ZIPNAME="s1am-${PLATFORM}.zip"
rm -f "$OUTPUT_DIR"/*.zip "$ZIPNAME"   # never pack an older zip into the new one
# Pack one binary only: s1am (s1am.exe), which the docs and QUICKSTART use; the platform-named copy stays in $OUTPUT_DIR.
(cd "$OUTPUT_DIR" && zip -qr "../$ZIPNAME" . -x "$BIN_NAME")
echo "==> Zip: $ROOT_DIR/$ZIPNAME"
echo "==> Done. Binary: $OUTPUT_DIR/$BIN_NAME"
