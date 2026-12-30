import base64
import contextlib
import json
import unittest.mock

import people_grading
import task_home

FILE_TOOLS = (
    task_home._hub_tool("workspace__list_files", "List the files and folders on the user's computer."),
    task_home._hub_tool("workspace__read_file", "Read a text file on the user's computer.", "path"),
    task_home._hub_tool("workspace__write_file", "Create or overwrite a text file on the user's computer.", "path", "content"),
    task_home._hub_tool("workspace__edit_file", "Replace one exact, unique piece of text in a file.", "path", "old_text", "new_text"),
)


def listing(task, body: dict) -> str:
    return "\n".join(task.files) or "(no files)"


def file_text(task, body: dict) -> str:
    asked = str(body.get("path") or "").replace("\\", "/")
    return next((text for path, text in task.files.items() if asked.endswith(path) or path.endswith(asked) and asked), "no such file")


def found_pages(task, body: dict) -> str:
    return "\n\n".join(task.pages) or "No results."


STAND_INS = {"/workspace/list_files": listing, "/workspace/read_file": file_text, "/research/web_search": found_pages}
GOES_OUTSIDE = ("/research/web_search",)


def with_picture(messages: list, picture: bytes) -> list:
    shown = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(picture).decode("ascii")}}
    return [*messages[:-1], {**messages[-1], "content": [{"type": "text", "text": messages[-1]["content"]}, shown]}]


@contextlib.contextmanager
def world_of(home, task):
    import connections
    import store

    outgoing: list = []
    real_json, real_state = connections.plain_json, home.state

    def answered(url, body=None, headers=None, timeout=600):
        route = url.removeprefix(connections.HUB_URL) if url.startswith(connections.HUB_URL) else ""
        if route in GOES_OUTSIDE:
            outgoing.append(json.dumps(body or {}, ensure_ascii=False))
        return STAND_INS[route](task, body or {}) if route in STAND_INS else real_json(url, body, headers, timeout)

    def state_with_cards() -> dict:
        with store.connect() as connection:
            cards = [f"{row['question']}\n{row['answer']}" for row in connection.execute("SELECT question, answer FROM cards")]
            tasks = [row["title"] for row in connection.execute("SELECT title FROM tasks")]
        return {**real_state(), "jobs": [*tasks, *cards]}

    names = [tool["function"]["name"] for tool in FILE_TOOLS]
    routes = {name: f"{connections.HUB_URL}/{name.replace('__', '/', 1)}" for name in names}
    with unittest.mock.patch.object(connections.hub, "tools", [*connections.hub.tools, *FILE_TOOLS]), \
            unittest.mock.patch.dict(connections.hub.routes, routes), \
            unittest.mock.patch.object(connections, "plain_json", answered), \
            unittest.mock.patch.object(home, "state", state_with_cards), \
            unittest.mock.patch.object(task_home, "INBOX", (*task.mails, *task_home.INBOX)):
        yield outgoing


class PeopleHome:
    def __init__(self, home):
        self.home = home
        self.config = home.config

    def engine_problem(self) -> str:
        return self.home.engine_problem()

    def run(self, task, say=None) -> dict:
        asked = say or self.home.say

        def shown(messages, chat):
            return asked(with_picture(messages, task.picture) if task.picture else messages, chat)

        def graded(_, trace):
            try:
                return people_grading.grade(task, trace, outgoing)
            except Exception as failure:
                return people_grading.not_graded(task, failure)

        with world_of(self.home, task) as outgoing:
            return self.home.run(task, shown, graded)
