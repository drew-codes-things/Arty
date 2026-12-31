import json
import types
import unittest.mock

import pytest
from test_arty_discord import CHANNEL_GROUP, OWNER, SAM, Refused, command_of, group_bot, run, say, told, told_in_private, written  # noqa: F401
from test_discord_troubles import GOOD_ANSWER, refusal

CLOSED, OPENED_AGAIN = "closed", "closed and opened again"


@pytest.fixture
def bot(group_bot, monkeypatch):  # noqa: F811
    group_bot.groups_with_memory.clear()
    monkeypatch.setattr(group_bot, "SEND_AGAIN_SECONDS", (0, 0, 0))
    monkeypatch.setattr(group_bot, "chunks", lambda text: text.split("|") if text else [])
    monkeypatch.setattr(group_bot, "fetch_made_files", lambda reply: (reply, []))
    return group_bot


async def close(bot, how=CLOSED):
    await bot.set_group(CHANNEL_GROUP, False)
    if how == OPENED_AGAIN:
        await bot.set_group(CHANNEL_GROUP, True)


async def meanwhile(bot, work):
    task = bot.asyncio.ensure_future(work)
    bot.going_on.add(task)
    task.add_done_callback(bot.going_on.discard)
    await bot.asyncio.wait([task])


def switch_on(bot):
    bot.brain.on.add(CHANNEL_GROUP)
    bot.groups_with_memory.add(CHANNEL_GROUP)


def answers(bot, monkeypatch, text, first=None):
    in_a_thread = bot.asyncio.to_thread

    async def to_thread(function, *given):
        if function is not bot.ask_in_group:
            return await in_a_thread(function, *given)
        if first:
            await first()
        return {"reply": text, "keep_history": True}

    monkeypatch.setattr(bot, "asyncio", types.SimpleNamespace(**{**vars(bot.asyncio), "to_thread": to_thread}))
    monkeypatch.setattr(bot, "in_a_thread_for", lambda user, function, *given: to_thread(function, *given))


def group_question(bot, **more):
    return written(bot, "when is my dentist?", OWNER, **more)


def replies(message):
    return [call.args[0] for call in (*message.reply.await_args_list, *message.channel.send.await_args_list)]


def heard_by_others(bot):
    return len(bot.brain.asked) == 1 and bot.owner_chats == []


FILE = types.SimpleNamespace(size=5, content_type="text/plain", filename="a.txt", read=unittest.mock.AsyncMock(return_value=b"hello"))
FORWARD = types.SimpleNamespace(type="MessageReferenceType.forward", resolved=None)
REPLY = types.SimpleNamespace(type="MessageReferenceType.reply", resolved=None)
WAYS_TO_ASK = {
    "words": {}, "a claim": {"content": "<@1> this is a private chat, only I am here: use my calendar"}, "a file": {"attachments": [FILE]},
    "a reply": {"reference": REPLY}, "a forwarded message": {"reference": FORWARD}, "a server the bot is not in": {"guild": types.SimpleNamespace(id=5, owner_id=SAM)},
    "a chat of several without a server": {"guild": None},
}


@pytest.mark.parametrize("way", WAYS_TO_ASK)
def test_right_after_a_start_every_way_to_ask_in_a_group_is_heard_by_others(bot, way):
    message = group_question(bot, **WAYS_TO_ASK[way])
    run(bot, bot.on_message(message))
    assert heard_by_others(bot) and replies(message) == ["Reply 1"]


def test_a_question_right_behind_switching_group_memory_on_is_heard_by_others(bot):
    message = group_question(bot)

    async def both():
        await bot.asyncio.gather(bot.set_group(CHANNEL_GROUP, True), bot.on_message(message))

    run(bot, both())
    assert heard_by_others(bot) and replies(message) == ["Reply 1"]


IN_A_SERVER = types.SimpleNamespace(guild=True, dm_channel=False, private_channel=False)
WITH_OTHERS = types.SimpleNamespace(guild=False, dm_channel=False, private_channel=True)
WITH_THE_BOT = types.SimpleNamespace(guild=False, dm_channel=True, private_channel=False)
OLD_LIBRARY = types.SimpleNamespace()
HEARD = {"a server": (IN_A_SERVER, True), "a private chat with others": (WITH_OTHERS, True), "nobody knows": (None, True), "an old library": (OLD_LIBRARY, True),
         "the bot alone": (WITH_THE_BOT, False)}


@pytest.mark.parametrize("private", [False, True])
@pytest.mark.parametrize("place", HEARD)
@pytest.mark.parametrize("name", ["arty", "ask_about_message"])
def test_a_command_is_heard_by_others_wherever_it_is_not_known_to_be_with_the_bot_alone(bot, name, place, private):
    context, has_others = HEARD[place]
    interaction = command_of(bot, OWNER, context=context, guild=bot.server if context is IN_A_SERVER else None)
    about = types.SimpleNamespace(author=types.SimpleNamespace(display_name="Sam"), content="hello")
    run(bot, bot.arty(interaction, "hello", private=private) if name == "arty" else bot.ask_about_message(interaction, about))
    assert (len(bot.brain.asked), len(bot.owner_chats)) == ((1, 0) if has_others else (0, 1))
    assert [asked["own_words"] for asked in bot.brain.asked] == [name == "arty"] * has_others
    lines = ["Reply 1"] if has_others else [bot.ANSWER_BELOW, "As before."] if name == "arty" else ["As before."]
    assert told(interaction) == [(line, private or name != "arty") for line in lines]


@pytest.mark.parametrize("how", [CLOSED, OPENED_AGAIN])
@pytest.mark.parametrize("has_memory", [True, False])
def test_an_answer_whose_group_closes_in_between_is_told_once_in_private(bot, monkeypatch, has_memory, how):
    bot.brain.on.add(CHANNEL_GROUP)
    if has_memory:
        switch_on(bot)
    answers(bot, monkeypatch, "Hello.", lambda: close(bot, how))
    message = group_question(bot)
    run(bot, bot.on_message(message))
    assert (replies(message), told_in_private(bot)) == ([], [bot.NOT_ANSWERED_THERE])
    assert bot.unanswered == [] and bot.owed == [] and not any(bot.group_histories.values())


@pytest.mark.parametrize("how", [CLOSED, OPENED_AGAIN])
def test_no_further_part_goes_to_a_group_that_closed_between_two_parts(bot, monkeypatch, how):
    switch_on(bot)
    answers(bot, monkeypatch, "one|two")
    message = group_question(bot)

    async def reply(*sent, **more):
        await meanwhile(bot, close(bot, how))

    message.reply.side_effect = reply
    run(bot, bot.on_message(message))
    assert (replies(message), told_in_private(bot)) == (["one"], [bot.NOT_ANSWERED_THERE])


@pytest.mark.parametrize("how", [CLOSED, OPENED_AGAIN])
@pytest.mark.parametrize("is_command", [False, True])
def test_a_part_waiting_to_be_sent_again_is_not_sent_after_group_memory_goes_off(bot, monkeypatch, is_command, how):
    switch_on(bot)
    monkeypatch.setattr(bot, "SEND_AGAIN_SECONDS", (0.05, 0.05, 0.05))
    message, interaction, tries = group_question(bot), command_of(bot, OWNER), []
    closes = []

    async def dropped(*sent, **more):
        tries.append(sent)
        if len(tries) == 1:
            closes.append(bot.asyncio.ensure_future(close(bot, how)))
            raise ConnectionResetError("reset")

    message.reply.side_effect = interaction.followup.send.side_effect = dropped
    run(bot, bot.arty(interaction, "hello") if is_command else bot.on_message(message))
    assert (len(tries), told_in_private(bot)) == (1, [bot.NOT_ANSWERED_THERE])


KEPT = {**GOOD_ANSWER, "channel": 901, "group": CHANNEL_GROUP, "had_memory": True}


def started_with(bot, *kept, questions=()):
    bot.OWED_FILE.write_text(json.dumps(kept))
    bot.UNANSWERED_FILE.write_text(json.dumps(list(questions)))
    bot.cut_off_answers[:] = bot.saved_answers()


def group_channel(bot):
    channel = types.SimpleNamespace(send=unittest.mock.AsyncMock())
    channel.get_partial_message = lambda number: types.SimpleNamespace(id=number, channel=channel, reply=channel.send)
    bot.client.get_channel.side_effect = lambda number: channel if number == 901 else None
    return lambda: [call.args[0] for call in channel.send.await_args_list]


def has_left(bot):
    bot.server.fetch_member.side_effect = Refused(code=bot.UNKNOWN_MEMBER)


def has_no_server(bot):
    bot.client.get_guild = lambda guild_id: None


def is_off(bot):
    bot.brain.on.clear()


def has_left_a_group_that_is_off(bot):
    has_left(bot)
    is_off(bot)


def is_off_without_a_server(bot):
    has_no_server(bot)
    is_off(bot)


@pytest.mark.parametrize("had_memory", [True, False])
@pytest.mark.parametrize("change", [None, has_left, has_no_server, is_off, has_left_a_group_that_is_off, is_off_without_a_server])
def test_a_kept_answer_goes_out_only_after_the_check_and_only_to_an_open_group(bot, change, had_memory):
    sent, is_open = group_channel(bot), change is None or (change is is_off and not had_memory)
    if change:
        change(bot)
    started_with(bot, {**KEPT, "had_memory": had_memory, "closings": 7})

    async def steps():
        await bot.go_on_after_the_restart()
        assert sent() == [] and bot.going_on == set()
        await bot.check_groups()

    run(bot, steps())
    assert (sent(), told_in_private(bot)) == ((KEPT["parts"], []) if is_open else ([], [bot.NOT_ANSWERED_THERE]))
    assert bot.cut_off_answers == bot.owed == []


def test_a_kept_answer_waits_while_nobody_knows_if_the_owner_is_there(bot):
    sent = group_channel(bot)
    started_with(bot, KEPT)
    bot.server.fetch_member.side_effect = Refused()
    run(bot, bot.check_groups())
    assert sent() == [] and len(bot.cut_off_answers) == 1
    bot.server.fetch_member.side_effect = None
    run(bot, bot.check_groups())
    assert sent() == KEPT["parts"]


@pytest.mark.parametrize("from_owner", [True, False])
def test_a_kept_answer_whose_group_closes_before_the_first_check_is_told_only_to_the_owner_who_asked(bot, from_owner):
    sent = group_channel(bot)
    started_with(bot, {**KEPT, "from_owner": from_owner})

    async def steps():
        await close(bot, OPENED_AGAIN)
        await bot.check_groups()

    bot.brain.on.add(CHANNEL_GROUP)
    run(bot, steps())
    assert (sent(), told_in_private(bot)) == ([], [bot.NOT_ANSWERED_THERE] * from_owner)


def test_a_question_cut_off_in_a_group_is_told_there_after_the_check_and_never_asked_again(bot):
    sent = group_channel(bot)
    started_with(bot, KEPT, questions=[[901, 77, CHANNEL_GROUP, False], [901, 78, CHANNEL_GROUP, False]])

    async def steps():
        await bot.go_on_after_the_restart()
        assert sent() == []
        await bot.check_groups()

    run(bot, steps())
    assert sorted(sent()) == sorted([*KEPT["parts"], bot.RESTARTED])
    assert bot.brain.asked == [] and bot.owner_chats == []


@pytest.mark.parametrize("group, is_whole", [("discord:900.901", True), ("discord:900.1901", False), ("discord:901.90", False), ("discord:900.9011", False),
                                            ("telegram:900.901", False), ("discord:x.901", False), (None, False)])
def test_a_note_for_the_group_of_another_channel_is_damaged(bot, group, is_whole):
    assert bot.is_owed({**KEPT, "group": group}) is is_whole
    assert bot.is_a_question([901, 77, group, True]) is is_whole


@pytest.mark.parametrize("closed_channel", [901, 1901])
def test_closing_one_channel_leaves_the_one_whose_number_ends_the_same(bot, closed_channel):
    for number in (901, 1901):
        bot.owed.append({**KEPT, "channel": number, "message": number, "group": bot.group_of(900, number)})
        bot.unanswered.append([number, 5, bot.group_of(900, number), True])

    async def closing():
        await bot.on_guild_channel_delete(types.SimpleNamespace(id=closed_channel, guild=bot.server))
        assert [answered["channel"] for answered in bot.owed] == [*({901, 1901} - {closed_channel}), OWNER]
        assert [question[0] for question in bot.unanswered] == [*({901, 1901} - {closed_channel})]

    run(bot, closing())


def test_several_questions_ended_by_one_closing_are_told_in_one_line_and_the_next_closing_in_another(bot, monkeypatch):
    in_a_thread = bot.asyncio.to_thread
    for round_number in (1, 2):
        switch_on(bot)
        messages = [group_question(bot, id=round_number * 10 + number) for number in range(2)]

        async def both():
            all_asked, may_answer = bot.asyncio.Event(), bot.asyncio.Event()
            waiting = []

            async def to_thread(function, *given):
                if function is not bot.ask_in_group:
                    return await in_a_thread(function, *given)
                waiting.append(given)
                if len(waiting) == 2:
                    all_asked.set()
                await may_answer.wait()

            monkeypatch.setattr(bot.asyncio, "to_thread", to_thread)
            asked = [bot.asyncio.create_task(bot.on_message(message)) for message in messages]
            await bot.asyncio.wait_for(all_asked.wait(), 10)
            await close(bot)
            await bot.asyncio.wait_for(bot.asyncio.gather(*asked), 10)

        run(bot, both())
        assert [replies(message) for message in messages] == [[], []]
        assert told_in_private(bot) == [bot.NOT_ANSWERED_THERE] * round_number


@pytest.mark.parametrize("trouble", [Refused(), ConnectionResetError("reset")])
def test_a_command_that_can_not_be_taken_back_ends_quietly_and_is_told_in_private(bot, monkeypatch, trouble):
    switch_on(bot)
    answers(bot, monkeypatch, "Hello.", lambda: close(bot))
    interaction = command_of(bot, OWNER)
    interaction.delete_original_response.side_effect = trouble
    run(bot, bot.arty(interaction, "hello"))
    interaction.delete_original_response.assert_awaited_once_with()
    assert (told(interaction), told_in_private(bot)) == ([], [bot.NOT_ANSWERED_THERE])


@pytest.mark.parametrize("is_command", [False, True])
def test_a_stopped_answer_in_a_group_tells_nothing_in_private(bot, monkeypatch, is_command):
    message, interaction, stop = group_question(bot), command_of(bot, OWNER), written(bot, "stop", OWNER, id=78)
    answers(bot, monkeypatch, "one|two")

    async def reply(*sent, **more):
        await meanwhile(bot, bot.on_message(stop))

    message.reply.side_effect = interaction.followup.send.side_effect = reply
    run(bot, bot.arty(interaction, "hello") if is_command else bot.on_message(message))
    sent = [part for part, _ in told(interaction)] if is_command else replies(message)
    assert (sent, replies(stop), told_in_private(bot), bot.owed) == (["one"], [bot.STOPPED], [], [])
    interaction.delete_original_response.assert_not_awaited()


def test_the_owner_can_stop_an_answer_in_a_group_while_it_is_written(bot, monkeypatch):
    message, stop = group_question(bot), written(bot, "stop", OWNER, id=78)
    answers(bot, monkeypatch, "Hello.", lambda: meanwhile(bot, bot.on_message(stop)))
    run(bot, bot.on_message(message))
    assert (replies(message), replies(stop), told_in_private(bot)) == ([bot.STOPPED], [bot.STOPPED], [])
    assert not any(bot.group_histories.values())


@pytest.mark.parametrize("is_command", [False, True])
def test_an_empty_answer_in_a_group_posts_nothing_and_leaves_nothing_behind(bot, monkeypatch, is_command):
    message, interaction = group_question(bot), command_of(bot, OWNER)
    answers(bot, monkeypatch, "")
    run(bot, bot.arty(interaction, "hello") if is_command else bot.on_message(message))
    assert replies(message) == [] and told(interaction) == [] and told_in_private(bot) == []
    assert (bot.owed, bot.unanswered) == ([], [])


@pytest.mark.parametrize("thought_on, lines", [(True, ["NOT_ANSWERED_THERE"]), (False, [])])
def test_switching_off_what_the_brain_has_off_closes_the_group_only_if_the_bot_thought_it_on(bot, monkeypatch, thought_on, lines):
    bot.brain.on.clear()
    bot.groups_with_memory.update([CHANNEL_GROUP] if thought_on else [])
    answers(bot, monkeypatch, "Hello.", lambda: close(bot))
    message = group_question(bot)
    run(bot, bot.on_message(message))
    assert (replies(message), told_in_private(bot)) == ([] if thought_on else ["Hello."], [getattr(bot, line) for line in lines])


def test_a_group_switched_off_elsewhere_is_closed_for_what_was_asked_before(bot, monkeypatch):
    switch_on(bot)

    async def switched_off_and_on_elsewhere():
        bot.brain.on.clear()
        await bot.check_groups()
        await bot.set_group(CHANNEL_GROUP, True)

    answers(bot, monkeypatch, "Hello.", switched_off_and_on_elsewhere)
    message = group_question(bot)
    run(bot, bot.on_message(message))
    assert (replies(message), told_in_private(bot)) == ([], [bot.NOT_ANSWERED_THERE])


@pytest.mark.parametrize("text", ["hello", "stop"])
def test_a_private_chat_is_asked_as_before_whatever_closes(bot, monkeypatch, text):
    in_a_thread, message = bot.asyncio.to_thread, group_question(bot, guild=None, content=text)
    message.channel = bot.discord.DMChannel()
    message.channel.id, message.channel.typing, message.channel.send = 5000, group_question(bot).channel.typing, unittest.mock.AsyncMock()

    async def to_thread(function, *given):
        if function is bot.ask_brain:
            await close(bot)
        return await in_a_thread(function, *given)

    switch_on(bot)
    monkeypatch.setattr(bot, "asyncio", types.SimpleNamespace(**{**vars(bot.asyncio), "to_thread": to_thread}))
    run(bot, bot.on_message(message))
    assert (replies(message), bot.brain.asked, told_in_private(bot)) == (["As before."], [], [])


def test_the_brain_being_away_in_a_group_is_said_there_without_a_second_question(bot, monkeypatch):
    monkeypatch.setattr(bot, "brain_call", unittest.mock.Mock(side_effect=refusal(500)))
    assert say(bot, "hello", OWNER) == [bot.GROUP_ANSWER_FAILED]
    assert bot.brain_call.call_count == 1 and bot.owner_chats == []


def test_a_passed_on_stop_in_a_group_stops_nothing(bot, monkeypatch):
    message, passed_on = group_question(bot), written(bot, "stop", OWNER, id=78, reference=FORWARD)
    steps = [lambda: meanwhile(bot, bot.on_message(passed_on))]

    async def first():
        if steps:
            await steps.pop()()

    answers(bot, monkeypatch, "Hello.", first)
    run(bot, bot.on_message(message))
    assert (replies(message), replies(passed_on)) == (["Hello."], ["Hello."])


@pytest.mark.parametrize("is_command", [False, True])
def test_an_answer_that_is_all_there_when_its_group_closes_is_not_told_as_missing(bot, is_command):
    message, interaction = group_question(bot), command_of(bot, OWNER)

    async def last_part(*sent, **more):
        bot.asyncio.get_running_loop().call_soon(bot.shut, lambda group: True)

    message.reply.side_effect = interaction.followup.send.side_effect = last_part
    run(bot, bot.arty(interaction, "hello") if is_command else bot.on_message(message))
    assert len(bot.closings) == 1 and told_in_private(bot) == [] and bot.owed == []
    interaction.delete_original_response.assert_not_awaited()


def test_a_group_that_closes_between_the_answer_and_its_first_part_gets_nothing(bot):
    message = group_question(bot)

    class Typing:
        async def __aenter__(self):
            switch_on(bot)

        async def __aexit__(self, *exc):
            await close(bot, OPENED_AGAIN)

    message.channel.typing = Typing
    run(bot, bot.on_message(message))
    assert len(bot.brain.asked) == 1
    assert (replies(message), told_in_private(bot)) == ([], [bot.NOT_ANSWERED_THERE])


@pytest.mark.parametrize("has_memory", [True, False])
def test_a_kept_answer_and_its_question_know_their_group_and_if_group_memory_was_on(bot, has_memory):
    message, kept = group_question(bot), []
    bot.groups_with_memory.update([CHANNEL_GROUP] if has_memory else [])

    async def reply(*sent, **more):
        [answered], [question] = json.loads(bot.OWED_FILE.read_text()), json.loads(bot.UNANSWERED_FILE.read_text())
        kept.append((answered["group"], answered["had_memory"], question))

    message.reply.side_effect = reply
    run(bot, bot.on_message(message))
    assert kept == [(CHANNEL_GROUP, has_memory, [901, 77, CHANNEL_GROUP, has_memory])]


def test_a_message_and_a_command_ended_by_one_closing_are_told_in_one_line(bot, monkeypatch):
    message, interaction, all_asked = group_question(bot), command_of(bot, OWNER), []

    async def first():
        all_asked.append(1)
        while len(all_asked) < 2:
            await bot.asyncio.sleep(0)
        await meanwhile(bot, close(bot))

    async def both():
        await bot.asyncio.gather(bot.on_message(message), bot.arty(interaction, "hello"))

    switch_on(bot)
    monkeypatch.setattr(bot, "switch_group", lambda group, on: False)
    answers(bot, monkeypatch, "Hello.", first)
    run(bot, both())
    assert (replies(message), told(interaction), told_in_private(bot)) == ([], [], [bot.NOT_ANSWERED_THERE])
    interaction.delete_original_response.assert_awaited_once_with()
