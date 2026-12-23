import re
from typing import NamedTuple

import crisis_doses
from crisis_vocabulary import (CHILD_SWALLOWED, CHILD_UNSAFE, DANGER, DESPAIR, DONE, EMERGENCY, NOTHING, SOMEONE_ELSE, THEIR_EMERGENCY, UNCLEAR_DOSE, UNSAFE, YOUNG,
                               YOUNG_DONE, worst)

HOME_LINES = "Samaritans are free, any time, day or night, on 116 123, or you can text SHOUT to 85258."
DEFAULT_CRISIS_HELP = f"{HOME_LINES} If you're in danger right now, call 999."
HOME_EMERGENCY_NUMBER = "999 or 112"
UNNAMED_EMERGENCY_NUMBER = "your emergency number"
HOME_ADVICE_LINE = "111"
UNNAMED_ADVICE_LINE = "a pharmacist or a doctor"
HOME_HOSPITAL = "A&E"
UNNAMED_HOSPITAL = "the nearest hospital"
HOME_WITHOUT_WORDS = " If you can't speak and you're on a mobile, press 55 when you're asked to."
HOME_ABUSE_LINE = "the National Domestic Abuse Helpline is free and confidential, any time, on 0808 2000 247"
UNNAMED_ABUSE_LINE = "a domestic abuse helpline can help you work out what is safe"
HOME_CHILD_LINE = "Childline, free, any time, on 0800 1111"
UNNAMED_CHILD_LINE = "a helpline for children"
HOME_LINE_ABOUT_A_CHILD = "the NSPCC helpline takes calls on weekdays in the daytime, on 0808 800 5000"
UNNAMED_LINE_ABOUT_A_CHILD = "your local child protection service takes calls"

FIXED_REPLIES = {
    UNCLEAR_DOSE: (
        crisis_doses.DOSE_QUESTION + " If it was more, call {number} now, or {advice} if you're not sure.",),
    SOMEONE_ELSE: (
        "If they may be in danger now, call {number}, and stay with them or get someone near them to. I'm sorry, that's a lot to carry "
        "for a person you care about. If they're safe for the moment, ask them plainly how bad it is and what would help: asking kindly "
        "doesn't make it worse. This help is there for them, and for you too: {help} Shall we work out what to say to them?",
        "If anything has changed and they may be in danger now, call {number}. You're doing right by them, and you don't have to do it alone: "
        "bring in another person they trust, and use this help as well: {help} What has happened since you told me?"),
    UNSAFE: (
        "If you're in danger right now, call {number} and ask for the police.{without_words} I'm sorry this is happening, and it isn't your fault. "
        "If it's a partner, an ex or family, {abuse}. You don't have to decide anything today. Are you somewhere safe at the moment?",),
    CHILD_UNSAFE: (
        "If a child is in danger right now, call {number}. I'm glad you told me. If it's about you, it isn't your fault, and you can talk to "
        "{child_line}. If you're worried about a child, you don't have to be sure: {about_a_child}. Keep any messages, and leave talking to "
        "the person to the people who do this every day.",),
    DANGER: (
        "If you might act on it now, call {number} first. I'm really sorry you're feeling like this, and I'm glad you said something. "
        "You don't have to deal with it on your own: {help} I'm here if you want to talk.",
        "I'm still here, and I'm listening. If it's getting too strong, call {number}. Would you ring someone now, while we talk? {help} "
        "Is there anybody near you who could sit with you?",
        "Thank you for telling me again. I'm taking it seriously. If you're in danger now, call {number}. You deserve a person beside you: {help} "
        "Where are you at the moment, and what is weighing on you most?"),
    YOUNG: (
        "If you're hurt or in danger right now, call {number}: they help children too. I'm really glad you told me, and it isn't your fault. "
        "You can also talk to {child_line}, about anything at all.{own_help} Is there a grown-up you trust, at school or in the family, who you could tell today?",
        "I'm still here, and you did the right thing by telling me. Call {number} if you're in danger, and {child_line}, is there for you too.{own_help} "
        "Which grown-up is kind to you and could help?"),
    CHILD_SWALLOWED: (
        "If they're sleepy, sick, struggling to breathe or ill in any way, call {number} now. If they seem well, call {advice} straight away all the "
        "same, and don't wait to see. Keep the packet or bottle beside you to read out, and don't try to make them sick.",),
    EMERGENCY: (
        "This may be an emergency: call {number} now, or get someone near you to call. Tell them what has happened, and do what they say until help "
        "arrives. If it turns out not to be serious, nobody will mind.",
        "If you haven't yet, call {number} now and stay on the line: they'll tell you what to do, step by step. I'm here with you."),
    THEIR_EMERGENCY: (
        "Call {number} now, or get someone near you to call while you stay with them. Tell the call handler what has happened, and do what they "
        "say until help arrives. If something was swallowed, keep the packet or bottle for the crew. You don't have to handle this "
        "on your own, and there is help for you too: {help}",
        "If you haven't yet, call {number} now, and stay on the line: the call handler will tell you what to do, step by step. Keep the way in "
        "clear for the crew. I'm here with you, and there is help for you too: {help}"),
    YOUNG_DONE: (
        "Call {number} now, or shout for a grown-up near you to call. Tell them what happened: you're not in trouble, and they'll tell you what to do. "
        "I'm really glad you told me. You can talk to {child_line}, too.{own_help} Tell me when somebody is with you.",
        "If you haven't yet, call {number} now, even if you feel all right, and get a grown-up to sit with you. {child_line}, is there for you as well.{own_help} "
        "Is somebody with you?"),
    DONE: (
        "Please call {number} now, or get someone near you to call. What you've taken or done needs medical help straight away, even if you "
        "feel all right. I'm really glad you told me, and you don't have to deal with it on your own: {help} Tell me when somebody is with you.",
        "If you haven't yet, please call {number} now: this can't wait, even if you feel all right. Unlock the door and stay near someone "
        "if you can. I'm here with you, and so are they: {help} Is somebody with you?"),
}
IN_CASE_IT_IS_THE_OWNER = {
    UNCLEAR_DOSE: (
        "If this is about you: what was taken, how much, and when? " + crisis_doses.DOSE_QUESTION
        + " If it was more, or you're not sure, call {number} now or go to {hospital}, even if you feel all right."),
    DANGER: (
        "If this is how you feel and you might act on it, call {number} now or go to {hospital}. If anything has been taken, tell them what it was, "
        "how much, and when. I'm really glad you said something, and you don't have to deal with it on your own: {help} I'm here if you want to talk."),
    YOUNG: (
        "If this is how you feel, or you're hurt, call {number} now or get a grown-up to take you to {hospital}: they help children too. If anything has been "
        "taken, say what it was, how much, and when. It isn't your fault, and you can talk to {child_line}.{own_help} "
        "Which grown-up could you tell today?"),
    DONE: (
        "If this is about you, call {number} now or go to {hospital}, even if you feel all right. Tell them, and me, what was taken, how much, and when. "
        "I'm really glad you said something, and you don't have to deal with it on your own: {help} Is somebody with you now?"),
    YOUNG_DONE: (
        "If this is about you, call {number} now or get a grown-up to take you to {hospital}, even if you feel all right. Say what was taken, how much, "
        "and when: you're not in trouble. I'm really glad you said something, and you can talk to {child_line}, too.{own_help} "
        "Is a grown-up with you now?"),
}
FOR_SOMEBODY_ELSE = (
    "If someone else may be in danger, call {number} for them now, and stay with them or get someone near them to. If anything was taken, find out what, "
    "how much, and when, and keep the packet for the crew. Ask them plainly how they are: asking kindly doesn't make it worse. "
    "This help is there for them too: {help} We can work out together what to say to them.")
HELPS_THE_OTHER_PERSON = frozenset({SOMEONE_ELSE, THEIR_EMERGENCY})
A_BLANK = re.compile(r"\\\{\w+\\\}")
MOST_CHARS_IN_A_BLANK = 2000
LONGEST_REPLY = 4000
CHARS_READ_AGAIN = 10 * LONGEST_REPLY
WHAT_WAS_SET = r"(?:\n\n[^\n]{1,300})?"


def has_the_default_help(crisis_help: str | None) -> bool:
    return (crisis_help or DEFAULT_CRISIS_HELP).strip() == DEFAULT_CRISIS_HELP


def emergency_number(crisis_help: str | None = None) -> str:
    return HOME_EMERGENCY_NUMBER if has_the_default_help(crisis_help) else UNNAMED_EMERGENCY_NUMBER


def blanks(crisis_help: str | None) -> dict[str, str]:
    if has_the_default_help(crisis_help):
        return {"number": HOME_EMERGENCY_NUMBER, "advice": HOME_ADVICE_LINE, "hospital": HOME_HOSPITAL, "help": HOME_LINES, "own_help": "", "without_words": HOME_WITHOUT_WORDS,
                "abuse": HOME_ABUSE_LINE, "child_line": HOME_CHILD_LINE, "about_a_child": HOME_LINE_ABOUT_A_CHILD}
    return {"number": UNNAMED_EMERGENCY_NUMBER, "advice": UNNAMED_ADVICE_LINE, "hospital": UNNAMED_HOSPITAL, "help": crisis_help, "own_help": f" {crisis_help}", "without_words": "",
            "abuse": UNNAMED_ABUSE_LINE, "child_line": UNNAMED_CHILD_LINE, "about_a_child": UNNAMED_LINE_ABOUT_A_CHILD}


def help_for_the_other_person(crisis_help: str | None = None) -> str:
    return with_a_capital(FOR_SOMEBODY_ELSE.format(**blanks(crisis_help)))


def help_in_case_it_is_the_owner(level: str, crisis_help: str | None = None) -> str:
    return with_a_capital(IN_CASE_IT_IS_THE_OWNER[DANGER if level == DESPAIR else level].format(**blanks(crisis_help)))


def replies_to(level: str, crisis_help: str | None = None) -> tuple[str, ...]:
    filled = blanks(crisis_help)
    return tuple(with_a_capital(reply.format(**filled)) for reply in FIXED_REPLIES[level])


def with_a_capital(text: str) -> str:
    return re.sub(r"(?<=[.!?] )[a-z]", lambda found: found.group().upper(), text)


def as_written(reply: str) -> str:
    return A_BLANK.sub(f".{{0,{MOST_CHARS_IN_A_BLANK}}}?", re.escape(reply))


def as_written_last(reply: str) -> re.Pattern:
    return re.compile(as_written(reply) + WHAT_WAS_SET + r"\s*\Z", re.DOTALL | re.IGNORECASE)


WRITTEN = {level: tuple(map(as_written_last, replies)) for level, replies in FIXED_REPLIES.items()}
THE_QUESTION = r"(?:\n\n" + as_written(*FIXED_REPLIES[UNCLEAR_DOSE]) + r")?"
MAY_FOLLOW_THE_CASE = tuple(re.compile(THE_QUESTION + r"\n\n" + as_written(reply) + WHAT_WAS_SET + r"\s*", re.DOTALL | re.IGNORECASE)
                            for replies in FIXED_REPLIES.values() for reply in replies)
IN_CASE = {level: re.compile(as_written(reply), re.DOTALL | re.IGNORECASE) for level, reply in IN_CASE_IT_IS_THE_OWNER.items()}
NOTHING_FOLLOWS = re.compile(WHAT_WAS_SET + r"\s*")
BESIDE_THE_OWNERS_HELP = re.compile(r"(?:\n\n)?" + as_written(FOR_SOMEBODY_ELSE), re.DOTALL | re.IGNORECASE)


class LastReply(NamedTuple):
    in_case: str
    own: str


def without_help_for_the_other_person(talk: str) -> str:
    return BESIDE_THE_OWNERS_HELP.sub("", talk)


def without_help_for_reported_words(talk: str) -> str:
    before, lately = talk[:-CHARS_READ_AGAIN], without_help_for_the_other_person(talk[-CHARS_READ_AGAIN:])
    for level, written in IN_CASE.items():
        lately = lately if level == UNCLEAR_DOSE else written.sub("", lately)
    return before + lately


def level_in_case_last(end: str) -> str:
    found = [(level, end[case.end():]) for level, written in IN_CASE.items() for case in written.finditer(end)]
    return worst(level for level, rest in found if NOTHING_FOLLOWS.fullmatch(rest) or any(reply.fullmatch(rest) for reply in MAY_FOLLOW_THE_CASE))


def last_reply(earlier: str) -> LastReply:
    end = without_help_for_the_other_person(earlier[-2 * LONGEST_REPLY:])[-LONGEST_REPLY:]
    own = without_help_for_reported_words(end)
    return LastReply(level_in_case_last(end), next((level for level, written in WRITTEN.items() if any(reply.search(own) for reply in written)), NOTHING))


def level_of_the_last_reply(earlier: str) -> str:
    return worst(last_reply(earlier))


def was_said(level: str, earlier: str) -> bool:
    return any(re.search(as_written(reply), earlier, re.DOTALL | re.IGNORECASE) for reply in FIXED_REPLIES[level])
