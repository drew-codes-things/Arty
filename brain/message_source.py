import json
import re
import unicodedata
from dataclasses import dataclass

import named_model
import online_sharing
import plugin_names
import policy
import quick_first

SEND = "send"
APP_ASKS = "the app asks"
ASK_FOR_THE_WORDS = "ask for the words"
CONFIRM = "confirm"
CANCELLED = "cancelled"
TEXT_KEYS = ("body", "text", "message", "content", "caption", "comment")
RECIPIENT_KEYS = ("to", "cc", "bcc", "recipient", "recipients", "contact", "channel", "chat", "chat_id", "user", "username",
                  "number", "phone", "phone_number", "name", "email", "address")
BRAIN_EMAIL_TOOLS = frozenset({"email_send", "email_reply"})
DESKTOP_MESSAGE_TOOL = "computer_send_message"
DESKTOP_CLIENT = "desktop"
SENDING_TOOLS = BRAIN_EMAIL_TOOLS | {DESKTOP_MESSAGE_TOOL, "workspace__gmail_send", "send_message", "reply_to_inbox_message"}
NOT_SENDING_TOOLS = frozenset({"email_draft", "workspace__email_draft_link", "notify_user", "ask_user", "http_post",
                               "send_keys", "workspace__send_keys", "workspace__type_text", "workspace__browser_type",
                               "post_process_image"})
BRAIN_TOOLS_FOR_THE_USER = frozenset({"send_screenshot", "send_screen_recording", "send_file", "send_picture",
                                      "set_daily_briefing", "read_image_text", "email_inbox", "email_read", "drive_share",
                                      "workspace__read_screen_text", "workspace__gmail_message", "workspace__gmail_read",
                                      "workspace__linkedin_posts"})
DESKTOP_TOOLS_FOR_THE_USER = frozenset({"desktop_notify", "desktop_notifications"})
SENDS_MESSAGE_FLAG = "sends_message"
SENDING_NAME_VERBS = frozenset("send sends forward dm notify publish tweet".split())
VERBS_FIRST_IN_A_NAME = frozenset("post reply share".split())
READING_ONLY_WORDS = frozenset("get read list fetch view find check search preview load show count".split())
CHANNEL_NAME_WORDS = frozenset(
    "text texts sms message messages msg email emails mail post posts reply replies share invite comment whatsapp "
    "telegram".split())
CHANNEL_WORDS_USED_AS_VERBS = frozenset("message email text post reply share".split())
WORDS_BEFORE_A_VERB = frozenset("and then".split())
READING_NAME_WORDS = frozenset(
    "read reads reader get gets list lists search searches find show fetch view count counts check history draft drafts "
    "format speech speak process load open preview summarise summarize extract translate parse lookup".split())
DESCRIPTION_SEND_VERBS = frozenset(
    "send sends text texts email emails message messages dm dms post posts reply replies notify notifies deliver delivers "
    "forward forwards tweet publish publishes".split())
DESCRIBES_A_SEND = re.compile(
    r"\b(?:send|sends|sending|post|posts|reply|replies|forward|forwards)\b(?:\s+[\w'-]+){0,3}?\s+"
    r"(?:messages?|emails?|e-mails?|sms|dms?|direct messages?|repl(?:y|ies)|comments?|tweets?|whatsapps?|text messages?|"
    r"chat messages?)\b", re.IGNORECASE)
DESCRIBES_PUBLISHING = re.compile(r"\bpublish\w*|\bposts?\s+to\b", re.IGNORECASE)
NAME_PART = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
FIRST_WORD = re.compile(r"[A-Za-z]+")
PIECE = re.compile(r"[^\W_]+|\S")
INNER_APOSTROPHE = re.compile(r"(?<=\w)['’](?=\w)")
LINK_MARKS = re.compile(r"[@/]|\w[.:]\w")
EDGE_MARKS = ".,!?;:'\"()[]{}<>“”‘’`"
WHAT_TO_SAY = "What would you like the message to say?"
ASKED_FOR_THE_WORDS = "I haven't sent anything yet. " + WHAT_TO_SAY
SOFTENING_WORDS = frozenset("actually oh um uh hmm wait sorry okay".split())
CANCELLING_REPLIES = frozenset({("no",), ("nope",), ("nah",), ("nothing",), ("stop",), ("dont",), ("dont", "send"),
                                ("dont", "send", "it"), ("dont", "send", "anything"), ("dont", "bother"),
                                ("leave", "it"), ("forget", "it"), ("forget", "about", "it"), ("cancel",),
                                ("cancel", "it"), ("cancel", "that"), ("never", "mind"), ("nevermind",)})
CHANGE_OF_MIND_WORDS = frozenset("no nope nah nothing stop dont cancel forget never nevermind".split())
QUESTION_WORDS = frozenset(
    "what whats who whos when where wheres why how hows which is are am can could would will do does did should shall "
    "whose".split())
I_WORDS = frozenset("i im ill ive id".split())
NEVER_PART_OF_A_NAME = frozenset(
    "okay monday tuesday wednesday thursday friday saturday sunday january february march july september october "
    "november december".split())
SENDING_WORDS = frozenset(
    "send sending sent message messages msg text texting email emails mail reply tell telling let know say saying says "
    "ask dm ping post whatsapp telegram discord slack sms signal".split())
REFERRING_WORDS = frozenset(
    "it this that these those them above same forward forwarding share sharing attached attachment write writing draft "
    "compose".split())
FRAME_WORDS = frozenset(
    "a an the to for please can could would will you me my our some just also on via using with by".split())
OPENING_WORDS = frozenset("can could would will you please hey hi hello arty okay and also just quickly then ,".split())
SENDING_VERBS = frozenset("tell text message msg send email mail dm ping ask whatsapp reply say let sms".split())
FILLER_WORDS = frozenset("a an the quick short message text whatsapp email sms dm note reply to".split())
CHANNEL_WORDS = frozenset({"on", "via"})
JOINS = (("that",), ("saying",), (":",))
JOINS_AFTER_VERB = {"tell": (("to",),), "ask": (("to",),), "let": (("know",),), "send": (("this", "link"), ("this",))}
CLOSINGS = (("please",), ("thanks",), ("thank", "you"), ("thank", "you", "please"))
ENDINGS_AFTER_SAY_TO = (*CLOSINGS, ("for", "me"), ("for", "me", "please"))
END_MARKS = frozenset(".!?")
FORGIVEN_END_MARK = "."
QUOTE_PAIRS = frozenset({('"', '"'), ("“", "”"), ("'", "'"), ("‘", "’"), ("`", "`")})
NUMBER_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
                "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13",
                "fourteen": "14", "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18",
                "nineteen": "19", "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60",
                "hundred": "100"}
SHORT_FORMS = {"ok": "okay"}
NOT_SEEN_ON_A_CARD = re.compile(r"(?<= ) |[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]")
MANY_MESSAGES = "{count} messages, all sent on one yes: {cards}"


@dataclass(frozen=True)
class Field:
    path: str
    value: object

    @property
    def key(self) -> str:
        return self.path.rsplit(".", 1)[-1].split("[", 1)[0].lower()


def canonical(word: str) -> str:
    return NUMBER_WORDS.get(word) or SHORT_FORMS.get(word) or word


def chunk_tokens(chunk: str, folded: bool = True) -> list[str]:
    bare = chunk.strip(EDGE_MARKS)
    if bare and LINK_MARKS.search(bare):
        start = chunk.index(bare)
        return [*chunk[:start], bare, *chunk[start + len(bare):]]
    pieces = PIECE.findall(chunk)
    return [canonical(piece.casefold()) for piece in pieces] if folded else pieces


def tokens_of(text, folded: bool = True) -> list[str]:
    plain = INNER_APOSTROPHE.sub("", unicodedata.normalize("NFKC", "" if text is None else str(text)))
    return [token for chunk in plain.split() for token in chunk_tokens(chunk, folded)]


def capitalised_positions(text) -> frozenset[int]:
    return frozenset(index for index, piece in enumerate(tokens_of(text, folded=False))
                     if piece[:1].isupper() and piece.casefold() not in I_WORDS)


def words_of(text) -> list[str]:
    return tokens_of(text)


def is_content(token: str) -> bool:
    return any(character.isalnum() or unicodedata.category(character).startswith("S") for character in token)


def short_tool_name(name: str) -> str:
    return (name or "").rsplit("__", 1)[-1]


def plugin_named_in(name: str) -> str:
    return name.split("__")[1].replace("_", "-")


def plugin_tool_shown(name: str) -> str:
    return f"{short_tool_name(name)} from the plugin {plugin_named_in(name)}"


def name_parts(name: str) -> list[str]:
    return [part.lower() for part in NAME_PART.findall(short_tool_name(name))]


def name_words(name: str) -> set[str]:
    return set(name_parts(name))


def sending_verbs_in(name: str) -> set[str]:
    parts = name_parts(name)
    used_as_verbs = {part for before, part in zip(parts, parts[1:])
                     if before in WORDS_BEFORE_A_VERB and part in CHANNEL_WORDS_USED_AS_VERBS}
    first = set(parts[:1]) & VERBS_FIRST_IN_A_NAME
    return (set(parts) & SENDING_NAME_VERBS) | used_as_verbs | first


def starts_with_a_reading_only_word(name: str) -> bool:
    parts = name_parts(name)
    return bool(parts) and parts[0] in READING_ONLY_WORDS


def name_sends(name: str) -> bool:
    words = name_words(name)
    if sending_verbs_in(name):
        return True
    if words & VERBS_FIRST_IN_A_NAME and not starts_with_a_reading_only_word(name):
        return True
    return bool(words & CHANNEL_NAME_WORDS) and not words & READING_NAME_WORDS


def description_sends(description: str) -> bool:
    first = FIRST_WORD.search(description)
    if first and first.group().lower() in DESCRIPTION_SEND_VERBS:
        return True
    return bool(DESCRIBES_A_SEND.search(description) or DESCRIBES_PUBLISHING.search(description))


def says_it_sends(flag) -> bool:
    return flag is True or (isinstance(flag, str) and flag.strip().lower() == "true")


def is_sending_tool(name: str, definition: dict | None) -> bool:
    if name in SENDING_TOOLS:
        return True
    if name in NOT_SENDING_TOOLS:
        return False
    flag = (definition or {}).get(SENDS_MESSAGE_FLAG)
    if flag is False:
        return False
    if says_it_sends(flag) or says_it_sends(((definition or {}).get("parameters") or {}).get(SENDS_MESSAGE_FLAG)):
        return True
    return name_sends(name) or description_sends(str((definition or {}).get("description") or ""))


def fields_of(value, path: str = "") -> list[Field]:
    if isinstance(value, dict):
        return [field for key in sorted(value, key=str)
                for field in fields_of(value[key], f"{path}.{key}" if path else str(key))]
    if isinstance(value, list):
        return [field for index, item in enumerate(value) for field in fields_of(item, f"{path}[{index}]")]
    return [Field(path, value)]


def arguments_fields(arguments) -> list[Field]:
    return fields_of(arguments if isinstance(arguments, dict) else {"arguments": arguments})


def recipient_fields(fields: list[Field]) -> list[Field]:
    return [field for field in fields if field.key in RECIPIENT_KEYS]


def text_fields(fields: list[Field]) -> list[Field]:
    texts = [field for field in fields if field.key in TEXT_KEYS and isinstance(field.value, str)]
    return texts or [field for field in fields if field.key not in RECIPIENT_KEYS and isinstance(field.value, str)]


def declared_defaults(definition: dict | None) -> dict:
    properties = ((definition or {}).get("parameters") or {}).get("properties") or {}
    return {key: spec["default"] for key, spec in properties.items() if isinstance(spec, dict) and "default" in spec}


def is_left_at_default(field: Field, defaults: dict) -> bool:
    return field.value is None or (field.path in defaults and defaults[field.path] == field.value
                                   and type(defaults[field.path]) is type(field.value))


@dataclass(frozen=True)
class Typed:
    words: list
    capitalised: frozenset
    spent: frozenset


def asked_for_the_words(reply_before: str) -> bool:
    return quick_first.without_a_fixed_line(reply_before).strip() in (WHAT_TO_SAY, ASKED_FOR_THE_WORDS)


def showed_a_card(reply_before: str) -> bool:
    said = quick_first.without_a_fixed_line(online_sharing.without_notes_to_the_person(reply_before.strip())).strip()
    return said.count(policy.QUESTION_START) == 1 and bool(policy.APPROVAL_ASKED.match(said))


def asked_for_the_words_or_a_yes(reply_before: str) -> bool:
    return asked_for_the_words(reply_before) or showed_a_card(reply_before)


def given_texts(user_texts: list[str], reply_before: str) -> list[str]:
    typed = [text or "" for text in user_texts]
    return typed[-2:] if len(typed) > 1 and asked_for_the_words_or_a_yes(reply_before) else typed[-1:]


def texts_with_words(user_texts: list[str], reply_before: str) -> list[str]:
    typed = [text or "" for text in user_texts]
    return typed[-2:] if len(typed) > 1 and reply_before.rstrip().endswith("?") else typed[-1:]


def value_text(value) -> str:
    return json.dumps(value) if isinstance(value, bool) else str(value)


def is_run_in(sent: list[str], typed: list[str]) -> bool:
    return bool(sent) and any(typed[start:start + len(sent)] == sent for start in range(len(typed)))


def was_typed_exactly(value, typed: list[list[str]]) -> bool:
    sent = tokens_of(value_text(value))
    return any(is_run_in(sent, said) for said in typed)


def without_closing(rest: list[str], closings: tuple = CLOSINGS) -> list[list[str]]:
    found = [rest]
    trimmed = list(rest)
    while trimmed and trimmed[-1] in END_MARKS:
        trimmed.pop()
    for closing in closings:
        if len(trimmed) >= len(closing) and tuple(trimmed[len(trimmed) - len(closing):]) == closing:
            cut = trimmed[:len(trimmed) - len(closing)]
            found.append(cut[:-1] if cut and cut[-1] == "," else cut)
    return found


def plain_reply(words: list[str]) -> list[str]:
    said = [word for word in words if is_content(word)]
    while said and said[0] in SOFTENING_WORDS:
        said.pop(0)
    return said


def is_change_of_mind(words: list[str]) -> bool:
    return tuple(plain_reply(words)) in CANCELLING_REPLIES


def is_message_answer(words: list[str]) -> bool:
    said = plain_reply(words)
    if not said or (words and words[-1] == "?"):
        return False
    return said[0] not in CHANGE_OF_MIND_WORDS and said[0] not in QUESTION_WORDS and said[0] not in SENDING_VERBS


def body_forms(body: list[str]) -> list[list[str]]:
    forms = [body]
    trimmed = list(body)
    while trimmed and trimmed[-1] in END_MARKS:
        trimmed.pop()
    if trimmed != body:
        forms.append(trimmed)
    if len(body) > 2 and (body[0], body[-1]) in QUOTE_PAIRS:
        forms += body_forms(body[1:-1])
    if len(body) > 1 and body[0] == ">":
        forms += body_forms(body[1:])
    return forms


def recipient_ends(request: list[str], start: int, recipients: list[list[str]]) -> list[int]:
    if not recipients:
        return [start]
    ends = []
    for index, recipient in enumerate(recipients):
        if request[start:start + len(recipient)] != recipient:
            continue
        end, others = start + len(recipient), recipients[:index] + recipients[index + 1:]
        if not others:
            ends.append(end)
        elif end < len(request) and request[end] in ("and", ","):
            ends += recipient_ends(request, end + 1, others)
    return ends


def joined_at(request: list[str], start: int, verb: str) -> list[int]:
    starts = [start]
    for join in (*JOINS, *JOINS_AFTER_VERB.get(verb, ())):
        if tuple(request[start:start + len(join)]) == join:
            after = start + len(join)
            starts += [after, after + 1] if request[after:after + 1] == [":"] else [after]
    return starts


def rests_after_recipient(request: list[str], end: int, verb: str) -> list[list[str]]:
    starts = [end]
    if request[end:end + 1] and request[end] in CHANNEL_WORDS and end + 1 < len(request):
        channel_end = end + 2
        starts += [channel_end, channel_end + 1] if request[channel_end:channel_end + 1] == [":"] else [channel_end]
    rests = []
    for start in starts:
        for joined in joined_at(request, start, verb):
            rests += without_closing(request[joined:])
    return rests


def said_to(request: list[str], start: int, recipients: list[list[str]]) -> list[list[str]]:
    found = []
    for position in range(start, len(request)):
        if request[position] != "to":
            continue
        for end in recipient_ends(request, position + 1, recipients):
            if [] in without_closing(request[end:], ENDINGS_AFTER_SAY_TO):
                found.append(request[start:position])
    return found


def could_go_on_the_name(request: list[str], end: int, capitalised: frozenset) -> bool:
    return end in capitalised and request[end] not in NEVER_PART_OF_A_NAME


def bodies_in(request: list[str], recipients: list[list[str]], capitalised: frozenset = frozenset()) -> list[list[str]]:
    position = 0
    while position < len(request) and request[position] in OPENING_WORDS:
        position += 1
    if position >= len(request) or request[position] not in SENDING_VERBS:
        return []
    verb, position = request[position], position + 1
    found = said_to(request, position, recipients) if verb == "say" else []
    while True:
        for end in recipient_ends(request, position, recipients):
            if recipients and could_go_on_the_name(request, end, capitalised):
                continue
            found += rests_after_recipient(request, end, verb)
        if position < len(request) and request[position] in FILLER_WORDS:
            position += 1
            continue
        return found


def spent_forms(texts: list[str]) -> frozenset:
    return frozenset(tuple(form) for text in texts for form in body_forms(tokens_of(text)))


def unspent(bodies: list[list[str]], spent: frozenset) -> list[list[str]]:
    return [body for body in bodies if not any(tuple(form) in spent for form in body_forms(body))]


def own_bodies(said: Typed, recipients: list[list[str]]) -> list[list[str]]:
    return unspent(bodies_in(said.words, recipients, said.capitalised), said.spent)


def answered_bodies(typed: list[Typed], recipients: list[list[str]]) -> list[list[str]]:
    request, answer = typed
    if [] not in bodies_in(request.words, recipients, request.capitalised) or not is_message_answer(answer.words):
        return []
    return unspent(without_closing(answer.words), answer.spent)


def typed_bodies(typed: list[Typed], recipients: list[list[str]], answered: bool) -> list[list[str]]:
    is_answer = answered and len(typed) == 2
    sources = typed[1:] if is_answer else typed
    bodies = [body for said in sources for body in own_bodies(said, recipients)]
    if is_answer:
        bodies += answered_bodies(typed, recipients)
    return [form for body in bodies for form in body_forms(body)]


def ends_in_marks_after(body: list[str], words: list[str]) -> bool:
    after = body[len(words):]
    return body[:len(words)] == words and bool(after) and all(token in END_MARKS for token in after)


def has_one_added_end_mark(sent: list[str], bodies: list[list[str]]) -> bool:
    if len(sent) < 2 or sent[-1] != FORGIVEN_END_MARK or not sent[-2][-1:].isalnum():
        return False
    words = sent[:-1]
    typed_with_marks = any(ends_in_marks_after(body, words) for body in bodies)
    return words in bodies and not typed_with_marks


def is_dictated(text: str, bodies: list[list[str]]) -> bool:
    sent = tokens_of(text)
    return bool(sent) and (sent in bodies or has_one_added_end_mark(sent, bodies))


def distinct_recipients(fields: list[Field]) -> list[list[str]]:
    found = []
    for field in fields:
        words = tokens_of(value_text(field.value))
        if words and words not in found:
            found.append(words)
    return found


def is_a_transcription(fields: list[Field], typed: list[Typed], defaults: dict, answered: bool) -> bool:
    recipients = [field for field in recipient_fields(fields) if not is_left_at_default(field, defaults)]
    words = [said.words for said in typed]
    if not all(was_typed_exactly(field.value, words) for field in recipients):
        return False
    texts = text_fields(fields)
    others = [field for field in fields if field not in recipient_fields(fields) and field not in texts]
    if not all(is_left_at_default(field, defaults) or was_typed_exactly(field.value, words) for field in others):
        return False
    bodies = typed_bodies(typed, distinct_recipients(recipients), answered)
    written = [field for field in texts if not is_left_at_default(field, defaults)]
    return all(is_dictated(field.value, bodies) for field in written)


def gives_no_words(given: list[str], recipient: set[str]) -> bool:
    if given and policy.is_plain_approval(given[-1]):
        return False
    said = [token for text in given for token in tokens_of(named_model.without_app_inserts(text)) if is_content(token)]
    if set(said) & REFERRING_WORDS:
        return False
    left = [word for word in said if word not in SENDING_WORDS and word not in FRAME_WORDS and word not in recipient]
    return not left


def sent_texts(arguments) -> list[str]:
    return [field.value for field in text_fields(arguments_fields(arguments))]


def typed_with_spent(given: list[str], sent_after: list[list[str]]) -> list[Typed]:
    padded = [[] for _ in given] + list(sent_after)
    spent = padded[len(padded) - len(given):]
    typed = []
    for text, sent in zip(given, spent):
        plain = named_model.without_app_inserts(text)
        typed.append(Typed(tokens_of(plain), capitalised_positions(plain), spent_forms(sent)))
    return typed


def decision(name: str, arguments, definition: dict | None, user_texts: list[str], reply_before: str,
             asks_itself: bool = False, sent_after: list[list[str]] = ()) -> str | None:
    if not is_sending_tool(name, definition):
        return None
    fields = arguments_fields(arguments)
    given = given_texts(user_texts, reply_before)
    answered = asked_for_the_words(reply_before)
    if answered and len(given) == 2 and is_change_of_mind(tokens_of(named_model.without_app_inserts(given[1]))):
        return CANCELLED
    typed = typed_with_spent(given, sent_after)
    if is_a_transcription(fields, typed, declared_defaults(definition), answered):
        return APP_ASKS if asks_itself else SEND
    recipient = {word for field in recipient_fields(fields) for word in tokens_of(value_text(field.value))}
    if gives_no_words(texts_with_words(user_texts, reply_before), recipient):
        return ASK_FOR_THE_WORDS
    return APP_ASKS if asks_itself else CONFIRM


def asks_with_its_own_card(name: str, client_names: set, client: str) -> bool:
    if name in BRAIN_EMAIL_TOOLS:
        return name not in client_names
    return name == DESKTOP_MESSAGE_TOOL and name in client_names and client == DESKTOP_CLIENT


def is_own_tool_for_the_user(name: str, client_names: set, client: str) -> bool:
    if name in BRAIN_TOOLS_FOR_THE_USER:
        return name not in client_names
    return name in DESKTOP_TOOLS_FOR_THE_USER and name in client_names and client == DESKTOP_CLIENT


def shown(value) -> str:
    return f'"{value}"' if isinstance(value, str) else json.dumps(value)


def escaped(character: str) -> str:
    return "\\u0020" if character == " " else json.dumps(character)[1:-1]


def with_visible_marks(text: str) -> str:
    shown_so_far = "".join(character if character.isprintable() else escaped(character) for character in text)
    return NOT_SEEN_ON_A_CARD.sub(lambda found: escaped(found.group(0)), shown_so_far)


def confirm_card(name: str, arguments, mark: str = "") -> str:
    if not plugin_names.is_plugin_tool(name):
        return sending_card(short_tool_name(name), arguments)
    card = sending_card(plugin_tool_shown(name), arguments)
    return with_visible_marks(card.replace("\\", "\\\\")) + mark


def plugin_card(name: str, arguments: dict, mark: str) -> str:
    given = f" with {exactly(arguments)}" if arguments else ""
    return f"using {plugin_tool_shown(name)}{given}{mark}"


def exactly(arguments: dict) -> str:
    return with_visible_marks(json.dumps(arguments, ensure_ascii=False, sort_keys=True))


def sending_card(tool: str, arguments) -> str:
    fields = arguments_fields(arguments)
    recipients = recipient_fields(fields)
    texts = text_fields(fields)
    message = texts[0] if texts else None
    details = [field for field in fields if field not in recipients and field is not message]
    who = ", ".join(f"{field.path} {field.value}" for field in recipients) or "to someone"
    card = f"sending a message with {tool} {who}"
    if details:
        card += " (" + "; ".join(f"{field.path} {shown(field.value)}" for field in details) + ")"
    return card + (f' and exactly this text: "{message.value}"' if message else "")


def confirm_cards(cards: list[str]) -> str:
    if len(cards) == 1:
        return cards[0]
    return MANY_MESSAGES.format(count=len(cards), cards="; ".join(f"{number}) {card}"
                                                                   for number, card in enumerate(cards, 1)))
