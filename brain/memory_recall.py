import re
import sqlite3
from dataclasses import dataclass

MIN_TERM_CHARS = 3
FACT_SEPARATOR = "; "
PLAIN_LINE_START = "- "
WORD_ENDINGS = ("ing", "ed", "es", "s")
SHORTEST_STEM = 3
IMPORTED_TYPE = "imported from a file"
IMPORTED_LABEL = f"{IMPORTED_TYPE}, not the user's words"
IMPORTED_HEADER = f" ({IMPORTED_LABEL}): "
OWN_TYPE = "topic"
IMPORTED_SHARE = 4
STOP_WORDS = frozenset({
    "about", "all", "and", "any", "anything", "are", "arty", "but", "can", "could", "did", "does", "for", "from", "had",
    "has", "have", "how", "into", "just", "know", "like", "need", "not", "please", "should", "some", "tell", "than",
    "that", "the", "their", "them", "then", "there", "they", "this", "want", "was", "were", "what", "when", "where",
    "which", "who", "why", "will", "with", "would", "you", "your",
})
SHORT_WORDS = frozenset({"a", "am", "an", "as", "at", "be", "by", "do", "go", "he", "i", "if", "in", "is", "it", "me", "my", "no", "of",
                         "on", "or", "our", "s", "she", "so", "t", "to", "up", "us", "we", "http", "https", "www"})
TURNS_A_FACT_AROUND = frozenset({"no", "not"})
SMALL_WORDS = (STOP_WORDS | SHORT_WORDS) - TURNS_A_FACT_AROUND
LINK_START = re.compile(r"\bhttps?:/*")
ADDRESS_LIKE = re.compile(r"\w+(?:[.@:/\\]+\w+)+")


@dataclass(frozen=True)
class Fact:
    entity: str
    kind: str
    text: str
    position: int
    is_imported: bool = False


def is_of_imported_type(name: str, fact: str, kind: str) -> bool:
    return kind == IMPORTED_TYPE


def graph_facts(graph, is_imported=is_of_imported_type) -> list[Fact]:
    facts = []
    entities = graph.get("entities") if isinstance(graph, dict) else None
    for item in entities or []:
        if not isinstance(item, dict):
            continue
        name, kind = str(item.get("name") or ""), str(item.get("entityType") or "")
        for observation in item.get("observations") or []:
            text = " ".join(str(observation).split())
            if name and text:
                facts.append(Fact(name, kind, text, len(facts), is_imported(name, str(observation), kind)))
    return facts


def query_terms(request: str) -> list[str]:
    words = re.findall(r"\w+", (request or "").lower())
    return sorted({word for word in words if len(word) >= MIN_TERM_CHARS and word not in STOP_WORDS})


def stem(word: str) -> str:
    for ending in WORD_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= SHORTEST_STEM:
            return word[:-len(ending)]
    return word


def stems(text: str) -> set[str]:
    return {stem(word) for word in query_terms(text)}


def new_words(text: str, typed: str) -> set[str]:
    said, typed_words = (LINK_START.sub("", words.casefold()) for words in (text, typed))
    known = {stem(word) for word in re.findall(r"\w+", typed_words)}
    typed_addresses = set(ADDRESS_LIKE.findall(typed_words))
    addresses = {address for address in ADDRESS_LIKE.findall(said) if address not in typed_addresses}
    return addresses | {word for word in re.findall(r"\w+", said) if word not in SMALL_WORDS and stem(word) not in known}


def relevant_positions(facts: list[Fact], request: str) -> list[int]:
    terms = query_terms(request)
    if not facts or not terms:
        return []
    search = " OR ".join(f'"{term}"' for term in terms)
    with sqlite3.connect(":memory:") as connection:
        connection.execute("CREATE VIRTUAL TABLE facts USING fts5(entity, text, tokenize='porter unicode61')")
        connection.executemany("INSERT INTO facts (rowid, entity, text) VALUES (?, ?, ?)",
                               [(fact.position, fact.entity, fact.text) for fact in facts])
        rows = connection.execute("SELECT rowid FROM facts WHERE facts MATCH ? ORDER BY bm25(facts), rowid DESC", (search,)).fetchall()
    return [row[0] for row in rows]


def priority_order(facts: list[Fact], request: str) -> list[Fact]:
    relevant = relevant_positions(facts, request)
    newest_first = [fact.position for fact in reversed(facts)]
    ordered = own_before_imported(facts, relevant) + own_before_imported(facts, newest_first)
    return [facts[position] for position in dict.fromkeys(ordered)]


def own_before_imported(facts: list[Fact], positions: list[int]) -> list[int]:
    return sorted(positions, key=lambda position: facts[position].is_imported)


def without_unasked_imports(facts: list[Fact], request: str) -> list[Fact]:
    asked_about = set(relevant_positions(facts, request)) if any(fact.is_imported for fact in facts) else set()
    return [fact for fact in priority_order(facts, request) if not fact.is_imported or fact.position in asked_about]


def entity_header(fact: Fact) -> str:
    if fact.is_imported:
        return f"{PLAIN_LINE_START}{fact.entity}{IMPORTED_HEADER}"
    return f"{PLAIN_LINE_START}{fact.entity} ({OWN_TYPE if fact.kind == IMPORTED_TYPE else fact.kind}): "


def line_of(fact: Fact) -> tuple[str, bool]:
    return fact.entity, fact.is_imported


def is_imported_line(line: str) -> bool:
    return line.startswith(PLAIN_LINE_START) and IMPORTED_HEADER in line


def holds_imported_lines(text: str) -> bool:
    return any(map(is_imported_line, text.splitlines()))


def without_imported_lines(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not is_imported_line(line))


def chosen_facts(facts: list[Fact], request: str, budget: int) -> list[Fact]:
    chosen, lines_shown, used, used_by_imported = [], set(), 0, 0
    for fact in without_unasked_imports(facts, request):
        starts_a_line = line_of(fact) not in lines_shown
        line_break = 1 if starts_a_line and lines_shown else 0
        cost = len(fact.text) + (line_break + len(entity_header(fact)) if starts_a_line else len(FACT_SEPARATOR))
        if used + cost > budget or fact.is_imported and used_by_imported + cost > budget // IMPORTED_SHARE:
            continue
        chosen.append(fact)
        lines_shown.add(line_of(fact))
        used_by_imported += cost if fact.is_imported else 0
        used += cost
    return chosen


def render(facts: list[Fact]) -> str:
    grouped: dict[tuple[str, bool], list[Fact]] = {}
    for fact in sorted(facts, key=lambda fact: fact.position):
        grouped.setdefault(line_of(fact), []).append(fact)
    lines = [entity_header(group[0]) + FACT_SEPARATOR.join(fact.text for fact in group) for group in grouped.values()]
    return "\n".join(lines)


def fact_lines(facts: list[str], request: str, budget: int) -> str:
    listed = [Fact("", "", text, position) for position, text in enumerate(str(fact) for fact in facts if str(fact).strip())]
    chosen, used = [], 0
    for fact in priority_order(listed, request):
        cost = len(PLAIN_LINE_START) + len(fact.text) + (1 if chosen else 0)
        if used + cost > budget:
            continue
        chosen.append(fact)
        used += cost
    return "\n".join(PLAIN_LINE_START + fact.text for fact in sorted(chosen, key=lambda fact: fact.position))


def memory_lines(graph, request: str, budget: int, is_imported=is_of_imported_type) -> str:
    facts = graph_facts(graph, is_imported)
    return render(chosen_facts(facts, request, budget))


def matching_lines(graph, request: str, limit: int, is_imported=is_of_imported_type) -> str:
    facts = graph_facts(graph, is_imported)
    own = [position for position in relevant_positions(facts, request) if not facts[position].is_imported]
    matching = sorted(own[:limit])
    return "\n".join(PLAIN_LINE_START + facts[position].text for position in matching)
