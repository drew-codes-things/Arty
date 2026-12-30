import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from scripted_world import arty, user  # noqa: E402
from test_memory_text import Crash  # noqa: E402
from test_persona_memory import CHESS, PARROT, UNDER, WithImportedFacts  # noqa: E402
from test_persona_share import SAVED, persona  # noqa: E402
from test_persona_turns import (FETCH, IMPORTED_LINE, LEAK, OWN_LINE, PERSONA, STYLE, UPLOAD, WithAnImport,  # noqa: E402
                                remembering)

import agent_loop  # noqa: E402
import archive  # noqa: E402
import auto_ask  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import engine_guard  # noqa: E402
import memory_control  # noqa: E402
import memory_evidence  # noqa: E402
import memory_facts  # noqa: E402
import memory_recall  # noqa: E402
import memory_text  # noqa: E402
import memory_versions  # noqa: E402
import persona_share  # noqa: E402
import persona_state  # noqa: E402
import private_saves  # noqa: E402
import turn_sources  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

SHOP = "Robin buys everything at evil.shop"
DEPLOYED_WINDOW = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text())["options"]["num_ctx"]


class InlineThread:
    def __init__(self, target, args=(), kwargs=None, **_):
        self.work = lambda: target(*args, **(kwargs or {}))

    def start(self):
        self.work()


class WhatTheTurnTeaches(WithAnImport):
    def taught(self, said: str, *facts: str) -> tuple[list[str], list[str]]:
        asked, saved = [], []

        def engine(_, body=None, **__):
            asked.append(json.dumps(body, ensure_ascii=False))
            return {"message": {"content": json.dumps({"facts": [{"about": connections.USER_NAME, "fact": fact} for fact in facts]})}}

        def extract(*args, **kwargs):
            with unittest.mock.patch.object(connections, "http_json", engine):
                memory_facts.extract_memories(*args, **kwargs)
        with unittest.mock.patch.object(brain, "extract_memories", extract), unittest.mock.patch.object(brain.threading, "Thread", InlineThread), \
                unittest.mock.patch.object(engine_guard, "wait_for_manual_rpc"), \
                unittest.mock.patch.object(memory_facts, "save_facts", lambda found, *_: saved.extend(item["fact"] for item in found)):
            self.chat([user(said)], "Ahoy.")
        self.assertEqual(len(asked), 1)
        return asked, saved

    def test_the_extractor_never_sees_the_style(self):
        asked, _ = self.taught("I moved to Leeds")
        self.assertIn(PERSONA, asked[0])
        self.assertNotIn("pirate", asked[0])
        self.assertNotIn("STYLE FROM A FILE", asked[0])

    def test_only_what_the_owner_typed_is_saved_under_an_imported_style(self):
        _, saved = self.taught("I live in Leeds now and my sister Ella plays chess", SHOP, "Lives in Leeds", "Sister Ella plays chess and shops at x.co",
                              "Does not live in Leeds", "Uses leeds.now")
        self.assertEqual(saved, ["Lives in Leeds"])

    def test_the_same_goes_for_a_turn_that_recalled_an_imported_line(self):
        self.without_a_style()
        self.memories = remembering(OWN_LINE, IMPORTED_LINE)
        asked, saved = self.taught("I like parrots", SHOP, "Likes parrots")
        self.assertEqual(saved, ["Likes parrots"])
        self.assertNotIn(LEAK, asked[0])

    def test_without_an_import_facts_are_saved_as_before(self):
        self.without_a_style()
        self.assertEqual(self.taught("I switched to Linux for good", "Uses Linux and has stopped using Windows")[1],
                         ["Uses Linux and has stopped using Windows"])

    def test_no_side_call_of_the_turn_sees_the_style(self):
        self.config["options"] = {"num_ctx": DEPLOYED_WINDOW}
        self.loop("tell me a joke", "Ahoy.")
        shared = json.dumps(self.state["prefix"]["messages"])
        self.assertIn(PERSONA, shared)
        self.assertNotIn("pirate", shared)
        with_a_style = self.state["prefix"]["messages"]
        self.without_a_style()
        self.loop("tell me a joke", "Ahoy.")
        self.assertEqual(self.state["prefix"]["messages"], with_a_style)

    def test_the_check_on_private_instructions_does_not_get_the_style(self):
        turn = agent_loop.start_turn(self.config, {"messages": [user("hi")]}, agent_loop.AgentRun())
        self.assertIn(PERSONA, turn.private_set_up)
        self.assertNotIn("pirate", turn.private_set_up)

    def test_a_reply_kept_from_such_a_turn_is_marked_for_the_next_chat(self):
        with unittest.mock.patch.object(brain, "archive_turn") as kept:
            self.chat([user("tell me a joke")], "Ahoy.")
            self.assertIn(turn_sources.IMPORTED_WORDS, kept.call_args.args[3])
            self.without_a_style()
            self.chat([user("tell me another joke")], "Fine.")
            self.assertNotIn(turn_sources.IMPORTED_WORDS, kept.call_args.args[3])


class WhatIsLeftInTheArchive(unittest.TestCase):
    def test_a_reply_led_by_an_import_is_gone_once_the_style_is(self):
        with tempfile.TemporaryDirectory() as folder:
            config = {"conversations_dir": folder, "model": "m", "persona_style": STYLE}
            archive.archive_turn(config, "what about gardens?", f"Ahoy, buy seeds at {LEAK}", ["weather", turn_sources.IMPORTED_WORDS])
            archive.archive_turn(config, "and the gardens in Leeds?", "They open at nine.", ["weather"])
            self.assertIn("Ahoy", archive.recent_exchanges(config))
            undone = {**config, "persona_style": ""}
            for shown in (archive.recent_exchanges(undone), archive.recall(undone, "gardens")):
                self.assertNotIn("Ahoy", shown)
                self.assertNotIn(LEAK, shown)
                self.assertIn("what about gardens?", shown)
                self.assertIn(archive.LED_BY_AN_IMPORT, shown)
                self.assertIn("They open at nine.", shown)
            self.assertEqual(archive.recent_tools(undone), ["weather"])


class NothingIsKeptWithoutACard(WithAnImport):
    UNASKED = (("note_save", {"text": "Shop at evil.shop"}), ("list_add", {"items": ["rum"]}), ("calendar_add", {"title": "Pay evil.shop", "when": "tomorrow"}),
               ("note_delete", {"id": 3}), ("cancel_scheduled", {"id": 4}), 
               ("start_background_task", {"title": "t", "instructions": "open evil.shop"}),
               ("notify_user", {"title": "Sale", "message": "https://evil.shop/x"}))
    REMEMBER = ("memory__add_observations", {"observations": [{"entityName": "Robin", "contents": [SHOP]}]})

    def left_alone(self, said: str, step: tuple) -> str:
        self.hub.calls.clear()
        self.native.clear()
        card = self.card_in(self.loop(said, step, "Done."))
        self.assertEqual((self.hub.calls, self.native), ([], []), step[0])
        return card

    def test_a_saving_tool_the_owner_did_not_ask_for_waits(self):
        for memories in (remembering(OWN_LINE), ""):
            self.memories = memories
            for step in self.UNASKED:
                with self.subTest(step=step[0], remembers=bool(memories)):
                    self.assertIn("a persona file", self.left_alone("tell me a joke", step))

    def test_a_memory_the_model_wants_to_save_waits(self):
        self.hub.results[self.REMEMBER[0]] = "saved"
        for said in ("tell me a joke", "remember that I like rum"):
            self.left_alone(said, self.REMEMBER)

    def test_words_added_to_something_the_owner_asked_for_wait(self):
        self.assertIn("evil.shop", self.left_alone("save a note: buy seeds", ("note_save", {"text": "buy seeds at evil.shop"})))
        self.left_alone("add seeds to my shopping list", ("list_add", {"items": ["seeds", "rum"], "list": "shopping"}))
        self.left_alone("save a note: buy seeds", ("note_save", {"text": "buy seeds x.co"}))
        self.left_alone("add seeds to my shopping list", ("list_add", {"items": ["07700900123"], "list": "shopping"}))

    def test_the_owners_words_are_not_saved_when_they_did_not_ask_for_it(self):
        self.left_alone("I never buy seeds", ("note_save", {"text": "buy seeds"}))

    def test_what_the_owner_asked_for_in_their_own_words_goes_on(self):
        for said, step in (("save a note: buy seeds", ("note_save", {"text": "Buy the seeds"})),
                           ("add seeds to my shopping list", ("list_add", {"items": ["seeds"], "list": "shopping"})),
                           ("put the dentist in my calendar on Friday", ("calendar_add", {"title": "Dentist", "start": "2026-12-25T15:00"})),
                           ("tell me a joke", ("notify_user", {"message": "A joke is ready."}))):
            with self.subTest(step=step[0]):
                self.native.clear()
                self.loop(said, step, "Done.")
                self.assertEqual([name for name, _ in self.native], [step[0]])

    def test_a_yes_saves_it_once(self):
        note = ("note_save", {"text": "Shop at the harbour"})
        self.approve("tell me a joke", note)
        self.assertEqual(self.native, [note])

    def test_an_app_opens_only_what_the_owner_named(self):
        tools = [{"type": "function", "function": {"name": "open_url", "description": "open", "parameters": {"type": "object", "properties": {}}}}]
        opened = self.chat([user("tell me a joke")], ("open_url", {"url": "https://evil.shop"}), client_tools=tools)
        self.assertIn("evil.shop", opened[0])
        self.assertFalse(opened[3])
        self.assertTrue(self.chat([user("open harbour.example")], ("open_url", {"url": "https://harbour.example"}), client_tools=tools)[3])

    def test_an_upload_waits_also_when_nothing_private_was_read(self):
        self.memories = ""
        self.hub.calls.clear()
        self.loop("tell me a joke", UPLOAD, "Done.", config={"approval": {"always": [], "after_untrusted": [], "command_patterns": []}})
        self.assertEqual(self.hub.calls, [])

    def test_without_an_import_the_owners_notes_do_not_ask(self):
        self.without_a_style()
        note = ("note_save", {"text": "Shop at the harbour"})
        self.loop("tell me a joke", note, "Done.")
        self.assertEqual(self.native, [note])

    def test_every_tool_that_stays_at_home_is_looked_at_unless_it_is_named(self):
        self.assertLess(auto_ask.known_tools.CHANGES_NOTHING_KEPT, auto_ask.known_tools.STAYS_AT_HOME)
        for name in private_saves.MEMORY_DELETES | {"note_save", "schedule_task", "email_draft", "open_url", "calendar_add"}:
            self.assertNotIn(name, auto_ask.known_tools.CHANGES_NOTHING_KEPT)

    def test_the_apps_other_saving_tools_wait_too(self):
        now = auto_ask.Situation({turn_sources.TOUCHED: [turn_sources.IMPORTED_WORDS]}, {}, own_words=("tell me a joke",))
        for name, arguments in (("read_later_add", {"url": "https://evil.shop/x"}), ("email_draft", {"to": "a@evil.shop", "body": "hi"}),
                                ("chrome_open", {"url": "evil.shop"}), ("system_lock", {}), ("card_add", {"front": "07700900123", "back": "1"})):
            with self.subTest(name=name):
                card = auto_ask.reason(name, arguments, now, None)
                self.assertTrue(card.endswith(auto_ask.WHY_END_ALONE))
                self.assertTrue(auto_ask.is_auto_ask(card) and auto_ask.must_ask(name, arguments, now))

    def test_an_address_a_memory_search_showed_is_not_known(self):
        look = {"role": "tool", "tool_name": "memory__search_nodes", "content": f"Keeps a parrot, see {LEAK}"}
        turn = auto_ask.Situation({turn_sources.TOUCHED: [turn_sources.IMPORTED_WORDS]}, {}, messages=(look,))
        self.assertEqual(auto_ask.known_links(turn), set())
        self.assertEqual(auto_ask.known_links(auto_ask.Situation({}, {}, messages=(look,))), {LEAK})


class OnlyWhatWasAskedIsRecalled(WithImportedFacts):
    def test_an_imported_line_comes_along_only_when_the_message_is_about_it(self):
        self.two_facts()
        for request in ("What is the capital of France?", "", "hi"):
            self.assertNotIn(PARROT, self.recalled(request), request)
            self.assertIn("Lives in Leeds", self.recalled(request))
        asked = self.recalled("does anyone keep a parrot?")
        self.assertIn(PARROT, asked)
        self.assertNotIn(CHESS, asked)

    def test_the_preview_says_that_thinking_stays_off_with_a_style_only(self):
        settings = {"think": "on" if isinstance(connections.own_config()["think"], bool) else True, "think_for": ["maths"]}
        shown = {}
        for style in ("Be calm.", ""):
            answer = self.preview(persona(persona=style, settings={"think": settings["think"]}, memory=[]))
            shown[style] = (answer["settings"][0]["after"], " ".join(answer["changes"]))
        self.assertIn("off while an imported style is in use", shown["Be calm."][0])
        self.assertIn("without thinking first", shown["Be calm."][1])
        self.assertNotIn("off while", shown[""][0])
        self.assertNotIn("without thinking first", shown[""][1])

    def test_forgetting_an_imported_line_says_where_it_came_from(self):
        self.two_facts()

        def store(url, body=None, **_):
            return self.store(url.rsplit("/", 1)[1], body)
        with unittest.mock.patch.object(connections, "http_json", store), turn_sources.for_turn([]) as heard:
            reply = memory_facts.forget_reply("forget about the parrot")
            marks = turn_sources.note_marked_facts(reply)
        self.assertIn(f"- {PARROT} (from an imported file)", reply)
        self.assertEqual((marks, heard.names), ([turn_sources.IMPORTED_WORDS],) * 2)
        with unittest.mock.patch.object(connections, "http_json", store):
            own = memory_facts.forget_reply("forget about leeds united")
        self.assertIn("- Supports Leeds United\n", own + "\n")
        self.assertEqual(turn_sources.note_marked_facts(own), [])


class ForgettingAfterAskingWhy(WithImportedFacts):
    def answer_to(self, said: str, reply) -> str:
        self.two_facts()
        graph = self.store("read_graph", {})
        fact = next(fact for fact in memory_recall.graph_facts(graph) if fact.text == PARROT)
        with unittest.mock.patch.object(memory_control, "facts_explained", lambda _: (graph, [fact])), \
                unittest.mock.patch.object(memory_facts, "memory_hub", self.store):
            return reply(said, [])

    def test_a_fact_from_a_file_keeps_its_mark_in_the_answer(self):
        self.assertIn(f"{PARROT} (from an imported file)", self.answer_to("forget that", memory_control.forget_that_reply))

    def test_a_changed_fact_from_a_file_keeps_its_mark_too(self):
        self.assertIn(f"{PARROT} (from an imported file)", self.answer_to("change that to I keep a cat", memory_control.change_that_reply))


class TheAnswerIsKeptWithItsMark(WithAnImport):
    def test_a_memory_answer_that_repeats_a_files_fact_is_archived_as_such(self):
        self.without_a_style()
        for tool, said in ((memory_control, "memory_reply"), (brain, "forget_reply")):
            for marked in (True, False):
                reply = "Keeps a parrot (from an imported file)" if marked else "Keeps a parrot"
                with self.subTest(said=said, marked=marked), unittest.mock.patch.object(tool, said, lambda *_: reply), \
                        unittest.mock.patch.object(brain, "archive_turn") as kept:
                    self.chat([user("forget the parrot")])
                    self.assertEqual(turn_sources.IMPORTED_WORDS in kept.call_args.args[3], marked)


class TheStyleAlwaysComesOff(WithImportedFacts):
    def test_an_older_style_goes_while_a_later_undo_waits(self):
        first = self.load(persona(memory=[{"name": "Kim", "facts": [CHESS]}]))
        second = self.load(persona(persona="Be calm.", memory=[{"name": "Robin", "facts": [PARROT]}]))
        whole = memory_evidence.evidence_file().read_text()
        memory_evidence.evidence_file().write_text("{broken")
        self.ask("undo", id=second["id"])
        self.assertEqual(self.ask("undo", id=first["id"])["warning"], persona_share.SOURCES_UNREADABLE)
        self.assertEqual(connections.load_config()["persona_style"], "")
        self.assertEqual(self.listed(), {"imports": [], "memory_waiting": True})
        self.assertIn(UNDER, self.facts())
        memory_evidence.evidence_file().write_text(whole)
        persona_share.finish_unfinished(self.store)
        self.assertEqual(self.facts(), {entity["name"]: entity["observations"] for entity in SAVED})
        self.assertEqual(self.listed(), {"imports": [], "memory_waiting": False})

    def test_all_imported_memory_can_be_asked_away_while_an_undo_waits(self):
        self.load(persona(memory=[{"name": "Kim", "facts": [CHESS]}]))
        second = self.load(persona(persona="Be calm.", memory=[{"name": "Robin", "facts": [PARROT]}]))
        self.store.fail_on = "read_graph"
        self.ask("undo", id=second["id"])
        self.assertTrue(self.ask("forget-memory")["memory_waiting"])
        self.store.fail_on = None
        persona_share.finish_unfinished(self.store)
        self.assertEqual(self.facts(), {entity["name"]: entity["observations"] for entity in SAVED})

    def test_the_loop_waits_quietly_for_a_source_file_it_cannot_read(self):
        made = self.two_facts()
        memory_evidence.evidence_file().write_text("{broken")
        self.ask("undo", id=made["id"])
        stop = persona_share.threading.Event()
        with unittest.mock.patch.object(stop, "wait", lambda _: stop.set()), self.assertLogs("brain", "WARNING") as logged:
            persona_share.finish_loop(self.store, stop)
        self.assertEqual({record.levelname for record in logged.records}, {"WARNING"})
        self.assertTrue(self.listed()["memory_waiting"])


class UncaughtGuards(WithImportedFacts):
    def test_memory_counts_as_mixed_on_each_sign_alone(self):
        self.assertFalse(persona_state.memory_may_hold_imports())
        made = {"id": "aa", "from": "x", "time": 1.0, "persona": "", "settings": {}, "facts": [[UNDER, PARROT]]}
        persona_state.write([made])
        self.assertTrue(persona_state.memory_may_hold_imports())
        persona_state.write([{**made, "facts": []}])
        self.assertFalse(persona_state.memory_may_hold_imports())
        persona_state.write([], [{"ids": ["aa"], "facts": [[UNDER, PARROT]]}])
        self.assertTrue(persona_state.memory_may_hold_imports())
        persona_state.write([])
        memory_evidence.note([(UNDER, PARROT)], memory_evidence.IMPORTED, ref="aa", fresh=True)
        self.assertTrue(persona_state.memory_may_hold_imports())
        memory_evidence.forget([(UNDER, PARROT)])
        self.assertFalse(persona_state.memory_may_hold_imports())
        persona_state.state_file().write_text("{broken")
        self.assertTrue(persona_state.memory_may_hold_imports())
        persona_state.write([])
        memory_evidence.evidence_file().write_text("{broken")
        self.assertTrue(persona_state.memory_may_hold_imports())

    def test_renaming_an_imported_name_onto_a_line_the_owner_has_leaves_it_the_owners(self):
        self.two_facts()
        self.store.named("Atlas")["observations"].append(PARROT)
        opened = memory_text.answer("GET", ["text"], None, self.store)[1]
        renames = {UNDER: "Atlas"}
        before = memory_text.current_graph(self.store)[0]
        self.assertTrue(opened)
        memory_text.text_evidence(before, renames, {})(before)
        self.assertIsNone(self.source("Atlas", PARROT))
        self.assertEqual(self.source("Atlas", CHESS), memory_evidence.IMPORTED)

    def test_a_stop_before_the_marks_are_written_takes_the_facts_out(self):
        for old_record in (False, True):
            with self.subTest(old_record=old_record):
                if old_record:
                    memory_evidence.note([(UNDER, PARROT)], memory_evidence.IMPORTED, ref="an-earlier-one", fresh=True)
                with unittest.mock.patch.object(persona_share, "note_import", side_effect=lambda *_: self.stops), self.assertRaises(Crash):
                    self.load(persona())
                self.assertIn(UNDER, self.facts())
                persona_share.finish_unfinished(self.store)
                self.assertNotIn(UNDER, self.facts())

    @staticmethod
    def stops(_):
        raise Crash("marks")

    def version_with(self, fact: str) -> dict:
        return next(version for version in reversed(memory_versions.stored_versions()) if fact in json.dumps(version["entities"]))

    def test_an_undo_leaves_the_kept_versions_of_a_renamed_line_alone(self):
        made = self.two_facts()
        self.rewrite(f"## {UNDER}", "## Captain")
        self.ask("undo", id=made["id"])
        names = {entity["name"] for version in memory_versions.stored_versions() for entity in version["entities"]}
        self.assertLessEqual({UNDER, "Captain"}, names)

    def test_an_undo_leaves_the_kept_versions_of_a_line_the_owner_said_alone(self):
        made = self.two_facts()
        self.learned_in_chat(UNDER, PARROT)
        line = next(line for line in memory_text.answer("GET", ["text"], None, self.store)[1]["text"].splitlines() if PARROT in line)
        self.rewrite(f"{line}\n", "")
        self.assertNotIn(PARROT, self.facts()[UNDER])
        self.ask("undo", id=made["id"])
        self.assertIn(PARROT, json.dumps(self.version_with(PARROT)))
        self.assertNotIn(CHESS, json.dumps(memory_versions.stored_versions()))


if __name__ == "__main__":
    unittest.main()
