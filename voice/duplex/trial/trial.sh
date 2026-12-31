#!/bin/bash
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DUPLEX=$(dirname "$HERE")
VOICE=$(dirname "$DUPLEX")
BRAIN=$(dirname "$VOICE")/brain
MOST_MINUTES=${TRIAL_MINUTES-110}
HIGHEST_MINUTES=110
PLACE=${TRIAL_PLACE:-/var/tmp}
FREE_DISK_GB=45
NEEDED_MB=13000

is_a_fit_time() {
  [[ "$1" =~ ^([0-9]{1,3})(\.([0-9]))?$ ]] || return 1
  local tenths=$((10#${BASH_REMATCH[1]} * 10 + ${BASH_REMATCH[3]:-0}))
  [ "$tenths" -ge 1 ] && [ "$tenths" -le $((HIGHEST_MINUTES * 10)) ]
}

check_the_machine() {
  local free_mb free_gb
  free_mb=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 0) || { echo "there is no graphics card to try" >&2; exit 1; }
  [ "$free_mb" -ge "$NEEDED_MB" ] || { echo "the card has $free_mb MB free and $NEEDED_MB MB are needed" >&2; exit 1; }
  free_gb=$(df --output=avail -BG "$PLACE" | tail -1 | tr -dc 0-9)
  [ "$free_gb" -ge "$FREE_DISK_GB" ] || { echo "$PLACE has $free_gb GB free and $FREE_DISK_GB GB are needed" >&2; exit 1; }
}

can_look_at_words() {
  echo '{"heard": "hello", "said": ""}' | env PYTHONDONTWRITEBYTECODE=1 BRAIN_API_KEY=trial MCPO_API_KEY=trial python3.12 "$HERE/look_desk.py" >/dev/null
}

check_the_brain() {
  local missing="the trial looks at what was said with Arty's own modules, so it needs the whole folder brain/ beside voice/, and $BRAIN isn't that"
  [ -f "$BRAIN/voice_talk.py" ] || { echo "$missing" >&2; exit 1; }
  [ -z "$STAND_IN" ] || return 0
  command -v python3.12 >/dev/null || { echo "install python3.12 first" >&2; exit 1; }
  can_look_at_words || { echo "$missing" >&2; exit 1; }
}

if [ "${1:-}" != --inside ]; then
  STAND_IN= SAID_YES=
  case "${1:-}" in
    --stand-in) STAND_IN=--stand-in; shift ;;
    --yes) SAID_YES=yes; shift ;;
  esac
  REPORT=$(realpath -m "${1:?usage: trial.sh [--stand-in | --yes] REPORT.md}")
  [ ! -e "$REPORT" ] || { echo "$REPORT is there already" >&2; exit 1; }
  is_a_fit_time "$MOST_MINUTES" || { echo "TRIAL_MINUTES must be a number from 0.1 to $HIGHEST_MINUTES" >&2; exit 1; }
  [ -n "$STAND_IN" ] || check_the_machine
  check_the_brain
  if [ -z "$STAND_IN" ]; then
    echo "The trial needs the whole folder brain/ beside voice/ to look at what was said. It is there: $BRAIN"
  fi
  if [ -z "$STAND_IN$SAID_YES" ]; then
    echo "The trial also fetches Arty's own voice models with voice/fetch-models.sh, more than 600 MB, and removes everything at the end."
    "$DUPLEX/install.sh" --ask "a new folder in $PLACE" "$HERE/requirements.txt"
  fi
  FOLDER=$(mktemp -d "$PLACE/arty-duplex-trial.XXXXXX")
  RUNNING=
  clean_up() {
    trap - EXIT
    trap '' INT TERM HUP
    if [ -n "$RUNNING" ] && kill -0 "$RUNNING" 2>/dev/null; then
      kill -TERM "$RUNNING"
      wait "$RUNNING" || true
    fi
    rm -rf -- "$FOLDER"
    echo "removed $FOLDER"
  }
  trap clean_up EXIT
  trap 'exit 130' INT TERM HUP
  timeout --signal=TERM --kill-after=30 "${MOST_MINUTES}m" bash "$HERE/trial.sh" --inside "$FOLDER" "$REPORT" "$STAND_IN" &
  RUNNING=$!
  STATUS=0
  wait "$RUNNING" || STATUS=$?
  RUNNING=
  [ "$STATUS" != 124 ] || echo "stopped after $MOST_MINUTES minutes" >&2
  exit "$STATUS"
fi

FOLDER=$2 REPORT=$3 STAND_IN=$4
SERVICE=
stop_service() {
  trap - EXIT
  trap '' TERM
  if [ -n "$SERVICE" ] && kill -0 "$SERVICE" 2>/dev/null; then
    kill -TERM "$SERVICE"
    wait "$SERVICE" || true
  fi
}
trap stop_service EXIT
trap 'exit 143' TERM

mkdir -p "$FOLDER/home" "$FOLDER/tmp"
export HOME="$FOLDER/home" TMPDIR="$FOLDER/tmp" XDG_CACHE_HOME="$FOLDER/home/cache" HF_HOME="$FOLDER/home/hub" PYTHONDONTWRITEBYTECODE=1
export BRAIN_API_KEY=trial MCPO_API_KEY=trial
export ARTY_API_KEY=trial
DUPLEX_SECRET=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
export DUPLEX_SECRET

if [ -n "$STAND_IN" ]; then
  PYTHON=${TRIAL_PYTHON:-python3}
  export DUPLEX_ENGINE=stand-in
else
  "$DUPLEX/install.sh" --yes "$FOLDER" "$HERE/requirements.txt"
  "$VOICE/fetch-models.sh" "$FOLDER/voice-models"
  PYTHON="$FOLDER/venv/bin/python"
  export DUPLEX_ENGINE=model DUPLEX_MODEL_FOLDER="$FOLDER/model" DUPLEX_VOICE_CLIP="$FOLDER/arty.wav"
  export VOICE_MODEL="$FOLDER/voice-models/en_GB-alan-medium.onnx" WHISPER_FOLDER="$FOLDER/voice-models"
  export SMART_TURN_MODEL="$FOLDER/voice-models/smart-turn-v3.2-cpu.onnx" SILERO_VAD_MODEL="$FOLDER/voice-models/silero_vad.onnx"
  export MOONSHINE_MODEL="$FOLDER/voice-models/moonshine-tiny-streaming-en" WAKE_SPOTTER_MODEL="$VOICE/models/hey-arty"
  "$PYTHON" "$HERE/measure.py" --voice-clip "$FOLDER/arty.wav"
fi

DUPLEX_PORT=${DUPLEX_PORT:-18310}
export DUPLEX_PORT
"$PYTHON" "$DUPLEX/service.py" >"$FOLDER/service.log" 2>&1 &
SERVICE=$!
"$PYTHON" "$HERE/measure.py" $STAND_IN --port "$DUPLEX_PORT" --report "$REPORT" || { tail -20 "$FOLDER/service.log" >&2; exit 1; }
cat "$REPORT"
