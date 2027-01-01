import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

BRAIN_FOLDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_FOLDER))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-revision-plan-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import hidden_notes  # noqa: E402
import native_calls  # noqa: E402
import revision_plan  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

SAFETY_RULES = (BRAIN_FOLDER / "safety-prompt.md").read_text(encoding="utf-8")
SHIPPED_PROMPT = (BRAIN_FOLDER / "system-prompt.md").read_text(encoding="utf-8").strip() + "\n\n" + SAFETY_RULES
NOW = datetime(2026, 12, 2, 18, 0)
ANSWER = "Good luck with it."


def said(text):
    return {"message": {"role": "assistant", "content": text}, "done": True, "eval_count": 9}


class FakeHub:
    tools = []
    routes = {}

    def refresh(self):
        pass

    def call(self, name, arguments):
        return "results"


class FakeEngine:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.bodies = []

    def __call__(self, url, body=None, **kwargs):
        self.bodies.append(json.loads(json.dumps(body)))
        return next(self.replies)


def run_turn(request, typed=None):
    engine = FakeEngine([said(ANSWER)] * 3)
    state = {"messages": [{"role": "user", "content": request}], "context": {}}
    if typed is not None:
        state["typed"] = typed
    config = {"model": "m", "persona": "", "system_prompt": SHIPPED_PROMPT}
    with unittest.mock.patch.object(connections, "hub", FakeHub()), \
            unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
            unittest.mock.patch.object(brain.models, "budget_for", return_value=0), \
            unittest.mock.patch.object(brain.models, "find", return_value=None), \
            unittest.mock.patch.object(agent_loop, "NATIVE_TOOLS", {}), \
            unittest.mock.patch.object(agent_loop, "current_context", return_value=""):
        brain.run_agent(config, state, run=brain.AgentRun())
    return engine.bodies


def first_request(body):
    return next(message["content"] for message in body["messages"] if message["role"] == "user")


def written(day: datetime) -> str:
    return f"{day.day} {day:%B}"


FILE_NOTES = ("(The user attached a document file called notes.pdf, 6 KB, file id f1.)\nWhat's in it: "
              + "The notes cover the causes of the war and the treaties that followed it. " * 90)[:6243]
FILE_WITH_AN_EXAM = ("(The user attached a document file called plan.pdf, 1 KB, file id f2.)\nWhat's in it: "
                     "A study plan. My chemistry exam is on 22 December. The rest is a reading list.")
YES_WITH_STUDY_WORDS = ("yes, but don't put study sessions on Sundays", "yes! I never get enough revision time otherwise",
                        "yes, I don't want to lose any study time", "ok, add them without the Sunday study session",
                        "sure, and do not skip any revision sessions", "yeah, don't make the study sessions too long",
                        "yep, never put study time on a Friday")
OFFER_REPLY = ("Good luck! Would you like me to add study sessions to your calendar on Sun 06 Dec, Sun 13 Dec, "
               "Thu 17 Dec and Sat 19 Dec?")


class AnExamDateBecomesAnOfferOfStudySessions(unittest.TestCase):
    def setUp(self):
        offers = Path(tempfile.mkdtemp(prefix="arty-revision-offers-")) / "revision-offers.json"
        patcher = unittest.mock.patch.object(revision_plan, "OFFERS_FILE", offers)
        patcher.start()
        self.addCleanup(patcher.stop)

    def add_to_calendar(self, title, when, background=False):
        with unittest.mock.patch.object(native_calls.calendar_feed, "add", return_value=f"Added #7: {title}"):
            return native_calls.run_native("calendar_add", {"title": title, "when": when}, {}, background, None)[0]

    def test_sessions_are_spaced_out_before_the_exam(self):
        sessions = revision_plan.study_sessions(datetime(2026, 12, 20, 9, 0), NOW)
        self.assertEqual(sessions, [datetime(2026, 12, 6, 18, 0), datetime(2026, 12, 13, 18, 0), datetime(2026, 12, 17, 18, 0),
                                    datetime(2026, 12, 19, 18, 0)])

    def test_only_sessions_still_ahead_are_offered(self):
        self.assertEqual(revision_plan.study_sessions(datetime(2026, 12, 4, 9, 0), NOW), [datetime(2026, 12, 3, 18, 0)])
        self.assertEqual(revision_plan.study_sessions(datetime(2026, 12, 3, 9, 0), NOW), [])

    def test_my_exam_brings_the_offer_and_asks_first(self):
        note = revision_plan.note_for_message("My history exam is on 20 December", NOW)
        self.assertIn("your history exam is on Sun 20 Dec", note)
        self.assertIn("Ask first", note)
        self.assertIn("Add nothing until they say yes", note)
        self.assertIn('"Study: history"', note)
        self.assertIn("quiz me on history", note)

    def test_someone_elses_exam_or_a_blood_test_does_not(self):
        for text in ("my sister's exam is on 20 December", "I have a blood test on 20 December",
                     "my exam was on Monday", "my exam is tomorrow"):
            with self.subTest(text=text):
                self.assertEqual(revision_plan.note_for_message(text, NOW), "")

    def test_the_chat_turn_carries_the_offer(self):
        exam_day = datetime.now() + timedelta(days=20)
        bodies = run_turn(f"My history exam is on {written(exam_day)}")
        self.assertIn("Revision plan to offer", first_request(bodies[0]))

    def test_the_offer_reads_the_typed_words_and_not_the_file_text(self):
        exam_day = datetime.now() + timedelta(days=20)
        typed = f"My history exam is on {written(exam_day)}."
        bodies = run_turn(f"{FILE_NOTES}\n\n{typed}", typed=[typed])
        self.assertIn("Revision plan to offer", first_request(bodies[0]))
        typed = "summarise these notes for me"
        bodies = run_turn(f"{FILE_WITH_AN_EXAM}\n\n{typed}", typed=[typed])
        self.assertNotIn("Revision plan to offer", first_request(bodies[0]))

    def test_putting_an_exam_in_the_calendar_brings_the_offer(self):
        exam_day = datetime.now() + timedelta(days=20)
        arguments = {"title": "History exam", "when": f"{written(exam_day)} 9am"}
        with unittest.mock.patch.object(native_calls.calendar_feed, "add", return_value="Added #4: History exam"):
            result, _ = native_calls.run_native("calendar_add", arguments, {}, False, None)
        self.assertTrue(result.startswith("Added #4: History exam"))
        self.assertIn("Revision plan to offer", result)

    def test_other_events_in_the_calendar_do_not(self):
        with unittest.mock.patch.object(native_calls.calendar_feed, "add", return_value="Added #5: Dentist"):
            result, _ = native_calls.run_native("calendar_add", {"title": "Dentist", "when": "Friday 3pm"}, {}, False, None)
        self.assertEqual(result, "Added #5: Dentist")

    def offer_made(self, message="My history exam is on 20 December", reply=OFFER_REPLY):
        revision_plan.note_for_message(message, NOW)
        revision_plan.after_reply(message, NOW, reply=reply)

    def test_the_offer_is_made_once_per_exam_once_a_reply_was_sent(self):
        self.offer_made(reply="Good luck with history!")
        self.assertEqual(revision_plan.note_for_message("my history exam is on 20 December, I'm nervous", NOW), "")
        self.assertEqual(revision_plan.note_for_message("my exam is on 20 December", NOW), "")
        self.assertEqual(revision_plan.note_after_adding("History exam", "20 Dec 9am", "Added #3", NOW), "")

    def test_an_offer_whose_reply_was_never_sent_is_made_again(self):
        message = "My chemistry exam is on 22 December"
        self.assertIn("Revision plan to offer", revision_plan.note_for_message(message, NOW))
        self.assertIn("Revision plan to offer", revision_plan.note_for_message(message, NOW))

    def test_a_yes_brings_no_note_of_its_own(self):
        self.assertFalse(hasattr(revision_plan, "ADD_NOW_NOTE"))
        self.offer_made()
        for text in ("yes please", "sure", "ok thanks, what's the weather tomorrow?"):
            with self.subTest(text=text):
                self.assertEqual(revision_plan.note_for_message(text, NOW), "")

    def test_a_reminder_ask_brings_no_offer(self):
        self.assertEqual(revision_plan.note_for_message("remind me about my exam on 20 December at 8", NOW), "")

    def test_an_opener_word_does_not_block_a_real_offer(self):
        self.assertIn("Revision plan to offer", revision_plan.note_for_message("Okay so my physics exam is on 19 December", NOW))

    def test_any_study_or_revision_title_brings_no_offer(self):
        exam_day = written(datetime.now() + timedelta(days=20))
        for title in ("Revision: maths exam", "study for exam", "Revising for my exam", "STUDY maths exam"):
            with self.subTest(title=title):
                self.assertNotIn("Revision plan to offer", self.add_to_calendar(title, f"{exam_day} 9am"))

    def test_a_failed_reply_does_not_use_the_offer_up(self):
        message = "My chemistry exam is on 22 December"
        revision_plan.after_reply(message, NOW, reply=agent_loop.MODEL_FAILED_ANSWER)
        self.assertIn("Revision plan to offer", revision_plan.note_for_message(message, NOW))

    def test_the_chat_turn_marks_the_offer_once_its_reply_is_saved(self):
        exam_day = datetime.now() + timedelta(days=20)
        message = f"My geography exam is on {written(exam_day)}"
        self.assertIn("Revision plan to offer", revision_plan.note_for_message(message))
        brain.note_revision_offer(message, "Good luck!")
        self.assertEqual(revision_plan.note_for_message(message), "")

    def test_a_calendar_offer_waits_for_its_reply(self):
        exam_day = written(datetime.now() + timedelta(days=20))
        self.assertIn("Revision plan to offer", self.add_to_calendar("History exam", f"{exam_day} 9am"))
        revision_plan.after_reply("add my history exam", reply=agent_loop.MODEL_FAILED_ANSWER)
        self.assertIn("Revision plan to offer", self.add_to_calendar("History exam", f"{exam_day} 9am"))
        revision_plan.after_reply("add my history exam", reply="Added it. Want study sessions?")
        self.assertNotIn("Revision plan to offer", self.add_to_calendar("History exam", f"{exam_day} 9am"))

    def test_study_sessions_others_exams_and_non_study_exams_bring_no_offer(self):
        exam_day = written(datetime.now() + timedelta(days=20))
        for title in ("Study: history", "Study: revision", "Sarah's exam", "Eye exam at the optician",
                      "Pick up Tom after his exam", "Exam results day"):
            with self.subTest(title=title):
                self.assertNotIn("Revision plan to offer", self.add_to_calendar(title, f"{exam_day} 9am"))

    def test_a_background_task_gets_no_offer(self):
        exam_day = written(datetime.now() + timedelta(days=20))
        self.assertNotIn("Revision plan to offer", self.add_to_calendar("History exam", f"{exam_day} 9am", background=True))

    def test_an_exam_without_a_subject_is_studied_as_revision(self):
        note = revision_plan.note_for_message("my exam is on 20 December", NOW)
        self.assertIn('"Study: revision"', note)
        self.assertNotIn("this exam", note)

    def test_the_note_is_private_set_up(self):
        self.assertIn(revision_plan.PLAN_NOTE, hidden_notes.NOTE_TEMPLATES)



def tool_calls(*pairs):
    return {"message": {"role": "assistant", "content": "",
                        "tool_calls": [{"function": {"name": name, "arguments": arguments}} for name, arguments in pairs]},
            "done": True, "eval_count": 30}


class TurnEngine(FakeEngine):
    def __call__(self, url, body=None, **kwargs):
        if url.endswith("/api/generate"):
            return {"response": "", "done": True}
        if body and body.get("_debug_render_only"):
            return {"_debug_info": {"rendered_template": "<|im_start|>assistant\n"}}
        return super().__call__(url, body, **kwargs)


EXAM_DAY = datetime.now() + timedelta(days=20)
STUDY_ADD = ("calendar_add", {"title": "Study: history", "when": "Sun 6 Dec 6pm"})
EXAM_ADD = ("calendar_add", {"title": "History exam", "when": f"{written(EXAM_DAY)} 9am"})


class StudySessionsWaitForTheYesWhateverTheBrainSendsBack(unittest.TestCase):
    def setUp(self):
        offers = Path(tempfile.mkdtemp(prefix="arty-revision-turns-")) / "revision-offers.json"
        patcher = unittest.mock.patch.object(revision_plan, "OFFERS_FILE", offers)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_turn_with(self, request, replies, prior=()):
        ran = []

        def fake_native(name, arguments, config, background, task):
            ran.append(arguments.get("title"))
            added = f"Added #{len(ran)}: {arguments.get('title')}"
            offer = revision_plan.note_after_adding(arguments.get("title"), arguments.get("when"), added)
            return (f"{added}\n\n{offer}" if offer else added), None

        engine = TurnEngine(replies + [said("Done.")] * 3)
        state = {"messages": [*prior, {"role": "user", "content": request}], "context": {}}
        config = {"model": "m", "persona": "", "system_prompt": "rules"}
        with unittest.mock.patch.object(connections, "hub", FakeHub()), \
                unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
                unittest.mock.patch.object(brain.models, "budget_for", return_value=0), \
                unittest.mock.patch.object(brain.models, "find", return_value=None), \
                unittest.mock.patch.object(brain.policy, "tools_of_groups", side_effect=lambda tools, *a, **k: tools), \
                unittest.mock.patch.object(agent_loop, "current_context", return_value=""), \
                unittest.mock.patch.object(agent_loop, "run_native_safely", side_effect=fake_native):
            brain.run_agent(config, state, run=brain.AgentRun())
        return ran

    def test_a_send_back_or_nudge_in_the_offer_turn_does_not_let_the_add_through(self):
        exam = f"My history exam is on {written(EXAM_DAY)}"
        add_exam = f"add my history exam on {written(EXAM_DAY)} 9am"
        cases = (("chat, at once", exam, [tool_calls(STUDY_ADD)], []),
                 ("calendar, same batch", add_exam, [tool_calls(EXAM_ADD, STUDY_ADD)], ["History exam"]),
                 ("chat, promised", exam, [said("Good luck! I'll schedule study sessions for you on Sunday at 6pm."),
                                            tool_calls(STUDY_ADD)], []),
                 ("chat, claimed", exam, [said("I've added study sessions on Sunday and Wednesday at 6pm."),
                                          tool_calls(STUDY_ADD)], []),
                 ("chat, empty reply", exam, [said(""), tool_calls(STUDY_ADD)], []),
                 ("calendar, empty reply", add_exam, [tool_calls(EXAM_ADD), said(""), tool_calls(STUDY_ADD)],
                  ["History exam"]),
                 ("calendar, claimed", add_exam, [tool_calls(EXAM_ADD), said("I've added study sessions on Sunday."),
                                                  tool_calls(STUDY_ADD)], ["History exam"]))
        for label, request, replies, expected in cases:
            with self.subTest(label=label):
                revision_plan.OFFERS_FILE.unlink(missing_ok=True)
                self.assertEqual(self.run_turn_with(request, replies), expected)

    def test_after_the_yes_a_nudge_does_not_stop_the_add(self):
        first = f"My history exam is on {written(EXAM_DAY)}"
        revision_plan.after_reply(first, reply=OFFER_REPLY)
        prior = [{"role": "user", "content": first}, {"role": "assistant", "content": OFFER_REPLY}]
        ran = self.run_turn_with("yes please", [said("I'll schedule them now."), tool_calls(STUDY_ADD)], prior=prior)
        self.assertEqual(ran, ["Study: history"])

    def test_in_the_offer_turn_study_adds_are_held_whatever_the_message_says_about_them(self):
        exam = f"My history exam is on {written(EXAM_DAY)}"
        for ending in (", add study sessions on Sundays at 6pm till then", ", but don't add study sessions",
                       ". Please don't schedule any revision sessions", ". Should I add study sessions?",
                       ", no need to book study time", ". I plan to make my own revision plan",
                       ". Never add study sessions without asking me", ", I already put study blocks in myself",
                       ". My friend said I should book revision slots", ", do not set up a study plan for me"):
            with self.subTest(ending=ending):
                revision_plan.OFFERS_FILE.unlink(missing_ok=True)
                self.assertEqual(self.run_turn_with(exam + ending, [tool_calls(STUDY_ADD)]), [])
                revision_plan.OFFERS_FILE.unlink(missing_ok=True)
                self.assertEqual(self.run_turn_with(exam + ending, [said(""), tool_calls(STUDY_ADD)]), [])

    def test_no_offer_when_the_message_turns_sessions_down(self):
        exam = f"My history exam is on {written(EXAM_DAY)}"
        for ending in (", but don't add study sessions", ". Please don't schedule any revision sessions",
                       ", no need to book study time", ". Never add study sessions without asking me",
                       ", do not set up a study plan for me"):
            with self.subTest(ending=ending):
                self.assertEqual(revision_plan.note_for_message(exam + ending), "")
        self.assertIn("Revision plan to offer", revision_plan.note_for_message(exam + ". Should I add study sessions?"))

    def test_a_yes_that_mentions_study_time_is_not_a_refusal(self):
        first = f"My history exam is on {written(EXAM_DAY)}"
        prior = [{"role": "user", "content": first}, {"role": "assistant", "content": OFFER_REPLY}]
        for yes in YES_WITH_STUDY_WORDS:
            with self.subTest(yes=yes):
                self.assertFalse(revision_plan.turns_down_sessions(yes))
                revision_plan.OFFERS_FILE.unlink(missing_ok=True)
                revision_plan.after_reply(first, reply=OFFER_REPLY)
                self.assertEqual(self.run_turn_with(yes, [tool_calls(STUDY_ADD)], prior=prior), ["Study: history"])

    def test_a_refusal_holds_study_adds_only_in_a_turn_that_would_have_had_the_offer(self):
        study_group = ("calendar_add", {"title": "Study group with Tom", "when": "Mon 4pm"})
        asked = "add Study group with Tom on Monday 4pm, don't let it clash with my study time"
        self.assertEqual(self.run_turn_with(asked, [tool_calls(study_group)]), ["Study group with Tom"])
        declined = f"My history exam is on {written(EXAM_DAY)}, but don't add study sessions"
        self.assertEqual(self.run_turn_with(declined, [tool_calls(STUDY_ADD)]), [])

    def test_a_refusal_right_after_the_offer_holds_study_adds(self):
        first = f"My history exam is on {written(EXAM_DAY)}"
        revision_plan.after_reply(first, reply=OFFER_REPLY)
        prior = [{"role": "user", "content": first}, {"role": "assistant", "content": OFFER_REPLY}]
        refusal = "no thanks, don't add study sessions"
        self.assertEqual(self.run_turn_with(refusal, [tool_calls(STUDY_ADD)], prior=prior), [])
        self.assertEqual(self.run_turn_with(refusal, [said(""), tool_calls(STUDY_ADD)], prior=prior), [])
        chat = [{"role": "user", "content": "how was your day?"}, {"role": "assistant", "content": "Quiet, thanks."}]
        self.assertEqual(self.run_turn_with(refusal, [tool_calls(STUDY_ADD)], prior=chat), ["Study: history"])

    def test_any_study_like_title_is_held(self):
        for title in ("Study: history", "History revision", "History study session", "1. Study: history",
                      "Studies: history", "Exam prep: history", "Study_history", "  revise history"):
            with self.subTest(title=title):
                self.assertTrue(revision_plan.is_a_study_session(title))
        for title in ("History exam", "Dentist", "Student loan call"):
            with self.subTest(title=title):
                self.assertFalse(revision_plan.is_a_study_session(title))

if __name__ == "__main__":
    unittest.main()
