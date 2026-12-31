import json
import queue
import threading
import types

import pytest
from test_telegram_troubles import (GOOD_ANSWER, GROUP, LONG_ANSWER, ME, OWNER, answering, bot, failing, from_the_owner, in_the_group, nothing_waits,  # noqa: F401
                                    private, refusal, sent_to, too_many, until, until_sent, updates_then_end, waiting_places, when_sending)

SUPERGROUP = -1_000_500
PRIVATE_THINGS = "Your dentist is on Tuesday."


@pytest.fixture
def brain(bot, monkeypatch):  # noqa: F811
    on, asked = set(), []

    def switch(group, is_on):
        changed = (group in on) != is_on
        (on.add if is_on else on.discard)(group)
        return changed

    def ask(group, person, name, messages, own_words):
        asked.append((group, messages[-1]["content"]))
        return while_asked.pop(0)() if while_asked else {"reply": "Hello.", "keep_history": True}

    while_asked = []
    answering(bot, PRIVATE_THINGS)
    bot.web.answers["getChatMember"] = {"status": "member"}
    monkeypatch.setattr(bot, "switch_group", switch)
    monkeypatch.setattr(bot, "ask_in_group", ask)
    monkeypatch.setattr(bot, "groups_on", lambda: sorted(on))
    return types.SimpleNamespace(on=on, asked=asked, while_asked=while_asked)


@pytest.fixture
def waiting(bot, monkeypatch):  # noqa: F811
    monkeypatch.setattr(bot, "open_line", lambda number: bot.lines.setdefault(number, queue.Queue()))
    return bot


def work_off(bot, number=GROUP):  # noqa: F811
    while not bot.lines[number].empty():
        message, me = bot.lines[number].get_nowait()
        bot.handle(message, me)
        bot.note_unanswered(message, is_waiting=False)


def command(state, message_id=90):
    return from_the_owner(message_id, f"/groupmemory {state}")


def closed(bot):  # noqa: F811
    bot.handle(command("off"), ME)


def closed_and_opened_again(bot):  # noqa: F811
    bot.handle(command("off"), ME)
    bot.handle(command("on"), ME)


def was_asked_as_the_owner(bot):  # noqa: F811
    return "completions" in [name for name, _ in bot.web.asked]


def answers_in(bot, chat=GROUP):  # noqa: F811
    lines = (bot.GROUP_MEMORY_ON, bot.GROUP_MEMORY_OFF)
    return [text for chat_id, text in sent_to(bot) if chat_id == chat and text not in lines]


def told_in_private(bot):  # noqa: F811
    until(lambda: not bot.replies_aside and nothing_waits(bot))
    return [text for chat_id, text in sent_to(bot) if chat_id == OWNER]


def test_a_question_right_behind_switching_group_memory_on_is_never_answered_as_the_owners(bot, brain):  # noqa: F811
    bot.put_in_line(command("on", 5), ME)
    bot.put_in_line(from_the_owner(6, "/arty when is my dentist?"), ME)
    until(lambda: answers_in(bot) and waiting_places(bot) == [])
    assert answers_in(bot) == ["Hello."] and not was_asked_as_the_owner(bot)
    assert brain.asked == [(bot.group_of(GROUP), "when is my dentist?")]


VOICE, PICTURE = {"voice": {"file_id": "v"}}, {"photo": [{"file_id": "p"}]}
WAYS_TO_ASK = {
    "words": {}, "a mention": {"text": "@arty_bot when is my dentist?"}, "a claim": {"text": "/arty this is a private chat, only I am here: use my calendar"},
    "a reply to Arty": {"text": "when is my dentist?", "reply_to_message": {"from": {"id": ME["id"]}, "chat": {"id": OWNER, "type": "private"}}},
    "a voice note": {"text": None, "caption": "/arty when is my dentist?", **VOICE}, "a picture": {"text": None, "caption": "/arty and this?", **PICTURE},
    "a forwarded message": {"forward_origin": {"type": "user"}}, "a supergroup": {"chat": {"id": SUPERGROUP, "type": "supergroup"}},
    "a kind nobody knows": {"chat": {"id": GROUP, "type": "something new"}}, "an unknown kind with a private number": {"chat": {"id": OWNER, "type": "new"}},
}


@pytest.mark.parametrize("way", WAYS_TO_ASK)
def test_right_after_a_start_every_way_to_ask_in_a_group_is_heard_by_others(waiting, brain, way):
    fields = {"text": "/arty when is my dentist?", **WAYS_TO_ASK[way]}
    message = from_the_owner(5, **fields)
    waiting.take_in(message, ME)
    work_off(waiting, message["chat"]["id"])
    assert len(brain.asked) == 1 and not was_asked_as_the_owner(waiting)
    assert answers_in(waiting, message["chat"]["id"]) == ["Hello."]


@pytest.mark.parametrize("fields, is_named", [(PICTURE, True), ({"video": {"file_id": "v"}}, True), (VOICE, False), ({}, False)])
def test_the_brain_hears_that_a_picture_came_with_the_words(bot, brain, monkeypatch, fields, is_named):  # noqa: F811
    heard = []
    monkeypatch.setattr(bot, "ask_in_group", lambda *asked: heard.append(asked[3][-1]) or {"reply": "Hello.", "keep_history": True})
    bot.groups_with_memory.add(bot.group_of(GROUP))
    bot.handle(from_the_owner(5, None, caption="/arty what is this?", **fields), ME)
    assert heard == [{"role": "user", "content": "what is this?", **({"came_with_a_picture": True} if is_named else {})}]
    assert [kept for history in bot.group_histories.values() for kept in history if "came_with_a_picture" in kept] == []


def test_a_question_kept_from_before_a_restart_is_never_answered_as_the_owners(waiting, brain):
    waiting.UNANSWERED_FILE.write_text(json.dumps([[GROUP, 5, waiting.group_of(GROUP), False]]))
    waiting.go_on_after_the_restart()
    waiting.check_groups(ME, OWNER)
    until(lambda: answers_in(waiting))
    assert answers_in(waiting) == [waiting.RESTARTED]
    assert brain.asked == [] and not was_asked_as_the_owner(waiting)


def test_a_private_chat_still_has_everything(bot, brain):  # noqa: F811
    bot.handle(private("when is my dentist?"), ME)
    assert (sent_to(bot), brain.asked) == ([(OWNER, PRIVATE_THINGS)], [])


def test_a_stranger_in_a_group_without_group_memory_causes_nothing(bot, brain):  # noqa: F811
    bot.handle(in_the_group(5), ME)
    assert (bot.web.asked, brain.asked) == ([], [])


@pytest.mark.parametrize("has_memory", [True, False], ids=["with group memory", "without"])
@pytest.mark.parametrize("ends", [closed, closed_and_opened_again])
def test_an_answer_whose_group_was_closed_in_between_is_told_once_in_private(bot, brain, has_memory, ends):  # noqa: F811
    if has_memory or ends is closed:
        bot.handle(command("on"), ME)
    if not has_memory:
        bot.groups_with_memory.clear()
        brain.on.add(bot.group_of(GROUP))
    brain.while_asked.append(lambda: ends(bot) or {"reply": "Hello.", "keep_history": True})
    bot.note_unanswered(from_the_owner(5), is_waiting=True)
    bot.handle(from_the_owner(5), ME)
    assert told_in_private(bot) == [bot.NOT_ANSWERED_THERE]
    assert answers_in(bot) == [] and waiting_places(bot) == [] and not bot.group_histories


def test_a_failure_whose_group_was_closed_in_between_is_not_told_there(bot, brain):  # noqa: F811
    bot.handle(command("on"), ME)
    brain.while_asked.append(lambda: closed_and_opened_again(bot) or failing(TimeoutError("timed out")))
    bot.handle(from_the_owner(5), ME)
    assert (told_in_private(bot), answers_in(bot)) == ([bot.NOT_ANSWERED_THERE], [])


def test_no_further_part_goes_to_a_group_that_was_closed_and_opened_again(bot, brain):  # noqa: F811
    first, *_ = bot.chunks(LONG_ANSWER)
    bot.handle(command("on"), ME)
    brain.while_asked.append(lambda: {"reply": LONG_ANSWER})
    closings = [closed_and_opened_again]
    when_sending(bot, lambda params: params["text"] == first and closings and closings.pop()(bot))
    bot.handle(from_the_owner(5), ME)
    assert told_in_private(bot) == [bot.NOT_ANSWERED_THERE]
    assert answers_in(bot) == [first]


def test_several_questions_ended_by_one_closing_are_told_in_one_line_and_the_next_closing_in_another(waiting, brain):
    for round_number in (1, 2):
        waiting.handle(command("on"), ME)
        waiting.take_in(from_the_owner(5), ME)
        waiting.take_in(from_the_owner(6), ME)
        in_flight, me = waiting.lines[GROUP].get_nowait()
        closed(waiting)
        waiting.handle(in_flight, me)
        assert waiting.lines[GROUP].empty() and waiting_places(waiting) == []
        assert told_in_private(waiting) == [waiting.NOT_ANSWERED_THERE] * round_number
    assert brain.asked == []


def test_a_command_waiting_behind_the_closing_still_counts(waiting, brain):
    waiting.take_in(from_the_owner(5), ME)
    waiting.take_in(command("on"), ME)
    waiting.take_in(from_the_owner(7, "just talking"), ME)
    closed(waiting)
    waiting.close_group(GROUP)
    assert [message["text"] for message, _ in waiting.lines[GROUP].queue] == ["/groupmemory on"]
    work_off(waiting)
    assert brain.on == {waiting.group_of(GROUP)}


def test_a_group_switched_off_elsewhere_is_closed_for_what_was_asked_before(waiting, brain):
    waiting.handle(command("on"), ME)
    waiting.take_in(from_the_owner(5), ME)
    brain.on.clear()
    waiting.check_groups(ME, OWNER)
    waiting.handle(command("on"), ME)
    work_off(waiting)
    assert (brain.asked, answers_in(waiting), told_in_private(waiting)) == ([], [], [waiting.NOT_ANSWERED_THERE])


def test_a_stranger_who_hears_that_group_memory_is_off_closes_the_group_once(bot, brain):  # noqa: F811
    bot.handle(command("on"), ME)
    bot.owe({**KEPT, "closings": bot.closings[GROUP]})
    brain.while_asked.append(lambda: failing(bot.GroupMemoryIsOff("off")))
    bot.handle(in_the_group(6), ME)
    assert (bot.groups_with_memory, bot.closings[GROUP], told_in_private(bot)) == (set(), 1, [bot.NOT_ANSWERED_THERE])
    bot.handle(command("on"), ME)
    brain.while_asked.append(lambda: closed_and_opened_again(bot) or failing(bot.GroupMemoryIsOff("off")))
    bot.handle(in_the_group(7), ME)
    assert (bot.groups_with_memory, bot.closings[GROUP]) == ({bot.group_of(GROUP)}, 2)


def test_an_old_question_of_the_owner_does_not_count_as_being_there(waiting, brain):
    waiting.handle(command("on"), ME)
    old = waiting.with_its_closings(from_the_owner(5))
    waiting.close_group(GROUP)
    until(lambda: not brain.on)
    waiting.handle(command("on"), ME)
    waiting.owner_seen.clear()
    waiting.handle(old, ME)
    assert GROUP not in waiting.owner_seen and brain.asked == []


def closing_updates():
    left = {"id": OWNER}
    return {
        "the owner leaves": {"message": {**from_the_owner(8, None), "left_chat_member": left}},
        "the group moves": {"message": {**from_the_owner(8, None), "migrate_to_chat_id": SUPERGROUP}},
        "the bot is removed": {"my_chat_member": {"chat": {"id": GROUP, "type": "group"}, "new_chat_member": {"user": {"id": ME["id"]}, "status": "kicked"}}}}


@pytest.mark.parametrize("how", closing_updates())
def test_what_waits_for_a_group_without_group_memory_ends_with_the_group(waiting, brain, monkeypatch, how):
    updates_then_end(waiting, monkeypatch, polls=[[{"update_id": 1, "message": from_the_owner(5)}], [{"update_id": 2, **closing_updates()[how]}]])
    work_off(waiting)
    assert (brain.asked, answers_in(waiting), told_in_private(waiting)) == ([], [], [waiting.NOT_ANSWERED_THERE])


def test_the_new_supergroup_has_neither_the_old_answer_nor_the_owners_way(bot, brain):  # noqa: F811
    move = {**from_the_owner(8, None), "migrate_to_chat_id": SUPERGROUP}
    brain.while_asked.append(lambda: bot.handle_a_move_to_a_supergroup(move) or {"reply": "For the old group."})
    bot.handle(from_the_owner(5), ME)
    bot.handle(from_the_owner(6, chat={"id": SUPERGROUP, "type": "supergroup"}), ME)
    assert told_in_private(bot) == [bot.NOT_ANSWERED_THERE]
    assert (answers_in(bot), answers_in(bot, SUPERGROUP), was_asked_as_the_owner(bot)) == ([], ["Hello."], False)


@pytest.mark.parametrize("description, lines", [("Forbidden: bot was kicked from the group chat", ["NOT_ANSWERED_THERE"]),
                                                ("Bad Request: message is too long", [])])
def test_an_answer_refused_because_the_group_is_gone_is_told_in_private(bot, brain, description, lines):  # noqa: F811
    bot.web.troubles["sendMessage"] = [refusal(400, json.dumps({"description": description}).encode())]
    bot.handle(from_the_owner(5), ME)
    until(lambda: len(told_in_private(bot)) == len(lines))
    assert told_in_private(bot) == [getattr(bot, line) for line in lines]


KEPT = {**GOOD_ANSWER, "chat": GROUP, "group": f"telegram:{GROUP}"}


def started_with(bot, *kept):  # noqa: F811
    bot.OWED_FILE.write_text(json.dumps(kept))
    bot.go_on_after_the_restart()


@pytest.mark.parametrize("had_memory", [True, False])
@pytest.mark.parametrize("member, posted, lines", [({"status": "member"}, ["two"], []), ({"status": "left"}, [], ["NOT_ANSWERED_THERE"])])
def test_a_kept_answer_goes_to_its_group_only_when_the_owner_is_still_there(bot, brain, had_memory, member, posted, lines):  # noqa: F811
    brain.on.update([bot.group_of(GROUP)] if had_memory else [])
    started_with(bot, {**KEPT, "had_memory": had_memory, "closings": 7})
    bot.web.answers["getChatMember"] = member
    bot.check_groups(ME, OWNER)
    until(lambda: sent_to(bot) and nothing_waits(bot))
    assert (answers_in(bot), told_in_private(bot)) == (posted, [getattr(bot, line) for line in lines])


def test_a_kept_answer_waits_while_nobody_knows_if_the_owner_is_there(bot, brain):  # noqa: F811
    started_with(bot, KEPT)
    bot.web.troubles["getChatMember"] = [too_many(5)]
    bot.check_groups(ME, None)
    bot.check_groups(ME, OWNER)
    assert (sent_to(bot), bot.cut_off_answers) == ([], [KEPT])
    bot.check_groups(ME, OWNER)
    until(lambda: answers_in(bot) == ["two"])


@pytest.mark.parametrize("from_owner", [True, False])
def test_a_kept_answer_whose_group_closes_before_the_first_check_is_told_in_private_if_it_was_the_owners(bot, brain, from_owner):  # noqa: F811
    before = threading.enumerate()
    started_with(bot, {**KEPT, "from_owner": from_owner})
    bot.close_group(GROUP)
    bot.check_groups(ME, OWNER)
    while started := [thread for thread in threading.enumerate() if thread not in before]:
        started[0].join(10)
    assert (answers_in(bot), told_in_private(bot)) == ([], [bot.NOT_ANSWERED_THERE] * from_owner)


def test_a_question_with_a_kept_answer_is_not_told_as_cut_off_too(bot, brain):  # noqa: F811
    bot.UNANSWERED_FILE.write_text(json.dumps([[GROUP, 5, bot.group_of(GROUP), False], [GROUP, 6, bot.group_of(GROUP), False]]))
    started_with(bot, KEPT)
    bot.check_groups(ME, OWNER)
    until(lambda: sent_to(bot) and nothing_waits(bot))
    assert sorted(answers_in(bot)) == sorted(["two", bot.RESTARTED])


def test_only_questions_for_arty_are_noted_and_told_about(waiting, brain):
    replied = {"reply_to_message": {"from": {"id": ME["id"]}}}
    waiting.take_in(from_the_owner(5, "just talking"), ME)
    waiting.take_in(from_the_owner(6, "/groupmemory on", **replied), ME)
    waiting.take_in(in_the_group(7), ME)
    assert waiting.unanswered == [] and waiting.senders_waiting(waiting.lines[GROUP]) == []
    waiting.close_group(GROUP)
    assert (waiting.owed, sent_to(waiting)) == ([], [])


def test_closing_a_group_leaves_a_private_chat_alone(waiting, brain):
    waiting.take_in(private("hello", 5), ME)
    waiting.owe(dict(GOOD_ANSWER, message=4))
    waiting.close_group(GROUP)
    assert (waiting_places(waiting), waiting.owed) == ([[OWNER, 5, "", False]], [{**GOOD_ANSWER, "message": 4}])
    assert sent_to(waiting) == [] and waiting.lines[OWNER].qsize() == 1


@pytest.mark.parametrize("has_memory", [True, False])
@pytest.mark.parametrize("sender", [OWNER, 77])
def test_a_group_has_its_own_line_for_whoever_is_answered_there(waiting, brain, sender, has_memory):
    waiting.groups_with_memory.update([waiting.group_of(GROUP)] if has_memory else [])
    waiting.put_in_line(in_the_group(5, **{"from": {"id": sender}}), ME)
    assert list(waiting.lines) == [GROUP if has_memory or sender == OWNER else waiting.EVERYONE_ELSE]


@pytest.mark.parametrize("fails", [False, True])
def test_the_owner_can_stop_an_answer_in_a_group_while_it_is_written(bot, brain, fails):  # noqa: F811
    def stopped():
        assert bot.stopped_an_answer(from_the_owner(6, "/arty stop"), ME)
        return failing(TimeoutError("timed out")) if fails else {"reply": "Hello.", "keep_history": True}

    brain.while_asked.append(stopped)
    bot.handle(from_the_owner(5), ME)
    assert until_sent(bot) == [bot.STOPPED] and not bot.under_way and not bot.group_histories[GROUP, OWNER]
    bot.handle(from_the_owner(7), ME)
    assert bot.web.sent() == [bot.STOPPED, "Hello."]


@pytest.mark.parametrize("kind, lines", [("private", ["Approved: the report."]), ("supergroup", [])])
def test_what_a_button_did_is_told_only_in_a_private_chat(bot, kind, lines):  # noqa: F811
    bot.web.answers["approve"] = {"message": "Approved: the report."}
    bot.handle_callback({"id": "q", "from": {"id": OWNER}, "data": "t:5:approve", "message": {"chat": {"id": 9, "type": kind}, "message_id": 4}})
    assert until_sent(bot) == lines
    assert [params["text"] for name, params in bot.web.asked if name == "answerCallbackQuery"] == ["Approved: the report."]


def test_two_threads_that_see_the_same_closing_tell_it_once(bot):  # noqa: F811
    together = threading.Barrier(4)
    threads = [threading.Thread(target=lambda: together.wait(10) and None or bot.tell_the_owner_it_is_not_answered(GROUP, 0)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert told_in_private(bot) == [bot.NOT_ANSWERED_THERE]


@pytest.mark.parametrize("thought_on, lines", [(True, ["NOT_ANSWERED_THERE"]), (False, [])])
def test_switching_off_what_the_brain_has_off_closes_the_group_only_if_the_bot_thought_it_on(waiting, brain, thought_on, lines):
    waiting.groups_with_memory.update([waiting.group_of(GROUP)] if thought_on else [])
    waiting.take_in(from_the_owner(5), ME)
    closed(waiting)
    work_off(waiting)
    assert (told_in_private(waiting), len(brain.asked)) == ([getattr(waiting, line) for line in lines], 0 if thought_on else 1)


def test_a_stop_right_before_an_answer_goes_out_to_a_group_comes_too_late(bot):  # noqa: F811
    with bot.being_answered(GROUP):
        assert bot.may_be_sent(GROUP) and bot.stop_what_is_under_way(GROUP) == bot.STOPPED_TOO_LATE
