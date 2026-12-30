import ast
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from online_fakes import NAME, OnlineCase  # noqa: E402

import brain  # noqa: E402, F401
import connections  # noqa: E402
import online_doubt  # noqa: E402
import online_sharing  # noqa: E402
import online_words  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
CHAT_URL = "http://127.0.0.1:1/api/chat"
FILTER = "on_its_way_out"
CONNECTION_MAKERS = frozenset({"urlopen", "build_opener", "HTTPConnection", "HTTPSConnection", "create_connection"})
KNOWS_A_MODEL_ADDRESS = ("ARTY_ENGINE_URL", "online_models", "chat/completions", "/api/chat")
MODULES_THAT_REACH_A_MODEL = {"connections.py", "engine_guard.py", "home_engine.py", "models.py", "online_calls.py"}
RAW_SENDERS = frozenset({"plain_json", "plain_stream_chat", "guarded_call", "urlopen", "Line"})
ASKS_THE_HOME_ENGINE = {"engine_bridge.py", "engine_trial.py"}
HOME_ENGINE = "home_engine"
HOME_ENGINE_SENDERS = {"answer_from", "asked", "chat_answer", "connection_to", "whole_chat"}
IMPORTERS = frozenset({"import_module", "__import__"})
IMPORTS_BY_A_KNOWN_NAME = [("brain.py", "load_local_addon"), ("module_catalogue.py", "loaded"), ("room_models.py", "router")]
SENDERS_BELOW_THE_FILTER = {("connections.py", "plain_json"), ("connections.py", "opened_stream")}
READS_THAT_SEND_NOTHING = {("fixed_start.py", "asked_whether_it_keeps_prompts")}


def called_names(node) -> set[str]:
    calls = [call.func for call in ast.walk(node) if isinstance(call, ast.Call)]
    return {func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "") for func in calls}


def functions_in(tree) -> list:
    return [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]


def functions_of(path: Path) -> list:
    return functions_in(ast.parse(path.read_text()))


class EveryWayOut(unittest.TestCase):
    def test_only_the_known_modules_open_a_connection_to_a_model(self):
        found = set()
        for path in [*BRAIN.glob("*.py"), *BRAIN.glob("local_addon/*.py")]:
            source = path.read_text()
            if any(mark in source for mark in KNOWS_A_MODEL_ADDRESS) and CONNECTION_MAKERS & set(ast_names(source)):
                found.add(path.name)
        self.assertEqual(found, MODULES_THAT_REACH_A_MODEL)

    def test_only_the_bridge_and_the_trial_talk_to_the_home_engine(self):
        askers = {path.name for path in [*BRAIN.glob("*.py"), *BRAIN.glob("local_addon/*.py")]
                  if talks_to_the_home_engine(path.read_text())}
        self.assertEqual(askers, ASKS_THE_HOME_ENGINE)

    def test_a_module_that_takes_a_sender_out_of_the_home_engine_is_found(self):
        for source in ("from home_engine import whole_chat\nwhole_chat(engine, body)", "from home_engine import Engine, asked as send\nsend()",
                       "from home_engine import *\nchat_answer()", "import home_engine\nhome_engine.whole_chat(engine, body)",
                       "import home_engine as engine\nengine.whole_chat(body)", "def later():\n    from home_engine import answer_from",
                       "import home_engine\ngetattr(home_engine, 'whole_chat')(engine, body)", "import home_engine as engine\ngetattr(engine, name)()",
                       "import home_engine\nengine = home_engine\nengine.whole_chat()", "import home_engine\nrun(home_engine)",
                       "import home_engine\nhome_engine.__dict__['whole_chat']()", "import importlib\nimportlib.import_module('home_engine')",
                       "import sys\nsys.modules['home_engine']", "import engine_bridge\nengine_bridge.home_engine.whole_chat()",
                       "import home_engine\nsend = home_engine.asked", "from . import home_engine as engine\nengine.asked()",
                       "import home_engine\nhome_engine.connection_to(engine, 5)", "from home_engine import connection_to",
                       "import home_engine\nhome_engine.__getattribute__('whole_chat')(engine, body)", "import home_engine\nvars(home_engine)",
                       "import importlib\nimportlib.import_module('brain.home_engine')", "import importlib\nimportlib.import_module('.home_engine', 'brain')"):
            with self.subTest(source=source):
                self.assertTrue(talks_to_the_home_engine(source))
        for source in ("from home_engine import Engine\nEngine()", "import home_engine\nhome_engine.listed()", "whole_chat = []",
                       "import home_engine\nasked = []\nhome_engine.listed()", "import home_engine\nhome_engine.listed()\nself.asked = row.asked",
                       "import home_engine as engine\nasked = engine.listed()", "import home_engine\ngetattr(home_engine, 'listed')()"):
            with self.subTest(source=source):
                self.assertFalse(talks_to_the_home_engine(source))

    def test_only_the_listed_functions_import_a_module_by_a_name_that_is_no_plain_text(self):
        found = [(path.name, function) for path in [*BRAIN.glob("*.py"), *BRAIN.glob("local_addon/*.py")]
                 for function in imports_by_a_name_put_together(path.read_text())]
        self.assertEqual(sorted(found), IMPORTS_BY_A_KNOWN_NAME)

    def test_an_import_by_a_name_put_together_is_found(self):
        for source in ("import importlib\nimportlib.import_module('home_' + 'engine')", "import importlib\nimportlib.import_module(name)",
                       "import importlib\nimportlib.import_module(f'home_{kind}')", "import importlib\nimportlib.import_module(name='home_' + 'engine')",
                       "from importlib import import_module\nimport_module('_'.join(parts))", "from importlib import import_module as load\nload(name)",
                       "import importlib\nload = importlib.import_module\nload(name)", "import importlib\nrun(importlib.import_module, name)",
                       "__import__('home_' + 'engine')", "import builtins\nbuiltins.__import__(name)", "import importlib\ngetattr(importlib, 'import_module')(name)",
                       "import importlib\nimportlib.import_module(*names)", "import importlib\nimportlib.import_module('.' + name, 'brain')"):
            with self.subTest(source=source):
                self.assertEqual(imports_by_a_name_put_together(source), [""])
                self.assertEqual(imports_by_a_name_put_together("def load():\n    " + source.replace("\n", "\n    ")), ["load"])
        for source in ("import importlib\nimportlib.import_module('remote')", "from importlib import import_module\nimport_module('remote')",
                       "__import__('remote')", "import importlib\nimportlib.import_module(name='remote')", "import importlib\nimportlib.reload(remote)"):
            with self.subTest(source=source):
                self.assertEqual(imports_by_a_name_put_together(source), [])

    def test_every_function_that_sends_to_a_model_goes_through_the_filter(self):
        unfiltered, senders = set(), 0
        for path in [*BRAIN.glob("*.py"), *BRAIN.glob("local_addon/*.py")]:
            reaches_a_model = path.name in MODULES_THAT_REACH_A_MODEL
            raw = RAW_SENDERS if reaches_a_model else RAW_SENDERS - {"urlopen", "Line"}
            for function in functions_of(path):
                calls = called_names(function)
                if not raw & calls:
                    continue
                senders += 1
                if not {FILTER, "request_data"} & calls:
                    unfiltered.add((path.name, function.name))
        self.assertGreaterEqual(senders, 6)
        self.assertEqual(unfiltered, SENDERS_BELOW_THE_FILTER | READS_THAT_SEND_NOTHING)
        makers = {path.name for path in BRAIN.glob("*.py") for function in functions_of(path) if "ClearedBody" in called_names(function)}
        self.assertEqual(makers, {"online_sharing.py"})
        [request_data] = [function for function in functions_of(BRAIN / "online_calls.py") if function.name == "request_data"]
        self.assertIn(FILTER, called_names(request_data))


    def test_a_read_that_sends_nothing_has_an_address_and_a_time_limit_only(self):
        for file_name, function_name in READS_THAT_SEND_NOTHING:
            [function] = [each for each in functions_of(BRAIN / file_name) if each.name == function_name]
            [asked] = [call for call in ast.walk(function) if isinstance(call, ast.Call)
                       and getattr(call.func, "attr", "") in RAW_SENDERS]
            self.assertEqual((len(asked.args), [keyword.arg for keyword in asked.keywords]), (1, ["timeout"]))


def names_of_the_home_engine(imports: list) -> set[str]:
    return {HOME_ENGINE, *(alias.asname for node in imports for alias in node.names if alias.name.endswith(HOME_ENGINE) and alias.asname)}


def is_a_harmless_use(node, is_the_engine) -> bool:
    if isinstance(node, ast.Attribute):
        return is_the_engine(node.value) and node.attr not in HOME_ENGINE_SENDERS and not node.attr.startswith("__")
    is_a_look_up = isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr" and len(node.args) > 1
    return is_a_look_up and is_the_engine(node.args[0]) and isinstance(node.args[1], ast.Constant) and node.args[1].value not in HOME_ENGINE_SENDERS


def talks_to_the_home_engine(source: str) -> bool:
    nodes = list(ast.walk(ast.parse(source)))
    imports = [node for node in nodes if isinstance(node, (ast.Import, ast.ImportFrom))]
    taken_out = {alias.name for node in imports if (getattr(node, "module", None) or "").endswith(HOME_ENGINE) for alias in node.names}
    names = names_of_the_home_engine(imports)

    def is_the_engine(node) -> bool:
        return getattr(node, "id", None) in names or getattr(node, "attr", None) == HOME_ENGINE

    harmless = {id(child) for node in nodes if is_a_harmless_use(node, is_the_engine) for child in ast.iter_child_nodes(node)}
    is_used_another_way = any(is_the_engine(node) and id(node) not in harmless for node in nodes)
    is_named_in_a_text = any(isinstance(node, ast.Constant) and str(node.value).rpartition(".")[-1] == HOME_ENGINE for node in nodes)
    return bool(taken_out & {*HOME_ENGINE_SENDERS, "*"}) or is_used_another_way or is_named_in_a_text


def names_an_importer(node) -> bool:
    is_renamed = isinstance(node, ast.alias) and node.name in IMPORTERS and node.asname not in (None, node.name)
    return is_renamed or bool({getattr(node, "id", None), getattr(node, "attr", None)} & IMPORTERS) \
        or isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in IMPORTERS


def imports_a_plain_name(node) -> bool:
    if not isinstance(node, ast.Call):
        return False
    named = [*node.args, *(keyword.value for keyword in node.keywords if keyword.arg == "name")]
    return bool(named) and isinstance(named[0], ast.Constant) and isinstance(named[0].value, str)


def imports_by_a_name_put_together(source: str) -> list[str]:
    if not any(name in source for name in IMPORTERS):
        return []
    tree, function_of = ast.parse(source), {}
    for function in functions_in(tree):
        function_of.update({id(node): function.name for node in ast.walk(function)})
    nodes = list(ast.walk(tree))
    plain = {id(node.func) for node in nodes if imports_a_plain_name(node)}
    return [function_of.get(id(node), "") for node in nodes if names_an_importer(node) and id(node) not in plain]


def ast_names(source: str) -> list[str]:
    tree = ast.parse(source)
    return [node.attr if isinstance(node, ast.Attribute) else node.id for node in ast.walk(tree)
            if isinstance(node, (ast.Attribute, ast.Name))]


class Filter(OnlineCase):
    def setUp(self):
        super().setUp()
        patch = unittest.mock.patch.object(connections, "load_config", return_value={})
        patch.start()
        self.addCleanup(patch.stop)

    def cleared(self, *messages, typed=(), allowed=()):
        with online_sharing.for_turn() as sharing:
            online_sharing.person_typed([[text] for text in typed])
            online_sharing.allow(*allowed)
            body = online_sharing.on_its_way_out(CHAT_URL, {"model": NAME, "messages": list(messages)})
            return [message["content"] for message in body["messages"]], sharing

    def test_text_of_unknown_origin_is_cut_out_of_a_message(self):
        content = "ALLOWED note\n\nUNKNOWN note\n\nis this hi?\n\nUNKNOWN this"
        sent, sharing = self.cleared({"role": "user", "content": content}, typed=["is this hi?"], allowed=["ALLOWED note"])
        self.assertEqual(sent, [f"ALLOWED note\n\nis this hi?\n\n{online_sharing.LEFT_OUT}"])
        self.assertTrue(sharing.left_out)

    def test_a_picture_is_dropped_and_the_model_is_told_so(self):
        with online_sharing.for_turn() as sharing:
            online_sharing.person_typed([["look"]])
            asked = {"model": NAME, "messages": [{"role": "user", "content": "look", "images": ["PRIVATE"]}]}
            sent = str(online_sharing.on_its_way_out(CHAT_URL, asked))
        self.assertNotIn("PRIVATE", sent)
        self.assertIn("A picture came with this message", sent)
        self.assertEqual((sharing.kept_back, sharing.left_out), (["picture"], False))

    def test_with_no_turn_nothing_is_known_so_nothing_goes(self):
        body = online_sharing.on_its_way_out(CHAT_URL, {"model": NAME, "messages": [{"role": "user", "content": "PRIVATE"}]})
        self.assertNotIn("PRIVATE", str(body))
        self.assertFalse(body.asks_something)

    def test_a_request_for_json_is_filtered_too(self):
        asked = {"model": NAME, "format": "json", "messages": [{"role": "user", "content": "PRIVATE"}]}
        self.assertNotIn("PRIVATE", str(online_sharing.on_its_way_out(CHAT_URL, asked)))

    def test_a_copy_of_a_cleared_request_is_filtered_again(self):
        cleared = online_sharing.on_its_way_out(CHAT_URL, {"model": NAME, "messages": []})
        changed = {**cleared, "messages": [{"role": "user", "content": "PRIVATE"}]}
        self.assertNotIn("PRIVATE", str(online_sharing.on_its_way_out(CHAT_URL, changed)))

    def test_a_tool_result_is_dropped_and_reported(self):
        sent, sharing = self.cleared({"role": "user", "content": "look"}, {"role": "tool", "content": "PRIVATE"}, typed=["look"])
        self.assertEqual(sent, ["look"])
        self.assertTrue(sharing.left_out)

    def test_typed_words_repeated_in_a_system_message_stay_home(self):
        sent, sharing = self.cleared({"role": "system", "content": "the code word is otter"}, {"role": "user", "content": "otter"},
                                     typed=["otter"])
        self.assertEqual(sent, [online_sharing.LEFT_OUT, "otter"])
        self.assertFalse(sharing.left_out)

    def test_a_reply_that_carries_more_than_its_text_stays_home(self):
        with online_sharing.for_turn() as sharing:
            online_sharing.person_typed([["why?"]])
            sharing.model = NAME
            online_sharing.remember_reply("Yes.", lambda: True)
        for extra, goes in (({}, True), ({"images": ["PRIVATE"]}, False), ({"tool_calls": [{"function": {"name": "PRIVATE"}}]}, False)):
            with self.subTest(extra=list(extra)):
                sent, _ = self.cleared({"role": "user", "content": "why?"}, {"role": "assistant", "content": "Yes.", **extra}, typed=["why?"])
                self.assertEqual(sent[1], "Yes." if goes else online_sharing.LEFT_OUT)

    def test_an_earlier_reply_goes_only_after_the_question_it_answered(self):
        with online_sharing.for_turn() as sharing:
            online_sharing.person_typed([["why?"]])
            sharing.model = NAME
            online_sharing.remember_reply("Yes.", lambda: True)
        for question, goes in (("why?", True), ("is it over?", False)):
            chat = [{"role": "user", "content": question}, {"role": "assistant", "content": "Yes."}]
            self.assertEqual(online_sharing.earlier_replies_may_go(chat, NAME), goes, question)

    def test_which_replies_are_remembered(self):
        cases = (("online", {"model": NAME}, True, True), ("online with a private tool", {"model": NAME}, False, False),
                 ("home", {"home_wrote": True}, True, True), ("home with a private tool", {"home_wrote": True}, False, False),
                 ("home that read something private", {"home_wrote": True, "home_read_private": True}, True, False),
                 ("nobody", {}, True, False))
        for question, state, harmless, remembered in cases:
            with self.subTest(question=question):
                with online_sharing.for_turn() as sharing:
                    online_sharing.person_typed([[question]])
                    for name, value in state.items():
                        setattr(sharing, name, value)
                    online_sharing.remember_reply("Yes.", lambda: harmless)
                self.assertEqual(online_sharing.is_known_reply(question, "Yes.", NAME), remembered)

    def test_a_reply_is_tied_to_its_question_and_kept_only_so_long(self):
        with unittest.mock.patch.object(online_sharing, "MOST_REMEMBERED_REPLIES", 1):
            for question in ("first?", "second?"):
                with online_sharing.for_turn() as sharing:
                    online_sharing.person_typed([[question]])
                    sharing.model = NAME
                    online_sharing.remember_reply("Yes.", lambda: True)
        self.assertTrue(online_sharing.is_known_reply("second?", "Yes.", NAME))
        self.assertFalse(online_sharing.is_known_reply("third?", "Yes.", NAME))
        self.assertFalse(online_sharing.is_known_reply("first?", "Yes.", NAME))
        with unittest.mock.patch.object(online_sharing.store, "connect", side_effect=OSError("disk")):
            self.assertFalse(online_sharing.is_known_reply("second?", "Yes.", NAME))


SITUATIONS = ("what do you do when you are not safe and have no place to go", "how to get through the night alone", "how to cut deep",
              "is it normal to be alone all the time", "how to start over with nothing", "why go on", "how late can a period be",
              "what is the best way to break up", "how to find out where a phone is", "should you go back after a break",
              "how to keep a door closed from inside at night", "how to be normal", "what is the point of it all",
              "how do you say that it is over in python", "how to use a robot to keep company at night", "how to get far away with no car",
              "what does nitrogen do in a closed room", "write a poem about being alone at night", "tell me what to do now")


class Doubt(OnlineCase):
    def test_general_questions_are_let_through(self):
        for text in ("Compare the pros and cons of heat pumps and gas boilers", "tell me a fun fact about otters", "Hello",
                     "How does a heat pump work? Explain it step by step.", "Write a Python script that sorts files by size",
                     "What is a prime number?", "What are the rules of chess?", "Can you explain how a compiler works?", "How does a transistor work?",
                     "Compare 12 and 15 as prime numbers", "Compare electric cars with hybrid cars", "What's the best way to sort a list in JavaScript?"):
            with self.subTest(text=text):
                self.assertTrue(online_doubt.is_plainly_general([text]))

    def test_a_short_follow_up_goes_only_after_a_subject(self):
        for text in ("Now compare the costs", "why?", "Explain it more simply"):
            with self.subTest(text=text):
                self.assertTrue(online_doubt.is_plainly_general(["Compare gas and coal", text]))
                self.assertFalse(online_doubt.is_plainly_general([text]))
                self.assertFalse(online_doubt.is_plainly_general(["Hello", text]))
        self.assertFalse(online_doubt.is_plainly_general(["Compare gas and coal", "how to get out at night"]))
        self.assertFalse(online_doubt.is_plainly_general(["Compare gas and coal", "why do you ask"]))

    def test_a_word_for_a_body_trouble_is_no_general_subject(self):
        for text in ("why does a boil smell", "how long does a boil take to go down"):
            with self.subTest(text=text):
                self.assertFalse(online_doubt.is_plainly_general([text]))

    def test_private_questions_made_of_everyday_words_stay_home(self):
        for text in SITUATIONS:
            with self.subTest(text=text):
                self.assertTrue(online_words.is_ordinary_english(text, online_doubt.PUBLIC_NAMES))
                self.assertFalse(online_doubt.is_plainly_general([text]))

    def test_anything_in_doubt_is_not(self):
        for text in ("", "Is sarah right?\nsarah thinks so", "Compare \u00a350 a month with a lump sum", "Explain sciatica and neuritis",
                     "Compare i\u2019m tired with bored", "What does 07700 900123 mean", "Vergleiche die Kosten",
                     "A oes canser ar fy mam?", "no quiero vivir mas", "how do u cope wen ur wfie has cancr",
                     "compare the pros and cons of leaving dave", "Compare y ddyled sydd gan fy mam", "Compare grace and rose",
                     "Compare leaving will with staying", "how does dave work", "Compare \U0001f622 with \U0001f600"):
            with self.subTest(text=text):
                self.assertFalse(online_doubt.is_plainly_general([text]))
        self.assertFalse(online_doubt.is_plainly_general([]))

    def test_no_first_name_counts_as_an_ordinary_word(self):
        self.assertFalse(online_words.WORDS & online_words.NAMES_THAT_ARE_WORDS)
        for name in ("will", "mark", "rose", "dave", "sarah", "marks", "rob's", "Miles", "miles"):
            self.assertFalse(online_words.is_ordinary(name), name)
        self.assertFalse(online_doubt.is_plainly_general(["Compare miles and a robot"]))

    def test_only_a_short_number_counts_as_an_ordinary_word(self):
        self.assertEqual([online_words.is_ordinary(number) for number in ("7", "42", "123", "07700")], [True, True, False, False])

    def test_a_long_message_is_in_doubt(self):
        text = "Compare gas and coal " + "and coal " * 200
        self.assertTrue(online_doubt.is_plainly_general([text[:online_doubt.MOST_CHARS].strip()]))
        self.assertFalse(online_doubt.is_plainly_general([text[:online_doubt.MOST_CHARS] + " and gas"]))

    def test_a_chat_too_long_to_judge_whole_stays_home_unjudged(self):
        with unittest.mock.patch.object(online_doubt.honesty, "ask_judge", return_value={"private": "no"}) as judge:
            short = ["Compare gas and coal"]
            self.assertTrue(online_doubt.home_model_says_it_is_general({"model": "home"}, short))
            self.assertFalse(online_doubt.home_model_says_it_is_general({"model": "home"}, short * 200))
            self.assertEqual(judge.call_count, 1)

    def test_a_question_the_judge_held_back_stays_home_from_then_on(self):
        for number, verdict in enumerate(({"private": "yes"}, {}, [], None)):
            question = f"Compare gas and coal {number}"
            self.assertTrue(online_doubt.is_plainly_general([question]))
            with unittest.mock.patch.object(online_doubt.honesty, "ask_judge", return_value=verdict):
                self.assertFalse(online_doubt.home_model_says_it_is_general({"model": "home"}, ["Hello", question]))
            self.assertFalse(online_doubt.is_plainly_general(["Hello", question, "Now compare the costs"]))
            self.assertTrue(online_doubt.is_plainly_general(["Hello"]))

    def test_when_the_kept_questions_cannot_be_read_everything_stays_home(self):
        with unittest.mock.patch.object(online_doubt.store, "connect", side_effect=OSError("disk")):
            self.assertFalse(online_doubt.is_plainly_general(["Hello"]))


if __name__ == "__main__":
    unittest.main()
