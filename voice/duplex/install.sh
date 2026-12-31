#!/bin/bash
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ANSWER= ASK_ONLY=
case "${1:-}" in
  --yes) ANSWER=yes; shift ;;
  --ask) ASK_ONLY=yes; shift ;;
esac
FOLDER=${1:?usage: install.sh [--yes | --ask] FOLDER [MORE_REQUIREMENTS]}
MORE=${2:-}
REQUIREMENTS=("$HERE/requirements.txt")
PACKAGE_INDEX=https://pypi.org/simple
DISK_GB=45
NEWEST=2026-12-24T00:00:00Z
MODEL_URL=${MODEL_URL:-https://huggingface.co/higurashi-ai/Haru-4B/resolve/8d6e83bcd3701a76fc27a764965665da1df7da78}
MODEL_FILES=(
  "config.json 2735 blob:cb2815b7faddf150c93045ad3e76d6da8e22885c"
  "tokenizer.json 19989325 sha256:06b9509352d2af50381ab2247e083b80d32d5c0aba91c272ca9ff729b6a0e523"
  "model.safetensors 10540113510 sha256:ad2c3534ef6bd88525e22e5da3ac4fb739368406bf3b1c852cbafbade647c0fa"
)

has_a_compiler() {
  if [ -n "${CC+set}" ]; then
    command -v "$CC" >/dev/null
  else
    command -v gcc >/dev/null || command -v clang >/dev/null
  fi
}

COMPILER_NOTE=
if has_a_compiler; then
  REQUIREMENTS+=("$HERE/requirements-fast.txt")
else
  COMPILER_NOTE="There is no C compiler (gcc or clang), so the packages for the faster way of making sound are left out."
fi
OLDEST_GLIBC=2_28
if [ -n "$MORE" ]; then
  REQUIREMENTS+=("$MORE")
  OLDEST_GLIBC=2_34
fi

tell_what_it_takes() {
  local line size total=0
  for line in "${MODEL_FILES[@]}"; do
    read -r _ size _ <<<"$line"
    total=$((total + size))
  done
  local packages
  packages=$(printf ' and %s' "${REQUIREMENTS[@]}")
  local tenths=$(((total + 99999999) / 100000000))
  cat <<TEXT
This installs the experiment of talking at the same time into $FOLDER:
- the model Haru-4B, $((tenths / 10)).$((tenths % 10)) GB, from ${MODEL_URL%%/resolve/*}
- the Python packages in ${packages# and } and those they need, several GB, from $PACKAGE_INDEX
Allow $DISK_GB GB of disk space for all of it.${COMPILER_NOTE:+
$COMPILER_NOTE}
TEXT
}

ask_first() {
  tell_what_it_takes
  if [ -z "$ANSWER" ]; then
    printf 'Type yes to go on: '
    read -r ANSWER || true
  fi
  [ "$ANSWER" = yes ] || { echo "nothing was installed" >&2; exit 1; }
}

if [ -n "$ASK_ONLY" ]; then
  ask_first
  exit 0
fi

for tool in uv python3.12 curl; do
  command -v "$tool" >/dev/null || { echo "install $tool first" >&2; exit 1; }
done

ask_first
mkdir -p "$FOLDER/model"
export UV_CACHE_DIR="$FOLDER/cache" UV_PYTHON_DOWNLOADS=never UV_NO_CONFIG=1

lock_packages() {
  uv pip compile "${REQUIREMENTS[@]}" --quiet --default-index "$PACKAGE_INDEX" --generate-hashes --no-build --exclude-newer "$NEWEST" \
    --python-version 3.12 --python-platform x86_64-manylinux_$OLDEST_GLIBC --output-file "$FOLDER/requirements.lock"
}

install_packages() {
  python3.12 -I "$HERE/pins.py" locks "${REQUIREMENTS[@]}" "$FOLDER/requirements.lock"
  uv venv --quiet --python python3.12 "$FOLDER/venv"
  uv pip install --quiet --python "$FOLDER/venv/bin/python" --default-index "$PACKAGE_INDEX" --require-hashes --no-build -r "$FOLDER/requirements.lock"
}

fetch_model() {
  local name size checksum
  for line in "${MODEL_FILES[@]}"; do
    read -r name size checksum <<<"$line"
    python3.12 -I "$HERE/pins.py" file "$FOLDER/model/$name" "$size" "$checksum" && continue
    curl -fL --silent --show-error --retry 3 --max-filesize "$size" -o "$FOLDER/model/$name" "$MODEL_URL/$name"
    if ! python3.12 -I "$HERE/pins.py" file "$FOLDER/model/$name" "$size" "$checksum"; then
      rm -f "$FOLDER/model/$name"
      echo "$name isn't the file that was checked, so it was deleted" >&2
      exit 1
    fi
  done
}

lock_packages
install_packages
fetch_model
echo "installed in $FOLDER"
