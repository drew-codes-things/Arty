import os
import re
from dataclasses import dataclass

import arty_code
import coding

OPENING = r"\s*(?:(?:hey|hi|ok|okay) arty[\s,.:!-]+|arty[,:]\s+)?(?:please\s+|(?:can|could|would) you\s+(?:please\s+)?|i (?:want|need) you to\s+)?"
WORKER = r"(?:the )?arty ?code"
IN_A_FOLDER = r"(?:in|inside|on|for) (?:the |my )?[\w./+@-]+(?: (?:project|repo|repository|folder|app|site))?\s*[,:]\s*"
WORK_VERB = (r"(?:fix|add|change|write|create|make|build|implement|refactor|restructure|debug|update|upgrade|remove|rename|convert|port|"
             r"migrate|optimi[sz]e|improve|simplify|clean up|speed up|set up|extend|replace|split|finish|run)")
ORDER = re.compile(rf"{OPENING}(?:{IN_A_FOLDER})?(?:please\s+)?{WORK_VERB}\b", re.IGNORECASE)
CODE_THING = re.compile(r"\b(?:bugs?|tests?|crash(?:es)?|errors?|exceptions?|compiler?|linter|type hints?|code|functions?|class(?:es)?|modules?|"
                        r"scripts?|endpoints?|api|dependenc(?:y|ies))\b", re.IGNORECASE)
WORKER_NAMED = re.compile(
    rf"{OPENING}(?:(?:have|let|get|ask|tell|use) {WORKER}\b|(?:pass|give|hand|send) [^\n]{{1,400}}? to {WORKER}\b|{WORK_VERB}\b[^\n]{{1,1500}}? "
    rf"(?:with|using|through|via) {WORKER}\b)", re.IGNORECASE)
HOW_FAR = re.compile(rf"{OPENING}(?:(?:how(?: i|')s|how far is) {WORKER}(?: job)?(?: (?:doing|going|getting on))?|what(?: i|')s {WORKER} (?:doing|up to))"
                     r"(?: now)?\W*", re.IGNORECASE)
STOP = re.compile(rf"{OPENING}(?:stop|cancel) {WORKER}(?:(?:'s)? job)?(?: now| please)?\W*", re.IGNORECASE)
PATH = re.compile(r"(?<![\w./~:-])/[\w.@+/-]*\w")
FOLDER_NAMED = r"\b(?:in|inside|on|to|for|of|from) (?:the |my )?[\"'`]?{name}(?![\w-]|\.\w)"


@dataclass(frozen=True)
class Wanted:
    text: str
    folder: str
    names_the_worker: bool


def folders_named(text: str, place: arty_code.Place) -> set[str]:
    paths = PATH.findall(text)
    if paths:
        return {arty_code.listed_folder_of(path, place) for path in paths}
    return {folder for folder in arty_code.usable_folders(place)
            if re.search(FOLDER_NAMED.format(name=re.escape(os.path.basename(folder))), text, re.IGNORECASE)}


def is_coding_job(text: str) -> bool:
    return bool(ORDER.match(text)) and (coding.is_request(text) or coding.is_big_job(text) or bool(CODE_THING.search(text)))


def wanted_in(typed: str, place: arty_code.Place) -> Wanted | None:
    names_the_worker = bool(WORKER_NAMED.match(typed))
    if not names_the_worker and not is_coding_job(typed):
        return None
    named = folders_named(typed, place)
    listed = arty_code.usable_folders(place)
    if not named and names_the_worker and len(listed) == 1:
        named = set(listed)
    folder = next(iter(named)) if len(named) == 1 else ""
    return Wanted(typed, folder, names_the_worker) if folder or names_the_worker else None
