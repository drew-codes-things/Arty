import posixpath
import re
import sqlite3
import time
import unicodedata
from datetime import datetime, timedelta
from typing import NamedTuple

import message_source
import plain_requests
import policy
import private_saves
import store
import who_typed

RUNS_A_COMMAND = frozenset({"workspace__run_command", "run_command", "computer_run_command"})
OPENS_A_PROGRAM, TYPES_TEXT = "workspace__open_app", "workspace__type_text"
WORKS_ON_A_FILE = frozenset({"workspace__write_file", "workspace__edit_file", "homelab__nextcloud_upload", "write_file", "edit_file",
                             "multi_edit", "computer_write_file", "computer_edit_file"})
FILE_FIELDS = ("path", "file_path", "local_path", "file")
STILL_TO_COME = {"calendar_change": "SELECT id FROM events WHERE ends > ? OR repeat IS NOT NULL", "calendar_remove": "SELECT id FROM events WHERE ends > ? OR repeat IS NOT NULL",
                 "cancel_scheduled": "SELECT id FROM schedules WHERE next_run > ?"}
EVENTS = "SELECT id, title || ' ' || location, starts FROM events"
JOBS = "SELECT id, title || ' ' || description, next_run FROM schedules"
WAITING_TASKS = "SELECT id, title, NULL FROM tasks WHERE status IN ('queued', 'queued for ArtyCode', 'running', 'waiting')"
KEPT_WITH_A_NUMBER = {
    "note_delete": ("note_id", "SELECT id, text, NULL FROM notes"),
    "deadline_done": ("deadline_id", "SELECT id, title, due FROM deadlines WHERE done = 0"),
    "calendar_change": ("event_id", EVENTS), "calendar_remove": ("event_id", EVENTS),
    "cancel_scheduled": ("schedule_id", JOBS), "pause_job": ("job_id", JOBS), "resume_job": ("job_id", JOBS), "delete_job": ("job_id", JOBS),
    "cancel_task": ("job", WAITING_TASKS), "move_task_first": ("job", WAITING_TASKS)}
CHANGES_WHAT_IS_KEPT = private_saves.MEMORY_DELETES | {*KEPT_WITH_A_NUMBER, "list_clear", "list_done"}
TOUCHES_A_TARGET = RUNS_A_COMMAND | WORKS_ON_A_FILE | CHANGES_WHAT_IS_KEPT | {OPENS_A_PROGRAM, TYPES_TEXT}

GREETING = re.compile(r"(?:(?:hey|hi|hello|hallo|ok|okay|arty|please|bitte)\b,?\s)*", re.IGNORECASE)
RUNS = r"run|execute|starte?|type"
DELETES = r"delete|remove|erase|trash|bin|l\u00f6sche?|entferne?"
CHANGES = (r"add|append|archive|build|bring|cancel|change|clean|clear|close|complete|convert|copy|create|cross|download|draft|drop|edit|empty|fill|"
           r"finish|fix|forget|install|kill|launch|make|mark|move|open|organi[sz]e|paste|pause|play|press|push|put|rename|replace|reschedule|"
           r"restart|resume|save|scrap|send|set|sort|start|stop|strike|switch|take|test|tick|tidy|turn|undo|uninstall|update|upgrade|upload|use|"
           r"wipe|write|\u00e4ndere?|benenne?|beende?|erstelle?|f\u00fcge?|f\u00fchre?|installiere?|kopiere?|leere?|mache?|\u00f6ffne?|packe?|r\u00e4ume?|"
           r"schalte?|schlie\u00dfe?|schreibe?|setze?|speichere?|streiche?|trage?|verschiebe?|hake?|nimm|sage?(?=.* ab$)")
ONE_ORDER = re.compile(rf"(?P<verb>(?P<runs>{RUNS})|(?P<deletes>{DELETES})|{CHANGES}) (?P<what>\S.*)", re.IGNORECASE)
POLITE_END = re.compile(r"(?: (?:for me|f\u00fcr mich))?(?:,? (?:please|bitte|thanks|thank you|danke))?[.! \u3002]*$", re.IGNORECASE)
HOLDS_MORE_THAN_ONE_CLAUSE = re.compile(r"[?,;!(\u061f\u203d\u2013\u2014]|[.:]\s|\s-+\s")
ASKED_TO = re.compile(
    r"(?:(?:can|could) you|(?:will|would) you please|(?:kannst|k\u00f6nntest) du|(?:k\u00f6nnen|k\u00f6nnten) sie|w\u00fcrde(?:st du|n sie) bitte"
    r"|(?P<told>(?:i'd|i would) like you to|i (?:want|need) you to))(?: (?:please|just|quickly|bitte|mal|doch|eben|kurz))* ", re.IGNORECASE)
AFTER_THE_VERB = re.compile(r"\A(?P<verb>\w+)(?: (?:bitte|please|mal|doch|eben|kurz|einfach|schnell))+(?= )", re.IGNORECASE)
NAMES_SOMETHING = re.compile(r"\b(?:the|my|our|your|this|that|these|those|it|them|der|die|das|den|dem|es|meine?[nmrs]?|unsere?[nmrs]?|diese[nmrs]?|\d+)\b|[~/]|\w\.\w",
                             re.IGNORECASE)
TURNED_DOWN = re.compile(r"(?<![\w./-])(?:not|never|nicht|nie|niemals|nein|keine?[nmrs]?)(?![\w./-])", re.IGNORECASE)
VERB_AT_THE_END = {
    "l\u00f6schen": "l\u00f6sche", "entfernen": "entferne", "starten": "starte", "ausf\u00fchren": "starte", "\u00e4ndern": "\u00e4ndere", "umbenennen": "benenne",
    "beenden": "beende", "erstellen": "erstelle", "hinzuf\u00fcgen": "f\u00fcge", "installieren": "installiere", "kopieren": "kopiere", "leeren": "leere",
    "\u00f6ffnen": "\u00f6ffne", "aufr\u00e4umen": "r\u00e4ume", "schlie\u00dfen": "schlie\u00dfe", "schreiben": "schreibe", "aufschreiben": "schreibe", "setzen": "setze",
    "speichern": "speichere", "streichen": "streiche", "eintragen": "trage", "verschieben": "verschiebe", "abhaken": "hake", "absagen": "cancel",
    "ausschalten": "schalte", "einschalten": "schalte", "ausmachen": "mache", "anmachen": "mache"}
ON_THE_COMPUTER = re.compile(r" (?:on|in) (?:the|my|your) (?:computer|desktop|laptop|machine|terminal)$", re.IGNORECASE)

ONLY_LOOKS = frozenset({"ls", "pwd", "df", "du", "free", "uptime", "whoami", "ps", "echo", "cat", "head", "tail", "grep", "wc", "stat", "cd", "diff",
                        "cmp", "which", "md5sum", "sha256sum", "lsblk", "lscpu", "mkdir", "touch", "find", "rg", "sort", "date", "git"})
MORE_THAN_LOOKS = {"find": re.compile(r"\s-(?:delete|exec|ok|fprint|fls)"), "rg": re.compile(r"\s--(?:pre|hostname-bin)\b"),
                   "sort": re.compile(r"\s(?:-\w*o|--[oc])"), "date": re.compile(r"\s(?!\+)"),
                   "git": re.compile(r"\A(?!git (?:status|log|diff|show)\b)|\s--(?:ou|ext|textc)")}
QUOTES = re.compile(r"[\"'\\]")
HIDES_AN_OPTION = re.compile(r"\$[\"']|\{[^}]*,")
HARMLESS_REDIRECT = re.compile(r"\s*(?:2>&1|(?:[12&])?>\s*/dev/null)(?=\s|$)")
BETWEEN_COMMANDS = re.compile(r"(\|\||&&|[|;\n])")
HIDES_A_COMMAND = re.compile(r"[>&`]|\$[({]|<\(|\\$", re.MULTILINE)
DELETION = re.compile(r"(?:rm|rmdir)(?: -[a-zA-Z]+)*(?P<paths>(?: [\w./~-]+)+)")
REMOVES = re.compile(r"\b(?:rm|rmdir|unlink|shred|trash)\b|\s-delete\b")
WORKS_ELSEWHERE = re.compile(r"\b(?:cd|pushd|popd|ln)\b|\.\.")
OPENERS = frozenset({"mousepad", "thunar", "xdg-open", "evince", "libreoffice", "gimp", "vlc", "mpv", "ristretto", "gedit", "eog", "okular",
                     "atril", "blender", "inkscape"})
PROGRAM_NAME = re.compile(r"[a-z][\w-]*")
ENDS_THE_SESSION = re.compile(r"reboot|poweroff|shutdown|halt|suspend|hibernate|kexec|init|pkill|killall|[\w-]*logout|[\w-]*-lock")
OPENS_FILES = re.compile(r"(?P<program>[a-z][\w-]*)(?: (?!-)[^\s;&|<>`$(){}]+)+")

STARTS_A_BACKGROUND_JOB = "start_background_task"
IN_THE_BACKGROUND = re.compile(r"\b(?:in the background|background (?:task|job)|im hintergrund)\b", re.IGNORECASE)
STARTS_WITH_THE_BACKGROUND = re.compile(rf"{GREETING.pattern}(?:in the background|im hintergrund)[,:] ?\w", re.IGNORECASE)
ORDERS_A_JOB = re.compile(
    rf"{GREETING.pattern}(?:answer|clean|convert|copy|delete|fix|install|move|organi[sz]e|rename|tidy|update)\b.{{0,120}}\bin the background\b(?! of\b)", re.IGNORECASE)
ORDERS_A_JOB_IN_GERMAN = re.compile(
    r"\b(?:arbeite|erstell|find|lies|mach|plan|pr\u00fcf|recherchier|sammel|schau|schreib|start|such|vergleich)e?\b.{0,120}\bim hintergrund\b", re.IGNORECASE)
SAID_BY_THE_OWNER = re.compile(r"\A(?:i said|ich sagte)[,:]? ", re.IGNORECASE)
SAID_BY_ANOTHER = re.compile(
    r"\s*(?!(?:i|ich)\b)(?:[\w'-]+ ){1,4}?(?:says?|said|wants?|wanted|asks?|asked|told|tells|writes?|wrote|suggests?|suggested|reckons|meint|meinte|sagt|sagte|will|m\u00f6chte|"
    r"schreibt|schrieb|bittet|fragt)\b|\s*(?:according to|as per|per|laut|nach)\b|\s*(?:says?|said|wrote|asked|sagt|meint|schreibt) (?!(?:i|ich)\b)\w",
    re.IGNORECASE)
CLAUSES = re.compile(r"[,;:.!?\n]+")

OWN_HOME = "/home/ai"
STARTS_IN = frozenset({"", "~/projects", f"{OWN_HOME}/projects"})
WRITTEN_PATH = re.compile(r"[\w-]*[./~][\w./~-]*")
AROUND_A_NAME = frozenset(("the my a and file files folder directory script document from in on called named now "
                           "die das der den dem mein meine meinen datei ordner und aus von vom auf im jetzt").split())

AROUND_A_KEPT_THING = AROUND_A_NAME | frozenset((
    "all every that this about at as by for to off out first next done finished complete completed later alle alles als "
    "note notes notiz notizen reminder reminders erinnerung alarm alarms timer timers job jobs schedule scheduled task tasks aufgabe deadline deadlines "
    "event events appointment appointments termin meeting meetings booking calendar kalender diary list lists liste item items memory "
    "it es one ones first second third fourth fifth last erste ersten zweite zweiten dritte dritten letzte letzten ab hinzu ein").split())
A_REMINDER = frozenset("reminder reminders erinnerung alarm alarms timer timers".split())
AN_EVENT = frozenset("event events appointment appointments termin meeting meetings booking".split())
A_NOTE, A_LIST, A_DEADLINE = frozenset("note notes notiz notizen".split()), frozenset("list lists liste".split()), frozenset(("deadline", "deadlines"))
ITS_KIND = {"cancel_scheduled": A_REMINDER, "calendar_change": AN_EVENT, "calendar_remove": AN_EVENT, "list_done": A_LIST, "list_clear": A_LIST,
            "note_delete": A_NOTE, "deadline_done": A_DEADLINE}
KINDS = A_REMINDER | AN_EVENT | A_NOTE | A_LIST | A_DEADLINE
REMOVING = r"delete|remove|erase|bin|trash|scrap|forget|l\u00f6sche?|entferne?|vergiss"
CANCELLING = rf"cancel|drop|stop|kill|call off|{REMOVING}|streiche?|sage?|beende?"
TICKING_OFF = rf"tick|cross|check|mark|strike|finish|complete|close|take|hake?|streiche?|nimm|{REMOVING}"
KIND_OF_CHANGE = {
    "note_delete": REMOVING, **dict.fromkeys(private_saves.MEMORY_DELETES, REMOVING),
    **dict.fromkeys(("calendar_remove", "cancel_scheduled", "delete_job", "cancel_task"), CANCELLING),
    "calendar_change": r"move|change|reschedule|rename|shift|push|bring|put|set|update|edit|verschiebe?|\u00e4ndere?", "deadline_done": TICKING_OFF, "list_done": TICKING_OFF,
    "list_clear": rf"clear|empty|wipe|leere?|{REMOVING}", "pause_job": r"pause|stop|hold", "resume_job": r"resume|restart|unpause|start",
    "move_task_first": r"move|put|bring|push|do|start"}

ONE_TARGET = r"(?!-)[\w.@/~+-]+"
TARGETS = rf"(?: -[a-zA-Z]+)*(?P<targets>(?: {ONE_TARGET})+)"
INSTALLERS = r"(?:pip3?|pipx|npm|pnpm|flatpak|snap|cargo|brew)"
SERVICES = r"systemctl(?: --user)?"
ACTS = tuple((re.compile(verbs, re.IGNORECASE), re.compile(command + TARGETS)) for verbs, command in (
    (DELETES, r"(?:rm|rmdir|trash)"), (r"install(?:iere?)?", rf"{INSTALLERS} install"), (rf"uninstall|{DELETES}", rf"{INSTALLERS} (?:uninstall|remove)"),
    (r"starte?", rf"{SERVICES} start"), (r"stop|beende?", rf"{SERVICES} stop"), (r"restart", rf"{SERVICES} restart"), (r"close|kill|stop|beende?|schlie\u00dfe?", r"(?:pkill|killall)")))
FROM_ONE_PLACE_TO_ANOTHER = tuple((re.compile(verbs, re.IGNORECASE), re.compile(command + TARGETS)) for verbs, command in (
    (r"move|rename|put|bring|verschiebe?|benenne?", "mv"), (r"copy|kopiere?", "cp")))
TO_A_PLACE = re.compile(r" (?:to|into|in|as|nach|zu|als) ", re.IGNORECASE)
RUNS_SOMETHING = re.compile(rf"{RUNS}|build|test", re.IGNORECASE)
RUNS_THE_TESTS = re.compile(r"(?:python3? -m )?(?:pytest|unittest)(?: -[qvx]+)*")
RUNS_BY_NAME = re.compile(r"(?:make|(?:npm|pnpm|yarn)(?: run)?|cargo) (?P<name>[\w-]+)|(?:(?:bash|sh|python3?|node) )?(?P<script>[\w~/.-]+)\.(?:sh|py|js)")
GOES_TO_A_PROJECT = re.compile(r"cd (?:~|/home/ai)/projects(?:/[\w-]+)*/?")
TOKEN = re.compile(r"[\w.-]+")
AROUND_A_THING = AROUND_A_NAME | frozenset("it that this es to my service dienst app program programm package paket project projekt again nochmal all alle".split())
OPENING = re.compile(r"open|launch|\u00f6ffne?", re.IGNORECASE)
WRITES = re.compile(r"add|append|build|change|convert|copy|create|draft|download|edit|fill|finish|fix|make|organi[sz]e|paste|put|replace|save|set|sort|tidy|update|upload|"
                    r"write|\u00e4ndere?|erstelle?|f\u00fcge?|kopiere?|mache?|setze?|schreibe?|speichere?|trage?", re.IGNORECASE)
SETS_SOMETHING = frozenset({"set", "change", "update"})
ENDS_SOMETHING = re.compile(rf"{CANCELLING}|cross|clean|clear|close|disable|empty|finish|pause|strike|undo|uninstall|wipe|leere?|schlie\u00dfe?", re.IGNORECASE)
A_KIND_AT_THE_END = re.compile(r"(?<=\w{3})(?:termin|notiz|liste|aufgabe|erinnerung)\Z")
THE_SAME_IN_ENGLISH = {"einkaufs": "shopping", "pack": "packing"}


class Order(NamedTuple):
    what: str
    runs: bool = False
    deletes: bool = False
    is_vague: bool = False
    verb: str = ""


def is_punctuation_of_another_script(character: str) -> bool:
    return not character.isascii() and unicodedata.category(character) == "Po"


def is_more_than_one_clause(text: str) -> bool:
    return bool(HOLDS_MORE_THAN_ONE_CLAUSE.search(text)) or any(map(is_punctuation_of_another_script, text))


def with_the_verb_first(text: str) -> str:
    before, _, last = text.rpartition(" ")
    verb = VERB_AT_THE_END.get(last.casefold())
    return f"{verb} {before}" if verb and before else text


def whole_order(said: str) -> Order | None:
    text = unicodedata.normalize("NFKC", plain_requests.tidied("\n".join((said or "").splitlines()))).strip()
    begun = GREETING.sub("", text, count=1)
    asked = ASKED_TO.match(begun)
    if asked:
        begun = begun[asked.end():] if asked["told"] else begun[asked.end():].removesuffix("?")
    order = POLITE_END.sub("", begun, count=1)
    order = AFTER_THE_VERB.sub(r"\g<verb>", with_the_verb_first(order) if asked else order)
    if is_more_than_one_clause(order) or TURNED_DOWN.search(order) or not (found := ONE_ORDER.fullmatch(order)):
        return None
    return Order(found["what"], bool(found["runs"]), bool(found["deletes"]), bool(asked) and not NAMES_SOMETHING.search(found["what"]), found["verb"])


def only_looks(command: str) -> bool:
    program = command.partition(" ")[0]
    more = MORE_THAN_LOOKS.get(program)
    return program in ONLY_LOOKS and not (more and (more.search(QUOTES.sub("", command)) or HIDES_AN_OPTION.search(command)))


def is_a_program_to_open(command: str) -> bool:
    return bool(PROGRAM_NAME.fullmatch(command)) and not ENDS_THE_SESSION.fullmatch(command)


def only_opens(command: str) -> bool:
    found = OPENS_FILES.fullmatch(command)
    return is_a_program_to_open(command) or bool(found) and found["program"] in OPENERS


def is_harmless_command(command: str) -> bool:
    return not HIDES_A_COMMAND.search(command) and (only_looks(command) or command.startswith("xdg-open ") and only_opens(command))


def parts_of(command: str) -> list[str]:
    pieces = BETWEEN_COMMANDS.split(HARMLESS_REDIRECT.sub("", command))[::2]
    return [part for piece in pieces if (part := " ".join(piece.split()))]


def written_paths(text: str) -> list[str]:
    return [path.rstrip("/") for path in WRITTEN_PATH.findall(text)]


def from_the_top(paths: list[str]) -> set[str]:
    return {re.sub(r"\A~(?=/|\Z)", OWN_HOME, path).rstrip("/") for path in paths}


def words_in(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def deletes_only_what_is_named(changes: list[str], what: str) -> bool:
    deletions = [DELETION.fullmatch(part) for part in changes]
    if not all(deletions):
        return False
    named, deleted = written_paths(what), " ".join(deletion["paths"] for deletion in deletions).split()
    more_words = words_in(what) - AROUND_A_NAME - words_in(" ".join(map(posixpath.basename, named)))
    if "/" in what or "~" in what:
        return from_the_top(named) == from_the_top(deleted) and more_words <= words_in(" ".join(deleted))
    folders = words_in(" ".join(map(posixpath.dirname, deleted)))
    return set(named) == set(map(posixpath.basename, deleted)) and more_words == folders


def names_the_file(arguments: dict, said: str) -> bool:
    names = (posixpath.basename(str(arguments.get(field) or "")).casefold() for field in FILE_FIELDS)
    return any(name and name in said.casefold() for name in names)


def day_words(moment: float | None) -> str:
    if moment is None:
        return ""
    day, now = datetime.fromtimestamp(moment), datetime.now()
    near = {now.date(): "today tonight heute", (now + timedelta(days=1)).date(): "tomorrow morgen"}.get(day.date(), "")
    return f"{day:%A %a %d %B %H:%M} {day.day} {near}"


def plain_names(words: set[str]) -> set[str]:
    without_kinds = {A_KIND_AT_THE_END.sub("", word) for word in words}
    return {THE_SAME_IN_ENGLISH.get(word, word) for word in without_kinds}


def words_kept(name: str, arguments: dict) -> set[str]:
    if name not in KEPT_WITH_A_NUMBER:
        return set()
    field, query = KEPT_WITH_A_NUMBER[name]
    number = number_given(name, arguments)
    try:
        with store.connect() as connection:
            rows = [tuple(row) for row in connection.execute(query)]
    except sqlite3.Error:
        return set()
    return words_in(" ".join(f"{text} {day_words(moment)}" for one, text, moment in rows if str(one) == number))


def names_another_kind(name: str, what: str, kept: set[str] | frozenset) -> bool:
    words = words_in(what)
    kinds = {ending.group() for word in words if (ending := A_KIND_AT_THE_END.search(word))} | words
    return name in ITS_KIND and bool(kinds & (KINDS - ITS_KIND[name]) - kept)


def says_a_job_is_a_reminder(name: str, arguments: dict, what: str) -> bool:
    if name != "cancel_scheduled" or not words_in(what) & A_REMINDER:
        return False
    with store.connect() as connection:
        row = connection.execute("SELECT message, instructions FROM schedules WHERE id = ?", (number_given(name, arguments),)).fetchone()
    return row is not None and bool(row["instructions"]) and not row["message"]


def number_given(name: str, arguments: dict) -> str:
    return str(arguments.get(KEPT_WITH_A_NUMBER[name][0]) or "").strip().lstrip("#")


def may_mean_another(name: str, arguments: dict, named: set[str]) -> bool:
    if name not in STILL_TO_COME:
        return False
    field, number = KEPT_WITH_A_NUMBER[name][0], number_given(name, arguments)
    with store.connect() as connection:
        others = [row["id"] for row in connection.execute(STILL_TO_COME[name], (time.time(),)) if str(row["id"]) != number]
    return any(named <= plain_names(words_kept(name, {field: other})) for other in others)


def names_only_what_is_kept(name: str, arguments: dict, what: str) -> bool:
    given = " ".join(str(part.value) for part in message_source.arguments_fields(arguments))
    named = plain_names(words_in(what) - AROUND_A_KEPT_THING)
    if names_another_kind(name, what, words_kept(name, arguments)) or says_a_job_is_a_reminder(name, arguments, what) or may_mean_another(name, arguments, named):
        return False
    return named <= plain_names(words_in(given) | words_kept(name, arguments)) and not (name == "list_done" and ticks_more_than(named, arguments))


def ticks_more_than(named: set[str], arguments: dict) -> bool:
    items = arguments.get("items")
    each = [plain_names(words_in(str(item))) for item in (items if isinstance(items, list) else re.split(r",|\band\b", str(items or "")))]
    is_named_by_its_words = bool(named - plain_names(words_in(str(arguments.get("list") or ""))))
    return is_named_by_its_words and any(words and not words & named for words in each)


def tokens_in(text: str) -> set[str]:
    return {token if "." in token else token.casefold() for found in TOKEN.findall(text) if (token := found.rstrip(".") or found)}


def names_in(text: str) -> set[str]:
    return tokens_in(text) - AROUND_A_THING


def names_in_the_path(path: str) -> set[str]:
    inside = re.sub(rf"\A(?:~|{OWN_HOME})(?:/projects)?(?=/|\Z)", "", path)
    is_outside = path.startswith("/") and inside == path
    return set() if is_outside or ".." in path else tokens_in(inside)


def names_one_thing(command: str, order: Order) -> bool:
    named = names_in(order.what)
    for verbs, act in ACTS:
        found = act.fullmatch(command) if verbs.fullmatch(order.verb) else None
        if found and named and all(names_in_the_path(target) == named for target in found["targets"].split()):
            return True
    return False


def names_both_places(command: str, order: Order) -> bool:
    said = [names_in(place) for place in TO_A_PLACE.split(order.what)]
    found = next((found for verbs, act in FROM_ONE_PLACE_TO_ANOTHER if verbs.fullmatch(order.verb) and (found := act.fullmatch(command))), None)
    given = found["targets"].split() if found else []
    if len(said) != 2 or len(given) != 2 or not all(said):
        return False
    source, place = map(names_in_the_path, given)
    has_the_same_name = posixpath.basename(given[0]) == posixpath.basename(given[1])
    return source == said[0] and (place == said[1] or has_the_same_name and names_in_the_path(posixpath.dirname(given[1])) == said[1])


def names_what_runs(command: str, order: Order) -> bool:
    if not RUNS_SOMETHING.fullmatch(order.verb):
        return False
    said = {name.removesuffix("s") for name in names_in(order.what if order.runs else f"{order.verb} {order.what}")}
    if RUNS_THE_TESTS.fullmatch(command):
        return said == {"test"}
    found = RUNS_BY_NAME.fullmatch(command)
    runs = tokens_in(found["name"]) if found and found["name"] else names_in_the_path(found["script"]) if found else set()
    return bool(runs) and {name.removesuffix("s") for name in runs} == said


def names_act_and_target(command: str, folder: str, order: Order) -> bool:
    changes, moves = [], []
    for part in parts_of(command):
        if part.startswith("cd "):
            moves.append(part)
        elif not is_harmless_command(part):
            changes.append(part)
    is_in_a_project = all(map(GOES_TO_A_PROJECT.fullmatch, [*moves, *([f"cd {folder}"] if folder else [])]))
    if is_in_a_project and all(names_what_runs(change, order) for change in changes):
        return True
    return folder in STARTS_IN and not moves and all(names_one_thing(change, order) or names_both_places(change, order) for change in changes)


def is_ordered_command(command: str, folder: str, order: Order) -> bool:
    what, changes = order.what, [part for part in parts_of(command) if not is_harmless_command(part)]
    is_spelled_out = any(part in what for part in changes)
    if REMOVES.search(command) and WORKS_ELSEWHERE.search(command):
        return False
    if order.deletes and written_paths(what):
        return folder in STARTS_IN and deletes_only_what_is_named(changes, what)
    if is_spelled_out or REMOVES.search(command) and written_paths(what):
        is_the_same = ON_THE_COMPUTER.sub("", what) == " ".join(HARMLESS_REDIRECT.sub("", command).split())
        return order.runs and is_the_same and folder in STARTS_IN and not WORKS_ELSEWHERE.search(command)
    return not order.is_vague and names_act_and_target(command, folder, order)


def is_the_file_ordered(path: str, what: str) -> bool:
    path = path if path.startswith(("/", "~")) else f"~/projects/{path.removeprefix('./')}"
    named, place = written_paths(what), names_in_the_path(posixpath.dirname(path))
    if from_the_top([path]) <= from_the_top([name for name in named if "/" in name]):
        return True
    is_hidden = any(part.startswith(".") for part in path.split("/"))
    if is_hidden or not names_in_the_path(path):
        return False
    if named:
        return posixpath.basename(path) in map(posixpath.basename, named) and place <= names_in(what)
    is_in_a_project = from_the_top([path]).pop().startswith(f"{OWN_HOME}/projects/")
    return is_in_a_project or names_in(posixpath.splitext(posixpath.basename(path))[0]) | place <= names_in(what)


def is_ordered_file(arguments: dict, order: Order) -> bool:
    paths = [str(arguments[field]) for field in FILE_FIELDS if arguments.get(field)]
    return bool(WRITES.fullmatch(order.verb)) and all(is_the_file_ordered(path, order.what) for path in paths)


def only_asks_to_open(said: str) -> bool:
    order = whole_order(said)
    return order is not None and bool(OPENING.fullmatch(order.verb))


def is_said(value, name: str, said: set[str]) -> bool:
    if isinstance(value, bool):
        return value and words_in(name) <= said
    return words_in(str(value)) <= said


def names_the_tool_and_its_inputs(name: str, arguments: dict, said: str) -> bool:
    order = None if who_typed.in_speech_marks(said, who_typed.EVERY_SPEECH_START) else whole_order(said)
    if order is None or order.is_vague:
        return False
    words = words_in(f"{order.verb} {order.what}")
    about = words_in(message_source.short_tool_name(name).replace("_", " ")) - SETS_SOMETHING
    if ENDS_SOMETHING.fullmatch(order.verb) and order.verb.casefold() not in about:
        return False
    is_named = name.casefold() in words or bool(about) and about <= words
    return is_named and all(is_said(part.value, part.path, words) for part in message_source.arguments_fields(arguments))


def is_a_job_others_asked_for(said: str) -> bool:
    clauses = CLAUSES.split(said)
    return any(IN_THE_BACKGROUND.search(clause) and any(map(SAID_BY_ANOTHER.match, clauses[max(0, at - 1):at + 2])) for at, clause in enumerate(clauses))


def asks_for_a_job(told: str) -> bool:
    said = SAID_BY_THE_OWNER.sub("", told)
    if private_saves.asking_words(STARTS_A_BACKGROUND_JOB, said):
        return True
    is_an_order = STARTS_WITH_THE_BACKGROUND.match(said) or ORDERS_A_JOB.match(said) or ORDERS_A_JOB_IN_GERMAN.search(said)
    return bool(is_an_order) and "?" not in said and not TURNED_DOWN.search(said)


def only_runs_what_is_harmless(name: str, arguments: dict) -> bool:
    return name in RUNS_A_COMMAND and all(map(is_harmless_command, parts_of(str(arguments.get("command") or ""))))


def is_ordered(name: str, arguments: dict, said: str) -> bool:
    command, folder = str(arguments.get("command") or ""), str(arguments.get("cwd") or "").rstrip("/")
    if only_runs_what_is_harmless(name, arguments):
        return True
    if who_typed.in_speech_marks(said, who_typed.EVERY_SPEECH_START):
        return False
    order = whole_order(said)
    if not order:
        return name in WORKS_ON_A_FILE and not names_the_file(arguments, said)
    if name in RUNS_A_COMMAND:
        return is_ordered_command(command, folder, order)
    if name == OPENS_A_PROGRAM:
        return only_opens(" ".join(command.split())) or is_ordered_command(command, folder, order)
    if name == TYPES_TEXT:
        lines = str(arguments.get("text") or "").splitlines()
        return all(is_ordered_command(line, folder, order) for line in lines if policy.looks_like_a_command(line))
    if order.is_vague:
        return False
    if name in WORKS_ON_A_FILE:
        return is_ordered_file(arguments, order)
    return bool(re.fullmatch(KIND_OF_CHANGE[name], order.verb, re.IGNORECASE)) and names_only_what_is_kept(name, arguments, order.what)
