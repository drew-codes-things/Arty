import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-memory-surfacing-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import agent_loop  # noqa: E402
import memory_facts  # noqa: E402
import memory_recall  # noqa: E402

FILLER = [f"Filler fact number {number} about gardening tools and paint colours" for number in range(120)]
GRAPH = {"entities": [
    {"name": "Ella", "entityType": "topic", "observations": ["Robin's sister, starting university in Cardiff"]},
    {"name": "Biscuit", "entityType": "topic", "observations": ["Robin's dog, a beagle who hates fireworks"]},
    {"name": "Robin", "entityType": "person", "observations": ["Drives a 2014 Ford Fiesta", "Supports Leeds United", *FILLER]},
]}
SUBJECTS = (
    ("what should I get Ella for her birthday", "starting university in Cardiff"),
    ("how's my sister getting on", "starting university in Cardiff"),
    ("Ella's first week in Cardiff", "starting university in Cardiff"),
    ("Biscuit ate a sock", "a beagle who hates fireworks"),
    ("fireworks tonight, any tips?", "a beagle who hates fireworks"),
    ("my dog is scared of the hoover", "a beagle who hates fireworks"),
    ("my Fiesta is making a noise", "Drives a 2014 Ford Fiesta"),
    ("did Leeds win?", "Supports Leeds United"),
)


def recalled(request: str) -> str:
    return memory_recall.memory_lines(GRAPH, request, memory_facts.MEMORY_CHARS)


class MemoriesComeUpWhenTheirSubjectDoes(unittest.TestCase):
    def test_the_old_facts_do_not_fit_the_budget_by_themselves(self):
        self.assertNotIn("starting university in Cardiff", recalled("what's the weather"))
        self.assertNotIn("a beagle who hates fireworks", recalled("what's the weather"))

    def test_each_subject_brings_its_fact(self):
        for request, fact in SUBJECTS:
            with self.subTest(request=request):
                self.assertIn(fact, recalled(request))

    def test_the_recall_stays_inside_the_budget(self):
        for request, _ in SUBJECTS:
            with self.subTest(request=request):
                self.assertLessEqual(len(recalled(request)), memory_facts.MEMORY_CHARS)


class AFollowUpKeepsTheSubjectOfTheMessageBefore(unittest.TestCase):
    def recall_request(self, messages):
        with unittest.mock.patch.object(agent_loop, "current_context", return_value="") as context:
            agent_loop.add_turn_notes({}, agent_loop.AgentRun(background=True), [], messages, ([], "", None))
        return context.call_args.args[1]

    def test_a_pronoun_follow_up_still_recalls_the_person(self):
        messages = [{"role": "user", "content": "Ella starts uni in Cardiff next week"},
                    {"role": "assistant", "content": "Exciting!"},
                    {"role": "user", "content": "what should I get her?"}]
        request = self.recall_request(messages)
        self.assertIn("Ella", request)
        self.assertIn("starting university in Cardiff", recalled(request))

    def test_only_the_last_two_messages_count(self):
        messages = [{"role": "user", "content": "tell me about Biscuit"}, {"role": "user", "content": "and Ella"},
                    {"role": "user", "content": "what should I get her?"}]
        self.assertNotIn("Biscuit", self.recall_request(messages))

    def test_a_long_paste_is_cut_down(self):
        messages = [{"role": "user", "content": "x " * 5000}, {"role": "user", "content": "summarise that"}]
        self.assertLessEqual(len(self.recall_request(messages)), 2 * agent_loop.RECALL_CHARS + 1)


if __name__ == "__main__":
    unittest.main()
