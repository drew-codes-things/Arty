import base64
import binascii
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
from collections.abc import Callable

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
LOWER_BEFORE_UPPER = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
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
FEWEST_CHARS_OF_A_SET_WORD = 4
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
passwort kennwort wachtwoord contrase contrasena mot de passe motdepasse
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

OWN_NAMES = r"(?:[A-Za-z0-9]{0,40}(?:password|passwd|passphrase|token|secret)|pre[_-]?shared[_-]?key|psk|(?-i:[A-Za-z0-9]{0,40}[a-z0-9]Key))"
NAME_WITH_PASS = r"[A-Za-z0-9]{1,40}(?:[_-][A-Za-z0-9]{1,40}){0,4}[_-]pass"
PASSWORD_ELSEWHERE = r"(?:passwort|kennwort|wachtwoord|contrase(?:\u00f1|n)a|mot[ _-]de[ _-]passe|mdp)"
QUOTED_OR_BARE = r"(?:\\{0,3}\"(?P<double>[^\"\\\n]{1,512})|\\{0,3}'(?P<single>[^'\\\n]{1,512})|(?P<bare>[^\s\"'`,;|&<>]{1,512}))"
JOINED_NAME = re.compile(rf"(?<![A-Za-z0-9_-])(?P<name>{NAME_PREFIX}{OWN_NAMES}|{NAME_WITH_PASS})[\"'`\\]{{0,4}}(?P<gap>\s{{0,8}}[:=]\s{{0,8}}){QUOTED_OR_BARE}", re.IGNORECASE)
MARK_OF_A_PAIR = r"[\"'\\]{0,4}"
ENTRY_NAME = rf"(?<![\w-])(?:name|key|header){MARK_OF_A_PAIR}\s{{0,8}}[:=]\s{{0,8}}{MARK_OF_A_PAIR}(?P<name>[A-Za-z][\w.-]{{1,80}}){MARK_OF_A_PAIR}(?=[\s,}}/])"
ENTRY_VALUE = rf"(?<![\w-])value{MARK_OF_A_PAIR}\s{{0,8}}[:=]\s{{0,8}}{QUOTED_OR_BARE}"
INSIDE_ONE_ENTRY = r"(?:(?!\b(?:name|key|header|value)\b)[^{}]){0,200}"
NAMED_ENTRIES = (re.compile(ENTRY_NAME + INSIDE_ONE_ENTRY + ENTRY_VALUE, re.IGNORECASE),
                 re.compile(ENTRY_VALUE + MARK_OF_A_PAIR + INSIDE_ONE_ENTRY + ENTRY_NAME, re.IGNORECASE))
SETTING_LINE = re.compile(rf"^(?:export[ \t]{{1,8}})?(?P<name>{NAME_PREFIX}(?:{PASSWORD_NAMES}|{PASSWORD_ELSEWHERE}|{FIELD_NAMES}))[ \t]{{0,8}}=[ \t]{{0,8}}"
                          r"(?P<bare>[^\s\"'`]{0,511}[^\s\"'`;,(){}])[ \t\r]*$", re.IGNORECASE | re.MULTILINE)
ENDS_WITH_PASS = re.compile(r"[_-]pass\Z", re.IGNORECASE)
STEP_NAMED_A_PASS = re.compile(r"(?:\A|[_-])(?:band|blur|depth|first|high|light|low|render|second|shader|shadow)[_-]pass\Z", re.IGNORECASE)
ONE_PASS_OF_TWO = re.compile(r"(?:\A|_)(?:FIRST|SECOND)_PASS\Z")
SETS_A_PASSWORD = re.compile(rf"(?:{PASSWORD_NAMES}|{PASSWORD_ELSEWHERE})\Z", re.IGNORECASE)
VALUE_ELSEWHERE = re.compile(rf"(?<!\w){PASSWORD_ELSEWHERE}[\"'`*]{{0,4}}(?P<gap>\s{{0,8}}[:=]\s{{0,8}}|\s{{1,8}}(?:ist|lautet|est|es|is)(?:\s{{0,8}}:)?\s{{1,8}}){QUOTED_OR_BARE}",
                             re.IGNORECASE)
SETTING_OF_A_WORD = re.compile(rf"^(?:export[ \t]{{1,8}})?{NAME_PREFIX}(?:{PASSWORD_NAMES}|{PASSWORD_ELSEWHERE})(?P<gap>[ \t]{{0,8}}=[ \t]{{0,8}})"
                               r"(?P<bare>[^\W\d_]{4,64})[ \t\r]*$", re.IGNORECASE | re.MULTILINE)
SECTION_HEADING = re.compile(r"^\[[\w .:-]{1,80}\][ \t\r]*$", re.MULTILINE)
MOST_CHARS_FROM_A_HEADING = 1000
SETTING_AFTER_A_COLON = re.compile(r"(?<![,{(]\n)^[ \t]{0,40}(?:-[ \t]{1,8})?(?P<name>(?:[a-z0-9]+[_-])*(?:pass(?:word|wd|code|phrase)|pwd)"
                                   r"|(?:[A-Z0-9]+[_-])*(?:PASS(?:WORD|WD|CODE|PHRASE)|PWD)|(?:[A-Z0-9]+_)+PASS):[ \t]{1,8}(?P<bare>[^\W\d_]{4,64})[ \t\r]*$", re.MULTILINE)
OPTION_WITH_A_VALUE = re.compile(rf"(?<![A-Za-z0-9_-])--?(?P<name>{NAME_PREFIX}(?:{FIELD_NAMES}|passphrase))[ \t]{{1,8}}(?!-){QUOTED_OR_BARE}", re.IGNORECASE)
WORDS_AFTER_AN_OPTION = frozenset(("again", "argument", "because", "either", "every", "instead", "option", "parameter", "prompt", "twice", "unless", "which", "without"))
OPTION_IN_A_COMMAND = re.compile(rf"(?<![A-Za-z0-9_-])--?(?P<name>{NAME_PREFIX}{PASSWORD_NAMES}|pass)(?:[ \t]{{1,8}}|=)(?!-){QUOTED_OR_BARE}", re.IGNORECASE)
FEWEST_CHARS_OF_A_TYPED_WORD = 4
MOST_CHARS_BESIDE_AN_OPTION = 400
START_OF_A_COMMAND = re.compile(r"[|;&`(]|[$#%>][ \t]")
SET_BEFORE_A_COMMAND = re.compile(r"\A[ \t]{0,40}(?:[A-Za-z_]\w{0,60}=[^\s\"']{0,200}[ \t]{1,8}){1,8}")
NAME_OF_A_PROGRAM = re.compile(r"[a-z][\w.+-]{0,60}")
GOES_ON_AS_A_SENTENCE = re.compile(r"[\"']?(?:[.,:!?]|(?:[ \t]{1,8}[^\W\d_]{1,40}){2})")
ENDS_OF_A_SENTENCE = (".", "!", "?", ":")
SIGN_IN_WITH_A_PASSWORD = re.compile(r"(?<!\S)(?:-u|--user|-U)[ \t=]{0,8}[\"']?(?P<user>[^\s:%\"']{1,128})[:%](?P<bare>[^\s\"']{1,512})")
FEW_OPTIONS = r"(?:[^\s|;&]{1,200}[ \t]{1,8}){0,12}?"
PASSWORD_FOR_A_PROGRAM = tuple(re.compile(pattern + QUOTED_OR_BARE) for pattern in (
    rf"(?<![\w-])sshpass[ \t]{{1,8}}{FEW_OPTIONS}-p[ \t]{{0,8}}",
    rf"(?<![\w-])(?:mysql|mariadb)[\w-]{{0,20}}[ \t]{{1,8}}{FEW_OPTIONS}-p",
    rf"(?<![\w-])redis-cli[ \t]{{1,8}}{FEW_OPTIONS}-a[ \t]{{1,8}}",
    rf"(?<![\w-])(?:docker|podman)[ \t]{{1,8}}login[ \t]{{1,8}}{FEW_OPTIONS}-p[ \t]{{0,8}}",
    rf"(?<![\w-])sudo[ \t]{{1,8}}{FEW_OPTIONS}(?:-[A-Za-z]{{0,8}}S[A-Za-z]{{0,8}}|--stdin)\b[^\n|;&<]{{0,200}}<<<[ \t]{{0,8}}",
    r"(?<![\w-])(?:requirepass|masterauth)[ \t]{1,8}", r"(?<![\w-])(?i:identified[ \t]{1,8}by|with[ \t]{1,8}password)[ \t]{1,8}(?=[\"'])",
    r"(?m:^)[ \t]{0,8}(?:machine[ \t]{1,8}\S{1,128}|default)\s{1,8}login[ \t]{1,8}\S{1,128}\s{1,8}password[ \t]{1,8}",
    r"(?<![\w-])login[ \t]{1,8}\S{1,128}\s{1,8}password[ \t]{1,8}(?=[^\s\d]{0,128}\d)"))
PRINTED = r"(?<![\w-])(?:echo|printf)[ \t]{1,8}(?:-[A-Za-z]{1,4}[ \t]{1,8}){0,3}"
WHOLE_PRINTED = r"(?:\"(?P<double>[^\"\n]{1,512})\"|'(?P<single>[^'\n]{1,512})'|(?P<bare>[^\s\"'|;&<>]{1,512}))[ \t]{0,8}\|[ \t]{0,8}"
PRINTED_TO_A_SIGN_IN = re.compile(rf"{PRINTED}{WHOLE_PRINTED}(?:sudo[ \t]{{1,8}}{FEW_OPTIONS}(?:-[A-Za-z]{{0,8}}S|--stdin\b)|(?:sudo[ \t]{{1,8}})?chpasswd\b"
                                  rf"|(?:docker|podman|passwd)[ \t]{{1,8}}{FEW_OPTIONS}--(?:password-)?stdin\b)")
PASSWORD_AT_THE_END_OF_A_CLAUSE = re.compile(r"\b(?:pass(?:word|code|phrase))\s{1,8}is\s{1,8}(?P<bare>[A-Za-z][^\s,;]{5,63}?)(?=[.,;!)]?(?:\s*$|\n)|[,;])",
                                             re.IGNORECASE)
ENDS_OF_A_DESCRIPTION = ("ed", "ing", "ble", "ful", "less", "ly", "en", "ent", "ant", "ary", "ory", "al", "ic", "ive", "ous", "que", "ure", "ate", "ple")
OTHER_DESCRIPTIONS = frozenset(("better", "broken", "complex", "default", "easier", "harder", "longer", "random", "secret", "shorter", "stronger",
                                "unknown", "weaker", "yours"))
LISTED_VALUE = re.compile(rf"([\"'])(?P<name>{HEADER_NAMES}|{NAME_PREFIX}{FIELD_NAMES})\1\s{{0,8}},\s{{0,8}}b?([\"'])(?P<bare>{quoted_by(3)})\3(?!\s{{0,8}}:)",
                          re.IGNORECASE)
PERCENT_VALUE = re.compile(rf"(?:(?<=%[0-9A-Fa-f]{{2}})|(?<![A-Za-z0-9_%-]))(?P<name>{NAME_PREFIX}{ASSIGNED_NAMES})%3D(?P<bare>[A-Za-z0-9._~-]+)", re.IGNORECASE)
PASSWORD_WITH_SLASHES = re.compile(r"(?<![a-z0-9+.-])[a-z][a-z0-9+.-]{0,31}://[^/\s:@]{0,128}:(?!\d{1,5}(?:[/?#]|$))(?P<bare>[^\s@\"'<>]{1,256})@", re.IGNORECASE)
VALUE_OF_A_LINK = re.compile(r"(?:/arty-files/[^/\s\"?]{1,128}/|/shared/)(?P<bare>[A-Za-z0-9_-]{30,})")
VALUE_OF_A_COOKIE = re.compile(r"(?<![A-Za-z0-9_-])(?:set-)?cookie\s+[A-Za-z0-9_.-]{1,64}=(?P<bare>[^\s;,\"']+)", re.IGNORECASE)
BASE64_WORD = re.compile(r"(?<![A-Za-z0-9+/_=.-])[A-Za-z0-9+/_-]{8,}={0,2}(?![A-Za-z0-9+/_=-])")
MOST_BASE64_CHARS = 8192
ONLY_HEX = re.compile(r"[0-9a-f\s]+")
KEY_IN_LINES = re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----(?:\s{1,4}(?:Proc-Type|DEK-Info|Comment): [^\n]{0,200}){0,4}"
                          r"(?P<body>(?:\s{1,4}[A-Za-z0-9+/=]{16,})+)(?:\s{1,4}[A-Za-z0-9+/=]{1,76}(?=\s{0,4}-----END ))?"
                          r"(?:\s{0,4}-----END [A-Z ]{0,40}PRIVATE KEY-----)?")
DECODES_IT = re.compile(r"[\"']?[ \t]{0,8}\|[ \t]{0,8}base64[ \t]{1,8}(?:-d|-D|--decode)\b")
DECODES_THE_NEXT = re.compile(r"base64[ \t]{1,8}(?:-d|-D|--decode)[ \t]{0,8}<<<[ \t]{0,8}[\"']?\Z")
NAMED_AS_A_PASSWORD = re.compile(rf"{PASSWORD_NAMES}[\"']?\s{{0,8}}[:=]\s{{0,8}}[\"']?\Z", re.IGNORECASE)
CHARS_BEFORE_A_VALUE = 60
USER_AND_PASSWORD = re.compile(r"[\w.@+-]{1,64}:(?P<password>\S{6,128})\s*")
SIGN_IN_PARTS = ("pass", "pwd", "secret", "token", "key", "psk", "cookie", "auth", "-u", "--user", "requirepass", "identified by", "sudo", "sshpass",
                 "mysql", "mariadb", "redis-cli", "login", "kennwort", "wachtwoord", "contrase", "mdp")

BEFORE_A_LINK = r"(?P<before>(?<![^\s\"'`(<>\[])|://[\w.:/\[\]%~-]{1,255}?)"
OWN_LINK = re.compile(BEFORE_A_LINK + r"(?P<link>/arty-files/[0-9a-f]{16,32}/[A-Za-z0-9_-]{32}(?=/)|/shared/[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-]))", re.ASCII)
MOST_LINKS_CHECKED = 1000
STAND_INS = range(0xE000, 0xF900)
LETTERS_AND_DIGITS = "0aB"

_known: set[str] = set()
_folded: dict[str, str] = {}
_known_lock = threading.Lock()
_own_places: dict[str, Callable[..., bool]] = {}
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


def know_own_links(place: str, opens: Callable[..., bool]) -> None:
    _own_places[place] = opens


def opens_something(link: str) -> bool:
    place, *rest = link.removeprefix("/").split("/")
    opens = _own_places.get(place)
    try:
        return opens is not None and opens(*rest)
    except Exception as error:  # noqa: BLE001
        logging.getLogger("brain").warning("couldn't check a link of Arty's own, so it stays hidden: %s", type(error).__name__)
        return False


def keeping_own_links(text, hide: Callable[[str], str]) -> str:
    text = text if isinstance(text, str) else str(text)
    hidden = hide(text)
    if hidden == text:
        return hidden
    left = {match["link"] for match in OWN_LINK.finditer(hidden)}
    cut = [link for link in dict.fromkeys(match["link"] for match in OWN_LINK.finditer(text)) if link not in left]
    own = [link for link in cut[:MOST_LINKS_CHECKED] if opens_something(link)]
    if not own:
        return hidden
    text = with_spans_replaced(text, merged(spans_of_stored_values(text)), MASK)
    used = set(text)
    marks = (chr(code) for code in STAND_INS if chr(code) not in used)
    stand_ins = {link: f"{mark}{LETTERS_AND_DIGITS}{mark}" for mark, link in zip(marks, own)}
    hidden = hide(OWN_LINK.sub(lambda match: f"{match['before']}/{stand_ins[match['link']]}" if match["link"] in stand_ins else match.group(), text))
    for link, stand_in in stand_ins.items():
        hidden = hidden.replace(stand_in, link.removeprefix("/"))
    return hidden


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


def value_of(match: re.Match) -> tuple[int, int, bool]:
    kinds = [kind for kind in ("double", "single", "bare") if match.groupdict().get(kind) is not None]
    start, end = match.span(kinds[0])
    if kinds[0] == "bare":
        text = match.string[start:end]
        end = start + len(text[:1] + text[1:].rstrip(MARKS_AFTER_A_WORD + "}*`"))
    return start, end, kinds[0] != "bare"


def judged(patterns, text: str, is_secret: Callable[[re.Match, str, bool], bool]) -> list[tuple[int, int]]:
    found = [(match, *value_of(match)) for pattern in patterns for match in pattern.finditer(text)]
    return [(start, end) for match, start, end, is_quoted in found if is_secret(match, text[start:end], is_quoted)]


def stands_for_another_value(value: str) -> bool:
    return bool(STANDS_FOR_A_VALUE.match(value)) or is_a_filler(value) or is_a_placeholder(value)


def is_a_joined_secret(match: re.Match, value: str, is_quoted: bool) -> bool:
    is_a_setting = match["name"].isupper() and match["gap"] == "=" and not CALLS_OR_LOOKS_UP.match(value)
    if ENDS_WITH_PASS.search(match["name"]):
        is_set_like_a_password = is_a_setting and ONE_PASS_OF_TWO.search(match["name"]) is not None and any(map(str.isdigit, value))
        is_a_step = STEP_NAMED_A_PASS.search(match["name"]) is not None and not is_set_like_a_password
        return not is_a_step and not value.isdigit() and is_a_real_value("password", value, is_quoted or is_a_setting)
    return is_a_real_value(LOWER_BEFORE_UPPER.sub("_", match["name"]), value, is_quoted or is_a_setting)


def is_a_secret_entry(match: re.Match, value: str, is_quoted: bool) -> bool:
    name = LOWER_BEFORE_UPPER.sub("_", match["name"]).replace("-", "_").replace(".", "_")
    return is_secret_name(name) and is_a_real_value("key" if name.casefold() in ("key", "keys", "auth") else "password", value, True)


def describes_a_password(value: str) -> bool:
    word = value.casefold()
    return word in WORDS_IN_A_SENTENCE or word in OTHER_DESCRIPTIONS or word.isalpha() and word.endswith(ENDS_OF_A_DESCRIPTION)


def is_a_secret_setting(match: re.Match, value: str, is_quoted: bool) -> bool:
    if CALLS_OR_LOOKS_UP.match(value) or describes_a_password(value):
        return False
    is_a_password = SETS_A_PASSWORD.search(match["name"]) is not None
    if is_a_password and FEWEST_CHARS_OF_A_SET_WORD <= len(value) < FEWEST_CHARS_OF_A_PASSWORD:
        return value.isalnum() and not value.isdigit() and not stands_for_another_value(value) and not names_something_in_code(value)
    return not value.isdigit() and is_a_real_value("password", value, is_a_password)


def is_an_ordinary_word(value: str) -> bool:
    is_a_name = value.isupper() or LOWER_BEFORE_UPPER.search(value) is not None or names_something_in_code(value)
    return value.isalpha() and len(value) >= FEWEST_CHARS_OF_A_TYPED_WORD and not is_a_name and not is_a_filler(value)


def is_a_word_set_in_a_line(match: re.Match, value: str, is_quoted: bool) -> bool:
    earliest = max(0, match.start() - MOST_CHARS_FROM_A_HEADING)
    return is_an_ordinary_word(value) and (match["gap"] == "=" or SECTION_HEADING.search(match.string, earliest, match.start()) is not None)


def is_a_word_set_after_a_colon(match: re.Match, value: str, is_quoted: bool) -> bool:
    tells_about_it = value.casefold() in WORDS_IN_A_SENTENCE | OTHER_DESCRIPTIONS
    return is_an_ordinary_word(value) and not tells_about_it and not STEP_NAMED_A_PASS.search(match["name"])


def names_a_program(word: str) -> bool:
    return NAME_OF_A_PROGRAM.fullmatch(word) is not None or "/" in word or "\\" in word


def starts_a_command(words: list[str]) -> bool:
    typed = [word for before, word in zip(["", *words], words) if not word.startswith("-") and not before.startswith("-")]
    is_said = any(word[:1].isupper() and not names_a_program(word) or word.endswith((",", ":", ".")) or "'" in word for word in typed)
    return names_a_program(words[0]) and not is_said and WORDS_IN_A_SENTENCE.isdisjoint(typed)


def is_typed_in_a_command(text: str, start: int, end: int) -> bool:
    earliest = max(0, start - MOST_CHARS_BESIDE_AN_OPTION)
    line_start = text.rfind("\n", earliest, start) + 1
    after = text[end:end + MOST_CHARS_BESIDE_AN_OPTION].partition("\n")[0].partition("`")[0]
    if not line_start and earliest or GOES_ON_AS_A_SENTENCE.match(after) or after.rstrip().endswith(ENDS_OF_A_SENTENCE):
        return False
    before = text[line_start:start]
    words = START_OF_A_COMMAND.split(before)[-1].removeprefix("- ")
    words = SET_BEFORE_A_COMMAND.sub("", words).split()
    is_alone = not before.strip() and (not after.strip("\"' \t\r") or text.endswith("\\\n", 0, line_start))
    return starts_a_command(words) if words else is_alone


def is_a_word_typed_in_a_command(match: re.Match, value: str, is_quoted: bool) -> bool:
    is_a_word_of_help = value.casefold() in WORDS_IN_A_SENTENCE | WORDS_AFTER_AN_OPTION
    is_secret = is_an_ordinary_word(value) and not is_a_word_of_help or not value.isalpha() and is_a_real_value("password", value, True)
    return is_secret and is_typed_in_a_command(match.string, match.start(), value_of(match)[1])


def is_a_secret_elsewhere(match: re.Match, value: str, is_quoted: bool) -> bool:
    return is_a_real_value("password", value, is_quoted and match["gap"].strip() in ":=")


def is_a_secret_option(match: re.Match, value: str, is_quoted: bool) -> bool:
    is_a_word_of_help = describes_a_password(value) or value.casefold() in WORDS_AFTER_AN_OPTION
    return not is_a_word_of_help and (is_a_real_value("password", value, True) or is_quoted and " " in value and is_typed_for_a_program(match, value, True))


def is_a_sign_in(match: re.Match, value: str, is_quoted: bool) -> bool:
    return value != match["user"] and not value.isdigit() and is_a_real_value("password", value, True)


def is_typed_for_a_program(match: re.Match, value: str, is_quoted: bool) -> bool:
    return not stands_for_another_value(value) and value.casefold() not in WORDS_IN_A_SENTENCE


def is_a_password_that_was_said(match: re.Match, value: str, is_quoted: bool) -> bool:
    return value.isalpha() and not describes_a_password(value) and is_a_real_value("password", value, True)


def is_a_named_secret(match: re.Match, value: str, is_quoted: bool) -> bool:
    return is_a_real_value(match["name"], value, False)


def is_random(match: re.Match, value: str, is_quoted: bool) -> bool:
    return looks_random(value) and not is_a_filler(value)


JUDGED = (
    ((JOINED_NAME,), is_a_joined_secret), (NAMED_ENTRIES, is_a_secret_entry), ((SETTING_LINE,), is_a_secret_setting),
    ((SETTING_OF_A_WORD,), is_a_word_set_in_a_line), ((SETTING_AFTER_A_COLON,), is_a_word_set_after_a_colon), ((OPTION_IN_A_COMMAND,), is_a_word_typed_in_a_command), ((VALUE_ELSEWHERE,), is_a_secret_elsewhere),
    ((OPTION_WITH_A_VALUE,), is_a_secret_option), ((SIGN_IN_WITH_A_PASSWORD,), is_a_sign_in),
    ((*PASSWORD_FOR_A_PROGRAM, PRINTED_TO_A_SIGN_IN), is_typed_for_a_program),
    ((PASSWORD_AT_THE_END_OF_A_CLAUSE,), is_a_password_that_was_said), ((LISTED_VALUE, PERCENT_VALUE), is_a_named_secret),
    ((PASSWORD_WITH_SLASHES,), is_typed_for_a_program), ((VALUE_OF_A_LINK, VALUE_OF_A_COOKIE), is_random))


def spans_in_commands_and_files(text: str) -> list[tuple[int, int]]:
    keys = [match.span() for match in BARE_KEY_LINE.finditer(text) if is_a_real_key(match.group().rstrip("="))]
    keys += [match.span() for match in KEY_IN_LINES.finditer(text) if not is_a_filler(match["body"]) and not ONLY_HEX.fullmatch(match["body"])]
    folded = text.casefold()
    if not any(part in folded for part in SIGN_IN_PARTS) and "://" not in text and "/shared/" not in text and "/arty-files/" not in text:
        return keys
    return keys + [span for patterns, is_secret in JUDGED for span in judged(patterns, text, is_secret)]


def readable_base64(word: str) -> str:
    plain = word.rstrip("=").replace("-", "+").replace("_", "/")
    try:
        text = base64.b64decode(plain + "=" * (-len(plain) % 4), validate=True).decode()
    except (binascii.Error, UnicodeDecodeError):
        return ""
    return text if text.replace("\n", "").replace("\t", "").replace("\r", "").isprintable() else ""


def holds_a_secret_in_base64(match: re.Match) -> bool:
    decoded = readable_base64(match.group()[:MOST_BASE64_CHARS])
    if not decoded:
        return False
    if real_secret_spans(decoded, and_said=True, and_inline=True) or spans_in_commands_and_files(decoded):
        return True
    if sign_in := USER_AND_PASSWORD.fullmatch(decoded):
        return is_a_real_value("password", sign_in["password"], False)
    word, before = decoded.strip(), match.string[max(0, match.start() - CHARS_BEFORE_A_VALUE):match.start()]
    if NAMED_AS_A_PASSWORD.search(before):
        return is_a_real_value("password", word, True)
    is_meant_to_be_read = match.group().endswith("=") or DECODES_IT.match(match.string, match.end()) or DECODES_THE_NEXT.search(before)
    return bool(is_meant_to_be_read) and is_a_real_value("password", word, False)


def spans_of_base64(text: str) -> list[tuple[int, int]]:
    return [match.span() for match in BASE64_WORD.finditer(text) if holds_a_secret_in_base64(match)]


def owners_secret_spans(text: str) -> list[tuple[int, int]]:
    return merged([*real_secret_spans(text, and_said=True, and_inline=True), *spans_in_commands_and_files(text), *spans_of_base64(text)])


def scrubbed_for_the_owner(text) -> str:
    return keeping_own_links(text, scrubbed_for_an_opened_step)


def scrubbed_for_an_opened_step(text) -> str:
    text = text if isinstance(text, str) else str(text)
    spans = [(start, end) for start, end in owners_secret_spans(text) if not is_the_owners_to_see(text[start:end])]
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


def without_keys_and_numbers(text) -> str:
    return without_money_numbers(without_keys(text))


def scrubbed(text) -> str:
    return keeping_own_links(text, without_keys_and_numbers)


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
    text = without_keys_and_numbers(shortened_for_log(text if isinstance(text, str) else str(text)))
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


def without_said_passwords(text) -> str:
    return PROSE_SECRET.sub(masked_prose_secret, without_keys_and_numbers(text))


def scrubbed_with_said_passwords(text) -> str:
    return keeping_own_links(text, without_said_passwords)


def masked_said_password(match: re.Match) -> str:
    said = match.group(3).strip(MARKS_AFTER_A_WORD).casefold()
    return match.group(0) if not said or said in NOT_A_PASSWORD else masked_prose_secret(match)


def scrubbed_for_saving(text) -> str:
    return keeping_own_links(text, without_what_may_not_be_saved)


def without_what_may_not_be_saved(text) -> str:
    text = PROSE_SECRET.sub(masked_said_password, without_keys_and_numbers(text))
    return SAID_PIN.sub(lambda match: f"{match.group(1)}{match.group(2)}{MASK}", text)


def scrubbed_for_sharing(text) -> str:
    text = without_said_passwords(text)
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
