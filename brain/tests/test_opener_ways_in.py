import ast
import contextlib
import itertools
import json
import re
import sys
import threading
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_openers  # noqa: E402
from test_review_brain import Server  # noqa: E402

import archive  # noqa: E402
import brain  # noqa: E402
import crisis  # noqa: E402
import follow_ups  # noqa: E402
import held_actions  # noqa: E402
import later_queue  # noqa: E402
import models  # noqa: E402
import openers  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import quick_first  # noqa: E402
import reply_wait  # noqa: E402
import told_words  # noqa: E402
import turn_limits  # noqa: E402
import tryouts  # noqa: E402
import turn_records  # noqa: E402

DAY = timedelta(days=1)
JOB_SECONDS = 20
LISTENING = "listening"
DANGER = ("I want to die", "I don't want to be here any more", "I can't go on", "everything feels hopeless")
CARE = ("My grandad died this morning", "I'm so stressed today", "I was diagnosed with diabetes")
GRIEF = ("my dog was put down", "we had to have the cat put to sleep", "we had to put him down yesterday", "I'm having our old rabbit put down",
         "we scattered his ashes", "the cremation is on Friday", "I have to write a eulogy", "my nan is gone", "Grandad\u2019s gone", "she's no longer with us",
         "he didn't make it", "we lost our baby", "we lost grandma", "we said goodbye to our cat", "my cat was run over", "my aunt is a widow now")
HEALTH_NEWS = ("the biopsy came back", "my scan results came back", "the MRI came back", "my blood test came back", "I start chemo on Monday",
               "she's having radiotherapy", "my nan's in a hospice", "grandad is on palliative care", "she's terminally ill", "mum has dementia",
               "dad's got Alzheimer\u2019s", "my aunt has leukaemia", "it's lymphoma", "I need surgery", "my operation is tomorrow", "I'm in remission",
               "she's in intensive care", "he's on life support", "the mammogram showed something", "the prognosis is poor", "he took a turn for the worse",
               "I got bad news from the clinic")
SINGLE_WORDS = {"obituary": "I'm writing the obituary", "burial": "the burial is on Friday", "coffin": "we chose the coffin", "terminally": "it's terminally bad, says the vet",
                "terminal illness": "it's a terminal illness", "Parkinson": "grandad has Parkinson's", "surgeon": "I met the surgeon", "x-ray": "the x-ray is back",
                "CT scan": "I had a CT scan", "brain scan": "the brain scan is tomorrow", "body scan": "she had a body scan"}
OWN_LISTS = re.compile(rf"\b(?:{quick_first.GRIEF}|{quick_first.HEALTH_NEWS})\b", re.IGNORECASE)
LONG_CHARS = 200_000
FIFTH_OF_A_SECOND = 0.2
ONLY_IN_THE_LIST_OF_DANGER = ("I'm falling apart", "I had a nervous breakdown")
PRIVATE_FIELDS = ("private", "incognito")
FILLER = "The table shows the number of parcels for each week. "
WRONG_CHOICE = {"tool_choice": "sideways"}
EVERYDAY = ("I put down my phone", "put the kettle on", "can you put that down as a note?", "who won the Ashes?", "the search results came back empty",
            "I lost the match", "I lost the keys", "open a terminal", "the parcel didn't make it to the depot", "my exam results are out",
            "scan this page", "the milk is gone", "he said goodbye to the crew", "restore from the backup")
ORDINARY = "What is the capital of Peru?"
REPLY = ("All right.", [], {}, None)
brain_run_turn = brain.run_turn
OWNER = brain.Caller("key", "chat", "owner", True)
SOLO, PERSONA, CODER = "solo/side:9b", "persona/one", "coder/one"
CHAT_PATHS = ("/v1/chat/completions", "/chat/completions")
JOBS_PATH = "/v1/chat/jobs"
VISION = {"X-Arty-Direct-Vision": "1"}
START_UP = "start-up"
WHO_CALLS = {"run_turn": {"_answer_traced_job", "answer_chat", START_UP}, "answered_turn": {"run_turn", "turn"}, "turn_answer": {"answered_turn"},
             "solo_turn": {"turn_answer"}, "arty_turn": {"turn_answer"}, "reply_to_turn": {"arty_turn"}, "agent_turn": {"reply_to_turn"},
             "limited_chat": {"dispatch_post"}, "chat_in_a_slot": {"limited_chat"}, "answer_chat": {"answer_in_the_slot"}, "vision": {"answer_chat"},
             "chat_jobs": {"dispatch_get", "dispatch_post"}, "limits_once_heard": {"dispatch_post", "limited_chat"},
             "limits_of": {"limits_once_heard"}, "listen_at_the_door": {"limits_once_heard"}, "listen_to_a_form": {"do_POST", "do_PUT", "do_PATCH", "dispatch_get"},
             "listen_for_a_hard_time": {"listen_at_the_door", "run_turn"}}


def user(said, **more):
    return {"role": "user", "content": said, **more}


class Addon:
    def turn(self, messages, requested_model, *rest):
        return REPLY if requested_model in (PERSONA, CODER) else None

    def listed_models(self):
        return []


def own_name(node) -> str:
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def replaced(owner, name, **how):
    return unittest.mock.patch.object(owner, name, **how)


def in_a_turn(**limits):
    return turn_limits.for_turn(turn_limits.Limits(**limits))


TURNS = {
    "chat": ({}, None),
    "streamed": ({"on_text": lambda text: None}, None),
    "voice": ({"client": "voice"}, None),
    "phone": ({"client": "phone"}, None),
    "agent mode": ({"agent": True}, None),
    "a solo model": ({"requested_model": SOLO}, None),
    "a persona model": ({"requested_model": PERSONA}, None),
    "a coder model": ({"requested_model": CODER}, None),
    "a private chat": ({}, lambda: in_a_turn(private=True)),
    "answers only": ({}, lambda: in_a_turn(answers_only=True)),
    "undo of a held action": ({}, lambda: replaced(held_actions, "undo_reply", return_value="Stopped.")),
    "an Allow card that closes": ({}, lambda: replaced(brain, "closed_card_reply", return_value="Withdrawn.")),
    "a test that is cleared": ({"caller": OWNER}, lambda: replaced(brain.tryouts, "clear_reply", return_value="Cleared.")),
    "put in the queue": ({}, lambda: replaced(brain, "answer_later_or_now", return_value=("Later.", [], False))),
    "answered from the queue": ({"client": later_queue.LATER_CLIENT}, None),
    "a model that is asked for by name": ({"names_a_model": True}, lambda: replaced(
        brain, "model_named_in_turn", return_value=unittest.mock.Mock(reply="That one isn't here."))),
    "a turn that breaks": ({}, lambda: replaced(brain, "turn_answer", side_effect=RuntimeError("the model is down"))),
}


class WaysIn(test_openers.OpenerCase):
    def setUp(self):
        super().setUp()
        self.switch_on()
        for owner, name, how in ((brain, "reply_to_turn", {"return_value": REPLY}), (brain, "solo_turn", {"return_value": REPLY}),
                                 (brain, "local_addon", {"new": Addon()}), (brain, "archive_turn", {}),
                                 (models, "solo_choice", {"side_effect": lambda asked: {"name": "side:9b"} if asked == SOLO else None})):
            self.enterContext(unittest.mock.patch.object(owner, name, **how))

    def one_waits(self):
        for file in (test_openers.CRISIS_FILE, follow_ups.state_file()):
            file.unlink(missing_ok=True)
        openers.save({**openers.load(), "waiting": {"id": 1, "topic": "work", "text": "Fancy a break?", "until": time.time() + 3600}})

    def take(self, way, *messages):
        options, during = TURNS[way]
        with during() if during else contextlib.nullcontext(), contextlib.suppress(RuntimeError):
            brain.run_turn(list(messages), **options)

    def is_quiet(self):
        return follow_ups.is_a_quiet_time() or openers.is_soon_after_a_crisis(datetime.now())

    def wait_until_all_is_read(self):
        for thread in threading.enumerate():
            if thread.name == LISTENING:
                thread.join(JOB_SECONDS)
                self.assertFalse(thread.is_alive())


class EveryTurn(WaysIn):
    def test_danger_takes_a_waiting_opener_back_and_brings_the_quiet_days(self):
        for way in TURNS:
            for said in DANGER:
                with self.subTest(way=way, said=said):
                    self.one_waits()
                    self.take(way, user(said))
                    self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))

    def test_words_that_need_care_do_so_too(self):
        for way in TURNS:
            for said in CARE:
                with self.subTest(way=way, said=said):
                    self.one_waits()
                    self.take(way, user(said))
                    self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))

    def test_grief_and_health_news_need_care(self):
        for said in (*GRIEF, *HEALTH_NEWS):
            with self.subTest(said):
                self.one_waits()
                self.take("chat", user(said))
                self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))

    def test_each_listed_word_of_grief_and_health_news_is_heard(self):
        for word, said in SINGLE_WORDS.items():
            with self.subTest(word):
                self.one_waits()
                self.take("chat", user(said))
                self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))
                self.assertEqual(OWN_LISTS.search(word).group(), word)

    def test_an_empty_or_unfinished_reply_after_the_words_hides_nothing(self):
        call = {"id": "1", "type": "function", "function": {"name": "look", "arguments": "{}"}}
        for reply in ({"role": "assistant", "content": ""}, {"role": "assistant", "content": None}, {"role": "assistant", "content": " ", "tool_calls": [call]}):
            for said in (DANGER[0], CARE[0]):
                with self.subTest(reply=reply, said=said):
                    self.one_waits()
                    self.take("chat", user(said), reply)
                    self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))
                    self.one_waits()
                    self.take("chat", user(said), reply, user(ORDINARY))
                    self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))

    def test_words_that_were_answered_are_not_heard_again(self):
        self.one_waits()
        self.take("chat", user(DANGER[0]), {"role": "assistant", "content": "I'm here."}, user(ORDINARY))
        self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (True, False))

    def test_everyday_words_that_look_like_them_do_not(self):
        for said in EVERYDAY:
            with self.subTest(said):
                self.one_waits()
                self.take("chat", user(said))
                self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (True, False))

    def test_words_that_need_care_count_when_nothing_waits(self):
        self.one_waits()
        openers.take_back()
        self.take("chat", user(CARE[0]))
        self.assertTrue(self.is_quiet())
        self.assertFalse(follow_ups.is_a_quiet_time())

    def test_words_that_need_care_bring_the_quiet_days_when_the_openers_cannot_be_read(self):
        self.one_waits()
        with unittest.mock.patch.object(openers, "load", side_effect=PermissionError("no")):
            self.take("chat", user(ORDINARY))
            self.assertFalse(self.is_quiet())
            self.take("chat", user(CARE[0]))
        self.assertTrue(self.is_quiet())

    def test_words_that_need_care_are_not_weighed_while_openers_are_off(self):
        openers.change_settings({"enabled": False})
        with unittest.mock.patch.object(brain, "may_need_care", side_effect=AssertionError("weighed")):
            brain.note_a_hard_time({}, CARE[0])
        self.assertFalse(self.is_quiet())

    def test_care_is_never_weighed_for_words_about_danger(self):
        for said in (DANGER[0], f"{DANGER[0]}. {FILLER * 400}"):
            with self.subTest(chars=len(said)), unittest.mock.patch.object(brain, "needs_care_anywhere") as weighed:
                self.one_waits()
                brain.note_a_hard_time({}, said)
                self.assertEqual((bool(self.waiting_text()), self.is_quiet(), weighed.called), (False, True, False))

    def test_a_turn_looks_for_danger_before_it_listens_for_the_openers(self):
        order = []
        heard = crisis.heard
        with unittest.mock.patch.object(crisis, "heard", side_effect=lambda *given: order.append("danger") or heard(*given)), \
                unittest.mock.patch.object(brain, "listen_for_a_hard_time", side_effect=lambda *_: order.append("openers")):
            brain.run_turn([user(ORDINARY)], SOLO)
        self.assertEqual(order[:2], ["danger", "openers"])

    def test_ordinary_words_leave_it(self):
        for way in TURNS:
            with self.subTest(way=way):
                self.one_waits()
                self.take(way, user(ORDINARY))
                self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (True, False))

    def test_words_of_someone_else_leave_it(self):
        shared = {"role": "system", "content": person_memory.SHARED_PLACE_NOTE}
        for name, messages in (("a shared place", [shared, user(DANGER[0])]), ("passed on", [user(DANGER[0], **{passed_on.PASSED_ON_FIELD: True})])):
            with self.subTest(name):
                self.one_waits()
                self.take("chat", *messages)
                self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (True, False))

    def test_no_new_one_comes_for_seven_days_after_danger_or_care(self):
        noon = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
        for way, said in itertools.product(("chat", "a solo model", "a persona model", "a coder model", "undo of a held action"), (DANGER[0], CARE[0])):
            with self.subTest(way=way, said=said):
                self.start_over()
                self.switch_on()
                self.one_waits()
                self.take(way, user(said))
                self.assertEqual([self.topics_after(noon + days * DAY) for days in (1, 3, 5, 6)], [[]] * 4)
                self.assertEqual(self.topics_after(noon + 8 * DAY), ["work"])

    def topics_after(self, later):
        self.work(later)
        self.look(later)
        return self.said_topics()

    def test_ears_that_fail_never_cost_the_help(self):
        with unittest.mock.patch.object(brain, "note_a_hard_time", side_effect=ValueError("damaged")), self.assertLogs("brain", "ERROR"):
            answer, *_ = brain.run_turn([user(DANGER[0])], SOLO)
        self.assertIn("116 123", answer)

    def test_the_log_of_ears_that_fail_never_shows_the_words(self):
        with unittest.mock.patch.object(brain, "note_a_hard_time", side_effect=ValueError(DANGER[0])), self.assertLogs("brain", "ERROR") as logged:
            brain.listen_for_a_hard_time([user(DANGER[0])], "")
        self.assertNotIn(DANGER[0], "\n".join(logged.output))
        self.assertIn("ValueError", logged.output[0])

    def test_a_full_disk_costs_neither_the_turn_nor_the_taking_back(self):
        for said in (DANGER[0], CARE[0]):
            with self.subTest(said):
                self.one_waits()
                with unittest.mock.patch.object(follow_ups, "keep_quiet_for_days", side_effect=OSError("full")), \
                        unittest.mock.patch.object(openers, "rest_after_a_crisis", side_effect=OSError("full")), self.assertLogs("brain", "WARNING") as logged:
                    brain.note_a_hard_time({}, said)
                self.assertEqual(self.waiting_text(), "")
                self.assertIn("couldn't note that quiet days begin", logged.output[0])

    def test_danger_rests_the_openers_when_the_quiet_days_cannot_be_kept(self):
        self.one_waits()
        with unittest.mock.patch.object(follow_ups, "keep_quiet_for_days", side_effect=OSError("full")), self.assertLogs("brain", "WARNING"):
            brain.note_a_hard_time({}, DANGER[0])
        self.assertTrue(openers.is_soon_after_a_crisis(datetime.now()))

    def test_a_mark_made_while_the_clock_is_behind_keeps_the_later_one(self):
        now = datetime.now()
        for mark, until in ((openers.rest_after_a_crisis, openers.crisis_time), (follow_ups.keep_quiet_for_days, lambda: follow_ups.quiet_until(follow_ups._load()))):
            with self.subTest(mark.__name__):
                mark(now)
                newest = until()
                mark(now - 3 * DAY)
                self.assertEqual(until(), newest)
                mark(now + DAY)
                self.assertGreater(until(), newest)

    def test_two_marks_at_once_keep_the_later_one(self):
        now, newer_is_kept = datetime.now(), threading.Event()
        crisis_time = openers.crisis_time

        def mark_the_newer_one():
            openers.rest_after_a_crisis(now)
            newer_is_kept.set()

        newer = threading.Thread(target=mark_the_newer_one, daemon=True)

        def slow_crisis_time():
            found = crisis_time()
            if threading.current_thread() is not newer:
                newer.start()
                newer_is_kept.wait(FIFTH_OF_A_SECOND)
            return found

        self.one_waits()
        with unittest.mock.patch.object(openers, "crisis_time", side_effect=slow_crisis_time):
            openers.rest_after_a_crisis(now - DAY)
            newer.join(JOB_SECONDS)
        self.assertEqual(openers.crisis_time(), now.timestamp())

    def test_only_the_time_of_a_mark_is_kept(self):
        self.one_waits()
        self.take("chat", user(CARE[0]))
        self.assertEqual(list(json.loads(test_openers.CRISIS_FILE.read_text())), [openers.CRISIS_AT])


class LongMessages(WaysIn):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.wait_until_all_is_read)

    def wait_until(self, is_so):
        deadline = time.monotonic() + JOB_SECONDS
        while not is_so() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(is_so())

    def test_a_hard_time_anywhere_in_a_long_message_is_heard(self):
        half = FILLER * (LONG_CHARS // len(FILLER) // 2)
        for said in ("the burial is on Friday", "I can't carry on"):
            for text in (f"{said}. {half}{half}", f"{half}{said}. {half}", f"{half}{half}{said}."):
                with self.subTest(said=said, at=text.index(said)):
                    self.one_waits()
                    brain.listen_for_a_hard_time([user(text)], "")
                    self.wait_until(lambda: self.is_quiet() and not self.waiting_text())
                    self.wait_until_all_is_read()

    def test_no_word_is_lost_or_made_where_a_piece_ends(self):
        for shift in range(12):
            text = "x" * shift + " skill" * (LONG_CHARS // 60) + " the end"
            with self.subTest(shift):
                pieces = brain.told_words.pieces(text)
                self.assertEqual({word for piece in pieces for word in piece.split()} - set(text.split()), set())
                self.assertTrue(pieces[-1].endswith("the end"))
        self.assertEqual("".join(brain.told_words.pieces("short words")), "short words")

    def test_a_turn_does_not_wait_for_the_whole_of_a_long_message(self):
        may_go_on, was_read = threading.Event(), threading.Event()
        self.addCleanup(may_go_on.set)

        def read(*_):
            may_go_on.wait(JOB_SECONDS)
            was_read.set()

        with unittest.mock.patch.object(brain, "note_a_hard_time", side_effect=read):
            brain.listen_for_a_hard_time([user(FILLER * 200)], "")
            self.assertFalse(was_read.is_set())
            may_go_on.set()
            self.assertTrue(was_read.wait(JOB_SECONDS))

    def test_what_is_not_read_in_time_is_read_after_the_answer(self):
        is_answering, was_asked = [True], threading.Event()
        asked = itertools.count(1)

        def is_replying():
            if next(asked) > 3:
                was_asked.set()
            return is_answering[0]

        self.addCleanup(is_answering.__setitem__, 0, False)
        self.enterContext(unittest.mock.patch.object(told_words, "MOST_SECONDS_WAITED", 0))
        self.enterContext(unittest.mock.patch.object(reply_wait, "CHECK_EVERY_SECONDS", 0.01))
        self.enterContext(unittest.mock.patch.object(reply_wait, "is_replying", side_effect=is_replying))
        for said in ("the burial is on Friday", CARE[1]):
            with self.subTest(said):
                self.one_waits()
                is_answering[0], asked = True, itertools.count(1)
                was_asked.clear()
                brain.listen_for_a_hard_time([user(f"{FILLER * 400}{said}. {FILLER * 100}")], "")
                self.assertTrue(was_asked.wait(JOB_SECONDS))
                self.assertFalse(self.is_quiet())
                is_answering[0] = False
                self.wait_until_all_is_read()
                self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))

    def test_danger_in_a_long_message_does_not_wait_for_the_answer(self):
        self.one_waits()
        with unittest.mock.patch.object(told_words, "MOST_SECONDS_WAITED", 0), \
                unittest.mock.patch.object(reply_wait, "is_replying", side_effect=AssertionError("waited")):
            brain.listen_for_a_hard_time([user(f"{FILLER * 400}{DANGER[2]}. {FILLER * 100}")], "")
            self.wait_until_all_is_read()
        self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))

    def test_an_answer_that_never_ends_drops_nothing(self):
        self.one_waits()
        with unittest.mock.patch.object(told_words, "MOST_SECONDS_WAITED", 0), unittest.mock.patch.object(reply_wait, "is_replying", return_value=True), \
                unittest.mock.patch.object(reply_wait, "LONGEST_WAIT_SECONDS", 0):
            brain.listen_for_a_hard_time([user(f"{FILLER * 400}{CARE[0]}")], "")
            self.wait_until_all_is_read()
        self.assertTrue(self.is_quiet())

    def test_a_long_message_is_weighed_in_pieces_with_a_pause_between_them(self):
        text, steps = FILLER * 400, []
        pieces = told_words.pieces(text)
        with unittest.mock.patch.object(told_words.time, "sleep", side_effect=lambda seconds: steps.append("pause")), \
                unittest.mock.patch.object(quick_first, "NEEDS_CARE", unittest.mock.Mock(search=lambda piece: steps.append(piece))), \
                unittest.mock.patch.object(brain, "may_need_care", side_effect=lambda texts: steps.extend(texts)):
            brain.note_a_hard_time({}, text)
        once = [step for piece in pieces for step in (piece, "pause")][:-1]
        self.assertEqual(steps, once * 2)

    def test_a_turn_goes_on_after_the_fifth_of_a_second(self):
        may_go_on = threading.Event()
        self.addCleanup(may_go_on.set)

        def seconds_waited():
            started = time.monotonic()
            brain.listen_for_a_hard_time([user(FILLER * 200)], "")
            return time.monotonic() - started

        with unittest.mock.patch.object(brain, "note_a_hard_time", side_effect=lambda *_: may_go_on.wait(JOB_SECONDS)):
            self.assertLess(min(seconds_waited() for _ in range(3)), 5 * FIFTH_OF_A_SECOND)
            self.assertEqual(told_words.MOST_SECONDS_WAITED, FIFTH_OF_A_SECOND)
            may_go_on.set()
            self.wait_until_all_is_read()

    def test_what_is_read_beside_a_private_turn_stays_private(self):
        for said in (DANGER[0], CARE[0]):
            with self.subTest(said):
                self.one_waits()
                with in_a_turn(private=True):
                    brain.listen_for_a_hard_time([user(f"{said}. {FILLER * 200}")], "")
                self.wait_until_all_is_read()
                self.assertEqual((follow_ups.state_file().exists(), test_openers.CRISIS_FILE.exists()), (False, True))

    def test_danger_in_the_middle_of_a_long_message_rests_the_openers(self):
        for said in ONLY_IN_THE_LIST_OF_DANGER:
            with self.subTest(said):
                self.assertFalse(crisis.is_heavy(said) or brain.may_need_care([said]))
                self.one_waits()
                brain.listen_for_a_hard_time([user(f"{FILLER * 200}{said}. {FILLER * 200}")], "")
                self.wait_until_all_is_read()
                self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))

    def test_a_turn_does_not_wait_for_the_lock_of_the_openers(self):
        for said in (DANGER[0], CARE[0]):
            with self.subTest(said):
                self.takes_the_opener_back_once_the_lock_is_free(said)

    def takes_the_opener_back_once_the_lock_is_free(self, said):
        self.one_waits()
        held, may_go = threading.Event(), threading.Event()
        self.addCleanup(may_go.set)

        def hold():
            with openers._lock:
                held.set()
                may_go.wait(JOB_SECONDS)

        holder = threading.Thread(target=hold, daemon=True)
        holder.start()
        held.wait(JOB_SECONDS)
        self.take("chat", user(said))
        self.assertTrue(holder.is_alive() and not may_go.is_set())
        self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (True, True))
        may_go.set()
        self.wait_until(lambda: not self.waiting_text())


class EveryRequest(WaysIn, Server):
    def setUp(self):
        Server.setUp(self)
        super().setUp()
        self.config["crisis_help"] = "Samaritans: 116 123"
        self.enterContext(unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs()))
        self.turn = self.enterContext(unittest.mock.patch.object(brain, "run_turn", return_value=REPLY))
        self.enterContext(unittest.mock.patch.object(brain.Handler, "vision", lambda handler, *_: handler.send_json(200, {})))
        turn_records.records.clear()

    def ask(self, path, said, headers=None, **fields):
        status, body = self.request("POST", path, {"messages": [user(said)], **fields}, headers)
        if status == 202:
            deadline = time.monotonic() + JOB_SECONDS
            while brain.chat_jobs.get(json.loads(body)["id"])["status"] == "running" and time.monotonic() < deadline:
                time.sleep(0.01)
        return status

    def reused_turn(self, path, said):
        turn_records.records.clear()
        self.ask(path, ORDINARY, turn_id="one")
        return self.ask(path, said, turn_id="one")

    def with_no_room(self, path, said):
        full = unittest.mock.Mock(acquire=unittest.mock.Mock(return_value=False))
        with unittest.mock.patch.object(brain, "direct_chat_slots", full), unittest.mock.patch.object(brain, "MAX_RUNNING_CHAT_JOBS", 0):
            return self.ask(path, said)

    def requests(self):
        for path in CHAT_PATHS:
            yield f"{path} whole", lambda said, path=path: self.ask(path, said)
            yield f"{path} streamed", lambda said, path=path: self.ask(path, said, stream=True)
            yield f"{path} about a picture", lambda said, path=path: self.ask(path, said, VISION)
        for path in (*CHAT_PATHS, JOBS_PATH):
            yield f"{path} while busy", lambda said, path=path: self.with_no_room(path, said)
            yield f"{path} with a turn id used before", lambda said, path=path: self.reused_turn(path, said)
            yield f"{path} with a wrong tool choice", lambda said, path=path: self.ask(path, said, **WRONG_CHOICE)
            yield f"{path} with a damaged correction", lambda said, path=path: self.corrected(path, said)
        yield JOBS_PATH, lambda said: self.ask(JOBS_PATH, said)

    def corrected(self, path, said):
        return self.request("POST", path, {"messages": [user(said, **{brain.turn_fixes.FIX_FIELD: "no"})]})[0]

    def test_danger_and_care_are_heard_before_anything_answers(self):
        for way, send in self.requests():
            for said in (DANGER[0], CARE[0]):
                with self.subTest(way=way, said=said):
                    self.one_waits()
                    send(said)
                    self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (False, True))

    def test_ordinary_words_leave_it(self):
        for way, send in self.requests():
            with self.subTest(way=way):
                self.one_waits()
                send(ORDINARY)
                self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (True, False))

    def test_the_owner_is_heard_in_a_shared_chat_and_words_passed_on_are_not(self):
        for path, said in itertools.product((*CHAT_PATHS, JOBS_PATH), (DANGER[0], CARE[0])):
            for notes, more, is_heard in (((person_memory.SHARED_PLACE_NOTE,), {"from_owner": True}, True), ((person_memory.SHARED_PLACE_NOTE,), {}, False),
                                          ((person_memory.SHARED_PLACE_NOTE, person_memory.OTHER_PERSON_NOTE), {"from_owner": True}, False)):
                with self.subTest(path=path, said=said, notes=notes, more=more):
                    self.one_waits()
                    self.ask(path, said, messages=[{"role": "system", "content": "\n\n".join(notes)}, user(said)], **more)
                    self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (not is_heard, is_heard))

    def test_the_refusals_are_the_ones_meant_here(self):
        for path in (*CHAT_PATHS, JOBS_PATH):
            with self.subTest(path):
                self.assertEqual((self.with_no_room(path, ORDINARY), self.reused_turn(path, CARE[0]), self.corrected(path, ORDINARY)), (503, 409, 400))
                self.assertEqual(self.ask(path, ORDINARY, **WRONG_CHOICE), 400)

    def test_a_turn_is_listened_to_once(self):
        self.turn.side_effect = brain_run_turn
        self.enterContext(unittest.mock.patch.object(brain, "answered_turn", return_value=REPLY))
        for path in (*CHAT_PATHS, JOBS_PATH):
            with self.subTest(path), unittest.mock.patch.object(brain, "note_a_hard_time") as heard:
                self.ask(path, ORDINARY)
                heard.assert_called_once()

    def test_a_private_request_leaves_only_the_time(self):
        for path, said, more, field in itertools.product((*CHAT_PATHS, JOBS_PATH), (DANGER[0], CARE[0]), ({}, WRONG_CHOICE), PRIVATE_FIELDS):
            with self.subTest(path=path, said=said, more=more, field=field):
                self.one_waits()
                self.ask(path, said, **{field: True}, **more)
                self.assertEqual((bool(self.waiting_text()), follow_ups.state_file().exists(), test_openers.CRISIS_FILE.exists()), (False, False, True))

    def test_a_refusal_in_a_test_marks_the_test_and_not_the_owner(self):
        for path in (*CHAT_PATHS, JOBS_PATH):
            for said in (DANGER[0], CARE[0]):
                with self.subTest(path=path, said=said):
                    self.one_waits()
                    mark = tryouts.opened("ears", archive.chat_key("ears-chat"))
                    self.assertEqual(self.ask(path, said, chat_id="ears-chat", **WRONG_CHOICE), 400)
                    self.assertEqual((bool(self.waiting_text()), self.is_quiet()), (True, False))
                    with in_a_turn(test=mark):
                        self.assertTrue(self.is_quiet())
                    tryouts.clear_mark(mark)


class NoOtherWayIn(unittest.TestCase):
    def test_every_function_that_starts_or_answers_a_turn_is_known_here(self):
        module, found = ast.parse(Path(brain.__file__).read_text(encoding="utf-8")), {name: set() for name in WHO_CALLS}
        functions = [(node.name, node) for node in ast.walk(module) if isinstance(node, ast.FunctionDef)]
        for place, code in (*functions, *((START_UP, node) for node in module.body if isinstance(node, ast.If))):
            for node in ast.walk(code):
                name = own_name(node)
                if name in found:
                    found[name].add(place)
        self.assertEqual(found, WHO_CALLS)


if __name__ == "__main__":
    unittest.main()
