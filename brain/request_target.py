import urllib.parse

DOT_SEGMENTS = {".", ".."}
AMBIGUOUS_CHARACTERS = ("#", "\\")


def is_plain(target: str) -> bool:
    if not target.startswith("/") or any(character in target for character in AMBIGUOUS_CHARACTERS):
        return False
    segments = target.split("?", 1)[0].split("/")[1:]
    if "" in segments[:-1]:
        return False
    return not any(urllib.parse.unquote(segment) in DOT_SEGMENTS for segment in segments)
