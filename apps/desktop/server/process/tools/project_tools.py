import re

USUAL_TASKS = frozenset("""
    build check clean compile coverage dev e2e fix format lint preview serve start test tsc type-check typecheck unit watch""".split())
_TYPES = """--noEmit --build -b -p --project --watch -w --pretty --strict --skipLibCheck --declaration --emitDeclarationOnly --incremental --sourceMap
    --force"""
_JEST = """--ci --coverage --no-coverage --watch --watchAll --watchAll= --verbose --silent --bail --bail= -b --runInBand -i --passWithNoTests --no-cache
    --updateSnapshot -u --onlyChanged -o --findRelatedTests --detectOpenHandles --forceExit --colors --maxWorkers --maxWorkers= -w --testTimeout=
    --testNamePattern --testNamePattern= -t"""
_RUNS_USUAL_TASKS = ("make", "gradle", "mvn")
_TOOLS = {name: frozenset(words.split()) | (USUAL_TASKS if name in _RUNS_USUAL_TASKS else frozenset()) for name, words in {
    "vite": """build dev serve preview optimize --mode --mode= -m --port --port= --strictPort --watch -w --force --debug -d --minify --sourcemap
        --emptyOutDir --clearScreen=false""",
    "vitest": """run watch dev related bench list --run --watch -w --coverage --no-coverage --passWithNoTests --silent --globals --changed --update -u
        --bail= --testTimeout= --testNamePattern -t""",
    "jest": _JEST,
    "mocha": "test tests spec --recursive --exit --bail -b --watch -w --parallel --check-leaks --forbid-only --timeout --timeout= -t --grep -g",
    "ava": "test tests --watch -w --verbose -v --serial -s --fail-fast --update-snapshots -u --match -m --timeout=",
    "playwright": "test --headed --workers= -j --retries= --project= --grep -g",
    "next": "build dev start lint info --turbo --turbopack --webpack --debug -d --profile --no-lint --strict --quiet --fix --port --port= -p",
    "nuxt": "build dev generate preview typecheck prepare --port --port= -p --prerender",
    "astro": "build dev check preview sync --port --port= --verbose --silent",
    "ng": "build serve test lint --configuration --configuration= -c --prod --watch --watch= --port --port= --fix --code-coverage",
    "react-scripts": f"build start test {_JEST}",
    "vue-cli-service": "build serve lint test:unit --mode --mode= --port --port= --watch --fix --no-fix",
    "webpack": "build serve watch production development --mode --mode= --watch -w --progress --hot --color --node-env=",
    "rollup": "-c --config --watch -w --silent --failAfterWarnings",
    "parcel": "build serve watch --port --port= -p --no-cache --no-source-maps --no-optimize",
    "tsup": "--watch --minify --dts --sourcemap --splitting --format --format=",
    "tsc": _TYPES, "vue-tsc": _TYPES,
    "svelte-check": "--watch --fail-on-warnings --threshold --threshold=",
    "eslint": """--fix --fix-dry-run --quiet --cache --color --no-color --no-eslintrc --report-unused-disable-directives --ext
        --no-error-on-unmatched-pattern --max-warnings --max-warnings=""",
    "prettier": "--write -w --check -c --list-different -l --cache --ignore-unknown -u --no-config",
    "stylelint": "--fix --quiet -q --cache --allow-empty-input --color --max-warnings=",
    "pytest": """-ra -rA -rf -rs -rx -q -qq -v -vv -vvv -x -xq -qx -xv -vx -xvs -s -sv -vs -l -k -m -n --exitfirst --lf --last-failed --ff --failed-first
        --nf --new-first --sw --stepwise --co --collect-only --no-header --no-summary --quiet --verbose --showlocals --strict-markers --disable-warnings --runxfail
        --doctest-modules --setup-show --fixtures --markers --maxfail= --tb= --durations= --cov --cov= --color=""",
    "unittest": "-v -q -f -b -c -k --verbose --quiet --failfast --buffer --catch",
    "mypy": "--strict --ignore-missing-imports --no-error-summary --pretty --show-error-codes --check-untyped-defs --no-incremental",
    "flake8": "-q --count --statistics --show-source --max-line-length= --max-complexity= --select= --ignore=",
    "pylint": "-E --errors-only --disable= --enable= --jobs= -j --score=",
    "tox": "-r -q -v -p -e --recreate --quiet --verbose",
    "nox": "-r -l -s -k --reuse-existing-virtualenvs --list",
    "make": "all docs run help -k -s -B -n -q -i -j -j2 -j4 -j8 --keep-going --silent --quiet --always-make --dry-run --just-print --question",
    "gradle": "assemble classes jar tasks dependencies help run -q -i -s --quiet --info --stacktrace --offline --parallel --no-daemon",
    "mvn": "package verify validate -q -B -o -U -e -X -T --quiet --batch-mode --offline --errors --debug",
    "ctest": "-V -VV -N -j -R -L -E --output-on-failure --rerun-failed --stop-on-failure --verbose --extra-verbose --timeout",
    "cargo": """build b test t run r check c bench clippy doc d fmt --check -- --nocapture -q -v -r -p --quiet --verbose --release --workspace --all --lib
        --bins --tests --examples --benches --all-targets --all-features --no-default-features --offline --locked --frozen --no-run --no-fail-fast --doc
        --keep-going --no-deps --package --bin --test --example --bench --features --features= --jobs --jobs=""",
    "go": "test run generate build vet -v -race -cover -short -x -benchmem -failfast -json -trimpath -n -a -count= -timeout= -p= -run -run= -bench=",
    "dotnet": "build test clean --no-restore --no-build --nologo --configuration -c --verbosity -v",
}.items()}
_FOLDERS_COME_FIRST = ("mocha", "ava")
_A_NUMBER = "#"
_JEST_VALUES = "--bail=# --testTimeout=# --maxWorkers=# --maxWorkers:# -w:# --watchAll=true|false"
_PORT = "--port=# --port:#"
_VALUES = {name: dict(re.fullmatch(r"([^=:]+[=:])(.+)", entry).groups() for entry in entries.split()) for name, entries in {
    "vite": f"{_PORT} --mode=production|development --mode:production|development -m:production|development",
    "vitest": "--bail=# --testTimeout=#",
    "jest": _JEST_VALUES, "react-scripts": _JEST_VALUES,
    "mocha": "--timeout=# --timeout:# -t:#",
    "ava": "--timeout=#",
    "playwright": "--workers=# --retries=# -j:#",
    "next": f"{_PORT} -p:#", "nuxt": f"{_PORT} -p:#", "parcel": f"{_PORT} -p:#",
    "astro": _PORT,
    "ng": f"{_PORT} --watch=true|false",
    "vue-cli-service": f"{_PORT} --mode=production|development|test --mode:production|development|test",
    "webpack": "--mode=production|development|none --mode:production|development|none",
    "tsup": "--format=esm|cjs|iife --format:esm|cjs|iife",
    "svelte-check": "--threshold=warning|error --threshold:warning|error",
    "eslint": "--max-warnings=# --max-warnings:#",
    "stylelint": "--max-warnings=#",
    "pytest": "--maxfail=# --durations=# --tb=auto|long|short|line|native|no --color=yes|no|auto -n:#|auto|logical",
    "flake8": "--max-line-length=# --max-complexity=#",
    "pylint": "--jobs=# -j:# --score=y|n|yes|no",
    "tox": "-p:#|auto|all",
    "make": "-j:#",
    "mvn": "-T:#",
    "ctest": "-j:# --timeout:#",
    "cargo": "--jobs=# --jobs:#",
    "go": "-count=# -timeout=# -p=#",
    "dotnet": """--configuration:Debug|Release -c:Debug|Release --verbosity:quiet|minimal|normal|detailed|diagnostic
        -v:q|quiet|m|minimal|n|normal|d|detailed|diag|diagnostic""",
}.items()}
_LONG_VALUES_OF_ANY_TOOL = {option: values for tool in _VALUES.values() for option, values in tool.items() if option.startswith("--")}
_AMOUNT = re.compile(r"\d+(?:%|ms|[smh])?")
_TAKES_NO_VALUE = re.compile(r"--[^=]*")
_NUMBER = re.compile(r"\d+%?")
_PLAIN_VALUE = re.compile(r"[\w,-]+%?")
_PLAIN_NAME = re.compile(r"(?:[A-Za-z]:/)?[\w./][\w@./ +-]*(?:::\w+)*")
_OTHER_NAMES = {
    **dict.fromkeys((*_RUNS_USUAL_TASKS, "rollup"), _NUMBER),
    "go": re.compile(r"\.|\./[\w./-]*|[\w./-]+\.go|\w+"),
    "eslint": re.compile(rf"{_PLAIN_NAME.pattern}|\.?\w+(?:,\.?\w+)+"),
    "dotnet": re.compile(r"\w+|[\w./-]+\.(?:sln|slnx|csproj|fsproj|vbproj)"),
}
_PRINTS_FILES_WITHOUT = {"prettier": frozenset({"--write", "-w", "--check", "-c", "--list-different", "-l"})}


def is_one(name):
    return name in _TOOLS


def _is_known(name, word):
    option, _equals, value = word.partition("=")
    if word in _TOOLS[name] or (option.startswith("-") and option + "=" in _TOOLS[name] and _PLAIN_VALUE.fullmatch(value)):
        return True
    return not option.startswith("-") and bool(_OTHER_NAMES.get(name, _PLAIN_NAME).fullmatch(word)) and ".." not in word.split("/")


def _named_by(word):
    option, _equals, value = word.partition("=")
    return value if option.startswith("-") and value else word


def _is_a_plain_value(name, before, word):
    option, equals, value = word.partition("=") if word.startswith("-") else (before, ":", word)
    values = _VALUES.get(name, {}) if name else _LONG_VALUES_OF_ANY_TOOL
    plain = values.get(option + equals, "").split("|")
    return all(part in plain or (_A_NUMBER in plain and bool(_AMOUNT.fullmatch(part))) for part in value.split(","))


def names_in(name, words):
    listed = _TOOLS.get(name, frozenset())
    values = [_is_a_plain_value(name, before, word) for before, word in zip(["", *words], words)]
    first = next((position for position, word in enumerate(words) if not word.startswith("-") and not values[position]), None)
    verb = None if name in _FOLDERS_COME_FIRST else first
    names_nothing = [word in listed and (word.startswith("-") or position == verb) or values[position] or bool(_TAKES_NO_VALUE.fullmatch(word))
                     for position, word in enumerate(words)]
    return [_named_by(word) for word, is_plain in zip(words, names_nothing) if not is_plain]


def _starts_with_an_unknown_verb(name, words):
    verbs = [word for word in _TOOLS[name] if not word.startswith("-")]
    first = next((word for word in words if not word.startswith("-") and not _NUMBER.fullmatch(word)), None)
    return bool(verbs) and first is not None and first not in verbs and "/" not in first and "." not in first


def knows_every_word(name, words):
    if name in _PRINTS_FILES_WITHOUT and _PRINTS_FILES_WITHOUT[name].isdisjoint(words):
        return False
    return all(_is_known(name, word) for word in words) and not _starts_with_an_unknown_verb(name, words)
