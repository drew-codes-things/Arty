import os
import sys

import settings_file
import setup_settings
import setup_state

from setup_state import OFF, ON

PUBLIC_PORT_SETTINGS = ("ARTY_PUBLIC_PORT", "BRAIN_PORT")
USUAL_PORT = "8081"
AGAIN, KEY, APPS = "again", "key", "apps"
USAGE = "usage: setup_code.py [again | key | apps [on | off]]"
IN_APPS_SWITCH = "settings_in_apps"
ALLOW_WORDS, AGREED = "allow it", "agreed"
ABOUT_APPS = ("Whoever has Arty's own key could then change Arty's models, rules and connections from the iPhone app, the Android app and Arty Desktop, and "
              "download or remove models. A change that weakens a safety rule still asks for that key again.")
ASK_TO_ALLOW = f"To allow it, type: {ALLOW_WORDS}\n"
APPS_STATE = "Changing Arty's settings from the apps is {state}. To switch it {other}: {command}"
NOT_FINISHED = "Finish the setup pages first: the last one asks whether the apps may change Arty's settings."
NOBODY_THERE = f"Nobody is there to type \"{ALLOW_WORDS}\": run it in a terminal. Nothing was changed."
NOT_ALLOWED = "Nothing was changed."
STILL_OTHERWISE = "Another program changed that setting again at the same moment. {found}"
NOT_SAVED = "Arty's settings file can't be used ({why}). Nothing was changed."
CHOICES = {(): None, (ON, AGREED): True, (OFF,): False}
ALREADY_DONE = "Arty is already set up. To change your answers run this with: again"


class Refused(Exception):
    pass


class AlreadyDone(Refused):
    pass


def public_port() -> str:
    return next((os.environ[name] for name in PUBLIC_PORT_SETTINGS if os.environ.get(name)), USUAL_PORT)


def told_of_a_new_code() -> str:
    return f"Set Arty up at http://127.0.0.1:{public_port()}/setup\nSetup code (works once, for 24 hours): {setup_state.new_code()}"


def show_new_code() -> None:
    print(told_of_a_new_code(), flush=True)


def is_on_for_the_apps() -> bool:
    return settings_file.read(setup_settings.live_file()).get(IN_APPS_SWITCH) is True


def told_of_the_apps(is_on: bool) -> str:
    state, other = (ON, OFF) if is_on else (OFF, ON)
    return APPS_STATE.format(state=state, other=other, command=setup_state.apps_command(other))


def switched_for_the_apps(words: list[str]) -> str:
    if tuple(words) not in CHOICES:
        raise Refused(USAGE)
    if not setup_state.is_done():
        raise Refused(NOT_FINISHED)
    is_wanted = CHOICES[tuple(words)]
    try:
        if is_wanted is not None:
            settings_file.change(setup_settings.live_file(), lambda settings: {**settings, IN_APPS_SWITCH: is_wanted})
        is_on = is_on_for_the_apps()
    except settings_file.BusySettingsFile as error:
        raise Refused(str(error)) from None
    except OSError as error:
        raise Refused(NOT_SAVED.format(why=error.strerror or type(error).__name__)) from None
    found = told_of_the_apps(is_on)
    if is_wanted not in (None, is_on):
        raise Refused(STILL_OTHERWISE.format(found=found))
    return found


def ask_a_person() -> None:
    if not sys.stdin.isatty():
        raise Refused(NOBODY_THERE)
    print(ABOUT_APPS, flush=True)
    try:
        typed = input(ASK_TO_ALLOW)
    except EOFError:
        typed = ""
    if typed.strip().lower() != ALLOW_WORDS:
        raise Refused(NOT_ALLOWED)


def answer(arguments: list[str]) -> str:
    if arguments[:1] == [APPS]:
        return switched_for_the_apps(arguments[1:])
    if arguments == [KEY]:
        return setup_state.keys()[setup_state.APP_KEY_NAME]
    if arguments != [AGAIN] and setup_state.is_done():
        raise AlreadyDone(ALREADY_DONE)
    told = told_of_a_new_code()
    setup_state.open_again()
    return told


def main(arguments: list[str]) -> int:
    if arguments not in ([], [AGAIN], [KEY], [APPS, ON], *([APPS, *words] for words in CHOICES)):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        if arguments == [APPS, ON]:
            ask_a_person()
            arguments = [*arguments, AGREED]
        print(answer(arguments), flush=True)
    except Refused as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(sys.argv[1:]))
