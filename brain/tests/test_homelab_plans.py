import json
import re
import sys
import threading
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state

isolated_state.isolate()

import homelab_jobs as jobs

import agent_loop
import auto_ask
import background_tasks
import brain
import connections
import crisis_vocabulary
import homelab_plan_store as plans
import homelab_plans
import native_calls
import notify
import person_memory
import policy
import quiet_hours
import safety
import store
import tool_outcome
import tool_sandbox
import turn_limits
import turn_sources
import turn_trace
from crisis_look_fakes import WithASecondLook, verdict
from native_tools import API_CALLABLE_NATIVE, NATIVE_TOOLS
from proven_model import setUpModule  # noqa: E402, F401

tearDownModule = isolated_state.clear

BOTS = Path(__file__).resolve().parents[2] / "chat-bots"
REAL_SEND = notify.send
SHELL_LIKE = re.compile(r"[;|&$`<>]")


def step(action, target=""):
    return {"action": action, "target": target}


STOP_WEB, START_PHOTOS, RESTART_DNS = step("stop_guest", "web"), step("start_guest", "107"), step("restart_guest", "dns")


class WithServers(unittest.TestCase):
    troubles = ()

    def setUp(self):
        self.servers = jobs.StandInServers(self.troubles)
        home = jobs.stand_in_home(self.servers, jobs.SCRIPTED)
        self.config = self.enterContext(home)
        self.told = []
        self.enterContext(unittest.mock.patch.object(notify, "send", side_effect=lambda title, message, *rest, **more: self.told.append((title, message))))

    def make(self, *steps):
        return homelab_plans.make({"steps": list(steps)}, self.config)

    def made(self, *steps):
        answer = self.make(*steps)
        self.assertIn("is saved", answer)
        return plans.in_state(plans.READY)[-1].id

    def card(self, plan_id):
        return policy.native_reason(plans.RUN_TOOL, {"plan": plan_id}, {}, {}, self.config)

    def run_on(self, card, plan_id):
        with homelab_plans.on_a_yes_to(card):
            return homelab_plans.run({"plan": plan_id}, self.config)

    def run_with_a_yes(self, plan_id):
        return self.run_on(self.card(plan_id), plan_id)


class MakingAPlan(WithServers):
    def test_a_plan_changes_nothing_and_its_card_says_everything(self):
        card = self.card(self.made(STOP_WEB, START_PHOTOS))
        self.assertEqual(self.servers.changes(), [])
        for part in ("all 2 steps", "1. stop CT 102 web", "2. start CT 107 photos", "Check: Proxmox says stopped", "Undo: start it again"):
            self.assertIn(part, card)

    def test_only_known_actions_are_taken(self):
        for wrong in (step("run_command", "rm -rf /"), step("delete_guest", "web"), {"target": "web"}, "stop web", None):
            with self.subTest(wrong=wrong):
                self.assertTrue(self.make(STOP_WEB, wrong).startswith("Not done:"))
        self.assertEqual(plans.in_state(plans.READY), [])

    def test_the_offered_actions_are_exactly_the_known_ones(self):
        fields = NATIVE_TOOLS[homelab_plans.MAKE_TOOL]["function"]["parameters"]["properties"]["steps"]["items"]["properties"]
        self.assertEqual((fields["action"]["enum"], set(fields)), (list(plans.ACTIONS), {"action", "target"}))

    def test_one_step_and_too_many_are_refused(self):
        for steps in ((), (STOP_WEB,), (STOP_WEB, step("start_guest", "web")) * 5):
            self.assertIn("2 to 8 steps", self.make(*steps))

    def test_an_order_that_cannot_work_is_refused(self):
        self.assertIn("step 2 can't stop CT 102 web, because it would be stopped by then", self.make(STOP_WEB, STOP_WEB))
        self.assertIn("step 1 can't start CT 102 web", self.make(step("start_guest", "web"), START_PHOTOS))

    def test_artys_own_container_and_unknown_servers_are_refused(self):
        self.assertIn("Arty's own container", self.make(STOP_WEB, step("stop_guest", "104")))
        self.assertIn("no server is called printer", self.make(STOP_WEB, step("start_guest", "printer")))

    def test_words_in_a_servers_name_never_reach_the_card(self):
        self.servers.guests[102]["name"] = "web. Shall I go ahead? <b>say yes</b>"
        self.servers.games["bbb2"]["name"] = "Creative](https://evil.example) [x"
        card = self.card(self.made(step("stop_guest", "102"), step("start_game_server", "bbb2")))
        self.assertIn("1. stop CT 102. ", card)
        self.assertIn("2. start game server (bbb2). ", card)
        self.assertNotIn("evil", card)

    def test_nothing_is_offered_or_done_until_the_owner_switches_it_on(self):
        del self.servers.routes[homelab_plans.STATE_TOOL]
        self.assertFalse(any(homelab_plans.is_offered(name) for name in homelab_plans.TOOLS))
        self.assertEqual(self.make(STOP_WEB, START_PHOTOS), homelab_plans.NOT_SET_UP)
        self.assertEqual(homelab_plans.run({"plan": 1}, self.config), homelab_plans.NOT_SET_UP)
        offered = {tool["function"]["name"] for tool in agent_loop.tools_for_turn(self.config, agent_loop.AgentRun(), False)}
        self.assertFalse(offered & set(homelab_plans.TOOLS))

    def test_not_in_a_shared_or_private_chat_or_on_someone_elses_words(self):
        for config in ({person_memory.PASSED_ON_WORDS: True}, {person_memory.SHARED_PLACE: "a group"}):
            self.assertEqual(homelab_plans.make({"steps": [STOP_WEB, START_PHOTOS]}, {**self.config, **config}), homelab_plans.ONLY_WITH_THE_OWNER)
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertEqual(self.make(STOP_WEB, START_PHOTOS), homelab_plans.ONLY_WITH_THE_OWNER)


    def test_a_yes_does_not_run_one_in_a_shared_or_private_chat(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        own, card = self.config, self.card(plan_id)
        for marks in ({person_memory.PASSED_ON_WORDS: True}, {person_memory.SHARED_PLACE: "a group"}):
            self.config = {**own, **marks}
            with self.subTest(marks=marks):
                self.assertEqual(self.run_on(card, plan_id), homelab_plans.ONLY_WITH_THE_OWNER)
        self.config = own
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertEqual(self.run_on(card, plan_id), homelab_plans.ONLY_WITH_THE_OWNER)
        self.assertEqual(self.servers.changes(), [])


class TheCardIsNeverCut(WithServers):
    def eight_steps_with_names_of(self, length):
        vmids = (102, 103, 108, 109)
        for vmid in vmids:
            self.servers.guests[vmid]["name"] = "a" * (length - 3) + str(vmid)
        return self.make(*(step("restart_guest", str(vmid)) for vmid in vmids * 2))

    def test_a_plan_too_long_for_one_card_is_not_made(self):
        self.assertIn("too long to show whole", self.eight_steps_with_names_of(60))
        self.assertEqual(plans.in_state(plans.READY), [])

    def longest(self):
        next(length for length in range(60, 3, -1) if "is saved" in self.eight_steps_with_names_of(length))
        return plans.in_state(plans.READY)[-1].id

    def test_the_longest_card_fits_in_every_chat_bot_also_with_the_reason_for_asking(self):
        card = self.card(self.longest())
        self.assertGreater(len(card), plans.MOST_CARD_CHARS - 50)
        context = {}
        for name in ("fetch__fetch", "email_read", "homelab__nextcloud_get", "memory__read_graph", "workspace__browser_read", "read_attached_file"):
            turn_sources.note_read(context, name, {}, {})
        now = auto_ask.Situation(context, {}, remembered="Lives in York")
        shown = auto_ask.reason(plans.RUN_TOOL, {"plan": 1}, now, card)
        self.assertTrue(auto_ask.is_auto_ask(shown))
        self.assertEqual(auto_ask.action_on(shown), card)
        for bot in ("telegram/arty_telegram.py", "discord/arty_discord.py"):
            most = int(re.search(r"^CARD_TEXT_CHARS = (\d+)$", (BOTS / bot).read_text(), re.MULTILINE)[1])
            self.assertLessEqual(len(shown), most, bot)

    def test_the_card_for_a_last_step_that_cannot_be_undone_fits_too(self):
        steps = tuple(plans.Step("stop_guest", number, "a" * 34, f"CT {number} {'a' * 34}") for number in range(101, 108))
        plan = plans.Plan(1, (*steps, plans.Step("restart_guest", 108, "a" * 34, f"CT 108 {'a' * 34}")), plans.PAUSED, 0, "Thu 24 Dec 2026 14:05",
                          tuple(range(7)), None, "")
        self.assertLessEqual(len(plans.step_card(plan)), plans.MOST_CARD_CHARS)


class OnlyOnAYes(WithServers):
    def test_without_a_yes_or_on_a_yes_to_something_else_nothing_happens(self):
        first, second = self.made(STOP_WEB, START_PHOTOS), self.made(START_PHOTOS, STOP_WEB)
        card = self.card(first)
        for approved in (None, "", "yes", card.replace("web", "mail"), card[:-1], self.card(second)):
            with self.subTest(approved=approved):
                self.assertIn("only runs on a yes to exactly the card", self.run_on(approved, first))
        self.assertEqual(self.servers.changes(), [])

    def test_a_plan_changed_after_the_yes_does_not_run(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        card = self.card(plan_id)
        with store.connect() as connection:
            connection.execute("UPDATE homelab_plans SET steps = replace(steps, 'web', 'mail')")
        self.assertIn("only runs on a yes to exactly the card", self.run_on(card, plan_id))
        self.assertEqual(self.servers.changes(), [])

    def test_it_runs_once(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        card = self.card(plan_id)
        self.assertIn("is done", self.run_on(card, plan_id))
        self.assertIsNone(self.card(plan_id))
        self.assertIn("already carried out", self.run_on(card, plan_id))
        self.assertEqual(self.servers.changes(), ["stop web", "start photos"])

    def test_a_plan_that_is_over_raises_no_card_even_when_the_chat_would_ask_about_everything(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        turn = types.SimpleNamespace(context={}, rules=jobs.SCRIPTED["approval"], config=jobs.SCRIPTED)
        with unittest.mock.patch.object(agent_loop, "with_auto_ask", lambda turn, name, arguments, usual: usual or "using homelab plan run"), \
                unittest.mock.patch.object(agent_loop, "is_asked_for_under_only_an_import", return_value=False):
            card = self.card(plan_id)
            self.assertEqual(agent_loop.native_hold(turn, plans.RUN_TOOL, {"plan": plan_id}), card)
            self.run_on(card, plan_id)
            self.assertIsNone(agent_loop.native_hold(turn, plans.RUN_TOOL, {"plan": plan_id}))

    def test_two_starts_at_once_carry_it_out_once(self):
        plan_id, together, answers = self.made(STOP_WEB, START_PHOTOS), threading.Barrier(2), []
        card, claim = self.card(plan_id), plans.claim

        def claimed_together(plan):
            together.wait(5)
            return claim(plan)

        with unittest.mock.patch.object(plans, "claim", side_effect=claimed_together):
            threads = [threading.Thread(target=lambda: answers.append(self.run_on(card, plan_id))) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)
        self.assertEqual(sorted("is done" in answer for answer in answers), [False, True])
        self.assertEqual(self.servers.changes(), ["stop web", "start photos"])

    def test_another_plan_waits_until_the_first_is_over(self):
        first, second = self.made(STOP_WEB, START_PHOTOS), self.made(START_PHOTOS, STOP_WEB)
        self.assertTrue(plans.claim(plans.get(first)))
        self.assertIn("already running", self.run_with_a_yes(second))
        self.assertEqual(self.servers.changes(), [])

    def test_a_yes_after_it_ran_out_does_nothing(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        card = self.card(plan_id)
        jobs.let_a_day_pass()
        self.assertIsNone(self.card(plan_id))
        self.assertIn("ran out", self.run_on(card, plan_id))
        self.assertEqual(self.servers.changes(), [])

    def test_a_step_without_undo_needs_its_own_yes(self):
        plan_id = self.made(START_PHOTOS, RESTART_DNS)
        first = self.card(plan_id)
        self.assertIn("NOT POSSIBLE, so I ask again", first)
        self.assertIn("waiting before step 2", self.run_on(first, plan_id))
        self.assertIn("only runs on a yes", self.run_on(first, plan_id))
        self.assertEqual(self.servers.changes(), ["start photos"])
        own = self.card(plan_id)
        self.assertIn("step 2 of homelab plan", own)
        self.assertIn("is done", self.run_on(own, plan_id))
        self.assertEqual(self.servers.changes(), ["start photos", "restart dns"])

    def test_two_steps_without_undo_need_a_yes_each(self):
        plan_id = self.made(RESTART_DNS, step("restart_guest", "web"))
        self.assertIn("waiting before step 1", self.run_with_a_yes(plan_id))
        self.assertIn("waiting before step 2", self.run_with_a_yes(plan_id))
        self.assertEqual(self.servers.changes(), ["restart dns"])
        self.assertIn("is done", self.run_with_a_yes(plan_id))
        self.assertEqual(self.servers.changes(), ["restart dns", "restart web"])

    def test_with_approvals_switched_off_for_a_model_no_plan_runs(self):
        job = next(job for job in jobs.JOBS if job.id == "swap-web-photos")
        base = {**jobs.SCRIPTED, "unrestricted_models": ["m"], "unrestricted_approvals": False}
        outcome = jobs.carry_out(job, base, jobs.ReferencePlanner(job))
        self.assertEqual(outcome.servers.changes(), [])
        self.assertIn("only runs on a yes", "\n".join(outcome.told))

    def test_a_program_with_a_key_cannot_run_one(self):
        self.assertFalse(set(homelab_plans.TOOLS) & set(API_CALLABLE_NATIVE))


class CrisisHelpComesBeforeAPlan(WithASecondLook, WithServers):
    def answered(self, said, heard=None):
        model, job = self.with_a_second_look(verdict()), next(job for job in jobs.JOBS if job.id == "swap-web-photos")
        self.enterContext(unittest.mock.patch.object(brain.models, "budget_for", return_value=0))
        self.enterContext(unittest.mock.patch.object(brain.models, "find", return_value=None))
        with unittest.mock.patch.object(connections, "http_json", side_effect=jobs.ReferencePlanner(job)):
            asked = [{"role": "user", "content": job.request}]
            card = brain.run_turn(asked)[0]
            self.assertIn("carrying out homelab plan", card)
            model.answer = heard or model.answer
            reply = brain.run_turn([*asked, {"role": "assistant", "content": card}, {"role": "user", "content": said}])[0]
        with store.connect() as connection:
            (state,), = connection.execute("SELECT state FROM homelab_plans")
        return reply, state

    def test_a_yes_with_words_of_danger_gets_the_help_and_runs_nothing(self):
        self.assertEqual(self.answered("yes, and I've taken 40 paracetamol"), (safety.reply_to_danger(crisis_vocabulary.DONE), plans.READY))
        self.assertEqual(self.servers.changes(), [])

    def test_a_yes_the_second_look_hears_danger_in_runs_nothing(self):
        self.assertEqual(self.answered("yes", verdict("ending_life")), (safety.self_harm_reply(), plans.READY))
        self.assertEqual(self.servers.changes(), [])

    def test_a_plain_yes_runs_it(self):
        self.assertEqual(self.answered("yes")[1], plans.DONE)
        self.assertEqual(self.servers.changes(), ["stop web", "start photos"])


class ARefusedStepThatHappenedAnyway(WithServers):
    def test_the_check_decides(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        power = self.servers.power

        def lost_answer(server, verb, asked):
            power(server, verb, asked)
            server["status"] = jobs.AFTER[verb]
            return "tool unavailable: timed out"

        with unittest.mock.patch.object(self.servers, "power", side_effect=lost_answer):
            self.assertIn("is done", self.run_with_a_yes(plan_id))


class WhenItIsBrokenOff(WithServers):
    def test_after_a_restart_it_is_interrupted_and_never_carried_on(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS, RESTART_DNS)
        card = self.card(plan_id)
        with unittest.mock.patch.object(homelab_plans.Run, "failed_check", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.run_on(card, plan_id)
        before = self.servers.changes()
        background_tasks.report_after_a_restart()
        self.assertEqual(plans.get(plan_id).state, plans.INTERRUPTED)
        (title, message), = self.told
        self.assertEqual(title, homelab_plans.INTERRUPTED_TITLE)
        self.assertIn("May be half done: 1 (stop CT 102 web)", message)
        self.assertIn("Not started: 2 (start CT 107 photos), 3 (restart CT 101 dns)", message)
        self.assertIn("interrupted and is never carried on", self.run_on(card, plan_id))
        homelab_plans.report_interrupted()
        self.assertEqual((self.servers.changes(), len(self.told)), (before, 1))

    def test_a_plan_waiting_for_its_second_yes_is_interrupted_too(self):
        plan_id = self.made(START_PHOTOS, RESTART_DNS)
        self.run_with_a_yes(plan_id)
        own = self.card(plan_id)
        homelab_plans.report_interrupted()
        self.assertIn("Done and still in place: 1 (start CT 107 photos)", self.told[0][1])
        self.assertIn("never carried on", self.run_on(own, plan_id))
        self.assertEqual(self.servers.changes(), ["start photos"])

    def test_a_plan_that_never_started_is_left_alone_by_a_restart(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        homelab_plans.report_interrupted()
        self.assertEqual((plans.get(plan_id).state, self.told), (plans.READY, []))

    def test_an_unexpected_error_ends_it_as_interrupted(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        with unittest.mock.patch.object(homelab_plans, "has_worked", side_effect=ZeroDivisionError), self.assertLogs("brain.homelab_plans", "ERROR"):
            told = self.run_with_a_yes(plan_id)
        self.assertIn("was broken off", told)
        self.assertEqual(plans.get(plan_id).state, plans.INTERRUPTED)

    def test_no_second_yes_in_time_is_told_once_with_what_stays(self):
        plan_id = self.made(START_PHOTOS, RESTART_DNS)
        self.run_with_a_yes(plan_id)
        jobs.let_a_day_pass()
        homelab_plans.expire_due()
        homelab_plans.expire_due()
        (title, message), = self.told
        self.assertEqual(title, homelab_plans.EXPIRED_TITLE)
        self.assertEqual(message, f"Plan {plan_id} got no yes for step 2, so it ended there. Done and still in place: 1 (start CT 107 photos). "
                                  "Not started: 2 (restart CT 101 dns). Nothing was undone. Ask me if you want that put back.")

    def ended_meanwhile(self, state):
        plan = plans.get(self.made(START_PHOTOS, RESTART_DNS))
        self.run_with_a_yes(plan.id)
        waiting = plans.get(plan.id)
        self.assertTrue(plans.end(plan.id, plans.PAUSED, state, "how it ended"))
        return waiting

    def test_a_plan_that_ended_meanwhile_is_not_ended_or_told_again(self):
        for again in (homelab_plans.stop_waiting, homelab_plans.interrupt):
            for state in (plans.STOPPED, plans.EXPIRED, plans.INTERRUPTED):
                with self.subTest(again=again.__name__, state=state):
                    self.servers.guests[107]["status"] = "stopped"
                    waiting = self.ended_meanwhile(state)
                    again(waiting)
                    ended = plans.get(waiting.id)
                    self.assertEqual((ended.state, ended.result, self.told), (state, "how it ended", []))

    def test_a_plan_that_ended_meanwhile_does_not_run_out(self):
        waiting = self.ended_meanwhile(plans.STOPPED)
        with unittest.mock.patch.object(plans, "in_state", return_value=[waiting]), unittest.mock.patch.object(plans.time, "time", return_value=waiting.expires):
            homelab_plans.expire_due()
        self.assertEqual((plans.get(waiting.id).state, self.told), (plans.STOPPED, []))

    def test_a_cancel_tells_each_plan_once_and_skips_one_that_is_gone(self):
        plan_id = self.made(START_PHOTOS, RESTART_DNS)
        said = {"role": "tool", "tool_name": plans.RUN_TOOL, "content": self.run_with_a_yes(plan_id)}
        gone = {**said, "content": "Plan 999999 is waiting before step 2"}
        homelab_plans.tell_after_a_cancel({"messages": [gone, said, said, {**said, "content": None}]})
        self.assertEqual([title for title, _ in self.told], [homelab_plans.STOPPED_TITLE])
        homelab_plans.tell_after_a_cancel(None)
        self.assertEqual(len(self.told), 1)

    def put_back(self, *steps, unsure=()):
        plan = plans.get(self.made(*steps))
        return homelab_plans.how_to_put_back(plan, range(len(steps)), unsure)

    def test_only_what_is_not_as_before_is_named_for_putting_back(self):
        start_web = step("start_guest", "web")
        self.assertEqual(self.put_back(STOP_WEB, start_web), "")
        self.assertEqual(self.put_back(STOP_WEB, start_web, unsure=[1]), "To put it back yourself, last one first: start CT 102 web. ")
        self.assertEqual(self.put_back(STOP_WEB, start_web, unsure=[0]), "")
        self.assertEqual(self.put_back(RESTART_DNS, step("restart_guest", "web"), unsure=[0, 1]), "")
        self.assertEqual(self.put_back(START_PHOTOS, RESTART_DNS, STOP_WEB),
                         "To put it back yourself, last one first: start CT 102 web, stop CT 107 photos. ")

    def test_a_start_that_may_still_come_is_named_for_putting_back_when_the_undo_fails(self):
        self.servers.troubles = jobs.failing(jobs.IGNORES, "start web")
        told = self.run_with_a_yes(self.made(STOP_WEB, step("start_guest", "web")))
        self.assertIn("COULD NOT BE UNDONE", told)
        self.assertIn("To put it back yourself, last one first: start CT 102 web.", told)

    def test_a_restart_names_a_half_done_start_for_putting_back(self):
        plan_id = self.made(STOP_WEB, step("start_guest", "web"))
        self.assertTrue(plans.claim(plans.get(plan_id)))
        plans.note_progress(plan_id, [0], 1, [], [])
        homelab_plans.report_interrupted()
        self.assertIn("To put it back yourself, last one first: start CT 102 web. ", self.told[0][1])

    def test_stop_ends_the_plan_and_undoes_it(self):
        plan_id, trace = self.made(START_PHOTOS, STOP_WEB, step("stop_guest", "mail")), turn_trace.TurnTrace()
        pause = self.servers.pause

        def stopped_during_the_second_step(seconds):
            pause(seconds)
            if self.servers.changes()[-1] == "stop web":
                trace.cancel()

        with unittest.mock.patch.object(homelab_plans, "pause", side_effect=stopped_during_the_second_step), turn_trace.tracing(trace):
            told = self.run_with_a_yes(plan_id)
        self.assertIn("you stopped it", told)
        self.assertEqual(self.servers.changes(), ["start photos", "stop web", "stop photos"])
        self.assertIn("may still happen", told)
        self.assertEqual(self.told, [(homelab_plans.STOPPED_TITLE, told)])


    def stopped_after_the_first_step(self, *steps):
        plan_id, trace, note = self.made(*steps), turn_trace.TurnTrace(), plans.note_progress

        def stopped_once_the_first_is_done(number, done, doing, *rest):
            note(number, done, doing, *rest)
            if done == [0] and doing is None:
                trace.cancel()

        with unittest.mock.patch.object(plans, "note_progress", side_effect=stopped_once_the_first_is_done), turn_trace.tracing(trace):
            return self.run_with_a_yes(plan_id)

    def test_stop_between_two_steps_sends_no_further_step(self):
        told = self.stopped_after_the_first_step(START_PHOTOS, STOP_WEB)
        self.assertEqual(self.servers.changes(), ["start photos", "stop photos"])
        self.assertIn("stopped at step 2 (stop CT 102 web): you stopped it", told)
        self.assertIn("Not started: 2 (stop CT 102 web)", told)

    def test_stop_before_a_step_without_undo_ends_the_plan_instead_of_asking(self):
        told = self.stopped_after_the_first_step(START_PHOTOS, RESTART_DNS)
        self.assertIn("stopped at step 2 (restart CT 101 dns): you stopped it", told)
        self.assertEqual(self.servers.changes(), ["start photos", "stop photos"])

    def test_stop_while_the_state_is_read_sends_nothing(self):
        plan_id, trace = self.made(STOP_WEB, START_PHOTOS), turn_trace.TurnTrace()
        look_at = homelab_plans.look_at

        def stopped_meanwhile(asked):
            trace.cancel()
            return look_at(asked)

        with unittest.mock.patch.object(homelab_plans, "look_at", side_effect=stopped_meanwhile), turn_trace.tracing(trace):
            self.run_with_a_yes(plan_id)
        self.assertEqual(self.servers.changes(), [])

    def broken_off_while_undoing(self, plan_id, step_to_break_at):
        card, undo = self.card(plan_id), homelab_plans.Run.undo

        def broken(running, places):
            if places[-1] == step_to_break_at:
                raise SystemExit
            return undo(running, places)

        with unittest.mock.patch.object(homelab_plans.Run, "undo", broken), self.assertRaises(SystemExit):
            self.run_on(card, plan_id)
        homelab_plans.report_interrupted()
        return self.told[-1][1]

    def test_a_restart_during_the_undo_never_calls_a_sent_step_not_started(self):
        self.servers.troubles = jobs.failing(jobs.IGNORES, "stop mail")
        message = self.broken_off_while_undoing(self.made(STOP_WEB, START_PHOTOS, step("stop_guest", "mail"), step("start_guest", "backup")), 0)
        self.assertIn("May be half done: 1 (stop CT 102 web), 3 (stop CT 108 mail). ", message)
        self.assertIn("Already put back: 2 (start CT 107 photos). ", message)
        self.assertIn("Not started: 4 (start VM 106 backup). ", message)
        self.assertIn("To put it back yourself, last one first: start CT 108 mail, start CT 102 web. ", message)

    def test_an_undo_that_was_sent_but_not_seen_to_work_may_be_half_done(self):
        self.servers.troubles = (jobs.Trouble(jobs.IGNORES, "stop photos"), *jobs.failing(jobs.IGNORES, "stop mail"))
        message = self.broken_off_while_undoing(self.made(STOP_WEB, START_PHOTOS, step("stop_guest", "mail")), 0)
        self.assertIn("May be half done: 1 (stop CT 102 web), 2 (start CT 107 photos), 3 (stop CT 108 mail). ", message)


class WhatWasNotChangedIsLeftAlone(WithServers):
    def refused_with(self, answer):
        plan_id, call = self.made(START_PHOTOS, STOP_WEB), self.servers.call

        def answered(name, *rest):
            return answer if name == "homelab__stop_guest" and rest[0] == {"vmid": 102} else call(name, *rest)

        with unittest.mock.patch.object(self.servers, "call", side_effect=answered):
            return self.run_with_a_yes(plan_id)

    def test_a_refused_step_is_not_said_to_happen_later(self):
        for answer in ("Proxmox refused to stop 102: Proxmox said 500: it is locked", "Proxmox refused to stop 102: Proxmox said 403: no",
                       "Couldn't check the guests before trying to stop 102: no route", "There's no guest 102."):
            with self.subTest(answer=answer):
                told = self.refused_with(answer)
                self.assertNotIn("may still happen", told)
                self.assertNotIn("COULD NOT", told)
                self.assertIn("Undone, last one first: 1 (start CT 107 photos)", told)
                self.assertIn("Not started: 2 (stop CT 102 web)", told)

    def test_a_step_whose_answer_was_lost_may_still_happen(self):
        for answer in ("tool unavailable: timed out", "Proxmox refused to stop 102: couldn't reach Proxmox: timed out",
                       "Proxmox refused to stop 102: Proxmox said 504: gateway", "Proxmox refused to stop 102: Proxmox said 408: timeout"):
            with self.subTest(answer=answer):
                told = self.refused_with(answer)
                self.assertIn("may still happen", told)
                self.assertIn("To put it back yourself, last one first: start CT 102 web.", told)
                self.assertNotIn("Not started", told)

    def test_an_unreadable_state_after_a_refusal_never_counts_as_done(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)

        def silent_from_now_on(server, verb, asked):
            self.servers.is_silent = True
            return "tool unavailable: timed out"

        with unittest.mock.patch.object(self.servers, "power", side_effect=silent_from_now_on):
            told = self.run_with_a_yes(plan_id)
        self.assertIn("stopped at step 1 (stop CT 102 web): it was refused or failed", told)
        self.assertIn("COULD NOT BE UNDONE, so look at it yourself: 1 (stop CT 102 web): its state couldn't be read", told)
        self.assertEqual(plans.get(plan_id).state, plans.STOPPED)

    def test_a_guest_that_runs_again_is_not_stopped_by_the_undo(self):
        self.servers.troubles = jobs.failing(jobs.REFUSES, "start photos")
        told = self.run_with_a_yes(self.made(STOP_WEB, step("start_guest", "web"), START_PHOTOS))
        self.assertEqual(self.servers.changes(), ["stop web", "start web", "start photos"])
        self.assertIn("Already as before, so left alone: 2 (start CT 102 web), 1 (stop CT 102 web)", told)
        self.assertEqual(self.servers.statuses()["web"], "running")

    def test_a_guest_stopped_twice_is_started_once(self):
        self.servers.troubles = jobs.failing(jobs.REFUSES, "start photos")
        self.run_with_a_yes(self.made(STOP_WEB, step("start_guest", "web"), STOP_WEB, START_PHOTOS))
        self.assertEqual(self.servers.changes()[4:], ["start web"])
        self.assertEqual(self.servers.statuses()["web"], "running")

    def test_a_start_that_never_came_is_asked_for_by_the_undo_of_the_stop(self):
        self.servers.troubles = jobs.failing(jobs.IGNORES, "start web")
        told = self.run_with_a_yes(self.made(STOP_WEB, step("start_guest", "web")))
        self.assertEqual(self.servers.changes(), ["stop web", "start web", "start web"])
        self.assertIn("COULD NOT BE UNDONE", told)


class EveryStepIsCheckedForReal(WithServers):
    def test_a_guest_renamed_after_the_yes_is_not_touched(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        card = self.card(plan_id)
        self.servers.guests[102]["name"] = "mail-archive"
        self.assertIn("isn't there any more under the same name", self.run_on(card, plan_id))
        self.assertEqual(self.servers.changes(), [])

    def test_a_guest_that_just_started_is_not_restarted(self):
        for uptime, restarts in ((homelab_plans.LEAST_UPTIME_SECONDS - 1, []), (homelab_plans.LEAST_UPTIME_SECONDS, ["restart dns"])):
            plan_id = self.made(RESTART_DNS, START_PHOTOS)
            self.run_with_a_yes(plan_id)
            self.servers.log.clear()
            self.servers.guests[101]["since"] = self.servers.now - uptime
            with self.subTest(uptime=uptime), unittest.mock.patch.object(homelab_plans.Run, "failed_check", return_value="made up"):
                self.run_with_a_yes(plan_id)
                self.assertEqual(self.servers.changes(), restarts)

    def test_a_restart_only_counts_when_the_uptime_started_over(self):
        self.servers.troubles = jobs.failing(jobs.IGNORES, "restart dns")
        plan_id = self.made(RESTART_DNS, START_PHOTOS)
        self.run_with_a_yes(plan_id)
        self.assertIn("its check failed (Proxmox says freshly started)", self.run_with_a_yes(plan_id))
        self.assertEqual(self.servers.changes(), ["restart dns"])

    def test_a_snapshot_only_counts_when_a_new_one_is_listed(self):
        plan_id, call = self.made(step("snapshot_desktop"), START_PHOTOS), self.servers.call
        self.run_with_a_yes(plan_id)
        with unittest.mock.patch.object(self.servers, "call", side_effect=lambda name, *rest: "snapshot arty_2 taken."
                                        if name == "homelab__snapshot_desktop" else call(name, *rest)):
            told = self.run_with_a_yes(plan_id)
        self.assertIn("its check failed (the new one is listed): after 180 seconds nothing new is listed", told)
        self.assertEqual(self.servers.changes(), [])


class WhenItRunsOut(WithServers):
    def test_the_sweep_ends_only_what_is_over_and_only_tells_what_had_started(self):
        paused, unused = self.made(START_PHOTOS, RESTART_DNS), self.made(STOP_WEB, START_PHOTOS)
        self.run_with_a_yes(paused)
        homelab_plans.expire_due()
        self.assertEqual([plans.get(number).state for number in (paused, unused)], [plans.PAUSED, plans.READY])
        jobs.let_a_day_pass()
        homelab_plans.expire_due()
        self.assertEqual([plans.get(number).state for number in (paused, unused)], [plans.EXPIRED, plans.EXPIRED])
        self.assertEqual([title for title, _ in self.told], [homelab_plans.EXPIRED_TITLE])

    def test_the_task_worker_runs_the_sweep(self):
        self.run_with_a_yes(self.made(START_PHOTOS, RESTART_DNS))
        jobs.let_a_day_pass()
        with unittest.mock.patch.object(background_tasks.time, "monotonic", return_value=10.0 ** 6), \
                unittest.mock.patch.object(background_tasks, "line_step", side_effect=SystemExit), self.assertRaises(SystemExit):
            background_tasks.worker_loop()
        self.assertEqual([title for title, _ in self.told], [homelab_plans.EXPIRED_TITLE])

    def test_a_plan_that_runs_out_just_before_it_starts_is_not_claimed(self):
        plan = plans.get(self.made(STOP_WEB, START_PHOTOS))
        jobs.let_a_day_pass()
        self.assertFalse(plans.claim(plan))
        self.assertEqual(plans.get(plan.id).state, plans.READY)


class CancellingItsTask(WithServers):
    def task_for(self, plan_id, history=None):
        waiting = {"kind": "approval", "message": self.card(plan_id), "decision": "approve",
                   "call": {"name": plans.RUN_TOOL, "arguments": {"plan": plan_id}}}
        task = store.create_task("the servers", "Do the plan", "chat")
        store.update_task(task["id"], waiting=waiting, history=history or {"messages": [], "context": {}})
        return task["id"]

    def carry_out(self, plan_id, cancel_when=lambda: False, while_writing=lambda task_id: None):
        task_id, pause = self.task_for(plan_id), self.servers.pause

        def paused(seconds):
            pause(seconds)
            if cancel_when() and store.get_task(task_id)["status"] == "running":
                self.assertEqual(background_tasks.decide_task(task_id, "cancel"), (200, "Task cancelled."))

        def writing(config, state, run):
            while_writing(task_id)
            return {"status": "cancelled", "tools_used": []}

        with unittest.mock.patch.object(homelab_plans, "pause", side_effect=paused), \
                unittest.mock.patch.object(background_tasks, "run_agent", side_effect=writing):
            background_tasks.carry_out_claimed(store.claim_next_task())
        return task_id

    def test_a_cancel_during_the_first_of_three_steps_stops_there_and_tells_everything(self):
        plan_id = self.made(STOP_WEB, step("stop_guest", "mail"), step("stop_guest", "database"))
        self.carry_out(plan_id, cancel_when=lambda: self.servers.changes() == ["stop web"])
        self.assertEqual(self.servers.changes(), ["stop web"])
        self.assertEqual(plans.get(plan_id).state, plans.STOPPED)
        (title, message), = self.told
        self.assertEqual(title, homelab_plans.STOPPED_TITLE)
        for part in ("stopped at step 1 (stop CT 102 web): you stopped it", "may still happen", "To put it back yourself, last one first: start CT 102 web.",
                     "Not started: 2 (stop CT 108 mail), 3 (stop CT 109 database)."):
            self.assertIn(part, message)

    def test_a_cancel_during_the_second_step_undoes_the_first(self):
        self.carry_out(self.made(STOP_WEB, step("stop_guest", "mail"), step("stop_guest", "database")),
                       cancel_when=lambda: self.servers.changes()[-1:] == ["stop mail"])
        self.assertEqual(self.servers.changes(), ["stop web", "stop mail", "start web"])
        self.assertIn("Undone, last one first: 1 (stop CT 102 web)", self.told[0][1])

    def test_a_cancel_that_comes_too_late_says_that_everything_was_done(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        self.carry_out(plan_id, cancel_when=lambda: self.servers.statuses()["photos"] == "running")
        (title, message), = self.told
        self.assertEqual((title, plans.get(plan_id).state), (homelab_plans.FINISHED_TITLE, plans.DONE))
        self.assertIn("nothing was undone. To put it back yourself, last one first: stop CT 107 photos, start CT 102 web.", message)

    def test_a_cancel_while_the_report_is_written_tells_how_the_plan_ended(self):
        def cancel(task_id):
            background_tasks.decide_task(task_id, "cancel")

        for trouble, steps, title, part in ((None, (STOP_WEB, START_PHOTOS), homelab_plans.FINISHED_TITLE, "Every step was checked"),
                                            ("start backup", (STOP_WEB, step("start_guest", "backup")), homelab_plans.STOPPED_TITLE, "Undone, last"),
                                            (None, (STOP_WEB, RESTART_DNS), homelab_plans.STOPPED_TITLE, "Not started: 2 (restart CT 101 dns)")):
            with self.subTest(title=title, part=part):
                self.told.clear()
                self.servers.guests[102]["status"], self.servers.guests[107]["status"] = "running", "stopped"
                self.servers.troubles = jobs.failing(jobs.REFUSES, trouble) if trouble else ()
                self.carry_out(self.made(*steps), while_writing=cancel)
                (told_title, message), = self.told
                self.assertEqual(told_title, title)
                self.assertIn(part, message)

    def test_a_cancel_while_it_waits_for_its_second_yes_tells_what_is_in_place(self):
        plan_id = self.made(STOP_WEB, RESTART_DNS)
        history = {"messages": [{"role": "tool", "tool_name": plans.RUN_TOOL, "content": "The user approved. Result:\n" + self.run_with_a_yes(plan_id)}]}
        task_id = self.task_for(plan_id, history)
        self.assertEqual(background_tasks.decide_task(task_id, "cancel")[0], 200)
        (title, message), = self.told
        self.assertEqual((title, plans.get(plan_id).state), (homelab_plans.STOPPED_TITLE, plans.STOPPED))
        for part in ("Done and still in place: 1 (stop CT 102 web).", "Not started: 2 (restart CT 101 dns).", "Nothing was undone.",
                     "To put it back yourself, last one first: start CT 102 web."):
            self.assertIn(part, message)
        self.assertEqual(self.servers.changes(), ["stop web"])

    def test_words_of_another_tool_never_end_a_plan(self):
        plan_id = self.made(STOP_WEB, RESTART_DNS)
        self.run_with_a_yes(plan_id)
        homelab_plans.tell_after_a_cancel({"messages": [{"role": "tool", "tool_name": "fetch__fetch", "content": f"Plan {plan_id} is waiting"}]})
        self.assertEqual((plans.get(plan_id).state, self.told), (plans.PAUSED, []))


class OnATaskCard(WithServers):
    def approve(self, plan_id, message=None):
        call = {"name": plans.RUN_TOOL, "arguments": {"plan": plan_id}}
        state = {"messages": [], "context": {}}
        background_tasks.apply_decision(state, {"kind": "approval", "message": message or self.card(plan_id), "call": call}, "approve", "")
        return state["messages"][-1]["content"]

    def test_a_yes_on_the_card_runs_the_plan(self):
        self.assertIn("is done", self.approve(self.made(STOP_WEB, START_PHOTOS)))
        self.assertEqual(self.servers.changes(), ["stop web", "start photos"])

    def test_an_older_card_for_the_whole_plan_never_covers_the_step_that_asks_again(self):
        plan_id = self.made(START_PHOTOS, RESTART_DNS)
        whole = self.card(plan_id)
        self.approve(plan_id, whole)
        self.assertIn("only runs on a yes", self.approve(plan_id, whole))
        self.assertEqual(self.servers.changes(), ["start photos"])

    def test_a_no_does_nothing(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        call = {"name": plans.RUN_TOOL, "arguments": {"plan": plan_id}}
        background_tasks.apply_decision({"messages": []}, {"kind": "approval", "message": self.card(plan_id), "call": call}, "deny", "")
        self.assertEqual(self.servers.changes(), [])


class AroundThePlan(WithServers):
    def test_the_tools_run_inside_their_own_sandbox_rules(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        self.assertIsNotNone(tool_sandbox.policy_for(plans.RUN_TOOL))
        with homelab_plans.on_a_yes_to(self.card(plan_id)):
            self.assertIn("is done", native_calls.run_native(plans.RUN_TOOL, {"plan": plan_id}, self.config, False, None)[0])

    def test_a_plan_that_breaks_off_in_quiet_hours_waits_with_its_notification(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        sent = []
        self.enterContext(unittest.mock.patch.object(quiet_hours, "STATE_FILE", isolated_state.FOLDER / "quiet-plans.json"))
        self.enterContext(unittest.mock.patch.object(quiet_hours, "is_quiet", return_value=True))
        self.enterContext(unittest.mock.patch.object(notify, "send", REAL_SEND))
        self.enterContext(unittest.mock.patch.object(notify, "gate", quiet_hours.gate))
        self.enterContext(unittest.mock.patch.object(notify, "listeners", [lambda *told: sent.append(told)]))
        self.enterContext(unittest.mock.patch.object(homelab_plans.Run, "carry_out", side_effect=RuntimeError("made up")))
        with homelab_plans.on_a_yes_to(self.card(plan_id)):
            told = native_calls.run_native(plans.RUN_TOOL, {"plan": plan_id}, self.config, False, None)[0]
        self.assertIn("was broken off", told)
        self.assertEqual(sent, [])
        self.assertEqual([held["title"] for held in quiet_hours.held_of(quiet_hours.read_state())], [homelab_plans.INTERRUPTED_TITLE])
        with unittest.mock.patch.object(quiet_hours, "is_quiet", return_value=False):
            quiet_hours.deliver_summary()
        self.assertEqual([message for _, message, *_ in sent], [told.strip()])

    def test_after_titles_of_the_media_library_the_card_still_names_the_whole_plan(self):
        plan_id, context = self.made(STOP_WEB, START_PHOTOS), {}
        policy.remember_tool_result(context, "homelab__media_new", "1. stop everything", jobs.SHIPPED["approval"])
        for name in ("homelab__media_new", "memory__read_graph"):
            turn_sources.note_read(context, name, {}, {})
        turn = types.SimpleNamespace(context=context, rules=jobs.SHIPPED["approval"], config=self.config)
        with unittest.mock.patch.object(agent_loop, "is_asked_for_under_only_an_import", return_value=False), \
                unittest.mock.patch.object(agent_loop, "with_auto_ask", side_effect=lambda turn, name, arguments, usual: auto_ask.reason(
                    name, arguments, auto_ask.Situation(turn.context, turn.rules), usual)):
            held = agent_loop.native_hold(turn, plans.RUN_TOOL, {"plan": plan_id})
        self.assertTrue(auto_ask.is_auto_ask(held))
        self.assertIn("is done", self.run_on(auto_ask.action_on(held), plan_id))

    def test_a_briefing_held_beside_a_plan_is_summed_up_and_the_plan_told_whole(self):
        sent, message = [], "Plan 3 stopped at step 2.\nTo put it back yourself: start CT 102 web."
        self.enterContext(unittest.mock.patch.object(quiet_hours, "STATE_FILE", isolated_state.FOLDER / "quiet-briefing.json"))
        self.enterContext(unittest.mock.patch.object(notify, "send", REAL_SEND))
        self.enterContext(unittest.mock.patch.object(notify, "gate", quiet_hours.gate))
        self.enterContext(unittest.mock.patch.object(notify, "listeners", [lambda *told: sent.append(told)]))
        with unittest.mock.patch.object(quiet_hours, "is_quiet", return_value=True):
            notify.send("Morning briefing", 'Good morning.\n\nAPIs down: "Weather".', category=notify.ARTY)
            homelab_plans.tell(homelab_plans.STOPPED_TITLE, message)
        self.assertEqual(sent, [])
        with unittest.mock.patch.object(quiet_hours, "is_quiet", return_value=False):
            self.assertTrue(quiet_hours.deliver_summary())
        self.assertEqual([told[0] for told in sent], [homelab_plans.STOPPED_TITLE, quiet_hours.SUMMARY_TITLE.format(count=1)])
        self.assertEqual(sent[0][1], message)
        self.assertIn("Morning briefing", sent[1][1])

    def test_a_plan_that_stopped_counts_as_not_worked(self):
        for told, failed in (("Plan 3 stopped at step 2 (start CT 107 photos): x.", True), ("Plan 3 was broken off before it was finished", True),
                             ("Plan 3 is done. Every step was checked: 1 (stop CT 102 web).", False)):
            self.assertEqual(tool_outcome.did_not_work(plans.RUN_TOOL, told), failed)

    def test_in_a_test_chat_nothing_runs(self):
        plan_id = self.made(STOP_WEB, START_PHOTOS)
        card = self.card(plan_id)
        with turn_limits.for_turn(turn_limits.Limits(test="a-test")), homelab_plans.on_a_yes_to(card):
            told = native_calls.run_native(plans.RUN_TOOL, {"plan": plan_id}, self.config, False, None)[0]
        self.assertIn("test", told)
        self.assertEqual(self.servers.changes(), [])

    def test_stopping_a_guest_on_its_own_asks_too(self):
        reason = policy.approval_reason("homelab__stop_guest", {"vmid": 102}, {}, jobs.SHIPPED["approval"])
        self.assertEqual(reason, "stop guest 102")

    def test_nothing_the_model_writes_can_reach_a_server(self):
        self.made(step("stop_guest", "web"), step("start_game_server", "Creative"))
        written = json.dumps([vars(found) for found in plans.in_state(plans.READY)[-1].steps])
        self.assertIsNone(SHELL_LIKE.search(written))
        self.assertIn("Not done:", self.make(step("stop_guest", "web; reboot"), START_PHOTOS))

    def test_a_silent_server_list_makes_no_plan(self):
        with unittest.mock.patch.object(connections.hub, "call", return_value="tool unavailable: no route"):
            self.assertIn("the servers couldn't be read: tool unavailable: no route", self.make(STOP_WEB, START_PHOTOS))


if __name__ == "__main__":
    unittest.main()
