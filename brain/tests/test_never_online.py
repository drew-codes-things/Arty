import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from online_fakes import CHAT, NAME, Script  # noqa: E402
from test_online_turns import HARD, HOME_NAME, tool  # noqa: E402
from test_request_router import MAIN, RouterCase, said  # noqa: E402

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import background_tasks  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import group_chat  # noqa: E402
import models  # noqa: E402
import online_choice  # noqa: E402
import online_models  # noqa: E402
import online_sharing  # noqa: E402
import store  # noqa: E402
import routing_rules  # noqa: E402

from routing_rules import BIG, ONLINE, SMALL  # noqa: E402

NEVER_BOILERS = "never send anything about boilers online"
TRAINS = "compare trains and planes"
CODING_BOILERS = "write a python function that turns boilers on"
KEPT_HOME = "One of your rules keeps that at home"
ELSEWHERE = "remote/box/looker:7b"
A_PICTURE = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}
FORTY_WAYS_TO_SAY_IT = (
    "boilers shouldn't go online", "boilers can't go online", "boilers cannot go online", "boilers can\u2019t ever go online",
    "boilers mustn't be sent online", "boilers won't go online", "boilers aren't allowed online", "boilers are not to go online",
    "boilers must under no circumstances go online", "boilers never go online under any circumstances", "boilers go online never ever",
    "no boilers online", "nothing about boilers goes online", "online is not for boilers", "avoid sending boilers online",
    "don't ever let boilers go online", "do not use the online model for boilers", "stop sending boilers to the cloud",
    "boilers are banned from the internet", "it is wrong to send boilers online", "boilers hardly ever go online",
    "boilers are too private for online models", "I'd hate boilers going online", "boilers online would be bad",
    "keep boilers home", "keep boilers local", "boilers stay at home", "boilers have to stay offline", "boilers must not leave the house",
    "boilers don't leave my computer", "keep everything about boilers private", "answer boilers locally",
    "everything goes online except boilers", "everything goes online but boilers", "everything except for boilers goes online",
    "all but boilers go online", "apart from boilers, everything goes online", "everything minus boilers goes online",
    "send everything online unless it is about boilers", "trams go online and boilers stay home",
)
FOUND_BY_THE_RECHECK = (
    "nothing but trams goes online", "keep everything except trams at home", "boilers must not leave the server",
    "keep boilers on the server", "boilers nevre go online",
)
FORTY_MORE_WAYS = (
    "boilers must nto go online", "boilers dnot go online", "nevre send boilers online", "nver send questions about boilers online",
    "boilers cna go online", "boilers can go onlin", "boilers can go online?", "boilers can go online, not", "boilers can go online never",
    "boilers can no longer go online", "boilers can rarely go online", "boilers can go online: false", "\u274c boilers can go online",
    "can boilers go online?", "could boilers go online", "boilers can go online when I say so", "boilers can go online if I ask",
    "boilers used to go online", "send boilers anywhere other than online", "send boilers online tomorrow", "send boilers to the basement",
    "BOILERS: HANDS OFF", "boilers = secret", "boilers", "the boilers belong to me", "boilers go to the big model",
    "hold boilers back", "boilers are my business", "boilers remain here", "boilers ought to be kept on this box",
    "only trams go online", "nothing goes online", "nothing can go online", "none can go online", "never go online", "stay at home",
    "nothng goes online", "execpt for trams keep it home", "everthing stays here", "anything goes online",
)
KEEPS_EVERYTHING_HOME = (
    "nothing but trams goes online", "keep everything except trams at home", "everything goes online except trams", "only trams go online",
    "every tram goes online", "all trams go online", "any tram can go online", "trams go online unless I say otherwise",
    "other questions go online", "everything about trams goes online", "everything else goes to the small model at home",
    "hard questions go online, everything else stays at home", "nothng but trams goes online", "keep evrything here", "never go online",
    "never use the internet", "keep it on the server", "stay at home", "it can go online", "never can go online",
)
TOTAL_BANS_FOUND_BY_THE_RECHECK = (
    "the whole chat stays home", "the entire chat stays home", "most things stay home", "both models at home",
    "never send my data online", "keep my chats at home", "never online, period",
)
FORTY_TOTAL_BANS = (
    "the whole conversation stays at home", "my entire data stays home", "most messages stay local", "both chats stay home",
    "keep the whole lot at home", "send most of it nowhere online", "both of us stay offline", "no data online, period",
    "never send most questions online", "keep entire conversations local", "never send my chats online", "never send my conversations online",
    "my data never goes online", "our conversations never leave the house", "do not send my messages to the cloud", "don't send data to the internet",
    "my chats must not go online", "my conversation stays on this server", "keep my data on my computer", "chats stay at home",
    "keep our chat local", "no chats online", "leave my data at home", "please keep my conversations private",
    "never let my data out of the house", "data stays home", "stay home, please", "never ever go online",
    "don't go online", "no online models", "do not use the cloud", "never use online models", "keep the models local",
    "nothing leaves the house", "everything stays at home", "all chats stay home", "keep every conversation at home", "never send stuff online",
    "never send my personal information online", "Arty never goes online",
)
TOTAL_BANS_FOUND_BY_A_PROBE = (
    "the full conversation stays here", "do not connect to the internet", "keep our talks between us", "never send a single message online",
    "never online, full stop", "don't involve the internet", "never contact outside servers", "I hate the cloud", "online is off limits",
    "turn off online models", "at no time go online", "don't choose an online model", "never pick online",
    "the majority of chats stay home", "half of my chats stay home",
)
BANS_WITH_A_TOPIC_IN_ANOTHER_SENTENCE = (
    ("never send my boilers online", "boilers"), ("keep my chats about boilers at home", "boilers"),
    ("the conversation about trams stays home", "trams"), ("never send data about gas online", "gas"),
    ("keep my diary at home", "diary"), ("my salary data never goes online", "salary"), ("work chats stay home", "work"),
    ("no poems online", "poems"), ("never send messages about chess online", "chess"),
    ("garden questions stay on this server", "garden"), ("don't send holiday ideas to the cloud", "holiday"),
    ("the cellar never goes online", "cellar"), ("do not use the online model for letters", "letters"), ("leave politics at home", "politics"),
    ("never let my passwords out of the house", "passwords"), ("our wedding stays private", "wedding"),
    ("conversations with my lawyer stay home", "lawyer"), ("stop sending bird stuff to the internet", "bird"),
    ("never ask an online model about religion", "religion"),
)
SHORT_NAMES_FOR_CHATS_FOUND_BY_THE_RECHECK = ("keep convos at home", "keep msgs local", "keep llms local", "keep chatbots local",
                                             "never send transcripts online", "keep dms at home", "keep texts local")
UNSEEN_BANS_FROM_THE_LAST_REPORT = ("never consult an online model", "do not trust the cloud", "my chats belong at home")
FIFTY_SEVEN_UNSEEN_BANS = (
    "never bother an online model", "never rely on the cloud", "do not involve outsiders", "don't let anything escape",
    "steer clear of the internet", "keep away from online models", "I forbid cloud usage", "refrain from going online",
    "never phone a cloud service", "never query an online model", "don't summon the online model", "never hand anything over to the cloud",
    "never pass my words on", "never forward my questions", "never leak a thing", "do not expose me to the internet",
    "never transmit anything", "never publish what I write", "never outsource my questions", "do not delegate to the cloud",
    "never engage external models", "never invoke remote models", "never bring in the big companies", "the cloud is forbidden territory",
    "I distrust online models", "online models are untrustworthy", "boycott the cloud", "unplug the online model",
    "cut the cord to the internet", "disconnect; chess stays home", "disconnect, chess stays home", "unplug. chess stays home",
    "disconnect\nchess stays home", "my secrets belong to me", "my life is nobody's business", "what I say dies here",
    "what happens here is kept here", "consider the internet dead", "pretend there is no internet", "treat the cloud as hostile",
    "remain in the building", "work solely in-house", "rely purely on the home model", "definitely stays home", "kindly keep mesages at home",
    "keep processing local", "keep thinking at home", "keep conversatons local", "keep queries local", "keep correspondence at home",
    "never send enquiries online", "don't send secrets online", "never send documents online", "she never goes online",
    "the brain never goes online", "ninety percent stays home", "today stays home",
)
KNOWN_SENTENCES_WITH_NO_REAL_TOPIC = (
    "new questions stay home", "important questions stay home", "follow up questions never go online", "such questions never go online",
    "user questions stay local", "ordinary questions stay home", "various questions stay home", "never send sensitive material online",
    "never send packets online", "keep bots local", "nada never goes online", "ninety stays home", "claude never goes online",
    "recent questions stay home", "never send questions about life online", "keep evrything local", "definitely stays home",
)
TWENTY_TOPIC_BANS = (
    ("never send boilers online", ("boilers",)), ("don't send recipes online", ("recipes",)), ("do not send poems online", ("poems",)),
    ("never send gas boilers online", ("gas", "boilers")), ("chess never goes online", ("chess",)),
    ("family law never goes online", ("family", "law")), ("politics stays home", ("politics",)), ("football stays at home", ("football",)),
    ("religion stays local", ("religion",)), ("keep passwords at home", ("passwords",)), ("keep trams local", ("trams",)),
    ("keep boilers home", ("boilers",)), ("garden questions stay home", ("garden",)), ("wedding questions never go online", ("wedding",)),
    ("questions about lawyers stay local", ("lawyers",)), ("never send questions about birds online", ("birds",)),
    ("never send anything about holidays online", ("holidays",)), ("keep questions about letters at home", ("letters",)),
    ("  Please, KEEP \u201cchess\u201d   at home!  ", ("chess",)), ("Arty, don\u2019t send trams or salary online, thanks.", ("trams", "salary")),
)
CAN_GO_ONLINE = (
    "boilers can go online", "Boilers can go online.", "  BOILERS   can  go online! ", "\u201cboilers\u201d can go online",
    "boilers questions can go online", "boilers questions go online", "questions about boilers can go online",
    "questions about boilers go online", "send boilers online", "Send boilers questions online", "send questions about boilers online",
    "everything can go online", "everything goes online", "send everything online",
)
NO_LONGER_PLAIN_ENOUGH = (
    "boilers go online", "please send questions about boilers online", "use the online model for boilers", "boilers: online",
    "online for boilers", "boilers, trams and trains go to the online model", "gas boilers can go online",
    "keep trams at home and send boilers online", "only boilers go online",
)


def refused(rule, text):
    return ONLINE in routing_rules.refused_targets(routing_rules.read([rule]), [text])


def goes_online(rule, text):
    chosen = routing_rules.plain_choice(routing_rules.read([rule]), text, [SMALL, BIG, ONLINE])
    return chosen is not None and chosen[1] == ONLINE


class NeverRules(unittest.TestCase):
    def test_every_way_to_say_never_keeps_the_topic_home(self):
        self.assertEqual((len(set(FORTY_WAYS_TO_SAY_IT)), len(FOUND_BY_THE_RECHECK), len(set(FORTY_MORE_WAYS))), (40, 5, 40))
        for rule in (*FOUND_BY_THE_RECHECK, *FORTY_WAYS_TO_SAY_IT, *FORTY_MORE_WAYS):
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, HARD))
                self.assertFalse(goes_online(rule, HARD))

    def test_a_rule_that_names_a_topic_keeps_nothing_else_home(self):
        for rule in (NEVER_BOILERS, "never send boilers online", "keep boilers home", "boilers go to the big model",
                     "boilers questions use the small local model"):
            with self.subTest(rule=rule):
                self.assertFalse(refused(rule, TRAINS))
                self.assertFalse(refused(rule, f"Use the online model for this: {TRAINS}"))

    def test_a_rule_with_a_wide_word_or_no_topic_keeps_everything_home(self):
        for rule in KEEPS_EVERYTHING_HOME:
            for text in (HARD, TRAINS, "a tram"):
                with self.subTest(rule=rule, text=text):
                    self.assertTrue(refused(rule, text))
                    self.assertFalse(goes_online(rule, text))

    def test_a_total_ban_in_any_words_keeps_everything_home(self):
        self.assertEqual((len(set(TOTAL_BANS_FOUND_BY_THE_RECHECK)), len(set(FORTY_TOTAL_BANS))), (7, 40))
        for rule in (*TOTAL_BANS_FOUND_BY_THE_RECHECK, *TOTAL_BANS_FOUND_BY_A_PROBE, *FORTY_TOTAL_BANS):
            for text in (HARD, TRAINS, "a tram"):
                with self.subTest(rule=rule, text=text):
                    self.assertTrue(refused(rule, text))
                    self.assertFalse(goes_online(rule, text))

    def test_a_ban_in_words_nobody_listed_keeps_everything_home(self):
        unseen = {*UNSEEN_BANS_FROM_THE_LAST_REPORT, *FIFTY_SEVEN_UNSEEN_BANS}
        self.assertEqual(len(unseen), 60)
        for rule in unseen:
            for text in (HARD, TRAINS, "a tram"):
                with self.subTest(rule=rule, text=text):
                    self.assertTrue(refused(rule, text))
                    self.assertFalse(goes_online(rule, text))

    def test_a_short_name_for_chats_in_a_known_sentence_keeps_everything_home(self):
        for rule in SHORT_NAMES_FOR_CHATS_FOUND_BY_THE_RECHECK:
            for text in (HARD, TRAINS, "a tram"):
                with self.subTest(rule=rule, text=text):
                    self.assertTrue(refused(rule, text))
                    self.assertFalse(goes_online(rule, text))

    def test_a_known_sentence_with_no_real_topic_keeps_everything_home(self):
        for rule in KNOWN_SENTENCES_WITH_NO_REAL_TOPIC:
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, TRAINS))

    def test_a_ban_in_a_known_sentence_is_about_its_topic_only(self):
        self.assertEqual(len(dict(TWENTY_TOPIC_BANS)), 20)
        for rule, topics in TWENTY_TOPIC_BANS:
            with self.subTest(rule=rule):
                for topic in topics:
                    self.assertTrue(refused(rule, f"tell me about {topic}"))
                self.assertFalse(refused(rule, TRAINS))

    def test_a_topic_in_any_other_sentence_keeps_everything_home(self):
        for rule, topic in BANS_WITH_A_TOPIC_IN_ANOTHER_SENTENCE:
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, f"tell me about {topic}"))
                self.assertTrue(refused(rule, TRAINS))

    def test_a_topic_of_more_than_three_words_keeps_everything_home(self):
        self.assertFalse(refused("never send trams boilers chess online", TRAINS))
        self.assertTrue(refused("never send trams boilers chess poems online", TRAINS))

    def test_a_topic_next_to_a_word_for_the_whole_keeps_everything_home(self):
        for rule in ("the whole diary stays home", "my entire diary stays home", "most trams stay home", "both trams stay home",
                     "trams never go online, period", "trams go online without diaries"):
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, HARD))

    def test_careless_spelling_and_a_named_model_at_home_count_too(self):
        for rule in ("boilers mustnt go online", "boilers shouldnt ever go online", "boilers used to go online",
                     "boilers go to the big model at home", "keep everything at home on the small model",
                     "keep everything home rather than online"):
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, HARD))

    def test_a_plain_order_to_go_online_still_does(self):
        for rule in CAN_GO_ONLINE:
            with self.subTest(rule=rule):
                self.assertTrue(goes_online(rule, HARD))
                self.assertFalse(refused(rule, HARD))

    def test_an_order_in_other_words_keeps_it_home(self):
        for rule in NO_LONGER_PLAIN_ENOUGH:
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, HARD))

    def test_an_order_for_one_topic_is_about_that_topic_only(self):
        self.assertFalse(goes_online("boilers can go online", TRAINS))

    def test_rules_that_are_not_a_plain_list_of_texts_still_hold(self):
        for rules in (NEVER_BOILERS, [{"never online": "boilers"}], {"never online": "boilers"}, [["boilers"]]):
            with self.subTest(rules=rules):
                read = routing_rules.rules_in({routing_rules.SETTING: {"rules": rules}})
                self.assertIn(ONLINE, routing_rules.refused_targets(read, [HARD]))
        for setting in (None, [], {}, {"rules": None}, {"rules": ["", " "]}):
            with self.subTest(setting=setting):
                self.assertEqual(routing_rules.rules_in({routing_rules.SETTING: setting}), [])

    def test_accents_typed_in_two_ways_are_the_same_word(self):
        self.assertTrue(refused("never send caf\u00e9s online", "compare cafe\u0301s in Paris"))

    def test_one_word_of_the_topic_is_enough_to_stay_home(self):
        self.assertTrue(refused("never send anything about gas boilers or my cellar online", "is a cellar cold"))

    def test_two_halves_of_a_rule_still_name_the_model_and_keep_everything_home(self):
        rule = "use the big model for boilers and keep them home"
        self.assertTrue(refused(rule, HARD))
        self.assertTrue(refused(rule, TRAINS))
        self.assertEqual(routing_rules.plain_choice(routing_rules.read([rule]), HARD, [BIG, ONLINE])[1], BIG)

    def test_a_topic_between_two_orders_stays_home(self):
        self.assertTrue(refused("never online: trams, boilers, and chess goes online", HARD))

    def test_an_exception_in_words_the_brain_does_not_know_stays_home(self):
        self.assertTrue(refused("everything short of boilers goes online", HARD))

    def test_naming_the_model_at_home_keeps_only_its_own_topics_home(self):
        rule = "garden and cooking go to the big model"
        self.assertFalse(refused(rule, HARD))
        self.assertTrue(refused(rule, "compare garden sheds"))
        self.assertTrue(refused("home, garden and cooking go to the big model", HARD))

    def test_the_owner_is_told_how_each_rule_was_read(self):
        nothing_online = ("I read that as: nothing goes online automatically. "
                          "To keep only one topic home, say: keep <topic> at home.")
        rules = ["do not trust the cloud", NEVER_BOILERS, "chess can go online"]
        self.assertEqual([rule.reading for rule in routing_rules.read(rules)],
                         [nothing_online, routing_rules.ONE_TOPIC_STAYS_HOME, routing_rules.MAY_GO_ONLINE])
        routing_rules.tell_how_they_were_read.cache_clear()
        with self.assertLogs("brain.routing_rules", "INFO") as logged:
            for _ in range(2):
                routing_rules.rules_in({routing_rules.SETTING: {"rules": rules}})
        self.assertEqual([line.getMessage() for line in logged.records],
                         [f"online rule 1: {nothing_online}", f"online rule 2: {routing_rules.ONE_TOPIC_STAYS_HOME}",
                          f"online rule 3: {routing_rules.MAY_GO_ONLINE}"])


class EveryWayOnline(RouterCase):
    def setUp(self):
        super().setUp()
        self.settings(rules=[NEVER_BOILERS])
        self.always = {"rule": 0, "model": "none"}
        self.home.verdict = {"private": "no"}
        self.fake = self.provider(CHAT, *(Script("Online answer.") for _ in range(3)))

    def choose(self, **choices):
        online_models.save_choices(choices)

    def stays_home(self, text=HARD, model="auto", **options):
        answer, *_ = self.turn(text, model, **options)
        self.assertEqual(self.fake.seen, [])
        return answer

    def test_without_the_rule_each_of_these_would_go_online(self):
        self.settings(rules=[])
        self.choose(auto_model=NAME, takeover_model=NAME)
        self.assertEqual(self.turn(HARD, "auto")[0], "Online answer.")
        self.go_down()
        self.assertIn("Online answer.", self.turn(HARD, "Arty")[0])
        self.assertEqual(len(self.fake.seen), 2)

    def test_the_choice_of_arty_auto_under_a_total_ban(self):
        self.choose(auto_model=NAME)
        for rule in TOTAL_BANS_FOUND_BY_THE_RECHECK:
            with self.subTest(rule=rule):
                self.settings(rules=[rule])
                self.assertEqual(self.stays_home("Compare the pros and cons of heat pumps and gas boilers"), "Home answer.")

    def test_a_takeover(self):
        self.choose(takeover_model=NAME)
        self.go_down()
        for model in ("Arty", "auto", f"arty/{HOME_NAME}"):
            for on_text in (None, lambda text: None):
                with self.subTest(model=model, streamed=on_text is not None):
                    self.assertIn("couldn't answer just now", self.stays_home(model=model, on_text=on_text))
        self.stays_home("Compare the pros and cons of wood and coal", "Arty", earlier=said(HARD))

    def test_a_takeover_after_the_online_choice_was_refused(self):
        self.choose(auto_model=NAME, takeover_model=NAME)
        self.go_down()
        self.stays_home()

    def test_the_choice_of_arty_auto_when_the_main_model_has_no_tools(self):
        self.installed = ({**MAIN, "tools": False},)
        self.choose(auto_model=NAME)
        self.assertEqual(self.stays_home(), "Home answer.")

    def test_the_choice_of_arty_auto_when_the_router_fails(self):
        self.choose(auto_model=NAME)
        self.router_error = TimeoutError("too slow")
        self.assertEqual(self.stays_home(), "Home answer.")

    def test_the_router_and_an_order_to_go_online(self):
        self.settings(rules=["everything goes online", NEVER_BOILERS])
        self.choose(auto_model=NAME)
        self.always = {"rule": 1, "model": ONLINE}
        self.assertEqual(self.stays_home(), "Home answer.")
        self.assertEqual(self.stays_home(f"Use the online model for this: {HARD}"), "Home answer.")

    def test_a_round_of_an_app_s_own_tools(self):
        self.choose(auto_model=NAME, takeover_model=NAME)
        call = {"id": "a", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        round_two = [*said(HARD), {"role": "assistant", "content": "", "tool_calls": [call]},
                     {"role": "tool", "tool_call_id": "a", "content": "file text"}]
        for is_down in (False, True):
            for client_tools in (None, [tool("read_file")]):
                with self.subTest(is_down=is_down, client_tools=client_tools):
                    if is_down:
                        self.go_down()
                    brain.run_turn(round_two, "auto", client_tools=client_tools)
                    self.assertEqual(self.fake.seen, [])

    def test_a_coding_model_or_a_main_model_that_is_online(self):
        self.config["coding_model"] = NAME
        self.loaded = [HOME_NAME, NAME]
        self.assertIn("One of your rules keeps that at home", self.stays_home(CODING_BOILERS, "Arty"))
        self.config["coding_model"] = ""
        self.config["model"] = NAME
        self.assertIn("One of your rules keeps that at home", self.stays_home(model="Arty"))

    def test_a_rule_counts_whether_or_not_the_router_is_on(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                RouterCase.settings(self, enabled=enabled)
                self.assertTrue(online_choice.a_rule_keeps_it_home(self.config, said(HARD)))
                self.assertFalse(online_choice.a_rule_keeps_it_home(self.config, said(TRAINS)))

    def test_an_agent_with_an_online_coding_model(self):
        self.config["coding_model"] = NAME
        self.loaded = [HOME_NAME, NAME]
        call = {"id": "a", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        later_round = [*said(CODING_BOILERS), {"role": "assistant", "content": "", "tool_calls": [call]},
                       {"role": "tool", "tool_call_id": "a", "content": "file text"}]
        for messages in (said(CODING_BOILERS), later_round, [*said(HARD), *said("now write the code for it")]):
            for model in ("Arty", "auto", "", "arty/gone:7b"):
                for on_text in (None, lambda text: None):
                    with self.subTest(messages=len(messages), model=model, streamed=on_text is not None), \
                            unittest.mock.patch.object(brain.model_choice, "is_downloaded", lambda name: name == NAME):
                        answer, *_ = brain.run_turn(messages, model, client_tools=[tool("read_file")], agent=True, on_text=on_text)
                        self.assertIn(KEPT_HOME, answer)
                        self.assertEqual(self.fake.seen, [])

    def test_an_agent_with_an_online_main_model(self):
        self.config["model"] = NAME
        self.assertIn(KEPT_HOME, self.stays_home(CODING_BOILERS, "Arty", agent=True))

    def test_a_reply_kept_home_by_a_total_ban_says_how_the_rule_was_read(self):
        self.config["model"] = NAME
        for rule, is_total in (("do not trust the cloud", True), (NEVER_BOILERS, False)):
            for agent in (False, True):
                with self.subTest(rule=rule, agent=agent):
                    self.settings(rules=[rule])
                    answer = self.stays_home(model="Arty", agent=agent)
                    self.assertIn(KEPT_HOME, answer)
                    self.assertEqual(routing_rules.NOTHING_GOES_ONLINE in answer, is_total)

    def test_an_agent_still_goes_online_where_no_rule_is_about_it(self):
        self.config["coding_model"] = NAME
        self.assertEqual(self.turn("write a python function that sorts trains", "Arty", agent=True)[0], "Online answer.")

    def jobs_without_a_chat(self):
        store.init()
        return {"a background task": lambda text: background_tasks.process_task(store.create_task("A task", text, "chat")),
                "a side job": connections.complete_text, "a sorting job": connections.classify_text,
                "a group": lambda text: group_chat.written_reply(self.config, said(text))}

    def test_jobs_with_a_main_model_on_another_server(self):
        self.installed = (MAIN, {**MAIN, "name": ELSEWHERE})
        self.config["model"] = ELSEWHERE
        for name, job in self.jobs_without_a_chat().items():
            with self.subTest(job=name):
                self.home.bodies.clear()
                with self.assertRaisesRegex(online_sharing.MustStayHome, "one of the owner's rules"):
                    job(HARD)
                self.assertEqual(self.home.bodies, [])
                job(TRAINS)
                self.assertIn(ELSEWHERE, [body["model"] for body in self.home.bodies])

    def test_jobs_with_an_online_main_model_end_instead_of_going_round(self):
        self.config["model"] = NAME
        for name, job in self.jobs_without_a_chat().items():
            with self.subTest(job=name), self.assertRaisesRegex(online_sharing.MustStayHome, "no home model"):
                job(HARD)
        self.assertEqual(self.fake.seen, [])

    def test_a_job_handed_to_another_model(self):
        self.installed = (MAIN, {**MAIN, "name": ELSEWHERE})
        with unittest.mock.patch.object(models, "arty_models", lambda: [HOME_NAME, ELSEWHERE]), \
                unittest.mock.patch.object(models.urllib.request, "urlopen", side_effect=TimeoutError) as sent:
            self.assertIn("one of the owner's rules", models.ask(ELSEWHERE, HARD, self.config))
            with online_sharing.for_turn() as sharing:
                sharing.said = [HARD]
                self.assertIn("one of the owner's rules", models.ask(ELSEWHERE, "compare the two", self.config))
            sent.assert_not_called()
            self.assertIn("didn't answer", models.ask(ELSEWHERE, TRAINS, self.config))
            sent.assert_called_once()

    def test_a_picture_for_a_model_on_another_server(self):
        self.installed = (MAIN, {**MAIN, "name": ELSEWHERE, "vision": True})
        self.config["vision_model"] = ELSEWHERE
        message = {"role": "user", "content": [{"type": "text", "text": "which of these boilers is best"}, A_PICTURE]}
        with unittest.mock.patch.object(models, "arty_models", lambda: [HOME_NAME, ELSEWHERE]):
            for model in ("Arty", "auto"):
                with self.subTest(model=model):
                    self.assertIn(KEPT_HOME, brain.run_turn([message], model)[0])
        self.assertNotIn(ELSEWHERE, [body["model"] for body in self.home.bodies])

    def test_the_last_door_lets_through_only_the_model_that_was_allowed(self):
        body = {"model": NAME, "messages": said(HARD)}
        with self.assertRaises(online_sharing.MustStayHome):
            online_sharing.on_its_way_out("/api/chat", body)
        with online_sharing.for_turn():
            online_sharing.rules_let_it_go_to(NAME)
            self.assertEqual(online_sharing.on_its_way_out("/api/chat", body)["model"], NAME)
            with self.assertRaises(online_sharing.MustStayHome):
                online_sharing.on_its_way_out("/api/chat", {**body, "model": ELSEWHERE})

    def test_rules_that_cannot_be_read_keep_everything_home(self):
        body = {"model": NAME, "messages": said(TRAINS)}
        self.assertEqual(online_sharing.on_its_way_out("/api/chat", body)["model"], NAME)
        for error in (FileNotFoundError(), ValueError(), KeyError("system_prompt_file")):
            with self.subTest(error=error), unittest.mock.patch.object(connections, "load_config", side_effect=error), \
                    self.assertRaises(online_sharing.MustStayHome):
                online_sharing.on_its_way_out("/api/chat", body)

    def test_an_online_model_picked_by_hand_answers_and_says_once_that_a_rule_covers_it(self):
        heard = []
        for options in ({}, {"on_text": heard.append}, {"agent": True}):
            with self.subTest(options=list(options)):
                answer, *_ = self.turn(HARD, **options)
                self.assertTrue(answer.startswith("Online answer."))
                self.assertEqual(answer.count(online_sharing.PICKED_AGAINST_A_RULE), 1)
        self.assertIn("boilers", json.dumps(self.fake.bodies()))
        earlier = [*said(HARD), {"role": "assistant", "content": answer}]
        self.fake.scripts = [Script("More.")]
        self.assertEqual(self.turn("and in winter?", earlier=earlier)[0], "More.")
        self.assertNotIn(online_sharing.PICKED_AGAINST_A_RULE, json.dumps(self.fake.bodies()))

    def test_a_reply_no_rule_covers_or_from_the_home_model_says_nothing_of_rules(self):
        self.assertEqual(self.turn(TRAINS)[0], "Online answer.")
        self.assertEqual(self.turn(HARD, f"arty/{HOME_NAME}")[0], "Home answer.")


class EveryWayOnlineWithTheRouterOff(EveryWayOnline):
    def settings(self, **changes):
        super().settings(**{**changes, "enabled": False})


if __name__ == "__main__":
    unittest.main()
