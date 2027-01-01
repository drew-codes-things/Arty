import asyncio
import concurrent.futures
import errno
import http.client
import importlib
import io
import json
import logging
import os
import random
import sys
import threading
import time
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


SENT = types.SimpleNamespace(id=0)


def spoken(text="hello", **fields):
    channel = types.SimpleNamespace(id=901, send=unittest.mock.AsyncMock(return_value=SENT))
    return types.SimpleNamespace(**{"id": 77, "content": text, "channel": channel, "reply": unittest.mock.AsyncMock(return_value=SENT), "type": "MessageType.default", **fields})


@pytest.fixture
def no_waiting(bot, monkeypatch):
    monkeypatch.setattr(bot, "SEND_AGAIN_SECONDS", (0, 0, 0))
    monkeypatch.setattr(bot, "ANSWER_WAIT_SECONDS", 0, raising=False)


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
        self.send = unittest.mock.AsyncMock(return_value=SENT)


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
    assert (kept, bot.UNANSWERED_FILE.read_text()) == (['[[5000, 77, "", false]]'], "[]")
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
        assert all(part.strip() and len(part) <= bot.DISCORD_LIMIT for part in parts)
        assert len(parts) <= 2 + len(text) // (bot.DISCORD_LIMIT // 2 - 100)
        assert appears_in_order(without_spaces_and_fences(text), "".join(parts))


def test_a_very_long_text_is_cut_in_as_many_rounds_as_it_has_parts(bot):
    line = "word " * 30 + "\n"
    for count in (1000, 8000):
        assert len(bot.chunks(line * count)) <= 1 + 1.1 * len(line) * count / bot.DISCORD_LIMIT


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
    owner = types.SimpleNamespace(send=unittest.mock.AsyncMock())
    bot.asyncio.run(bot.show_card(card, {}, owner))
    text, answers = owner.send.await_args.args[0], [call.kwargs["custom_id"].rpartition(":")[2] for call in bot.discord.ui.Button.call_args_list]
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
                 "the group of another channel": '[[5, 6, "discord:1.7", false]]', "no group at all": '[[5, 6, null, false]]',
                 "no word on group memory": '[[5, 6, "", 1]]', "cut off": "[[5, 6]", "no text": b"\xff\xfe\x00"}


@pytest.mark.parametrize("saved", DAMAGED_LISTS.values(), ids=DAMAGED_LISTS)
def test_a_damaged_list_is_dropped_whole_with_one_line_in_the_log(bot, caplog, saved):
    bot.UNANSWERED_FILE.write_bytes(saved if isinstance(saved, bytes) else saved.encode())
    assert bot.take_unanswered() == []
    assert len(caplog.records) == 1 and bot.UNANSWERED_FILE.name in caplog.text
    assert not bot.UNANSWERED_FILE.exists()


def test_other_damaged_files_never_stop_the_bot(bot):
    for damaged in ("[" * 200000, "[[1e999, 1]]"):
        bot.CARDS_FILE.write_text(damaged)
        bot.GROUP_CHECKS_FILE.write_text(damaged)
        assert (bot.load_sent_cards(), bot.groups_without_an_answer()) == ({"last": 0, "sent": {}}, {})


def test_a_message_before_ready_does_not_overwrite_the_list_of_the_last_run(bot, monkeypatch):
    bot.UNANSWERED_FILE.write_text('[[5000, 11, "", false], [5000, 12, "", false]]')
    channel, kept = types.SimpleNamespace(send=unittest.mock.AsyncMock()), []

    async def ready_while_asked(*asked, **more):
        kept.append(json.loads(bot.UNANSWERED_FILE.read_text()))
        bot.client.get_channel.return_value = channel
        bot.discord.MessageReference = types.SimpleNamespace
        bot.tree.sync = unittest.mock.AsyncMock(return_value=[])
        await bot.on_ready()
        kept.append(json.loads(bot.UNANSWERED_FILE.read_text()))
        return "Booked."

    for loop in ("follow_cards", "follow_groups"):
        monkeypatch.setattr(bot, loop, unittest.mock.AsyncMock())
    monkeypatch.setattr(bot, "answer", ready_while_asked)
    bot.asyncio.run(bot.on_message(direct_message(bot, "book the table")))
    assert kept == [[[5000, 11, "", False], [5000, 12, "", False], [5000, 77, "", False]], [[5000, 77, "", False]]]
    assert [call.kwargs["reference"].message_id for call in channel.send.await_args_list] == [11, 12]
    assert json.loads(bot.UNANSWERED_FILE.read_text()) == []


def test_a_message_answered_before_ready_leaves_the_list_of_the_last_run(bot, monkeypatch):
    bot.UNANSWERED_FILE.write_text('[[5000, 11, "", false]]')
    monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: "Hi.")
    bot.asyncio.run(bot.on_message(direct_message(bot, "hello")))
    assert bot.take_unanswered() == [[5000, 11, "", False]]


@pytest.mark.parametrize("trouble", [OSError("down"), 500])
def test_a_stop_that_fails_does_not_skip_the_other_answers(bot, monkeypatch, trouble):
    asked = []

    def brain(method, path, body):
        asked.append(path.split("/")[4])
        if asked == ["turn-1"] and trouble != 500:
            raise trouble
        return (500 if asked == ["turn-1"] else 200), {"stopped": True}

    monkeypatch.setattr(bot, "brain_call", brain)
    bot.running_turns["dm"].extend(["turn-1", "turn-2", "turn-3"])
    assert bot.stop_turns("dm") == bot.STOP_FAILED
    assert asked == ["turn-1", "turn-2", "turn-3"]


@pytest.mark.parametrize("passes_on", [False, True])
def test_only_the_owners_own_stop_ends_an_upload(bot, monkeypatch, passes_on):
    asked, vouched = [], []
    monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: vouched.append(messages[-1]) or asked.append(messages[-1]["content"]) or "Asked.")
    monkeypatch.setattr(bot.arty_bot, "upload_to_brain", lambda *upload: "f1")

    async def both():
        begun, may_end = bot.asyncio.Event(), bot.asyncio.Event()

        async def read():
            begun.set()
            await may_end.wait()
            return b"cat"

        first = bot.asyncio.create_task(bot.answer_with_files("dm", "What is this?", [attached(read=read)]))
        await bot.asyncio.wait_for(begun.wait(), 10)
        second = await bot.answer("dm", "stop", passes_on=passes_on, is_vouched_for=not passes_on)
        may_end.set()
        return await first, second

    assert bot.asyncio.run(both()) == (("Asked.", "Asked.") if passes_on else (bot.STOPPED, bot.STOPPED))
    assert len(asked) == (2 if passes_on else 0) and not bot.uploads["dm"]
    bot.asyncio.run(bot.answer("dm", "yes", is_vouched_for=True))
    assert vouched[-1].get("answers_another", False) is not passes_on


def test_a_yes_after_a_file_that_never_arrived_does_not_answer_the_older_question(bot, monkeypatch):
    asked = []
    monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: asked.append(messages[-1]) or "Done.")
    broken = attached(read=unittest.mock.AsyncMock(side_effect=OSError("gone")))
    assert bot.asyncio.run(bot.answer_with_files("dm", "no, leave it", [broken])) == bot.FILE_FAILED
    bot.asyncio.run(bot.answer("dm", "yes", is_vouched_for=True))
    assert [message["answers_another"] for message in asked] == [True]


WEBHOOK = "https://discord.com/api/v10/webhooks/123/aW50ZXJhY3Rpb24/messages/@original"


@pytest.mark.parametrize("call", ["ask_brain", "upload_to_brain", "brain_call", "reply", "send", "read", "get_channel", "fetch_user", "sync", "edit"])
def test_no_token_reaches_a_log_or_a_chat_whichever_call_breaks(bot, no_waiting, monkeypatch, caplog, capfd, call):
    said = []

    async def step():
        message = direct_message(bot, "look", attached())
        bot.running_turns["channel-5000"].append("turn-1")
        channel = types.SimpleNamespace(send=unittest.mock.AsyncMock())
        bot.client.get_channel = unittest.mock.Mock(return_value=channel)
        bot.client.fetch_user = unittest.mock.AsyncMock()
        bot.client.user.edit = unittest.mock.AsyncMock()
        bot.tree.sync = unittest.mock.AsyncMock(return_value=[])
        breaking = {"reply": (message, "reply"), "send": (channel, "send"), "read": (message.attachments[0], "read"), "get_channel": (bot.client, "get_channel"),
                    "fetch_user": (bot.client, "fetch_user"), "sync": (bot.tree, "sync"), "edit": (bot.client.user, "edit"),
                    "upload_to_brain": (bot.arty_bot, "upload_to_brain")}
        for trouble in (OSError, ClientError, ValueError, lambda text: LibraryError(400, text)):
            place, name = breaking.get(call, (bot, call))
            monkeypatch.setattr(place, name, failing(trouble(f"{WEBHOOK} Bot {bot.TOKEN}")))
            bot.UNANSWERED_FILE.write_text('[[5000, 11, "", false]]')
            bot.following_cards.clear()
            for part in (bot.on_message(message), bot.on_ready(), bot.follow_cards_once({"last": 0, "sent": {}}), bot.stop_everything("channel-5000")):
                try:
                    await part
                except Exception:
                    logging.getLogger("discord.client").exception("Ignoring exception in %s", call)
            said.extend(str(sent) for sent in (message.reply.mock_calls, channel.send.mock_calls))

    monkeypatch.setattr(bot, "AVATAR_FILE", bot.UNANSWERED_FILE)
    monkeypatch.setattr(bot, "AVATAR_STAMP", bot.UNANSWERED_FILE.with_name("stamp"))
    monkeypatch.setattr(bot.urllib.request, "urlopen", failing(urllib.error.URLError(f"{WEBHOOK} {bot.TOKEN}")))
    for loop in ("follow_cards", "follow_groups"):
        monkeypatch.setattr(bot, loop, unittest.mock.AsyncMock())
    bot.asyncio.run(step())
    everything = "".join([caplog.text, *capfd.readouterr(), *said])
    assert bot.TOKEN not in everything and "aW50ZXJhY3Rpb24" not in everything
    assert "[token]" in everything


def test_a_reconnect_starts_nothing_twice_and_tells_nothing_of_a_message_being_answered(bot, monkeypatch):
    channel = types.SimpleNamespace(send=unittest.mock.AsyncMock())
    ready_again(bot, monkeypatch, channel)
    followers = [bot.follow_cards, bot.follow_groups]
    bot.unanswered.append([5000, 77, "", False])
    bot.UNANSWERED_FILE.write_text('[[5000, 77, "", false]]')
    bot.asyncio.run(bot.on_ready())
    assert [follower.call_count for follower in followers] == [1, 1]
    channel.send.assert_not_awaited()
    assert bot.UNANSWERED_FILE.read_text() == '[[5000, 77, "", false]]'


FIRST, MIDDLE, LAST = "MTIzNDU2Nzg5", "GabcdE", "secret-signature_x"


@pytest.mark.parametrize("shape", ["{0}.{1}.{2}", "{0}%2E{1}%2e{2}", "{0}%252E{1}%252E{2}", "{1}.{2}", "{0}.{1}"])
def test_the_token_is_hidden_in_every_form(bot, monkeypatch, caplog, shape):
    monkeypatch.setattr(bot, "TOKEN", f"{FIRST}.{MIDDLE}.{LAST}")
    logging.getLogger("some.library").warning(f"asked {shape.format(FIRST, MIDDLE, LAST)} in vain")
    assert "[token]" in caplog.text and "in vain" in caplog.text
    assert not [part for part in (FIRST, MIDDLE, LAST) if part in caplog.text]


@pytest.mark.parametrize("damaged", [5, None, [], [5000], [5000, 99, 1], ["5000", 99], [True, 99], {"5000": 99}])
def test_a_damaged_entry_of_a_sent_card_is_dropped_and_named_in_the_log(bot, caplog, damaged):
    good, bad = "0123456789abcdef", "1123456789abcdef"
    bot.CARDS_FILE.write_text(json.dumps({"last": 3, "sent": {good: [5000, 99], bad: damaged}}))
    state = bot.load_sent_cards()
    bot.asyncio.run(bot.show_card({"id": bad, "kind": "task", "task_id": 7, "text": "restart", "state": "allowed"}, state["sent"], None))
    assert state == {"last": 3, "sent": {good: [5000, 99]}}
    assert len(caplog.records) == 1 and bad in caplog.text and bot.CARDS_FILE.name in caplog.text


FIRST_CARD, SECOND_CARD = ({"id": f"{number}123456789abcdef", "kind": "task", "task_id": number, "text": f"restart {number}", "state": "pending"} for number in (1, 2))


def follow_cards(bot, monkeypatch, state, owner, *cards):
    monkeypatch.setattr(bot, "brain_call", lambda *asked, **more: (200, {"cards": list(cards), "last": 9}))
    bot.client.fetch_user = unittest.mock.AsyncMock(return_value=owner)
    try:
        bot.asyncio.run(bot.follow_cards_once(state))
    except bot.LINE_ERRORS as error:
        return error


def owner_who_gets(*outcomes):
    return types.SimpleNamespace(send=unittest.mock.AsyncMock(side_effect=outcomes))


CARD_MESSAGE = types.SimpleNamespace(id=99, channel=types.SimpleNamespace(id=5000))


def test_a_card_sent_before_a_dropped_line_is_not_sent_twice_after_a_restart(bot, monkeypatch):
    owner = owner_who_gets(CARD_MESSAGE, ClientError("gone"), CARD_MESSAGE)
    assert follow_cards(bot, monkeypatch, bot.load_sent_cards(), owner, FIRST_CARD, SECOND_CARD)
    assert follow_cards(bot, monkeypatch, bot.load_sent_cards(), owner, FIRST_CARD, SECOND_CARD) is None
    assert [call.args[0].split("\n")[-1] for call in owner.send.await_args_list] == ["restart 1", "restart 2", "restart 2"]


def test_a_card_answered_elsewhere_is_closed_later_when_the_line_drops(bot, monkeypatch):
    bot.CARDS_FILE.write_text(json.dumps({"last": 3, "sent": {FIRST_CARD["id"]: [5000, 99]}}))
    state = bot.load_sent_cards()
    message = types.SimpleNamespace(edit=unittest.mock.AsyncMock(side_effect=[ClientError("gone"), None]))
    bot.client.get_channel.return_value = types.SimpleNamespace(fetch_message=unittest.mock.AsyncMock(return_value=message))
    closed = {**FIRST_CARD, "state": "allowed", "line": "Allowed by the app"}
    assert follow_cards(bot, monkeypatch, state, None, closed)
    assert follow_cards(bot, monkeypatch, state, None, closed) is None
    assert message.edit.await_count == 2 and bot.load_sent_cards() == {"last": 9, "sent": {}}


def test_a_card_discord_does_not_take_is_told_in_a_short_message_and_the_others_arrive(bot, monkeypatch, caplog):
    owner = owner_who_gets(LibraryError(500), None, CARD_MESSAGE)
    assert follow_cards(bot, monkeypatch, bot.load_sent_cards(), owner, FIRST_CARD, SECOND_CARD) is None
    assert [call.args[0].split("\n")[-1] for call in owner.send.await_args_list] == ["restart 1", bot.CARD_GIVEN_UP.format(task=1), "restart 2"]
    assert bot.load_sent_cards() == {"last": 9, "sent": {SECOND_CARD["id"]: [5000, 99]}} and "Allow card" in caplog.text


def test_a_card_that_can_not_be_closed_leaves_the_list_without_a_message(bot, monkeypatch, caplog):
    bot.CARDS_FILE.write_text(json.dumps({"last": 3, "sent": {FIRST_CARD["id"]: [5000, 99]}}))
    bot.client.get_channel.return_value = types.SimpleNamespace(fetch_message=unittest.mock.AsyncMock(side_effect=LibraryError(500)))
    owner = owner_who_gets()
    assert follow_cards(bot, monkeypatch, bot.load_sent_cards(), owner, {**FIRST_CARD, "state": "allowed", "line": "Allowed by the app"}) is None
    owner.send.assert_not_awaited()
    assert bot.load_sent_cards() == {"last": 9, "sent": {}} and "Allow card" in caplog.text


THREE_PARTS = "\n".join(f"line {number} " + "x" * 90 for number in range(50))


def stopped_during(bot, monkeypatch, place, words="stop", **stop_fields):
    asked = []
    monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: asked.append(messages[-1]["content"]) or THREE_PARTS)

    async def both():
        waits, may_go_on = bot.asyncio.Event(), bot.asyncio.Event()

        async def wait(*sent, **more):
            waits.set()
            await may_go_on.wait()

        question, stop = direct_message(bot, "tell me all"), direct_message(bot, words, id=78, **stop_fields)
        (question if place == "reply" else question.channel).__dict__[place] = unittest.mock.AsyncMock(side_effect=wait)
        first = bot.asyncio.create_task(bot.on_message(question))
        await bot.asyncio.wait_for(waits.wait(), 10)
        await bot.on_message(stop)
        may_go_on.set()
        await first
        return question, stop

    question, stop = bot.asyncio.run(both())
    return asked, told(question) + [call.args[0] for call in question.channel.send.await_args_list], told(stop)


@pytest.mark.parametrize("place, count", [("reply", 1), ("send", 2)])
def test_a_stop_while_the_finished_answer_goes_out_ends_the_sending(bot, monkeypatch, place, count):
    parts = bot.chunks(THREE_PARTS)
    asked, sent, answer = stopped_during(bot, monkeypatch, place)
    assert (asked, sent, answer) == (["tell me all"], parts[:count], [bot.STOPPED])
    assert len(parts) == 3 and not any(bot.going_out.values()) and bot.unanswered == []


def test_a_forwarded_stop_or_other_words_let_the_answer_go_out(bot, monkeypatch):
    for words, more in (("stop", {"message_snapshots": [object()]}), ("stop the server", {})):
        asked, sent, _ = stopped_during(bot, monkeypatch, "reply", words, **more)
        assert (asked, sent) == (["tell me all", words], bot.chunks(THREE_PARTS))


def test_a_stop_ends_an_answer_to_a_command_that_goes_out(bot):
    async def both():
        waits = bot.asyncio.Event()

        async def send(*sent, **more):
            waits.set()
            await bot.asyncio.sleep(10)

        first = bot.asyncio.create_task(bot.send_unless_stopped("channel-5000", send("one")))
        await bot.asyncio.wait_for(waits.wait(), 10)
        line = await bot.answer("channel-5000", "stop", is_vouched_for=True)
        await first
        return line

    assert bot.asyncio.run(both()) == bot.STOPPED


@pytest.fixture
def naps(bot, monkeypatch):
    now, slept, sleep = [1000.0], [], bot.asyncio.sleep

    async def nap(seconds):
        slept.append(seconds)
        now[0] += seconds
        await sleep(0)

    monkeypatch.setattr(bot, "SEND_AGAIN_SECONDS", ())
    monkeypatch.setattr(bot, "asyncio", types.SimpleNamespace(**{**vars(bot.asyncio), "sleep": nap}))
    monkeypatch.setattr(bot, "time", types.SimpleNamespace(time=lambda: now[0], monotonic=lambda: now[0]))
    monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: THREE_PARTS)
    return slept


def owed_on_disk(bot):
    return json.loads(bot.OWED_FILE.read_text())


@pytest.mark.parametrize("trouble", [LibraryError(429), LibraryError(503), ClientError("gone")])
def test_the_rest_of_a_long_answer_goes_on_at_the_missing_part(bot, naps, trouble):
    first, second, third = bot.chunks(THREE_PARTS)
    message, counted = direct_message(bot, "tell me all"), []
    outcomes = [trouble, trouble, None, None]

    async def send(*sent, **more):
        counted.append(json.loads(bot.UNANSWERED_FILE.read_text()))
        if outcome := outcomes.pop(0):
            raise outcome

    message.channel.send.side_effect = send
    bot.asyncio.run(bot.on_message(message))
    assert told(message) == [first]
    assert [call.args[0] for call in message.channel.send.await_args_list] == [second] * 3 + [third]
    assert naps == [5, 10] and counted == [[[5000, 77, "", False]]] * 4
    assert owed_on_disk(bot) == [] and bot.unanswered == []


def after_a_restart(bot, monkeypatch, outcomes=None):
    bot.owed.clear()
    bot.unanswered.clear()
    bot.following_cards.clear()
    bot.main()
    question = spoken(reply=unittest.mock.AsyncMock(side_effect=outcomes))
    channel = types.SimpleNamespace(send=question.channel.send, get_partial_message=unittest.mock.Mock(return_value=question))
    bot.client.get_channel = unittest.mock.Mock(return_value=channel)
    bot.discord.MessageReference = types.SimpleNamespace
    bot.tree.sync = unittest.mock.AsyncMock(return_value=[])
    for loop in ("follow_cards", "follow_groups"):
        monkeypatch.setattr(bot, loop, unittest.mock.AsyncMock())

    async def start():
        await bot.on_ready()
        while bot.going_on:
            await bot.asyncio.gather(*bot.going_on)
            await asyncio.sleep(0)

    bot.asyncio.run(start())
    return told(question), [call.args[0] for call in question.channel.send.await_args_list]


def test_a_restart_goes_on_at_the_missing_part_once_and_tells_of_no_restart(bot, naps, monkeypatch):
    first, second, third = bot.chunks(THREE_PARTS)
    message, kept = direct_message(bot, "tell me all"), []

    async def send(*sent, **more):
        kept.append((bot.OWED_FILE.read_text(), bot.UNANSWERED_FILE.read_text()))

    message.channel.send.side_effect = send
    bot.asyncio.run(bot.on_message(message))
    bot.OWED_FILE.write_text(kept[0][0])
    bot.UNANSWERED_FILE.write_text(kept[0][1])
    assert after_a_restart(bot, monkeypatch) == ([], [second, third])
    assert after_a_restart(bot, monkeypatch) == ([], [])


def test_an_answer_given_up_after_an_hour_is_told_in_one_line_as_soon_as_sending_works(bot, naps, caplog):
    message = direct_message(bot, "tell me all")
    blocked = 1000 + 5000

    async def reply(*sent, **more):
        if bot.time.monotonic() < blocked:
            raise LibraryError(429)

    message.reply.side_effect = reply
    bot.client.get_channel.return_value = types.SimpleNamespace(get_partial_message=lambda number: message)

    async def until_told():
        await bot.on_message(message)
        while bot.going_on:
            await bot.asyncio.gather(*bot.going_on)
            await asyncio.sleep(0)

    bot.asyncio.run(until_told())
    lines = told(message)
    assert lines[-1] == bot.ANSWER_GIVEN_UP and set(lines) == {bot.chunks(THREE_PARTS)[0], bot.ANSWER_GIVEN_UP}
    assert sum(naps[:lines.index(bot.ANSWER_GIVEN_UP) - 1]) == 3600
    assert caplog.text.count("gave up on sending an answer") == 1 and owed_on_disk(bot) == []
    message.channel.send.assert_not_awaited()


def test_files_of_an_owed_answer_are_fetched_again_after_a_restart(bot, naps, monkeypatch):
    link = "[cat.png](http://home/arty-files/cat.png)"
    bot.OWED_FILE.write_text(json.dumps([{**GOOD_ANSWER, "files_from": link}]))
    fetched = []
    monkeypatch.setattr(bot, "fetch_made_files", lambda reply: fetched.append(reply) or ("(attached)", [("cat.png", b"cat")]))
    assert after_a_restart(bot, monkeypatch) == ([], ["two"])
    assert fetched == [link]


def test_a_stop_leaves_nothing_of_the_answer_on_the_disk(bot, monkeypatch):
    stopped_during(bot, monkeypatch, "send")
    assert owed_on_disk(bot) == [] and bot.owed == []


def test_an_answer_discord_refuses_is_not_kept(bot, naps):
    message = direct_message(bot, "tell me all")
    message.reply.side_effect = LibraryError(403)
    with pytest.raises(LibraryError):
        bot.asyncio.run(bot.on_message(message))
    assert (owed_on_disk(bot), naps) == ([], [])


GOOD_ANSWER = {"channel": 5000, "message": 77, "parts": ["two"], "files_from": None, "is_begun": True, "is_note": False,
               "group": "", "had_memory": False, "closings": 0, "from_owner": True, "finished": time.time()}


@pytest.mark.parametrize("saved, sent", [("{", []), ("[" * 200000, []), ("{}", []), ("[5]", []), (json.dumps([{**GOOD_ANSWER, "parts": []}]), []),
                                         (json.dumps([{**GOOD_ANSWER, "parts": [1]}, GOOD_ANSWER, {**GOOD_ANSWER, "channel": "5"}]), ["two"])],
                         ids=["cut off", "deep nesting", "no list", "a number", "no parts", "one good answer"])
def test_a_damaged_list_of_owed_answers_keeps_what_can_be_read(bot, monkeypatch, caplog, saved, sent):
    bot.OWED_FILE.write_text(saved)
    assert after_a_restart(bot, monkeypatch) == ([], sent)
    assert [record.getMessage() for record in caplog.records if bot.OWED_FILE.name in record.getMessage()] and owed_on_disk(bot) == []


def test_a_message_before_ready_keeps_the_owed_answers_of_the_last_run(bot, naps):
    bot.cut_off_answers.append(GOOD_ANSWER)
    bot.asyncio.run(bot.on_message(direct_message(bot, "hello")))
    assert owed_on_disk(bot) == [GOOD_ANSWER]


def test_only_the_bot_itself_can_read_the_answers_it_keeps(bot):
    bot.save_owed()
    assert bot.OWED_FILE.stat().st_mode & 0o077 == 0


def full_disk(*asked, **more):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_a_full_disk_never_stops_the_cards_and_is_logged_once(bot, monkeypatch, caplog):
    state, owner = bot.load_sent_cards(), owner_who_gets(CARD_MESSAGE, CARD_MESSAGE)
    with monkeypatch.context() as disk:
        disk.setattr(os, "replace", full_disk)
        for _ in range(2):
            assert follow_cards(bot, monkeypatch, state, owner, FIRST_CARD, SECOND_CARD) is None
    assert [call.args[0].split("\n")[-1] for call in owner.send.await_args_list] == ["restart 1", "restart 2"]
    assert caplog.text.count(bot.CARDS_FILE.name) == 1 and "No space left" in caplog.text
    bot.write_notes_again()
    assert bot.load_sent_cards() == {"last": 9, "sent": {card["id"]: [5000, 99] for card in (FIRST_CARD, SECOND_CARD)}}
    assert not bot.unwritten


def test_notes_are_written_again_while_the_cards_are_followed(bot, monkeypatch):
    class Enough(BaseException):
        pass

    bot.owed.append(GOOD_ANSWER)
    with monkeypatch.context() as disk:
        disk.setattr(os, "replace", full_disk)
        bot.save_owed()
    monkeypatch.setattr(bot, "follow_cards_once", unittest.mock.AsyncMock(side_effect=Enough()))
    with pytest.raises(Enough):
        bot.asyncio.run(bot.follow_cards())
    assert owed_on_disk(bot) == [GOOD_ANSWER]


def test_an_answered_message_is_not_taken_for_one_of_the_last_run_when_the_disk_is_full(bot, monkeypatch):
    first, second = direct_message(bot, "one"), direct_message(bot, "two", id=78)
    bot.note_unanswered(first, is_waiting=True)
    with monkeypatch.context() as disk:
        disk.setattr(os, "replace", full_disk)
        bot.note_unanswered(first, is_waiting=False)
    bot.note_unanswered(second, is_waiting=True)
    assert json.loads(bot.UNANSWERED_FILE.read_text()) == [[5000, 78, "", False]]


def test_a_full_disk_never_stops_the_start(bot, monkeypatch, tmp_path):
    bot.UNANSWERED_FILE.write_text('[[5000, 77, "", false]]')
    bot.AVATAR_FILE.write_bytes(b"a picture")
    monkeypatch.setattr(bot, "AVATAR_STAMP", tmp_path / "stamp")
    bot.client.user.edit = unittest.mock.AsyncMock()
    monkeypatch.setattr(os, "replace", full_disk)
    monkeypatch.setattr(type(bot.UNANSWERED_FILE), "unlink", full_disk)
    monkeypatch.setattr(type(bot.UNANSWERED_FILE), "write_text", full_disk)
    channel = types.SimpleNamespace(send=unittest.mock.AsyncMock())
    ready_again(bot, monkeypatch, channel)
    ready_again(bot, monkeypatch, channel)
    assert [call.args[0] for call in channel.send.await_args_list] == [bot.RESTARTED]
    assert (len(bot.following_cards), bot.client.user.edit.await_count, bot.take_unanswered()) == (2, 1, [])


def test_a_group_counts_the_days_without_an_answer_in_memory_when_the_disk_is_full(bot, monkeypatch):
    monkeypatch.setattr(os, "replace", full_disk)
    monkeypatch.setattr(bot, "time", types.SimpleNamespace(time=iter([1000, 1600]).__next__))
    assert [bot.seconds_without_an_answer(5, has_answer=False) for _ in range(2)] == [0, 600]


def test_a_note_is_written_through_no_link_and_leaves_no_other_file(bot, monkeypatch, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text("untouched")
    for name in (bot.OWED_FILE, bot.GROUP_CHECKS_FILE):
        name.with_name(name.name + ".tmp").symlink_to(elsewhere)
    before, pending = set(tmp_path.iterdir()), []
    replace = os.replace
    monkeypatch.setattr(os, "replace", lambda source, target: pending.append((str(source), os.stat(source).st_mode & 0o777)) or replace(source, target))
    for _ in range(2):
        bot.save_owed()
    bot.save_groups_without_an_answer({"5": 1.0})
    assert elsewhere.read_text() == "untouched"
    assert len({name for name, _ in pending}) == 3 and {mode for _, mode in pending} == {0o600}
    assert set(tmp_path.iterdir()) - before == {bot.OWED_FILE, bot.GROUP_CHECKS_FILE}
    monkeypatch.setattr(os, "replace", full_disk)
    bot.save_owed()
    assert set(tmp_path.iterdir()) - before == {bot.OWED_FILE, bot.GROUP_CHECKS_FILE}


def test_a_temporary_file_left_by_a_crash_is_removed_at_the_start(bot):
    left = bot.OWED_FILE.with_name(f"{bot.OWED_FILE.name}.abc.tmp")
    left.write_text("an old answer")
    bot.main()
    assert not left.exists()


def cannot(monkeypatch, *names):
    for name in names:
        monkeypatch.setattr(os, name, full_disk)


def owe(bot, **fields):
    bot.owed.append({**GOOD_ANSWER, **fields})
    bot.save_owed()
    return bot.owed[-1]


def test_a_stopped_answer_leaves_a_full_disk_at_once(bot, monkeypatch):
    stopped = owe(bot)
    cannot(monkeypatch, "replace")
    bot.change_owed(stopped, parts=[])
    assert not bot.OWED_FILE.exists()


def test_an_answer_that_joins_the_others_on_a_full_disk_leaves_their_file_alone(bot, monkeypatch):
    owe(bot)
    cannot(monkeypatch, "replace")
    owe(bot, message=78)
    assert owed_on_disk(bot) == [GOOD_ANSWER]


def test_a_stopped_answer_that_can_not_leave_the_disk_goes_before_the_next_answer_is_sent(bot, monkeypatch):
    stopped = owe(bot)
    with monkeypatch.context() as disk:
        cannot(disk, "replace", "unlink")
        disk.setattr(type(bot.OWED_FILE), "unlink", full_disk)
        bot.change_owed(stopped, parts=[])
        assert bot.OWED_FILE.exists()
        waiting = owe(bot, parts=["next"])
    cannot(monkeypatch, "replace")
    message, there = spoken(), []
    message.channel.send.side_effect = lambda *sent, **more: there.append(bot.OWED_FILE.exists())
    bot.asyncio.run(bot.send_the_rest(waiting, [], message))
    assert (message.channel.send.await_args.args, there) == (("next",), [False])


@pytest.mark.parametrize("seconds, is_lost", [(3500, False), (3700, True)])
def test_an_answer_older_than_an_hour_is_told_as_lost_once_after_a_restart(bot, naps, monkeypatch, seconds, is_lost):
    link = "[cat.png](http://home/arty-files/cat.png)"
    bot.OWED_FILE.write_text(json.dumps([{**GOOD_ANSWER, "files_from": link if is_lost else None, "finished": 1000.0 - seconds}]))
    assert after_a_restart(bot, monkeypatch) == (([bot.ANSWER_LOST], []) if is_lost else ([], ["two"]))
    assert after_a_restart(bot, monkeypatch) == ([], [])


def test_the_hour_of_an_answer_goes_on_over_a_restart(bot, naps, monkeypatch):
    bot.OWED_FILE.write_text(json.dumps([{**GOOD_ANSWER, "is_begun": False, "finished": 1000.0 - 3000}]))

    def outcomes():
        while bot.time.monotonic() < 1600:
            yield LibraryError(429)
        yield None

    assert after_a_restart(bot, monkeypatch, outcomes()) == (["two"] * (len(naps) + 1), [])
    assert sum(naps) == 600


def test_a_finished_answer_is_kept_with_its_time(bot, naps):
    message, kept = direct_message(bot, "hello"), []
    message.reply.side_effect = lambda *sent, **more: kept.append(owed_on_disk(bot)[0]["finished"])
    bot.asyncio.run(bot.on_message(message))
    assert kept == [1000]


@pytest.mark.parametrize("finished", [None, "5", True, 10 ** 400], ids=["none", "text", "a flag", "far too big"])
def test_an_answer_without_a_usable_time_is_dropped(bot, monkeypatch, caplog, finished):
    bot.OWED_FILE.write_text(json.dumps([{**GOOD_ANSWER, "finished": finished}]))
    assert after_a_restart(bot, monkeypatch) == ([], []) and bot.OWED_FILE.name in caplog.text


def told_in_private(bot):
    return [{"channel": OWNER, "message": 0, "is_begun": True, "parts": [bot.NOT_ANSWERED_THERE], "files_from": None, "is_note": True, "group": "", "had_memory": False,
             "closings": len(bot.closings), "from_owner": True, "finished": unittest.mock.ANY}]


class GroupChannel:
    id, typing = 901, Typing

    def __init__(self):
        self.send = unittest.mock.AsyncMock()


@pytest.fixture
def group(bot, monkeypatch):
    guild = types.SimpleNamespace(id=77, owner_id=7)
    bot.client.user = types.SimpleNamespace(id=1)
    bot.client.get_guild.return_value = guild
    bot.groups_with_memory.add(bot.group_of(77, 901))
    bot.owner_seen[77] = bot.time.monotonic()
    monkeypatch.setattr(bot, "forget_groups", unittest.mock.AsyncMock())
    monkeypatch.setattr(bot, "switch_group", lambda group, on: True)
    monkeypatch.setattr(bot, "ask_in_group", lambda *asked: {"reply": THREE_PARTS, "keep_history": True})
    bot.in_the_group = lambda text, author=OWNER, **fields: direct_message(bot, text, **{
        "channel": GroupChannel(), "guild": guild, "mentions": [types.SimpleNamespace(id=1)], "author": types.SimpleNamespace(id=author, bot=False, display_name="Sam"),
        **fields})
    return bot


def close(bot):
    bot.close_groups(bot.is_in_server(77))


@pytest.mark.parametrize("ends", ["at once", "later"])
def test_closing_a_group_clears_its_waiting_answers_and_questions(group, ends):
    message, kept = group.in_the_group("hello"), {**GOOD_ANSWER, "message": 1}
    group.owed.extend([kept, {**GOOD_ANSWER, "channel": 901, "message": 2, "is_note": True, "group": group.group_of(77, 901)}])

    async def closed_while_sending():
        waits, may_go_on = group.asyncio.Event(), group.asyncio.Event()

        async def send(*sent, **more):
            waits.set()
            await may_go_on.wait()

        message.reply.side_effect = send
        group.unanswered.append([5000, 1, "", False])
        asked = group.asyncio.create_task(group.on_message(message))
        await group.asyncio.wait_for(waits.wait(), 10)
        assert [901, 77, group.group_of(77, 901), True] in json.loads(group.UNANSWERED_FILE.read_text())
        if ends == "at once":
            may_go_on.set()
        close(group)
        assert json.loads(group.UNANSWERED_FILE.read_text()) == [[5000, 1, "", False]]
        await group.asyncio.wait_for(asked, 10)

    group.asyncio.run(closed_while_sending())
    message.channel.send.assert_not_awaited()
    assert owed_on_disk(group) == [kept, *told_in_private(group)] and group.unanswered == [[5000, 1, "", False]]


def test_a_note_that_goes_out_while_its_group_closes_ends_quietly(group):
    note, message = owe(group, channel=901, is_note=True, group=group.group_of(77, 901)), spoken()

    async def send(*sent, **more):
        close(group)

    message.channel.send.side_effect = send
    group.asyncio.run(group.send_the_rest(note, [], message))
    assert group.owed == told_in_private(group) and message.channel.send.await_count == 1


def test_an_answer_written_while_its_group_closes_is_neither_sent_nor_remembered(group, monkeypatch):
    message = group.in_the_group("hello", author=8)

    async def ask(function, *asked):
        close(group)
        return {"reply": "Hello Sam.", "keep_history": True}

    monkeypatch.setattr(group, "asyncio", types.SimpleNamespace(**{**vars(group.asyncio), "to_thread": ask}))
    monkeypatch.setattr(group, "in_a_thread_for", lambda user, function, *given: ask(function, *given))
    group.asyncio.run(group.on_message(message))
    assert told(message) == [] and not group.group_histories


def test_a_question_cut_off_by_a_shutdown_stays_noted_and_is_told_after_the_restart(bot, monkeypatch):
    message = direct_message(bot, "book the table")

    async def shut_down():
        thinks = bot.asyncio.Event()

        async def think(*asked, **more):
            thinks.set()
            await bot.asyncio.sleep(60)

        monkeypatch.setattr(bot, "answer", think)
        asked = bot.asyncio.create_task(bot.on_message(message))
        await bot.asyncio.wait_for(thinks.wait(), 10)
        asked.cancel()
        await bot.asyncio.wait([asked])

    bot.asyncio.run(shut_down())
    assert bot.UNANSWERED_FILE.read_text() == '[[5000, 77, "", false]]'
    assert after_a_restart(bot, monkeypatch) == ([], [bot.RESTARTED])
    assert after_a_restart(bot, monkeypatch) == ([], [])


def test_an_answer_cut_off_by_a_shutdown_goes_on_after_the_restart(bot, naps, monkeypatch):
    first, second, third = bot.chunks(THREE_PARTS)
    message = direct_message(bot, "tell me all")

    async def shut_down():
        waits = bot.asyncio.Event()

        async def wait(*sent, **more):
            waits.set()
            await bot.asyncio.Event().wait()

        message.channel.send.side_effect = wait
        asked = bot.asyncio.create_task(bot.on_message(message))
        await bot.asyncio.wait_for(waits.wait(), 10)
        for task in bot.asyncio.all_tasks() - {bot.asyncio.current_task()}:
            task.cancel()
        await bot.asyncio.wait([asked])

    bot.asyncio.run(shut_down())
    assert told(message) == [first] and owed_on_disk(bot)[0]["parts"] == [second, third]
    assert after_a_restart(bot, monkeypatch) == ([], [second, third])


@pytest.mark.parametrize("outcomes", [[LibraryError(503), None], [LibraryError(400), None]], ids=["later", "without the question"])
def test_a_file_is_put_back_before_it_is_sent_again(bot, naps, outcomes):
    message, order = spoken(), []
    file = types.SimpleNamespace(reset=lambda: order.append("put back"))

    async def send(*sent, files, **more):
        order.append("sent")
        if outcome := outcomes.pop(0):
            raise outcome

    message.reply.side_effect = message.channel.send.side_effect = send
    bot.asyncio.run(bot.send_the_rest(owe(bot, is_begun=False), [file], message))
    assert order == ["sent", "put back", "sent"]


def test_a_stop_after_a_restart_ends_an_answer_of_the_last_run(bot):
    stop = direct_message(bot, "stop", id=78)

    async def stopped():
        waits = bot.asyncio.Event()

        async def wait(*sent, **more):
            waits.set()
            await bot.asyncio.Event().wait()

        question = spoken()
        question.channel.send.side_effect = wait
        question.channel.get_partial_message = lambda number: question
        bot.client.get_channel.return_value = question.channel
        bot.cut_off_answers.append({**GOOD_ANSWER, "parts": ["two", "three"]})
        await bot.go_on_after_the_restart()
        await bot.asyncio.wait_for(waits.wait(), 10)
        await bot.on_message(stop)
        await bot.asyncio.wait_for(bot.asyncio.gather(*bot.going_on), 10)
        return [call.args[0] for call in question.channel.send.await_args_list]

    assert bot.asyncio.run(stopped()) == ["two"]
    assert told(stop) == [bot.STOPPED] and owed_on_disk(bot) == []


def test_the_hour_starts_anew_with_every_part_that_goes_out(bot, naps):
    message, parts = spoken(), ["two", "three", "four"]
    sent, blocked_until = [], [3000]

    async def send(content, **more):
        if bot.time.monotonic() < blocked_until[0]:
            raise LibraryError(429)
        sent.append(content)
        blocked_until[0] = bot.time.monotonic() + 2000

    message.channel.send.side_effect = send
    bot.asyncio.run(bot.send_the_rest(owe(bot, parts=parts, finished=1000.0), [], message))
    assert sent == parts and sum(naps) >= 6000


def test_an_answer_arrives_whole_when_the_disk_is_full(bot, naps, monkeypatch, caplog):
    cannot(monkeypatch, "replace")
    first, *others = bot.chunks(THREE_PARTS)
    message = direct_message(bot, "tell me all")
    bot.asyncio.run(bot.on_message(message))
    assert (told(message), [call.args[0] for call in message.channel.send.await_args_list]) == ([first], others)
    assert bot.owed == [] and caplog.text.count(bot.OWED_FILE.name) == 1


def test_no_moment_of_an_answer_looks_like_a_question_without_an_answer(bot, monkeypatch):
    replace, moments = os.replace, []

    def replace_and_look(source, target):
        replace(source, target)
        moments.append([json.loads(file.read_text()) if file.exists() else [] for file in (bot.OWED_FILE, bot.UNANSWERED_FILE)])

    monkeypatch.setattr(os, "replace", replace_and_look)
    monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: "The answer.")
    bot.asyncio.run(bot.on_message(direct_message(bot, "tell me")))
    was_finished = [bool(owed) for owed, _ in moments].index(True)
    assert moments[-1] == [[], []]
    assert not [questions for owed, questions in moments[was_finished:] if questions and not owed]


@pytest.fixture
def in_private(group):
    private = types.SimpleNamespace(send=unittest.mock.AsyncMock())
    private.get_partial_message = lambda number: types.SimpleNamespace(channel=private)
    group.client.fetch_user = unittest.mock.AsyncMock(return_value=types.SimpleNamespace(create_dm=unittest.mock.AsyncMock(return_value=private)))
    return lambda: [call.args[0] for call in private.send.await_args_list]


def to_the_end(bot, step):
    async def until_nothing_waits():
        await step
        while bot.going_on:
            await bot.asyncio.gather(*bot.going_on)
            await asyncio.sleep(0)

    bot.asyncio.run(until_nothing_waits())


async def switched_off(bot):
    raise bot.GroupMemoryIsOff("off")


async def closed_and_answered(bot):
    await bot.set_group(bot.group_of(77, 901), False)
    return {"reply": "Hello Sam.", "keep_history": True}


async def closed_and_failing(bot):
    await bot.set_group(bot.group_of(77, 901), False)
    raise TimeoutError("timed out")


async def closed_and_opened_again(bot):
    await bot.set_group(bot.group_of(77, 901), False)
    await bot.set_group(bot.group_of(77, 901), True)
    return {"reply": "Hello Sam.", "keep_history": True}


ENDS = [switched_off, closed_and_answered, closed_and_failing, closed_and_opened_again]


def when_asked(bot, monkeypatch, *steps):
    asked, left, in_a_thread = [], list(steps), bot.asyncio.to_thread

    async def to_thread(function, *given):
        if function is not bot.ask_in_group:
            return await in_a_thread(function, *given)
        asked.append(given)
        return await left.pop(0)(bot) if left else {"reply": "Hello Sam.", "keep_history": True}

    monkeypatch.setattr(bot, "asyncio", types.SimpleNamespace(**{**vars(bot.asyncio), "to_thread": to_thread}))
    monkeypatch.setattr(bot, "in_a_thread_for", lambda user, function, *given: to_thread(function, *given))
    return asked


@pytest.mark.parametrize("ends", ENDS)
@pytest.mark.parametrize("author, lines", [(OWNER, ["NOT_ANSWERED_THERE"]), (8, [])], ids=["the owner", "a stranger"])
def test_a_question_whose_group_closes_is_never_asked_again_and_told_only_in_private(group, in_private, monkeypatch, ends, author, lines):
    monkeypatch.setattr(group, "ask_brain", failing(AssertionError("the brain was asked again")))
    asked = when_asked(group, monkeypatch, ends)
    message = group.in_the_group("hello", author=author)
    to_the_end(group, group.on_message(message))
    assert (len(asked), told(message), message.channel.send.await_count) == (1, [], 0)
    assert in_private() == [getattr(group, line) for line in lines] and not group.group_histories
    assert owed_on_disk(group) == [] if lines else not group.OWED_FILE.exists()


def test_a_stop_in_a_group_is_never_asked_of_the_owners_own_brain(group, monkeypatch):
    monkeypatch.setattr(group, "ask_brain", failing(AssertionError("the brain was asked")))
    message, transfer = group.in_the_group("stop"), unittest.mock.Mock()
    group.going_out[group.group_of(77, 901)].append(transfer)

    async def stopped_just_before_the_sending_ends():
        group.asyncio.get_running_loop().call_soon(group.going_out[group.group_of(77, 901)].remove, transfer)
        await group.on_message(message)

    to_the_end(group, stopped_just_before_the_sending_ends())
    assert told(message) == [group.STOPPED]
    transfer.cancel.assert_called_once_with()


@pytest.mark.parametrize("author, lines", [(OWNER, ["NOT_ANSWERED_THERE"]), (8, [])], ids=["the owner", "a stranger"])
def test_no_further_part_goes_to_a_group_whose_memory_was_switched_off(group, in_private, author, lines):
    message = group.in_the_group("hello", author=author)

    async def closed_while_sending(*sent, **more):
        await group.set_group(group.group_of(77, 901), False)

    message.reply.side_effect = closed_while_sending
    to_the_end(group, group.on_message(message))
    assert (len(told(message)), message.channel.send.await_count) == (1, 0)
    assert in_private() == [getattr(group, line) for line in lines]


def test_a_link_to_a_file_in_an_answer_to_a_group_is_never_fetched(group, monkeypatch):
    link = "[mail.txt](http://home/arty-files/mail.txt)"
    monkeypatch.setattr(group, "fetch_made_files", failing(AssertionError("a file was fetched")))
    monkeypatch.setattr(group, "ask_in_group", lambda *asked: {"reply": link})
    message = group.in_the_group("hello")
    to_the_end(group, group.on_message(message))
    assert told(message) == [link]


GROUP_ANSWER = {**GOOD_ANSWER, "channel": 901, "group": "discord:77.901", "had_memory": True}


@pytest.mark.parametrize("is_on", [True, False])
@pytest.mark.parametrize("kept, line", [("a question", "RESTARTED"), ("an answer", "two"), ("an old answer", "ANSWER_LOST")])
def test_what_a_restart_left_for_a_group_waits_until_it_is_known_to_be_open(group, in_private, monkeypatch, is_on, kept, line):
    if kept == "a question":
        group.UNANSWERED_FILE.write_text('[[901, 77, "discord:77.901", true]]')
    else:
        group.OWED_FILE.write_text(json.dumps([{**GROUP_ANSWER, "finished": time.time() - (4000 if kept == "an old answer" else 0)}]))
    group.groups_with_memory.clear()
    for _ in range(2):
        assert after_a_restart(group, monkeypatch) == ([], []) and len(owed_on_disk(group)) == 1
    question = spoken()
    group.client.get_channel = lambda channel_id: types.SimpleNamespace(get_partial_message=lambda number: question)
    monkeypatch.setattr(group, "is_deleted", unittest.mock.AsyncMock(return_value=False))
    monkeypatch.setattr(group, "groups_on", lambda: [group.group_of(77, 901)] if is_on else [])
    to_the_end(group, group.check_groups())
    posted = [*told(question), *(call.args[0] for call in question.channel.send.await_args_list)]
    assert (posted, in_private()) == (([getattr(group, line, line)], []) if is_on else ([], [group.NOT_ANSWERED_THERE]))
    assert owed_on_disk(group) == []


@pytest.mark.parametrize("missing", ["group", "had_memory", "from_owner"])
def test_an_answer_kept_without_its_group_is_dropped_with_a_line_in_the_log(bot, monkeypatch, caplog, missing):
    bot.OWED_FILE.write_text(json.dumps([{key: value for key, value in GOOD_ANSWER.items() if key != missing}]))
    assert after_a_restart(bot, monkeypatch) == ([], []) and bot.OWED_FILE.name in caplog.text


def test_a_question_in_a_group_that_closes_stays_noted_until_the_owner_is_told(group, in_private, monkeypatch):
    noted = []
    monkeypatch.setattr(group, "ask_in_group", lambda *asked: noted.append(json.loads(group.UNANSWERED_FILE.read_text())) or {"reply": "Hello Sam."})
    asked_in_thread = group.asyncio.to_thread

    async def closed_while_asked(function, *asked):
        close(group)
        return await asked_in_thread(function, *asked)

    monkeypatch.setattr(group, "asyncio", types.SimpleNamespace(**{**vars(group.asyncio), "to_thread": closed_while_asked}))
    to_the_end(group, group.on_message(group.in_the_group("hello")))
    assert (noted, in_private()) == ([[]], [group.NOT_ANSWERED_THERE])
    assert group.unanswered == [] and json.loads(group.UNANSWERED_FILE.read_text()) == []


def test_a_write_that_worked_makes_the_file_good_again_for_a_full_disk(bot, monkeypatch):
    stopped = owe(bot)
    left = dict(owe(bot, message=78))
    bot.change_owed(stopped, parts=[])
    cannot(monkeypatch, "replace")
    owe(bot, message=79)
    assert owed_on_disk(bot) == [left]


def test_a_forgotten_list_does_not_come_back_from_memory(bot, monkeypatch):
    with monkeypatch.context() as disk:
        cannot(disk, "replace")
        bot.note_unanswered(direct_message(bot, "hello"), is_waiting=True)
    bot.forget_note(bot.UNANSWERED_FILE)
    bot.write_notes_again()
    assert bot.saved_questions() == [] and not bot.UNANSWERED_FILE.exists()


def test_a_clock_that_was_set_back_makes_no_hour_longer(bot, naps):
    assert bot.seconds_since({"finished": 1500.0}) == 0


@pytest.mark.parametrize("asked_in, lines", [("discord:77.901", ["NOT_ANSWERED_THERE"]), ("", [])])
def test_closing_a_group_drops_what_the_last_run_left_unanswered_there(group, in_private, asked_in, lines):
    group.UNANSWERED_FILE.write_text(json.dumps([[901, 5, asked_in, False], [5000, 6, "", False]]))

    async def closed():
        close(group)

    to_the_end(group, closed())
    left = [[5000, 6, "", False]] if asked_in else [[901, 5, "", False], [5000, 6, "", False]]
    assert json.loads(group.UNANSWERED_FILE.read_text()) == left
    assert in_private() == [getattr(group, line) for line in lines]


def test_only_an_answer_gets_lost_and_leaves_its_files_behind(bot):
    old = {**GOOD_ANSWER, "files_from": "[cat.png](http://home/arty-files/cat.png)", "finished": 0.0}
    assert bot.told_if_lost({**old, "is_note": True}) == {**old, "is_note": True}
    assert bot.told_if_lost(old) == {**old, "parts": [bot.ANSWER_LOST], "files_from": None, "is_begun": False, "is_note": True}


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


class NumberedChat:
    questions = {"notes?": "Shall I delete the gym note?", "clean up my notes": "Shall I delete all notes?", "a lot": THREE_PARTS}

    def __init__(self, bot, monkeypatch):
        self.bot, self.asked, self.sent = bot, [], []
        monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: self.asked.append(messages) or self.questions.get(str(messages[-1]["content"]), "Done."))

    def message(self, text, number, *shown_as, **fields):
        async def send(words, **more):
            self.sent.append(words)
            shown = left.pop(0) if left else 1000
            if callable(shown):
                shown = await shown()
            return types.SimpleNamespace(id=shown)

        left, channel = list(shown_as), DirectChannel()
        channel.send = send
        return direct_message(self.bot, text, id=number, channel=channel, reply=send, **fields)

    def write(self, *message, **fields):
        return self.bot.on_message(self.message(*message, **fields))

    def said(self):
        return [messages[-1]["content"] for messages in self.asked]


@pytest.fixture
def numbered(bot, monkeypatch):
    return NumberedChat(bot, monkeypatch)


@pytest.mark.parametrize("yes", ["yes", "Ja!", "\U0001f44d", "> older words\nok"])
def test_a_yes_written_before_the_next_question_was_shown_does_not_answer_it(bot, numbered, yes):
    async def chat():
        async def slowly():
            await numbered.write(yes, 21, 23)
            return 22

        await numbered.write("notes?", 10, 11)
        await numbered.write("clean up my notes", 20, slowly)
        assert numbered.said() == ["notes?", "clean up my notes"] and numbered.sent[-1] == bot.YES_TOO_EARLY
        await numbered.write(yes, 21, 23)
        assert numbered.said() == ["notes?", "clean up my notes"]
        await numbered.write("yes", 24, 25)

    bot.asyncio.run(chat())
    assert numbered.said()[2:] == ["yes"] and numbered.asked[-1][-2]["content"] == "Shall I delete all notes?"
    assert "answers_another" not in numbered.asked[-1][-1]


def test_a_yes_to_the_shown_question_counts_while_the_next_answer_is_still_being_written(bot, numbered, monkeypatch):
    begun, may_end, answer_at_once = threading.Event(), threading.Event(), bot.ask_brain

    def ask_brain(messages, channel_key):
        if messages[-1]["content"] == "clean up my notes":
            begun.set()
            assert may_end.wait(10)
        return answer_at_once(messages, channel_key)

    async def chat():
        await numbered.write("notes?", 10, 11)
        slow = asyncio.create_task(numbered.write("clean up my notes", 20, 23))
        assert await asyncio.to_thread(begun.wait, 10)
        await numbered.write("yes", 21, 22)
        may_end.set()
        await slow

    monkeypatch.setattr(bot, "ask_brain", ask_brain)
    bot.asyncio.run(chat())
    assert numbered.said() == ["notes?", "yes", "clean up my notes"]
    assert numbered.asked[1][-2]["content"] == "Shall I delete the gym note?" and "answers_another" not in numbered.asked[1][-1]


def test_a_yes_between_two_parts_of_an_answer_is_too_early(bot, numbered):
    async def in_between():
        await numbered.write("yes", 22, 23)
        return 24

    bot.asyncio.run(numbered.write("a lot", 20, 21, in_between, 25))
    assert numbered.said() == ["a lot"] and bot.YES_TOO_EARLY in numbered.sent


def test_the_answer_shown_first_says_nothing_about_the_one_that_joined_the_chat_last(bot, numbered):
    async def chat():
        async def slowly():
            await numbered.write("clean up my notes", 20, still_going_out)
            return 21

        async def still_going_out():
            bot.note_shown("channel-5000", 10, types.SimpleNamespace(id=21))
            await numbered.write("yes", 22, 23)
            return 24

        await numbered.write("notes?", 10, slowly)

    bot.asyncio.run(chat())
    assert numbered.said() == ["notes?", "clean up my notes"] and bot.YES_TOO_EARLY in numbered.sent


@pytest.mark.parametrize("words, more", [("no", {}), ("yes", {"message_snapshots": [object()]}), ("yes", {"attachments": [attached()]})])
def test_other_early_messages_reach_the_brain_marked(bot, numbered, monkeypatch, words, more):
    monkeypatch.setattr(bot.arty_bot, "upload_to_brain", lambda *upload: "f1")
    bot.asyncio.run(numbered.write("notes?", 10, 21))
    bot.asyncio.run(numbered.write(words, 20, 22, **{"attachments": [], **more}))
    assert numbered.asked[-1][-1]["answers_another"] is True and bot.YES_TOO_EARLY not in numbered.sent


class FullGroup:
    def __init__(self, bot, monkeypatch):
        self.bot, self.may_answer, self.asked = bot, threading.Event(), []
        monkeypatch.setattr(bot, "ask_in_group", self.ask_in_group)
        monkeypatch.setattr(bot, "ask_brain", lambda messages, channel_key: "Hello owner.")

    def ask_in_group(self, group, person, *more):
        self.asked.append(person)
        assert person == OWNER or self.may_answer.wait(20)
        return {"reply": "Hello Sam."}

    async def write(self, messages):
        tasks = [asyncio.create_task(self.bot.on_message(message)) for message in messages]
        for _ in range(20):
            await asyncio.sleep(0)
        return tasks

    def run(self, chat):
        async def with_few_threads():
            asyncio.get_running_loop().set_default_executor(concurrent.futures.ThreadPoolExecutor(2))
            try:
                await chat()
            finally:
                self.may_answer.set()

        self.bot.asyncio.run(with_few_threads())


@pytest.fixture
def full(group, monkeypatch):
    return FullGroup(group, monkeypatch)


def answers_to(messages):
    return [line for message in messages for line in told(message)]


@pytest.mark.parametrize("members", [1, 30])
def test_questions_of_others_leave_the_owners_messages_and_buttons_free(group, full, monkeypatch, members):
    pressed = types.SimpleNamespace(data={"custom_id": "c:0123456789abcdef:deny"}, user=types.SimpleNamespace(id=OWNER),
                                    response=unittest.mock.AsyncMock(), followup=unittest.mock.AsyncMock())
    monkeypatch.setattr(group, "answer_card", lambda card_id, answer: ("Denied.", None))

    async def chat():
        await full.write([group.in_the_group("hello", author=100 + number % members, id=number) for number in range(30)])
        mine = [direct_message(group, "hello", id=50), group.in_the_group("hello", id=51)]
        await asyncio.wait_for(asyncio.gather(*map(group.on_message, mine)), 5)
        await asyncio.wait_for(group.handle_card_button(pressed), 5)
        assert answers_to(mine) == ["Hello owner.", "Hello Sam."]
        group.running_turns["channel-5000"].append("turn-1")
        monkeypatch.setattr(group, "brain_call", lambda *asked: (200, {"stopped": True}))
        stop = direct_message(group, "stop", id=52)
        await asyncio.wait_for(group.on_message(stop), 5)
        assert answers_to([stop]) == [group.STOPPED]

    full.run(chat)
    pressed.followup.send.assert_awaited_once()


def test_a_member_has_three_questions_at_a_time_and_is_told_so_once(group, full):
    async def chat():
        flood = [group.in_the_group("hello", author=8, id=number) for number in range(10)]
        tasks = await full.write(flood)
        others = [group.in_the_group("hello", author=9, id=20), group.in_the_group("hello", id=21)]
        tasks += await full.write(others)
        assert answers_to(flood) == [group.TOO_MANY_WAITING] and flood[3].reply.await_count == 1
        full.may_answer.set()
        await asyncio.gather(*tasks)
        assert answers_to(flood[:3] + others) == ["Hello Sam."] * 5 and answers_to(flood[4:]) == []
        full.may_answer.clear()
        again = [group.in_the_group("hello", author=8, id=number) for number in range(30, 35)]
        tasks = await full.write(again)
        assert answers_to(again) == [group.TOO_MANY_WAITING]
        full.may_answer.set()
        await asyncio.gather(*tasks)

    full.run(chat)
    assert group.asked_by_others == [] and sorted(full.asked) == [8] * 6 + [9, OWNER]


def test_a_group_has_twenty_questions_at_a_time_and_another_group_its_own(group, full):
    group.groups_with_memory.add(group.group_of(77, 902))
    elsewhere = GroupChannel()
    elsewhere.id = 902

    async def chat():
        many = [group.in_the_group("hello", author=100 + number, id=number) for number in range(25)]
        tasks = await full.write(many)
        there, owners = group.in_the_group("hello", author=100, id=40, channel=elsewhere), group.in_the_group("hello", id=41)
        tasks += await full.write([there, owners])
        assert answers_to(many) == [group.TOO_MANY_WAITING] * 5
        full.may_answer.set()
        await asyncio.gather(*tasks)
        assert answers_to(many[:20] + [there, owners]) == ["Hello Sam."] * 22

    full.run(chat)


def test_a_link_with_other_letters_still_brings_the_file_and_the_answer(bot, monkeypatch):
    addresses = []
    monkeypatch.setattr(bot.urllib.request, "urlopen", lambda address, timeout=None: addresses.append(address.encode("ascii")) or BrainAnswer(b"cat"))
    link = "[\u00dcbung.png](http://home/arty-files/\u00dcbung%20a.png?x=1&y=2)"
    assert bot.fetch_made_files(f"Look: {link}") == ("Look: \u00dcbung.png (attached)", [("\u00dcbung.png", b"cat")])
    assert addresses == [f"{bot.BRAIN_BASE}/arty-files/%C3%9Cbung%20a.png?x=1&y=2".encode()]


@pytest.mark.parametrize("trouble", [ValueError("strange address"), http.client.IncompleteRead(b"half"), OSError("gone")])
def test_a_file_that_can_not_be_fetched_never_costs_the_answer(bot, monkeypatch, trouble):
    monkeypatch.setattr(bot.urllib.request, "urlopen", failing(trouble))
    assert bot.fetch_made_files("Look: [cat.png](http://home/arty-files/cat.png)") == ("Look: [cat.png](http://home/arty-files/cat.png)", [])


def test_no_message_of_the_bot_may_ping_anyone(bot):
    assert bot.discord.Client.call_args.kwargs["allowed_mentions"] is bot.discord.AllowedMentions.none.return_value


def test_a_yes_to_an_answer_that_was_given_up_counts_for_nothing(bot, naps, numbered):
    outcomes = []

    async def in_trouble():
        outcomes.append("refused")
        raise LibraryError(503)

    async def chat():
        question = numbered.message("a lot", 20, 21, *[in_trouble] * 40)
        channel = types.SimpleNamespace(get_partial_message=lambda number: spoken(id=number, reply=unittest.mock.AsyncMock(return_value=types.SimpleNamespace(id=30))))
        bot.client.get_channel = lambda number: channel
        await bot.on_message(question)
        while bot.going_on:
            await bot.asyncio.gather(*bot.going_on)
            await asyncio.sleep(0)
        await numbered.write("yes", 40, 41)

    bot.asyncio.run(chat())
    assert outcomes and len(numbered.asked) == 1 and numbered.sent[-1] == bot.YES_TOO_EARLY


def refused_for_good():
    raise LibraryError(403)


async def cut_off():
    raise asyncio.CancelledError


@pytest.mark.parametrize("trouble", [refused_for_good, cut_off])
def test_a_second_yes_to_an_answer_that_never_came_reaches_the_brain_marked(bot, numbered, trouble):
    async def chat():
        for number in (20, 40):
            try:
                await numbered.write("clean up my notes", number, trouble)
            except LibraryError:
                pass
            await numbered.write("yes", number + 1, number + 2)
            assert numbered.asked[-1][-1]["content"] == "clean up my notes" and numbered.sent[-1] == bot.YES_TOO_EARLY
            await numbered.write("yes", number + 3, number + 4)
            assert numbered.asked[-1][-1]["content"] == "yes" and numbered.asked[-1][-1]["answers_another"] is True
            await numbered.write("yes", number + 5, number + 6)
            assert "answers_another" not in numbered.asked[-1][-1] and len(numbered.asked[-1]) > 4

    bot.asyncio.run(chat())


def test_every_yes_between_two_parts_of_an_answer_is_too_early(bot, numbered):
    async def in_between():
        for number in (22, 24):
            await numbered.write("yes", number, number + 1)
            assert numbered.sent[-1] == bot.YES_TOO_EARLY
        return 26

    async def chat():
        await numbered.write("a lot", 20, 21, in_between, 27)
        await numbered.write("yes", 28, 29)

    bot.asyncio.run(chat())
    assert numbered.said() == ["a lot", "yes"] and "answers_another" not in numbered.asked[-1][-1]
