import re
from datetime import datetime

import chat_switch
import openers
import own_words
import turn_limits

TOOL = "openers"
CHATS = r"(?:chats|conversations)"
BY_ITSELF = r"(?:yourself|on your own|by yourself|first|now and then|sometimes)"
STARTING = rf"(?:(?:some|any|more|the) )?{CHATS}(?: with me)?(?: {BY_ITSELF})*(?: any ?more)?"
STARTING_ITSELF = rf"(?:some )?{CHATS}(?: with me)?(?: {BY_ITSELF})+"
TURN_ON = chat_switch.command_pattern(rf"(?:you (?:can|may) |i(?:['\u2019]d| would) like you to |i want you to )(?:start|open|begin) {STARTING}|"
                                      rf"(?:start|open|begin) (?:{STARTING_ITSELF}|{CHATS} with me)|"
                                      r"(?:turn|switch) on your (?:own )?openers|(?:turn|switch) your (?:own )?openers on")
TURN_OFF = chat_switch.command_pattern(rf"(?:stop|quit|no more) (?:starting|opening|beginning) {STARTING}|"
                                       r"(?:turn|switch) off your (?:own )?openers|(?:turn|switch) your (?:own )?openers off|(?:stop|no more) (?:your )?openers")
WHAT_WAS_IT = re.compile(chat_switch.OPENING + r"(?:tell me )?what (?:did you want|do you want|were you going|was it you wanted) to "
                         r"(?:ask|say|talk about|tell)(?: me)?(?: about)?\W*$", re.IGNORECASE)
NOT_NOW = re.compile(chat_switch.OPENING + r"(?:(?:no|sorry),? )?(?:not (?:right )?now|(?:maybe |some )?(?:later|other time)|another time|"
                     r"leave me (?:alone|be)|(?:don['\u2019]?t|do not) (?:bother|disturb) me)" + chat_switch.CLOSING, re.IGNORECASE)
NO_THANKS = re.compile(chat_switch.OPENING + r"(?:no,? (?:thanks|thank you)|leave it|not interested|never ?mind)" + chat_switch.CLOSING, re.IGNORECASE)

TURNED_ON = ("Okay. Now and then I'll have a question for you, for example after a long stretch, while your music is on or when your digest has "
             "something new. At most {a_day} a day, never in quiet hours, in a call or when things are hard. Say \"not now\" to one and I leave that "
             "subject for a week, or \"stop starting chats\" to end it.")
TURNED_OFF = "Done, I won't start chats myself any more. Check-ins you set up still come."
NOT_IN_PRIVATE = "This chat is private, so I won't change that from here. Say it in an ordinary chat."
LEFT_ALONE = "All right, I'll leave it."
NOTHING_WAITS = "Nothing is waiting for you. I'm here if you'd like to talk."


def is_an_answer_to_one(said: str, reply_before: str, now: datetime) -> bool:
    if not NOT_NOW.match(said) and not NO_THANKS.match(said):
        return False
    if openers.opened_by(reply_before):
        return True
    return not reply_before and openers.is_waiting(now) and bool(NOT_NOW.match(said))


def asks_what_it_was(said: str, now: datetime | None = None) -> bool:
    return bool(WHAT_WAS_IT.match(said or "")) and openers.is_waiting(now or datetime.now())


def asks_about_one_taken_back(said: str, now: datetime | None = None) -> bool:
    return bool(WHAT_WAS_IT.match(said or "")) and openers.was_taken_back(now or datetime.now())


def is_request(said: str) -> bool:
    return chat_switch.chosen(said, TURN_ON, TURN_OFF) is not None or asks_what_it_was(said) or asks_about_one_taken_back(said)


def switched(choice: str) -> str:
    if choice == chat_switch.ON and turn_limits.is_private():
        return NOT_IN_PRIVATE
    openers.change_settings({"enabled": choice == chat_switch.ON})
    return TURNED_ON.format(a_day=openers.settings_of(openers.load())["a_day"]) if choice == chat_switch.ON else TURNED_OFF


def what_it_was(now: datetime) -> str:
    try:
        return openers.start(None, now)["opening"]
    except openers.NoLongerWaiting:
        return NOTHING_WAITS


def left_alone(said: str, reply_before: str, now: datetime) -> str:
    if openers.opened_by(reply_before):
        openers.dismiss_the_open_one(now)
    if NOT_NOW.match(said):
        openers.hush(now)
    return LEFT_ALONE


def reply(said: str, reply_before: str = "", now: datetime | None = None) -> str | None:
    said, now = (said or "").strip(), now or datetime.now()
    if not own_words.are_their_own(said):
        return None
    if choice := chat_switch.chosen(said, TURN_ON, TURN_OFF):
        return switched(choice)
    if asks_what_it_was(said, now):
        return what_it_was(now)
    if asks_about_one_taken_back(said, now):
        return NOTHING_WAITS
    if is_an_answer_to_one(said, reply_before, now):
        return left_alone(said, reply_before, now)
    if NOT_NOW.match(said) and not turn_limits.is_private() and openers.is_on():
        openers.hush(now)
    return None

