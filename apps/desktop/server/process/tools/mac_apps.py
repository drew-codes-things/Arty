import plistlib
import re
from pathlib import Path
from xml.parsers.expat import ExpatError

from process.tools import session

OPEN = "open"
APP_SUFFIX = ".app"
BUNDLE_PATTERNS = ("*.app", "*/*.app")
NOT_AN_APP = re.compile(r"uninstall", re.I)
SYSTEM_APPLICATION_FOLDERS = (Path("/Applications"), Path("/System/Applications"))


def application_folders(home=None):
    return [*SYSTEM_APPLICATION_FOLDERS, (Path.home() if home is None else Path(home)) / "Applications"]


def bundle_info(bundle):
    try:
        with (bundle / "Contents" / "Info.plist").open("rb") as handle:
            info = plistlib.load(handle)
    except (OSError, ValueError, ExpatError):
        return {}
    return info if isinstance(info, dict) else {}


def _bundle_id(bundle):
    identifier = bundle_info(bundle).get("CFBundleIdentifier")
    return identifier if isinstance(identifier, str) and identifier else bundle.stem


def _bundles(folder):
    for pattern in BUNDLE_PATTERNS:
        for path in sorted(folder.glob(pattern)):
            if path.parent.suffix != APP_SUFFIX and path.is_dir():
                yield path


def installed_apps(folders=None):
    entries = {}
    for folder in application_folders() if folders is None else folders:
        if not folder.is_dir():
            continue
        for bundle in _bundles(folder):
            if not NOT_AN_APP.search(bundle.stem):
                entries.setdefault(bundle.stem.casefold(),
                                   {"id": _bundle_id(bundle), "path": bundle, "name": bundle.stem, "exec": ""})
    return entries


def launch_command(entry, url=""):
    return [OPEN, "-a", str(entry["path"]), *([url] if url else [])]


def launch(entry, url=""):
    return session.spawn(launch_command(entry, url))


def open_command(url):
    return [OPEN, url]
