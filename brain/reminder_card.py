import auto_ask
import message_source
import policy

START = policy.HALF_READ_REMINDER
SHOWN = ("reminder_text", "when")
NO_TIME = "no time given"
TOO_LONG = ("I haven't set a reminder: one of its texts has {length:,} characters, and the card where you allow it shows at most {most:,}. "
            "You can't say yes to words you can't see. Ask again with a shorter text.")


def card(arguments: dict) -> str:
    what, when = (str(arguments.get(field) or "") for field in SHOWN)
    rest = auto_ask.details(arguments, SHOWN)
    shown = f'"{auto_ask.shown_whole(what)}", when: {auto_ask.shown_whole(when) or NO_TIME}'
    return auto_ask.inert(f"{START}{shown}" + (f" ({rest})" if rest else ""))


def why_no_yes_is_possible(arguments: dict) -> str:
    longest = max((len(str(part.value)) for part in message_source.arguments_fields(arguments)), default=0)
    return TOO_LONG.format(length=longest, most=auto_ask.MOST_SHOWN_CHARS) if longest > auto_ask.MOST_SHOWN_CHARS else ""


def is_card(reason: str) -> bool:
    return START in reason
