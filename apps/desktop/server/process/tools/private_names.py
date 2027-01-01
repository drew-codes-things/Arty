import os
import re
from urllib.parse import unquote

from process.switch_commands import SPELLED_SIGN, sign
from process.tools import shell, wildcards

FEWEST_PLAIN_CHARACTERS = 8
_SPELLED_QUOTE = re.compile(r"\$(?=['\"])")
_JOINED = re.compile(r"['\"]\s*\+\s*['\"]")
_CONTINUED = re.compile(r"[\\`^]\r?\n")
_QUOTES = re.compile("['\"`\u2018-\u201e]")
_CMD_ESCAPE = "^"
_EXPANSION = re.compile(r"\$\([^()]*\)|\$\{\w*\}|\$\w+|\$[@*#?!$-]")
_SEPARATORS = (";|&()<>=,:", "=,:")


_PRIVATE_FOLDERS = frozenset({".ssh", ".aws", ".gnupg", ".kube", ".azure"})
_SECRETS_FOLDERS = frozenset({".secrets", "secrets"})
_PRIVATE_FILES = frozenset("""
    .envrc .npmrc .yarnrc.yml .pypirc .netrc _netrc pgpass .pgpass pgpass.conf .pgpass.conf .git-credentials .my.cnf .mylogin.cnf .s3cfg .boto
    .htpasswd .dockercfg .vault-token .terraformrc terraform.rc rclone.conf kubeconfig wp-config.php keystore.properties key.properties
    secrets.py secrets.h""".split())
_PUBLIC_FILES = frozenset(f"{before}{word}{after}" for word in ("example", "sample", "template", "dist")
                          for before, after in ((".env.", ""), ("", ".env")))
_KEY_ENDINGS = frozenset("""
    key pem p12 pfx pkcs12 p8 ppk jks jceks bks keystore keytab kdb kdbx agekey ovpn kubeconfig tfvars tfstate keychain keychain-db env""".split())
_DATA_ENDINGS = frozenset("json yaml yml toml ini xml csv txt properties conf cfg db enc".split())
_CODE_ENDINGS = frozenset("""
    c cc cpp cs css cts dart ex exs go h hpp html java js jsx kt less lua md mdx mjs cjs mts php ps1 py r rb rs rst scala scss sh sql svelte swift
    ts tsx vue""".split())
_SSH_KEYS = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_xmss")
_ENDINGS_OF_A_HOST = frozenset("com org net io dev".split())
_WORDS_OF_A_PRESENTATION = frozenset("deck keynote lecture pitch presentation presentations slide slides talk".split())
_START_OF_A_KEYNOTE_FILE = b"PK\x03\x04"
_WORDS_OF_A_SERVICE_ACCOUNT = ("service_account", "serviceaccount", "firebase_adminsdk")
_WORDS_OF_A_COPY = frozenset("bak old orig backup copy save swp".split())
_WORDS_AND_SIGNS = re.compile(r"[^\W_]+|[\W_]+")
_DOCKER_LOGIN = (".docker", "config.json")


def folded(text):
    return text.casefold() if wildcards.folds_case() else text


def is_one_of(name, private):
    return folded(name) in set(map(folded, private))


def _without_marks_of_a_copy(name):
    pieces = _WORDS_AND_SIGNS.findall(name)
    while len(pieces) > 1 and (pieces[-1] in _WORDS_OF_A_COPY or pieces[-1].isdigit() or not pieces[-1][0].isalnum()):
        pieces.pop()
    return pieces


def _is_a_private_name(name):
    pieces = _without_marks_of_a_copy(name)
    name = "".join(pieces)
    stem, _dot, ending = name.rpartition(".")
    is_data = ending in _DATA_ENDINGS
    root = stem if is_data else name
    if name in _PUBLIC_FILES or ending == "pub":
        return False
    if not _PRIVATE_FILES.isdisjoint((name, root)) or (name.startswith(".env") and not name[4:5].isalpha()) or root.endswith("credentials"):
        return True
    stem, _dot, key_ending = root.rpartition(".")
    if key_ending in _KEY_ENDINGS:
        return bool(stem) and not (key_ending == "key" and not _WORDS_OF_A_PRESENTATION.isdisjoint(pieces))
    if name.startswith("id_"):
        return "." not in name or ending in _ENDINGS_OF_A_HOST or (name.startswith(_SSH_KEYS) and ending not in _CODE_ENDINGS)
    if ending == "json" and (name.startswith("client_secret") or any(word in name.replace("-", "_") for word in _WORDS_OF_A_SERVICE_ACCOUNT)):
        return True
    return (name.startswith("secrets.") and ending not in _CODE_ENDINGS) or (is_data and root in ("secret", ".secret"))


def _is_in_a_private_folder(parts):
    if _SECRETS_FOLDERS.isdisjoint(parts):
        return not _PRIVATE_FOLDERS.isdisjoint(parts)
    return parts[-1].rpartition(".")[2] not in _CODE_ENDINGS or not _PRIVATE_FOLDERS.isdisjoint(parts)


def is_private(path):
    parts = str(path).replace("\\", "/").split("/")
    if shell.is_windows():
        parts = [part.partition(":")[0].rstrip(". ") for part in parts]
    parts = [part.casefold() for part in parts]
    return _is_in_a_private_folder(parts) or tuple(parts[-2:]) == _DOCKER_LOGIN or _is_a_private_name(parts[-1])


def only_looks_private(path):
    if os.path.basename(path).casefold() in _SECRETS_FOLDERS:
        return os.path.isdir(path)
    if not str(path).casefold().endswith(".key"):
        return False
    try:
        with open(path, "rb") as file:
            return file.read(len(_START_OF_A_KEYNOTE_FILE)) == _START_OF_A_KEYNOTE_FILE
    except OSError:
        return False


def _spellings(command):
    signs = SPELLED_SIGN.sub(sign, command) if "$'" in command else command
    for text in dict.fromkeys([command, signs, unquote(command)]):
        plain = _QUOTES.sub("", _JOINED.sub("", _SPELLED_QUOTE.sub("", _CONTINUED.sub("", text))))
        filled = [plain, _EXPANSION.sub("", plain)]
        for written in dict.fromkeys([*filled, *(each.replace(_CMD_ESCAPE, "") for each in filled)]):
            yield from dict.fromkeys([written.replace("\\", ""), written.replace("\\", "/")])


def _names_it(private):
    names = "|".join(re.escape(folded(name)) for name in private)
    return re.compile(rf"(?:(?<![\w.-])|(?<!\S)-\w+?)(?:{names})(?![\w-])")


def _could_be_one(piece, private):
    return (wildcards.has_wildcards(piece) and wildcards.plain_characters(piece) >= FEWEST_PLAIN_CHARACTERS
            and any(wildcards.fits(name, piece) for name in private))


def _pieces(word):
    for part in dict.fromkeys(word.split("/")):
        if wildcards.has_wildcards(part):
            for separators in _SEPARATORS:
                yield from wildcards.pieces(part, separators)


def names_one(command, private, brace_choices):
    named = _names_it(private)
    for text in dict.fromkeys(_spellings(command)):
        if named.search(folded(text)):
            return True
        for word in dict.fromkeys(text.split()):
            choices = brace_choices(word) if "{" in word else [word]
            if "{" in word and any(named.search(folded(choice)) for choice in choices):
                return True
            if any(_could_be_one(piece, private) for choice in choices for piece in _pieces(choice)):
                return True
    return False
