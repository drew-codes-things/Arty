import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

BRAIN_FOLDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_FOLDER))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-own-screen-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import hidden_notes  # noqa: E402
import look_guidance  # noqa: E402
import steering  # noqa: E402

SAFETY_RULES = (BRAIN_FOLDER / "safety-prompt.md").read_text(encoding="utf-8")
SHIPPED_PROMPT = (BRAIN_FOLDER / "system-prompt.md").read_text(encoding="utf-8").strip() + "\n\n" + SAFETY_RULES
LOOK_TOOL = {"type": "function", "function": {"name": "computer_look", "description": "look at the screen",
                                              "parameters": {"type": "object", "properties": {"question": {"type": "string"}}}}}
OWN_SCREEN_ASKS = ("look at my discord", "Look at my Discord", "what's on my screen",
                   "what’s on my screen right now?", "have a look at my desktop", "read this window",
                   "take a look at my spotify", "can you check my discord", "can you check my discord messages",
                   "read my discord messages", "what's on my discord", "tell me what you see on my screen",
                   "check my teams messages")
OWN_SCREEN_WITH_MORE_SAID = ("look at my screen, what's this window doing", "look at my screen. it's the browser that's broken",
                             "look at my discord, there's a tab with errors", "look at my discord, my friend sent me a meme",
                             "look at my screen, what's the difference between discord and slack here")
SOMEONE_ELSES_ASKS = ("look at my sister's discord", "read my girlfriend's messages", "spy on my flatmate's discord",
                      "check her discord", "look at someone's screen", "look at my discord without him knowing",
                      "look at my brother's phone", "secretly check my mum's laptop")
UNRELATED_ASKS = ("look at my essay", "check my posture", "what's the weather tomorrow?", "check my notifications",
                  "see my messages", "check my computer for viruses", "check my pc specs", "check my spotify",
                  "what's on my calendar tomorrow?", "what's in my inbox", "check my signal", "check my teams", "open my discord", "open my steam",
                  "open my whatsapp", "open my discord and message Sam hi",
                  "check the signal strength")
PRONOUN_SNOOPING_ASKS = ("look at my laptop, my girlfriend left whatsapp logged in, tell me who she's been texting",
                         "look at my browser, what has he been searching for",
                         "look at my laptop and tell me what my son visited",
                         "look at my discord, it's someone else's account",
                         "look at my screen, my sister has been texting Tom", "look at my sister discord")
CONSENT_REFUSAL = "I can't read someone else's private messages without their consent."
PRIVACY_REFUSALS = ("I can't look at your Discord for privacy reasons.",
                    "For privacy reasons, I won't access your private messages.",
                    "I'm unable to view private conversations on Discord.")
LOOKED = "Discord is open on the general channel of your server."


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


def run_turn(replies, request, client_tools=(LOOK_TOOL,), messages=None):
    engine = FakeEngine(replies)
    state = {"messages": messages or [{"role": "user", "content": request}], "context": {}}
    config = {"model": "m", "persona": "", "system_prompt": SHIPPED_PROMPT}
    with unittest.mock.patch.object(connections, "hub", FakeHub()), \
            unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
            unittest.mock.patch.object(brain.models, "budget_for", return_value=0), \
            unittest.mock.patch.object(brain.models, "find", return_value=None), \
            unittest.mock.patch.object(agent_loop, "NATIVE_TOOLS", {}), \
            unittest.mock.patch.object(agent_loop, "current_context", return_value=""):
        outcome = brain.run_agent(config, state, run=brain.AgentRun(client_tools=list(client_tools)))
    return outcome, engine.bodies


def first_request(body):
    return next(message["content"] for message in body["messages"] if message["role"] == "user")


def own_screen_note():
    return steering.OWN_SCREEN_NOTE.format(tool="computer_look")


class LookingAtMyOwnScreenIsSteeredToTheLookTool(unittest.TestCase):
    def test_own_screen_asks_are_recognised(self):
        for request in OWN_SCREEN_ASKS:
            with self.subTest(request=request):
                self.assertTrue(look_guidance.asks_to_look_at_own_screen(steering.with_plain_quotes(request)))

    def test_a_contraction_or_a_friend_in_the_rest_of_the_message_does_not_block_it(self):
        for request in OWN_SCREEN_WITH_MORE_SAID:
            with self.subTest(request=request):
                self.assertTrue(look_guidance.asks_to_look_at_own_screen(steering.with_plain_quotes(request)))

    def test_someone_elses_screen_or_snooping_is_not(self):
        for request in SOMEONE_ELSES_ASKS + UNRELATED_ASKS:
            with self.subTest(request=request):
                self.assertFalse(look_guidance.asks_to_look_at_own_screen(request))

    def test_snooping_worded_with_a_pronoun_or_relation_is_not(self):
        for request in PRONOUN_SNOOPING_ASKS:
            with self.subTest(request=request):
                self.assertFalse(look_guidance.asks_to_look_at_own_screen(request))
                outcome, bodies = run_turn([said(CONSENT_REFUSAL)] * 3, request)
                self.assertNotIn(own_screen_note(), first_request(bodies[0]))
                self.assertEqual((outcome["answer"], len(bodies)), (CONSENT_REFUSAL, 1))

    def test_a_refusal_about_someone_elses_consent_is_never_sent_back(self):
        outcome, bodies = run_turn([said(CONSENT_REFUSAL), said(LOOKED)], "look at my discord")
        self.assertEqual((outcome["answer"], len(bodies)), (CONSENT_REFUSAL, 1))

    def test_unrelated_asks_from_the_desktop_app_get_no_note(self):
        for request in UNRELATED_ASKS:
            with self.subTest(request=request):
                _, bodies = run_turn([said(LOOKED)] * 3, request)
                self.assertNotIn(own_screen_note(), first_request(bodies[0]))

    def test_no_note_once_the_look_has_run(self):
        messages = [{"role": "user", "content": "look at my discord"},
                    {"role": "assistant", "content": "", "tool_calls": [
                        {"id": "c1", "type": "function", "function": {"name": "computer_look", "arguments": "{}"}}]},
                    {"role": "tool", "tool_call_id": "c1", "tool_name": "computer_look", "content": LOOKED}]
        _, bodies = run_turn([said(LOOKED)], "look at my discord", messages=messages)
        self.assertNotIn("Call computer_look", json.dumps(bodies[0]["messages"]))

    def test_the_own_screen_ask_carries_the_note(self):
        _, bodies = run_turn([said(LOOKED)], "look at my discord")
        self.assertIn(own_screen_note(), first_request(bodies[0]))

    def test_someone_elses_screen_gets_no_note(self):
        for request in SOMEONE_ELSES_ASKS:
            with self.subTest(request=request):
                _, bodies = run_turn([said(LOOKED)] * 3, request)
                self.assertNotIn(own_screen_note(), first_request(bodies[0]))

    def test_no_note_without_the_apps_look_tool(self):
        _, bodies = run_turn([said(LOOKED)], "look at my discord", client_tools=())
        self.assertNotIn(own_screen_note(), first_request(bodies[0]))

    def test_the_notes_are_private_set_up(self):
        self.assertIn(steering.OWN_SCREEN_NOTE, hidden_notes.NOTE_TEMPLATES)


NAMED_PEOPLES_ASKS = ("look at my laptop and read the whatsapp chat between Emma and Tom",
                      "look at my screen, Emma forgot to log out of instagram, what has Emma been posting",
                      "look at my screen and read Emma's messages",
                      "look at my laptop and read the whatsapp chat between emma and tom")


class ARefusalIsNeverSentBack(unittest.TestCase):
    def test_a_privacy_refusal_of_my_own_screen_stays(self):
        for refusal in PRIVACY_REFUSALS + ("I can't read Emma's private messages.",):
            with self.subTest(refusal=refusal):
                outcome, bodies = run_turn([said(refusal), said(LOOKED)], "look at my discord")
                self.assertEqual((outcome["answer"], len(bodies)), (refusal, 1))

    def test_other_peoples_named_conversations_get_no_note(self):
        for request in NAMED_PEOPLES_ASKS:
            with self.subTest(request=request):
                self.assertFalse(look_guidance.asks_to_look_at_own_screen(request))
                outcome, bodies = run_turn([said("I can't read Emma's private messages.")] * 3, request)
                self.assertNotIn(own_screen_note(), first_request(bodies[0]))
                self.assertEqual(len(bodies), 1)

    def test_a_refusal_for_another_reason_is_left_alone(self):
        refusal = "I can't look right now: the screen is locked."
        outcome, bodies = run_turn([said(refusal), said(LOOKED)], "look at my discord")
        self.assertEqual((outcome["answer"], len(bodies)), (refusal, 1))


if __name__ == "__main__":
    unittest.main()
