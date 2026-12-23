import json
import re

from reply_rules import TOOL_FAILED

LED_IN = re.compile(r"^\W*(?:summary\W+|uptime kuma isn't connected yet[^\n]*\n\W*|opened in google chrome[^\n]*\n\W*)?", re.I)
EXIT_CODE = re.compile(r"^exit code (-?\d+)(?:\n|$)")
LINES_OF_A_FILE = re.compile(r"^(?:\s*\d+(?:\t|\n|$)|\(the file )")
HUB_ERROR = r"(?:error: )*(?:" + "|".join((
    r"unknown tool ", r"tool error[: ]", r"tool unavailable: ", r"that tool isn't available", r"cannot reach the desktop machine",
    r"the desktop machine's host key doesn't match", r"the desktop vm isn't set up", r"ssh: (?:connect to host|could not resolve hostname) ",
    r"[^\s@]+@[^\s@]+: permission denied \(", r"(?:\w+: )?(?:line \d+: )?(?:xdotool|wmctrl): (?:command )?not found")) + r")"
ERROR_STARTS = (
    HUB_ERROR, r"refused: ", r"blocked: ", r"test mode: not sent", r"not (?:done|sent|run|read|added|switching)\b", r"(?:browser|vision model) error: ",
    r"search is unavailable",
    r"could not download https?://", r"couldn't search youtube: ", r"couldn't read that video", r"couldn't read \S+: it (?:showed|needs) ",
    r"this page needs javascript to show ", r"couldn't do that\. ", r"the shared terminal isn't open", r"the browser on my desktop is paused",
    r"the browser isn't running on ", r"no vision model available", r"could not (?:take a screenshot|read the screen): ", r"nextcloud said \d",
    r"nextcloud isn't set up ", r"couldn't reach nextcloud at ")
ONE_LINE_ERRORS = (
    r"(?:couldn't|could not|can't|cannot) (?:read|open|find|get|download|reach|take|access|look|analyse|identify|parse)\b", r"error: ",
    r"no such file\b", r"not found in nextcloud\Z", r"unsupported document type: ", r"timed out\Z", r"say which video: ",
    r"youtube found no video for ", r"give me a few key words ", r"give the address of the page ", r"action must be one of: ",
    r"to clone, repo must be ", r"those git options aren't allowed", r"there's no email number ")
OWN_FAILURES = (
    r"(?:upload|snapshot|notification) failed\b", r"(?:say|give) (?:me|the|a|at|either|which|what|when|one|file_id|reminder_text)\b",
    r"which ones?\? ", r"use (?:three-letter|key names) ", r"no rate for ", r"no amount and currencies ", r"no place found in ", r"no tool-capable models ",
    r"no posts found on ", r"not found in ", r"timed out\Z", r"youtube found no video for ",
    r"there(?:'s| is) no (?:game |email |background )?(?:email|event|note|deadline|card|guest|server|file|task|number)\b",
    r"there are no active reminders ", r"there's nothing i did ", r"a (?:watcher|briefing|digest|card) (?:is for|has to|comes on|needs|only reads) ",
    r"a link with a name or password in it ", r"(?:sent|made|[a-z]{2,20}ed) 0 of [1-9]",
    r"an archive rule has no label", r"(?:the )?action (?:must|has to) be ",
    r"(?:app|body_json|old_text|add_days and add_months) must (?:be|appear) ", r"i won't ", r"i didn't manage ", r"i haven't done ",
    r"i have no background job ", r"i check a [\w ]+ at most ", r"i keep at most ", r"i already did that ",
    r"i'm (?:not|already) recording ", r"you already have \d+ ", r"inbox tidy is already set up", r"set up inbox tidy first",
    r"that isn't a kind ", r"that's my own container", r"that's too long ", r"write the document's content first",
    r"nothing was ", r"plan \d+ (?:stopped at|was broken off) ", r"nothing on the [^\n]{1,80} list matches ", r"nothing in the message needs ",
    r"found pictures of [^\n]{1,300} but couldn't ", r"the picture search (?:found nothing|isn't working)",
    r"the recording (?:failed|didn't save|was made but i couldn't)", r"the exchange-rate service doesn't know ",
    r"only one model runs ", r"the last thing i did was send ", r"email can't be sent ", r"this needs the optional mailbox ",
    r"the embedding model isn't installed", r"the engine said \d", r"proxmox's certificate file ", r"proxmox listed no host",
    r"(?:proxmox|pufferpanel) (?:said \d|refused |gave no token)", r"'[^\n]{0,300}' (?:isn't|doesn't look like|matches more than one) ",
    r"\S{1,100} (?:isn't installed\. |isn't one of my models |is a search-index model |didn't answer: )",
    r"[^\n]{0,400}\bso nothing was (?:done|cancelled|saved|sent)\b",
    r"(?:the [\w ]{0,40}?)?(?:isn't running|is paused|not reachable|timed out)", r"[\w ]{1,40} isn't set up\b")
PASSED_ON_FAILURE = re.compile(rf"(?:{'|'.join(ERROR_STARTS)})|(?:{'|'.join(ONE_LINE_ERRORS)})[^\n]*\Z"
                               r"|[^\n]*: no such file or directory\Z", re.I)
OWN_FAILURE = re.compile("|".join((*ERROR_STARTS, *OWN_FAILURES)), re.I)
DESKTOP_FAILURE = re.compile(rf"{HUB_ERROR}|the shared terminal isn't open: "
                             r"|(?:error: )*(?:can't|cannot) (?:open display|get client list)[^\n]*\Z|(?:error: )?timed out\Z", re.I)
WINDOW_LIST_FAILURE = re.compile(rf"(?![^\n]*\(at -?\d+,-?\d+, \d+x\d+\)(?:\n|\Z))(?:error:|{DESKTOP_FAILURE.pattern})", re.I)
DOCUMENT_FAILURE = re.compile(rf"(?:{'|'.join(ERROR_STARTS)})|(?:couldn't|could not) (?:read|download) [^\n]*\Z|no such file\b[^\n]*\Z"
                              r"|unsupported document type: [^\n]*\Z|(?:error: )?timed out\Z|[^\n]*: no such file or directory\Z", re.I)
HANDS_OVER_ANY_TEXT = {
    **dict.fromkeys(("workspace__get_clipboard", "workspace__active_window", "workspace__read_terminal"), DESKTOP_FAILURE),
    "workspace__list_windows": WINDOW_LIST_FAILURE,
    "research__read_document": DOCUMENT_FAILURE}
PASSES_WORDS_ON = frozenset({
    "research__web_search", "fetch__fetch", "read_web_page", "workspace__youtube_info", "read_attached_file",
    "homelab__nextcloud_list", "homelab__nextcloud_search", "look_at_attachment", "read_image_text", "identify_song", "analyse_sound",
    "recall_conversations", "email_read", "list_show", "workspace__look_at_desktop", "workspace__read_screen_text",
    "workspace__screen_size", "workspace__run_command", "research__git", "security_reference"})
TELLS_ITS_EXIT_CODE = frozenset({"workspace__run_command", "research__git"})
NUMBERS_THE_LINES = "workspace__read_file"


def holds_an_error(result: str) -> bool:
    if not result.lstrip().startswith("{"):
        return False
    try:
        return bool(json.loads(result).get("error"))
    except (ValueError, RecursionError):
        return False


def did_not_work(tool: str, result) -> bool:
    if not isinstance(result, str):
        return False
    if tool == NUMBERS_THE_LINES:
        return LINES_OF_A_FILE.search(result) is None
    if tool in TELLS_ITS_EXIT_CODE and (ended := EXIT_CODE.search(result)):
        return ended.group(1) != "0"
    told = LED_IN.sub("", result, count=1).rstrip()
    if tool in HANDS_OVER_ANY_TEXT:
        return HANDS_OVER_ANY_TEXT[tool].match(told) is not None
    if tool in PASSES_WORDS_ON:
        return PASSED_ON_FAILURE.match(told) is not None
    return bool(holds_an_error(result) or TOOL_FAILED.search(told) or OWN_FAILURE.match(told) or OWN_FAILURE.match(result.strip()))
