import re
import shlex
from dataclasses import dataclass, field

STAND_IN = "\u02e3"
LISTED = "\ue800"
SPELLED = "\ue900"
MAY_BE_SEVERAL = "\uea00"
OPENED_FILE = "/dev/fd/0"
SUM_RESULT = "0"
HOLDS = {ord(sign): 0xE000 + ord(sign) for sign in " \t\n\r\f\v;&|(){},<>\"'\\"}
LETS_GO = {held: sign for sign, held in HOLDS.items()}
OWN_MARKS = re.compile("[" + LISTED + SPELLED + MAY_BE_SEVERAL + "".join(map(chr, LETS_GO)) + "]")
LONE_RETURN = re.compile(r"\r(?!\n)|\\\r")
BLANK_ONLY_HERE = re.compile(r"[^\S \t\r\n]")
MOST_INSIDE = 30
MOST_COMMAND_CHARS = 50_000
TOKEN = re.compile(r"""
    (?P<joined>\\\n) | (?P<escaped>\\.) | (?P<single>'[^']*')
    | (?P<spelled>\$'(?P<spelling>(?:\\.|[^'\\])*)') | (?P<sum>\$?\(\()
    | (?P<run>\$\(|[<>]\() | (?P<back>`) | (?P<filled>\$\{) | (?P<double>") | (?P<odd>\$["'\[]) | (?P<variable>\$(?:\w+|[@*]))
    | (?P<here><<-?(?!<))
    | (?P<copied>\d*[<>]&(?:\d+-?|-)(?![^\s;&|<>()]))
    | (?P<into>\d*(?:&>>?|>\||[<>]&|<<<|<>|>>|[<>])) | (?P<blank>[ \t\r]+) | (?P<line>\n) | (?P<break>[;&|()]) | (?P<comment>\#) | (?P<brace>[{}])
    | (?P<plain>[^\s\\'"$`<>(){}\#;&|]+|.)""", re.DOTALL | re.VERBOSE)
RUNS_OR_IS_FILLED_IN = r"(?P<escaped>\\.)|(?P<sum>\$\(\()|(?P<run>\$\()|(?P<back>`)|(?P<filled>\$\{)|"
IN_BODY = re.compile(RUNS_OR_IS_FILLED_IN + r"(?P<plain>[^\\$`]+|.)", re.DOTALL)
IN_DOUBLE = re.compile(RUNS_OR_IS_FILLED_IN + r"(?P<double>\")|(?P<plain>[^\\\"$`]+|.)", re.DOTALL)
PLAINLY_QUOTED = r"(?P<quoted>\"(?:[^\"'`\\${}]|\$[\w@*]+|\$\{\w+(?:\[[@*]\])?\})*\")|"
IN_FILLED = re.compile(RUNS_OR_IS_FILLED_IN + PLAINLY_QUOTED + r"(?P<end>\})|(?P<odd>[{'\"])|(?P<plain>[^\\\"'$`{}]+|.)", re.DOTALL)
BACKTICKED = re.compile(r"((?:\\.|[^`\\])*)`", re.DOTALL)
UNDONE_IN_BACKTICKS = re.compile(r"\\([$`\\])")
UNDONE_IN_QUOTED_BACKTICKS = re.compile(r"\\([$`\\\"])")
READ_IN_DOUBLE = re.compile(r"\\(?:(?P<sign>[\\\"$`])|\n)|(?P<several>\$[@*])|(?P<variable>\$\w+)")
HOLDS_SEVERAL = re.compile(r"!?\w*(?:\[)?[@*]")
NAMES_FILES = re.compile(r"[*?]|\[(?!\[?$)")
SUM_PART = re.compile(r"[^()'\"`\\]+|[()]")
HERE_END = re.compile(r"[ \t]*(?:'(?P<single>[^'\n]*)'|\"(?P<double>[^\"\n$`\\]*)\"|(?P<escaped>\\?)(?P<bare>[\w.+-]+))(?=[\s;&|<>)]|$)")
PLAIN_BRACES = re.compile(r"\{(?P<inside>[^\s'\"`$(){}<>;&|\\]*)\}")
LISTS_WORDS = re.compile(r",|\.\.")
GOES_ON_AFTER_A_BRACE = re.compile(r"[\s;&|)<>]|$")
COMES_BEFORE_A_COMMAND = frozenset({"if", "then", "else", "elif", "do", "while", "until", "!", "time"})
TAKES_A_BLOCK = re.compile(r"(?:where|foreach)(?:-object)?|[?%]", re.IGNORECASE)
GIVES_AN_OPTION = re.compile(r"[-=+?/\s]-[\w-]")
CUTS_OFF_AN_END = re.compile(r"\w+(?:\[[^\]]*\])?[#%]")
PLAIN_SPELLING = re.compile(r"(?!-)(?:[^\\]|\\[tnr\\])*", re.DOTALL)
BRANCHES = "case"
OPENS_A_TEST, CLOSES_A_TEST = "[[", "]]"
DIGITS = "0123456789"
STARTS_A_SIGN = "$<>{("
FED_BY_A_BODY = " <<BODY "
SPELLS_LATER = "$'"


class CannotBeRead(Exception):
    pass


@dataclass
class Command:
    text: list[str] = field(default_factory=list)
    outline: list[str] = field(default_factory=list)
    is_inside: bool = False
    word: str = ""
    words: list[str] = field(default_factory=list)
    has_a_word: bool = False
    may_start: bool = True
    braces: list[str] = field(default_factory=list)
    parentheses: int = 0
    has_branches: bool = False
    is_a_test: bool = False

    def add(self, text: str, outline: str | None = None) -> None:
        self.text.append(text)
        self.outline.append(text if outline is None else outline)

    def add_to_word(self, text: str, outline: str | None = None) -> None:
        self.add(text, outline)
        self.word += text
        self.has_a_word = True

    def end_word(self) -> None:
        if not self.has_a_word:
            return
        self.words.append(self.word)
        self.has_branches = self.has_branches or (self.may_start and self.word == BRANCHES)
        self.is_a_test = self.word != CLOSES_A_TEST if self.is_a_test else self.may_start and self.word == OPENS_A_TEST
        names_a_function = len(self.words) == 2 and self.words[0] == "function"
        self.may_start = names_a_function or (self.may_start and self.word in COMES_BEFORE_A_COMMAND)
        self.word, self.has_a_word = "", False

    def start_again(self) -> None:
        self.end_word()
        self.words, self.may_start = [], True


@dataclass
class Reading:
    texts: list[str]
    outlines: list[str]
    inside_outlines: list[str]
    bodies: list[str]
    is_clear: bool


def read(text: str) -> Reading:
    scanner = Scanner(text)
    is_clear = not (OWN_MARKS.search(text) or LONE_RETURN.search(text))
    try:
        scanner.read_command(is_inside=False)
    except CannotBeRead:
        is_clear = False
    commands = [("".join(command.text), "".join(command.outline), command.is_inside) for command in scanner.commands]
    return Reading([text for text, *_ in commands], [outline for _, outline, _ in commands],
                   [outline for _, outline, is_inside in commands if is_inside], scanner.bodies, is_clear)


def as_read_in_double(found: re.Match) -> str:
    if found["several"]:
        return MAY_BE_SEVERAL
    return STAND_IN if found["variable"] else found["sign"] or ""


def quoted_again(word: str) -> str:
    plain = word.translate(LETS_GO)
    return word if plain == word else shlex.quote(plain)


class Scanner:
    def __init__(self, text: str, depth: int = 0):
        self.source = BLANK_ONLY_HERE.sub(STAND_IN, text)
        self.place = 0
        self.depth = depth
        self.commands: list[Command] = []
        self.bodies: list[str] = []
        self.awaited: list[tuple[str, bool, bool]] = []

    def next(self, tokens: re.Pattern) -> re.Match:
        found = tokens.match(self.source, self.place)
        if not found:
            raise CannotBeRead
        self.place = found.end()
        return found

    def read_command(self, is_inside: bool) -> None:
        self.depth += 1
        if self.depth > MOST_INSIDE:
            raise CannotBeRead
        command = Command(is_inside=is_inside)
        self.commands.append(command)
        awaited_before = len(self.awaited)
        while self.place < len(self.source):
            found = self.next(TOKEN)
            if is_inside and found.group(0) == ")" and not command.is_a_test and not command.parentheses:
                command.end_word()
                if command.has_branches or len(self.awaited) > awaited_before:
                    raise CannotBeRead
                self.finish(command)
                self.depth -= 1
                return
            getattr(self, f"read_{found.lastgroup}")(command, found.group(0), found)
        if is_inside or self.awaited:
            raise CannotBeRead
        self.finish(command)

    def finish(self, command: Command) -> None:
        command.end_word()
        if command.braces or command.is_a_test:
            raise CannotBeRead

    def read_joined(self, command: Command, token: str, found: re.Match) -> None:
        if self.source[max(found.start() - 1, 0)] in STARTS_A_SIGN:
            raise CannotBeRead

    def read_escaped(self, command: Command, token: str, found: re.Match) -> None:
        command.add_to_word(token, token[1].translate(HOLDS))

    def read_single(self, command: Command, token: str, found: re.Match) -> None:
        command.add_to_word(token, token[1:-1].translate(HOLDS))

    def read_spelled(self, command: Command, token: str, found: re.Match) -> None:
        if not PLAIN_SPELLING.fullmatch(found["spelling"]):
            raise CannotBeRead
        command.add_to_word(token[1:], SPELLED)

    def read_double(self, command: Command, token: str, found: re.Match) -> None:
        inside = self.inside_double(IN_DOUBLE)
        if SPELLS_LATER in inside:
            raise CannotBeRead
        command.add_to_word(f'"{inside.replace(MAY_BE_SEVERAL, STAND_IN)}"', READ_IN_DOUBLE.sub(as_read_in_double, inside).translate(HOLDS))

    def inside_double(self, tokens: re.Pattern) -> str:
        inside = []
        while tokens is IN_DOUBLE or self.place < len(self.source):
            found = self.next(tokens)
            if found.lastgroup == "double":
                break
            is_quoted = tokens is IN_DOUBLE
            inside.append(found.group(0) if found.lastgroup in ("escaped", "plain") else self.filled_in(found.lastgroup, is_quoted))
        return "".join(inside)

    def filled_in(self, kind: str, is_quoted: bool = False) -> str:
        if kind == "back":
            self.run_in_backticks(is_quoted)
            return STAND_IN
        start = self.place
        {"sum": self.skip_sum, "run": self.run_inside, "filled": self.skip_filled}[kind]()
        return MAY_BE_SEVERAL if kind == "filled" and HOLDS_SEVERAL.match(self.source, start) else STAND_IN

    def run_inside(self) -> None:
        self.read_command(is_inside=True)

    def run_in_backticks(self, is_quoted: bool = False) -> None:
        undone = UNDONE_IN_QUOTED_BACKTICKS if is_quoted else UNDONE_IN_BACKTICKS
        inner = Scanner(undone.sub(r"\1", self.next(BACKTICKED).group(1)), self.depth)
        inner.read_command(is_inside=False)
        for command in inner.commands:
            command.is_inside = True
        self.commands += inner.commands
        self.bodies += inner.bodies

    def skip_filled(self) -> None:
        start = self.place
        self.depth += 1
        if self.depth > MOST_INSIDE:
            raise CannotBeRead
        while (found := self.next(IN_FILLED)).lastgroup != "end":
            if found.lastgroup == "odd":
                raise CannotBeRead
            if found.lastgroup not in ("escaped", "plain", "quoted"):
                self.filled_in(found.lastgroup)
        self.depth -= 1
        if GIVES_AN_OPTION.search(self.source, start, self.place) and not CUTS_OFF_AN_END.match(self.source, start):
            raise CannotBeRead

    def skip_sum(self) -> None:
        start, still_open = self.place, 2
        while still_open:
            found = self.next(SUM_PART).group(0)
            if found == "(" and self.source[self.place - 2] == "$":
                raise CannotBeRead
            still_open += {"(": 1, ")": -1}.get(found, 0)
        if self.source[self.place - 2:self.place] != "))" or self.place - 2 < start:
            raise CannotBeRead

    def read_sum(self, command: Command, token: str, found: re.Match) -> None:
        if token.startswith("$"):
            self.skip_sum()
            command.add_to_word(STAND_IN, SUM_RESULT)
        elif command.has_a_word or not (command.may_start or command.words == ["for"]):
            raise CannotBeRead
        else:
            self.skip_sum()
            command.add("\n")
            command.start_again()

    def read_run(self, command: Command, token: str, found: re.Match) -> None:
        self.run_inside()
        command.add_to_word(STAND_IN, MAY_BE_SEVERAL if token.startswith("$") else OPENED_FILE)

    def read_back(self, command: Command, token: str, found: re.Match) -> None:
        self.run_in_backticks()
        command.add_to_word(STAND_IN, MAY_BE_SEVERAL)

    def read_variable(self, command: Command, token: str, found: re.Match) -> None:
        command.add_to_word(token, MAY_BE_SEVERAL)

    def read_filled(self, command: Command, token: str, found: re.Match) -> None:
        self.skip_filled()
        command.add_to_word(STAND_IN, MAY_BE_SEVERAL)

    def read_odd(self, command: Command, token: str, found: re.Match) -> None:
        raise CannotBeRead

    def read_here(self, command: Command, token: str, found: re.Match) -> None:
        end = self.next(HERE_END)
        name = next(end[kind] for kind in ("single", "double", "bare") if end[kind] is not None)
        self.awaited.append((name, token.endswith("-"), end["bare"] is not None and not end["escaped"]))
        command.end_word()
        command.add(FED_BY_A_BODY)

    def read_copied(self, command: Command, token: str, found: re.Match) -> None:
        self.read_into(command, "", found)

    def read_into(self, command: Command, token: str, found: re.Match) -> None:
        if token[:1].isdigit() and command.has_a_word:
            sign = token.lstrip(DIGITS)
            command.add_to_word(token.removesuffix(sign))
            token = sign
        command.end_word()
        command.add(f" {token.replace('&', '').replace('|', '')} ")

    def read_blank(self, command: Command, token: str, found: re.Match) -> None:
        command.end_word()
        command.add(" ")

    def read_line(self, command: Command, token: str, found: re.Match) -> None:
        command.add("\n")
        command.start_again()
        awaited, self.awaited = self.awaited, []
        for name, has_tabs, is_filled_in in awaited:
            self.read_body(name, has_tabs, is_filled_in)

    def read_body(self, name: str, has_tabs: bool, is_filled_in: bool) -> None:
        end = re.compile(("^\t*" if has_tabs else "^") + re.escape(name) + r"$\n?", re.MULTILINE).search(self.source, self.place)
        if not end:
            raise CannotBeRead
        body, self.place = self.source[self.place:end.start()], end.end()
        self.bodies.append(body)
        if is_filled_in and ("$(" in body or "`" in body or "${" in body):
            self.read_filled_body(body)

    def read_filled_body(self, body: str) -> None:
        inner = Scanner(body, self.depth)
        inner.inside_double(IN_BODY)
        self.commands += inner.commands
        self.bodies += inner.bodies

    def read_break(self, command: Command, token: str, found: re.Match) -> None:
        command.end_word()
        if command.is_a_test:
            if token == ";":
                raise CannotBeRead
            command.add(" ")
            return
        if command.is_inside:
            command.parentheses += {"(": 1, ")": -1}.get(token, 0)
        command.add(token)
        command.start_again()

    def read_comment(self, command: Command, token: str, found: re.Match) -> None:
        if command.has_a_word:
            command.add_to_word(token)
            return
        end = self.source.find("\n", self.place)
        self.place = len(self.source) if end < 0 else end

    def read_brace(self, command: Command, token: str, found: re.Match) -> None:
        start = found.start()
        if token == "}":
            self.close_brace(command)
        elif plain := PLAIN_BRACES.match(self.source, start):
            self.place = plain.end()
            listed = plain.group(0)
            if LISTS_WORDS.search(listed) and not command.is_a_test:
                command.add_to_word(listed, LISTED)
            else:
                command.add_to_word(f"'{listed}'", listed.translate(HOLDS))
        elif not command.has_a_word and command.may_start and self.source[self.place:self.place + 1].isspace():
            command.braces.append("group")
            command.add("\n")
            command.start_again()
        elif not command.has_a_word and command.words[:1] and TAKES_A_BLOCK.fullmatch(command.words[0]):
            command.braces.append("block")
            command.add("\n")
            command.start_again()
        else:
            raise CannotBeRead

    def close_brace(self, command: Command) -> None:
        kind = command.braces.pop() if command.braces else ""
        ends_a_group = kind == "group" and command.may_start and not command.has_a_word
        if not (ends_a_group or kind == "block") or not GOES_ON_AFTER_A_BRACE.match(self.source, self.place):
            raise CannotBeRead
        command.add("\n")
        command.start_again()

    def read_plain(self, command: Command, token: str, found: re.Match) -> None:
        if token == "'":
            raise CannotBeRead
        outline = token.replace(STAND_IN, MAY_BE_SEVERAL)
        command.add_to_word(token, outline if command.is_a_test else NAMES_FILES.sub(lambda sign: STAND_IN + sign.group(0), outline, count=1))
