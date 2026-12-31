import errno
import http.client
import importlib
import io
import json
import logging
import os
import queue
import random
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


def failing(trouble):
    raise trouble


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


def events_without_waiting(bot):
    class Event(threading.Event):
        def wait(self, seconds=None):
            if seconds == bot.TYPING_EVERY_SECONDS:
                return super().wait(seconds)
            bot.while_waiting(seconds)
            return self.is_set()

    return types.SimpleNamespace(**{**vars(threading), "Event": Event})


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
    module.waited = []
    module.while_waiting = module.waited.append
    module.threading = events_without_waiting(module)
    return module


def until_sent(bot):
    deadline = time.monotonic() + 10
    while bot.replies_aside:
        assert time.monotonic() < deadline
    return bot.web.sent()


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


def updates_then_end(bot, monkeypatch, *messages, polls=None):
    polls = [*(polls or [[{"update_id": number, "message": message} for number, message in enumerate(messages, 1)]]), KeyboardInterrupt()]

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
    until_sent(bot)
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
    until_sent(bot)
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
    assert until_sent(bot) == []


@pytest.mark.parametrize("saved", ["", "{", "[1]", "{}", '[["a", 2]]'])
def test_a_damaged_list_of_unanswered_messages_never_stops_the_start(bot, saved):
    bot.UNANSWERED_FILE.write_text(saved)
    bot.tell_about_the_restart()
    assert until_sent(bot) == []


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


PIECES = ["```", "```", "```py\n", "\n```\n", "`", " ", "\t", " " * 1100, " " * 2100, "\n", "\n\n\n", "x", "word ", "x" * 3000, "😀", "漢字" * 40, "e\u0301",
          "\u0301" * 30, "**", "# ", "| a |\n", "[x](https://example.org)", "\u3000"]


def without_spaces_and_fences(text):
    return "".join(text.split()).replace("`", "")


def appears_in_order(wanted, found):
    left = iter(found)
    return all(letter in left for letter in wanted)


@pytest.mark.parametrize("spaces, letters", [(1100, 3000), (2100, 5000)])
def test_a_fence_behind_many_spaces_is_cut_to_an_end(bot, spaces, letters):
    parts = bot.chunks("Hi\n" + " " * spaces + "```\n" + "x" * letters)
    assert len(parts) <= 6 and "".join(parts).count("x") == letters


def test_any_text_is_cut_to_an_end_within_the_limit_and_without_losing_a_letter(bot):
    dice = random.Random(14)
    for _ in range(3000):
        text = "".join(dice.choices(PIECES, k=dice.choice((3, 12, 40))))
        parts = bot.chunks(text)
        assert all(part.strip() and bot.length(part) <= bot.TELEGRAM_LIMIT for part in parts)
        assert len(parts) <= 2 + bot.length(text) // (bot.TELEGRAM_LIMIT // 2 - 100)
        assert appears_in_order(without_spaces_and_fences(text), "".join(parts))


def test_a_very_long_text_is_cut_in_as_many_rounds_as_it_has_parts(bot):
    line = "word " * 30 + "\n"
    for count in (1000, 8000):
        assert len(bot.chunks(line * count)) <= 1 + 1.1 * len(line) * count / bot.TELEGRAM_LIMIT


ANOTHER_CHAT = 43


@pytest.fixture
def slow_chat(bot, monkeypatch):
    never, bot.waited, reading_thread = threading.Event(), queue.Queue(), threading.current_thread()

    def sleep(seconds):
        if threading.current_thread() is reading_thread:
            pytest.fail("the reading thread waits")
        bot.waited.put(seconds)
        never.wait(10)

    def telegram(method, http_timeout=30, **params):
        if method == "sendMessage" and params["chat_id"] == OWNER:
            raise bot.TelegramError(method, 429, {"parameters": {"retry_after": 20}})
        return real(method, http_timeout, **params)

    real = bot.telegram
    monkeypatch.setattr(bot, "telegram", telegram)
    monkeypatch.setattr(bot.time, "sleep", sleep)
    yield bot
    never.set()


@pytest.mark.parametrize("seconds", [61, 3600, 1e999])
def test_a_wait_of_more_than_a_minute_is_given_up_with_a_line_in_the_log(bot, caplog, seconds):
    bot.web.troubles["sendMessage"] = [too_many(seconds)]
    with pytest.raises(RuntimeError, match="Too Many Requests"):
        bot.reply(OWNER, "The answer.")
    assert (len(bot.web.sent()), bot.slept) == (1, [])
    assert [record.getMessage().partition(":")[0] for record in caplog.records] == ["gave up on sending a message"]


def test_a_message_waits_a_minute_at_most_in_all(bot, monkeypatch):
    clock = [1000.0]

    def slow_line(request, timeout=None):
        clock[0] += timeout
        raise TimeoutError("timed out")

    monkeypatch.setattr(bot.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(bot.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    for trouble in (None, too_many(25)):
        began = clock[0]
        if trouble is None:
            monkeypatch.setattr(bot.urllib.request, "urlopen", slow_line)
        else:
            monkeypatch.setattr(bot.urllib.request, "urlopen", bot.web.open)
            bot.web.troubles["sendMessage"] = [too_many(25) for _ in range(9)]
        with pytest.raises((OSError, RuntimeError)):
            bot.reply(OWNER, "The answer.")
        assert 25 <= clock[0] - began <= 60


@pytest.mark.parametrize("parameters", [{"retry_after": "soon"}, {"retry_after": -5}, {"retry_after": None}, [3], None])
def test_a_wait_that_is_no_number_of_seconds_is_the_usual_one(bot, parameters):
    bot.web.troubles["sendMessage"] = [refusal(429, json.dumps({"parameters": parameters}).encode())]
    bot.reply(OWNER, "The answer.")
    assert bot.slept == [bot.RETRY_SECONDS]


def pressed(data, chat=OWNER):
    return {"callback_query": {"id": "q", "from": {"id": OWNER}, "data": data, "message": {"chat": {"id": chat, "type": "private"}, "message_id": 4}}}


@pytest.mark.parametrize("update", [{"message": private("stop")}, pressed("t:5:approve")])
def test_a_late_stop_or_a_button_never_makes_the_reading_thread_wait(slow_chat, monkeypatch, update):
    slow_chat.running_turns[OWNER] = "turn-1"
    slow_chat.web.answers.update(stop={"stopped": False}, approve={"message": "Approved."})
    read = [[{"update_id": 1, **update}], [{"update_id": 2, "message": private("hello", 6)}]]
    handled = queue.Queue()
    monkeypatch.setattr(slow_chat, "handle", lambda message, me: handled.put(message["text"]))
    updates_then_end(slow_chat, monkeypatch, polls=read)
    assert handled.get(timeout=10) == "hello"
    assert (slow_chat.waited.get(timeout=10), slow_chat.waited.empty()) == (20, True)


def test_the_start_does_not_wait_until_the_restart_is_told_and_no_chat_waits_for_another(slow_chat):
    slow_chat.UNANSWERED_FILE.write_text(json.dumps([[OWNER, 5, "", False], [ANOTHER_CHAT, 6, "", False]]))
    slow_chat.tell_about_the_restart()
    assert slow_chat.waited.get(timeout=10) == 20
    deadline = time.monotonic() + 10
    while slow_chat.web.sent() != [slow_chat.RESTARTED] and time.monotonic() < deadline:
        pass
    assert slow_chat.web.sent() == [slow_chat.RESTARTED]


def test_strangers_share_a_line_but_not_each_others_waits(slow_chat, monkeypatch):
    slow_chat.OWNER_FILE.write_text("41")
    monkeypatch.setattr(slow_chat, "may_switch", lambda *who: True)
    monkeypatch.setattr(slow_chat, "set_group", lambda chat_id, on: True)
    for chat in (OWNER, ANOTHER_CHAT):
        slow_chat.handle(private("/groupmemory on", chat={"id": chat, "type": "group"}, **{"from": {"id": 77}}), ME)
    deadline = time.monotonic() + 10
    while not slow_chat.web.sent() and time.monotonic() < deadline:
        pass
    assert slow_chat.web.sent() == [slow_chat.GROUP_MEMORY_ON]
    assert slow_chat.waited.get(timeout=10) == 20


def test_an_allow_card_that_was_given_up_is_tried_again_later(bot, monkeypatch):
    card = {"id": "0123456789abcdef", "kind": "task", "task_id": 7, "text": "restart", "state": "pending"}
    monkeypatch.setattr(bot, "brain_call", lambda *asked, **more: (200, {"cards": [card], "last": 3}))
    bot.web.troubles["sendMessage"] = [too_many(3600)]
    state = bot.load_sent_cards()
    with pytest.raises(bot.TelegramError):
        bot.follow_cards_once(state)
    assert state["last"] == 0
    bot.follow_cards_once(state)
    assert state == {"last": 3, "sent": {card["id"]: [OWNER, 99]}}


NOBODY_SEES = [0x00, 0x07, 0x0B, 0x0C, 0x0D, 0x1B, 0x7F, 0x85, 0xA0, 0xAD, 0x034F, 0x061C, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180B, 0x180E, 0x2003, 0x200B, 0x200C,
               0x200D, 0x200E, 0x2028, 0x2029, 0x202E, 0x202F, 0x2060, 0x2065, 0x2066, 0x2800, 0x3000, 0x3164, 0xD800, 0xE000, 0xFE00, 0xFE0E, 0xFE0F, 0xFEFF,
               0xFFA0, 0xFFF0, 0xFFF9, 0xFFFC, 0xFFFF, 0x13441, 0x16FE4, 0x1D159, 0x1D173, 0xE0001, 0xE0041, 0xE0100, 0xE01EF, 0xF0000, 0x10FFFF]


@pytest.mark.parametrize("before, after", [("pay", "Pat"), ("", ""), (" ", " "), ("漢", "字")])
def test_an_allow_card_writes_out_every_character_nobody_sees(bot, before, after):
    shown = [bot.with_unseen_shown(f"{before}{chr(number)}{after}") for number in NOBODY_SEES]
    assert shown == [f"{before}[U+{number:04X}]{after}" for number in NOBODY_SEES]


@pytest.mark.parametrize("words, shown", [
    ("\u0301pay", "[U+0301]pay"), ("pay \u0301Pat", "pay [U+0301]Pat"), ("a\n\u20dd", "a\n[U+20DD]"), ("a\u200b\u0301", "a[U+200B][U+0301]"),
    ("❤\ufe0f\ufe0f", "❤\ufe0f[U+FE0F]"), ("1\ufe0f2", "1[U+FE0F]2"), ("😀\u200dx", "😀[U+200D]x"), ("a\ufe0f\u200d🔥", "a[U+FE0F][U+200D]🔥"),
    ("می\u200c\u200cخواهم", "می[U+200C][U+200C]خواهم")])
def test_a_mark_without_a_letter_and_a_joiner_with_nothing_to_join_are_written_out(bot, words, shown):
    assert bot.with_unseen_shown(words) == shown


@pytest.mark.parametrize("words", ["cafe\u0301 Việt", "❤\ufe0f ©\ufe0f 1\ufe0f\u20e3 ☎\ufe0e", "👩🏽\u200d💻 ❤\ufe0f\u200d🔥 👨\u200d👩\u200d👧", "می\u200cخواهم مُحَمَّد",
                                   "क्\u200dष नमस्ते", "สวัสดี ที่นี่", "한국어 漢字、かな\u3099", "שָׁלוֹם", "a\tb\n\nc", "⠓⠊ → ≠ €5"])
def test_an_allow_card_leaves_ordinary_words_of_any_language_alone(bot, words):
    assert bot.with_unseen_shown(words) == words


def card_as_sent(bot, words):
    card = {"id": "0123456789abcdef", "kind": "task", "task_id": 7, "text": words, "state": "pending"}
    bot.show_card(card, {}, OWNER)
    [(_, params)] = bot.web.asked
    text, answers = params["text"], [button["callback_data"].rpartition(":")[2] for button in params["reply_markup"]["inline_keyboard"][0]]
    return text, answers


@pytest.mark.parametrize("words", ["\n".join(f"step {number}" for number in range(21)), "restart" + "\n" * 5 + "and pay Pat", "restart" + "\n \t" * 9 + "and pay Pat",
                                   "restart" + " " * 400 + "and pay Pat", "\n" * 1000 + "pay Pat", "restart" + "\t" * 30 + "and pay Pat"],
                         ids=["many lines", "empty lines", "lines of blanks", "wide gap", "empty start", "tabs"])
def test_a_card_of_many_or_empty_lines_is_shortened_with_a_note_and_offers_no_allow(bot, words):
    text, answers = card_as_sent(bot, words)
    assert bot.CARD_CUT_MARK in text and text.endswith(bot.CARD_OPEN_THE_APP)
    assert text.count("\n") <= bot.CARD_LINES + 5 and "\n\n\n" not in text and " " * 40 not in text
    assert answers == ["deny"]


@pytest.mark.parametrize("words", ["\n".join(f"step {number}" for number in range(20)), "restart\n\n\nthe web server", "    indented"])
def test_a_card_of_twenty_lines_with_small_gaps_is_whole_and_can_be_allowed(bot, words):
    text, answers = card_as_sent(bot, words)
    assert text.endswith(words) and answers == ["allow", "deny"]


DAMAGED_LISTS = {"endless number": "[[1e999, 1]]", "deep nesting": "[" * 200000, "no number": "[[NaN, 1]]", "half a number": "[[1.5, 2]]", "a yes": "[[true, 1]]",
                 "words": '[["5", 6]]', "not a list": '{"5": 6}', "one good place": '[[5, 6, "", false], [7]]', "no group": "[[5, 6]]",
                 "the group of another chat": '[[-5, 6, "telegram:-6", false]]', "a group taken for a private chat": '[[-5, 6, "", false]]',
                 "no word on group memory": '[[5, 6, "", 1]]', "cut off": "[[5, 6]", "no text": b"\xff\xfe\x00"}


@pytest.mark.parametrize("saved", DAMAGED_LISTS.values(), ids=DAMAGED_LISTS)
def test_a_damaged_list_is_dropped_whole_with_one_line_in_the_log(bot, caplog, saved):
    bot.UNANSWERED_FILE.write_bytes(saved if isinstance(saved, bytes) else saved.encode())
    bot.tell_about_the_restart()
    assert until_sent(bot) == []
    assert len(caplog.records) == 1 and bot.UNANSWERED_FILE.name in caplog.text
    assert not bot.UNANSWERED_FILE.exists()


def test_other_damaged_files_never_stop_the_bot(bot):
    for damaged in ("[" * 200000, "[[1e999, 1]]"):
        bot.CARDS_FILE.write_text(damaged)
        bot.GROUP_CHECKS_FILE.write_text(damaged)
        assert (bot.load_sent_cards(), bot.groups_without_an_answer()) == ({"last": 0, "sent": {}}, {})


@pytest.mark.parametrize("trouble, is_kept", [([urllib.error.URLError("refused")], True), ([], False)])
def test_a_button_to_press_again_stays_until_the_brain_heard_it(bot, trouble, is_kept):
    bot.web.troubles["approve"], bot.web.answers["approve"] = trouble, {"message": "Approved."}
    bot.handle_callback(pressed("t:5:approve")["callback_query"])
    assert until_sent(bot) == [bot.BUTTON_NO_BRAIN if is_kept else "Approved."]
    assert ("editMessageReplyMarkup" not in [name for name, _ in bot.web.asked]) == is_kept


@pytest.mark.parametrize("text", ["# **", "## ****", "# ** **", "```\n \n```"])
def test_markup_around_nothing_is_sent_as_it_is_and_never_as_an_empty_message(bot, text):
    bot.reply(OWNER, text)
    assert shown_in_telegram(bot)[:2] == ([text], [[]])


def test_every_caption_of_an_album_is_read_in_the_order_of_its_pictures(bot):
    quote = {"type": "blockquote", "offset": 1, "length": 2}
    album = bot.as_one_message([private(None, 7, photo=[{"file_id": "c"}], caption="3rd", caption_entities=[quote]),
                                private(None, 5, photo=[{"file_id": "a"}], caption="Is this 😀"), private(None, 6, photo=[{"file_id": "b"}])])
    assert bot.prompt_for(album, ME) == "Is this 😀\n\n3\n> rd"
    assert album["caption_entities"] == [{**quote, "offset": 13}]


@pytest.mark.parametrize("ends", ["well", "badly"])
def test_a_stop_while_files_are_on_their_way_to_the_brain_ends_it_there(bot, monkeypatch, ends):
    uploaded = []

    def upload(base, api_key, data, name, mime):
        uploaded.append(data)
        assert bot.stopped_an_answer(private("stop", 6), ME)
        if ends == "badly":
            raise OSError("gone")
        return "f1"

    monkeypatch.setattr(bot, "download_from_telegram", lambda file_id: file_id)
    monkeypatch.setattr(bot, "upload_to_brain", upload)
    bot.handle(private(photo=[{"file_id": "a"}], album=[private(photo=[{"file_id": "b"}])]), ME)
    assert until_sent(bot) == [bot.STOPPED]
    assert uploaded == ["a"] and "completions" not in [name for name, _ in bot.web.asked]
    assert not bot.histories[OWNER] and not bot.stopped_an_answer(private("stop"), ME)


@pytest.mark.parametrize("step, picture", [("download_from_telegram", {"photo": [{"file_id": "a"}]}), ("system_note", {})])
def test_a_yes_after_a_message_that_was_stopped_early_does_not_answer_the_older_question(bot, monkeypatch, step, picture):
    asked = []
    with monkeypatch.context() as stopping:
        stopping.setattr(bot, step, lambda given: bot.stopped_an_answer(private("stop", 6), ME) and "note")
        stopping.setattr(bot, "upload_to_brain", lambda *upload: "f1")
        bot.handle(private("no, leave it", **picture), ME)
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat_id: asked.append(messages[-1]) or "Done.")
    for number in (7, 100):
        bot.handle(private("yes", number), ME)
    assert [message.get("answers_another", False) for message in asked] == [True, False]


def test_a_yes_after_a_file_that_never_arrived_does_not_answer_the_older_question(bot, monkeypatch):
    asked = []
    monkeypatch.setattr(bot, "download_from_telegram", lambda file_id: failing(OSError("gone")))
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat_id: asked.append(messages[-1]) or "Done.")
    bot.handle(private("no, leave it", photo=[{"file_id": "a"}]), ME)
    bot.handle(private("yes"), ME)
    assert [message["answers_another"] for message in asked] == [True]


def test_a_stop_while_the_finished_answer_is_sent_is_told_that_it_is_too_late(bot, monkeypatch):
    bot.web.answers["completions"] = {"choices": [{"message": {"content": "Here it is."}}]}
    monkeypatch.setattr(bot, "send_made_files", lambda chat_id, answer: bot.stopped_an_answer(private("stop", 6), ME) and answer)
    bot.handle(private("draw a cat"), ME)
    assert sorted(until_sent(bot)) == ["Here it is.", bot.STOPPED_TOO_LATE]


@pytest.mark.parametrize("more", [{"forward_origin": {"type": "user"}}, {"forward_date": 1}, {"via_bot": {"id": 9}},
                                  {"entities": [{"type": "blockquote", "offset": 0, "length": 5}]}])
@pytest.mark.parametrize("words", ["stop", "/stop"])
def test_a_stop_in_words_of_someone_else_stops_nothing(bot, words, more):
    bot.running_turns[OWNER] = "turn-1"
    assert not bot.stopped_an_answer(private(words, **more), ME)
    assert not bot.is_stop_command(private(words, **more), ME)
    assert bot.web.asked == []


SECRET = "123456:SECRET-token_x"
ADDRESS = f"https://api.telegram.org/bot{SECRET}/getMe"
TELLTALE_TROUBLES = [http.client.InvalidURL(f"URL can't contain control characters. '/bot{SECRET}/x y'"), urllib.error.URLError(f"no answer from {ADDRESS}"),
                     urllib.error.HTTPError(ADDRESS, 302, f"Found - Redirection to url '{ADDRESS}' is not allowed", {}, io.BytesIO(b"{}")),
                     ConnectionResetError(ADDRESS), ValueError(f"unknown url type: '{ADDRESS}'"), http.client.BadStatusLine(ADDRESS), KeyError(ADDRESS),
                     refusal(400, json.dumps({"description": f"Bad Request: {ADDRESS}"}).encode())]


def with_files(bot):
    bot.web.answers["getFile"] = {"file_path": "photos/a cat\n.jpg"}
    bot.web.answers["files"] = {"id": "f1"}
    bot.web.answers["completions"] = {"choices": [{"message": {"content": "Look: [cat.png](http://home/arty-files/cat.png)"}}]}
    bot.message_worker(types.SimpleNamespace(get=iter([(private("look", photo=[{"file_id": "a"}]), ME)]).__next__))


def with_a_group(bot):
    bot.web.answers["groups"] = {"groups": [f"telegram:{GROUP}"]}
    bot.web.answers["getChatMember"] = {"status": "member"}
    bot.handle(private("/groupmemory"), ME)
    bot.check_groups(ME, OWNER)


def with_a_card(bot):
    card = {"id": "0123456789abcdef", "kind": "task", "task_id": 7, "text": "restart", "state": "pending"}
    for state in ("pending", "allowed"):
        bot.show_card({**card, "state": state}, {} if state == "pending" else {card["id"]: [OWNER, 99]}, OWNER)


def with_a_button(bot):
    bot.web.answers["approve"] = {"message": "Approved."}
    bot.handle_callback(pressed("t:5:approve")["callback_query"])


def with_polling(bot):
    bot.web.answers.update(getMe=ME, getUpdates=[{"update_id": 1, **pressed("x")}])
    bot.follow_cards = bot.follow_groups = lambda *args: None
    bot.main()


@pytest.mark.parametrize("step", [with_files, with_a_group, with_a_card, with_a_button, with_polling])
def test_the_token_reaches_no_log_no_error_and_no_chat_whichever_call_breaks(bot, monkeypatch, caplog, capfd, step):
    monkeypatch.setattr(bot, "TOKEN", SECRET)
    monkeypatch.setattr(bot, "keep_typing", lambda chat_id, done: None)
    asked, breaks_at, told = [], [None, None], []

    def web(request, timeout=None):
        address = request if isinstance(request, str) else request.full_url
        if not address.startswith(TELEGRAM):
            return Answer(b"cat") if "arty-files" in address else bot.web.open(request, timeout)
        asked.append(address)
        if len(asked) > 12:
            raise KeyboardInterrupt
        if len(asked) == breaks_at[0]:
            raise breaks_at[1]
        http.client.HTTPConnection("api.telegram.org").putrequest("GET", address)
        name = address.rsplit("/", 1)[-1]
        return Answer(json.dumps({"ok": True, "result": bot.web.answers.get(name, {"message_id": 99})}).encode())

    def run(number, trouble):
        asked.clear()
        breaks_at[:] = number, trouble
        try:
            step(bot)
        except (Exception, KeyboardInterrupt) as error:
            if not isinstance(error, (KeyboardInterrupt, StopIteration)):
                bot.log.exception("a step ended")
                told.append(f"{error!r} {error.__context__!r}")
        until_sent(bot)

    monkeypatch.setattr(bot.urllib.request, "urlopen", web)
    run(None, None)
    for number in range(1, len(asked) + 1):
        for trouble in TELLTALE_TROUBLES:
            run(number, trouble)
    assert caplog.records
    everything = "".join([caplog.text, *capfd.readouterr(), *told, *bot.web.sent()])
    assert "SECRET" not in everything


def test_a_file_whose_place_has_blanks_in_it_is_still_fetched(bot):
    bot.web.answers["getFile"] = {"file_path": "photos/a cat\n.jpg"}
    bot.download_from_telegram("a")
    assert bot.web.asked[-1][0] == "a%20cat%0A.jpg"


def test_the_token_is_hidden_in_what_any_library_logs(bot, caplog):
    try:
        raise OSError(f"no answer from bot{bot.TOKEN}/x")
    except OSError:
        logging.getLogger("some.library").exception("asked %s", f"bot{bot.TOKEN}/x")
    logging.getLogger("some.library").warning("asked %d", f"bot{bot.TOKEN}/x")
    assert "[token]" in caplog.text and bot.TOKEN not in caplog.text


STRANGER = {"from": {"id": 77}, "chat": {"id": 77, "type": "private"}}


def test_an_album_with_one_file_that_is_too_big_is_refused_before_anything_is_fetched(bot):
    big = private(None, 6, video={"file_id": "b", "file_size": bot.TELEGRAM_FILE_LIMIT + 1})
    bot.handle(bot.as_one_message([private(None, 5, photo=[{"file_id": "a", "file_size": 10}]), big]), ME)
    [told] = bot.web.sent()
    assert "20 MB" in told and [name for name, _ in bot.web.asked] == ["sendMessage"]


def test_a_strangers_album_is_never_gathered(bot, monkeypatch):
    in_line = []
    monkeypatch.setattr(bot, "put_in_line", lambda message, me: in_line.append(message["message_id"]))
    monkeypatch.setattr(bot.threading, "Timer", lambda *started: pytest.fail("a stranger started a timer"))
    for number in (5, 6):
        bot.take_in(private(None, number, photo=[{"file_id": "a"}], media_group_id="g1", **STRANGER), ME)
    assert (in_line, bot.albums) == ([5, 6], {})


def test_strangers_are_never_in_the_list_of_unanswered_messages(bot, monkeypatch):
    handled, listed = queue.Queue(), []
    monkeypatch.setattr(bot, "handle", lambda message, me: listed.extend(bot.unanswered) or handled.put(message["message_id"]))
    bot.groups_with_memory.add(bot.group_of(GROUP))
    bot.put_in_line(private("hello", 5, **STRANGER), ME)
    bot.put_in_line(private("@arty_bot hello", 6, **{**STRANGER, "chat": {"id": GROUP, "type": "group"}}), ME)
    assert {handled.get(timeout=10), handled.get(timeout=10)} == {5, 6}
    assert listed == [] and not bot.UNANSWERED_FILE.exists()


@pytest.mark.parametrize("shape", ["{number}:{secret}", "{number}%3A{secret}", "{number}%3a{secret}", "{number}%253A{secret}", "{secret}", "bot{number}/"])
def test_the_token_is_hidden_in_every_form(bot, monkeypatch, caplog, shape):
    number, secret = SECRET.split(":")
    monkeypatch.setattr(bot, "TOKEN", SECRET)
    words = f"asked {shape.format(number=number, secret=secret)} in vain"
    logging.getLogger("some.library").warning(words)
    for shown in (caplog.text, str(bot.TelegramError("getMe", 400, {"description": words}))):
        assert "[token]" in shown and "in vain" in shown and secret not in shown and number not in shown


@pytest.mark.parametrize("damaged", [5, None, [], [42], [42, 99, 1], ["42", 99], [True, 99], {"42": 99}])
def test_a_damaged_entry_of_a_sent_card_is_dropped_and_named_in_the_log(bot, caplog, damaged):
    good, bad = "0123456789abcdef", "1123456789abcdef"
    bot.CARDS_FILE.write_text(json.dumps({"last": 3, "sent": {good: [OWNER, 99], bad: damaged}}))
    state = bot.load_sent_cards()
    bot.show_card({"id": bad, "kind": "task", "task_id": 7, "text": "restart", "state": "allowed"}, state["sent"], OWNER)
    assert state == {"last": 3, "sent": {good: [OWNER, 99]}}
    assert len(caplog.records) == 1 and bad in caplog.text and bot.CARDS_FILE.name in caplog.text


FIRST_CARD, SECOND_CARD = ({"id": f"{number}123456789abcdef", "kind": "task", "task_id": number, "text": f"restart {number}", "state": "pending"} for number in (1, 2))


def allowed(card):
    return {**card, "state": "allowed", "line": "Allowed by the app"}


def follow_cards(bot, monkeypatch, state, *cards):
    monkeypatch.setattr(bot, "brain_call", lambda *asked, **more: (200, {"cards": list(cards), "last": 9}))
    try:
        bot.follow_cards_once(state)
    except bot.NETWORK_ERRORS as error:
        return error


def edited(bot):
    return [params["message_id"] for name, params in bot.web.asked if name == "editMessageText"]


def test_a_card_sent_before_a_429_is_neither_sent_twice_nor_left_open_after_a_restart(bot, monkeypatch):
    sending = bot.web.open
    monkeypatch.setattr(bot.urllib.request, "urlopen", lambda request, timeout=None: sending(request) if b"restart 1" in request.data else failing(too_many(3600)))
    assert follow_cards(bot, monkeypatch, bot.load_sent_cards(), FIRST_CARD, SECOND_CARD)
    monkeypatch.setattr(bot.urllib.request, "urlopen", sending)
    assert follow_cards(bot, monkeypatch, bot.load_sent_cards(), FIRST_CARD, SECOND_CARD) is None
    assert [text.split("\n")[-1] for text in bot.web.sent()] == ["restart 1", "restart 2"]


@pytest.mark.parametrize("trouble", [too_many(3600), ConnectionResetError("reset")])
def test_a_card_answered_elsewhere_is_closed_later_when_telegram_is_in_trouble(bot, monkeypatch, trouble):
    bot.CARDS_FILE.write_text(json.dumps({"last": 3, "sent": {FIRST_CARD["id"]: [OWNER, 99]}}))
    state = bot.load_sent_cards()
    bot.web.troubles["editMessageText"] = [trouble]
    assert follow_cards(bot, monkeypatch, state, allowed(FIRST_CARD))
    assert follow_cards(bot, monkeypatch, state, allowed(FIRST_CARD)) is None
    assert edited(bot) == [99, 99] and bot.load_sent_cards() == {"last": 9, "sent": {}}


LONG_ANSWER = "\n".join(f"line {number} " + "x" * 90 for number in range(100))


def answering(bot, answer=LONG_ANSWER):
    bot.web.answers["completions"] = {"choices": [{"message": {"content": answer}}]}
    return bot.chunks(answer)


def when_sending(bot, trouble_with):
    def web(request, timeout=None):
        trouble = trouble_with(json.loads(request.data)) if request.full_url.endswith("/sendMessage") else None
        return failing(trouble) if trouble else sending(request)

    sending, bot.urllib.request.urlopen = bot.web.open, web


def waiting_places(bot):
    return json.loads(bot.UNANSWERED_FILE.read_text())


def nothing_waits(bot):
    return json.loads(bot.OWED_FILE.read_text()) == []


def in_the_line(bot, *messages):
    for message in messages:
        bot.put_in_line(message, ME)
    until(lambda: waiting_places(bot) == [] and nothing_waits(bot))


def until(is_so):
    deadline = time.time() + 10
    while not is_so():
        assert time.time() < deadline


def restarted(bot):
    bot.owed.clear()
    bot.lines.clear()
    bot.unanswered.clear()
    bot.sending_locks.clear()
    bot.while_waiting = bot.waited.append
    bot.go_on_after_the_restart()
    until(lambda: not bot.replies_aside and json.loads(bot.OWED_FILE.read_text()) == [])


@pytest.mark.parametrize("trouble, wait", [(too_many(61), 61), (too_many(3500), 3500), (refusal(502, b""), 5), (ConnectionResetError("reset"), 5)])
def test_the_rest_of_a_long_answer_goes_on_after_the_wait_at_the_missing_part(bot, trouble, wait):
    first, second, third = answering(bot)
    counted, troubles = [], [trouble]
    bot.while_waiting = lambda seconds: counted.append((seconds, waiting_places(bot)))
    when_sending(bot, lambda params: troubles.pop() if troubles and bot.web.sent() else None)
    in_the_line(bot, private("tell me all", 5))
    assert bot.web.sent() == [first, second, third]
    assert counted == [(wait, [[OWNER, 5, "", False]])]
    assert json.loads(bot.OWED_FILE.read_text()) == []


def test_an_answer_goes_on_after_many_troubles_without_being_lost(bot):
    parts = answering(bot, "The answer.")
    bot.web.troubles["sendMessage"] = [refusal(500, b"") for _ in range(9)]
    in_the_line(bot, private("tell me", 5))
    assert bot.web.sent() == parts * 10
    assert bot.waited == [5, 10, 20, 40, 80, 160, 300, 300, 300]


class SwitchedOff(BaseException):
    pass


def test_a_restart_during_the_wait_goes_on_at_the_missing_part_and_tells_of_no_restart(bot):
    first, second, third = answering(bot)
    when_sending(bot, lambda params: too_many(600) if len(bot.web.sent()) == 1 else None)
    bot.while_waiting = lambda seconds: failing(SwitchedOff())
    bot.note_unanswered(private("tell me all", 5), is_waiting=True)
    with pytest.raises(SwitchedOff):
        bot.handle(private("tell me all", 5), ME)
    when_sending(bot, lambda params: None)
    restarted(bot)
    restarted(bot)
    assert bot.web.sent() == [first, second, third]


def test_after_a_restart_the_owed_answer_comes_before_the_next_one(bot):
    bot.OWED_FILE.write_text(json.dumps([{**GOOD_ANSWER, "parts": ["two", "three"]}]))
    answering(bot, "next")
    bot.go_on_after_the_restart()
    in_the_line(bot, private("and now?", 6))
    assert bot.web.sent() == ["two", "three", "next"]


@pytest.fixture
def clock(bot, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(bot, "time", types.SimpleNamespace(**{**vars(time), "monotonic": lambda: now[0], "time": lambda: now[0]}))
    return now


@pytest.mark.parametrize("asked_for, waits", [(600, [600] * 9), (3600, [3600] * 2), (7200, [3600] * 2), (1e999, [3600] * 2)])
def test_an_answer_given_up_after_an_hour_is_told_in_one_line_as_soon_as_sending_works(bot, clock, caplog, asked_for, waits):
    first, second, third = answering(bot)
    works_again_at = clock[0] + 5000
    bot.while_waiting = lambda seconds: bot.waited.append(seconds) or clock.__setitem__(0, clock[0] + seconds)
    when_sending(bot, lambda params: too_many(asked_for) if bot.web.sent() and clock[0] < works_again_at else None)
    in_the_line(bot, private("tell me all", 5))
    assert bot.web.sent() == [first, bot.ANSWER_GIVEN_UP]
    assert bot.waited == waits
    assert caplog.text.count("gave up on sending an answer") == 1
    assert json.loads(bot.OWED_FILE.read_text()) == []


def test_the_line_about_a_given_up_answer_survives_a_restart(bot):
    note = {**GOOD_ANSWER, "reply_to": 5, "parts": [bot.ANSWER_GIVEN_UP], "is_note": True, "finished": 0.0}
    bot.OWED_FILE.write_text(json.dumps([note]))
    bot.web.troubles["sendMessage"] = [too_many(3000), too_many(3000)]
    restarted(bot)
    assert bot.web.sent() == [bot.ANSWER_GIVEN_UP] * 3 and bot.waited == [3000, 3000]


def test_a_stop_during_the_wait_ends_the_sending_and_other_chats_go_on(bot):
    waits, may_go_on = threading.Event(), threading.Event()
    bot.while_waiting = lambda seconds: waits.set() or may_go_on.wait(10)
    when_sending(bot, lambda params: too_many(600) if (params["chat_id"], params["text"]) == (OWNER, "The answer.") else None)
    answering(bot, "The answer.")
    bot.put_in_line(private("tell me", 5), ME)
    assert waits.wait(10)
    bot.web.answers["chat"] = {"reply": "The answer."}
    bot.put_in_line(private("/arty and here?", 6, chat={"id": GROUP, "type": "group"}), ME)
    until(lambda: bot.web.sent() == ["The answer."])
    assert bot.stopped_an_answer(private("stop", 7), ME)
    may_go_on.set()
    until(lambda: waiting_places(bot) == [] and not bot.owed and not bot.under_way)
    assert until_sent(bot) == ["The answer.", bot.STOPPED]
    assert bot.owed == [] and not bot.stopped_an_answer(private("stop", 8), ME)


def test_an_answer_telegram_refuses_is_dropped_and_the_next_one_arrives(bot):
    parts = answering(bot, "The answer.")
    bot.web.troubles["sendMessage"] = [refusal(400, b'{"ok": false, "error_code": 400, "description": "Bad Request: chat not found"}')]
    in_the_line(bot, private("tell me", 5), private("again", 6))
    assert (bot.web.sent(), bot.waited, bot.owed) == (parts * 2, [], [])


def test_the_rest_of_an_answer_to_a_group_waits_too(bot):
    bot.groups_with_memory.add(bot.group_of(GROUP))
    bot.owner_seen[GROUP] = time.monotonic()
    bot.web.answers["chat"] = {"reply": "Hello Sam."}
    bot.web.troubles["sendMessage"] = [too_many(61)]
    bot.handle(private("@arty_bot hello", 6, **{**STRANGER, "chat": {"id": GROUP, "type": "group"}}), ME)
    assert (bot.web.sent(), bot.waited) == (["Hello Sam."] * 2, [61])


GOOD_ANSWER = {"chat": OWNER, "message": 5, "reply_to": None, "parts": ["two"], "is_note": False, "group": "", "had_memory": False,
               "from_owner": True, "closings": 0, "finished": time.time()}


@pytest.mark.parametrize("saved, told", [("{", []), ("[" * 200000, []), ("{}", []), ("[5]", []), (json.dumps([{**GOOD_ANSWER, "parts": []}]), []),
                                         (json.dumps([{**GOOD_ANSWER, "parts": [1]}, GOOD_ANSWER, {**GOOD_ANSWER, "chat": "42"}]), ["two"])])
def test_a_damaged_list_of_owed_answers_keeps_what_can_be_read(bot, caplog, saved, told):
    bot.OWED_FILE.write_text(saved)
    restarted(bot)
    assert bot.web.sent() == told
    assert len(caplog.records) == 1 and bot.OWED_FILE.name in caplog.text


def test_only_the_bot_itself_can_read_the_answers_it_keeps(bot):
    bot.owe(dict(GOOD_ANSWER))
    assert bot.OWED_FILE.stat().st_mode & 0o077 == 0


def test_an_answer_without_words_ends_at_once(bot, monkeypatch):
    monkeypatch.setattr(bot, "send_the_rest", lambda answer, stop: failing(SwitchedOff()))
    bot.deliver(private("hello"), " \n")
    assert (bot.web.sent(), bot.owed) == ([], [])


def follow_cards_to_the_end(bot, monkeypatch, *cards):
    state, rounds = bot.load_sent_cards(), 0
    while state["last"] != 9:
        rounds += 1
        assert rounds < 20 and follow_cards(bot, monkeypatch, state, *cards) is None
    until(lambda: not bot.owed)
    return rounds


def words_of(card):
    return lambda params: refusal(500, b"") if params["text"].endswith(card["text"]) else None


def last_lines(bot, monkeypatch):
    sent = []
    when_sending(bot, lambda params: sent.append(params["text"].split("\n")[-1]) or words_of(FIRST_CARD)(params))
    return sent


def test_a_card_that_always_gets_a_500_goes_behind_the_others_and_is_given_up_after_five_tries(bot, monkeypatch, caplog):
    sent = last_lines(bot, monkeypatch)
    follow_cards_to_the_end(bot, monkeypatch, FIRST_CARD, SECOND_CARD)
    assert sent == ["restart 1", "restart 2", *["restart 1"] * 4, bot.CARD_GIVEN_UP.format(task=1)]
    assert caplog.text.count("gave up on an Allow card") == 1
    assert bot.load_sent_cards() == {"last": 9, "sent": {SECOND_CARD["id"]: [OWNER, 99]}} and not bot.card_tries


def test_a_card_that_comes_later_goes_before_the_one_in_trouble(bot, monkeypatch):
    sent, state = last_lines(bot, monkeypatch), bot.load_sent_cards()
    for cards in ((FIRST_CARD,), (FIRST_CARD, SECOND_CARD)):
        assert follow_cards(bot, monkeypatch, state, *cards) is None
    assert sent == ["restart 1", "restart 2", "restart 1"]


def test_a_card_that_gets_through_at_the_fifth_try_is_shown_once_without_another_word(bot, monkeypatch):
    bot.web.troubles["sendMessage"] = [refusal(500, b"") for _ in range(4)]
    follow_cards_to_the_end(bot, monkeypatch, FIRST_CARD)
    assert len(bot.web.sent()) == 5 and bot.load_sent_cards()["sent"] == {FIRST_CARD["id"]: [OWNER, 99]}


def test_a_429_is_no_try_of_a_card(bot, monkeypatch):
    bot.web.troubles["sendMessage"] = [too_many(3600) for _ in range(7)]
    state = bot.load_sent_cards()
    assert all(follow_cards(bot, monkeypatch, state, FIRST_CARD) for _ in range(7))
    assert follow_cards(bot, monkeypatch, state, FIRST_CARD) is None
    assert state["sent"] == {FIRST_CARD["id"]: [OWNER, 99]}


def test_a_card_that_can_never_be_closed_is_given_up_too(bot, monkeypatch, caplog):
    bot.CARDS_FILE.write_text(json.dumps({"last": 3, "sent": {FIRST_CARD["id"]: [OWNER, 98]}}))
    bot.web.troubles["editMessageText"] = [refusal(500, b"") for _ in range(9)]
    follow_cards_to_the_end(bot, monkeypatch, allowed(FIRST_CARD), SECOND_CARD)
    assert edited(bot) == [98] * 5 and len(bot.web.sent()) == 1
    assert bot.load_sent_cards()["sent"] == {SECOND_CARD["id"]: [OWNER, 99]} and "gave up on an Allow card" in caplog.text


@pytest.mark.parametrize("asked_for, wait", [(20, 20), (60, 60), (61, 60), (3600, 60), (1e999, 60)])
def test_following_the_cards_waits_a_minute_at_most(bot, monkeypatch, asked_for, wait):
    outcomes = [bot.TelegramError("sendMessage", 429, {"parameters": {"retry_after": asked_for}}), SwitchedOff()]
    monkeypatch.setattr(bot, "follow_cards_once", lambda state: failing(outcomes.pop(0)))
    with pytest.raises(SwitchedOff):
        bot.follow_cards()
    assert bot.slept == [wait]


def full_disk(*asked, **more):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_a_full_disk_never_stops_the_cards_and_is_logged_once(bot, monkeypatch, caplog):
    state = bot.load_sent_cards()
    with monkeypatch.context() as disk:
        disk.setattr(os, "replace", full_disk)
        for _ in range(2):
            assert follow_cards(bot, monkeypatch, state, FIRST_CARD, SECOND_CARD) is None
    assert [text.split("\n")[-1] for text in bot.web.sent()] == ["restart 1", "restart 2"]
    assert caplog.text.count(bot.CARDS_FILE.name) == 1 and "No space left" in caplog.text
    bot.write_notes_again()
    assert bot.load_sent_cards() == {"last": 9, "sent": {card["id"]: [OWNER, 99] for card in (FIRST_CARD, SECOND_CARD)}}
    assert not bot.unwritten


def test_notes_are_written_again_while_the_cards_are_followed(bot, monkeypatch):
    with monkeypatch.context() as disk:
        disk.setattr(os, "replace", full_disk)
        bot.owe(dict(GOOD_ANSWER))
    monkeypatch.setattr(bot, "follow_cards_once", lambda state: failing(SwitchedOff()))
    with pytest.raises(SwitchedOff):
        bot.follow_cards()
    assert json.loads(bot.OWED_FILE.read_text()) == [GOOD_ANSWER]


def test_a_full_disk_never_stops_the_reading_of_messages(bot, monkeypatch):
    monkeypatch.setattr(os, "replace", full_disk)
    handled = []
    monkeypatch.setattr(bot, "take_in", lambda message, me: handled.append(message["message_id"]))
    monkeypatch.setattr(bot, "follow_cards", lambda: None)
    updates_then_end(bot, monkeypatch, private("one", 5), private("two", 6))
    assert handled == [5, 6]


def test_a_group_counts_the_days_without_an_answer_in_memory_when_the_disk_is_full(bot, monkeypatch):
    monkeypatch.setattr(os, "replace", full_disk)
    monkeypatch.setattr(bot, "time", types.SimpleNamespace(**{**vars(time), "time": iter([1000, 1600]).__next__}))
    assert [bot.seconds_without_an_answer(GROUP, has_answer=False) for _ in range(2)] == [0, 600]


def test_a_list_that_can_not_be_removed_never_stops_the_start(bot, monkeypatch):
    bot.UNANSWERED_FILE.write_text(json.dumps([[OWNER, 5, "", False]]))
    monkeypatch.setattr(os, "replace", full_disk)
    monkeypatch.setattr(type(bot.UNANSWERED_FILE), "unlink", full_disk)
    bot.tell_about_the_restart()
    bot.tell_about_the_restart()
    assert until_sent(bot) == [bot.RESTARTED]


def test_a_note_is_written_through_no_link_and_leaves_no_other_file(bot, monkeypatch, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text("untouched")
    for name in (bot.OWED_FILE, bot.OFFSET_FILE, bot.GROUP_CHECKS_FILE):
        name.with_name(name.name + ".tmp").symlink_to(elsewhere)
    before, pending = set(tmp_path.iterdir()), []
    replace = os.replace
    monkeypatch.setattr(os, "replace", lambda source, target: pending.append((str(source), os.stat(source).st_mode & 0o777)) or replace(source, target))
    for _ in range(2):
        bot.owe(dict(GOOD_ANSWER))
    bot.save_offset(9)
    bot.save_groups_without_an_answer({"5": 1.0})
    assert elsewhere.read_text() == "untouched"
    assert len({name for name, _ in pending}) == 4 and {mode for _, mode in pending} == {0o600}
    assert set(tmp_path.iterdir()) - before == {bot.OWED_FILE, bot.OFFSET_FILE, bot.GROUP_CHECKS_FILE}
    monkeypatch.setattr(os, "replace", full_disk)
    bot.owe(dict(GOOD_ANSWER))
    assert set(tmp_path.iterdir()) - before == {bot.OWED_FILE, bot.OFFSET_FILE, bot.GROUP_CHECKS_FILE}


def test_a_temporary_file_left_by_a_crash_is_removed_at_the_start(bot):
    left = bot.OWED_FILE.with_name(f"{bot.OWED_FILE.name}.abc.tmp")
    left.write_text("an old answer")
    bot.go_on_after_the_restart()
    assert not left.exists()


def cannot(monkeypatch, *names):
    for name in names:
        monkeypatch.setattr(os, name, full_disk)


def test_a_stopped_answer_leaves_a_full_disk_at_once(bot, monkeypatch):
    bot.owe(dict(GOOD_ANSWER))
    cannot(monkeypatch, "replace")
    bot.change_owed(bot.owed[0], parts=[])
    assert not bot.OWED_FILE.exists()


def test_an_answer_that_joins_the_others_on_a_full_disk_leaves_their_file_alone(bot, monkeypatch):
    bot.owe(dict(GOOD_ANSWER))
    cannot(monkeypatch, "replace")
    bot.owe({**GOOD_ANSWER, "message": 6})
    assert json.loads(bot.OWED_FILE.read_text()) == [GOOD_ANSWER]


def test_a_stopped_answer_that_can_not_leave_the_disk_goes_before_the_next_answer_is_sent(bot, monkeypatch):
    bot.owe(dict(GOOD_ANSWER))
    with monkeypatch.context() as disk:
        cannot(disk, "replace", "unlink")
        disk.setattr(type(bot.OWED_FILE), "unlink", full_disk)
        bot.change_owed(bot.owed[0], parts=[])
        assert bot.OWED_FILE.exists()
        bot.owe({**GOOD_ANSWER, "parts": ["next"]})
    cannot(monkeypatch, "replace")
    there = []
    when_sending(bot, lambda params: there.append(bot.OWED_FILE.exists()))
    bot.send_owed(OWNER)
    assert (bot.web.sent(), there) == (["next"], [False])


@pytest.mark.parametrize("seconds, is_lost", [(3500, False), (3700, True)])
def test_an_answer_older_than_an_hour_is_told_as_lost_once_after_a_restart(bot, clock, seconds, is_lost):
    bot.OWED_FILE.write_text(json.dumps([{**GOOD_ANSWER, "parts": ["two", "three"], "finished": clock[0] - seconds}]))
    restarted(bot)
    restarted(bot)
    assert bot.web.sent() == ([bot.ANSWER_LOST] if is_lost else ["two", "three"])
    quoted = [params["reply_parameters"]["message_id"] for name, params in bot.web.asked if "reply_parameters" in params]
    assert quoted == ([5] if is_lost else [])


def test_the_hour_of_an_answer_goes_on_over_a_restart(bot, clock):
    bot.OWED_FILE.write_text(json.dumps([{**GOOD_ANSWER, "finished": clock[0] - 3000}]))
    when_sending(bot, lambda params: too_many(3600) if clock[0] < 1600 else None)
    bot.waited = types.SimpleNamespace(append=lambda seconds: counted.append(seconds) or clock.__setitem__(0, clock[0] + seconds))
    counted = []
    restarted(bot)
    assert (counted, bot.web.sent()) == ([600], ["two"])


def test_a_finished_answer_is_kept_with_its_time(bot, clock):
    kept = []
    when_sending(bot, lambda params: kept.append(json.loads(bot.OWED_FILE.read_text())[0].get("finished")))
    bot.deliver(private("hello"), "Hi.")
    assert kept == [clock[0]]


@pytest.mark.parametrize("finished", [None, "5", True, 10 ** 400], ids=["none", "text", "a flag", "far too big"])
def test_an_answer_without_a_usable_time_is_dropped(bot, caplog, finished):
    bot.OWED_FILE.write_text(json.dumps([{**GOOD_ANSWER, "finished": finished}]))
    restarted(bot)
    assert bot.web.sent() == [] and bot.OWED_FILE.name in caplog.text


def in_the_group(message_id, text="/arty hello", **fields):
    return private(text, message_id, **{**STRANGER, "chat": {"id": GROUP, "type": "group"}, **fields})


@pytest.fixture
def group(bot, monkeypatch):
    bot.groups_with_memory.add(bot.group_of(GROUP))
    bot.owner_seen[GROUP] = time.monotonic()
    bot.web.answers["chat"] = {"reply": "Hello Sam.", "keep_history": True}
    monkeypatch.setattr(bot, "switch_group", lambda group, on: True)
    return bot


def test_closing_a_group_clears_its_waiting_answers_and_questions(group):
    waits, may_go_on = threading.Event(), threading.Event()
    group.while_waiting = lambda seconds: waits.set() or may_go_on.wait(10)
    when_sending(group, lambda params: too_many(600) if params["chat_id"] == GROUP else None)
    group.put_in_line(in_the_group(5), ME)
    assert waits.wait(10)
    group.put_in_line(in_the_group(6), ME)
    group.put_in_line(in_the_group(7, **{"from": {"id": OWNER}}), ME)
    group.owed.append({**GOOD_ANSWER, "message": 1})
    stop = group.going_out[GROUP]
    group.close_group(GROUP)
    assert group.lines[GROUP].empty() and waiting_places(group) == []
    assert stop.is_set()
    assert GROUP not in [answer["chat"] for answer in json.loads(group.OWED_FILE.read_text())]
    may_go_on.set()
    until(lambda: GROUP not in group.going_out and len(sent_to(group)) == 2)
    assert sent_to(group) == [(OWNER, "two"), (OWNER, group.NOT_ANSWERED_THERE)]


def test_a_part_that_goes_out_while_its_group_closes_ends_the_sending(group):
    when_sending(group, lambda params: group.close_group(GROUP))
    group.owe({**GOOD_ANSWER, "chat": GROUP, "group": group.group_of(GROUP), "from_owner": False, "parts": ["two", "three"]})
    group.send_owed(GROUP)
    assert (group.web.sent(), group.waited, group.owed) == (["two"], [], [])


def test_an_answer_written_while_its_group_closes_is_neither_sent_nor_remembered(group, monkeypatch):
    monkeypatch.setattr(group, "ask_in_group", lambda *asked: group.close_group(GROUP) or {"reply": "Hello Sam.", "keep_history": True})
    group.handle(in_the_group(5), ME)
    assert group.web.sent() == [] and not group.group_histories


def test_at_most_twenty_questions_wait_in_one_chat(group):
    begun, may_go_on, handled = threading.Event(), threading.Event(), []
    group.handle = lambda message, me: begun.set() or may_go_on.wait(10) and handled.append(message["message_id"])
    group.put_in_line(in_the_group(1), ME)
    assert begun.wait(10)
    for number in range(2, 42):
        group.put_in_line(in_the_group(number, "just talking" if number % 2 else "/arty hello"), ME)
    for number in (42, 43):
        group.put_in_line(in_the_group(number, **({"from": {"id": OWNER}} if number == 43 else {})), ME)
    group.put_in_line(in_the_group(44, "just talking"), ME)
    group.put_in_line(private("hello", 45), ME)
    assert until_sent(group) == [group.TOO_MANY_WAITING] * 2
    assert waiting_places(group) == [[OWNER, 45, "", False]]
    may_go_on.set()
    until(lambda: len(handled) == 43)
    group.put_in_line(in_the_group(46), ME)
    until(lambda: 46 in handled)
    assert not {42, 43} & set(handled)


def test_strangers_are_never_told_that_too_many_questions_wait(bot):
    may_go_on = threading.Event()
    bot.handle = lambda message, me: may_go_on.wait(10)
    for number in range(30):
        bot.put_in_line(private("hello", number, **{"from": {"id": 77}, "chat": {"id": 77, "type": "private"}}), ME)
    assert until_sent(bot) == []
    may_go_on.set()


def test_only_the_first_part_of_an_answer_quotes_the_question(bot):
    parts, bot.web.answers["chat"] = bot.chunks(LONG_ANSWER), {"reply": LONG_ANSWER}
    bot.handle(in_the_group(5, "/arty tell me all", **{"from": {"id": OWNER}}), ME)
    quoted = [params.get("reply_parameters", {}).get("message_id") for name, params in bot.web.asked if name == "sendMessage"]
    assert (bot.web.sent(), quoted) == (parts, [5, None, None])


def test_two_senders_in_one_chat_send_an_answer_once(bot):
    begun, may_go_on = threading.Event(), threading.Event()
    when_sending(bot, lambda params: begun.set() or (may_go_on.wait(10) and None))
    bot.owe(dict(GOOD_ANSWER))
    senders = [threading.Thread(target=bot.send_owed, args=(OWNER,), daemon=True) for _ in range(2)]
    senders[0].start()
    assert begun.wait(10)
    begun.clear()
    senders[1].start()
    assert not begun.wait(0.3)
    may_go_on.set()
    for sender in senders:
        sender.join(10)
    assert bot.web.sent() == ["two"]


def test_a_stop_does_not_end_the_line_about_a_missing_answer(bot):
    stopped = []
    bot.while_waiting = lambda seconds: stopped.append(bot.stopped_an_answer(private("stop", 6), ME))
    bot.web.troubles["sendMessage"] = [too_many(60)]
    bot.owe({**GOOD_ANSWER, "parts": [bot.ANSWER_GIVEN_UP], "is_note": True})
    bot.send_owed(OWNER)
    assert (bot.web.sent(), stopped) == ([bot.ANSWER_GIVEN_UP] * 2, [False])


def test_the_hour_starts_anew_with_every_part_that_goes_out(bot, clock):
    parts, waits = answering(bot), [too_many(2000) for _ in range(3)]
    bot.while_waiting = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    when_sending(bot, lambda params: waits.pop() if len(waits) == 3 - len(bot.web.sent()) and waits else None)
    bot.deliver(private("tell me all"), LONG_ANSWER)
    assert (bot.web.sent(), clock[0], waits) == (parts, 7000, [])


def test_an_answer_arrives_whole_when_the_disk_is_full(bot, monkeypatch, caplog):
    cannot(monkeypatch, "replace")
    parts = answering(bot)
    bot.handle(private("tell me all"), ME)
    assert (bot.web.sent(), bot.owed) == (parts, []) and caplog.text.count(bot.OWED_FILE.name) == 1


def sent_to(bot):
    return [(params["chat_id"], params["text"]) for name, params in bot.web.asked if name == "sendMessage"]


def from_the_owner(message_id, text="/arty hello", **fields):
    return in_the_group(message_id, text, **{"from": {"id": OWNER}, **fields})


def only_told_in_private(bot):
    until(lambda: sent_to(bot) and nothing_waits(bot))
    assert "completions" not in [name for name, _ in bot.web.asked]
    return sent_to(bot) == [(OWNER, bot.NOT_ANSWERED_THERE)]


def switched_off(bot, *asked):
    raise bot.GroupMemoryIsOff("off")


def closed_and_answered(bot, *asked):
    bot.close_group(GROUP)
    return {"reply": "Hello Sam.", "keep_history": True}


def closed_and_failing(bot, *asked):
    bot.close_group(GROUP)
    raise TimeoutError("timed out")


ENDS = [switched_off, closed_and_answered, closed_and_failing]


@pytest.mark.parametrize("ends", ENDS)
def test_a_question_whose_group_closes_is_never_asked_again_and_told_only_in_private(group, monkeypatch, ends):
    answering(group, "What I remember about you.")
    monkeypatch.setattr(group, "ask_in_group", lambda *asked: ends(group, *asked))
    group.handle(from_the_owner(5), ME)
    assert only_told_in_private(group) and not group.group_histories


@pytest.mark.parametrize("ends", ENDS)
def test_nobody_is_told_about_a_strangers_question_whose_group_closes(group, monkeypatch, ends):
    monkeypatch.setattr(group, "ask_in_group", lambda *asked: ends(group, *asked))
    group.handle(in_the_group(5), ME)
    assert group.web.sent() == [] and group.owed == []


@pytest.mark.parametrize("fields", [{}, {"media_group_id": "a", "photo": [{"file_id": "p"}]}], ids=["a question", "an album"])
def test_a_question_from_before_the_closing_of_its_group_is_never_asked(group, monkeypatch, fields):
    answering(group, "What I remember about you.")
    late = []
    monkeypatch.setattr(group.threading, "Timer", lambda seconds, finish, args: types.SimpleNamespace(start=lambda: late.append(lambda: finish(*args))))
    monkeypatch.setattr(group, "open_line", lambda number: group.lines.setdefault(number, queue.Queue()))
    group.take_in(from_the_owner(5, **fields), ME)
    group.set_group(GROUP, False)
    for finish in late:
        finish()
    if not late:
        assert group.lines[GROUP].empty() and only_told_in_private(group)
        group.lines[GROUP].put((from_the_owner(5, closings=0), ME))
    group.handle(*group.lines[GROUP].get_nowait())
    assert only_told_in_private(group)
    assert "chat" not in [name for name, _ in group.web.asked]


def test_group_memory_switched_on_after_a_question_changes_only_the_memory(bot, monkeypatch):
    answering(bot, "What I remember about you.")
    bot.web.answers["chat"] = {"reply": "Hello."}
    monkeypatch.setattr(bot, "open_line", lambda number: bot.lines.setdefault(number, queue.Queue()))
    bot.take_in(from_the_owner(5), ME)
    bot.groups_with_memory.add(bot.group_of(GROUP))
    assert waiting_places(bot) == [[GROUP, 5, bot.group_of(GROUP), False]]
    bot.handle(*bot.lines[GROUP].get_nowait())
    assert sent_to(bot) == [(GROUP, "Hello.")]


@pytest.mark.parametrize("sender, told", [(OWNER, True), (77, False)])
def test_no_further_part_goes_to_a_group_whose_memory_was_switched_off(group, sender, told):
    first, *_ = group.chunks(LONG_ANSWER)
    group.web.answers["chat"] = {"reply": LONG_ANSWER}
    when_sending(group, lambda params: params["chat_id"] == GROUP and group.set_group(GROUP, False) and None)
    group.handle(in_the_group(5, **{"from": {"id": sender}}), ME)
    until(lambda: len(sent_to(group)) == 1 + told and nothing_waits(group))
    assert sorted(sent_to(group)) == [(GROUP, first), *([(OWNER, group.NOT_ANSWERED_THERE)] if told else [])]


GROUP_ANSWER = {**GOOD_ANSWER, "chat": GROUP, "group": f"telegram:{GROUP}", "had_memory": True}


def groups_are_checked(bot, monkeypatch, *on):
    monkeypatch.setattr(bot, "groups_on", lambda: [bot.group_of(chat_id) for chat_id in on])
    monkeypatch.setattr(bot, "is_member", lambda chat_id, user_id: True)
    bot.check_groups(ME, OWNER)
    until(lambda: sent_to(bot) and nothing_waits(bot))


@pytest.mark.parametrize("is_on", [True, False])
@pytest.mark.parametrize("kept, line", [("a question", "RESTARTED"), ("an answer", "two"), ("an old answer", "ANSWER_LOST")])
def test_what_a_restart_left_for_a_group_waits_until_it_is_known_to_be_open(bot, monkeypatch, is_on, kept, line):
    if kept == "a question":
        bot.UNANSWERED_FILE.write_text(json.dumps([[GROUP, 5, bot.group_of(GROUP), True]]))
    else:
        bot.OWED_FILE.write_text(json.dumps([{**GROUP_ANSWER, "finished": time.time() - (4000 if kept == "an old answer" else 0)}]))
    for _ in range(2):
        bot.go_on_after_the_restart()
        bot.lines.clear()
    assert (until_sent(bot), len(json.loads(bot.OWED_FILE.read_text()))) == ([], 1)
    groups_are_checked(bot, monkeypatch, *([GROUP] if is_on else []))
    assert sent_to(bot) == [(GROUP, getattr(bot, line, line)) if is_on else (OWNER, bot.NOT_ANSWERED_THERE)]
    assert json.loads(bot.OWED_FILE.read_text()) == []


@pytest.mark.parametrize("missing", ["group", "had_memory", "from_owner"])
def test_an_answer_kept_without_its_group_is_dropped_with_a_line_in_the_log(bot, caplog, missing):
    bot.OWED_FILE.write_text(json.dumps([{key: value for key, value in GOOD_ANSWER.items() if key != missing}]))
    restarted(bot)
    assert bot.web.sent() == [] and bot.OWED_FILE.name in caplog.text


def test_no_moment_of_an_answer_looks_like_a_question_without_an_answer(bot, monkeypatch):
    replace, moments = os.replace, []

    def replace_and_look(source, target):
        replace(source, target)
        moments.append([json.loads(file.read_text()) if file.exists() else [] for file in (bot.OWED_FILE, bot.UNANSWERED_FILE)])

    monkeypatch.setattr(os, "replace", replace_and_look)
    answering(bot, "The answer.")
    in_the_line(bot, private("tell me", 5))
    until(lambda: moments[-1] == [[], []])
    was_finished = [bool(owed) for owed, _ in moments].index(True)
    assert moments[-1] == [[], []]
    assert not [questions for owed, questions in moments[was_finished:] if questions and not owed]


def test_a_write_that_worked_makes_the_file_good_again_for_a_full_disk(bot, monkeypatch):
    bot.owe(dict(GOOD_ANSWER))
    bot.owe({**GOOD_ANSWER, "message": 6})
    bot.change_owed(bot.owed[0], parts=[])
    cannot(monkeypatch, "replace")
    bot.owe({**GOOD_ANSWER, "message": 7})
    assert json.loads(bot.OWED_FILE.read_text()) == [{**GOOD_ANSWER, "message": 6}]


def test_a_forgotten_list_does_not_come_back_from_memory(bot, monkeypatch):
    with monkeypatch.context() as disk:
        cannot(disk, "replace")
        bot.note_unanswered(private("hello", 5), is_waiting=True)
    bot.forget_note(bot.UNANSWERED_FILE)
    bot.write_notes_again()
    assert bot.saved_questions() == [] and not bot.UNANSWERED_FILE.exists()


def test_a_clock_that_was_set_back_makes_no_hour_longer(bot, clock):
    assert bot.seconds_since({"finished": clock[0] + 500}) == 0


def test_a_check_never_forgets_for_a_moment_where_group_memory_is_on(group, monkeypatch):
    class Watched(set):
        def intersection_update(self, *others):
            super().intersection_update(*others)
            moments.append(set(self))

        def update(self, *others):
            moments.append(set(self))
            super().update(*others)

        def clear(self):
            super().clear()
            moments.append(set(self))

    moments, known = [], group.group_of(GROUP)
    group.groups_with_memory = Watched([known])
    groups_are_known_again = [known, group.group_of(-501)]
    monkeypatch.setattr(group, "groups_on", lambda: groups_are_known_again)
    monkeypatch.setattr(group, "is_member", lambda chat_id, user_id: True)
    group.check_groups(ME, OWNER)
    assert moments and all(known in moment for moment in moments)
    assert group.groups_with_memory == set(groups_are_known_again)


def test_the_note_about_a_card_is_kept_with_its_time(bot, clock, monkeypatch):
    kept = []
    when_sending(bot, lambda params: kept.extend(json.loads(bot.OWED_FILE.read_text())))
    bot.tell_in_private(OWNER, "A card is missing.")
    until(lambda: kept)
    assert kept[0]["finished"] == clock[0] and bot.is_owed(kept[0])


def test_closing_a_group_forgets_its_conversations_at_once(group):
    group.group_histories.update({(GROUP, 77): ["a"], (GROUP, OWNER): ["b"], (-501, 77): ["c"]})
    group.close_group(GROUP)
    assert set(group.group_histories) == {(-501, 77)}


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
    assert not last_of(bot, monkeypatch, (private("no"), bot.arty_bot.NO_BRAIN), (private("notes?"), "Shall I delete the gym note?"), (private("yes", 100), "Done."))


def test_a_yes_under_an_answer_with_code_in_it_is_about_that_answer(bot, monkeypatch):
    answer = "Here:\n```python\nprint(1)\n```\nShall I **run** it?"
    shown = {"message_id": 3, "text": bot.formatted(answer)[0], "from": {"id": ME["id"]}}
    assert "python" not in shown["text"]
    assert not last_of(bot, monkeypatch, (private("write it"), answer), (private("yes", reply_to_message=shown), "Done."))


class NumberedChat:
    def __init__(self, bot, monkeypatch):
        self.bot, self.asked, self.numbers, self.while_asked = bot, [], iter(range(10, 1000)), {}
        monkeypatch.setattr(bot, "ask_brain", self.ask_brain)
        sending = bot.telegram
        monkeypatch.setattr(bot, "telegram", lambda method, *more, **params: {"message_id": next(self.numbers)} if sending(method, *more, **params)
                            and method == "sendMessage" else None)

    def ask_brain(self, messages, chat_id):
        self.asked.append(messages)
        said = str(messages[-1]["content"])
        for later in self.while_asked.pop(said, ()):
            self.write(*later)
        return {"notes?": "Shall I delete the gym note?", "clean up my notes": "Shall I delete all notes?", "a lot": LONG_ANSWER}.get(said, "Done.")

    def write(self, text, **fields):
        self.bot.put_in_line(private(text, next(self.numbers), **fields), ME)

    def say(self, text, **fields):
        self.write(text, **fields)
        until(lambda: not self.bot.unanswered and not self.bot.owed)

    def said(self):
        return [messages[-1]["content"] for messages in self.asked]


@pytest.fixture
def numbered(bot, monkeypatch):
    return NumberedChat(bot, monkeypatch)


@pytest.mark.parametrize("yes", ["yes", "Ja!", "\U0001f44d", "> older words\nok"])
def test_a_yes_written_before_the_next_question_was_shown_does_not_answer_it(bot, numbered, yes):
    numbered.say("notes?")
    numbered.while_asked["clean up my notes"] = [(yes,)]
    numbered.say("clean up my notes")
    assert numbered.said() == ["notes?", "clean up my notes"]
    assert bot.web.sent() == ["Shall I delete the gym note?", "Shall I delete all notes?", bot.YES_TOO_EARLY]
    numbered.say("yes")
    assert numbered.said()[2:] == ["yes"] and numbered.asked[-1][-2]["content"] == "Shall I delete all notes?"
    assert "answers_another" not in numbered.asked[-1][-1]


def test_a_sticker_sent_before_the_question_is_an_early_yes_too(bot, numbered):
    numbered.say("notes?")
    bot.handle(private(None, 1, sticker={"emoji": "\U0001f44d"}), ME)
    assert bot.web.sent()[-1] == bot.YES_TOO_EARLY and numbered.said() == ["notes?"]


@pytest.mark.parametrize("words, more", [("no", {}), ("yes", {"photo": [{"file_id": "a"}]}), ("yes", {"forward_date": 1})])
def test_other_early_messages_reach_the_brain_marked(bot, numbered, monkeypatch, words, more):
    monkeypatch.setattr(bot, "download_from_telegram", lambda file_id: b"x")
    monkeypatch.setattr(bot, "upload_to_brain", lambda *upload: "f1")
    numbered.say("notes?")
    bot.handle({**private(None, 1), "caption" if "photo" in more else "text": words, **more}, ME)
    assert numbered.asked[-1][-1]["answers_another"] is True and bot.YES_TOO_EARLY not in bot.web.sent()


def test_a_yes_between_two_parts_of_an_answer_is_too_early(bot, numbered):
    when_sending(bot, lambda params: numbered.write("yes") if len(bot.web.sent()) == 1 else None)
    numbered.say("a lot")
    assert numbered.said() == ["a lot"] and bot.web.sent()[-1] == bot.YES_TOO_EARLY


@pytest.mark.parametrize("ends", ["given up", "stopped"])
def test_a_yes_to_an_answer_that_was_never_shown_whole_counts_for_nothing(bot, numbered, clock, ends):
    bot.while_waiting = lambda seconds: bot.stopped_an_answer(private("stop"), ME) if ends == "stopped" else clock.__setitem__(0, clock[0] + 5000)
    troubles = [too_many(600), too_many(600)]
    when_sending(bot, lambda params: troubles.pop() if troubles and bot.web.sent() else None)
    numbered.say("a lot")
    numbered.say("yes")
    assert numbered.said() == ["a lot"] and bot.web.sent()[-1] == bot.YES_TOO_EARLY


def test_a_first_yes_is_never_too_early(bot, numbered):
    numbered.say("notes?")
    bot.handle(private("/new", 1), ME)
    bot.handle(private("yes", 2), ME)
    assert numbered.said() == ["notes?", "yes"]


@pytest.fixture
def gathering(bot, monkeypatch):
    late = []
    monkeypatch.setattr(bot.threading, "Timer", lambda seconds, finish, args: types.SimpleNamespace(start=lambda: late.append(lambda: finish(*args))), raising=False)
    return late


def picture(number, **fields):
    return private(None, number, photo=[{"file_id": f"p{number}"}], media_group_id="g", **fields)


def test_an_album_cut_off_while_it_is_gathered_is_told_once_after_the_restart(bot, gathering):
    for number in (6, 5, 7):
        bot.take_in(picture(number), ME)
    bot.unanswered.clear()
    bot.tell_about_the_restart()
    assert until_sent(bot) == [bot.RESTARTED] and len(gathering) == 1


def test_a_whole_album_is_noted_as_one_message_until_it_is_answered(bot, gathering):
    noted = []
    bot.handle = lambda message, me: until(lambda: len(waiting_places(bot)) == 1) or noted.append(waiting_places(bot))
    for number in (6, 5):
        bot.take_in(picture(number), ME)
    gathering[0]()
    until(lambda: noted and waiting_places(bot) == [])
    assert noted == [[[OWNER, 5, "", False]]]


@pytest.mark.parametrize("arriving", [(6, 5), (5, 6)])
def test_an_album_that_is_left_out_is_not_told_about_after_a_restart(bot, gathering, monkeypatch, arriving):
    monkeypatch.setattr(bot, "MOST_WAITING", 0)
    for number in arriving:
        bot.take_in(picture(number), ME)
    gathering[0]()
    assert until_sent(bot) == [bot.TOO_MANY_WAITING] and waiting_places(bot) == []


def test_an_album_in_a_group_is_noted_only_when_it_is_meant_for_arty(group, gathering):
    in_group = {"chat": {"id": GROUP, "type": "group"}}
    group.take_in(picture(5, **in_group), ME)
    assert group.unanswered == []
    group.take_in(picture(6, caption="@arty_bot look", **in_group), ME)
    assert [question[:2] for question in group.unanswered] == [[GROUP, 6]]


BAD_MARKUP = b'{"ok": false, "error_code": 400, "description": "Bad Request: can\'t parse entities"}'


def sent_with(bot, field):
    return [params.get(field) for name, params in bot.web.asked if name == "sendMessage"]


def test_an_answer_telegram_refuses_is_sent_plain(bot):
    first, second, third = answering(bot, "**Hello.**\n" + LONG_ANSWER + "\n**Bye.**")
    bot.web.troubles["sendMessage"] = [refusal(400, BAD_MARKUP)]
    in_the_line(bot, private("tell me", 5))
    assert bot.web.sent() == [bot.formatted(first)[0], first, second, bot.formatted(third)[0]]
    assert [bool(entities) for entities in sent_with(bot, "entities")] == [True, False, False, True]


def test_an_answer_telegram_refuses_plain_too_is_told_as_missing_and_the_next_one_arrives(bot):
    answering(bot, "The answer.")
    bot.web.troubles["sendMessage"] = [refusal(400, BAD_MARKUP) for _ in range(2)]
    in_the_line(bot, private("tell me", 5), private("again", 6))
    assert bot.web.sent() == ["The answer.", "The answer.", bot.ANSWER_REFUSED, "The answer."]
    assert sent_with(bot, "reply_parameters")[2]["message_id"] == 5 and (bot.waited, bot.owed) == ([], [])


def test_a_chat_that_takes_nothing_at_all_ends_the_sending(bot):
    answering(bot, "The answer.")
    bot.web.troubles["sendMessage"] = [refusal(400, BAD_MARKUP) for _ in range(9)]
    in_the_line(bot, private("tell me", 5))
    assert bot.web.sent() == ["The answer.", "The answer.", bot.ANSWER_REFUSED] and bot.owed == []


def test_each_member_is_told_once_that_twenty_wait_and_the_owner_every_time(group):
    begun, may_go_on, handled = threading.Event(), threading.Event(), []
    group.handle = lambda message, me: begun.set() or may_go_on.wait(10) and handled.append(message["message_id"])
    group.put_in_line(in_the_group(1), ME)
    assert begun.wait(10)
    for number in range(2, 61):
        group.put_in_line(in_the_group(number), ME)
    for number in (61, 62):
        group.put_in_line(in_the_group(number, **{"from": {"id": 78}}), ME)
        group.put_in_line(from_the_owner(number + 10), ME)
    until_sent(group)
    assert [answered["message_id"] for answered in sent_with(group, "reply_parameters")] == [22, 61, 71, 72]
    may_go_on.set()
    until(lambda: len(handled) == 21)
    may_go_on.clear()
    for number in range(80, 110):
        group.put_in_line(in_the_group(number), ME)
    assert until_sent(group) == [group.TOO_MANY_WAITING] * 5
    may_go_on.set()


def test_a_member_is_not_told_again_while_their_questions_still_wait(group):
    turns, handled = threading.Semaphore(0), []
    group.handle = lambda message, me: turns.acquire(timeout=10) and handled.append(message["message_id"])
    for number in range(1, 61):
        group.put_in_line(in_the_group(number), ME)
        if number > 30:
            group.put_in_line(in_the_group(number + 100), ME)
            waiting = len(handled)
            turns.release()
            until(lambda: len(handled) > waiting)
    assert until_sent(group) == [group.TOO_MANY_WAITING]
    turns.release(200)


def test_a_link_with_other_letters_still_brings_the_file_and_the_answer(bot):
    addresses, opened = [], bot.web.open

    def open_address(request, timeout=None):
        if isinstance(request, str):
            addresses.append(request.encode("ascii"))
            return Answer(b"cat")
        return Answer(b"{}") if request.full_url.endswith("/sendPhoto") else opened(request)

    bot.urllib.request.urlopen = open_address
    assert bot.send_made_files(OWNER, "Look: [\u00dcbung.png](http://home/arty-files/\u00dcbung%20a.png?x=1&y=2)") == "Look: \u00dcbung.png (sent below)"
    assert addresses == [f"{bot.BRAIN_BASE}/arty-files/%C3%9Cbung%20a.png?x=1&y=2".encode()]


@pytest.mark.parametrize("trouble", [ValueError("strange address"), http.client.IncompleteRead(b"half"), OSError("gone")])
def test_a_file_that_can_not_be_fetched_never_costs_the_answer(bot, trouble):
    bot.urllib.request.urlopen = lambda request, timeout=None: failing(trouble)
    assert bot.send_made_files(OWNER, "Look: [cat.png](http://home/arty-files/cat.png)") == "Look: [cat.png](http://home/arty-files/cat.png)"


def test_the_place_in_the_list_of_updates_is_saved_behind_the_last_one(bot, monkeypatch):
    monkeypatch.setattr(bot, "handle", lambda message, me: None)
    updates_then_end(bot, monkeypatch, polls=[[{"update_id": 7}, {"update_id": 8, "message": private("hello")}], []])
    assert bot.OFFSET_FILE.read_text() == "9" and bot.read_offset() == 9


def test_an_update_the_bot_can_not_handle_stops_neither_the_bot_nor_the_next_one(bot, monkeypatch, caplog):
    handled = queue.Queue()
    monkeypatch.setattr(bot, "handle", lambda message, me: handled.put(message["text"]))
    updates_then_end(bot, monkeypatch, {"text": "without a chat"}, private("hello"))
    assert handled.get(timeout=10) == "hello" and "handling an update failed" in caplog.text


def test_an_answer_to_a_deleted_question_is_still_taken_by_telegram(bot):
    bot.reply(GROUP, "The answer.", reply_to=5)
    assert sent_with(bot, "reply_parameters") == [{"message_id": 5, "allow_sending_without_reply": True}]
