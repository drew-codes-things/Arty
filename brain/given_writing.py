import logging

import app_actions
import attachments
import mail_box
import own_writing
import pdf_reader
import voice_check
import word_files
import writing_habits
import writing_voice
import written_here
from api_support import ApiError
from file_reading import kind_of_file
from xml_stream import FileReadError

log = logging.getLogger("brain.writing_voice")

MOST_PDF_PAGES = 40
UNNAMED = "an attachment"
SAME_SENDING_SECONDS = 15 * 60
RECORD_UNREADABLE = "my own record of the emails I wrote for you can't be read, so I can't tell them from yours"


def text_of_a_file(meta: dict) -> str | None:
    kind = kind_of_file(meta["name"])
    if kind == "word":
        return word_files.read_word_file(meta["path"], meta["name"]).text
    if kind == "pdf":
        return "\n".join(pdf_reader.page_texts(meta["path"], 1, min(MOST_PDF_PAGES, pdf_reader.page_count(meta["path"]))))
    if kind or not meta["mime"].startswith("text/"):
        return None
    with open(meta["path"], encoding="utf-8", errors="replace") as handle:
        return handle.read(writing_habits.MOST_CHARS_READ)


def in_files(message: dict | None) -> tuple[list[str], list[str]]:
    content = (message or {}).get("content")
    texts, unreadable = [], []
    for part in content if isinstance(content, list) else []:
        if not isinstance(part, dict) or part.get("type") == "text":
            continue
        name = UNNAMED
        try:
            meta = attachments.stored_attachment(part)
            name = meta["name"] if meta else UNNAMED
            text = text_of_a_file(meta) if meta else None
        except (ApiError, FileReadError, OSError, ValueError) as error:
            log.warning("a file given for the writing voice couldn't be read: %s", type(error).__name__)
            text = None
        if text is None:
            unreadable.append(name)
        else:
            texts.append(text)
    return texts, unreadable


def drafts_in(records) -> list[list[str]]:
    drafts = []
    for record in records:
        said, reply, tools = str(record.get("user") or ""), str(record.get("assistant") or ""), record.get("tools") or []
        if voice_check.has_written_with_a_tool(tools) or voice_check.CARD_TEXT.search(reply) or voice_check.is_for_someone(said):
            drafts += map(written_here.fingerprint, voice_check.texts_in(reply))
    return drafts


def was_sent_for_them(sent, actions: list[dict]) -> bool:
    labels, sent_at = mail_box.labels_of(sent), mail_box.sent_at(sent)
    return any(str(action.get("label")).casefold() in labels
               and (sent_at is None or abs(sent_at - float(action.get("at") or 0)) <= SAME_SENDING_SECONDS) for action in actions)


def written_for_them(records):
    actions, noted = app_actions.sent_and_written()
    written = [*noted, *drafts_in(records)]

    def is_written_for_them(sent, text: str) -> bool:
        own_part = "\n".join(own_writing.without_other_people(text.splitlines(), ""))
        marks = written_here.marks_in(own_part)
        return was_sent_for_them(sent, actions) or any(written_here.is_in(kept, marks) for kept in written)
    return is_written_for_them


def in_sent_mail(records=()) -> list[str]:
    try:
        settings = mail_box.load_settings()
        if settings is None:
            raise writing_voice.CantReadMail(writing_voice.MAIL_NOT_SET_UP)
        return mail_box.sent_texts(settings, writing_voice.SENT_MAILS_READ, written_for_them(records))
    except mail_box.MailError as error:
        raise writing_voice.CantReadMail(writing_voice.MAIL_FAILED.format(reason=error)) from None
    except app_actions.UnreadableRecord:
        raise writing_voice.CantReadMail(writing_voice.MAIL_FAILED.format(reason=RECORD_UNREADABLE)) from None
