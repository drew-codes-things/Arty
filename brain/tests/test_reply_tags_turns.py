import json
import random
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

from test_review_brain import Server  # noqa: E402
from test_shared_prompt_start import (CONFIG, MAIN_MODEL, THREADS_RIGHT_AWAY, FakeHub, rendered_tools_first, shared_length)  # noqa: E402
from test_tag_reader import ORDINARY, PARTS, SPLIT_ROUNDS, cut_at_random, read  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import honesty  # noqa: E402
import main_calls  # noqa: E402
import models  # noqa: E402
import prompting  # noqa: E402
import reply_tags  # noqa: E402
import revision_plan  # noqa: E402
import turn_records  # noqa: E402
import turn_sources  # noqa: E402
import turn_trace  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

ASK = "Tell me something nice about otters."
TAGGED = ("[[emotion:happy 0.8 4s]] Otters hold hands while they sleep. [[gesture:nod]] They keep a favourite stone too. "
          "[[outfit:evening]] [[outfit:secret]] That is all.")
CLEAN = "Otters hold hands while they sleep. They keep a favourite stone too. That is all."
HAPPY = {"type": "emotion", "name": "happy", "strength": 0.8, "seconds": 4}
NOD = {"type": "gesture", "name": "nod"}
EVENING = {"type": "outfit", "id": "evening"}
FIELD = {"version": 1, "outfits": ["day", "evening", "Not An Id"]}
PIECE_CHARS = 7
SOUND = {"false_claims": [], "facts": []}


class StandInEngine:
    def __init__(self):
        self.bodies = []
        self.replies = [TAGGED]
        self.done_reason = "stop"
        self.eval_count = 9
        self.breaks_after = None
        self.is_stopped_by_the_user = False

    def next_reply(self) -> dict:
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        message = reply if isinstance(reply, dict) else {"content": reply}
        return {"message": {"role": "assistant", "tool_calls": [], **message}, "done": True, "done_reason": self.done_reason,
                "eval_count": self.eval_count}

    def json(self, url, body=None, headers=None, timeout=600):
        self.bodies.append(body)
        if body.get("format") is not None:
            return {"message": {"role": "assistant", "content": json.dumps(SOUND)}, "done": True, "done_reason": "stop"}
        return self.next_reply()

    def stream(self, body, on_text, timeout=600, on_thinking=None):
        self.bodies.append(body)
        reply = self.next_reply()
        content = reply["message"]["content"]
        for start in range(0, len(content), PIECE_CHARS):
            if self.breaks_after is not None and start >= self.breaks_after:
                if self.is_stopped_by_the_user:
                    for key in list(turn_records.records.items):
                        turn_records.records.stop(key)
                    raise turn_trace.StoppedByTheUser()
                raise RuntimeError("model error: the engine stopped")
            on_text(content[start:start + PIECE_CHARS])
        return reply

    def main_bodies(self) -> list[dict]:
        return [body for body in self.bodies if body.get("format") is None and "messages" in body]


def asking(text: str) -> list[dict]:
    return [{"role": "user", "content": text}]


class TaggedTurns(Server):
    def setUp(self):
        super().setUp()
        self.engine, self.archived, self.learned = StandInEngine(), [], []
        isolated_state.forget_turns()
        reply_tags.wordless_replies.words.clear()
        for patch in (unittest.mock.patch.object(connections, "hub", FakeHub()),
                      unittest.mock.patch.object(connections, "engine_or_plain_json", side_effect=self.engine.json),
                      unittest.mock.patch.object(connections, "engine_stream", side_effect=self.engine.stream),
                      unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(CONFIG)),
                      unittest.mock.patch.object(main_calls, "read_main", return_value=None),
                      unittest.mock.patch.object(models, "find", return_value=MAIN_MODEL),
                      unittest.mock.patch.object(brain, "archive_turn", side_effect=lambda *args: self.archived.append(args[2])),
                      unittest.mock.patch.object(brain, "extract_memories",
                                                 side_effect=lambda config, said, answer, **_: self.learned.append(answer)),
                      unittest.mock.patch.object(brain, "note_follow_ups", lambda *args, **kwargs: None),
                      unittest.mock.patch.object(revision_plan, "after_reply", lambda *args, **kwargs: None),
                      unittest.mock.patch.object(brain, "threading", THREADS_RIGHT_AWAY),
                      unittest.mock.patch.object(prompting, "recent_exchanges", return_value="")):
            patch.start()
            self.addCleanup(patch.stop)

    def chat(self, stream=True, headers=None, **fields):
        return self.request("POST", "/v1/chat/completions", headers=headers,
                            body={"model": "Arty", "messages": [{"role": "user", "content": ASK}], "stream": stream, **fields})

    def streamed(self, **fields) -> list[dict]:
        status, body = self.chat(**fields)
        self.assertEqual(status, 200)
        lines = [line for line in body.decode().split("\n\n") if line.startswith("data: ")]
        self.assertEqual(lines[-1], "data: [DONE]")
        return [json.loads(line.removeprefix("data: ")) for line in lines[:-1]]

    def system_sent(self, number=0) -> str:
        return self.engine.main_bodies()[number]["messages"][0]["content"]


def text_of(chunks: list[dict]) -> str:
    return "".join(chunk["choices"][0]["delta"].get("content") or "" for chunk in chunks if chunk["choices"])


def cues_of(chunks: list[dict]) -> list[dict]:
    return [cue for chunk in chunks for cue in (chunk.get("arty") or {}).get("cues", [])]


def text_before(chunks: list[dict], cue: dict) -> str:
    return text_of(chunks[:next(index for index, chunk in enumerate(chunks) if cue in cues_of([chunk]))])


class AStreamedReply(TaggedTurns):
    def test_the_tags_go_out_as_events_before_their_text(self):
        chunks = self.streamed(reply_tags=FIELD)
        self.assertEqual(text_of(chunks), CLEAN)
        self.assertEqual(cues_of(chunks), [HAPPY, NOD, EVENING])
        self.assertEqual(text_before(chunks, HAPPY), "")
        self.assertEqual(text_before(chunks, NOD).strip(), "Otters hold hands while they sleep.")
        self.assertEqual(text_before(chunks, EVENING).strip(), CLEAN.removesuffix(" That is all."))
        for chunk in chunks:
            if cues_of([chunk]):
                self.assertEqual((chunk["choices"], chunk["object"]), ([], "chat.completion.chunk"))
        first_text = next(chunk for chunk in chunks if chunk["choices"])
        self.assertEqual(first_text["choices"][0]["delta"]["role"], "assistant")
        self.assertEqual(chunks[-1]["choices"][0]["finish_reason"], "stop")

    def test_what_the_brain_keeps_is_clean(self):
        self.streamed(reply_tags=FIELD)
        self.assertEqual(self.archived, [CLEAN])
        self.assertEqual(self.learned, [CLEAN])
        for body in self.engine.bodies[1:]:
            self.assertNotIn("[[", json.dumps(body["messages"]))

    def test_nothing_changes_for_a_client_that_did_not_ask(self):
        for fields in ({}, {"reply_tags": None}, {"reply_tags": "yes"}, {"reply_tags": {"version": 0, "outfits": []}}):
            with self.subTest(fields=fields):
                chunks = self.streamed(**fields)
                self.assertEqual(text_of(chunks), TAGGED)
                self.assertTrue(all(chunk["choices"] and "cues" not in (chunk.get("arty") or {}) for chunk in chunks))
                self.assertEqual(self.archived[-1], TAGGED)
        self.assertTrue(all("emotion:NAME" not in json.dumps(body) for body in self.engine.bodies))

    def test_the_words_and_places_hold_when_the_whole_reply_comes_at_the_end(self):
        with unittest.mock.patch.object(brain.drafts, "Draft", side_effect=lambda *args: None):
            chunks = self.streamed(reply_tags=FIELD)
        self.assertEqual(text_of(chunks), CLEAN)
        self.assertEqual(text_before(chunks, NOD), "Otters hold hands while they sleep. ")
        self.assertEqual(text_before(chunks, EVENING), CLEAN.removesuffix("That is all."))

    def test_a_reply_cut_off_in_a_tag_keeps_no_half_tag(self):
        self.engine.replies, self.engine.done_reason = ["Otters hold hands. They nap a lot. [[emotion:hap"], "length"
        chunks = self.streamed(reply_tags=FIELD)
        self.assertTrue(text_of(chunks).startswith("Otters hold hands. They nap a lot."))
        self.assertNotIn("[[", text_of(chunks))

    def test_a_stream_that_breaks_in_a_tag_shows_no_half_tag(self):
        self.engine.replies, self.engine.breaks_after = ["Otters hold hands. They nap a lot. [[emotion:happy 0.8"], 49
        text = text_of(self.streamed(reply_tags=FIELD))
        self.assertTrue(text.startswith("Otters hold hands."))
        self.assertNotIn("[[", text)

    def test_a_reply_stopped_by_the_user_keeps_no_half_tag(self):
        self.engine.replies = ["[[gesture:nod]] Otters hold hands. They nap a lot. [[emotion:happy 0.8 4s]] Bye."]
        self.engine.breaks_after, self.engine.is_stopped_by_the_user = 60, True
        turn = {"turn_id": "turn-tags-0002", "chat_id": "chat-tags-0002"}
        self.streamed(reply_tags=FIELD, **turn)
        replayed = self.streamed(reply_tags=FIELD, **turn)
        self.assertTrue(replayed[-1]["arty"]["stopped"])
        self.assertEqual((text_of(replayed), cues_of(replayed)), ("Otters hold hands. They nap a lot.", [NOD]))

    def test_no_cue_follows_a_stop(self):
        fed = self.engine.stream

        def stopped_at_the_end(*args, **kwargs):
            reply = fed(*args, **kwargs)
            for key in list(turn_records.records.items):
                turn_records.records.stop(key)
            return reply
        with unittest.mock.patch.object(connections, "engine_stream", side_effect=stopped_at_the_end):
            for number, reply in enumerate(("Otters hold hands. They nap a lot.\n[[gesture:nod]]", "[[gesture:nod]]")):
                with self.subTest(reply=reply):
                    self.engine.replies = [reply]
                    chunks = self.streamed(reply_tags=FIELD, turn_id=f"turn-tags-stop-{number}", chat_id="chat-tags-0003")
                    self.assertEqual(cues_of(chunks), [])

    def test_a_last_cue_goes_out_when_all_the_text_already_has(self):
        self.engine.replies = ["Otters hold hands. They nap a lot.\n[[gesture:nod]]"]
        chunks = self.streamed(reply_tags=FIELD)
        self.assertEqual((text_of(chunks), cues_of(chunks)), ("Otters hold hands. They nap a lot.", [NOD]))
        self.assertEqual(text_before(chunks, NOD), "Otters hold hands. They nap a lot.")

    def test_ten_cues_before_one_sentence_go_out_in_two_events(self):
        self.engine.replies = ["[[gesture:nod]] [[gesture:wave]] " * 5 + "Otters nap a lot."]
        chunks = self.streamed(reply_tags=FIELD)
        self.assertEqual([len(cues_of([chunk])) for chunk in chunks if cues_of([chunk])], [8, 2])

    def test_a_tag_in_code_stays_and_an_unfinished_one_at_the_end_is_not_lost(self):
        for reply in ("Write `[[gesture:nod]]` to nod.", "In a shell you write if [["):
            self.engine.replies = [reply]
            chunks = self.streamed(reply_tags=FIELD)
            self.assertEqual((text_of(chunks), cues_of(chunks)), (reply, []))

    def test_a_tool_step_gets_its_words_as_written(self):
        query = "[[Emotions: a study]] [[emotion:happy]] otters"
        call = {"function": {"name": "memory__search_nodes", "arguments": {"query": query}}}
        self.engine.replies = [{"content": "[[emotion:thinking]]", "tool_calls": [call]}, "[[gesture:nod]] Otters nap a lot."]
        with unittest.mock.patch.object(connections.hub, "call", return_value="Otters nap.") as called:
            chunks = self.streamed(reply_tags=FIELD)
        self.assertEqual(called.call_args.args[1]["query"], query)
        self.assertEqual(text_of(chunks), "Otters nap a lot.")
        self.assertEqual([cue["name"] for cue in cues_of(chunks)], ["thinking", "nod"])

    def test_a_resent_turn_replays_its_cues_only_to_a_client_that_asks(self):
        again = {"turn_id": "turn-tags-0001", "chat_id": "chat-tags-0001"}
        first = self.streamed(reply_tags=FIELD, **again)
        replayed = self.streamed(reply_tags=FIELD, **again)
        self.assertEqual(len(self.engine.main_bodies()), 1)
        self.assertEqual((text_of(replayed), cues_of(replayed)), (CLEAN, cues_of(first)))
        self.assertEqual(text_before(replayed, NOD), text_before(first, NOD))
        plain = self.streamed(**again)
        self.assertEqual((text_of(plain), cues_of(plain)), (CLEAN, []))


class Shown:
    def __init__(self):
        self.text = ""

    def feed(self, piece, risky):
        self.text += piece


class RandomRepliesCutAtRandomPlaces(unittest.TestCase):
    def reply_shown(self, pieces, tag_cues):
        def stream_chat(body, on_text, timeout=600, on_thinking=None):
            for piece in pieces:
                on_text(piece)
            return {"message": {"role": "assistant", "content": "".join(pieces)}, "done_reason": "stop"}
        shown = Shown()
        with unittest.mock.patch.object(connections, "stream_chat", stream_chat):
            reply = agent_loop.engine_reply({}, shown, None, None, tag_cues=tag_cues)
        return shown.text, reply["message"]["content"]

    def test_the_stream_the_whole_and_the_plain_text_agree(self):
        chance = random.Random(41)
        for _ in range(SPLIT_ROUNDS):
            reply = "".join(chance.choice(PARTS + ORDINARY) for _ in range(chance.randint(1, 9)))
            pieces, clean = cut_at_random(chance, reply), read(reply)[0]
            self.assertEqual(self.reply_shown(pieces, reply_tags.TurnCues(reply_tags.Offer())), (clean, clean), pieces)
            self.assertEqual(self.reply_shown(pieces, None), (reply, reply), pieces)


class EveryWayTheModelIsAsked(TaggedTurns):
    def assert_clean(self, chunks):
        self.assertEqual((text_of(chunks), cues_of(chunks)), (CLEAN, [HAPPY, NOD, EVENING]))

    def test_after_the_engine_failed_once(self):
        fed, failures = self.engine.stream, [RuntimeError("model error: engine answered 500")]

        def failing_once(*args, **kwargs):
            if failures:
                raise failures.pop()
            return fed(*args, **kwargs)
        fault = unittest.mock.patch.object(agent_loop, "is_an_engine_fault", return_value=True)
        with fault, unittest.mock.patch.object(connections, "engine_stream", side_effect=failing_once):
            self.assert_clean(self.streamed(reply_tags=FIELD))
        self.assertEqual(failures, [])

    def test_after_a_chat_too_long_was_trimmed(self):
        fed, failures = self.engine.stream, [RuntimeError("model error: exceeds the available context size")]

        def overflowing_once(*args, **kwargs):
            if failures:
                raise failures.pop()
            return fed(*args, **kwargs)
        messages = [{"role": role, "content": f"{ASK} {number}"} for number in range(3) for role in ("user", "assistant")]
        with unittest.mock.patch.object(connections, "engine_stream", side_effect=overflowing_once):
            self.assert_clean(self.streamed(reply_tags=FIELD, messages=[*messages, {"role": "user", "content": ASK}]))
        self.assertEqual(failures, [])

    def test_after_the_engine_swallowed_the_reply(self):
        self.engine.replies = [""]
        with unittest.mock.patch.object(agent_loop, "written_reply", return_value=TAGGED):
            self.assert_clean(self.streamed(reply_tags=FIELD))

    def test_a_call_found_in_a_swallowed_reply_keeps_its_words_as_written(self):
        query = "[[Emotions: a study]] [[gesture:nod]] otters"
        call = json.dumps({"name": "memory__search_nodes", "arguments": {"query": query}})
        self.engine.replies = ["", "[[gesture:nod]] Otters nap a lot."]
        with unittest.mock.patch.object(agent_loop, "written_reply", return_value=f"<tool_call>\n{call}\n</tool_call>"), \
                unittest.mock.patch.object(connections.hub, "call", return_value="Otters nap.") as called:
            chunks = self.streamed(reply_tags=FIELD)
        self.assertEqual(called.call_args.args[1]["query"], query)
        self.assertEqual((text_of(chunks), cues_of(chunks)), ("Otters nap a lot.", [NOD]))


class AReplyOfCuesOnly(TaggedTurns):
    def test_it_is_complete_and_kept_in_plain_words(self):
        for ask, reply, cue, words in (("Wave at me!", "[[gesture:wave]]", {"type": "gesture", "name": "wave"}, "(waves)"),
                                       ("Please change into something nice", "[[outfit:evening]]", EVENING,
                                        "(asks to change into the outfit evening)")):
            with self.subTest(reply=reply):
                self.engine.replies = [reply]
                self.engine.bodies.clear()
                chunks = self.streamed(reply_tags=FIELD, messages=[{"role": "user", "content": ask}])
                self.assertEqual(len(self.engine.main_bodies()), 1)
                self.assertEqual((text_of(chunks), cues_of(chunks)), (" ", [cue]))
                self.assertEqual(text_before(chunks, cue), "")
                self.assertEqual((self.archived[-1], self.learned[-1]), (words, words))
                self.assertEqual(chunks[-1]["choices"][0]["finish_reason"], "stop")

    def test_the_next_turn_sees_the_words(self):
        self.engine.replies = ["[[gesture:wave]]", "Any time."]
        asked = [{"role": "user", "content": "Wave at me!"}]
        shown = text_of(self.streamed(reply_tags=FIELD, messages=asked))
        self.streamed(reply_tags=FIELD, messages=[*asked, {"role": "assistant", "content": shown}, {"role": "user", "content": "Thanks a lot"}])
        sent = self.engine.main_bodies()[1]["messages"]
        self.assertEqual([message["content"] for message in sent if message["role"] == "assistant"], ["(waves)"])

    def test_it_is_complete_when_the_engine_swallowed_it(self):
        self.engine.replies = [""]
        with unittest.mock.patch.object(agent_loop, "written_reply", return_value="[[gesture:nod]]"):
            chunks = self.streamed(reply_tags=FIELD, messages=asking("Nod for me"))
        self.assertEqual((text_of(chunks), cues_of(chunks)), (" ", [NOD]))
        self.assertEqual(len(self.engine.main_bodies()), 1)

    def test_it_is_complete_without_streaming(self):
        self.engine.replies = ["[[gesture:wave]]"]
        reply = json.loads(self.chat(stream=False, reply_tags=FIELD, messages=asking("Wave at me!"))[1])
        self.assertEqual((reply["choices"][0]["message"]["content"], reply["arty"]["cues"]), (" ", [{"type": "gesture", "name": "wave"}]))
        self.assertEqual(len(self.engine.main_bodies()), 1)

    def test_text_shown_before_a_tool_step_is_the_reply(self):
        call = {"function": {"name": "memory__search_nodes", "arguments": {"query": "otters"}}}
        self.engine.replies = [{"content": "Let me look that up.", "tool_calls": [call]}, "[[gesture:nod]]"]
        with unittest.mock.patch.object(connections.hub, "call", return_value="Otters nap."):
            chunks = self.streamed(reply_tags=FIELD, messages=asking("I love otters"))
        self.assertEqual((text_of(chunks), cues_of(chunks)), ("Let me look that up.", [NOD]))
        self.assertEqual(self.archived, ["Let me look that up."])

    def test_words_the_brain_adds_itself_keep_the_cue(self):
        self.engine.replies = ["[[gesture:nod]]"]
        with unittest.mock.patch.object(brain, "ensure_reminder", return_value="Reminder set: \"tea\"."):
            chunks = self.streamed(reply_tags=FIELD, messages=asking("Nod for me"))
        self.assertEqual((text_of(chunks), cues_of(chunks)), ("Reminder set: \"tea\".", [NOD]))
        self.assertEqual(self.archived, ["Reminder set: \"tea\"."])

    def test_a_held_back_reply_carries_no_cue(self):
        self.engine.replies = ["[[gesture:nod]]"]
        with unittest.mock.patch.object(brain.content_screen, "declined_final_reply", return_value=brain.content_screen.MINORS_REPLY):
            chunks = self.streamed(reply_tags=FIELD)
        self.assertEqual((text_of(chunks), cues_of(chunks)), (brain.content_screen.MINORS_REPLY, []))

    def test_only_bad_tags_are_still_an_empty_reply(self):
        for reply in ("[[gesture:dance]]", "[[outfit:secret]]"):
            with self.subTest(reply=reply):
                self.engine.replies = [reply]
                self.engine.bodies.clear()
                with unittest.mock.patch.object(agent_loop, "written_reply", return_value=reply):
                    chunks = self.streamed(reply_tags=FIELD)
                self.assertGreater(len(self.engine.main_bodies()), 1)
                self.assertEqual((text_of(chunks), cues_of(chunks)), (honesty.LOST_TRAIN_OF_THOUGHT, []))

    def test_what_a_reply_of_cues_had_read_is_still_known_on_the_next_turn(self):
        wave = asking("wave at me")
        for limits in ({}, {"private": True}):
            with self.subTest(**limits), unittest.mock.patch.object(turn_sources, "_of_private_turns", {}):
                self.engine.replies = ["[[gesture:wave]]"]
                turn_sources.file_path().write_text("{}")
                self.assertEqual(text_of(self.streamed(reply_tags=FIELD, messages=wave, **limits)), reply_tags.WORDLESS_TEXT)
                chat = [*wave, {"role": "assistant", "content": "(waves)"}, *asking("and again")]
                self.assertEqual(turn_sources.names_in_history(chat, needs_every_entry=True), [])
                self.assertEqual(turn_sources.file_path().read_text() == "{}", bool(limits))

    def test_what_it_read_is_known_however_the_client_sends_it_back(self):
        wave = asking("wave at me")
        call = {"function": {"name": "memory__search_nodes", "arguments": {"query": "otters"}}}
        for stream in (True, False):
            turn_sources.file_path().write_text("{}")
            self.engine.replies = [{"content": "", "tool_calls": [call]}, "[[gesture:wave]]"]
            with unittest.mock.patch.object(connections.hub, "call", return_value="Otters nap."):
                self.chat(stream=stream, reply_tags=FIELD, messages=wave)
            for sent_back in ("(waves)", reply_tags.WORDLESS_TEXT, "", None):
                chat = [*wave, {"role": "assistant", "content": sent_back}, *asking("and again")]
                with self.subTest(stream=stream, sent_back=sent_back):
                    self.assertEqual(turn_sources.names_in_history(chat, needs_every_entry=True), ["memory__search_nodes"])
        turn_sources.file_path().write_text("{}")
        self.assertEqual(turn_sources.names_in_history(chat, needs_every_entry=True), [turn_sources.NO_RECORD])

    def test_a_turn_for_words_only_keeps_its_cues_and_teaches_nothing(self):
        chunks = self.streamed(reply_tags=FIELD, tool_choice="none")
        self.assertEqual((text_of(chunks), cues_of(chunks)), (CLEAN, [HAPPY, NOD, EVENING]))
        self.assertEqual(self.learned, [])

    def test_without_the_field_a_blank_turn_is_sent_on_as_it_came(self):
        self.engine.replies = ["Any time."]
        self.streamed(messages=[{"role": "user", "content": "Wave at me!"}, {"role": "assistant", "content": " "},
                                {"role": "user", "content": "Thanks a lot"}])
        sent = self.engine.main_bodies()[0]["messages"]
        self.assertEqual([message["content"] for message in sent if message["role"] == "assistant"], [" "])


class ACueIsNotAnAnswerToAJob(TaggedTurns):
    CALL = {"name": "memory__search_nodes", "arguments": {"query": "otters"}}
    EMAIL = "Email Sam that I am late"

    def answered(self, streamed: bool, ask: str) -> tuple[str, list[dict]]:
        if streamed:
            chunks = self.streamed(reply_tags=FIELD, messages=asking(ask))
            return text_of(chunks), cues_of(chunks)
        reply = json.loads(self.chat(stream=False, reply_tags=FIELD, messages=asking(ask))[1])
        return reply["choices"][0]["message"]["content"], reply["arty"].get("cues", [])

    def each_way(self):
        for streamed in (True, False):
            self.engine.bodies.clear()
            self.archived.clear()
            yield streamed

    def test_a_dropped_call_beside_a_cue_still_runs(self):
        written = f"[[emotion:thinking]]<tool_call>\n{json.dumps(self.CALL)}\n</tool_call>"
        for streamed in self.each_way():
            for ask, eval_count in ((ASK, 9), ("I love otters", 30)):
                self.engine.replies, self.engine.eval_count = ["[[emotion:thinking]]", "Otters nap a lot."], eval_count
                with unittest.mock.patch.object(agent_loop, "written_reply", return_value=written), \
                        unittest.mock.patch.object(connections.hub, "call", return_value="Otters nap.") as called:
                    text, cues = self.answered(streamed, ask)
                self.assertEqual(called.call_args.args, ("memory__search_nodes", {"query": "otters"}))
                self.assertEqual((text, [cue["name"] for cue in cues], self.archived[-1]), ("Otters nap a lot.", ["thinking"], text))

    def test_a_nod_to_a_job_that_was_not_done_is_asked_again(self):
        for streamed in self.each_way():
            for ask in (self.EMAIL, "Dim the lamp", "Wave at me and lock the door", ASK):
                self.engine.bodies.clear()
                self.engine.replies = ["[[gesture:nod]]", "[[emotion:sad]] I can't do that from here."]
                with unittest.mock.patch.object(agent_loop, "written_reply", return_value="[[gesture:nod]]"):
                    text, cues = self.answered(streamed, ask)
                self.assertEqual((text, [cue["name"] for cue in cues]), ("I can't do that from here.", ["sad"]))
                self.assertEqual(len(self.engine.main_bodies()), 2)

    def talk(self, streamed: bool, *said: str) -> tuple[str, list[dict]]:
        messages = [{"role": "assistant" if number % 2 else "user", "content": text} for number, text in enumerate(said)]
        if streamed:
            chunks = self.streamed(reply_tags=FIELD, messages=messages)
            return text_of(chunks), cues_of(chunks)
        reply = json.loads(self.chat(stream=False, reply_tags=FIELD, messages=messages)[1])
        return reply["choices"][0]["message"]["content"], reply["arty"].get("cues", [])

    def test_a_nod_to_a_go_ahead_is_asked_again(self):
        offers = (("I am running late.", "Shall I email Sam?"), ("I am running late.", "I can lock it for you."),
                  ("I am running late.", "Shall I email Sam?", "Wave at me", "(waves)"), ("Hi", "Shall I email Sam?", "Nod", " "))
        for streamed in self.each_way():
            for before in offers:
                for text in ("Yes", "ok", "Sure", "Yes do it", "go on then", "The blue one"):
                    self.engine.bodies.clear()
                    self.engine.replies = ["[[gesture:nod]]", "[[emotion:sad]] I can't do that from here."]
                    with unittest.mock.patch.object(agent_loop, "written_reply", return_value="[[gesture:nod]]"):
                        shown, cues = self.talk(streamed, *before, text)
                    self.assertEqual((shown, [cue["name"] for cue in cues]), ("I can't do that from here.", ["sad"]), (before, text))
                    self.assertEqual(len(self.engine.main_bodies()), 2)

    def test_an_ok_to_a_statement_may_get_a_nod(self):
        for streamed in self.each_way():
            self.engine.replies = ["[[gesture:nod]]"]
            self.assertEqual(self.talk(streamed, "Tell me about otters", "Otters nap a lot.", "ok"), (" ", [NOD]))
            self.assertEqual(len(self.engine.main_bodies()), 1)

    def test_a_second_nod_comes_with_words_that_do_not_hide_it(self):
        for streamed in self.each_way():
            self.engine.replies = ["[[gesture:nod]]"]
            with unittest.mock.patch.object(agent_loop, "written_reply", return_value="[[gesture:nod]]"):
                self.assertEqual(self.answered(streamed, self.EMAIL), (honesty.LOST_TRAIN_OF_THOUGHT, [NOD]))
            self.assertEqual(self.archived, [honesty.LOST_TRAIN_OF_THOUGHT])

    def test_a_nod_after_the_job_was_done_is_the_reply(self):
        call = {"function": {"name": "memory__add_observations", "arguments": {"observations": []}}}
        with unittest.mock.patch.object(connections.hub, "call", return_value="Saved."), \
                unittest.mock.patch.object(agent_loop, "acted_for_sure", return_value=True):
            for streamed in self.each_way():
                self.engine.replies = [{"content": "", "tool_calls": [call]}, "[[gesture:nod]]"]
                self.assertEqual(self.answered(streamed, "Lock the door"), (" ", [NOD]))
                self.assertEqual(len(self.engine.main_bodies()), 2)

    def test_small_talk_costs_one_call_and_no_replay(self):
        for streamed in self.each_way():
            for ask in ("wave at me", "Hello, how are you today?", "I passed my exam!"):
                self.engine.bodies.clear()
                self.engine.replies = ["[[emotion:happy 0.8 4s]] [[gesture:wave]]"]
                self.engine.eval_count = 22
                with unittest.mock.patch.object(agent_loop, "written_reply", side_effect=AssertionError("replayed")):
                    text, cues = self.answered(streamed, ask)
                self.assertEqual((text, len(cues)), (" ", 2))
                self.assertEqual(len(self.engine.main_bodies()), 1)

    def test_after_thinking_the_words_are_read_back_to_find_a_dropped_call(self):
        self.engine.replies = ["[[gesture:wave]]"]
        with unittest.mock.patch.object(agent_loop, "thinks_this_round", return_value=True), \
                unittest.mock.patch.object(agent_loop, "written_reply", return_value="") as read_back:
            chunks = self.streamed(reply_tags=FIELD, messages=asking("wave at me"))
        self.assertEqual(read_back.call_count, 1)
        self.assertEqual((text_of(chunks), cues_of(chunks)), (" ", [{"type": "gesture", "name": "wave"}]))
        self.assertEqual(len(self.engine.main_bodies()), 1)

    def test_words_read_back_give_each_cue_once(self):
        tagged = "[[emotion:happy 0.8 4s]] [[gesture:nod]]"
        self.engine.replies, self.engine.eval_count = [tagged], 60
        with unittest.mock.patch.object(agent_loop, "written_reply", return_value=tagged):
            self.assertEqual(cues_of(self.streamed(reply_tags=FIELD, messages=asking("wave at me"))), [HAPPY, NOD])

    def test_a_call_to_a_missing_tool_goes_back_without_its_tags(self):
        missing = '<tool_call>\n{"name": "send_pigeon", "arguments": {}}\n</tool_call>'
        for streamed in self.each_way():
            self.engine.replies = ["", "[[gesture:nod]] Otters nap a lot."]
            with unittest.mock.patch.object(agent_loop, "written_reply", return_value=f"[[emotion:sad]] One moment. {missing}"):
                self.assertEqual(self.answered(streamed, ASK), ("Otters nap a lot.", [NOD]))
            sent = self.engine.main_bodies()[1]["messages"]
            self.assertEqual(sent[-2], {"role": "assistant", "content": f"One moment. {missing}"})
            self.assertIn("send_pigeon", sent[-1]["content"])

    def test_a_chat_job_is_as_without_the_field(self):
        written = f"[[emotion:thinking]]<tool_call>\n{json.dumps(self.CALL)}\n</tool_call>"
        answers = []
        for fields in ({}, {"reply_tags": FIELD}):
            self.engine.replies = ["", "[[gesture:nod]] Otters nap a lot."]
            with unittest.mock.patch.object(agent_loop, "written_reply", return_value=written), \
                    unittest.mock.patch.object(connections.hub, "call", return_value="Otters nap.") as called:
                job = json.loads(self.request("POST", "/v1/chat/jobs", body={"model": "Arty", "messages": asking(ASK), **fields})[1])
                for _ in range(500):
                    state = json.loads(self.request("GET", f"/v1/chat/jobs/{job['id']}")[1])
                    if state["status"] != "running":
                        break
                    time.sleep(0.02)
            self.assertEqual(called.call_count, 1)
            answers.append((state["status"], state["answer"]))
        self.assertEqual(answers, [("done", "[[gesture:nod]] Otters nap a lot.")] * 2)


class AWholeReply(TaggedTurns):
    def test_a_resent_turn_gives_its_cues_again_only_to_a_client_that_asks(self):
        again = {"turn_id": "turn-tags-0004", "chat_id": "chat-tags-0004", "stream": False}
        self.chat(reply_tags=FIELD, **again)
        asked, plain = (json.loads(self.chat(**fields, **again)[1]) for fields in ({"reply_tags": FIELD}, {}))
        self.assertEqual(len(self.engine.main_bodies()), 1)
        self.assertEqual(asked["arty"]["cues"], [HAPPY, NOD, EVENING])
        self.assertNotIn("cues", plain["arty"])

    def test_the_cues_come_beside_the_clean_text(self):
        status, body = self.chat(stream=False, reply_tags=FIELD)
        reply = json.loads(body)
        self.assertEqual((status, reply["choices"][0]["message"]["content"]), (200, CLEAN))
        self.assertEqual(reply["arty"]["cues"], [HAPPY, NOD, EVENING])

    def test_nothing_changes_without_the_field(self):
        reply = json.loads(self.chat(stream=False)[1])
        self.assertEqual(reply["choices"][0]["message"]["content"], TAGGED)
        self.assertNotIn("cues", reply["arty"])


class TheInstructionInThePrompt(TaggedTurns):
    def test_it_is_the_end_of_the_system_prompt_on_every_turn(self):
        instruction = reply_tags.Offer(("day", "evening")).instruction
        for number in range(2):
            self.streamed(reply_tags=FIELD)
            self.assertTrue(self.system_sent(number).endswith(f"\n\n{instruction}"))
        self.assertNotIn("Not An Id", json.dumps(self.engine.bodies))

    def test_the_rest_of_the_prompt_is_the_same_as_without_it(self):
        self.streamed()
        self.streamed(reply_tags=FIELD)
        plain, tagged = self.system_sent(0), self.system_sent(1)
        self.assertEqual(tagged, f"{plain}\n\n{reply_tags.Offer(('day', 'evening')).instruction}")

    def test_the_brain_s_own_calls_leave_it_out_and_still_share_the_set_up(self):
        self.streamed(reply_tags=FIELD)
        main, *helpers = self.engine.bodies
        shared = len(rendered_tools_first(main).split("Before a sentence that carries a feeling")[0].rstrip())
        self.assertTrue(helpers)
        for helper in helpers:
            self.assertNotIn("emotion:NAME", json.dumps(helper))
            self.assertGreaterEqual(shared_length(rendered_tools_first(main), rendered_tools_first(helper)), shared)

    def test_json_and_tool_requests_go_without_it(self):
        tool = {"type": "function", "function": {"name": "read_file", "parameters": {"type": "object", "properties": {}}}}
        for fields in ({"response_format": {"type": "json_object"}}, {"tools": [tool], "arty_client_tools": True}):
            with self.subTest(fields=fields):
                self.engine.bodies.clear()
                chunks = self.streamed(reply_tags=FIELD, **fields)
                self.assertNotIn("emotion:NAME", json.dumps(self.engine.bodies))
                self.assertEqual((text_of(chunks), cues_of(chunks)), (TAGGED, []))

    def test_agent_turns_go_without_it(self):
        headers = {"X-Arty-Client-Tools": "1", "X-Arty-Agent": "1"}
        model = {**MAIN_MODEL, "embedding": False}
        with unittest.mock.patch.object(models, "find", return_value=model), \
                unittest.mock.patch.object(models, "in_arty", return_value=True), \
                unittest.mock.patch.object(reply_tags, "TurnCues", side_effect=AssertionError("an agent turn asked for tags")):
            chunks = self.streamed(reply_tags=FIELD, headers=headers)
        self.assertNotIn("emotion:NAME", json.dumps(self.engine.bodies))
        self.assertEqual((text_of(chunks), cues_of(chunks)), (TAGGED, []))

    def test_the_rules_are_private_but_the_names_are_not(self):
        self.engine.replies = ["Sure. Use a tag only when the feeling changes, at most one per sentence. Copy the tags exactly, "
                               "use no other tags, and never mention or explain them."]
        self.assertNotIn("never mention or explain them", text_of(self.streamed(reply_tags=FIELD)))
        named = f"I can look {', '.join(reply_tags.EMOTIONS)}. My outfits are day, evening."
        self.engine.replies = [named]
        self.assertEqual(text_of(self.streamed(reply_tags=FIELD)), named)


if __name__ == "__main__":
    unittest.main()
