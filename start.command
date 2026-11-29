#!/bin/sh
# US Momentum Terminal launcher for macOS (Intel and Apple Silicon) and Linux.
set -u
cd "$(dirname "$0")" || { echo "The project folder could not be opened." >&2; exit 1; }

supported() {
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] in ((3,11),(3,12),(3,13)) else 1)' >/dev/null 2>&1
}

# Ready means: interpreter runs, packages import, completion marker present and
# the compiled frontend exists. install.py --check tests all of them.
ready() {
  .venv/bin/python -c '' >/dev/null 2>&1 || return 1
  .venv/bin/python install.py --check >/dev/null 2>&1
}

if ! ready; then
  echo 'Preparing the Python environment.'
  echo 'This needs internet, takes about a minute and only happens once.'
  started=0
  for candidate in \
    python3.13 python3.12 python3.11 python3 \
    /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 \
    /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/local/bin/python3.11 \
    /opt/anaconda3/bin/python3; do
    command -v "$candidate" >/dev/null 2>&1 || continue
    supported "$candidate" || continue
    started=1
    echo "Using $candidate"
    if "$candidate" install.py; then break; fi
    echo "$candidate could not finish the setup."
  done
  if ! ready; then
    echo >&2
    echo 'Setup did not finish, so the application cannot start yet.' >&2
    if [ "$started" -eq 0 ]; then
      echo 'No Python 3.11, 3.12 or 3.13 was found on this computer.' >&2
      echo 'Install one from https://www.python.org/downloads/ and run this file again.' >&2
    else
      .venv/bin/python install.py --check >&2 2>/dev/null || true
      echo 'Run install.py in this folder to see the full message, then run this file again.' >&2
    fi
    exit 1
  fi
fi

echo 'Starting US Momentum Terminal...'
exec .venv/bin/python -m backend.server --open "$@"
