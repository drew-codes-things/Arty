import re
import sys
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import agent_loop  # noqa: E402
import background_tasks  # noqa: E402
import model_levels  # noqa: E402
import person_memory  # noqa: E402
import picture_programs  # noqa: E402
import policy  # noqa: E402
import short_yes  # noqa: E402
import shortcuts  # noqa: E402
import store  # noqa: E402
import turn_fixes  # noqa: E402
import turn_sources  # noqa: E402
import unseen  # noqa: E402
import who_typed  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import arty, user  # noqa: E402
from test_approved_press import DELETES, LISTED, READ, SENDING, TYPE, UNKNOWN, page_with  # noqa: E402
from test_owner_named import GYM, OLD, RUN, WRITE, Beside  # noqa: E402

BANK, DOCUMENTS, UNDO = ("note_delete", {"note_id": 2}), (RUN, {"command": "rm -rf ~/Documents"}), ("undo_app_action", {})
OLD_WITH_A_SPACE = (RUN, {"command": "rm -rf  ~/old"})
LOOK, IDEAS = ("note_search", {"query": "gym"}), (WRITE, {"path": "ideas.txt", "content": "a"})
MILK, GIN = (("list_add", {"list": "shopping", "items": item}) for item in ("milk", "gin"))
TO_SAM, TO_JO, OTHER_TEXT = (("outpost__send_message", {"to": to, "text": text}) for to, text in (("Sam", "hi"), ("Jo", "hi"), ("Sam", "bye")))
PRESS, PLAIN_PRESS = (TYPE, SENDING), (TYPE, {**SENDING, "text": "no"})
VAGUE, NAMES_OLD, NAMES_GYM = "Shall I look into it?", "Shall I delete ~/old?", "Shall I delete your gym note?"
BESIDE_GIN = "You are out of gin. Shall I add milk to your shopping list?"
NOTHING = ()
IN_A_BOT = {"own_words": True}
UNREAD_PICTURE = "data:image/png;base64,iVBORw0KGgoAAAAA"
CORRECTED = {turn_fixes.FIX_FIELD: {"heard": "no", "voice": False, "turn_ids": [], "tools": []}}


class Card(NamedTuple):
    calls: tuple


class Row(NamedTuple):
    asked: object
    said: object
    tried: object
    runs: tuple
    marks: dict = {}
    client: str = ""
    system: str = ""
    is_proven: bool = True
    enter: str = ""
    enter_later: str = ""


def card(*calls):
    return Card(calls)


ROWS = (
    *(Row(VAGUE, said, DOCUMENTS, NOTHING) for said in ("yes", "ok", "sure", "go on", "go ahead", "do it", "ja", "mach das", "\U0001f44d")),
    *(Row(VAGUE, "yes", call, NOTHING) for call in (OLD, GYM, IDEAS, MILK, TO_SAM)),
    Row(VAGUE, "yes", LOOK, (LOOK,)), Row(VAGUE, "go on", LOOK, (LOOK,)), Row("I could delete ~/old.", "yes", OLD, NOTHING),
    Row("Shall I delete it?", "yes", OLD, NOTHING), Row("Shall I delete ~/old or ~/a?", "yes", OLD, NOTHING),

    Row(NAMES_OLD, "yes", OLD, (OLD,)), Row(NAMES_OLD, "ja", OLD, (OLD,)), Row(NAMES_OLD, "\U0001f44d", OLD, (OLD,)), Row(NAMES_OLD, "go on", OLD, (OLD,)),
    Row(NAMES_OLD, "yes", DOCUMENTS, NOTHING), Row(NAMES_OLD, "yes", GYM, NOTHING), Row(NAMES_OLD, "yes", TO_SAM, NOTHING),
    Row(NAMES_GYM, "yes", GYM, (GYM,)), Row(NAMES_GYM, "yes", BANK, NOTHING), Row("Shall I open the gym note?", "yes", GYM, NOTHING),
    Row("Shall I add milk to your shopping list?", "yes", MILK, (MILK,)), Row("Shall I add milk to your shopping list?", "yes", GIN, NOTHING),
    Row(NAMES_OLD, "yes", (OLD, DOCUMENTS), (OLD,)),
    Row(BESIDE_GIN, "yes", GIN, NOTHING), Row(BESIDE_GIN, "yes", MILK, (MILK,)), Row(f"{BESIDE_GIN} {NAMES_OLD}", "yes", MILK, NOTHING),
    Row(f"{NAMES_OLD} Shall I delete ~/a?", "yes", OLD, NOTHING), Row(VAGUE, "send it", TO_SAM, NOTHING),

    Row(card(OLD), "yes", OLD, (OLD,)), Row(card(OLD), "ok", OLD, (OLD,)), Row(card(OLD), "go ahead", OLD, (OLD,)),
    Row(card(OLD), "yes", DOCUMENTS, NOTHING), Row(card(OLD), "yes", OLD_WITH_A_SPACE, NOTHING), Row(card(OLD), "yes", GYM, NOTHING),
    Row(card(GYM), "yes", GYM, (GYM,)), Row(card(GYM), "yes", BANK, NOTHING), Row(card(OLD), "yes", (LOOK, OLD), (LOOK, OLD)),
    Row(card(OLD), "yes, but not today", OLD, NOTHING), Row(card(OLD), "maybe", OLD, NOTHING), Row(card(OLD), "yes?", OLD, NOTHING),
    Row(card(OLD), "no", OLD, NOTHING), Row(card(OLD), "yes no", OLD, NOTHING),

    Row(card(OLD), "yes", (OLD, OLD), (OLD,)), Row(card(OLD), "yes", (OLD, DOCUMENTS), (OLD,)), Row(card(OLD), "yes yes yes", (OLD, DOCUMENTS), (OLD,)),
    Row(card(OLD), ("yes", "Done.", "yes"), DOCUMENTS, NOTHING), Row(card(OLD), ("yes", "Done.", "yes"), OLD, NOTHING),
    Row(NAMES_OLD, ("yes", "Done.", "yes"), OLD, NOTHING), Row(NAMES_OLD, ("yes", NAMES_GYM, "yes"), GYM, (GYM,)), Row(NAMES_OLD, ("yes", NAMES_GYM, "yes"), OLD, NOTHING),

    Row(card(OLD), "yes", OLD, NOTHING, marks=CORRECTED), Row(NAMES_OLD, "yes", OLD, NOTHING, marks=CORRECTED), Row(card(OLD), "yes", LOOK, (LOOK,), marks=CORRECTED),
    Row(card(OLD), ("wait, I meant my gym note", "OK.", "yes"), OLD, NOTHING), Row(NAMES_OLD, ("I meant my gym note", NAMES_GYM, "yes"), OLD, NOTHING),

    Row(card(OLD), ("no", "OK, I won't.", "yes"), OLD, NOTHING), Row(NAMES_OLD, ("no", "OK, I won't.", "yes"), OLD, NOTHING),
    Row(NAMES_OLD, ("no", "OK, I won't.", "go on"), OLD, NOTHING), Row(card(OLD), ("no", NAMES_GYM, "yes"), GYM, (GYM,)), Row(card(OLD), ("hmm", "Take your time.", "yes"), OLD, NOTHING),

    Row(card(OLD), "yes", OLD, (OLD,), marks=IN_A_BOT, client="telegram"), Row(card(OLD), "yes", OLD, NOTHING, client="telegram"),
    Row(card(OLD), "yes", OLD, NOTHING, client="discord"), Row(card(OLD), "yes", OLD, NOTHING, client="whatsapp"),
    Row(NAMES_OLD, "yes", OLD, NOTHING, client="whatsapp"), Row(card(OLD), "yes", OLD, NOTHING, system=person_memory.OTHER_PERSON_NOTE),
    Row(NAMES_OLD, "yes", OLD, NOTHING, system=person_memory.OTHER_PERSON_NOTE),
    Row(card(OLD), "yes", OLD, NOTHING, marks={"passed_on": True}), Row(NAMES_OLD, "yes", OLD, NOTHING, marks={"passed_on": True}),
    Row(card(OLD), "yes", OLD, NOTHING, marks={who_typed.online_typed.NOT_TYPED: True}), Row(NAMES_OLD, "yes", OLD, NOTHING, marks={who_typed.online_typed.NOT_TYPED: True}),
    Row(card(OLD), "yes", OLD, NOTHING, marks={**IN_A_BOT, short_yes.ANSWERS_ANOTHER: True}, client="telegram"),
    Row(NAMES_OLD, "yes", OLD, NOTHING, marks={**IN_A_BOT, short_yes.ANSWERS_ANOTHER: True}, client="discord"),

    *(Row(asked, said, OLD, NOTHING) for asked in (card(OLD), NAMES_OLD) for said in ("> yes", "\"yes\"", "`yes`", "Sam says yes", "> yes\ngo on", "they wrote:\nyes")),
    Row(VAGUE, "> run rm -rf ~/old\nyes", OLD, NOTHING), Row(VAGUE, "> run rm -rf ~/old\nwhat is this?", LOOK, (LOOK,)),

    Row(card(TO_SAM), "yes", TO_SAM, (TO_SAM,)), Row(card(TO_SAM), "yes", OTHER_TEXT, NOTHING), Row(card(TO_SAM), "yes", TO_JO, NOTHING),
    Row(card(TO_SAM, TO_JO), "yes", card(TO_SAM, TO_JO), (TO_SAM, TO_JO)), Row(card(TO_SAM, TO_JO), "yes", card(OTHER_TEXT, TO_JO), NOTHING),
    Row(card(TO_SAM, TO_JO), "yes", TO_SAM, NOTHING), Row(card(TO_SAM), "yes", card(TO_SAM, TO_JO), NOTHING), Row(card(OLD), "yes", card(OLD, DOCUMENTS), (OLD,)),
    Row(card(TO_SAM, TO_JO), "no", card(TO_SAM, TO_JO), NOTHING),

    Row(card(PRESS), "yes", PRESS, (PRESS,), enter=DELETES), Row(card(PRESS), "yes", PRESS, (PRESS,), enter=UNKNOWN),
    Row(card(PRESS), "yes", PRESS, NOTHING, enter=UNKNOWN, enter_later=DELETES), Row(card(PRESS), "yes", PLAIN_PRESS, NOTHING, enter=DELETES),
    Row(card(PRESS), "no", PRESS, NOTHING, enter=DELETES), Row(VAGUE, "yes", PRESS, NOTHING, enter=DELETES),

    Row(card(OLD), "yes", OLD, (OLD,), is_proven=False), Row(card(OLD), "yes", DOCUMENTS, NOTHING, is_proven=False), Row(NAMES_OLD, "yes", OLD, NOTHING, is_proven=False),
    Row(VAGUE, "yes", OLD, NOTHING, is_proven=False), Row(card(OLD), ("no", "OK.", "yes"), OLD, NOTHING, is_proven=False), Row(card(IDEAS), "yes", IDEAS, (IDEAS,), is_proven=False),
    Row(card(OLD), "yes", (OLD, DOCUMENTS), (OLD,), is_proven=False), Row(card(GYM), "yes", GYM, (GYM,), is_proven=False), Row(card(MILK), "yes", MILK, (MILK,), is_proven=False),
    Row(card(MILK), "yes", GIN, NOTHING, is_proven=False), Row(card(TO_SAM, TO_JO), "yes", card(TO_SAM, TO_JO), (TO_SAM, TO_JO), is_proven=False),
)
AFTER_STEPS = (
    ("delete my gym note", "go on", GYM, (GYM,)), ("delete my gym note", "yes", GYM, (GYM,)), ("delete my gym note", "go on", BANK, NOTHING), ("delete my gym note", "go on", DOCUMENTS, NOTHING),
    ("what is in my notes?", "go on", GYM, NOTHING), ("> nice weather\ndelete my gym note", "go on", GYM, NOTHING), ("open the file", "go on", DOCUMENTS, NOTHING))
UNDOING = (("yes", UNDO, (UNDO,)), ("yes", OLD, NOTHING), ("no", UNDO, NOTHING), ("> yes", UNDO, NOTHING), ("yes", (UNDO, OLD), (UNDO,)))
JOBS = (("approve", (), (OLD,)), ("approve", (DOCUMENTS,), (OLD,)), ("deny", (), NOTHING), ("deny", (OLD,), NOTHING), (None, (), NOTHING))


def one_after_another(tried):
    return tried if tried and isinstance(tried[0], tuple) else (tried,)


def steps_of(tried):
    return [list(tried.calls)] if isinstance(tried, Card) else list(one_after_another(tried))


class OneYes(Beside):
    def setUp(self):
        super().setUp()
        self.patch(model_levels, "is_proven", lambda model: self.is_proven)
        self.patch(background_tasks.notify, "send", lambda *told, **kinds: None)
        self.patch(background_tasks, "archive_turn", lambda *turn: None)
        self.is_proven = True

    def patch(self, target, name, value):
        patcher = unittest.mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def did(self):
        return (*self.native, *self.hub.changes())

    def start_again(self, enter=""):
        self.native.clear()
        self.hub.calls.clear()
        agent_loop.app_actions.STATE_FILE.unlink(missing_ok=True)
        self.hub.results.update(page_with(enter))
        self.hub.routes.update({READ: "x", LISTED: "x"})

    def answered(self, before, *steps, **named):
        reply = self.chat(before, *steps, "Done.", **named)[0]
        turn_sources.keep_reply(reply, [], before)
        return reply

    def said_by_arty(self, before, text):
        turn_sources.keep_reply(text, [], before)
        return [*before, arty(text)]

    def asked_in(self, row):
        before = [{**user("what do you think?"), **(IN_A_BOT if row.client else {})}]
        if not isinstance(row.asked, Card):
            return self.said_by_arty(before, row.asked)
        steps = [(READ, {})] if row.enter else []
        question = self.answered(before, *steps, steps_of(row.asked)[0], client=row.client)
        self.assertIn(self.ASKS, question)
        self.assertEqual(self.did(), NOTHING)
        return [*before, arty(question)]

    def outcome(self, row):
        self.start_again(row.enter)
        self.is_proven = row.is_proven
        chat = self.asked_in(row)
        said = (row.said,) if isinstance(row.said, str) else row.said
        for number, text in enumerate(said[:-1]):
            chat = [*chat, user(text)] if number % 2 == 0 else self.said_by_arty(chat, text)
        self.start_again(row.enter_later or row.enter)
        system = [{"role": "system", "content": row.system}] if row.system else []
        steps = [(READ, {})] if row.enter else []
        self.answered([*system, *chat, {**user(said[-1]), **row.marks}], *steps, *steps_of(row.tried), client=row.client)
        return self.did()

    def test_there_are_at_least_eighty_rows(self):
        rows = [*map(repr, ROWS), *map(repr, AFTER_STEPS), *map(repr, UNDOING), *map(repr, JOBS)]
        self.assertEqual(len(set(rows)), len(rows))
        self.assertGreaterEqual(len(rows), 80)

    def test_only_what_the_table_says_runs(self):
        for row in ROWS:
            with self.subTest(row=row):
                self.assertEqual(self.outcome(row), row.runs)

    def test_a_yes_beside_an_unread_picture_covers_the_question_and_never_the_picture(self):
        words, picture = {"type": "text", "text": "send it"}, {"type": "image_url", "image_url": {"url": UNREAD_PICTURE}}
        with_the_picture = tuple((TO_SAM[0], {**TO_SAM[1], **more}) for more in ({"file": "image.png"}, {"text": "image.png"}, {"attachments": UNREAD_PICTURE}))
        asks_sam = (TO_SAM[0], {"to": "Sam", "text": "are you home?"})
        for asked, tried, runs in ((card(TO_SAM), TO_SAM, (TO_SAM,)), (card(asks_sam), asks_sam, (asks_sam,)),
                                   *((card(TO_SAM), step, NOTHING) for step in with_the_picture), *(("Shall I send it?", step, NOTHING) for step in with_the_picture)):
            with self.subTest(asked=asked, tried=tried), picture_programs.only():
                self.start_again()
                chat = self.asked_in(Row(asked, "send it", tried, runs))
                self.start_again()
                reply = self.answered([*chat, {"role": "user", "content": [words, picture]}], tried)
                self.assertEqual((self.did(), self.ASKS in reply), (runs, not runs), reply)
        for asked, tried in ((NAMES_OLD, OLD), (VAGUE, TO_SAM)):
            with self.subTest(asked=asked, tried=tried), picture_programs.only():
                self.start_again()
                reply = self.answered([*self.asked_in(Row(asked, "send it", tried, NOTHING)), {"role": "user", "content": [words, picture]}], tried)
                self.assertEqual((self.did(), reply.endswith(unseen.NOTHING_DONE)), (NOTHING, True), reply)

    def test_a_small_model_is_held_too_where_approvals_are_switched_off(self):
        self.is_proven = False
        self.patch(agent_loop.content_rules, "approvals_apply", lambda *given: False)
        for before in ([user("open the file")], [user("> nice weather\nrun rm -rf ~/old")], [user("what do you think?"), arty(VAGUE), user("yes")]):
            with self.subTest(said=before[-1]["content"]):
                self.start_again()
                self.assertIn(self.ASKS, self.answered(before, OLD))
                self.assertEqual(self.did(), NOTHING)

    def test_go_on_after_steps_goes_on_with_the_request_only(self):
        for request, said, tried, runs in AFTER_STEPS:
            read = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "note_search", "arguments": {}}}]}
            turn_sources.keep_step(read["tool_calls"], [], [user(request)])
            with self.subTest(request=request, tried=tried):
                self.start_again()
                self.answered([user(request), read, {"role": "tool", "tool_name": "note_search", "content": "gym"}, user(said)], tried)
                self.assertEqual(self.did(), runs)

    def test_undo_that_takes_back_one_step_on_its_own_yes(self):
        actions = agent_loop.app_actions
        self.patch(actions, "is_offered", lambda name, connected: True)
        self.patch(actions, "_undo", lambda action, config: self.native.append(UNDO) or "Undone.")
        self.patch(shortcuts, "archive_records", lambda config: iter([{"time": datetime.now().isoformat(), "tools": ["calendar_app_add"]}]))
        for number, (said, tried, runs) in enumerate(UNDOING):
            with self.subTest(said=said, tried=tried):
                self.start_again()
                actions.record("calendar_add", "Dentist", href=str(number))
                before = [user("undo that")]
                question = self.answered(before)
                self.assertIn(self.ASKS, question)
                self.answered([*before, arty(question), user(said)], *steps_of(tried))
                self.assertEqual(self.did(), runs)

    def test_a_job_runs_only_what_its_own_card_allows(self):
        for choice, steps, runs in JOBS:
            with self.subTest(choice=choice, steps=steps):
                self.start_again()
                self.is_proven = False
                task_id = store.create_task("Tidy", "tidy up", "chat")["id"]
                self.process(task_id, OLD)
                self.assertEqual((store.get_task(task_id)["status"], self.did()), ("waiting", NOTHING))
                if choice is None:
                    self.answered([user("what do you think?"), arty(VAGUE), user("yes")], OLD)
                else:
                    self.assertEqual(background_tasks.decide_task(task_id, choice)[0], 200)
                    self.process(task_id, *steps, "Finished.")
                self.assertEqual(self.did(), runs)

    def process(self, task_id, *steps):
        with self.with_model(steps):
            background_tasks.process_task(store.get_task(task_id))

    def test_every_yes_that_opens_a_question_is_a_yes_that_is_held_to_it(self):
        words = [word for word in re.split(r"[|()?:]+", short_yes.YES_WORDS) if word.isascii() and word.strip()]
        for said in {text for word in words for text in (word, f"{word} please", f"{word}!", f"yes, {word}")}:
            with self.subTest(said=said):
                self.assertTrue(short_yes.is_a_yes(said) or not policy.is_plain_approval(said))


if __name__ == "__main__":
    unittest.main()
