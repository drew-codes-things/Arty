#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

is_ok() {
  [ -x "$1" ] && "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null
}

[ "$(uname -s)" = "Darwin" ] || { echo "setup-macos.sh is for macOS. Use setup-linux.sh on Linux." >&2; exit 1; }

REQUIREMENTS="server/requirements-macos.txt"
[ -f "$REQUIREMENTS" ] || { echo "$REQUIREMENTS is missing, so the Python packages can't be installed." >&2; exit 1; }

PY="${PYTHON:-}"

if [ -n "$PY" ] && ! is_ok "$PY"; then
  echo "PYTHON=$PY is older than 3.10; ignoring it." >&2
  PY=""
fi

if [ -z "$PY" ]; then
  for c in "$HOME/.local/bin/python3.12" /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 python3.12 python3.13 python3.11 python3; do
    resolved="$(command -v "$c" 2>/dev/null || true)"
    if [ -n "$resolved" ] && is_ok "$resolved"; then PY="$resolved"; break; fi
  done
fi

if [ -z "$PY" ]; then
  echo "==> No Python 3.10+ found; installing one with uv"
  UV="$(command -v uv || true)"
  if [ -z "$UV" ]; then
    python3 -m pip install --quiet --user uv
    UV="$(python3 -c 'import site,os;print(os.path.join(site.USER_BASE,"bin","uv"))')"
  fi
  "$UV" python install 3.12
  PY="$("$UV" python find 3.12)"
fi

if [ -z "$PY" ] || ! is_ok "$PY"; then
  echo "Could not find or install Python 3.10+. Set PYTHON=/path/to/python3.12 and retry." >&2
  exit 1
fi

echo "Using $("$PY" --version) at $PY"

command -v npm >/dev/null || { echo "npm is needed for the desktop app and isn't installed (brew install node)." >&2; exit 1; }

echo "==> Creating .venv"
rm -rf .venv
"$PY" -m venv .venv
source .venv/bin/activate
python -m pip install --quiet --upgrade pip wheel

echo "==> Installing Python dependencies (~500 MB the first time)"
pip install -r "$REQUIREMENTS"

echo "==> Fetching the Kokoro voice model (~340 MB)"
./download-kokoro.sh

echo "==> Installing desktop app dependencies"
( cd app && npm install )

echo "==> Settings"
if [ ! -f arty_config.yaml ]; then
  ( umask 077; cp arty_config.example.yaml arty_config.yaml )
fi
if [ -n "${ARTY_API_KEY:-}" ]; then
  python - <<'PYEOF'
import os, re
path = "arty_config.yaml"
text = open(path).read()
text = re.sub(r'^(\s*api_key:)\s*"[^"]*"(.*)$', lambda m: f'{m.group(1)} "{os.environ["ARTY_API_KEY"]}"', text, count=1, flags=re.M)
open(path, "w").write(text)
PYEOF
  echo "   saved the Arty API key"
elif grep -q 'api_key: ""' arty_config.yaml; then
  echo "   arty_config.yaml has no API key yet: Arty asks for it when it starts (or run again as ARTY_API_KEY=... ./setup-macos.sh)"
fi

cat <<'DONE'

Done. Start Arty with:
  cd app && npm start

When it runs from Terminal, macOS asks that Terminal for the microphone, and for Screen Recording and
Accessibility the first time Arty looks at the screen or clicks and types. Allow them in
System Settings > Privacy & Security.
DONE
