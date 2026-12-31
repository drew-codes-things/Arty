import os
import re
from collections.abc import Callable
from pathlib import Path

import whatsapp_linking

OFFICIAL, LINKED = "official", "linked"
ROUTE_SETTING, RISK_SETTING = "WHATSAPP_ROUTE", "WHATSAPP_LINKED_RISK_ACCEPTED"
LINKED_NUMBER, OWNER_NUMBER = "WHATSAPP_LINKED_NUMBER", "WHATSAPP_OWNER_NUMBER"
YES = "yes"
SHARED_SETTINGS = (OWNER_NUMBER, "ARTY_API_KEY")
OFFICIAL_SETTINGS = ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN")
CHOICES = """How should Arty reach WhatsApp?
  1  The official business platform (needs a business account and a number of its own)
  2  Linking a spare number like a second screen of WhatsApp, which is NOT allowed by WhatsApp
  3  Unlink the number that is linked now, and delete what was kept for it
Type 1, 2 or 3: """
OFFICIAL_CHOSEN = """The official route is chosen. Two limits come with it:
- WhatsApp only lets Arty write to someone within 24 hours of their last message. An Allow card that comes later waits
  until you write again; the apps show it at once.
- WhatsApp's terms for this platform restrict general-purpose AI assistants. Read the current terms before you rely on it:
  your account could be limited.
Put these in config.env, then start the bot: """
LINKED_WARNING = """WARNING: linking a number this way is against WhatsApp's terms of service.
- WhatsApp can ban your number, for good and without notice. You would lose the chats and groups on it.
- So use a spare number that you can do without, never the one you use yourself.
- Everyone who writes to that number gets an answer from Arty: you a real one, others a pairing code.
- The program that links it could read every chat on that number. Arty's takes only single chats that come in, and keeps no contacts.
- This was never tested with a real number.
Type yes to accept this risk, or anything else to stop: """
ASK_FOR_THE_NUMBER = "The spare number with its country code, such as +49 155 50007777: "
NOT_A_NUMBER = "That is no number with a country code, so nothing was linked. Run the setup again."
NOT_YOUR_OWN = "That is your own number. Link a spare one, so nothing was linked. Run the setup again."
LINKED_YOUR_OWN = "The number that is linked is your own. Unlink it (3 in the setup) and link a spare one."
LINKED_CHOSEN = "The linked route is chosen, at your own risk. Put these in config.env, then start the bot: "
NOTHING_CHANGED = "Nothing was changed."


def with_settings(text: str, values: dict[str, str]) -> str:
    kept = [line for line in text.splitlines() if line.partition("=")[0].strip() not in values]
    return "\n".join([*kept, *(f"{name}={value}" for name, value in values.items())]) + "\n"


def save_settings(path: Path, values: dict[str, str]) -> None:
    text = with_settings(path.read_text() if path.exists() else "", values)
    pending = path.with_name(path.name + ".tmp")
    pending.unlink(missing_ok=True)
    with os.fdopen(os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)
    os.replace(pending, path)


def typed(ask: Callable[[str], str], question: str) -> str:
    try:
        return ask(question).strip().lower()
    except EOFError:
        return ""


def settings_in(path: Path) -> dict[str, str]:
    lines = path.read_text().splitlines() if path.exists() else []
    return {name.strip(): value.strip().strip("\"'") for name, _, value in (line.partition("=") for line in lines)}


def full_number(written: str) -> str:
    digits = re.sub(r"[\s()+./-]", "", written).removeprefix("00")
    return digits if re.fullmatch(r"[1-9][0-9]{6,14}", digits) else ""


def link_a_number(path: Path, ask: Callable[[str], str], tell: Callable[[str], None]) -> bool:
    if reason := whatsapp_linking.what_is_missing(path.parent):
        tell(reason)
        return False
    number, own_number = full_number(typed(ask, ASK_FOR_THE_NUMBER)), full_number(settings_in(path).get(OWNER_NUMBER, ""))
    if not number or number == own_number:
        tell(NOT_YOUR_OWN if number else NOT_A_NUMBER)
        return False
    is_ready, linked_number = whatsapp_linking.link(path.parent, number, tell)
    if linked_number:
        save_settings(path, {LINKED_NUMBER: linked_number})
    if linked_number and linked_number == own_number:
        tell(LINKED_YOUR_OWN)
        return False
    return is_ready


def unlink(path: Path, tell: Callable[[str], None]) -> None:
    if whatsapp_linking.unlink(path.parent, tell):
        route = {} if settings_in(path).get(ROUTE_SETTING) == OFFICIAL else {ROUTE_SETTING: ""}
        save_settings(path, {**route, RISK_SETTING: "", LINKED_NUMBER: ""})


def run(path: Path, ask: Callable[[str], str] = input, tell: Callable[[str], None] = print) -> str:
    chosen = typed(ask, CHOICES)
    if chosen == "1":
        save_settings(path, {ROUTE_SETTING: OFFICIAL, RISK_SETTING: ""})
        tell(OFFICIAL_CHOSEN + ", ".join((*OFFICIAL_SETTINGS, *SHARED_SETTINGS)))
        return OFFICIAL
    if chosen == "2" and typed(ask, LINKED_WARNING) == YES:
        save_settings(path, {ROUTE_SETTING: LINKED, RISK_SETTING: YES})
        if link_a_number(path, ask, tell):
            tell(LINKED_CHOSEN + ", ".join(SHARED_SETTINGS))
        return LINKED
    if chosen == "3" and whatsapp_linking.has_link(path.parent):
        unlink(path, tell)
        return ""
    tell(NOTHING_CHANGED)
    return ""
