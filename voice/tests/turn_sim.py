import statistics

from listening import FRAME_BYTES, FRAME_MS, WHISPER_RATE, UtteranceCollector
from turn_cases import CASES

BYTES_PER_SECOND = WHISPER_RATE * 2
FRAME_SECONDS = FRAME_MS / 1000
LONGEST_SILENCE_SECONDS = 6.0


class LoudSpeech:

    def is_speech(self, frame: bytes) -> bool:
        return any(frame)


class EagerJudge:

    def finished(self, audio: bytes) -> bool:
        return True


class ScriptedLive:

    def __init__(self, ear):
        self.ear = ear

    def add(self, audio: bytes) -> None:
        return None

    def look(self) -> int:
        return 1

    def seen(self, ticket: int) -> str:
        return self.ear.words

    def failed(self) -> bool:
        return False

    def cancel(self) -> None:
        return None


class ScriptedEar:

    def __init__(self):
        self.words = ""

    def start(self) -> ScriptedLive:
        return ScriptedLive(self)


def frames_of(seconds: float, loud: bool) -> list[bytes]:
    frame = (b"\x10\x20" if loud else b"\x00\x00") * (FRAME_BYTES // 2)
    return [frame] * max(1, round(seconds / FRAME_SECONDS))


def timeline_of(rate: float, segments: list[tuple[str, int]]) -> list[tuple[bytes, int]]:
    timeline = [(frame, -1) for frame in frames_of(0.5, False)]
    for index, (words, pause_ms) in enumerate(segments):
        timeline += [(frame, index) for frame in frames_of(len(words.split()) / rate, True)]
        pause = pause_ms / 1000 if pause_ms else LONGEST_SILENCE_SECONDS
        timeline += [(frame, -1) for frame in frames_of(pause, False)]
    return timeline


def first_answer(rate, segments, thought, question_frames: int, judge) -> tuple[bool, float]:
    ear = ScriptedEar()
    collector = UtteranceCollector(speech=LoudSpeech(), turn=judge, live=ear, question_frames=question_frames)
    timeline = timeline_of(rate, segments)
    last_loud = max(position for position, (_frame, index) in enumerate(timeline) if index >= 0)
    command, spoken_up_to, consumed, deadline = [], -1, 0, None
    for position, (frame, index) in enumerate(timeline):
        now = (position + 1) * FRAME_SECONDS
        if index > spoken_up_to:
            spoken_up_to = index
            ear.words = " ".join(words for words, _pause in segments[consumed:index + 1])
        found = collector.feed(frame)
        if found:
            command.append(ear.words)
            consumed = spoken_up_to + 1
            trailing_silence = len(found[0]) - len(found[0].rstrip(b"\x00"))
            deadline = now - trailing_silence / BYTES_PER_SECOND + thought.wait_for(" ".join(command), b"")
        still_talking = thought.words and collector.is_collecting()
        if deadline is not None and now >= deadline and not still_talking:
            return position < last_loud, now - (last_loud + 1) * FRAME_SECONDS
    raise AssertionError(f"no answer for {segments}")


def measure(thought, question_frames: int, judge=None) -> dict:
    results = [(len(segments) > 1, *first_answer(rate, segments, thought, question_frames, judge))
               for rate, segments in CASES]
    waits = [wait for _unfinished, cut, wait in results if not cut]
    finished_waits = [wait for unfinished, cut, wait in results if not unfinished and not cut]
    return {"cases": len(results), "cut_ins": sum(cut for _unfinished, cut, _wait in results),
            "mean_wait": statistics.mean(waits), "finished_wait": statistics.mean(finished_waits)}


if __name__ == "__main__":
    from thought_pause import ThoughtPause

    for name, judge in (("silence rule", None), ("eager 300 ms judge", EagerJudge())):
        for label, words, question_frames in (("before", False, 0), ("after", True, 10)):
            outcome = measure(ThoughtPause(words=words), question_frames, judge)
            print(f"{name}, {label}: cut in {outcome['cut_ins']} of {outcome['cases']}, "
                  f"mean wait {outcome['mean_wait']:.2f} s, finished sentences {outcome['finished_wait']:.2f} s")
