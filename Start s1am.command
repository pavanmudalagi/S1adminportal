#!/usr/bin/env bash
# Double-click in Finder to start s1am (macOS). The first run installs what it needs; see README › Install on a new computer.
cd "$(dirname "$0")" && exec ./scripts/start.sh "$@"
