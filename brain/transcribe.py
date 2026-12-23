import io
import os
import sys

from faster_whisper import WhisperModel

MODEL = os.environ.get("WHISPER_MODEL", "small")
MODELS_DIR = os.environ.get("WHISPER_MODELS_DIR", "/srv/ai/media/models")
STANDARD_INPUT = "-"


def stamp(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def sound_named(argument: str):
    return io.BytesIO(sys.stdin.buffer.read()) if argument == STANDARD_INPUT else argument


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: transcribe.py <audio-or-video-file, or - for standard input>", file=sys.stderr)
        return 2
    model = WhisperModel(MODEL, device="cpu", compute_type="int8", download_root=MODELS_DIR, cpu_threads=os.cpu_count() or 4)
    segments, info = model.transcribe(sound_named(sys.argv[1]), vad_filter=True, beam_size=1)
    print(f"(language: {info.language})")
    for segment in segments:
        text = segment.text.strip()
        if text:
            print(f"[{stamp(segment.start)}] {text}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
