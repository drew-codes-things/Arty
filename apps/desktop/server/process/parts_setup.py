import os
import stat
import zipfile
from pathlib import Path

import yaml

from process import config, connection

ADDRESS, KEY, VOICE, DATA, UNREACHABLE = "address", "key", "voice", "data", "unreachable"
VOICES_PATH = "models/kokoro/voices-v1.0.bin"
VOICE_ENDING = ".npy"


class NotSet(Exception):
    def __init__(self, why):
        super().__init__(f"the {why} was not taken" if why != UNREACHABLE else "Arty was not reached")
        self.why = why


def find_models_beside_the_parts():
    is_packed_with_them = (config.REPO_ROOT / config.MODELS_FOLDER).is_dir()
    config.find_models_in(config.REPO_ROOT if is_packed_with_them else config.REPO_ROOT.parent)


def _voices_here():
    try:
        with zipfile.ZipFile(config.resolve(VOICES_PATH)) as voices:
            return {name.removesuffix(VOICE_ENDING) for name in voices.namelist()}
    except (OSError, zipfile.BadZipFile):
        return set()


def _is_for_this_user_only(folder):
    if os.name != "posix":
        return True
    status = folder.stat()
    return status.st_uid == os.getuid() and not status.st_mode & (stat.S_IRWXG | stat.S_IRWXO)


def _data_folder(text):
    folder = Path(text)
    try:
        if not folder.is_absolute() or not folder.is_dir() or not _is_for_this_user_only(folder):
            raise NotSet(DATA)
        folder = folder.resolve()
        if any(place.samefile(config.REPO_ROOT) for place in (folder, *folder.parents)):
            raise NotSet(DATA)
    except OSError:
        raise NotSet(DATA) from None
    if not os.access(folder, os.R_OK | os.W_OK | os.X_OK):
        raise NotSet(DATA)
    return folder


def checked(settings):
    find_models_beside_the_parts()
    try:
        home = connection.cleaned(connection.Connection(settings[ADDRESS], settings[KEY]))
    except ValueError:
        raise NotSet(ADDRESS) from None
    voices = _voices_here()
    if voices and settings[VOICE] not in voices:
        raise NotSet(VOICE)
    return home, _data_folder(settings[DATA])


def reach(home):
    try:
        connection.check(home)
    except connection.KeyNotAccepted:
        raise NotSet(KEY) from None
    except connection.NotArty:
        raise NotSet(ADDRESS) from None
    except ValueError:
        raise NotSet(UNREACHABLE) from None


def keep(home, voice, folder):
    config.keep_data_in(folder)
    try:
        if not isinstance(config.load_config(), dict):
            raise NotSet(DATA)
    except (OSError, ValueError, yaml.YAMLError):
        raise NotSet(DATA) from None
    config.hold_in_memory("brain", {"base_url": home.base_url, "api_key": home.api_key, "remote_url": ""})
    kokoro = config.setting("tts", "kokoro") or {}
    config.hold_in_memory("tts", {"provider": "kokoro", "kokoro": {**kokoro, "voice": voice, "blend": None}})
    config.hold_in_memory("computer", {"enabled": True})
    config.hold_in_memory("screen_control", {"enabled": True})
    config.hold_in_memory("context", {"frontmost_app": False})
