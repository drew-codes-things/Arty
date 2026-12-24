import ipaddress
import logging
import os
import re
import sys
import threading
import urllib.parse

MASK = "[hidden]"
SHORTEST_SECRET = 8
LONG_ONE_KIND_SECRET = 16
SHORTEST_BEARER_WITHOUT_DIGITS = 20
KINDS_IN_A_SECRET = 2
LONGEST_QUOTED_SECRET = 512
MOST_ESCAPES = 16
MOST_KEY_LINES = 1000
SHORTEST_KEY_LINE = 16
MOST_LOGGED_CHARS = 32 * 1024
CUT_MARK = "[line cut]"
WHOLE_WORDS = re.compile(r"(?:.*\s)?", re.DOTALL)
HIDDEN_LINE = "a log line was hidden, as it couldn't be checked for secrets"
SECRET_NAME = re.compile(r"(?:^|_)(?:API_?KEY|KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASS|PWD|COOKIE|CREDENTIALS?|AUTH)S?$",
                         re.IGNORECASE)
NAME_PREFIX = r"(?:[A-Za-z0-9]+[_-])*"
FIELD_NAMES = (r"(?:api[_-]?key|apikey|access[_-]?key|secret[_-]?key|private[_-]?key|token|access[_-]?token|"
               r"refresh[_-]?token|id[_-]?token|auth[_-]?token|session[_-]?token|secret|client[_-]?secret|password|"
               r"passwd|pwd|signature|session[_-]?id|sessionid|credentials?)")
ASSIGNED_NAMES = rf"(?:{FIELD_NAMES}|account[_-]?key|key|pass|sig|sid|authorization|auth)"
HEADER_NAMES = (r"(?:proxy-authorization|authorization|set-cookie|cookie|x-api-key|api-key|x-auth-token|x-access-token|"
                r"private-token|x-drive-proxy-secret)")
TOKEN_END = r"\s\"'<>,;)"
TOKEN_CHARACTER = rf"[^{TOKEN_END}]"


def quoted_by(group: int) -> str:
    return rf"(?:\\[^\n]?|(?!\{group})[^\\\n])+"


LOWER_THEN_UPPER_AHEAD = rf"(?-i:(?=[^{TOKEN_END}a-z]*[a-z][^{TOKEN_END}A-Z]*[A-Z]))"
LOWER_THEN_UPPER = re.compile(r"[^a-z]*[a-z][^A-Z]*[A-Z]")
HOST_NAME = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,}")
PLACEHOLDER_VALUES = frozenset(("localhost", "true", "false", "none", "null", "yes", "no", "changeme", "changeit",
                                "password", "placeholder", "undefined", "disabled", "enabled", "example", "replaceme",
                                "replace-me", "yourkey", "your-key", "your_key", "yourapikey", "your-api-key",
                                "your_api_key", "yourpassword", "your-password", "your_password", "secretkey"))

KNOWN_SHAPES = re.compile("|".join((
    r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----(?:(?!-----BEGIN ).)*?(?:-----END [A-Z ]{0,40}PRIVATE KEY-----|(?=-----BEGIN )|\Z)",
    r"\bsk-[A-Za-z0-9_-]{20,}",
    r"\bgh[pousr]_[A-Za-z0-9]{30,}",
    r"\bgithub_pat_[A-Za-z0-9_]{30,}",
    r"\bglpat-[A-Za-z0-9_-]{20,}",
    r"\bxox[abposr]-[A-Za-z0-9-]{10,}",
    r"\bhf_[A-Za-z0-9]{30,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bAIza[0-9A-Za-z_-]{35}",
    r"\barty_(?:dev|home)_[A-Za-z0-9_-]{16,}",
    r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}",
    r"\bnpm_[A-Za-z0-9]{36}\b",
    r"\bcfast_[A-Za-z0-9_-]{20,}",
    r"(?<![A-Za-z0-9+/_-])eyJhIjoi[A-Za-z0-9+/_-]{40,}={0,2}",
    r"(?<=\bPVEAPIToken=)[^\s\"'<>,;]+",
    r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}",
    r"\bya29\.[A-Za-z0-9_-]{20,}",
    r"\bpypi-[A-Za-z0-9_-]{30,}",
    r"\btskey-[a-z]{2,12}-[A-Za-z0-9-]{16,}",
    r"(?<=/bot)[0-9]{6,12}:[A-Za-z0-9_-]{30,64}",
    r"(?<=/services/)T[A-Z0-9]{6,}/B[A-Z0-9]{6,}/[A-Za-z0-9]{16,}",
    r"(?<=/api/webhooks/)[0-9]{6,}/[A-Za-z0-9_-]{20,}",
    r"(?<=/private-)[0-9a-fA-F]{16,}(?=/)",
    r"(?<![A-Za-z0-9_:-])[0-9]{6,12}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])",
    r"(?<![A-Za-z0-9_.-])[MNO][A-Za-z0-9_-]{23,27}\.[A-Za-z0-9_-]{6,7}\.[A-Za-z0-9_-]{27,40}(?![A-Za-z0-9_-])",
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
)), re.DOTALL)
AUTH_SCHEME = re.compile(r"\b(bearer|basic)(:?\s+)(?:(?=[^\s\"',;]*\d)[A-Za-z0-9._~+/=-]{8,}|"
                         rf"(?=[A-Za-z0-9._~+/=-]{{{SHORTEST_BEARER_WITHOUT_DIGITS}}}){LOWER_THEN_UPPER_AHEAD}[A-Za-z0-9._~+/=-]+)",
                         re.IGNORECASE)
HEADER_VALUE = re.compile(rf"\b({HEADER_NAMES})([\"']?\s*:\s*[\"']?)(?:\\[^\r\n]|[^\"'\\\r\n])+", re.IGNORECASE)
QUOTED_FIELD = re.compile(rf"([\"'])({NAME_PREFIX}{FIELD_NAMES})\1(\s*:\s*)([\"']){quoted_by(4)}", re.IGNORECASE)
COLON_FIELD = re.compile(rf"(?<![A-Za-z0-9_\"'-])({NAME_PREFIX}{FIELD_NAMES})(\s{{0,8}}:\s{{0,8}})"
                         rf"(?:([\"']){quoted_by(3)}|({TOKEN_CHARACTER}{{{SHORTEST_SECRET},}}))",
                         re.IGNORECASE)
COOKIE_PAIR = re.compile(r"(?<![A-Za-z0-9_-])((?:set-)?cookie\s+[A-Za-z0-9_.-]{1,64}=)([^\s;,\"']+)", re.IGNORECASE)
ASSIGNED_FIELD = re.compile(rf"(?<![A-Za-z0-9_-])(-{{0,2}}{NAME_PREFIX}{ASSIGNED_NAMES})(?:(=([\"'])){quoted_by(3)}"
                            r"|(=[\"']?)[^\s&\"'<>,;)]+)", re.IGNORECASE)
URL_PASSWORD = re.compile(r"(?<![a-z0-9+.-])([a-z][a-z0-9+.-]{0,31}://)([^/\s:@]*):([^/\s@]+)@", re.IGNORECASE)
PROSE_SECRET = re.compile(r"\b(pass(?:word|code|phrase))(\s+is\s+|\s*:\s*)(\S+)", re.IGNORECASE)
MARKS_AFTER_A_WORD = ".,;:!?)]\"'"
EMAIL_ADDRESS = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
IPV4_ADDRESS = re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?!\.?[0-9])")
IPV6_ADDRESS = re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![0-9A-Za-z:])")
URL_TOKEN_USER = re.compile(r"(?<![a-z0-9+.-])([a-z][a-z0-9+.-]{0,31}://)([A-Za-z0-9._~-]{20,})@", re.IGNORECASE)
LISTED_FIELD = re.compile(rf"([\"'])({HEADER_NAMES}|{NAME_PREFIX}{FIELD_NAMES})\1(\s{{0,8}},\s{{0,8}}b?)([\"'])"
                          rf"{quoted_by(4)}", re.IGNORECASE)
ESCAPED_QUOTED_FIELD = re.compile(rf"(\\{{1,{MOST_ESCAPES}}}[\"'])({NAME_PREFIX}{FIELD_NAMES})\1(\s{{0,8}}:\s{{0,8}})\1"
                                  r"(?:(?!\1)\\+[\"']?|[^\\\n])+", re.IGNORECASE)
PERCENT_ASSIGNED_FIELD = re.compile(rf"(?:(?<=%[0-9A-Fa-f]{{2}})|(?<![A-Za-z0-9_%-]))({NAME_PREFIX}{ASSIGNED_NAMES}%3D)"
                                    r"[A-Za-z0-9._~-]+", re.IGNORECASE)
URL_PASSWORD_WITH_SLASHES = re.compile(r"(?<![a-z0-9+.-])([a-z][a-z0-9+.-]{0,31}://[^/\s:@]{0,128}:)(?!\d{1,5}(?:[/?#]|$))"
                                       r"[^\s@\"'<>]{1,256}@", re.IGNORECASE)
LINK_TOKEN = re.compile(r"(/arty-files/[^/\s\"?]{1,128}/|/shared/)[A-Za-z0-9_-]{30,}")
QUOTED_OPTION_VALUE = re.compile(rf"(?<![A-Za-z0-9_-])(--?{NAME_PREFIX}{FIELD_NAMES}\s{{1,8}}([\"']))(?=[^\r\n]{{0,{LONGEST_QUOTED_SECRET}}}\s)"
                                 rf"{quoted_by(2)}", re.IGNORECASE)
OPTION_VALUE = re.compile(rf"(?<![A-Za-z0-9_-])(--?{NAME_PREFIX}{FIELD_NAMES}\s{{1,8}}[\"']?)([^\s\"'-][^\s\"']*)", re.IGNORECASE)
SIGN_IN_OPTION = re.compile(r"(?<!\S)((?:-u|--user)[\s=]{1,8}[\"']?[^\s:\"']{1,128}:)([^\s\"']+)")
KEY_START = re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----")
KEY_END = re.compile(r"-----END [A-Z ]{0,40}PRIVATE KEY-----")
KEY_LINE = re.compile(r"[A-Za-z0-9+/=]*|(?:Proc-Type|DEK-Info|Comment|Content-Domain): .*")
BEFORE_A_KEY_LINE = " \t\r\n>|"
BARE_KEY_LINE = re.compile(r"(?<![A-Za-z0-9+/=])(?=[^A-Z\s]{0,63}[A-Z])(?=[^a-z\s]{0,63}[a-z])(?=[^0-9\s]{0,63}[0-9])"
                           r"[A-Za-z0-9+/]{64,76}(?![A-Za-z0-9+/])={0,2}")

_known: set[str] = set()
_known_lock = threading.Lock()


def is_secret_name(name: str) -> bool:
    return bool(SECRET_NAME.search(name or ""))


def without_spaces(text: str) -> str:
    return "".join(text.split())


def character_kinds(text: str) -> int:
    return sum((any(character.islower() for character in text), any(character.isupper() for character in text),
                any(character.isdigit() for character in text), any(not character.isalnum() for character in text)))


def looks_like_a_secret_value(value: str) -> bool:
    text = without_spaces(value or "")
    if len(text) < SHORTEST_SECRET or text.isdigit() or text.startswith(("/", "~")) or HOST_NAME.fullmatch(text):
        return False
    return character_kinds(text) >= KINDS_IN_A_SECRET or len(text) >= LONG_ONE_KIND_SECRET


def is_a_placeholder(text: str) -> bool:
    plain = text.casefold()
    return plain in PLACEHOLDER_VALUES or len(set(plain)) == 1


def could_be_a_named_secret(value: str) -> bool:
    text = without_spaces(value or "")
    if len(text) < SHORTEST_SECRET or text.startswith(("/", "~")) or "://" in text:
        return False
    return not HOST_NAME.fullmatch(text.casefold()) and not is_a_placeholder(text)


def written_forms(value: str) -> set[str]:
    return {value.strip(), without_spaces(value)}


def remember_values(values) -> None:
    kept = {form for value in values for form in written_forms(value)}
    kept |= {urllib.parse.quote(value, safe="") for value in kept}
    with _known_lock:
        _known.update(kept)


def remember(*values: str) -> None:
    remember_values(value for value in values if isinstance(value, str) and looks_like_a_secret_value(value))


def remember_named(values: dict) -> None:
    remember_values(value for name, value in values.items()
                    if is_secret_name(str(name)) and isinstance(value, str) and could_be_a_named_secret(value))


def remember_environment(environment=None) -> None:
    remember_named(dict(os.environ if environment is None else environment))


def forget_all() -> None:
    with _known_lock:
        _known.clear()


def without_known_values(text: str) -> str:
    with _known_lock:
        known = sorted(_known, key=len, reverse=True)
    for value in known:
        text = text.replace(value, MASK)
    return text


def holds_a_known_value(text: str) -> bool:
    folded = (text or "").casefold()
    with _known_lock:
        known = list(_known)
    return any(value.casefold() in folded for value in known if value)


def masked_header(match: re.Match) -> str:
    return f"{match.group(1)}{match.group(2)}{MASK}"


def masked_quoted_field(match: re.Match) -> str:
    quote, name, separator, value_quote = match.group(1), match.group(2), match.group(3), match.group(4)
    return f"{quote}{name}{quote}{separator}{value_quote}{MASK}"


def looks_like_a_token(value: str) -> bool:
    return any(character.isdigit() for character in value) or bool(LOWER_THEN_UPPER.match(value))


def masked_colon_field(match: re.Match) -> str:
    unquoted = match.group(4)
    if unquoted is not None and not looks_like_a_token(unquoted):
        return match.group(0)
    return f"{match.group(1)}{match.group(2)}{match.group(3) or ''}{MASK}"


def scrubbed(text) -> str:
    if not isinstance(text, str):
        text = str(text)
    text = without_known_values(text)
    text = KNOWN_SHAPES.sub(MASK, text)
    text = HEADER_VALUE.sub(masked_header, text)
    text = AUTH_SCHEME.sub(lambda match: f"{match.group(1)}{match.group(2)}{MASK}", text)
    text = QUOTED_FIELD.sub(masked_quoted_field, text)
    text = COLON_FIELD.sub(masked_colon_field, text)
    text = COOKIE_PAIR.sub(lambda match: f"{match.group(1)}{MASK}", text)
    text = ASSIGNED_FIELD.sub(lambda match: f"{match.group(1)}{match.group(2) or match.group(4)}{MASK}", text)
    text = URL_PASSWORD.sub(lambda match: f"{match.group(1)}{match.group(2)}:{MASK}@", text)
    return URL_TOKEN_USER.sub(lambda match: f"{match.group(1)}{MASK}@", text)


def masked_option_value(match: re.Match) -> str:
    value = match.group(2)
    is_a_plain_word = character_kinds(value) < KINDS_IN_A_SECRET and len(value) < LONG_ONE_KIND_SECRET
    return match.group(0) if is_a_plain_word else f"{match.group(1)}{MASK}"


def masked_sign_in_option(match: re.Match) -> str:
    is_an_account_number = match.group(2).isdigit()
    return match.group(0) if is_an_account_number else f"{match.group(1)}{MASK}"


def shortened_for_log(text: str) -> str:
    if len(text) <= MOST_LOGGED_CHARS:
        return text
    kept = WHOLE_WORDS.match(text, 0, MOST_LOGGED_CHARS).group(0)
    return f"{kept}{CUT_MARK}"


def scrubbed_for_log(text) -> str:
    text = scrubbed(shortened_for_log(text if isinstance(text, str) else str(text)))
    text = LISTED_FIELD.sub(lambda match: "{0}{1}{0}{2}{3}{4}".format(*match.groups(), MASK), text)
    text = ESCAPED_QUOTED_FIELD.sub(lambda match: "{0}{1}{0}{2}{0}{3}".format(*match.groups(), MASK), text)
    text = PERCENT_ASSIGNED_FIELD.sub(lambda match: f"{match.group(1)}{MASK}", text)
    text = URL_PASSWORD_WITH_SLASHES.sub(lambda match: f"{match.group(1)}{MASK}@", text)
    text = LINK_TOKEN.sub(lambda match: f"{match.group(1)}{MASK}", text)
    text = BARE_KEY_LINE.sub(MASK, text)
    text = QUOTED_OPTION_VALUE.sub(lambda match: f"{match.group(1)}{MASK}", text)
    text = OPTION_VALUE.sub(masked_option_value, text)
    return SIGN_IN_OPTION.sub(masked_sign_in_option, text)


def masked_home_address(match: re.Match) -> str:
    try:
        address = ipaddress.ip_address(match.group(0))
    except ValueError:
        return match.group(0)
    return match.group(0) if address.is_global else MASK


def masked_prose_secret(match: re.Match) -> str:
    if match.string.startswith(MASK, match.start(3)):
        return match.group(0)
    value = match.group(3)
    marks = value[len(value[:1] + value[1:].rstrip(MARKS_AFTER_A_WORD)):]
    return f"{match.group(1)}{match.group(2)}{MASK}{marks}"


def scrubbed_with_said_passwords(text) -> str:
    return PROSE_SECRET.sub(masked_prose_secret, scrubbed(text))


def scrubbed_for_sharing(text) -> str:
    text = scrubbed_with_said_passwords(text)
    text = EMAIL_ADDRESS.sub(MASK, text)
    text = IPV4_ADDRESS.sub(masked_home_address, text)
    return IPV6_ADDRESS.sub(masked_home_address, text)


def scrubbed_value(value):
    if isinstance(value, str):
        return scrubbed(value)
    if isinstance(value, dict):
        return {key: scrubbed_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrubbed_value(item) for item in value]
    return value


def error_text(error: BaseException) -> str:
    return scrubbed(str(error))


def hidden_line(record: logging.LogRecord, error: BaseException) -> str:
    return f"{record.levelname} {HIDDEN_LINE} ({record.filename}:{record.lineno}, {type(error).__name__})"


class ScrubbingFormatter(logging.Formatter):
    def __init__(self, inner: logging.Formatter | None = None):
        super().__init__()
        self.inner = inner or logging.Formatter()

    def format(self, record: logging.LogRecord) -> str:
        try:
            return scrubbed_for_log(self.inner.format(record))
        except Exception as error:  # noqa: BLE001
            return hidden_line(record, error)


def format_scrubbed(handler: logging.Handler, record: logging.LogRecord) -> str:
    formatter = handler.formatter
    return (formatter if isinstance(formatter, ScrubbingFormatter) else ScrubbingFormatter(formatter)).format(record)


def is_a_key_line(line: str) -> bool:
    return bool(KEY_LINE.fullmatch(line.strip(BEFORE_A_KEY_LINE)))


def leaves_a_key_open(line: str) -> bool:
    start = KEY_START.search(line, max(line.rfind("-----BEGIN "), 0))
    if not start:
        return False
    rest = line[start.end():].strip()
    return not rest or (len(rest) >= SHORTEST_KEY_LINE and is_a_key_line(rest))


class ScrubbedOutput:
    def __init__(self, stream):
        self.stream = stream
        self.waiting = ""
        self.key_lines_left = 0
        self.lock = threading.RLock()

    def __getattr__(self, name: str):
        return getattr(self.stream, name)

    def without_key_lines(self, line: str) -> str:
        if not self.key_lines_left:
            return line
        if is_a_key_line(line):
            self.key_lines_left -= 1
            return MASK if line.strip(BEFORE_A_KEY_LINE) else line
        self.key_lines_left = 0
        end = KEY_END.search(line)
        return f"{MASK}{line[end.end():]}" if end else line

    def checked(self, text: str) -> str:
        try:
            line = self.without_key_lines(text)
            if leaves_a_key_open(line):
                self.key_lines_left = MOST_KEY_LINES
            return scrubbed_for_log(line)
        except Exception as error:  # noqa: BLE001
            return f"{HIDDEN_LINE} ({type(error).__name__})"

    def write(self, text: str) -> int:
        with self.lock:
            *lines, self.waiting = (self.waiting + text).split("\n")
            if lines:
                self.stream.write("".join(f"{self.checked(line)}\n" for line in lines))
            if len(self.waiting) > MOST_LOGGED_CHARS:
                self.release()
        return len(text)

    def writelines(self, lines) -> None:
        for line in lines:
            self.write(line)

    def release(self) -> None:
        waiting, self.waiting = self.waiting, ""
        if waiting:
            self.stream.write(self.checked(waiting))

    def flush(self) -> None:
        with self.lock:
            self.release()
            self.stream.flush()


def scrub_log_handlers(logger: logging.Logger | None = None) -> None:
    for handler in (logger or logging.getLogger()).handlers:
        if not isinstance(handler.formatter, ScrubbingFormatter):
            handler.setFormatter(ScrubbingFormatter(handler.formatter))


def log_uncaught(kind, error, trace, thread_name: str = "") -> None:
    where = f" in thread {thread_name}" if thread_name else ""
    logging.getLogger("uncaught").critical("uncaught %s%s", kind.__name__, where, exc_info=(kind, error, trace))


def log_uncaught_in_thread(arguments) -> None:
    if arguments.exc_type is SystemExit:
        return
    name = arguments.thread.name if arguments.thread is not None else ""
    log_uncaught(arguments.exc_type, arguments.exc_value, arguments.exc_traceback, name)


def scrub_uncaught_tracebacks() -> None:
    sys.excepthook = log_uncaught
    threading.excepthook = log_uncaught_in_thread


def guard_logging(logger: logging.Logger | None = None) -> None:
    remember_environment()
    scrub_log_handlers(logger)
    scrub_uncaught_tracebacks()


def guarded_stream(stream):
    return stream if stream is None or isinstance(stream, ScrubbedOutput) else ScrubbedOutput(stream)


def guard_output() -> None:
    logging.Handler.format = format_scrubbed
    sys.stdout = guarded_stream(sys.stdout)
    sys.stderr = guarded_stream(sys.stderr)
