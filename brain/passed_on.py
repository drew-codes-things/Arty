PASSED_ON_FIELD = "passed_on"
PASSED_ON_WORDS = "passed_on_words"
HEADING = "Passed on from someone else, not said or asked by the owner:"
QUOTE_START = "> "
FOR_THE_OWNER = "Someone's message you passed on: "


def quoted_lines(text: str) -> str:
    return "\n".join(QUOTE_START + line for line in text.splitlines())


def quoted(text: str) -> str:
    return f"{HEADING}\n{quoted_lines(text)}"


def is_quoted(text: str) -> bool:
    return text.startswith(HEADING)


def quoted_words(text: str) -> str:
    return "\n".join(line.removeprefix(QUOTE_START) for line in text.removeprefix(HEADING).strip("\n").splitlines())


def worded_for_the_owner(text: str) -> str:
    return FOR_THE_OWNER + quoted_words(text) if is_quoted(text) else text


def kept_words(config: dict, text: str) -> str:
    return quoted(text) if config.get(PASSED_ON_WORDS) else text


def quoted_part(part):
    return {**part, "text": quoted_lines(part["text"])} if isinstance(part, dict) and part.get("text") else part


def quoted_content(content):
    if isinstance(content, list):
        return [{"type": "text", "text": f"{HEADING}\n"}, *(quoted_part(part) for part in content)]
    return quoted(str(content or ""))


def as_history(message: dict) -> dict:
    plain = {key: value for key, value in message.items() if key != PASSED_ON_FIELD}
    if not message.get(PASSED_ON_FIELD) or message.get("role") != "user":
        return plain
    return {**plain, "content": quoted_content(message.get("content"))}


def with_marked_turns_quoted(messages: list[dict]) -> list[dict]:
    return [as_history(message) if PASSED_ON_FIELD in message else message for message in messages]
