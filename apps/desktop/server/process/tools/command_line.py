import itertools
import os
import re
import shlex
from dataclasses import dataclass, field
from functools import cached_property

QUOTED = "\ue0ff"
SUBSTITUTED = "\ue0fe"
FILE_NUMBER = "\ue0fd"
_LITERAL = {"$": "\ue0f0", "`": "\ue0f1", "*": "\ue0f2", "?": "\ue0f3", "[": "\ue0f4", "{": "\ue0f5", "~": "\ue0f6"}
_PLAIN = {mark: character for character, mark in _LITERAL.items()}
_MARKS = {QUOTED, FILE_NUMBER}
_ANSI_C_QUOTE = "$'"
_OPERATOR_CHARACTERS = frozenset("();<>|&")
_OPERATORS = sorted(["&&", "||", ";;&", ";;", ";&", "|&", "&>>", "&>", ">>", ">|", ">&", "<&", "<<<", "<<", "<>",
                     ";", "|", "&", "(", ")", "<", ">"], key=len, reverse=True)
_REDIRECTS = frozenset({"&>>", "&>", ">>", ">|", ">&", "<&", "<<<", "<<", "<>", "<", ">"})
_WRITING_REDIRECTS = frozenset({"&>>", "&>", ">>", ">|", ">&", "<>", ">"})
_CERTAIN_BEFORE = frozenset({None, ";", "("})
_CERTAIN_AFTER = frozenset({None, ";", "&&", ")"})
_LEADING_RESERVED = frozenset({"!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while", "until"})
BLOCK_WORDS = _LEADING_RESERVED | {"for"}
_OPENS_A_BLOCK = frozenset({"{", "if", "while", "until", "for"})
_CLOSES_A_BLOCK = frozenset({"}", "fi", "done"})
_STACK_POSITION = re.compile(r"^(?:-|[+-]\d+)$")
_RUNS_TEXT_ANYWHERE = frozenset({"eval", "source"})
_EVALUATES_NAMES = "evaluates names and arithmetic that can run commands"
_NOT_UNDERSTOOD_NAMES = {
    "eval": "eval runs text as a command", "source": "source runs a file", ".": ". runs a file",
    "alias": "an alias changes what a name runs", "function": "a function changes what a name runs",
    "trap": "trap runs text as a command later", "fc": "fc runs earlier commands", "enable": "enable loads new builtins",
    "coproc": "coproc runs a command in the background", "case": "case is not followed here",
    "select": "select is not followed here", "let": f"let {_EVALUATES_NAMES}",
    "declare": f"declare {_EVALUATES_NAMES}", "typeset": f"typeset {_EVALUATES_NAMES}",
    "local": f"local {_EVALUATES_NAMES}", "readonly": f"readonly {_EVALUATES_NAMES}",
    "read": "read sets names from input", "mapfile": "mapfile sets names from input",
    "readarray": "readarray sets names from input", "shopt": "shopt changes how the shell reads the line",
    "complete": "complete can run a command later", "compgen": "compgen can run a command",
}
_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\+?=")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_EXPORT_LISTING_OPTIONS = frozenset({"-p"})
_LOOP_LOCAL_NAME = re.compile(r"^[a-z][a-z0-9]{0,7}$")
_EXECUTION_VARIABLES = re.compile(
    r"^(?:PATH|HOME|ENV|BASH_ENV|IFS|PROMPT_COMMAND|SHELLOPTS|BASHOPTS|PS4|CDPATH|GLOBIGNORE|PAGER|MANPAGER|EDITOR"
    r"|VISUAL|BROWSER|SSH_ASKPASS|SUDO_ASKPASS|LD_\w*|GIT_\w*|PYTHON\w*|PERL\w*|RUBY\w*|NODE_\w*|BASH_FUNC_\w*"
    r"|OLDPWD|DIRSTACK|PWD)$")
_HARMLESS_PREFIX_VARIABLES = re.compile(r"^(?:LANG|LC_[A-Z]+|TZ|TERM|DISPLAY|NO_COLOR|COLUMNS)$")
_SAFE_SET_OPTIONS = re.compile(r"^[-+][euxv]+$")
_VARIABLE_OPTIONS = {"test": {"-v", "-R"}, "[": {"-v", "-R"}, "[[": {"-v", "-R"}, "hash": {"-p"}, "export": {"-f"}}
_PRINTF_NAME_OPTION = "-v"
_LISTS_EVERY_NAME = "lists every name, keys and tokens included"
_LITERAL_SUBSTITUTION = re.compile(r"\$\(|`|\(\(|\$\[|\$\{[#!]?[A-Za-z_][A-Za-z0-9_]*\[|\$\{[^}]*@")
FOLDER_LIMIT = 16
_DEFAULT_ASSIGNMENT = re.compile(r"\$\{[#!]?[A-Za-z_][A-Za-z0-9_]*:?=")
_BRACE_GROUP = re.compile(r"(?<!\$)\{([^{}]*)\}")
_HOME_VARIABLE = re.compile(r"\$\{HOME\}|\$HOME(?![A-Za-z0-9_])")
_EXPANDED_NAME = re.compile(r"\$(?:\{([!#]?)([A-Za-z_][A-Za-z0-9_]*)?|([A-Za-z_][A-Za-z0-9_]*))")
_INDIRECT_EXPANSION = "!"
_HARMLESS_VARIABLES = re.compile(
    r"^(?:HOME|USER|LOGNAME|PWD|OLDPWD|LANG|LC_[A-Z]+|SHELL|PATH|TERM|XDG_[A-Z_]+|DISPLAY|WAYLAND_DISPLAY|HOSTNAME"
    r"|UID|EUID|RANDOM|SECONDS|_)$")
_SYSTEM_FOLDERS = frozenset({"/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin", "/usr/local/sbin", "/usr/games",
                             "/snap/bin"})
_WINDOWS_PYTHON_LAUNCHER = "py"
_PYTHON = re.compile(r"^(?:python\d*(?:\.\d+)?|pypy\d*)$")
SHELLS = frozenset({"bash", "sh", "dash", "zsh", "ksh", "mksh", "ash", "fish", "csh", "tcsh", "yash", "rbash"})
_OTHER_INTERPRETERS = frozenset({
    "perl", "ruby", "node", "nodejs", "deno", "bun", "php", "lua", "luajit", "Rscript", "R", "tclsh", "wish", "pwsh",
    "powershell", "osascript", "java", "jshell", "groovy", "scala", "kotlin", "julia", "guile", "racket", "sbcl",
    "clisp", "expect", "swift"})
_VERSION_ONLY = frozenset({"--version", "-version", "-V", "-v", "--help", "-h", "-help"})
_SAFE_PYTHON_MODULES = frozenset({"pytest", "unittest", "pip", "json.tool", "platform", "sysconfig", "site",
                                  "py_compile", "compileall", "mypy", "flake8", "pylint", "pyflakes", "venv",
                                  "http.server"})
_PYTHON_VALUE_OPTIONS = frozenset({"--check-hash-based-pycs"})
PRINTS_OR_TESTS = frozenset({"echo", "printf", "test", "[", "[[", "true", "false", ":"})
_NEVER_OPENS_ITS_ARGUMENTS = PRINTS_OR_TESTS | frozenset({"basename", "dirname"})
NEVER_RUNS_ITS_ARGUMENTS = PRINTS_OR_TESTS | frozenset({
    "which", "type", "whereis", "whatis", "apropos", "info", "help", "hash", "compgen", "apt", "apt-cache", "apt-file",
    "dpkg", "dpkg-query", "rpm", "pacman", "dnf", "yum", "zypper", "flatpak", "snap", "brew", "pip", "pip3", "pipx",
    "grep", "egrep", "fgrep", "zgrep", "ls", "cat", "head", "tail", "wc", "file", "stat", "du", "tree", "locate",
    "plocate", "cd", "pushd", "mkdir", "touch", "basename", "dirname", "realpath", "readlink", "git", "make", "npm",
    "pnpm", "yarn", "cargo", "go", "systemctl", "journalctl", "pgrep", "pkill", "kill", "killall", "ps", "man", "rg",
    "ag", "ack", "fd", "fdfind", "find", "sort", "uniq", "cut", "tr", "diff", "jq", "less", "more", "nl"})
_RUNS_COMMAND_STRING = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
_FOLDER_CHANGES = frozenset({"cd", "pushd"})
_CD_OPTIONS = frozenset({"-L", "-P", "-e", "-@", "-n"})
_WINDOWS_FOLDER_CHANGES = frozenset({"cd", "chdir", "sl", "set-location", "pushd", "push-location"})
_WINDOWS_CD_OPTIONS = frozenset({"/d", "-path", "-literalpath", "-passthru"})
_WINDOWS_HOME = re.compile(r"\$env:userprofile\b|\$\{env:userprofile\}|%userprofile%|\$home\b|\$\{home\}", re.IGNORECASE)
_WINDOWS_LINE_ENDS = re.compile(r"[`^]\r?\n")
_WINDOWS_ESCAPES = re.compile(r"`|(?<!\[)\^")
_WINDOWS_DASHES = re.compile("[\u2013-\u2015]")
_WINDOWS_RUNS_TEXT = {"cmd": re.compile(r"^/[ckr]$", re.IGNORECASE), "powershell": re.compile(r"^-c\w*$", re.IGNORECASE),
                      "pwsh": re.compile(r"^-c\w*$", re.IGNORECASE)}
_FOLDER_OPTION = re.compile(
    r"^(?:-[A-Za-z]*C|--(?:chd(?:i(?:r)?)?|dir(?:e(?:c(?:t(?:o(?:r(?:y)?)?)?)?)?)?|cwd|git-dir|work-tree|prefix|working-directory))"
    r"(?:=?(.+))?$|^(?:GIT_DIR|GIT_WORK_TREE)=(.+)$", re.DOTALL)
_WRAPPER_FOLDER_OPTIONS = {"env": ("-C", "--chdir"), "sudo": ("-D", "--chdir")}
_GIT_FOLDER = ".git"
NESTING_LIMIT = 8


@dataclass(frozen=True)
class Word:
    raw: str

    @cached_property
    def text(self):
        plain = "".join(_PLAIN.get(character, character) for character in self.raw if character not in _MARKS)
        return plain.replace(SUBSTITUTED, "*")

    @cached_property
    def quoted(self):
        return QUOTED in self.raw

    @cached_property
    def substituted(self):
        return SUBSTITUTED in self.raw

    @cached_property
    def expands(self):
        return "$" in self.raw or self.substituted

    @cached_property
    def globbed(self):
        return any(mark in self.raw for mark in "*?[")

    @cached_property
    def braced(self):
        return any("," in inside or ".." in inside for inside in _BRACE_GROUP.findall(self.raw))

    @cached_property
    def names_another_home(self):
        unmarked = self.raw.replace(QUOTED, "")
        return unmarked.startswith("~") and len(unmarked) > 1 and unmarked[1] != "/"

    @cached_property
    def is_file_number(self):
        return self.raw.startswith(FILE_NUMBER)

    @cached_property
    def expands_beyond_home(self):
        return self.substituted or "$" in _HOME_VARIABLE.sub("", self.raw)

    @cached_property
    def unclear(self):
        return self.expands_beyond_home or self.braced or self.names_another_home


def plain_word(text):
    return Word("".join(_LITERAL.get(character, character) for character in text))


def basename(word):
    return word.text.rsplit("/", 1)[-1]


@dataclass
class Command:
    words: list
    run: list
    folders: tuple
    redirects: list = field(default_factory=list)
    assignments: list = field(default_factory=list)
    is_data: bool = False
    writes: list = field(default_factory=list)
    typed: str = ""

    @cached_property
    def name(self):
        return basename(self.run[0]) if self.run else ""

    def text(self):
        return " ".join(word.text for word in self.words)

    def run_text(self):
        return " ".join(word.text for word in self.run)


@dataclass
class Reading:
    commands: list = field(default_factory=list)
    unclear: list = field(default_factory=list)
    every_folder: list = field(default_factory=list)
    folders_lost: bool = False
    own_names: set = field(default_factory=set)


def expanded(text, home):
    text = _HOME_VARIABLE.sub(lambda _match: home, text)
    if text == "~" or text.startswith("~/"):
        return home + text[1:]
    return text


def _substitution_end(text, start):
    depth, index, quote = 1, start, None
    while index < len(text):
        character = text[index]
        if quote:
            if character == quote:
                quote = None
            elif character == "\\" and quote == '"':
                index += 1
        elif character == "\\":
            index += 1
        elif character in "'\"":
            quote = character
        elif character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _backtick_end(text, start):
    index = start
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "`":
            return index
        index += 1
    return None


class _Marker:
    def __init__(self, text):
        self.text = text
        self.out = []
        self.nested = []
        self.unclear = []
        self.index = 0

    def mark(self):
        quote, at_word_start = None, True
        while self.index < len(self.text):
            if quote == "'":
                quote = self._in_single_quotes()
            elif quote == _ANSI_C_QUOTE:
                quote = self._in_ansi_c_quotes()
            elif quote == '"':
                quote = self._in_double_quotes()
            else:
                quote, at_word_start = self._unquoted(at_word_start)
        if quote:
            self.unclear.append("a quote is never closed")
        return "".join(self.out)

    def _peek(self, offset=1):
        position = self.index + offset
        return self.text[position] if position < len(self.text) else ""

    def _in_single_quotes(self):
        character = self.text[self.index]
        self.index += 1
        if character == "'":
            self.out.append(character)
            return None
        self.out.append(_LITERAL.get(character, character))
        return "'"

    def _in_ansi_c_quotes(self):
        character = self.text[self.index]
        if character == "'":
            self.index += 1
            return None
        if character == "\\":
            character = self._peek()
            self.index += 1
        self.index += 1
        self.out.append("\\" + _LITERAL.get(character, character) if character else "")
        return _ANSI_C_QUOTE

    def _in_double_quotes(self):
        character, following = self.text[self.index], self._peek()
        if character == '"':
            self.out.append(character)
            self.index += 1
            return None
        if character == "\\":
            self._double_quoted_escape(following)
            return '"'
        if self._substitution(character, following, in_double_quotes=True):
            return '"'
        self.out.append(_LITERAL.get(character, character) if character != "$" else character)
        self.index += 1
        return '"'

    def _double_quoted_escape(self, following):
        self.index += 2
        if following in ("\n", ""):
            self.out.append("\\" if not following else "")
            return
        if following in "$`":
            self.out.append(_LITERAL[following])
        elif following in '"\\':
            self.out.append("\\" + following)
        else:
            self.out.append("\\" + _LITERAL.get(following, following))

    def _unquoted(self, at_word_start):
        character, following = self.text[self.index], self._peek()
        if character == "$" and following == "'":
            self.unclear.append("$'...' quoting decodes escapes that aren't followed here")
            self.out.append(QUOTED)
            self.index += 2
            return _ANSI_C_QUOTE, False
        if character in "'\"":
            self.out.append(QUOTED + character)
            self.index += 1
            return character, False
        if character == "\\":
            self._unquoted_escape(following)
            return None, False
        if character == "#" and at_word_start:
            self._skip_comment()
            return None, True
        if self._substitution(character, following):
            return None, False
        if character == "<" and following == "<" and self._peek(2) == "<":
            self.out.append("<<<")
            self.index += 3
            return None, True
        if character == "<" and following == "<":
            self.unclear.append("a here-document feeds text in")
        if character.isdigit() and at_word_start and self._file_number():
            return None, False
        self.out.append(";" if character == "\n" else character)
        self.index += 1
        return None, character.isspace() or character in _OPERATOR_CHARACTERS

    def _unquoted_escape(self, following):
        self.index += 2
        if following == "\n":
            return
        if not following:
            self.out.append("\\")
            return
        self.out.append(QUOTED + (_LITERAL[following] if following in _LITERAL else "\\" + following))

    def _skip_comment(self):
        end = self.text.find("\n", self.index)
        self.index = len(self.text) if end < 0 else end

    def _file_number(self):
        found = re.match(r"\d+(?=[<>])", self.text[self.index:])
        if not found:
            return False
        self.out.append(FILE_NUMBER + found.group())
        self.index += len(found.group())
        return True

    def _substitution(self, character, following, in_double_quotes=False):
        if character == "`":
            end = _backtick_end(self.text, self.index + 1)
            return self._substituted(self.index + 1, end, "backticks run a command inside the line")
        if character == "$" and following == "(":
            end = _substitution_end(self.text, self.index + 2)
            return self._substituted(self.index + 2, end, "$(...) runs a command inside the line")
        if character in "<>" and following == "(" and not in_double_quotes:
            end = _substitution_end(self.text, self.index + 2)
            return self._substituted(self.index + 2, end, "process substitution runs a command inside the line")
        return False

    def _substituted(self, start, end, reason):
        self.unclear.append(reason)
        if end is None:
            self.unclear.append("a substitution is never closed")
            self.nested.append(self.text[start:])
            self.index = len(self.text)
        else:
            self.nested.append(self.text[start:end])
            self.index = end + 1
        self.out.append(SUBSTITUTED)
        return True


def _operators(token):
    found, index = [], 0
    while index < len(token):
        operator = next(candidate for candidate in _OPERATORS if token.startswith(candidate, index))
        found.append(operator)
        index += len(operator)
    return found


def _tokens(marked):
    lexer = shlex.shlex(marked, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    for token in lexer:
        if token and set(token) <= _OPERATOR_CHARACTERS:
            yield from ((True, operator) for operator in _operators(token))
        else:
            yield False, token


def _option_value(words, position, option):
    text = words[position].text
    if text == option:
        return words[position + 1] if position + 1 < len(words) else None
    attached = option + "=" if option.startswith("--") else option
    return plain_word(text[len(attached):]) if text.startswith(attached) else None


class _Reader:
    def __init__(self, home, folders, reading, depth, is_windows=False):
        self.home = home
        self.is_windows = is_windows
        self.folders = list(folders)
        self.reading = reading
        self.depth = depth
        self.saved = []
        self.blocks = 0

    def read(self, command):
        if self.depth > NESTING_LIMIT:
            self.reading.unclear.append("commands are nested too deeply to follow")
            return
        if _LITERAL_SUBSTITUTION.search(command):
            self.reading.unclear.append("a word holds text the shell may later run or evaluate")
        if _DEFAULT_ASSIGNMENT.search(command):
            self.reading.unclear.append("a ${name=value} form sets a name for the commands that follow")
        marker = _Marker(command)
        marked = marker.mark()
        self.reading.unclear.extend(marker.unclear)
        for inner in marker.nested:
            self.nested(inner)
        try:
            tokens = list(_tokens(marked))
        except ValueError as error:
            self.reading.unclear.append(f"the line can't be read: {error}")
            return
        self._walk(tokens)

    def nested(self, command, folders=None):
        _Reader(self.home, folders or self.folders, self.reading, self.depth + 1, self.is_windows).read(command)

    def _walk(self, tokens):
        words, redirects, writes, before, index = [], [], [], None, 0
        while index < len(tokens):
            is_operator, token = tokens[index]
            index += 1
            if not is_operator:
                words.append(Word(token))
                continue
            if token in _REDIRECTS:
                if index < len(tokens) and not tokens[index][0]:
                    redirects.append(Word(tokens[index][1]))
                    if token in _WRITING_REDIRECTS:
                        writes.append(redirects[-1])
                    index += 1
                else:
                    self.reading.unclear.append("a redirection has no target")
                continue
            if token == "(" and words:
                self.reading.unclear.append("a function, array or arithmetic form is not followed here")
            self._finish(words, redirects, before, token, writes)
            words, redirects, writes, before = [], [], [], token
            self._scope(token)
        self._finish(words, redirects, before, None, writes)
        if self.saved:
            self.reading.unclear.append("a bracket is never closed")

    def _scope(self, token):
        if token == "(":
            self.saved.append(list(self.folders))
        elif token == ")":
            if not self.saved:
                self.reading.unclear.append("a bracket closes that was never opened")
                return
            self.folders = self.saved.pop()

    def _finish(self, words, redirects, before, after, writes):
        words = [word for word in words if not word.is_file_number]
        self._note_expanded_names([*words, *redirects])
        for word in redirects:
            if word.unclear:
                self.reading.unclear.append("a redirection goes to a place that isn't known")
        while words and not words[0].quoted and words[0].text in _LEADING_RESERVED:
            self._count_block(words[0].text)
            words = words[1:]
        if not words:
            if redirects:
                self.reading.commands.append(Command([], [], tuple(self.folders), redirects, writes=writes))
            return
        if not words[0].quoted and words[0].text == "for":
            self._count_block("for")
            self._loop_name(words[1:2])
            self.reading.commands.append(Command(words, [], tuple(self.folders), redirects, is_data=True,
                                                 writes=writes))
            return
        typed = words[0].text
        if self.is_windows:
            words = [plain_word(basename(words[0]).lower().removesuffix(".exe")), *words[1:]]
        folders = self.folders
        self.folders = self._folders_of_the_wrapper(words)
        self._follow_folder_options(words)
        command = self._command(words, redirects)
        command.writes, command.typed = writes, typed
        self.reading.commands.append(command)
        self.understand(command)
        self.folders = folders
        if goes_to_a_folder(command.name, self.is_windows) or command.name == "popd":
            certain = not self.blocks and before in _CERTAIN_BEFORE and after in _CERTAIN_AFTER
            self._change_folder(command, certain)

    def _note_expanded_names(self, words):
        for word in words:
            for indirect, braced, plain in _EXPANDED_NAME.findall(word.raw):
                name = braced or plain
                if indirect == _INDIRECT_EXPANSION and name:
                    self.reading.unclear.append("a ${!name} form can expand any name, keys and tokens included")
                elif name and not _HARMLESS_VARIABLES.match(name) and name not in self.reading.own_names:
                    self.reading.unclear.append(f"${name} may hold a key or token")

    def _loop_name(self, words):
        if words and _LOOP_LOCAL_NAME.match(words[0].raw):
            self.reading.own_names.add(words[0].raw)
            return
        if words and _NAME.match(words[0].raw):
            self.note_name(words[0].raw)
        elif words:
            self.reading.unclear.append("a loop sets a name that isn't plain")

    def _count_block(self, reserved):
        if reserved in _OPENS_A_BLOCK:
            self.blocks += 1
        elif reserved in _CLOSES_A_BLOCK:
            self.blocks = max(0, self.blocks - 1)

    def _command(self, words, redirects):
        assignments, index = [], 0
        while index < len(words) and _ASSIGNMENT.match(words[index].raw):
            assignments.append(words[index])
            index += 1
        run = _without_wrappers(words[index:], self)
        return Command(words, run, tuple(self.folders), redirects, assignments)

    def note_assignment(self, word):
        self.note_name(_ASSIGNMENT.match(word.raw).group(1))

    def note_name(self, name):
        self.reading.own_names.add(name)
        if _EXECUTION_VARIABLES.match(name):
            self.reading.unclear.append(f"{name} changes what runs or where")
        elif not _HARMLESS_PREFIX_VARIABLES.match(name):
            self.reading.unclear.append(f"{name} is set for the commands that follow, which can change what they do")

    def understand(self, command):
        for assignment in command.assignments:
            self.note_assignment(assignment)
        if not command.run:
            return
        reason = _name_problem(command.run[0])
        if reason:
            self.reading.unclear.append(reason)
        if command.name not in _NEVER_OPENS_ITS_ARGUMENTS and any(word.unclear for word in command.run[1:]):
            self.reading.unclear.append("a word in the command isn't known until it runs")
        self._builtin_options(command)
        self._interpreters(command.run)

    def _builtin_options(self, command):
        texts = [word.text for word in command.run[1:]]
        if command.name == "set" and not texts:
            self.reading.unclear.append(f"set with nothing after it {_LISTS_EVERY_NAME}")
        if command.name == "set" and not all(_SAFE_SET_OPTIONS.match(text) for text in texts):
            self.reading.unclear.append("set changes how the shell reads the line")
        if set(texts) & _VARIABLE_OPTIONS.get(command.name, set()):
            self.reading.unclear.append(f"{command.name} {_EVALUATES_NAMES}")
        if command.name == "printf":
            self._printf_name(texts)
        if command.name == "export":
            self._exported(command.run[1:])

    def _printf_name(self, texts):
        for position, text in enumerate(texts):
            if text == "--" or not text.startswith("-") or text == "-":
                return
            if not text.startswith(_PRINTF_NAME_OPTION):
                self.reading.unclear.append(f"printf has an option {text} that isn't followed here")
                return
            name = text[len(_PRINTF_NAME_OPTION):] or (texts[position + 1] if position + 1 < len(texts) else "")
            if _NAME.match(name):
                self.note_name(name)
            else:
                self.reading.unclear.append("printf -v sets a name that isn't plain")
            return

    def _exported(self, words):
        if all(word.text in _EXPORT_LISTING_OPTIONS for word in words):
            self.reading.unclear.append(f"export with no names {_LISTS_EVERY_NAME}")
        for word in words:
            if _ASSIGNMENT.match(word.raw):
                self.note_assignment(word)
            elif _NAME.match(word.raw):
                self.note_name(word.raw)
            elif word.text not in _EXPORT_LISTING_OPTIONS:
                self.reading.unclear.append("export changes which names the commands that follow see")

    def _interpreters(self, run):
        reason = _code_problem(run, self)
        if reason:
            self.reading.unclear.append(reason)
        if basename(run[0]) in NEVER_RUNS_ITS_ARGUMENTS:
            return
        for position in range(1, len(run)):
            name = basename(run[position])
            if (len(name) > 1 and _is_interpreter(name)) or name in _RUNS_TEXT_ANYWHERE:
                reason = _code_problem(run[position:], self) or _NOT_UNDERSTOOD_NAMES.get(name)
                if reason:
                    self.reading.unclear.append(reason)
                return

    def _folders_of_the_wrapper(self, words):
        folders = self.folders
        for name, options in _WRAPPER_FOLDER_OPTIONS.items():
            if name not in map(basename, words):
                continue
            for position, option in itertools.product(range(len(words)), options):
                target = _option_value(words, position, option)
                if target and target.text and not target.text.isdigit():
                    folders = self._placed(folders, target)
        return folders

    def _placed(self, folders, word):
        target = expanded(word.text, self.home)
        return [os.path.normpath(os.path.join(folder, target)) for folder in folders]

    def _follow_folder_options(self, words):
        reached = list(self.folders)
        for position, word in enumerate(words):
            if len(reached) > FOLDER_LIMIT:
                break
            option = _FOLDER_OPTION.match(word.text)
            if not option:
                continue
            attached = option[1] or option[2]
            target = plain_word(attached) if attached else words[position + 1] if position + 1 < len(words) else None
            if target is None or target.text.isdigit():
                continue
            places = self._placed(reached, target)
            above = [os.path.dirname(place) for place in places if os.path.basename(place) == _GIT_FOLDER]
            reached = list(dict.fromkeys([*reached, *places, *above]))
        known = set(self.reading.every_folder)
        new = [place for place in reached if place not in known]
        if len(known) + len(new) > FOLDER_LIMIT + 1:
            self.reading.unclear.append("the line names too many folders to follow")
            self.reading.folders_lost = True
            return
        self.reading.every_folder.extend(new)

    def _change_folder(self, command, certain):
        if self.reading.folders_lost:
            return
        options = _WINDOWS_CD_OPTIONS if self.is_windows else _CD_OPTIONS
        targets = [word for word in command.run[1:]
                   if (word.text.lower() if self.is_windows else word.text) not in options and word.text != "--"]
        if command.name == "popd" or (targets and _STACK_POSITION.match(targets[0].text)):
            self.folders = list(dict.fromkeys(self.folders + self.reading.every_folder))
            return
        if not targets:
            self._move_to([self.home], certain)
            return
        if targets[0].unclear:
            return
        target = expanded(targets[0].text, self.home)
        places = [os.path.normpath(target if os.path.isabs(target) else os.path.join(folder, target))
                  for folder in self.folders]
        self._move_to(places, certain and all(os.path.isdir(place) for place in places))

    def _move_to(self, places, certain):
        known = set(self.reading.every_folder)
        new = [place for place in dict.fromkeys(places) if place not in known]
        if len(known) + len(new) > FOLDER_LIMIT + 1:
            self.reading.unclear.append("the line changes folder in too many possible ways to follow")
            self.reading.folders_lost = True
            return
        self.reading.every_folder.extend(new)
        self.folders = list(dict.fromkeys(places)) if certain else list(dict.fromkeys(self.folders + places))


def goes_to_a_folder(name, is_windows):
    return name in (_WINDOWS_FOLDER_CHANGES if is_windows else _FOLDER_CHANGES)


def _name_problem(word):
    if word.raw in ("[", "[["):
        return None
    if word.quoted:
        return "the command's name is quoted or escaped"
    if word.unclear or word.expands or word.globbed:
        return "the command's name isn't known until it runs"
    name = word.text
    if name in _NOT_UNDERSTOOD_NAMES:
        return _NOT_UNDERSTOOD_NAMES[name]
    if "/" in name and not is_in_a_system_folder(name) and not is_environment_python(name):
        return "it runs a program from a file"
    return None


def is_in_a_system_folder(program):
    return os.path.dirname(program) in _SYSTEM_FOLDERS


def is_environment_python(name):
    folder, program = os.path.split(name.lower().removesuffix(".exe"))
    return os.path.basename(folder) in ("bin", "scripts") and bool(_PYTHON.match(program))


def _is_interpreter(name):
    return name in SHELLS or name in _OTHER_INTERPRETERS or bool(_PYTHON.match(name))


def _code_problem(run, reader):
    name = basename(run[0])
    arguments = [word.text for word in run[1:]]
    if name in SHELLS:
        return _shell_problem(arguments, reader)
    if _PYTHON.match(name):
        return _python_problem(arguments)
    if name in _OTHER_INTERPRETERS and not (arguments and set(arguments) <= _VERSION_ONLY):
        return f"{name} runs code that isn't shown here"
    return None


def runs_only_a_named_script(run):
    first = run[1].text if len(run) > 1 else ""
    if not first.startswith("-") and os.path.splitext(first)[1]:
        return True
    is_launcher = bool(run) and basename(run[0]) == _WINDOWS_PYTHON_LAUNCHER
    return not run or _code_problem([plain_word("python"), *run[1:]] if is_launcher else run, None) is None


def _shell_problem(arguments, reader):
    if arguments and set(arguments) <= _VERSION_ONLY:
        return None
    for position, argument in enumerate(arguments):
        if not argument.startswith("-") or argument == "--":
            break
        if _RUNS_COMMAND_STRING.match(argument):
            string = next((later for later in arguments[position + 1:] if not later.startswith("-")), "")
            reader.nested(string)
            return "a shell is given a command to run"
    if any(not argument.startswith(("-", "+")) for argument in arguments):
        return "a shell runs a file whose contents aren't shown"
    return "a shell runs whatever it is fed"


def _python_problem(arguments):
    if arguments and set(arguments) <= _VERSION_ONLY:
        return None
    position = 0
    while position < len(arguments):
        argument = arguments[position]
        if argument == "--" or argument == "-" or not argument.startswith("-"):
            return "python runs a file whose contents aren't shown"
        if argument.startswith("--"):
            position += 2 if argument in _PYTHON_VALUE_OPTIONS else 1
            continue
        verdict, used = _python_flags(argument[1:], arguments[position + 1:])
        if verdict is not None:
            return verdict or None
        position += 1 + used
    return "python runs whatever it is fed"


def _python_flags(flags, following):
    for offset, flag in enumerate(flags):
        attached = flags[offset + 1:]
        value = attached or (following[0] if following else "")
        if flag == "c":
            return "python runs code given on the line", 0
        if flag == "m":
            return ("" if value in _SAFE_PYTHON_MODULES else f"python runs the module {value or 'given'}"), 0
        if flag in "WX":
            return None, 0 if attached else 1
    return None, 0


def _skip_options(words, start, takes_value):
    index = start
    while index < len(words):
        text = words[index].text
        if text == "--":
            return index + 1
        if not text.startswith("-") or text == "-":
            return index
        index += 2 if text in takes_value else 1
    return index


def _env_rest(words, reader):
    index = 1
    while index < len(words):
        text = words[index].text
        if text in ("-S", "--split-string") or text.startswith(("-S", "--split-string=")):
            string = words[index + 1].text if text in ("-S", "--split-string") and index + 1 < len(words) else (
                text.split("=", 1)[1] if "=" in text else text[2:])
            reader.nested(string)
            reader.reading.unclear.append("env -S splits a command out of text")
            return []
        if text in ("-C", "--chdir") or text.startswith("--chdir="):
            reader.reading.unclear.append("env -C runs the command in another folder")
        if text in ("-u", "--unset", "-C", "--chdir"):
            index += 2
            continue
        if text == "--":
            index += 1
            break
        if text.startswith("-"):
            index += 1
            continue
        if _ASSIGNMENT.match(words[index].raw):
            reader.note_assignment(words[index])
            index += 1
            continue
        break
    if index >= len(words):
        reader.reading.unclear.append(f"env with no command {_LISTS_EVERY_NAME}")
    return words[index:]


def _sudo_rest(words, reader):
    index = _skip_options(words, 1, {"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-T", "-U", "--user", "--group",
                                     "--close-from", "--chdir", "--host", "--prompt", "--role", "--type",
                                     "--command-timeout", "--other-user"})
    rest = words[index:]
    while rest and _ASSIGNMENT.match(rest[0].raw):
        reader.note_assignment(rest[0])
        rest = rest[1:]
    if not rest and any(word.text in ("-s", "-i", "--shell", "--login") for word in words[1:index]):
        reader.reading.unclear.append("a shell runs whatever it is fed")
    return rest


def _timeout_rest(words, reader):
    index = _skip_options(words, 1, {"-s", "--signal", "-k", "--kill-after"})
    return words[index + 1:]


def _nice_rest(words, reader):
    index = 1
    while index < len(words) and words[index].text.startswith("-") and words[index].text != "--":
        index += 2 if words[index].text in ("-n", "--adjustment") else 1
    if index < len(words) and words[index].text == "--":
        index += 1
    return words[index:]


def _plain_rest(takes_value):
    def rest(words, reader):
        return words[_skip_options(words, 1, takes_value):]
    return rest


def _command_rest(words, reader):
    index = _skip_options(words, 1, set())
    if any(word.text in ("-v", "-V") for word in words[1:index]):
        return []
    return words[index:]


def _ionice_rest(words, reader):
    index = _skip_options(words, 1, {"-c", "--class", "-n", "--classdata", "-p", "--pid", "-P", "--pgid", "-u", "--uid"})
    if any(word.text in ("-p", "--pid", "-P", "--pgid", "-u", "--uid") for word in words[1:index]):
        return []
    return words[index:]


def _time_rest(words, reader):
    index = _skip_options(words, 1, {"-f", "--format", "-o", "--output"})
    if any(word.text in ("-o", "--output", "-a", "--append") for word in words[1:index]):
        reader.reading.unclear.append("time writes its report to a file")
    return words[index:]


def _xargs_rest(words, reader):
    takes_value = {"-a", "--arg-file", "-d", "--delimiter", "-E", "--eof", "-I", "--replace", "-L", "--max-lines",
                   "-n", "--max-args", "-P", "--max-procs", "-s", "--max-chars", "--process-slot-var"}
    rest = words[_skip_options(words, 1, takes_value):]
    return rest or [plain_word("echo")]


def _watch_rest(words, reader):
    takes_value = {"-n", "--interval", "-q", "--equexit"}
    index = _skip_options(words, 1, takes_value)
    rest = words[index:]
    if any(word.text in ("-x", "--exec") for word in words[1:index]):
        return rest
    if rest:
        reader.nested(" ".join(word.text for word in rest))
    return []


def _applet_rest(words, reader):
    return words[1:]


def _flock_rest(words, reader):
    index = _skip_options(words, 1, {"-w", "--timeout", "-E", "--conflict-exit-code"})
    rest = words[index + 1:]
    if rest and rest[0].text in ("-c", "--command"):
        reader.nested(rest[1].text if len(rest) > 1 else "")
        return []
    return rest


_WRAPPERS = {
    "env": _env_rest, "sudo": _sudo_rest, "doas": _plain_rest({"-u", "-C"}), "timeout": _timeout_rest,
    "nice": _nice_rest, "nohup": _plain_rest(set()), "setsid": _plain_rest(set()),
    "stdbuf": _plain_rest({"-i", "-o", "-e", "--input", "--output", "--error"}), "exec": _plain_rest({"-a"}),
    "command": _command_rest, "builtin": _plain_rest(set()), "time": _time_rest, "ionice": _ionice_rest,
    "xargs": _xargs_rest, "watch": _watch_rest, "busybox": _applet_rest, "toybox": _applet_rest,
    "unbuffer": _plain_rest(set()), "flock": _flock_rest,
}


def _read_the_text_it_runs(run, reader):
    starts = _WINDOWS_RUNS_TEXT[basename(run[0])]
    position = next((index for index, word in enumerate(run) if index and starts.match(word.text)), None)
    if position is not None:
        reader.nested(" ".join(word.text for word in run[position + 1:]))


def _without_wrappers(words, reader):
    run = words
    if reader.is_windows and run and basename(run[0]) in _WINDOWS_RUNS_TEXT:
        _read_the_text_it_runs(run, reader)
    while run and not run[0].quoted and basename(run[0]) in _WRAPPERS:
        name = basename(run[0])
        if name == "xargs":
            reader.reading.unclear.append(_XARGS_REASON)
        run = _WRAPPERS[name](run, reader)
    if run and basename(run[0]) == "find":
        _find_actions(run, reader)
    return run


_XARGS_REASON = "xargs adds arguments that aren't known until it runs"
_FIND_ACTIONS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})


def _find_actions(run, reader):
    index = 1
    while index < len(run):
        if run[index].text not in _FIND_ACTIONS:
            index += 1
            continue
        end = index + 1
        while end < len(run) and run[end].text not in (";", "+"):
            end += 1
        action = run[index + 1:end]
        if action:
            command = Command(action, _without_wrappers(action, reader), tuple(reader.folders))
            reader.reading.commands.append(command)
            reader.understand(command)
        index = end + 1


def with_plain_slashes(command):
    command = _WINDOWS_DASHES.sub("-", _WINDOWS_ESCAPES.sub("", _WINDOWS_LINE_ENDS.sub("", command)))
    return _WINDOWS_HOME.sub("$HOME", command.replace("\\", "/"))


def read(command, where, home, is_windows=False):
    reading = Reading(every_folder=[where])
    _Reader(home, [where], reading, 0, is_windows).read(command)
    reading.unclear = list(dict.fromkeys(reason for reason in reading.unclear if reason))
    return reading
