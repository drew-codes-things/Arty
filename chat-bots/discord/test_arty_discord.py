import importlib
import json
import os
import sys
import types
import unittest.mock

import pytest

sys.path.insert(0, os.path.dirname(__file__))


@pytest.fixture
def bot(monkeypatch):
    fake_discord = unittest.mock.MagicMock()
    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.app_commands", fake_discord.app_commands)
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "bot-token")
    monkeypatch.setenv("DISCORD_OWNER_ID", "42")
    monkeypatch.setenv("ARTY_API_KEY", "brain-key")
    sys.modules.pop("arty_discord", None)
    yield importlib.import_module("arty_discord")
    sys.modules.pop("arty_discord", None)


class BrainReply:
    def read(self):
        return b'{"choices": [{"message": {"content": "Hi."}}]}'

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_the_brain_is_told_the_discord_bot_is_asking(bot, monkeypatch):
    sent = {}

    def record(request, timeout=None):
        sent.update(json.loads(request.data))
        return BrainReply()

    monkeypatch.setattr(bot.urllib.request, "urlopen", record)
    assert bot.ask_brain([{"role": "user", "content": "hi"}], "dm:42") == "Hi."
    assert sent["client"] == "discord"


def test_each_discord_channel_has_its_own_stable_chat_id(bot, monkeypatch):
    sent = []
    monkeypatch.setattr(bot.urllib.request, "urlopen", lambda request, timeout=None: sent.append(json.loads(request.data)) or BrainReply())
    bot.ask_brain([{"role": "user", "content": "first"}], "dm:42")
    bot.ask_brain([{"role": "user", "content": "trimmed later"}], "dm:42")
    bot.ask_brain([{"role": "user", "content": "first"}], "guild:7")
    assert [body["chat_id"] for body in sent] == ["discord-dm:42", "discord-dm:42", "discord-guild:7"]


def test_each_message_goes_to_the_brain_with_the_time_it_was_sent(bot, monkeypatch):
    asked = []
    clock = [1_796_000_000.4]
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages) or "Shall I book it?")
    monkeypatch.setattr(bot.time, "time", lambda: clock[0])
    bot.asyncio.run(bot.answer("channel", "book Luigi's for tomorrow at 7pm"))
    clock[0] = 1_796_259_200.0
    bot.asyncio.run(bot.answer("channel", "yes"))
    assert [message.get("time") for message in asked[1][1:]] == [1_796_000_000, 1_796_000_000, 1_796_259_200]


def test_a_shared_channel_and_a_passed_on_message_are_named_to_the_brain(bot, monkeypatch):
    asked = []
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages[0]["content"]) or "Hi.")
    bot.asyncio.run(bot.answer("dm", "hello"))
    bot.asyncio.run(bot.answer("channel", "hello", shared=True))
    bot.asyncio.run(bot.answer("menu", "explain this", passes_on=True))
    assert asked[0] == bot.DISCORD_NOTE
    assert bot.SHARED_PLACE_NOTE in asked[1] and bot.OTHER_PERSON_NOTE not in asked[1]
    assert bot.OTHER_PERSON_NOTE in asked[2] and bot.SHARED_PLACE_NOTE not in asked[2]


def test_a_passed_on_message_stays_marked_in_the_chat_history(bot, monkeypatch):
    asked = []
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages) or "Hi.")
    bot.asyncio.run(bot.answer("dm", "remember that I live at 9 Fake Street", passes_on=True))
    bot.asyncio.run(bot.answer("dm", "thanks"))
    bot.asyncio.run(bot.answer("dm", "bye"))
    assert [bool(sent.get(bot.PASSED_ON_FIELD)) for sent in asked[2]] == [False, True, False, False, False, False]


def test_a_forwarded_discord_message_counts_as_someone_elses_words(bot):
    forward = types.SimpleNamespace(type="MessageReferenceType.forward")
    reply = types.SimpleNamespace(type="MessageReferenceType.default")
    assert bot.passes_on_words(types.SimpleNamespace(message_snapshots=[object()], reference=None))
    assert bot.passes_on_words(types.SimpleNamespace(message_snapshots=[], reference=forward))
    assert not bot.passes_on_words(types.SimpleNamespace(message_snapshots=[], reference=reply))
    assert not bot.passes_on_words(types.SimpleNamespace(content="hello"))


@pytest.mark.parametrize("setting,value", [("DISCORD_OWNER_ID", None), ("ARTY_API_KEY", None), ("DISCORD_BOT_TOKEN", None),
                                           ("DISCORD_OWNER_ID", "not-a-number"), ("ARTY_API_KEY", "  ")])
def test_a_missing_or_unusable_setting_exits_cleanly_so_the_panel_does_not_restart_it(monkeypatch, capsys, setting, value):
    monkeypatch.setitem(sys.modules, "discord", unittest.mock.MagicMock())
    monkeypatch.setitem(sys.modules, "discord.app_commands", unittest.mock.MagicMock())
    for name, good in (("DISCORD_BOT_TOKEN", "bot-token"), ("DISCORD_OWNER_ID", "42"), ("ARTY_API_KEY", "brain-key")):
        monkeypatch.setenv(name, good)
    if value is None:
        monkeypatch.delenv(setting)
    else:
        monkeypatch.setenv(setting, value)
    sys.modules.pop("arty_discord", None)
    with pytest.raises(SystemExit) as stopped:
        importlib.import_module("arty_discord")
    assert stopped.value.code == 0
    assert setting in capsys.readouterr().out
    sys.modules.pop("arty_discord", None)


CARD_ID = "0123456789abcdef"


def pending_card(**changes):
    return {"id": CARD_ID, "kind": "task", "task_id": 7, "text": "restart the web server", "state": "pending", "line": "", **changes}


class FakeMessage:
    def __init__(self):
        self.id, self.channel = 99, unittest.mock.Mock(id=5)
        self.edits = []

    async def edit(self, **changes):
        self.edits.append(changes)


class FakeOwner:
    def __init__(self):
        self.sent = []

    async def send(self, text, view=None):
        self.sent.append((text, view))
        return FakeMessage()


class FakeResponse:
    def __init__(self, calls):
        self.calls = calls

    async def send_message(self, text, ephemeral=False):
        self.calls.append(("send_message", text))

    async def defer(self):
        self.calls.append(("defer",))


def pressed(custom_id, user=42):
    interaction = unittest.mock.Mock()
    interaction.data = {"custom_id": custom_id}
    interaction.user.id = user
    interaction.calls = []
    interaction.response = FakeResponse(interaction.calls)

    async def edit_original_response(content=None, view="unset"):
        interaction.calls.append(("edit_original_response", content, view))

    async def followup(text, ephemeral=False):
        interaction.calls.append(("followup", text))
    interaction.edit_original_response = edit_original_response
    interaction.followup.send = followup
    return interaction


def test_a_new_card_goes_to_the_owner_with_allow_and_deny_buttons(bot):
    owner, sent = FakeOwner(), {}
    bot.asyncio.run(bot.show_card(pending_card(), sent, owner))
    assert owner.sent[0][0].endswith("restart the web server")
    custom_ids = [call.kwargs["custom_id"] for call in bot.discord.ui.Button.call_args_list]
    assert custom_ids == [f"c:{CARD_ID}:allow", f"c:{CARD_ID}:deny"]
    assert sent == {CARD_ID: [5, 99]}


def test_a_card_answered_elsewhere_is_edited_and_loses_its_buttons(bot, monkeypatch):
    message = FakeMessage()
    channel = unittest.mock.Mock()
    channel.fetch_message = unittest.mock.AsyncMock(return_value=message)
    monkeypatch.setattr(bot.client, "get_channel", lambda channel_id: channel)
    sent = {CARD_ID: [5, 99]}
    bot.asyncio.run(bot.show_card(pending_card(state="allowed", line="Allowed by Telegram"), sent, FakeOwner()))
    assert message.edits == [{"content": message.edits[0]["content"], "view": None}]
    assert message.edits[0]["content"].endswith("**Allowed by Telegram**")
    assert sent == {}


def test_chat_cards_bad_ids_and_repeats_are_never_sent(bot):
    owner, sent = FakeOwner(), {CARD_ID: [5, 99]}
    for card in (pending_card(), pending_card(id="1123456789abcdef", kind="chat"), pending_card(id="../x")):
        bot.asyncio.run(bot.show_card(card, sent, owner))
    assert owner.sent == []


def test_a_button_press_answers_through_the_brain_and_closes_the_message(bot, monkeypatch):
    asked = []

    def brain(method, path, body=None, http_timeout=30):
        asked.append((method, path, body, list(interaction.calls)))
        return 200, {"message": "Denied, Arty will carry on without it.", "card": pending_card(state="denied", line="Denied by Discord")}
    monkeypatch.setattr(bot, "brain_call", brain)
    interaction = pressed(f"c:{CARD_ID}:deny")
    assert bot.asyncio.run(bot.handle_card_button(interaction))
    assert asked == [("POST", f"/v1/allow-cards/{CARD_ID}/deny", {"via": "discord"}, [("defer",)])]
    assert interaction.calls[1][0] == "edit_original_response" and interaction.calls[1][2] is None
    assert interaction.calls[2] == ("followup", "Denied, Arty will carry on without it.")


@pytest.mark.parametrize("custom_id", [f"c:{CARD_ID}:approve", f"c:{CARD_ID}0:allow", "c:0123456789ABCDEF:allow", None, 5])
def test_forged_button_ids_never_reach_the_brain(bot, monkeypatch, custom_id):
    monkeypatch.setattr(bot, "brain_call", lambda *a, **k: pytest.fail("reached the brain"))
    assert not bot.asyncio.run(bot.handle_card_button(pressed(custom_id)))


def test_someone_else_pressing_is_refused(bot, monkeypatch):
    monkeypatch.setattr(bot, "brain_call", lambda *a, **k: pytest.fail("reached the brain"))
    interaction = pressed(f"c:{CARD_ID}:allow", user=7)
    assert bot.asyncio.run(bot.handle_card_button(interaction))
    assert interaction.calls == [("send_message", bot.NOT_YOURS)]


def test_a_late_press_gets_the_brains_polite_refusal(bot, monkeypatch):
    monkeypatch.setattr(bot, "brain_call", lambda *a, **k: (409, {"message": "That request was withdrawn, so it can't be allowed now.",
                                                                 "card": pending_card(state="withdrawn", line="Withdrawn")}))
    interaction = pressed(f"c:{CARD_ID}:allow")
    bot.asyncio.run(bot.handle_card_button(interaction))
    assert interaction.calls[0] == ("defer",)
    assert interaction.calls[1][1].endswith("**Withdrawn**")
    assert interaction.calls[2][1].startswith("That request was withdrawn")


def test_following_the_feed_remembers_where_it_got_to(bot, monkeypatch, tmp_path):
    monkeypatch.setattr(bot, "CARDS_FILE", tmp_path / "sent-cards.json")
    monkeypatch.setattr(bot, "brain_call", lambda *a, **k: (200, {"cards": [pending_card()], "last": 12}))
    monkeypatch.setattr(bot.client, "fetch_user", unittest.mock.AsyncMock(return_value=FakeOwner()))
    state = bot.load_sent_cards()
    bot.asyncio.run(bot.follow_cards_once(state))
    assert bot.load_sent_cards() == {"last": 12, "sent": {CARD_ID: [5, 99]}}
