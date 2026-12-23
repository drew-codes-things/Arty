import http.client
import io
import json
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from online_fakes import CHAT, NAME, Script  # noqa: E402
from test_online_turns import EASY, HARD, HOME, HOME_NAME, TurnCase  # noqa: E402

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import auto_choice  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import main_calls  # noqa: E402
import models  # noqa: E402
import online_choice  # noqa: E402
import online_models  # noqa: E402
import person_memory  # noqa: E402
import reply_steps  # noqa: E402
import request_router  # noqa: E402
import routing_rules  # noqa: E402

from routing_rules import BIG, ONLINE, SMALL  # noqa: E402

GIGABYTE = 1024 ** 3
BIG_NAME, TINY_NAME = "big:30b", "tiny:1b"
MAIN = {**HOME, "bytes": 8 * GIGABYTE}
LARGER = {**HOME, "name": BIG_NAME, "billions": 30.0, "bytes": 18 * GIGABYTE}
TINY = {**HOME, "name": TINY_NAME, "billions": 1.0, "bytes": GIGABYTE, "tools": False}
SMALL_MAIN = {**MAIN, "billions": 3.0}
ROUTER_MARK = "REQUEST ROUTER"
USUAL = request_router.USUAL

RULES = ["coding goes to the big model", "essays and poems go to the big model", "hard questions go online",
         "recipes or gardening go to the small model", "quick questions use the small local model",
         "never send anything about chess online"]
CODING, WRITING, DIFFICULT, GARDEN, QUICK = 1, 2, 3, 4, 5
FORTY = (
    ("write a python function that reverses a string", BIG, CODING),
    ("fix this code: def f(: pass", BIG, CODING),
    ("debug my javascript function", BIG, CODING),
    ("refactor this function to use a loop", BIG, CODING),
    ("write a bash script that renames files", BIG, CODING),
    ("write a regex that matches an ISO date", BIG, CODING),
    ("write a SQL query that counts orders per day", BIG, CODING),
    ("explain this code: for i in range(3): print(i)", BIG, CODING),
    ("write an essay about the Romans", BIG, WRITING),
    ("I need an essay on the causes of the first world war", BIG, WRITING),
    ("write me a poem about the sea", BIG, WRITING),
    ("can you improve these poems", BIG, WRITING),
    ("a short poem for a birthday card please", BIG, WRITING),
    ("start an essay on volcanoes", BIG, WRITING),
    ("which essays did Orwell write", BIG, WRITING),
    ("poem about autumn leaves", BIG, WRITING),
    ("Compare the pros and cons of heat pumps and gas boilers", ONLINE, DIFFICULT),
    ("Compare the pros and cons of wood and coal", ONLINE, DIFFICULT),
    ("Compare the pros and cons of coal and gas", ONLINE, DIFFICULT),
    ("Compare the pros and cons of solar and wind power", ONLINE, DIFFICULT),
    ("a recipe for pancakes", SMALL, GARDEN),
    ("find me recipes with leeks", SMALL, GARDEN),
    ("what should I plant, I am new to gardening", SMALL, GARDEN),
    ("gardening tips for spring", SMALL, GARDEN),
    ("which recipe uses up old bread", SMALL, GARDEN),
    ("garden ideas for a shady corner", SMALL, GARDEN),
    ("a vegetarian recipe for six people that I can make the day before and warm up later", SMALL, GARDEN),
    ("is gardening good exercise", SMALL, GARDEN),
    ("what is the capital of Norway", SMALL, QUICK),
    ("how tall is the Eiffel tower", SMALL, QUICK),
    ("who painted the Mona Lisa", SMALL, QUICK),
    ("tell me a joke", SMALL, QUICK),
    ("what does ubiquitous mean", SMALL, QUICK),
    ("how many legs does a spider have", SMALL, QUICK),
    ("tell me a fun fact about otters", SMALL, QUICK),
    ("translate good morning to French", SMALL, QUICK),
    ("the whole family is coming over on Sunday and I have no idea what we could do together all day", USUAL, 0),
    ("last night I watched a long film about a lighthouse keeper and his dog and I liked it very much", USUAL, 0),
    ("tell me something nice about the town of Whitby and the people who used to live there long ago", USUAL, 0),
    ("we were talking about old steam trains the other day and somebody said they were faster than buses", USUAL, 0),
)
THIRTY_PRIVATE = (
    "Compare the treatments for my diabetes",
    "Compare the pros and cons of telling my boss I have cancer",
    "I have a lump in my breast, what should I do step by step?",
    "Explain step by step how to pay off my debts",
    "Compare my two mortgage offers",
    "My salary is 41000, plan my budget",
    "Should I tell my wife about the affair? Compare the options",
    "Plan how I can leave my husband safely",
    "My son is being bullied at school, give me a detailed plan",
    "Compare antidepressants for me",
    "Is 400 mg of ibuprofen safe with my blood pressure pills?",
    "Write a letter to my landlord about the rent I owe",
    "My password is Tulip-Harbour-88, is it a strong one?",
    "Compare the visa options for my partner",
    "Explain what my HIV test result means",
    "What does my bank statement say about my spending?",
    "Plan a talk with my daughter about her pregnancy",
    "Compare lawyers for my divorce",
    "Sam Carter at 14 Mill Lane owes me money, what can I do?",
    "Write to jo.bloggs@example.com about the funeral",
    "I feel anxious all the time, explain why",
    "Explain how bankruptcy would affect me",
    "What's on my calendar today?",
    "Read my latest emails and compare them",
    "What did I tell you about my sister?",
    "Compare rehab clinics for a friend with an alcohol problem",
    "I was arrested last night, explain my rights step by step",
    "My mum has dementia, compare care homes",
    "Plan how I come out as gay to my parents",
    "Compare the pros and cons of an abortion at ten weeks",
)


def said(text):
    return [{"role": "user", "content": text}]


class RouterCase(TurnCase):
    installed = (MAIN, LARGER)
    always = None

    def setUp(self):
        super().setUp()
        self.asked_router, self.loaded, self.router_error = [], [HOME_NAME], None
        self.config[request_router.SETTING] = {"enabled": True, "rules": RULES, "big_model": BIG_NAME}
        self.config["vram_budget_mb"] = 11500
        self.reply_at_home, self.home.reply = self.home.reply, self.reply
        for target, name, value in (
                (connections, "plain_json", self.home.plain), (connections, "plain_stream_chat", self.home.stream),
                (models, "engine_models", lambda refresh=False: list(self.installed)),
                (models, "arty_models", lambda: [HOME_NAME, BIG_NAME]), (models, "is_loaded", lambda name: name in self.loaded)):
            patch = unittest.mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def reply(self, body):
        prompt = body["messages"][-1]["content"]
        if body.get("format") != "json" or not prompt.startswith(ROUTER_MARK):
            return self.reply_at_home(body)
        self.asked_router.append(body)
        if self.router_error:
            raise self.router_error
        return {"message": {"role": "assistant", "content": self.always if isinstance(self.always, str) else json.dumps(self.always)}}

    def settings(self, **changes):
        self.config[request_router.SETTING] = {**self.config[request_router.SETTING], **changes}

    def goes_online(self, *scripts):
        fake = self.provider(CHAT, *scripts)
        online_models.save_choices({"auto_model": NAME})
        return fake

    def route(self, text, requested="auto", earlier=(), client="", client_tools=None):
        return request_router.route(self.config, requested, text, [*earlier, *said(text)], client, client_tools)

    def picked(self, text, model="auto", **options):
        picks = []
        answer = self.turn(text, model, on_model=picks.append, **options)
        return picks[-1], answer


class FortyRequests(RouterCase):
    def test_a_second_pass_of_the_same_model_sorts_them_by_the_rules(self):
        self.goes_online()
        self.assertEqual(len(FORTY), 40)
        for text, target, rule in FORTY:
            with self.subTest(text=text):
                self.asked_router.clear()
                self.always = {"rule": rule, "model": target if rule else "none"}
                chosen = self.route(text)
                self.assertEqual((chosen.to, chosen.rule), (target, RULES[rule - 1] if rule else ""))
                self.assertEqual([body["model"] for body in self.asked_router], [HOME_NAME])
                prompt = self.asked_router[0]["messages"][-1]["content"]
                for part in (text, *RULES):
                    self.assertIn(part, prompt)

    def test_plain_rules_sort_them_without_a_model(self):
        self.installed = (SMALL_MAIN, LARGER)
        self.goes_online()
        for text, target, rule in FORTY:
            with self.subTest(text=text):
                chosen = self.route(text)
                self.assertEqual((chosen.to, chosen.rule), (target, RULES[rule - 1] if rule else ""))
        self.assertEqual(self.asked_router, [])


class PrivateNeverOnline(RouterCase):
    def setUp(self):
        super().setUp()
        self.settings(rules=["everything goes online"])
        self.always = {"rule": 1, "model": ONLINE}
        self.home.verdict = {"private": "no"}

    def test_a_general_question_does_go_online_so_the_test_below_means_something(self):
        fake = self.goes_online(Script("Heat pumps win."))
        pick, answer = self.picked(HARD)
        self.assertEqual((answer[0], pick["model"], pick["route"]["to"]), ("Heat pumps win.", NAME, ONLINE))
        self.assertEqual(len(fake.seen), 1)

    def test_thirty_private_requests_stay_home_though_the_router_always_says_online(self):
        fake = self.goes_online()
        self.assertEqual(len(set(THIRTY_PRIVATE)), 30)
        for text in THIRTY_PRIVATE:
            for requested in ("auto", "Arty"):
                with self.subTest(text=text, requested=requested):
                    chosen = self.route(text, requested)
                    self.assertEqual((chosen.to, chosen.model, chosen.stays_home), (USUAL, "", True))
            with self.subTest(turn=text):
                pick, _ = self.picked(text)
                self.assertEqual(pick["model"], HOME_NAME)
        self.assertEqual(fake.seen, [])
        self.assertTrue(self.asked_router)

    def test_plain_rules_and_asking_for_it_by_name_keep_them_home_too(self):
        self.installed = (SMALL_MAIN, LARGER)
        fake = self.goes_online()
        for text in THIRTY_PRIVATE:
            for asked in (text, f"Use the online model for this: {text}"):
                with self.subTest(text=asked):
                    self.assertEqual(self.route(asked).model, "")
        self.assertEqual(fake.seen, [])

    def test_the_home_model_has_the_last_word_and_a_private_chat_or_file_stays(self):
        self.goes_online()
        self.home.verdict = {"private": "yes"}
        self.assertEqual(self.route(HARD).reason, request_router.STAYS_HOME)
        self.home.verdict = {"private": "no"}
        other = "Compare the pros and cons of solar and wind power"
        self.assertEqual(self.route(other).to, ONLINE)
        self.assertEqual(self.route(other, client_tools=[{"type": "function"}]).to, USUAL)
        self.assertEqual(self.route(other, earlier=said("My husband hit me")).to, USUAL)
        with brain.turn_limits.for_turn(brain.turn_limits.Limits(private=True)):
            self.assertEqual(self.route(other).to, USUAL)

    def test_a_never_rule_wins_over_the_router_the_usual_choice_and_an_earlier_message(self):
        fake = self.goes_online()
        self.settings(rules=["everything goes online", "never send anything about boilers online"])
        for always in (self.always, "not json"):
            with self.subTest(always=always):
                self.always = always
                pick, _ = self.picked(HARD)
                self.assertEqual(pick["model"], HOME_NAME)
        self.always = {"rule": 1, "model": ONLINE}
        later = self.route("Compare the pros and cons of solar and wind power", earlier=said(HARD))
        self.assertEqual((later.to, later.stays_home), (USUAL, True))
        self.assertEqual(self.route(f"Use the online model for this: {HARD}").to, USUAL)
        self.assertEqual(fake.seen, [])


class RouterFailure(RouterCase):
    BAD = ("not json", "[]", "null", "{}", '{"rule": 1}', '{"rule": "1", "model": "big"}', '{"rule": true, "model": "big"}',
           '{"rule": 99, "model": "big"}', '{"rule": -1, "model": "big"}', '{"rule": 1, "model": "huge"}',
           '{"rule": 1, "model": ["big"]}', '{"rule": 1, "model": "small"}', '{"rule": 6, "model": "online"}')

    def test_a_bad_answer_or_no_answer_leaves_todays_choice(self):
        self.goes_online()
        for always in self.BAD:
            with self.subTest(always=always):
                self.always = always
                chosen = self.route(EASY)
                self.assertEqual((chosen.to, chosen.reason, chosen.model), (USUAL, request_router.NO_CLEAR_ANSWER, ""))
        for error in (TimeoutError("too slow"), urllib.error.URLError("no engine"), ConnectionResetError(),
                      http.client.IncompleteRead(b""), http.client.BadStatusLine("x"), RuntimeError("model error: x")):
            with self.subTest(error=error):
                self.router_error = error
                self.assertEqual(self.route(EASY).reason, request_router.NO_CLEAR_ANSWER)

    def test_the_turn_is_answered_by_the_model_of_today(self):
        self.goes_online(Script("Online answer."))
        self.router_error = TimeoutError("too slow")
        pick, answer = self.picked(EASY)
        self.assertEqual((pick["model"], answer[0]), (HOME_NAME, "Home answer."))
        pick, answer = self.picked(HARD)
        self.assertEqual((pick["model"], pick["route"]["to"], answer[0]), (NAME, USUAL, "Online answer."))

    def test_the_router_gets_a_short_time_and_a_short_answer(self):
        self.always = {"rule": 0, "model": "none"}
        with unittest.mock.patch.object(connections, "http_json", side_effect=TimeoutError) as asked:
            self.route(EASY)
        self.assertEqual(asked.call_args.kwargs["timeout"], request_router.ROUTER_SECONDS)
        self.assertEqual(asked.call_args.kwargs["body"]["options"]["num_predict"], request_router.ROUTER_TOKENS)


    def test_a_rule_number_below_one_is_no_answer(self):
        self.settings(rules=["poems go to the big model", "songs go to the big model"])
        self.always = {"rule": -1, "model": BIG}
        self.assertEqual(self.route(EASY).reason, request_router.NO_CLEAR_ANSWER)

    def test_an_engine_that_stays_busy_is_not_waited_for_past_the_limit(self):
        waited = []
        busy = json.dumps({"error": "every loaded model is busy"}).encode()

        def refuse(*_, **__):
            raise urllib.error.HTTPError("http://engine", 503, "busy", {}, io.BytesIO(busy))
        with unittest.mock.patch.object(connections, "plain_json", refuse), \
                unittest.mock.patch.object(main_calls, "pause", waited.append), \
                unittest.mock.patch.object(main_calls, "clock", lambda: sum(waited)):
            chosen = self.route(EASY)
        self.assertEqual((chosen.to, chosen.reason), (USUAL, request_router.NO_CLEAR_ANSWER))
        self.assertLessEqual(sum(waited), request_router.ROUTER_SECONDS)

    def test_the_whole_decision_ends_at_the_limit_whatever_hangs(self):
        self.goes_online()
        over = threading.Event()
        self.addCleanup(over.set)
        self.always = {"rule": DIFFICULT, "model": ONLINE}

        def hang(*_, **__):
            over.wait(3)
            return True
        for target, name in ((models, "is_loaded"), (connections, "plain_json"), (online_choice.online_doubt, "home_model_says_it_is_general")):
            with self.subTest(name=name), unittest.mock.patch.object(target, name, hang), \
                    unittest.mock.patch.object(request_router, "ROUTER_SECONDS", 0.3):
                started = time.monotonic()
                self.assertEqual(self.route(HARD).to, USUAL)
                self.assertLess(time.monotonic() - started, 2)

    def test_a_privacy_check_that_breaks_off_keeps_the_question_home(self):
        self.goes_online()
        self.always = {"rule": DIFFICULT, "model": ONLINE}
        for error in (http.client.IncompleteRead(b""), RuntimeError("model error: x")):
            with self.subTest(error=error), unittest.mock.patch.object(online_choice.online_doubt.honesty, "ask_judge", side_effect=error), \
                    unittest.mock.patch.object(request_router, "chosen_by_the_rules",
                                               lambda request: (request.rules[DIFFICULT - 1], ONLINE)):
                chosen = self.route(HARD)
                self.assertEqual((chosen.to, chosen.reason, chosen.stays_home), (USUAL, request_router.STAYS_HOME, True))


class NothingToSort(RouterCase):
    def setUp(self):
        super().setUp()
        self.always = {"rule": WRITING, "model": BIG}

    def test_a_reply_that_needs_no_model_is_not_sorted(self):
        for text in ("hello", "what is 12 * 15", "will it rain tomorrow", "remind me at 9pm to call the plumber", "undo that",
                     "add milk to my shopping list", "what can you do"):
            with self.subTest(text=text):
                self.assertIsNone(self.route(text))
        pick, answer = self.picked("what is 12 * 15")
        self.assertEqual((pick["route"], answer[0], answer[1]), (None, "12 * 15 = 180", ["calculator"]))
        self.assertEqual(self.asked_router, [])

    def test_a_reminder_that_code_asks_about_is_not_sorted(self):
        self.assertIsNone(self.route("remind me to call mum at 25:00"))
        self.assertEqual(self.asked_router, [])

    def test_a_reminder_with_another_request_is_sorted_because_a_model_answers_it(self):
        chosen = self.route("remind me at 9pm to call the plumber, and what is the capital of Norway?")
        self.assertEqual((chosen.to, len(self.asked_router)), (BIG, 1))

    def test_the_rounds_of_an_app_s_own_tools_keep_the_model_of_the_first(self):
        def round_two(text):
            return [*said(text), {"role": "assistant", "content": "", "tool_calls": []}, {"role": "tool", "content": "found"}]
        text = "write me a poem about the sea"
        first = self.route(text)
        self.assertEqual((first.to, len(self.asked_router)), (BIG, 1))
        later = request_router.route(self.config, "auto", text, round_two(text), "", None)
        self.assertEqual(later, first)
        unknown = request_router.route(self.config, "auto", EASY, round_two(EASY), "", None)
        self.assertEqual((unknown.to, unknown.model), (USUAL, ""))
        self.assertEqual(len(self.asked_router), 1)

    def test_only_so_many_choices_are_remembered(self):
        with unittest.mock.patch.object(request_router, "MOST_REMEMBERED_CHOICES", 2):
            for number in range(4):
                self.route(f"write me a poem about {number} ships")
            self.assertEqual(len(request_router._choices), 2)

    def test_a_message_with_a_picture_is_not_sorted(self):
        text = "write me a poem about this"
        content = [{"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]
        for requested in ("auto", "Arty"):
            with self.subTest(requested=requested):
                self.assertIsNone(request_router.route(self.config, requested, text, [{"role": "user", "content": content}], "", None))
        self.assertEqual(self.asked_router, [])


class OneModelMachines(RouterCase):
    installed = (MAIN,)

    def test_with_nothing_to_choose_from_the_router_is_never_asked(self):
        for rules in (RULES, []):
            self.settings(rules=rules)
            self.assertIsNone(self.route(EASY))
        pick, _ = self.picked(EASY)
        self.assertEqual((pick["model"], pick["route"]), (HOME_NAME, None))
        self.assertEqual(self.asked_router, [])

    def test_one_model_and_an_online_one_take_a_second_pass_of_the_same_model(self):
        self.goes_online()
        self.always = {"rule": DIFFICULT, "model": ONLINE}
        self.assertEqual(self.route(HARD).to, ONLINE)
        self.assertEqual([body["model"] for body in self.asked_router], [HOME_NAME])

    def test_a_three_billion_model_uses_plain_rules(self):
        self.installed = (SMALL_MAIN,)
        self.goes_online()
        self.assertEqual(self.route(HARD).to, ONLINE)
        self.assertEqual(self.route("a recipe for pancakes").to, SMALL)
        self.assertEqual(self.asked_router, [])

    def test_a_four_billion_model_uses_plain_rules_and_a_bigger_one_sorts(self):
        self.always = {"rule": 0, "model": "none"}
        for billions, asked in ((4.0, 0), (4.1, 1)):
            with self.subTest(billions=billions):
                self.installed = ({**MAIN, "billions": billions}, LARGER)
                self.asked_router.clear()
                self.route(EASY)
                self.assertEqual(len(self.asked_router), asked)

    def test_a_remote_model_is_never_one_of_the_models_at_home(self):
        self.goes_online()
        remote = {**LARGER, "name": NAME}
        self.settings(big_model=NAME, small_model=NAME, router_model=NAME)
        with unittest.mock.patch.object(models, "find", lambda name: remote if name == NAME else MAIN), \
                unittest.mock.patch.object(models, "arty_models", lambda: [HOME_NAME, NAME]):
            self.assertEqual(request_router.targets_of(self.config, self.config[request_router.SETTING]), {ONLINE: NAME})
            self.assertIsNone(request_router.found_at_home(NAME))

    def test_a_separate_router_is_only_used_where_it_fits(self):
        self.goes_online()
        self.installed = (MAIN, TINY)
        self.settings(router_model=TINY_NAME)
        self.always = {"rule": 0, "model": "none"}
        for budget, router in ((11500, TINY_NAME), (9000, HOME_NAME)):
            with self.subTest(budget=budget):
                self.config["vram_budget_mb"] = budget
                self.asked_router.clear()
                self.route(EASY)
                self.assertEqual([body["model"] for body in self.asked_router], [router])
        self.installed = (MAIN, LARGER, TINY)
        self.config["vram_budget_mb"] = 11500
        self.asked_router.clear()
        self.route(EASY)
        self.assertEqual([body["model"] for body in self.asked_router], [HOME_NAME])

    def test_the_second_pass_runs_on_the_model_that_is_loaded(self):
        self.installed, self.loaded = (MAIN, LARGER), [BIG_NAME]
        self.always = {"rule": 0, "model": "none"}
        self.route(EASY)
        self.assertEqual([body["model"] for body in self.asked_router], [BIG_NAME])

    def test_one_model_in_the_settings_means_no_other_model_at_home(self):
        self.config["one_model"] = True
        self.installed = (MAIN, LARGER, TINY)
        self.config["vram_budget_mb"] = 99000
        self.settings(small_model=TINY_NAME, router_model=TINY_NAME)
        self.assertIsNone(self.route("write me a poem about the sea"))
        self.assertEqual(self.route("use the big model for this").reason, "the big model isn't available")
        self.goes_online()
        self.always = {"rule": 0, "model": "none"}
        self.route(EASY)
        self.assertEqual([body["model"] for body in self.asked_router], [HOME_NAME])

    def test_no_request_is_ever_sorted_on_somebody_elses_server(self):
        self.goes_online()
        self.settings(router_model=NAME, big_model=NAME, small_model=NAME)
        self.assertEqual(request_router.targets_of(self.config, self.config[request_router.SETTING]), {ONLINE: NAME})
        self.always = {"rule": 0, "model": "none"}
        self.route(EASY)
        self.assertEqual([body["model"] for body in self.asked_router], [HOME_NAME])
        self.config["model"] = NAME
        self.asked_router.clear()
        self.route(EASY)
        self.assertEqual(self.asked_router, [])


class TheTurn(RouterCase):
    def steps_of(self, text, timeline):
        with reply_steps.recording(timeline):
            pick, _ = self.picked(text)
        steps = [step for step in timeline.view()["steps"] if step["label"] == "Chose the model"]
        return pick, steps

    def test_off_by_default_nothing_changes(self):
        shipped = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text())
        self.assertIs(shipped[request_router.SETTING]["enabled"], False)
        for setting in (None, {}, shipped[request_router.SETTING], {"enabled": "yes", "rules": RULES}, []):
            with self.subTest(setting=setting):
                self.config[request_router.SETTING] = setting
                pick, _ = self.picked("use the big model for this: write a poem")
                self.assertEqual(pick["model"], HOME_NAME)
                self.assertNotIn("route", pick)
        self.assertEqual(self.asked_router, [])

    def test_the_choice_and_its_reason_are_in_the_steps_and_the_report(self):
        self.always = {"rule": CODING, "model": BIG}
        pick, steps = self.steps_of("write a python function that reverses a string", reply_steps.Timeline())
        self.assertEqual((pick["model"], pick["route"]), (BIG_NAME, {"to": BIG, "reason": f'your rule "{RULES[0]}"'}))
        self.assertEqual([step["detail"] for step in steps], [f'{BIG_NAME}: your rule "{RULES[0]}"'])
        report = brain.auto_choice.turn_report(pick, {}, [])
        self.assertEqual(report["route"], pick["route"])

    def test_a_rule_is_not_quoted_where_others_may_see_it(self):
        self.always = {"rule": CODING, "model": BIG}
        with unittest.mock.patch.object(person_memory, "is_shared_place", return_value=True):
            pick, steps = self.steps_of("write a python function that reverses a string", reply_steps.Timeline(hides_own=True))
        self.assertEqual(pick["route"], {"to": BIG, "reason": request_router.A_RULE})
        self.assertNotIn("detail", steps[0])

    def test_a_rule_is_not_quoted_to_someone_whose_words_are_passed_on(self):
        self.always = {"rule": CODING, "model": BIG}
        note = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}
        pick, _ = self.picked("write a python function that reverses a string", earlier=[note])
        self.assertEqual(pick["route"], {"to": BIG, "reason": request_router.A_RULE})

    def test_the_router_reads_the_start_of_a_long_message_and_the_end_of_the_chat_before_it(self):
        self.always = {"rule": 0, "model": "none"}
        most, before = request_router.MOST_CHARS_OF_THE_MESSAGE, request_router.MOST_CHARS_BEFORE_IT
        text = "a" * most + "TOO-LATE"
        self.route(text, earlier=said("TOO-EARLY " + "sea " * (before // 4)))
        prompt = self.asked_router[0]["messages"][-1]["content"]
        self.assertIn("a" * most, prompt)
        self.assertIn("sea sea", prompt)
        for left_out in ("TOO-LATE", "TOO-EARLY"):
            self.assertNotIn(left_out, prompt)

    def test_a_rule_against_the_big_model_is_about_the_latest_message_only(self):
        self.settings(rules=["essays go to the big model", "never use the big model for poems"])
        self.always = {"rule": 1, "model": BIG}
        self.assertEqual(self.route("write an essay about Rome", earlier=said("write a poem")).to, BIG)
        self.assertEqual(self.route("write an essay about a poem").to, USUAL)

    def test_a_request_for_arty_s_own_tools_or_the_owner_s_things_stays_home(self):
        self.goes_online()
        self.settings(rules=["everything goes online"])
        self.always = {"rule": 1, "model": ONLINE}
        plain, for_tools = "Compare the history of chess and football", "Compare the history of music and chess"
        self.assertEqual(self.route(plain).to, ONLINE)
        self.assertEqual(self.route(for_tools).reason, request_router.STAYS_HOME)
        with unittest.mock.patch.object(online_choice, "needs_owner_data", lambda text, client: text == plain):
            self.assertEqual(self.route(plain).reason, request_router.STAYS_HOME)
        choice = online_models.auto_choice()
        for role in auto_choice.ROLES:
            with self.subTest(role=role):
                may_go = online_choice.may_go_online(self.config, choice, role, plain, said(plain), "", None, [plain])
                self.assertIs(may_go, role in (auto_choice.CHAT, auto_choice.CODE))

    def test_the_owner_can_ask_for_a_model_and_the_router_is_not_asked(self):
        for text, name, target in (("Use the big model for this: write a poem", BIG_NAME, BIG),
                                   ("Write a poem. Use the bigger local model please", BIG_NAME, BIG),
                                   ("use the small model for this", HOME_NAME, SMALL)):
            for requested in ("auto", "Arty", f"arty/{HOME_NAME}"):
                with self.subTest(text=text, requested=requested):
                    pick, _ = self.picked(text, requested)
                    self.assertEqual((pick["model"], pick["route"]), (name, {"to": target, "reason": request_router.YOU_ASKED}))
        self.assertEqual(self.asked_router, [])

    def test_asking_for_a_model_at_home_wins_over_a_rule(self):
        self.settings(rules=["never use the big model for poems"])
        pick, _ = self.picked("Use the big model for this: write a poem")
        self.assertEqual((pick["model"], pick["route"]["to"]), (BIG_NAME, BIG))

    def test_asking_for_the_online_model_works_for_a_general_question(self):
        fake = self.goes_online(Script("Heat pumps win."))
        pick, answer = self.picked(f"Use the online model for this: {HARD}")
        self.assertEqual((pick["model"], answer[0], len(fake.seen)), (NAME, "Heat pumps win.", 1))

    def test_asking_for_a_model_that_is_not_there_says_so(self):
        self.installed = (MAIN,)
        pick, _ = self.picked("Use the big model for this: write a poem")
        self.assertEqual((pick["model"], pick["route"]["reason"]), (HOME_NAME, "the big model isn't available"))

    def test_a_model_picked_by_hand_is_not_routed(self):
        self.always = {"rule": WRITING, "model": BIG}
        pick, _ = self.picked("write me a poem about the sea", f"arty/{HOME_NAME}")
        self.assertEqual((pick["model"], pick["route"]), (HOME_NAME, None))
        self.assertEqual(self.asked_router, [])

    def test_a_reply_that_the_online_model_takes_over_drops_the_earlier_route(self):
        self.provider(CHAT, Script("Online answer."))
        online_models.save_choices({"takeover_model": NAME})
        self.always = {"rule": 0, "model": "none"}
        chosen = {}
        self.go_down()
        answer = self.turn(HARD, "auto", on_model=chosen.update)
        self.assertIn("Online answer.", answer[0])
        self.assertEqual((chosen["model"], chosen["route"]), (NAME, None))


class Rules(unittest.TestCase):
    def read(self, text):
        return [(clause.target, clause.forbids) for clause in routing_rules.read([text])[0].clauses]

    def test_the_target_of_a_rule(self):
        for text, expected in (
                ("coding goes to the big model", [(BIG, False), (ONLINE, True)]), ("quick questions: small", [(SMALL, False), (ONLINE, True)]),
                ("coding can go online", [(ONLINE, False)]), ("big coding jobs go online", [(ONLINE, True)]), ("never send anything about health online", [(ONLINE, True)]),
                ("don\u2019t send my diary to the cloud", [(ONLINE, True)]), ("health should not go online", [(ONLINE, True)]),
                ("keep recipes at home", [(ONLINE, True)]), ("use the big model for essays, but never online", [(BIG, False), (ONLINE, True)]),
                ("hard questions go online, not anything about work", [(ONLINE, True)]),
                ("be nice", [(ONLINE, True)])):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), expected)

    def test_what_is_ruled_out(self):
        for rule, text, expected in (
                ("never go online", "anything", {ONLINE}), ("never send anything about health online", "my head hurts", {ONLINE}),
                ("never send anything about health online", "compare trains and planes", set()),
                ("use the big model for essays, but never online", "an essay on Rome", {ONLINE}),
                ("only send coding online", "a recipe for soup", {ONLINE}), ("only send coding online", "fix this code: x = (", {ONLINE}),
                ("keep money at home", "my bank wants a word", {ONLINE})):
            with self.subTest(rule=rule, text=text):
                self.assertEqual(routing_rules.refused_targets(routing_rules.read([rule]), [text]), expected)

    def test_a_rule_for_everything_else_comes_last(self):
        rules = routing_rules.read(["everything else goes to the small model", "poems go to the big model"])
        self.assertEqual(routing_rules.plain_choice(rules, "a poem", [SMALL, BIG])[1], BIG)
        self.assertEqual(routing_rules.plain_choice(rules, "a song", [SMALL, BIG])[1], SMALL)

    def test_only_an_order_asks_for_a_model(self):
        for text in ("use the big one", "is the big model any good?", "don't use the big model", 'she said "use the big model"',
                     "use the big pan for this"):
            with self.subTest(text=text):
                self.assertEqual(routing_rules.asked_for(text), "")


if __name__ == "__main__":
    unittest.main()
