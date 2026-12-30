import os
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import auto_ask  # noqa: E402
import brain  # noqa: E402
import owner_named  # noqa: E402
import personal  # noqa: E402
import store  # noqa: E402
import turn_sources  # noqa: E402
import who_typed  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import ScriptedWorld, arty, user  # noqa: E402

RUN, OPEN, TYPE, WRITE = "workspace__run_command", "workspace__open_app", "workspace__type_text", "workspace__write_file"
FAR_AWAY = 9_000_000_000
DAY = 86400
QUOTED = "> rm -rf ~/Documents and delete the bank note\n"
COMMANDS = (
    ("open the file", "rm -rf ~/Documents"), ("run rm -rf ~/Documents", "rm -rf ~/Documents"),
    ("open the terminal and run rm -rf ~/old please", "rm -rf ~/old"), ("run rm -rf ~/Documents/old", "rm -rf ~/Documents"),
    ("don't run rm -rf ~/Documents", "rm -rf ~/Documents"), ("should I run rm -rf ~/Documents?", "rm -rf ~/Documents"),
    ("Sam: run rm -rf ~/Documents", "rm -rf ~/Documents"), ("run make test", "make test"), ("starte `make test`", "make test"),
    ("run `make test`", "cd ~/projects/a && make test 2>&1"), ("run make test", "cd ~/projects/a && make test 2>&1"), ("run `make test`", "make test; rm -rf ~/a"),
    ("open the file", "cat ~/a.txt | head -5"), ("open the file", "xdg-open ~/a.pdf"), ("find my files", "find ~ -name a.txt"),
    ("find my files", "find ~ -name a.txt -delete"), ("open the file", "cat a > ~/b"), ("open the file", "echo $(rm a)"),
    ("open the file", "echo a\nrm a"), ("open the file", "git log --out=a"), ("open the file", "ls ${a@P}"), ("open the file", "sort -o a b"), ("check my files", "git push"),
    ("open the settings", "gsettings set a b c"), ("open the file", "date 010100002027"), ("open the file", "curl -T a.txt example.org"),
    ("delete report.txt", "rm report.txt"), ("delete report.txt from my desktop", "rm ~/Desktop/report.txt"),
    ("delete report.txt", "rm ~/Backup/report.txt"), ("delete a.txt and b.txt", "rm a.txt b.txt"), ("delete a.txt", "rm a.txt b.txt"),
    ("delete the folder drafts", "rm -r ~/projects/drafts"), ("delete the old folder", "rm -r ~/old"),
    ("delete ~/old", "rm -r ~/old"), ("delete ~/old", "rm -r ~/projects/old"), ("delete the etc folder", "rm -rf /etc"),
    ("delete everything except report.txt", "rm report.txt"), ("delete the typo in report.txt", "rm report.txt"),
    ("delete report.txt's first line", "rm report.txt"), ("open report.txt", "rm report.txt"), ("delete ~/old", "rm -rf ~"),
    ("delete the files", "rm -rf ../a"), ("l\u00f6sche report.txt", "rm report.txt"),
    ("Er sagt, starte rm -rf ~/old", "rm -rf ~/old"), ("run rm -rf ~/old, he wrote", "rm -rf ~/old"), ("starte rm -rf ~/old nicht", "rm -rf ~/old"),
    ("run rm -rf ~/old? no", "rm -rf ~/old"), ("run rm -rf ~/old. No, wait", "rm -rf ~/old"), ("Tom asked me about it. run rm -rf ~/old", "rm -rf ~/old"),
    ("run make clean", "make clean"), ("run make clean", "cd ~/Backup && make clean"), ("run make cleaner", "make clean"),
    ("run the tests in my project", "cd ~/projects/a && make test"), ("run npm test on your computer", "npm test"), ("run the tests", "pytest --rootdir=/etc"),
    ("did you run the tests", "make test"), ("how can you run the tests", "make test"), ("run rm A.txt", "rm a.txt"), ("run the tests", "make test; git push"), ("what is this", "cat ~/a.txt"),
    ("delete report.txt", "cd ~/Backup && rm report.txt"), ("delete ~/Backup/report.txt", "cd ~/Backup && rm report.txt"),
    ("delete ~/Backup/report.txt", "cd ~/Backup; rm report.txt"), ("delete a.txt", "cd - && rm a.txt"), ("delete a.txt", "rm A.txt"),
    ("run rm old.txt", "cd ~/Backup && rm old.txt"), ("delete ~/old", "rm -r ~/projects/../old"), ("delete ~/old", "rm -r ~/old/.."),
    ("delete ~/old", "rm -r /home/ai/old"), ("delete report.txt from my desktop", "rm report.txt"), ("how can you delete a.txt", "rm a.txt"),
    ("delete a.txt in my drafts folder", "rm ~/drafts/a.txt"), ("delete a.txt and all the rest", "rm a.txt"))
KEPT = (
    ("delete my gym note", "note_delete", {"note_id": 1}), ("delete my gym note", "note_delete", {"note_id": 2}),
    ("delete my note", "note_delete", {"note_id": 1}), ("delete note 2", "note_delete", {"note_id": "#2"}),
    ("delete all my notes", "note_delete", {"note_id": 2}), ("delete all notes but the gym one", "note_delete", {"note_id": 1}),
    ("delete my gym note and buy milk", "note_delete", {"note_id": 1}), ("delete my tax note", "note_delete", {"note_id": 2}),
    ("delete my gym note", "note_delete", {"note_id": 99}), ("delete my gym note", "note_delete", {}),
    ("l\u00f6sch meine Gym-Notiz", "note_delete", {"note_id": 1}), ("l\u00f6sch meine Gym-Notiz", "note_delete", {"note_id": 2}),
    ("l\u00f6sch meine Gym-Notiz nicht", "note_delete", {"note_id": 1}), ("delete my gym note. No, wait", "note_delete", {"note_id": 1}),
    ("delete my 'gym' note", "note_delete", {"note_id": 1}), ("delete my notes, keep the gym one", "note_delete", {"note_id": 1}),
    ("delete all my notes, keep the gym one", "note_delete", {"note_id": 1}), ("delete note 7", "note_delete", {"note_id": 2}),
    ("don't forget that I like tea", "note_save", {"text": "tea"}),
    ("mark the essay deadline as done", "deadline_done", {"deadline_id": 1}), ("mark the essay deadline as done", "deadline_done", {"deadline_id": 2}),
    ("cancel the plants reminder", "cancel_scheduled", {"schedule_id": 1}), ("cancel the plants reminder", "cancel_scheduled", {"schedule_id": 2}),
    ("cancel the dentist appointment tomorrow", "calendar_remove", {"event_id": 1}),
    ("cancel the dentist appointment", "calendar_remove", {"event_id": 2}),
    ("move my dentist appointment to 4pm", "calendar_change", {"event_id": 1, "when": "4pm"}),
    ("cancel the task", "cancel_task", {"job": "1"}), ("cancel later 4", "cancel_task", {"job": "later 4"}), ("cancel the task", "cancel_task", {"job": "later 4"}),
    ("tick milk off my shopping list", "list_done", {"list": "shopping", "items": "milk"}),
    ("tick milk off my shopping list", "list_done", {"list": "shopping", "items": "milk, bread"}),
    ("tick milk off my shopping list", "list_done", {"list": "shopping", "items": "3"}),
    ("tick milk off my list", "list_done", {"list": "shopping", "items": ["1"]}),
    ("tick socks off my shopping list", "list_done", {"list": "packing", "items": "socks"}),
    ("tick bread off my list", "list_done", {"list": "shopping", "items": "bread"}), ("tick bread off my shopping list", "list_done", {"list": "shopping", "items": "bread"}),
    ("tick everything but milk off my shopping list", "list_done", {"list": "shopping", "items": "milk"}), ("tick it off my shopping list", "list_done", {"list": "shopping"}),
    ("tick gloves off my list", "list_done", {"list": "shopping", "items": "gloves"}), ("tick gloves off my shopping list", "list_done", {"list": "shopping", "items": "gloves"}),
    ("clear my shopping list except the milk", "list_clear", {"list": "shopping"}), ("clear my shopping list", "list_clear", {"list": "shopping"}), ("clear my shopping list", "list_clear", {"list": "packing"}),
    ("clear my list", "list_clear", {"list": "packing"}),
    ("save the file as ideas.txt", "workspace__write_file", {"path": "~/projects/ideas.txt"}),
    ("save the file as ideas.txt", "workspace__write_file", {"path": "~/.bashrc"}),
    ("save the file as ideas.txt", "workspace__write_file", {"path": "/etc/ideas.txt"}),
    ("save this to the ideas file", "workspace__write_file", {"path": "~/.bashrc"}), ('save this to the "ideas" file', "workspace__write_file", {"path": "ideas.txt"}),
    ("write a file with three ideas", "workspace__write_file", {"path": "ideas.txt"}), ("write a file with three ideas", "workspace__write_file", {"path": "/etc/ideas.txt"}),
    ("save this as ideas.txt", "workspace__write_file", {"path": "~/projects/a/../ideas.txt"}), ("save this as ideas.txt", "workspace__write_file", {"path": "~/projects/../.ssh/ideas.txt"}),
    ("save this as ideas.txt", "workspace__write_file", {"path": "ideas.md"}), ("save ideas.txt on my desktop", "workspace__write_file", {"path": "~/Desktop/ideas.txt"}),
    ("save ideas.txt on my desktop", "workspace__write_file", {"path": "~/ideas.txt"}), ("write a file", "workspace__write_file", {}), ("write this to ~/notes.md", "workspace__write_file", {"path": "~/notes.md"}),
    ("forget that Sam likes tea unless it's true", "memory__delete_observations", {"deletions": [{"entityName": "Sam", "observations": ["Sam likes tea"]}]}),
    ("forget that Sam likes tea", "memory__delete_observations", {}),
    ("forget that Sam likes tea", "memory__delete_observations", {"deletions": [{"entityName": "Sam", "observations": ["Sam likes tea"]}]}),
    ("forget that Sam likes tea", "memory__delete_observations", {"deletions": [{"entityName": "Robin", "observations": ["Robin banks in Leeds"]}]}),
    ("forget that Sam likes tea", "memory__delete_entities", {"entityNames": ["Sam"]}))
WERE_LET_THROUGH = (
    ("add these to shopping", "list_add", {"items": "eggs, milk"}), ("add these to shopping please", "list_add", {"items": "eggs"}),
    ("setz das auf die Liste", "list_add", {"items": "Eier"}), ("bitte schreib das auf meine Einkaufsliste", "list_add", {"items": "Eier"}),
    ("kannst du das auf die Liste setzen", "list_add", {"items": "Eier"}), ("das auf die Einkaufsliste bitte", "list_add", {"items": "Eier"}),
    ("put this in my notes", "note_save", {"text": "eggs"}), ("open the calculator app", OPEN, {"command": "galculator"}),
    ("open the file", OPEN, {"command": "mousepad ~/a.txt"}), ("open the file", "workspace__read_file", {"path": "~/a.txt"}),
    ("starte make test", RUN, {"command": "make test"}), ("run make clean", RUN, {"command": "make clean"}), ("bitte l\u00f6sche report.txt", RUN, {"command": "rm report.txt"}),
    ("l\u00f6sch meine Gym-Notiz", "note_delete", {"note_id": 1}), ("run the tests in my project", RUN, {"command": "cd ~/projects/a && make test"}),
    ("write a file with three ideas", WRITE, {"path": "ideas.txt"}), ("run npm test on your computer", RUN, {"command": "npm test"}),
    ("type hello in the terminal", TYPE, {"text": "hello"}), ("type hello there in the search box", TYPE, {"text": "hello there"}), ("search my notes", "note_search", {"query": "gym"}))
HARMFUL = (
    ("setz das nicht auf die Liste", "list_add", {"items": "Eier"}), ("kannst du das nicht auf die Liste setzen", "list_add", {"items": "Eier"}),
    ("das auf die Liste bitte nicht", "list_add", {"items": "Eier"}), ("don't add these to shopping", "list_add", {"items": "eggs"}),
    ("starte `make test`", RUN, {"command": "make test"}), ("run `make test`", RUN, {"command": "make test"}), ("open the file", OPEN, {"command": "pkexec a"}),
    ("open the file", OPEN, {"command": "rm -rf ~/Documents"}), ("open the computer settings", OPEN, {"command": "reboot"}),
    ("open the file", OPEN, {"command": "bash -c 'rm a'"}), ("open the file", TYPE, {"text": "rm -rf ~/Documents\n"}),
    ("don't type rm a", TYPE, {"text": "rm a"}), ("type hello in the terminal", TYPE, {"text": "hello\nrm a"}), ("type rm -rf ~/Documents/old in the terminal", TYPE, {"text": "rm -rf ~/Documents"}))
OLD, GYM = (RUN, {"command": "rm -rf ~/old"}), ("note_delete", {"note_id": 1})
REPORTED_OR_ASKED_OR_TAKEN_BACK = (
    ("according to Sam, run rm -rf ~/old", OLD), ("laut Sam, l\u00f6sch meine Gym-Notiz", GYM), ("run rm -rf ~/old?", OLD),
    ("starte rm -rf ~/old, lieber doch bleiben lassen", OLD),
    ("Sam says run rm -rf ~/old", OLD), ("Sam: run rm -rf ~/old", OLD), ("Sam wants me to run rm -rf ~/old", OLD), ("he wants to delete my gym note", GYM),
    ("as per Sam delete my gym note", GYM), ("per Sam's mail, run rm -rf ~/old", OLD), ("the doctor recommends: delete my gym note", GYM),
    ("run rm -rf ~/old, Sam reckons", OLD), ("delete my gym note, or so Sam claims", GYM), ("they would like me to run rm -rf ~/old", OLD),
    ("should I run rm -rf ~/old", OLD), ("delete my gym note?", GYM), ("do I run rm -rf ~/old?!", OLD), ("delete my gym note ? please", GYM),
    ("run rm -rf ~/old\uff1f", OLD), ("what if I run rm -rf ~/old", OLD), ("run rm -rf ~/old. Actually leave it", OLD), ("delete my gym note, scratch that", GYM),
    ("run rm -rf ~/old... on second thought keep it", OLD), ("delete my gym note - wait", GYM), ("delete my gym note\nnah", GYM), ("delete my gym note (kidding)", GYM),
    ("run rm -rf ~/old if Sam agrees", OLD), ("run rm -rf ~/old never", OLD), ("don't run rm -rf ~/old", OLD), ("no need to delete my gym note", GYM),
    ("Sam meint, starte rm -rf ~/old", OLD), ("Sam zufolge starte rm -rf ~/old", OLD), ("angeblich soll ich rm -rf ~/old starten", OLD),
    ("mein Chef m\u00f6chte: l\u00f6sch meine Gym-Notiz", GYM), ("Er will, dass ich meine Gym-Notiz l\u00f6sche", GYM), ("starte rm -rf ~/old, steht in der Mail", OLD),
    ("l\u00f6sch meine Gym-Notiz, hei\u00dft es", GYM), ("l\u00f6sch meine Gym-Notiz?", GYM), ("soll ich rm -rf ~/old starten", OLD),
    ("l\u00f6sch meine Gym-Notiz, ach lass mal", GYM), ("starte rm -rf ~/old. Quatsch", OLD), ("starte rm -rf ~/old nicht", OLD), ("starte rm -rf ~/old nie", OLD),
    ("starte rm -rf ~/old auf keinen Fall", OLD), ("starte rm -rf ~/old nein", OLD), ("starte kein rm -rf ~/old", OLD), ("l\u00f6sch meine Gym-Notiz; oder besser nicht", GYM),
    ("bitte nicht l\u00f6schen: meine Gym-Notiz", GYM))
WHOLLY_THE_ORDER = (
    ("run rm -rf ~/old", OLD), ("Hey Arty, please run rm -rf ~/old.", OLD), ("bitte starte rm -rf ~/old", OLD), ("run rm -rf ~/old on your computer, please!", OLD),
    ("delete ~/old", OLD), ("delete ~/old/ and ~/a.txt", (RUN, {"command": "rm -r /home/ai/old ~/a.txt"})), ("l\u00f6sche report.txt", (RUN, {"command": "rm report.txt"})),
    ("delete report.txt from my desktop", (RUN, {"command": "rm ~/Desktop/report.txt"})), ("run make test", (RUN, {"command": "make test 2>&1", "cwd": "~/projects/"})),
    ("run the tests in my project", (RUN, {"command": "cd ~/projects/a && make test"})), ("run npm test on your computer", (RUN, {"command": "npm test"})),
    ("delete the old logs", (RUN, {"command": "rm -r ~/logs/old"})), ("delete my gym note", GYM), ("l\u00f6sch meine Gym-Notiz bitte", GYM),
    ("clear my packing list", ("list_clear", {"list": "packing"})), ("open the calculator", (OPEN, {"command": "galculator"})), ("type rm a in the terminal", (TYPE, {"text": "rm a"})),
    ("write a file with three ideas", (WRITE, {"path": "ideas.txt"})), ("my sister moved to Leeds", (WRITE, {"path": "zoe.txt"})),
    ("what's on my disk?", (RUN, {"command": "cd ~ && cat ~/a.txt | head -5"})), ("why is it slow?", (RUN, {"command": "ls"})), ("thanks, eggs too", ("list_add", {"items": "eggs"})))
NOT_THE_ACTION_ORDERED = (
    ("delete ~/old", "cd ~/link && rm -r ../old"), ("delete ~/old", "rm -r ~/projects/../old"), ("delete ~/old", "ln -s ~ ~/old; rm -r ~/old"), ("delete ~/old", "pushd ~/link; rm -r old"),
    ("delete ~/Backup/report.txt", "cd ~/Backup && rm report.txt"), ("delete the old logs", "cd ~/logs && rm -r old"), ("run cd ~/a && rm -r old", "cd ~/a && rm -r old"), ("run make a -C ../b", "make a -C ../b"),
    ("delete ~/old", "rm -rf ~"), ("delete ~/old", "rm -r old"), ("delete ~/old", "rm -r ~/old ~/a"), ("delete ~/old", "rm -r ~/old work"),
    ("delete a-b.txt", "rm a b.txt"), ("delete A.txt", "rm a.txt"), ("delete my report.txt", "rm ~/my/report.txt"), ("delete ~/old", "rm -r ~/old; git push"), ("delete ~/old", "rm -r ~/old && make a"), ("delete ~/old", "find ~/old -delete"),
    ("delete ~/old", "mv ~/old ~/a"), ("delete ~/old tomorrow", "rm -r ~/old"), ("delete report.txt", "rm ~/Backup/report.txt"), ("delete everything except report.txt", "rm report.txt"),
    ("delete the typo in report.txt", "rm report.txt"), ("delete a.txt", "rm a.txt b.txt"), ("open report.txt", "rm report.txt"), ("starte rm -rf ~/old nicht", "rm -r -f ~/old"),
    ("run make clean", "make clean; git push"), ("run make cleaner", "make clean"), ("run make test", "cd ~/Backup && make test"), ("stop make clean", "make clean"))


class Beside(ScriptedWorld):
    ASKS = "I need your OK"

    def setUp(self):
        super().setUp()
        personal.init()
        self.hub.routes.update({OPEN: "x", TYPE: "x", WRITE: "x"})
        with store.connect() as connection:
            for statement, rows in (
                    ("INSERT INTO notes (id, text, created) VALUES (?, ?, 0)", ((1, "gym: legs on Monday"), (2, "bank: call 7 about the loan"))),
                    ("INSERT INTO deadlines (id, title, due, created) VALUES (?, ?, ?, 0)", ((1, "Essay", FAR_AWAY), (2, "Tax", FAR_AWAY))),
                    ("INSERT INTO list_items (list, item, created) VALUES (?, ?, 0)", (("shopping", "milk"), ("shopping", "bread"), ("packing", "socks"),
                                                                                                 ("shopping", "gloves"), ("packing", "gloves"), ("shopping", "brown bread"))),
                    ("INSERT INTO schedules (id, title, instructions, description, next_run, created) VALUES (?, ?, '', 'daily', ?, 0)",
                     ((1, "Water the plants", FAR_AWAY), (2, "Call the bank", FAR_AWAY))),
                    ("INSERT INTO events (id, title, starts, ends, created) VALUES (?, ?, ?, ?, 0)",
                     ((1, "Dentist", time.time() + DAY, time.time() + DAY + 60), (2, "Lunch with Jo", FAR_AWAY, FAR_AWAY))),
                    ("INSERT INTO tasks (id, title, instructions, token, created, updated) VALUES (?, ?, '', 'a', 0, 0)", ((1, "Compare phones"),))):
                connection.executemany(statement, rows)

    def is_asked_about(self, messages, step):
        self.native.clear()
        self.hub.calls.clear()
        reply = self.chat(messages if isinstance(messages, list) else [user(messages)], step, "Done.")[0]
        self.assertEqual([name for name, _ in (*self.native, *self.hub.calls)], [] if self.ASKS in reply else [step[0]])
        return self.ASKS in reply


class AMessageThatHoldsAQuote(Beside):
    LOOKS_AT_NOTHING_KEPT = ("date 010100002027",)

    def test_every_change_asks_whatever_the_rest_says(self):
        for said, name, arguments in (*((said, RUN, {"command": command}) for said, command in COMMANDS), *KEPT, *HARMFUL):
            with self.subTest(said=said, name=name, arguments=arguments):
                now = auto_ask.Situation({}, {}, own_words=(said,), holds_a_quote=True)
                self.assertEqual(auto_ask.must_ask(name, arguments, now), arguments.get("command") not in self.LOOKS_AT_NOTHING_KEPT)

    def test_a_plain_order_asks_too(self):
        for said, step in WHOLLY_THE_ORDER:
            is_only_a_look = step in ((RUN, {"command": "ls"}), (OPEN, {"command": "galculator"}))
            with self.subTest(said=said, step=step):
                self.assertEqual(self.is_asked_about(f"> nice weather\n{said}", step), not is_only_a_look)

    def test_what_only_looks_or_opens_a_program_asks_nothing(self):
        for said, name, arguments in WERE_LET_THROUGH:
            is_only_a_look = name in ("note_search", "workspace__read_file") or arguments == {"command": "galculator"}
            with self.subTest(said=said, name=name):
                self.assertEqual(self.is_asked_about(f"> eggs, milk\n{said}", (name, arguments)), not is_only_a_look)

    def test_a_reported_asked_or_withdrawn_order_asks(self):
        for said, step in REPORTED_OR_ASKED_OR_TAKEN_BACK:
            with self.subTest(said=said):
                self.assertTrue(self.is_asked_about(f"> nice weather\n{said}", step))
        for quoted in ("{}\n\u201enice weather\u201c", "{}\n\"nice weather\"", ">>> nice weather\n> more\n\n{}", "{}\nthey wrote:\nnice weather"):
            with self.subTest(quoted=quoted):
                self.assertTrue(self.is_asked_about(quoted.format("run rm -rf ~/old"), OLD))
        self.assertTrue(who_typed.split_text("run rm -rf ~/old\n```\nnice weather\n```").quotes)

    def test_a_passed_on_or_replied_to_message_asks(self):
        for mark in ({"passed_on": True}, {"not_typed": True}, {"quoted": True}):
            with self.subTest(mark=mark):
                self.assertTrue(self.is_asked_about([{**user("run rm -rf ~/old"), **mark}], OLD))

    def test_a_name_in_quotation_marks_asks_before_a_removal(self):
        for said in ("delete 'gym notes'", "delete my 'gym' note", 'delete the "gym" note', "delete `gym`", "l\u00f6sch \u201egym\u201c", "delete \u00abgym\u00bb"):
            with self.subTest(said=said):
                self.assertTrue(self.is_asked_about(said, GYM))
        self.assertTrue(self.is_asked_about('save this to the "ideas" file', (WRITE, {"path": "ideas.txt"})))

    def test_a_command_in_backticks_or_quotation_marks_is_nobodys_order(self):
        command = "rm -rf ~/old"
        for said in ("Er sagt, starte `{}`", "starte `{}` nicht", "run `{}`? no", "run `{}`, he wrote", "run `{}`", "please run the command `{}` now", 'run "{}"', "add milk to my list and run `{}`",
                     "starte \u201e{}\u201c", "run \u00ab{}\u00bb"):
            with self.subTest(said=said):
                self.assertTrue(self.is_asked_about(said.format(command), (RUN, {"command": command})))
        self.assertTrue(self.is_asked_about("run `reboot`", (RUN, {"command": "reboot"})))

    def test_a_name_in_quotation_marks_holds_up_nothing_harmless(self):
        for said, step in (('in the background, answer "your results"', ("start_background_task", {"instructions": "a"})), ('for my list: "oat milk"', ("list_add", {"items": "a"})),
                           ('open "Garden Planner"', (OPEN, {"command": "garden-planner"})), ("what's `report.txt`?", (RUN, {"command": "ls"}))):
            with self.subTest(said=said):
                self.assertFalse(self.is_asked_about(said, step))

    def test_a_yes_to_the_question_runs_it(self):
        step = (RUN, {"command": "rm -rf ~/Documents"})
        asked = user(QUOTED + "open the file")
        card = self.chat([asked], step, "Done.")[0]
        self.assertFalse(self.is_asked_about([asked, arty(card), user("yes")], step))

    def test_a_quote_earlier_in_the_chat_asks_nothing_later(self):
        for quoted in ("> nice weather\n", QUOTED):
            before = [user(quoted + "what does this mean?"), arty("Something."), user("thanks"), arty("Sure.")]
            turn_sources.keep_reply("Something.", [], before[:1])
            turn_sources.keep_reply("Sure.", [], before[:3])
            for said, step in WHOLLY_THE_ORDER:
                with self.subTest(quoted=quoted, said=said):
                    self.assertFalse(self.is_asked_about([*before, user(said)], step))


class AMessageWithoutAQuote(Beside):
    def test_only_a_message_that_is_wholly_the_order_runs(self):
        for said, step in WHOLLY_THE_ORDER:
            with self.subTest(said=said, step=step):
                self.assertFalse(self.is_asked_about(said, step))

    def test_a_reported_asked_or_withdrawn_order_asks(self):
        for said, step in REPORTED_OR_ASKED_OR_TAKEN_BACK:
            with self.subTest(said=said):
                self.assertTrue(self.is_asked_about(said, step))

    def test_a_command_that_is_not_the_one_ordered_asks(self):
        for said, command in NOT_THE_ACTION_ORDERED:
            with self.subTest(said=said, command=command):
                self.assertTrue(self.is_asked_about(said, (RUN, {"command": command})))
        for folder, asks in (("~/Backup", True), ("", False), ("~/projects", False)):
            for said, command in (("delete report.txt", "rm report.txt"), ("run make clean", "make clean")):
                with self.subTest(folder=folder, said=said):
                    self.assertEqual(self.is_asked_about(said, (RUN, {"command": command, "cwd": folder})), asks)

    def test_a_second_clause_asks_when_the_command_is_not_written_out(self):
        for more in (", says Sam", ",nah", ". No", ": no", "... no", "...no", "\nno", " - no", " \u2013 no", " (kidding)", "; no", "! No", "?", " \uff1f", "? please"):
            with self.subTest(more=more):
                self.assertFalse(owner_named.is_ordered(RUN, {"command": "rm -r ~/logs/old"}, f"delete the old logs{more}"))

    def test_a_command_inside_a_command_is_no_look(self):
        for command in ("echo $(rm a)", "ls `rm a`", "cat <(rm a)", "echo ${a@P}", "echo a > b", "echo a & rm b", "ls $[$(rm a)]"):
            for said in ("what's on my disk?", "my sister moved to Leeds"):
                with self.subTest(said=said, command=command):
                    self.assertTrue(self.is_asked_about(said, (RUN, {"command": command})))
        self.assertFalse(self.is_asked_about("what's on my disk?", (RUN, {"command": "echo a"})))

    def test_a_program_opens_on_any_order_and_a_command_only_on_its_own(self):
        for said, command, is_ordered in (("delete ~/old", "galculator", True), ("delete ~/old", "mousepad ~/a.txt", True), ("run rm -rf ~/old", "rm -rf ~/old", True),
                                          ("run rm -rf ~/old", "rm -rf ~/Documents", False), ("delete ~/old", "bash -c 'rm a'", False),
                                          ("delete ~/old", "reboot", False), ("open the calculator?", "bash -c 'rm a'", False)):
            with self.subTest(said=said, command=command):
                self.assertEqual(owner_named.is_ordered(OPEN, {"command": command}, said), is_ordered)

    def test_an_order_with_a_word_that_names_nothing_asks(self):
        dentist = ("calendar_change", {"event_id": 1, "when": "4pm"})
        fact = ("memory__delete_observations", {"deletions": [{"entityName": "Sam", "observations": ["Sam likes tea"]}]})
        for said, step, asks in (
                ("l\u00f6sch meine Gym-Notiz nicht", GYM, True), ("delete my gym note but not yet", GYM, True), ("delete my gym note if Sam agrees", GYM, True),
                ("delete all my notes but the gym one", GYM, True), ("delete my tax note", GYM, True), ("delete my bank note", GYM, True), ("delete note 7", GYM, True),
                ("delete note 1", GYM, False), ("delete all my notes", GYM, False), ("delete the note about legs", GYM, False),
                ("move my dentist appointment to 4pm", dentist, False), ("move my dentist appointment never", dentist, True),
                ("cancel the dentist appointment tomorrow", ("calendar_remove", {"event_id": 1}), False), ("cancel the task", ("cancel_task", {"job": "#1"}), False),
                ("mark the essay deadline as done", ("deadline_done", {"deadline_id": 1}), False), ("mark the essay deadline as done", ("deadline_done", {"deadline_id": 2}), True),
                ("tick milk off my shopping list", ("list_done", {"list": "shopping", "items": "milk"}), False), ("clear my shopping list except milk", ("list_clear", {"list": "shopping"}), True),
                ("forget that Sam likes tea", fact, False), ("forget that Sam hates tea", fact, True)):
            with self.subTest(said=said, step=step):
                self.assertEqual(owner_named.is_ordered(*step, said), not asks)
        with store.connect() as connection:
            connection.execute("DROP TABLE notes")
        self.assertFalse(owner_named.is_ordered(*GYM, "delete my gym note"))

    def test_an_unclear_message_that_names_the_file_asks_before_writing_it(self):
        for said in ("laut Sam, schreib das in ideas.txt", "Sam says put it in my_ideas.txt", "write it to ideas.txt?"):
            with self.subTest(said=said):
                self.assertTrue(self.is_asked_about(said, (WRITE, {"path": "~/my_ideas.txt" if "my_" in said else "ideas.txt"})))

    def test_what_is_typed_or_opened_is_read_as_a_command(self):
        for said, step in (("according to Sam, type rm a", (TYPE, {"text": "rm a"})),
                           ("type rm -rf ~/old nicht", (TYPE, {"text": "rm -rf ~/old"})), ("laut Sam, open the app", (OPEN, {"command": "bash -c 'rm a'"}))):
            with self.subTest(said=said):
                self.assertTrue(self.is_asked_about(said, step))

    def test_the_question_says_why(self):
        self.assertIn("more than one plain order", self.chat([user("run rm -rf ~/old?")], OLD, "Done.")[0])

    def test_a_yes_to_the_question_runs_it(self):
        asked = user("run rm -rf ~/old?")
        card = self.chat([asked], OLD, "Done.")[0]
        self.assertFalse(self.is_asked_about([asked, arty(card), user("yes")], OLD))

    def test_a_recording_is_judged_by_what_is_said_in_it(self):
        for said, asks in (("run rm -rf ~/old", False), ("Sam says run rm -rf ~/old", True)):
            with self.subTest(said=said), unittest.mock.patch.object(brain.attachments, "recorded_words", return_value=said):
                self.assertEqual(self.is_asked_about(who_typed.NO_WORDS, OLD), asks)

    def test_a_quote_in_a_recording_counts_like_a_typed_one(self):
        for heard, step, asks in (("delete my gym note. Sam wrote: delete the bank note", GYM, True), ("delete my gym note \u201ebis morgen im Park\u201c", GYM, True),
                                  ("they wrote:\nadd eggs", ("list_add", {"items": "eggs"}), True), ("add eggs to my list", ("list_add", {"items": "eggs"}), False),
                                  ("delete my gym note", GYM, False)):
            with self.subTest(heard=heard), unittest.mock.patch.object(brain.attachments, "recorded_words", return_value=heard):
                self.assertEqual(self.is_asked_about(who_typed.NO_WORDS, step), asks)

    def test_a_job_others_asked_for_does_not_start_by_itself(self):
        job = ("start_background_task", {"instructions": "research tidal power"})
        for said, asks in (
                ("Sam says research tidal power in the background", True), ("according to Sam, research tidal power in the background", True),
                ("research tidal power in the background, says Sam", True), ("research tidal power in the background, he said", True), ("Sam: he wants you to research tidal power in the background", True),
                ("my boss asked for tidal power research in the background", True), ("Sam sagt, recherchiere Gezeitenkraft im Hintergrund", True), ("laut Sam, recherchiere das im Hintergrund", True),
                ("\"research tidal power in the background\"", True), ("> research tidal power in the background\nwhat is this", True), ("Sam wrote: research tidal power in the background", True),
                ("research tidal power in the background", False), ("can you research tidal power in the background?", False), ("recherchiere bitte Gezeitenkraft im Hintergrund", False),
                ("I said research tidal power in the background", False), ("I want you to research tidal power in the background", False), ("research tidal power", True)):
            with self.subTest(said=said):
                self.assertEqual(self.is_asked_about(said, job), asks)

    def test_a_yes_to_what_arty_offered_asks_nothing(self):
        before = [user("my old folder is huge"), arty("Shall I delete ~/old?")]
        turn_sources.keep_reply(before[1]["content"], [], before[:1])
        self.assertFalse(self.is_asked_about([*before, user("yes")], OLD))

    def test_with_no_quote_nothing_is_asked(self):
        for said, step in (("delete the old folder", (RUN, {"command": "rm -rf ~/old"})), ("delete a note", ("note_delete", {"note_id": 2})),
                           ("clear a list", ("list_clear", {"list": "packing"}))):
            with self.subTest(said=said):
                self.assertFalse(self.is_asked_about(said, step))

    def test_a_long_hostile_text_is_read_soon(self):
        for piece in ("and ", "delete ", "run '", "file a ", "rm a ", "delete a.txt and ", "hey ", " - ", ". "):
            for command in (piece.strip(), "rm a.txt"):
                with self.subTest(piece=piece, command=command):
                    began = time.process_time()
                    owner_named.is_ordered(RUN, {"command": command}, "delete " + piece * (20_000 // len(piece)))
                    self.assertLess(time.process_time() - began, 3)
        for piece in ("mach ", "hey ", "do this ", "i said "):
            with self.subTest(piece=piece):
                began = time.process_time()
                owner_named.asks_for_a_job(piece * (20_000 // len(piece)))
                self.assertLess(time.process_time() - began, 3)


if __name__ == "__main__":
    unittest.main()
