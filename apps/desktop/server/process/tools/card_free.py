import json
import re
from dataclasses import dataclass

from process.tools import project_tools
from process.tools import shell

CARD = "card"
FREE = "free"
RUNS_PROJECT_CODE = "runs project code"
RUNS_A_PYTHON_MODULE = "runs a module python may look for in the folder first"
READS_A_REPOSITORY = "reads a repository"
RUNS_REPOSITORY_HOOKS = "runs repository hooks"
MAKES_FILES = "makes files"
OPENS_AN_EDITOR = "opens an editor on the project"
OPENS_A_FILE = "opens a file"
HELP_ONLY = frozenset({"--version", "--help"})


@dataclass(frozen=True)
class Options:
    flags: str = ""
    valued: str = ""
    long_flags: frozenset = frozenset()
    long_valued: frozenset = frozenset()


def _long(text):
    return frozenset(text.split())


def operands_of(words, options):
    operands, index = [], 0
    while index < len(words):
        word = words[index]
        index += 1
        if word == "--":
            operands.extend(words[index:])
            break
        if not word.startswith("-") or word == "-":
            operands.append(word)
            continue
        name = word.split("=", 1)[0]
        if name in options.long_flags and "=" not in word:
            continue
        if name in options.long_valued:
            index += 0 if "=" in word else 1
            continue
        if word.startswith("--") or not _short_cluster_known(word[1:], options):
            return None
        index += 1 if _short_takes_next(word[1:], options) else 0
    return operands


def _short_cluster_known(letters, options):
    for letter in letters:
        if letter in options.valued:
            return True
        if letter not in options.flags:
            return False
    return True


def _short_takes_next(letters, options):
    for position, letter in enumerate(letters):
        if letter in options.valued:
            return position == len(letters) - 1
    return False


def abbreviates(word, options):
    name = word.split("=", 1)[0]
    if not name.startswith("--") or len(name) <= len("--"):
        return False
    return any(option.startswith(name) for option in options if option.startswith("--"))


def uses(words, options):
    for word in words:
        if word == "--":
            return False
        if abbreviates(word, options):
            return True
        for option in options:
            if word == option or word.startswith(option + "="):
                return True
            if len(option) == 2 and option[0] == "-" and word.startswith("-") and not word.startswith("--") \
                    and option[1] in word[1:]:
                return True
    return False


def _project_tool(name, words):
    return RUNS_PROJECT_CODE if project_tools.is_one(name) and project_tools.knows_every_word(name, words) else CARD


def _free_if(condition):
    return FREE if condition else CARD


def _any_arguments(words):
    return FREE


def _options_only(options, verdict=FREE, most_operands=None):
    def judge(words):
        operands = operands_of(words, options)
        if operands is None or (most_operands is not None and len(operands) > most_operands):
            return CARD
        return verdict
    return judge


def _all_but(*denied):
    def judge(words):
        return _free_if(not uses(words, denied))
    return judge


_READERS = frozenset({
    "ls", "dir", "vdir", "cat", "tac", "head", "tail", "wc", "nl", "cut", "tr", "fold", "fmt", "rev", "column", "paste",
    "comm", "join", "expand", "unexpand", "od", "hexdump", "strings", "base32", "base64", "basenc", "md5sum",
    "sha1sum", "sha224sum", "sha256sum", "sha384sum", "sha512sum", "b2sum", "cksum", "sum", "stat", "du", "df", "free",
    "uname", "whoami", "id", "groups", "pwd", "nproc", "uptime", "lscpu", "lsblk", "lspci", "lsusb", "lsmod", "cal",
    "ncal", "seq", "expr", "sleep", "true", "false", ":", "locale", "tty", "logname", "users", "who", "w",
    "arch", "getconf", "lsb_release", "vmstat", "numfmt", "factor", "echo", "printf", "test", "[", "[[", "basename",
    "dirname", "realpath", "readlink", "which", "whereis", "whatis", "apropos", "type", "help", "cmp", "diff",
    "grep", "egrep", "fgrep", "zgrep", "rgrep", "zcat", "bzcat", "xzcat", "zstdcat", "lz4cat", "pgrep", "pidof",
    "top", "netstat", "host", "nslookup", "locate", "plocate", "pyflakes", "cd", "pushd", "popd", "dirs", "lsof",
})

_PAGER_OPTIONS = Options(flags="cNSRrniIFXMmsJQ~ef", long_flags=_long(
    "--chop-long-lines --RAW-CONTROL-CHARS --raw-control-chars --LINE-NUMBERS --line-numbers --quit-if-one-screen "
    "--no-init --ignore-case --IGNORE-CASE --squeeze-blank-lines --quit-at-eof --QUIT-AT-EOF --force"))
_PAGER_COMMAND_START = ("+", "!", "|")


def _pager(words):
    operands = operands_of(words, _PAGER_OPTIONS)
    if operands is None or any(operand.startswith(_PAGER_COMMAND_START) for operand in operands):
        return CARD
    return FREE


def _man(words):
    operands = operands_of(words, Options(flags="kfawW", long_flags=_long("--where --apropos --whatis --all")))
    return _free_if(operands is not None and not any("/" in operand for operand in operands))


def _info(words):
    return _free_if(not any(word.startswith("-") for word in words))


def _hostname(words):
    options = Options(flags="sfiIdaAy", long_flags=_long(
        "--short --fqdn --long --ip-address --all-ip-addresses --domain --alias --all-fqdns --yp --nis"))
    return _free_if(operands_of(words, options) == [])


def _history(words):
    return _free_if(not words or (len(words) == 1 and words[0].isdigit()))


def _hash(words):
    return _free_if(operands_of(words, Options(flags="rldt")) is not None)


def _export(words):
    return _free_if(operands_of(words, Options(flags="pn")) is not None)


def _uniq(words):
    operands = operands_of(words, Options(flags="cdDiuz", valued="fsw", long_flags=_long(
        "--count --repeated --all-repeated --ignore-case --unique --zero-terminated --group"), long_valued=_long(
        "--skip-fields --skip-chars --check-chars")))
    return _free_if(operands is not None and len(operands) <= 1)


_XXD = _options_only(Options(flags="abCdEeipu", valued="cglosn", long_flags=_long(
    "-ps -plain -include -bits -upper -help -version -postscript"), long_valued=_long(
    "-cols -groupsize -len -seek -name -offset")), most_operands=1)


_COMPRESSOR_OPTIONS = Options(flags="cdktlvqnNfr123456789", long_flags=_long(
    "--stdout --to-stdout --decompress --uncompress --keep --test --list --verbose --quiet --no-name --name --force "
    "--recursive --fast --best"))
_COMPRESSOR_KEEPS_FILES = ("-c", "--stdout", "--to-stdout", "-l", "--list", "-t", "--test")


def _compressor(words):
    if operands_of(words, _COMPRESSOR_OPTIONS) is None:
        return CARD
    return _free_if(uses(words, _COMPRESSOR_KEEPS_FILES) or not [word for word in words if not word.startswith("-")])


_AWK_OPTIONS = Options(valued="Fv", long_valued=_long("--field-separator --assign"))
_AWK_RUNS_OR_WRITES = re.compile(r"\bsystem\b|\bgetline\b|(?<!\|)\|(?!\|)|\bprintf?\b[^;}]*>|@|\bclose\b|\bfflush\b"
                                 r"|\b(?:ARGV|ARGC|ENVIRON|FILENAME|PROCINFO|SYMTAB|FUNCTAB)\b")


_AWK_NETWORK_FILE = re.compile(r"^/+inet[46]?/")


def _awk(words):
    operands = operands_of(words, _AWK_OPTIONS)
    if not operands:
        return CARD
    return _free_if(not _AWK_RUNS_OR_WRITES.search(operands[0])
                    and not any(map(_AWK_NETWORK_FILE.match, operands[1:])))


_SED_OPTIONS = Options(flags="nErsuz", valued="el", long_flags=_long(
    "--quiet --silent --regexp-extended --separate --unbuffered --null-data --posix --debug --sandbox"),
    long_valued=_long("--expression --line-length"))
_SED_PLAIN_COMMANDS = frozenset("dDgGhHlLnNpPqQxz=F")
_SED_TEXT_COMMANDS = frozenset("aic")
_SED_LABEL_COMMANDS = frozenset("btTv:")
_SED_SEPARATORS = frozenset(" \t\n;{}!")
_SED_ADDRESS = frozenset("0123456789$,~+")
_SED_FLAGS = frozenset("gpiImM0123456789 \t")


def _sed(words):
    scripts, index = [], 0
    while index < len(words):
        word = words[index]
        index += 1
        if word in ("-e", "--expression"):
            scripts.append(words[index] if index < len(words) else "")
            index += 1
        elif word.startswith("--expression="):
            scripts.append(word.split("=", 1)[1])
        elif word.startswith("-e") and not word.startswith("--"):
            scripts.append(word[2:])
        elif word == "--":
            break
    operands = operands_of(words, _SED_OPTIONS)
    if operands is None:
        return CARD
    if not scripts:
        scripts = operands[:1]
    return _free_if(bool(scripts) and all(sed_script_is_plain(script) for script in scripts))


def _after_delimited(script, index, delimiter, parts):
    while index < len(script):
        character = script[index]
        if character == "\\":
            index += 2
            continue
        if character == "\n":
            return None
        index += 1
        if character == delimiter:
            parts -= 1
            if parts == 0:
                return index
    return None


def _line_end(script, index):
    while index < len(script):
        end = script.find("\n", index)
        if end < 0:
            return len(script)
        backslashes = len(script[:end]) - len(script[:end].rstrip("\\"))
        if backslashes % 2 == 0:
            return end
        index = end + 1
    return len(script)


def _label_end(script, index):
    while index < len(script) and script[index] not in ";\n}":
        index += 1
    return index


def sed_script_is_plain(script):
    index = 0
    while index < len(script):
        character = script[index]
        if character in _SED_SEPARATORS or character in _SED_ADDRESS:
            index += 1
        elif character == "#":
            index = _line_end(script, index)
        elif character in "/\\":
            start = index + 1 if character == "/" else index + 2
            delimiter = "/" if character == "/" else script[index + 1:index + 2]
            index = _after_delimited(script, start, delimiter, 1) if delimiter else None
            if index is None:
                return False
            while index < len(script) and script[index] in "IM":
                index += 1
        elif character in "sy":
            index = _after_substitution(script, index, character)
            if index is None:
                return False
        elif character in _SED_TEXT_COMMANDS:
            index = _line_end(script, index)
        elif character in _SED_LABEL_COMMANDS:
            index = _label_end(script, index + 1)
        elif character in _SED_PLAIN_COMMANDS:
            index += 1
        else:
            return False
    return True


def _after_substitution(script, index, command):
    delimiter = script[index + 1:index + 2]
    if not delimiter or delimiter in "\\\n":
        return None
    index = _after_delimited(script, index + 2, delimiter, 2)
    if index is None or command == "y":
        return index
    end = _label_end(script, index)
    return end if set(script[index:end]) <= _SED_FLAGS else None


_SORT = _options_only(Options(flags="bdfgiMhnRrVcCmsuz", valued="ktS", long_flags=_long(
    "--ignore-leading-blanks --dictionary-order --ignore-case --general-numeric-sort --ignore-nonprinting --month-sort "
    "--human-numeric-sort --numeric-sort --random-sort --reverse --version-sort --check --merge --stable --unique "
    "--zero-terminated --debug --help --version"), long_valued=_long(
    "--key --field-separator --buffer-size --parallel --sort --batch-size")))
_FIND_DENIED = ("-delete", "-fprint", "-fprint0", "-fprintf", "-fls")
_SEARCHER_DENIED = ("-x", "-X", "--exec", "--exec-batch", "--pre", "--hostname-bin", "--pager")


def _find(words):
    return _free_if(not any(word in _FIND_DENIED for word in words))


_CURL_OPTIONS = Options(flags="sSLIifkvN46#g", valued="mAr", long_flags=_long(
    "--silent --show-error --location --head --include --fail --fail-with-body --insecure --verbose --compressed "
    "--no-progress-meter --http1.1 --http2 --ipv4 --ipv6 --no-buffer --globoff"), long_valued=_long(
    "--max-time --connect-timeout --user-agent --range --retry --retry-delay --max-redirs"))
_WEB_ADDRESS = re.compile(r"^https?://[^\s@]+$", re.I)


def _curl(words):
    plain, index = [], 0
    while index < len(words):
        if words[index] in ("-X", "--request") and index + 1 < len(words):
            if words[index + 1].upper() not in ("GET", "HEAD"):
                return CARD
            index += 2
            continue
        plain.append(words[index])
        index += 1
    operands = operands_of(plain, _CURL_OPTIONS)
    return _free_if(bool(operands) and all(_WEB_ADDRESS.match(operand) for operand in operands))


_PING = _options_only(Options(flags="qnv46DOaA", valued="cIiWwst"))
_NVIDIA_SMI = _options_only(Options(flags="Lqx", valued="idl", long_flags=_long("--list-gpus --query --xml-format"),
                                    long_valued=_long("--id --display --loop --loop-ms --query-gpu --query-compute-apps "
                                                      "--format --query-supported-clocks")), most_operands=0)
_XRANDR = _options_only(Options(flags="q", long_flags=_long(
    "--query --listmonitors --listactivemonitors --verbose --current --prop --props --listproviders")), most_operands=0)
_WMCTRL = _options_only(Options(flags="ldmpGx"), most_operands=0)
_SENSORS = _options_only(Options(flags="Aju", long_flags=_long("--no-adapter --fahrenheit")))
_BC = _options_only(Options(flags="lqsw", long_flags=_long("--mathlib --quiet --standard --warn")))
_FFPROBE_VALUED = frozenset({"-v", "-loglevel", "-of", "-print_format", "-select_streams", "-show_entries", "-i"})


def _ffprobe(words):
    options = Options(long_flags=_long("-hide_banner -show_format -show_streams -pretty -count_frames -show_chapters "
                                       "-show_programs -show_error"), long_valued=_FFPROBE_VALUED)
    return _free_if(operands_of(words, options) is not None)


def _ffmpeg(words):
    options = Options(long_flags=_long("-hide_banner"), long_valued=_long("-i -v -loglevel"))
    return _free_if(operands_of(words, options) == [] and "-i" in words)


def _any_options_then_verb(allowed, prefixes=(), no_verb=FREE, denied=(), valued=frozenset()):
    def judge(words):
        if uses(words, denied):
            return CARD
        index = 0
        while index < len(words) and words[index].startswith("-") and words[index] != "--":
            index += 2 if words[index] in valued else 1
        if index < len(words) and words[index] == "--":
            index += 1
        if index >= len(words):
            return no_verb
        verb = words[index]
        return _free_if(verb in allowed or verb.startswith(prefixes))
    return judge


_SYSTEMCTL = _any_options_then_verb(
    frozenset({"status", "show", "cat", "help"}), prefixes=("list-", "is-"), denied=("-H", "--host", "-M", "--machine"),
    valued=frozenset({"-t", "--type", "-p", "--property", "--state", "-n", "--lines", "-o", "--output", "--root",
                      "--image", "-P", "--what", "--kill-whom", "-s", "--signal", "--job-mode", "--timestamp"}))
_LOGINCTL = _any_options_then_verb(frozenset({"session-status", "user-status", "seat-status"}),
                                   prefixes=("list-", "show-"), denied=("-H", "--host", "-M", "--machine"),
                                   valued=frozenset({"-p", "--property", "-n", "--lines", "-o", "--output"}))
_STATUS_ONLY_CTL = _any_options_then_verb(frozenset({"status", "show", "timesync-status", "show-timesync"}),
                                          prefixes=("list-",), denied=("-H", "--host", "-M", "--machine"),
                                          valued=frozenset({"-p", "--property"}))
_FLATPAK = _any_options_then_verb(frozenset({"list", "info", "search", "remotes", "remote-ls", "remote-info", "history",
                                             "ps", "documents", "permissions", "permission-show"}), no_verb=CARD)
_SNAP = _any_options_then_verb(frozenset({"list", "info", "find", "search", "version", "services", "changes", "change",
                                          "tasks", "connections", "interfaces", "aliases", "logs", "get", "model",
                                          "help"}), no_verb=CARD)
_APT = _any_options_then_verb(frozenset({"list", "show", "search", "policy", "depends", "rdepends", "showsrc",
                                         "madison", "help"}), no_verb=CARD,
                              denied=("-o", "--option", "-c", "--config-file"))
_APT_CACHE = _any_options_then_verb(frozenset({"policy", "show", "showpkg", "showsrc", "search", "depends", "rdepends",
                                               "madison", "pkgnames", "stats", "unmet"}), no_verb=CARD,
                                    denied=("-o", "--option", "-c", "--config-file"))
_DNF = _any_options_then_verb(frozenset({"list", "info", "search", "repolist", "provides", "repoquery"}), no_verb=CARD)
_BREW = _any_options_then_verb(frozenset({"list", "ls", "info", "search", "config", "doctor", "outdated", "deps",
                                          "uses", "leaves"}), no_verb=CARD)
_PIPX = _any_options_then_verb(frozenset({"list", "environment"}), no_verb=CARD)
_PACTL = _any_options_then_verb(frozenset({"list", "info", "stat", "help"}), prefixes=("get-",), no_verb=CARD,
                                valued=frozenset({"-f", "--format", "-s", "--server"}))
_GSETTINGS_VERBS = _any_options_then_verb(frozenset({"get", "list-schemas", "list-relocatable-schemas", "list-keys",
                                                     "list-children", "range", "describe", "writable", "help"}),
                                          no_verb=CARD, valued=frozenset({"--schemadir"}))
_PRIVATE_SETTING = re.compile(r"pass|secret|token|credential|cookie|auth", re.I)


def _gsettings(words):
    if any(_PRIVATE_SETTING.search(word) for word in words):
        return CARD
    return _GSETTINGS_VERBS(words)


_XDG_MIME = _any_options_then_verb(frozenset({"query"}), no_verb=CARD)
_DPKG_ACTIONS = frozenset({
    "-l", "--list", "-L", "--listfiles", "-s", "--status", "-S", "--search", "-p", "--print-avail", "-c", "--contents",
    "-I", "--info", "--print-architecture", "--print-foreign-architectures", "--get-selections", "--compare-versions",
    "-V", "--verify", "--audit", "-C"})


def _dpkg(words):
    options = [word for word in words if word.startswith("-")]
    return _free_if(bool(options) and all(option in _DPKG_ACTIONS for option in options))


_PIP_VERBS = frozenset({"list", "show", "freeze", "check", "index", "debug", "inspect", "help"})
_PIP_OPTIONS = Options(flags="vqhVoulef", long_flags=_long(
    "--verbose --quiet --isolated --no-input --no-color --disable-pip-version-check --version --help "
    "--require-virtualenv --outdated --uptodate --editable --local --user --not-required --exclude-editable "
    "--include-editable --pre --files --all --global --site"), long_valued=_long("--format --exclude"))


def _pip(words):
    operands = operands_of(words, _PIP_OPTIONS)
    if operands is None:
        return CARD
    if not operands:
        return _free_if(bool(set(words) & {"--version", "-V", "--help", "-h"}))
    verb = operands[0]
    if verb == "cache":
        return _free_if(operands[1:2] in (["list"], ["dir"], ["info"]))
    if verb == "config":
        return CARD
    return _free_if(verb in _PIP_VERBS)


_IP_OBJECTS = frozenset({"a", "addr", "address", "l", "link", "r", "ro", "route", "n", "neigh", "neighbour",
                         "neighbor", "ru", "rule", "maddr", "maddress", "netconf", "ntable", "tunnel", "-"})
_IP_VERBS = frozenset({"show", "list", "ls", "lst", "get"})
_IP_FLAGS = frozenset({"-4", "-6", "-br", "-brief", "-c", "-color", "-s", "-stats", "-statistics", "-d", "-details",
                       "-j", "-json", "-p", "-pretty", "-o", "-oneline", "-h", "-human", "-t", "-timestamp"})


def _ip(words):
    index = 0
    while index < len(words) and words[index].startswith("-"):
        if words[index].split("=", 1)[0] not in _IP_FLAGS:
            return CARD
        index += 1
    rest = words[index:]
    if not rest or rest[0] not in _IP_OBJECTS:
        return CARD
    return _free_if(len(rest) == 1 or rest[1] in _IP_VERBS)


_NMCLI_VALUED = frozenset({"-f", "--fields", "-m", "--mode", "-c", "--colors", "-e", "--escape", "-g", "--get-values",
                           "-w", "--wait"})
_NMCLI_OBJECTS = frozenset({"device", "dev", "d", "connection", "conn", "con", "c", "general", "gen", "g"})
_NMCLI_SHOW_SECRETS = "show-secrets"
_NMCLI_FIELD_OPTIONS = ("fields", "get-values")
_NMCLI_SECRET_FIELD = re.compile(r"psk|pass|secret|key|pin|wep|leap|token|802-1x|vpn", re.I)


def _nmcli_option_name(word):
    return word.lstrip("-").split("=", 1)[0]


def _nmcli_shows_secrets(words):
    for position, word in enumerate(words):
        if not word.startswith("-") or word in ("-", "--"):
            continue
        name = _nmcli_option_name(word)
        if name and _NMCLI_SHOW_SECRETS.startswith(name):
            return True
        if name and any(option.startswith(name) for option in _NMCLI_FIELD_OPTIONS):
            value = word.split("=", 1)[1] if "=" in word else (words[position + 1] if position + 1 < len(words) else "")
            if _NMCLI_SECRET_FIELD.search(value):
                return True
    return False


def _nmcli(words):
    if _nmcli_shows_secrets(words):
        return CARD
    index = 0
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in _NMCLI_VALUED else 1
    rest = words[index:]
    if not rest or rest[0] not in _NMCLI_OBJECTS:
        return CARD
    if len(rest) == 1 or rest[1] in ("status", "show"):
        return FREE
    return _free_if(rest[1] == "wifi" and rest[2:3] in ([], ["list"]))


_JQ_LOADS_FILES = ("-L", "--library-path", "-f", "--from-file")
_JQ_MODULE_WORDS = re.compile(r"\b(?:import|include|modulemeta|get_search_list)\b")
_JQ_ENVIRONMENT = re.compile(r"\$ENV\b|(?<![.\w$])env\b")
_JQ_DECODED_ESCAPE = re.compile(r"\\[^(ntr\"\\/bf]")


def _jq(words):
    if uses(words, _JQ_LOADS_FILES):
        return CARD
    return _free_if(not any(_JQ_MODULE_WORDS.search(word) or _JQ_ENVIRONMENT.search(word)
                            or _JQ_DECODED_ESCAPE.search(word) for word in words))


_PS_VALUED_SHORT = "oOpuUgGtCqsk"
_PS_VALUED_LONG = frozenset({"--format", "--sort", "--pid", "--ppid", "--user", "--User", "--group", "--Group",
                             "--tty", "--cols", "--columns", "--rows", "--lines", "--width", "--sid", "--quick-pid"})
_PS_SHOWS_ENVIRONMENT_BSD = "e"
_PS_SHOWS_ENVIRONMENT_UNIX = "E"
_PS_BSD_FALLBACK = frozenset("ux")


def _ps_shows_environments(word, letters):
    if not word.startswith("-"):
        return _PS_SHOWS_ENVIRONMENT_BSD in letters
    read_as_bsd = _PS_SHOWS_ENVIRONMENT_BSD in letters and bool(set(letters) & _PS_BSD_FALLBACK)
    return _PS_SHOWS_ENVIRONMENT_UNIX in letters or read_as_bsd


def _ps(words):
    index = 0
    while index < len(words):
        word = words[index]
        index += 1
        if word.startswith("--"):
            index += 1 if word in _PS_VALUED_LONG else 0
            continue
        letters = word[1:] if word.startswith("-") else word
        if _ps_shows_environments(word, letters):
            return CARD
        index += 1 if letters and letters[-1] in _PS_VALUED_SHORT else 0
    return FREE


def _xdg_open(words):
    return OPENS_A_FILE if len(words) == 1 and not words[0].startswith("-") else CARD


def _makes_files(options):
    def judge(words):
        return MAKES_FILES if operands_of(words, options) else CARD
    return judge


_MKDIR = _makes_files(Options(flags="pv", valued="m", long_flags=_long("--parents --verbose"),
                              long_valued=_long("--mode")))
_TOUCH = _makes_files(Options(flags="acmh", valued="dtr", long_flags=_long("--no-create --no-dereference"),
                              long_valued=_long("--date --reference --time")))
_CODE = _options_only(Options(flags="nrgwda", long_flags=_long(
    "--goto --wait --new-window --reuse-window --diff --add --version --help")), verdict=OPENS_AN_EDITOR)
_CODE_SUBCOMMANDS = frozenset({"tunnel", "serve-web", "chat"})


def _code(words):
    if any(word in _CODE_SUBCOMMANDS for word in words[:1]):
        return CARD
    return _CODE(words)


_SCRIPT_RUNNERS = {
    "npm": frozenset({"test", "t", "tst", "run", "run-script", "start", "stop", "restart"}),
    "pnpm": frozenset({"test", "t", "run", "run-script", "start"}),
    "yarn": frozenset({"test", "run", "start"}),
}
_RUNS_A_SCRIPT_BY_NAME = frozenset({"run", "run-script", "rum", "urn"})
PACKAGE_MANAGERS = frozenset({"npm", "pnpm", "yarn", "npx", "pnpx", "bun", "bunx", "corepack"})
_PRINTS_VARIABLES = frozenset({"env", "printenv", "set", "gv", "get-variable"})
_DETAILS_WITH_VARIABLES = {
    "systemctl": frozenset({"show", "cat", "show-environment"}),
    "nerdctl": frozenset({"inspect", "config", "convert"}),
}


_WINDOWS_PROGRAM_ENDING = re.compile(r"\.(?:exe|cmd|bat|com|ps1)$", re.I)


def program_name(name):
    return _WINDOWS_PROGRAM_ENDING.sub("", name)


def prints_variables(name, words):
    name = program_name(name)
    if name in _PRINTS_VARIABLES:
        return True
    if name in _DETAILS_WITH_VARIABLES:
        return not (_DETAILS_WITH_VARIABLES[name] | _PRINTS_VARIABLES).isdisjoint(words)
    if name not in PACKAGE_MANAGERS:
        return False
    if judge(name, words) == CARD or not (_PRINTS_VARIABLES | _RUNS_A_SCRIPT_BY_NAME).isdisjoint(words[1:]):
        return True
    named = _scripts_named(name, words)[:1] if words[0] in _RUNS_A_SCRIPT_BY_NAME else []
    return any(script.partition(":")[0] not in project_tools.USUAL_TASKS for script in named)


_PACKAGE_READS = {
    "npm": frozenset({"ls", "list", "ll", "la", "view", "info", "show", "v", "search", "s", "se", "find", "outdated",
                      "root", "prefix", "help", "explain", "why", "query", "doctor", "ping", "whoami", "fund"}),
    "pnpm": frozenset({"ls", "list", "ll", "outdated", "why", "root", "bin", "view", "info", "help"}),
    "yarn": frozenset({"list", "info", "why", "outdated", "help"}),
}
_PACKAGE_OPTIONS = Options(flags="sgla", long_flags=_long(
    "--silent --json --global --long --parseable --all --production --dev --prod --no-fund --no-audit"),
    long_valued=_long("--depth --omit"))
_SCRIPT_OPTIONS = Options(flags="s", long_flags=_long("--silent --if-present"))


def _package_manager(name):
    def judge(words):
        if words in (["--version"], ["-v"], ["--help"]):
            return FREE
        verb, rest = words[0] if words else "", words[1:]
        if verb in _SCRIPT_RUNNERS[name]:
            return RUNS_PROJECT_CODE if operands_of(rest, _SCRIPT_OPTIONS) is not None else CARD
        operands = operands_of(rest, _PACKAGE_OPTIONS)
        if operands is None:
            return CARD
        if verb in ("config", "c"):
            if operands[:1] == ["get"]:
                return _free_if(len(operands) > 1 and not any(map(_PRIVATE_PACKAGE_KEY.search, operands[1:])))
            return _free_if(operands[:1] in (["list"], ["ls"]) and not uses(rest, ("--json",)))
        if verb == "audit" or (verb == "version" and name == "npm"):
            return _free_if(not operands)
        return _free_if(verb in _PACKAGE_READS[name])
    return judge


def _lines_of(*shapes):
    return re.compile("|".join(shapes))


def _one_of(names):
    return rf"(?:{'|'.join(map(re.escape, names.split()))})"


_NPM_SETTINGS = _one_of(
    "registry save save-exact save-prefix save-workspace-protocol engine-strict package-lock lockfile legacy-peer-deps strict-peer-deps "
    "strict-peer-dependencies auto-install-peers shamefully-hoist hoist hoist-pattern[] public-hoist-pattern[] "
    "link-workspace-packages prefer-workspace-packages shared-workspace-lockfile resolution-mode prefer-frozen-lockfile ignore-scripts "
    "fund audit audit-level update-notifier loglevel progress color access provenance tag-version-prefix always-auth strict-ssl "
    "fetch-retries fetch-timeout maxsockets")
_YARN_SETTINGS = _one_of(
    "registry lastUpdateCheck network-timeout network-concurrency save-prefix ignore-engines version-tag-prefix version-git-message "
    "disable-self-update-check workspaces-experimental strict-ssl")
_YARN_YAML_SETTINGS = _one_of(
    "npmRegistryServer npmPublishRegistry npmPublishAccess npmAuthToken npmAlwaysAuth npmScopes npmRegistries enableTelemetry "
    "enableGlobalCache enableMirror enableColors enableProgressBars enableMessageNames enableTimers enableHyperlinks enableScripts "
    "enableImmutableInstalls enableStrictSsl compressionLevel defaultSemverRangePrefix nmHoistingLimits nmMode nmSelfReferences "
    "packageExtensions supportedArchitectures checksumBehavior httpTimeout httpRetry networkConcurrency logFilters pnpMode "
    "pnpFallbackMode preferInteractive winLinkType catalog catalogs")
_PNPM_YAML_SETTINGS = _one_of(
    "packages catalog catalogs catalogMode overrides onlyBuiltDependencies neverBuiltDependencies ignoredBuiltDependencies "
    "patchedDependencies peerDependencyRules allowedDeprecatedVersions packageExtensions savePrefix saveExact saveWorkspaceProtocol "
    "autoInstallPeers strictPeerDependencies shamefullyHoist hoist hoistPattern publicHoistPattern linkWorkspacePackages "
    "preferWorkspacePackages sharedWorkspaceLockfile resolutionMode minimumReleaseAge minimumReleaseAgeExclude engineStrict "
    "supportedArchitectures updateConfig dedupePeerDependents injectWorkspacePackages registries")
_LINKERS = "[\"']?(?:node-modules|pnp|pnpm|hoisted|isolated)[\"']?"
_BUN_SETTINGS = _one_of(
    "telemetry logLevel registry exact production optional dev peer saveTextLockfile frozenLockfile dryRun linker dir disable "
    "disableManifest save print coverage coverageThreshold coverageSkipTestFiles")
_PLAIN_PROJECT_SETTINGS = {
    ".npmrc": _lines_of(rf"\s*node-linker\s*=\s*{_LINKERS}\s*", rf"\s*(?:{_NPM_SETTINGS}|@[\w.-]+:registry)\s*(?:=.*)?",
                        r"\s*//[\w./:@%-]+:(?:_authToken|_auth|_password|username|email|always-auth)\s*=.*"),
    ".yarnrc": _lines_of(rf"""(?:{_YARN_SETTINGS}|"@[\w.-]+:registry")\s+(?:"[^"]*"|[\w./-]+)\s*"""),
    ".yarnrc.yml": _lines_of(rf"nodeLinker:\s+{_LINKERS}\s*", rf"{_YARN_YAML_SETTINGS}:(?:\s.*)?", r"\s+.*"),
    "pnpm-workspace.yaml": _lines_of(rf"nodeLinker:\s+{_LINKERS}\s*", rf"{_PNPM_YAML_SETTINGS}:(?:\s.*)?", r"-?\s+.*"),
    "bunfig.toml": _lines_of(r"\[(?:install|install\.cache|install\.lockfile|test)\]\s*", rf"{_BUN_SETTINGS}\s*=.*"),
    **dict.fromkeys((".pnpmfile.cjs", ".pnpmfile.mjs", "package.yaml", "package.json5"), _lines_of(r"(?!)")),
}
PACKAGE_FILE = "package.json"
PROJECT_SETTINGS = (PACKAGE_FILE, *_PLAIN_PROJECT_SETTINGS)
_PLAIN_MANAGER = re.compile(r"(?:npm|pnpm|yarn|bun)@[\w.^~<>=*| -]+(?:\+sha\d+\.[\w=/+-]+)?")
_CHOOSES_A_PROGRAM = frozenset({"scriptShell", "script-shell", "yarnPath", "yarn-path", "nodeLinker", "node-linker"})
_STARTS_A_COMMENT = {".npmrc": ("#", ";")}


def _package_is_plain(package):
    if not isinstance(package, dict):
        return False
    engine = (package.get("devEngines") or {}).get("packageManager")
    engines = engine if isinstance(engine, list) else [engine] if engine else []
    managers = [package["packageManager"]] if "packageManager" in package else []
    managers += [f"{each.get('name')}@{each.get('version', '*')}" for each in engines]
    settings = [package, *(package.get(name) or {} for name in ("pnpm", "config"))]
    return all(_PLAIN_MANAGER.fullmatch(str(each)) for each in managers) and all(map(_CHOOSES_A_PROGRAM.isdisjoint, settings))


def project_settings_are_plain(file_name, text):
    if file_name == PACKAGE_FILE:
        return _package_is_plain(json.loads(text))
    comments = _STARTS_A_COMMENT.get(file_name, "#")
    lines = [line for line in text.split("\n") if line.strip() and not line.lstrip().startswith(comments)]
    return not any(line[0].isspace() for line in lines[:1]) and all(map(_PLAIN_PROJECT_SETTINGS[file_name].fullmatch, lines))


_SCRIPTS_OF_A_RESTART = ("stop", "start")
_SHORT_FOR_A_SCRIPT = {"t": "test", "tst": "test"}


def _scripts_named(name, words):
    verb, operands = words[0] if words else "", operands_of(words[1:], _SCRIPT_OPTIONS) or []
    if verb not in _SCRIPT_RUNNERS.get(name, ()):
        return []
    return operands if verb in _RUNS_A_SCRIPT_BY_NAME else [_SHORT_FOR_A_SCRIPT.get(verb, verb), *operands]


def scripts_started(name, words):
    script, *handed_on = _scripts_named(program_name(name), words) or [""]
    named = [script, *(_SCRIPTS_OF_A_RESTART if script == "restart" else ())] if script else []
    return [(before + each, [] if before else handed_on) for each in named for before in ("pre", "", "post")]


def is_a_usual_step(name, words, program):
    return "/" not in program and judge(program_name(name), words) != CARD


_CHANGES_THE_FOLDER = frozenset({"cd", "pushd", "popd"})
_SHOWS_A_FILE = frozenset({
    "cat", "tac", "head", "tail", "nl", "cut", "fold", "fmt", "rev", "column", "paste", "comm", "join", "expand", "unexpand", "od",
    "hexdump", "strings", "base32", "base64", "basenc", "cmp", "diff", "grep", "egrep", "fgrep", "zgrep", "rgrep", "rg", "ag",
    "zcat", "bzcat", "xzcat", "zstdcat", "lz4cat", "less", "more", "awk", "gawk", "mawk", "nawk", "sed", "gsed", "sort", "uniq",
    "xxd", "jq", "type", "get-content", "gc", "select-string", "sls", "findstr", "gzip", "gunzip", "bzip2", "bunzip2", "xz", "unxz",
    "zstd", "unzstd", "lz4"})
_SEARCHES_THE_FOLDER = frozenset({"rg", "ag", "rgrep"})
_SEARCHES_DEEPER = ("-r", "-R", "--recursive", "--dereference-recursive", "-d", "--directories")
_SHOWS_A_FILE_AS_A_MODULE = "json.tool"
_TAKES_A_PROGRAM_FIRST = frozenset({"awk", "gawk", "mawk", "nawk", "sed", "gsed", "jq"})


def only_reads(name, words):
    return name not in _CHANGES_THE_FOLDER and judge(name, words) in (FREE, READS_A_REPOSITORY)


def shows_a_named_file(name, words):
    if name not in _SHOWS_A_FILE:
        return bool(_PYTHON.match(name)) and _SHOWS_A_FILE_AS_A_MODULE in words
    if name in _SEARCHES_THE_FOLDER or (name in _SEARCHED_BY and uses(words, _SEARCHES_DEEPER)):
        return True
    named = [word for word in words if not word.startswith("-") and not word.isdigit()]
    texts = [*searched_texts(name, words), *(named[:1] if name in _TAKES_A_PROGRAM_FIRST else ())]
    return any(word not in texts for word in named)


_PRIVATE_PACKAGE_KEY = re.compile(r"auth|token|pass|secret|cert|key|//", re.I)


_CARGO_OPTIONS = Options(flags="qvr", valued="pj", long_flags=_long(
    "--quiet --verbose --release --workspace --all --all-targets --all-features --no-default-features --offline --locked --frozen --no-deps"),
    long_valued=_long("--package --features --color --target --format-version --depth --edges --limit"))
_CARGO_READS = frozenset({"metadata", "tree", "version", "search", "locate-project", "pkgid", "verify-project",
                          "read-manifest", "help"})


def _cargo(words):
    if words in (["--version"], ["-V"], ["--help"]):
        return FREE
    if words[:1] and words[0] in _CARGO_READS:
        return _free_if(operands_of(words[1:], _CARGO_OPTIONS) is not None)
    return _project_tool("cargo", words)


_GO_READS = {
    "version": Options(), "help": Options(), "env": Options(long_flags=_long("-json")),
    "list": Options(long_flags=_long("-m -json -deps -e -test -find -compiled -u -versions -retracted"), long_valued=_long("-f")),
    "doc": Options(flags="u", long_flags=_long("-all -src -short"))}


def _go(words):
    if words in (["--version"], ["version"], ["help"]):
        return FREE
    if words[:1] and words[0] in _GO_READS:
        return _free_if(operands_of(words[1:], _GO_READS[words[0]]) is not None)
    return _project_tool("go", words)


_LISTINGS = {
    "gh": (("pr list", "pr view", "pr status", "pr checks", "pr diff", "issue list", "issue view", "issue status", "repo view", "repo list",
            "run list", "run view", "release list", "release view", "workflow list", "workflow view", "label list", "auth status"),
           Options(valued="LsRlAB", long_flags=_long("--comments --log --log-failed --name-only"),
                   long_valued=_long("--limit --state --repo --label --author --assignee --base --branch --json --search --workflow --job"))),
    "kubectl": (("get", "describe", "logs", "top", "version", "cluster-info", "api-resources", "api-versions", "explain",
                 "config get-contexts", "config current-context", "rollout status", "rollout history"),
                Options(flags="Aw", valued="nloc", long_flags=_long("--all-namespaces --watch --show-labels --client --previous --all-containers"),
                        long_valued=_long("--namespace --selector --output --container --tail --since --context --sort-by"))),
    "terraform": (("version", "state list", "workspace list", "workspace show"), Options()),
    "docker": (("ps", "images", "logs", "version", "info", "stats", "top", "port", "history", "container ls", "image ls", "volume ls", "network ls",
                "system df", "context ls", "compose ps", "compose logs", "compose ls", "compose images", "compose version"),
               Options(flags="aqst", valued="n", long_flags=_long("--all --quiet --size --no-trunc --timestamps --no-stream"),
                       long_valued=_long("--tail --since --until --last"))),
}
_PLAIN_LISTED = re.compile(r"[\w.:/@#-]+(?:,[\w.:/@#-]+)*")
_PRIVATE_LISTED = re.compile(r"secret|configmap|\bcm\b|token", re.I)


def lists_or_reads(name, words):
    verbs, options = _LISTINGS.get(name, ((), Options()))
    operands = operands_of(words, options)
    if not operands or not all(map(_PLAIN_LISTED.fullmatch, operands)) or any(map(_PRIVATE_LISTED.search, words)):
        return False
    return operands[0] in verbs or " ".join(operands[:2]) in verbs


_RUFF_CHECK = Options(flags="qe", long_flags=_long(
    "--quiet --diff --show-fixes --statistics --no-cache --exit-zero --preview --no-fix --show-files --show-settings"),
    long_valued=_long("--select --ignore --extend-select --extend-ignore --output-format --line-length "
                      "--target-version --exclude"))


def _ruff(words):
    if words in (["--version"], ["version"], ["--help"]):
        return FREE
    if not words or words[0] not in ("check", "format"):
        return CARD
    rest = words[1:]
    if words[0] == "format" and not uses(rest, ("--check", "--diff")):
        return CARD
    options = Options(flags=_RUFF_CHECK.flags, long_flags=_RUFF_CHECK.long_flags | {"--check"},
                      long_valued=_RUFF_CHECK.long_valued)
    return _free_if(operands_of(rest, options) is not None)


_BLACK = Options(flags="qvSC", valued="lt", long_flags=_long(
    "--check --diff --color --no-color --fast --skip-string-normalization --quiet --verbose --version --help"),
    long_valued=_long("--line-length --target-version --exclude --include --extend-exclude"))


def _black(words):
    if words in (["--version"], ["--help"]):
        return FREE
    return _free_if(operands_of(words, _BLACK) is not None and uses(words, ("--check", "--diff")))


_PYTHON_PROJECT_TOOLS = frozenset({"pytest", "unittest", "mypy", "flake8", "pylint"})


def _python_module(module, rest):
    if module in _PYTHON_PROJECT_TOOLS:
        return _project_tool(module, rest)
    if module == "pip":
        return _pip(rest)
    if module == "json.tool":
        operands = operands_of(rest, Options(long_flags=_long("--sort-keys --no-ensure-ascii --json-lines --compact "
                                                              "--tab --no-indent"), long_valued=_long("--indent")))
        return _free_if(operands is not None and len(operands) <= 1)
    if module in ("platform", "sysconfig", "site", "py_compile", "compileall", "pyflakes"):
        return FREE
    return CARD


_PYTHON = re.compile(r"^(?:py|python\d*(?:\.\d+)?|pypy\d*)$")


def _python(words):
    if words and set(words) <= {"--version", "-V", "-VV", "--help", "-h"}:
        return FREE
    if len(words) >= 2 and words[0] == "-m":
        verdict = _python_module(words[1], words[2:])
        return RUNS_A_PYTHON_MODULE if verdict == FREE else verdict
    return CARD


def unittest_modules(name, words):
    if not _PYTHON.match(name) or words[:2] != ["-m", "unittest"]:
        return []
    named = words[2:]
    return [word for before, word in zip(["", *named], named) if not word.startswith("-") and before != "-k" and word != "discover"]


def _names_handed_to_a_script(words):
    operands = operands_of(words[1:], _SCRIPT_OPTIONS) or []
    handed_on = operands[1:] if words[0] in _RUNS_A_SCRIPT_BY_NAME else operands
    return project_tools.names_in("", handed_on)


def names_in(name, words):
    if words[:1] and words[0] in _SCRIPT_RUNNERS.get(name, ()):
        return _names_handed_to_a_script(words)
    if not _PYTHON.match(name) or words[:1] != ["-m"]:
        return project_tools.names_in(name, words)
    tool, rest = words[1], words[2:]
    if tool == "unittest" and rest[:1] == ["discover"]:
        return project_tools.names_in(tool, rest[1:])
    return project_tools.names_in(tool, rest)


_GIT_GLOBAL_FLAGS = frozenset({"--no-pager", "-P", "-p", "--paginate", "--no-replace-objects", "--literal-pathspecs",
                               "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks"})
_GIT_DENIED = ("--output", "--output-directory", "--open-files-in-pager", "--upload-pack", "--receive-pack", "--exec",
               "--config", "--config-env", "--template", "--git-dir", "--work-tree", "--exec-path")
_GIT_READS = frozenset({
    "status", "log", "diff", "show", "shortlog", "blame", "annotate", "ls-files", "ls-tree", "ls-remote", "rev-parse",
    "rev-list", "describe", "show-ref", "show-branch", "cat-file", "count-objects", "diff-tree", "diff-files",
    "diff-index", "merge-base", "name-rev", "for-each-ref", "var", "whatchanged", "check-ignore", "check-attr",
    "cherry", "range-diff", "help", "version"})
_GIT_HOOKED = frozenset({"commit", "pull", "switch", "stash", "fetch", "add"})
_GIT_HELP_IN_A_BROWSER = ("-w", "--web")
_GIT_STASH_VERBS = frozenset({"list", "show", "push", "save", "pop", "apply"})
_GIT_LISTING = frozenset({"-l", "--list", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at"})
_GIT_BRANCH = Options(flags="arvlis", long_flags=_long(
    "--all --remotes --verbose --list --show-current --merged --no-merged --contains --no-contains --color --no-color "
    "--column --no-column --ignore-case"), long_valued=_long("--sort --format --points-at"))
_GIT_TAG = Options(flags="ln", long_flags=_long("--list --contains --no-contains --merged --no-merged --column "
                                               "--no-column"), long_valued=_long("--sort --format --points-at"))
_GIT_CONFIG = Options(flags="z", long_flags=_long(
    "--get --get-all --global --system --local --show-origin --show-scope --name-only --null --bool --int --path "
    "--includes --no-includes --all"), long_valued=_long("--type --default"))
_GIT_CONFIG_PRIVATE_KEY = re.compile(
    r"credential|extraheader|token|pass|secret|cookie|auth|proxy|insteadof|url$|sshcommand", re.I)
_GIT_CONFIG_KEY = re.compile(r"^[A-Za-z][\w-]*(?:\.[^\s]+)?\.[A-Za-z][\w-]*$")
_GIT_SWITCH = Options(flags="dqtm", valued="cC", long_flags=_long("--detach --quiet --track --no-track --guess "
                                                                  "--no-guess --merge"),
                      long_valued=_long("--create --force-create"))
_GIT_STASH = Options(flags="ukqa", valued="m", long_flags=_long("--include-untracked --keep-index --quiet --all "
                                                                "--index"), long_valued=_long("--message"))
_GIT_FETCH = Options(flags="pPtqvfj", valued="j", long_flags=_long(
    "--all --prune --prune-tags --tags --quiet --verbose --dry-run --unshallow --force --no-tags --multiple --ff-only "
    "--no-ff --ff --rebase --no-rebase --autostash --no-edit --no-recurse-submodules"), long_valued=_long(
    "--depth --jobs"))
_GIT_COMMIT = Options(flags="aqvsnm", valued="m", long_flags=_long(
    "--all --quiet --verbose --signoff --amend --no-edit --allow-empty --no-verify --short --dry-run"),
    long_valued=_long("--message"))
_GIT_ADD = Options(flags="AuvnNf", long_flags=_long("--all --update --verbose --dry-run --intent-to-add "
                                                    "--ignore-removal --no-all --force --renormalize"))


_GIT_PUSH = Options(flags="ufdnqv", long_flags=_long(
    "--set-upstream --force --force-with-lease --delete --dry-run --quiet --verbose --tags --follow-tags --all --porcelain --progress"))
_GIT_PUSHED_PLAINLY = re.compile(r"(?:[\w-][\w.-]*(?: \+?[\w-][\w./:-]*)*)?")
_GIT_HOOKS_OF_A_PUSH = frozenset({"pre-push", "reference-transaction"})
_GIT_HOOKS_OF_A_COMMIT = frozenset({"pre-commit", "prepare-commit-msg", "commit-msg", "post-commit", "post-rewrite", "post-index-change",
                                    "pre-auto-gc", "reference-transaction"})


def git_hooks_started(words):
    _folders, verb, rest = git_parts(words)
    if verb == "push":
        pushed = operands_of(rest, _GIT_PUSH)
        return _GIT_HOOKS_OF_A_PUSH if pushed is not None and _GIT_PUSHED_PLAINLY.fullmatch(" ".join(pushed)) else None
    return _GIT_HOOKS_OF_A_COMMIT if verb in ("add", "commit", "fetch") and _git(words) != CARD else None


_GIT_PATH_IN_A_VERSION = re.compile(r"^[^:{]*:(?:[0-3]:)?(?![/(!^:]).+")
_GIT_QUIET = re.compile(
    r"^(?:--(?:oneline|graph|stat|shortstat|numstat|name-only|name-status|all|decorate|no-decorate|abbrev-commit|reverse"
    r"|first-parent|merges|no-merges|follow|cached|staged|date|since|until|after|before|author|committer|grep|max-count"
    r"|skip|format|pretty|branches|tags|remotes|no-color|color|topo-order|date-order|no-patch|quiet)(?:=.*)?"
    r"|-\d+|-n\d*|-s|-i|-q|--)$")
_GIT_SUMMARY = frozenset({"--stat", "--shortstat", "--numstat", "--name-only", "--name-status", "--no-patch", "-s", "--quiet"})
_GIT_SHOWS_CHANGES = frozenset({"show", "diff", "whatchanged", "diff-tree", "diff-index", "diff-files", "range-diff"})
_GIT_SHOWS_NO_FILES = frozenset({
    "", "shortlog", "blame", "annotate", "ls-files", "ls-tree", "ls-remote", "rev-parse", "rev-list", "describe", "show-ref",
    "show-branch", "count-objects", "merge-base", "name-rev", "for-each-ref", "var", "check-ignore", "check-attr", "cherry",
    "help", "version", "branch", "tag", "remote", "config", "submodule", "switch", "checkout", "fetch", "pull", "merge",
    "init", "gc", "reset", "restore", "rm", "mv", "clean", "rebase"})
_GIT_STASHES_ALL = ("-a", "--all", "-u", "--include-untracked")


def git_picks_up_files(verb, rest, is_file):
    is_quiet = all(_GIT_QUIET.match(word) for word in rest if word.startswith("-"))
    operands = [word for word in rest if not word.startswith("-")]
    named = rest[rest.index("--") + 1:] if "--" in rest else operands
    names_files = bool(named) and all(map(is_file, named))
    if verb in ("add", "stage"):
        return not names_files
    if verb in ("show", "cat-file") and operands and all(map(_GIT_PATH_IN_A_VERSION.match, operands)):
        return False
    if verb in _GIT_SHOWS_CHANGES:
        return not names_files and not (is_quiet and bool(_GIT_SUMMARY & set(rest)))
    if verb in ("log", "reflog"):
        return not is_quiet and not ("--" in rest and names_files)
    if verb == "grep":
        return not ("--" in rest and names_files)
    if verb == "stash":
        return not is_quiet if rest[:1] in (["show"], ["list"]) else uses(rest, _GIT_STASHES_ALL)
    if verb in ("status", "commit"):
        return uses(rest, ("-v", "--verbose"))
    if verb == "worktree":
        return rest[:1] != ["list"]
    return verb not in _GIT_SHOWS_NO_FILES


_GIT_ADDS = frozenset({"add", "stage"})
_GIT_ASKS_PER_CHANGE = _GIT_ADDS | {"commit", "stash", "checkout", "restore", "reset"}
_GIT_PER_CHANGE = ("-p", "--patch", "-i", "--interactive", "-e", "--edit")
_GIT_ENTERS_SUBMODULES = ("--recurse-submodules", "--submodule")
_GIT_LAST_VERSIONS = {"show": frozenset({"HEAD"}), "diff": frozenset({"HEAD", "HEAD~1", "HEAD^"}), "grep": frozenset({"HEAD"}),
                      "status": frozenset(), "commit": frozenset()}
_GIT_PATTERN_OPTIONS = ("-e", "-f")


def git_shows_unnamed_files(verb, rest, is_file):
    if verb in _GIT_ASKS_PER_CHANGE and uses(rest, _GIT_PER_CHANGE):
        return True
    return verb not in _GIT_ADDS and git_picks_up_files(verb, rest, is_file)


_GIT_NAMES_ONE_FILE = frozenset({"blame", "annotate"})


def git_shows_content(verb, rest):
    if verb == "stash" and rest[:1] not in (["show"], ["list"]):
        return False
    return (verb in _GIT_NAMES_ONE_FILE or any(map(_GIT_PATH_IN_A_VERSION.match, rest))
            or git_shows_unnamed_files(verb, rest, lambda name: False))


_GIT_PLAIN_SETTINGS = _long(
    "core.repositoryformatversion core.filemode core.bare core.logallrefupdates core.ignorecase core.precomposeunicode "
    "core.symlinks core.autocrlf core.eol core.safecrlf core.longpaths core.quotepath core.untrackedcache core.abbrev "
    "user.name user.email user.signingkey commit.gpgsign tag.gpgsign init.defaultbranch pull.rebase pull.ff push.default "
    "push.autosetupremote push.followtags fetch.prune merge.conflictstyle rebase.autostash rerere.enabled color.ui diff.algorithm "
    "diff.renames diff.colormoved gc.auto maintenance.auto maintenance.strategy lfs.repositoryformatversion")
_GIT_PLAIN_SETTINGS_BY_NAME = _long(
    "remote.url remote.pushurl remote.fetch remote.push remote.prune remote.tagopt remote.gh-resolved branch.remote branch.merge "
    "branch.rebase branch.pushremote branch.description branch.vscode-merge-base branch.gh-merge-base "
    "branch.github-pr-owner-number submodule.url submodule.active submodule.branch submodule.ignore")
_GIT_SETTINGS_LINE = re.compile(
    r"""\s*(?:[#;].*|\[(?P<section>[A-Za-z0-9.-]+)(?P<name>\s+"(?:[^"\\]|\\.)*")?\]\s*|(?P<key>[A-Za-z][A-Za-z0-9-]*)\s*(?:=.*(?<!\\))?)?""")


def git_settings_are_plain(text):
    section, plain = "", frozenset()
    for line in text.split("\n"):
        found = _GIT_SETTINGS_LINE.fullmatch(line)
        if not found:
            return False
        if found["section"]:
            section, plain = found["section"].lower(), _GIT_PLAIN_SETTINGS_BY_NAME if found["name"] else _GIT_PLAIN_SETTINGS
        elif found["key"] and f"{section}.{found['key'].lower()}" not in plain:
            return False
    return True


def git_enters_submodules(rest):
    return uses(rest, _GIT_ENTERS_SUBMODULES)


def git_reaches_past_versions(verb, rest, is_file):
    if verb not in _GIT_LAST_VERSIONS or (verb == "grep" and uses(rest, _GIT_PATTERN_OPTIONS)):
        return True
    operands = [word for word in rest if not word.startswith("-")]
    return not all(word in _GIT_LAST_VERSIONS[verb] or is_file(word) for word in operands[verb == "grep":])


def git_parts(words):
    folders, index = [], 0
    while index < len(words) and words[index].startswith("-"):
        word = words[index]
        if word == "-C" and index + 1 < len(words):
            folders.append(words[index + 1])
            index += 2
        elif word in _GIT_GLOBAL_FLAGS or word in HELP_ONLY:
            index += 1
        else:
            return None, None, None
    if index >= len(words):
        return folders, "", []
    return folders, words[index], words[index + 1:]


def git_is_told_a_program_or_place(words):
    folders, verb, rest = git_parts(words)
    return folders is None or uses(rest, _GIT_DENIED) or (verb == "grep" and uses(rest, ("-O",)))


def _git(words):
    _folders, verb, rest = git_parts(words)
    if git_is_told_a_program_or_place(words):
        return CARD
    if not verb:
        return _free_if(bool(words) and words[-1] in HELP_ONLY)
    verdict = _git_verb(verb, rest)
    if verdict == CARD:
        return CARD
    return RUNS_REPOSITORY_HOOKS if verb in _GIT_HOOKED else READS_A_REPOSITORY


def _git_verb(verb, rest):
    if verb == "ls-remote":
        return _free_if(not any(word.startswith("-") for word in rest))
    if verb == "help":
        return _free_if(not uses(rest, _GIT_HELP_IN_A_BROWSER))
    if verb == "var":
        return _free_if(len(rest) == 1 and not rest[0].startswith("-"))
    if verb in _GIT_READS or verb == "grep":
        return FREE
    checks = {
        "branch": lambda: _git_listing(rest, _GIT_BRANCH), "tag": lambda: _git_listing(rest, _GIT_TAG),
        "remote": lambda: _free_if(rest == []),
        "config": lambda: _git_config(rest), "reflog": lambda: _free_if(not rest or rest[0] == "show" or
                                                                         rest[0].startswith("-")),
        "worktree": lambda: _free_if(rest[:1] == ["list"]), "submodule": lambda: _free_if(rest in ([], ["status"])),
        "switch": lambda: _within(rest, _GIT_SWITCH, 2), "stash": lambda: _git_stash(rest),
        "fetch": lambda: _git_fetch(rest), "pull": lambda: _git_fetch(rest), "commit": lambda: _within(rest, _GIT_COMMIT),
        "add": lambda: _within(rest, _GIT_ADD),
    }
    return checks[verb]() if verb in checks else CARD


def _within(words, options, most=None):
    operands = operands_of(words, options)
    return _free_if(operands is not None and (most is None or len(operands) <= most))


_SEARCHED_LONG = _long(
    "--recursive --line-number --ignore-case --word-regexp --line-regexp --fixed-strings --extended-regexp --perl-regexp "
    "--count --files-with-matches --files-without-match --invert-match --only-matching --quiet --no-messages --with-filename "
    "--no-filename --text --hidden --no-ignore --smart-case --case-sensitive --no-heading --cached --untracked --color "
    "--heading --multiline")
_SEARCHED_LONG_VALUED = _long("--regexp --include --exclude --exclude-dir --glob --type --after-context --before-context "
                              "--context --max-count")
_GREP_SEARCH = Options(flags="rRnilLcvwxoqshHEFPGaIzZUTby", valued="ABCme", long_flags=_SEARCHED_LONG,
                       long_valued=_SEARCHED_LONG_VALUED)
_RG_SEARCH = Options(flags="nilcvwxoqsHIFPSaupzUN", valued="ABCmergtT", long_flags=_SEARCHED_LONG,
                     long_valued=_SEARCHED_LONG_VALUED)
_SEARCHED_BY = {**dict.fromkeys(("grep", "egrep", "fgrep", "zgrep", "rgrep"), _GREP_SEARCH), "rg": _RG_SEARCH,
                "ag": Options(flags="ilcvwoQsS", valued="ABCm"), "ack": Options(flags="ilcvwoQhH", valued="ABCm")}
_GIT_MESSAGES = {"commit": _GIT_COMMIT, "stash": _GIT_STASH,
                 "tag": Options(flags="afs", valued="m", long_flags=_long("--annotate --force --sign"),
                                long_valued=_long("--message"))}
_SELECT_STRING_SWITCHES = frozenset({"-casesensitive", "-simplematch", "-quiet", "-list", "-notmatch", "-allmatches", "-raw"})
_SELECT_STRING_VALUED = frozenset({"-path", "-literalpath", "-include", "-exclude", "-encoding", "-context"})
_FINDSTR_FLAGS = re.compile(r"^/[belsrixvnmpo]+$", re.I)
_FINDSTR_PATTERN = "/c:"


def _values_of(words, options, letter, long_name):
    if operands_of(words, options) is None:
        return []
    found, index = [], 0
    while index < len(words) and words[index] != "--":
        word, following = words[index], words[index + 1:index + 2]
        index += 1
        if word.startswith("--"):
            name, is_attached, value = word.partition("=")
            found.extend(([value] if is_attached else following) if name == long_name else [])
            index += name in options.long_valued and not is_attached
        elif word.startswith("-"):
            end = next((end for end, flag in enumerate(word[1:], 2) if flag in options.valued), None)
            if end and word[end - 1] == letter:
                found.extend([word[end:]] if word[end:] else following)
            index += end == len(word)
    return found


def _search_pattern(words, options):
    return _values_of(words, options, "e", "--regexp") or (operands_of(words, options) or [])[:1]


def _searched_in_git(words):
    _folders, verb, rest = git_parts(words)
    if verb == "grep":
        return _search_pattern(rest, _GREP_SEARCH)
    if verb in _GIT_MESSAGES:
        return _values_of(rest, _GIT_MESSAGES[verb], "m", "--message")
    if verb != "log":
        return []
    found = [word.partition("=")[2] for word in rest if word.startswith("--grep=")]
    for position, word in enumerate(rest):
        if word.startswith(("-S", "-G")):
            found.extend([word[2:]] if word[2:] else rest[position + 1:position + 2])
    return found


def _searched_by_select_string(words):
    given, operands, index = [], [], 0
    while index < len(words):
        option = words[index].lower()
        if option == "-pattern":
            given.extend(words[index + 1:index + 2])
        elif option.startswith("-") and option not in _SELECT_STRING_SWITCHES | _SELECT_STRING_VALUED:
            return []
        elif not option.startswith("-"):
            operands.append(words[index])
        index += 2 if option == "-pattern" or option in _SELECT_STRING_VALUED else 1
    return given or operands[:1]


def _searched_by_findstr(words):
    given = [word[len(_FINDSTR_PATTERN):] for word in words if word.lower().startswith(_FINDSTR_PATTERN)]
    others = [word for word in words if not word.lower().startswith(_FINDSTR_PATTERN) and not _FINDSTR_FLAGS.match(word)]
    return [] if any(word.startswith("/") for word in others) else given or others[:1]


def searched_texts(name, words):
    if name == "git":
        return _searched_in_git(words)
    if name in ("select-string", "sls"):
        return _searched_by_select_string(words)
    if name == "findstr":
        return _searched_by_findstr(words)
    return _search_pattern(words, _SEARCHED_BY[name]) if name in _SEARCHED_BY else []


def _git_listing(rest, options):
    operands = operands_of(rest, options)
    return _free_if(operands is not None and (not operands or uses(rest, _GIT_LISTING)))


def _git_config(rest):
    if rest[:1] == ["get"]:
        rest = rest[1:]
    operands = operands_of(rest, _GIT_CONFIG)
    if operands is None or len(operands) != 1:
        return CARD
    return _free_if(bool(_GIT_CONFIG_KEY.match(operands[0])) and not _GIT_CONFIG_PRIVATE_KEY.search(operands[0]))


def _git_stash(rest):
    if rest and not rest[0].startswith("-"):
        if rest[0] not in _GIT_STASH_VERBS:
            return CARD
        rest = rest[1:]
    return _within(rest, _GIT_STASH)


def _git_fetch(rest):
    operands = operands_of(rest, _GIT_FETCH)
    return _free_if(operands is not None and not any("::" in operand or operand.startswith("-")
                                                     for operand in operands))


_RULES = {
    "less": _pager, "more": _pager, "man": _man, "info": _info, "hostname": _hostname, "history": _history,
    "hash": _hash, "export": _export, "uniq": _uniq, "xxd": _XXD, "awk": _awk, "gawk": _awk, "mawk": _awk,
    "nawk": _awk, "sed": _sed, "gsed": _sed, "sort": _SORT, "find": _find, "jq": _jq,
    "fd": _all_but(*_SEARCHER_DENIED), "fdfind": _all_but(*_SEARCHER_DENIED), "rg": _all_but(*_SEARCHER_DENIED),
    "ag": _all_but(*_SEARCHER_DENIED), "tree": _all_but("-o", "-R"), "file": _all_but("-C", "--compile"),
    "date": _all_but("-s", "--set"), "dmesg": _all_but("-c", "-C", "--clear", "--read-clear", "-n", "--console-level",
                                                       "-D", "--console-off", "-E", "--console-on"),
    "journalctl": _all_but("--vacuum-size", "--vacuum-time", "--vacuum-files", "--rotate", "--flush", "--sync",
                           "--relinquish-var", "--smart-relinquish-var", "--setup-keys", "--update-catalog",
                           "--cursor-file"),
    "ss": _all_but("-K", "--kill", "-D", "--diag"), "dig": _all_but("-f"), "curl": _curl, "ping": _PING,
    "nvidia-smi": _NVIDIA_SMI, "xrandr": _XRANDR, "wmctrl": _WMCTRL, "sensors": _SENSORS, "bc": _BC,
    "ffprobe": _ffprobe, "ffmpeg": _ffmpeg, "systemctl": _SYSTEMCTL, "loginctl": _LOGINCTL,
    "timedatectl": _STATUS_ONLY_CTL, "hostnamectl": _STATUS_ONLY_CTL, "localectl": _STATUS_ONLY_CTL,
    "flatpak": _FLATPAK, "snap": _SNAP, "apt": _APT, "apt-cache": _APT_CACHE, "dpkg": _dpkg,
    "dpkg-query": _any_arguments, "dnf": _DNF, "yum": _DNF, "brew": _BREW, "pipx": _PIPX, "pip": _pip, "pip3": _pip,
    "pactl": _PACTL, "gsettings": _gsettings, "xdg-mime": _XDG_MIME, "ip": _ip, "nmcli": _nmcli, "ps": _ps,
    "xdg-open": _xdg_open, "mkdir": _MKDIR, "touch": _TOUCH, "code": _code,
    "npm": _package_manager("npm"), "pnpm": _package_manager("pnpm"), "yarn": _package_manager("yarn"),
    "cargo": _cargo, "go": _go, "ruff": _ruff, "black": _black, "git": _git,
    **{name: _compressor for name in ("gzip", "gunzip", "bzip2", "bunzip2", "xz", "unxz", "zstd", "unzstd", "lz4")},
}


_MAC_READERS = frozenset({"sw_vers", "vm_stat", "md5", "shasum", "mdfind", "ioreg", "system_profiler"})
_MAC_SETTING_QUESTIONS = frozenset({"read", "read-type"})
_MAC_SETTING_LISTINGS = frozenset({"domains", "help"})
_MAC_MOST_SETTING_OPERANDS = 2
_MAC_SCUTIL_QUESTIONS = (["--dns"], ["--proxy"], ["--nwi"])
_MAC_NETWORK_QUESTIONS = ("-get", "-list")
_MAC_POWER_QUESTIONS = frozenset({
    "live", "custom", "cap", "sched", "ups", "ps", "batt", "accps", "therm", "assertions", "sysload", "ac", "adapter",
    "log", "stats", "systemstate", "everything", "powerstate", "useractivity", "uuid", "rawbatt"})
_MDLS_WRITES_A_FILE = "-plist"
_END_OF_OPTIONS = "--"
_MDLS_OPTIONS = Options(long_flags=_long("-raw"), long_valued=_long("-name -nullMarker"))
_BSD_SED_LINE_BUFFERED = ("-l",)


def _defaults(words):
    if not words or any(_PRIVATE_SETTING.search(word) for word in words):
        return CARD
    verb, *rest = words
    if verb in _MAC_SETTING_LISTINGS:
        return _free_if(not rest)
    return _free_if(verb in _MAC_SETTING_QUESTIONS and 1 <= len(rest) <= _MAC_MOST_SETTING_OPERANDS
                    and not any(word.startswith("-") for word in rest))


def _sysctl(words):
    return _free_if(not uses(words, ("-w", "-f")) and not any("=" in word for word in words))


def _no_options_after_the_first(words):
    return not any(word.startswith("-") for word in words[1:])


def _pmset(words):
    return _free_if(words == ["-g"] or (len(words) == 2 and words[0] == "-g" and words[1] in _MAC_POWER_QUESTIONS))


def _mdls(words):
    if any(word == _END_OF_OPTIONS or word.casefold().startswith(_MDLS_WRITES_A_FILE) for word in words):
        return CARD
    return _options_only(_MDLS_OPTIONS)(words)


def _scutil(words):
    return _free_if(words in _MAC_SCUTIL_QUESTIONS or (len(words) == 2 and words[0] == "--get"))


def _networksetup(words):
    return _free_if(bool(words) and words[0].startswith(_MAC_NETWORK_QUESTIONS) and _no_options_after_the_first(words))


def _plutil(words):
    return _free_if(words[:1] in (["-p"], ["-lint"]) and _no_options_after_the_first(words))


def _spctl(words):
    return _free_if(words == ["--status"])


def _bsd_sed(words):
    return CARD if uses(words, _BSD_SED_LINE_BUFFERED) else _sed(words)


_MAC_RULES = {
    "base64": _all_but("-o", "--output"), "sed": _bsd_sed, "defaults": _defaults, "sysctl": _sysctl, "pmset": _pmset,
    "scutil": _scutil, "networksetup": _networksetup, "plutil": _plutil,
    "diskutil": _any_options_then_verb(frozenset({"list", "info"}), no_verb=CARD),
    "launchctl": _any_options_then_verb(frozenset({"list"}), no_verb=CARD),
    "xattr": _options_only(Options(flags="lprsvx")),
    "mdls": _mdls,
    "spctl": _spctl,
}


def _judge_on_macos(name, words):
    if name in _MAC_RULES:
        return _MAC_RULES[name](words)
    return FREE if name in _MAC_READERS else None


_SAYS_ITS_VERSION = frozenset({
    *(f"{name} -v" for name in ("node", "ruby", "php", "perl", "docker", "tsc", "deno", "gradle", "mvn", "nginx")),
    *(f"{name} -V" for name in ("rustc", "ruby", "deno")), "java -version", "javac -version", "dotnet --info", "dotnet --list-sdks",
    "dotnet --list-runtimes", "rustup show", "docker version", "rustc -vV"})


def judge(name, words, program=""):
    if shell.is_macos():
        verdict = _judge_on_macos(name, words)
        if verdict is not None:
            return verdict
    if name in _READERS:
        return FREE
    if name in _RULES:
        return _RULES[name](words)
    if _PYTHON.match(name):
        return _python(words)
    if "/" not in program and ((len(words) == 1 and words[0] in HELP_ONLY) or " ".join([name, *words]) in _SAYS_ITS_VERSION):
        return FREE
    return _project_tool(name, words)
