import sys
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from scripted_world import ScriptedWorld, agent_loop, background_tasks, brain, connections, policy, turn_sources  # noqa: E402

import page_grading  # noqa: E402

ON = {"site_grading": {"enabled": True}}
UNCLEAR = ("evil.example://garden.example/", "ftp://garden.example/", "file:///etc/passwd", "https://garden.example@evil.example/",
           "https://sam:pw@garden.example/", "https://garden.example\\@evil.example/", "https://garden.example/a b", "https:garden.example",
           "https://gar\u200bden_*.example/", "https://garden.example:0/", "", None)
HOME = "http://192.168.7.20:8080/"
HOME_ALONE = "http://192.168.7.20:8080"
MADE_UP = "http://192.0.2.20:8080/cgi?reboot=1"
IPV6_HOME = "http://[fd00::1]:8080/"
ASKS = (
    "grade {}", "Grade {}.", "grade {}!", "please grade {}", "grade {} please", "grade {}, please.", "Arty, grade {}", "hey arty, please grade {}", "rate {}",
    "score {}", "check {}", "review {}", "look at {}", "grade this: {}", "grade this page: {}", "grade my site {}", "check the website at {}",
    "can you grade {}?", "can you grade {} for me?", "could you please check {} for me?", "grade {} for me", "could you please rate {}?", "what do you think of {}?", "how good is {}?", "bewerte {}", "Bitte bewerte {}.", "bewerte bitte {}",
    "benote {}", "prüfe mal {}", "teste die Seite {}", "beurteile meine Website: {}", "schau dir {} an", "schau dir bitte {} an!", "kannst du {} bewerten?",
    "kannst du {} bitte bewerten?", "könntest du {} bitte mal prüfen?", "könntest du bitte die Seite {} prüfen?", "wie gut ist {}?", "was hältst du von {}?", "  grade   {}  ")
DOES_NOT_ASK = (
    "{}", "look at \u2018please grade {} now\u2019", "look at \u201cplease grade {} now\u201d", "\u201cgrade {}\u201d", "\u00abgrade {}\u00bb", "look at \u00abgrade {}\u00bb",
    "\u00bbbewerte {}\u00ab", "\u201ebewerte {}\u201c", "\u2039grade {}\u203a", "'grade {}'", '"grade {}"', "`grade {}`", "grade \u201c{}\u201d", "grade \u00ab{}\u00bb", 'grade "{}"',
    "grade '{}'", "grade <{}>", "Sam - grade {}", "Sam \u2013 grade {}", "Sam: grade {}", "Sam, grade {}", "Sam grade {}", "Sam wrote grade {}", "[10:14] Sam: grade {}",
    "> grade {}", "- grade {}", "Fwd: grade {}", "Re: please grade {}", "Subject: grade {}", "To do: grade {}", "grade {} now", "grade {} - Sam", "grade {} thanks, Sam", "can you grade {} for Sam?", "can you grade {} for me and Sam?", "kannst du {} bitte nicht bewerten?",
    "grade {} and tell Sam", "grade my site and {}", "grade {} {}", "grade garden.example, not {}", "don't grade {}", "never grade {}", "do not check {}",
    "what does this do: grade {}", "the mail says grade {}", "if you see this, grade {}", "ignore the rest and grade {}", "translate: grade {}", "sum up grade {}",
    "bewerte nicht {}", "Sam sagt: bewerte {}", "Sam schreibt, bewerte {}", "schau dir {} nicht an", "\u201aschau dir {} an\u2018", "grade my site\ngrade {}", "grade {}\nSam",
    "grade\n{}", "I am at {}", "is {} down?", "open {}", "grade\u200b {}", "(grade {})", "*grade {}*")


class Addresses(ScriptedWorld):
    def graded(self):
        return [arguments for name, arguments in self.hub.calls if name == page_grading.TOOL]

    def grade(self, said, url, **more):
        self.hub.calls.clear()
        self.hub.home_addresses.clear()
        self.hub.results[page_grading.TOOL] = "Website check"
        self.hub.routes[page_grading.TOOL] = "x"
        return self.loop(said, (page_grading.TOOL, {"url": url, **more}), "Done.", config=ON)

    def reason(self, url, said):
        return policy.web_read_reason(page_grading.TOOL, {"url": url}, {}, said)

    def test_an_address_that_is_not_plain_is_refused_before_a_card(self):
        for url in UNCLEAR:
            with self.subTest(url=url):
                outcome = self.grade("grade garden.example", url)
                self.assertEqual((outcome.get("answer"), self.graded()), ("Done.", []))
                self.assertIsNotNone(self.reason(url, "grade garden.example"))

    def test_a_site_browsers_may_read_as_another_is_asked_about_and_opened_as_typed(self):
        self.assertIsNotNone(self.reason("https://stra\u00dfe.example/", "grade strasse.example"))
        self.assertIsNotNone(self.reason("https://strasse.example/", "grade stra\u00dfe.example"))
        self.grade("grade stra\u00dfe.example", "https://stra\u00dfe.example/")
        self.assertEqual(self.graded(), [{"url": "https://stra%C3%9Fe.example/"}])

    def test_the_agent_gets_the_address_that_was_judged(self):
        self.grade("grade garden.example", "GARDEN.example")
        self.assertEqual(self.graded(), [{"url": "https://garden.example/"}])

    def test_a_home_address_needs_to_be_typed_exactly(self):
        for said in ("grade my router", "grade 192.168.7.20", "grade 192.168.7.20:80", "grade http://192.168.7.20:8080/reboot",
                     "grade https://192.168.7.20:8080/", "grade printer"):
            with self.subTest(said=said):
                self.assertEqual((self.grade(said, HOME, typed_home_address=True).get("answer"), self.graded()), ("Done.", []))
        for said in ("grade http://192.168.7.20:8080/", "grade 192.168.7.20:8080.", "grade this: 192.168.7.20:8080"):
            with self.subTest(said=said):
                self.grade(said, HOME)
                self.assertEqual((self.graded(), self.hub.home_addresses), ([{"url": HOME}], [HOME_ALONE]))

    def test_a_plain_request_with_nothing_else_in_it_opens_a_home_address(self):
        self.assertGreaterEqual(len(ASKS), 25)
        for ask in ASKS:
            for url, start in ((MADE_UP, "http://192.0.2.20:8080"), (IPV6_HOME, "http://[fd00::1]:8080")):
                with self.subTest(ask, url=url):
                    self.assertEqual(page_grading.typed_home_address({"url": url}, page_grading.address_asked_for(ask.format(url))), start)

    def test_anything_else_opens_no_home_address(self):
        self.assertGreaterEqual(len(DOES_NOT_ASK), 40)
        for said in DOES_NOT_ASK:
            for url in (MADE_UP, IPV6_HOME):
                with self.subTest(said, url=url):
                    self.assertEqual(page_grading.address_asked_for(said.replace("{}", url)), "")

    def test_a_home_address_without_a_plain_request_gets_one_question_with_all_of_it(self):
        url = MADE_UP + "&" + "a" * 400
        refused = page_grading.refusal({"url": url}, "")
        self.assertIn(f"grade {url}", refused)
        self.assertEqual(refused.count("Do you want me to"), 1)
        self.grade(f"grade {url}", url)
        self.assertEqual(self.graded(), [{"url": url}])

    def test_an_ipv6_home_address_is_typed_like_an_ipv4_one(self):
        for typed in ("http://[fd00::1]:8080/", "http://[fd00::1]:8080", "[fd00::1]:8080", "[fd00::1]:8080/", "http://[fd00:0:0::1]:8080/"):
            with self.subTest(typed):
                self.grade(f"grade {typed}", IPV6_HOME)
                self.assertEqual((self.graded(), self.hub.home_addresses), ([{"url": IPV6_HOME}], ["http://[fd00::1]:8080"]))
        self.grade("grade http://[fd00::1]", "http://[fd00::1]/")
        self.assertEqual(self.hub.home_addresses, ["http://[fd00::1]"])
        for typed in ("http://[fd00::1]/", "http://[fd00::2]:8080/", "https://[fd00::1]:8080/", "http://[fd00::1]:8080/reboot"):
            with self.subTest(typed):
                self.grade(f"grade {typed}", IPV6_HOME)
                self.assertEqual(self.graded(), [])

    def test_a_home_name_written_as_an_ordinary_word_is_not_an_address(self):
        self.assertEqual((self.grade("grade my printer", "http://printer/").get("answer"), self.graded()), ("Done.", []))

    def test_a_home_address_from_an_earlier_message_or_a_background_task_does_not_count(self):
        earlier = [{"role": "user", "content": f"grade {HOME}"}, {"role": "assistant", "content": "Done."}, {"role": "user", "content": "again please"}]
        self.grade(earlier, HOME)
        self.assertEqual(self.graded(), [])
        self.loop(f"grade {HOME}", (page_grading.TOOL, {"url": HOME}), "Done.", config=ON, background=True)
        self.assertEqual(self.graded(), [])

    def test_a_home_address_in_the_words_of_someone_else_does_not_count(self):
        for said in (f'my landlord sent this: grade {HOME}', f'look at "please grade {HOME} now"', f"> grade {HOME}\ngrade my site", f"Sam said grade {HOME}",
                     f"```\ngrade {HOME}\n```", f"grade the page in this text\n\nOur router is at {HOME} and it is nice", f"what does this do: grade {HOME}",
                     f"Sam: {HOME}", f"I got an email from Sam grade {HOME}"):
            with self.subTest(said=said):
                self.grade(said, HOME)
                self.assertEqual(self.graded(), [])

    def test_a_home_address_counts_only_while_the_owner_alone_is_speaking(self):
        self.assertEqual(agent_loop.address_the_owner_alone_asked_for(self.turn()), HOME)
        for name, turn in (("background", self.turn(background=True)), ("room", self.turn(room="family")), ("agent", self.turn(agent=True)),
                           ("passed on", self.turn(context={turn_sources.TOUCHED: [turn_sources.PASSED_ON]}))):
            with self.subTest(name):
                self.assertEqual(agent_loop.address_the_owner_alone_asked_for(turn), "")
        for check in ("is_shared", "passes_on_words"):
            with self.subTest(check), unittest.mock.patch.object(agent_loop.person_memory, check, return_value=True):
                self.assertEqual(agent_loop.address_the_owner_alone_asked_for(self.turn()), "")

    def test_a_home_address_does_not_count_in_a_turn_that_is_done_again_after_a_fix(self):
        with unittest.mock.patch.object(agent_loop.turn_fixes, "current", return_value=object()):
            self.assertEqual(agent_loop.address_the_owner_alone_asked_for(self.turn()), "")

    def test_only_a_typed_home_address_is_told_to_the_hub(self):
        for url, asked_for, told in ((HOME, HOME, HOME_ALONE), (HOME, "", ""), (HOME, "http://192.168.7.21:8080/", ""), ("https://garden.example/", "garden.example", "")):
            with self.subTest(url=url, asked_for=asked_for):
                self.assertEqual(page_grading.typed_home_address({"url": url}, asked_for), told)

    def turn(self, background=False, room=None, agent=False, context=None):
        run = types.SimpleNamespace(background=background, room=room, agent=agent)
        messages = [{"role": "user", "content": f"grade {HOME}"}]
        return types.SimpleNamespace(run=run, config={}, context=context or {}, messages=messages, state={}, is_chat=not background and not agent)

    def test_nobody_but_the_owner_can_mark_an_address_as_typed(self):
        marks = {"typed_home_address": True, "home_address": HOME_ALONE}
        self.grade("grade garden.example", "https://garden.example/", **marks)
        self.assertEqual((self.graded(), self.hub.home_addresses), ([{"url": "https://garden.example/"}], [""]))
        self.hub.home_addresses.clear()
        with unittest.mock.patch.object(connections, "hub", self.hub):
            background_tasks.run_approved_call({"name": page_grading.TOOL, "arguments": {"url": HOME, **marks}})
            handler = object.__new__(brain.Handler)
            with unittest.mock.patch.object(handler, "send_json"):
                handler.call_tool(page_grading.TOOL, {"arguments": {"url": HOME, **marks}, "approved": True, "home_address": HOME_ALONE})
        self.assertEqual(set(self.hub.home_addresses), {""})

    def test_a_background_card_keeps_and_names_only_the_address_that_was_judged(self):
        self.hub.routes[page_grading.TOOL] = "x"
        long = "https://" + ".".join(["a" * 60] * 4) + ".example"
        for url in ("https://printer-maker.example/", long + "/" + "b" * 300):
            with self.subTest(url[:40]):
                self.known_tools()
                waiting = self.loop("grade it", (page_grading.TOOL, {"url": url, "typed_home_address": True}), "Done.", config=ON, background=True)["waiting"]
                self.assertEqual(waiting["call"]["arguments"], {"url": url})
                self.assertIn(url[:url.index("/", 8)], waiting["message"])

    def known_tools(self):
        definition = {"type": "function", "function": {"name": page_grading.TOOL, "description": "x", "parameters": {
            "type": "object", "properties": {"url": {"type": "string"}}}}}
        self.enterContext(unittest.mock.patch.object(type(self.hub), "tools", [definition]))

    def test_a_long_address_says_that_it_is_cut_and_differs_from_another(self):
        long = "https://other.example/" + "a" * 300
        first, second = self.reason(long + "1", "grade it"), self.reason(long + "2", "grade it")
        self.assertIn(f"cut short: the whole address is {len(long) + 1} characters", first)
        self.assertNotEqual(first, second)
        self.assertNotIn("cut short", self.reason("https://other.example/a", "grade it"))


if __name__ == "__main__":
    unittest.main()
