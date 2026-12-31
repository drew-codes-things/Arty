import file_reading
import media

from archive import message_text
from reply_rules import BESIDE_FILES, without_app_notes

HINTS = (media.IMAGE_HINT, media.VIDEO_HINT, media.SONG_HINT)
ARTYS_REMARKS = (media.NO_FRAMES, media.NOT_READABLE_INSIDE, file_reading.UNTRUSTED_START, file_reading.UNTRUSTED_END, file_reading.NO_VISION)


def contents_alone(analysis: str, file_id: str) -> str:
    for remark in (*(hint.format(file_id=file_id) for hint in HINTS), *ARTYS_REMARKS):
        analysis = analysis.replace(remark, "")
    return analysis.strip()


def marked(message: dict, text: str, own: str, shown: list[str], kept: list[str]) -> dict:
    return {**message, "content": text, BESIDE_FILES: {"own": own, "shown": "\n\n".join(filter(None, [own, *shown])),
                                                       "kept": "\n\n".join(filter(None, [*kept, own]))}}


def part_of(message: dict, name: str) -> str:
    beside = message.get(BESIDE_FILES)
    return message_text(message) if beside is None else beside[name]


def own_words(message: dict) -> str:
    return part_of(message, "own")


def said_or_shown(message: dict) -> str:
    return part_of(message, "shown")


def to_keep(message: dict) -> str:
    return part_of(message, "kept")


def request_in(message: dict) -> str:
    return without_app_notes(own_words(message))
