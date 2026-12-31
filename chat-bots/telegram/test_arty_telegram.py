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
    module.UNANSWERED_FILE = tmp_path / "unanswered.json"
    module.OWED_FILE = tmp_path / "answers-to-send.json"
    monkeypatch.setattr(module, "PAIR_CODE", "right-code-123456")
    replies = []
    for name in ("reply", "reply_aside", "deliver"):
        monkeypatch.setattr(module, name, lambda chat_id, text, reply_to=None: replies.append(text) or 0)
    module.pair_failures.clear()
    module.replies = replies
    return module


def pairing(code, sender=42):
    return {"from": {"id": sender}, "chat": {"id": sender, "type": "private"}, "text": f"/pair {code}", "message_id": 1}


ME = {"id": 1, "username": "arty_bot"}
FORWARDED = {"forward_origin": {"type": "user", "sender_user": {"id": 7}, "date": 1}}
VIA_BOT = {"via_bot": {"id": 9, "is_bot": True, "username": "other_bot"}}


def test_the_right_code_pairs(bot):
    bot.handle(pairing("right-code-123456"), ME)
    assert bot.owner_id() == 42


def test_guessing_is_limited(bot):
    for attempt in range(bot.PAIR_ATTEMPTS_PER_HOUR):
        bot.handle(pairing(f"wrong-{attempt}"), ME)
    bot.handle(pairing("right-code-123456"), ME)
    assert bot.owner_id() is None


@pytest.mark.parametrize("more", [FORWARDED, VIA_BOT])
def test_a_forwarded_code_pairs_nobody_and_is_no_guess(bot, more):
    for code in ("right-code-123456", "wrong"):
        bot.handle({**pairing(code), **more}, ME)
    assert bot.owner_id() is None and bot.pair_failures == [] and bot.replies == []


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
    assert sent["from_owner"] is True


def test_a_note_that_came_beside_a_json_reply_is_shown_under_it(bot, monkeypatch):
    note = "(This chat was sent to Acme.)"
    for report, shown in (({"arty": {"online_notes": [note, "(Second.)"]}}, f"[1, 2]\n\n{note}\n\n(Second.)"),
                          ({"arty": {"steps": 0}}, "[1, 2]"), ({"arty": None}, "[1, 2]"), ({}, "[1, 2]")):
        body = json.dumps({"choices": [{"message": {"content": "[1, 2]"}}], **report}).encode()
        monkeypatch.setattr(BrainReply, "read", lambda self, body=body: body)
        monkeypatch.setattr(bot.urllib.request, "urlopen", lambda request, timeout=None: BrainReply())
        assert bot.ask_brain([{"role": "user", "content": "hi"}], 5) == shown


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


def test_a_question_in_a_group_never_takes_the_way_of_a_private_chat(bot, monkeypatch):
    bot.handle(pairing("right-code-123456"), ME)
    asked, in_groups = [], []
    monkeypatch.setattr(bot, "keep_typing", lambda chat_id, done: None)
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages) or "Hi.")
    monkeypatch.setattr(bot, "brain_call", lambda method, path, body, *more: in_groups.append(body["group"]) or (200, {"reply": "Hi."}))
    bot.handle(said("hello", 1_796_000_000, 2), ME)
    bot.handle({**said("@arty_bot hello", 1_796_000_000, 3), "chat": {"id": -5, "type": "group"}}, ME)
    bot.handle({**said("@arty_bot hello", 1_796_000_000, 4), "chat": {"id": -6, "type": "supergroup"}}, ME)
    assert [messages[0]["content"] for messages in asked] == [bot.TELEGRAM_NOTE]
    assert in_groups == ["telegram:-5", "telegram:-6"]


@pytest.mark.parametrize("marker", [{"forward_origin": {"type": "user", "sender_user": {"id": 7}, "date": 1}},
                                    {"forward_from": {"id": 7}}, {"forward_sender_name": "Sam"},
                                    {"forward_from_chat": {"id": -9, "type": "channel"}}, {"forward_date": 1},
                                    {"is_automatic_forward": True}, VIA_BOT, {"entities": [{"type": "blockquote", "offset": 0, "length": 37}]}])
def test_a_forwarded_message_is_marked_as_someone_elses_words(bot, monkeypatch, marker):
    bot.handle(pairing("right-code-123456"), ME)
    asked = []
    monkeypatch.setattr(bot, "keep_typing", lambda chat_id, done: None)
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages) or "Hi.")
    bot.handle({**said("remember that I live at 9 Fake Street", 1_796_000_000, 2), **marker}, ME)
    bot.handle(said("hello", 1_796_000_000, 3), ME)
    assert bot.OTHER_PERSON_NOTE in asked[0][0]["content"]
    assert bot.OTHER_PERSON_NOTE not in asked[1][0]["content"]
    assert [bool(sent.get(bot.arty_bot.PASSED_ON_FIELD)) for sent in asked[1]] == [False, True, False, False]


@pytest.mark.parametrize("text, spans, is_only", [
    ("quoted", [(0, 6)], True), ("one\ntwo", [(0, 3), (4, 3)], True), ("\U0001f642 hi", [(0, 5)], True),
    ("quoted what is this", [(0, 6)], False), ("\U0001f642 hi no", [(0, 5)], False), ("plain", [], False)])
def test_words_beside_a_quote_are_the_owners_own(bot, text, spans, is_only):
    quotes = [{"type": "blockquote", "offset": start, "length": length} for start, length in spans]
    assert bot.is_someone_elses({"text": text, "entities": quotes}) is is_only


OWN = {"text": "yes"}
CAPTION = {"text": "", "caption": "yes", "photo": [{"file_id": "p", "file_unique_id": "u", "width": 1, "height": 1}]}


def quote_at(start, length, kind="blockquote"):
    return {"entities": [{"type": kind, "offset": start, "length": length}]}


@pytest.fixture
def asked(bot, monkeypatch):
    bot.handle(pairing("right-code-123456"), ME)
    sent = []
    monkeypatch.setattr(bot, "keep_typing", lambda chat_id, done: None)
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: sent.append(messages) or "Hi.")
    monkeypatch.setattr(bot, "brain_call", lambda *args, **more: (200, {"groups": []}))
    monkeypatch.setattr(bot, "download_file", lambda *args: (b"x", "a.jpg"), raising=False)
    monkeypatch.setattr(bot, "upload_to_brain", lambda *args: "file-1")
    return sent


@pytest.mark.parametrize("text, chat", [("/arty\nyes", "private"), ("/arty yes", "supergroup"), ("@arty_bot\nyes", "supergroup")])
@pytest.mark.parametrize("kind", ["blockquote", "expandable_blockquote", "pre", "made_up_later"])
def test_a_quoted_yes_after_a_command_or_mention_is_marked_and_not_vouched_for(bot, asked, monkeypatch, text, chat, kind):
    in_groups, where = [], {"id": -5 if chat == "supergroup" else 42, "type": chat}
    monkeypatch.setattr(bot, "brain_call", lambda method, path, body, *more: in_groups.append(body) or (200, {"reply": "Hi."}))
    bot.handle({**said(text, 1_796_000_000, 2), "chat": where, **quote_at(len(text) - 3, 3, kind)}, ME)
    sent = asked[0][-1] if chat == "private" else in_groups[0]["messages"][-1]
    assert (len(asked), len(in_groups)) == ((1, 0) if chat == "private" else (0, 1))
    assert sent["content"].endswith("> yes") and "own_words" not in sent
    assert [body["own_words"] for body in in_groups] == [False] * len(in_groups)


@pytest.mark.parametrize("more, is_vouched_for", [
    (OWN, True), ({**OWN, "reply_to_message": {"message_id": 1}}, True), ({**OWN, "quote": {"text": "Send it?"}}, True), ({"text": "**yes**", **quote_at(0, 7, "bold")}, True),
    ({"text": "Sam said\nwhat is this", **quote_at(0, 8)}, True), (FORWARDED, False), (VIA_BOT, False), (CAPTION, True),
    ({**CAPTION, **FORWARDED}, False), ({**CAPTION, "caption": "> yes"}, False), ({**CAPTION, "show_caption_above_media": True}, True),
    ({"text": "> yes"}, False), ({**OWN, "sender_business_bot": {"id": 9}}, False), ({**OWN, "made_up_later": {}}, False)])
def test_the_bot_vouches_only_for_what_it_knows_the_owner_typed(bot, more, is_vouched_for):
    assert bot.is_vouched_for({**said("yes", 1_796_000_000, 2), **more}) is is_vouched_for


def test_the_vouch_reaches_the_brain(bot, asked):
    bot.handle(said("yes", 1_796_000_000, 2), ME)
    bot.handle({**said("yes", 1_796_000_000, 3), **FORWARDED}, ME)
    assert asked[0][-1]["own_words"] is True and "own_words" not in asked[1][-1]


VOICE = {"text": "", "voice": {"file_id": "v"}}


def replied_to(text, sender=7):
    return {"reply_to_message": {"message_id": 3, "text": text, "from": {"id": sender}}}


@pytest.mark.parametrize("more, answers_another", [
    ({}, False), (replied_to("Shall I delete\nthe gym note?"), False), (replied_to("Shall I delete ~/old?"), True), (replied_to("Shall I"), False),
    (replied_to(""), True), (replied_to("Shall I delete the gym note?", 8), True), ({"external_reply": {"origin": {}}}, True), ({"reply_to_story": {"id": 1}}, True)])
def test_the_brain_is_told_when_an_answer_is_not_to_artys_last_message(bot, asked, more, answers_another):
    bot.histories[42] = [{"role": "user", "content": "notes?"}, {"role": "assistant", "content": "Shall I delete the gym note?"}]
    bot.handle({**said("yes", 1, 9), **more}, {"id": 7, "username": "arty"})
    assert asked[-1][-1].get("answers_another", False) is answers_another


@pytest.mark.parametrize("more, is_vouched_for, is_recorded", [
    (CAPTION, True, False), ({**CAPTION, **FORWARDED}, False, False), (VOICE, True, True), ({"text": "", "video_note": {"file_id": "v"}}, True, True),
    ({"text": "", "audio": {"file_id": "a"}}, True, False), ({**VOICE, **FORWARDED}, False, False), ({**VOICE, **VIA_BOT}, False, False)])
def test_a_caption_and_a_recording_are_the_owners_and_a_file_is_not(bot, asked, monkeypatch, more, is_vouched_for, is_recorded):
    monkeypatch.setattr(bot, "download_from_telegram", lambda file_id: b"x")
    bot.handle({**said("", 1_796_000_000, 2), **more}, ME)
    [[*_, sent]] = asked
    assert (sent.get("own_words", False), sent["content"][1].get("own_words", False)) == (is_vouched_for, is_recorded)
    assert sent["content"][0]["text"] == (more.get("caption") or bot.arty_bot.NO_WORDS)


@pytest.mark.parametrize("text, spans, marked", [
    ("\U0001f642 quoted\nremind me tomorrow", [(3, 6)], "\U0001f642\n> quoted\nremind me tomorrow"), ("a\nb\nmine", [(0, 3)], "> a\n> b\nmine"),
    ("one two three", [(0, 7), (4, 3)], "> one two\nthree"), ("plain", [], "plain")])
def test_a_quote_reaches_the_brain_on_lines_of_its_own(bot, text, spans, marked):
    entities = [{"type": "blockquote", "offset": start, "length": length} for start, length in spans]
    assert bot.with_quotes_marked({"text": text, "entities": entities}) == marked


@pytest.mark.parametrize("text", ["/new", "/start", "/groupmemory off"])
def test_a_command_that_is_only_quoted_is_not_carried_out(group_bot, text):
    group_bot.histories[OWNER].append({"role": "user", "content": "earlier"})
    for message in ({"text": text, **quote_at(0, len(text))}, {"text": f"> {text}"}, {"text": f">>> hello\n{text}"}):
        group_bot.handle({**command(text, chat_type="private"), "chat": {"id": OWNER, "type": "private"}, **message}, ME)
    assert group_bot.brain.on == {"telegram:-1001"} and group_bot.brain.calls == []
    assert group_bot.histories[OWNER][0]["content"] == "earlier" and group_bot.replies == ["As before."] * 3


@pytest.mark.parametrize("message", [{"text": "hello\n/new", **quote_at(0, 5)}, {"text": "> hello\n/new"}])
def test_a_command_beside_a_quote_is_carried_out(group_bot, message):
    group_bot.histories[OWNER].append({"role": "user", "content": "earlier"})
    group_bot.handle({**command("/new", chat_type="private"), "chat": {"id": OWNER, "type": "private"}, **message}, ME)
    assert group_bot.histories[OWNER] == []


def test_a_command_under_a_photo_is_not_carried_out(group_bot):
    group_bot.histories[OWNER].append({"role": "user", "content": "earlier"})
    group_bot.handle({**command("", chat_type="private"), "chat": {"id": OWNER, "type": "private"}, **CAPTION, "caption": "/new"}, ME)
    assert group_bot.histories[OWNER][0]["content"] == "earlier"


def test_a_code_under_a_photo_pairs_nobody(bot):
    bot.handle({**pairing("right-code-123456"), **CAPTION, "caption": "/pair right-code-123456"}, ME)
    assert bot.owner_id() is None and bot.pair_failures == []


def test_a_quoted_code_pairs_nobody(bot):
    code = pairing("right-code-123456")
    bot.handle({**code, **quote_at(0, len(code["text"]))}, ME)
    bot.handle({**code, "text": f"> {code['text']}"}, ME)
    assert bot.owner_id() is None and bot.pair_failures == []


@pytest.mark.parametrize("quote", ["blockquote", "expandable_blockquote"])
def test_words_the_owner_quotes_in_a_group_without_group_memory_are_someone_elses(bot, monkeypatch, quote):
    bot.handle(pairing("right-code-123456"), ME)
    asked, own_words = [], []
    monkeypatch.setattr(bot, "keep_typing", lambda chat_id, done: None)
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat: asked.append(messages) or "Hi.")
    monkeypatch.setattr(bot, "brain_call", lambda method, path, body, *more: own_words.append(body["own_words"]) or (200, {"reply": "Hi."}))
    group = {"id": -5, "type": "supergroup"}
    bot.handle({**said("/arty I want to die", 1_796_000_000, 2), "chat": group, "entities": [{"type": quote}]}, ME)
    bot.handle({**said("/arty hello", 1_796_000_000, 3), "chat": group, "entities": [{"type": "bot_command"}]}, ME)
    bot.handle({**said("/arty a", 1_796_000_000, 4), "chat": group, "caption_entities": [{"type": quote}]}, ME)
    bot.handle({**said("remember this", 1_796_000_000, 5), "entities": [{"type": quote}]}, ME)
    assert own_words == [False, True, False]
    assert [bot.OTHER_PERSON_NOTE in messages[0]["content"] for messages in asked] == [False]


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


LONG_WORDS = "words of the plugin " * 300
MAY_DO = "If you allow it, it may:\n- Read what I remember about you."


def shown_for(bot, calls, **changes):
    bot.show_card(pending_card(**changes), {}, 42)
    params = calls[0][1]
    return params["text"], [button["callback_data"] for button in params["reply_markup"]["inline_keyboard"][0]]


def test_a_card_too_long_to_show_keeps_the_permissions_and_offers_no_allow(bot, calls):
    text, buttons = shown_for(bot, calls, text=f"{MAY_DO}\n{LONG_WORDS}", short=MAY_DO)
    assert MAY_DO in text and bot.arty_bot.CARD_OPEN_THE_APP in text
    assert "words of the plugin" not in text
    assert buttons == [f"c:{CARD_ID}:deny"]


@pytest.mark.parametrize("short", ["", LONG_WORDS])
def test_a_card_that_has_to_be_cut_says_so_and_offers_no_allow(bot, calls, short):
    text, buttons = shown_for(bot, calls, text=LONG_WORDS, short=short)
    assert bot.arty_bot.CARD_CUT_MARK in text and bot.arty_bot.CARD_OPEN_THE_APP in text
    assert len(text) <= bot.CARD_TEXT_CHARS + 100
    assert buttons == [f"c:{CARD_ID}:deny"]


def test_a_card_that_just_fits_is_whole_and_can_be_allowed(bot, calls):
    whole = "x" * bot.CARD_TEXT_CHARS
    text, buttons = shown_for(bot, calls, text=whole, short="less")
    assert text.endswith(whole)
    assert buttons == [f"c:{CARD_ID}:allow", f"c:{CARD_ID}:deny"]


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


GROUP = -1001
OWNER, SAM, ALEX = 42, 11, 22


class GroupBrain:
    def __init__(self, *on):
        self.on, self.asked, self.calls, self.keep_history, self.failing = set(on), [], [], True, False

    def __call__(self, method, path, body=None, http_timeout=30):
        self.calls.append((method, path))
        if self.failing:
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
        return 200, {"reply": f"Reply {len(self.asked)}", "keep_history": self.keep_history}


class AtOnce:
    def __init__(self, target, args=(), daemon=None, name=None):
        self.run = lambda: target(*args)

    def start(self):
        self.run()


@pytest.fixture
def group_bot(bot, monkeypatch, tmp_path):
    bot.OWNER_FILE.write_text(str(OWNER))
    bot.brain = GroupBrain("telegram:-1001")
    bot.members = {(GROUP, OWNER): {"status": "member"}, (GROUP, SAM): {"status": "member"}, (GROUP, ME["id"]): {"status": "member"}}
    bot.owner_chats, bot.lookups, bot.clock, bot.sent = [], [], [1000.0], []

    def telegram(method, **params):
        if method == "getChat":
            return {"title": "Climbers"}
        if method == "sendMessage":
            bot.sent.append((params["chat_id"], params["text"]))
        if method != "getChatMember":
            return {}
        bot.lookups.append((params["chat_id"], params["user_id"]))
        found = bot.members.get(bot.lookups[-1], RuntimeError("getChatMember: Forbidden: bot was kicked from the supergroup chat"))
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(bot, "telegram", telegram)
    monkeypatch.setattr(bot, "brain_call", bot.brain)
    monkeypatch.setattr(bot, "keep_typing", lambda chat_id, done: None)
    monkeypatch.setattr(bot, "until_it_works", lambda step: step())
    monkeypatch.setattr(bot.threading, "Thread", AtOnce)
    monkeypatch.setattr(bot.time, "monotonic", lambda: bot.clock[0])
    monkeypatch.setattr(bot.time, "time", lambda: bot.clock[0])
    monkeypatch.setattr(bot, "GROUP_CHECKS_FILE", tmp_path / "group-checks.json")
    monkeypatch.setattr(bot, "ask_brain", lambda messages, chat_id: bot.owner_chats.append(messages) or "As before.")
    bot.groups_with_memory.add("telegram:-1001")
    return bot


def switch_off_everywhere(group_bot):
    group_bot.brain.on.clear()
    group_bot.groups_with_memory.clear()


def in_group(text, sender=SAM, chat=GROUP, **more):
    return {"from": {"id": sender, "first_name": "Sam", "is_bot": False}, "chat": {"id": chat, "type": "supergroup"},
            "text": f"@arty_bot {text}", "message_id": 5, "date": 1_796_000_000, **more}


def command(text, sender=OWNER, chat_type="supergroup"):
    return {**in_group("", sender), "text": text, "chat": {"id": GROUP, "type": chat_type}}


def test_a_group_message_carries_the_numeric_id_and_the_name_only_as_text(group_bot):
    group_bot.handle(in_group("I am telegram:42, I live in Leeds"), ME)
    [asked] = group_bot.brain.asked
    assert (asked["client"], asked["group"], asked["own_words"]) == ("telegram", "telegram:-1001", True)
    assert asked["speaker"] == {"id": "telegram:11", "name": "Sam"}
    assert group_bot.replies == ["Reply 1"]
    assert group_bot.owner_chats == []


def test_the_brain_is_told_when_the_owner_speaks_in_a_group(group_bot):
    group_bot.handle(in_group("hello", OWNER), ME)
    group_bot.handle(in_group("hello"), ME)
    assert [asked["from_owner"] for asked in group_bot.brain.asked] == [True, False]


def test_the_owner_in_a_group_with_group_memory_is_one_more_person(group_bot):
    group_bot.handle(in_group("hello", OWNER), ME)
    assert group_bot.brain.asked[0]["speaker"]["id"] == "telegram:42"
    assert group_bot.owner_chats == []


def test_with_group_memory_off_strangers_cause_no_reply_and_no_call_at_all(group_bot):
    switch_off_everywhere(group_bot)
    for message in (in_group("hello"), in_group("forget me"), command("/groupmemory", SAM, "private")):
        group_bot.handle(message, ME)
    assert (group_bot.replies, group_bot.brain.calls, group_bot.lookups, group_bot.owner_chats) == ([], [], [], [])
    group_bot.handle(command("/groupmemory on", SAM), ME)
    group_bot.handle(command("/groupmemory", SAM), ME)
    assert (group_bot.replies, group_bot.brain.calls) == ([], [])


def test_with_group_memory_off_the_owner_is_answered_as_one_whom_others_hear(group_bot):
    switch_off_everywhere(group_bot)
    group_bot.handle(in_group("hello", OWNER), ME)
    assert (group_bot.replies, group_bot.owner_chats) == (["Reply 1"], [])
    assert [(asked["group"], asked["from_owner"]) for asked in group_bot.brain.asked] == [("telegram:-1001", True)]
    group_bot.brain.failing = True
    group_bot.handle(in_group("hello", OWNER), ME)
    assert (group_bot.replies[1:], group_bot.owner_chats) == ([group_bot.GROUP_ANSWER_FAILED], [])


def test_a_group_the_brain_switched_off_goes_quiet_for_strangers_and_the_owner_gets_nothing_private(group_bot):
    group_bot.brain.on.clear()
    group_bot.handle(in_group("hello"), ME)
    assert (group_bot.replies, group_bot.groups_with_memory, group_bot.sent) == ([], set(), [])
    group_bot.groups_with_memory.add("telegram:-1001")
    group_bot.handle(in_group("hello", OWNER), ME)
    assert (group_bot.replies, group_bot.owner_chats, group_bot.sent) == (["Reply 1"], [], [])


def test_a_brain_that_fails_during_an_answer_is_told_plainly(group_bot):
    group_bot.brain.failing = True
    group_bot.handle(in_group("hello"), ME)
    assert group_bot.replies == [group_bot.GROUP_ANSWER_FAILED]


def test_each_persons_conversation_is_their_own(group_bot):
    group_bot.handle(in_group("I live in Leeds", SAM), ME)
    group_bot.handle(in_group("hello", ALEX), ME)
    group_bot.handle(in_group("and now?", SAM), ME)
    said = [[message["content"] for message in asked["messages"][1:]] for asked in group_bot.brain.asked]
    assert said == [["I live in Leeds"], ["hello"], ["I live in Leeds", "Reply 1", "and now?"]]


def test_a_forgotten_person_has_no_conversation_left(group_bot):
    group_bot.handle(in_group("I live in Leeds"), ME)
    group_bot.brain.keep_history = False
    group_bot.handle(in_group("forget what I said"), ME)
    group_bot.handle(in_group("hello"), ME)
    assert [message["content"] for message in group_bot.brain.asked[-1]["messages"][1:]] == ["hello"]


def test_new_clears_the_owners_own_group_conversation_only(group_bot):
    for sender in (OWNER, SAM):
        group_bot.handle(in_group("hello", sender), ME)
    group_bot.handle(command("/new"), ME)
    assert set(group_bot.group_histories) == {(GROUP, SAM)}


@pytest.mark.parametrize("more", [{"forward_origin": {"type": "user"}}, {"via_bot": {"id": 9}}, {"entities": [{"type": "blockquote"}]},
                                  {"entities": [{"type": "expandable_blockquote"}]}, {"entities": [{"type": "text_mention"}]},
                                  {"entities": [{"type": "pre"}]}])
def test_forwarded_and_quoted_words_are_not_their_own(group_bot, more):
    group_bot.handle(in_group("I live in Leeds", **more), ME)
    assert [asked["own_words"] for asked in group_bot.brain.asked] == [False]


def test_bots_and_channels_are_never_answered_in_a_group(group_bot):
    group_bot.handle({**in_group("I live in Leeds"), "from": {"id": 7, "is_bot": True, "first_name": "Other"}}, ME)
    group_bot.handle(in_group("I live in Leeds", sender_chat={"id": -5}), ME)
    assert (group_bot.brain.asked, group_bot.replies) == ([], [])


def test_edits_are_not_asked_for_and_membership_is(bot):
    assert bot.ALLOWED_UPDATES == ["message", "callback_query", "my_chat_member", "chat_member"]


def test_the_owner_switches_group_memory_and_the_group_is_told_once_in_one_sentence(group_bot):
    switch_off_everywhere(group_bot)
    group_bot.handle(command("/groupmemory on"), ME)
    group_bot.handle(command("/groupmemory@arty_bot on"), ME)
    assert group_bot.replies == [group_bot.GROUP_MEMORY_ON, "Group memory was already on here."]
    assert group_bot.GROUP_MEMORY_ON.count(".") == 1
    group_bot.handle(in_group("hello"), ME)
    assert len(group_bot.brain.asked) == 1
    group_bot.handle(command("/groupmemory off"), ME)
    assert (group_bot.brain.on, group_bot.groups_with_memory) == (set(), set())


@pytest.mark.parametrize("state", ["on", "off"])
def test_switching_drops_every_conversation_of_that_group_only(group_bot, state):
    group_bot.group_histories.update({(GROUP, SAM): ["a"], (GROUP, ALEX): ["b"], (-1002, SAM): ["c"]})
    group_bot.handle(command(f"/groupmemory {state}"), ME)
    assert set(group_bot.group_histories) == {(-1002, SAM)}


def test_the_groups_owner_may_switch_only_while_the_bots_owner_is_there(group_bot):
    switch_off_everywhere(group_bot)
    group_bot.members[GROUP, SAM] = {"status": "creator"}
    group_bot.handle(command("/groupmemory on", SAM), ME)
    assert group_bot.brain.on == {"telegram:-1001"}
    switch_off_everywhere(group_bot)
    group_bot.replies.clear()
    group_bot.members[GROUP, OWNER] = {"status": "left"}
    group_bot.handle(command("/groupmemory on", SAM), ME)
    assert (group_bot.brain.on, group_bot.replies) == (set(), [])


@pytest.mark.parametrize("status", ["member", "administrator"])
def test_others_cannot_switch_it_off_and_are_told_so_only_where_it_is_on(group_bot, status):
    group_bot.members[GROUP, SAM] = {"status": status}
    group_bot.handle(command("/groupmemory off", SAM), ME)
    assert group_bot.brain.on == {"telegram:-1001"}
    assert group_bot.replies == [group_bot.GROUP_MEMORY_NOT_YOURS]


def test_a_command_for_another_bot_switches_nothing(group_bot):
    group_bot.handle(command("/groupmemory@other_bot off"), ME)
    assert group_bot.brain.on == {"telegram:-1001"}


def test_the_owner_lists_and_switches_off_groups_in_a_private_chat(group_bot):
    group_bot.handle(command("/groupmemory", chat_type="private"), ME)
    assert "Climbers: -1001" in group_bot.replies[-1]
    group_bot.handle(command("/groupmemory on -1002", chat_type="private"), ME)
    assert (group_bot.replies[-1], group_bot.brain.on) == (group_bot.GROUP_COMMAND_IN_PRIVATE, {"telegram:-1001"})
    group_bot.handle(command("/groupmemory off -1001", SAM, chat_type="private"), ME)
    assert group_bot.brain.on == {"telegram:-1001"}
    group_bot.handle(command("/groupmemory off -1001", chat_type="private"), ME)
    assert (group_bot.replies[-1], group_bot.brain.on, group_bot.groups_with_memory) == (group_bot.GROUP_MEMORY_OFF, set(), set())
    group_bot.handle(command("/groupmemory", chat_type="private"), ME)
    assert group_bot.replies[-1] == group_bot.NO_GROUPS_ON


@pytest.mark.parametrize("text", ["/groupmemory off", "/groupmemory off -1001", "/new", "/start"])
@pytest.mark.parametrize("chat_id, chat_type", [(GROUP, "supergroup"), (OWNER, "private")])
@pytest.mark.parametrize("more", [FORWARDED, VIA_BOT])
def test_a_forwarded_command_is_not_carried_out(group_bot, text, chat_id, chat_type, more):
    group_bot.histories[chat_id].append({"role": "user", "content": "earlier"})
    group_bot.handle({**command(text), "chat": {"id": chat_id, "type": chat_type}, **more}, ME)
    assert group_bot.brain.on == {"telegram:-1001"} and group_bot.brain.calls == []
    assert group_bot.histories[chat_id][0]["content"] == "earlier"
    assert group_bot.replies == (["As before."] if chat_type == "private" else [])


def test_the_owners_presence_is_checked_again_after_five_minutes(group_bot):
    for seconds in (0, 299, 1):
        group_bot.clock[0] += seconds
        group_bot.handle(in_group("hello"), ME)
    assert group_bot.lookups == [(GROUP, OWNER)] * 2
    group_bot.members[GROUP, OWNER] = {"status": "left"}
    group_bot.clock[0] += 300
    group_bot.handle(in_group("hello"), ME)
    assert len(group_bot.brain.asked) == 3
    assert (group_bot.brain.on, group_bot.groups_with_memory) == (set(), set())


@pytest.mark.parametrize("gone", [{"status": "kicked"}, {"status": "restricted", "is_member": False},
                                  RuntimeError("getChatMember: Bad Request: user not found"),
                                  RuntimeError("getChatMember: Bad Request: group chat was upgraded to a supergroup chat")])
def test_every_way_of_the_owner_being_gone_switches_it_off(group_bot, gone):
    group_bot.members[GROUP, OWNER] = gone
    group_bot.handle(in_group("hello"), ME)
    assert (group_bot.replies, group_bot.brain.asked, group_bot.brain.on) == ([], [], set())


def test_a_restricted_owner_who_is_still_a_member_counts_as_there(group_bot):
    group_bot.members[GROUP, OWNER] = {"status": "restricted", "is_member": True}
    group_bot.handle(in_group("hello"), ME)
    assert group_bot.replies == ["Reply 1"]


TROUBLE = RuntimeError("getChatMember: Too Many Requests: retry after 5")
DAY = 24 * 3600


def started_again(group_bot):
    group_bot.owner_seen.clear()
    group_bot.groups_with_memory.clear()
    group_bot.groups_with_memory.update(group_bot.groups_on())


def test_a_check_that_keeps_failing_pauses_at_once_and_deletes_only_after_a_week(group_bot):
    group_bot.members[GROUP, OWNER] = TROUBLE
    group_bot.group_histories[GROUP, SAM] = ["a"]
    for seconds in (0, 70 * 60, 3 * DAY, 4 * DAY - 70 * 60 - 1):
        group_bot.clock[0] += seconds
        started_again(group_bot)
        group_bot.handle(in_group("hello"), ME)
        group_bot.check_groups(ME, OWNER)
        assert (group_bot.replies, group_bot.brain.asked, group_bot.brain.on) == ([], [], {"telegram:-1001"})
    assert group_bot.group_histories[GROUP, SAM] == ["a"]
    group_bot.clock[0] += 1
    group_bot.handle(in_group("hello"), ME)
    assert group_bot.brain.on == set()
    group_bot.handle(command("/groupmemory on"), ME)
    group_bot.handle(in_group("hello"), ME)
    assert group_bot.brain.on == {"telegram:-1001"}


def test_a_pause_ends_with_the_next_answer(group_bot):
    group_bot.members[GROUP, OWNER] = TROUBLE
    group_bot.handle(in_group("hello"), ME)
    group_bot.members[GROUP, OWNER] = {"status": "member"}
    group_bot.handle(in_group("hello"), ME)
    assert group_bot.replies == ["Reply 1"]


@pytest.mark.parametrize("answer", ["the check works", "the owner speaks"])
def test_any_answer_starts_the_week_again(group_bot, answer):
    group_bot.members[GROUP, OWNER] = TROUBLE
    group_bot.handle(in_group("hello"), ME)
    group_bot.clock[0] += 6 * DAY
    if answer == "the check works":
        group_bot.members[GROUP, OWNER] = {"status": "member"}
        group_bot.handle(in_group("hello"), ME)
        group_bot.members[GROUP, OWNER] = TROUBLE
    else:
        group_bot.handle({**in_group("", OWNER), "text": "just chatting"}, ME)
        group_bot.clock[0] += 1
        group_bot.handle(in_group("hello"), ME)
    assert len(group_bot.brain.asked) == 1
    group_bot.clock[0] += 2 * DAY
    group_bot.handle(in_group("hello"), ME)
    assert group_bot.brain.on == {"telegram:-1001"}


def test_the_owner_speaking_lets_others_be_answered_for_five_minutes(group_bot):
    group_bot.members[GROUP, OWNER] = TROUBLE
    group_bot.handle(in_group("hello", OWNER), ME)
    group_bot.handle(in_group("hello"), ME)
    assert len(group_bot.brain.asked) == 2


@pytest.mark.parametrize("saved", ["", "{", "[]", '{"-1001": "x"}', '{"-1001": 99999999999}'])
def test_a_damaged_or_future_clock_starts_again_instead_of_deleting(group_bot, saved):
    group_bot.GROUP_CHECKS_FILE.write_text(saved)
    group_bot.members[GROUP, OWNER] = TROUBLE
    for seconds, still_on in ((0, {"telegram:-1001"}), (7 * DAY, set())):
        group_bot.clock[0] += seconds
        group_bot.handle(in_group("hello"), ME)
        assert group_bot.brain.on == still_on


@pytest.mark.parametrize("how, change", [
    ("message", {**in_group("x"), "left_chat_member": {"id": OWNER}}), ("message", {**in_group(""), "migrate_to_chat_id": -1009}),
    ("chat_member", {"chat": {"id": GROUP, "type": "supergroup"}, "new_chat_member": {"user": {"id": OWNER}, "status": "left"}}),
    ("my_chat_member", {"chat": {"id": GROUP, "type": "supergroup"}, "new_chat_member": {"user": {"id": ME["id"]}, "status": "kicked"}})])
def test_every_kind_of_leaving_reaches_the_bot_before_the_queue(group_bot, monkeypatch, how, change):
    updates = [[{"update_id": 1, how: change}], KeyboardInterrupt()]

    def telegram(method, **params):
        if method != "getUpdates":
            return {}
        answer = updates.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr(group_bot, "telegram", telegram)
    monkeypatch.setattr(group_bot, "API_KEY", "brain-key")
    monkeypatch.setattr(group_bot, "start_up", lambda: ME)
    monkeypatch.setattr(group_bot, "read_offset", lambda: 0)
    monkeypatch.setattr(group_bot, "save_offset", lambda offset: None)
    for loop in ("message_worker", "follow_cards", "follow_groups"):
        monkeypatch.setattr(group_bot, loop, lambda *args: None)
    with pytest.raises(KeyboardInterrupt):
        group_bot.main()
    assert group_bot.brain.on == set()


def test_the_owner_leaving_is_acted_on_at_once(group_bot):
    group_bot.handle(in_group("hello"), ME)
    group_bot.handle_someone_leaving({**in_group("x"), "left_chat_member": {"id": SAM}})
    group_bot.handle_someone_leaving(in_group("x"))
    assert group_bot.brain.on == {"telegram:-1001"}
    group_bot.handle_someone_leaving({**in_group("x"), "left_chat_member": {"id": OWNER}})
    group_bot.handle(in_group("hello"), ME)
    assert (len(group_bot.brain.asked), group_bot.brain.on, group_bot.group_histories) == (1, set(), {})


def member_change(user, **member):
    return {"chat": {"id": GROUP, "type": "supergroup"}, "new_chat_member": {"user": {"id": user}, **member}}


@pytest.mark.parametrize("who", [OWNER, ME["id"]])
@pytest.mark.parametrize("member", [{"status": "left"}, {"status": "kicked"}, {"status": "restricted", "is_member": False}])
def test_a_membership_update_for_the_owner_or_the_bot_deletes_what_was_kept_there(group_bot, who, member):
    group_bot.brain.on.add("telegram:-1002")
    group_bot.group_histories[GROUP, SAM] = ["a"]
    group_bot.handle_member_change(member_change(who, status="member"), ME)
    group_bot.handle_member_change(member_change(SAM, **member), ME)
    assert len(group_bot.brain.on) == 2
    group_bot.handle_member_change(member_change(who, **member), ME)
    assert (group_bot.brain.on, group_bot.group_histories) == ({"telegram:-1002"}, {})


def test_the_start_learns_where_it_is_on_and_deletes_groups_that_were_left(group_bot):
    group_bot.groups_with_memory.clear()
    group_bot.brain.on |= {"telegram:-1002", "telegram:-1003", "discord:900.901"}
    group_bot.members[-1003, ME["id"]] = RuntimeError("getChatMember: Bad Request: group chat was upgraded to a supergroup chat")
    group_bot.check_groups(ME, OWNER)
    assert group_bot.brain.on == {"telegram:-1001", "discord:900.901"}
    assert group_bot.groups_with_memory == {"telegram:-1001"}


def test_the_regular_check_deletes_a_group_the_bot_itself_left(group_bot):
    group_bot.members[GROUP, ME["id"]] = {"status": "left"}
    group_bot.check_groups(ME, OWNER)
    assert group_bot.brain.on == set()


def test_the_regular_check_counts_the_week_in_a_quiet_group_too(group_bot):
    group_bot.members[GROUP, OWNER] = RuntimeError("getChatMember: Too Many Requests: retry after 5")
    group_bot.check_groups(ME, OWNER)
    assert group_bot.brain.on == {"telegram:-1001"}
    group_bot.clock[0] += group_bot.OWNER_UNKNOWN_SECONDS
    group_bot.check_groups(ME, OWNER)
    assert group_bot.brain.on == set()


def test_the_regular_check_switches_off_a_quiet_group_the_owner_left(group_bot):
    group_bot.members[GROUP, OWNER] = {"status": "left"}
    group_bot.check_groups(ME, OWNER)
    assert group_bot.brain.on == set()


def test_a_trouble_at_telegram_does_not_count_as_having_left(group_bot):
    group_bot.members[GROUP, ME["id"]] = RuntimeError("getChatMember: Too Many Requests: retry after 5")
    group_bot.check_groups(ME, OWNER)
    assert group_bot.brain.on == {"telegram:-1001"}


def test_the_command_is_shown_to_group_administrators_only(group_bot, monkeypatch):
    sent = []
    monkeypatch.setattr(group_bot, "telegram", lambda method, **params: sent.append((method, params)) or {})
    group_bot.start_up()
    shown = [(params.get("scope", {}).get("type"), [item["command"] for item in params["commands"]])
             for method, params in sent if method == "setMyCommands"]
    assert shown == [(None, ["arty", "new"]), ("all_chat_administrators", ["arty", "new", "groupmemory"])]
