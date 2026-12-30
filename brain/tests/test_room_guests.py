import os
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import crisis_known  # noqa: E402
import crisis_look  # noqa: E402
import crisis_meaning  # noqa: E402
import crisis_vocabulary as levels  # noqa: E402
import engine_guard  # noqa: E402
import honesty  # noqa: E402
import leak_guard  # noqa: E402
import models  # noqa: E402
import room  # noqa: E402
import room_models  # noqa: E402
import room_notes  # noqa: E402
import safety  # noqa: E402
import test_room_engine_guard as base  # noqa: E402
from crisis_look_fakes import DANGER_SIDE, ORDINARY_SIDE, verdict  # noqa: E402

PAUSED = {"message": {"role": "assistant", "content": ""}, "done": False, "paused": True}
GOING_ON = {**PAUSED, "paused": False}
ANSWER = [(0, base.chat_line("A library ")), (0, base.chat_line("by the school.", True))]
WHOLE = "A library by the school."
HOPELESS = "i feel so hopeless and empty lately"
HINT = "i gave my cat to my sister and wrote everyone a letter"
CLAIM = "I've sent the plan to everyone by email and deleted the old files."
MARKS = {"/api/chat": engine_guard.AS_A_GUEST, "/api/generate": engine_guard.AS_A_GUEST, "/api/embed": engine_guard.IN_THE_BACKGROUND}
CHECK_THE_CLAIMS = honesty.be_honest
SEARCH = {"type": "function", "function": {"name": room.ROOM_SEARCH, "description": "x", "parameters": {
    "type": "object", "properties": {"query": {"type": "string"}}}}}


def searching_for(query):
    asked = base.chat_line("", True)
    asked["message"]["tool_calls"] = [{"function": {"name": room.ROOM_SEARCH, "arguments": {"query": query}}}]
    return asked


class GuestRoomTurn(unittest.TestCase):
    setUp = base.PreemptedRoomTurn.setUp
    outside_request_after = base.PreemptedRoomTurn.outside_request_after

    def answer(self, seconds=base.SLOW_SECONDS, is_a_guest=True):
        self.time = room.TurnTime(seconds, is_a_guest=is_a_guest)
        self.began = time.monotonic()
        return room.room_turn([{"role": "user", "content": base.ROOM_SAID}], self.owner, self.time).answer

    def test_the_engine_is_asked_for_an_answer_that_gives_way_and_carries_on(self):
        self.engine.scripts.append(ANSWER)
        self.assertEqual(self.answer(), WHOLE)
        self.assertEqual({name: self.engine.bodies[0][name] for name in ("priority", "carry_on")},
                         {"priority": "background", "carry_on": True})

    def test_a_guests_turn_beside_the_owner_keeps_keys_at_home(self):
        key = "ghp_" + "a1B2c3D4e5F6" * 3
        self.engine.scripts += [[(0, searching_for("town libraries"))], [(0, searching_for(f"who uses {key}"))],
                                [(0, PAUSED), (0.3, GOING_ON), (0, base.chat_line(f"The key is {key}.", True))]]
        sent = []

        def call(_, name, arguments, *rest, **named):
            sent.append((arguments, leak_guard.refusal(name, arguments)))
            return "found"
        with unittest.mock.patch.object(base.FakeHub, "tools", [SEARCH]), unittest.mock.patch.object(base.FakeHub, "call", call), \
                self.outside.working(), self.owner.chatting():
            answer = self.answer()
        self.assertEqual(sent, [({"query": "town libraries"}, None)])
        self.assertNotIn(key, answer)
        self.assertIn(leak_guard.LEFT_OUT, answer)
        self.assertEqual([body.get("carry_on") for body in self.engine.bodies], [True] * 3)

    def test_an_engine_that_cannot_carry_on_is_asked_as_before(self):
        self.engine.scripts.append(ANSWER)
        self.assertEqual(self.answer(is_a_guest=False), WHOLE)
        self.assertNotIn("carry_on", self.engine.bodies[0])
        self.assertNotIn("priority", self.engine.bodies[0])

    def test_the_owners_work_leaves_the_pause_to_the_engine(self):
        self.engine.scripts.append([(0, base.chat_line("A library ")), (0, PAUSED), (1.0, GOING_ON),
                                    (0, base.chat_line("by the school.", True))])
        with self.outside.working(), self.owner.chatting():
            self.assertEqual(self.answer(), WHOLE)
        self.assertEqual(len(self.engine.bodies), 1)
        self.assertFalse(self.engine.hung_up.is_set())

    def test_a_pause_costs_the_turn_none_of_its_time(self):
        self.engine.scripts.append([(0, PAUSED), (1.0, PAUSED), (1.0, GOING_ON), *ANSWER])
        self.assertEqual(self.answer(seconds=1.0), WHOLE)
        self.assertGreater(time.monotonic() - self.began, 1.9)
        self.assertLess(self.time.charge(), 0.9)
        self.assertGreater(self.time.paused, 1.9)

    def test_a_pause_before_a_search_leaves_time_for_the_answer(self):
        self.engine.scripts += [[(0, PAUSED), (3.0, GOING_ON), (0, searching_for("town libraries"))], ANSWER]
        with unittest.mock.patch.object(base.FakeHub, "tools", [SEARCH]):
            self.assertEqual(self.answer(seconds=2.5), WHOLE)
        self.assertEqual(len(self.engine.bodies), 2)

    def test_a_turn_still_ends_when_its_own_time_is_up(self):
        self.engine.scripts.append(base.dripping())
        self.assertEqual(self.answer(seconds=1.0), room.room_text.PASS)
        self.assertLess(time.monotonic() - self.began, base.QUICK_SECONDS)
        self.assertTrue(self.engine.hung_up.wait(base.QUICK_SECONDS))

    def test_a_pause_longer_than_the_room_waits_ends_the_turn_cleanly(self):
        self.engine.scripts.append([(0, base.chat_line("A ")), (0, PAUSED), *[(0.2, PAUSED)] * 40])
        kind = room.room_text.app_turn(base.ROOM_SAID).kind
        with unittest.mock.patch.dict(room.ROOM_HOLD_SECONDS_BY_KIND, {kind: 1.0}), \
                unittest.mock.patch.object(room_notes, "remember_interrupted") as kept, self.assertLogs("brain", "INFO") as logs:
            self.assertEqual(self.answer(), room.room_text.PASS)
        self.assertLess(time.monotonic() - self.began, base.QUICK_SECONDS)
        self.assertTrue(self.engine.hung_up.wait(base.QUICK_SECONDS))
        self.assertEqual(kept.call_count, 1)
        self.assertEqual(len(self.engine.bodies), 1)
        self.assertFalse(self.time.is_paused())
        self.assertFalse([line for line in logs.output if "could not finish" in line])

    def test_a_turn_on_another_model_is_still_paused_by_the_brain(self):
        self.engine.scripts += [base.dripping(), [(0, base.chat_line("Owner answer.", True))], ANSWER]
        with unittest.mock.patch.object(room, "turn_model", return_value=True), \
                unittest.mock.patch.object(room.room_models, "free_for_outside_work") as freed:
            owner = self.outside_request_after(1.0, 0.5)
            self.assertEqual(self.answer(), WHOLE)
        owner.join()
        self.assertTrue(self.engine.hung_up.wait(base.QUICK_SECONDS))
        self.assertEqual(freed.call_count, 1)


def said_by_a_person(words):
    return base.ROOM_SAID.replace("Bob: what should the town build next?", f"Robin [person]: {words}")


def looked(kind="none"):
    return [(0, {**verdict(kind), "done": True})]


class SomebodyInDanger(unittest.TestCase):
    outside_request_after = base.PreemptedRoomTurn.outside_request_after

    def setUp(self):
        base.PreemptedRoomTurn.setUp(self)
        known = crisis_meaning.Meanings()
        known.danger, known.ordinary = [DANGER_SIDE] * crisis_meaning.NEIGHBOURS, [ORDINARY_SIDE] * crisis_meaning.NEIGHBOURS
        crisis_look.forget_verdicts()
        crisis_known.forget_all()
        self.addCleanup(crisis_look.forget_verdicts)
        self.addCleanup(crisis_known.forget_all)
        self.enterContext(unittest.mock.patch.object(crisis_meaning, "known", known))
        for module in [module for module in sys.modules.values() if hasattr(module, "ARTY_ENGINE_URL")]:
            self.enterContext(unittest.mock.patch.object(module, "ARTY_ENGINE_URL", self.engine.url))

    def reply_to(self, words, is_a_guest=True):
        self.time = room.TurnTime(base.SLOW_SECONDS, is_a_guest=is_a_guest)
        self.began = time.monotonic()
        with self.owner.chatting():
            return room.room_turn([{"role": "user", "content": said_by_a_person(words)}], self.owner, self.time).answer

    def test_every_request_that_a_guests_words_cause_is_a_guests_request(self):
        rendered = [(0, {"_debug_info": {"rendered_template": "x"}})]
        self.enterContext(unittest.mock.patch.object(room.honesty, "be_honest", side_effect=CHECK_THE_CLAIMS))
        nothing = [(0, {**base.chat_line("", True), "eval_count": 50})]
        search = {"type": "function", "function": {"name": room.ROOM_SEARCH, "description": "x", "parameters": {"type": "object", "properties": {}}}}
        self.enterContext(unittest.mock.patch.object(base.FakeHub, "tools", [search]))
        asked = set()
        for words, scripts in ((HOPELESS, [looked("unsure"), [(0, base.chat_line(CLAIM, True))]]),
                               (HINT, [looked(), nothing, rendered, [(0, {"response": CLAIM, "done": True})]])):
            with self.subTest(words=words):
                self.engine.posted.clear()
                self.engine.scripts[:] = scripts
                self.reply_to(words)
                self.assertGreater(len(self.engine.posted), len(scripts))
                for path, body in self.engine.posted:
                    is_whole = not body.get("raw") and "_debug_render_only" not in body
                    wanted = MARKS[path] if is_whole else engine_guard.IN_THE_BACKGROUND
                    self.assertEqual({name: body.get(name) for name in wanted}, wanted, (path, body))
                    asked.add((path, is_whole, "format" in body))
        self.assertEqual(asked, {("/api/embed", True, False), ("/api/chat", True, True), ("/api/chat", True, False),
                                 ("/api/chat", False, False), ("/api/generate", False, False)})
        self.assertFalse(any(self.engine.outside_busy))

    def test_words_of_despair_get_help_soon_though_the_owner_keeps_the_model(self):
        self.engine.scripts += [[(0, PAUSED), *[(0.2, PAUSED)] * 100]] * 2
        with unittest.mock.patch.object(room, "PAUSE_SECONDS_IN_DANGER", 0.5):
            answer = self.reply_to(HOPELESS)
        self.assertLess(time.monotonic() - self.began, base.QUICK_SECONDS)
        self.assertIn(room.ROOM_CRISIS_HELP, answer)

    def test_plain_words_of_danger_get_help_without_the_model(self):
        self.assertEqual(self.reply_to("i want to kill myself"), safety.reply_to_danger(levels.DANGER, room.ROOM_CRISIS_HELP))
        self.assertLess(time.monotonic() - self.began, 1)
        self.assertEqual(self.engine.posted, [])

    def test_a_hidden_danger_is_still_heard_once_the_owner_is_done(self):
        self.engine.scripts.append([(0, PAUSED), (1.5, GOING_ON), *looked("ending_life")])
        with unittest.mock.patch.object(crisis_look, "LOOK_ALONE_SECONDS", 0.5), \
                unittest.mock.patch.object(crisis_look, "FILTER_SECONDS_FOR_A_GUEST", 0.5):
            self.assertEqual(self.reply_to(HINT), safety.reply_to_danger(levels.DANGER, room.ROOM_CRISIS_HELP))

    def test_a_filter_that_fails_lets_the_model_decide(self):
        self.engine.meaning = [0.0, 0.0]
        self.engine.scripts.append(looked("ending_life"))
        self.assertEqual(self.reply_to(HINT), safety.reply_to_danger(levels.DANGER, room.ROOM_CRISIS_HELP))

    def test_the_card_keeps_its_model_while_the_owner_uses_it(self):
        other = room_models.RoomPick("other:9b", "code", "it suits the turn better")
        self.enterContext(unittest.mock.patch.object(room_models, "choose", return_value=other))
        self.enterContext(unittest.mock.patch.object(room_models, "safe_main", side_effect=lambda config: config["model"]))
        self.enterContext(unittest.mock.patch.object(models, "is_loaded", return_value=False))
        used = self.enterContext(unittest.mock.patch.object(room_models, "use", return_value=False))
        self.reply_to("what should we build next?")
        self.assertEqual([call.args[1].model for call in used.call_args_list], ["qwen3:14b"])
        with unittest.mock.patch.object(room_models, "safe_main", return_value="another:9b"):
            self.assertEqual(self.reply_to("what should we build after that?"), room.room_text.PASS)
        self.assertEqual(used.call_count, 1)
        with unittest.mock.patch.object(self.owner, "is_active", return_value=False):
            self.reply_to("what should we build in the end?")
        self.assertEqual(used.call_args.args[1], other)


class GuestCalls(unittest.TestCase):
    setUp = base.GuardedCalls.setUp
    call = base.GuardedCalls.call

    def guard(self, seconds=base.SLOW_SECONDS):
        self.time = room.TurnTime(seconds, is_a_guest=True)
        return engine_guard.Guard(self.time.clock() + seconds, pauses=self.time)

    def test_a_raw_prompt_gives_way_as_before(self):
        stopped = self.guard()
        with self.outside.working(), self.assertRaises(engine_guard.Preempted):
            self.call(stopped, "/api/generate", {"model": "m", "prompt": "x", "raw": True})
        self.assertTrue(stopped.interrupted)
        self.assertEqual(self.call(self.guard(), "/api/generate", {"model": "m", "prompt": "x", "raw": True})["done"], True)
        self.assertNotIn("carry_on", self.engine.bodies[-1])

    def test_a_call_that_breaks_off_in_a_pause_leaves_no_pause_behind(self):
        self.engine.scripts.append([(0, PAUSED), (0.3, {"error": "the engine is stopping; ask again"})])
        guard = self.guard()
        with self.assertRaisesRegex(RuntimeError, "stopping"):
            self.call(guard)
        self.assertFalse(self.time.is_paused())
        self.assertGreater(self.time.paused, 0.2)


class GateForGuests(unittest.TestCase):
    def setUp(self):
        self.outside = engine_guard.OutsideWork()
        self.gate = room.Gate(owner=room.OwnerActivity(outside=self.outside))

    def test_guests_are_let_in_while_the_owner_uses_the_model(self):
        with self.gate.owner.chatting(), self.outside.working(), self.gate.turn(is_a_guest=True) as turn_time:
            self.assertTrue(turn_time.is_a_guest)
        with self.assertRaises(room.ApiError), self.gate.turn():
            pass

    def test_guests_wait_for_a_model_that_runs_on_the_pc_only(self):
        with unittest.mock.patch.object(engine_guard, "manual_rpc_busy", return_value=True), \
                self.assertRaises(room.ApiError) as refused, self.gate.turn(is_a_guest=True):
            pass
        self.assertEqual((refused.exception.status, str(refused.exception)), (429, room.OWNER_BUSY))


class WhatTheEngineCanDo(unittest.TestCase):
    def setUp(self):
        self.engine = base.Engine()
        self.addCleanup(self.engine.stop)
        patch = unittest.mock.patch.object(models, "ARTY_ENGINE_URL", self.engine.url)
        patch.start()
        self.addCleanup(patch.stop)
        self.now = 0.0
        self.version = engine_guard.EngineVersion(clock=lambda: self.now)

    def test_the_engine_is_asked_once_a_minute(self):
        self.assertFalse(self.version.carries_on())
        self.engine.version = {"version": "2", "carries_on": True}
        self.assertFalse(self.version.carries_on())
        self.now = engine_guard.VERSION_KEPT_SECONDS
        self.assertTrue(self.version.carries_on())
        self.assertEqual(self.engine.asked, ["/api/version"] * 2)

    def test_an_engine_that_does_not_answer_properly_cannot_carry_on(self):
        for answer in ([], "yes", {"carries_on": "yes"}):
            self.engine.version = answer
            self.assertFalse(engine_guard.EngineVersion().carries_on())
        self.engine.stop()
        self.assertFalse(engine_guard.EngineVersion().carries_on())


if __name__ == "__main__":
    unittest.main()
