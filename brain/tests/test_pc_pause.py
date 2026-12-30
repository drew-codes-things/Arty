import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from pc_world import fresh_desk, take, take_and_hand_back  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import RULES, RecordingHub, ScriptedWorld, arty, user  # noqa: E402

import agent_loop  # noqa: E402
import allow_cards  # noqa: E402
import archive  # noqa: E402
import background_tasks  # noqa: E402
import inbox_tidy  # noqa: E402
import pc_pause  # noqa: E402
import pc_takeover  # noqa: E402
import reply_steps  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
import turn_sources  # noqa: E402

CLICK = ("workspace__click", {"x": 5, "y": 5})
SCROLL = ("workspace__scroll", {"amount": 1})
SEARCH = ("research__web_search", {"query": "gardens"})
LOOK = "workspace__look_at_desktop"
RESTART = {"kind": "approval", "message": "restarting CT 103 games", "call": {"name": "homelab__restart_guest", "arguments": {"vmid": 103}}}
PRESS = {"kind": "approval", "message": "clicking Send", "call": {"name": CLICK[0], "arguments": CLICK[1]}}


class GatedHub(RecordingHub):
    def __init__(self):
        super().__init__({LOOK: "The screen shows a text editor.", CLICK[0]: "done. The window in front is now: Editor", SCROLL[0]: "done",
                          "homelab__restart_guest": "restarted"})
        self.after = {}

    def call(self, name, arguments, limit=8000):
        with pc_takeover.scope():
            try:
                if pc_takeover.is_on_the_pc(name):
                    pc_takeover.touch()
            except pc_takeover.PcNotFree as held:
                return reply_steps.failed(str(held))
            return super().call(name, arguments, limit)

    def after_the_step(self):
        self.after.pop(self.calls[-1][0] if self.calls else "", lambda: None)()

    def names(self):
        return [name for name, _ in self.calls]


class Paused(ScriptedWorld):
    def setUp(self):
        super().setUp()
        self.desk = fresh_desk(self)
        self.hub, leave = GatedHub(), self.desk.leave
        self.desk.leave = lambda scope: leave(scope) or self.hub.after_the_step()
        self.config["approval"] = {}
        with pc_pause._lock:
            pc_pause._chats.clear()
        self.sent = unittest.mock.patch.object(background_tasks.notify, "send").start()
        self.addCleanup(unittest.mock.patch.stopall)
        unittest.mock.patch.object(background_tasks, "archive_turn").start()
        unittest.mock.patch.object(background_tasks, "on_my_desktop", return_value="Open my desktop").start()

    def told(self):
        return "\n".join(message["content"] for message in self.state["messages"] if message["role"] == "tool")

    def in_chat(self, name, *said, **named):
        token = archive.current_chat.set(name)
        try:
            return self.loop(*said, **named)
        finally:
            archive.current_chat.reset(token)

    def task(self, *steps):
        made = store.create_task("Fill in the form", "click the button", "chat")
        self.work(*steps)
        return made["id"]

    def work(self, *steps):
        with self.with_model(steps):
            return background_tasks.worker_step()

    def saved(self, number):
        return store.get_task(number)

    def results_of(self, number):
        return "\n".join(message["content"] for message in self.saved(number)["history"]["messages"] if message["role"] == "tool")


class ATask(Paused):
    def test_it_pauses_before_its_next_step_there_and_goes_on_after_a_fresh_look(self):
        self.hub.after[CLICK[0]] = lambda: take(self.desk)
        number = self.task(CLICK, SCROLL)
        waiting = self.saved(number)
        self.assertEqual((waiting["status"], waiting["waiting"]["kind"]), ("waiting", "takeover"))
        self.assertEqual(self.hub.names(), [CLICK[0]])
        self.sent.assert_not_called()
        self.assertFalse(self.work())
        self.desk.hand_back()
        pc_pause.carry_on_tasks()
        self.assertTrue(self.work(SCROLL, "All done with the form, thank you."))
        self.assertEqual(self.hub.names(), [CLICK[0], LOOK, SCROLL[0]])
        self.assertEqual(self.saved(number)["status"], "done")
        told = self.results_of(number)
        self.assertLess(told.index(pc_pause.WHILE_THEY_HAD_IT), told.index("The screen shows a text editor."))

    def test_a_task_that_begins_while_the_owner_has_it_looks_first_too(self):
        take(self.desk)
        number = self.task(CLICK)
        self.assertEqual(self.saved(number)["waiting"]["kind"], "takeover")
        self.desk.hand_back()
        pc_pause.carry_on_tasks()
        self.work("I see it is done already, nothing to do.")
        self.assertEqual(self.hub.names(), [LOOK])

    def test_a_hand_back_just_before_the_pause_is_saved_is_not_missed(self):
        take(self.desk)
        with unittest.mock.patch.object(pc_pause, "waiting_for_the_pc",
                                        side_effect=lambda calls: self.desk.hand_back() or {"kind": "takeover", "message": "m",
                                                                                            "call": calls[0], "not_run": []}):
            number = self.task(CLICK)
        self.assertEqual(self.saved(number)["status"], "queued")

    def test_steps_elsewhere_go_on_meanwhile(self):
        take(self.desk)
        number = self.task(SEARCH, "The gardens open at nine every day.")
        self.assertEqual(self.saved(number)["status"], "done")
        self.assertEqual(self.hub.names(), [SEARCH[0]])

    def test_tapping_done_does_not_give_the_pc_back(self):
        take(self.desk)
        number = self.task(CLICK)
        self.assertEqual(background_tasks.decide_task(number, "done"), (409, pc_pause.HAND_IT_BACK))
        self.assertEqual(self.saved(number)["status"], "waiting")
        self.assertEqual(background_tasks.decide_task(number, "cancel")[0], 200)

    def test_nothing_carries_on_while_the_pc_is_not_free(self):
        take(self.desk)
        number = self.task(CLICK)
        pc_pause.carry_on_tasks()
        self.desk.lose("s")
        pc_pause.carry_on_tasks()
        self.assertEqual((self.saved(number)["status"], pc_pause.paused_tasks()), ("waiting", 1))

    def test_no_card_is_raised_for_a_step_there_while_the_owner_has_it(self):
        take(self.desk)
        number = self.task(("workspace__run_command", {"command": "rm -r ~/old"}))
        self.assertEqual(self.saved(number)["waiting"]["kind"], "takeover")


class WhatWasApprovedBefore(Paused):
    def approved(self, waiting):
        number = store.create_task("Restart it", "restart games", "chat")["id"]
        store.claim_next_task()
        state = {"messages": [user("restart games")], "context": {}, pc_pause.SEEN_KEY: self.desk.now()[2]}
        allow_cards.hold_task_on_card(number, waiting, status="waiting", history=state)
        return number

    def test_a_yes_from_before_is_not_acted_on_after(self):
        number = self.approved(RESTART)
        self.assertEqual(background_tasks.decide_task(number, "approve")[0], 200)
        take_and_hand_back(self.desk)
        self.work("I would have to ask you again about that.")
        self.assertNotIn("homelab__restart_guest", self.hub.names())
        self.assertIn(pc_pause.WHILE_THEY_HAD_IT, self.results_of(number))

    def test_a_yes_without_a_takeover_works_as_before(self):
        number = self.approved(RESTART)
        background_tasks.decide_task(number, "approve")
        self.work("The games server is up again now.")
        self.assertIn("homelab__restart_guest", self.hub.names())

    def test_a_yes_after_to_a_step_on_a_screen_from_before_looks_first(self):
        number = self.approved(PRESS)
        take_and_hand_back(self.desk)
        background_tasks.decide_task(number, "approve")
        self.work("The window is gone, so I left it.")
        self.assertEqual(self.hub.names(), [LOOK])

    def test_an_inbox_card_is_asked_again(self):
        number = store.create_task("Tidy", "tidy", inbox_tidy.SOURCE)["id"]
        store.claim_next_task()
        card = {"kind": "approval", "message": "archiving 3 mails", "call": {"name": inbox_tidy.APPLY_TOOL, "arguments": {}}}
        allow_cards.hold_task_on_card(number, card, status="waiting")
        background_tasks.decide_task(number, "approve")
        take_and_hand_back(self.desk)
        with unittest.mock.patch.object(inbox_tidy, "apply_approved") as applied, unittest.mock.patch.object(inbox_tidy, "connected"):
            self.work()
            applied.assert_not_called()
            again = self.saved(number)
            self.assertEqual((again["status"], again["waiting"]["message"]), ("waiting", "archiving 3 mails"))
            self.assertNotIn("decision", again["waiting"])
            applied.return_value = "archived"
            background_tasks.decide_task(number, "approve")
            self.work()
            applied.assert_called_once()


class BetweenTwoCallsOfOneStep(Paused):
    def test_no_card_is_raised_when_the_owner_took_over_in_between(self):
        self.hub.after[SEARCH[0]] = lambda: take(self.desk)
        number = self.task([SEARCH, ("workspace__run_command", {"command": "rm -r ~/old"})])
        self.assertEqual(self.saved(number)["waiting"]["kind"], "takeover")

    def test_a_yes_does_not_reach_past_a_takeover_in_between(self):
        self.config["approval"] = RULES
        restart = ("homelab__restart_guest", {"vmid": 103})
        self.hub.after[SEARCH[0]] = lambda: take_and_hand_back(self.desk)
        self.loop([user("restart games")], [SEARCH, restart], chat_approved=agent_loop.policy.approval_reason(*restart, {}, RULES))
        self.assertEqual(self.hub.names(), [SEARCH[0]])

    def just_before_the_step(self, happens):
        carried_out = agent_loop.carried_out

        def late(turn, call, calls, name, arguments):
            if name == CLICK[0]:
                happens()
            return carried_out(turn, call, calls, name, arguments)
        patch = unittest.mock.patch.object(agent_loop, "carried_out", side_effect=late)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_takeover_just_before_the_step_pauses(self):
        self.just_before_the_step(lambda: take(self.desk))
        self.assertEqual(self.loop("click it", CLICK, "the model must not get this turn")["answer"], pc_pause.PAUSED_ANSWER)
        self.assertEqual(self.hub.names(), [])

    def test_a_takeover_that_came_and_went_just_before_the_step_means_a_look(self):
        self.just_before_the_step(lambda: take_and_hand_back(self.desk))
        self.loop("click it", CLICK, "I looked at it again for you.")
        self.assertEqual(self.hub.names(), [LOOK])


class AChatFromBeforeARestart(Paused):
    PAST = [user("click it"), {"role": "assistant", "content": "Clicked it for you."}]

    def setUp(self):
        super().setUp()
        turn_sources.keep_reply(self.PAST[1]["content"], [], self.PAST[:1])

    def restarted(self):
        take_and_hand_back(self.desk)
        with pc_pause._lock:
            pc_pause._chats.clear()

    def test_its_first_step_on_the_screen_looks_first(self):
        self.restarted()
        self.in_chat("c1", [*self.PAST, user("again")], CLICK, SCROLL, "Scrolled it for you just now.")
        self.assertEqual(self.hub.names(), [LOOK, SCROLL[0]])
        self.assertIn(pc_pause.SEEN_LONG_AGO, self.told())
        self.in_chat("c1", [*self.PAST, user("again")], SCROLL, "Scrolled it for you once more.")
        self.assertEqual(self.hub.names(), [LOOK, SCROLL[0], SCROLL[0]])

    def test_a_turn_without_the_pc_needs_no_look(self):
        self.restarted()
        self.in_chat("c1", [*self.PAST, user("when do the gardens open")], SEARCH, "The gardens open at nine every day.")
        self.assertEqual(self.hub.names(), [SEARCH[0]])

    def test_a_chat_begun_since_goes_on_without_a_look(self):
        self.restarted()
        self.in_chat("c1", "hello there", "Hello, what can I do for you?")
        self.in_chat("c1", [*self.PAST, user("click it")], CLICK, "Clicked it for you just now.")
        self.assertEqual(self.hub.names(), [CLICK[0]])

    def test_it_goes_on_without_a_look_when_nobody_ever_took_over(self):
        self.assertEqual(self.desk.now()[2], 0)
        self.in_chat("c1", [*self.PAST, user("again")], CLICK, "Clicked it for you just now.")
        self.assertEqual(self.hub.names(), [CLICK[0]])

    def test_a_new_chat_that_saw_no_screen_needs_no_look_after_a_takeover(self):
        self.in_chat("c1", "hello there", "Hello, what can I do for you?")
        take_and_hand_back(self.desk)
        self.in_chat("c1", [*self.PAST, user("click it")], CLICK, "Clicked it for you just now.")
        self.assertEqual(self.hub.names(), [CLICK[0]])

    def test_a_takeover_after_the_first_turn_since_the_restart_counts(self):
        self.in_chat("c1", [*self.PAST, user("hello")], "Hello, what can I do for you?")
        take_and_hand_back(self.desk)
        self.in_chat("c1", [*self.PAST, user("again")], CLICK, "I looked at it first this time.")
        self.assertEqual(self.hub.names(), [LOOK])


class AChat(Paused):
    def test_it_stops_and_says_so_without_the_model(self):
        self.hub.after[CLICK[0]] = lambda: take(self.desk)
        outcome = self.loop("click it twice", CLICK, [SCROLL, SEARCH], "the model must not get this turn")
        self.assertEqual(outcome["answer"], pc_pause.PAUSED_ANSWER)
        self.assertTrue(outcome[agent_loop.SAID_BY_CODE])
        self.assertEqual(self.hub.names(), [CLICK[0]])
        self.assertEqual(self.told().count(pc_pause.STILL_THEIRS), 2)

    def test_after_a_hand_back_in_mid_turn_it_looks_before_it_does_anything(self):
        self.hub.after[CLICK[0]] = lambda: take_and_hand_back(self.desk)
        self.loop("click then scroll", CLICK, SCROLL, SCROLL, "Done, it is all scrolled down.")
        self.assertEqual(self.hub.names(), [CLICK[0], LOOK, SCROLL[0]])

    def test_a_takeover_between_two_calls_of_one_step_stops_the_second(self):
        self.hub.after[CLICK[0]] = lambda: take_and_hand_back(self.desk)
        self.loop("click then scroll", [CLICK, SCROLL], "I looked at it again for you.")
        self.assertEqual(self.hub.names(), [CLICK[0], LOOK])

    def test_the_next_message_in_that_chat_starts_with_a_look(self):
        take(self.desk)
        self.in_chat("c1", "click it", CLICK)
        self.desk.hand_back()
        self.in_chat("c1", "carry on", SCROLL, "Scrolled it for you just now.")
        self.assertEqual(self.hub.names(), [LOOK, SCROLL[0]])
        self.in_chat("c1", "again", SCROLL, "Scrolled it for you once more.")
        self.assertEqual(self.hub.names(), [LOOK, SCROLL[0], SCROLL[0]])

    def test_a_chat_that_used_the_pc_before_a_takeover_looks_before_it_goes_on(self):
        self.in_chat("c1", "click it", CLICK, "Clicked it for you just now.")
        take_and_hand_back(self.desk)
        self.in_chat("c2", "click it", CLICK, "Clicked it for you just now.")
        self.assertEqual(self.hub.names(), [CLICK[0], CLICK[0]])
        self.in_chat("c1", "click it again", CLICK, "I looked at it first this time.")
        self.assertEqual(self.hub.names(), [CLICK[0], CLICK[0], LOOK])

    def test_a_yes_given_for_this_turn_ends_with_a_takeover(self):
        turn = agent_loop.start_turn(self.config, {"messages": [user("yes")], "context": {}}, agent_loop.AgentRun(chat_approved="restarting"))
        turn.allowed_sends = ["x"]
        pc_pause.drop_old_approvals(turn)
        self.assertEqual((turn.chat_approved, turn.allowed_sends), ("restarting", ["x"]))
        take_and_hand_back(self.desk)
        pc_pause.drop_old_approvals(turn)
        self.assertEqual((turn.chat_approved, turn.allowed_sends), (None, []))

    def test_a_restart_approved_in_chat_is_asked_again_after_a_takeover_in_mid_turn(self):
        self.config["approval"] = RULES
        restart = ("homelab__restart_guest", {"vmid": 103})
        self.approve("restart games", restart)
        self.assertIn(restart, self.hub.calls)
        self.hub.calls.clear()
        self.hub.after[SEARCH[0]] = lambda: take_and_hand_back(self.desk)
        self.loop([user("restart games")], SEARCH, restart, chat_approved=self.reason_for(restart))
        self.assertNotIn(restart, self.hub.calls)

    def test_a_message_approved_in_chat_is_asked_again_after_a_takeover_in_mid_turn(self):
        send = ("outpost__send_message", {"to": "Sam", "text": "see you at noon"})
        self.approve("sort it out with Sam", send)
        self.assertEqual(self.hub.changes(), [send])
        self.hub.calls.clear()
        self.hub.after[SEARCH[0]] = lambda: take_and_hand_back(self.desk)
        outcome = self.after_a_search("settle it with Sam", send)
        self.assertIn(agent_loop.policy.QUESTION_START, self.card_in(outcome))
        self.assertEqual(self.hub.changes(), [])

    def after_a_search(self, said, call):
        card = self.card_in(self.loop(said, call))
        chat = [user(said), arty(card), user("yes")]
        turn_sources.keep_reply(card, [], chat[:1])
        return self.loop(chat, SEARCH, call, "Done.", chat_approved=agent_loop.policy.approved_reason(chat, lambda message: message["content"]))

    def reason_for(self, call):
        return agent_loop.policy.approval_reason(*call, {}, self.config["approval"])

    def test_a_device_at_home_is_no_step_on_the_pc(self):
        turn = unittest.mock.Mock(pc=pc_pause.Place(seen=0))
        take(self.desk)
        self.assertEqual(pc_pause.standing(turn, ["home_control"]), "")
        self.assertEqual(pc_pause.standing(turn, ["drive_save"]), pc_pause.TAKEN)

    def test_a_test_chat_is_never_paused(self):
        take(self.desk)
        turn = agent_loop.start_turn(self.config, {"messages": [user("click")], "context": {}}, agent_loop.AgentRun())
        with unittest.mock.patch.object(turn_limits, "test_mark", return_value="t"):
            self.assertEqual(pc_pause.standing(turn, [CLICK[0]]), "")
        self.assertEqual(pc_pause.standing(turn, [CLICK[0]]), pc_pause.TAKEN)


if __name__ == "__main__":
    unittest.main()
