from typing import NamedTuple

import asked_calls
import offered_times
import reply_rules
import repeated_calls
import timing
import yes_covers


class Talk(NamedTuple):
    said: str
    offered: yes_covers.Answered
    yes_to: yes_covers.Answered | None = None
    scheduled: tuple[dict, ...] = ()


def reminder_offered(talk: Talk) -> yes_covers.Reminder | None:
    return yes_covers.reminder_in(talk.offered.reply, talk.offered.said_before)


def time_in_the_answer(talk: Talk) -> offered_times.Answer | None:
    reminder = reminder_offered(talk)
    return offered_times.answered_with_a_time(talk.said, reminder.when, talk.offered.now, reminder.wakes) if talk.said and reminder else None


def moment_offered(talk: Talk) -> offered_times.Moment | None:
    reminder = reminder_offered(talk)
    return offered_times.moment(reminder.when, talk.offered.offered_at or talk.offered.now, reminder.wakes) if reminder else None


def is_covered(talk: Talk, arguments: dict) -> bool:
    return talk.yes_to is not None and yes_covers.is_named(yes_covers.REMINDS, arguments, talk.yes_to)


def keeps_the_time_offered(talk: Talk, arguments: dict) -> bool:
    offered, called = moment_offered(talk), offered_times.moment(str(arguments.get("when") or ""), talk.offered.now, reminder_offered(talk).wakes)
    return offered is not None and called is not None and (called.cron, called.first) == (offered.cron, offered.first)


def is_about_what_was_offered(talk: Talk, arguments: dict) -> bool:
    return yes_covers.is_named(yes_covers.REMINDS, {**arguments, "when": reminder_offered(talk).when}, talk.offered)


def is_another_thing_offered(talk: Talk, arguments: dict) -> bool:
    offer = yes_covers.offer_in(talk.offered.reply)
    held = yes_covers.things_held(arguments, offer)
    return bool(held) and all(held.isdisjoint(yes_covers.things_held(before, offer)) for before in talk.scheduled)


def refusal(talk: Talk, arguments: dict) -> str:
    answer, covered = time_in_the_answer(talk), is_covered(talk, arguments)
    if answer and answer.is_unclear and keeps_the_time_offered(talk, arguments) or answer and answer.when and not is_about_what_was_offered(talk, arguments):
        return reply_rules.SCHEDULE_NOT_ASKED
    if talk.scheduled and (covered and not is_another_thing_offered(talk, arguments) or answer and answer.when):
        return repeated_calls.ALREADY_MADE
    offered = moment_offered(talk) if covered else None
    has_passed = offered is not None and offered.first <= talk.offered.now
    return asked_calls.NEEDS_A_NEW_TIME.format(when=f"{offered.first:%a %d %b %Y, %H:%M}") if has_passed else ""


def when_agreed(talk: Talk, arguments: dict) -> str:
    called, answer, offered = str(arguments.get("when") or ""), time_in_the_answer(talk), moment_offered(talk)
    if answer and answer.when:
        agreed = offered_times.moment(answer.when, talk.offered.now, reminder_offered(talk).wakes, offered and offered.first)
        return agreed.phrase if agreed else answer.when
    if not is_covered(talk, arguments):
        return called
    if offered is None:
        return offered_times.in_english(called)
    counts_afresh = offered.cron or timing.counts_from_now(offered.phrase)
    still_means = offered_times.parsed(offered.phrase, talk.offered.now)
    return offered.phrase if counts_afresh or still_means and still_means.first == offered.first else f"{offered.first:%Y-%m-%d %H:%M}"


def settled(talk: Talk, arguments: dict) -> dict:
    when = when_agreed(talk, arguments)
    return {**arguments, "when": when} if when else arguments
