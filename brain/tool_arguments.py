import written_calls


def in_the_schema(arguments: dict, definition: dict | None) -> dict:
    declared = (((definition or {}).get("function") or {}).get("parameters") or {}).get("properties")
    return arguments if declared is None else {name: value for name, value in arguments.items() if name in declared}


def told_what_is_missing(name: str, arguments: dict, definition: dict | None) -> str | None:
    needed = (((definition or {}).get("function") or {}).get("parameters") or {}).get("required")
    return written_calls.missing_arguments_note(name, needed) if needed and not arguments else None
