#!/bin/bash
set -euo pipefail
umask 022

LIST_ONLY=
ONLY_VOICE_ID=
ONLY_KOKORO=
while :; do
  case "${1:-}" in
    --list) LIST_ONLY=yes ;;
    --voice-id) ONLY_VOICE_ID=yes ;;
    --kokoro) ONLY_KOKORO=yes ;;
    *) break ;;
  esac
  shift
done
TARGET=${1:-/opt/ai-arty/models}
SMART_TURN_URL=https://huggingface.co/pipecat-ai/smart-turn-v3/resolve/f766f81d3cfdf7737ac64aad813d91bbfd56bf93/smart-turn-v3.2-cpu.onnx
SMART_TURN_SHA=2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f
SILERO_URL=https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.3/src/silero_vad/data/silero_vad.onnx
SILERO_SHA=1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3
MOONSHINE_URL=https://download.moonshine.ai/model/tiny-streaming-en/quantized_26_11_02
MOONSHINE_DIR=moonshine-tiny-streaming-en
MOONSHINE_FILES=(
  "adapter.ort c5f9f7cc98c27a965d8e200816f7e5c07b892712bb30cf07444bbde4ffd38199"
  "cross_kv.ort 5f68900da4ea20f40fbe67bbec36399f0d47faedbd7198b29abd9dc5f472ef9f"
  "decoder_kv.ort 6564f2c9a19de44195a53e336e07d05108f14babab57105d623bb68b79572d75"
  "encoder.ort 617e403b2aae48f2474e0b148bf835deb9510bc8692efeabfe27203959a3256e"
  "frontend.model.ort 5662679f0e5758646d8eade3bc4b5d9ebda875feb6e696c0cc5f1a08fea2219e"
  "frontend.weights.ort 55c91d7efab9f7506d7d753131cba72145ff016be3447319fe414a31e13f25b4"
  "streaming_config.json 74fe5ddebd63b17caf59e8a3b18c17547ff7bce1642050edbb1c3962674f8950"
  "tokenizer.bin 6884b35fd6377d4c4d32336a0bc152f36b64d1e45b6503683cdc238250a8472d"
)
WHISPER_TINY_URL=https://huggingface.co/Systran/faster-whisper-tiny.en/resolve/0d3d19a32d3338f10357c0889762bd8d64bbdeba
WHISPER_TINY_FILES=(
  "config.json 2317 14b1b421a90349bc551b881461426b561a874049cb9e4c4864f2ca384f6a7cc5"
  "tokenizer.json 2128466 929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df"
  "vocabulary.txt 422309 ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf"
  "model.bin 75537502 1a5afae06a4db91c975c9a9d78be5cc110ee4ea022ad57d55492e4550e936b2a"
)
WHISPER_SMALL_URL=https://huggingface.co/Systran/faster-whisper-small.en/resolve/d1d751a5f8271d482d14ca55d9e2deeebbae577f
WHISPER_SMALL_FILES=(
  "config.json 2657 666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae"
  "tokenizer.json 2128466 929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df"
  "vocabulary.txt 422309 ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf"
  "model.bin 483545366 62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a"
)
PIPER_URL=https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_GB/alan/medium
PIPER_FILES=(
  "en_GB-alan-medium.onnx 63201294 0a309668932205e762801f1efc2736cd4b0120329622adf62be09e56339d3330"
  "en_GB-alan-medium.onnx.json 4888 c0f0d124e5895c00e7c03b35dcc8287f319a6998a365b182deb5c8e752ee8c1e"
)
KOKORO_URL=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
KOKORO_FILES=(
  "voices-v1.0.bin 28214398 bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"
  "kokoro-v1.0.int8.onnx 92361271 6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb"
)
VOICE_ID_DIR=voice-id
VOICE_ID_FILE=voxceleb_CAM++_LM.onnx
VOICE_ID_URL=https://huggingface.co/Wespeaker/wespeaker-voxceleb-campplus-LM/resolve/c5e01c6fcffcce160861e7e79782828320192b5c/voxceleb_CAM%2B%2B_LM.onnx
VOICE_ID_SHA=1068e4ac3a76bb9c769e6816ef30bf89363f6e966f1d938210cb8ed4038f8e93
VOICE_ID_CARD='{"name": "wespeaker-voxceleb-campplus-LM", "file": "'$VOICE_ID_FILE'", "features": "fbank-80", "same": 0.57, "different": 0.26, "speech_seconds": 2, "sha256": "'$VOICE_ID_SHA'"}'

matches() {
  [ -f "$1" ] && echo "$2  $1" | sha256sum -c --quiet - >/dev/null 2>&1
}

fetch() {
  local url=$1 sha=$2 name=$3 size=${4:-unknown}
  if [ -n "$LIST_ONLY" ]; then
    echo "$name $size $sha $url"
    return
  fi
  if matches "$TARGET/$name" "$sha"; then
    echo "$name already in place"
    return
  fi
  mkdir -p "$(dirname "$TARGET/$name")"
  local part=$TARGET/$name.part
  if ! matches "$part" "$sha"; then
    if [ -f "$part" ] && { [ "$size" = unknown ] || [ "$(stat -c %s "$part")" -ge "$size" ]; }; then
      rm -f "$part"
    fi
    curl -fsSL -C - -o "$part" "$url"
  fi
  if ! matches "$part" "$sha"; then
    rm -f "$part"
    echo "$name did not match its pinned SHA-256, not installed" >&2
    exit 1
  fi
  chmod 644 "$part"
  mv "$part" "$TARGET/$name"
  echo "$name installed"
}

fetch_all() {
  local base=$1 folder=$2 file size sha
  shift 2
  for entry in "$@"; do
    read -r file size sha <<< "$entry"
    fetch "$base/$file" "$sha" "$folder$file" "$size"
  done
}

fetch_voice_id() {
  fetch "$VOICE_ID_URL" "$VOICE_ID_SHA" "$VOICE_ID_DIR/$VOICE_ID_FILE" 29292449
  if [ -z "$LIST_ONLY" ]; then
    printf '%s\n' "$VOICE_ID_CARD" > "$TARGET/$VOICE_ID_DIR/voice-id.json.part"
    chmod 644 "$TARGET/$VOICE_ID_DIR/voice-id.json.part"
    mv "$TARGET/$VOICE_ID_DIR/voice-id.json.part" "$TARGET/$VOICE_ID_DIR/voice-id.json"
    echo "$VOICE_ID_DIR/voice-id.json written"
  fi
}

if [ -n "$ONLY_VOICE_ID" ]; then
  fetch_voice_id
  exit
fi
if [ -n "$ONLY_KOKORO" ]; then
  fetch_all "$KOKORO_URL" kokoro/ "${KOKORO_FILES[@]}"
  exit
fi

fetch "$SMART_TURN_URL" "$SMART_TURN_SHA" smart-turn-v3.2-cpu.onnx 8679182
fetch "$SILERO_URL" "$SILERO_SHA" silero_vad.onnx 2327524
for entry in "${MOONSHINE_FILES[@]}"; do
  read -r file sha <<< "$entry"
  fetch "$MOONSHINE_URL/$file" "$sha" "$MOONSHINE_DIR/$file"
done
fetch_all "$WHISPER_TINY_URL" faster-whisper-tiny.en/ "${WHISPER_TINY_FILES[@]}"
fetch_all "$WHISPER_SMALL_URL" faster-whisper-small.en/ "${WHISPER_SMALL_FILES[@]}"
fetch_all "$PIPER_URL" "" "${PIPER_FILES[@]}"
