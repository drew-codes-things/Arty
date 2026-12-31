import importlib
import json
import os
import sys
import threading
import types
import unittest.mock

import pytest

sys.path.insert(0, os.path.dirname(__file__))


@pytest.fixture
def bot(monkeypatch):
    fake_discord = unittest.mock.MagicMock()
    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.app_commands", fake_discord.app_commands)
    monkeypatch.setitem(sys.modules, "aiohttp", types.SimpleNamespace(ClientError=type("ClientError", (Exception,), {})))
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
    assert sent["from_owner"] is True


def test_a_note_that_came_beside_a_json_reply_is_shown_under_it(bot, monkeypatch):
    note = "(This chat was sent to Acme.)"
    for report, shown in (({"arty": {"online_notes": [note, "(Second.)"]}}, f"[1, 2]\n\n{note}\n\n(Second.)"),
                          ({"arty": {"steps": 0}}, "[1, 2]"), ({"arty": None}, "[1, 2]"), ({}, "[1, 2]")):
        body = json.dumps({"choices": [{"message": {"content": "[1, 2]"}}], **report}).encode()
        monkeypatch.setattr(BrainReply, "read", lambda self, body=body: body)
        monkeypatch.setattr(bot.urllib.request, "urlopen", lambda request, timeout=None: BrainReply())
        assert bot.ask_brain([{"role": "user", "content": "hi"}], "dm:42") == shown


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


def test_a_passed_on_message_is_named_to_the_brain(bot, monkeypatch):
    asked = []
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages[0]["content"]) or "Hi.")
    bot.asyncio.run(bot.answer("dm", "hello"))
    bot.asyncio.run(bot.answer("menu", "explain this", passes_on=True))
    assert asked[0] == bot.DISCORD_NOTE
    assert bot.OTHER_PERSON_NOTE in asked[1]


def test_a_passed_on_message_stays_marked_in_the_chat_history(bot, monkeypatch):
    asked = []
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages) or "Hi.")
    bot.asyncio.run(bot.answer("dm", "remember that I live at 9 Fake Street", passes_on=True))
    bot.asyncio.run(bot.answer("dm", "thanks"))
    bot.asyncio.run(bot.answer("dm", "bye"))
    assert [bool(sent.get(bot.arty_bot.PASSED_ON_FIELD)) for sent in asked[2]] == [False, True, False, False, False, False]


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
    monkeypatch.setitem(sys.modules, "aiohttp", unittest.mock.MagicMock())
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


LONG_WORDS = "words of the plugin " * 200
MAY_DO = "If you allow it, it may:\n- Read what I remember about you."


def shown_for(bot, **changes):
    owner = FakeOwner()
    bot.asyncio.run(bot.show_card(pending_card(**changes), {}, owner))
    return owner.sent[0][0], [call.kwargs["custom_id"] for call in bot.discord.ui.Button.call_args_list]


def test_a_card_too_long_to_show_keeps_the_permissions_and_offers_no_allow(bot):
    text, custom_ids = shown_for(bot, text=f"{MAY_DO}\n{LONG_WORDS}", short=MAY_DO)
    assert MAY_DO in text and bot.arty_bot.CARD_OPEN_THE_APP in text
    assert "words of the plugin" not in text
    assert custom_ids == [f"c:{CARD_ID}:deny"]


@pytest.mark.parametrize("short", ["", LONG_WORDS])
def test_a_card_that_has_to_be_cut_says_so_and_offers_no_allow(bot, short):
    text, custom_ids = shown_for(bot, text=LONG_WORDS, short=short)
    assert bot.arty_bot.CARD_CUT_MARK in text and bot.arty_bot.CARD_OPEN_THE_APP in text
    assert len(text) <= bot.DISCORD_LIMIT
    assert custom_ids == [f"c:{CARD_ID}:deny"]


def test_a_card_that_just_fits_is_whole_and_can_be_allowed(bot):
    whole = "x" * bot.CARD_TEXT_CHARS
    text, custom_ids = shown_for(bot, text=whole, short="less")
    assert text.endswith(whole)
    assert custom_ids == [f"c:{CARD_ID}:allow", f"c:{CARD_ID}:deny"]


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


OWNER, SAM, ALEX = 42, 11, 22
CHANNEL_GROUP = "discord:900.901"


def as_written(*args, **kwargs):
    return lambda function: function


class GroupBrain:
    def __init__(self, *on):
        self.on, self.asked, self.calls, self.keep_history, self.failures = set(on), [], [], True, 0
        self.while_asked = lambda: None

    def __call__(self, method, path, body=None, http_timeout=30):
        self.calls.append((method, path))
        if self.failures:
            self.failures -= 1
            raise OSError("down")
        if (method, path) == ("GET", "/v1/groups"):
            return 200, {"groups": sorted(self.on)}
        if path == "/v1/groups/switch":
            changed = (body["group"] in self.on) != body["on"]
            (self.on.add if body["on"] else self.on.discard)(body["group"])
            return 200, {"on": body["on"], "changed": changed}
        assert (method, path) == ("POST", "/v1/groups/chat")
        if body["group"] not in self.on and not body["from_owner"]:
            return 409, {}
        self.asked.append(body)
        self.while_asked()
        return 200, {"reply": f"Reply {len(self.asked)}", "keep_history": self.keep_history}


class Typing:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


SENT = types.SimpleNamespace(id=0)


class DirectChannel:
    id, typing = 5000, Typing

    def __init__(self):
        self.send = unittest.mock.AsyncMock(return_value=SENT)


def alone_with_the_bot():
    return {"channel": DirectChannel(), "guild": None}


class Refused(Exception):
    def __init__(self, code=0):
        super().__init__(code)
        self.code = code


class Gone(Refused):
    pass


UNKNOWN_CHANNEL, UNKNOWN_MEMBER = Gone(10003), Gone(10007)


@pytest.fixture
def group_bot(monkeypatch, tmp_path):
    fake_discord = unittest.mock.MagicMock()
    fake_discord.DMChannel, fake_discord.HTTPException, fake_discord.NotFound = DirectChannel, Refused, Gone
    client = fake_discord.Client.return_value
    client.event = lambda function: function
    client.user = types.SimpleNamespace(id=1)
    client.fetch_channel = unittest.mock.AsyncMock(side_effect=UNKNOWN_CHANNEL)
    commands = fake_discord.app_commands
    commands.CommandTree.return_value.command = commands.CommandTree.return_value.context_menu = as_written
    commands.describe = commands.allowed_installs = commands.allowed_contexts = as_written
    monkeypatch.setitem(sys.modules, "discord", fake_discord)
    monkeypatch.setitem(sys.modules, "discord.app_commands", commands)
    monkeypatch.setitem(sys.modules, "aiohttp", types.SimpleNamespace(ClientError=type("ClientError", (Exception,), {})))
    monkeypatch.delenv("DISCORD_MEMBERS_INTENT", raising=False)
    for name, value in (("DISCORD_BOT_TOKEN", "bot-token"), ("DISCORD_OWNER_ID", str(OWNER)), ("ARTY_API_KEY", "brain-key")):
        monkeypatch.setenv(name, value)
    sys.modules.pop("arty_discord", None)
    module = importlib.import_module("arty_discord")
    module.channels = {901: types.SimpleNamespace(name="climbing"), 902: types.SimpleNamespace(name="books")}
    module.server = types.SimpleNamespace(id=900, name="Climbers", owner_id=SAM, fetch_member=unittest.mock.AsyncMock(),
                                          get_channel_or_thread=module.channels.get)
    client.get_guild = lambda guild_id: module.server if guild_id == 900 else None
    module.brain, module.clock = GroupBrain(CHANNEL_GROUP), [1000.0]
    module.groups_with_memory.add(CHANNEL_GROUP)
    module.owner_chats, module.private = [], types.SimpleNamespace(send=unittest.mock.AsyncMock())
    module.private.get_partial_message = lambda number: types.SimpleNamespace(channel=module.private)
    client.fetch_user = unittest.mock.AsyncMock(return_value=types.SimpleNamespace(create_dm=unittest.mock.AsyncMock(return_value=module.private)))
    monkeypatch.setattr(module, "brain_call", module.brain)
    monkeypatch.setattr(module, "ask_brain", lambda messages, channel_key: module.owner_chats.append(messages) or "As before.")
    monkeypatch.setattr(module, "CARD_RETRY_SECONDS", 0)
    monkeypatch.setattr(module, "time", types.SimpleNamespace(monotonic=lambda: module.clock[0], time=lambda: module.clock[0]))
    monkeypatch.setattr(module, "GROUP_CHECKS_FILE", tmp_path / "group-checks.json")
    monkeypatch.setattr(module, "UNANSWERED_FILE", tmp_path / "unanswered.json")
    monkeypatch.setattr(module, "OWED_FILE", tmp_path / "answers-to-send.json")
    yield module
    sys.modules.pop("arty_discord", None)


def run(group_bot, step):
    async def until_closed():
        result = await step
        while group_bot.closing or group_bot.going_on:
            await group_bot.asyncio.gather(*group_bot.closing, *group_bot.going_on)
            await group_bot.asyncio.sleep(0)
        return result

    return group_bot.asyncio.run(until_closed())


def switch_off_everywhere(group_bot):
    group_bot.brain.on.clear()
    group_bot.groups_with_memory.clear()


def person(user_id, name="Sam", bot=False):
    return types.SimpleNamespace(id=user_id, display_name=name, bot=bot)


def written(group_bot, text, author=SAM, **more):
    channel = types.SimpleNamespace(id=901, typing=Typing, send=unittest.mock.AsyncMock())
    fields = {"author": person(author), "webhook_id": None, "channel": channel, "guild": group_bot.server,
              "mentions": [group_bot.client.user], "content": f"<@1> {text}", "message_snapshots": [], "reference": None, "id": 77,
              "reply": unittest.mock.AsyncMock(return_value=SENT), "type": "MessageType.default", "attachments": []}
    return types.SimpleNamespace(**{**fields, **more})


def say(group_bot, text, author=SAM, **more):
    message = written(group_bot, text, author, **more)
    run(group_bot, group_bot.on_message(message))
    return [call.args[0] for call in message.reply.await_args_list]


def command_of(group_bot, user, in_private=False, **fields):
    return types.SimpleNamespace(**{
        "id": 78, "user": person(user), "guild": None if in_private else group_bot.server, "channel_id": 901, "followup": types.SimpleNamespace(send=unittest.mock.AsyncMock(return_value=SENT)),
        "response": unittest.mock.AsyncMock(), "delete_original_response": unittest.mock.AsyncMock(),
        "context": types.SimpleNamespace(guild=not in_private, dm_channel=in_private, private_channel=False), **fields})


def use_command(group_bot, command, user, *args, in_private=False, **options):
    interaction = command_of(group_bot, user, in_private)
    run(group_bot, command(interaction, *args, **options))
    return interaction


def told(interaction):
    return [(call.args[0], call.kwargs["ephemeral"]) for call in interaction.followup.send.await_args_list]


def test_a_mention_in_a_group_carries_the_numeric_id_and_the_name_only_as_text(group_bot):
    assert say(group_bot, "I live in Leeds") == ["Reply 1"]
    [asked] = group_bot.brain.asked
    assert (asked["client"], asked["group"], asked["own_words"], asked["private"]) == ("discord", CHANNEL_GROUP, True, False)
    assert asked["speaker"] == {"id": "discord:11", "name": "Sam"}


def test_the_brain_is_told_when_the_owner_speaks_in_a_group(group_bot):
    say(group_bot, "hello", OWNER)
    say(group_bot, "hello")
    assert [asked["from_owner"] for asked in group_bot.brain.asked] == [True, False]


FORWARDED = types.SimpleNamespace(type="MessageReferenceType.forward")
A_FILE = types.SimpleNamespace(filename="a.png", size=1, content_type="image/png", read=unittest.mock.AsyncMock(return_value=b"x"))
NOT_VOUCHED_FOR = ({"message_snapshots": [object()]}, {"reference": FORWARDED}, {"attachments": [A_FILE], "reference": FORWARDED}, {"type": "MessageType.made_up_later"})


@pytest.mark.parametrize("more, is_vouched_for", [({}, True), ({"type": "MessageType.reply"}, True), ({"attachments": [A_FILE]}, True), *((more, False) for more in NOT_VOUCHED_FOR)])
def test_the_bot_vouches_only_for_what_it_knows_was_typed(group_bot, monkeypatch, more, is_vouched_for):
    monkeypatch.setattr(group_bot.arty_bot, "upload_to_brain", lambda *upload: "brain-a")
    say(group_bot, "yes", **more)
    assert [asked["own_words"] for asked in group_bot.brain.asked] == [is_vouched_for]
    say(group_bot, "yes", OWNER, **alone_with_the_bot(), **more)
    assert [messages[-1].get("own_words", False) for messages in group_bot.owner_chats] == [is_vouched_for]


def replying_to(text, author):
    return types.SimpleNamespace(type="MessageReferenceType.default", resolved=types.SimpleNamespace(content=text, author=types.SimpleNamespace(id=author)))


def test_the_brain_is_told_when_an_answer_is_not_to_artys_last_message(group_bot):
    arty_id = group_bot.client.user.id
    say(group_bot, "hello", OWNER, **alone_with_the_bot())
    [key] = group_bot.histories
    question = "Shall I delete the gym note?"
    for reference, answers_another in ((None, False), (replying_to(question, arty_id), False), (replying_to("Shall I delete ~/old?", arty_id), True),
                                       (replying_to(question, SAM), True), (types.SimpleNamespace(type="MessageReferenceType.default", resolved=None), True)):
        group_bot.histories[key] = [{"role": "user", "content": "notes?"}, {"role": "assistant", "content": question}]
        say(group_bot, "yes", OWNER, **alone_with_the_bot(), reference=reference)
        assert group_bot.owner_chats[-1][-1].get("answers_another", False) is answers_another


def test_the_command_is_vouched_for_and_another_message_is_not(group_bot):
    for in_private in (True, False):
        use_command(group_bot, group_bot.arty, OWNER, "yes", in_private=in_private)
        use_command(group_bot, group_bot.ask_about_message, OWNER, written(group_bot, "yes"), in_private=in_private)
    assert ["own_words" in messages[-1] for messages in group_bot.owner_chats] == [True, False]
    assert [asked["own_words"] for asked in group_bot.brain.asked] == [True, False]


def test_the_owner_in_a_group_with_group_memory_is_one_more_person(group_bot):
    say(group_bot, "hello", OWNER)
    use_command(group_bot, group_bot.arty, OWNER, "hello")
    assert [asked["speaker"]["id"] for asked in group_bot.brain.asked] == ["discord:42"] * 2
    assert group_bot.owner_chats == []


def test_the_owners_private_reply_in_a_server_is_heard_by_others_too(group_bot):
    interaction = use_command(group_bot, group_bot.arty, OWNER, "hello", private=True)
    assert told(interaction) == [("Reply 1", True)]
    assert [asked["private"] for asked in group_bot.brain.asked] == [True] and group_bot.owner_chats == []


def test_what_someone_says_privately_is_marked_and_left_out_of_the_conversation(group_bot):
    interaction = use_command(group_bot, group_bot.arty, SAM, "I like tea", private=True)
    assert told(interaction) == [("Reply 1", True)]
    assert [asked["private"] for asked in group_bot.brain.asked] == [True]
    say(group_bot, "hello")
    assert [message["content"] for message in group_bot.brain.asked[-1]["messages"][1:]] == ["hello"]


def test_with_group_memory_off_strangers_cause_no_call_and_no_reply(group_bot):
    switch_off_everywhere(group_bot)
    assert say(group_bot, "hello") == []
    refused = use_command(group_bot, group_bot.arty, SAM, "hello")
    refused.response.send_message.assert_awaited_once_with(group_bot.NOT_YOURS, ephemeral=True)
    assert told(use_command(group_bot, group_bot.groupmemory, ALEX, True)) == [(group_bot.GROUP_MEMORY_NOT_YOURS, True)]
    assert (group_bot.owner_chats, group_bot.brain.calls) == ([], [])
    group_bot.server.fetch_member.assert_not_awaited()


def test_with_group_memory_off_the_owner_is_answered_as_one_whom_others_hear(group_bot):
    switch_off_everywhere(group_bot)
    assert say(group_bot, "hello", OWNER) == ["Reply 1"]
    interaction = use_command(group_bot, group_bot.arty, OWNER, "hello")
    interaction.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
    assert told(interaction) == [("Reply 2", False)]
    group_bot.brain.failures = 99
    assert say(group_bot, "hello", OWNER) == [group_bot.GROUP_ANSWER_FAILED]
    assert [asked["from_owner"] for asked in group_bot.brain.asked] == [True, True] and group_bot.owner_chats == []


def test_a_group_the_brain_switched_off_goes_quiet_for_strangers(group_bot):
    group_bot.brain.on.clear()
    group_bot.group_histories[CHANNEL_GROUP, ALEX] = ["a"]
    assert say(group_bot, "hello") == []
    assert (group_bot.groups_with_memory, group_bot.group_histories) == (set(), {})


def told_in_private(group_bot):
    return [call.args[0] for call in group_bot.private.send.await_args_list]


def test_in_a_group_the_brain_switched_off_the_owner_gets_nothing_private_and_strangers_a_refusal(group_bot):
    group_bot.brain.on.clear()
    assert say(group_bot, "hello", OWNER) == ["Reply 1"] and group_bot.owner_chats == []
    assert told(use_command(group_bot, group_bot.arty, SAM, "hello")) == [(group_bot.NOT_YOURS, False)]
    assert (told_in_private(group_bot), group_bot.groups_with_memory) == ([], set())


@pytest.mark.parametrize("closes_at", [0, 1, 2])
@pytest.mark.parametrize("opens_again", [False, True])
@pytest.mark.parametrize("user", [OWNER, SAM])
def test_a_command_whose_group_closes_gets_no_further_part(group_bot, monkeypatch, user, opens_again, closes_at):
    monkeypatch.setattr(group_bot, "chunks", lambda text: ["one", "two"])
    in_a_thread = group_bot.asyncio.to_thread

    async def close():
        await group_bot.set_group(CHANNEL_GROUP, False)
        if opens_again:
            await group_bot.set_group(CHANNEL_GROUP, True)

    async def to_thread(function, *given):
        if function is group_bot.ask_in_group and closes_at == 0:
            await close()
        return await in_a_thread(function, *given)

    async def send(part, **more):
        if part == {1: "one", 2: "two"}.get(closes_at):
            await group_bot.asyncio.wait([group_bot.asyncio.create_task(close())])

    monkeypatch.setattr(group_bot, "asyncio", types.SimpleNamespace(**{**vars(group_bot.asyncio), "to_thread": to_thread}))
    monkeypatch.setattr(group_bot, "in_a_thread_for", lambda user, function, *given: to_thread(function, *given))
    monkeypatch.setattr(group_bot, "owner_is_here", unittest.mock.AsyncMock(return_value=True))
    interaction = command_of(group_bot, user)
    interaction.followup.send.side_effect = send
    run(group_bot, group_bot.arty(interaction, "hello"))
    parts = ["one", "two"][:closes_at] or ([] if user == OWNER else [group_bot.NOT_YOURS])
    assert [part for part, _ in told(interaction)] == parts
    assert told_in_private(group_bot) == [group_bot.NOT_ANSWERED_THERE] * (user == OWNER)
    assert interaction.delete_original_response.await_count == (user == OWNER and closes_at < 2)


def test_a_command_that_can_not_be_taken_back_is_still_told_in_private(group_bot, monkeypatch):
    interaction = command_of(group_bot, OWNER)

    async def close(**options):
        await group_bot.set_group(CHANNEL_GROUP, False)

    interaction.response.defer.side_effect = close
    interaction.delete_original_response.side_effect = Refused()
    run(group_bot, group_bot.arty(interaction, "hello"))
    assert (told(interaction), group_bot.brain.asked) == ([], [])
    assert told_in_private(group_bot) == [group_bot.NOT_ANSWERED_THERE]


def test_a_server_the_bot_is_not_in_never_has_group_memory(group_bot):
    group_bot.groups_with_memory.add("discord:77.901")
    elsewhere = types.SimpleNamespace(id=77, owner_id=SAM)
    assert not group_bot.has_group_memory(elsewhere, 901)
    line, changed = run(group_bot, group_bot.switch_group_memory(elsewhere, 902, person(OWNER), True))
    assert (line, changed) == (group_bot.GROUP_MEMORY_NOT_YOURS, False)


def test_bots_webhooks_and_other_peoples_direct_messages_are_ignored(group_bot):
    assert say(group_bot, "I live in Leeds", author=SAM, webhook_id=5) == []
    bot_message = written(group_bot, "I live in Leeds")
    bot_message.author = person(7, bot=True)
    run(group_bot, group_bot.on_message(bot_message))
    assert say(group_bot, "hello", channel=DirectChannel()) == []
    assert group_bot.brain.asked == []


def test_forwarded_words_are_not_their_own(group_bot):
    say(group_bot, "I live in Leeds", message_snapshots=[object()])
    assert [asked["own_words"] for asked in group_bot.brain.asked] == [False]


def test_a_forwarded_yes_reaches_the_brain_as_someone_elses_word(group_bot):
    say(group_bot, "yes", OWNER, **alone_with_the_bot(), message_snapshots=["snapshot"])
    [asked] = group_bot.owner_chats
    assert group_bot.OTHER_PERSON_NOTE in asked[0]["content"] and asked[-1]["content"] == "yes"


def test_each_persons_conversation_is_their_own(group_bot):
    say(group_bot, "I live in Leeds", SAM)
    say(group_bot, "hello", ALEX)
    say(group_bot, "and now?", SAM)
    said = [[message["content"] for message in asked["messages"][1:]] for asked in group_bot.brain.asked]
    assert said == [["I live in Leeds"], ["hello"], ["I live in Leeds", "Reply 1", "and now?"]]


def test_forgetting_while_an_answer_is_being_written_is_not_undone(group_bot):
    say(group_bot, "I live in Leeds")
    group_bot.brain.while_asked = lambda: group_bot.group_histories.pop((CHANNEL_GROUP, SAM), None)
    say(group_bot, "Any ideas?")
    assert (CHANNEL_GROUP, SAM) not in group_bot.group_histories


def test_a_forgotten_person_has_no_conversation_left(group_bot):
    say(group_bot, "I live in Leeds")
    group_bot.brain.keep_history = False
    say(group_bot, "forget what I said")
    assert (CHANNEL_GROUP, SAM) not in group_bot.group_histories


def test_switching_is_told_once_to_everyone_and_only_owners_may(group_bot):
    switch_off_everywhere(group_bot)
    assert told(use_command(group_bot, group_bot.groupmemory, ALEX, True)) == [(group_bot.GROUP_MEMORY_NOT_YOURS, True)]
    assert group_bot.brain.on == set()
    assert told(use_command(group_bot, group_bot.groupmemory, SAM, True)) == [(group_bot.SWITCHED, True), (group_bot.GROUP_MEMORY_ON, False)]
    assert told(use_command(group_bot, group_bot.groupmemory, OWNER, True)) == [("Group memory was already on here.", True)]
    assert say(group_bot, "hello") == ["Reply 1"]


@pytest.mark.parametrize("on", [True, False])
def test_switching_drops_every_conversation_of_that_channel_only(group_bot, on):
    group_bot.group_histories.update({(CHANNEL_GROUP, SAM): ["a"], (CHANNEL_GROUP, ALEX): ["b"], ("discord:900.902", SAM): ["c"]})
    use_command(group_bot, group_bot.groupmemory, OWNER, on)
    assert set(group_bot.group_histories) == {("discord:900.902", SAM)}


@pytest.mark.parametrize("trouble", [Gone, Refused, TimeoutError])
def test_a_server_owner_cannot_switch_it_on_without_the_bots_owner_there(group_bot, trouble):
    switch_off_everywhere(group_bot)
    group_bot.server.fetch_member.side_effect = trouble()
    use_command(group_bot, group_bot.groupmemory, SAM, True)
    assert group_bot.brain.on == set()


def test_the_owner_lists_and_switches_off_groups_in_a_direct_message(group_bot):
    group_bot.brain.on.add("discord:77.5")
    [(listed, _)] = told(use_command(group_bot, group_bot.groupmemory, OWNER, in_private=True))
    assert "Climbers / climbing: 900.901" in listed and ": 77.5" in listed
    use_command(group_bot, group_bot.groupmemory, SAM, False, "900.901", in_private=True)
    use_command(group_bot, group_bot.groupmemory, OWNER, True, "900.901", in_private=True)
    assert len(group_bot.brain.on) == 2
    assert told(use_command(group_bot, group_bot.groupmemory, OWNER, False, " 900.901 ", in_private=True)) == [(group_bot.GROUP_MEMORY_OFF, True)]
    assert (group_bot.brain.on, group_bot.groups_with_memory) == ({"discord:77.5"}, set())


def test_the_owners_presence_is_checked_again_after_five_minutes(group_bot):
    for seconds in (0, 299, 1):
        group_bot.clock[0] += seconds
        assert len(say(group_bot, "hello")) == 1
    assert group_bot.server.fetch_member.await_count == 2
    group_bot.brain.on.add("discord:900.902")
    group_bot.server.fetch_member.side_effect = UNKNOWN_MEMBER
    group_bot.clock[0] += 300
    assert say(group_bot, "hello") == []
    assert (group_bot.brain.on, group_bot.groups_with_memory) == (set(), set())


def test_the_slash_command_checks_the_owners_presence_too(group_bot):
    group_bot.server.fetch_member.side_effect = UNKNOWN_MEMBER
    refused = use_command(group_bot, group_bot.arty, SAM, "hello")
    refused.response.send_message.assert_awaited_once_with(group_bot.NOT_YOURS, ephemeral=True)
    assert (group_bot.brain.asked, group_bot.brain.on) == ([], set())


DAY = 24 * 3600


def started_again(group_bot):
    group_bot.owner_seen.clear()
    group_bot.groups_with_memory.clear()
    group_bot.groups_with_memory.update(group_bot.groups_on())


def test_a_check_that_keeps_failing_pauses_at_once_and_deletes_only_after_a_week(group_bot):
    group_bot.server.fetch_member.side_effect = Refused()
    group_bot.group_histories[CHANNEL_GROUP, SAM] = ["a"]
    for seconds in (0, 70 * 60, 3 * DAY, 4 * DAY - 70 * 60 - 1):
        group_bot.clock[0] += seconds
        started_again(group_bot)
        assert say(group_bot, "hello") == []
        run(group_bot, group_bot.check_groups())
        assert (group_bot.brain.asked, group_bot.brain.on) == ([], {CHANNEL_GROUP})
    assert group_bot.group_histories[CHANNEL_GROUP, SAM] == ["a"]
    group_bot.clock[0] += 1
    assert say(group_bot, "hello") == []
    assert group_bot.brain.on == set()
    use_command(group_bot, group_bot.groupmemory, OWNER, True)
    assert say(group_bot, "hello") == []
    assert group_bot.brain.on == {CHANNEL_GROUP}


@pytest.mark.parametrize("answer", ["the check works", "the owner speaks", "the owner uses the command"])
def test_any_answer_starts_the_week_again(group_bot, answer):
    group_bot.server.fetch_member.side_effect = Refused()
    say(group_bot, "hello")
    group_bot.clock[0] += 6 * DAY
    if answer == "the check works":
        group_bot.server.fetch_member.side_effect = None
        say(group_bot, "hello")
        group_bot.server.fetch_member.side_effect = Refused()
    elif answer == "the owner speaks":
        say(group_bot, "", OWNER, mentions=[], content="just chatting")
        say(group_bot, "hello")
    else:
        use_command(group_bot, group_bot.arty, OWNER, "hello")
    assert len(group_bot.brain.asked) == 1
    group_bot.clock[0] += 2 * DAY
    assert say(group_bot, "hello") == []
    assert group_bot.brain.on == {CHANNEL_GROUP}


def test_a_not_found_that_is_not_about_the_member_or_channel_deletes_nothing(group_bot):
    group_bot.server.fetch_member.side_effect = Gone(0)
    assert say(group_bot, "hello") == []
    group_bot.server.fetch_member.side_effect = None
    group_bot.brain.on.add("discord:900.903")
    group_bot.client.fetch_channel.side_effect = Gone(0)
    run(group_bot, group_bot.check_groups())
    assert group_bot.brain.on == {CHANNEL_GROUP, "discord:900.903"}


def test_nothing_is_checked_or_deleted_while_the_bot_is_not_connected(group_bot):
    group_bot.brain.on.add("discord:77.5")
    group_bot.client.is_ready.return_value = False
    run(group_bot, group_bot.check_groups())
    assert group_bot.brain.on == {CHANNEL_GROUP, "discord:77.5"}


@pytest.mark.parametrize("saved", ["", "{", "[]", '{"900": "x"}', '{"900": 99999999999}'])
def test_a_damaged_or_future_clock_starts_again_instead_of_deleting(group_bot, saved):
    group_bot.GROUP_CHECKS_FILE.write_text(saved)
    group_bot.server.fetch_member.side_effect = Refused()
    for seconds, still_on in ((0, {CHANNEL_GROUP}), (7 * DAY, set())):
        group_bot.clock[0] += seconds
        say(group_bot, "hello")
        assert group_bot.brain.on == still_on


def test_a_check_that_hangs_counts_as_failing(group_bot, monkeypatch):
    async def never_answers(user_id):
        await group_bot.asyncio.sleep(60)

    monkeypatch.setattr(group_bot, "GROUP_CHECK_SECONDS", 0.05)
    group_bot.server.fetch_member = never_answers
    assert say(group_bot, "hello") == []
    assert group_bot.brain.on == {CHANNEL_GROUP}


def test_the_owner_leaving_is_acted_on_at_once(group_bot):
    say(group_bot, "hello")
    for user, left in ((SAM, set()), (OWNER, {CHANNEL_GROUP})):
        payload = types.SimpleNamespace(guild_id=900, user=person(user))
        run(group_bot, group_bot.on_raw_member_remove(payload))
        assert group_bot.brain.on == {CHANNEL_GROUP} - left
    assert say(group_bot, "hello") == []


def test_leaving_a_server_deletes_what_was_kept_there_even_after_a_failure(group_bot):
    group_bot.brain.on |= {"discord:900.902", "discord:9001.5", "telegram:-1001"}
    group_bot.group_histories[CHANNEL_GROUP, SAM] = []
    group_bot.brain.failures = 2
    run(group_bot, group_bot.on_guild_remove(group_bot.server))
    assert group_bot.brain.on == {"discord:9001.5", "telegram:-1001"}
    assert group_bot.group_histories == {}


def test_a_deleted_channel_or_thread_loses_what_was_kept_there(group_bot):
    group_bot.brain.on |= {"discord:900.902", "discord:900.903"}
    run(group_bot, group_bot.on_guild_channel_delete(types.SimpleNamespace(id=901, guild=group_bot.server)))
    assert group_bot.brain.on == {"discord:900.902", "discord:900.903"}
    run(group_bot, group_bot.on_raw_thread_delete(types.SimpleNamespace(guild_id=900, thread_id=903)))
    assert group_bot.brain.on == {"discord:900.902"}


def test_the_start_learns_where_it_is_on_and_deletes_left_servers_and_deleted_threads(group_bot):
    group_bot.groups_with_memory.clear()
    group_bot.brain.on |= {"discord:77.5", "discord:900.903", "telegram:-1001"}
    run(group_bot, group_bot.check_groups())
    assert group_bot.brain.on == {CHANNEL_GROUP, "telegram:-1001"}
    assert group_bot.groups_with_memory == {CHANNEL_GROUP}


def test_an_archived_thread_or_a_trouble_at_discord_does_not_count_as_deleted(group_bot):
    group_bot.brain.on |= {"discord:900.903"}
    for answer in (None, Refused()):
        group_bot.client.fetch_channel.side_effect = answer
        run(group_bot, group_bot.check_groups())
        assert group_bot.brain.on == {CHANNEL_GROUP, "discord:900.903"}


def test_the_regular_check_switches_off_a_quiet_server_the_owner_left(group_bot):
    group_bot.server.fetch_member.side_effect = UNKNOWN_MEMBER
    run(group_bot, group_bot.check_groups())
    assert group_bot.brain.on == set()


def test_being_ready_starts_the_regular_check_once(group_bot, monkeypatch):
    started = []

    async def nothing():
        started.append(True)

    monkeypatch.setattr(group_bot, "follow_groups", nothing)
    monkeypatch.setattr(group_bot, "follow_cards", nothing)
    monkeypatch.setattr(group_bot, "update_avatar", nothing)
    group_bot.tree.sync = unittest.mock.AsyncMock(return_value=[])

    async def ready_twice():
        await group_bot.on_ready()
        await group_bot.on_ready()
        await group_bot.asyncio.gather(*group_bot.following_cards)

    group_bot.asyncio.run(ready_twice())
    assert len(started) == 4


def test_the_members_intent_is_asked_for_only_when_set(group_bot, monkeypatch):
    assert group_bot.intents.members is False
    monkeypatch.setenv("DISCORD_MEMBERS_INTENT", "on")
    sys.modules.pop("arty_discord")
    assert importlib.import_module("arty_discord").intents.members is True


def test_files_in_a_group_with_group_memory_are_never_fetched_or_answered(group_bot):
    file = unittest.mock.Mock(size=70, filename="cat.png", content_type="image/png", read=unittest.mock.AsyncMock())
    for author in (OWNER, SAM):
        assert say(group_bot, "", author, attachments=[file]) == []
    assert say(group_bot, "look", OWNER, attachments=[file]) == ["Reply 1"]
    group_bot.brain.on.clear()
    assert say(group_bot, "look", OWNER, attachments=[file]) == ["Reply 2"]
    file.read.assert_not_awaited()
    assert group_bot.brain.asked[0]["messages"][-1]["content"] == "look" and group_bot.owner_chats == []


@pytest.mark.parametrize("kind, is_named", [("image/png", True), ("video/mp4", True), ("text/plain", False), (None, False)])
def test_the_brain_hears_that_a_picture_came_with_the_words(group_bot, kind, is_named):
    file = unittest.mock.Mock(size=70, filename="cat", content_type=kind, read=unittest.mock.AsyncMock())
    assert say(group_bot, "look", OWNER, attachments=[file]) == ["Reply 1"]
    assert ("came_with_a_picture" in group_bot.brain.asked[0]["messages"][-1]) == is_named
    assert [kept for history in group_bot.group_histories.values() for kept in history if "came_with_a_picture" in kept] == []


def test_a_stranger_in_a_group_is_never_in_the_list_of_unanswered_messages(group_bot):
    listed = []
    group_bot.brain.while_asked = lambda: listed.append(list(group_bot.unanswered))
    say(group_bot, "hello")
    assert (listed, group_bot.UNANSWERED_FILE.exists()) == ([[]], False)
    say(group_bot, "hello", OWNER)
    assert listed == [[], [[901, 77, CHANNEL_GROUP, True]]]


@pytest.mark.parametrize("author, line", [(OWNER, "Stopped."), (SAM, "Reply 1")])
def test_only_the_owners_stop_ends_an_answer_that_goes_out_in_a_group(group_bot, author, line):
    group_bot.going_out[CHANNEL_GROUP].append(unittest.mock.Mock())
    assert say(group_bot, "stop", author) == [line]
    assert group_bot.going_out[CHANNEL_GROUP][0].cancel.called == (author == OWNER)


def test_an_answer_to_a_command_can_be_stopped_while_it_goes_out(group_bot, monkeypatch):
    seen = []
    monkeypatch.setattr(group_bot, "until_sent", unittest.mock.AsyncMock(side_effect=lambda *sent, **more: seen.append(len(group_bot.going_out[CHANNEL_GROUP]))))
    use_command(group_bot, group_bot.arty, OWNER, "hello", private=True)
    assert seen == [1] and not group_bot.going_out[CHANNEL_GROUP]


def test_a_yes_in_a_command_counts_only_for_an_answer_shown_before_it(group_bot):
    def ask(prompt, number, shown_as):
        interaction = command_of(group_bot, OWNER, in_private=True, id=number)
        interaction.followup.send.return_value = types.SimpleNamespace(id=shown_as)
        run(group_bot, group_bot.arty(interaction, prompt))
        return [line for line, _ in told(interaction)]

    ask("notes?", 10, 21)
    assert ask("yes", 20, 22) == [group_bot.YES_TOO_EARLY] and len(group_bot.owner_chats) == 1
    assert ask("yes", 23, 24) == [group_bot.ANSWER_BELOW, "As before."] and "answers_another" not in group_bot.owner_chats[-1][-1]


@pytest.mark.parametrize("prompt, parts", [("notes?", 1), ("a lot", 3)])
def test_the_answer_to_a_command_never_fills_the_older_thinking_message(group_bot, monkeypatch, prompt, parts):
    monkeypatch.setattr(group_bot, "chunks", lambda text: [text] * (parts if text == "As before." else 1))
    numbers = iter([21, 30, 31, 32])
    interaction = command_of(group_bot, OWNER, in_private=True, id=20)
    interaction.followup.send.side_effect = lambda words, **more: types.SimpleNamespace(id=next(numbers))
    run(group_bot, group_bot.arty(interaction, prompt, private=True))
    for number, line in ((25, group_bot.YES_TOO_EARLY), (40, "As before.")):
        yes = command_of(group_bot, OWNER, in_private=True, id=number)
        run(group_bot, group_bot.arty(yes, "yes"))
        assert told(yes)[-1] == (line, False)
    assert len(group_bot.owner_chats) == 2 and "answers_another" not in group_bot.owner_chats[-1][-1]
    assert told(interaction) == [(group_bot.ANSWER_BELOW, True)] * (parts == 1) + [("As before.", True)] * parts


def test_a_command_past_the_limit_is_answered_at_once_and_only_for_its_sender(group_bot):
    may_answer = threading.Event()
    group_bot.brain.while_asked = lambda: may_answer.wait(10)
    commands = [command_of(group_bot, SAM, id=number) for number in range(5)]

    async def chat():
        tasks = [group_bot.asyncio.create_task(group_bot.arty(each, "hello")) for each in commands]
        for _ in range(20):
            await group_bot.asyncio.sleep(0)
        shown = [each.response.defer.await_count for each in commands]
        may_answer.set()
        await group_bot.asyncio.gather(*tasks)
        return shown

    assert run(group_bot, chat()) == [1, 1, 1, 0, 0]
    for each in commands[3:]:
        each.response.send_message.assert_awaited_once_with(group_bot.TOO_MANY_WAITING, ephemeral=True)
    assert len(group_bot.brain.asked) == 3 and group_bot.asked_by_others == []
