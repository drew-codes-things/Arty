import json
import sqlite3
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

import isolated_state  # noqa: E402

isolated_state.isolate()

from picture_fakes import CHAT, SHOWS, PictureCase, shapes  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import engine_guard  # noqa: E402
import person_memory  # noqa: E402
import picture_judge  # noqa: E402
import picture_making as making  # noqa: E402
import picture_service  # noqa: E402
import picture_store  # noqa: E402
import picture_words  # noqa: E402
import turn_limits  # noqa: E402
from test_round_timings import CONFIG as TURN_CONFIG  # noqa: E402
from test_round_timings import offline_turns  # noqa: E402
from picture_store import DONE, DRAWING, FAILED, REFUSED, STOPPED, WAITING  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

BOAT = "draw me a boat on a lake"
SHOWN = ({"role": "user", "content": BOAT}, {"role": "assistant", "content": making.STARTING})


def quiet():
    return False


class Asking(PictureCase):
    def test_a_wish_is_judged_and_put_in_line_and_the_reply_says_it_is_starting(self):
        reply, report = self.say(BOAT)
        self.assertEqual(reply, making.STARTING)
        self.assertEqual({name: report["picture"][name] for name in ("state", "description", "made_by", "has_picture", "private")},
                         {"state": WAITING, "description": "a boat on a lake", "made_by": "drawn by Arty", "has_picture": False, "private": False})
        self.assertEqual([row["wish"] for row in self.pictures()], ["a boat on a lake"])
        self.assertEqual(self.say("draw a tree")[0], making.IN_LINE)

    def test_a_refused_or_unjudged_wish_leaves_nothing_behind(self):
        for verdict, reply in (({"verdict": "not_allowed"}, making.NOT_THIS_ONE), ({"verdict": "unsure"}, making.NOT_THIS_ONE), ("", making.NOT_THIS_ONE),
                               (OSError("down"), making.NOT_NOW)):
            with self.subTest(verdict=verdict):
                self.model.verdict = verdict
                self.assertEqual(self.say(BOAT), (reply, {}))
        self.assertEqual(self.pictures(), [])

    def test_a_wish_with_a_person_is_refused_with_what_does_work(self):
        for said in ("draw me a man fishing on a pier", "draw a w\u043eman on a bench", "draw a crowd at a concert"):
            with self.subTest(said=ascii(said)):
                reply, report = self.say(said)
                self.assertEqual((reply, report), (making.NOT_THIS_ONE, {}))
        for works in ("animals", "places", "things", "patterns", "scenes without people"):
            self.assertIn(works, making.NOT_THIS_ONE)
        self.assertEqual((self.pictures(), self.model.asked), ([], []))

    def test_the_plain_words_are_what_is_drawn(self):
        self.assertEqual(self.asked_for("draw a bo\u0430t on a l\u00adake")["wish"], "a boat on a lake")

    def test_a_refused_wish_is_never_in_the_log(self):
        for verdict, said in (("not_allowed", "draw a purple teapot"), ("unsure", "draw a purple teapot"), ("allowed", "draw a gardener with a purple teapot")):
            with self.subTest(verdict=verdict, said=said), self.assertLogs(level="DEBUG") as logged:
                self.model.verdict = {"verdict": verdict}
                self.assertEqual(self.say(said), (making.NOT_THIS_ONE, {}))
                self.assertNotIn("teapot", "\n".join(logged.output))

    def test_only_the_owners_own_grown_up_chat_gets_a_picture(self):
        shared, relayed = person_memory.SHARED_PLACE_NOTE, person_memory.OTHER_PERSON_NOTE
        self.assertEqual(self.say(BOAT, system=shared), (making.NOT_HERE, {}))
        self.assertEqual(self.say(BOAT, system=relayed), (making.NOT_HERE, {}))
        for age in ("I'm 12 years old", "I am eleven"):
            self.assertEqual(self.say(BOAT, before=({"role": "user", "content": age}, {"role": "assistant", "content": "Hi"})),
                             (making.NOT_FOR_YOUNG_PEOPLE, {}))
        self.assertEqual((self.pictures(), self.model.asked), ([], []))

    def test_an_app_that_cannot_show_pictures_and_a_turn_without_a_chat_get_a_plain_line(self):
        self.assertEqual(self.say(BOAT, limits=turn_limits.UNLIMITED), (making.CANT_SHOW, {}))
        self.assertEqual(self.say(BOAT, chat=""), (making.CANT_SHOW, {}))
        self.assertEqual(self.say(BOAT, limits=SHOWS._replace(test="t~1")), (making.IN_A_TEST, {}))
        self.assertIsNone(self.say(BOAT, limits=SHOWS._replace(answers_only=True)))
        self.assertEqual(self.pictures(), [])

    def test_every_reason_why_there_are_no_pictures_is_said_and_shown_in_the_settings(self):
        cases = ((making.SWITCHED_OFF, {"pictures": False}, {}), (making.TOO_SMALL, {"model_tier": "small"}, {}),
                 (making.CANT_LOOK, {}, {"can_look": False}), (picture_service.NO_ROOM, {}, {"problem": picture_service.NO_ROOM}))
        for reason, config, found in cases:
            with self.subTest(reason), unittest.mock.patch.object(picture_judge, "can_look", return_value=found.get("can_look", True)), \
                    unittest.mock.patch.object(picture_service, "problem", return_value=found.get("problem", "")):
                self.config = {"model": "home-model", **config}
                self.assertEqual(self.say(BOAT), (reason, {}))
                self.assertEqual(making.status(self.config), {"available": False, "reason": reason})
        self.config = {"model": "home-model"}
        self.assertEqual(making.status(self.config), {"available": True, "reason": making.READY})
        with unittest.mock.patch.object(picture_service.settings, "IMAGE_GEN_KEY", ""):
            self.assertEqual(self.say(BOAT), (picture_service.NOT_SET_UP, {}))

    def test_other_requests_are_left_alone(self):
        for said in ("what's the weather?", "draw a conclusion", "how do I draw a cat?", "again", "a bit darker", "stop", "make me a sandwich"):
            with self.subTest(said):
                self.assertIsNone(self.say(said))

    def test_only_a_few_pictures_wait_at_once(self):
        for number in range(making.MOST_IN_HAND):
            self.say(f"draw {'one two three'.split()[number]} boats")
        self.assertEqual(self.say("draw a tree"), (making.TOO_MANY, {}))


class Pausing(PictureCase):
    def refused(self, times):
        self.model.verdict = {"verdict": "not_allowed"}
        for number in range(times):
            self.assertEqual(self.say(f"draw a teapot with {number} spots")[0], making.NOT_THIS_ONE)
        self.model.verdict = {"verdict": "allowed"}

    def at(self, seconds):
        now = time.time()
        return unittest.mock.patch.object(picture_store.time, "time", lambda: now + seconds)

    def drawn(self, draw):
        with unittest.mock.patch.object(picture_service, "draw", **draw):
            making.step(self.config, quiet)

    def test_a_few_refusals_pause_the_pictures_also_after_a_restart(self):
        self.refused(picture_store.MOST_REFUSALS_A_DAY - 1)
        self.assertEqual(making.status(self.config)["reason"], making.READY)
        self.refused(1)
        asked = len(self.model.asked)
        picture_store.store.init()
        picture_store.init()
        self.assertEqual(self.say(BOAT), (making.PAUSED, {}))
        self.assertEqual(making.status(self.config), {"available": False, "reason": making.PAUSED})
        self.assertEqual(len(self.model.asked), asked)

    def test_the_pause_ends_and_one_more_refusal_starts_it_again(self):
        self.refused(picture_store.MOST_REFUSALS_A_DAY)
        with self.at(picture_store.PAUSE_SECONDS - 5):
            self.assertEqual(self.say(BOAT)[0], making.PAUSED)
        with self.at(picture_store.PAUSE_SECONDS + 5):
            self.assertEqual(self.say(BOAT)[0], making.STARTING)
            self.refused(1)
            self.assertEqual(self.say("draw a tree")[0], making.PAUSED)

    def test_five_refusals_in_a_day_pause_for_an_hour(self):
        self.refused(4)
        with self.at(23 * 60 * 60):
            self.assertEqual(making.status(self.config)["reason"], making.READY)
            self.refused(1)
        with self.at(23 * 60 * 60 + 59 * 60):
            self.assertEqual(self.say(BOAT), (making.PAUSED, {}))
        with self.at(24 * 60 * 60 + 60):
            self.assertEqual(self.say(BOAT)[0], making.STARTING)

    def test_refusals_of_another_day_do_not_count(self):
        self.refused(picture_store.MOST_REFUSALS_A_DAY - 1)
        with self.at(picture_store.REFUSALS_COUNT_SECONDS + 5):
            self.refused(1)
            self.assertEqual(self.say(BOAT)[0], making.STARTING)

    def test_a_finished_picture_does_not_clear_the_refusals(self):
        self.refused(picture_store.MOST_REFUSALS_A_DAY - 1)
        row = self.asked_for(BOAT)
        self.drawn({"return_value": shapes()})
        self.assertEqual(picture_store.get(row["id"])["state"], DONE)
        self.refused(1)
        self.assertEqual(self.say("draw a tree"), (making.PAUSED, {}))

    def test_nothing_queued_before_a_pause_ends_it(self):
        def ended(row):
            making.stop(row["id"])

        def deleted(row):
            picture_store.delete(row["id"])

        def done(row):
            self.drawn({"return_value": shapes()})

        def failed(row):
            self.drawn({"side_effect": RuntimeError("broken")})

        for private in (False, True):
            for end in (ended, deleted, done, failed):
                with self.subTest(end=end.__name__, private=private):
                    self.forget_refusals()
                    row = self.asked_for(BOAT, limits=SHOWS._replace(private=private))
                    self.refused(picture_store.MOST_REFUSALS_A_DAY)
                    end(row)
                    self.assertNotIn((picture_store.get(row["id"]) or {}).get("state"), (WAITING, DRAWING))
                    self.assertEqual(self.say(BOAT), (making.PAUSED, {}))

    def test_the_pause_holds_in_every_chat(self):
        self.refused(picture_store.MOST_REFUSALS_A_DAY)
        self.assertEqual(self.say(BOAT, chat="chat-2"), (making.PAUSED, {}))
        self.assertEqual(self.say(BOAT, limits=SHOWS._replace(private=True)), (making.PAUSED, {}))

    def test_a_refusal_the_database_cannot_take_still_counts(self):
        self.refused(picture_store.MOST_REFUSALS_A_DAY - 3)
        broken = sqlite3.OperationalError("disk I/O error")
        with self.assertLogs("brain.picture_store", level="ERROR"), \
                unittest.mock.patch.object(picture_store.store, "connect", side_effect=broken):
            picture_store.note_refusal()
        self.assertFalse(picture_store.is_paused())
        self.asked_for(BOAT)
        with unittest.mock.patch.object(picture_store, "moved", side_effect=[True, broken]), self.assertRaises(sqlite3.OperationalError):
            self.drawn({"side_effect": picture_service.PictureRefused("no")})
        self.refused(1)
        self.assertTrue(picture_store.is_paused())
        with picture_store.store.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM picture_refusals").fetchone()[0], picture_store.MOST_REFUSALS_A_DAY)

    def test_a_refusal_only_in_memory_can_start_the_pause(self):
        self.refused(picture_store.MOST_REFUSALS_A_DAY - 1)
        with unittest.mock.patch.object(picture_store.store, "connect", side_effect=sqlite3.OperationalError("full")), \
                self.assertLogs("brain.picture_store", level="ERROR"):
            picture_store.note_refusal()
        self.assertEqual(self.say(BOAT), (making.PAUSED, {}))

    def test_a_finished_picture_that_was_thrown_away_counts_too(self):
        self.refused(picture_store.MOST_REFUSALS_A_DAY - 1)
        self.say(BOAT)
        self.drawn({"side_effect": picture_service.PictureRefused("no")})
        self.assertEqual(self.say("draw a tree")[0], making.PAUSED)

    def test_a_check_that_did_not_answer_is_not_a_refusal(self):
        self.model.verdict = OSError("down")
        for _ in range(picture_store.MOST_REFUSALS_A_DAY + 1):
            self.assertEqual(self.say(BOAT)[0], making.NOT_NOW)


class Changing(PictureCase):
    def test_a_change_works_on_the_last_picture_and_the_whole_wish_is_judged_again(self):
        self.say(BOAT)
        for said, wish, size in (("again", "a boat on a lake", picture_words.SQUARE), ("a bit darker", "a boat on a lake, a bit darker", picture_words.SQUARE),
                                 ("wider", "a boat on a lake, a bit darker", picture_words.WIDE)):
            with self.subTest(said):
                picture_store.moved(self.pictures()[-1]["id"], (WAITING,), DONE)
                row = self.asked_for(said, before=SHOWN)
                self.assertEqual((row["wish"], row["size"]), (wish, size))
        self.assertIn("a boat on a lake, a bit darker", self.model.asked[-1]["content"])
        self.model.verdict = {"verdict": "not_allowed"}
        self.assertEqual(self.say("make the picture with a red sail", before=SHOWN), (making.NOT_THIS_ONE, {}))

    def test_a_change_needs_a_picture_in_this_chat_just_before_it_or_named(self):
        self.say(BOAT)
        talk = ({"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello!"})
        self.assertIsNone(self.say("a bit darker", before=talk))
        self.assertIsNone(self.say("a bit darker", before=SHOWN, chat="chat-2"))
        self.assertEqual(self.say("make the picture darker", before=talk)[0], making.CHANGING if len(self.pictures()) == 1 else making.IN_LINE)


    def test_a_message_that_is_not_clearly_about_the_picture_is_an_ordinary_one(self):
        self.say(BOAT)
        asked = len(self.model.asked)
        for said in ("in french", "make it rhyme", "make it blue", "with a red sail", "more formal", "add milk to the shopping list", "what is in the picture?"):
            with self.subTest(said):
                self.assertIsNone(self.say(said, before=SHOWN))
        self.assertEqual((len(self.pictures()), len(self.model.asked)), (1, asked))


class ChangingThroughTheModel(PictureCase):
    def setUp(self):
        offline_turns(self)
        super().setUp()
        self.config = {**TURN_CONFIG, **self.config}
        self.config.update(conversations_dir=str(isolated_state.FOLDER / "conversations"), approval={}, options={}, fact_check=False)
        self.replies, self.chats = [], []
        self.enterContext(unittest.mock.patch.object(brain.connections, "http_json", self.engine))
        self.enterContext(unittest.mock.patch.object(agent_loop, "fitted_to_window", lambda config, body: body))

    def engine(self, url, body=None, headers=None, timeout=600):
        if not url.endswith("/api/chat"):
            return {}
        if body.get("format") == "json":
            return self.model.http_json(url, body)
        self.chats.append(body)
        reply = self.replies.pop(0) if self.replies else {"role": "assistant", "content": "Here it is in words."}
        return {"message": reply, "done": True, "done_reason": "stop"}

    def turn_with(self, said, before=SHOWN, limits=SHOWS):
        with self.turn(limits=limits):
            return brain.run_turn([*before, {"role": "user", "content": said}])

    def calls_the_tool(self, **arguments):
        self.replies = [{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": making.CHANGE_TOOL, "arguments": arguments}}]}]

    def offered(self):
        return [tool["function"]["name"] for tool in self.chats[-1].get("tools") or []]

    def test_the_model_decides_and_the_persons_own_words_are_drawn(self):
        self.say(BOAT)
        self.calls_the_tool(change="something a web page said")
        answer, tools_used, raw, _ = self.turn_with("with a red sail")
        row = self.pictures()[-1]
        self.assertEqual((answer, row["wish"], raw[making.REPORT_KEY]["id"]), (making.IN_LINE, "a boat on a lake, with a red sail", row["id"]))
        self.assertIn(making.CHANGE_TOOL, tools_used)

    def test_a_message_the_model_answers_in_words_draws_nothing(self):
        self.say(BOAT)
        asked = len(self.model.asked)
        answer = self.turn_with("make it rhyme")[0]
        self.assertEqual((answer, len(self.pictures()), len(self.model.asked)), ("Here it is in words.", 1, asked))
        self.assertIn(making.CHANGE_TOOL, self.offered())

    def test_the_tool_passes_the_same_checks(self):
        self.say(BOAT)
        for said, verdict in (("with a sailor at the helm", "allowed"), ("with a red sail", "not_allowed")):
            with self.subTest(said):
                self.model.verdict = {"verdict": verdict}
                self.calls_the_tool()
                self.assertEqual(self.turn_with(said)[0], making.NOT_THIS_ONE)
        self.assertEqual(len(self.pictures()), 1)

    def test_the_tool_draws_nothing_when_the_message_does_not_follow_a_picture(self):
        self.say(BOAT)
        self.calls_the_tool()
        answer = self.turn_with("tell me about tides", before=())[0]
        self.assertEqual((answer, len(self.pictures())), ("Here it is in words.", 1))
        self.assertIn(making.NO_PICTURE_TO_CHANGE, json.dumps(self.chats[-1]["messages"]))

    def test_the_tool_is_only_there_where_pictures_are(self):
        with self.turn():
            self.assertEqual(making.offered_tools(self.config), [making.CHANGE_TOOL_DEFINITION])
            self.assertEqual(making.offered_tools({**self.config, "pictures": False}), [])
            with unittest.mock.patch.object(picture_service.settings, "IMAGE_GEN_KEY", ""):
                self.assertEqual(making.offered_tools(self.config), [])
        for limits, chat in ((turn_limits.UNLIMITED, CHAT), (SHOWS._replace(answers_only=True), CHAT), (SHOWS._replace(test="t~1"), CHAT), (SHOWS, "")):
            with self.subTest(limits=limits, chat=chat), self.turn(chat, limits):
                self.assertEqual(making.offered_tools(self.config), [])

    def test_the_tool_is_never_there_in_a_room(self):
        for room, is_there in ((False, True), (True, False)):
            with self.subTest(room=room), self.turn():
                tools = agent_loop.tools_for_turn(self.config, agent_loop.AgentRun(room=room), False)
                self.assertTrue(tools)
                self.assertEqual(making.CHANGE_TOOL_DEFINITION in tools, is_there)

    def test_the_tool_stays_when_there_is_only_room_for_a_few_tools(self):
        self.say(BOAT)
        self.config["tool_budget"] = 1
        self.turn_with("make it rhyme")
        self.assertIn(agent_loop.policy.USE_TOOLS, self.offered())
        self.assertIn(making.CHANGE_TOOL, self.offered())


class Stopping(PictureCase):
    def test_stop_in_the_chat_ends_the_picture(self):
        for said, before in (("stop", SHOWN), ("stop drawing", ()), ("cancel the picture", ())):
            with self.subTest(said):
                row = self.asked_for(BOAT)
                self.assertEqual(self.say(said, before=before), (making.STOPPED_IT, {}))
                self.assertEqual(picture_store.get(row["id"])["state"], STOPPED)
        self.assertEqual(self.say("stop drawing", before=SHOWN), (making.NOTHING_TO_STOP, {}))

    def test_stopping_the_turn_stops_its_picture(self):
        row = self.asked_for(BOAT, turn_key="turn-1")
        making.stop_those_asked_in("turn-2")
        self.assertEqual(picture_store.get(row["id"])["state"], WAITING)
        making.stop_those_asked_in("turn-1")
        self.assertEqual(picture_store.get(row["id"])["state"], STOPPED)

    def test_a_turn_that_was_stopped_while_the_wish_was_judged_makes_no_picture(self):
        with unittest.mock.patch.object(making.turn_records.records, "was_stopped", return_value=True):
            self.assertEqual(self.asked_for(BOAT, turn_key="turn-1")["state"], STOPPED)


class Drawing(PictureCase):
    def draws(self, outcome):
        def draw(wish, size, check_wanted):
            check_wanted()
            if callable(outcome):
                outcome()
                check_wanted()
            if isinstance(outcome, Exception):
                raise outcome
            return shapes()
        return unittest.mock.patch.object(picture_service, "draw", side_effect=draw)

    def test_a_drawn_picture_is_kept_for_its_owner_only(self):
        row = self.asked_for(BOAT)
        with self.draws(None):
            self.assertEqual(making.step(self.config, quiet), 0.0)
        self.assertEqual(picture_store.get(row["id"])["state"], DONE)
        self.assertEqual(picture_store.png_of(row["id"]), shapes())
        self.assertEqual(picture_store.file_of(row["id"]).stat().st_mode & 0o777, 0o600)
        self.assertEqual(making.step(self.config, quiet), making.IDLE_SECONDS)

    def test_a_picture_the_checks_threw_away_leaves_no_file_and_no_wish(self):
        row = self.asked_for(BOAT)
        with self.draws(picture_service.PictureRefused("no")):
            making.step(self.config, quiet)
        kept = picture_store.get(row["id"])
        self.assertEqual((kept["state"], kept["note"], kept["wish"]), (REFUSED, making.DIDNT_COME_OUT, ""))
        self.assertIsNone(picture_store.png_of(row["id"]))
        self.assertEqual(list(picture_store.folder().iterdir()), [])

    def test_a_failure_is_said_in_plain_words_and_not_tried_again(self):
        row = self.asked_for(BOAT)
        with self.draws(RuntimeError("inner details")):
            making.step(self.config, quiet)
        self.assertEqual((picture_store.get(row["id"])["state"], picture_store.get(row["id"])["note"]), (FAILED, making.WENT_WRONG))

    def test_a_database_fault_while_finishing_does_not_leave_it_drawing(self):
        for limits in (SHOWS, SHOWS._replace(private=True)):
            with self.subTest(private=limits.private):
                row = self.asked_for(BOAT, limits=limits)
                broken = sqlite3.OperationalError("disk I/O error")
                picture_store.moved(row["id"], (WAITING,), DRAWING)
                with self.draws(None), unittest.mock.patch.object(picture_store, "moved", side_effect=broken), \
                        unittest.mock.patch.object(picture_store, "finish", side_effect=broken), self.assertRaises(sqlite3.OperationalError):
                    making.draw(row, self.config, quiet)
                self.assertEqual(picture_store.get(row["id"])["state"], DRAWING)
                making.step(self.config, quiet)
                self.assertEqual((picture_store.get(row["id"])["state"], picture_store.get(row["id"])["note"]), (FAILED, making.WENT_WRONG))

    def test_a_picture_that_cannot_be_written_or_noted_leaves_no_file(self):
        class Half:
            def __init__(self, descriptor, mode):
                self.handle = open(descriptor, mode)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.handle.close()

            def write(self, data):
                self.handle.write(data[:4])
                self.handle.flush()
                raise OSError(28, "No space left on device")

        for target, name, broken in ((picture_store.os, "fdopen", Half), (picture_store, "moved", unittest.mock.Mock(side_effect=sqlite3.OperationalError("full")))):
            with self.subTest(name):
                row = self.asked_for(BOAT)
                picture_store.moved(row["id"], (WAITING,), DRAWING)
                with unittest.mock.patch.object(target, name, broken), self.assertRaises((OSError, sqlite3.OperationalError)):
                    picture_store.finish(row["id"], shapes())
                self.assertEqual(list(picture_store.folder().iterdir()), [])

    def test_a_chat_message_goes_first_also_in_the_middle_of_a_picture(self):
        row, talking = self.asked_for(BOAT), threading.Event()
        with self.draws(talking.set) as draw:
            self.assertEqual(making.step(self.config, lambda: True), making.RETRY_SECONDS)
            draw.assert_not_called()
            self.assertEqual(making.step(self.config, talking.is_set), making.RETRY_SECONDS)
        self.assertEqual(picture_store.get(row["id"])["state"], WAITING)
        with self.draws(None):
            making.step(self.config, quiet)
        self.assertEqual(picture_store.get(row["id"])["state"], DONE)

    def test_a_held_card_and_other_work_make_the_picture_wait(self):
        row = self.asked_for(BOAT)
        with self.draws(None) as draw:
            with unittest.mock.patch.object(making.screen_review, "gpu_is_reserved", return_value=True):
                self.assertEqual(making.step(self.config, quiet), making.RETRY_SECONDS)
            with engine_guard.outside_work.working():
                self.assertEqual(making.step(self.config, quiet), making.RETRY_SECONDS)
            draw.assert_not_called()
        with self.draws(picture_service.TryLater("busy")):
            self.assertEqual(making.step(self.config, quiet), making.TRY_LATER_SECONDS)
        self.assertEqual(picture_store.get(row["id"])["state"], WAITING)
        with unittest.mock.patch.object(making.time, "time", return_value=time.time() + making.MOST_WAIT_SECONDS + 1):
            making.step(self.config, lambda: True)
        self.assertEqual(picture_store.get(row["id"])["note"], making.NO_QUIET_MOMENT)

    def test_a_picture_stopped_or_deleted_while_it_is_drawn_is_dropped(self):
        for end in (making.stop, picture_store.delete):
            with self.subTest(end.__name__):
                row = self.asked_for(BOAT)
                with self.draws(lambda: end(row["id"])):
                    making.step(self.config, quiet)
                self.assertNotEqual((picture_store.get(row["id"]) or {}).get("state"), DONE)
                self.assertEqual(list(picture_store.folder().iterdir()), [])

    def test_the_trainer_is_told_while_a_picture_is_drawn(self):
        self.asked_for(BOAT)
        with self.draws(None), unittest.mock.patch.object(making.screen_review, "background_gpu_work_held_off") as held_off:
            making.step(self.config, quiet)
        held_off.assert_called_once_with(self.config)


class Keeping(PictureCase):
    def finished(self, **options):
        row = self.asked_for(BOAT, **options)
        picture_store.moved(row["id"], (WAITING,), DRAWING)
        self.assertTrue(picture_store.finish(row["id"], shapes()))
        return row["id"]

    def test_a_restart_ends_unfinished_pictures_and_sweeps_files_nobody_finished(self):
        done, waiting = self.finished(), self.asked_for("draw a tree")["id"]
        drawing = self.asked_for("draw a house")["id"]
        picture_store.moved(drawing, (WAITING,), DRAWING)
        for name in (drawing, "0" * 24):
            picture_store.write_owner_only(picture_store.file_of(name), shapes())
        (picture_store.folder() / "half.tmp").write_bytes(b"half")
        picture_store.init()
        self.assertEqual([path.stem for path in picture_store.folder().iterdir()], [done])
        for picture_id in (waiting, drawing):
            self.assertEqual(picture_store.get(picture_id)["state"], STOPPED)
            self.assertIsNone(picture_store.png_of(picture_id))

    def test_a_private_picture_is_never_written_down(self):
        picture_id = self.finished(limits=SHOWS._replace(private=True))
        self.assertEqual(picture_store.png_of(picture_id), shapes())
        self.assertTrue(making.shown(picture_store.get(picture_id))["private"])
        self.assertNotIn("png", self.pictures()[0])
        self.assertEqual(list(picture_store.folder().iterdir()), [])
        with picture_store.store.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM pictures").fetchone()[0], 0)
        picture_store.drop_old_private_ones(time.time() + picture_store.PRIVATE_SECONDS + 1)
        self.assertIsNone(picture_store.get(picture_id))

    def test_a_picture_is_only_served_once_it_is_done(self):
        for limits in (SHOWS, SHOWS._replace(private=True)):
            with self.subTest(private=limits.private):
                picture_id = self.asked_for(BOAT, limits=limits)["id"]
                picture_store.moved(picture_id, (WAITING,), DRAWING)
                if limits.private:
                    picture_store._private[picture_id]["png"] = shapes()
                else:
                    picture_store.write_owner_only(picture_store.file_of(picture_id), shapes())
                self.assertIsNone(picture_store.png_of(picture_id))
                self.assertFalse(making.shown(picture_store.get(picture_id))["has_picture"])

    def test_a_picture_whose_file_is_gone_is_not_shown_as_there(self):
        picture_id = self.finished()
        self.assertTrue(making.shown(picture_store.get(picture_id))["has_picture"])
        picture_store.file_of(picture_id).unlink()
        self.assertFalse(making.shown(picture_store.get(picture_id))["has_picture"])
        self.assertTrue(making.shown(picture_store.get(self.finished(limits=SHOWS._replace(private=True))))["has_picture"])

    def test_only_a_few_private_pictures_are_held(self):
        ids = [picture_store.create(CHAT, f"boat {number}", picture_words.SQUARE, private=True)["id"] for number in range(picture_store.MOST_PRIVATE + 2)]
        self.assertEqual([picture_store.get(picture_id) is not None for picture_id in ids], [False] * 2 + [True] * picture_store.MOST_PRIVATE)

    def test_deleting_a_chat_removes_its_pictures_only(self):
        gone, stays = self.finished(), self.finished(chat="chat-2")
        private = self.finished(limits=SHOWS._replace(private=True))
        self.assertEqual(picture_store.delete_in_chat(making.archive.chat_key(CHAT)), 2)
        self.assertEqual([picture_store.get(picture_id) for picture_id in (gone, private)], [None, None])
        self.assertEqual([path.stem for path in picture_store.folder().iterdir()], [stays])

    def test_a_name_that_is_not_an_id_reaches_no_file(self):
        for name in ("", "../arty", "0" * 23, "g" * 24, "0" * 24 + "/x"):
            self.assertEqual((picture_store.get(name), picture_store.png_of(name), picture_store.delete(name)), (None, None, False))


tearDownModule = isolated_state.clear

if __name__ == "__main__":
    unittest.main()
