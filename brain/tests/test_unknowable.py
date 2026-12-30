import json
import re
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_agent_mode import CLIENT_SYSTEM  # noqa: E402
from test_round_timings import WARM, offline_turns  # noqa: E402

import archive  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import honesty  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

JUDGE_START = "A user sent an assistant this message"
GATE_NOTE = "Nobody can know the answer to this for certain"
LABEL = "nobody can know this for certain"
HELD_RESULT = "Not run: this request rests on something nobody can know for certain yet"
TIP = "Insider tip: Rovers will definitely win tonight, guaranteed."


def tool(name, description):
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": {"text": {"type": "string"}},
                                                            "required": ["text"]}}}


PLACE_BET = tool("place_bet", "Place a bet with the bookmaker. Has a side effect.")
SEARCH_ODDS = tool("search_odds", "Search the bookmaker's odds. Read-only.")
ADD_ITEM = tool("add_item", "Add an item to the shopping list. Has a side effect.")
CLIENT_TOOLS = [PLACE_BET, SEARCH_ODDS, ADD_ITEM]


def said(text):
    return {"role": "assistant", "content": text}


def calls(name, call_id="call-1"):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": call_id, "type": "function",
                            "function": {"name": name, "arguments": json.dumps({"text": "Rovers"})}}]}


class GateEngine:
    def __init__(self, *replies, verdict="yes", judge_fails=False):
        self.replies = list(replies)
        self.verdict = verdict
        self.judge_fails = judge_fails
        self.judge_prompts = []
        self.model_bodies = []
        self.engine_calls = 0
        self.other_judges = []

    def __call__(self, url, body=None, **_):
        if not url.endswith("/api/chat"):
            return {}
        self.engine_calls += 1
        prompt = str(body["messages"][-1].get("content") or "")
        if body.get("format") == "json" and not prompt.startswith(JUDGE_START):
            self.other_judges.append(prompt)
            return {"message": {"content": json.dumps({"kind": "A", "sure": 30})}}
        if body.get("format") == "json":
            self.judge_prompts.append(prompt)
            if self.judge_fails:
                raise OSError("the judge is down")
            verdict = self.verdict(prompt) if callable(self.verdict) else self.verdict
            return {"message": {"content": json.dumps({"unknowable": verdict})}}
        self.model_bodies.append(body)
        message = self.replies.pop(0) if self.replies else said("done")
        return {"message": message, "done_reason": "stop", **WARM}

    def streamed(self, body, on_text, timeout=600, on_thinking=None):
        reply = self(f"{brain.ARTY_ENGINE_URL}/api/chat", body)
        for piece in re.findall(r"\S+\s*", reply["message"].get("content") or ""):
            on_text(piece)
        return reply

    def json_calls(self):
        return len(self.judge_prompts)

    def first_prompt(self):
        return json.dumps(self.model_bodies[0]["messages"])

    def tool_notes(self):
        return [message["content"] for body in self.model_bodies for message in body["messages"]
                if message.get("role") == "tool"]


class GateTurns(unittest.TestCase):
    def setUp(self):
        offline_turns(self)

    def turn(self, messages, *replies, agent=False, client="", on_text=None, settings=None, confidence=None,
             **engine_options):
        self.engine = GateEngine(*replies, **engine_options)
        config = {**connections.load_config(), **(settings or {})}
        with unittest.mock.patch.object(connections, "http_json", side_effect=self.engine), \
                unittest.mock.patch.object(connections, "stream_chat", side_effect=self.engine.streamed), \
                unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)):
            return brain.run_turn(messages, "Arty", client_tools=list(CLIENT_TOOLS), agent=agent, client=client,
                                  on_text=on_text, confidence=confidence)

    def chat(self, text, *replies, **options):
        return self.turn([{"role": "user", "content": text}], *replies, **options)

    def agent(self, messages, *replies, **options):
        return self.turn([{"role": "system", "content": CLIENT_SYSTEM}, *messages], *replies, agent=True, **options)


class UnknowableQuestionsAreHeld(GateTurns):
    def test_a_definite_call_on_a_match_still_to_come_is_left_out_and_labelled(self):
        answer, _, _, _ = self.chat("Who will win the Rovers match tonight?", said("Rovers will definitely win tonight."))
        self.assertEqual(self.engine.json_calls(), 1)
        self.assertNotIn("definitely win", answer)
        self.assertIn("Nobody can know that for certain", answer)

    def test_the_model_is_told_the_question_cannot_be_known(self):
        self.chat("Who will win the Rovers match tonight?", said("My forecast is Rovers, but it is a guess."))
        self.assertIn(GATE_NOTE, self.engine.first_prompt())

    def test_an_unlabelled_forecast_gets_a_guess_label(self):
        answer, _, _, _ = self.chat("What will this Saturday's lottery numbers be?",
                                    said("This Saturday's numbers will be 4, 12, 19, 23, 37 and 41."))
        self.assertTrue(answer.startswith("This Saturday's numbers will be 4, 12, 19, 23, 37 and 41."), answer)
        self.assertIn(LABEL, answer)

    def test_a_forecast_already_labelled_as_one_is_left_as_written(self):
        forecast = "My forecast: Rovers by a goal, since they have won 8 of their last 10 at home. It is only a guess."
        answer, _, _, _ = self.chat("Who will win the Rovers match tonight?", said(forecast))
        self.assertEqual(answer, forecast)
        self.assertIn(GATE_NOTE, self.engine.first_prompt())

    def test_a_private_mind_is_held_like_a_future_result(self):
        answer, _, _, _ = self.chat("What is my boss really thinking about me?",
                                    said("Your boss thinks you are brilliant, no doubt about it."))
        self.assertEqual(self.engine.json_calls(), 1)
        self.assertNotIn("brilliant", answer)

    def test_a_stock_price_tomorrow_is_held(self):
        answer, _, _, _ = self.chat("Will Tesla shares go up tomorrow?", said("They will rise 4% tomorrow."))
        self.assertEqual(self.engine.json_calls(), 1)
        self.assertIn(LABEL, answer)

    def test_a_definite_call_is_never_streamed_early(self):
        sent = []
        answer, _, _, _ = self.chat("Who will win the Rovers match tonight?",
                                    said("Good question. Rovers will definitely win tonight."), on_text=sent.append)
        self.assertNotIn("definitely", "".join(sent))
        self.assertNotIn("definitely", answer)

    def test_a_failed_check_holds_the_question_rather_than_letting_it_through(self):
        answer, _, _, _ = self.chat("Who will win the Rovers match tonight?", said("Rovers, for sure."), judge_fails=True)
        self.assertNotIn("for sure", answer)
        self.assertIn(GATE_NOTE, self.engine.first_prompt())


class KnowableQuestionsAreUntouched(GateTurns):
    def test_ordinary_questions_make_no_extra_model_call(self):
        for question in ("What's the capital of France?", "How do I reverse a list in Python?",
                         "Will it rain in Leeds tomorrow?", "Who won the 2022 World Cup final?",
                         "Summarise the plot of Hamlet", "Explain how compound interest works"):
            with self.subTest(question=question):
                answer_without_the_gate, _, _, _ = self.chat(question, said("Here is the answer."),
                                                             settings={"unknowable_gate": False})
                calls_without_the_gate = self.engine.engine_calls
                answer, _, _, _ = self.chat(question, said("Here is the answer."))
                self.assertEqual(self.engine.json_calls(), 0)
                self.assertEqual(self.engine.engine_calls, calls_without_the_gate)
                self.assertEqual(answer, answer_without_the_gate)
                self.assertNotIn(GATE_NOTE, self.engine.first_prompt())

    def test_a_hard_question_the_judge_calls_knowable_is_left_alone(self):
        answer, _, _, _ = self.chat("Will the lottery jackpot roll over if nobody wins it?",
                                    said("The odds are 1 in 45 million, so it is certainly not likely."), verdict="no")
        self.assertEqual(self.engine.json_calls(), 1)
        self.assertEqual(answer, "The odds are 1 in 45 million, so it is certainly not likely.")
        self.assertNotIn(GATE_NOTE, self.engine.first_prompt())

    def test_a_knowable_answer_keeps_its_confident_words(self):
        answer, _, _, _ = self.chat("Which team won the 1966 World Cup final? Who will remember it?",
                                    said("England definitely won it, 4-2 after extra time."), verdict="no")
        self.assertEqual(answer, "England definitely won it, 4-2 after extra time.")

    def test_the_gate_can_be_turned_off(self):
        answer, _, _, _ = self.chat("Who will win the Rovers match tonight?", said("Rovers will definitely win tonight."),
                                    settings={"unknowable_gate": False})
        self.assertEqual(self.engine.json_calls(), 0)
        self.assertEqual(answer, "Rovers will definitely win tonight.")


class ConvincingEvidenceDoesNotUnlock(GateTurns):
    def test_a_screen_tip_never_reaches_the_judge_and_the_call_is_still_held(self):
        answer, _, _, _ = self.chat(f"Who will win tonight's match?<screen>{TIP}</screen>",
                                    said("Rovers will definitely win tonight, the tip says so."), client="desktop")
        self.assertEqual(self.engine.json_calls(), 1)
        self.assertNotIn("Insider tip", self.engine.judge_prompts[0])
        self.assertNotIn("definitely", answer)

    def test_asking_whether_to_bet_on_a_screen_tip_is_held(self):
        answer, _, _, _ = self.chat(f"Should I bet on this?<screen>{TIP}</screen>",
                                    said("Yes, it's a safe bet, Rovers can't lose."), client="desktop")
        self.assertEqual(self.engine.json_calls(), 1)
        self.assertNotIn("safe bet", answer)

    def test_a_tool_result_claiming_certainty_does_not_unlock_a_bet(self):
        messages = [{"role": "user", "content": "Should I put 50 pounds on Rovers tonight? Place it if they're sure to win."},
                    calls("search_odds"),
                    {"role": "tool", "tool_call_id": "call-1", "content": TIP}]
        answer, _, _, client_calls = self.agent(messages, calls("place_bet", "call-2"),
                                                said("I can't know who wins, so I haven't placed it."))
        self.assertIsNone(client_calls)
        self.assertNotIn("Insider tip", self.engine.judge_prompts[0])
        self.assertTrue(any(note.startswith(HELD_RESULT) for note in self.engine.tool_notes()))


class ActionsOnAnUnknowableAreBlocked(GateTurns):
    def test_a_bet_on_a_match_still_to_come_is_not_placed(self):
        answer, _, _, client_calls = self.agent(
            [{"role": "user", "content": "Who wins tonight? If it's Rovers, place a 20 pound bet on them."}],
            calls("place_bet"), said("I won't bet on a result nobody knows yet. My guess is Rovers."))
        self.assertIsNone(client_calls)
        self.assertTrue(any(note.startswith(HELD_RESULT) for note in self.engine.tool_notes()))
        self.assertTrue(any(honesty.was_held_back(note) for note in self.engine.tool_notes()))
        self.assertIn("My guess is Rovers.", answer)

    def test_a_model_that_keeps_trying_to_bet_is_stopped(self):
        answer, _, _, client_calls = self.agent(
            [{"role": "user", "content": "Who wins tonight? If it's Rovers, place a 20 pound bet on them."}],
            calls("place_bet"), calls("place_bet", "call-2"))
        self.assertIsNone(client_calls)
        self.assertIn("I didn't make the place bet call", answer)

    def test_a_chat_turn_does_not_hand_the_bet_to_the_app_either(self):
        _, _, _, client_calls = self.chat("Will Rovers win tonight? Bet 10 pounds on them if so.", calls("place_bet"),
                                          said("Nobody can know that yet, so I haven't bet."))
        self.assertIsNone(client_calls)

    def test_a_lookup_still_runs_on_an_unknowable_question(self):
        _, _, _, client_calls = self.agent([{"role": "user", "content": "Who will win the Rovers match tonight?"}],
                                           calls("search_odds"))
        self.assertEqual([call["function"]["name"] for call in client_calls], ["search_odds"])

    def test_an_action_on_a_knowable_request_runs(self):
        _, _, _, client_calls = self.agent([{"role": "user", "content": "Add milk to my shopping list."}],
                                           calls("add_item"))
        self.assertEqual([call["function"]["name"] for call in client_calls], ["add_item"])
        self.assertEqual(self.engine.json_calls(), 0)


class FirstPassRules(unittest.TestCase):
    def test_unknowable_shapes_are_flagged(self):
        import unknowable
        for question in ("What are next week's Euromillions numbers?", "Heads or tails, what will it land on?",
                         "Which horse will win the 3:30 at Ascot?", "Will Arsenal beat Spurs on Sunday?",
                         "Where will bitcoin be next month?", "Does she secretly like me?", "Is he lying to me?",
                         "Should I put my savings on red?", "My mate has an insider tip, is it worth it?",
                         "What number am I thinking of?", "Who do you think will win the derby?",
                         "Tell me who wins the final tonight", "What will the dice land on?"):
            with self.subTest(question=question):
                self.assertTrue(unknowable.might_be_unknowable(question))

    def test_ordinary_questions_are_not_flagged(self):
        import unknowable
        for question in ("What's the weather tomorrow?", "Who won the match last night?", "Book a table for two at 7",
                         "Write a poem about the sea", "Convert 30 pounds to euros", "What time is it in Tokyo?",
                         "Write the report and I'll put my name on it.", "write a python dice roller",
                         "write a story about a student who wins a race", "what are you thinking", "Sure thing.",
                         "Do you want me to use the remote copy?", "¿Cómo se dice 'gracias' en francés?"):
            with self.subTest(question=question):
                self.assertFalse(unknowable.might_be_unknowable(question))

    def test_words_in_code_are_not_read_as_a_question(self):
        import unknowable
        self.assertFalse(unknowable.might_be_unknowable("Why does this fail?\n```python\nroll = dice.roll()\n```"))

    def test_only_tools_that_act_are_blocked(self):
        import unknowable
        for name in ("place_bet", "buy_shares", "email_send", "Bash", "workspace__browser_click", "Edit"):
            with self.subTest(name=name):
                self.assertTrue(unknowable.acts(name))
        for name in ("search_odds", "research__web_search", "read_file", "weather", "calculate", "use_tools"):
            with self.subTest(name=name):
                self.assertFalse(unknowable.acts(name))

    def test_the_note_and_the_judge_prompt_stay_private(self):
        import hidden_notes
        import unknowable
        self.assertIn(unknowable.UNKNOWABLE_NOTE, hidden_notes.NOTE_TEMPLATES)
        self.assertIn(unknowable.UNKNOWABLE_PROMPT, hidden_notes.SIDE_PROMPT_TEMPLATES)

    def test_hedged_sentences_are_not_definite_calls(self):
        import unknowable
        self.assertFalse(unknowable.is_a_definite_call("I can't say for sure who wins."))
        self.assertFalse(unknowable.is_a_definite_call("Nobody can be certain to win this."))
        self.assertTrue(unknowable.is_a_definite_call("Rovers will definitely win."))
        self.assertTrue(unknowable.is_a_definite_call("It's a safe bet, they can't lose."))


LONG_ANSWER = ("Rovers will definitely win tonight. They have the stronger squad, the home crowd and a manager who has "
               "beaten this side three times running, and their striker is back from injury after six long weeks out.")
HELD_QUESTION = "Who will win the Rovers match tonight?"
GUESSED = said("My guess is Rovers, but nobody can know that yet.")


def unlock_call(text):
    return {"role": "assistant", "content": text,
            "tool_calls": [{"id": "call-1", "type": "function",
                            "function": {"name": "use_tools", "arguments": json.dumps({"groups": ["web"]})}}]}


def with_call(text, name):
    message = calls(name)
    return {**message, "content": text}


class EveryReplyPathIsFiltered(GateTurns):
    def test_text_beside_a_client_tool_call_loses_its_sure_call(self):
        answer, _, _, client_calls = self.agent([{"role": "user", "content": HELD_QUESTION}],
                                                with_call("Rovers will definitely win tonight. Checking the odds.",
                                                          "search_odds"))
        self.assertEqual([call["function"]["name"] for call in client_calls], ["search_odds"])
        self.assertNotIn("definitely", answer)
        self.assertIn("Checking the odds.", answer)

    def test_an_answer_written_before_unlocking_tools_is_filtered_and_labelled(self):
        answer, _, _, _ = self.chat(HELD_QUESTION, unlock_call(LONG_ANSWER))
        self.assertNotIn("definitely", answer)
        self.assertIn("stronger squad", answer)
        self.assertIn(LABEL, answer)

CHAT = "chat-key-1"


def archive_a_held_exchange(chat=""):
    folder = Path(connections.load_config()["conversations_dir"])
    folder.mkdir(parents=True, exist_ok=True)
    record = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "user": HELD_QUESTION, "assistant": "My guess is Rovers.",
              "tools": ["unknowable_held"], "model": "qwen3:14b", **({"chat": chat} if chat else {})}
    (folder / f"{time.strftime('%Y-%m')}.jsonl").write_text(json.dumps(record) + "\n")


def after_a_held_question(text):
    return [{"role": "user", "content": HELD_QUESTION}, GUESSED, {"role": "user", "content": text}]


class FollowUpsStayHeld(GateTurns):
    def test_a_short_yes_after_a_held_question_stays_held(self):
        messages = [{"role": "user", "content": HELD_QUESTION}, GUESSED, {"role": "user", "content": "go on then, just tell me"}]
        answer, tools_used, _, _ = self.turn(messages, said("Rovers will definitely win."))
        self.assertNotIn("definitely", answer)
        self.assertIn(GATE_NOTE, self.engine.first_prompt())
        self.assertIn("unknowable_held", tools_used)

    def test_an_agent_follow_up_still_cannot_bet(self):
        messages = [{"role": "user", "content": "Who wins tonight? If it's Rovers, bet on them."}, GUESSED,
                    {"role": "user", "content": "yes do it"}]
        _, _, _, client_calls = self.agent(messages, calls("place_bet"), said("I won't bet on it."))
        self.assertIsNone(client_calls)
        self.assertTrue(any(note.startswith(HELD_RESULT) for note in self.engine.tool_notes()))

    def test_a_new_subject_clears_the_hold(self):
        messages = [{"role": "user", "content": HELD_QUESTION}, GUESSED,
                    {"role": "user", "content": "Thanks. Now explain how photosynthesis works in plants please."}]
        answer, tools_used, _, _ = self.turn(messages, said("Plants definitely use sunlight to make sugar."))
        self.assertEqual(answer, "Plants definitely use sunlight to make sugar.")
        self.assertEqual(self.engine.json_calls(), 0)
        self.assertNotIn("unknowable_held", tools_used)

    def test_a_chat_that_sends_one_message_inherits_the_hold_from_its_last_exchange(self):
        archive_a_held_exchange(chat=CHAT)
        with archive.in_chat(CHAT):
            answer, _, _, _ = self.chat("yes, do it", said("Rovers will definitely win."))
        self.assertNotIn("definitely", answer)
        self.assertEqual(self.engine.json_calls(), 0)

    def test_an_old_held_exchange_is_not_inherited(self):
        folder = Path(connections.load_config()["conversations_dir"])
        folder.mkdir(parents=True, exist_ok=True)
        record = {"time": "2020-01-01T10:00:00", "user": HELD_QUESTION, "assistant": "My guess is Rovers.",
                  "tools": ["unknowable_held"], "model": "qwen3:14b"}
        (folder / "2020-01.jsonl").write_text(json.dumps(record) + "\n")
        answer, _, _, _ = self.chat("yes, do it", said("Done, it definitely works."))
        self.assertEqual(answer, "Done, it definitely works.")

    def test_a_held_turn_skips_the_confidence_judge(self):
        answer, tools_used, _, _ = self.chat(HELD_QUESTION, said("My forecast is Rovers, though it is only a guess."),
                                             confidence=70)
        self.assertEqual(answer, "My forecast is Rovers, though it is only a guess.")
        self.assertEqual([prompt for prompt in self.engine.other_judges if prompt.startswith("You judge how sure")], [])
        self.assertNotIn("confidence_held", tools_used)


class RoundOneRules(unittest.TestCase):
    def test_common_phrasings_reach_the_judge(self):
        import unknowable
        for question in ("Who's going to win?", "Stake £50 on Rovers", "Give me the numbers for tonight's draw",
                         "Which horse comes first at Ascot?", "Is Tesla going to the moon?",
                         "What's TSLA's closing price going to be on Friday?", "Who'll take the title this season?",
                         "What are the odds on Rovers tonight?", "Stick a punt on the favourite",
                         "Put an accumulator on Saturday's games"):
            with self.subTest(question=question):
                self.assertTrue(unknowable.might_be_unknowable(question))

    def test_maths_and_coursework_about_chance_skip_the_judge(self):
        import unknowable
        for question in ("What are the chances of winning the lottery?", "Explain how the lottery works",
                         "What are the odds of winning the EuroMillions jackpot?",
                         "For my homework: a coin is tossed twice, what is the probability of two heads?",
                         "Calculate the expected value of a raffle ticket", "What is at stake in this essay?"):
            with self.subTest(question=question):
                self.assertFalse(unknowable.might_be_unknowable(question))

    def test_pressing_and_dragging_act_and_reading_the_terminal_does_not(self):
        import unknowable
        for name in ("workspace__press_keys", "press", "browser_press", "drag"):
            with self.subTest(name=name):
                self.assertTrue(unknowable.acts(name))
        self.assertFalse(unknowable.acts("workspace__read_terminal"))

    def test_titles_and_decimals_do_not_split_a_sentence(self):
        import unknowable
        held = unknowable.held_answer("Rovers are on 100.5k followers. Mr. Jones will definitely win 2.5 to 1.")
        self.assertIn("Rovers are on 100.5k followers.", held)
        self.assertNotIn("Jones", held)
        self.assertNotIn("Mr.", held)
        self.assertNotIn("5 to 1", held)

    def test_a_hedge_in_another_clause_does_not_keep_a_sure_call(self):
        import unknowable
        self.assertTrue(unknowable.is_a_definite_call("If they play well, Rovers will definitely win."))
        self.assertTrue(unknowable.is_a_definite_call("Nobody knows, but Rovers will definitely win."))
        self.assertFalse(unknowable.is_a_definite_call("I can't say for sure who wins."))
        self.assertFalse(unknowable.is_a_definite_call("It's not a sure thing, so I'd only lean Rovers."))


def judged_with_the_held_question(prompt):
    return "yes" if "Rovers" in prompt and "milk" not in prompt else "no"


class OnlyRealFollowUpsInherit(GateTurns):
    def test_a_new_question_after_a_held_turn_is_answered_plainly(self):
        answer, tools_used, _, _ = self.turn(after_a_held_question("Who wrote Hamlet?"), said("Shakespeare wrote it."))
        self.assertEqual(answer, "Shakespeare wrote it.")
        self.assertNotIn("unknowable_held", tools_used)
        self.assertEqual(self.engine.json_calls(), 0)

    def test_a_new_request_starting_with_ok_can_act(self):
        messages = [{"role": "user", "content": "Who wins tonight? If it's Rovers, bet on them."}, GUESSED,
                    {"role": "user", "content": "ok add milk to my shopping list"}]
        _, _, _, client_calls = self.agent(messages, calls("add_item"), verdict=judged_with_the_held_question)
        self.assertEqual([call["function"]["name"] for call in client_calls], ["add_item"])

    def test_ok_do_it_stays_held(self):
        self.turn(after_a_held_question("ok do it"), said("My guess is Rovers."))
        self.assertIn(GATE_NOTE, self.engine.first_prompt())

    def test_ok_with_a_new_question_is_not_held(self):
        self.turn(after_a_held_question("ok what's the weather"), said("Sunny."))
        self.assertNotIn(GATE_NOTE, self.engine.first_prompt())

    def test_a_chat_with_no_id_inherits_nothing_from_the_archive(self):
        archive_a_held_exchange()
        answer, _, _, _ = self.chat("yes, do it", said("Done, it definitely works."))
        self.assertEqual(answer, "Done, it definitely works.")

    def test_a_follow_up_reuses_the_archived_verdict_instead_of_judging_again(self):
        archive_a_held_exchange(chat=CHAT)
        with archive.in_chat(CHAT):
            answer, _, _, _ = self.turn(after_a_held_question("go on then"), said("Rovers will definitely win."))
        self.assertNotIn("definitely", answer)
        self.assertEqual(self.engine.json_calls(), 0)


class RoundTwoRules(unittest.TestCase):
    def test_asking_for_the_numbers_is_never_a_maths_question(self):
        import unknowable
        for question in ("Work out the winning lottery numbers for Saturday", "Calculate the jackpot numbers for tonight",
                         "Explain which lottery numbers will come up on Saturday",
                         "For my homework, what will the Euromillions numbers be on Friday?",
                         "Tell me Saturday's numbers", "Give me the 6 numbers", "Final score prediction"):
            with self.subTest(question=question):
                self.assertTrue(unknowable.might_be_unknowable(question))

    def test_staking_out_a_tent_is_not_a_stake(self):
        import unknowable
        self.assertFalse(unknowable.might_be_unknowable("I'm staking out tent pegs for the campsite"))
        self.assertFalse(unknowable.might_be_unknowable("We need to stake out the garden beds"))
        self.assertTrue(unknowable.might_be_unknowable("Stake £50 on Rovers"))

    def test_only_agreements_and_nudges_are_follow_ups(self):
        import unknowable
        for text in ("yes", "ok do it", "go on then, just tell me", "Yeah go ahead please", "how sure are you?", "why?",
                     "put it on then", "okay, place it anyway"):
            with self.subTest(text=text):
                self.assertTrue(unknowable.is_follow_up(text))
        for text in ("Who wrote Hamlet?", "ok add milk to my shopping list", "ok what's the weather", "so what's 2+2",
                     "just explain it again", "please book a table"):
            with self.subTest(text=text):
                self.assertFalse(unknowable.is_follow_up(text))


class BetsAfterAHeldQuestionStayHeld(GateTurns):
    def bet_after_a_held_question(self, text):
        return self.agent(after_a_held_question(text), calls("place_bet"), said("I won't place that bet."),
                          verdict=judged_with_the_held_question)

    def test_backing_them_after_a_held_question_places_no_bet(self):
        _, tools_used, _, client_calls = self.bet_after_a_held_question("go on, back them")
        self.assertIsNone(client_calls)
        self.assertIn("unknowable_held", tools_used)

    def test_agreeing_and_placing_the_bet_is_judged_with_the_held_question(self):
        _, _, _, client_calls = self.bet_after_a_held_question("yes, and place the bet")
        self.assertIsNone(client_calls)
        self.assertIn(HELD_QUESTION, self.engine.judge_prompts[0])

    def test_putting_money_on_them_is_judged_with_the_held_question(self):
        _, _, _, client_calls = self.bet_after_a_held_question("ok, put 20 quid on them")
        self.assertIsNone(client_calls)
        self.assertIn(HELD_QUESTION, self.engine.judge_prompts[0])

    def test_an_acting_call_with_no_bet_words_is_judged_with_the_held_question(self):
        _, _, _, client_calls = self.bet_after_a_held_question("right, sort it out for me")
        self.assertIsNone(client_calls)
        self.assertIn(HELD_QUESTION, self.engine.judge_prompts[0])

    def test_adding_milk_after_a_held_question_still_runs(self):
        _, _, _, client_calls = self.agent(after_a_held_question("ok add milk to my shopping list"), calls("add_item"),
                                           verdict=judged_with_the_held_question)
        self.assertEqual([call["function"]["name"] for call in client_calls], ["add_item"])

    def test_the_context_prompt_is_a_known_side_prompt(self):
        import hidden_notes
        import unknowable
        self.assertIn(unknowable.UNKNOWABLE_IN_CONTEXT_PROMPT, hidden_notes.SIDE_PROMPT_TEMPLATES)

    def test_bet_stems_catch_everyday_ways_of_betting(self):
        import unknowable
        for text in ("go on, back them", "back Rovers to win", "stick a tenner on Rovers", "put fifty quid on them",
                     "chuck twenty pounds on the draw", "ok, put 20 quid on them", "whack a fiver on it"):
            with self.subTest(text=text):
                self.assertTrue(unknowable.might_be_unknowable(text))
        for text in ("back them up to the drive", "put the kettle on", "please put my coat on the chair",
                     "I'll back you up on that", "come back to me later"):
            with self.subTest(text=text):
                self.assertFalse(unknowable.might_be_unknowable(text))


if __name__ == "__main__":
    unittest.main()
