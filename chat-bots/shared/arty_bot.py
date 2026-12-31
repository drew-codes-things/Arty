import http.client
import json
import logging
import math
import os
import re
import string
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

HISTORY_MESSAGES = 8
HISTORY_STEP_MESSAGES = 4
BRAIN_TIMEOUT_SECONDS = 900
UPLOAD_TIMEOUT_SECONDS = 300
MADE_FILE_TIMEOUT_SECONDS = 120
OTHER_PERSON_NOTE = "This message passes on words written by someone other than the owner."
PASSED_ON_FIELD = "passed_on"
VOUCHED_FOR_FIELD = "own_words"
ANSWERS_ANOTHER_FIELD = "answers_another"
NO_WORDS = "(no message, just this)"
QUOTE_START = "> "
QUOTE_SIGN = r">\uff1e\ufe65"
QUOTE_LINE = re.compile(rf"\s*[{QUOTE_SIGN}]")
QUOTES_THE_REST = re.compile(rf"^[ \t{QUOTE_SIGN}]*[{QUOTE_SIGN}]{{3}}", re.MULTILINE)
GROUPS_PATH = "/v1/groups"
DOWNLOAD_LINK = re.compile(r"!?\[([^\]]*)\]\((https?://[^)\s]+?(/arty-files/[^)\s]+))\)")
NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError, RuntimeError)
CARD_ID = re.compile(r"[0-9a-f]{16}")
CARD_BUTTON = re.compile(rf"c:({CARD_ID.pattern}):(allow|deny)")
CARD_WAIT_SECONDS = 50
CARD_HEADING = "Arty wants your OK (task #{task}):"
CARD_CUT_MARK = "... [cut here]"
CARD_OPEN_THE_APP = "This card is too long to show here, so it can't be allowed here. Open the Arty app to read all of it and answer."
CARD_BUTTONS = (("Allow", "allow"), ("Deny", "deny"))
CARD_BUTTONS_WHEN_CUT = (("Deny", "deny"),)
TASK_CARD_KIND = "task"
PENDING = "pending"
UNSEEN_CATEGORIES = ("Cc", "Cf", "Cn", "Co", "Cs", "Zl", "Zp", "Zs")
BLANK_NAME = re.compile(r"(?:FILLER|BLANK|NULL NOTEHEAD|JOINER|VOWEL INHERENT A[AQ]|VARIATION SELECTOR[- ]\w+|OBJECT REPLACEMENT CHARACTER)$")
KEPT_BLANKS = " \n\t"
JOINERS = "\u200c\u200d"
EMOJI_STYLES = "\ufe0e\ufe0f"
KEYCAP = "\u20e3"
KEYCAP_LETTER = re.compile(r"[0-9#*]")
EMOJI = re.compile("[\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u2199\u21a9\u21aa\u231a\u231b\u2328\u23cf\u23e9-\u23fa\u24c2\u25aa\u25ab\u25b6\u25c0"
                   "\u25fb-\u25fe\u2600-\u27bf\u2934\u2935\u2b05-\u2b07\u2b1b\u2b1c\u2b50\u2b55\u3030\u303d\u3297\u3299\U0001f000-\U0001faff]")
RIGHT_TO_LEFT_LETTER = "AL"
VIRAMA = 9
FENCE = "```"
FENCE_LINE = re.compile(r"[ \t]*```[^\n`]{0,60}")
NO_BRAIN = "I couldn't reach my brain, so this isn't answered. It may be switched off. Send it again in a moment."
BRAIN_SLOW = "My brain took too long, so I stopped waiting. It may still finish what you asked for, so check before you send it again."
BRAIN_LOST = ("I lost my brain in the middle of this answer. It may have done part of what you asked for, so check before you send it "
              "again.")
BRAIN_REFUSED_THE_KEY = "My brain refused my key, so this isn't answered. Check ARTY_API_KEY in config.env."
BRAIN_TROUBLE = "Something went wrong in my brain, so this isn't answered. Send it again in a moment."
BUTTON_NO_BRAIN = "I couldn't reach my brain, so I don't know if that counted. Press the button again in a moment."
SEEN_KINDS = ("image/", "video/")
NOT_ANSWERS = (NO_BRAIN, BRAIN_SLOW, BRAIN_LOST, BRAIN_REFUSED_THE_KEY, BRAIN_TROUBLE)
KEY_REFUSED = (401, 403)

YES_WORDS = (r"y|yes|yea|yeah|yep|yup|yes sir|aye|ok|okay|okey|k|kk|sure|alright|all right|right|correct|exactly|fine|great|perfect|cool|absolutely|definitely|"
             r"of course|sounds good|go on|go ahead|go for it|go|carry on|continue|proceed|keep going|do it|do that|do so|do this|please do|make it so|"
             r"approved?|confirm(?:ed)?|agreed|send it|post it|publish it|that's fine|that's ok(?:ay)?|works for me|why not|whatever you think|if you (?:want|like)|as you like|warum nicht|wie du meinst|wenn du (?:willst|magst)|"
             r"ja|jo|jep|jup|joa|jawohl|klar|na klar|alles klar|gerne?|genau|passt|einverstanden|nat\u00fcrlich|sicher|in ordnung|los|leg los|weiter|mach weiter|"
             r"mach(?:e)?(?: (?:das|es|mal|ruhig|so))+|mach|mach's|tu (?:es|das)|ja bitte|"
             r"oui|si|s\u00ed|da|\u0434\u0430|sim|tak|evet|hai|\u306f\u3044|\u662f|\u597d|vale|d'accord|"
             r"yess+|yeahh+|sure thing|certainly|indeed|by all means|sounds (?:great|perfect|fine)|(?:good|great) idea|that(?:'d| would) be (?:great|good|nice|lovely|perfect|helpful)|"
             r"sehr gerne?|auf jeden fall|selbstverst\u00e4ndlich|unbedingt|perfekt|super|gute idee|das w\u00e4re (?:gut|nett|super|toll)|"
             r"ouais|bien s\u00fbr|bien sur|\u00e7a marche|(?:vas|allez) y|fais (?:le|\u00e7a)|volontiers|avec plaisir|parfait|entendu|tr\u00e8s bien|bonne id\u00e9e|"
             r"claro(?: que s[i\u00ed])?|por supuesto|desde luego|adelante|hazlo|dale|venga|de acuerdo|perfecto|muy bien|buena idea|"
             r"let's (?:do (?:it|this|that)|go)|that works")
POLITE = (r"please|pls|plz|bitte|thanks(?: a lot| so much)?|thank you(?: (?:so|very) much)?|many thanks|thx|cheers|danke(?: (?:dir|sch\u00f6n|sehr))?|vielen dank|dankesch\u00f6n|"
          r"merci(?: (?:beaucoup|bien))?|s'il (?:te|vous) pla[i\u00ee]t|stp|svp|(?:muchas )?gracias|por favor|arty")
WITH_A_YES = rf"{POLITE}|and|und|now|jetzt|then|dann|just|for me|f\u00fcr mich|mal|doch|sofort|you can|you may"
OPENS_A_YES = r"oh|ah|please|bitte|por favor|s'il (?:te|vous) pla[i\u00ee]t|(?:(?:hey|hi|hello|hallo|ok|salut|hola) )?arty"
THANKS_AND_A_YES = r"(?:thanks|thank you|cheers|danke|merci|gracias)\W+(?=(?:yes|yeah|yep|ja|oui|si|s\u00ed)\b)"
SAID_WITH_A_SNEER = re.compile(r"\W*(?:oh\W+)?(?:yeah+|yea|sure)\W+right\W*", re.IGNORECASE)
FRENCH_HYPHEN = re.compile(r"(?<=\w)-(?=(?:y|le|la|les)\b)", re.IGNORECASE)
PLAIN_YES_SIGNS = "\U0001f44d\U0001f44c\u2705\u2714\u2611\U0001f197"
KIND_SIGNS = "\U0001f64f\U0001f44f\U0001f91d\U0001f642\U0001f600\U0001f60a\u2764\U0001f4af\U0001fae1"
YES_SIGNS = PLAIN_YES_SIGNS + KIND_SIGNS
SIGNS_BESIDE_A_YES = (YES_SIGNS + "\u2713\U0001f603\U0001f604\U0001f601\u263a\U0001f970\U0001f917\u2665\U0001f9e1\U0001f49b\U0001f49a\U0001f499\U0001f49c\U0001faf6"
                      "\U0001f389\U0001f38a\U0001f973\U0001f64c\U0001f64b")
SIGN_ENDINGS = re.compile(rf"(?<=[{SIGNS_BESIDE_A_YES}])(?:[\U0001f3fb-\U0001f3ff]\ufe0f?|\ufe0f)")
SENT_AS_A_STICKER = re.compile(rf"(?<=[{SIGNS_BESIDE_A_YES}]) ?\(sent as a sticker\)\Z", re.IGNORECASE)
SPELLED_SIGNS = re.compile(r"[+]1|:(?:\+1|thumbsup|ok_hand|white_check_mark):", re.IGNORECASE)
WRITTEN_SMILES = re.compile(r"(?:(?<=[\w\s.,!])|\A)(?::-?\)|\^\^)(?=\s|\Z)")
MARKS_OF_OTHER_LANGUAGES = str.maketrans({"\u2019": "'", "\u3002": ".", "\uff01": "!", "\u2026": "...", "\u00a0": " ", "\u202f": " ", "\u2009": " "})
OPENING_MARK = re.compile(r"\A\u00a1(?=\w)")
BETWEEN_TWO_PARTS = re.compile(r"(?<=\w)(?:\s+[-\u2013\u2014]\s+|;\s+)(?=\w)")
POLITE_IN_BRACKETS = re.compile(r"(?<=\w )\((please|bitte|thanks|thank you|thx|danke)\)", re.IGNORECASE)
BOLD = re.compile(r"(?<!\w)(\*\*|__|\*)(?![\s*_])([^*_]*)(?<!\s)\1(?!\w)")
LETTERS_LIKE_OTHERS = "\u0130\u0131\u017f\u212a"
IS_NO_YES = re.compile(rf"[^\w .,!'\t\r\n{SIGNS_BESIDE_A_YES}]|[_{LETTERS_LIKE_OTHERS}]|(?<!\w)'|'(?!\w)|\A[.,!]")
A_YES = re.compile(rf"\W*(?:(?:{OPENS_A_YES})\W+|{THANKS_AND_A_YES})*(?:{YES_WORDS})(?:\W+(?:{YES_WORDS}|{WITH_A_YES}))*\W*|[{YES_SIGNS}\s]+", re.IGNORECASE)
MOST_YES_CHARS = 80
NOT_SHOWN_YET = math.inf
YES_TOO_EARLY = ("I didn't count that yes, because you wrote it before my last message was here. If that message asks you something, "
                 "it is still open, so answer it now.")

log = logging.getLogger("arty-bot")


def load_config(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def as_asked(content: str | list, sent_at: int, is_vouched_for: bool, answers_another: bool = False) -> dict:
    marks = {VOUCHED_FOR_FIELD: is_vouched_for, ANSWERS_ANOTHER_FIELD: answers_another}
    return {"role": "user", "content": content, "time": sent_at, **{field: True for field, is_so in marks.items() if is_so}}


def only_words(text: str) -> str:
    return " ".join(re.findall(r"\w+", "\n".join(line for line in text.split("\n") if not FENCE_LINE.fullmatch(line))))


def is_from_the_last_answer(text: str, history: list) -> bool:
    last = history[-1]["content"] if history and history[-1]["role"] == "assistant" else ""
    words = only_words(text)
    return bool(words) and f" {words} " in f" {only_words(last)} "


def plain_words(said: str) -> str:
    text = SENT_AS_A_STICKER.sub("", SIGN_ENDINGS.sub("", (said or "").translate(MARKS_OF_OTHER_LANGUAGES).strip()))
    text = FRENCH_HYPHEN.sub(" ", text if not SPELLED_SIGNS.fullmatch(text) else YES_SIGNS[0])
    text = BETWEEN_TWO_PARTS.sub(", ", WRITTEN_SMILES.sub(" ", OPENING_MARK.sub("", text)))
    text = BOLD.sub(r"\2", POLITE_IN_BRACKETS.sub(r"\1", text)).strip()
    return "" if IS_NO_YES.search(text) else text


def is_a_yes(said: str) -> bool:
    text = plain_words(said)
    return 0 < len(text) <= MOST_YES_CHARS and bool(A_YES.fullmatch(text)) and not SAID_WITH_A_SNEER.fullmatch(text)


def is_only_a_yes(prompt: str) -> bool:
    return is_a_yes(without_quotes(prompt))


def as_file_part(file_id: str, name: str, is_own_recording: bool) -> dict:
    return {"type": "file", "file": {"file_id": file_id, "filename": name}, **({VOUCHED_FOR_FIELD: True} if is_own_recording else {})}


def quoted(text: str) -> str:
    return "\n".join(QUOTE_START + line for line in text.splitlines())


def without_quotes(text: str) -> str:
    before_the_rest = QUOTES_THE_REST.split(text, maxsplit=1)[0]
    return "\n".join(line for line in before_the_rest.split("\n") if not QUOTE_LINE.match(line)).strip()


def as_history(asked: dict, passes_on: bool) -> dict:
    return {**asked, PASSED_ON_FIELD: True} if passes_on else asked


def trimmed(history: list) -> list:
    return history[-HISTORY_MESSAGES:] if len(history) > HISTORY_MESSAGES + HISTORY_STEP_MESSAGES else history


def chunks(text: str, limit: int) -> list[str]:
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        cut = cut if cut > limit // 2 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return parts + [text] if text else parts


def keyed(api_key: str, content_type: str = "application/json") -> dict:
    return {"Content-Type": content_type, "Authorization": f"Bearer {api_key}"}


def shown_reply(answered: dict) -> str:
    text = answered["choices"][0]["message"]["content"].strip() or "(no reply)"
    notes = (answered.get("arty") or {}).get("online_notes") or []
    return "\n\n".join([text, *notes])


def trouble_line(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        return BRAIN_REFUSED_THE_KEY if error.code in KEY_REFUSED else BRAIN_TROUBLE
    if isinstance(error, urllib.error.URLError):
        return NO_BRAIN
    if isinstance(error, TimeoutError):
        return BRAIN_SLOW
    return BRAIN_LOST if isinstance(error, (OSError, http.client.HTTPException)) else BRAIN_TROUBLE


def ask_brain(url: str, api_key: str, client: str, messages: list[dict], chat_key, turn_id: str = "") -> str:
    body = json.dumps({"model": "Arty", "messages": messages, "client": client, "chat_id": f"{client}-{chat_key}",
                       "from_owner": True, **({"turn_id": turn_id} if turn_id else {})}).encode()
    request = urllib.request.Request(url, data=body, headers=keyed(api_key))
    with urllib.request.urlopen(request, timeout=BRAIN_TIMEOUT_SECONDS) as response:
        return shown_reply(json.loads(response.read()))


def brain_call(base: str, api_key: str, method: str, path: str, body: dict | None = None, http_timeout: int = 30) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{base}{path}", data=data, method=method, headers=keyed(api_key))
    try:
        with urllib.request.urlopen(request, timeout=http_timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read() or b"{}")
        except ValueError:
            return error.code, {}


def upload_to_brain(base: str, api_key: str, data: bytes, name: str, mime: str) -> str:
    request = urllib.request.Request(f"{base}/v1/files", data=data, method="POST",
                                     headers={**keyed(api_key, mime), "X-Filename": urllib.parse.quote(name)})
    with urllib.request.urlopen(request, timeout=UPLOAD_TIMEOUT_SECONDS) as response:
        return json.loads(response.read())["id"]


def made_file_address(base: str, path: str) -> str:
    return base + urllib.parse.quote(path, safe=string.punctuation)


def send_made_files(base: str, answer: str, send) -> str:
    for link in DOWNLOAD_LINK.finditer(answer):
        name, path = link.group(1) or "file", link.group(3)
        try:
            with urllib.request.urlopen(made_file_address(base, path), timeout=MADE_FILE_TIMEOUT_SECONDS) as response:
                send(urllib.parse.unquote(name), response.read())
            answer = answer.replace(link.group(0), f"{name} (sent below)")
        except NETWORK_ERRORS as error:
            log.error("couldn't send %s: %s", name, error)
    return answer


def multipart(fields: dict[str, str], field: str, name: str, data: bytes, mime: str = "application/octet-stream") -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    body = b"".join(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode()
                    for key, value in fields.items())
    safe_name = name.replace('"', "")
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{safe_name}\"\r\n"
             f"Content-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def with_a_picture_named(asked: dict, kinds) -> dict:
    return {**asked, "came_with_a_picture": True} if any(kind.startswith(SEEN_KINDS) for kind in kinds) else asked


def answer_card(call, via: str, card_id: str, answer: str) -> tuple[str, dict | None]:
    try:
        status, body = call("POST", f"/v1/allow-cards/{card_id}/{answer}", {"via": via})
    except NETWORK_ERRORS as error:
        log.warning("an Allow card's answer didn't reach the brain: %s", error)
        return BUTTON_NO_BRAIN, None
    card = body.get("card") if isinstance(body.get("card"), dict) else None
    message = body.get("message") if isinstance(body.get("message"), str) else ""
    if not message and isinstance(body.get("error"), dict):
        message = str(body["error"].get("message") or "")
    return message or (card or {}).get("line") or f"Error {status}", card


def joins_its_neighbours(joiner: str, before: str, after: str) -> bool:
    if not before:
        return False
    if joiner == JOINERS[1] and EMOJI.match(after):
        return before in EMOJI_STYLES or EMOJI.match(before) is not None
    is_after_a_joining_letter = unicodedata.bidirectional(before) == RIGHT_TO_LEFT_LETTER or unicodedata.combining(before) == VIRAMA
    return is_after_a_joining_letter and after.isalpha()


def can_be_seen(letter: str, before: str, after: str) -> bool:
    category = unicodedata.category(letter)
    if letter in KEPT_BLANKS:
        return True
    if letter in JOINERS:
        return joins_its_neighbours(letter, before, after)
    if letter in EMOJI_STYLES:
        return EMOJI.match(before) is not None or (KEYCAP_LETTER.match(before) is not None and after == KEYCAP)
    if category in UNSEEN_CATEGORIES or BLANK_NAME.search(unicodedata.name(letter, "")):
        return False
    return not category.startswith("M") or bool(before.strip())


def with_unseen_shown(words: str) -> str:
    shown, before = [], ""
    for letter, after in zip(words, words[1:] + " "):
        before = letter if can_be_seen(letter, before, after) else ""
        shown.append(before or f"[U+{ord(letter):04X}]")
    return "".join(shown)


def is_too_long_to_show(card: dict, most_chars: int) -> bool:
    return len(with_unseen_shown(str(card.get("text", "")))) > most_chars


def shown_words(card: dict, most_chars: int) -> str:
    if not is_too_long_to_show(card, most_chars):
        return with_unseen_shown(str(card.get("text", "")))
    words, room = with_unseen_shown(str(card.get("short") or card["text"])), most_chars - len(CARD_OPEN_THE_APP) - len("\n\n")
    kept = words if len(words) <= room else words[:room - len(CARD_CUT_MARK)] + CARD_CUT_MARK
    return f"{kept}\n\n{CARD_OPEN_THE_APP}"


def card_buttons(card: dict, most_chars: int) -> tuple[tuple[str, str], ...]:
    return CARD_BUTTONS_WHEN_CUT if is_too_long_to_show(card, most_chars) else CARD_BUTTONS


def card_text(card: dict, shown: str, closed: str = "{line}") -> str:
    text = f"{CARD_HEADING.format(task=card.get('task_id'))}\n{shown}"
    return text if card.get("state") == PENDING else f"{text}\n\n{closed.format(line=card.get('line', ''))}"


def new_cards(call, after: int) -> tuple[list[dict], int]:
    status, body = call("GET", f"/v1/allow-cards?after={after}&wait={CARD_WAIT_SECONDS}", None, CARD_WAIT_SECONDS + 30)
    if status != 200:
        raise RuntimeError(f"the brain answered {status} for Allow cards")
    return [card for card in body.get("cards") or [] if isinstance(card, dict)], max(after, int(body.get("last") or 0))


def load_json(path: Path) -> dict:
    try:
        saved = json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def load_sent_cards(path: Path) -> dict:
    saved = load_json(path)
    if not isinstance(saved.get("sent"), dict) or not isinstance(saved.get("last"), int):
        return {"last": 0, "sent": {}}
    return saved


def save_json(path: Path, state) -> None:
    pending = path.with_name(path.name + ".tmp")
    pending.write_text(json.dumps(state))
    os.replace(pending, path)
