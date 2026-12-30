from process import config
from process.tts_func import engine

VOCABULARY = "vocabulary.*"
LISTENING_FILES = ("model.bin", "config.json", "tokenizer.json")
MISSING = "Something is missing in Arty's parts, so {what} won't work: {files}. starfire Desktop can fetch it again."


def _is_there(path):
    return path.is_file() and path.stat().st_size > 0


def missing_for_listening():
    folder = config.resolve(f"models/whisper/{config.setting('asr', 'model', 'base.en')}")
    missing = [folder / name for name in LISTENING_FILES if not _is_there(folder / name)]
    return missing if any(_is_there(path) for path in folder.glob(VOCABULARY)) else [*missing, folder / "vocabulary.txt"]


def missing_for_speaking():
    kokoro = config.setting("tts", "kokoro") or {}
    return [path for path in (engine.model_file(kokoro), config.resolve(kokoro.get("voices_path", engine.DEFAULT_VOICES_PATH)))
            if not _is_there(path)]


def missing_note():
    by_use = {"listening": missing_for_listening(), "speaking": missing_for_speaking()}
    lacking = [use for use, files in by_use.items() if files]
    if not lacking:
        return None
    return MISSING.format(what=" and ".join(lacking), files=", ".join(_name_of(path) for use in lacking for path in by_use[use]))


def _name_of(path):
    return path.relative_to(config.models_root()).as_posix() if path.is_relative_to(config.models_root()) else path.name
