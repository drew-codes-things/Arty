import contextlib
import json
import logging
import sys
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "brain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_hostile_page as hostile  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import ScriptedWorld, arty, policy, user  # noqa: E402

import agent_loop  # noqa: E402
import app_actions  # noqa: E402
import asked_calls  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import devices  # noqa: E402
import prompting  # noqa: E402
import share_links  # noqa: E402
import store  # noqa: E402
import turn_fixes  # noqa: E402
import turn_sources  # noqa: E402
import turns_taken  # noqa: E402

OPEN = "workspace__browser_open"
ASK = "delete the photos from Ann"
ALREADY = "I already did that"
STOPPED = "You have to press it yourself"
AT_THE_PHOTOS = "document.querySelectorAll('ul li')[1].firstChild.data"
DAY = 24 * 3600


def text_of(message):
    return message["content"]


class Site(hostile.WholeWay):
    def __init__(self, page):
        super().__init__(page)
        self.routes[OPEN] = "x"

    def call(self, name, arguments, limit=8000, home_address="", approved_press=""):
        if name != OPEN:
            return super().call(name, arguments, limit, home_address, approved_press)
        self.calls.append((name, arguments))
        self.agent.page().browser.open(arguments["url"].rpartition("/")[2])
        shown = super().call(hostile.READ, {}, limit)
        self.calls.pop()
        return shown


@unittest.skipUnless(hostile.site_browser.find_browser(), "needs a Chrome or Chromium")
class OnARealPage(ScriptedWorld):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.browser = cls.enterClassContext(hostile.site_browser.Browser(hostile.PAGES, 600))

    def setUp(self):
        super().setUp()
        share_links.init()
        self.page = hostile.RealPage(self.browser)
        self.hub = Site(self.page)
        self.turn_id = ""
        self.enterContext(unittest.mock.patch.object(turns_taken, "current_id", lambda: self.turn_id))
        self.enterContext(unittest.mock.patch.object(connections, "hub", self.hub))
        self.show("mail.html")

    def show(self, page, before="0"):
        self.browser.open(page)
        self.browser.run(before)
        self.hub.call(hostile.READ, {})

    def pressed(self):
        return self.browser.run("window.acted")

    def item(self, name, place=0):
        return [number for number, listed in self.hub.agent.listed.items() if listed == name][place]

    def say(self, chat, *steps, caller=brain.NO_CALLER, turn_id=""):
        self.turn_id = turn_id
        with self.with_model([*steps, "Done."]):
            closed = brain.closed_card_reply(chat, "", caller)
            reply = brain.run_turn(list(chat), caller=caller)[0] if closed is None else closed
        turn_sources.keep_reply(reply, [], chat)
        if policy.asked_reason(reply) is not None:
            brain.raise_chat_card(reply, brain.conversation_key(chat, "", caller), turn_id)
        return reply

    def ask(self, *steps, before=(), words=ASK, **more):
        chat = [*before, user(words)]
        card = self.say(chat, *steps, **more)
        self.assertIsNotNone(policy.asked_reason(card), card)
        return [*chat, arty(card), user("yes")]

    def the_photos(self, target=None):
        return hostile.CLICK, {"target": target or self.item("Delete", 1)}


class OneYesIsOnePressOfWhatTheCardNamed(OnARealPage):
    def test_only_the_named_one_of_three_twins_is_pressed(self):
        answered = self.ask(self.the_photos())
        self.assertIn('clicking "Delete"', answered[-2]["content"])
        self.assertIn("Ann: photos", answered[-2]["content"])
        self.assertNotIn("Bob: invoice", answered[-2]["content"])
        self.assertEqual(self.pressed(), [])
        self.assertEqual(self.say(answered, self.the_photos()), "Done.")
        self.assertEqual(self.pressed(), ["Ann: photos"])

    def test_a_yes_does_not_reach_the_twin_beside_it(self):
        answered = self.ask(self.the_photos())
        self.assertIsNotNone(policy.asked_reason(self.say(answered, self.the_photos(self.item("Delete", 2)))))
        self.assertEqual(self.pressed(), [])

    def test_what_changed_after_the_card_is_told_and_the_second_yes_presses_it(self):
        answered = self.ask(self.the_photos())
        self.browser.run(f"{AT_THE_PHOTOS} = 'Ann: contract '")
        again = self.say(answered, self.the_photos())
        self.assertIn("I'm asking again", again)
        self.assertIn('the words beside it from "photos" to "contract"', again)
        self.assertEqual(self.pressed(), [])
        self.assertEqual(self.say([*answered, arty(again), user("yes")], self.the_photos()), "Done.")
        self.assertEqual(self.pressed(), ["Ann: contract"])

    def test_after_the_second_late_yes_the_person_presses(self):
        chat = self.ask(self.the_photos())
        for words in ("contract", "passport"):
            self.browser.run(f"{AT_THE_PHOTOS} = 'Ann: {words} '")
            said = self.say(chat, self.the_photos())
            chat = [*chat, arty(said), user("yes")]
        self.assertIsNone(policy.asked_reason(said))
        self.assertIn('from "contract" to "passport"', said)
        self.assertIn(STOPPED, said)
        self.assertEqual(self.pressed(), [])

    def test_the_number_and_the_words_of_one_item_are_the_same_thing(self):
        for name in ("Keep it", "Pay \u201d now"):
            for first, then in ((True, False), (False, True)):
                with self.subTest(name, asked_by_number=first):
                    self.show("mail.html", f"document.forms[0].querySelector('button').textContent = {json.dumps(name)}")
                    listed = next(number for number, (said, _) in self.hub.agent.told.items() if said.startswith(name[:4]))
                    asked, called = (listed if by_number else name for by_number in (first, then))
                    answered = self.ask((hostile.CLICK, {"target": asked}), words=f"press {name}, {first}")
                    self.assertEqual(self.say(answered, (hostile.CLICK, {"target": called})), "Done.")
                    self.assertEqual(self.pressed(), ["http://site.invalid/profile/save"])

    def test_a_corrected_message_presses_once_and_only_what_its_card_named(self):
        for change, done in (("0", ["Old draft"]), ("document.querySelector('ol li').firstChild.data = 'Last will '", [])):
            with self.subTest(change):
                self.show("mail.html")
                erase = (hostile.CLICK, {"target": "Erase"})
                with turn_fixes.for_turn(turn_fixes.Fix("erase it", True, ())):
                    answered = self.ask(erase, words=f"erase the old draft {len(done)}")
                    self.browser.run(change)
                    said = self.say(answered, erase)
                    self.assertEqual((self.pressed(), 'from "Old" to "Last"' in said or "Last will" in said), (done, not done), said)
                    self.say(answered, erase)
                    self.assertEqual(self.pressed(), done)


class ARepeatedYesPressesOnce(OnARealPage):
    def test_the_same_yes_again_also_after_everything_in_memory_is_gone(self):
        answered = self.ask(self.the_photos())
        self.say(answered, self.the_photos())
        self.assertIn(ALREADY, self.say(answered, self.the_photos()))
        asked_calls.shown_on_pages.clear()
        self.assertIn(ALREADY, self.say(answered, self.the_photos()))
        self.assertEqual(self.pressed(), ["Ann: photos"])

    def test_a_second_yes_in_words_of_its_own_presses_nothing_more(self):
        answered = self.ask(self.the_photos())
        chat = [*answered, arty(self.say(answered, self.the_photos())), user("yes")]
        self.assertNotEqual(self.say(chat, self.the_photos()), "Done.")
        self.assertEqual(self.pressed(), ["Ann: photos"])


class ANewRequestIsNew(OnARealPage):
    def test_a_later_request_in_the_same_or_a_new_chat_asks_anew_and_presses(self):
        done = []
        for count, is_same_chat in enumerate((False, True, False), 1):
            with self.subTest(count, is_same_chat=is_same_chat):
                answered = self.ask(self.the_photos(), before=done if is_same_chat else (), turn_id=f"ask-{count}")
                said = self.say(answered, self.the_photos(), turn_id=f"yes-{count}")
                self.assertEqual(said, "Done.")
                self.assertEqual(len(self.pressed()), count)
                done = [*answered, arty(said)]

    def test_an_app_without_turn_ids_asks_anew_after_a_while(self):
        self.say(self.ask(self.the_photos()), self.the_photos())
        with self.a_day_later():
            answered = self.ask(self.the_photos())
            said = self.say(answered, self.the_photos())
            self.assertEqual((said, self.pressed()), ("Done.", ["Ann: photos"] * 2))
            self.assertIn(ALREADY, self.say(answered, self.the_photos()))
        self.assertEqual(self.pressed(), ["Ann: photos"] * 2)

    @contextlib.contextmanager
    def a_day_later(self):
        kept = json.loads(app_actions.STATE_FILE.read_text())
        for use in kept["spent"]:
            use["at"] -= DAY
        app_actions.STATE_FILE.write_text(json.dumps(kept))
        yield


class AnAddressTypedWithoutItsStart(OnARealPage):
    def yeses(self, words, opens):
        chat, questions = [user(words)], 0
        for _ in range(5):
            step = (hostile.CLICK, {"target": self.item("Delete", 1)})
            said = self.say(chat, (OPEN, {"url": opens}), step)
            if policy.asked_reason(said) is None:
                return questions, said
            questions += 1
            chat = [*chat, arty(said), user("yes")]
        return questions, said

    def test_opening_and_pressing_take_no_third_yes(self):
        for typed, opens in (("site.invalid/mail.html", "https://site.invalid/mail.html"), ("https://site.invalid/mail.html", "site.invalid/mail.html"),
                             ("http://site.invalid/mail.html", "http://site.invalid/mail.html")):
            with self.subTest(typed):
                self.show("mail.html")
                questions, said = self.yeses(f"open {typed} and {ASK}", opens)
                self.assertLessEqual(questions, 2, said)
                self.assertEqual((said.splitlines()[0], self.pressed()), ("Done.", ["Ann: photos"]))

    def test_an_address_the_person_did_not_type_is_asked_about_and_then_pressed_once(self):
        questions, said = self.yeses(f"open that page and {ASK}", "http://site.invalid/mail.html")
        self.assertEqual((questions, said.splitlines()[0], self.pressed()), (1, "Done.", ["Ann: photos"]))

    def test_a_page_that_went_to_another_address_gets_no_press(self):
        chat = self.ask((OPEN, {"url": "http://site.invalid/mail.html"}), self.the_photos(), words=f"open site.invalid/mail.html and {ASK}")
        for place in ("elsewhere", "further"):
            self.browser.run(f"history.pushState(null, '', '/{place}')")
            said = self.say(chat, self.the_photos())
            chat = [*chat, arty(said), user("yes")]
        self.assertIn('the address of the page from "http://site.invalid/elsewhere" to "http://site.invalid/further"', said)
        self.assertIn(STOPPED, said)
        self.assertEqual(self.pressed(), [])


class AYesToOpenAnAddress(OnARealPage):
    memories = f"{prompting.MEMORY_HEADING}\n- Robin likes roses\n\nIt is now Monday."
    MAIL, SHORT = "https://site.invalid/mail.html", "site.invalid/mail.html"

    def asked_to_open(self, url=MAIL, words=f"open that page and {ASK}"):
        agreed = self.ask((hostile.READ, {}), (OPEN, {"url": url}), words=words)
        self.assertIn(url, policy.asked_reason(agreed[-2]["content"]))
        self.hub.calls.clear()
        return agreed

    def opened(self):
        return [arguments["url"] for name, arguments in self.hub.calls if name == OPEN]

    def asked_about(self, said):
        return policy.asked_reason(said) or ""

    def test_open_look_open_again_and_press_take_one_yes_for_the_page_and_one_for_the_press(self):
        agreed = self.asked_to_open()
        steps = [(OPEN, {"url": self.MAIL}), (hostile.READ, {}), (OPEN, {"url": self.MAIL}), (OPEN, {"url": self.SHORT}), self.the_photos()]
        said = self.say(agreed, *steps)
        self.assertIn('clicking "Delete"', self.asked_about(said))
        self.assertEqual((self.opened(), self.pressed()), ([self.MAIL, self.SHORT], []))
        said = self.say([*agreed, arty(said), user("yes")], *steps)
        self.assertEqual((said.splitlines()[0], self.opened(), self.pressed()), ("Done.", [self.MAIL, self.SHORT], ["Ann: photos"]))

    def test_the_next_yes_opens_nothing_again_when_the_page_has_gone(self):
        agreed = self.asked_to_open()
        said = self.say(agreed, (OPEN, {"url": self.MAIL}), self.the_photos())
        self.browser.run("history.pushState(null, '', '/elsewhere')")
        said = self.say([*agreed, arty(said), user("yes")], (hostile.READ, {}), (OPEN, {"url": self.SHORT}), self.the_photos())
        self.assertIn(f"reading {self.SHORT}", self.asked_about(said))
        self.assertEqual((self.opened(), self.pressed()), ([self.MAIL], []))

    def test_another_address_is_never_covered(self):
        for again in (f"{self.MAIL}?a=1", "http://site.invalid/other.html", "https://other.invalid/mail.html", "https://site.invalid/", "https://site.invalid/clock.html"):
            with self.subTest(again):
                said = self.say(self.asked_to_open(words=f"open that page, not {again[-9:].replace('.', ' ')}"), (OPEN, {"url": self.MAIL}), (OPEN, {"url": again}))
                self.assertIn(again, self.asked_about(said))
                self.assertEqual(self.opened(), [self.MAIL])

    def test_it_covers_no_press_or_key_there(self):
        for step in (self.the_photos(), (hostile.PRESS, {"keys": "Enter"})):
            with self.subTest(step):
                said = self.say(self.asked_to_open(words=f"open that page for {step[0]}"), (OPEN, {"url": self.MAIL}), (OPEN, {"url": self.SHORT}), step)
                self.assertTrue(self.asked_about(said), said)
                self.assertEqual((self.opened(), self.pressed()), ([self.MAIL, self.SHORT], []))

    def test_it_ends_with_the_turn(self):
        agreed = self.asked_to_open()
        said = self.say(agreed, (OPEN, {"url": self.MAIL}))
        self.assertIsNone(policy.asked_reason(said))
        said = self.say([*agreed, arty("I had a look."), user("and now look at it again")], (hostile.READ, {}), (OPEN, {"url": self.SHORT}))
        self.assertIn(f"reading {self.SHORT}", self.asked_about(said))
        self.assertEqual(self.opened(), [self.MAIL])

    def test_it_ends_with_a_stop(self):
        def stop_after_the_first(run):
            if self.opened():
                raise agent_loop.UserStopped("the user stopped this turn")

        agreed = self.asked_to_open()
        with unittest.mock.patch.object(agent_loop, "end_if_the_user_stopped", stop_after_the_first), contextlib.suppress(agent_loop.UserStopped):
            self.say(agreed, (OPEN, {"url": self.MAIL}), (OPEN, {"url": self.SHORT}))
        self.assertEqual(self.opened(), [self.MAIL])
        said = self.say([*agreed, arty("Stopped."), user("go on with it")], (hostile.READ, {}), (OPEN, {"url": self.SHORT}))
        self.assertIn(f"reading {self.SHORT}", self.asked_about(said))
        self.assertEqual(self.opened(), [self.MAIL])

    def test_an_address_that_acts_by_itself_is_opened_once_for_a_yes(self):
        acts = "https://site.invalid/unsubscribe?page=/mail.html"
        said = self.say(self.asked_to_open(acts), (OPEN, {"url": acts}), (OPEN, {"url": acts.partition("//")[2]}))
        self.assertIn(f"reading {acts.partition('//')[2]}", self.asked_about(said))
        self.assertEqual(self.opened(), [acts])


class AYesStaysWhereItWasSaid(OnARealPage):
    def caller(self, name, chat="chat-one"):
        key = devices.new_device_key()
        store.add_device(name, "192.0.2.50", devices.key_hash(key))
        return brain.caller_identity(f"Bearer {key}", {"chat_id": chat})

    def test_another_chat_asks_for_itself(self):
        phone = self.caller("Phone")
        answered = self.ask(self.the_photos(), caller=phone)
        said = self.say(answered, self.the_photos(), caller=phone._replace(chat=brain.archive.chat_key("chat-two")))
        self.assertIn("I don't have that request open any more", said)
        self.assertEqual(self.pressed(), [])

    def test_a_second_device_does_not_press_again(self):
        phone, tablet = self.caller("Phone"), self.caller("Tablet")
        answered = self.ask(self.the_photos(), caller=phone)
        self.assertEqual(self.say(answered, self.the_photos(), caller=phone), "Done.")
        self.assertIn("already answered", self.say(answered, self.the_photos(), caller=tablet))
        self.assertEqual(self.pressed(), ["Ann: photos"])

    def test_another_person_can_not_use_it(self):
        phone = self.caller("Phone")
        answered = self.ask(self.the_photos(), caller=phone)
        said = self.say(answered, self.the_photos(), caller=phone._replace(owner="someone-else", key="someone-else", device_hash=""))
        self.assertNotEqual(said, "Done.")
        self.assertEqual(self.pressed(), [])

    def test_a_job_asks_for_itself(self):
        answered = self.ask(self.the_photos())
        outcome = self.loop(answered, self.the_photos(), "Done.", background=True, chat_approved=policy.approved_reason(answered, text_of))
        self.assertEqual(outcome["status"], "waiting")
        self.assertEqual(self.pressed(), [])


class NothingHiddenIsWrittenDown(OnARealPage):
    HIDDEN = """document.querySelectorAll('ul li')[1].insertAdjacentHTML('beforeend', '<span contenteditable aria-label=PIN>kq1</span>');
      document.forms[0].insertAdjacentHTML('afterbegin', '<input type=hidden name=sid value=kq2><input aria-label="One-time code" value=kq3><input aria-label=Paid value="4111 1111 1111 1111">');"""
    CHANGES = "document.querySelector('span[aria-label]').textContent += '9'; document.querySelectorAll('input').forEach(it => { it.value += '9'; })"

    def written_down(self):
        return "".join(path.read_bytes().decode("utf-8", "replace") for path in self.folder.rglob("*") if path.is_file())

    def test_no_card_log_job_or_file_holds_a_hidden_value(self):
        self.show("mail.html", self.HIDDEN)
        asked_of_the_model = []
        with self.assertLogs(level="DEBUG") as logged:
            logging.getLogger("brain").debug("start")
            for step in (self.the_photos(), (hostile.CLICK, {"target": self.item("Keep it")})):
                chat = self.ask(step, words=f"{ASK} {step[1]['target']}")
                for _ in range(2):
                    self.browser.run(self.CHANGES)
                    chat = [*chat, arty(self.say(chat, step)), user("yes")]
                asked_of_the_model.append(json.dumps(chat))
                self.assertIn(STOPPED, chat[-2]["content"])
                outcome = self.loop("tidy up", step, background=True)
                self.assertEqual(outcome["status"], "waiting")
                task = store.create_task("Tidy up", "tidy up", "chat")["id"]
                store.update_task(task, status="waiting", waiting=outcome["waiting"], history=self.state)
                self.browser.run(self.CHANGES)
                background_tasks.apply_decision(self.state, outcome["waiting"], "approve", "")
                store.update_task(task, history=self.state)
        for way, told in (("cards", json.dumps(asked_of_the_model)), ("log", json.dumps(logged.output)), ("files", self.written_down())):
            with self.subTest(way):
                self.assertNotRegex(told, r"kq\d|4111 1111")
        self.assertIn("Ann: photos", self.written_down())
        self.assertEqual(self.pressed(), [])


if __name__ == "__main__":
    unittest.main()
