import re
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import NamedTuple

import step_words

PART_CHARS = 60
PROGRAM = re.compile(r"\s*(?:[\w./~-]*/)?([A-Za-z][\w.+-]{0,30})(?=\s|$)")
RUNS_A_COMMAND = "workspace__run_command"


class Sentence(NamedTuple):
    template: str
    argument: str
    read: Callable[[object], str]


def words_in(value) -> str:
    return step_words.plain(value, PART_CHARS)


def last_name_in(value) -> str:
    if not isinstance(value, str):
        return ""
    if step_words.web_address(value):
        return step_words.site_of(value)
    return step_words.plain(PurePosixPath(value.replace("\\", "/")).name, PART_CHARS)


def program_in(value) -> str:
    found = PROGRAM.match(value) if isinstance(value, str) else None
    return words_in(found[1]) if found else ""


SENTENCES = {
    RUNS_A_COMMAND: Sentence("Ran a command with {}", "command", program_in),
    "workspace__list_files": Sentence("Looked at the files in {}", "path", last_name_in),
    "workspace__read_file": Sentence("Read the file {}", "path", last_name_in),
    "workspace__write_file": Sentence("Wrote the file {}", "path", last_name_in),
    "workspace__edit_file": Sentence("Changed the file {}", "path", last_name_in),
    "research__read_document": Sentence("Read {}", "path_or_url", last_name_in),
    "research__search_library": Sentence("Looked in your library for {}", "query", words_in),
    "research__git": Sentence("Looked at the history of {}", "repo", last_name_in),
    "research__web_search": Sentence("Searched the web for {}", "query", words_in),
    "homelab__nextcloud_list": Sentence("Looked at the files in {}", "folder", last_name_in),
    "homelab__nextcloud_search": Sentence("Looked in your cloud files for {}", "name", words_in),
    "homelab__nextcloud_get": Sentence("Fetched the file {}", "path", last_name_in),
    "homelab__media_search": Sentence("Looked in your media for {}", "query", words_in),
    "fetch__fetch": Sentence("Read a page on {}", "url", step_words.site_of),
    "read_web_page": Sentence("Read a page on {}", "url", step_words.site_of),
    "workspace__browser_open": Sentence("Opened a page on {}", "url", step_words.site_of),
    "workspace__browser_grade": Sentence("Checked the website {}", "url", step_words.site_of),
    "check_price": Sentence("Checked the price of {}", "product", words_in),
    "send_file": Sentence("Worked on sending the file {}", "path", last_name_in),
    "make_document": Sentence("Made the document {}", "title", words_in),
    "weather": Sentence("Read the weather for {}", "place", words_in),
    "memory__search_nodes": Sentence("Looked in my memory for {}", "query", words_in),
    "recall_conversations": Sentence("Looked through earlier chats for {}", "query", words_in),
    "note_search": Sentence("Looked in your notes for {}", "query", words_in),
    "list_show": Sentence("Looked at your list {}", "list", words_in),
    "list_add": Sentence("Added to your list {}", "list", words_in),
    "calendar_add": Sentence("Added {} to your calendar", "title", words_in),
    "calendar_app_add": Sentence("Added {} to your calendar", "title", words_in),
    "workspace__gmail_search": Sentence("Looked through your mail for {}", "query", words_in),
    "workspace__open_app": Sentence("Asked the computer to open {}", "command", program_in),
    "workspace__youtube_play": Sentence("Asked the computer to play {}", "query", words_in),
    "home_devices": Sentence("Checked {} at home", "device", words_in),
    "home_control": Sentence("Worked on {} at home", "device", words_in),
}


def sentence_for(name: str, arguments: dict) -> str:
    plain_words = step_words.words_for(name).done
    sentence = SENTENCES.get(name)
    if sentence is None:
        return plain_words
    part = sentence.read(arguments.get(sentence.argument))
    return sentence.template.format(part) if part else plain_words
