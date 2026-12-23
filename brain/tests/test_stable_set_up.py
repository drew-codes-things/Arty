import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_shared_prompt_start as shared_start  # noqa: E402

import connections  # noqa: E402
import models  # noqa: E402
import policy  # noqa: E402
import prompting  # noqa: E402
import tool_guide  # noqa: E402

GROUP_HUB_TOOLS = ("homelab__proxmox_status", "homelab__service_status", "workspace__browser_open", "workspace__browser_click",
                   "workspace__run_command", "workspace__read_file", "research__read_document", "research__search_library",
                   "sequential_thinking__think", "time__now", "workspace__look_at_desktop", "workspace__open_app")
PLAIN_CHATS = ("Give me one short fun fact about otters.", "Can you explain how rainbows appear?",
               "Which philosopher said that life is short?", "I'm so happy, what a lovely morning!")
SERVER_CHAT = "Restart the proxmox server please."
DOCUMENT_CHAT = "Can you read the pdf on my desktop?"
SMALL_MODEL = {**shared_start.MAIN_MODEL, "name": "tiny-3b:latest", "billions": 3.0}


class ManyToolsHub(shared_start.FakeHub):
    def __init__(self):
        names = (*shared_start.HUB_TOOLS, *GROUP_HUB_TOOLS)
        self.tools = [shared_start.hub_tool(name) for name in names]
        self.routes = {name: "x" for name in names}


def set_up_of(body: dict) -> str:
    rendered = shared_start.rendered_tools_first(body)
    return rendered[:shared_start.system_turn_end(rendered)]


def tool_names(body: dict) -> list[str]:
    return [tool["function"]["name"] for tool in body.get("tools") or []]


class ChatsShareOneSetUp(unittest.TestCase):
    model = shared_start.MAIN_MODEL

    def setUp(self):
        shared_start.EveryModelCallInAChatStartsTheSame.setUp(self)
        for patch in (unittest.mock.patch.object(connections, "hub", ManyToolsHub()),
                      unittest.mock.patch.object(models, "find", return_value=self.model)):
            patch.start()
            self.addCleanup(patch.stop)

    def reply_body(self, text: str) -> dict:
        return shared_start.EveryModelCallInAChatStartsTheSame.chat_bodies(self, text)[0]

    def test_different_plain_chats_send_byte_identical_set_ups(self):
        first = self.reply_body(PLAIN_CHATS[0])
        for text in PLAIN_CHATS[1:]:
            with self.subTest(chat=text):
                later = self.reply_body(text)
                self.assertEqual(tool_names(later), tool_names(first))
                self.assertEqual(later["messages"][0]["content"], first["messages"][0]["content"])
                self.assertEqual(set_up_of(later).encode(), set_up_of(first).encode())

    def test_a_request_that_needs_more_tools_gets_them_after_the_shared_core(self):
        plain = tool_names(self.reply_body(PLAIN_CHATS[0]))
        server = tool_names(self.reply_body(SERVER_CHAT))
        self.assertEqual(server[:len(plain)], plain)
        self.assertIn("homelab__service_status", server[len(plain):])
        self.assertEqual(plain[0], "use_tools")

    def test_extra_tool_guide_lines_follow_the_shared_instructions(self):
        plain = self.reply_body(PLAIN_CHATS[0])["messages"][0]["content"]
        document = self.reply_body(DOCUMENT_CHAT)
        self.assertIn("research__read_document", tool_names(document))
        self.assertTrue(document["messages"][0]["content"].startswith(plain))
        self.assertIn("research__read_document", document["messages"][0]["content"][len(plain):])


class SmallModelChatsShareOneSetUp(ChatsShareOneSetUp):
    model = SMALL_MODEL


KEYWORD_CONFIG = {"tool_budget": 3, "always_tools": ["core"],
                  "tool_groups": {"screen": {"tools": ["open_app"], "keywords": ["app", "minimi"]},
                                  "tasks": {"tools": ["schedule_task"], "keywords": ["remind", "every "]},
                                  "units": {"tools": ["convert_units"], "keywords": ["km", "%"]},
                                  "homelab": {"tools": ["service_status"], "keywords": [" ip", "ram", "post"]},
                                  "sharing": {"tools": ["send_picture"], "keywords": ["photo", "think"]}}}
KEYWORD_TOOLS = [{"type": "function", "function": {"name": name}}
                 for name in ("core", "open_app", "schedule_task", "convert_units", "service_status", "send_picture",
                              "spare")]


def picked(request: str) -> list[str]:
    chosen = policy.select_tools(KEYWORD_TOOLS, KEYWORD_CONFIG, request, set())
    return [tool["function"]["name"] for tool in chosen if tool["function"]["name"] != "core"]


class ToolGroupKeywordsMatchWholeWords(unittest.TestCase):
    def test_a_keyword_inside_another_word_picks_nothing(self):
        for request in ("I'm so happy today", "Explain the program", "Everyone was there", "Send me the postcode",
                        "Is my ipad charged?", "Tell me about the grammar",
                        "Explain photosynthesis"):
            with self.subTest(request=request):
                self.assertEqual(picked(request), [])

    def test_whole_words_endings_and_long_stems_still_pick_their_group(self):
        for request, group_tool in (("open the app", "open_app"), ("close my apps", "open_app"),
                                    ("minimise this window", "open_app"), ("set a reminder for 5pm", "schedule_task"),
                                    ("do it every day", "schedule_task"), ("how far is 5km in miles", "convert_units"),
                                    ("what is 20% of 80", "convert_units"), ("what's my ip?", "service_status"),
                                    ("how much RAM is free", "service_status"), ("I posted it", "service_status"),
                                    ("send the photos", "send_picture"), ("what are you thinking", "send_picture")):
            with self.subTest(request=request):
                self.assertIn(group_tool, picked(request.lower()))

    def test_the_guide_lists_the_shared_tools_first_and_the_extra_ones_after(self):
        core = ["research__web_search", "calculate"]
        offered = ["research__read_document", *core]
        shared = tool_guide.guide(core)
        both = tool_guide.guide(offered, first=core)
        self.assertTrue(both.startswith(shared + "\n"))
        self.assertIn("read_document", both[len(shared):])
        self.assertEqual(tool_guide.guide(core, first=core), shared)
        self.assertEqual(prompting.with_tool_guide("Be kind.", [{"function": {"name": name}} for name in offered],
                                                   first=core), f"Be kind.\n\n{both}")


BRAIN_FOLDER = Path(__file__).resolve().parents[1]
SHIPPED = json.loads((BRAIN_FOLDER / "brain.json").read_text(encoding="utf-8"))
LIVE_TOOL_NAMES = json.loads((BRAIN_FOLDER / "tests" / "fixtures" / "live_offered_tools.json").read_text(encoding="utf-8"))[
    "all_tools"]
LIVE_TOOLS = [{"type": "function", "function": {"name": name}} for name in LIVE_TOOL_NAMES]
SMALL_MODEL_BUDGET = SHIPPED["tool_budget_by_size"]["4"]
WORD_FORMS_AND_THEIR_GROUP = (
    ("Is it going to be rainy later?", "weather"), ("Will it be snowy in Leeds?", "weather"),
    ("Is it windy at the coast?", "weather"), ("Is it colder than yesterday?", "weather"),
    ("Will it be warmer at the weekend?", "weather"), ("Which day is the warmest?", "weather"),
    ("Give me some quizzes on the periodic table", "study"), ("Add bread to my checklist", "lists"),
    ("Search my mailbox for the invoice", "email"), ("Look in my codebase for the login handler", "computer"),
    ("Show me the git log for my repository", "documents"), ("List my repositories", "documents"),
    ("What changed on GitHub today?", "documents"), ("Can I see a photograph of the screen?", "sharing"),
    ("Close the application", "screen"), ("Read the scanned letter", "documents"),
    ("Is the scanner page readable?", "documents"), ("I'm planning a trip to Rome", "thinking"),
    ("I planned it badly", "thinking"), ("Save this to my notebook", "notes"), ("I jotted it down somewhere", "notes"),
    ("When is the examination?", "study"), ("pdfを読んで", "documents"), ("emailを確認して", "email"))
PLAIN_WORDS_AND_THE_GROUP_THEY_MUST_NOT_PICK = (
    ("Can you explain how rainbows appear?", "thinking"), ("I'm so happy today", "screen"),
    ("Tell me a joke about programmers", "homelab"), ("Which philosopher said that?", "models"),
    ("Explain photosynthesis to a ten year old", "sharing"), ("That was an excellent answer", "documents"),
    ("Describe the information age", "browser"), ("Give me an example of a metaphor", "study"),
    ("Minimise all the windows", "weather"))
SENTENCE_ENDINGS_THAT_PICK_NOTHING = ("Let's see.", "We'll see!", "That was close!", "What should I read?",
                                      "Do you want to play?", "Nice pic!", "Every. Single. Time.")
EMAIL_ASKS_THAT_TIE_WITH_OTHER_GROUPS = ("Read my latest Gmail", "Open my gmail", "Read Tom's email about the meeting")


def shipped_groups_picked(request: str) -> set[str]:
    lowered = request.lower()
    return {group for group, spec in SHIPPED["tool_groups"].items()
            if any(policy.mentions(keyword, lowered) for keyword in spec.get("keywords", []))}


def group_members(group: str) -> set[str]:
    return {name for name in LIVE_TOOL_NAMES if policy.matches(name, SHIPPED["tool_groups"][group]["tools"])}


def offered_to_a_small_model(request: str) -> set[str]:
    config = {**SHIPPED, "tool_budget": SMALL_MODEL_BUDGET}
    return {tool["function"]["name"] for tool in policy.select_tools(LIVE_TOOLS, config, request, set())}


class CommonWordFormsKeepTheirGroup(unittest.TestCase):
    def test_short_keywords_match_their_doubled_y_and_comparative_forms(self):
        for keyword, text in (("plan", "planned"), ("plan", "planning"), ("plan", "planner"), ("scan", "scanned"),
                              ("scan", "scanner"), ("jot", "jotted"), ("cold", "colder"), ("warm", "warmest"),
                              ("study", "studies"), ("busy", "busier"), ("pdf", "pdfを読んで")):
            with self.subTest(keyword=keyword, text=text):
                self.assertTrue(policy.mentions(keyword, text))

    def test_each_listed_word_picks_its_group(self):
        for request, group in WORD_FORMS_AND_THEIR_GROUP:
            with self.subTest(request=request):
                self.assertIn(group, shipped_groups_picked(request))

    def test_words_that_only_contain_a_keyword_stay_out_of_its_group(self):
        for request, group in PLAIN_WORDS_AND_THE_GROUP_THEY_MUST_NOT_PICK:
            with self.subTest(request=request):
                self.assertNotIn(group, shipped_groups_picked(request))

    def test_a_keyword_ending_in_a_space_needs_a_space_after_it(self):
        for request in SENTENCE_ENDINGS_THAT_PICK_NOTHING:
            with self.subTest(request=request):
                self.assertEqual(shipped_groups_picked(request), set())
        self.assertIn("documents", shipped_groups_picked("read the letter"))


class EmailFitsTheSmallModelBudget(unittest.TestCase):
    def test_every_email_tool_is_offered_when_email_ties_with_another_group(self):
        email = group_members("email")
        for request in EMAIL_ASKS_THAT_TIE_WITH_OTHER_GROUPS:
            with self.subTest(request=request):
                self.assertEqual(email - offered_to_a_small_model(request), set())

    def test_equal_scores_go_to_the_group_with_the_longest_matched_keyword(self):
        config = {"tool_budget": 1, "always_tools": [],
                  "tool_groups": {"short": {"tools": ["short_tool"], "keywords": ["read "]},
                                  "long": {"tools": ["long_tool"], "keywords": ["mailbox"]}}}
        tools = [{"type": "function", "function": {"name": name}} for name in ("short_tool", "long_tool", "spare")]
        picked = policy.select_tools(tools, config, "read my mailbox", set())
        self.assertEqual([tool["function"]["name"] for tool in picked], ["long_tool"])


class KeywordPatternsAreBuiltOnce(unittest.TestCase):
    def test_a_second_selection_compiles_no_new_patterns(self):
        config = {**SHIPPED, "tool_budget": SMALL_MODEL_BUDGET}
        policy.select_tools(LIVE_TOOLS, config, "Remind me to check my email tomorrow", set())
        compiled = policy.compiled_keyword.cache_info().misses
        policy.select_tools(LIVE_TOOLS, config, "Remind me to check my email tomorrow", set())
        self.assertEqual(policy.compiled_keyword.cache_info().misses, compiled)

    def test_only_keywords_whose_word_appears_are_compiled(self):
        config = {**SHIPPED, "tool_budget": SMALL_MODEL_BUDGET}
        policy.compiled_keyword.cache_clear()
        policy.select_tools(LIVE_TOOLS, config, "Remind me to check my email tomorrow", set())
        keywords = sum(len(spec.get("keywords", [])) for spec in SHIPPED["tool_groups"].values())
        self.assertLess(policy.compiled_keyword.cache_info().currsize, keywords // 10)


class ToolGuideNamesEachToolOnce(unittest.TestCase):
    def test_a_rule_mixing_shared_and_extra_tools_names_each_once(self):
        shared = ["calculate", "research__web_search"]
        offered = [*shared, "convert_units", "date_maths"]
        written = tool_guide.guide(offered, first=shared)
        for name in ("calculate", "convert_units", "date_maths"):
            with self.subTest(name=name):
                self.assertEqual(written.count(name), 1, written)
        self.assertTrue(written.startswith(tool_guide.guide(shared, first=shared) + "\n"))


if __name__ == "__main__":
    unittest.main()
