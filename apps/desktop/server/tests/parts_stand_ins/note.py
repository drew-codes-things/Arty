import os


def note(what):
    with open(os.environ["STAND_IN_NOTES"], "a", encoding="utf-8") as notes:
        notes.write(f"{what}\n")
