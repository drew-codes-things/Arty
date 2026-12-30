import os
import sys

import setup_state

PUBLIC_PORT_SETTINGS = ("ARTY_PUBLIC_PORT", "BRAIN_PORT")
USUAL_PORT = "8081"
AGAIN, KEY = "again", "key"
USAGE = "usage: setup_code.py [again | key]"
ALREADY_DONE = "Arty is already set up. To change your answers run this with: again"


class AlreadyDone(Exception):
    pass


def public_port() -> str:
    return next((os.environ[name] for name in PUBLIC_PORT_SETTINGS if os.environ.get(name)), USUAL_PORT)


def told_of_a_new_code() -> str:
    return f"Set Arty up at http://127.0.0.1:{public_port()}/setup\nSetup code (works once, for 24 hours): {setup_state.new_code()}"


def show_new_code() -> None:
    print(told_of_a_new_code(), flush=True)


def answer(arguments: list[str]) -> str:
    if arguments == [KEY]:
        return setup_state.keys()[setup_state.APP_KEY_NAME]
    if arguments != [AGAIN] and setup_state.is_done():
        raise AlreadyDone(ALREADY_DONE)
    told = told_of_a_new_code()
    setup_state.open_again()
    return told


def main(arguments: list[str]) -> int:
    if arguments not in ([], [AGAIN], [KEY]):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        print(answer(arguments), flush=True)
    except AlreadyDone as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(sys.argv[1:]))
