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
    r"\barty_dev_[A-Za-z0-9_-]{16,}",
    r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}",
    r"\bnpm_[A-Za-z0-9]{36}\b",
    r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}",
    r"\bya29\.[A-Za-z0-9_-]{20,}",
    r"(?<![A-Za-z0-9_:-])[0-9]{6,12}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])",
    r"(?<![A-Za-z0-9_.-])[MNO][A-Za-z0-9_-]{23,27}\.[A-Za-z0-9_-]{6,7}\.[A-Za-z0-9_-]{27,40}(?![A-Za-z0-9_-])",
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
)), re.DOTALL)
AUTH_SCHEME = re.compile(r"\b(bearer|basic)(:?\s+)(?:(?=[^\s\"',;]*\d)[A-Za-z0-9._~+/=-]{8,}|"
                         rf"(?=[A-Za-z0-9._~+/=-]{{{SHORTEST_BEARER_WITHOUT_DIGITS}}}){LOWER_THEN_UPPER_AHEAD}[A-Za-z0-9._~+/=-]+)",
                         re.IGNORECASE)
HEADER_VALUE = re.compile(rf"\b({HEADER_NAMES})([\"']?\s*:\s*[\"']?)([^\"'\r\n]+)", re.IGNORECASE)
QUOTED_FIELD = re.compile(rf"([\"'])({NAME_PREFIX}{FIELD_NAMES})\1(\s*:\s*)([\"'])(.+?)(?<!\\)\4", re.IGNORECASE)
COLON_FIELD = re.compile(rf"(?<![A-Za-z0-9_\"'-])({NAME_PREFIX}{FIELD_NAMES})(\s{{0,8}}:\s{{0,8}})"
                         rf"(?:([\"'])[^\"'\r\n]{{1,{LONGEST_QUOTED_SECRET}}}\3|({TOKEN_CHARACTER}{{{SHORTEST_SECRET},}}))",
                         re.IGNORECASE)
COOKIE_PAIR = re.compile(r"(?<![A-Za-z0-9_-])((?:set-)?cookie\s+[A-Za-z0-9_.-]{1,64}=)([^\s;,\"']+)", re.IGNORECASE)
ASSIGNED_FIELD = re.compile(rf"(?<![A-Za-z0-9_-])({NAME_PREFIX}{ASSIGNED_NAMES})(=[\"']?)([^\s&\"'<>,;)]+)",
                            re.IGNORECASE)
URL_PASSWORD = re.compile(r"(?<![a-z0-9+.-])([a-z][a-z0-9+.-]{0,31}://)([^/\s:@]*):([^/\s@]+)@", re.IGNORECASE)
PROSE_SECRET = re.compile(r"\b(pass(?:word|code|phrase))(\s+is\s+|\s*:\s*)([^\s]+?)(?=[.,;:!?)\]\"']*(?:\s|$))",
                          re.IGNORECASE)
EMAIL_ADDRESS = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
IPV4_ADDRESS = re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?!\.?[0-9])")
IPV6_ADDRESS = re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![0-9A-Za-z:])")
URL_TOKEN_USER = re.compile(r"(?<![a-z0-9+.-])([a-z][a-z0-9+.-]{0,31}://)([A-Za-z0-9._~-]{20,})@", re.IGNORECASE)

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
    return f"{quote}{name}{quote}{separator}{value_quote}{MASK}{value_quote}"


def looks_like_a_token(value: str) -> bool:
    return any(character.isdigit() for character in value) or bool(LOWER_THEN_UPPER.match(value))


def masked_colon_field(match: re.Match) -> str:
    unquoted = match.group(4)
    if unquoted is not None and not looks_like_a_token(unquoted):
        return match.group(0)
    value_quote = match.group(3) or ""
    return f"{match.group(1)}{match.group(2)}{value_quote}{MASK}{value_quote}"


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
    text = ASSIGNED_FIELD.sub(lambda match: f"{match.group(1)}{match.group(2)}{MASK}", text)
    text = URL_PASSWORD.sub(lambda match: f"{match.group(1)}{match.group(2)}:{MASK}@", text)
    return URL_TOKEN_USER.sub(lambda match: f"{match.group(1)}{MASK}@", text)


def masked_home_address(match: re.Match) -> str:
    try:
        address = ipaddress.ip_address(match.group(0))
    except ValueError:
        return match.group(0)
    return match.group(0) if address.is_global else MASK


def masked_prose_secret(match: re.Match) -> str:
    if match.string.startswith(MASK, match.start(3)):
        return match.group(0)
    return f"{match.group(1)}{match.group(2)}{MASK}"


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


class ScrubbingFormatter(logging.Formatter):
    def __init__(self, inner: logging.Formatter | None = None):
        super().__init__()
        self.inner = inner or logging.Formatter()

    def format(self, record: logging.LogRecord) -> str:
        return scrubbed(self.inner.format(record))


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
