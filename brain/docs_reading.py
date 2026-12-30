import logging
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FetchTimeout
from typing import NamedTuple
from urllib.parse import urlparse

import busy_voice
import leak_guard
import local_docs
import reply_steps
import research
import shopping
import tool_success
import turn_limits
import turn_trace

log = logging.getLogger("brain.docs")

FETCH_TOOL = "fetch__fetch"
PAGE_CHARS = 30000
FETCH_SECONDS = 6.0
EXCERPT_CHARS = 4000
CODE_BONUS = 3
HEADING_BONUS = 4
DISTINCT_WORD_WEIGHT = 2
UNIT_LENGTH_STEP = 400

PROJECT_HOSTS = {"pypi.org", "github.com"}
DOCS_HOSTS = PROJECT_HOSTS | {"peps.python.org", "developer.mozilla.org", "pkg.go.dev", "go.dev", "kotlinlang.org",
              "nodejs.org", "react.dev", "kubernetes.io", "learn.microsoft.com", "typescriptlang.org", "man7.org",
              "fastapi.tiangolo.com", "numpy.org", "pandas.pydata.org", "rust-lang.org", "developer.android.com"}
DOCS_HOST_PREFIXES = ("docs.", "doc.")
LISTED_DOCS_HOSTS = {"docs.python.org", "doc.rust-lang.org", "docs.rs", "docs.djangoproject.com", "docs.docker.com",
                     "docs.github.com", "docs.gitlab.com", "docs.oracle.com", "docs.npmjs.com", "docs.pytest.org",
                     "docs.sqlalchemy.org", "docs.scipy.org", "docs.ansible.com", "docs.kernel.org", "docs.aws.amazon.com",
                     "docs.astral.sh", "docs.pydantic.dev", "docs.flutter.dev", "docs.swift.org", "requests.readthedocs.io",
                     "python-telegram-bot.readthedocs.io", "pyinstaller.readthedocs.io", "docker-py.readthedocs.io",
                     "pillow.readthedocs.io"}
OWNED_DOCS_SUFFIXES = (".palletsprojects.com",)
OPEN_DOCS_SUFFIXES = (".readthedocs.io", ".readthedocs.org")
DOCS_HOST_SUFFIXES = OWNED_DOCS_SUFFIXES + OPEN_DOCS_SUFFIXES

FETCH_HEADER = re.compile(r"^\s*Contents of \S+:\s*\n")
FETCH_NOTE = re.compile(r"<error>[^<]*</error>")
LINK = re.compile(r"!?\[([^\]]*)\]\((?:[^()\s]|\([^()\s]*\))*(?:\s+\"[^\"]*\")?\)")
FENCE = re.compile(r"^\s*```")
HEADING = re.compile(r"^#{1,6}\s")
NAME_DECORATION = re.compile(r"[*\\`]")
PAGE_READ = re.compile(r"\[read from (\S+) just now \(")

DOTTED_CALL = re.compile(r"\b([a-z_]\w*)\.([a-z_]\w*)\(\)", re.IGNORECASE)
DUNDER = re.compile(r"^__\w+__$")
VERSIONED_NAME = re.compile(r"\b([a-z][a-z+#-]{2,30})\s?v?\d+(?:\.\d+)*\b", re.IGNORECASE)
COMMAND_LINE_TOOL = re.compile(r"\b([\w.-]{3,})\s+(?:cli|command[- ]line(?: tool)?)\b", re.IGNORECASE)
QUOTED_NAME = re.compile(r"['\"`‘’]([a-z_][\w.-]{2,})['\"`‘’]", re.IGNORECASE)
NOT_NAMES = research.STOP_WORDS | research.ASKING_WORDS | {"since", "version", "versions", "release", "python's"}

DOCS_NOTE = ("[read from {url} just now ({kind}). Where it differs from what you remember (names, imports, how to call or "
             "set it up), follow this page, not your memory: use its names and its code, and for the library it covers "
             "use only the classes, methods and functions it shows, never others from memory. If the user named a "
             "function, option or flag that isn't on it, say you couldn't confirm it exists rather than describing "
             "it]\n{excerpt}")
UNCONFIRMED_NOTE = ("[read {url} just now: it never mentions {names}, and neither do the search results, so nothing "
                    "found confirms that {names} exists. Say you couldn't confirm it rather than describing it]")
OFFICIAL = "the official documentation"
PROJECT_PAGE = "the project's own page, which may not be its documentation"
UNLISTED_DOCS_SITE = "a documentation site that may not be the official one"
LOCAL_COPY = "the official documentation, local copy"
NOT_OFFICIAL = ("a page about this, not the official documentation; any setup or versions on it are someone else's, not "
                "the user's")


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def is_docs_site(url: str) -> bool:
    host = host_of(url)
    return host in DOCS_HOSTS or host.startswith(DOCS_HOST_PREFIXES) or host.endswith(DOCS_HOST_SUFFIXES)


def kind_of_page(url: str) -> str:
    if not is_docs_site(url):
        return NOT_OFFICIAL
    host = host_of(url)
    if host in PROJECT_HOSTS:
        return PROJECT_PAGE
    if host in DOCS_HOSTS or host in LISTED_DOCS_HOSTS or host.endswith(OWNED_DOCS_SUFFIXES):
        return OFFICIAL
    return UNLISTED_DOCS_SITE


def described_results(search_text: str) -> dict[str, str]:
    starts = [match.start() for match in research.RESULT_START.finditer(search_text)]
    described = {}
    for start, end in zip(starts, starts[1:] + [len(search_text)]):
        entry = search_text[start:end]
        if found := research.RESULT_URL.search(entry):
            described.setdefault(found.group(1), entry.replace(found.group(1), ""))
    return described


def is_skipped_site(url: str) -> bool:
    host = host_of(url)
    return any(host == site or host.endswith("." + site) for site in research.SKIPPED_SITES)


def page_to_read(search_text: str, question: str) -> str:
    described = described_results(search_text)
    urls = [url for url in described if not is_skipped_site(url)]
    official = [url for url in urls if is_docs_site(url)]
    if not official:
        return urls[0] if urls else ""
    words = research.key_words(question)
    return max(official, key=lambda url: word_hits(described[url], words))


def named_things(question: str) -> set[str]:
    names = set()
    for owner, attribute in DOTTED_CALL.findall(question):
        names.add(owner if DUNDER.match(attribute) else attribute)
    names.update(VERSIONED_NAME.findall(question))
    names.update(COMMAND_LINE_TOOL.findall(question))
    names.update(QUOTED_NAME.findall(question))
    return {name.lower() for name in names if name.lower() not in NOT_NAMES}


def names_all(text: str, names: set[str]) -> bool:
    plain = NAME_DECORATION.sub("", text).lower()
    return all(NAME_DECORATION.sub("", name) in plain for name in names)


def readable(page: str) -> str:
    text = FETCH_NOTE.sub("", FETCH_HEADER.sub("", page, count=1))
    return LINK.sub(r"\1", text).replace("¶", "").strip()


class Unit(NamedTuple):
    heading: str
    text: str


def units_of(text: str) -> list[Unit]:
    units, current, in_code, heading = [], [], False, ""

    def close():
        if any(line.strip() for line in current):
            units.append(Unit(heading, "\n".join(current).strip("\n")))
        current.clear()

    for line in text.splitlines():
        if FENCE.match(line):
            if not in_code:
                close()
            current.append(line)
            in_code = not in_code
            if not in_code:
                close()
            continue
        if in_code:
            current.append(line)
            continue
        if HEADING.match(line):
            close()
            heading = line.strip()
            continue
        if not line.strip():
            close()
            continue
        current.append(line)
    if in_code:
        current.append("```")
    close()
    return joined_to_their_code(units)


def joined_to_their_code(units: list[Unit]) -> list[Unit]:
    joined = []
    for unit in units:
        follows_prose = joined and joined[-1].heading == unit.heading and not FENCE.match(joined[-1].text.splitlines()[-1])
        if FENCE.match(unit.text) and follows_prose:
            joined[-1] = Unit(unit.heading, f"{joined[-1].text}\n\n{unit.text}")
        else:
            joined.append(unit)
    return joined


def word_hits(text: str, words: set[str]) -> tuple[int, int]:
    lowered = text.lower()
    counts = [lowered.count(word) for word in words]
    return sum(1 for count in counts if count), sum(counts)


def unit_score(unit: Unit, words: set[str]) -> float:
    distinct, hits = word_hits(unit.text, words)
    if not hits:
        return 0
    bonus = (CODE_BONUS if "```" in unit.text else 0) + (HEADING_BONUS if word_hits(unit.heading, words)[0] else 0)
    return (DISTINCT_WORD_WEIGHT * distinct + hits + bonus) / (1 + len(unit.text) // UNIT_LENGTH_STEP)


def excerpt(text: str, question: str, limit: int = EXCERPT_CHARS) -> str:
    words = research.key_words(question)
    units = units_of(text)
    scores = [unit_score(unit, words) for unit in units]
    ranked = sorted((index for index, score in enumerate(scores) if score > 0), key=lambda index: (-scores[index], index))
    chosen, used = set(), 0
    for index in ranked:
        size = len(units[index].heading) + len(units[index].text) + 4
        if used + size > limit:
            continue
        chosen.add(index)
        used += size
    return "\n\n".join(with_headings([units[index] for index in sorted(chosen)]))


def with_headings(units: list[Unit]) -> list[str]:
    parts, shown = [], ""
    for unit in units:
        if unit.heading and unit.heading != shown:
            parts.append(unit.heading)
            shown = unit.heading
        parts.append(unit.text)
    return parts


def fetch_page(url: str) -> str:
    return shopping.fetch_tool_text({"url": url, "max_length": PAGE_CHARS})


def fetched_in_time(url: str, fetch) -> str:
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="docs-page")
    try:
        reading = pool.submit(turn_trace.carried(leak_guard.carrying(reply_steps.carrying(turn_limits.carrying(fetch)))), url)
        return str(reading.result(timeout=FETCH_SECONDS))
    except FetchTimeout:
        log.warning("%s took over %s s to fetch; answering from the search results", url, FETCH_SECONDS)
        return ""
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def page_read_in(notes: str) -> str:
    found = PAGE_READ.search(notes)
    return found.group(1) if found else ""


def is_usable(text: str) -> bool:
    return research.is_usable(text)


def local_sections_text(sections: list[local_docs.Found], question: str, limit: int = EXCERPT_CHARS) -> str:
    parts, used = [], 0
    for section in sections:
        whole = f"From {section.url}\n## {section.heading}\n{section.text}"
        if used + len(whole) <= limit:
            parts.append(whole)
            used += len(whole) + 2
        elif not parts:
            heading = f"From {section.url}\n## {section.heading}\n"
            parts.append(heading + excerpt(section.text, question, limit - len(heading)))
            used = limit
    return "\n\n".join(parts)


def local_page(question: str, find_local) -> str:
    sections = find_local(question)
    if not sections:
        return ""
    everything = "\n".join(f"{section.heading}\n{section.text}" for section in sections)
    missing = sorted(name for name in named_things(question) if not names_all(everything, {name}))
    if missing:
        log.info("the local docs library doesn't name %s; reading the web instead", turn_limits.for_the_log(missing))
        return ""
    log.info("answering from the local docs library: %s", sections[0].url)
    return DOCS_NOTE.format(url=sections[0].url, kind=LOCAL_COPY, excerpt=local_sections_text(sections, question))


def read_top_page(search_text: str, question: str, fetch=fetch_page, find_local=None) -> str:
    if local := local_page(question, find_local or local_docs.best_sections):
        return local
    url = page_to_read(search_text, question)
    if not url:
        return ""
    with busy_voice.step(busy_voice.PAGE) as reading:
        fetched = fetched_in_time(url, fetch)
        text = readable(fetched)
        reading.state = busy_voice.page_state(text, tool_success.leaves_something_out(fetched)) if is_usable(text) else busy_voice.FAILED
    if not is_usable(text):
        log.info("%s gave no readable page; answering from the search results", url)
        return ""
    missing = sorted(name for name in named_things(question) if not names_all(text, {name}))
    if missing:
        log.info("%s doesn't name %s; leaving it out", url, turn_limits.for_the_log(missing))
        unconfirmed = [name for name in missing if not names_all(search_text, {name})]
        return UNCONFIRMED_NOTE.format(url=url, names=" or ".join(unconfirmed)) if unconfirmed else ""
    found = excerpt(text, question)
    if not found:
        log.info("nothing on %s matches the question; leaving it out", url)
        return ""
    return DOCS_NOTE.format(url=url, kind=kind_of_page(url), excerpt=found)
