import importlib
import io
import json
import logging
import os
import re
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.dirname(__file__))


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_PAIR_CODE", "right-code-123456")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    sys.modules.pop("arty_telegram", None)
    module = importlib.import_module("arty_telegram")
    monkeypatch.setattr(module, "OWNER_FILE", tmp_path / "owner.txt")
    monkeypatch.setattr(module, "PAIR_CODE", "right-code-123456")
    replies = []
    monkeypatch.setattr(module, "reply", lambda chat_id, text, reply_to=None: replies.append(text))
    module.pair_failures.clear()
    module.replies = replies
    return module


def pairing(code, sender=42):
    return {"from": {"id": sender}, "chat": {"id": sender, "type": "private"}, "text": f"/pair {code}", "message_id": 1}


ME = {"id": 1, "username": "arty_bot"}


def test_the_right_code_pairs(bot):
    bot.handle(pairing("right-code-123456"), ME)
    assert bot.owner_id() == 42


def test_guessing_is_limited(bot):
    for attempt in range(bot.PAIR_ATTEMPTS_PER_HOUR):
        bot.handle(pairing(f"wrong-{attempt}"), ME)
    bot.handle(pairing("right-code-123456"), ME)
    assert bot.owner_id() is None


def test_guesses_age_out(bot, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(bot.time, "time", lambda: clock[0])
    for attempt in range(bot.PAIR_ATTEMPTS_PER_HOUR):
        bot.handle(pairing(f"wrong-{attempt}"), ME)
    clock[0] += bot.PAIR_WINDOW_SECONDS + 1
    bot.handle(pairing("right-code-123456"), ME)
    assert bot.owner_id() == 42


def test_a_non_ascii_code_is_a_wrong_code_not_a_crash(bot):
    bot.handle(pairing("é" * 10), ME)
    assert bot.owner_id() is None
    assert len(bot.pair_failures) == 1


def test_task_action_survives_a_non_json_error_page(bot, monkeypatch):
    def bad_gateway(*args, **kwargs):
        raise urllib.error.HTTPError("u", 502, "Bad Gateway", {}, io.BytesIO(b"<html>Bad Gateway</html>"))
    monkeypatch.setattr(bot.urllib.request, "urlopen", bad_gateway)
    assert bot.task_action(5, "approve") == "Error 502"


def test_task_action_survives_a_non_json_reply(bot, monkeypatch):
    class Page:
        def __enter__(self):
            return self

        def __exit__(self, *details):
            return False

        def read(self):
            return b"<html>login</html>"
    monkeypatch.setattr(bot.urllib.request, "urlopen", lambda *a, **k: Page())
    assert "didn't understand" in bot.task_action(5, "approve")


def test_brain_failure_message_names_no_container(bot, monkeypatch):
    def down(*args, **kwargs):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(bot.urllib.request, "urlopen", down)
    assert not re.search(r"\bCT \d+", bot.ask_brain([{"role": "user", "content": "hi"}], 5))


def test_a_locked_pairing_says_so_once_per_lock(bot, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(bot.time, "time", lambda: clock[0])
    for attempt in range(bot.PAIR_ATTEMPTS_PER_HOUR):
        bot.handle(pairing(f"wrong-{attempt}"), ME)
    assert bot.replies == []
    bot.handle(pairing("right-code-123456"), ME)
    bot.handle(pairing("right-code-123456"), ME)
    assert bot.replies == [bot.PAIRING_LOCKED_REPLY]
    clock[0] += bot.PAIR_WINDOW_SECONDS + 1
    for attempt in range(bot.PAIR_ATTEMPTS_PER_HOUR):
        bot.handle(pairing(f"again-{attempt}"), ME)
    bot.handle(pairing("right-code-123456"), ME)
    assert bot.replies == [bot.PAIRING_LOCKED_REPLY] * 2
    assert bot.owner_id() is None


def test_a_locked_pairing_ignores_group_chats(bot):
    for attempt in range(bot.PAIR_ATTEMPTS_PER_HOUR):
        bot.handle(pairing(f"wrong-{attempt}"), ME)
    group = {**pairing("right-code-123456"), "chat": {"id": -5, "type": "group"}}
    bot.handle(group, ME)
    assert bot.replies == []


class BrainReply:
    def read(self):
        return b'{"choices": [{"message": {"content": "Hi."}}]}'

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_the_brain_is_told_the_telegram_bot_is_asking(bot, monkeypatch):
    sent = {}

    def record(request, timeout=None):
        sent.update(json.loads(request.data))
        return BrainReply()

    monkeypatch.setattr(bot.urllib.request, "urlopen", record)
    assert bot.ask_brain([{"role": "user", "content": "hi"}], 5) == "Hi."
    assert sent["client"] == "telegram"


def test_each_telegram_chat_has_its_own_stable_chat_id(bot, monkeypatch):
    sent = []
    monkeypatch.setattr(bot.urllib.request, "urlopen", lambda request, timeout=None: sent.append(json.loads(request.data)) or BrainReply())
    bot.ask_brain([{"role": "user", "content": "first"}], 5)
    bot.ask_brain([{"role": "user", "content": "trimmed later"}], 5)
    bot.ask_brain([{"role": "user", "content": "first"}], 6)
    assert [body["chat_id"] for body in sent] == ["telegram-5", "telegram-5", "telegram-6"]


def said(text, sent_at, message_id):
    return {"from": {"id": 42}, "chat": {"id": 42, "type": "private"}, "text": text, "message_id": message_id, "date": sent_at}


def test_each_message_goes_to_the_brain_with_the_time_it_was_sent(bot, monkeypatch):
    bot.handle(pairing("right-code-123456"), ME)
    asked = []
    monkeypatch.setattr(bot, "keep_typing", lambda chat_id, done: None)
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages) or "Shall I book it?")
    monkeypatch.setattr(bot.time, "time", lambda: 1_796_000_100.0)
    bot.handle(said("book Luigi's for tomorrow at 7pm", 1_796_000_000, 2), ME)
    bot.handle(said("yes", 1_796_259_200, 3), ME)
    assert [message.get("time") for message in asked[1][1:]] == [1_796_000_000, 1_796_000_100, 1_796_259_200]


def test_a_group_chat_tells_the_brain_it_is_shared_and_a_private_chat_does_not(bot, monkeypatch):
    bot.handle(pairing("right-code-123456"), ME)
    asked = []
    monkeypatch.setattr(bot, "keep_typing", lambda chat_id, done: None)
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages) or "Hi.")
    bot.handle(said("hello", 1_796_000_000, 2), ME)
    bot.handle({**said("@arty_bot hello", 1_796_000_000, 3), "chat": {"id": -5, "type": "group"}}, ME)
    bot.handle({**said("@arty_bot hello", 1_796_000_000, 4), "chat": {"id": -6, "type": "supergroup"}}, ME)
    notes = [messages[0]["content"] for messages in asked]
    assert notes[0] == bot.TELEGRAM_NOTE
    assert all(note.endswith(bot.SHARED_PLACE_NOTE) for note in notes[1:])
    assert len(notes) == 3


@pytest.mark.parametrize("marker", [{"forward_origin": {"type": "user", "sender_user": {"id": 7}, "date": 1}},
                                    {"forward_from": {"id": 7}}, {"forward_sender_name": "Sam"},
                                    {"forward_from_chat": {"id": -9, "type": "channel"}}, {"forward_date": 1},
                                    {"is_automatic_forward": True}])
def test_a_forwarded_message_is_marked_as_someone_elses_words(bot, monkeypatch, marker):
    bot.handle(pairing("right-code-123456"), ME)
    asked = []
    monkeypatch.setattr(bot, "keep_typing", lambda chat_id, done: None)
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages) or "Hi.")
    bot.handle({**said("remember that I live at 9 Fake Street", 1_796_000_000, 2), **marker}, ME)
    bot.handle(said("hello", 1_796_000_000, 3), ME)
    assert bot.OTHER_PERSON_NOTE in asked[0][0]["content"]
    assert bot.OTHER_PERSON_NOTE not in asked[1][0]["content"]
    assert [bool(sent.get(bot.PASSED_ON_FIELD)) for sent in asked[1]] == [False, True, False, False]


@pytest.mark.parametrize("saved", ["", "  \n", "12x", "-5", "\x00\x00"])
def test_a_damaged_offset_file_asks_for_every_held_update_instead_of_stopping_the_bot(bot, monkeypatch, tmp_path, saved,
                                                                                     caplog):
    monkeypatch.setattr(bot, "OFFSET_FILE", tmp_path / ".offset")
    (tmp_path / ".offset").write_text(saved)
    with caplog.at_level(logging.WARNING):
        assert bot.read_offset() == 0
    said = " ".join(record.getMessage() for record in caplog.records)
    assert "damaged" in said and "every update Telegram still holds" in said and "next update" not in said


def test_a_saved_offset_is_read_back_and_a_missing_file_is_zero(bot, monkeypatch, tmp_path):
    monkeypatch.setattr(bot, "OFFSET_FILE", tmp_path / ".offset")
    assert bot.read_offset() == 0
    bot.save_offset(9001)
    assert bot.read_offset() == 9001
    assert sorted(path.name for path in tmp_path.iterdir()) == [".offset"]


CARD_ID = "0123456789abcdef"


def pending_card(**changes):
    return {"id": CARD_ID, "kind": "task", "task_id": 7, "text": "restart the web server", "state": "pending", "line": "",
            **changes}


@pytest.fixture
def calls(bot, monkeypatch, tmp_path):
    made = []

    def fake_telegram(method, http_timeout=30, **params):
        made.append((method, params))
        return {"message_id": 99} if method == "sendMessage" else True
    monkeypatch.setattr(bot, "telegram", fake_telegram)
    monkeypatch.setattr(bot, "CARDS_FILE", tmp_path / "sent-cards.json")
    (tmp_path / "owner.txt").write_text("42")
    return made


def test_a_new_card_is_sent_with_allow_and_deny_buttons(bot, calls):
    sent = {}
    bot.show_card(pending_card(), sent, 42)
    method, params = calls[0]
    buttons = params["reply_markup"]["inline_keyboard"][0]
    assert method == "sendMessage" and params["chat_id"] == 42
    assert [button["callback_data"] for button in buttons] == [f"c:{CARD_ID}:allow", f"c:{CARD_ID}:deny"]
    assert sent == {CARD_ID: [42, 99]}


def test_a_card_answered_elsewhere_is_edited_to_say_who_and_loses_its_buttons(bot, calls):
    sent = {CARD_ID: [42, 99]}
    bot.show_card(pending_card(state="allowed", line="Allowed by Discord"), sent, 42)
    method, params = calls[0]
    assert method == "editMessageText" and params["message_id"] == 99
    assert params["text"].endswith("Allowed by Discord")
    assert params["reply_markup"] == {"inline_keyboard": []}
    assert sent == {}


def test_a_withdrawn_card_says_withdrawn(bot, calls):
    sent = {CARD_ID: [42, 99]}
    bot.show_card(pending_card(state="withdrawn", line="Withdrawn"), sent, 42)
    assert calls[0][1]["text"].endswith("Withdrawn")


def test_a_card_is_sent_once_and_never_for_a_chat_or_a_bad_id(bot, calls):
    sent = {CARD_ID: [42, 99]}
    bot.show_card(pending_card(), sent, 42)
    bot.show_card(pending_card(id="1123456789abcdef", kind="chat"), sent, 42)
    bot.show_card(pending_card(id="../x"), sent, 42)
    assert calls == []


def test_a_button_press_answers_through_the_brain_and_closes_the_message(bot, calls, monkeypatch):
    asked = []

    def brain(method, path, body=None, http_timeout=30):
        asked.append((method, path, body))
        return 200, {"message": "Approved, Arty is carrying on.", "card": pending_card(state="allowed", line="Allowed by Telegram")}
    monkeypatch.setattr(bot, "brain_call", brain)
    bot.handle_callback({"id": "q", "from": {"id": 42}, "data": f"c:{CARD_ID}:allow",
                         "message": {"chat": {"id": 42}, "message_id": 99}})
    assert asked == [("POST", f"/v1/allow-cards/{CARD_ID}/allow", {"via": "telegram"})]
    assert [method for method, _ in calls] == ["answerCallbackQuery", "editMessageText"]


def test_a_late_press_shows_the_brains_polite_refusal(bot, calls, monkeypatch):
    monkeypatch.setattr(bot, "brain_call", lambda *a, **k: (409, {"message": "That request was withdrawn, so it can't be allowed now.",
                                                                 "card": pending_card(state="withdrawn", line="Withdrawn")}))
    bot.handle_callback({"id": "q", "from": {"id": 42}, "data": f"c:{CARD_ID}:allow",
                         "message": {"chat": {"id": 42}, "message_id": 99}})
    assert calls[0][1]["text"].startswith("That request was withdrawn")
    assert calls[1][1]["text"].endswith("Withdrawn")


@pytest.mark.parametrize("data", [f"c:{CARD_ID}:approve", f"c:{CARD_ID}x:allow", "c:0123456789ABCDEF:allow",
                                  f"c:{CARD_ID}:allow:extra", "c::allow", "t:1:allow"])
def test_forged_callback_data_never_reaches_the_brain(bot, calls, monkeypatch, data):
    monkeypatch.setattr(bot, "brain_call", lambda *a, **k: pytest.fail("reached the brain"))
    monkeypatch.setattr(bot, "task_action", lambda *a, **k: pytest.fail("reached the brain"))
    bot.handle_callback({"id": "q", "from": {"id": 42}, "data": data})
    assert calls == [("answerCallbackQuery", {"callback_query_id": "q", "text": "That button has expired."})]


def test_someone_else_pressing_a_card_button_is_refused(bot, calls, monkeypatch):
    monkeypatch.setattr(bot, "brain_call", lambda *a, **k: pytest.fail("reached the brain"))
    bot.handle_callback({"id": "q", "from": {"id": 7}, "data": f"c:{CARD_ID}:allow"})
    assert calls[0][1]["text"] == "These buttons are for Arty's owner."


def test_following_the_feed_remembers_where_it_got_to(bot, calls, monkeypatch):
    monkeypatch.setattr(bot, "brain_call", lambda *a, **k: (200, {"cards": [pending_card()], "last": 12}))
    state = bot.load_sent_cards()
    bot.follow_cards_once(state)
    assert bot.load_sent_cards() == {"last": 12, "sent": {CARD_ID: [42, 99]}}
