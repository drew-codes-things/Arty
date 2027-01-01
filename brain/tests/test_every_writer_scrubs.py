import ast
import json
import re
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import isolated_state  # noqa: E402

isolated_state.isolate()

import archive  # noqa: E402
import group_chat  # noqa: E402
import group_memory  # noqa: E402
import later_queue  # noqa: E402
import ratings  # noqa: E402
import recall_left_out  # noqa: E402
import secret_scrub  # noqa: E402
import store  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
FILE_WRITERS = {"write_text", "write_bytes", "write", "writelines", "dump", "write_privately", "write_replacing"}
SQL_WRITERS = {"execute", "executemany"}
CHANGES_ROWS = re.compile(r"\s*(?:INSERT|REPLACE|UPDATE)\b", re.IGNORECASE)
SCRUBBER = "secret_scrub"
CARD = "4111 1111 1111 1111"
SECRET_WORDS = f"My card is {CARD}, sort code 12-34-56, IBAN GB29 NWBK 6016 1331 9268 19 and my password is bluehorse7."
SECRETS = (CARD, "12-34-56", "GB29 NWBK 6016 1331 9268 19", "bluehorse7")
ADD_ON_WRITERS_FILE = BRAIN / "local_addon" / "tests" / "settings-writers.txt"
ADD_ON_SETTINGS_WRITERS = frozenset(ADD_ON_WRITERS_FILE.read_text(encoding="utf-8").split()) if ADD_ON_WRITERS_FILE.is_file() else frozenset()

SCRUBS = {
    "archive.keep_turn", "archive.save_again", "homelab_plan_store.end", "later_queue.finish", "lectures._update", "meetings._update", "pc_jobs.show_steps",
    "ratings.saved", "skill_store.note_offer", "store._update_task_row", "store.add_announcement", "store.add_check_in_announcement",
    "store.add_digest_issue", "store.close_announcements", "store.end_task", "store.finish_running_task", "store.note_task_progress",
    "store.reword_check_in"}
SCRUBBED_BEFORE = {"share_links.stored_share": ("share_links", "snapshot_text"), "fail_cases.write_private": ("case_scrub", "Scrubber")}
THE_SCRUBBER_ITSELF = {"secret_scrub.ScrubbedOutput.write", "secret_scrub.ScrubbedOutput.writelines", "secret_scrub.ScrubbedOutput.release"}
LEFT_ALONE = {
    "an answer to the app that asked": {
        "brain.Handler.answer_chat", "brain.Handler.answer_pictures", "brain.Handler.own_pc_answer",
        "brain.Handler.replay_turn", "brain.Handler.send_answer", "brain.Handler.send_app_file", "brain.Handler.send_artybox_listing",
        "brain.Handler.send_html", "brain.Handler.send_json", "brain.Handler.send_served", "brain.Handler.send_speech", "brain.Handler.send_the_rest",
        "brain.Handler.stream_after_headers", "brain.RoomStream.finish", "brain.chunk_sender.send_chunk", "brain.finish_stopped_stream",
        "brain.finish_stream", "engine_bridge.Handler.passed_on", "engine_bridge.Handler.send_json", "engine_bridge.Handler.send_line",
        "first_run.Handler.send", "keepalive.Stream.__enter__", "keepalive.Stream._keep_sending", "keepalive.Stream.write"},
    "the owner's own entry, kept as they wrote it so it stays right": {
        "coach_store.changing", "coach_store.write", "kept_changes.noting", "kept_changes.put_back", "lectures._save_cards_and_note", "lectures.add", "meetings._keep_note", "meetings._keep_piece",
        "meetings.start", "personal.deadline_add", "personal.init", "personal.insert_card", "personal.insert_note", "personal.list_add",
        "room_notes.write_scopes", "skill_store.add", "skill_store.change", "store.add_event", "store.change_reminder", "store.create_schedule", "store.create_task",
        "store.update_event", "store.update_schedule", "voice_notes.queued"},
    "work still waiting, which needs the exact words to be carried out": {
        "app_actions._write_file", "held_actions.Holding.write_waiting", "homelab_plan_store.add", "later_queue.add", "pc_jobs.ask_once",
        "picture_store.create", "plugin_store.keep_request", "store._insert_card", "store.answer_task_card", "store.answer_waiting_task"},
    "a fact the owner had remembered, with its own way to look and forget": {
        "group_memory.remember", "memory_doubts.changed", "memory_doubts.write", "memory_evidence.books_changed", "memory_evidence.write",
        "memory_facts.write_learned", "memory_tidy.append_records", "memory_versions.begin_change", "memory_versions.note_forgotten",
        "memory_versions.remember_again", "memory_versions.scrub_pending", "memory_versions.write_privately", "memory_versions.write_versions",
        "person_memory.remember", "person_memory.write", "persona_share.add_facts", "persona_share.apply_plan", "persona_share.finish_unfinished",
        "persona_share.memory_forgotten", "persona_share.undone", "tryout_memory.write_own_graph"},
    "text that was scrubbed when it was first saved": {
        "archive.remove_chat", "archive.write_replacing", "chat_search.indexed", "chat_search.roots_of", "lesson_files.write_export",
        "lesson_files.write_json", "lesson_files.write_text", "memory_recall.relevant_positions", "style.build", "style.delete_notes", "style.write",
        "tryouts.copy_database", "writing_voice.save"},
    "a file the owner gave or asked for": {
        "media._write_meta", "media.save_bytes", "media.save_stream", "picture_store.write_owner_only", "plugin_store.install", "sharing.phone_sized",
        "voice_notes.Take.add", "voice_notes.Take.silence", "voice_notes.Take.write"},
    "the settings file, which is where the keys belong": {
        *ADD_ON_SETTINGS_WRITERS, "engine_cards.recorded", "online_models.write_saved", "private_files.write_json", "private_files.write_text",
        "settings_book.carried_out", "settings_book.note_outside_changes", "settings_book.saved_with_its_mark",
        "settings_file.change", "settings_file.write", "settings_versions.write", "setup_settings.brought_up_to_date", "setup_state.keys"},
    "names, times, marks, numbers and states without a word of a chat": {
        "calendar_feed.write_reminded", "crisis_meaning.keep_vectors", "desktop_look._save", "email_watch._save", "expiry.write_warned",
        "follow_ups._save", "given_trust.keep_only", "group_memory.choose", "group_memory.facts_for", "group_memory.switch", "guest_pairing._decide", "guest_pairing._put",
        "guest_pairing._raise_card", "guest_pairing._start_waiting", "homelab_plan_store.claim", "homelab_plan_store.note_progress",
        "later_queue.cancel", "later_queue.cancel_for_chat", "later_queue.claim_next", "later_queue.expire_old", "later_queue.move_to_front",
        "later_queue.put_back_unanswered", "later_queue.with_stricter_rules", "lectures.cancel", "lectures.move_to_front",
        "lectures.put_back_unfinished", "live_camera.init", "live_camera.note_end", "live_camera.noted_start", "made_moves.remember", "made_things.note", "made_things.note_row", "meetings._stop_forgotten",
        "meetings.init", "memory_fact_ids.given_back", "memory_fact_ids.moved", "memory_fact_ids.of_saved", "memory_fact_ids.retire",
        "memory_fact_ids.write", "memory_tidy.save_state", "model_levels.write_record", "mood_notes._save", "online_budget.reserve",
        "online_budget.settle", "online_doubt.keep_home", "online_sharing.remember_reply", "openers.rest_after_a_crisis", "openers.save",
        "owner_watchers.write_state", "pc_jobs.asked_again", "pc_jobs.carry_on_after", "pc_jobs.forget_chat", "pc_jobs.note_heard", "pc_jobs.start",
        "pc_takeover.Desk.save", "persona_state.write", "personal.deadline_done", "personal.due_deadline_reminders", "personal.list_done",
        "personal.quiz_mark", "picture_store.init", "picture_store.moved", "picture_store.note_refusal", "plugin_store.note_skills",
        "plugin_store.switch", "quiet_hours.write_state", "recall_left_out.created_key", "recall_left_out.write_state", "revision_plan._save",
        "server_alerts._save", "setup_state.finish", "setup_state.new_code", "skill_store.close_offer", "skill_store.set_offers", "store._claimed",
        "store._close_card", "store._end_task_waiting_on", "store._withdraw_where", "store.active_device", "store.add_device", "store.cancel_task",
        "store.claim_arty_code_task", "store.expire_allow_cards", "store.init", "store.keep_asked_calls", "store.keep_asked_turns", "store.keep_reminder_reply",
        "store.move_task_to_front", "store.note_arty_code_session", "store.note_job_time", "store.remove_arty_code_tasks", "store.revoke_device",
        "store.set_device_remote_control", "store.swap_jobs", "store.take_back_arty_code_task", "train_add_on.reserved_card", "tryouts.write_record",
        "turn_sources.keep", "unread_time._keep", "voice_choice.choose", "wake_words.replace"},
    "not a way to disk: the name of a model call, or a helper run by hand": {
        "module_catalogue.main", "pattern_check.main", "working.work_out"}}


def text_of(node: ast.AST) -> str:
    if isinstance(node, ast.Constant):
        return str(node.value)
    if isinstance(node, ast.JoinedStr):
        return "".join(text_of(part) for part in node.values)
    return text_of(node.left) if isinstance(node, ast.BinOp) else ""


def writes(call: ast.AST) -> bool:
    if not isinstance(call, ast.Call):
        return False
    name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
    return name in FILE_WRITERS or name in SQL_WRITERS and bool(call.args) and bool(CHANGES_ROWS.match(text_of(call.args[0])))


def writers_in(node: ast.AST, name: str, function: ast.AST | None = None) -> dict[str, ast.AST]:
    found = {}
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
            found |= writers_in(child, f"{name}.{child.name}", child)
            continue
        if writes(child):
            found[name] = function
        found |= writers_in(child, name, function)
    return found


def every_writer() -> dict[str, ast.AST]:
    found = {}
    for path in sorted((*BRAIN.glob("*.py"), *BRAIN.glob("local_addon/*.py"))):
        found |= writers_in(ast.parse(path.read_text(encoding="utf-8")), str(path.relative_to(BRAIN).with_suffix("")))
    return found


def uses(node: ast.AST, module: str, name: str = "") -> bool:
    return any(isinstance(part, ast.Attribute) and isinstance(part.value, ast.Name) and part.value.id == module and part.attr.startswith(name)
               for part in ast.walk(node))


def source_of(writer: str) -> ast.AST:
    return ast.parse((BRAIN / f"{writer.split('.')[0]}.py").read_text(encoding="utf-8"))


class EveryWriter(unittest.TestCase):
    def test_every_writer_scrubs_or_is_listed_with_the_reason_it_does_not(self):
        listed = SCRUBS | set(SCRUBBED_BEFORE) | THE_SCRUBBER_ITSELF | set().union(*LEFT_ALONE.values())
        found = set(every_writer())
        self.assertEqual(found - listed, set(), "a new writer: scrub what it saves with secret_scrub, or list it with the reason")
        self.assertEqual(listed - found, set(), "no longer a writer")

    def test_no_writer_is_listed_twice(self):
        groups = [SCRUBS, set(SCRUBBED_BEFORE), THE_SCRUBBER_ITSELF, *LEFT_ALONE.values()]
        self.assertEqual(sum(map(len, groups)), len(set().union(*groups)))

    def test_a_writer_that_should_scrub_calls_the_scrubber(self):
        found = every_writer()
        for writer in sorted(SCRUBS):
            with self.subTest(writer=writer):
                self.assertTrue(uses(found[writer], SCRUBBER, "scrubbed"))

    def test_a_writer_whose_words_are_scrubbed_before_has_that_step(self):
        for writer, (module, name) in SCRUBBED_BEFORE.items():
            with self.subTest(writer=writer):
                tree = source_of(writer)
                step = next((node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name), None)
                self.assertTrue(uses(step, SCRUBBER, "scrubbed") if step else uses(tree, module, name))

    def test_the_walk_sees_a_new_writer(self):
        tree = ast.parse("def note(path, words):\n    path.write_text(words)\ndef add(db, words):\n"
                         "    db.execute(f'INSERT INTO kept (words) VALUES (?)', (words,))\ndef look(db):\n    db.execute('SELECT 1')\n")
        self.assertEqual(set(writers_in(tree, "new")), {"new.note", "new.add"})


class MoneyNumbers(unittest.TestCase):
    def test_card_and_account_numbers_are_masked(self):
        for text in (f"it is {CARD}.", "amex 378282246310005", "5555-5555-5555-4444", "GB29NWBK60161331926819", "GB29 NWBK 6016 1331 9268 19",
                     "account number: 12345678", "Sort code is 12-34-56", '{"accountNumber": "12345678"}', "CVV 123", "routing number 021000021"):
            with self.subTest(text=text):
                self.assertIn(secret_scrub.MASK, secret_scrub.scrubbed(text))
                self.assertIsNone(re.search(r"\d{3}", secret_scrub.scrubbed(text)))

    def test_a_card_or_token_right_after_other_writing_is_masked(self):
        token = "gh" + "p_" + "Zx8Qv2Lm7Rt4Wk9Bn3Hc6Yd1Pf5Sg0Jaabcd"
        for secret in ("4111111111111111", token):
            with self.subTest(secret=secret[:4]):
                self.assertEqual(secret_scrub.scrubbed(f"\u9375\u306f{secret}\u3067\u3059"), f"\u9375\u306f{secret_scrub.MASK}\u3067\u3059")

    def test_ordinary_numbers_are_left_alone(self):
        for text in ("4111 1111 1111 1112", "1766543210123", "1766543210123456", "message 6123456789012345678", "call 020 7946 0958",
                     "account 41 was opened", "account 2026-12-24", "your account 24-12-2026 bill", "2026-12-24 10:15:00", "4111111111111111.25", "GB12 is a plate", "GB29 NWBK 6016 1331 9268 18", "GB29NWBK60161331926818", "the sort code is on the card"):
            with self.subTest(text=text):
                self.assertEqual(secret_scrub.scrubbed(text), text)

    def test_a_said_password_or_pin_is_masked_and_talk_about_passwords_is_not(self):
        self.assertNotIn("bluehorse7", secret_scrub.scrubbed_for_saving("my password is bluehorse7"))
        self.assertNotIn("4821", secret_scrub.scrubbed_for_saving("the PIN is 4821"))
        for text in ("the password is wrong", "my password is not working", "password: reset link sent"):
            with self.subTest(text=text):
                self.assertEqual(secret_scrub.scrubbed_for_saving(text), text)


class WhatIsSaved(unittest.TestCase):
    def setUp(self):
        store.init()
        ratings.init()
        later_queue.init()

    def assertClean(self, kept):
        kept = kept if isinstance(kept, str) else json.dumps(kept, ensure_ascii=False)
        self.assertIn(secret_scrub.MASK, kept)
        for secret in SECRETS:
            self.assertNotIn(secret, kept)

    def test_a_saved_turn_holds_no_secret_and_can_still_be_left_out_of_recall(self):
        folder = isolated_state.FOLDER / "turns-with-secrets"
        archive.archive_turn({"conversations_dir": str(folder)}, SECRET_WORDS, SECRET_WORDS, [])
        saved = "".join(path.read_text(encoding="utf-8") for path in folder.rglob("*.jsonl"))
        self.assertClean(saved)
        record = json.loads(saved.splitlines()[0])
        self.assertEqual(recall_left_out.message_mark(record["user"]), recall_left_out.message_mark(SECRET_WORDS))

    def test_task_results_and_announcements_hold_no_secret(self):
        task_id = store.create_task("Look it up", "Look it up", "chat")["id"]
        store.update_task(task_id, status="done", result=SECRET_WORDS)
        self.assertClean(store.get_task(task_id)["result"])
        store.add_announcement("alert", SECRET_WORDS, SECRET_WORDS)
        with store.connect() as connection:
            row = connection.execute("SELECT title, message FROM announcements ORDER BY id DESC LIMIT 1").fetchone()
        self.assertClean(row["title"])
        self.assertClean(row["message"])

    def test_a_rating_holds_no_secret_and_finds_its_turn(self):
        record = {"time": "2026-12-24T10:00:00", "user": SECRET_WORDS, "assistant": SECRET_WORDS, "tools": [], "model": "home"}
        ratings.saved(record, "up", SECRET_WORDS, "app")
        with store.connect() as connection:
            row = connection.execute("SELECT user, assistant, note FROM ratings ORDER BY id DESC LIMIT 1").fetchone()
        for words in row:
            self.assertClean(words)

    def test_a_late_answer_holds_no_secret(self):
        item, _ = later_queue.add({}, SECRET_WORDS, [], "app")
        later_queue.finish(item["id"], "done", SECRET_WORDS)
        with store.connect() as connection:
            self.assertClean(connection.execute("SELECT answer FROM later WHERE id = ?", (item["id"],)).fetchone()["answer"])

    def test_the_export_of_a_group_holds_no_secret(self):
        with unittest.mock.patch.object(group_memory, "exported", return_value=[{"group": "g", "person": "Sam", "fact": SECRET_WORDS}]):
            _, lines = group_chat.answer("GET", ["export"])
        self.assertClean(lines.text)


if __name__ == "__main__":
    unittest.main()


tearDownModule = isolated_state.clear
