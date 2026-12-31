import logging
import os
import queue
import re
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Mapping
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "shared"))

import arty_bot  # noqa: E402
import whatsapp_routes  # noqa: E402
import whatsapp_setup  # noqa: E402
from arty_bot import (CARD_BUTTON, CARD_ID, GROUPS_PATH, NETWORK_ERRORS, NOT_SHOWN_YET, OTHER_PERSON_NOTE, PENDING,  # noqa: E402
                      TASK_CARD_KIND, as_asked, as_file_part, as_history, chunks, load_config, new_cards, trimmed, without_quotes)
from whatsapp_routes import DAY_SECONDS, Incoming, MessageRefused, OfficialRoute, Route, WindowClosed  # noqa: E402

CLIENT_NAME = "whatsapp"
GUESTS_PATH = "/v1/guests"
TEXT_LIMIT = 4096
CARD_TEXT_CHARS = 3500
CLOCK_AHEAD_SECONDS = 300
RETRY_SECONDS = 5
TYPING_EVERY_SECONDS = 20
MOST_WAITING_FROM_OTHERS = 200
MOST_CARD_TRIES = 3
SHOWN_DIGITS = 4
DEFAULT_BRAIN_URL = "http://127.0.0.1:8081/v1/chat/completions"
DEFAULT_LISTEN_HOST, DEFAULT_LISTEN_PORT, DEFAULT_API_VERSION = "127.0.0.1", "8092", "v24.0"
ANSWERED_HERE = "WhatsApp"
WHATSAPP_NOTE = ("You are replying on WhatsApp. Keep replies short (under 1500 characters unless asked for more) "
                 "and use plain text: no markdown tables or headings.")
PAIRING_REPLY = ("This number answers only people it has been paired with. Your pairing code is {code}. It runs out in {minutes} minutes.\n\n"
                 "If you know who runs this number, give them the code yourself, and write again once they have approved it. What you "
                 "just wrote was not read or kept.")
FRESH_START = "Fresh start: I've forgotten this chat's recent messages (my long-term memory stays)."
CANNOT_READ = "I can only read text, pictures, voice notes, videos and files here."
GUESTS_SEND_TEXT = "I can only read text from guests."
GUEST_ANSWER_FAILED = "I couldn't answer just now. Try again in a moment."
CARDS_WAITED = ("WhatsApp only lets me write to you within 24 hours of your last message, so these Allow cards had to wait "
                "until you wrote: {count}")
CARD_REFUSED = "WhatsApp won't take the Allow card for task #{task}, so I've stopped trying. Answer it in one of Arty's apps."
CARD_ASKS = "Allow or deny task #{task}?"
CARD_ASKS_WHEN_CUT = "Deny task #{task} here, or open the Arty app to answer it."
CARD_CLOSED = "Task #{task}: {line}"
NO_GUESTS = "There are no guests, and nobody is waiting to be one."
GUESTS_HEADING = "People who asked to chat with me:"
GUESTS_HELP = ("Send /guests remove and the number to remove one. A removed person can ask for a new code. Send /guests code and a number "
               "with its country code to have a code made for it.")
NUMBER_UNCLEAR = ("I made no code, because that number has no country code I can be sure of. Write it with a plus and the country code first, "
                  "for example +49 155 50007777.")
ZERO_IN_NUMBER = ("I did nothing, because that number has a zero after its country code, which is only dialled inside the country. Write it "
                  "without that zero, for example +49 155 50007777 and not +49 0155 50007777.")
GUEST_EXPECTED = ("The next message from that number within {hours} hours gets a code, also when today's codes have run out. "
                  "The Allow card for it comes then.")
GUEST_ALREADY = {"approved": "That number is a guest already.", "waiting": "That number has a code already. Answer its Allow card."}
GUEST_REMOVED = "Removed, and I've deleted what I kept about them."
GUEST_UNKNOWN = "That number is not on the list."
GUESTS_FAILED = "I couldn't look after the guests just now. Try again in a moment."
GUESTS_COMMAND = re.compile(r"/guests(?:\s+(?P<action>remove|code)\s+(?P<number>[0-9+() -]{6,30}))?", re.IGNORECASE)
YES_TOO_EARLY = ("I didn't count that yes, because WhatsApp hadn't told me that my last message reached you before you wrote it. If that "
                 "message asks you something, it is still open: say yes again, as a reply to that message.")
NEW_COMMAND = re.compile(r"/new", re.IGNORECASE)
TRUNK_ZERO = re.compile(r"\(\s*0\s*\)")
INTERNATIONAL_NUMBER = re.compile(r"(?:\+|00)([1-9][0-9]{6,14})")
COUNTRY_CODE = re.compile(r"[17]|2[07]|3[0-469]|4[013-9]|5[1-8]|6[0-6]|8[1246]|9[0-58]|[0-9]{3}")
ZERO_BELONGS_AFTER = ("39", "225", "229", "242", "378")

log = logging.getLogger("arty-whatsapp")


def ending(person: str) -> str:
    return f"...{person[-SHOWN_DIGITS:]}"


class SeenMessages:
    def __init__(self, path: Path, owner: str, clock: Callable[[], float]):
        self.path, self.owner, self.clock, self.lock = path, owner, clock, threading.Lock()
        saved = arty_bot.load_json(path)
        self.times = whatsapp_routes.as_dict(saved.get("times"))
        self.owner_wrote = saved.get("owner_wrote", 0)

    def is_in_time(self, sent_at: int) -> bool:
        return -CLOCK_AHEAD_SECONDS <= self.clock() - sent_at < DAY_SECONDS

    def new_ones(self, messages: list[Incoming]) -> list[Incoming]:
        with self.lock:
            fresh = {message.message_id: message for message in messages
                     if self.is_in_time(message.sent_at) and message.message_id not in self.times}
            if not fresh:
                return []
            kept = {key: sent_at for key, sent_at in self.times.items() if self.is_in_time(sent_at)}
            kept |= {key: message.sent_at for key, message in fresh.items()}
            owner_wrote = max([self.owner_wrote, *(message.sent_at for message in fresh.values() if message.sender == self.owner)])
            arty_bot.save_json(self.path, {"times": kept, "owner_wrote": owner_wrote})
            self.times, self.owner_wrote = kept, owner_wrote
            return list(fresh.values())


class OwnerCards:
    def __init__(self, bot: "Bot", path: Path):
        self.bot, self.path, self.lock = bot, path, threading.Lock()
        saved = arty_bot.load_sent_cards(path)
        self.last, self.sent = saved["last"], saved["sent"]
        self.held = saved["held"] if isinstance(saved.get("held"), dict) else {}

    def save(self) -> None:
        arty_bot.save_json(self.path, {"last": self.last, "sent": self.sent, "held": self.held})

    def follow_once(self) -> None:
        cards, last = new_cards(self.bot.brain_call, self.last)
        with self.lock:
            for card in cards:
                self.note(card)
            self.last = last
            self.send_held()
            self.save()

    def note(self, card: dict) -> None:
        card_id = card.get("id")
        if not isinstance(card_id, str) or not CARD_ID.fullmatch(card_id):
            return
        if card.get("state") != PENDING:
            self.held.pop(card_id, None)
            if self.sent.pop(card_id, None) and card.get("answered_by") != ANSWERED_HERE:
                self.tell_closed(card)
        elif card.get("kind") == TASK_CARD_KIND and card_id not in self.sent:
            self.held.setdefault(card_id, {"card": card, "is_late": False, "is_told": False})

    def tell_closed(self, card: dict) -> None:
        try:
            self.bot.say(self.bot.owner, CARD_CLOSED.format(task=card.get("task_id"), line=card.get("line", "")))
        except OSError as error:
            log.warning("couldn't say that an Allow card was answered: %s", error)

    def send_waiting(self) -> None:
        with self.lock:
            if self.held:
                self.send_held()
                self.save()

    def send_held(self) -> None:
        try:
            late = [held for held in self.held.values() if held["is_late"]]
            if late:
                self.bot.say(self.bot.owner, CARDS_WAITED.format(count=len(late)))
                for held in late:
                    held["is_late"] = False
            for card_id, held in list(self.held.items()):
                self.send_or_set_aside(card_id, held)
                self.sent[card_id] = True
                del self.held[card_id]
        except WindowClosed:
            for held in self.held.values():
                held["is_late"] = True
        except OSError as error:
            log.warning("couldn't send an Allow card, so it is tried again: %s", error)

    def send_or_set_aside(self, card_id: str, held: dict) -> None:
        try:
            self.send(card_id, held)
        except MessageRefused as error:
            held["tries"] = held.get("tries", 0) + 1
            if held["tries"] < MOST_CARD_TRIES:
                raise
            self.bot.say(self.bot.owner, CARD_REFUSED.format(task=held["card"].get("task_id")))
            log.warning("set an Allow card aside after %d tries: %s", held["tries"], error)

    def send(self, card_id: str, held: dict) -> None:
        text = arty_bot.card_text(held["card"], arty_bot.shown_words(held["card"], CARD_TEXT_CHARS))
        if len(text) > whatsapp_routes.MOST_BUTTON_TEXT_CHARS:
            if not held["is_told"]:
                self.bot.say(self.bot.owner, text)
                held["is_told"] = True
            text = (CARD_ASKS_WHEN_CUT if arty_bot.is_too_long_to_show(held["card"], CARD_TEXT_CHARS) else CARD_ASKS).format(
                task=held["card"].get("task_id"))
        self.bot.send_within_window(self.bot.owner, self.bot.route.send_buttons, text,
                                    [(f"c:{card_id}:{answer}", title) for title, answer in arty_bot.card_buttons(held["card"], CARD_TEXT_CHARS)])


class Bot:
    def __init__(self, route: Route, owner: str, brain_url: str, api_key: str, folder: Path = HERE, clock: Callable[[], float] = time.time):
        self.route, self.owner, self.brain_url, self.api_key, self.clock = route, owner, brain_url, api_key, clock
        self.brain_base = brain_url.split("/v1/", 1)[0]
        self.history: list[dict] = []
        self.last_answer_ids: list[str | None] = []
        self.is_lost_answer_told = False
        self.guest_histories: dict[str, list] = defaultdict(list)
        self.seen = SeenMessages(folder / "seen-messages.json", owner, clock)
        self.last_heard: dict[str, int] = {owner: self.seen.owner_wrote}
        self.cards = OwnerCards(self, folder / "sent-cards.json")
        self.pressed: queue.Queue = queue.Queue()
        self.from_owner: queue.Queue = queue.Queue()
        self.from_others: queue.Queue = queue.Queue(MOST_WAITING_FROM_OTHERS)

    def brain_call(self, method: str, path: str, body: dict | None = None, http_timeout: int = 30) -> tuple[int, dict]:
        return arty_bot.brain_call(self.brain_base, self.api_key, method, path, body, http_timeout)

    def take(self, messages: list[Incoming]) -> None:
        for message in self.seen.new_ones(messages):
            if message.sender != self.owner:
                self.queue_from_others(message)
                continue
            self.last_heard[self.owner] = max(message.sent_at, self.last_heard[self.owner])
            (self.pressed if message.pressed else self.from_owner).put(message)

    def queue_from_others(self, message: Incoming) -> None:
        try:
            self.from_others.put_nowait(message)
        except queue.Full:
            log.warning("too many messages from others at once, so one from %s was dropped", ending(message.sender))

    def send_within_window(self, to: str, send: Callable, *parts) -> str | None:
        window = self.route.window_seconds
        if window is not None and self.clock() - self.last_heard.get(to, 0) >= window:
            raise WindowClosed("their last message is more than 24 hours old")
        try:
            return send(to, *parts)
        except WindowClosed:
            self.last_heard[to] = 0
            raise

    def say(self, to: str, text: str) -> list[str | None]:
        return [self.send_within_window(to, self.route.send_text, part) or None for part in chunks(text, TEXT_LIMIT)]

    def handle_owner(self, message: Incoming) -> None:
        self.cards.send_waiting()
        own_text = without_quotes(message.text) if message.is_typed_by_the_sender() else ""
        if NEW_COMMAND.fullmatch(own_text):
            self.history = []
            return self.say(self.owner, FRESH_START)
        if guests := GUESTS_COMMAND.fullmatch(own_text):
            return self.say(self.owner, self.guests_answer(guests["action"], guests["number"]))
        if not message.is_readable:
            return self.say(self.owner, CANNOT_READ)
        return self.answer_owner(message)

    def content_of(self, message: Incoming) -> str | list:
        if message.attachment is None:
            return message.text
        data = self.route.download(message.attachment)
        file_id = arty_bot.upload_to_brain(self.brain_base, self.api_key, data, message.attachment.name, message.attachment.mime)
        return [{"type": "text", "text": message.text or arty_bot.NO_WORDS},
                as_file_part(file_id, message.attachment.name, message.attachment.is_recorded and message.is_typed_by_the_sender())]

    def last_answer_shown_at(self) -> float:
        times = [self.route.shown_at(message_id) if message_id else None for message_id in self.last_answer_ids]
        return NOT_SHOWN_YET if None in times else max(times, default=NOT_SHOWN_YET)

    def is_before_the_last_answer(self, message: Incoming) -> bool:
        if not self.history or message.replies_to in self.last_answer_ids[-1:]:
            return False
        return message.sent_at <= self.last_answer_shown_at()

    def answer_owner(self, message: Incoming) -> None:
        is_early = self.is_before_the_last_answer(message)
        is_a_yes = message.is_typed_by_the_sender() and message.attachment is None and arty_bot.is_only_a_yes(message.text)
        if is_early and is_a_yes and not self.is_lost_answer_told:
            self.say(self.owner, YES_TOO_EARLY)
            self.is_lost_answer_told = not any(self.last_answer_ids)
            return None
        try:
            asked = as_asked(self.content_of(message), message.sent_at, message.is_typed_by_the_sender(),
                             is_early or bool(message.replies_to) and message.replies_to not in self.last_answer_ids)
        except (*NETWORK_ERRORS, KeyError) as error:
            log.error("couldn't pass a file on to Arty: %s", error)
            return self.say(self.owner, f"I couldn't open that file ({error}).")
        note = "\n\n".join([WHATSAPP_NOTE, *([OTHER_PERSON_NOTE] if message.is_passed_on else [])])
        try:
            with self.typing(message):
                answer = arty_bot.ask_brain(self.brain_url, self.api_key, CLIENT_NAME,
                                            [{"role": "system", "content": note}, *self.history, asked], "owner")
        except (*NETWORK_ERRORS, KeyError) as error:
            log.error("brain request failed: %s", error)
            return self.say(self.owner, f"I couldn't reach my brain just now ({error}). The AI server may be switched off.")
        answer = arty_bot.send_made_files(self.brain_base, answer, self.send_file_to_owner)
        answered = {"role": "assistant", "content": answer, "time": int(self.clock())}
        self.history = trimmed([*self.history, as_history(asked, message.is_passed_on), answered])
        self.last_answer_ids, self.is_lost_answer_told = [], False
        self.last_answer_ids = self.say(self.owner, answer)
        return None

    def send_file_to_owner(self, name: str, data: bytes) -> None:
        self.send_within_window(self.owner, self.route.send_file, name, data)

    def expect_guest(self, number: str | None) -> str:
        if number is None:
            return NUMBER_UNCLEAR
        status, body = self.brain_call("POST", f"{GUESTS_PATH}/expect", {"client": CLIENT_NAME, "person": f"{CLIENT_NAME}:{number}"})
        if status != 200:
            return GUESTS_FAILED
        return GUEST_ALREADY.get(body.get("state")) or GUEST_EXPECTED.format(hours=int(body["lasts_seconds"]) // 3600)

    def guests_answer(self, action: str | None, typed: str | None) -> str:
        try:
            if action is not None:
                full_number = international_digits(typed)
                if full_number and has_a_dialled_zero(full_number):
                    return ZERO_IN_NUMBER
                if action.lower() == "code":
                    return self.expect_guest(full_number)
                number = full_number or digits_of(typed)
                status, body = self.brain_call("POST", f"{GUESTS_PATH}/remove", {"client": CLIENT_NAME, "person": f"{CLIENT_NAME}:{number}"})
                self.guest_histories.pop(number, None)
                return GUESTS_FAILED if status != 200 else GUEST_REMOVED if body.get("removed") else GUEST_UNKNOWN
            status, body = self.brain_call("GET", GUESTS_PATH)
        except NETWORK_ERRORS as error:
            log.warning("couldn't look after the guests: %s", error)
            return GUESTS_FAILED
        if status != 200:
            return GUESTS_FAILED
        people = [f"{guest['person'].partition(':')[2]}: {guest['state']}" for guest in body.get("guests") or []
                  if guest["person"].startswith(f"{CLIENT_NAME}:")]
        return "\n".join([GUESTS_HEADING, *people, GUESTS_HELP]) if people else NO_GUESTS

    def handle_press(self, message: Incoming) -> None:
        pressed = CARD_BUTTON.fullmatch(message.pressed)
        if pressed is None or not message.is_typed_by_the_sender():
            return
        result, card = arty_bot.answer_card(self.brain_call, CLIENT_NAME, pressed.group(1), pressed.group(2))
        self.say(self.owner, result if card is None else CARD_CLOSED.format(task=card.get("task_id"), line=result))

    def handle_other(self, message: Incoming) -> None:
        person = f"{CLIENT_NAME}:{message.sender}"
        status, body = self.brain_call("POST", f"{GUESTS_PATH}/ask", {"client": CLIENT_NAME, "person": person})
        if status != 200:
            raise RuntimeError(f"the brain answered {status} about a guest")
        self.last_heard[message.sender] = message.sent_at
        if body.get("state") == "approved":
            return self.answer_guest(message, person)
        self.guest_histories.pop(message.sender, None)
        if code := body.get("code"):
            self.say(message.sender, PAIRING_REPLY.format(code=code, minutes=int(body["lasts_seconds"]) // 60))
        return self.last_heard.pop(message.sender, None)

    def answer_guest(self, message: Incoming, person: str) -> None:
        if message.pressed:
            return
        if not message.text or message.attachment is not None:
            return self.say(message.sender, GUESTS_SEND_TEXT)
        history, asked = self.guest_histories[message.sender], {"role": "user", "content": message.text}
        try:
            with self.typing(message):
                status, answered = self.brain_call("POST", f"{GROUPS_PATH}/chat", {
                    "client": CLIENT_NAME, "group": person, "speaker": {"id": person}, "own_words": message.is_typed_by_the_sender(),
                    "messages": [{"role": "system", "content": WHATSAPP_NOTE}, *history, asked]}, arty_bot.BRAIN_TIMEOUT_SECONDS)
        except NETWORK_ERRORS as error:
            log.error("a guest request failed: %s", error)
            return self.say(message.sender, GUEST_ANSWER_FAILED)
        if status == 409:
            self.guest_histories.pop(message.sender, None)
            return
        if status != 200:
            log.error("the brain answered %s to a guest request", status)
            return self.say(message.sender, GUEST_ANSWER_FAILED)
        if not answered.get("keep_history"):
            self.guest_histories.pop(message.sender, None)
        elif self.guest_histories.get(message.sender) is history:
            self.guest_histories[message.sender] = trimmed([*history, asked, {"role": "assistant", "content": answered["reply"]}])
        return self.say(message.sender, answered["reply"])

    def typing(self, message: Incoming) -> "Typing":
        return Typing(self.route, message.message_id)

    def work_through(self, waiting: queue.Queue, handle: Callable[[Incoming], None]) -> None:
        while True:
            self.work_once(waiting, handle)

    def work_once(self, waiting: queue.Queue, handle: Callable[[Incoming], None]) -> None:
        message = waiting.get()
        try:
            handle(message)
        except WindowClosed as error:
            log.warning("couldn't answer %s: %s", ending(message.sender), error)
        except NETWORK_ERRORS as error:
            log.error("couldn't answer %s: %s", ending(message.sender), error)
        except Exception:
            log.exception("handling a message failed")

    def follow_cards(self) -> None:
        while True:
            try:
                self.cards.follow_once()
            except NETWORK_ERRORS as error:
                log.warning("following Allow cards failed: %s", error)
                time.sleep(RETRY_SECONDS)

    def run(self) -> None:
        for name, waiting, handle in (("buttons", self.pressed, self.handle_press), ("owner", self.from_owner, self.handle_owner),
                                      ("others", self.from_others, self.handle_other)):
            threading.Thread(target=self.work_through, args=(waiting, handle), name=name, daemon=True).start()
        threading.Thread(target=self.follow_cards, name="allow-cards", daemon=True).start()
        self.route.run(self.take)


class Typing:
    def __init__(self, route: Route, message_id: str):
        self.route, self.message_id, self.done = route, message_id, threading.Event()

    def __enter__(self) -> None:
        threading.Thread(target=self.keep_showing, name="typing", daemon=True).start()

    def __exit__(self, *error) -> None:
        self.done.set()

    def keep_showing(self) -> None:
        while not self.done.is_set():
            try:
                self.route.show_typing(self.message_id)
            except OSError:
                return
            self.done.wait(TYPING_EVERY_SECONDS)


def digits_of(number: str) -> str:
    return re.sub(r"[\s()+-]", "", number)


def international_digits(typed: str) -> str | None:
    found = INTERNATIONAL_NUMBER.fullmatch(re.sub(r"[\s()-]", "", TRUNK_ZERO.sub("", typed)))
    return found and found.group(1)


def has_a_dialled_zero(full_number: str) -> bool:
    code = COUNTRY_CODE.match(full_number).group()
    return full_number.startswith("0", len(code)) and code not in ZERO_BELONGS_AFTER


def owner_number(settings: Mapping[str, str]) -> str:
    return digits_of(settings.get("WHATSAPP_OWNER_NUMBER", ""))


def missing_settings(settings: Mapping[str, str]) -> list[str]:
    is_official = settings.get(whatsapp_setup.ROUTE_SETTING) == whatsapp_setup.OFFICIAL
    needed = (*(whatsapp_setup.OFFICIAL_SETTINGS if is_official else ()), *whatsapp_setup.SHARED_SETTINGS)
    missing = [name for name in needed if not settings.get(name, "").strip()]
    if "WHATSAPP_OWNER_NUMBER" not in missing and not whatsapp_routes.PERSON.fullmatch(owner_number(settings)):
        missing.append("WHATSAPP_OWNER_NUMBER (your number with its country code, digits only)")
    if not re.fullmatch(r"[0-9]{1,5}", settings.get("WHATSAPP_LISTEN_PORT") or DEFAULT_LISTEN_PORT):
        missing.append("WHATSAPP_LISTEN_PORT (a number)")
    return missing


def why_not_ready(settings: Mapping[str, str]) -> str:
    route = settings.get(whatsapp_setup.ROUTE_SETTING, "")
    if route not in (whatsapp_setup.OFFICIAL, whatsapp_setup.LINKED):
        return "WhatsApp is not set up, so nothing was started. Run: python arty_whatsapp.py setup"
    if route == whatsapp_setup.LINKED and settings.get(whatsapp_setup.RISK_SETTING) != whatsapp_setup.YES:
        return "Linking your own number needs your yes to its warning first. Run: python arty_whatsapp.py setup"
    if route == whatsapp_setup.LINKED and settings.get(whatsapp_setup.LINKED_NUMBER, "") == owner_number(settings) != "":
        return "The linked number is your own. Link a spare one. Run: python arty_whatsapp.py setup"
    if missing := missing_settings(settings):
        return "Put these in config.env, then start again: " + ", ".join(missing)
    return ""


def chosen_route(settings: Mapping[str, str], folder: Path = HERE) -> Route:
    if settings[whatsapp_setup.ROUTE_SETTING] == whatsapp_setup.LINKED:
        return whatsapp_routes.linked_route(folder)
    return OfficialRoute(*(settings[name].strip() for name in whatsapp_setup.OFFICIAL_SETTINGS),
                         settings.get("WHATSAPP_API_VERSION") or DEFAULT_API_VERSION,
                         settings.get("WHATSAPP_LISTEN_HOST") or DEFAULT_LISTEN_HOST,
                         int(settings.get("WHATSAPP_LISTEN_PORT") or DEFAULT_LISTEN_PORT))


def main(arguments: list[str]) -> None:
    if arguments == ["setup"]:
        whatsapp_setup.run(HERE / "config.env")
        return
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    load_config(HERE / "config.env")
    if reason := why_not_ready(os.environ):
        print(reason)
        return
    try:
        route = chosen_route(os.environ, HERE)
    except whatsapp_routes.NoAdapter as error:
        print(f"The linked route can't start: {error}.")
        return
    Bot(route, owner_number(os.environ), os.environ.get("BRAIN_URL") or DEFAULT_BRAIN_URL, os.environ["ARTY_API_KEY"]).run()


if __name__ == "__main__":
    main(sys.argv[1:])
