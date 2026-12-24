def in_the_schema(arguments: dict, definition: dict | None) -> dict:
    declared = (((definition or {}).get("function") or {}).get("parameters") or {}).get("properties")
    return arguments if declared is None else {name: value for name, value in arguments.items() if name in declared}
