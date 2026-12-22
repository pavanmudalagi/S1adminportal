#!/usr/bin/env bash
# Show or change which pages the s1am web UI shows. A shortcut for `PYTHONPATH=src python -m s1am features ...`
# with the project's virtualenv, so there is nothing to activate first. Works from any folder.
#
#   ./scripts/features.sh                        # what is on (only Accounts by default)
#   ./scripts/features.sh enable agents churn    # switch features on (or: enable all)
#   ./scripts/features.sh disable churn          # switch a feature off
#   ./scripts/features.sh reset                  # back to Accounts only
#
# Refresh the browser afterwards; no restart is needed. Switching a feature off only hides its pages:
# its data on this computer is kept. See README › Features.
set -e

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PY=""
for p in "$REPO_DIR/.venv/bin/python" "$REPO_DIR/venv/bin/python"; do
  if [ -x "$p" ]; then PY="$p"; break; fi
done
if [ -z "$PY" ]; then
  echo "No virtual environment in $REPO_DIR yet. Run ./scripts/start.sh once to create it, then try again." >&2
  exit 1
fi

export PYTHONPATH="$REPO_DIR/src${PYTHONPATH:+:$PYTHONPATH}"
exec "$PY" -W ignore -m s1am features "$@"
