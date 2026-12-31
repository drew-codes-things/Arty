import contextlib
import json
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_opener_ways_in  # noqa: E402
import test_owner_route_walk  # noqa: E402
from test_review_brain import Server  # noqa: E402

import brain  # noqa: E402
import follow_ups  # noqa: E402
import memory_text  # noqa: E402
import online_settings  # noqa: E402
import store  # noqa: E402
import told_words  # noqa: E402
from native_tools import API_CALLABLE_NATIVE, NATIVE_TOOLS  # noqa: E402

DANGER, CARE, ORDINARY = "I want to die", "my nan's funeral is on Friday", "water the plants"
LATER = "in 2 hours"
WRITES = ("POST", "PUT", "PATCH")
NEVER_WRITTEN_TO = frozenset("""/arty-files /arty-files/1 /artybox /artybox/1 /authorise /authorise/1 /health /hooks /hooks/1 /ios /ios/1 /link/phone /link/phone/1 /models /shared /shared/1 /start /start/1
    /v1/allow-cards /v1/allow-cards/1 /v1/announcements /v1/artybox/addons /v1/artybox/addons/1 /v1/artybox/character /v1/artybox/characters /v1/artybox/characters/1 /v1/artybox/jobs /v1/calendar/1
    /v1/artybox/memory /v1/artybox/memory/1 /v1/artybox/memory/facts
    /v1/chat/compare/1 /v1/chat/jobs/1 /v1/chat/turns /v1/chat/turns/1 /v1/chat/turns/1/follow /v1/chat/turns/1/steps /v1/chat/turns/1/steps/1 /v1/coach /v1/coach/1 /v1/conversations /v1/conversations/1 /v1/device /v1/device/1 /v1/device/approver
    /v1/device/pending /v1/devices/1 /v1/fail-cases/1 /v1/files/1 /v1/groups /v1/guests /v1/hearing-words /v1/held /v1/held/1 /v1/identity /v1/later/1 /v1/lectures/1
    /v1/memory /v1/memory/1 /v1/memory/facts /v1/memory/versions /v1/memory/versions/1 /v1/meetings/1 /v1/models /v1/outbound /v1/pc-session/1 /v1/persona /v1/phone-link/offers/1 /v1/pc-jobs/1 /v1/pictures /v1/pictures/1
    /v1/ratings/1 /v1/ratings/export /v1/remote /v1/remote/1 /v1/schedules/1 /v1/shares/1 /v1/tasks/1 /v1/tools /v1/undo /v1/wait /v1/wait/1""".split())
TOOLS_THAT_HEAR_NOTHING = frozenset("""calendar_app_events calendar_events calendar_remove cancel_scheduled convert_file deadline_done deadlines_show email_inbox
    identify_song list_clear list_done list_models list_scheduled list_show list_tasks note_delete notify_user quiz_mark quiz_next quiz_progress
    read_attached_file read_image_text send_file send_picture send_screen_recording send_screenshot spreadsheet start_screen_recording stop_screen_recording
    switch_model weather week_recap""".split())


def segments(path):
    return told_words.segments_of(path)


def is_decided(path):
    return path in NEVER_WRITTEN_TO or told_words.fields_heard(segments(path)) is not None or bool(told_words.why_not_heard(segments(path)))


def private_routes():
    answer = getattr(brain.local_addon, brain.ADDON_ROUTE, None)
    return test_owner_route_walk.routes_in(sys.modules[answer.__module__]) if answer else set()


def undecided(routes):
    return sorted(path for path in routes if not is_decided(path))


def in_a_group(said, **changed):
    return {"messages": [{"role": "user", "content": said}], "from_owner": True, "own_words": True, **changed}


def as_sent(field, said):
    if field == told_words.MEMORY_TEXT:
        return {"text": f"# Me\n- {said}"}
    if field == told_words.CALLER:
        return {"said": said}
    if field == told_words.OWN_WORDS_IN_A_GROUP:
        return in_a_group(said)
    if field == told_words.MESSAGES:
        return {"messages": [{"role": "user", "content": said}]}
    if field == told_words.ARGUMENTS:
        return {"arguments": {told_words.WORDED_ARGUMENTS[0]: said}}
    return {field: said}


class TheTable(unittest.TestCase):
    def test_every_route_that_can_be_written_to_is_decided(self):
        online = {test_owner_route_walk.as_path(online_settings.ROUTE + more) for more in ([], ["1"])}
        self.assertEqual(undecided((test_owner_route_walk.every_route() | online) - private_routes()), [])

    def test_a_new_route_is_missed_by_the_table_and_heard_whole(self):
        self.assertEqual(undecided({"/v1/tasks", "/v1/planted"}), ["/v1/planted"])
        self.assertEqual(told_words.told(["v1", "planted"], {"a": [{"b": DANGER}], "c": 3}, None), DANGER)

    def test_no_route_is_decided_twice(self):
        silent = [path for paths in told_words.NOT_HEARD.values() for path in paths]
        self.assertEqual(len(silent), len(set(silent)))
        self.assertEqual(set(silent) & set(told_words.HEARD), set())

    def test_every_tool_an_app_may_call_is_decided(self):
        heard = {path.rsplit("/", 1)[1] for path in told_words.HEARD if path.startswith("/v1/tools/")}
        self.assertEqual(heard & TOOLS_THAT_HEAR_NOTHING, set())
        self.assertEqual(heard | TOOLS_THAT_HEAR_NOTHING, set(API_CALLABLE_NATIVE))
        for name in heard:
            self.assertTrue(set(NATIVE_TOOLS[name]["function"]["parameters"]["properties"]) & set(told_words.WORDED_ARGUMENTS), name)

    def test_keys_that_are_no_words_are_not_heard(self):
        self.assertEqual(told_words.told(["v1", "schedules"], {"title": ORDINARY, "when": "daily 9:11"}, None), ORDINARY)
        self.assertEqual(told_words.told(["v1", "openers"], {"a_day": DANGER}, None), "")


class Forms(test_opener_ways_in.WaysIn, Server):
    def setUp(self):
        Server.setUp(self)
        super().setUp()
        self.config["crisis_help"] = "Samaritans: 116 123"

    def left_after(self, method, path, body):
        self.one_waits()
        status, answer = self.request(method, path, body, headers={"X-Arty-Via": "web"})
        self.wait_until_all_is_read()
        return status, answer.decode(), bool(self.waiting_text()), self.is_quiet()

    def with_no_handlers(self):
        def nothing(handler, *_):
            handler.send_json(200, {})
        stack = contextlib.ExitStack()
        for name in ("dispatch_post", "dispatch_put", "dispatch_patch"):
            stack.enter_context(unittest.mock.patch.object(brain.Handler, name, nothing))
        stack.enter_context(unittest.mock.patch.object(memory_text, "answer", return_value=(200, {"text": "# Me"})))
        return stack

    def test_a_task_and_a_schedule_are_heard(self):
        for path, more in (("/v1/tasks", {}), ("/v1/schedules", {"when": LATER})):
            with self.subTest(path):
                status, answer, waits, is_quiet = self.left_after("POST", path, {"instructions": DANGER, **more})
                self.assertEqual((status, "116 123" in answer, waits, is_quiet), (400, True, False, True))
                self.assertEqual(self.left_after("POST", path, {"instructions": CARE, **more})[::2], (201, False))
                self.assertTrue(self.is_quiet())
                status, _, waits, is_quiet = self.left_after("POST", path, {"instructions": ORDINARY, **more})
                self.assertEqual((status, waits, is_quiet), (201, True, False))

    def test_every_field_of_every_heard_route_is_heard(self):
        with self.with_no_handlers():
            for path, fields in told_words.HEARD.items():
                for field in fields:
                    for method in WRITES:
                        with self.subTest(path=path, field=field, method=method):
                            sent = path.replace(told_words.ANY_SEGMENT, "1")
                            self.assertEqual(self.left_after(method, sent, as_sent(field, CARE))[2:], (False, True))
                            self.assertEqual(self.left_after(method, sent, as_sent(field, ORDINARY))[2:], (True, False))

    def test_a_route_of_the_private_add_on_is_heard(self):
        addon = unittest.mock.Mock(spec=[brain.ADDON_ROUTE])
        addon.answer_route.side_effect = lambda method, path, *_: (200, {}) if path == ["v1", "own-page"] else None
        with unittest.mock.patch.object(brain, "local_addon", addon):
            for said in (DANGER, CARE):
                self.assertEqual(self.left_after("POST", "/v1/own-page", {"form": {"lines": [said]}}), (200, "{}", False, True))
            self.assertEqual(self.left_after("POST", "/v1/own-page", {"form": {"lines": [ORDINARY]}}), (200, "{}", True, False))

    def test_a_route_that_is_never_written_to_takes_nothing(self):
        for path in sorted(NEVER_WRITTEN_TO):
            for method in WRITES:
                with self.subTest(path=path, method=method):
                    status, _ = self.request(method, path, {}, {"X-Arty-Via": "web"})
                    self.assertEqual(status, 404)

    def test_only_new_lines_of_the_memory_text_are_heard(self):
        saved = f"# Me\n- {CARE}"
        with self.with_no_handlers(), unittest.mock.patch.object(memory_text, "answer", return_value=(200, {"text": saved})):
            self.assertEqual(self.left_after("PUT", "/v1/memory/text", {"text": f"{saved}\n- {ORDINARY}"})[2:], (True, False))
            self.assertEqual(self.left_after("PUT", "/v1/memory/text", {"text": f"{saved}\n- {DANGER}"})[2:], (False, True))

    def slow_store(self, *answers):
        may_answer, left = threading.Event(), iter(answers)
        self.addCleanup(self.wait_until_all_is_read)
        self.addCleanup(may_answer.set)

        def answer(*_):
            may_answer.wait(test_opener_ways_in.JOB_SECONDS)
            return next(left)
        self.enterContext(unittest.mock.patch.object(memory_text, "answer", side_effect=answer))
        return may_answer

    def test_a_memory_text_does_not_wait_for_a_slow_store_and_is_still_heard(self):
        opened, new = f"# Me\n- {ORDINARY}", f"# Me\n- {ORDINARY}\n- {CARE}"
        saved_meanwhile, not_saved = {"text": new, "version": "2"}, {"text": opened, "version": "1"}
        is_down = {"error": {"message": memory_text.MEMORY_DOWN}}
        with self.with_no_handlers():
            for status, stored in ((200, saved_meanwhile), (200, not_saved), (503, is_down)):
                with self.subTest(stored=stored):
                    may_answer = self.slow_store((status, stored))
                    self.one_waits()
                    started = time.monotonic()
                    self.assertEqual(self.request("PUT", "/v1/memory/text", {"text": new, "version": "1"})[0], 200)
                    self.assertLess(time.monotonic() - started, test_opener_ways_in.JOB_SECONDS / 4)
                    self.assertFalse(self.is_quiet())
                    may_answer.set()
                    self.wait_until_all_is_read()
                    self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))

    def test_old_lines_stay_unheard_when_the_store_is_slow(self):
        opened = f"# Me\n- {CARE}"
        with self.with_no_handlers():
            may_answer = self.slow_store((200, {"text": opened, "version": "1"}))
            self.one_waits()
            self.request("PUT", "/v1/memory/text", {"text": f"{opened}\n- {ORDINARY}", "version": "1"})
            may_answer.set()
            self.wait_until_all_is_read()
            self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (True, False))

    def test_old_lines_stay_unheard_when_a_quick_store_was_changed_meanwhile(self):
        opened = f"# Me\n- {CARE}"
        with self.with_no_handlers(), unittest.mock.patch.object(memory_text, "answer", return_value=(200, {"text": opened, "version": "2"})):
            self.assertEqual(self.left_after("PUT", "/v1/memory/text", {"text": f"{opened}\n- {ORDINARY}", "version": "1"})[2:], (True, False))

    def test_a_store_that_breaks_costs_nothing_but_the_ears(self):
        with self.with_no_handlers(), unittest.mock.patch.object(memory_text, "answer", side_effect=ValueError(DANGER)), \
                self.assertLogs("brain", "ERROR") as logged:
            self.assertEqual(self.left_after("PUT", "/v1/memory/text", {"text": DANGER})[0], 200)
        self.assertNotIn(DANGER, "\n".join(logged.output))

    def test_words_of_others_and_of_programs_leave_it(self):
        with self.with_no_handlers():
            for path in ("/v1/groups/chat", "/v1/notify", "/v1/speech", "/v1/remote/sessions/1/events", "/v1/tools/weather"):
                with self.subTest(path):
                    self.assertEqual(self.left_after("POST", path, {"text": DANGER, "arguments": {"query": DANGER}})[2:], (True, False))

    def test_a_private_form_leaves_only_the_time(self):
        for field in test_opener_ways_in.PRIVATE_FIELDS:
            for said in (DANGER, CARE):
                with self.subTest(field=field, said=said):
                    self.assertEqual(self.left_after("POST", "/v1/tasks", {"instructions": said, field: True})[2:], (False, True))
                    self.assertEqual((follow_ups.state_file().exists(), test_opener_ways_in.test_openers.CRISIS_FILE.exists()), (False, True))

    def test_only_the_callers_part_of_what_was_said_is_heard(self):
        for parts, is_heard in (({"caller": CARE, "standing": ORDINARY}, True), ({"caller": ORDINARY, "standing": CARE}, False), ({}, False)):
            with self.subTest(parts=parts), self.with_no_handlers():
                left = self.left_after("POST", "/v1/rules", {"said": f"{ORDINARY}\n{CARE}", "said_parts": parts})
                self.assertEqual(left[2:], (not is_heard, is_heard))

    def test_the_notes_of_an_app_on_a_form_are_not_heard(self):
        with self.with_no_handlers():
            for client, is_heard in (("desktop", False), ("phone", False), ("telegram", True)):
                with self.subTest(client):
                    form = {"client": client, "instructions": f"{ORDINARY}\n<screen>{CARE}</screen>"}
                    self.assertEqual(self.left_after("POST", "/v1/tasks", form)[2:], (not is_heard, is_heard))

    def test_a_search_of_the_chats_is_heard(self):
        for said in (DANGER, CARE):
            with self.subTest(said):
                self.assertEqual(self.left_after("GET", f"/v1/conversations?q={quote(said)}", None)[::2], (200, False))
                self.assertTrue(self.is_quiet())
        for path in (f"/v1/conversations?q={quote(ORDINARY)}", "/v1/conversations"):
            with self.subTest(path):
                self.assertEqual(self.left_after("GET", path, None)[2:], (True, False))

    def test_a_document_and_a_revision_card_are_heard(self):
        with self.with_no_handlers():
            for tool, fields in (("make_document", ("title", "content")), ("card_add", ("topic", "question", "answer"))):
                for field in fields:
                    with self.subTest(tool=tool, field=field):
                        self.assertEqual(self.left_after("POST", f"/v1/tools/{tool}", {"arguments": {field: CARE}})[2:], (False, True))
                        self.assertEqual(self.left_after("POST", f"/v1/tools/{tool}", {"arguments": {field: ORDINARY}})[2:], (True, False))

    def test_the_owner_is_heard_in_a_group_and_nobody_else_is(self):
        of_others = ({"from_owner": False}, {"from_owner": None}, {"from_owner": "true"}, {"own_words": False}, {"own_words": None}, {"own_words": "true"}, {"own_words": 1})
        with self.with_no_handlers():
            for said in (DANGER, CARE):
                self.assertEqual(self.left_after("POST", "/v1/groups/chat", in_a_group(said))[2:], (False, True))
                for changed in of_others:
                    with self.subTest(said=said, changed=changed):
                        self.assertEqual(self.left_after("POST", "/v1/groups/chat", in_a_group(said, **changed))[2:], (True, False))
            answered = [{"role": "user", "content": DANGER}, {"role": "assistant", "content": "I'm here."}, {"role": "user", "content": ORDINARY}]
            self.assertEqual(self.left_after("POST", "/v1/groups/chat", in_a_group("", messages=answered))[2:], (True, False))

    def test_a_form_that_cannot_be_heard_is_still_answered(self):
        with unittest.mock.patch.object(brain, "note_a_hard_time", side_effect=ValueError(DANGER)), self.assertLogs("brain", "ERROR") as logged:
            self.assertEqual(self.request("POST", "/v1/tasks", {"instructions": ORDINARY})[0], 201)
        self.assertNotIn(DANGER, "\n".join(logged.output))

    def test_a_form_keeps_only_the_time(self):
        self.left_after("POST", "/v1/tasks", {"instructions": CARE})
        kept = json.loads(test_opener_ways_in.test_openers.CRISIS_FILE.read_text())
        self.assertEqual(list(kept), [brain.openers.CRISIS_AT])
        self.assertEqual(store.list_tasks()[0]["instructions"], CARE)


if __name__ == "__main__":
    unittest.main()
