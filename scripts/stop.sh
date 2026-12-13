#!/usr/bin/env bash
# Stop the s1am web UI started from this folder (./scripts/start.sh or python run_web.py).
# Usage: ./scripts/stop.sh [--port PORT] [--force]
#
# Stops the live-reload watcher, the server it runs (the usage and churn schedulers are threads inside it) and any
# command the UI is still running (python -m s1am). Only processes whose working folder is this repo are touched, so a
# copy of the portal elsewhere is left alone.
#   --port PORT  stop only the server listening on PORT (with its watcher and running commands)
#   --force      stop even while a usage or churn sync is running (the sync is cut off and runs again next time)
set -u

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd -P)"
PORT=""
FORCE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)  PORT="${2:-}"; shift 2 ;;
    --force) FORCE=1; shift ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done

cwd_of()   { lsof -a -p "$1" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -1; }
ports_of() { lsof -a -p "$1" -iTCP -sTCP:LISTEN -P -n -Fn 2>/dev/null | sed -n 's/^n.*:\([0-9]*\)$/\1/p' | sort -u; }
alive()    { kill -0 "$1" 2>/dev/null; }

# run_web.py processes of this repo: the watcher and the server (with live reload the server is the watcher's child).
ALL=""
for pid in $(pgrep -f "run_web\.py" 2>/dev/null); do
  [[ "$(cwd_of "$pid")" == "$REPO_DIR" ]] && ALL="$ALL $pid"
done
if [[ -z "${ALL// }" ]]; then
  echo "s1am web UI is not running from $REPO_DIR."
  exit 0
fi

# Narrow to one port: its server, plus the watcher that restarts it.
TARGETS="$ALL"
if [[ -n "$PORT" ]]; then
  TARGETS=""
  for pid in $ALL; do
    if ports_of "$pid" | grep -qx "$PORT"; then
      TARGETS="$TARGETS $pid"
      parent="$(ps -o ppid= -p "$pid" | tr -d ' ')"
      [[ " $ALL " == *" $parent "* ]] && TARGETS="$TARGETS $parent"
    fi
  done
  if [[ -z "${TARGETS// }" ]]; then
    echo "No s1am web UI from this folder is listening on port $PORT."
    exit 0
  fi
fi
# The watcher and the server share the listening socket, so a watcher can be picked up twice.
TARGETS="$(echo $TARGETS | tr ' ' '\n' | sort -un | tr '\n' ' ')"

# Commands the UI started (python -m s1am …) are children of the server.
CHILDREN=""
for pid in $TARGETS; do
  for c in $(pgrep -P "$pid" 2>/dev/null); do
    [[ " $TARGETS " == *" $c "* ]] || CHILDREN="$CHILDREN $c"
  done
done

# Do not cut off a sync unless asked to.
PORTS="$(for pid in $TARGETS; do ports_of "$pid"; done | sort -un | tr '\n' ' ')"
if [[ $FORCE -eq 0 ]]; then
  busy=""
  for p in $PORTS; do
    for kind in usage churn; do
      if curl -s --max-time 3 "http://127.0.0.1:$p/api/$kind/sync-status" | grep -q '"running": *true'; then
        busy="$busy $kind"
      fi
    done
  done
  if [[ -n "$busy" ]]; then
    echo "A sync is running (${busy# }). Wait for it to finish, or stop anyway with: $0 --force" >&2
    exit 1
  fi
fi

for p in $PORTS; do echo "Stopping s1am web UI on http://127.0.0.1:$p"; done
for pid in $CHILDREN; do echo "  command  $pid  $(ps -o args= -p "$pid" | sed 's/^[^ ]* //' | cut -c1-80)"; done
for pid in $TARGETS; do
  role="server"
  for c in $(pgrep -P "$pid" 2>/dev/null); do [[ " $TARGETS " == *" $c "* ]] && role="watcher"; done
  printf '  %-8s %s\n' "$role" "$pid"
done

# Watcher first so it cannot restart the server, then the server, then the commands.
kill -TERM $TARGETS $CHILDREN 2>/dev/null
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
  left=""
  for pid in $TARGETS $CHILDREN; do alive "$pid" && left="$left $pid"; done
  [[ -z "$left" ]] && break
  sleep 0.5
done
if [[ -n "${left:-}" ]]; then
  echo "  still running after 10 s, forcing:$left"
  kill -KILL $left 2>/dev/null
  sleep 0.5
fi

left=""
for pid in $TARGETS $CHILDREN; do alive "$pid" && left="$left $pid"; done
if [[ -n "$left" ]]; then
  echo "Could not stop:$left" >&2
  exit 1
fi
echo "Stopped."
