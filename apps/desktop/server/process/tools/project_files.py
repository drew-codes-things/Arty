import fnmatch
import itertools
import json
import os
import re
from pathlib import Path
from urllib.parse import unquote

from process.tools import card_free

try:
    import tomllib
except ImportError:
    tomllib = None

_GO_WORKSPACE, _PNPM_WORKSPACE, _CARGO, _PYPROJECT = "go.work", "pnpm-workspace.yaml", "Cargo.toml", "pyproject.toml"
_NAMES = (card_free.PACKAGE_FILE, _PYPROJECT, "setup.py", "setup.cfg", "pytest.ini", "tox.ini", _CARGO, "go.mod", "pom.xml", "build.gradle",
          "build.gradle.kts", "Makefile", "makefile", "GNUmakefile", "noxfile.py", "CMakeLists.txt", _GO_WORKSPACE, _PNPM_WORKSPACE)
_DOTNET_NAMES = ("*.sln", "*.slnx", "*.??proj")
_ANY_NAME = re.compile("|".join(map(fnmatch.translate, (*_NAMES, *_DOTNET_NAMES))), re.IGNORECASE if os.name == "nt" else 0)
WORKSPACE_FILES = (_CARGO, _GO_WORKSPACE, card_free.PACKAGE_FILE, _PNPM_WORKSPACE, _PYPROJECT)
_WORKSPACE = "workspace"
MOST_BYTES = 1_000_000
MOST_CHARS_OF_A_PATH = 4096
_GO_TOKEN = re.compile(r"""//.*|"(?:[^"\\]|\\.)*"|`[^`]*`|=>|[()\[\],]|(?:(?!//)[^\s()\[\],"`])+|\S""")
_GO_VERBS = frozenset("module go toolchain godebug require exclude replace retract use tool ignore".split())
_LOCAL_PATH = re.compile(r"\.{1,2}(?:[/\\]|\Z)|~?[/\\]|[A-Za-z]:[/\\]")
_LOCAL_ADDRESS = re.compile(r"(?:^|[\s@])(?:(?:file|link|portal):(?://)?|(?=\{root:))(.+)")
_FILLED_IN_LATER = re.compile(r"/*\$?\{[^}]*\}")
_JS_DEPENDENCIES = re.compile(r".*ependencies|overrides|resolutions|catalogs?")
_PYTHON_DEPENDENCIES = re.compile(r".*dependencies|sources")
_MEMBERS = re.compile("members")
_PATH = re.compile("path")
_YAML_VALUE = re.compile(r"""'(?:[^']|'')*'|"[^"\\]*"|[^\s'"&*!|>%@`{}\[\],-][^{}\[\],]*""")
_YAML_ITEM = re.compile(r"\s*-\s+(.*)")
_YAML_KEY = re.compile(r"""(['"]?)([\w-]+)\1\s*:(?:\s+(.*))?""")
_YAML_LIST = re.compile(r"\[(.*)\]")
_YAML_COMMENT = re.compile(r"(?:^|\s)#.*")


class NotUnderstood(ValueError):
    pass


def is_one(name):
    return bool(_ANY_NAME.fullmatch(name))


def holds_a_known_name(folder):
    return any(os.path.lexists(os.path.join(folder, name)) for name in _NAMES)


def holds_one(folder):
    return holds_a_known_name(folder) or any(next(Path(folder).glob(pattern), None) for pattern in _DOTNET_NAMES)


def _texts_in(value):
    if isinstance(value, str):
        return [value]
    inner = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return [text for each in inner for text in _texts_in(each)]


def _values_at(value, key_pattern):
    if isinstance(value, list):
        return [found for each in value for found in _values_at(each, key_pattern)]
    if not isinstance(value, dict):
        return []
    return [found for key, each in value.items() for found in ([each] if key_pattern.fullmatch(key) else _values_at(each, key_pattern))]


def _address_in(text):
    found = _LOCAL_ADDRESS.search(text)
    if found and len(found[1]) > MOST_CHARS_OF_A_PATH:
        raise NotUnderstood("an address too long for a path")
    return [unquote(_FILLED_IN_LATER.sub("..", found[1]))] if found else []


def _toml(text):
    if tomllib is None:
        raise NotUnderstood("this Python reads no TOML")
    return tomllib.loads(text)


def _named_by_npm(text):
    package = json.loads(text)
    if not isinstance(package, dict):
        raise NotUnderstood("a package is an object")
    versions = _texts_in(_values_at(package, _JS_DEPENDENCIES))
    local = [place for version in versions for place in (_address_in(version) or ([version] if _LOCAL_PATH.match(version) else []))]
    members = package.get("workspaces")
    return [*local, *_texts_in(members.get("packages") if isinstance(members, dict) else members)]


def _named_by_cargo(text):
    crate = _toml(text)
    package = crate.get("package")
    root = package.get(_WORKSPACE) if isinstance(package, dict) else None
    return _texts_in([_values_at(crate, _PATH), _values_at(crate, _MEMBERS), root])


def _named_by_python(text):
    project = _toml(text)
    sections = _values_at(project, _PYTHON_DEPENDENCIES)
    addresses = [place for line in _texts_in(project) for place in _address_in(line)]
    return [*addresses, *_texts_in([_values_at(sections, _PATH), _values_at(project, _MEMBERS)])]


def _go_statements(text):
    block = None
    for line in text.splitlines():
        words = [word for word in _GO_TOKEN.findall(line) if not word.startswith("//")]
        if not words:
            continue
        if block and words == [")"]:
            block = None
        elif block:
            yield block, words
        elif words[0] not in _GO_VERBS:
            raise NotUnderstood(words[0])
        elif words[1:] == ["("]:
            block = words[0]
        else:
            yield words[0], words[1:]
    if block:
        raise NotUnderstood("a block without an end")


def _go_text(word):
    return json.loads(word) if word.startswith('"') else word.strip("`")


def _named_by_go(text):
    named = []
    for verb, words in _go_statements(text):
        if verb == "use":
            named.extend(map(_go_text, words))
        elif verb == "replace":
            target = _go_text(words[words.index("=>") + 1])
            named.extend([target] if _LOCAL_PATH.match(target) else [])
    return named


def _yaml_text(value):
    if not _YAML_VALUE.fullmatch(value):
        raise NotUnderstood(value)
    return value[1:-1].replace("''", "'") if value[:1] in ("'", '"') else value


def _named_by_pnpm(text):
    named, is_in_packages = [], False
    for line in filter(str.strip, (_YAML_COMMENT.sub("", line).rstrip() for line in text.splitlines())):
        named.extend(_address_in(line.replace("'", " ").replace('"', " ").strip()))
        key, item = _YAML_KEY.fullmatch(line), _YAML_ITEM.fullmatch(line)
        if key:
            is_in_packages = key[2] == "packages"
            listed = key[3] if is_in_packages else None
            if listed and not _YAML_LIST.fullmatch(listed):
                raise NotUnderstood(listed)
            named.extend(_yaml_text(value.strip()) for value in (listed or "")[1:-1].split(",") if value.strip())
        elif is_in_packages and item:
            named.append(_yaml_text(item[1]))
        elif is_in_packages or not (line[0].isspace() or line.startswith("- ") or line == "---"):
            raise NotUnderstood(line)
    return named


_READERS = {card_free.PACKAGE_FILE: _named_by_npm, _CARGO: _named_by_cargo, _PYPROJECT: _named_by_python, "go.mod": _named_by_go,
            _GO_WORKSPACE: _named_by_go, _PNPM_WORKSPACE: _named_by_pnpm}


def _text_of(path):
    if not os.path.isfile(path):
        raise NotUnderstood("not a file")
    with open(path, "rb") as file:
        data = file.read(MOST_BYTES + 1)
    if len(data) > MOST_BYTES:
        raise NotUnderstood("too long")
    return data.decode("utf-8-sig")


def places_named_in(path, only_as_workspace=False):
    name = os.path.basename(path)
    try:
        text = _text_of(path) if name in _READERS or not os.access(path, os.R_OK) else ""
        if name not in _READERS or (only_as_workspace and _WORKSPACE not in text and name not in (_GO_WORKSPACE, _PNPM_WORKSPACE)):
            return []
        named = _READERS[name](text)
    except (OSError, ValueError, LookupError, TypeError, RecursionError):
        return None
    return list(dict.fromkeys(place.replace("\\", "/") for place in named if place))


def split_at_wildcard(place):
    parts = place.split("/")
    plain = list(itertools.takewhile(lambda part: not set("*?[{(") & set(part), parts))
    return "/".join(plain) or ("/" if place.startswith("/") else "."), parts[len(plain):]
