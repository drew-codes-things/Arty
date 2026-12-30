import os
from collections.abc import Callable
from pathlib import Path

OFFICIAL, LINKED = "official", "linked"
ROUTE_SETTING, RISK_SETTING = "WHATSAPP_ROUTE", "WHATSAPP_LINKED_RISK_ACCEPTED"
YES = "yes"
SHARED_SETTINGS = ("WHATSAPP_OWNER_NUMBER", "ARTY_API_KEY")
OFFICIAL_SETTINGS = ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN")
CHOICES = """How should Arty reach WhatsApp?
  1  The official business platform (needs a business account and a number of its own)
  2  Linking your own number, which is NOT allowed by WhatsApp
Type 1 or 2: """
OFFICIAL_CHOSEN = """The official route is chosen. Two limits come with it:
- WhatsApp only lets Arty write to someone within 24 hours of their last message. An Allow card that comes later waits
  until you write again; the apps show it at once.
- WhatsApp's terms for this platform restrict general-purpose AI assistants. Read the current terms before you rely on it:
  your account could be limited.
Put these in config.env, then start the bot: """
LINKED_WARNING = """WARNING: linking your own number is against WhatsApp's terms of service.
- WhatsApp can ban your number, for good and without notice. You would lose your chats and groups on it.
- An add-on that links your number can read every chat on it, not only the ones with Arty.
- Arty does not come with such an add-on and never downloads one.
Type yes to accept this risk, or anything else to stop: """
LINKED_CHOSEN = """The linked route is chosen, at your own risk. Arty has no add-on for it: put your own linked_route.py beside the bot (see the
README), and these in config.env: """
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


def run(path: Path, ask: Callable[[str], str] = input, tell: Callable[[str], None] = print) -> str:
    chosen = typed(ask, CHOICES)
    if chosen == "1":
        save_settings(path, {ROUTE_SETTING: OFFICIAL, RISK_SETTING: ""})
        tell(OFFICIAL_CHOSEN + ", ".join((*OFFICIAL_SETTINGS, *SHARED_SETTINGS)))
        return OFFICIAL
    if chosen == "2" and typed(ask, LINKED_WARNING) == YES:
        save_settings(path, {ROUTE_SETTING: LINKED, RISK_SETTING: YES})
        tell(LINKED_CHOSEN + ", ".join(SHARED_SETTINGS))
        return LINKED
    tell(NOTHING_CHANGED)
    return ""
