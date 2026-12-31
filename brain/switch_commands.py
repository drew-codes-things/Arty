import ast
import base64
import fnmatch
import logging
import os
import re
import time
from collections.abc import Iterable

NAMED = re.compile(r"ai-app-settings|arty-settings-file|(?<!test_)setup_code(?!\w)|settings_in_apps|(?<!test_)setup_settings(?!\w)|(?<![\w-])settings_file(?!\w)"
                   r"|(?<![\w-])brain\.json(?:\.for-root)?(?![\w.-])|live-settings|srv/ai/brain/?(?=$|[\s;&|)*{?b])|brain_config")
SCRIPTS = re.compile(r"ai-app-settings|arty-settings-file|setup_code|settings_in_apps|arty[-_]install")
INSTALLER, OPENS_A_WAY = re.compile(r"arty[-_]install"), re.compile(r"(?<![\w./-])(?:apps|setup|key)(?![\w/-])")
SWITCHED = re.compile(r"(?<![\w./-])apps\s+(?:(?:on|off)(?:\s+agreed)?(?:\s+--yes)?\s*$|agreed\b)")
PART_OF_A_NAME = re.compile(r"ai-app-|aiappsettings|settingsinapps|sgnittesppaia")
CHANGED_THEN_RUN = re.compile(r"\|\s*(?:tr|rev|xxd|base32|gunzip|zcat|openssl)\b[^|]{0,200}\|\s*(?:sudo\s+)?(?:ba|da|z|k)?sh\b")
FILE_NAMES = ("ai-app-settings", "arty-settings-file", "setup_code.py", "arty-install", "arty-install.cmd", "arty_install.py", "brain.json")
THE_FILE = re.compile(r"(?:^|[/:\\]|live-settings)brain\.json(?:\.for-root)?$", re.IGNORECASE)
ITS_FOLDER = re.compile(r"(?:srv/ai|srv/ai/brain|live-settings)/?(?:\.|[^/*]*\*[^/]*)?$")
STARTED_LATER = re.compile(r"cron|systemd|/\.(?:bash|zsh|profile|xprofile|ssh/)|/etc/(?:profile|init|rc)|autostart|launch(?:agents|daemons)|/hooks/")
SPELLED_SIGN = re.compile(r"\\(?:x([0-9a-f]{1,2})|u([0-9a-f]{1,4})|0?([0-7]{1,3}))", re.IGNORECASE)
JOINED_TEXTS = re.compile(r"[\\^`]\r?\n|[\"']\s*\+\s*[\"']")
QUOTING = re.compile(r"[\"'\\^`]")
GIVEN = re.compile(r"(?:^|(?<=[\s;&|(:]))\$?(\w+)\s*=\s*([^\s;&|()]*)")
USED = re.compile(r"\$(?:\{(?:env:)?(\w+)\}|(\w+))|%(\w+)%")
UNKNOWN = re.compile(r"\$\{[^{}]*\}|\$[\w@*]|%\w+%")
ENCODED, ENCODED_AS_HEX = re.compile(r"(?:[A-Za-z0-9+/]{4}){3,}(?:[A-Za-z0-9+/]{2,3})?"), re.compile(r"(?:[0-9a-fA-F]{2}){6,}")
WORD_END, STARTS_A_PATTERN = re.compile(r"[\s;&|()<>=]+"), re.compile(r"[*?\[{]")
A_LIST, WILD = re.compile(r"\{[^{}\s]*\}"), re.compile(r"\[[^\[\]]*\]|[*?]+")
FEWEST_LETTERS, LONGEST_PATTERN, LONGEST_LOOKED_AT, LONGEST_PATH = 3, 60, 2_000, 4_096
HIDDEN_CODE = re.compile(r"b\d\ddecode|fromhex|unhexlify|decompress|codecs|\bbytes\(|\bchr\(|fromcharcode|\batob\(|::-1|\bpack\(|buffer\.from|frombase64string|reverse")
RUNS_CODE = re.compile(r"\b(?:exec\w*|eval|system|popen|run|call|check_output|check_call|spawn\w*|iex|invoke-expression)\b", re.IGNORECASE)
MOST_CHARS, MOST_STEPS, MOST_SECONDS, MOST_NESTED = 100_000, 2_000, 0.2, 4
WENT_WRONG = (ArithmeticError, AttributeError, LookupError, MemoryError, OSError, RuntimeError, TypeError, ValueError)

SHELLS = frozenset({"sh", "bash", "dash", "zsh", "ksh", "ash", "fish"})
CODE_RUNNERS = re.compile(r"(?:python|pypy|perl|ruby|php|lua)[\d.]*w?|node|nodejs|deno|bun|osascript|tclsh")
GIVEN_TEXT = SHELLS | {"cmd", "powershell", "pwsh", "eval", "su", "source", ".", "busybox", "xargs", "parallel", "at", "batch", "crontab", "ssh", "ed", "ex", "make"}
WRAPPERS = frozenset({"sudo", "doas", "env", "nohup", "time", "nice", "ionice", "timeout", "stdbuf", "setsid", "command", "exec", "builtin", "watch", "busybox",
                      "!", "{", "}", "if", "then", "else", "elif", "do", "while", "until"})
CONTAINERS = frozenset({"docker", "podman", "docker-compose", "nerdctl", "kubectl"})
CONTAINER_VALUES = frozenset({"-u", "--user", "-w", "--workdir", "-e", "--env", "-f", "--file", "-p", "--project-name", "-n", "-c"})
SSH_VALUES = re.compile(r"-[a-zA-Z]*[bcDeEFiIJlLmoOpRSW]")
READS = frozenset(
    "echo printf ls dir cat tac bat nl grep egrep fgrep zgrep rg ag diff cmp head tail less more wc stat file du df tree sort uniq cut tr column comm "
    "basename dirname realpath readlink sha256sum sha1sum md5sum jq which type whereis man test [ [[ true false : cd pushd popd pwd mkdir touch chmod rm rmdir date "
    "sleep ps pgrep journalctl id uname shellcheck shfmt ruff black isort mypy flake8 pylint pytest pre-commit eslint prettier strings xxd hexdump od base64 rev seq "
    "read for in select case fi done esac exit return shift unset notify-send gh code gedit nano vim xdg-open convert readelf espeak tar zip unzip gzip awk systemctl "
    "get-content findstr select-string get-childitem write-output write-host export local declare readonly".split())
READS_UNLESS = {name: re.compile(pattern, re.DOTALL) for name, pattern in {
    "sort": r"-\w*o|--(?:o|comp)", "uniq": r".*brain\.json", "rg": r"--(?:pre|hostname)", "man": r"-\w*[PH]|--(?:pager|html)", "tree": r"-\w*o",
    "less": r"\+|-\w*[oOkK]", "xxd": r"-\w*r", "shfmt": r"-w", "gh": r"alias|extension|codespace", "vim": r"\+|-\w*[ceEsS]", "touch": r".*brain\.json$",
    "zip": r"-\w*T", "unzip": r"(?!-\w*l)", "tar": r"-?-?\w*x|-\w*[IF]|--(?!exclude|create|gzip|file|list|verbose)", "awk": r".*(?:system|(?<!\|)\|(?!\|)|print[^;}]*>|getline)|-[if]", "systemctl": r"edit|start$|enable|set-|link|import", "pytest": r"-p$|-c$|--pdbcls", "find": r"-(?:fprint|fls)"}.items()}
GIT_READS = frozenset(
    "add commit status log diff show grep blame branch tag fetch pull push merge rebase checkout switch restore reset ls-files ls-tree rev-parse rev-list describe stash "
    "remote rm mv shortlog reflog cherry-pick revert clean clone init cat-file notes worktree range-diff format-patch archive apply".split())
GIT_RUNS_SOMETHING = re.compile(r"--(?:exec|open-files|output|ext-diff|upload-pack|receive-pack|template|config|directory)|-x$|-O|ext::")
SED_SHOWS = re.compile(r"[\d,$;pdq{}=!\s]*|/[^/]*/[pd]|(?:s(\W)(?:(?!\1).)*\1(?:(?!\1).)*\1[gpI\d]*;?)+")
COPIES = frozenset({"cp", "mv", "install", "ln", "rsync", "scp", "dd", "copy", "move", "copy-item"})
COPY_TARGET, COPY_RUNS = re.compile(r"-t(?=$|/)|--target-directory|-(?i:destination)$"), re.compile(r"-\w*e$|--rsh|--rsync-path|-o$|-S$")
EDITORS = frozenset({"nano", "vim", "gedit", "code"})
CHECKS = frozenset({"pytest", "unittest", "json.tool", "py_compile", "compileall", "ruff", "mypy", "flake8", "pylint", "black", "isort", "venv", "pip", "http.server"})
READING_MODULES = frozenset({"json", "sys", "pathlib", "os", "re", "ast", "hashlib", "collections"})
READING_CALLS = frozenset(
    "print open load loads read read_text read_bytes readlines splitlines split strip join get keys items values len sorted list dict set str int sum min max enumerate "
    "Path dumps exists type repr any all startswith endswith format isinstance count parse findall sha256 hexdigest".split())
log = logging.getLogger(__name__)


class Step:
    def __init__(self, before: str = "", words: Iterable[str] = (), fed: Iterable[str] = ()):
        self.before, self.words, self.targets, self.fed = before, list(words), [], list(fed)


class Budget:
    def __init__(self):
        self.ends, self.steps, self.put_in = time.thread_time() + MOST_SECONDS, 0, 0

    def look(self, steps: int = 0, put_in: int = 0) -> None:
        self.steps, self.put_in = self.steps + steps, self.put_in + put_in
        if time.thread_time() > self.ends or self.steps > MOST_STEPS or self.put_in > MOST_CHARS:
            raise TimeoutError


class Reader:
    PLAIN, GAP = re.compile(r"[^\s\"'\\$`;&|()<>#]+|\$\{|[$#]"), re.compile(r"[^\S\n]+|#[^\n]*|")
    IN_SINGLE_QUOTES, IN_BACKTICKS, SPELLED = re.compile(r"'[^']*'"), re.compile(r"`[^`]*`"), re.compile(r"\$'(?:\\.|[^'\\])*'", re.DOTALL)
    IN_DOUBLE_QUOTES = re.compile(r"[^\"\\$`]+|\\.|\$(?!\()", re.DOTALL)
    OPERATOR = re.compile(r"&>>|<<<|<<-|&&|\|\||;;|\|&|&>|>>|>\||>&|<&|<<|<>|[;|&()\n]|[<>](?!\()")

    def __init__(self, text: str, budget: Budget):
        self.text, self.budget, self.at, self.steps, self.heredocs = text, budget, 0, [], []

    def read(self, depth: int = 0, is_inner: bool = False) -> list[Step]:
        if depth > MOST_NESTED:
            raise SyntaxError
        step, word, redirect, open_brackets = Step(), None, "", 0
        while True:
            self.budget.look()
            one, found = self.text[self.at:self.at + 1], self.OPERATOR.match(self.text, self.at)
            operator = found[0] if found else ""
            if one and not one.isspace() and not operator and (one != "#" or word is not None):
                word = (word or "") + self.piece(depth)
                continue
            is_redirect = operator[:1] in ("<", ">") or operator[:2] == "&>"
            if word is not None and not (is_redirect and word.isdigit()):
                self.place(step, word, redirect)
            word, redirect = None, operator if is_redirect else "" if word is not None else redirect
            self.at = found.end() if found else self.GAP.match(self.text, self.at).end()
            if is_redirect or (one and not operator):
                continue
            self.steps += [step] if step.words or step.targets or step.fed else []
            self.budget.look(steps=1)
            step = Step("|" if operator in ("|", "|&") else "")
            if operator == "\n":
                self.read_heredocs()
            open_brackets += (one == "(") - (one == ")")
            if not one and (is_inner or self.heredocs):
                raise SyntaxError
            if not one or (is_inner and open_brackets < 0):
                return self.steps

    def matched(self, pattern: re.Pattern) -> str:
        found = pattern.match(self.text, self.at)
        if not found:
            raise SyntaxError
        self.at = found.end()
        return found[0]

    def piece(self, depth: int) -> str:
        one, following = self.text[self.at], self.text[self.at + 1:self.at + 2]
        if following == "(" and one in "$<>":
            self.at += 2
            self.read(depth + 1, is_inner=True)
            return "$()"
        if one == "`":
            self.steps += Reader(self.matched(self.IN_BACKTICKS)[1:-1], self.budget).read(depth + 1)
            return "$()"
        if one == "'":
            return self.matched(self.IN_SINGLE_QUOTES)[1:-1]
        if one == "$" and following == "'":
            return SPELLED_SIGN.sub(sign, self.matched(self.SPELLED)[2:-1])
        self.at += one == '"' or 2 * (one == "\\")
        if one != '"':
            return following.strip("\n") if one == "\\" else self.matched(self.PLAIN)
        pieces = []
        while not self.text.startswith('"', self.at):
            self.budget.look()
            is_inner = self.text.startswith(("$(", "`"), self.at)
            text = self.piece(depth) if is_inner else self.matched(self.IN_DOUBLE_QUOTES)
            pieces.append(text[1:].strip("\n") if text[:1] == "\\" and text[1:] in ("$", "`", '"', "\\", "\n") else text)
        self.at += 1
        return "".join(pieces)

    def place(self, step: Step, word: str, redirect: str) -> None:
        if redirect in ("<<", "<<-"):
            self.heredocs.append((step, word))
        elif redirect[:1] == "<" and redirect != "<>":
            step.fed.append(word if redirect == "<<<" else f"<{word}")
        else:
            (step.targets if redirect else step.words).append(word)

    def read_heredocs(self) -> None:
        for step, mark in self.heredocs:
            self.budget.look(steps=1)
            lines = self.text[self.at:].split("\n")
            end = next((at for at, line in enumerate(lines) if line.lstrip("\t").rstrip(" \t") == mark), None)
            if end is None:
                raise SyntaxError
            step.fed.append("\n".join(lines[:end]))
            self.at += len("\n".join(lines[:end + 1])) + 1
        self.heredocs = []


def sign(found: re.Match) -> str:
    by_hex, by_code, by_octal = found.groups()
    return chr(int(by_octal, 8) if by_octal else int(by_hex or by_code, 16))


def decoded(text: str) -> str:
    found = [base64.b64decode(f"{part}==") for part in ENCODED.findall(text)] + list(map(bytes.fromhex, ENCODED_AS_HEX.findall(text)))
    return "\n".join(raw.replace(b"\0", b"").decode("utf-8", "ignore") for raw in found)


def filled_in(text: str, values: dict[str, str], budget: Budget) -> str:
    for _ in range(2):
        budget.look(put_in=sum(len(values.get("".join(names), "")) for names in USED.findall(text)))
        text = USED.sub(lambda found: values.get(found[1] or found[2] or found[3], found[0]), text)
    return text


def could_be_one_of_the_files(word: str) -> bool:
    pattern = re.split(r"[/:]", A_LIST.sub("*", word))[-1]
    is_worth_it = len(pattern) <= LONGEST_PATTERN and WILD.search(pattern) and sum(map(str.isalpha, WILD.sub("", pattern))) >= FEWEST_LETTERS
    return bool(is_worth_it) and any(fnmatch.fnmatchcase(name, pattern) for name in FILE_NAMES)


def only_reads(code: str) -> bool:
    try:
        return len(code) < MOST_CHARS // 10 and all(map(is_reading, ast.walk(ast.parse(code.strip()))))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False


def is_reading(part: ast.AST) -> bool:
    if isinstance(part, (ast.Import, ast.ImportFrom)):
        names = [name.name for name in part.names] if isinstance(part, ast.Import) else [part.module]
        return READING_MODULES.issuperset(names) and not any(name.asname for name in part.names)
    if isinstance(part, ast.Name):
        return isinstance(part.ctx, ast.Load) or part.id not in READING_CALLS
    if not isinstance(part, ast.Call):
        return not isinstance(part, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef, ast.Lambda))
    name = getattr(part.func, "id", getattr(part.func, "attr", ""))
    modes = [*part.args[isinstance(part.func, ast.Name):], *(given.value for given in part.keywords if given.arg != "encoding")]
    return name in READING_CALLS and (name != "open" or all(isinstance(mode, ast.Constant) and mode.value in ("r", "rb") for mode in modes))


def last_name(path: str) -> str:
    return re.split(r"[/:\\]", path.rstrip("/"))[-1].lower()


def is_its_folder(path: str) -> bool:
    return len(path) <= LONGEST_LOOKED_AT and bool(ITS_FOLDER.search(path))


def real_place(folder: str, path: str) -> str | None:
    try:
        place = os.path.join(folder, os.path.expanduser(path))
        return os.path.realpath(place) if os.path.isabs(place) and len(place) <= LONGEST_PATH else None
    except (OSError, ValueError):
        return None


class Judge:
    def __init__(self, text: str, folder: str, budget: Budget, may_open: bool = True):
        self.text, self.folder, self.budget, self.may_open = text, folder, budget, may_open
        self.is_about = self.is_about_it(text)
        self.values, self.written, self.links, self.is_in_its_folder = {}, set(), set(), False

    def asks(self, text: str, depth: int = 0) -> bool:
        try:
            return any(self.step(step, depth) for step in Reader(text, self.budget).read())
        except SyntaxError:
            return self.is_about

    def is_about_it(self, text: str) -> bool:
        bare = QUOTING.sub("", text)
        values = {name: value for name, value in GIVEN.findall(bare) if len(value) <= LONGEST_PATTERN}
        ways = (lambda: text, lambda: filled_in(bare, values, self.budget), lambda: SPELLED_SIGN.sub(sign, text), lambda: decoded(text))
        return bool(CHANGED_THEN_RUN.search(text)) or any(map(PART_OF_A_NAME.search, (bare.lower(), re.sub(r"[^a-z]", "", text.lower())))) or any(self.names_it(way()) for way in ways)

    def names_it(self, text: str) -> bool:
        bare = QUOTING.sub("", JOINED_TEXTS.sub("", text)).lower()
        for one in {bare, UNKNOWN.sub("", bare)}:
            self.budget.look()
            installer = INSTALLER.search(one)
            if NAMED.search(one) or SWITCHED.search(one) or (installer and OPENS_A_WAY.search(one, installer.end())):
                return True
            for word in WORD_END.split(one) if STARTS_A_PATTERN.search(one) else ():
                self.budget.look()
                if not word.startswith("**") and could_be_one_of_the_files(word):
                    return True
        return False

    def step(self, step: Step, depth: int) -> bool:
        if depth > MOST_NESTED:
            return self.is_about
        words = [filled_in(word, self.values, self.budget) if "$" in word else word for word in step.words]
        targets, first, is_asked = [filled_in(target, self.values, self.budget) for target in step.targets], 0, False
        while first < len(words) and (last_name(words[first]) in WRAPPERS or "=" in words[first] or (first and re.match(r"-|\d+\w?$", words[first]))):
            self.budget.look()
            is_asked |= self.asks_for_what_is_set(words[first], has_a_program=first + 1 < len(words))
            first += 2 if first and words[first] in ("-u", "-g", "-k", "-a") else 1
        words = words[first:]
        name = re.sub(r"\.(?:exe|cmd|bat)$|^[gm](?=awk$)", "", last_name(words[0])) if words else ""
        targets += words[1:] if name == "tee" else []
        edited = words[1:] if name in EDITORS else []
        is_fed_alone = not words and first > 0 and self.is_about and bool(step.fed or step.before)
        is_asked |= is_fed_alone or any(map(self.writes_it, [*targets, *edited])) or (bool(words) and self.runs_it(name, words, step, depth))
        self.written.update(last_name(target) for target in targets if not target.endswith((".md", ".txt", "/dev/null")))
        return is_asked

    def asks_for_what_is_set(self, word: str, has_a_program: bool) -> bool:
        name, sets, value = word.partition("=")
        if name.startswith("-") or not sets:
            return name.startswith("-") and self.names_it(word)
        self.values[name.rstrip("+")] = self.values.get(name[:-1], "") + value if name.endswith("+") else value
        if name in ("ENV", "BASH_ENV"):
            return self.holds_it(value) or (self.is_about and ("$" in value or last_name(value) in self.written))
        return has_a_program and name.isupper() and bool(SCRIPTS.search(value.lower()))

    def is_its_place(self, path: str) -> bool:
        self.budget.look()
        if len(path) > LONGEST_LOOKED_AT:
            return self.is_about
        return bool(THE_FILE.search(path) or is_its_folder(path) or self.links.intersection(path.lower().split("/"))) or could_be_one_of_the_files(path) or bool(
            THE_FILE.search(real_place(self.folder, path) or ""))

    def writes_it(self, target: str) -> bool:
        if self.is_its_place(target) or (self.is_in_its_folder and not target.startswith("/")):
            return True
        return self.is_about and (bool(STARTED_LATER.search(target.lower())) or ("$" in target and "brain" in self.text.lower()))

    def runs_it(self, name: str, words: list[str], step: Step, depth: int) -> bool:
        if name == "for":
            self.values[words[1] if len(words) > 1 else ""] = " ".join(words[3:4]) if len(words) == 4 else "$"
        if name in ("export", "declare", "local", "readonly"):
            return any([self.asks_for_what_is_set(word, has_a_program=True) for word in words[1:]])
        if name == "cd":
            self.is_in_its_folder = is_its_folder(words[-1])
            self.folder = real_place(self.folder, words[-1]) or ""
            return False
        if name in CONTAINERS or name == "ssh":
            return self.runs_it_elsewhere(name, words, step, depth)
        if name in SHELLS and len(words) > 2 and re.fullmatch(r"-[a-z]*c", words[1]) and "$()" not in words[2]:
            return self.asks(words[2], depth + 1) or (len(words) > 3 and self.names_it(" ".join(words[3:])))
        if name in COPIES:
            return self.copies_it(name, words)
        if self.only_shows(name, words, step):
            return False
        text = " ".join(words)
        can_not_be_told = self.is_about and (name in ("sed", "awk") or (bool(INSTALLER.search(name)) and "$" in text))
        if can_not_be_told or self.names_it(text) or (name != "tee" and any(map(self.names_it, step.fed))) or (self.is_in_its_folder and name not in GIVEN_TEXT):
            return True
        return self.is_given_it(name, words, step) or self.opens_it(name, words, step)

    def runs_it_elsewhere(self, name: str, words: list[str], step: Step, depth: int) -> bool:
        def after_options(at: int) -> int:
            while at < len(words) and (words[at][:1] == "-" or words[at] in ("compose", "container")):
                at += 2 if words[at] in CONTAINER_VALUES or (name == "ssh" and SSH_VALUES.fullmatch(words[at])) else 1
            return at

        at = after_options(1)
        if name == "ssh":
            told = words[at + 1:]
            return self.names_it(" ".join(words[:at])) or self.asks(" ".join(told), depth + 1) or (self.is_about and bool(step.fed or step.before))
        if words[at:at + 1] == ["exec"] and (inside := words[after_options(at + 1) + 1:]):
            return self.step(Step(step.before, inside[inside[0] == "--":], step.fed), depth + 1)
        return self.is_its_place(words[-1]) if words[at:at + 1] == ["cp"] else self.names_it(" ".join(words))

    def copies_it(self, name: str, words: list[str]) -> bool:
        if name == "dd":
            words = ["dd", *(word[3:] for word in sorted(words[1:]) if word[:3] in ("if=", "of="))]
        runs_it = name in ("rsync", "scp") and any(map(COPY_RUNS.match, words[1:])) and self.names_it(" ".join(words))
        told = [at for at, word in enumerate(words) if COPY_TARGET.match(word)]
        places = [word for word in words[1:] if word[:1] != "-"]
        target = places[-1] if places else ""
        if told:
            target = re.sub(r"^(?:-t|--target-directory=)", "", words[told[0]]) or " ".join(words[told[0] + 1:told[0] + 2])
        if runs_it or self.is_its_place(target) or self.is_in_its_folder or (self.is_about and "$" in target):
            return True
        self.written.update(map(last_name, [*places, target]) if self.is_about else ())
        self.links.update({last_name(target)} if name == "ln" and any(map(self.is_its_place, places[:-1])) else ())
        return False

    def only_shows(self, name: str, words: list[str], step: Step) -> bool:
        rest = words[1:]
        if name == "git":
            while rest[:1] == ["-C"] and not is_its_folder(rest[1] if len(rest) > 1 else "") or (rest[:1] == ["-c"] and rest[1:2] and rest[1].startswith("color.")):
                rest = rest[2:]
            return bool(rest) and rest[0] in GIT_READS and (rest[0] == "commit" or not any(map(GIT_RUNS_SOMETHING.match, rest)))
        if name == "sed":
            scripts = [word for word in rest if word[:1] != "-"]
            is_changing = any(re.match(r"-[nErsz]*i|--in-place", word) for word in rest)
            is_plain = not any(word == "-f" or word.startswith("--file") for word in rest) and bool(scripts) and len(scripts[0]) <= LONGEST_LOOKED_AT and bool(SED_SHOWS.fullmatch(scripts[0]))
            is_unknown = scripts[1:] in ([], ["{}"], ["{}", "+"]) and "srv/ai" in self.text
            return is_plain and not (is_changing and (self.is_in_its_folder or is_unknown or any("$" in word or self.is_its_place(word) for word in scripts[1:])))
        if name in ("find", "xargs"):
            starts = [at for at, word in enumerate(rest) if (word in ("-exec", "-execdir", "-ok", "-okdir") if name == "find" else word[:1] != "-")]
            inner = rest[starts[0] + (name == "find"):] if starts else []
            is_plain = name == "xargs" or not any(map(READS_UNLESS["find"].match, rest))
            return is_plain and (not inner or (inner[0] not in ("find", "xargs") and "$" not in inner[0] and self.only_shows(last_name(inner[0]), inner, step)))
        if name.startswith(("python", "pypy")):
            return self.only_checks(rest, step)
        refused = READS_UNLESS.get(name)
        looked_at = rest[:1] if name in ("gh", "unzip") else [word for at, word in enumerate(rest) if name != "tar" or not at or word[:1] == "-"]
        return (name in READS or (name in SHELLS and rest[:1] == ["-n"])) and not (
            refused and any(len(word) > LONGEST_LOOKED_AT or refused.match(word) for word in looked_at))

    def only_checks(self, rest: list[str], step: Step) -> bool:
        if rest[:1] == ["-m"]:
            return rest[1:2] != [] and rest[1] in CHECKS
        if rest[:1] == ["-c"]:
            return len(rest) > 1 and "$()" not in rest[1] and only_reads(rest[1])
        if rest[:1] == ["-"]:
            return bool(step.fed) and all(map(only_reads, step.fed))
        return bool(rest) and bool(re.search(r"(?:^|/)tests/test_\w+\.py$", rest[0])) and last_name(rest[0]) not in self.written

    def is_given_it(self, name: str, words: list[str], step: Step) -> bool:
        rest = words[1:]
        is_code = bool(CODE_RUNNERS.fullmatch(name))
        is_hidden_code = is_code and bool(HIDDEN_CODE.search(self.text.lower()) and RUNS_CODE.search(self.text))
        if is_hidden_code or (name == "eval" and any("eval" in value for value in self.values.values())):
            return True
        is_fed = bool(step.before or step.fed or not rest or rest[0][:1] == "-") or any("$" in word for word in rest)
        is_made = bool(self.written.intersection(map(last_name, words)) or (self.written and name in ("make", "npm", "systemctl", "crontab", "at")))
        return self.is_about and ("$" in words[0] or is_made or (is_fed and (is_code or name in GIVEN_TEXT)))

    def opens_it(self, name: str, words: list[str], step: Step) -> bool:
        is_runner = name in GIVEN_TEXT or bool(CODE_RUNNERS.fullmatch(name))
        paths = [word for word in words[1:] if word[:1] != "-"][:1] if is_runner else words[:1]
        fed = [one[1:] for one in step.fed if one[:1] == "<"] if is_runner else []
        shown = re.findall(r"\bcat\s+([^\s|;&]+)\s*\|", self.text[:MOST_CHARS // 10]) if is_runner and step.before else []
        return any(map(self.holds_it, [*paths, *fed, *shown]))

    def holds_it(self, path: str) -> bool:
        place = real_place(self.folder, path) if self.may_open else None
        try:
            with open(place if place and os.path.isfile(place) else os.devnull, "rb") as file:
                raw = file.read(MOST_CHARS + 1)
        except OSError:
            return False
        if b"\0" in raw or len(raw) > MOST_CHARS:
            return b"\0" not in raw
        text = raw.decode("utf-8", "replace")
        inner = Judge(text, self.folder, self.budget, may_open=False)
        is_code = path.endswith((".py", ".js", ".rb", ".pl")) or bool(re.match(r"#!.*(?:python|node|perl|ruby)", text))
        return inner.is_about and not only_reads(text) if is_code else inner.asks(text)


def names_the_switch(command: str, folder: str | None = None) -> bool:
    try:
        return len(command) > MOST_CHARS or Judge(command, folder or "", Budget()).asks(command)
    except WENT_WRONG as error:
        log.warning("a command couldn't be judged, so it asks (%s)", type(error).__name__)
        return True
