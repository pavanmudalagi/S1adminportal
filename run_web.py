#!/usr/bin/env python3
"""
One-click launcher for the s1am web UI.

Usage:
  python run_web.py                # start on http://127.0.0.1:5173
  python run_web.py --port 8080    # custom port
  python run_web.py --no-browser   # start without opening the browser
  python run_web.py --no-reload    # do not restart itself when the code changes
  python run_web.py --features agents,churn   # show these features for this run only (see: python -m s1am features)

Code edits take effect without a restart: the server reloads itself when a Python or JSON file under
src/s1am changes (after any running sync or request finishes), and index.html is re-read on every
change — refresh the browser to see it.
"""
import argparse
import os
import sys
from pathlib import Path

# Started with another Python (e.g. `python3 run_web.py`) while the project has a .venv? Switch to it:
# the venv is where requirements.txt is installed (simple-salesforce, msal, openpyxl …).
_venv = Path(__file__).resolve().parent / ".venv"
_venv_python = _venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if (_venv_python.exists() and Path(sys.prefix).resolve() != _venv.resolve()
        and not os.environ.get("S1AM_NO_VENV_SWITCH")):
    print(f"  Using the project virtualenv ({_venv_python}) instead of {sys.executable}")
    if os.name == "nt":   # Windows has no real exec: run it and pass its exit code on
        import subprocess
        sys.exit(subprocess.call([str(_venv_python), *sys.argv]))
    os.execv(str(_venv_python), [str(_venv_python), *sys.argv])

# Ensure src/ is on the path when run directly (outside of `pip install -e .`)
_src = Path(__file__).resolve().parent / "src"
if str(_src) not in sys.path:
    sys.path.insert(0, str(_src))


def main():
    parser = argparse.ArgumentParser(description="Launch the s1am web UI")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5173, help="Port (default: 5173)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    parser.add_argument("--no-reload", action="store_true",
                        help="Do not reload when code changes (default: reload; also [web] auto_reload or S1AM_WEB_RELOAD)")
    parser.add_argument("--features", default=None, metavar="NAMES",
                        help="Comma-separated features to show for this run only, e.g. agents,churn or all "
                             "(default: the saved choice from 'python -m s1am features', else Accounts only)")
    args = parser.parse_args()
    if args.features is not None:
        from s1am import features as _ft
        try:
            os.environ[_ft.ENV] = ",".join(_ft.parse(args.features)) or "accounts"
        except ValueError as exc:
            parser.error(str(exc))
    if args.host not in ("127.0.0.1", "localhost", "::1") and os.environ.get("S1AM_ALLOW_REMOTE") != "1":
        parser.error("--host other than 127.0.0.1 exposes every console token without a login; set S1AM_ALLOW_REMOTE=1 to force it")

    try:
        from s1am.components.app import run
    except ImportError as exc:
        print(f"Error: {exc}")
        print("Install web dependencies first:  pip install flask")
        sys.exit(1)

    if os.environ.get("WERKZEUG_RUN_MAIN") is None:   # once, not again on every reload
        print(f"  s1am web UI  →  http://{args.host}:{args.port}")
        from s1am import features as _ft
        print(f"  Features shown: {', '.join(_ft.active())}  (change with: ./scripts/features.sh enable NAME)")
        print("  Code changes reload automatically; refresh the browser to see them. Ctrl+C to stop.\n")

    run(host=args.host, port=args.port, open_browser=not args.no_browser, reload=False if args.no_reload else None)


if __name__ == "__main__":
    main()
