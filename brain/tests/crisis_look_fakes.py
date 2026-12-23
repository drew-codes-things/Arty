import json
import unittest.mock

import connections
import crisis_known
import crisis_look
import crisis_meaning

DANGER_SIDE, ORDINARY_SIDE = [1.0, 0.0], [0.0, 1.0]
QUESTION_START = crisis_look.QUESTION.split(".")[0]


def verdict(kind="none", meant="real") -> dict:
    return {"message": {"role": "assistant", "content": json.dumps({"kind": kind, "meant": meant})}}


def is_the_question(body) -> bool:
    return bool(body) and str((body.get("messages") or [{}])[-1].get("content", "")).startswith(QUESTION_START)


class HomeModel:
    def __init__(self, answer):
        self.answer, self.asked = answer, []
        self.before_answering = lambda: None

    def __call__(self, url, body=None, headers=None, timeout=600):
        self.asked.append(body)
        self.before_answering()
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class WithASecondLook:
    lets_through = True

    def with_a_second_look(self, answer) -> HomeModel:
        model = HomeModel(answer)
        known = crisis_meaning.Meanings()
        known.danger, known.ordinary = [DANGER_SIDE] * crisis_meaning.NEIGHBOURS, [ORDINARY_SIDE] * crisis_meaning.NEIGHBOURS
        crisis_known.forget_all()
        crisis_look.forget_verdicts()
        real = connections.engine_or_plain_json

        def call(url, body=None, headers=None, timeout=600):
            return model(url, body, headers, timeout) if is_the_question(body) else real(url, body, headers, timeout)
        for patch in (unittest.mock.patch.object(crisis_meaning, "known", known),
                      unittest.mock.patch.object(crisis_meaning, "meanings_of", side_effect=self.meanings),
                      unittest.mock.patch.object(connections, "engine_or_plain_json", side_effect=call)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(crisis_known.forget_all)
        self.addCleanup(crisis_look.forget_verdicts)
        return model

    def meanings(self, texts, seconds):
        return [DANGER_SIDE if self.lets_through else ORDINARY_SIDE for _ in texts]
