import itertools
import re

import outside_commands
import shell_text

REVIEWED_OPTIONS = frozenset(f"--{name}" for name in """
    address-radix after-context all all-repeated almost-all apparent-size apple arg argjson args ascii-output author authority
    auto-hybrid-regex basic-regexp batch-size before before-context binary binary-files block-buffered block-size body-numbering
    brief buffer-size build-configuration byte-offset bytes cached canonical canonicalize canonicalize-existing
    canonicalize-missing case-sensitive changed-group-format characters chars charset check check-chars check-order
    checking-printout classify color color-output colors colour cols column columns committed compact-output compile complement
    context context-separator count count-links count-matches crlf crown-margin cumulative data date date-format debug delete
    delimiter delimiters dereference dereference-args dereference-command-line dereference-command-line-symlink-to-dir
    dereference-recursive deselect device devices dfa-size-limit dictionary-order directories directory dired dirs dirsfirst du
    ed encoding endian engine escape exclude exclude-dir exclude-from exclude-quiet exclude-type exit-status expand-tabs
    extended-regexp extension fflinks field-context-separator field-match-separator field-separator fields file file-system
    file-type filelimit files files-from files-with-matches files-without-match files0-from filesfirst fillrows fixed-strings
    follow footer-numbering forest format format-file from-file fromfile fromtabfile full-time general-numeric-sort generate
    gibi giga git gitfile gitignore glob glob-case-insensitive goal group group-directories-first group-separator groups
    hardware-platform header header-numbering headers heading help hidden hide hide-control-chars hintro horizon-lines houtro
    human human-numeric-sort human-readable hyperlink hyperlink-format ifdef iglob ignore ignore-all-space ignore-backups
    ignore-blank-lines ignore-case ignore-file ignore-file-case-insensitive ignore-file-name-case ignore-initial
    ignore-leading-blanks ignore-matching-lines ignore-missing ignore-nonprinting ignore-space-change ignore-tab-expansion
    ignore-trailing-space include include-all-whitespace include-zero indent indicator-style info infofile initial-tab inode
    inodes invert-match iso-8601 join-blank-lines join-output json jsonargs keep-empty-lines keep-going kernel-name
    kernel-release kernel-version key kibi kibibytes kilo label left-column length library-path line line-buffered line-format
    line-increment line-number line-regexp lines list literal local logical lohi machine magic-file matchdirs max-columns
    max-columns-preview max-count max-depth max-filesize max-line-length max-unchanged-stats mebi mega merge metafirst mime
    mime-encoding mime-type minimal mmap mode monochrome-output month-sort multiline multiline-dotall multiple name new-file
    new-group-format new-line-format no-auto-hybrid-regex no-binary no-block-buffered no-buffer no-byte-offset no-column
    no-config no-context-separator no-create no-crlf no-dereference no-encoding no-filename no-fixed-strings no-follow
    no-follow-any no-glob-case-insensitive no-group no-group-separator no-headers no-heading no-hidden no-ignore no-ignore-case
    no-ignore-dot no-ignore-exclude no-ignore-file-case-insensitive no-ignore-file-name-case no-ignore-files no-ignore-global
    no-ignore-messages no-ignore-parent no-ignore-vcs no-include-zero no-invert-match no-json no-line-buffered no-line-number
    no-max-columns-preview no-messages no-mmap no-multiline no-multiline-dotall no-newline no-one-file-system no-pad no-pcre2
    no-pcre2-unicode no-pre no-renumber no-require-git no-sandbox no-search-zip no-sort-files no-squeezing no-stats no-symlinks
    no-sync no-text no-trim no-unicode nocheck-order nodename nolinks noreport normal null null-data null-input number
    number-format number-nonblank number-separator number-width numeric-sort numeric-uid-gid old-group-format old-line-format
    one-byte-char one-byte-hex one-byte-octal one-file-system only-delimited only-matching operating-system opt-toggle output
    output-delimiter output-duplicates output-separator output-width paginate palette parallel parameter parents passthru
    path-separator pcre2 pcre2-version pebi perl-regexp peta physical pid portability ppid pre-glob prefix preserve-date pretty
    print-bytes print-file-name print-type print0 printf processor prune quick-pid quiet quote-name quoting-style radix
    random-sort random-source raw raw-input raw-output raw-output0 rawfile rcs read-bytes real recursive reference regex
    regex-size-limit regexp relative-base relative-to repeated replace report-identical-files resolution retry reverse rfc-3339
    rfc-email rows run-tests scheme search-zip seconds section-delimiter separate-dirs separator seq serial set show-all
    show-c-function show-control-chars show-ends show-function-line show-nonprinting show-tabs si sid side-by-side signames
    silent since size skip skip-bytes skip-chars skip-fields sleep-interval slurp slurpfile smart-case sort sort-files sort-keys
    sortr spaces special-files speed-large-files split-only squeeze-blank squeeze-repeats stable starting-file
    starting-line-number stats status stop-on-nonmatch stream stream-errors strict strings strip strip-trailing-cr suffix
    summarize suppress-blank-empty suppress-common-lines sync tab table table-column table-columns table-columns-limit
    table-empty-lines table-header-repeat table-hide table-maxout table-name table-noextreme table-noheadings table-order
    table-right table-truncate table-wrap tabsize tag tagged-paragraph target tebi temporary-directory tera terse text threads
    threshold time time-style timefmt to-file total trace traditional tree tree-id tree-parent trim truncate-set1 tty
    two-bytes-decimal two-bytes-hex two-bytes-octal type type-add type-clear type-list type-not unbuffered
    unchanged-group-format unchanged-line-format uncompress uncompress-noreport unicode unidirectional-new-file unified
    uniform-spacing unique universal unrestricted use-spaces user utc verbose version version-sort vimgrep warn wide width
    with-filename word-regexp words zero zero-terminated
""".split())
RUNS_ITS_VALUE = {
    "sort": ("--compress-program",),
    "rg": ("--pre", "--hostname-bin"),
    "grep": ("--filter", "--pager", "--view"),
    "ag": ("--pager",),
    "ack": ("--pager",),
    "bat": ("--pager",),
    "batcat": ("--pager",),
    "delta": ("--pager",),
    "split": ("--filter",),
    "man": ("-P", "--pager", "-H", "--html"),
    "fzf": ("--preview", "--bind"),
    "fd": ("-x", "-X", "--exec", "--exec-batch"),
    "fdfind": ("-x", "-X", "--exec", "--exec-batch"),
    "zip": ("-TT", "--unzip-command"),
    "cpio": ("--rsh-command",),
    "go": ("-exec", "-toolexec", "-vettool"),
    "vi": ("-c", "--cmd"),
    "vim": ("-c", "--cmd"),
    "nvim": ("-c", "--cmd"),
    "view": ("-c", "--cmd"),
    "gdb": ("-ex", "-iex", "--eval-command", "--init-eval-command"),
    "lldb": ("-o", "-O", "--one-line", "--one-line-before-file"),
    "mysql": ("--pager",),
    "mariadb": ("--pager",),
    "rsync": ("-e", "--rsh"),
    "dpkg": ("--pre-invoke", "--post-invoke"),
    "npm": ("--script-shell",),
    "apt": ("-o", "--option"),
    "apt-get": ("-o", "--option"),
    "su": ("-c", "--command"),
    "runuser": ("-c", "--command"),
    "script": ("-c", "--command"),
    "git": ("--exec", "--open-files-in-pager", "--extcmd", "--upload-pack", "--receive-pack", "--env-filter", "--tree-filter",
            "--index-filter", "--parent-filter", "--msg-filter", "--commit-filter", "--tag-name-filter"),
    **dict.fromkeys(("tar", "gtar", "bsdtar"), ("-I", "-F", "--use-compress-program", "--to-command", "--info-script", "--new-volume-script",
                                                 "--rsh-command", "--rmt-command", "--checkpoint-action"))}
ONE_DASH_LONG_OPTIONS = frozenset({"go", "gdb", "zip", "openssl"})
OLD_STYLE_LETTERS = frozenset({"tar", "gtar", "bsdtar"})
RUNS_THE_REST = {"find": frozenset({"-exec", "-execdir", "-ok", "-okdir"}), "fd": frozenset({"-x", "-X", "--exec", "--exec-batch"}),
                 "fdfind": frozenset({"-x", "-X", "--exec", "--exec-batch"}), "git": frozenset({"run", "foreach"})}
STARTS_WITH_A_COMMAND = frozenset({"vi", "vim", "nvim", "view", "less", "more"})
GIT_LETTERS = {"rebase": ("-x",), "difftool": ("-x",), "grep": ("-O",), "clone": ("-u",)}
KEEPS_COMMANDS = frozenset({"alias", "export", "declare", "typeset", "readonly", "set", "make", "gmake"})
RUNS_A_SETTING = re.compile(r"PAGER|EDITOR|VISUAL|BROWSER|SHELL|COMMAND|CMD|RSH|SSH|ASKPASS|DIFF|LESSOPEN|LESSCLOSE|GIT_CONFIG_VALUE"
                            r"|GOFLAGS", re.IGNORECASE)
SETS_MORE_OPTIONS = re.compile(r"TAR_OPTIONS|MANOPT|RIPGREP_CONFIG_PATH|FZF_DEFAULT_OPTS|LD_PRELOAD|BASH_ENV"
                               r"|GIT_CONFIG_(?:COUNT|GLOBAL|SYSTEM|PARAMETERS|KEY_\d+|VALUE_\d+)")
PAGER_SWITCHES = "LESS"
SHELL_SETTING = "SHELL"
PLAIN_SHELL = re.compile(r"(?:(?:/usr)?/bin/)?(?:ba|z|da|k|fi)?sh")
NOTHING = ("", "/dev/null")
NAMES_A_COMPUTER = re.compile(r"PROXY|HOST|DISPLAY|SERVER|REGISTRY|ADDR|URL|P4\W?PORT", re.IGNORECASE)
SYSTEMD_HOST = ("-H", "--host")
DATABASE_HOST = ("-h", "--host")
TAKES_A_COMPUTER = {
    **dict.fromkeys(("systemctl", "loginctl", "hostnamectl", "timedatectl", "localectl", "busctl", "systemd-analyze", "systemd-run"), SYSTEMD_HOST),
    **dict.fromkeys(("docker", "podman"), SYSTEMD_HOST),
    **dict.fromkeys(("psql", "pg_dump", "pg_dumpall", "pg_restore", "pg_isready", "createdb", "dropdb", "mysql", "mysqldump", "mysqladmin",
                     "mariadb", "mariadb-dump", "redis-cli"), DATABASE_HOST),
    "logger": ("-n", "--server"),
    "kubectl": ("-s", "--server"),
    "ldapsearch": ("-H", "-h"),
    "gpg": ("--keyserver", "--recv-keys", "--receive-keys", "--search-keys", "--send-keys", "--locate-keys", "--locate-external-keys"),
    "openssl": ("-connect", "-host", "-proxy", "-servername", "-url"),
    **dict.fromkeys(("iptables", "ip6tables"), ("-s", "-d", "--source", "--src", "--destination", "--dst"))}
GIT_SETTING_OPTION = "-c"
GIT_LONG_SETTING_OPTIONS = ("--config", "--config-env")
PLAIN_GIT_SETTINGS = ("user.", "author.", "committer.", "safe.")
PLAIN_SUBSECTION = re.compile(r"[\w/-]*")
PATH_AS_A_VALUE = re.compile(r"[/~.]")
HOST_WITH_A_PATH = re.compile(r"[^\s/:]+:(?!:)")
DATE_OR_LOG_FORMAT = re.compile(r"t?format(?:-local)?:")
LETTER_OF_A_COMPUTER_ANYWHERE = "H"
DATABASE_FLAGS = "aAbeEHlnqsStwWxXz01"
LETTERS_THAT_TAKE_NOTHING = {**dict.fromkeys(("psql", "pg_dump", "pg_dumpall", "pg_restore", "pg_isready", "createdb", "dropdb"), DATABASE_FLAGS),
                             **dict.fromkeys(("mysql", "mysqldump", "mysqladmin", "mariadb", "mariadb-dump"), "ABbCcEfGHiLNnoqrsTtVvwX"),
                             "logger": "iseTd", "kubectl": "Aw"}
NAMES_A_FILE_TO_RUN = (".path", ".hookspath")
SETTING_KEPT_IN_A_VARIABLE = "--config-env"
LETS_A_PROTOCOL_IN = re.compile(r"protocol\.(?:.+\.)?allow", re.IGNORECASE)
NEVER_LET_IN = "never"
SEARCHES_FIRST = ("/", "?")
GIT_ALIAS = "alias."
GIT_SETTING_ACTIONS = frozenset({"get", "set", "unset", "list", "edit"})
SHORT_OPTION_CHARS = 2
FEWEST_LETTERS_OF_A_LONG_OPTION = 3
MOST_OLD_STYLE_VALUES = 3
NEVER = re.compile(r"(?!)")
SEARCH_LETTERS = re.compile(r"-[nivwlLHhcoaqsxFPEGUrRzZTIyb]+")
LONE_LETTERS = {"rg": re.compile(r"-[nivwlHcoaqsxFPUNSuLp]+"), **dict.fromkeys(("grep", "egrep", "fgrep", "zgrep", "rgrep"), SEARCH_LETTERS)}
HAS_RISKY_OPTIONS = frozenset().union(RUNS_ITS_VALUE, RUNS_THE_REST, STARTS_WITH_A_COMMAND, TAKES_A_COMPUTER)
GIT_ACTIONS_THAT_RUN_NOTHING = frozenset({"add", "commit", "status", "checkout", "switch", "restore", "rm", "mv", "branch", "tag", "stash", "show",
                                          "log", "diff", "reset", "rev-parse"})
RISKY_BEFORE_THE_ACTION_ONLY = frozenset({"docker", "podman"})
BEFORE_A_GIT_ACTION = frozenset({"git "})
ACTION = re.compile(r"[a-z]+")
GOES_ON_AFTER_TWO_DASHES = frozenset({"find", "go", "gdb"})
LONG_WITH_ITS_VALUE = re.compile(r"--[a-zA-Z][\w-]*=")
NO_VALUE = {"git ": re.compile(r"-[pP]|--(?:no-pager|paginate|bare|no-optional-locks)"), "rg": LONE_LETTERS["rg"],
            "grep": SEARCH_LETTERS, "sort": re.compile(r"-[nrufhbdgiMRVcCmsz]+"),
            **dict.fromkeys(OLD_STYLE_LETTERS, re.compile(r"-[cxtruzjJvpkPawO]+")),
            "find": re.compile(r"-(?:print0?|depth|delete|follow|mount|xdev|empty|prune|quit|ls|a|o|not|and|or)")}
TAKES_THE_NEXT = {"git ": re.compile(r"-C|--(?:git-dir|work-tree|namespace)"),
                  "rg": re.compile(r"-[nivwlHcoaqsxFPUNSuLp]*[efmABCgtTjMr]"),
                  "grep": re.compile(r"-[nivwlLHhcoaqsxFPEGUrRzZTIyb]*[efmABC]"),
                  "sort": re.compile(r"-[nrufhbdgiMRVcCmsz]*[tkoTS]"), **dict.fromkeys(OLD_STYLE_LETTERS, re.compile(r"-[cxtruzjJvpkPawO]*[fC]")),
                  "find": re.compile(r"-(?:i?name|i?path|i?regex|type|newer|[acm]time|[acm]min|size|user|group|maxdepth|mindepth|perm)")}
TAKES_A_PATTERN = re.compile(r"-e|--regexp")


def listed_for(programs: frozenset[str], table: dict) -> tuple:
    return tuple(option for program in programs for option in table.get(program, ()))


def is_short_for(name: str, option: str) -> bool:
    return name == option or (option.startswith("--") and len(name) >= FEWEST_LETTERS_OF_A_LONG_OPTION and option.startswith(name))


def values_given_to(options: tuple, programs: frozenset[str], words: list[str], flags: str | None = None) -> list[str]:
    if not options:
        return []
    has_one_dash = bool(programs & ONE_DASH_LONG_OPTIONS)
    long_options = [option for option in options if option.startswith("--") or has_one_dash]
    letters = [option[1] for option in options if option not in long_options]
    found = []
    for word, after in zip(words, [*words[1:], ""]):
        name, has_value, value = word.partition("=")
        name = name.removeprefix("-") if has_one_dash and name.startswith("--") else name
        if any(is_short_for(name, option) for option in long_options):
            found.append(value if has_value else after)
        elif word.startswith("-") and not word.startswith("--"):
            found += values_joined_to(letters, word, after, flags)
    return found


def values_joined_to(letters: list[str], word: str, after: str, flags: str | None) -> list[str]:
    places = {letter: word.find(letter, 1) for letter in letters}
    return [word[place + 1:].removeprefix("=") or after for letter, place in places.items()
            if place > 0 and (flags is None or letter == LETTER_OF_A_COMPUTER_ANYWHERE or set(word[1:place]) <= set(flags))]


def takes_risky_options(programs: frozenset[str]) -> bool:
    return bool(programs & HAS_RISKY_OPTIONS)


def may_be_given_an_option(programs: frozenset[str], given: list[str], is_fed: bool) -> bool:
    if not takes_risky_options(programs):
        return False
    if "git" in programs:
        action, _ = git_action_and_rest(given)
        place = outside_commands.skipped_options(given, 0, outside_commands.GIT_VALUED_OPTIONS)
        if an_option_could_stand(BEFORE_A_GIT_ACTION, given[:place], False):
            return True
        given, is_fed = ([], False) if action in GIT_ACTIONS_THAT_RUN_NOTHING else (given[place:], is_fed)
    if programs & RISKY_BEFORE_THE_ACTION_ONLY and (action := place_of_the_action(given)) is not None:
        given, is_fed = given[:action], False
    return an_option_could_stand(programs, given, is_fed)


def place_of_the_action(given: list[str]) -> int | None:
    pairs = zip(["", *given], given)
    return next((place for place, (before, word) in enumerate(pairs) if ACTION.fullmatch(word) and not before.startswith("-")), None)


def an_option_could_stand(programs: frozenset[str], given: list[str], is_fed: bool) -> bool:
    flags, valued = next(((NO_VALUE[program], TAKES_THE_NEXT[program]) for program in programs if program in TAKES_THE_NEXT), (NEVER, NEVER))
    is_certain, position = True, 0
    while position < len(given):
        word = given[position]
        if outside_commands.REDIRECTION.match(word):
            position += 2 if outside_commands.LONE_REDIRECTION.fullmatch(word) else 1
            continue
        if word == outside_commands.END_OF_OPTIONS and is_certain and not programs & GOES_ON_AFTER_TWO_DASHES:
            return False
        if may_become_an_option(word):
            return True
        if is_certain and (valued.fullmatch(word) or (position == 0 and programs & OLD_STYLE_LETTERS and valued.fullmatch(f"-{word}"))):
            if shell_text.MAY_BE_SEVERAL in "".join(given[position + 1:position + 2]):
                return True
            position += 2
            continue
        is_certain = not word.startswith("-") or bool(flags.fullmatch(word)) or bool(LONG_WITH_ITS_VALUE.match(word))
        position += 1
    return is_fed


def may_become_an_option(word: str) -> bool:
    if shell_text.MAY_BE_SEVERAL in word:
        return True
    known, is_filled_in, _ = word.partition(shell_text.STAND_IN)
    if not is_filled_in or LONG_WITH_ITS_VALUE.match(known):
        return False
    return not known or known.startswith("-")


def commands_in_options(programs: frozenset[str], given: list[str]) -> list[str]:
    found = values_given_to(listed_for(programs, RUNS_ITS_VALUE), programs, given)
    if programs & OLD_STYLE_LETTERS and given and not given[0].startswith("-") and set(given[0]) & {"I", "F"}:
        found += given[1:1 + MOST_OLD_STYLE_VALUES]
    if programs & STARTS_WITH_A_COMMAND:
        found += [word[1:] for word in given if word.startswith("+") and not only_searches(word[1:])]
    if (starter := next((index for index, word in enumerate(given) if word in listed_for(programs, RUNS_THE_REST)), None)) is not None:
        found.append(" ".join(shell_text.quoted_again(word) for word in itertools.dropwhile(lambda word: word.startswith("-"), given[starter + 1:])))
    return found + kept_commands(programs, given) + (git_settings(given) if "git" in programs else [])


def only_searches(command: str) -> bool:
    return command.startswith(SEARCHES_FIRST) and not set(command) & {"|", "!"}


def kept_commands(programs: frozenset[str], given: list[str]) -> list[str]:
    if not programs & KEEPS_COMMANDS:
        return []
    return [value for name, value in assignments(given) if "alias" in programs] or commands_in_settings(given)


def commands_in_settings(words: list[str]) -> list[str]:
    return [value for name, value in assignments(words) if RUNS_A_SETTING.search(name) and not (name == SHELL_SETTING and PLAIN_SHELL.fullmatch(value))]


def sets_options_unseen(words: list[str]) -> bool:
    return any((SETS_MORE_OPTIONS.fullmatch(name) and value not in NOTHING) or (name == PAGER_SWITCHES and "+" in value)
               for name, value in assignments(words))


def assignments(words: list[str]) -> list[tuple[str, str]]:
    return [(word.partition("=")[0], word.partition("=")[2]) for word in words if "=" in word]


def git_settings_given(given: list[str]) -> list[tuple[int, str]]:
    found = []
    for index, (before, word) in enumerate(zip(["", *given], given)):
        name, _, rest = word.partition("=")
        if "=" in word and (before == GIT_SETTING_OPTION or before in GIT_LONG_SETTING_OPTIONS):
            found.append((index, word))
        elif "=" in rest and any(is_short_for(name, option) for option in GIT_LONG_SETTING_OPTIONS):
            found.append((index, rest))
        elif rest and word.startswith(GIT_SETTING_OPTION):
            found.append((index, word.removeprefix(GIT_SETTING_OPTION)))
    return found


def is_plain(setting: str) -> bool:
    return setting.lower().startswith(PLAIN_GIT_SETTINGS)


def git_action_and_rest(given: list[str]) -> tuple[str, list[str]]:
    action = outside_commands.skipped_options(given, 0, outside_commands.GIT_VALUED_OPTIONS)
    return next(iter(given[action:]), ""), given[action + 1:]


def git_settings(given: list[str]) -> list[str]:
    settings = assignments([setting for _, setting in git_settings_given(given)])
    action, rest = git_action_and_rest(given)
    aliases = [value for name, value in settings if name.lower().startswith(GIT_ALIAS)]
    after = list(map(shell_text.quoted_again, rest))
    longer_forms = [" ".join([value if value.startswith(outside_commands.RUN_BY_AN_ALIAS) else f"git {value}", *after]) for value in aliases]
    joined = values_given_to(GIT_LETTERS.get(action, ()), frozenset({"git"}), rest)
    return [value for name, value in settings if not is_plain(name)] + longer_forms + joined + configured_values(given)


def configured_values(given: list[str]) -> list[str]:
    operands = configured_operands(given)
    return operands[1:] if operands and not is_plain(operands[0]) else []


def configured_operands(given: list[str]) -> list[str]:
    action, rest = git_action_and_rest(given)
    if action != "config":
        return []
    operands = [word for word in rest if not word.startswith("-")]
    return operands[1:] if operands and operands[0] in GIT_SETTING_ACTIONS else operands


def without_git_setting_names(given: list[str]) -> list[str]:
    settings, configured = dict(git_settings_given(given)), configured_operands(given)[:1]
    return [settings[index].partition("=")[2] if index in settings else word
            for index, word in enumerate(given) if index in settings or word not in configured]


def named_git_settings(given: list[str]) -> list[tuple[str, str]]:
    operands = configured_operands(given)
    return assignments([setting for _, setting in git_settings_given(given)]) + list(zip(operands, operands[1:]))


def holds_an_unclear_git_setting(given: list[str]) -> bool:
    operands, settings = configured_operands(given), named_git_settings(given)
    if any(word.partition("=")[0] == SETTING_KEPT_IN_A_VARIABLE for word in given):
        return True
    names = [name for name, _ in settings] + ([] if operands and is_plain(operands[0]) else operands)
    return any(names_a_place_in_its_middle(name) for name in names) or any(leads_elsewhere(name, value) for name, value in settings)


def names_a_place_in_its_middle(setting: str) -> bool:
    return not PLAIN_SUBSECTION.fullmatch(setting.partition(".")[2].rpartition(".")[0])


def leads_elsewhere(setting: str, value: str) -> bool:
    if is_plain(setting):
        return False
    is_a_place = HOST_WITH_A_PATH.match(value) and not DATE_OR_LOG_FORMAT.match(value)
    lets_a_protocol_in = LETS_A_PROTOCOL_IN.fullmatch(setting) and value.lower() != NEVER_LET_IN
    return bool(is_a_place or lets_a_protocol_in or setting.lower().endswith(NAMES_A_FILE_TO_RUN) or PATH_AS_A_VALUE.match(value))


def computers_in_options(programs: frozenset[str], given: list[str]) -> list[str]:
    return values_given_to(listed_for(programs, TAKES_A_COMPUTER), programs, given,
                           flags="".join(LETTERS_THAT_TAKE_NOTHING.get(program, "") for program in programs))


def runs_only_what_is_reviewed(programs: frozenset[str], given: list[str]) -> bool:
    running = listed_for(programs, RUNS_ITS_VALUE)
    names = {word.partition("=")[0] for word in options_in(programs, given) if word.startswith("--") and len(word) > SHORT_OPTION_CHARS}
    return all(name in REVIEWED_OPTIONS or any(is_short_for(name, option) for option in (*running, *REVIEWED_OPTIONS)) for name in names)


def options_in(programs: frozenset[str], given: list[str]) -> list[str]:
    lone = next((LONE_LETTERS[program] for program in programs if program in LONE_LETTERS), NEVER)
    found, before, position = [], "", 0
    while position < len(given):
        word = given[position]
        is_really_an_option = not outside_commands.REDIRECTION.match(before) and (not before.startswith("-") or bool(lone.fullmatch(before)))
        if word == outside_commands.END_OF_OPTIONS and is_really_an_option:
            break
        takes_the_next = lone is not NEVER and is_really_an_option and TAKES_A_PATTERN.fullmatch(lone.sub("-", word, count=1))
        found.append(word)
        before, position = ("", position + 2) if takes_the_next else (word, position + 1)
    return found
