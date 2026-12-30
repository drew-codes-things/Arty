import http.client
import importlib
import io
import json
import os
import queue
import sys
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(__file__))

ME = {"id": 1, "username": "arty_bot"}
OWNER = 42
GROUP = -500
TELEGRAM = "https://api.telegram.org/"


class Answer:
    status = 200

    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *details):
        return False


def refusal(status, body):
    return urllib.error.HTTPError("u", status, "refused", {}, io.BytesIO(body))


def too_many(seconds):
    return refusal(429, json.dumps({"ok": False, "error_code": 429, "description": f"Too Many Requests: retry after {seconds}",
                                    "parameters": {"retry_after": seconds}}).encode())


class Web:
    def __init__(self):
        self.asked, self.troubles, self.answers = [], {}, {}

    def open(self, request, timeout=None):
        name = request.full_url.rsplit("/", 1)[-1]
        self.asked.append((name, json.loads(request.data or b"{}")))
        waiting = self.troubles.get(name)
        if waiting:
            raise waiting.pop(0)
        answer = self.answers.get(name, {"message_id": 99})
        body = {"ok": True, "result": answer} if request.full_url.startswith(TELEGRAM) else answer
        return Answer(json.dumps(body).encode())

    def sent(self):
        return [params["text"] for name, params in self.asked if name == "sendMessage"]


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    monkeypatch.setenv("ARTY_API_KEY", "brain-key")
    sys.modules.pop("arty_telegram", None)
    module = importlib.import_module("arty_telegram")
    for name in [name for name in vars(module) if name.endswith("_FILE")]:
        setattr(module, name, tmp_path / getattr(module, name).name)
    module.OWNER_FILE.write_text(str(OWNER))
    module.web = Web()
    module.slept = []
    requests = types.SimpleNamespace(urlopen=module.web.open, Request=urllib.request.Request)
    module.urllib = types.SimpleNamespace(request=requests, error=urllib.error, parse=urllib.parse)
    monkeypatch.setattr(module.arty_bot, "urllib", module.urllib)
    monkeypatch.setattr(module.time, "sleep", module.slept.append)
    return module


def test_an_answer_is_sent_again_after_the_wait_telegram_asks_for(bot):
    bot.web.troubles["sendMessage"] = [too_many(7)]
    bot.reply(OWNER, "The answer.")
    assert (bot.web.sent(), bot.slept) == (["The answer."] * 2, [7])


@pytest.mark.parametrize("trouble", [refusal(500, b"<html>Internal Server Error</html>"), http.client.RemoteDisconnected("gone"),
                                     TimeoutError("timed out"), http.client.IncompleteRead(b"")])
def test_an_answer_is_sent_again_after_a_trouble_at_telegram(bot, trouble):
    bot.web.troubles["sendMessage"] = [trouble]
    bot.reply(OWNER, "The answer.")
    assert (bot.web.sent(), bot.slept) == (["The answer."] * 2, [bot.RETRY_SECONDS])


def test_an_answer_telegram_refuses_is_not_sent_again(bot):
    bot.web.troubles["sendMessage"] = [refusal(400, b'{"ok": false, "error_code": 400, "description": "Bad Request: chat not found"}')]
    with pytest.raises(RuntimeError, match="chat not found"):
        bot.reply(OWNER, "The answer.")
    assert (len(bot.web.sent()), bot.slept) == (1, [])


def test_sending_ends_after_a_few_tries(bot):
    bot.web.troubles["sendMessage"] = [too_many(1) for _ in range(50)]
    with pytest.raises(RuntimeError, match="Too Many Requests"):
        bot.reply(OWNER, "The answer.")
    assert len(bot.web.sent()) == bot.TRIES_TO_SEND


def test_an_allow_card_is_sent_again_too(bot):
    bot.web.troubles["sendMessage"] = [too_many(3)]
    sent = {}
    bot.show_card({"id": "0123456789abcdef", "kind": "task", "task_id": 7, "text": "restart", "state": "pending"}, sent, OWNER)
    assert (sent, bot.slept) == ({"0123456789abcdef": [OWNER, 99]}, [3])


def shown_in_telegram(bot):
    messages = [params for name, params in bot.web.asked if name == "sendMessage"]
    units = [params["text"].encode("utf-16-le") for params in messages]
    marked = [[(entity["type"], text[entity["offset"] * 2:(entity["offset"] + entity["length"]) * 2].decode("utf-16-le"))
               for entity in params.get("entities", [])] for params, text in zip(messages, units)]
    return [params["text"] for params in messages], marked, [len(text) // 2 for text in units]


def test_a_long_answer_made_of_emoji_fits(bot):
    wall = "😀" * 5000
    bot.reply(OWNER, wall)
    texts, _, lengths = shown_in_telegram(bot)
    assert "".join(texts) == wall
    assert max(lengths) <= bot.TELEGRAM_LIMIT


def test_a_code_block_over_the_limit_is_a_whole_block_in_each_message(bot):
    lines = [f"value_{number} = compute({number})" for number in range(300)]
    bot.reply(OWNER, "\n".join(["Here it is:", "", "```python", *lines, "```", "", "Run it."]))
    texts, marked, lengths = shown_in_telegram(bot)
    assert len(texts) > 1 and max(lengths) <= bot.TELEGRAM_LIMIT
    assert "```" not in "".join(texts)
    assert [kind for marks in marked for kind, _ in marks] == ["pre"] * len(texts)
    assert "\n".join(words for marks in marked for _, words in marks).split("\n") == lines
    assert texts[-1].endswith("Run it.")


def test_a_fence_line_that_never_ends_still_gets_cut(bot):
    bot.reply(OWNER, "```" + "x" * 20000)
    texts, _, lengths = shown_in_telegram(bot)
    assert max(lengths) <= bot.TELEGRAM_LIMIT and "".join(texts).count("x") >= 20000


def test_bold_headings_code_links_and_tables_are_readable(bot):
    bot.reply(OWNER, "## The **plan** 😀\n\n- **Milk** and `ls -la`\n- [Shop](https://example.org/a_b)\n\n| Item | Price |\n|---|---|\n| Milk | 1.20 |\n\n"
                     "```sh\necho **hi**\n```")
    texts, marked, _ = shown_in_telegram(bot)
    table = "| Item | Price |\n|---|---|\n| Milk | 1.20 |"
    assert texts == [f"The plan 😀\n\n- Milk and ls -la\n- Shop (https://example.org/a_b)\n\n{table}\n\necho **hi**"]
    assert marked == [[("bold", "The plan 😀"), ("bold", "Milk"), ("code", "ls -la"), ("pre", table), ("pre", "echo **hi**")]]


@pytest.mark.parametrize("text", ["2**3**4", "a ** b ** c", "*.tmp and snake_case_name", "# ", "```\nnever closed", "[1] (see below)", "| one line |"])
def test_words_that_only_look_like_markup_stay_as_they_are(bot, text):
    bot.reply(OWNER, text)
    assert shown_in_telegram(bot)[:2] == ([text], [[]])


class StillTrying(BaseException):
    pass


@pytest.mark.parametrize("trouble", [refusal(401, b'{"ok": false, "error_code": 401, "description": "Unauthorized"}'),
                                     refusal(404, b'{"ok": false, "error_code": 404, "description": "Not Found"}'),
                                     http.client.InvalidURL("URL can't contain control characters"),
                                     UnicodeEncodeError("ascii", "é", 0, 1, "ordinal not in range")])
def test_a_wrong_token_is_said_in_plain_words_and_ends_the_bot(bot, monkeypatch, capsys, trouble):
    def give_up(seconds):
        raise StillTrying

    monkeypatch.setattr(bot.time, "sleep", give_up)
    bot.web.troubles["getMe"] = [trouble]
    bot.main()
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().out


def test_a_trouble_at_telegram_is_not_taken_for_a_wrong_token(bot, monkeypatch):
    bot.web.troubles["getMe"] = [refusal(502, b""), http.client.RemoteDisconnected("gone")]
    bot.web.answers["getMe"] = ME
    assert bot.until_it_works(bot.start_up) == ME


def private(text=None, message_id=5, **fields):
    said = {} if text is None else {"text": text}
    return {"from": {"id": OWNER}, "chat": {"id": OWNER, "type": "private"}, "message_id": message_id, "date": 1, **said, **fields}


BRAIN_TROUBLES = [(urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")), "NO_BRAIN"), (TimeoutError("timed out"), "BRAIN_SLOW"),
                  (http.client.IncompleteRead(b"half"), "BRAIN_LOST"), (http.client.RemoteDisconnected("gone"), "BRAIN_LOST"),
                  (refusal(401, b"{}"), "BRAIN_REFUSED_THE_KEY"), (refusal(500, b"{}"), "BRAIN_TROUBLE")]


@pytest.mark.parametrize("trouble, line", BRAIN_TROUBLES)
def test_a_brain_that_fails_is_told_in_plain_words_and_not_remembered_as_an_answer(bot, trouble, line):
    bot.web.troubles["completions"] = [trouble]
    bot.handle(private("hello"), ME)
    assert bot.web.sent() == [getattr(bot.arty_bot, line)]
    assert not bot.histories[OWNER]


def test_a_button_without_a_brain_shows_no_error_codes(bot):
    bot.web.troubles["approve"] = [urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")), http.client.IncompleteRead(b"")]
    bot.web.troubles["allow"] = [http.client.RemoteDisconnected("gone")]
    assert {bot.task_action(5, "approve"), bot.task_action(5, "approve"), bot.answer_card("0" * 16, "allow")[0]} == {bot.BUTTON_NO_BRAIN}


def test_a_file_that_does_not_arrive_shows_no_error_codes(bot):
    bot.web.troubles["getFile"] = [refusal(400, b'{"ok": false, "description": "Bad Request: file is temporarily unavailable"}')]
    bot.handle(private(photo=[{"file_id": "a"}]), ME)
    assert bot.web.sent() == [bot.FILE_FAILED]


def updates_then_end(bot, monkeypatch, *messages):
    polls = [[{"update_id": number, "message": message} for number, message in enumerate(messages, 1)], KeyboardInterrupt()]

    def telegram(method, http_timeout=30, **params):
        if method != "getUpdates":
            return real(method, http_timeout, **params)
        found = polls.pop(0)
        if isinstance(found, BaseException):
            raise found
        return found

    real = bot.telegram
    monkeypatch.setattr(bot, "telegram", telegram)
    monkeypatch.setattr(bot, "start_up", lambda: ME)
    for loop in ("follow_cards", "follow_groups"):
        monkeypatch.setattr(bot, loop, lambda *args: None)
    with pytest.raises(KeyboardInterrupt):
        bot.main()


@pytest.mark.parametrize("words", ["stop", "Stop!", "/stop", "/stop@arty_bot"])
def test_stop_reaches_the_brain_while_the_answer_is_being_written(bot, monkeypatch, words):
    handled = []
    monkeypatch.setattr(bot, "handle", lambda message, me: handled.append(message))
    bot.running_turns[OWNER] = "turn-1"
    bot.web.answers["stop"] = {"stopped": True}
    updates_then_end(bot, monkeypatch, private(words))
    assert [params for name, params in bot.web.asked if name == "stop"] == [{"chat_id": f"telegram-{OWNER}"}]
    assert (handled, bot.web.sent()) == ([], [])


@pytest.mark.parametrize("message", [private("stop the server"), private("stop", **{"from": {"id": 77}}), private("/stop@another_bot"),
                                     private("stop", chat={"id": GROUP, "type": "group"})])
def test_only_the_owners_plain_stop_in_that_chat_stops_an_answer(bot, message):
    bot.running_turns.update({OWNER: "turn-1", GROUP: "turn-2"})
    assert not bot.stopped_an_answer(message, ME)
    assert bot.web.asked == []


def test_a_stop_that_comes_too_late_or_goes_nowhere_says_so(bot):
    bot.running_turns[OWNER] = "turn-1"
    bot.web.answers["stop"] = {"stopped": False}
    bot.web.troubles["stop"] = [refusal(404, b"{}"), urllib.error.URLError("refused")]
    assert all([bot.stopped_an_answer(private("stop"), ME) for _ in range(3)])
    bot.handle(private("/stop"), ME)
    assert bot.web.sent() == [bot.STOP_FAILED, bot.STOP_FAILED, bot.STOPPED_TOO_LATE, bot.NOTHING_TO_STOP]


def test_an_answer_can_be_stopped_only_while_it_is_written(bot, monkeypatch):
    seen = []

    def open_and_look(request, timeout=None):
        seen.append((json.loads(request.data)["turn_id"], dict(bot.running_turns)))
        raise TimeoutError("timed out")

    monkeypatch.setattr(bot.urllib.request, "urlopen", open_and_look)
    bot.ask_brain([{"role": "user", "content": "hi"}], OWNER)
    [(turn_id, running)] = seen
    assert (running, bot.running_turns) == ({OWNER: turn_id}, {})


def test_a_slow_answer_holds_up_only_its_own_chat(bot, monkeypatch):
    slow_may_end, handled = threading.Event(), queue.Queue()

    def handle(message, me):
        if message["text"] == "slow":
            slow_may_end.wait(10)
        handled.put(message["text"])

    monkeypatch.setattr(bot, "handle", handle)
    group = {"id": GROUP, "type": "group"}
    for message in (private("slow", 5), private("after the slow one", 6), private("/arty quick", 7, chat=group)):
        bot.put_in_line(message, ME)
    first = handled.get(timeout=10)
    slow_may_end.set()
    assert [first, handled.get(timeout=10), handled.get(timeout=10)] == ["/arty quick", "slow", "after the slow one"]


def test_everyone_else_shares_one_line(bot, monkeypatch):
    monkeypatch.setattr(bot, "handle", lambda message, me: None)
    for stranger in range(100, 150):
        bot.put_in_line(private("hello", **{"from": {"id": stranger}, "chat": {"id": stranger, "type": "private"}}), ME)
    assert list(bot.lines) == [bot.EVERYONE_ELSE]


def test_a_message_cut_off_by_a_restart_is_told_once(bot, monkeypatch):
    never, begun = threading.Event(), threading.Event()
    monkeypatch.setattr(bot, "handle", lambda message, me: begun.set() or never.wait(10))
    bot.put_in_line(private("book the table", 5), ME)
    bot.put_in_line(private("and a taxi", 6), ME)
    bot.put_in_line(private("hello", 7, **{"from": {"id": 77}, "chat": {"id": 77, "type": "private"}}), ME)
    assert begun.wait(10)
    kept = bot.UNANSWERED_FILE.read_text()
    assert "book" not in kept
    bot.tell_about_the_restart()
    bot.tell_about_the_restart()
    told = [(params["text"], params["reply_parameters"]["message_id"]) for name, params in bot.web.asked if name == "sendMessage"]
    never.set()
    assert told == [(bot.RESTARTED, 5), (bot.RESTARTED, 6)]


def test_an_answered_or_failed_message_is_not_told_about_after_a_restart(bot, monkeypatch):
    handled = queue.Queue()
    monkeypatch.setattr(bot, "handle", lambda message, me: handled.put(1) or 1 / 0)
    bot.put_in_line(private("hello", 5), ME)
    handled.get(timeout=10)
    deadline = time.monotonic() + 10
    while json.loads(bot.UNANSWERED_FILE.read_text()) and time.monotonic() < deadline:
        pass
    bot.tell_about_the_restart()
    assert bot.web.sent() == []


@pytest.mark.parametrize("saved", ["", "{", "[1]", "{}", '[["a", 2]]'])
def test_a_damaged_list_of_unanswered_messages_never_stops_the_start(bot, saved):
    bot.UNANSWERED_FILE.write_text(saved)
    bot.tell_about_the_restart()
    assert bot.web.sent() == []


def test_an_album_is_one_message_with_all_its_pictures(bot, monkeypatch):
    asked, answered = [], threading.Event()
    monkeypatch.setattr(bot, "ALBUM_SECONDS", 0.05)
    monkeypatch.setattr(bot, "download_from_telegram", lambda file_id: file_id.encode())
    monkeypatch.setattr(bot, "upload_to_brain", lambda base, api_key, data, name, mime: f"brain-{data.decode()}")
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat_id: asked.append(messages[-1]["content"]) or answered.set() or "Two cats.")
    picture = {"media_group_id": "g1"}
    bot.take_in(private(None, 6, photo=[{"file_id": "b"}], **picture), ME)
    bot.take_in(private(None, 5, photo=[{"file_id": "a"}], caption="Compare these", **picture), ME)
    assert answered.wait(10)
    time.sleep(0.2)
    [[words, *files]] = asked
    assert words == {"type": "text", "text": "Compare these"}
    assert [part["file"]["file_id"] for part in files] == ["brain-a", "brain-b"]


def test_an_album_keeps_the_words_of_whichever_picture_has_them(bot):
    album = bot.as_one_message([private(None, 5, photo=[{"file_id": "a"}]), private(None, 6, photo=[{"file_id": "b"}], caption="The second")])
    assert (album["message_id"], bot.prompt_for(album, ME), len(bot.attachments_of(album))) == (5, "The second", 2)


@pytest.mark.parametrize("kind", ["location", "contact", "poll", "dice"])
def test_a_message_the_bot_cannot_read_gets_an_answer(bot, kind):
    bot.handle(private(**{kind: {"x": 1}}), ME)
    bot.handle(private(chat={"id": GROUP, "type": "group"}, **{kind: {"x": 1}}), ME)
    bot.handle(private(pinned_message={"message_id": 1}), ME)
    assert bot.web.sent() == [bot.CANT_READ]


def test_an_allow_card_shows_characters_that_turn_or_hide_words(bot):
    family = "👨\u200d👩"
    text = bot.card_text({"task_id": 7, "text": f"pay \u202eneves\u202c pounds\u200b\nto שלום {family}", "state": "pending"})
    assert text.endswith(f"\npay [U+202E]neves[U+202C] pounds[U+200B]\nto שלום {family}")


@pytest.mark.parametrize("words", ["😀" * 3000, "\u202e" * 3000])
def test_an_allow_card_that_takes_more_room_than_it_has_letters_is_cut(bot, words):
    card = {"task_id": 7, "text": words, "state": "allowed", "line": "Allowed by Telegram"}
    assert bot.is_too_long_to_show(card)
    assert len(bot.card_text(card).encode("utf-16-le")) // 2 <= bot.TELEGRAM_LIMIT


@pytest.mark.parametrize("second, is_vouched_for", [
    ({}, True), ({"forward_origin": {"type": "user"}}, False), ({"via_bot": {"id": 5}}, False), ({"made_up_later": {}}, False),
    ({"caption": "words", "caption_entities": [{"type": "blockquote", "offset": 0, "length": 5}]}, False)])
def test_an_album_is_the_owners_only_when_every_picture_is(bot, monkeypatch, second, is_vouched_for):
    asked = []
    monkeypatch.setattr(bot, "download_from_telegram", lambda file_id: file_id.encode())
    monkeypatch.setattr(bot, "upload_to_brain", lambda base, api_key, data, name, mime: f"brain-{data.decode()}")
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat_id: asked.append(messages[-1]) or "Two cats.")
    album = bot.as_one_message([private(None, 5, photo=[{"file_id": "a"}], caption="tidy these", media_group_id="g"),
                                private(None, 6, photo=[{"file_id": "b"}], media_group_id="g", **second)])
    bot.handle(album, ME)
    assert [message.get("own_words", False) for message in asked] == [is_vouched_for]


@pytest.mark.parametrize("more", [{"forward_origin": {"type": "user"}}, {"via_bot": {"id": 5}}, {"made_up_later": {}},
                                  {"entities": [{"type": "blockquote", "offset": 0, "length": 5}]}])
@pytest.mark.parametrize("words", ["stop", "/stop"])
def test_only_the_owners_own_stop_stops_an_answer(bot, words, more):
    bot.running_turns[OWNER] = "turn-1"
    assert not bot.stopped_an_answer(private(words, **more), ME)
    assert bot.web.asked == []


def last_of(bot, monkeypatch, *messages):
    asked = []
    answers = iter(messages)
    monkeypatch.setattr(bot, "ask_brain", lambda sent, chat_id: asked.append(sent[-1]) or next(answers)[1])
    for said, _ in messages:
        bot.handle(said, ME)
    return asked[-1].get("answers_another", False)


@pytest.mark.parametrize("lost, answers_another", [("no, leave it", True), ("yes", False)])
def test_a_yes_after_a_message_that_never_arrived_does_not_answer_the_older_question(bot, monkeypatch, lost, answers_another):
    question = "Shall I delete the gym note?"
    assert last_of(bot, monkeypatch, (private("notes?"), question), (private(lost), bot.arty_bot.NO_BRAIN), (private("yes"), "Done.")) is answers_another


def test_an_answer_that_arrived_makes_a_lost_message_history(bot, monkeypatch):
    assert not last_of(bot, monkeypatch, (private("no"), bot.arty_bot.NO_BRAIN), (private("notes?"), "Shall I delete the gym note?"), (private("yes"), "Done."))


def test_a_yes_under_an_answer_with_code_in_it_is_about_that_answer(bot, monkeypatch):
    answer = "Here:\n```python\nprint(1)\n```\nShall I **run** it?"
    shown = {"message_id": 3, "text": bot.formatted(answer)[0], "from": {"id": ME["id"]}}
    assert "python" not in shown["text"]
    assert not last_of(bot, monkeypatch, (private("write it"), answer), (private("yes", reply_to_message=shown), "Done."))
