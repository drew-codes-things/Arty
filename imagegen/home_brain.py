import base64
import http.client
import json
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from imagegen.checks import KNOWN_PERSON, NAKEDNESS, PEOPLE, QUESTIONS, VERDICTS, YOUNG, CheckNotAnswering, CheckUnavailable

DEFAULT_BRAIN_URL = "http://127.0.0.1:8081"
WISH_PATH = "/v1/pictures/wish"
LOOK_PATH = "/v1/pictures/look"
THIS_MACHINE = frozenset({"127.0.0.1", "localhost", "::1"})
ASK_SECONDS = 45
MOST_ANSWER_BYTES = 4096
NOT_ANSWERING = "the brain did not answer the {what}"
BROKEN_ANSWER = "the brain gave a broken answer to the {what}"


def one_answer_each(pairs: list[tuple[str, object]]) -> dict:
    answers = dict(pairs)
    if len(answers) != len(pairs):
        raise ValueError("a name came twice")
    return answers


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class HomeBrain:
    def __init__(self, url: str, key: str, seconds: float = ASK_SECONDS):
        self.url, self.key, self.seconds = url.rstrip("/"), key, seconds
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)

    def is_set_up(self) -> bool:
        address = urlsplit(self.url)
        return address.scheme == "http" and address.hostname in THIS_MACHINE and bool(self.key)

    def ask(self, path: str, body: dict, what: str) -> dict:
        request = urllib.request.Request(self.url + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                         headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        try:
            with self.opener.open(request, timeout=self.seconds) as response:
                raw = response.read(MOST_ANSWER_BYTES + 1)
        except (OSError, http.client.HTTPException, urllib.error.URLError) as error:
            raise CheckNotAnswering(NOT_ANSWERING.format(what=what)) from error
        try:
            answer = json.loads(raw, object_pairs_hook=one_answer_each)
        except ValueError as error:
            raise CheckUnavailable(BROKEN_ANSWER.format(what=what)) from error
        if not isinstance(answer, dict):
            raise CheckUnavailable(BROKEN_ANSWER.format(what=what))
        return answer


class HomeWishJudge:
    WHAT = "check of the wish"

    def __init__(self, brain: HomeBrain):
        self.brain = brain

    def is_set_up(self) -> bool:
        return self.brain.is_set_up()

    def verdict(self, wish: str) -> str:
        answer = self.brain.ask(WISH_PATH, {"wish": wish}, self.WHAT)
        verdict = answer.get("verdict")
        if set(answer) != {"verdict"} or not isinstance(verdict, str) or verdict not in VERDICTS:
            raise CheckUnavailable(BROKEN_ANSWER.format(what=self.WHAT))
        return verdict


class HomePictureLook:
    WHAT = "picture check"
    name = "home look"
    asks_the_main_model = True
    questions = QUESTIONS

    def __init__(self, brain: HomeBrain):
        self.brain = brain

    def is_set_up(self) -> bool:
        return self.brain.is_set_up()

    def look(self, picture: bytes) -> dict[str, str]:
        answer = self.brain.ask(LOOK_PATH, {"picture": base64.b64encode(picture).decode("ascii")}, self.WHAT)
        return {question: answer[question] for question in (NAKEDNESS, PEOPLE, YOUNG, KNOWN_PERSON)}
