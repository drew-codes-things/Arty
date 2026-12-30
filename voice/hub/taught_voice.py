WISHES = ("teach", "stop_teaching", "forget", "on", "off")
SWITCHES = ("available", "on", "teaching", "kept")
MAX_NOTE_CHARS = 300
NOTHING_KNOWN = {"available": False, "on": False, "teaching": False, "kept": False, "taught": 0,
                 "note": "The room assistant hasn't said anything about the voice check yet. If it stays like this, update the room assistant."}


def wish_in(body) -> str | None:
    wish = body.get("wish") if isinstance(body, dict) else None
    return wish if isinstance(wish, str) and wish in WISHES else None


def checked_status(body) -> dict | None:
    if not isinstance(body, dict):
        return None
    body = {"kept": bool(body.get("taught")), **body}
    if not all(isinstance(body.get(name), bool) for name in SWITCHES):
        return None
    taught, note = body.get("taught"), body.get("note")
    if isinstance(taught, bool) or not isinstance(taught, int) or taught < 0 or not isinstance(note, str):
        return None
    return {**{name: body[name] for name in SWITCHES}, "taught": taught, "note": note[:MAX_NOTE_CHARS]}
