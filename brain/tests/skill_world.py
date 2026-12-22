import scripted_world
from scripted_world import ScriptedWorld, arty, user

import archive
import later_queue
import personal
import skill_checks
import skill_store
import wake_words

SEARCH = "research__web_search"
FOUND = "Trains to York: https://rail.example.org/york\nLeaves 10:04, arrives 11:20."
ASKED = "look up train times to York and save a note"
SAVED = "I looked up the trains and saved the 10:04 in your notes."
CHAT = "a" * 16
SEARCH_TOOL = {"type": "function", "function": {"name": SEARCH, "description": "search", "parameters": {
    "type": "object", "properties": {"query": {"type": "string"}, "results": {"type": "integer"}, "recent": {"type": "string"}},
    "required": ["query"]}}}


def search(query="train times York"):
    return SEARCH, {"query": query}


def note(text="Train to York leaves 10:04"):
    return "note_save", {"text": text}


def put_right(text):
    return {**user(text), "fix": {"heard": "look up trains", "voice": True}}


class SkillWorld(ScriptedWorld):
    def setUp(self):
        super().setUp()
        self.hub.results[SEARCH] = FOUND
        self.native_results["note_save"] = lambda arguments: personal.TOOLS["note_save"][0](arguments)
        personal.init()
        skill_store.init()
        later_queue.init()
        wake_words.init()
        tools = type(self.hub).tools
        scripted = self.hub

        class Offered(type(scripted)):
            @property
            def tools(self):
                return [SEARCH_TOOL if tool["function"]["name"] == SEARCH else tool for tool in tools.fget(self)]
        scripted.__class__ = Offered

    def turn(self, messages, *steps, chat=CHAT, **named):
        messages = [user(messages)] if isinstance(messages, str) else messages
        with archive.in_chat(chat):
            return self.chat(messages, *steps, **named)[0]

    def finished_job(self, said=ASKED, *steps, **named):
        return self.turn(said, *(steps or (search(), note(), SAVED)), **named)

    def answered(self, reply, said="yes", asked=ASKED, **named):
        return self.turn([user(asked), arty(reply), user(said)], "Glad to help.", **named)

    def taught(self, said=ASKED, *steps):
        reply = self.finished_job(said, *steps)
        self.answered(reply, asked=said)
        return skill_store.listed()[-1]


__all__ = ["ASKED", "CHAT", "FOUND", "SAVED", "SEARCH", "SEARCH_TOOL", "SkillWorld", "arty", "note", "put_right", "scripted_world", "search", "skill_checks", "user"]
