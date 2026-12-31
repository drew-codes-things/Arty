FIELDS_FOR_TEXT = ("reply", "answer", "message", "text", "response", "content", "output", "summary")
ANY_OBJECT = ("json", "json_object")
MOST_CHOICES_DEEP = 20
SCHEMA_KIND = "json_schema"
TEXT_KINDS = ("string", ["string", "null"], ["null", "string"])
SAYS_NOTHING_ABOUT_THE_WORDS = frozenset({"type", "title", "description", "default", "examples"})
SAYS_NOTHING_ABOUT_OTHER_FIELDS = frozenset({"$schema", "$id", "$defs", "definitions", "type", "title", "description", "properties", "required",
                                             "additionalProperties"})


def takes_any_text(field, deepest: int = MOST_CHOICES_DEEP) -> bool:
    if field is True:
        return True
    if not isinstance(field, dict):
        return False
    choices = field.get("anyOf")
    if isinstance(choices, list) and set(field) - {"anyOf"} <= SAYS_NOTHING_ABOUT_THE_WORDS:
        return deepest > 0 and any(takes_any_text(choice, deepest - 1) for choice in choices)
    return field.get("type") in TEXT_KINDS and set(field) <= SAYS_NOTHING_ABOUT_THE_WORDS


def fields_a_schema_allows(schema) -> tuple[str, ...]:
    if not isinstance(schema, dict) or schema.get("type") != "object" or not set(schema) <= SAYS_NOTHING_ABOUT_OTHER_FIELDS:
        return ()
    named = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    others = FIELDS_FOR_TEXT if takes_any_text(schema.get("additionalProperties", True)) else ()
    return (*(name for name in FIELDS_FOR_TEXT if name in named and takes_any_text(named[name])), *(name for name in others if name not in named))


def fields_for_words(request: dict) -> tuple[str, ...]:
    asked = request.get("response_format") or request.get("format")
    kind = asked.get("type") if isinstance(asked, dict) else asked
    if kind in ANY_OBJECT:
        return FIELDS_FOR_TEXT
    if kind != SCHEMA_KIND:
        return fields_a_schema_allows(asked)
    described = asked.get("json_schema") if isinstance(asked, dict) else None
    return fields_a_schema_allows(described.get("schema")) if isinstance(described, dict) else ()
