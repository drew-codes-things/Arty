"""SSH access to the assistant's desktop VM, shared by the MCP tool servers.

Everything runs as the `ai` account over a dedicated key, so the tools can do
exactly what that account can do. Revoking access is removing the key from its
authorized_keys.
"""
import concurrent.futures
import contextlib
import fnmatch
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import threading
import urllib.request

SETTINGS_FILE = os.environ.get("WORKSPACE_ENV", "/srv/ai/secrets/workspace.env")
USER = os.environ.get("WORKSPACE_USER", "ai")
KEY = os.environ.get("WORKSPACE_KEY", "/srv/ai/mcp/workspace_key")
KNOWN_HOSTS = os.environ.get("WORKSPACE_KNOWN_HOSTS", "/srv/ai/mcp/workspace_known_hosts")
CONTROL_DIR = os.environ.get("WORKSPACE_CONTROL_DIR", "/srv/ai/mcp/ssh-control")
HOST_ALIAS = os.environ.get("WORKSPACE_HOST_ALIAS", "arty-desktop")
HOST_KEY_REFUSED = b"Host key verification failed"
UNPINNED_MESSAGE = (b"the desktop machine's host key doesn't match the pinned one (or none is pinned yet), so nothing "
                    b"was sent. If the VM was rebuilt on purpose, run bin/pin-desktop-host-key on the laptop and deploy again.")
ENGINE_KEY = os.environ.get("ARTY_ENGINE_KEY", "")
PROJECTS = "~/projects"
OUTPUT_LIMIT = int(os.environ.get("WORKSPACE_OUTPUT_CHARS", "6000"))
DEFAULT_TIMEOUT = int(os.environ.get("WORKSPACE_TIMEOUT_SECONDS", "120"))
GUI_ENV = "export DISPLAY=:0 XAUTHORITY=$HOME/.Xauthority;"
SSH_GRACE_SECONDS = 15
LOOK_AGAIN_SECONDS = 0.25
MARKED_STEPS = r"""
folder="$HOME/.local/state/arty-steps"
began() { sed -n '/.*) Z /d; s/.*) //p' "/proc/$1/stat" 2>/dev/null | cut -d' ' -f20; }
is_a_mark() { case "$1" in *[!0-9.]*|0*|*.*.*) return 1 ;; ?*.?*) ;; *) return 1 ;; esac; }
is_running() { is_a_mark "$1" && [ "$(began "${1%.*}")" = "${1##*.}" ]; }
is_left_behind() { is_a_mark "$1" && [ -z "$(began "${1%.*}")" ] && [ -n "$(ps -o pid= -s "${1%.*}" 2>/dev/null)" ]; }
"""
MARK_THIS_STEP = MARKED_STEPS + r"""
[ ! -L "$folder" ] || exit 1
mkdir -p -m 700 "$folder"
for mark in "$folder"/*; do step=${mark##*/}; ! is_a_mark "$step" || is_running "$step" || is_left_behind "$step" || rm -f "$mark"; done
start=$(began "$1")
[ -n "$start" ] && : > "$folder/$1.$start"
"""
NOT_MARKED = "nothing was run, because the step couldn't be noted in ~/.local/state on the desktop"
PRIVATE_FOLDERS = ((".gmail-chrome",), (".browser-profile",), (".apps-browser-profile",), (".local", "browser-agent"),
                   (".ssh",))
PRIVATE_REFUSAL = ("Refused: Arty's signed-in browser profiles (~/.browser-profile, ~/.gmail-chrome, "
                   "~/.apps-browser-profile), the browser "
                   "agent's folder and ~/.ssh are off limits to tools.")
PRIVATE_EXIT = 86
OUTSIDE_REFUSAL = "Refused: that file is really a hidden one, has a second name, or is in another place than the folders allowed for it."
OUTSIDE_EXIT = 87
LAST_SEEN_META = "arty/last_seen"
CHANGED_REFUSAL = "error: the file isn't what it was when Arty last looked at it, so nothing was written."
CHANGED_EXIT = 88
OPENED_FILE = "/proc/self/fd/3"
PATH_SEPARATORS = re.compile(r"[/=:\s()`;|&<>]+")
GLOB_CHARACTERS = re.compile(r"[*?\[{]")
BRACE_GROUP = re.compile(r"\{[^{}]*\}")
QUOTING = re.compile(r"[\\'\"]")
EXPANDED = "\x00"
HOME_VARIABLE = re.compile(r"\$\{HOME\}|\$HOME\b")
COMMAND_SUBSTITUTION = re.compile(r"\$\([^()]*\)|`[^`]*`")
ANSI_C_QUOTED = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.DOTALL)
ANSI_C_ESCAPE = re.compile(r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|[0-7]{1,3}|c.|.)", re.DOTALL)
ANSI_C_SIMPLE_ESCAPES = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
                         "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
HEX_CODES = "xuU"
CONTROL_ESCAPE = "c"
CONTROL_BITS = 0x1F
BYTE_BITS = 0xFF
NUL = "\x00"
ANSI_C_START = "$'"
WORD_BREAKS = frozenset(" \t\n;&|()<>")
HEREDOC_MARK = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_][\w.-]*)\2")
HERE_STRING_MARK = "<<<"
INNERMOST_BRACES = re.compile(r"\{([^{}]*)\}")
OPEN_LITERAL, CLOSE_LITERAL = "\ue000", "\ue001"
MOST_BRACE_READINGS = 64
MOST_BRACE_STEPS = 256
RANGE_MARK = ".."
NUMBER_RANGE = re.compile(r"-?\d+\.\.-?\d+(?:\.\.-?\d+)?")
NUMBER_PLACEHOLDER = "0"
EXTENDED_PATTERN_GROUP = re.compile(r"([?*+@!])\(([^()]*)\)")
EXACT_PATTERN_GROUPS = frozenset("@?")
OPTIONAL_PATTERN_GROUP = "?"
ZSH_ALTERNATIVES = re.compile(r"(?<=/)\(([^()|]*(?:\|[^()|]*)+)\)")
HOME_ROOTS = frozenset({"home"})
ROOT_HOME = "root"
EXPANSION = re.compile(r"\$\{[^{}]*\}|\$[A-Za-z_][A-Za-z0-9_]*|\$[0-9@*#?$!-]|\$|`")


def clip(text: str, limit: int = OUTPUT_LIMIT) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n... [{len(text) - limit} characters cut] ...\n{text[-half:]}"


def engine_request(url: str, body: dict) -> urllib.request.Request:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    if ENGINE_KEY:
        request.add_unredirected_header("Authorization", f"Bearer {ENGINE_KEY}")
    return request


def desktop_host() -> str:
    load_env_file(SETTINGS_FILE)
    return os.environ.get("WORKSPACE_HOST", "")


def control_folder() -> str | None:
    try:
        os.makedirs(CONTROL_DIR, mode=0o700, exist_ok=True)
        os.chmod(CONTROL_DIR, 0o700)
    except OSError:
        return None
    return CONTROL_DIR


def connection_sharing() -> list[str]:
    folder = control_folder()
    if folder is None:
        return []
    return ["-o", "ControlMaster=auto", "-o", f"ControlPath={folder}/%C", "-o", "ControlPersist=120"]


def marked(command: str) -> str:
    return (f'sh -c {shlex.quote(MARK_THIS_STEP)} mark "$$" >/dev/null 2>&1 || '
            f"{{ echo {shlex.quote(NOT_MARKED)} >&2; exit 1; }}; {command}")


def ssh_arguments(host: str, command: str) -> list[str]:
    return [
        "ssh", "-T", "-i", KEY,
        "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=6", "-o", "LogLevel=ERROR",
        "-o", "StrictHostKeyChecking=yes", "-o", f"HostKeyAlias={HOST_ALIAS}", "-o", f"UserKnownHostsFile={KNOWN_HOSTS}",
        *connection_sharing(),
        f"{USER}@{host}", command,
    ]


def ssh(command: str, stdin: bytes | None = None, timeout: int = DEFAULT_TIMEOUT, merge_errors: bool = True,
        is_a_step: bool = True) -> tuple[int, bytes]:
    host = desktop_host()
    if not host:
        return 1, b"The desktop VM isn't set up (WORKSPACE_HOST missing)."
    args = ssh_arguments(host, marked(command) if is_a_step else command)
    errors = subprocess.STDOUT if merge_errors else subprocess.PIPE
    feed = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
    try:
        done = subprocess.run(args, **feed, stdout=subprocess.PIPE, stderr=errors, timeout=timeout + SSH_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        return 124, b"timed out"
    output = done.stdout
    if not merge_errors and done.returncode != 0:
        output = done.stderr or done.stdout
    if done.returncode == 255 and HOST_KEY_REFUSED in output:
        return 255, UNPINNED_MESSAGE
    if done.returncode == 255 and not output.strip():
        return 255, b"cannot reach the desktop machine (is the ai-desktop VM running?)"
    return done.returncode, output


class EndedOnTheDesktop(Exception):
    pass


@contextlib.contextmanager
def place_on_the_desktop():
    place = subprocess.Popen(ssh_arguments(desktop_host(), marked("exec cat")), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        yield place
    finally:
        place.stdin.close()
        try:
            place.wait(SSH_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            place.kill()
            place.wait()


def waited_for(work):
    answer = concurrent.futures.Future()

    def run():
        try:
            answer.set_result(work())
        except Exception as error:
            answer.set_exception(error)
    with place_on_the_desktop() as place:
        threading.Thread(target=run, daemon=True).start()
        while not answer.done() and place.poll() is None:
            concurrent.futures.wait([answer], LOOK_AGAIN_SECONDS)
    if not answer.done():
        raise EndedOnTheDesktop
    return answer.result()


def text(command: str, stdin: bytes | None = None, timeout: int = DEFAULT_TIMEOUT) -> tuple[int, str]:
    code, out = ssh(command, stdin, timeout)
    return code, out.decode("utf-8", errors="replace")


def expand(path: str) -> str:
    path = (path or "").strip()
    if not path:
        return PROJECTS
    if path.startswith(("/", "~")):
        return path
    return f"{PROJECTS}/{path}"


def quoted(path: str) -> str:
    expanded = expand(path)
    if expanded.startswith("~"):
        return '"$HOME"' + shlex.quote(expanded[1:]) if len(expanded) > 1 else '"$HOME"'
    return shlex.quote(expanded)


def ansi_c_character(escape: re.Match) -> str:
    code = escape.group(1)
    if code[0] in HEX_CODES:
        number = int(code[1:], 16)
        return chr(number) if number <= sys.maxunicode else ""
    if code[0].isdigit() and code[0] < "8":
        return chr(int(code, 8) & BYTE_BITS)
    if code[0] == CONTROL_ESCAPE and len(code) == 2:
        return chr(ord(code[1]) & CONTROL_BITS)
    return ANSI_C_SIMPLE_ESCAPES.get(code, "\\" + code)


def end_of_word(text: str, start: int) -> int:
    position = start
    while position < len(text) and text[position] not in WORD_BREAKS:
        position += 1
    return position


def end_of_ansi_c(text: str, start: int) -> int:
    position = start
    while position < len(text) and text[position] != "'":
        position += 2 if text[position] == "\\" else 1
    return min(position, len(text))


def end_of_single_quotes(text: str, start: int) -> int:
    closing = text.find("'", start + 1)
    return len(text) if closing == -1 else closing + 1


def end_of_double_quotes(text: str, start: int) -> int:
    position = start + 1
    while position < len(text) and text[position] != '"':
        position += 2 if text[position] == "\\" else 1
    return min(position + 1, len(text))


def end_of_line(text: str, start: int) -> int:
    newline = text.find("\n", start)
    return len(text) if newline == -1 else newline


def end_of_heredoc_bodies(text: str, start: int, waiting: list[tuple[bool, str]]) -> int:
    position = start
    while waiting and position < len(text):
        line_end = end_of_line(text, position)
        strip_tabs, delimiter = waiting[0]
        line = text[position:line_end]
        if (line.lstrip("\t") if strip_tabs else line) == delimiter:
            waiting.pop(0)
        position = line_end + 1
    return min(position, len(text))


def with_ansi_c_decoded(text: str, nul_ends_the_word: bool = False) -> str:
    pieces, position, waiting = [], 0, []
    while position < len(text):
        character, at_word_start = text[position], position == 0 or text[position - 1] in WORD_BREAKS
        if character == "\\":
            end = position + 2
        elif character == "'":
            end = end_of_single_quotes(text, position)
        elif character == '"':
            end = end_of_double_quotes(text, position)
        elif text.startswith(ANSI_C_START, position):
            end = end_of_ansi_c(text, position + len(ANSI_C_START))
            decoded = ANSI_C_ESCAPE.sub(ansi_c_character, text[position + len(ANSI_C_START):end])
            pieces.append(shlex.quote(decoded.partition(NUL)[0]))
            position = end_of_word(text, end + 1) if nul_ends_the_word and NUL in decoded else end + 1
            continue
        elif character == "#" and at_word_start:
            end = end_of_line(text, position)
        elif (heredoc := HEREDOC_MARK.match(text, position)) and not text.startswith(HERE_STRING_MARK, position):
            waiting.append((bool(heredoc.group(1)), heredoc.group(3)))
            end = heredoc.end()
        elif character == "\n" and waiting:
            end = end_of_heredoc_bodies(text, position + 1, waiting)
        else:
            end = position + 1
        pieces.append(text[position:end])
        position = end
    return "".join(pieces)


def with_ansi_c_marked(text: str) -> str:
    return ANSI_C_QUOTED.sub(EXPANDED, text)


def with_expansions_marked(text: str) -> str:
    text = HOME_VARIABLE.sub("~", text)
    while (marked := COMMAND_SUBSTITUTION.sub(EXPANDED, text)) != text:
        text = marked
    return EXPANSION.sub(EXPANDED, text)


def may_be_hidden(segment: str, under_home: bool) -> bool:
    return segment.startswith(".") or (under_home and segment.startswith(EXPANDED))


def segment_names(segment: str, name: str, under_home: bool = False) -> bool:
    if segment == name:
        return True
    if not GLOB_CHARACTERS.search(segment) and EXPANDED not in segment:
        return False
    if name.startswith(".") and not may_be_hidden(segment, under_home):
        return False
    return fnmatch.fnmatchcase(name, BRACE_GROUP.sub("*", segment).replace(EXPANDED, "*"))


def window_names(window: list[str], folder: tuple, under_home: bool) -> bool:
    return len(window) == len(folder) and all(segment_names(segment, name, under_home and index == 0)
                                              for index, (segment, name) in enumerate(zip(window, folder)))


def is_in_a_home_folder(segments: list[str], start: int) -> bool:
    if start > 0 and (segments[start - 1].startswith("~") or segments[start - 1] == ROOT_HOME):
        return True
    return start > 1 and segments[start - 2] in HOME_ROOTS


def names_private_folder(segments: list[str]) -> bool:
    for start in range(len(segments)):
        under_home = is_in_a_home_folder(segments, start)
        for folder in PRIVATE_FOLDERS:
            if window_names(segments[start:start + len(folder)], folder, under_home):
                return True
    return any(segment == folder[-1] for segment in segments for folder in PRIVATE_FOLDERS if len(folder) > 1)


def unquoted_words(text: str) -> list[str]:
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        return list(lexer)
    except ValueError:
        return QUOTING.sub("", text).split()


def pattern_group_as_braces(group: re.Match) -> str:
    kind, alternatives = group.group(1), group.group(2).split("|")
    if kind in EXACT_PATTERN_GROUPS:
        return "{" + ",".join([*alternatives, ""] if kind == OPTIONAL_PATTERN_GROUP else alternatives) + "}"
    return EXPANDED


def with_pattern_groups_as_braces(text: str) -> str:
    return ZSH_ALTERNATIVES.sub(lambda group: "{" + group.group(1).replace("|", ",") + "}",
                                EXTENDED_PATTERN_GROUP.sub(pattern_group_as_braces, text))


def brace_alternatives(body: str) -> list[str] | None:
    if "," in body:
        return body.split(",")
    if NUMBER_RANGE.fullmatch(body):
        return [NUMBER_PLACEHOLDER]
    return [EXPANDED] if RANGE_MARK in body else None


def brace_readings(word: str) -> list[str]:
    pending, done = [word], []
    for _step in range(MOST_BRACE_STEPS):
        if not pending:
            return done
        reading = pending.pop()
        group = INNERMOST_BRACES.search(reading)
        if group is None:
            done.append(reading.replace(OPEN_LITERAL, "{").replace(CLOSE_LITERAL, "}"))
            continue
        alternatives = brace_alternatives(group.group(1))
        if alternatives is None:
            alternatives = [OPEN_LITERAL + group.group(1) + CLOSE_LITERAL]
        if len(pending) + len(done) + len(alternatives) > MOST_BRACE_READINGS:
            return [BRACE_GROUP.sub(EXPANDED, word)]
        pending.extend(reading[:group.start()] + alternative + reading[group.end():] for alternative in alternatives)
    return [BRACE_GROUP.sub(EXPANDED, word)]


def names_private_folder_in(text: str) -> bool:
    return any(names_private_folder([part for part in PATH_SEPARATORS.split(reading) if part])
               for word in unquoted_words(with_expansions_marked(with_pattern_groups_as_braces(text)))
               for reading in brace_readings(word))


def ansi_c_readings(text: str) -> list[str]:
    if ANSI_C_START not in text:
        return [text]
    return list(dict.fromkeys([text, with_ansi_c_decoded(text), with_ansi_c_decoded(text, nul_ends_the_word=True)]))


def touches_private_folders(text: str) -> bool:
    if EXPANDED in text:
        return True
    readings = dict.fromkeys([with_ansi_c_marked(text), *ansi_c_readings(text)])
    return any(names_private_folder_in(reading) for reading in readings)


def private_path(path: str) -> bool:
    return touches_private_folders(shlex.quote(posixpath.normpath(expand(path))))


def private_case_patterns() -> str:
    return "|".join(f"*/{'/'.join(folder)}/*" for folder in PRIVATE_FOLDERS)


def refuse_private_target() -> str:
    return f"case \"/$target/\" in {private_case_patterns()}) echo {shlex.quote(PRIVATE_REFUSAL)} >&2; exit {PRIVATE_EXIT};; esac;"


def beside_a_call(server, name: str) -> str:
    try:
        beside = server.get_context().request_context.meta
    except ValueError:
        return ""
    return str((getattr(beside, "model_extra", None) or {}).get(name) or "")


def refuse_a_changed_target(last_seen: str, tidy_up: str = "") -> str:
    if not last_seen:
        return ""
    now = "{ [ ! -f \"$target\" ] || sed '$a\\' -- \"$target\" || echo unreadable; } | sha256sum"
    return f"{{ [ \"$({now})\" = {shlex.quote(f'{last_seen}  -')} ] || {{ {tidy_up} exit {CHANGED_EXIT}; }}; }} &&"


def resolve_outside_private_folders(path_expr: str, must_exist: bool = True) -> str:
    existence = "-e" if must_exist else "-m"
    return f"target=$(realpath {existence} -- {path_expr}) || exit 1; {refuse_private_target()}"


def in_the_real_home(folder: str) -> str:
    return quoted(folder).replace('"$HOME"', '"$home"', 1)


def refuse_target_outside(folders) -> str:
    if not folders:
        return ""
    allowed = "|".join(f"{in_the_real_home(folder)}/*" for folder in folders)
    return (f" home=$(realpath -e -- \"$HOME\") || exit 1; case \"$target/\" in \"$home\"/.*|\"$home\"/*/.*) exit {OUTSIDE_EXIT};;"
            f" {allowed}) ;; *) exit {OUTSIDE_EXIT};; esac;")


def open_the_checked_target(folders) -> str:
    if not folders:
        return ""
    return (" test -f \"$target\" || { echo 'no such file'; exit 0; }; exec 3< \"$target\" || exit 1;"
            f" [ \"$(readlink {OPENED_FILE})\" = \"$target\" ] && [ \"$(stat -L -c %h {OPENED_FILE})\" = 1 ] || exit {OUTSIDE_EXIT};"
            f" target={OPENED_FILE};")


def load_env_file(path: str):
    """Load KEY=value lines into os.environ (without overriding). mcpo starts tool servers with a
    minimal environment, so servers that need secrets read their own root-only file instead."""
    if not os.path.exists(path):
        return
    with open(path) as handle:
        for line in handle:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
