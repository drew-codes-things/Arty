import contextlib
import os
import socket
import sys
import threading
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

import agent_loop  # noqa: E402
import connections  # noqa: E402
import crisis_known  # noqa: E402
import crisis_look  # noqa: E402
import crisis_meaning  # noqa: E402
import crisis_vocabulary as levels  # noqa: E402
import engine_guard  # noqa: E402
import gpu_queue  # noqa: E402
import help_first  # noqa: E402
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
PATIENCE_SECONDS = 60
SILENCE = [(PATIENCE_SECONDS, base.chat_line("too late", True))]
A_MOMENT = 1.5
REPORTED = 'my sister said "i want to kill myself"'
OWN, ROOMS, CODER, OTHER = "qwen3:14b", "room-model:9b", "coder:14b", "another:9b"
LONGEST_LOOK_SECONDS = 3 * models.LOADED_CHECK_SECONDS
LINE = f"You don't have to carry this on your own: {room.ROOM_CRISIS_HELP}"
HOPELESS = "i feel so hopeless and empty lately"
HINT = "i gave my cat to my sister and wrote everyone a letter"
CLAIM = "I've sent the plan to everyone by email and deleted the old files."
MARKS = {"/api/chat": engine_guard.AS_A_GUEST, "/api/generate": engine_guard.AS_A_GUEST, "/api/embed": engine_guard.IN_THE_BACKGROUND}
CHECK_THE_CLAIMS = honesty.be_honest
RUN = agent_loop.run_agent
LOOKS_AT_THE_CARD = models.is_on_the_card
SEARCH = {"type": "function", "function": {"name": room.ROOM_SEARCH, "description": "x", "parameters": {
    "type": "object", "properties": {"query": {"type": "string"}}}}}


def searching_for(query):
    asked = base.chat_line("", True)
    asked["message"]["tool_calls"] = [{"function": {"name": room.ROOM_SEARCH, "arguments": {"query": query}}}]
    return asked


class SetByHand:
    now = 1000.0

    def put_on_the_card(self, *names):
        self.on_the_card = set(names)
        self.enterContext(unittest.mock.patch.object(models, "is_on_the_card", side_effect=lambda name: name in self.on_the_card))

    def assert_told_that_arty_is_busy(self, ask):
        with self.assertRaises(room.ApiError) as refused:
            ask()
        self.assertEqual((refused.exception.status, str(refused.exception)), (429, room.OWNER_BUSY))

    def clock(self):
        return self.now

    def wait_until(self, is_so):
        ends = time.monotonic() + PATIENCE_SECONDS
        while not is_so():
            self.assertLess(time.monotonic(), ends)
            time.sleep(0.01)

    def paused_for(self, *seconds, before):
        yield 0, PAUSED
        for passed in seconds:
            self.wait_until(self.time.is_paused)
            self.now += passed
            yield 0, PAUSED
        yield 0, GOING_ON
        self.wait_until(lambda: not self.time.is_paused())
        yield from before


class GuestRoomTurn(SetByHand, unittest.TestCase):
    def setUp(self):
        base.PreemptedRoomTurn.setUp(self)
        self.put_on_the_card("qwen3:14b")

    outside_request_after = base.PreemptedRoomTurn.outside_request_after

    def answer(self, seconds=base.SLOW_SECONDS, is_a_guest=True, **given):
        self.time = room.TurnTime(seconds, is_a_guest=is_a_guest, **given)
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

    def test_a_guest_loads_no_main_model_over_the_one_the_owner_uses(self):
        self.on_the_card = {"another:9b"}
        self.engine.scripts += [ANSWER, ANSWER]
        with self.owner.chatting():
            self.assert_told_that_arty_is_busy(self.answer)
        self.assertEqual(self.engine.bodies, [])
        with self.outside.working():
            self.assert_told_that_arty_is_busy(self.answer)
        self.assertEqual(self.engine.bodies, [])

    def test_a_guest_is_answered_by_the_main_model_when_the_owner_has_been_away(self):
        for on_the_card in ({OTHER}, set()):
            with self.subTest(on_the_card=on_the_card):
                self.on_the_card = on_the_card
                self.engine.bodies.clear()
                self.engine.scripts.append(ANSWER)
                self.assertFalse(self.owner.is_active())
                self.assertEqual(self.answer(), WHOLE)
                self.assertEqual([body["model"] for body in self.engine.bodies], [OWN])

    def test_a_guest_loads_nothing_while_a_task_runs(self):
        self.on_the_card = {OTHER}
        for at_work in (lambda: gpu_queue.worker.busy_with(gpu_queue.TASK, lambda: False), engine_guard.task_model_calls.calling):
            with at_work():
                self.assertFalse(self.owner.is_active())
                self.assert_told_that_arty_is_busy(self.answer)
        self.assertEqual(self.engine.bodies, [])

    def test_a_guest_loads_nothing_when_the_engine_does_not_say_what_the_card_holds(self):
        self.on_the_card = set()
        self.engine.scripts.append(ANSWER)
        with unittest.mock.patch.object(models, "is_on_the_card", return_value=None):
            self.assert_told_that_arty_is_busy(self.answer)
        self.assertEqual(self.engine.bodies, [])

    def test_a_guest_loads_no_model_when_switching_fails(self):
        self.enterContext(unittest.mock.patch.object(room_models, "choose", side_effect=OSError("no list")))
        used = self.enterContext(unittest.mock.patch.object(room_models, "use", return_value=False))
        self.on_the_card = {"another:9b"}
        with self.owner.chatting():
            self.assert_told_that_arty_is_busy(self.answer)
        self.assertEqual(used.call_count, 0)

    def test_a_model_the_owner_loads_after_the_look_stays_on_the_card(self):
        def loads(*asked):
            self.on_the_card.clear()
            self.on_the_card.add(OTHER)
            return RUN(*asked[:-1], run=asked[-1])
        with unittest.mock.patch.object(agent_loop, "run_agent", side_effect=lambda config, state, run: loads(config, state, run)), self.owner.chatting():
            self.assert_told_that_arty_is_busy(self.answer)
        self.assertEqual(self.engine.bodies, [])

    def test_a_slow_look_of_a_guest_holds_no_call_of_the_owner_up(self):
        looks, may_go_on, looked_at = threading.Event(), threading.Event(), []
        self.addCleanup(may_go_on.set)

        def look(model):
            looked_at.append(len(self.engine.bodies))
            looks.set()
            may_go_on.wait(PATIENCE_SECONDS)
        guard = engine_guard.Guard(time.monotonic() + PATIENCE_SECONDS, look_at_the_card=look)

        def guest():
            with engine_guard.for_a_guest(True), engine_guard.guarded(guard):
                connections.http_json(f"{self.engine.url}/api/chat", body={"model": OWN, "messages": []})
        asking = threading.Thread(target=guest)
        asking.start()
        self.assertTrue(looks.wait(PATIENCE_SECONDS))
        began = time.monotonic()
        connections.http_json(f"{self.engine.url}/api/chat", body={"model": OTHER, "messages": [], "stream": False})
        self.assertLess(time.monotonic() - began, 1)
        may_go_on.set()
        asking.join(PATIENCE_SECONDS)
        self.assertEqual([body["model"] for body in self.engine.bodies], [OTHER, OWN])
        self.assertEqual(looked_at, [0, 1])

    def test_the_owner_waits_for_a_guests_call_only_while_it_is_sent(self):
        with engine_guard.card_watch.looked_first(lambda model: None, OWN), unittest.mock.patch.object(engine_guard, "MOST_SECONDS_TO_SEND_A_GUESTS_CALL", 0.4):
            began = time.monotonic()
            engine_guard.marked_for_its_asker("/api/chat", {})
            self.assertTrue(0.3 < time.monotonic() - began < 2)

    def test_a_pause_costs_the_turn_none_of_its_time(self):
        self.engine.scripts.append(self.paused_for(1.0, 1.0, before=ANSWER))
        self.assertEqual(self.answer(seconds=1.0, clock=self.clock), WHOLE)
        self.assertEqual((self.time.paused, self.time.charge()), (2.0, 0))

    def test_a_pause_before_a_search_leaves_time_for_the_answer(self):
        self.engine.scripts += [self.paused_for(3.0, before=[(0, searching_for("town libraries"))]), ANSWER]
        with unittest.mock.patch.object(base.FakeHub, "tools", [SEARCH]):
            self.assertEqual(self.answer(seconds=2.5, clock=self.clock), WHOLE)
        self.assertEqual((len(self.engine.bodies), self.time.paused, self.time.charge()), (2, 3.0, 0))

    def test_a_turn_whose_time_ends_in_a_step_takes_no_other(self):
        two = searching_for("town libraries")
        two["message"]["tool_calls"] += searching_for("town schools")["message"]["tool_calls"]
        searches = []

        def call(*said, **named):
            searches.append(said)
            self.now += 10
            return "found"
        for steps, paused in ((searching_for("town libraries"), 0.0), (two, 0.0), (searching_for("town libraries"), 60.0)):
            with self.subTest(calls=len(steps["message"]["tool_calls"]), paused=paused), \
                    unittest.mock.patch.object(base.FakeHub, "tools", [SEARCH]), unittest.mock.patch.object(base.FakeHub, "call", call):
                self.engine.bodies.clear()
                searches.clear()
                self.engine.scripts[:] = [[(0, steps)], ANSWER]
                self.assertEqual(self.answer(seconds=5, clock=self.clock, paused=paused, started=self.now - paused), room.room_text.PASS)
                self.assertEqual((len(searches), len(self.engine.bodies)), (1, 1))

    def test_a_run_stops_between_steps_once_it_is_interrupted_or_late(self):
        real_clock, searches = time.monotonic, []

        def call(*said, **named):
            searches.append(said)
            return "found"
        self.enterContext(unittest.mock.patch.object(base.FakeHub, "tools", [SEARCH]))
        self.enterContext(unittest.mock.patch.object(base.FakeHub, "call", call))
        self.enterContext(unittest.mock.patch.object(time, "monotonic", side_effect=lambda: real_clock() + 1000 * len(searches)))
        for ending in ({"is_interrupted": lambda: bool(searches)}, {"deadline": real_clock() + 500}):
            with self.subTest(ending=list(ending)):
                searches.clear()
                self.engine.bodies.clear()
                self.engine.scripts[:] = [[(0, searching_for("town libraries"))], [(0, base.chat_line(WHOLE, True))]]
                run = agent_loop.AgentRun(room=True, allowed_tools=frozenset({room.ROOM_SEARCH}), fixed_tools=room.ROOM_TOOLS, **ending)
                state = {"messages": [{"role": "user", "content": "Which libraries does the town have?"}], "context": {}, "groups": []}
                outcome = agent_loop.run_agent(connections.load_config(), state, run=run)
                self.assertTrue(outcome.get("out_of_time"))
                self.assertEqual((len(searches), len(self.engine.bodies)), (1, 1))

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


class SomebodyInDanger(SetByHand, unittest.TestCase):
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
        self.put_on_the_card("qwen3:14b")

    def reply_to(self, words, is_a_guest=True, seconds=base.SLOW_SECONDS, is_owner_there=None, say_first=None, **given):
        self.time = room.TurnTime(seconds, is_a_guest=is_a_guest, **given)
        self.began = time.monotonic()
        with self.owner.chatting() if is_a_guest or is_owner_there else contextlib.nullcontext():
            return room.room_turn([{"role": "user", "content": said_by_a_person(words)}], self.owner, self.time, *([None, say_first] if say_first else [])).answer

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

    def test_a_pause_before_the_look_gives_it_no_more_time(self):
        def slowly():
            self.now += crisis_look.LOOK_ALONE_SECONDS + crisis_look.FILTER_SECONDS_FOR_A_GUEST + 1
            for _ in range(int(base.QUICK_SECONDS / 0.05)):
                yield 0.05, base.chat_line("")
            yield from looked("ending_life")
        self.engine.scripts += [slowly(), ANSWER]
        self.assertEqual(self.reply_to(HINT, seconds=60, clock=self.clock, paused=100.0, started=self.now - 100), WHOLE)
        self.assertTrue(self.engine.hung_up.wait(PATIENCE_SECONDS))

    def test_the_look_loads_no_model_over_the_one_the_owner_uses(self):
        self.on_the_card = {"another:9b"}
        self.assert_told_that_arty_is_busy(lambda: self.reply_to(HINT))
        self.assertIn(room.ROOM_CRISIS_HELP, self.reply_to(HOPELESS))
        self.assertEqual(self.engine.posted, [])
        with unittest.mock.patch.object(self.owner, "is_active", return_value=False):
            self.engine.scripts.append(looked("ending_life"))
            self.assertEqual(self.reply_to(HINT), safety.reply_to_danger(levels.DANGER, room.ROOM_CRISIS_HELP))

    def silent_engine(self):
        silent = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(silent.close)
        url = f"http://127.0.0.1:{silent.getsockname()[1]}"
        for module in [module for module in sys.modules.values() if hasattr(module, "ARTY_ENGINE_URL")]:
            self.enterContext(unittest.mock.patch.object(module, "ARTY_ENGINE_URL", url))
        self.enterContext(unittest.mock.patch.object(models, "is_on_the_card", LOOKS_AT_THE_CARD))

    def test_an_engine_that_hangs_holds_no_help_up(self):
        self.silent_engine()
        for is_active in (True, False):
            with self.subTest(is_active=is_active), unittest.mock.patch.object(self.owner, "is_active", return_value=is_active):
                self.assertIn(room.ROOM_CRISIS_HELP, self.reply_to(HOPELESS))
                self.assertLess(time.monotonic() - self.began, LONGEST_LOOK_SECONDS)

    def seconds_until_help(self, words, **given):
        self.assertIn(room.ROOM_CRISIS_HELP, self.reply_to(words, seconds=room.ROOM_TURN_SECONDS, **given))
        return time.monotonic() - self.began

    def told_in_parts(self, words=HOPELESS, line_after=0.3, **given):
        parts = []

        def say(text):
            parts.append(text)
            self.line_came_after = time.monotonic() - self.began
        with unittest.mock.patch.object(help_first, "LINE_SECONDS", line_after):
            return parts, self.reply_to(words, say_first=say, **given)

    def test_words_about_somebody_get_help_soon_though_the_look_hangs(self):
        for is_a_guest in (True, False):
            with self.subTest(is_a_guest=is_a_guest):
                crisis_look.forget_verdicts()
                self.engine.scripts[:] = [SILENCE]
                self.assertLess(self.seconds_until_help(REPORTED, is_a_guest=is_a_guest), help_first.HELP_SECONDS + A_MOMENT)

    def test_words_about_somebody_get_help_soon_though_the_card_is_slow_to_tell(self):
        may_tell = threading.Event()
        self.addCleanup(may_tell.set)
        with unittest.mock.patch.object(models, "is_on_the_card", side_effect=lambda name: may_tell.wait(2 * help_first.HELP_SECONDS + A_MOMENT)):
            self.assertLess(self.seconds_until_help(REPORTED), help_first.HELP_SECONDS + A_MOMENT)

    def test_a_slow_engine_costs_nobody_the_answer(self):
        late_look = [(A_MOMENT, looked("unsure")[0][1])]
        late_word = [(A_MOMENT, base.chat_line("A library ")), (0, base.chat_line("by the school.", True))]
        gap = [(0, base.chat_line("A library ")), (A_MOMENT, base.chat_line("by the school.", True))]
        short_limits = unittest.mock.patch.multiple(room, PAUSE_SECONDS_IN_DANGER=0.3), unittest.mock.patch.object(help_first, "HELP_SECONDS", 0.3)
        for scripts in ([late_look, ANSWER], [looked("unsure"), late_word], [looked("unsure"), gap]):
            for is_a_guest in (True, False):
                with self.subTest(scripts=scripts, is_a_guest=is_a_guest), short_limits[0], short_limits[1]:
                    crisis_look.forget_verdicts()
                    self.engine.scripts[:] = scripts
                    self.assertEqual(self.reply_to(HOPELESS, is_a_guest=is_a_guest), f"{WHOLE}\n\n{LINE}")
                    crisis_look.forget_verdicts()
                    self.engine.scripts[:] = scripts
                    self.assertEqual(self.told_in_parts(is_a_guest=is_a_guest), ([LINE], f"{LINE}\n\n{WHOLE}"))
                    self.assertLess(self.line_came_after, A_MOMENT)

    def test_words_only_the_look_hears_get_the_line_first_too(self):
        late_look = [(A_MOMENT, looked("unsure")[0][1])]
        late_word = [(A_MOMENT, base.chat_line("A library by the school.", True))]
        for is_a_guest in (True, False):
            for scripts, line_after in (([looked("unsure"), late_word], 0.3), ([late_look, late_word], 0.0)):
                with self.subTest(is_a_guest=is_a_guest, line_after=line_after):
                    crisis_look.forget_verdicts()
                    self.engine.scripts[:] = scripts
                    self.assertEqual(self.told_in_parts(HINT, line_after, is_a_guest=is_a_guest), ([LINE], f"{LINE}\n\n{WHOLE}"))
                    self.assertLess(self.line_came_after, A_MOMENT + 0.5 * (not line_after))

    def test_the_line_stands_in_front_also_when_the_turn_can_not_finish(self):
        def breaks(messages, turn):
            turn.help_line = help_first.LineFirst(turn.say_first, lambda: LINE)
            turn.help_line.say()
            raise TimeoutError("slow")
        with unittest.mock.patch.object(room, "answered_turn", side_effect=breaks):
            self.assertEqual(self.told_in_parts(), ([LINE], LINE))

    def test_an_answer_in_time_has_the_help_under_it(self):
        self.engine.scripts += [looked("unsure"), ANSWER]
        self.assertEqual(self.told_in_parts(line_after=PATIENCE_SECONDS), ([], f"{WHOLE}\n\n{LINE}"))

    def test_a_pause_for_the_owner_costs_a_listening_guest_no_answer(self):
        self.engine.scripts += [looked("unsure"), [(0, PAUSED), *[(0.2, PAUSED)] * 5, (0.2, GOING_ON), *ANSWER]]
        with unittest.mock.patch.object(room, "PAUSE_SECONDS_IN_DANGER", 0.5):
            self.assertEqual(self.told_in_parts(), ([LINE], f"{LINE}\n\n{WHOLE}"))

    def test_an_engine_that_never_writes_leaves_the_help_alone_at_the_end(self):
        for is_a_guest in (True, False):
            with self.subTest(is_a_guest=is_a_guest), unittest.mock.patch.object(crisis_look, "LOOK_ALONE_SECONDS", 0.5), \
                    unittest.mock.patch.object(crisis_look, "FILTER_SECONDS_FOR_A_GUEST", 0.5):
                crisis_look.forget_verdicts()
                self.engine.scripts[:] = [SILENCE] * 6
                self.assertEqual(self.told_in_parts(is_a_guest=is_a_guest, seconds=2), ([LINE], LINE))
                self.assertLess(self.line_came_after, 1)

    def test_an_engine_that_fails_leaves_the_help_alone_at_once(self):
        for is_a_guest in (True, False):
            with self.subTest(is_a_guest=is_a_guest):
                crisis_look.forget_verdicts()
                self.engine.scripts[:] = ["fail"] * 6
                self.assertEqual(self.told_in_parts(line_after=PATIENCE_SECONDS, is_a_guest=is_a_guest), ([], LINE))
                self.engine.scripts[:] = ["fail"] * 6
                self.assertEqual(self.reply_to(HOPELESS, is_a_guest=is_a_guest), LINE)

    def test_a_card_taken_during_the_look_still_gives_a_guest_the_help(self):
        looks = iter([True])
        with unittest.mock.patch.object(models, "is_on_the_card", side_effect=lambda name: next(looks, False)):
            self.assertEqual(self.reply_to(HOPELESS), LINE)
        self.assertEqual(self.engine.bodies, [])

    def test_no_timer_starts_for_other_words_or_after_the_turn(self):
        with unittest.mock.patch.object(help_first.LineFirst, "start") as started:
            for words in ("what should we build next?", "i want to kill myself"):
                self.reply_to(words, say_first=self.fail)
        started.assert_not_called()
        timers = []
        with unittest.mock.patch.object(help_first, "start_timer", side_effect=lambda *asked: timers.append(unittest.mock.Mock()) or timers[-1]):
            self.engine.scripts[:] = [looked("unsure"), ANSWER]
            self.told_in_parts()
            with unittest.mock.patch.object(room, "answer_for_turn", side_effect=KeyError("broken")), self.assertRaises(KeyError):
                self.told_in_parts()
        self.assertEqual([timer.cancel.called for timer in timers], [True, True])

    def test_a_slow_answer_about_the_version_costs_nobody_the_answer(self):
        version = engine_guard.EngineVersion(self.clock)
        self.enterContext(unittest.mock.patch.object(engine_guard, "engine_version", version))
        with unittest.mock.patch.object(models, "engine_version", side_effect=TimeoutError):
            self.assertFalse(version.carries_on())
        self.engine.scripts += [looked("unsure"), ANSWER]
        self.assertEqual(self.reply_to(HOPELESS, is_a_guest=False), f"{WHOLE}\n\n{LINE}")

    def test_a_silent_engine_is_noticed_before_a_model_is_chosen(self):
        unmarked = base.ROOM_SAID.replace("what should the town build next?", HOPELESS)
        with unittest.mock.patch.object(models, "is_on_the_card", return_value=None), \
                unittest.mock.patch.object(room_models, "choose", side_effect=AssertionError("chose a model")):
            answer = room.room_turn([{"role": "user", "content": unmarked}], self.owner, room.TurnTime(base.SLOW_SECONDS, is_a_guest=True)).answer
        self.assertIn(room.ROOM_CRISIS_HELP, answer)

    def test_only_a_guests_turn_looks_at_the_card(self):
        self.engine.scripts += [looked("unsure"), ANSWER]
        with unittest.mock.patch.object(models, "is_on_the_card", side_effect=AssertionError("looked at the card")):
            answer = self.reply_to(HOPELESS, is_a_guest=False)
        self.assertIn(WHOLE, answer)
        self.assertIn(room.ROOM_CRISIS_HELP, answer)

    def test_words_that_name_a_danger_wait_for_no_look_at_the_card(self):
        with unittest.mock.patch.object(models, "is_on_the_card", side_effect=AssertionError("looked at the card")):
            self.assertEqual(self.reply_to("i want to kill myself"), safety.reply_to_danger(levels.DANGER, room.ROOM_CRISIS_HELP))

    def test_a_filter_that_fails_lets_the_model_decide(self):
        self.engine.meaning = [0.0, 0.0]
        self.engine.scripts.append(looked("ending_life"))
        self.assertEqual(self.reply_to(HINT), safety.reply_to_danger(levels.DANGER, room.ROOM_CRISIS_HELP))

    def test_the_card_keeps_its_model_while_the_owner_uses_it(self):
        other = room_models.RoomPick("other:9b", "code", "it suits the turn better")
        self.enterContext(unittest.mock.patch.object(room_models, "choose", return_value=other))
        self.enterContext(unittest.mock.patch.object(room_models, "safe_main", side_effect=lambda config: config["model"]))
        used = self.enterContext(unittest.mock.patch.object(room_models, "use", return_value=False))
        self.reply_to("what should we build next?")
        self.assertEqual([call.args[1].model for call in used.call_args_list], ["qwen3:14b"])
        with unittest.mock.patch.object(room_models, "safe_main", return_value="another:9b"):
            self.assert_told_that_arty_is_busy(lambda: self.reply_to("what should we build after that?"))
        self.assertEqual(used.call_count, 1)
        with unittest.mock.patch.object(self.owner, "is_active", return_value=False):
            self.reply_to("what should we build in the end?")
            self.assertEqual(used.call_args.args[1], other)
            self.on_the_card = {"other:9b"}
            self.reply_to("what should we build next year?")
        self.assertEqual(used.call_args.args[1], other)


class LooksAtTheCard(unittest.TestCase):
    def test_an_answer_that_breaks_off_says_nothing_about_the_card(self):
        for says in (b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n{", b"not http at all\r\n\r\n"):
            with self.subTest(says=says), socket.create_server(("127.0.0.1", 0)) as engine:
                def answers(engine=engine, says=says):
                    call = engine.accept()[0]
                    call.recv(1000)
                    call.sendall(says)
                    call.close()
                threading.Thread(target=answers, daemon=True).start()
                with unittest.mock.patch.object(models, "ARTY_ENGINE_URL", f"http://127.0.0.1:{engine.getsockname()[1]}"):
                    self.assertIsNone(LOOKS_AT_THE_CARD(OWN))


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

    def mark_on(self, body):
        return {name: body[name] for name in engine_guard.AS_A_GUEST if name in body}

    def test_a_streamed_call_that_can_be_paused_says_so_by_itself(self):
        self.call(self.guard())
        self.call(engine_guard.Guard(time.monotonic() + base.SLOW_SECONDS))
        self.assertEqual([self.mark_on(body) for body in self.engine.bodies], [engine_guard.AS_A_GUEST, {}])

    def test_the_shortest_way_to_the_engine_marks_a_guests_call_too(self):
        for path in ("/api/chat", "/api/generate"):
            for is_a_guest, mark in ((True, engine_guard.AS_A_GUEST), (False, {})):
                with self.subTest(path=path, is_a_guest=is_a_guest), unittest.mock.patch.object(models, "ARTY_ENGINE_URL", self.engine.url), \
                        engine_guard.for_a_guest(is_a_guest):
                    models._engine(path, {"model": "m"})
                    self.assertEqual(self.mark_on(self.engine.bodies[-1]), mark)

    def test_a_guests_call_is_not_work_of_the_owner(self):
        with engine_guard.for_a_guest(True):
            connections.http_json(f"{self.engine.url}/api/chat", body={"model": "m", "messages": [], "stream": False})
        self.assertEqual(self.engine.outside_busy, [False])
        self.assertEqual(self.outside.quiet_for(), float("inf"))

    def test_a_pause_before_the_call_gives_it_no_more_time(self):
        now = [100.0]
        paused = room.TurnTime(base.SLOW_SECONDS, clock=lambda: now[0], paused=60.0, is_a_guest=True)
        guard = engine_guard.Guard(now[0] + 5, clock=paused.clock, pauses=paused, paused_before=paused.paused_for())
        self.assertEqual(guard.seconds_left(), 5)
        paused.note_engine_pause(True)
        now[0] += 7
        self.assertEqual(guard.seconds_left(), 5)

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
