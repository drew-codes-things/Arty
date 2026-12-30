import http.client
import json
import logging
import os
import re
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
SHARED_PLACE_NOTE = "This chat is shared: other people can read Arty's replies here."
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
UNSEEN_CATEGORIES = ("Cc", "Cf")
KEPT_UNSEEN = "\n\t\u200c\u200d"
FENCE = "```"
FENCE_LINE = re.compile(r"[ \t]*```[^\n`]{0,60}")
NO_BRAIN = "I couldn't reach my brain, so this isn't answered. It may be switched off. Send it again in a moment."
BRAIN_SLOW = "My brain took too long, so I stopped waiting. It may still finish what you asked for, so check before you send it again."
BRAIN_LOST = ("I lost my brain in the middle of this answer. It may have done part of what you asked for, so check before you send it "
              "again.")
BRAIN_REFUSED_THE_KEY = "My brain refused my key, so this isn't answered. Check ARTY_API_KEY in config.env."
BRAIN_TROUBLE = "Something went wrong in my brain, so this isn't answered. Send it again in a moment."
BUTTON_NO_BRAIN = "I couldn't reach my brain, so I don't know if that counted. Press the button again in a moment."
NOT_ANSWERS = (NO_BRAIN, BRAIN_SLOW, BRAIN_LOST, BRAIN_REFUSED_THE_KEY, BRAIN_TROUBLE)
KEY_REFUSED = (401, 403)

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


def send_made_files(base: str, answer: str, send) -> str:
    for link in DOWNLOAD_LINK.finditer(answer):
        name, path = link.group(1) or "file", link.group(3)
        try:
            with urllib.request.urlopen(f"{base}{path}", timeout=MADE_FILE_TIMEOUT_SECONDS) as response:
                send(urllib.parse.unquote(name), response.read())
            answer = answer.replace(link.group(0), f"{name} (sent below)")
        except OSError as error:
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


def with_unseen_shown(words: str) -> str:
    return "".join(f"[U+{ord(letter):04X}]" if unicodedata.category(letter) in UNSEEN_CATEGORIES and letter not in KEPT_UNSEEN else letter
                   for letter in words)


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
