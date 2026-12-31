#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

[ "$(uname -s)" = "Darwin" ] || { echo "build-app-mac.sh builds the Mac app and has to run on a Mac." >&2; exit 1; }
command -v rsync >/dev/null || { echo "rsync is needed to build." >&2; exit 1; }
command -v npx >/dev/null || { echo "Node.js (npx) is needed to build." >&2; exit 1; }

case "$(uname -m)" in
  x86_64) PY_ARCH="x86_64";  BUILD_ARCH="x64" ;;
  arm64)  PY_ARCH="aarch64"; BUILD_ARCH="arm64" ;;
  *) echo "Can't build for $(uname -m): only x86_64 and arm64." >&2; exit 1 ;;
esac

if [ -n "${1:-}" ] && [ "$1" != "$BUILD_ARCH" ]; then
  echo "This Mac builds $BUILD_ARCH: its Python packages have to be installed here. Run it on a $1 Mac for $1." >&2
  exit 1
fi

PY_VERSION="3.12.14"
PY_RELEASE="20260901"
PY_ASSET="cpython-${PY_VERSION}+${PY_RELEASE}-${PY_ARCH}-apple-darwin-install_only.tar.gz"
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PY_RELEASE}/${PY_ASSET}"
PY_SHA256="${PY_SHA256:-}"
if [ -z "$PY_SHA256" ]; then
  echo "Set PY_SHA256 to the sha256 of $PY_ASSET from the SHA256SUMS file of release $PY_RELEASE, then run again." >&2
  exit 1
fi

WHISPER_MODEL="base.en"
REQUIREMENTS="server/requirements-macos.txt"
CACHE="app/build/cache"
STAGE="app/build/backend"
PY="$STAGE/python/bin/python3.12"
SITE="$STAGE/python/lib/python3.12/site-packages"
HF_CLI_AGENT_FILES=(system skills extensions _skills spaces)
HF_SKILLS_BLOCK_START="^# Skills directories for AI agents"

strip_hf_agent_tooling() {
  local hub="$SITE/huggingface_hub"
  local metadata=("$SITE"/huggingface_hub-*.dist-info/METADATA)
  local file
  for file in "${HF_CLI_AGENT_FILES[@]}"; do
    rm -f "$hub/cli/$file.py"
  done
  rm -f "$STAGE/python/bin/hf"
  sed -i.bak "/$HF_SKILLS_BLOCK_START/,/^\$/d" "$hub/constants.py"
  rm -f "$hub/constants.py.bak"
  sed -i.bak '/^$/,$d' "${metadata[@]}"
  rm -f "${metadata[@]/%/.bak}"
  for file in "${HF_CLI_AGENT_FILES[@]}"; do
    [ ! -e "$hub/cli/$file.py" ] || { echo "Couldn't remove huggingface_hub/cli/$file.py." >&2; exit 1; }
  done
  if grep -q "_SKILLS_" "$hub/constants.py" || grep -q '^$' "${metadata[@]}"; then
    echo "The bundled huggingface_hub still has its agent tooling (constants.py or METADATA)." >&2
    exit 1
  fi
}

[ -f "$REQUIREMENTS" ] || { echo "$REQUIREMENTS is missing, so the backend can't be built." >&2; exit 1; }

if [ ! -s models/kokoro/voices-v1.0.bin ] || { [ ! -s models/kokoro/kokoro-v1.0.onnx ] && [ ! -s models/kokoro/kokoro-v1.0.int8.onnx ]; }; then
  echo "No Kokoro voice model. Run ./download-kokoro.sh (or ./download-kokoro.sh light) first." >&2
  exit 1
fi
KOKORO_EXCLUDES=()
if [ -s models/kokoro/kokoro-v1.0.int8.onnx ]; then
  KOKORO_EXCLUDES=(--exclude 'kokoro-v1.0.onnx')
fi

[ -d app/node_modules/electron-builder ] || ( cd app && npm install )

mkdir -p "$CACHE"
verify_python_download() {
  echo "$PY_SHA256  $1" | shasum -a 256 -c - >/dev/null
}

if [ -s "$CACHE/$PY_ASSET" ] && ! verify_python_download "$CACHE/$PY_ASSET"; then
  echo "The cached $PY_ASSET does not match PY_SHA256; downloading it again." >&2
  rm -f "$CACHE/$PY_ASSET"
fi
if [ ! -s "$CACHE/$PY_ASSET" ]; then
  echo "==> Downloading a relocatable Python $PY_VERSION"
  curl -# -fL --retry 3 -o "$CACHE/$PY_ASSET.part" "$PY_URL"
  verify_python_download "$CACHE/$PY_ASSET.part" || { rm -f "$CACHE/$PY_ASSET.part"; echo "$PY_ASSET does not match PY_SHA256." >&2; exit 1; }
  mv "$CACHE/$PY_ASSET.part" "$CACHE/$PY_ASSET"
fi

echo "==> Staging the backend"
rm -rf "$STAGE"
mkdir -p "$STAGE"
tar -xzf "$CACHE/$PY_ASSET" -C "$STAGE"

echo "==> Installing backend dependencies"
"$PY" -m pip install --quiet --no-cache-dir --upgrade pip
"$PY" -m pip install --quiet --no-cache-dir -r "$REQUIREMENTS"

echo "==> Fetching Whisper $WHISPER_MODEL"
mkdir -p "$STAGE/models/whisper"
"$PY" - "$STAGE/models/whisper/$WHISPER_MODEL" <<'PYEOF'
import sys
from huggingface_hub import snapshot_download

snapshot_download(
    f"Systran/faster-whisper-{sys.argv[1].rsplit('/', 1)[-1]}",
    local_dir=sys.argv[1],
    allow_patterns=["*.json", "*.txt", "*.bin"],
)
PYEOF

echo "==> Trimming what the app will never run"
rm -rf "$STAGE/models/whisper/$WHISPER_MODEL/.cache"
rm -rf "$STAGE/python/include" "$STAGE/python/share"
find "$STAGE/python/bin" -mindepth 1 ! -name 'python*' -delete
rm -rf "$STAGE"/python/lib/tcl* "$STAGE"/python/lib/libtcl* "$STAGE"/python/lib/libtk*
rm -rf "$STAGE"/python/lib/python3.12/{test,idlelib,tkinter,turtledemo,lib2to3,ensurepip}
rm -rf "$STAGE"/python/lib/python3.12/site-packages/{pip,setuptools,wheel}
rm -rf "$STAGE"/python/lib/python3.12/site-packages/{pip,setuptools,wheel}-*.dist-info
find "$STAGE/python" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$STAGE/python" -name '*.pyc' -delete 2>/dev/null || true
strip_hf_agent_tooling

echo "==> Copying the backend and its assets"
rsync -a --exclude '__pycache__' --exclude 'tests' --exclude '.pytest_cache' --exclude '.mypy_cache' --exclude '.ruff_cache' server "$STAGE/"
rsync -a ${KOKORO_EXCLUDES[@]+"${KOKORO_EXCLUDES[@]}"} models/kokoro "$STAGE/models/"
cp arty_config.example.yaml "$STAGE/arty_config.example.yaml"
cp ../../LICENSE ../../NOTICE "$STAGE/"
mkdir -p "$STAGE/extension"
cp ../../extensions/browser/background.js "$STAGE/extension/background.js"

echo "==> Building the disk image and zip ($BUILD_ARCH), signed ad hoc"
( cd app && npx electron-builder --mac dmg zip "--$BUILD_ARCH" )

DMG="$(ls -t app/dist/Arty-*.dmg 2>/dev/null | head -1 || true)"
ZIP="$(ls -t app/dist/Arty-*-mac.zip 2>/dev/null | head -1 || true)"

echo
echo "Done."
if [ -n "$DMG" ]; then
  echo "  $DMG ($(du -h "$DMG" | cut -f1))"
else
  echo "  No disk image was produced." >&2
fi
if [ -n "$ZIP" ]; then
  echo "  $ZIP ($(du -h "$ZIP" | cut -f1))"
fi
echo "  The app is not notarised. On first launch: right-click Arty and choose Open, or open System Settings,"
echo "  Privacy & Security and choose Open Anyway."
