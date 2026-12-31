import hashlib
import importlib
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-memory-control-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("FOLLOW_UPS_STATE", "follow-ups.json"), ("STYLE_FILE", "style.json"), ("EXPIRY_STATE", "expiry.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import growth  # noqa: E402

from test_memory_edits import FakeMemory  # noqa: E402
from test_review_brain import Server  # noqa: E402

import api_keys  # noqa: E402
import attachments  # noqa: E402
import agent_loop  # noqa: E402
import archive  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import memory_edits  # noqa: E402
import memory_facts  # noqa: E402
import prompting  # noqa: E402
import revision_plan  # noqa: E402
import recall_left_out  # noqa: E402
import room  # noqa: E402
import shortcuts  # noqa: E402
import weekly_recap  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

SHIPPED = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text())
DOCS = Path(__file__).resolve().parents[2] / "docs"
MODEL = "qwen3:14b"
OWNER = "Robin"
SAID_TABS = "Remember that I prefer tabs in the Atlas project"
TABS = "Robin prefer tabs in the Atlas project"
SPACES = "Robin prefer spaces in the Atlas project"
TABS_ANSWER = "Tabs, since you prefer tabs in the Atlas project."
ASK_INDENT = "How should I indent the new Atlas module?"
WHY = "why do you think that about me?"
PYTHON = "Prefers Python for scripting"
PYTHON_ANSWER = "Python is the better pick for this script: the standard library covers scripting work well."
SAVED = [{"name": OWNER, "entityType": "person", "observations": ["Lives in Leeds"]},
         {"name": "Atlas", "entityType": "topic", "observations": ["The home server"]}]
ALLERGY = "Has a nut allergy"
SEVERE_ALLERGY = "Has a severe nut allergy"
CURRY = "Does this curry set off my nut allergy?"
ROOM_SECRET = "room-test-key-memory"
ROOM_HOST = "127.0.0.1"


def module(name):
    return importlib.import_module(name)


def user(text):
    return {"role": "user", "content": text}


def assistant(text):
    return {"role": "assistant", "content": text}


class MemoryWorld(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="arty-memory-control-"))
        self.config = {**SHIPPED, "model": MODEL, "conversations_dir": str(folder / "conversations")}
        self.memory = FakeMemory(SAVED)
        self.extracted, self.extraction_started = [], threading.Event()
        self.agent_configs = []
        self.answer = "Noted."
        self.looked_up = ([], "", None)
        self.patch(memory_facts, "LEARNED_LOG", folder / "learned.jsonl")
        self.use_settings({"RECALL_LEFT_OUT_FILE": str(folder / "left-out.json"), "RECALL_KEY_FILE": str(folder / "secrets" / "recall.key")})
        self.patch(revision_plan, "OFFERS_FILE", folder / "revision-offers.json")
        self.patch(memory_facts, "memory_hub", self.memory)
        self.patch(memory_facts, "memory_graph", lambda: self.memory("read_graph", {}))
        self.patch(connections, "http_json", self.hub_json)
        self.patch(memory_facts, "USER_NAME", OWNER)
        self.patch(module("memory_control"), "USER_NAME", OWNER)

    def use_settings(self, settings):
        patcher = unittest.mock.patch.dict(os.environ, settings)
        patcher.start()
        self.addCleanup(patcher.stop)

    def patch(self, target, name, value):
        patcher = unittest.mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def hub_json(self, url, body=None, headers=None, timeout=None):
        return self.memory(url.rsplit("/", 1)[-1], body or {})

    def facts_of(self, name):
        return self.memory.named(name)["observations"]

    def run_agent(self, config, state, run=None):
        self.agent_configs.append(config)
        return {"status": "done", "answer": self.answer, "tools_used": [], "raw": {}}

    def extract(self, config, user_text, answer, **_):
        self.extracted.append(user_text)
        self.extraction_started.set()

    def say(self, messages, **turn):
        patches = [unittest.mock.patch.object(connections, "load_config", return_value=self.config),
                   unittest.mock.patch.object(connections.hub, "refresh"),
                   unittest.mock.patch.object(brain, "run_agent", side_effect=self.run_agent),
                   unittest.mock.patch.object(brain, "look_up_first", return_value=self.looked_up),
                   unittest.mock.patch.object(brain, "convert_attachment", return_value=None),
                   unittest.mock.patch.object(brain, "be_honest", side_effect=lambda answer, *_: answer),
                   unittest.mock.patch.object(brain, "expand_attachments", side_effect=lambda sent, *_: (sent, False)),
                   unittest.mock.patch.object(brain, "extract_memories", side_effect=self.extract),
                   unittest.mock.patch.object(brain, "chat_model", return_value=MODEL),
                   unittest.mock.patch.object(brain, "use_requested_model")]
        for patch in patches:
            patch.start()
        try:
            with attachments.describing_for_the_turn():
                reply = brain.arty_turn(messages, **turn)[0]
        finally:
            for patch in reversed(patches):
                patch.stop()
        return reply

    def context_of(self, request):
        return prompting.current_context(self.agent_configs[-1], request)

    def extraction_ran(self):
        return self.extraction_started.wait(0.3)

    def saved_from_a_chat(self, said, about, fact):
        archive.archive_turn(self.config, said, "Got it.", ["memory__add_observations"])
        self.memory("add_observations", {"observations": [{"entityName": about, "contents": [fact]}]})
        memory_facts.note_learned(about, fact, said_mark=module("recall_left_out").message_mark(said))

    def a_minute_passes(self):
        for path in Path(self.config["conversations_dir"]).glob("*.jsonl"):
            records = [json.loads(line) for line in path.read_text().splitlines()]
            for record in records:
                record["time"] = (datetime.fromisoformat(record["time"]) - timedelta(minutes=1)).isoformat(timespec="seconds")
            path.write_text("".join(json.dumps(record) + "\n" for record in records))

    def explained(self, *after):
        return [user(ASK_INDENT), assistant(TABS_ANSWER), user(WHY), assistant("This is what I have saved..."), *after]


class WhyDoYouThinkThat(MemoryWorld):
    def test_the_saved_preference_is_shown_with_its_date_and_the_message_it_came_from(self):
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        reply = self.say([user(ASK_INDENT), assistant(TABS_ANSWER), user(WHY)])
        today = time.localtime()
        self.assertIn(f"- {OWNER}: {TABS} (saved {today.tm_mday} {time.strftime('%B %Y', today)} from a chat, when you said: "
                      f'"{SAID_TABS}")', reply)
        self.assertNotIn("Lives in Leeds", reply)
        for choice in ('"forget that"', '"change that to ..."', '"just for this chat,"'):
            self.assertIn(choice, reply)
        self.assertEqual(self.agent_configs, [])

    def test_a_fact_from_a_memory_page_or_the_memory_tool_or_long_ago_says_so(self):
        control = module("memory_control")
        moment = time.time()
        self.assertTrue(control.source_words(self.config, {"time": moment, "source": "app"}).startswith("added or changed"))
        self.assertIn("by my memory tool", control.source_words(self.config, {"time": moment, "source": "tool"}))
        self.assertIn("eight days", control.source_words(self.config, None))

    def test_a_why_about_reasoning_that_no_saved_fact_backs_goes_to_the_model(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})
        self.answer = "Because the loop never ends."
        self.say([user("is this loop right?"), assistant("I think the loop never ends."), user(WHY)])
        self.assertEqual(len(self.agent_configs), 1)

    def test_a_plain_why_is_a_question_about_the_reasoning_even_when_a_fact_shares_words(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [PYTHON]}]})
        self.answer = "Because it ships with what the script needs."
        for asked in ("why do you think that?", "how do you know that?", "where did you get that from?"):
            with self.subTest(asked=asked):
                self.say([user("Which language for this script?"), assistant(PYTHON_ANSWER), user(asked)])
        self.assertEqual(len(self.agent_configs), 3)
        reply = self.say([user("Which language for this script?"), assistant(PYTHON_ANSWER), user("is that from your memory?")])
        self.assertIn(PYTHON, reply)

    def test_a_memory_store_that_is_down_is_said_and_nothing_is_claimed(self):
        self.memory.fail_on = "read_graph"
        reply = self.say([user(ASK_INDENT), assistant(TABS_ANSWER), user(WHY)])
        self.assertEqual(reply, module("memory_control").MEMORY_DOWN)


class CorrectingIt(MemoryWorld):
    def test_change_that_corrects_it_for_every_future_chat(self):
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        reply = self.say(self.explained(user("change that to: I prefer spaces in the Atlas project")))
        self.assertIn(SPACES, reply)
        self.assertIn(memory_facts.HISTORY_NOTE, reply)
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds", SPACES])
        self.assertEqual(memory_facts.learned_since(0), [f"{OWNER}: {SPACES}"])

    def test_change_that_when_several_facts_match_asks_which_and_changes_nothing(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS, "Robin prefer tabs in every project"]}]})
        reply = self.say(self.explained(user("change that to: I prefer spaces")))
        self.assertIn("2 saved facts", reply)
        self.assertIn(TABS, self.facts_of(OWNER))

    def test_just_for_this_chat_hides_it_here_only_and_saves_nothing(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})
        self.answer = "Spaces it is, for this chat."
        self.say(self.explained(user("just for this chat, I'm using spaces in the Atlas project")))
        here = self.context_of("indent Atlas tabs spaces")
        self.assertNotIn(TABS, here)
        self.assertIn("JUST FOR THIS CHAT", here)
        self.assertIn("I'm using spaces in the Atlas project", here)
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds", TABS])
        self.assertFalse(self.extraction_ran())
        self.say([user("Which indentation do I use for Atlas?")])
        self.assertIn(TABS, self.context_of("Which indentation do I use for Atlas?"))


class RemovingIt(MemoryWorld):
    def test_forget_that_takes_it_out_of_future_recall_and_says_what_stays(self):
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        reply = self.say(self.explained(user("forget that")))
        self.assertIn(f"- {OWNER}: {TABS}", reply)
        self.assertIn(memory_facts.HISTORY_NOTE, reply)
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds"])
        self.assertEqual(memory_facts.learned_since(0), [])

    def test_forget_that_without_a_why_before_it_is_not_taken_as_one(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})
        self.say([user(ASK_INDENT), assistant(TABS_ANSWER), user("forget that")])
        self.assertIn(TABS, self.facts_of(OWNER))

    def test_a_fact_removed_or_changed_on_the_memory_page_leaves_the_weekly_recap(self):
        memory_edits.add(self.memory, {"entity": OWNER, "fact": "Has a bike"})
        memory_edits.add(self.memory, {"entity": OWNER, "fact": "Has a red car"})
        memory_edits.delete(self.memory, {"entity": OWNER, "fact": "Has a bike"})
        memory_edits.edit(self.memory, {"entity": OWNER, "old": "Has a red car", "new": "Has a blue car"})
        self.assertEqual(memory_facts.learned_since(0), [f"{OWNER}: Has a blue car"])

    def test_a_name_removed_on_the_memory_page_takes_its_facts_out_of_the_recap(self):
        memory_edits.add(self.memory, {"entity": "Nova", "fact": "Robin's cat"})
        memory_edits.delete(self.memory, {"entity": "Nova"})
        self.assertEqual(memory_facts.learned_since(0), [])


class OneOffOrLasting(MemoryWorld):
    def extraction_saves(self, said):
        saved = []
        reply = {"message": {"content": json.dumps({"facts": [{"about": OWNER, "fact": "Wants answers in French"}]})}}
        with unittest.mock.patch.object(memory_facts.engine_guard, "wait_for_manual_rpc"), \
                unittest.mock.patch.object(memory_facts.connections, "http_json", return_value=reply):
            memory_facts.extract_memories({"model": MODEL}, said, "Bien sur.", save=saved.extend)
        return saved

    def test_temporary_or_this_chat_wording_before_an_i_clause_is_still_one_off(self):
        for said in ("For now I need short answers.", "This week I need a cheap dinner plan every night",
                     "Just for today I need you to be brief", "For this chat I wanted a formal tone",
                     "For this chat, I started using a new name"):
            with self.subTest(said=said):
                self.assertEqual(self.extraction_saves(said), [])

    def test_a_reason_after_a_temporary_instruction_does_not_make_it_lasting(self):
        for said in ("Keep answers short this week, I've got exams", "Be brief for now, I've got a meeting",
                     "Answer in French for now, I have had enough English today",
                     "Use metric units at the moment, we've got a visitor from Spain", "Skip the jokes for now, I lost my cat",
                     "Just for today I lost my voice, so be brief", "For now I've got a cold, so keep it short",
                     "For now, I changed my mind: answer in German", "I'm off sick this week, I've got flu"):
            with self.subTest(said=said):
                self.assertEqual(self.extraction_saves(said), [])

    def test_what_someone_is_now_after_at_the_moment_is_still_saved(self):
        self.assertEqual(len(self.extraction_saves("At the moment I'm a nurse at Leeds General, and I love it.")), 1)

    def test_from_now_on_with_the_every_chat_scope_after_a_comma_is_saved_and_said(self):
        self.answer = "Sure, Rob."
        control = module("memory_control")
        for said in ("From now on, in this chat and any other, call me Rob",
                     "From now on, in this chat or any other chat, call me Rob"):
            with self.subTest(said=said):
                self.assertEqual(self.say([user(said)]), f"Sure, Rob.\n\n{control.saved_note('Wants this from now on: call me Rob')}")

    def test_what_is_wanted_from_now_on_is_read_without_its_edges(self):
        control = module("memory_control")
        saved = "Wants this from now on: call me Rob"
        for said, fact in (("From now on: call me Rob!  \n", saved), ("hey arty, please from now on\n\n,\n call me Rob.", saved),
                           ("From now on call me Rob , in this chat or any other , ", saved), ("From now on, call me Rob?", ""),
                           ("From now on call me\n\nRob", "Wants this from now on: call me\n\nRob"), ("From now on.", ""), ("From now on, ", ""),
                           ("From now on, " + "a" * control.MOST_LASTING_CHARS, "Wants this from now on: " + "a" * control.MOST_LASTING_CHARS),
                           ("From now on, " + "a" * (control.MOST_LASTING_CHARS + 1), "")):
            with self.subTest(said=said[:60]):
                self.assertEqual(control.lasting_to_save(said), fact)

    def test_reading_what_is_wanted_grows_no_faster_than_the_text(self):
        control = module("memory_control")
        for name, read in (("saved", control.lasting_to_save), ("scoped", control.is_scoped_instruction)):
            for before, after in (("", "x"), ("from now on ", ""), ("from now on ", "?")):
                for piece in ("\n", " ", "\n ", ", ", ",", "a ", "a\n\n", "from now on ", "in this chat or any other "):
                    with self.subTest(name=name, before=before, after=after, piece=piece):
                        self.assertIsNone(growth.first_size_that_grows_too_fast(read, piece, before, after))

    def test_a_time_word_and_a_comma_before_what_happened_is_still_saved(self):
        for said in ("This week, I started a new job at Acme.", "This week, we moved to a flat in York"):
            with self.subTest(said=said):
                self.assertEqual(len(self.extraction_saves(said)), 1)

    def test_from_now_on_with_the_every_chat_scope_first_is_saved_and_said(self):
        self.answer = "Sure, Rob."
        reply = self.say([user("From now on in this chat and any other, call me Rob")])
        self.assertEqual(reply, f"Sure, Rob.\n\n{module('memory_control').saved_note('Wants this from now on: call me Rob')}")
        self.assertIn("Wants this from now on: call me Rob", self.facts_of(OWNER))

    def test_an_overheard_from_now_on_in_voice_mode_is_not_saved(self):
        voice = {"role": "system", "content": f"Speak briefly. {module('reply_rules').VOICE_MODE}"}
        with unittest.mock.patch.object(brain, "addressed_to_arty", return_value=False):
            reply = self.say([voice, user("From now on, you do the washing up after tea")])
        self.assertEqual(reply, module("reply_rules").NOT_FOR_ME)
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds"])

    def test_a_request_ending_in_an_assistant_message_saves_nothing_and_says_nothing(self):
        self.answer = "Sure."
        reply = self.say([user("From now on, I prefer short answers"), assistant("Sure")])
        self.assertEqual(reply, "Sure.")
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds"])

    def test_a_one_off_request_is_never_saved(self):
        for said in ("Just this once, answer in French", "Answer in French for now", "for this chat, answer in French",
                     "Answer in French, only in this chat", "answer in French just for today", "I'm vegan this week",
                     "At the moment I'm working from the old laptop"):
            with self.subTest(said=said):
                self.assertEqual(self.extraction_saves(said), [])
        self.assertIsNone(memory_facts.remember_reply("Remember that I want short answers, just for this chat"))
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds"])

    def test_a_lasting_fact_with_time_words_inside_it_is_still_saved(self):
        for said in ("This week I started a new job at Acme.", "My wife's birthday is 3 May, don't forget it this time",
                     "I'm a nurse, help me write a post for the message board",
                     "I started at Acme this time last year and still love it",
                     "remember that my sister lives in Oslo, for the conversation with mum later"):
            with self.subTest(said=said):
                self.assertEqual(len(self.extraction_saves(said)), 1)

    def test_an_explicit_remember_is_saved_whatever_time_words_it_has(self):
        self.assertIsNotNone(memory_facts.remember_reply("Remember that my wife's birthday is 3 May, don't forget it this time"))
        self.assertIsNotNone(memory_facts.remember_reply("Remember that I want short answers this time"))
        self.assertEqual(len(self.facts_of(OWNER)), 3)

    def test_a_lasting_preference_still_goes_to_the_extraction(self):
        self.assertEqual(len(self.extraction_saves("I'd like answers in French")), 1)

    def test_from_now_on_is_saved_as_lasting_and_the_reply_says_what_was_saved(self):
        self.answer = "Sure."
        control = module("memory_control")
        self.assertEqual(self.say([user("From now on, I prefer short answers")]),
                         f"Sure.\n\n{control.saved_note('Robin prefer short answers')}")
        self.assertEqual(self.say([user("from now on, answer in British English.")]),
                         f"Sure.\n\n{control.saved_note('Wants this from now on: answer in British English')}")
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds", "Robin prefer short answers",
                                                "Wants this from now on: answer in British English"])
        self.assertFalse(self.extraction_ran())

    def test_from_now_on_in_this_chat_or_any_other_is_lasting(self):
        self.answer = "Sure."
        control = module("memory_control")
        for said in ("From now on, don't use emojis in this chat or any other.",
                     "From now on, keep answers short in this conversation and every other one"):
            with self.subTest(said=said):
                self.assertTrue(self.say([user(said)]).startswith(f"Sure.\n\n{control.SAVED_FOR_EVERY_CHAT.split('{')[0]}"))
        self.assertEqual(len(self.facts_of(OWNER)), 3)

    def test_the_saved_note_comes_on_a_reply_that_skipped_the_model(self):
        control = module("memory_control")
        self.looked_up = ([], "", "It's 5pm.")
        reply = self.say([user("From now on, I prefer short answers")])
        self.assertEqual(reply, f"It's 5pm.\n\n{control.saved_note('Robin prefer short answers')}")

    def test_an_app_sending_its_tool_results_back_does_not_save_it_again(self):
        self.answer = "Sure."
        said = "From now on, I prefer short answers"
        self.say([user(said)])
        reply = self.say([user(said), assistant("Checking."), {"role": "tool", "content": "done"}])
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds", "Robin prefer short answers"])
        self.assertEqual(len(memory_facts.learned_since(0)), 1)
        self.assertTrue(reply.endswith(module("memory_control").saved_note("Robin prefer short answers")))

    def test_from_now_on_for_one_file_or_thread_stays_in_that_chat(self):
        self.answer = "Sure."
        for said in ("From now on use spaces in this file", "going forward, answer in French in this thread",
                     "from now on, reply in bullet points for this document"):
            with self.subTest(said=said):
                self.assertEqual(self.say([user(said)]), "Sure.")
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds"])
        self.assertFalse(self.extraction_ran())

    def test_a_one_off_turn_is_answered_but_not_extracted_or_saved(self):
        self.answer = "Bien sur."
        self.say([user("Just this once, answer in French")])
        self.say([user("from now on, just this once, answer in French")])
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds"])
        self.assertEqual(len(self.agent_configs), 2)
        self.assertFalse(self.extraction_ran())


class APreferenceChangesMidwayThroughAProject(MemoryWorld):
    def test_the_change_reaches_a_fresh_chat_on_another_device_and_the_old_one_stays_out(self):
        laptop = [user(SAID_TABS)]
        laptop.append(assistant(self.say(laptop)))
        self.assertEqual(self.facts_of(OWNER), ["Lives in Leeds", TABS])
        self.answer = TABS_ANSWER
        laptop += [user(ASK_INDENT)]
        laptop.append(assistant(self.say(laptop)))
        self.assertIn(TABS, self.context_of(ASK_INDENT))
        laptop += [user(WHY)]
        why = self.say(laptop)
        self.assertIn(f'when you said: "{SAID_TABS}"', why)
        laptop += [assistant(why), user("change that to: I prefer spaces in the Atlas project")]
        self.a_minute_passes()
        self.say(laptop)
        self.answer = "Spaces."
        phone_question = "Which indentation do I use for the Atlas tests?"
        self.say([user(phone_question)], client="phone")
        fresh = self.context_of(phone_question)
        self.assertIn(SPACES, fresh)
        self.assertNotIn("tabs", fresh.lower())
        self.assertNotIn("tabs", archive.recent_exchanges(self.config).lower())
        self.assertEqual(archive.recall(self.config, SAID_TABS), f"No past conversations mention: {SAID_TABS}")
        self.assertEqual(memory_facts.learned_since(0), [f"{OWNER}: {SPACES}"])
        history = [record["user"] for record in archive.archive_records(self.config)]
        self.assertIn(SAID_TABS, history)


class ForgottenFactsStayOutOfRetrieval(MemoryWorld):
    def forget_tabs(self):
        return memory_facts.forget_reply("forget that I prefer tabs in the Atlas project")

    def test_the_recall_tool_and_recent_exchanges_leave_out_the_source_message(self):
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        archive.archive_turn(self.config, "What's the weather?", "Dry and mild.", [])
        self.forget_tabs()
        self.assertIn("weather", archive.recent_exchanges(self.config))
        self.assertIn("No past conversations mention", archive.recall(self.config, "prefer tabs Atlas"))
        recent = archive.recent_exchanges(self.config)
        self.assertNotIn("tabs", recent.lower())
        self.assertNotIn("forget", recent.lower())

    def test_a_later_reply_that_repeated_the_fact_is_left_out_of_search_and_both_recaps(self):
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        archive.archive_turn(self.config, ASK_INDENT, TABS_ANSWER, [])
        archive.archive_turn(self.config, "What's the weather?", "Dry and mild.", [])
        self.forget_tabs()
        self.assertEqual(archive.recall(self.config, "tabs"), "No past conversations mention: tabs")
        self.assertNotIn("tabs", archive.recent_exchanges(self.config).lower())
        asked, _ = weekly_recap.asked_this_week(self.config, time.time() - 3600)
        self.assertEqual([line.split(": ", 1)[1] for line in asked], ["What's the weather?"])
        prompts = []
        with unittest.mock.patch.object(shortcuts, "complete_text", side_effect=lambda prompt: prompts.append(prompt) or "- weather"):
            shortcuts.recap_conversations(self.config, "what did we talk about today?")
        self.assertIn("weather", prompts[0])
        self.assertNotIn("tabs", prompts[0].lower())

    def model_deletes(self, fact, result, changes=None, about=OWNER):
        with unittest.mock.patch.object(connections.hub, "call", return_value=result) as hub:
            answer = agent_loop.call_hub_tool(recall_left_out.FORGET_TOOL,
                                              {"deletions": [{"entityName": about, "observations": [fact]}]}, changes)
        hub.assert_called_once()
        return answer

    def model_adds(self, fact, changes, about=OWNER, result="Observations added"):
        if not connections.is_tool_failure(result):
            self.memory("add_observations", {"observations": [{"entityName": about, "contents": [fact]}]})
        with unittest.mock.patch.object(connections.hub, "call", return_value=result):
            agent_loop.call_hub_tool(recall_left_out.ADD_TOOL, {"observations": [{"entityName": about, "contents": [fact]}]},
                                     changes=changes)

    def curry_chat_about_a_nut_allergy(self):
        archive.archive_turn(self.config, CURRY, "It has cashews, so skip it.", [])

    def curry_chat_is_found(self):
        return "cashews" in archive.recall(self.config, "curry")

    def signatures_stored(self):
        return json.loads(recall_left_out.left_out_file().read_text()).get("facts")

    def later_chats_about_leeds_general(self):
        archive.archive_turn(self.config, "Any tips for my first night shift at Leeds General? I work 12 hours.",
                             "Bring snacks and take your breaks.", [])
        archive.archive_turn(self.config, "What should I wear to work tomorrow?", "As a senior nurse at Leeds General, your uniform.", [])

    def test_the_model_swapping_a_fact_for_a_close_new_one_in_one_round_is_a_correction(self):
        nurse, senior = "Works at Leeds General as a nurse", "Works at Leeds General as a senior nurse"
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [nurse]}]})
        with memory_facts.changes_in_turn() as changes:
            self.model_deletes(nurse, "Observations deleted successfully", changes=changes)
            self.model_adds(senior, changes)
        self.later_chats_about_leeds_general()
        recent = archive.recent_exchanges(self.config)
        self.assertIn("night shift", recent)
        self.assertIn("your uniform", recent)
        self.assertEqual(json.loads(recall_left_out.left_out_file().read_text()).get("facts"), [])

    def test_the_model_deleting_a_fact_after_adding_its_replacement_in_the_turn_is_a_correction(self):
        nurse, senior = "Works at Leeds General as a nurse", "Works at Leeds General as a senior nurse"
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [nurse]}]})
        with memory_facts.changes_in_turn() as changes:
            self.model_adds(senior, changes)
            self.model_deletes(nurse, "Observations deleted successfully", changes=changes)
        self.later_chats_about_leeds_general()
        self.assertEqual(len(archive.recall_records(self.config, "Leeds General", 5, recall_left_out.left_out())), 2)

    def test_a_replacement_added_just_after_the_delete_ran_takes_the_forget_back(self):
        nurse, senior = "Works at Leeds General as a nurse", "Works at Leeds General as a senior nurse"
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [nurse]}]})
        with memory_facts.changes_in_turn() as changes:
            self.model_deletes(nurse, "Observations deleted successfully", changes=changes)
            self.assertEqual(len(self.signatures_stored()), 1)
            self.model_adds(senior, changes)
        self.assertEqual(self.signatures_stored(), [])
        self.later_chats_about_leeds_general()
        self.assertIn("your uniform", archive.recent_exchanges(self.config))

    def test_a_replacement_added_after_the_window_leaves_the_forget_alone(self):
        nurse, senior = "Works at Leeds General as a nurse", "Works at Leeds General as a senior nurse"
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [nurse]}]})
        with memory_facts.changes_in_turn() as changes:
            self.model_deletes(nurse, "Observations deleted successfully", changes=changes)
            changes.forgotten[:] = [entry._replace(moment=entry.moment - changes.pairing_seconds - 1) for entry in changes.forgotten]
            self.model_adds(senior, changes)
        self.assertEqual(len(self.signatures_stored()), 1)

    def test_a_model_forget_is_never_a_correction_because_a_similar_fact_is_already_saved(self):
        for kept, gone, said in (("Loves nut roast", "Has a nut allergy", "Does this curry set off my nut allergy?"),
                                 ("Lives near Leeds General", "Works at Leeds General as a nurse",
                                  "Long shift today, I work as a nurse at Leeds General and my feet hurt")):
            with self.subTest(gone=gone):
                self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [kept, gone]}]})
                archive.archive_turn(self.config, said, "Take care.", [])
                with memory_facts.changes_in_turn() as changes:
                    self.model_deletes(gone, "Observations deleted successfully", changes=changes)
                self.assertNotIn(said, archive.recall(self.config, said.split()[2]))

    def test_an_add_in_the_same_round_that_is_not_a_new_version_leaves_a_forget(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [ALLERGY]}]})
        with memory_facts.changes_in_turn() as changes:
            self.model_deletes(ALLERGY, "Observations deleted successfully", changes=changes)
            self.model_adds("Loves nut roast", changes)
        self.assertEqual(len(self.signatures_stored()), 1)

    def test_a_late_correction_takes_back_only_its_own_forget_and_never_an_earlier_one(self):
        self.memory("create_entities", {"entities": [{"name": "Sam", "entityType": "person", "observations": [ALLERGY]}]})
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [ALLERGY]}]})
        self.curry_chat_about_a_nut_allergy()
        memory_edits.delete(self.memory, {"entity": OWNER, "fact": ALLERGY})
        self.assertFalse(self.curry_chat_is_found())
        with memory_facts.changes_in_turn() as changes:
            self.model_deletes(ALLERGY, "Observations deleted successfully", changes=changes, about="Sam")
            self.assertEqual(len(self.signatures_stored()), 2)
            self.model_adds(SEVERE_ALLERGY, changes, about="Sam")
        self.assertEqual(len(self.signatures_stored()), 1)
        self.assertFalse(self.curry_chat_is_found())

    def test_the_model_deleting_a_whole_name_forgets_its_facts_everywhere(self):
        said, fact = "My ex Sam lives in Hull with Jo now", "Lives in Hull with Jo"
        self.memory("create_entities", {"entities": [{"name": "Sam", "entityType": "person", "observations": []}]})
        self.saved_from_a_chat(said, "Sam", fact)
        archive.archive_turn(self.config, "What's the weather?", "Dry and mild.", [])
        with unittest.mock.patch.object(connections.hub, "call", return_value="Entities deleted successfully") as hub:
            agent_loop.call_hub_tool("memory__delete_entities", {"entityNames": ["Sam"]}, changes=memory_facts.ModelChanges())
        hub.assert_called_once()
        archive.archive_turn(self.config, "Forget everything about Sam, we've split up", "Done, I've forgotten Sam.",
                             ["memory__delete_entities"])
        recent = archive.recent_exchanges(self.config)
        self.assertIn("weather", recent)
        self.assertNotIn("Hull", recent)
        self.assertNotIn("split up", recent)
        self.assertNotIn(said, archive.recall(self.config, "Hull Jo"))
        self.assertNotIn(f"Sam: {fact}", memory_facts.learned_since(0))
        self.assertEqual(len(self.signatures_stored()), 1)

    def test_a_model_forget_turned_into_a_note_about_the_fact_is_still_a_forget(self):
        for note in ("Asked me not to bring up the nut allergy", "No longer has a nut allergy",
                     "Nut allergy details forgotten on request", "Doesn't want the nut allergy mentioned"):
            with self.subTest(note=note):
                self.assertFalse(memory_facts.is_new_version((OWNER, ALLERGY), (OWNER, note)))
        self.assertTrue(memory_facts.is_new_version((OWNER, ALLERGY), (OWNER, SEVERE_ALLERGY)))
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [ALLERGY]}]})
        self.curry_chat_about_a_nut_allergy()
        with memory_facts.changes_in_turn() as changes:
            self.model_adds("Asked me not to bring up the nut allergy", changes)
            self.model_deletes(ALLERGY, "Observations deleted successfully", changes=changes)
        self.assertEqual(len(self.signatures_stored()), 1)
        self.assertFalse(self.curry_chat_is_found())

    def test_a_turn_that_fails_after_a_partly_applied_model_delete_still_sends_the_warning(self):
        self.use_settings({"RECALL_KEY_FILE": str(recall_left_out.key_file().parent)})
        recall_left_out.key_file().mkdir(parents=True)
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})

        def failing_agent(config, state, run=None):
            self.model_deletes(TABS, "Observations deleted successfully")
            raise RuntimeError("the main model stopped answering")
        self.run_agent = failing_agent
        with unittest.mock.patch.object(memory_facts.notify, "send") as sent, self.assertLogs("brain", "ERROR"), \
                self.assertRaisesRegex(RuntimeError, "stopped answering"):
            self.say([user("Please drop the note about my indentation preference")])
        sent.assert_called_once()
        self.assertEqual(sent.call_args.args[0], memory_facts.PARTLY_FORGOTTEN_TITLE)
        self.assertIn(memory_facts.PARTLY_FORGOTTEN, sent.call_args.args[1])

    def test_a_same_round_add_that_failed_leaves_the_delete_a_forget(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [ALLERGY]}]})
        self.curry_chat_about_a_nut_allergy()
        deletes = {"deletions": [{"entityName": OWNER, "observations": [ALLERGY]}]}
        adds = {"observations": [{"entityName": OWNER, "contents": [SEVERE_ALLERGY]}]}
        calls = [{"function": {"name": recall_left_out.FORGET_TOOL, "arguments": json.dumps(deletes)}},
                 {"function": {"name": recall_left_out.ADD_TOOL, "arguments": json.dumps(adds)}}]
        results = {recall_left_out.FORGET_TOOL: "Observations deleted successfully",
                   recall_left_out.ADD_TOOL: f"{connections.TOOL_ERROR}the memory store refused it"}
        turn = types.SimpleNamespace(config={"undo_window": False}, run=types.SimpleNamespace(background=False, task=None),
                                     context={}, recent_tools=(), allowed_sends=[], rules={}, approvals=False,
                                     chat_approved=None, messages=[], agreed_addresses=[], is_unproven=False, memory_changes=memory_facts.ModelChanges())
        with unittest.mock.patch.object(connections.hub, "call", side_effect=lambda name, arguments: results[name]):
            for call in calls:
                name = call["function"]["name"]
                agent_loop.run_hub_call(turn, call, calls, name, json.loads(call["function"]["arguments"]))
        self.assertEqual(len(self.signatures_stored()), 1)
        self.assertFalse(self.curry_chat_is_found())

    def test_a_model_delete_that_was_only_partly_applied_says_so_in_the_tool_result_and_the_reply(self):
        self.use_settings({"RECALL_KEY_FILE": str(recall_left_out.key_file().parent)})
        recall_left_out.key_file().mkdir(parents=True)
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})
        with memory_facts.changes_in_turn() as changes, self.assertLogs("brain", "ERROR"):
            result = self.model_deletes(TABS, "Observations deleted successfully", changes=changes)
            answer = memory_facts.with_warnings(changes, "Done, I've removed that.")
        self.assertIn(memory_facts.PARTLY_FORGOTTEN, result)
        self.assertEqual(answer, f"Done, I've removed that.\n\n{memory_facts.PARTLY_FORGOTTEN}")

    def test_a_chat_reply_ends_with_the_warning_of_a_model_delete_in_that_turn(self):
        self.use_settings({"RECALL_KEY_FILE": str(recall_left_out.key_file().parent)})
        recall_left_out.key_file().mkdir(parents=True)
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})

        def deleting_agent(config, state, run=None):
            self.model_deletes(TABS, "Observations deleted successfully")
            return {"status": "done", "answer": "I've removed that.", "tools_used": [recall_left_out.FORGET_TOOL], "raw": {}}
        self.run_agent = deleting_agent
        with self.assertLogs("brain", "ERROR"):
            reply = self.say([user("Please drop the note about my indentation preference")])
        self.assertEqual(reply, f"I've removed that.\n\n{memory_facts.PARTLY_FORGOTTEN}")

    def test_a_held_model_delete_that_ran_after_the_reply_sends_its_warning_as_an_update(self):
        self.use_settings({"RECALL_KEY_FILE": str(recall_left_out.key_file().parent)})
        recall_left_out.key_file().mkdir(parents=True)
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})
        with memory_facts.changes_in_turn() as changes:
            pass
        with unittest.mock.patch.object(memory_facts.notify, "send") as sent, self.assertLogs("brain", "ERROR"):
            self.model_deletes(TABS, "Observations deleted successfully", changes=changes)
        sent.assert_called_once()
        self.assertIn(memory_facts.PARTLY_FORGOTTEN, sent.call_args.args[1])

    def test_a_fact_the_model_forgot_with_its_memory_tool_is_left_out_too(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})
        archive.archive_turn(self.config, ASK_INDENT, TABS_ANSWER, [])
        self.model_deletes(TABS, "Observations deleted successfully")
        self.assertEqual(archive.recall(self.config, "tabs"), "No past conversations mention: tabs")

    def test_a_model_delete_that_failed_or_named_no_stored_fact_hides_nothing(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})
        archive.archive_turn(self.config, ASK_INDENT, TABS_ANSWER, [])
        self.model_deletes(TABS, f"{connections.TOOL_UNAVAILABLE}memory store down")
        self.model_deletes("Robin prefer tabs in every Atlas project file", "Observations deleted successfully")
        self.assertIn(TABS_ANSWER, archive.recall(self.config, "tabs"))
        self.assertIn(TABS_ANSWER, archive.recent_exchanges(self.config))

    def test_correcting_a_fact_keeps_later_chats_about_the_corrected_fact(self):
        nurse, senior = "Works at Leeds General as a nurse", "Works at Leeds General as a senior nurse"
        memory_edits.add(self.memory, {"entity": OWNER, "fact": nurse})
        archive.archive_turn(self.config, "Where do I work again?", "At Leeds General, as a nurse.", [])
        self.a_minute_passes()
        memory_edits.edit(self.memory, {"entity": OWNER, "old": nurse, "new": senior})
        archive.archive_turn(self.config, "Any tips for my first night shift at Leeds General? I work 12 hours.",
                             "Bring snacks and take your breaks.", [])
        archive.archive_turn(self.config, "What should I wear to work tomorrow?", "As a senior nurse at Leeds General, your uniform.", [])
        recent = archive.recent_exchanges(self.config)
        self.assertIn("night shift", recent)
        self.assertIn("your uniform", recent)
        self.assertNotIn("Where do I work again?", recent)
        self.assertEqual(len(archive.recall_records(self.config, "Leeds General", 5, recall_left_out.left_out())), 3)
        self.assertEqual(json.loads(recall_left_out.left_out_file().read_text()).get("facts"), [])

    def test_a_forgotten_fact_with_no_source_message_takes_earlier_background_with_it(self):
        archive.archive_turn(self.config, "I'm allergic to nuts, so no satay please", "Noted: no satay, no nuts.", [])
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": ["Has a nut allergy"]}]})
        self.a_minute_passes()
        memory_edits.delete(self.memory, {"entity": OWNER, "fact": "Has a nut allergy"})
        archive.archive_turn(self.config, "What's the weather?", "Dry and mild.", [])
        recent = archive.recent_exchanges(self.config)
        self.assertNotIn("allergic", recent)
        self.assertIn("weather", recent)

    def test_the_cut_off_compares_moments_in_utc(self):
        cutoff = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
        left = recall_left_out.LeftOut(recent_cutoff=cutoff)
        self.assertTrue(recall_left_out.is_from_before_a_forget({"time": "2026-12-09T14:00:00+05:00"}, left))
        self.assertFalse(recall_left_out.is_from_before_a_forget({"time": "2026-12-09T09:30:00-01:00"}, left))
        local_after = cutoff.astimezone().replace(tzinfo=None) + timedelta(minutes=1)
        self.assertFalse(recall_left_out.is_from_before_a_forget({"time": local_after.isoformat(timespec="seconds")}, left))

    def test_a_two_word_fact_hides_only_a_sentence_that_says_both_words(self):
        memory_edits.add(self.memory, {"entity": "Sam", "fact": "Sam's birthday is 3 May"})
        memory_edits.delete(self.memory, {"entity": "Sam", "fact": "Sam's birthday is 3 May"})
        archive.archive_turn(self.config, "What should I get mum for her birthday? She may like a scarf.", "A wool one.", [])
        archive.archive_turn(self.config, "Is Sam's birthday in May?", "I don't know.", [])
        found = archive.recall(self.config, "birthday")
        self.assertIn("scarf", found)
        self.assertNotIn("Is Sam's birthday", found)

    def test_a_fact_of_one_word_after_the_name_hides_no_other_chat(self):
        memory_edits.add(self.memory, {"entity": "Sam", "fact": "Sam is my brother"})
        memory_edits.delete(self.memory, {"entity": "Sam", "fact": "Sam is my brother"})
        archive.archive_turn(self.config, "Should I get my brother a book for Christmas?", "A cookbook would suit him.", [])
        self.assertIn("cookbook", archive.recall(self.config, "brother book"))

    def test_recall_checks_forgotten_facts_only_for_turns_that_match_the_search(self):
        for number in range(40):
            archive.archive_turn(self.config, f"Question {number} about the garden shed", "An answer.", [])
        archive.archive_turn(self.config, "Where is the bicycle pump?", "In the hall cupboard.", [])
        checked = unittest.mock.Mock(side_effect=recall_left_out.is_forgotten)
        with unittest.mock.patch.object(recall_left_out, "is_forgotten", checked):
            archive.recall(self.config, "bicycle pump")
        self.assertEqual(checked.call_count, 1)

    def test_the_left_out_words_are_keyed_with_a_private_secret(self):
        memory_facts.note_learned(OWNER, TABS)
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})
        with self.assertLogs("brain", "INFO") as logged:
            self.forget_tabs()
        key_file = recall_left_out.key_file()
        self.assertEqual(key_file.stat().st_mode & 0o777, 0o600)
        key = key_file.read_text().strip()
        self.assertNotIn(key, "\n".join(logged.output))
        stored = {mark for signature in json.loads(recall_left_out.left_out_file().read_text())["facts"] for mark in signature}
        plain = {hashlib.sha256(word.encode()).hexdigest()[:recall_left_out.WORD_MARK_CHARS] for word in ("prefer", "tab", "atlas")}
        self.assertTrue(stored)
        self.assertFalse(stored & plain)

    def test_a_forget_without_a_usable_key_still_leaves_out_its_source_and_says_so(self):
        blocker = recall_left_out.left_out_file().parent / "not-a-folder"
        blocker.parent.mkdir(parents=True, exist_ok=True)
        blocker.write_text("")
        self.use_settings({"RECALL_KEY_FILE": str(blocker / "recall.key")})
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        archive.archive_turn(self.config, "What's the weather?", "Dry and mild.", [])
        with self.assertLogs("brain", "ERROR"):
            reply = self.forget_tabs()
        self.assertNotIn("Done", reply)
        self.assertIn(memory_facts.PARTLY_FORGOTTEN, reply)
        state = json.loads(recall_left_out.left_out_file().read_text())
        self.assertEqual(state["marks"], [recall_left_out.message_mark(SAID_TABS)])
        self.assertIn("recent_cutoff", state)
        self.assertIn("No past conversations mention", archive.recall(self.config, "prefer tabs Atlas"))

    def test_an_empty_key_file_is_unreadable_and_is_not_replaced(self):
        recall_left_out.key_file().parent.mkdir(parents=True)
        recall_left_out.key_file().write_text("")
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        with self.assertLogs("brain", "ERROR"):
            self.assertIn(memory_facts.PARTLY_FORGOTTEN, self.forget_tabs())
        self.assertEqual(recall_left_out.key_file().read_text(), "")
        self.assertEqual(json.loads(recall_left_out.left_out_file().read_text())["marks"], [recall_left_out.message_mark(SAID_TABS)])

    def test_a_page_delete_that_was_only_partly_applied_warns(self):
        self.use_settings({"RECALL_KEY_FILE": str(recall_left_out.key_file().parent)})
        recall_left_out.key_file().mkdir(parents=True)
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [TABS]}]})
        with self.assertLogs("brain", "ERROR"):
            answer = memory_edits.delete(self.memory, {"entity": OWNER, "fact": TABS})
        self.assertEqual(answer["warning"], memory_facts.PARTLY_FORGOTTEN)

    def test_two_brains_making_the_key_at_once_get_the_same_whole_key(self):
        made = recall_left_out.secrets.token_hex
        slow = unittest.mock.Mock(side_effect=lambda size: time.sleep(0.2) or made(size))
        keys, failures = [], []

        def make():
            try:
                keys.append(recall_left_out.created_key())
            except Exception as error:
                failures.append(error)
        with unittest.mock.patch.object(recall_left_out.secrets, "token_hex", slow):
            makers = [threading.Thread(target=make) for _ in range(4)]
            for maker in makers:
                maker.start()
            for maker in makers:
                maker.join()
        self.assertEqual(failures, [])
        self.assertEqual(len(set(keys)), 1)
        self.assertEqual(len(keys[0]), recall_left_out.KEY_BYTES * 2)
        self.assertEqual([path.name for path in recall_left_out.key_file().parent.iterdir()], [recall_left_out.key_file().name])

    def test_reading_what_is_left_out_never_makes_a_key(self):
        recall_left_out.left_out_file().parent.mkdir(parents=True, exist_ok=True)
        recall_left_out.left_out_file().write_text(json.dumps({"marks": [], "facts": [["0123456789abcdef"] * 3], "key_check": "x"}))
        with self.assertLogs("brain", "ERROR"):
            left = recall_left_out.left_out()
        self.assertFalse(recall_left_out.key_file().exists())
        self.assertFalse(left.unreadable)
        self.assertEqual(left.facts, ())

    def test_a_missing_key_at_forget_time_keeps_the_older_signatures_and_makes_no_key(self):
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        archive.archive_turn(self.config, ASK_INDENT, TABS_ANSWER, [])
        self.forget_tabs()
        before = self.signatures_stored()
        key = recall_left_out.key_file().read_text()
        recall_left_out.key_file().unlink()
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": ["Keeps bees at the allotment"]}]})
        with self.assertLogs("brain", "ERROR"):
            reply = memory_facts.forget_reply("forget that I keep bees at the allotment")
        self.assertIn(memory_facts.PARTLY_FORGOTTEN, reply)
        self.assertIn(memory_facts.OLDER_UNCHECKED, reply)
        self.assertFalse(recall_left_out.key_file().exists())
        state = json.loads(recall_left_out.left_out_file().read_text())
        self.assertEqual(state["facts"], before)
        self.assertIn("unverifiable_since", state)
        recall_left_out.key_file().write_text(key)
        self.assertEqual(archive.recall(self.config, "tabs"), "No past conversations mention: tabs")

    def test_a_replaced_key_skips_older_words_keeps_sources_and_says_so_on_the_next_forget(self):
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        archive.archive_turn(self.config, ASK_INDENT, TABS_ANSWER, [])
        archive.archive_turn(self.config, "What's the weather?", "Dry and mild.", [])
        self.forget_tabs()
        recall_left_out.key_file().write_text("another install's key")
        with self.assertLogs("brain", "ERROR") as logged:
            recall_left_out.left_out()
            recall_left_out.left_out()
        self.assertEqual(len(logged.output), 1)
        self.assertIn("Dry and mild", archive.recall(self.config, "weather"))
        self.assertIn(TABS_ANSWER, archive.recall(self.config, "tabs"))
        self.assertNotIn(SAID_TABS, archive.recall(self.config, "prefer tabs Atlas"))
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": ["Keeps bees at the allotment"]}]})
        self.a_minute_passes()
        with self.assertLogs("brain", "ERROR"):
            reply = memory_facts.forget_reply("forget that I keep bees at the allotment")
        self.assertIn(memory_facts.OLDER_UNCHECKED, reply)
        self.assertNotIn(TABS_ANSWER, archive.recent_exchanges(self.config))
        state = json.loads(recall_left_out.left_out_file().read_text())
        self.assertEqual(len(state["facts"]), 1)
        self.assertIn("unverifiable_since", state)

    def test_recent_exchanges_stop_at_the_cut_off_and_check_it_first(self):
        for number in range(30):
            archive.archive_turn(self.config, f"Question {number} about the garden shed", "An answer.", [])
        self.a_minute_passes()
        recall_left_out.leave_out([], cut_recent=True)
        archive.archive_turn(self.config, "Where is the bicycle pump?", "In the hall cupboard.", [])
        checked = unittest.mock.Mock(side_effect=archive.is_left_out_of_recent)
        with unittest.mock.patch.object(archive, "is_left_out_of_recent", checked):
            recent = archive.recent_exchanges(self.config)
        self.assertIn("bicycle pump", recent)
        self.assertNotIn("garden shed", recent)
        self.assertEqual(checked.call_count, 1)

    def test_forgetting_one_fact_keeps_unrelated_earlier_context(self):
        Path(self.config["conversations_dir"]).mkdir(parents=True)
        Path(self.config["conversations_dir"]).joinpath("pre.jsonl").write_text(json.dumps(
            {"time": (datetime.now() - timedelta(hours=1)).isoformat(timespec="seconds"), "user": "Book the dentist",
             "assistant": "Booked for Friday.", "tools": []}) + "\n")
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        self.forget_tabs()
        self.assertIn("dentist", archive.recent_exchanges(self.config))

    def test_a_fact_learned_from_a_short_yes_does_not_hide_every_yes(self):
        self.saved_from_a_chat("yes", OWNER, "Has a season ticket")
        memory_facts.forget_reply("forget that I have a season ticket")
        archive.archive_turn(self.config, "yes", "Great, booking the table.", [])
        self.assertIn("booking the table", archive.recent_exchanges(self.config))

    def test_an_unreadable_left_out_file_leaves_everything_out_and_is_not_overwritten(self):
        archive.archive_turn(self.config, "What's the weather?", "Dry and mild.", [])
        recall_left_out.left_out_file().write_text("{not json", encoding="utf-8")
        with self.assertLogs("brain", "ERROR"):
            self.assertEqual(archive.recent_exchanges(self.config), "")
        with self.assertLogs("brain", "ERROR"):
            self.assertIn("No past conversations mention", archive.recall(self.config, "weather"))
        with self.assertLogs("brain", "ERROR"):
            recall_left_out.leave_out(["0123456789abcdef0123456789abcdef"])
        self.assertEqual(recall_left_out.left_out_file().read_text(encoding="utf-8"), "{not json")

    def test_the_history_api_still_lists_every_message(self):
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        self.forget_tabs()
        self.assertEqual(len(archive.recall_records(self.config, "prefer tabs Atlas")), 1)

    def test_a_forget_that_finds_nothing_leaves_the_background_alone(self):
        archive.archive_turn(self.config, "What's the weather?", "Dry and mild.", [])
        memory_facts.forget_recent(self.memory, 10)
        self.assertIn("weather", archive.recent_exchanges(self.config))


class TheRoomKey(Server):
    def setUp(self):
        super().setUp()
        self.memory = FakeMemory(SAVED)
        for patch in (unittest.mock.patch.object(brain, "memory_hub", self.memory),
                      unittest.mock.patch.object(api_keys, "ROOM_KEY", ROOM_SECRET),
                      unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({ROOM_HOST})),
                      unittest.mock.patch.object(brain, "room_gate", room.Gate())):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_room_key_can_neither_read_nor_change_memory(self):
        as_room = {"Authorization": f"Bearer {ROOM_SECRET}"}
        for method, path, body in (("GET", "/v1/memory", None), ("GET", "/v1/memory/facts", None),
                                   ("POST", "/v1/memory/delete", {"entity": OWNER}),
                                   ("POST", "/v1/memory/forget-recent", {"minutes": 5})):
            with self.subTest(path=path):
                self.assertEqual(self.request(method, path, body=body, headers=as_room, authorised=False)[0], 403)
        self.assertEqual(self.memory.calls, [])


class WhatStaysInChatHistory(MemoryWorld):
    def test_every_way_of_forgetting_says_plainly_what_stays(self):
        note = memory_facts.HISTORY_NOTE
        self.assertIn("chat history still has what you said", note)
        self.saved_from_a_chat(SAID_TABS, OWNER, TABS)
        self.assertTrue(memory_facts.forget_reply("forget that I prefer tabs in the Atlas project").endswith(note))
        memory_facts.note_learned(OWNER, "Has a bike")
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": ["Has a bike"]}]})
        self.assertTrue(memory_facts.forget_reply("forget the last 10 minutes").endswith(note))

    def test_the_docs_explain_it(self):
        using = (DOCS / "using-arty.md").read_text().lower()
        for needle in ("why do you think that about me?", "change that to", "just for this chat", "from now on",
                       "what stays in chat history", "recall-left-out.key", "or any other", "correcting a fact",
                       "says the fact in other words", "if the key is missing or replaced", "within the undo window", "instead of \"done\""):
            self.assertIn(needle, using)

FORGET_NOTES = (
    "Asked me not to bring up the nut allergy", "No longer has a nut allergy", "Nut allergy details forgotten on request",
    "Doesn't want the nut allergy mentioned", "Nut allergy: removed from memory", "Nut allergy info deleted by user",
    "Wants the nut allergy kept private", "Has a nut allergy (do not discuss)", "Has a nut allergy, keep this private",
    "Prefers to keep the nut allergy private", "Cannot recall the nut allergy", "Nut allergy: dont bring it up",
    "Nut allergy (outdated, removed)", "Previously had a nut allergy, now erased", "Nut allergy no longer stored",
    "Told me to drop the nut allergy", "Nut allergy: cant discuss it", "Please remove the nut allergy",
    "Delete the nut allergy from memory", "Erase the nut allergy", "Private: nut allergy",
)
CORRECTIONS = (
    ("Drinks coffee", "Drinks coffee but never after 3pm"),
    ("Drinks coffee every morning", "Drinks coffee every morning, not tea"),
    ("Is vegetarian", "Is vegetarian, not vegan"),
    ("Birthday is on 3 May", "Birthday is on 3 May, not 5 May"),
    ("Allergic to peanuts", "Allergic to peanuts but not tree nuts"),
    ("Has a dog called Max", "Has a dog called Max, a beagle, not a terrier"),
    ("Works at Arup in Leeds", "Works at Arup in Leeds, no longer in the York office"),
    ("Prefers tea", "Prefers tea and doesn't drink coffee"),
    ("Likes spicy food", "Likes spicy food but can't handle chillies"),
    ("Plays five-a-side on Thursdays", "Plays five-a-side on Thursdays, not Tuesdays any more"),
    ("Supports Leeds United", "Supports Leeds United and never misses a home game"),
    ("Runs 5k on Sundays", "Runs 5k on Sundays and asked for a training plan"),
    ("Has a nut allergy", "Has a nut allergy and mentioned it is severe"),
    ("Studies computing at Leeds", "Studies computing at Leeds, mentioned the course is part time"),
    ("Lives at 5 Baker Street", "Lives at No 5 Baker Street, flat 2"),
    ("Is learning Spanish", "Is learning Spanish, isn't fluent yet"),
    ("Works from home on Fridays", "Works from home on Fridays, doesn't go in to the office"),
    ("Drives a Golf", "Drives a Golf, no other car"),
    ("Takes sugar in tea", "Takes no sugar in tea"),
    ("Has two cats", "Has two cats, won't have dogs"),
    ("Takes the train to work", "Takes the train to work, longer route via York"),
    ("Goes to the gym on Mondays", "Goes to the gym on Mondays and Thursdays"),
    ("Has a sister called Ella", "Has a younger sister called Ella"),
    ("Lives in Leeds", "Lives in Leeds city centre"),
    ("Works at Leeds General as a nurse", "Works at Leeds General as a senior nurse"),
    ("Prefers Python for scripting", "Prefers Python 3 for scripting and data work"),
)
LEAST_KEPT_AS_CORRECTIONS = 10


class ModelDeletesThatCannotBeChecked(MemoryWorld):
    def hub_says(self, result):
        return unittest.mock.patch.object(connections.hub, "call", return_value=result)

    def saved_in_a_chat_about_sam(self):
        self.memory("create_entities", {"entities": [{"name": "Sam", "entityType": "person", "observations": []}]})
        self.saved_from_a_chat("My ex Sam lives in Hull with Jo now", "Sam", "Lives in Hull with Jo")

    def test_a_whole_name_deleted_while_the_memory_read_fails_still_warns(self):
        self.saved_in_a_chat_about_sam()
        self.patch(memory_facts, "memory_graph", lambda: None)
        with memory_facts.changes_in_turn() as changes, self.hub_says("Entities deleted successfully"):
            result = agent_loop.call_hub_tool("memory__delete_entities", {"entityNames": ["Sam"]}, changes=changes)
        self.assertIn(memory_facts.PARTLY_FORGOTTEN, result)
        self.assertIn(memory_facts.PARTLY_FORGOTTEN, changes.warnings)
        self.assertTrue(recall_left_out.left_out_file().exists())

    def test_facts_deleted_by_name_while_the_memory_read_fails_are_still_forgotten(self):
        self.saved_in_a_chat_about_sam()
        self.patch(memory_facts, "memory_graph", lambda: None)
        deletion = {"deletions": [{"entityName": "Sam", "observations": ["Lives in Hull with Jo"]}]}
        with memory_facts.changes_in_turn() as changes, self.hub_says("Observations deleted successfully"):
            result = agent_loop.call_hub_tool(recall_left_out.FORGET_TOOL, deletion, changes=changes)
        self.assertNotIn(memory_facts.PARTLY_FORGOTTEN, result)
        self.assertEqual(changes.warnings, [])
        self.assertEqual(memory_facts.learned_since(0), [])
        self.assertNotIn("lives in Hull", archive.recall(self.config, "Hull Jo"))
        self.assertEqual(len(json.loads(recall_left_out.left_out_file().read_text())["facts"]), 1)


class ABigDeleteDoesNotEvictEarlierForgets(MemoryWorld):
    BIG_NAME = "Boat"
    BIG_SIZE = 2500

    def test_two_and_a_half_thousand_facts_deleted_at_once_keep_the_earlier_forget_and_warn(self):
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [ALLERGY]}]})
        archive.archive_turn(self.config, CURRY, "It has cashews, so skip it.", [])
        memory_edits.delete(self.memory, {"entity": OWNER, "fact": ALLERGY})
        facts = [f"Logbook entry {number} mentions harbour tide {number * 7}" for number in range(self.BIG_SIZE)]
        self.memory("create_entities", {"entities": [{"name": self.BIG_NAME, "entityType": "boat", "observations": facts}]})
        with memory_facts.changes_in_turn() as changes, \
                unittest.mock.patch.object(connections.hub, "call", return_value="Entities deleted successfully"):
            result = agent_loop.call_hub_tool("memory__delete_entities", {"entityNames": [self.BIG_NAME]}, changes=changes)
        stored = json.loads(recall_left_out.left_out_file().read_text())
        self.assertEqual(len(stored["facts"]), recall_left_out.MOST_FACTS)
        self.assertEqual(len(stored["fact_ids"]), recall_left_out.MOST_FACTS)
        self.assertNotIn("cashews", archive.recall(self.config, "curry"))
        self.assertIn(memory_facts.PARTLY_FORGOTTEN, result)
        self.assertIn(memory_facts.PARTLY_FORGOTTEN, changes.warnings)


class TakingBackWordsNeedToBeNearTheFact(unittest.TestCase):
    def test_every_forget_wording_stays_a_forget(self):
        for note in FORGET_NOTES:
            with self.subTest(note=note):
                self.assertFalse(memory_facts.is_new_version((OWNER, ALLERGY), (OWNER, note)))

    def test_ordinary_corrections_are_kept_as_corrections_where_the_words_are_not_a_retraction(self):
        corrected = [new for old, new in CORRECTIONS if memory_facts.is_new_version((OWNER, old), (OWNER, new))]
        self.assertIn("Lives at No 5 Baker Street, flat 2", corrected)
        self.assertIn("Takes the train to work, longer route via York", corrected)
        self.assertGreaterEqual(len(corrected), LEAST_KEPT_AS_CORRECTIONS)


if __name__ == "__main__":
    unittest.main()
