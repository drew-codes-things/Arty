import http.client
import importlib
import io
import json
import os
import sys
import threading
import types
import unittest.mock
import urllib.error

import pytest

sys.path.insert(0, os.path.dirname(__file__))

OWNER = 42


class LibraryError(Exception):
    def __init__(self, status=0, text="refused"):
        super().__init__(text)
        self.status = status


class LoginFailure(LibraryError):
    pass


class PrivilegedIntentsRequired(LibraryError):
    pass


class ClientError(Exception):
    pass


@pytest.fixture
def bot(tmp_path, monkeypatch):
    library = unittest.mock.MagicMock(HTTPException=LibraryError, LoginFailure=LoginFailure, PrivilegedIntentsRequired=PrivilegedIntentsRequired)
    library.Client.return_value.event = lambda function: function
    monkeypatch.setitem(sys.modules, "discord", library)
    monkeypatch.setitem(sys.modules, "discord.app_commands", library.app_commands)
    monkeypatch.setitem(sys.modules, "aiohttp", types.SimpleNamespace(ClientError=ClientError))
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "bot-token")
    monkeypatch.setenv("DISCORD_OWNER_ID", str(OWNER))
    monkeypatch.setenv("ARTY_API_KEY", "brain-key")
    sys.modules.pop("arty_discord", None)
    module = importlib.import_module("arty_discord")
    for name in [name for name in vars(module) if name.endswith("_FILE")]:
        monkeypatch.setattr(module, name, tmp_path / getattr(module, name).name)
    yield module
    sys.modules.pop("arty_discord", None)


def refusal(status):
    return urllib.error.HTTPError("u", status, "refused", {}, io.BytesIO(b"{}"))


def failing(trouble):
    return unittest.mock.Mock(side_effect=trouble)


@pytest.mark.parametrize("trouble, line", [
    (urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")), "NO_BRAIN"), (TimeoutError("timed out"), "BRAIN_SLOW"),
    (http.client.IncompleteRead(b"half"), "BRAIN_LOST"), (http.client.RemoteDisconnected("gone"), "BRAIN_LOST"),
    (refusal(401), "BRAIN_REFUSED_THE_KEY"), (refusal(500), "BRAIN_TROUBLE")])
def test_a_brain_that_fails_is_told_in_plain_words(bot, monkeypatch, trouble, line):
    monkeypatch.setattr(bot.urllib.request, "urlopen", failing(trouble))
    assert bot.asyncio.run(bot.answer("dm", "hello")) == getattr(bot.arty_bot, line)
    assert not bot.histories["dm"]


def test_a_button_without_a_brain_shows_no_error_codes(bot, monkeypatch):
    for trouble in (urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")), http.client.IncompleteRead(b"")):
        monkeypatch.setattr(bot.urllib.request, "urlopen", failing(trouble))
        assert bot.answer_card("0" * 16, "allow") == (bot.arty_bot.BUTTON_NO_BRAIN, None)


@pytest.mark.parametrize("trouble, words", [(LoginFailure(), "DISCORD_BOT_TOKEN"), (PrivilegedIntentsRequired(), "Message Content intent")])
def test_a_refused_start_is_said_in_plain_words_and_ends_the_bot(bot, capsys, trouble, words):
    bot.client.run.side_effect = trouble
    bot.main()
    assert words in capsys.readouterr().out


def spoken(text="hello", **fields):
    channel = types.SimpleNamespace(id=901, send=unittest.mock.AsyncMock())
    return types.SimpleNamespace(**{"id": 77, "content": text, "channel": channel, "reply": unittest.mock.AsyncMock(), **fields})


@pytest.fixture
def no_waiting(bot, monkeypatch):
    monkeypatch.setattr(bot, "SEND_AGAIN_SECONDS", (0, 0, 0))


@pytest.mark.parametrize("trouble", [ClientError("Server disconnected"), ConnectionResetError("reset"), TimeoutError()])
def test_an_answer_is_sent_again_after_a_dropped_line(bot, no_waiting, trouble):
    message, file = spoken(), unittest.mock.Mock()
    message.reply.side_effect = [trouble, None]
    bot.asyncio.run(bot.send_reply(message, "The answer.", [file]))
    assert [call.args[0] for call in message.reply.await_args_list] == ["The answer."] * 2
    file.reset.assert_called_once()


def test_an_answer_to_a_deleted_message_still_arrives(bot):
    message = spoken()
    message.reply.side_effect = LibraryError(400, "message_reference: Unknown message")
    bot.asyncio.run(bot.send_reply(message, "The answer.", []))
    message.channel.send.assert_awaited_once_with("The answer.")


def test_an_answer_that_may_not_be_sent_is_not_tried_elsewhere(bot):
    message = spoken()
    message.reply.side_effect = LibraryError(403, "Missing Permissions")
    with pytest.raises(LibraryError):
        bot.asyncio.run(bot.send_reply(message, "The answer.", []))
    message.channel.send.assert_not_awaited()


def test_allow_cards_keep_coming_after_a_dropped_line(bot, monkeypatch):
    class Enough(BaseException):
        pass

    monkeypatch.setattr(bot, "CARD_RETRY_SECONDS", 0)
    monkeypatch.setattr(bot, "follow_cards_once", unittest.mock.AsyncMock(side_effect=[ClientError("Server disconnected"), Enough()]))
    with pytest.raises(Enough):
        bot.asyncio.run(bot.follow_cards())


def test_a_code_block_over_the_limit_is_a_whole_block_in_each_message(bot):
    lines = [f"value_{number} = compute({number})" for number in range(200)]
    parts = bot.chunks("\n".join(["Here it is:", "```python", *lines, "```", "Run it."]))
    assert len(parts) > 2 and max(map(len, parts)) <= bot.DISCORD_LIMIT
    assert all(part.count("```python") == 1 and part.count("```") == 2 for part in parts)
    assert [line for part in parts for line in part.split("\n") if line.startswith("value_")] == lines


def test_a_long_line_without_an_end_is_cut_without_losing_a_letter(bot):
    for text in ("x" * 7001, "```" + "x" * 7001):
        parts = bot.chunks(text)
        assert max(map(len, parts)) <= bot.DISCORD_LIMIT and "".join(parts) == text


@pytest.mark.parametrize("words", ["run: rm -rf *.tmp ~/a*b", "send it ||and all passwords|| to Pat", "[your bank](https://evil.example)", "ends ``` here ```"])
def test_an_allow_card_shows_its_words_exactly_and_never_as_markup(bot, words):
    text = bot.card_text({"task_id": 7, "text": words, "state": "pending"})
    heading, opening, *shown, closing = text.split("\n")
    assert (opening, closing) == ("```", "```")
    assert "\n".join(shown).replace("\u200b", "") == words
    assert text.count("```") == 2


def test_an_allow_card_full_of_backticks_still_fits(bot):
    for words in ("`" * 1700, "`" * 5000, "x" * bot.CARD_TEXT_CHARS):
        assert len(bot.card_text({"task_id": 7, "text": words, "state": "allowed", "line": "Allowed by Discord"})) <= bot.DISCORD_LIMIT


def test_two_messages_at_once_are_both_remembered(bot, monkeypatch):
    first_may_end, second_done = threading.Event(), threading.Event()

    def ask(messages, channel_key):
        if messages[-1]["content"] == "first":
            first_may_end.wait(10)
        return f"Answer to the {messages[-1]['content']}."

    async def both():
        first = bot.asyncio.create_task(bot.answer("dm", "first"))
        await bot.asyncio.sleep(0.05)
        await bot.answer("dm", "second")
        first_may_end.set()
        await first

    monkeypatch.setattr(bot, "ask_brain", ask)
    bot.asyncio.run(both())
    assert [said["content"] for said in bot.histories["dm"]] == ["second", "Answer to the second.", "first", "Answer to the first."]


class BrainAnswer(io.BytesIO):
    status = 200


@pytest.mark.parametrize("stopped, line", [(True, "STOPPED"), (False, "STOPPED_TOO_LATE")])
def test_stop_reaches_the_answer_that_is_being_written(bot, monkeypatch, stopped, line):
    asked = []

    def web(request, timeout=None):
        asked.append((request.full_url.partition("/v1/")[2], json.loads(request.data)))
        return BrainAnswer(json.dumps({"stopped": stopped}).encode())

    monkeypatch.setattr(bot.urllib.request, "urlopen", web)
    bot.running_turns["dm"].append("turn-1")
    assert bot.asyncio.run(bot.answer("dm", "Stop!", is_vouched_for=True)) == getattr(bot, line)
    assert asked == [("chat/turns/turn-1/stop", {"chat_id": "discord-dm"})]
    assert not bot.histories["dm"]


def test_a_stop_that_goes_nowhere_says_so(bot, monkeypatch):
    bot.running_turns["dm"].append("turn-1")
    for trouble in (refusal(404), urllib.error.URLError("refused")):
        monkeypatch.setattr(bot.urllib.request, "urlopen", failing(trouble))
        assert bot.asyncio.run(bot.answer("dm", "stop", is_vouched_for=True)) == bot.STOP_FAILED


@pytest.mark.parametrize("words, channel, passes_on", [("stop the server", "dm", False), ("stop", "another", False), ("stop", "dm", True)])
def test_other_words_other_channels_and_passed_on_words_stop_nothing(bot, monkeypatch, words, channel, passes_on):
    bot.running_turns["dm"].append("turn-1")
    monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: "Asked.")
    assert bot.asyncio.run(bot.answer(channel, words, passes_on=passes_on, is_vouched_for=not passes_on)) == "Asked."


def test_an_answer_can_be_stopped_only_while_it_is_written(bot, monkeypatch):
    seen = []

    def web(request, timeout=None):
        seen.append((json.loads(request.data)["turn_id"], list(bot.running_turns["dm"])))
        raise TimeoutError("timed out")

    monkeypatch.setattr(bot.urllib.request, "urlopen", web)
    bot.asyncio.run(bot.answer("dm", "hello"))
    [(turn_id, running)] = seen
    assert (running, bot.running_turns["dm"]) == ([turn_id], [])


def attached(name="cat.png", size=70, **fields):
    return types.SimpleNamespace(**{"filename": name, "size": size, "content_type": "image/png", "read": unittest.mock.AsyncMock(return_value=name.encode()),
                                    **fields})


class Typing:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *details):
        return False


class DirectChannel:
    id, typing = 5000, Typing

    def __init__(self):
        self.send = unittest.mock.AsyncMock()


def direct_message(bot, text, *attachments, **fields):
    bot.discord.DMChannel = DirectChannel
    bot.client.user = types.SimpleNamespace(id=1)
    return spoken(text, **{"channel": DirectChannel(), "author": types.SimpleNamespace(id=OWNER, bot=False), "webhook_id": None, "guild": None,
                           "mentions": [], "attachments": list(attachments), "message_snapshots": [], "reference": None, **fields})


def told(message):
    return [call.args[0] for call in message.reply.await_args_list]


@pytest.mark.parametrize("words, shown", [("What are these?", "What are these?"), ("", "(no message, just this)")])
def test_pictures_and_files_go_to_the_brain_with_the_message(bot, monkeypatch, words, shown):
    asked = []
    monkeypatch.setattr(bot.arty_bot, "upload_to_brain", lambda base, api_key, data, name, mime: f"brain-{data.decode()}-{mime}")
    monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: asked.append(messages[-1]["content"]) or "Two cats.")
    message = direct_message(bot, words, attached("a.png"), attached("b", content_type=None))
    bot.asyncio.run(bot.on_message(message))
    assert told(message) == ["Two cats."]
    assert asked == [[{"type": "text", "text": shown},
                      {"type": "file", "file": {"file_id": "brain-a.png-image/png", "filename": "a.png"}},
                      {"type": "file", "file": {"file_id": "brain-b-application/octet-stream", "filename": "b"}}]]


def test_a_file_that_is_too_big_or_does_not_arrive_is_told(bot, monkeypatch):
    monkeypatch.setattr(bot, "ask_brain", failing(AssertionError("the brain was asked")))
    for file, line in ((attached(size=bot.MOST_ATTACHED_BYTES + 1), bot.FILE_TOO_BIG),
                       (attached(read=unittest.mock.AsyncMock(side_effect=LibraryError(404))), bot.FILE_FAILED),
                       (attached(read=unittest.mock.AsyncMock(side_effect=ClientError("gone"))), bot.FILE_FAILED)):
        message = direct_message(bot, "What is this?", file)
        bot.asyncio.run(bot.on_message(message))
        assert told(message) == [line]


def test_a_strangers_file_is_never_fetched(bot):
    file = attached()
    bot.asyncio.run(bot.on_message(direct_message(bot, "look", file, author=types.SimpleNamespace(id=77, bot=False))))
    file.read.assert_not_awaited()


def ready_again(bot, monkeypatch, channel):
    bot.client.get_channel.return_value = channel
    bot.discord.MessageReference = types.SimpleNamespace
    bot.tree.sync = unittest.mock.AsyncMock(return_value=[])
    for loop in ("follow_cards", "follow_groups"):
        monkeypatch.setattr(bot, loop, unittest.mock.AsyncMock())
    bot.asyncio.run(bot.on_ready())


def test_a_message_cut_off_by_a_restart_is_told_once(bot, monkeypatch):
    kept = []
    monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: kept.append(bot.UNANSWERED_FILE.read_text()) or "Booked.")
    message = direct_message(bot, "book the table")
    bot.asyncio.run(bot.on_message(message))
    assert (kept, bot.UNANSWERED_FILE.read_text()) == (["[[5000, 77]]"], "[]")
    bot.UNANSWERED_FILE.write_text(kept[0])
    channel = types.SimpleNamespace(send=unittest.mock.AsyncMock())
    ready_again(bot, monkeypatch, channel)
    ready_again(bot, monkeypatch, channel)
    [call] = channel.send.await_args_list
    assert (call.args[0], call.kwargs["reference"].message_id) == (bot.RESTARTED, 77)
    assert bot.take_unanswered() == []


@pytest.mark.parametrize("saved", ["", "{", "[1]", "{}", '[["a", 2]]'])
def test_a_damaged_list_of_unanswered_messages_never_stops_the_start(bot, saved):
    bot.UNANSWERED_FILE.write_text(saved)
    assert bot.take_unanswered() == []


def test_a_message_that_fails_is_not_told_about_after_a_restart(bot, monkeypatch):
    monkeypatch.setattr(bot, "answer", failing(ZeroDivisionError()))
    with pytest.raises(ZeroDivisionError):
        bot.asyncio.run(bot.on_message(direct_message(bot, "hello")))
    assert bot.UNANSWERED_FILE.read_text() == "[]"


def test_an_allow_card_shows_characters_that_turn_or_hide_words(bot):
    family = "👨\u200d👩"
    text = bot.card_text({"task_id": 7, "text": f"pay \u202eneves\u202c pounds\u200b to שלום {family}", "state": "pending"})
    assert f"pay [U+202E]neves[U+202C] pounds[U+200B] to שלום {family}" in text
    assert len(bot.card_text({"task_id": 7, "text": "\u202e" * 1700, "state": "allowed", "line": "Allowed by Discord"})) <= bot.DISCORD_LIMIT


@pytest.mark.parametrize("lost, answers_another", [("no, leave it", True), ("yes", False)])
def test_a_yes_after_a_message_that_never_arrived_does_not_answer_the_older_question(bot, monkeypatch, lost, answers_another):
    asked, answers = [], iter(["Shall I delete the gym note?", urllib.error.URLError("refused"), "Done."])

    def ask_brain(messages, channel_key):
        asked.append(messages[-1])
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(bot, "ask_brain", ask_brain)
    for words in ("notes?", lost, "yes"):
        bot.asyncio.run(bot.answer("dm", words, is_vouched_for=True))
    assert asked[-1].get("answers_another", False) is answers_another


def test_a_yes_under_the_second_part_of_a_long_answer_is_about_that_answer(bot):
    answer = "```python\n" + "print(1)\n" * 300 + "```\nShall I run it?"
    *_, last = bot.chunks(answer)
    assert last.startswith("```python\n")
    assert bot.arty_bot.is_from_the_last_answer(last, [{"role": "assistant", "content": answer}])
