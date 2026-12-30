import contextlib
import contextvars
import functools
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

PRIVATE_KEY_SHAPE = r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----(?:(?!-----BEGIN ).)*?(?:-----END [A-Z ]{0,40}PRIVATE KEY-----|(?=-----BEGIN )|\Z)"
TOKEN_SHAPES = "|".join((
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
))
TOKENS = re.compile(TOKEN_SHAPES, re.ASCII)
MAY_HOLD_A_TOKEN = re.compile(r"[^\s\"'<>,;]{12,}", re.ASCII)
KNOWN_SHAPES = re.compile(f"{PRIVATE_KEY_SHAPE}|{TOKEN_SHAPES}", re.DOTALL | re.ASCII)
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
NOT_A_PASSWORD = frozenset((
    "a", "all", "already", "also", "always", "an", "and", "asked", "at", "bad", "being", "blank", "case", "case-sensitive", "changed", "correct",
    "empty", "encrypted", "expired", "for", "good", "hashed", "in", "incorrect", "invalid", "it", "kept", "missing", "my", "needed", "never",
    "no", "not", "now", "ok", "okay", "old", "on", "only", "optional", "really", "required", "reset", "right", "safe", "saved", "set", "still",
    "stored", "strong", "that", "the", "this", "to", "too", "under", "unknown", "valid", "very", "weak", "what", "working", "wrong", "your"))
SAID_PIN = re.compile(r"\b(pin(?: ?(?:code|number))?)(\s{1,8}is\s{1,8}|\s{0,8}[:=]\s{0,8})\d{4,8}\b", re.IGNORECASE)
CARD_NUMBER = re.compile(r"(?<![\w.-])(?:3[47]\d\d(?P<amex>[ -]?)\d{6}(?P=amex)\d{5}|3[0689]\d\d(?P<diners>[ -]?)\d{6}(?P=diners)\d{4}"
                         r"|(?:4\d|5[1-5]|2[2-7]|35|6\d)\d\d(?P<gap>[ -]?)\d{4}(?P=gap)\d{4}(?P=gap)\d{4})(?![\w-]|[.,]\d)", re.ASCII)
IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d\d(?P<gap> ?)[A-Z0-9]{4}(?:(?P=gap)[A-Z0-9]{4}){1,6}(?:(?P=gap)[A-Z0-9]{1,4})?(?![A-Za-z0-9])",
                  re.IGNORECASE)
IBAN_COUNTRY_AND_CHECK = 4
IBAN_DIVISOR = 97
FEWEST_IBAN_CHARACTERS = 15
ACCOUNT_NUMBER = re.compile(
    r"\b(?:(?P<code>cvv2?|cvc2?|security[ _-]?code|sort[ _-]?code)|(?P<named>(?:account|acct|a/c|routing|card)[ _-]?(?:number|num|no\.?))"
    r"|(?P<bare>account|acct|a/c))(?P<gap>[\"']?(?:\s{1,8}is\s{1,8}|\s{0,8}[:=]\s{0,8}|\s{1,8})[\"']?)(?!(?:19|20)\d\d-\d\d-\d\d(?!\d)|\d\d-\d\d-(?:19|20)\d\d(?!\d))"
    r"(?P<number>\d(?:[ -]?\d){2,18})(?!\w)",
    re.IGNORECASE)
FEWEST_ACCOUNT_DIGITS = {"code": 3, "named": 6, "bare": 8}
MOST_JUDGED_CHARS = 300
FEWEST_CHARS_OF_A_KEY = 40
FEWEST_CHARS_OF_A_PASSWORD = 6
FEWEST_CHARS_OF_A_RANDOM_VALUE = 12
FEWEST_LETTERS_OF_A_RANDOM_VALUE = 4
FEWEST_CHARS_OF_RANDOM_HEX = 20
MOST_CHARS_A_PIECE_OF_RANDOM = 3
MOST_KINDS_OF_CHARACTER_IN_A_FILLER = 3
MOST_DIGITS_AFTER_A_NAME = 2
PASSWORD_NAMES = r"(?:pass(?:word|wd|code|phrase)|pwd|secret)"
NAMED_VALUE = re.compile(
    rf"(?<![A-Za-z0-9_-])(?P<name>-{{0,2}}{NAME_PREFIX}(?:{PASSWORD_NAMES}|{ASSIGNED_NAMES}|(?P<scheme>bearer|basic)(?=\s)))"
    rf"(?P<gap>\s{{1,8}}is\s{{1,8}}|(?(scheme)\s{{1,8}}|[\"'`*_\\]{{0,4}}(?:\s{{0,3}}:\s{{0,3}}[A-Za-z][\w.\[\]| ]{{0,40}}?(?==))?\s{{0,8}}[:=]{{1,3}}>?\s{{0,8}}))"
    r"[*_`]{0,3}\s{0,8}[*_`]{0,3}(?:(?:bearer|basic|token)\s{1,8})?"
    r"(?:\\{1,3}[\"'](?P<escaped>[^\\\"'\n]*)|[bfru]{0,2}(?P<quote>[\"'])(?P<quoted>(?:\\[^\n]|(?!(?P=quote))[^\\\n])*)|(?P<bare>[^\s\"',;`]+))",
    re.IGNORECASE)
PARTS_OF_NAMES = ("key", "pass", "pwd", "secret", "token", "sig", "sid", "session", "credential", "auth", "bearer", "basic")
PART_OF_A_NAME = re.compile("|".join(PARTS_OF_NAMES), re.IGNORECASE)
TEXTS_READ_AGAIN = 4
NAME_CHARACTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
IS_A_PASSWORD_NAME = re.compile(rf"{PASSWORD_NAMES}\Z", re.IGNORECASE)
IS_A_LOOSE_NAME = re.compile(r"(?:\A|[_-])(?:key|pass|sig|sid|auth|authorization|basic)\Z", re.IGNORECASE)
IS_A_NAMED_KEY = re.compile(r"(?:api|access|secret|private)[_-]?key\Z", re.IGNORECASE)
SETTING_LINE_START = re.compile(r"(?:\A|\n)[ \t]*(?:export[ \t]+)?\Z")
COOKIE_LINE = re.compile(r"\b(?:set-)?cookie[\"']?[ \t]{0,8}:[ \t]{0,8}[\"']?(?P<value>[^\"'\n]+)", re.IGNORECASE)
COOKIE_PARTS = re.compile(r"[=;,\s]+")
STANDS_FOR_A_VALUE = re.compile(r"\$[\w{(]|[<{\[(%/~]|\.{1,2}/|[^\s]*://")
CALLS_OR_LOOKS_UP = re.compile(r"[A-Za-z_][\w.]*[(\[{]")
DOTTED_NAME = re.compile(r"[A-Za-z_][A-Za-z_]*(?:\.[A-Za-z_]\w*)+")
FILE_NAME = re.compile(r"[\w.-]+\.(?:pem|key|crt|p12|json|ya?ml|toml|env|txt|md|py|js|ts|sh)|id_(?:rsa|dsa|ecdsa|ed25519)(?:\.pub)?", re.IGNORECASE)
STARTS_WITH_A_DATE = re.compile(r"(?:19|20)\d\d-\d\d-\d\d(?!\d)")
TYPE_WITH_DIGITS = re.compile(r"(?:u?int|float|bytes|str|string|varchar|char|sha|md|utf|base|aes|rsa|ed|es|hs|rs|ps|uuid|v|argon|oauth)"
                              r"[-_]?\d{1,5}(?:[-_]?(?:array|id|url|hex|gcm|cbc|ctr|[a-z]))?", re.IGNORECASE)
WORD_PIECE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+|\d+")
FILLER_MARKS = ("example", "placeholder", "changeme", "replace", "your", "xxxx", "****", "dummy", "redacted", "goes-here", "goes_here", "...", "\u2026",
                "1234567890", "abcdefgh")
COUNTING = ("1234567890", "0987654321")
WORDS_IN_CODE = frozenset("""
a abc access account admin any api app args arg array auth author bar basic baz bearer body bool boolean buffer byte bytes char client code config
const context cookie cred credential credentials creds current data db default demo dict empty enabled encrypted entry env environ environment error
false field file float foo form func function get hash hashed header headers host http id in info input int integer item json key keys kwargs label
list local login map me message mock model my name new nil none not null num number object old option optional options or os param params pass passcode
passphrase password passwd path payload plain private process props public pw pwd query raw read record ref remote request req required res response
result row sample secret secrets self server session set setting settings sid sig signature some src state static str string struct sub super target
temp test text the this tmp to token tokens true type undefined uint update url user username users util value values var varchar void with yes
""".split())
WORDS_IN_A_SENTENCE = NOT_A_PASSWORD | frozenset((
    "are", "be", "before", "by", "can", "cannot", "characters", "do", "does", "enter", "field", "from", "has", "have", "if", "least", "letters", "long",
    "must", "of", "or", "password", "please", "should", "than", "was", "when", "will", "with", "you"))
KEY_TEXT_MARK = r"<[^<>]{0,200}>|&(?:#x?[0-9A-Fa-f]{1,6}|[a-z]{2,8});|%(?:25)*[0-9A-Fa-f]{2}|\\+(?:u[0-9A-Fa-f]{4}|[nrt])?"
UNFINISHED_MARK = r"(?:<[^<>]{0,200}|&[#\w]{0,8}|%[0-9A-Fa-f]{0,9}|\\+(?:u[0-9A-Fa-f]{0,3})?)\Z"
BETWEEN_LETTERS = rf"(?:{KEY_TEXT_MARK}|[^A-Za-z/=<&%\\]){{0,40}}"
MORE_CAPITALS = rf"(?:{BETWEEN_LETTERS}[A-Z]){{0,20}}"


def spelled(word: str) -> str:
    return BETWEEN_LETTERS.join(word)


def first_letters_of(word: str, then: str) -> str:
    return f"{word[0]}(?:{BETWEEN_LETTERS}{first_letters_of(word[1:], then)})?" if len(word) > 1 else f"{word}{then}"


PRIVATE_KEY_LINE_ENDS = rf"{MORE_CAPITALS}?{BETWEEN_LETTERS}{spelled('PRIVATEKEY')}"
KEY_BLOCK_START = re.compile(rf"{spelled('BEGIN')}{PRIVATE_KEY_LINE_ENDS}")
KEY_BLOCK_STARTING = re.compile(rf"{first_letters_of('BEGIN', MORE_CAPITALS)}{BETWEEN_LETTERS}(?:{UNFINISHED_MARK})?\Z")
MOST_CHARS_OF_A_STARTING_LINE = 600
KEY_LINE_DASHES = 5
KEY_BLOCK_TAIL = " BLOCK-----"
KEY_BLOCK_PART = re.compile(
    rf"(?P<last>{spelled('END')}{PRIVATE_KEY_LINE_ENDS}(?: BLOCK)?-{{0,5}})|(?P<another>{KEY_BLOCK_START.pattern})|(?P<unfinished>{UNFINISHED_MARK})"
    r"|Proc-Type: ?\d,[A-Z]+|DEK-Info: ?[A-Z0-9-]+,[0-9A-Fa-f]+"
    r"|(?:Proc-Type|DEK-Info|Comment|Version|Hash|Charset|MessageID|Content-Domain)\b(?::(?:(?!\\[nr]|[<%&|]|[A-Za-z0-9+/=]{24})[^\n]){0,80})?"
    rf"|(?P<word>(?:[A-Za-z0-9+/=]|%(?:25)*(?:2[BbFf]|3[Dd])|\\+/)+)|{KEY_TEXT_MARK}")
WORD_OF_TALK = re.compile(r"[A-Z][a-z]{1,14}|[a-z]{2,15}")
WORDS_BEFORE_IT_IS_TALK = 2
WORDS_AFTER_A_KEY = 6
MOST_CHARS_BEFORE_THE_KEY = 150
MOST_CHARS_WITHOUT_A_KEY = 1500
MARKS_INSIDE_A_KEY = re.compile(r"[*`~\u00ad\u200b-\u200d\u2060\ufeff]|\\(?=[_*.-])")
SPACED_OUT = re.compile(r"(?<!\S)(?![aAI] )(?:\S ){11,}\S(?!\S)")
SPACED_OUT_AT_THE_END = re.compile(r"(?<!\S)(?![aAI](?: |\Z))\S(?: \S)* ?\Z")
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
COMMIT_MARK = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
COMMIT_LINE = re.compile(r"(?:[-*] )?[0-9a-f]{7,64}(?: .*)?")
BARE_KEY_LINE = re.compile(r"(?<![A-Za-z0-9+/=])(?=[^A-Z\s]{0,63}[A-Z])(?=[^a-z\s]{0,63}[a-z])(?=[^0-9\s]{0,63}[0-9])"
                           r"[A-Za-z0-9+/]{64,76}(?![A-Za-z0-9+/])={0,2}")

_known: set[str] = set()
_folded: dict[str, str] = {}
_known_lock = threading.Lock()
_owners_words: contextvars.ContextVar = contextvars.ContextVar("owners_words", default="")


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
        _folded.update((value, value.casefold()) for value in kept if value)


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
        _folded.clear()


def without_known_values(text: str) -> str:
    with _known_lock:
        known = sorted(_known, key=len, reverse=True)
    for value in known:
        text = text.replace(value, MASK)
    return text


PLAIN_KEY = re.compile(r"[A-Za-z0-9_+/=:.-]+")


def merged(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    joined = []
    for start, end in sorted(spans):
        if joined and start < joined[-1][1]:
            joined[-1] = (joined[-1][0], max(end, joined[-1][1]))
        else:
            joined.append((start, end))
    return joined


def with_spans_replaced(text: str, spans: list[tuple[int, int]], mark: str) -> str:
    pieces, position = [], 0
    for start, end in spans:
        pieces += [text[position:start], mark]
        position = end
    return "".join([*pieces, text[position:]])


def is_a_filler(text: str) -> bool:
    plain = text.casefold()
    characters = {character for character in plain if character.isalnum()}
    return (any(mark in plain for mark in FILLER_MARKS) or len(characters) <= MOST_KINDS_OF_CHARACTER_IN_A_FILLER
            or any(counting.startswith(plain) for counting in COUNTING))


def is_a_word_of_code(piece: str) -> bool:
    is_a_small_number = piece.isdigit() and (len(piece) <= MOST_DIGITS_AFTER_A_NAME or any(counting.startswith(piece) for counting in COUNTING))
    return is_a_small_number or piece.casefold() in WORDS_IN_CODE


def names_something_in_code(value: str) -> bool:
    return (bool(TYPE_WITH_DIGITS.fullmatch(value) or DOTTED_NAME.fullmatch(value) or FILE_NAME.fullmatch(value) or HOST_NAME.fullmatch(value.casefold()))
            or is_a_placeholder(value) or all(map(is_a_word_of_code, WORD_PIECE.findall(value))))


def looks_random(value: str) -> bool:
    plain = "".join(character for character in value if character.isascii() and character.isalnum())
    letters = sum(character.isalpha() for character in plain)
    if len(plain) < FEWEST_CHARS_OF_A_RANDOM_VALUE or letters < FEWEST_LETTERS_OF_A_RANDOM_VALUE:
        return False
    has_every_kind = letters < len(plain) and plain.upper() != plain != plain.lower()
    is_long_hex = len(plain) >= FEWEST_CHARS_OF_RANDOM_HEX and letters < len(plain) and all(character in "0123456789abcdefABCDEF" for character in plain)
    return (len(plain) < MOST_CHARS_A_PIECE_OF_RANDOM * len(WORD_PIECE.findall(plain)) or is_long_hex
            or has_every_kind and len(plain) >= FEWEST_CHARS_OF_RANDOM_HEX)


def is_a_phrase_to_keep_secret(value: str) -> bool:
    words = {word.strip(MARKS_AFTER_A_WORD).casefold() for word in value.split()}
    return len(value) >= SHORTEST_SECRET and words.isdisjoint(WORDS_IN_A_SENTENCE)


def is_a_real_password(value: str, is_written_out: bool) -> bool:
    if value.isdigit() or " " in value:
        return value.isdigit() or is_written_out and is_a_phrase_to_keep_secret(value)
    has_a_digit = any(character.isdigit() for character in value)
    return any(character.isalpha() for character in value) and (has_a_digit or is_written_out) or looks_random(value)


def is_a_real_value(name: str, value: str, is_written_out: bool, is_said: bool = False) -> bool:
    value = value[:MOST_JUDGED_CHARS].strip()
    if (len(value) < FEWEST_CHARS_OF_A_PASSWORD or STANDS_FOR_A_VALUE.match(value) or STARTS_WITH_A_DATE.match(value) or is_a_filler(value)
            or not is_written_out and CALLS_OR_LOOKS_UP.match(value) or names_something_in_code(value)):
        return False
    if IS_A_PASSWORD_NAME.search(name):
        return is_a_real_password(value, is_written_out)
    if is_said or " " in value or IS_A_LOOSE_NAME.search(name) and not IS_A_NAMED_KEY.search(name):
        return looks_random(value)
    has_letters_and_digits = any(map(str.isdigit, value)) and any(map(str.isalpha, value))
    return has_letters_and_digits and len(value) >= SHORTEST_SECRET or looks_random(value)


def is_said_in_a_sentence(match: re.Match) -> bool:
    return match["scheme"] is None and "=" not in match["gap"] and ":" not in match["gap"]


def named_value(match: re.Match, and_inline: bool = False) -> tuple[int, int, bool]:
    kind = next(kind for kind in ("escaped", "quoted", "bare") if match[kind] is not None)
    value, name = match[kind], match["name"]
    if kind == "bare":
        value = value.partition("&")[0] if "=" in match["gap"] else value
        value = value[:1] + value[1:].rstrip(MARKS_AFTER_A_WORD + "}*`")
    is_a_setting = name.isupper() and match["gap"] == "=" and (and_inline or bool(SETTING_LINE_START.search(match.string, 0, match.start())))
    start = match.start(kind)
    return start, start + len(value), is_a_real_value(name, value, kind != "bare" or is_a_setting, is_said_in_a_sentence(match))


def cookie_value(match: re.Match) -> tuple[int, int, bool]:
    parts = COOKIE_PARTS.split(match["value"][:MOST_JUDGED_CHARS])
    return *match.span("value"), any(is_a_real_value("token", part, False) for part in parts)


def start_of_the_name(text: str, position: int, reached: int) -> int:
    while position > reached and text[position - 1] in NAME_CHARACTERS:
        position -= 1
    return position


@functools.lru_cache(maxsize=TEXTS_READ_AGAIN)
def matches_at_names(text: str) -> tuple[re.Match, ...]:
    folded, found, reached = text.casefold(), [], 0
    if not any(part in folded for part in PARTS_OF_NAMES):
        return ()
    for part in PART_OF_A_NAME.finditer(text):
        if part.start() < reached:
            continue
        match = NAMED_VALUE.match(text, start_of_the_name(text, part.start(), reached))
        reached = match.end() if match else part.end()
        found += [match] if match else []
    return tuple(found)


def named_values(text: str, and_said: bool = False, and_inline: bool = False) -> list[tuple[int, int, int, bool]]:
    found = [(match.end(), *named_value(match, and_inline)) for match in matches_at_names(text) if and_said or not is_said_in_a_sentence(match)]
    if "cookie" not in text.casefold():
        return found
    return found + [(match.end(), *cookie_value(match)) for match in COOKIE_LINE.finditer(text)]


def address_spans(text: str) -> list[tuple[int, int]]:
    if "://" not in text:
        return []
    passwords = [match.span(3) for match in URL_PASSWORD.finditer(text) if is_a_real_value("password", match[3], True)]
    return passwords + [match.span(2) for match in URL_TOKEN_USER.finditer(text) if looks_random(match[2]) and not is_a_filler(match[2])]


def is_a_real_key(body: str) -> bool:
    return (len(body) >= FEWEST_CHARS_OF_A_KEY and any(map(str.isupper, body)) and any(map(str.islower, body)) and any(map(str.isdigit, body))
            and len(body) < MOST_CHARS_A_PIECE_OF_RANDOM * len(WORD_PIECE.findall(body)) and not is_a_filler(body))


def may_be_the_end_of_a_last_line(line: str, after: str) -> bool:
    dashes = len(line) - len(line.rstrip("-"))
    return not after and dashes < KEY_LINE_DASHES or not dashes and bool(after) and KEY_BLOCK_TAIL.startswith(after)


class KeyBlock:
    def __init__(self, text: str, start: int, body_start: int):
        self.text, self.start, self.end = text, start, body_start
        self.opened_at = start
        self.body = ""
        self.talk: list[int] = []
        self.piece_length = 0
        self.is_surely_real = False
        self.is_open = self.read(body_start)

    def is_real(self) -> bool:
        return self.is_surely_real or is_a_real_key(self.body)

    def read(self, position: int) -> bool:
        for part in KEY_BLOCK_PART.finditer(self.text, position):
            if part["last"]:
                self.end = part.end()
                return may_be_the_end_of_a_last_line(part["last"], self.text[self.end:])
            if part["another"]:
                return False
            if part["unfinished"] is not None:
                break
            if part["word"] and self.is_over_after(part["word"], part.start(), part.end()):
                return False
        return bool(self.body) or len(self.talk) < WORDS_BEFORE_IT_IS_TALK

    def is_over_after(self, word: str, start: int, end: int) -> bool:
        is_cut = end == len(self.text)
        if is_cut and not self.body and len(self.talk) >= WORDS_BEFORE_IT_IS_TALK:
            self.start, self.body = start, word
            return False
        if WORD_OF_TALK.fullmatch(word):
            if not is_cut:
                self.talk.append(len(word))
            return bool(self.body) and len(self.talk) >= WORDS_AFTER_A_KEY and set(self.talk) != {self.piece_length}
        if self.talk and (len(word) == 1 or word.isdigit()) or not self.body and word in "aAI":
            return False
        return self.is_over_with_a_piece(word, start, end)

    def is_over_with_a_piece(self, word: str, start: int, end: int) -> bool:
        if not self.body and len(self.talk) >= WORDS_BEFORE_IT_IS_TALK:
            if start - self.opened_at > MOST_CHARS_BEFORE_THE_KEY:
                return True
            self.start = start
        self.talk, self.piece_length, self.end = [], len(word), end
        if len(self.body) < MOST_JUDGED_CHARS:
            self.body += word
        if len(self.body) < MOST_JUDGED_CHARS and end - self.start <= MOST_CHARS_WITHOUT_A_KEY:
            return False
        self.is_surely_real = self.is_real()
        return not self.is_surely_real


def with_the_dashes_before(text: str, start: int) -> int:
    before = text[max(0, start - KEY_LINE_DASHES):start]
    return start - (len(before) - len(before.rstrip("-")))


def key_blocks(text: str) -> list[KeyBlock]:
    return [KeyBlock(text, with_the_dashes_before(text, match.start()), match.end()) for match in KEY_BLOCK_START.finditer(text)]


def spans_of_stored_values(text: str) -> list[tuple[int, int]]:
    with _known_lock:
        known = list(_folded.items())
    folded = text.casefold()
    return [found.span() for value, plain in known if plain in folded for found in re.finditer(re.escape(value), text, re.IGNORECASE)]


def spans_of_known_shapes(text: str) -> list[tuple[int, int]]:
    tokens = [found for run in MAY_HOLD_A_TOKEN.finditer(text) for found in TOKENS.finditer(text, *run.span())]
    return spans_of_stored_values(text) + [found.span() for found in tokens if not is_a_filler(found.group())]


def without_marks_inside(text: str) -> tuple[str, list[int]]:
    left_out = {place for match in MARKS_INSIDE_A_KEY.finditer(text) for place in range(*match.span())}
    left_out |= {place for match in SPACED_OUT.finditer(text) for place in range(*match.span()) if text[place] == " "}
    if not left_out:
        return "", []
    places = [place for place in range(len(text)) if place not in left_out]
    return "".join(text[place] for place in places), places


def spans_split_by_marks(text: str) -> list[tuple[int, int]]:
    joined, places = without_marks_inside(text)
    if not joined:
        return []
    return [(places[start], places[end - 1] + 1) for start, end in spans_of_known_shapes(joined)]


def spans_of_keys(text: str) -> list[tuple[int, int]]:
    blocks = [(block.start, block.end) for block in key_blocks(text) if block.is_real()]
    return merged([*spans_of_known_shapes(text), *spans_split_by_marks(text), *blocks])


def real_secret_spans(text: str, and_said: bool = False, and_inline: bool = False) -> list[tuple[int, int]]:
    named = [(start, end) for _, start, end, is_real in named_values(text, and_said, and_inline) if is_real]
    return merged([*spans_of_keys(text), *named, *address_spans(text)])


def holds_a_stored_value(text: str) -> bool:
    return holds_a_known_value(text) or holds_a_known_value(without_marks_inside(text)[0])


@contextlib.contextmanager
def may_show(owners_words: list[str]):
    token = _owners_words.set("\n".join(owners_words))
    try:
        yield
    finally:
        _owners_words.reset(token)


def is_the_owners_to_see(value: str) -> bool:
    return value in _owners_words.get() and not holds_a_stored_value(value)


def start_of_an_open_key(text: str) -> int:
    starts = [block.start for block in key_blocks(text) if block.is_open]
    starting = KEY_BLOCK_STARTING.search(text, max(0, len(text) - MOST_CHARS_OF_A_STARTING_LINE))
    return min([*starts, with_the_dashes_before(text, starting.start() if starting else len(text))])


def may_end_letter_by_letter(text: str) -> bool:
    end = text[-3:].removesuffix(" ")[-2:]
    return bool(end) and not end[-1].isspace() and (len(end) == 1 or end[0].isspace())


def start_of_an_open_secret(text: str) -> int:
    before = max(0, len(text) - 2 * MOST_JUDGED_CHARS)
    tail = text[before:]
    starts = [start_of_an_open_key(text), *(before + match.start() for match in [may_end_letter_by_letter(tail) and SPACED_OUT_AT_THE_END.search(tail)] if match)]
    starts += [before + start for reached, start, _, _ in named_values(tail) if reached == len(tail) and reached - start < MOST_JUDGED_CHARS]
    return min(starts)


def scrubbed_for_the_owner(text) -> str:
    text = text if isinstance(text, str) else str(text)
    spans = [(start, end) for start, end in real_secret_spans(text, and_said=True) if not is_the_owners_to_see(text[start:end])]
    text = without_money_numbers(with_spans_replaced(text, spans, MASK), is_the_owners_to_see)
    return SAID_PIN.sub(masked_pin_for_the_owner, text)


def masked_pin_for_the_owner(match: re.Match) -> str:
    digits = digits_of(match.group(0))
    return match.group(0) if is_a_filler(digits) or is_the_owners_to_see(digits) else f"{match.group(1)}{match.group(2)}{MASK}"


def start_of_a_known_value_at_the_end(text: str) -> int:
    with _known_lock:
        spaced = [plain for value, plain in _folded.items() if not PLAIN_KEY.fullmatch(value)]
    folded = text.casefold()
    longest = max((length for value in spaced for length in range(1, len(value)) if folded.endswith(value[:length])), default=0)
    return len(text) - longest


def begins_a_known_value(word: str) -> bool:
    with _known_lock:
        return any(plain.startswith(word.casefold()) for plain in _folded.values())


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


def digits_of(text: str) -> str:
    return "".join(character for character in text if character.isdigit())


def passes_the_check_digit(digits: str) -> bool:
    total = 0
    for position, digit in enumerate(reversed(digits)):
        value = int(digit) * (2 if position % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def is_an_iban(text: str) -> bool:
    plain = without_spaces(text)
    if len(plain) < FEWEST_IBAN_CHARACTERS or not plain.isascii():
        return False
    moved = plain[IBAN_COUNTRY_AND_CHECK:] + plain[:IBAN_COUNTRY_AND_CHECK]
    return int("".join(str(int(character, 36)) for character in moved)) % IBAN_DIVISOR == 1


def masked_card(match: re.Match) -> str:
    return MASK if passes_the_check_digit(digits_of(match.group(0))) else match.group(0)


def masked_iban(match: re.Match) -> str:
    groups = match.group(0).split(" ")
    for count in range(len(groups), 0, -1):
        if is_an_iban(" ".join(groups[:count])):
            return " ".join([MASK, *groups[count:]])
    return match.group(0)


def masked_account(match: re.Match) -> str:
    kind = next(kind for kind in FEWEST_ACCOUNT_DIGITS if match[kind])
    if len(digits_of(match["number"])) < FEWEST_ACCOUNT_DIGITS[kind]:
        return match.group(0)
    return f"{match[kind]}{match['gap']}{MASK}"


def never(value: str) -> bool:
    return False


def without_money_numbers(text: str, may_stay=never) -> str:
    def unless_it_may_stay(masked):
        return lambda match: match.group(0) if may_stay(match.groupdict().get("number") or match.group(0)) else masked(match)
    for pattern, masked in ((CARD_NUMBER, masked_card), (IBAN, masked_iban), (ACCOUNT_NUMBER, masked_account)):
        text = pattern.sub(unless_it_may_stay(masked), text)
    return text


def is_named_before_commits(text: str) -> bool:
    if not KEY_START.match(text) or KEY_END.search(text):
        return False
    first = next((line for line in text.splitlines()[1:] if line.strip()), "")
    return bool(COMMIT_LINE.fullmatch(first.strip())) and not any(block.is_real() for block in key_blocks(text))


def masked_shape(match: re.Match) -> str:
    text = match.group(0)
    return f"{MASK}{KNOWN_SHAPES.sub(masked_shape, KEY_START.sub('', text, count=1))}" if is_named_before_commits(text) else MASK


def without_keys(text) -> str:
    if not isinstance(text, str):
        text = str(text)
    text = without_known_values(text)
    text = KNOWN_SHAPES.sub(masked_shape, text)
    text = HEADER_VALUE.sub(masked_header, text)
    text = AUTH_SCHEME.sub(lambda match: f"{match.group(1)}{match.group(2)}{MASK}", text)
    text = QUOTED_FIELD.sub(masked_quoted_field, text)
    text = COLON_FIELD.sub(masked_colon_field, text)
    text = COOKIE_PAIR.sub(lambda match: f"{match.group(1)}{MASK}", text)
    text = ASSIGNED_FIELD.sub(lambda match: f"{match.group(1)}{match.group(2) or match.group(4)}{MASK}", text)
    text = URL_PASSWORD.sub(lambda match: f"{match.group(1)}{match.group(2)}:{MASK}@", text)
    return URL_TOKEN_USER.sub(lambda match: f"{match.group(1)}{MASK}@", text)


def scrubbed(text) -> str:
    return without_money_numbers(without_keys(text))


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


def masked_said_password(match: re.Match) -> str:
    said = match.group(3).strip(MARKS_AFTER_A_WORD).casefold()
    return match.group(0) if not said or said in NOT_A_PASSWORD else masked_prose_secret(match)


def scrubbed_for_saving(text) -> str:
    text = PROSE_SECRET.sub(masked_said_password, scrubbed(text))
    return SAID_PIN.sub(lambda match: f"{match.group(1)}{match.group(2)}{MASK}", text)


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
    plain = line.strip(BEFORE_A_KEY_LINE)
    return bool(KEY_LINE.fullmatch(plain)) and not COMMIT_MARK.fullmatch(plain)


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
