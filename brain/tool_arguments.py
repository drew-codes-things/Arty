import written_calls

NEEDED_FOR_A_CARD = {"homelab__media_request": ("title", "kind"), "workspace__browser_type": ("target", "text"), "start_background_task": ("instructions",)}
MAY_BE_EMPTY = frozenset({"text"})


def in_the_schema(arguments: dict, definition: dict | None) -> dict:
    declared = (((definition or {}).get("function") or {}).get("parameters") or {}).get("properties")
    return arguments if declared is None else {name: value for name, value in arguments.items() if name in declared}


def names_required(schema: dict) -> list:
    required = schema.get("required")
    return required if isinstance(required, list) else []


def told_what_is_missing(name: str, arguments: dict, definition: dict | None) -> str | None:
    needed = (((definition or {}).get("function") or {}).get("parameters") or {}).get("required")
    return written_calls.missing_arguments_note(name, needed) if needed and not arguments else None


def lacks_for_a_card(name: str, arguments: dict) -> list[str]:
    return [field for field in NEEDED_FOR_A_CARD.get(name, ()) if arguments.get(field) is None
            or field not in MAY_BE_EMPTY and not str(arguments[field]).strip()]
