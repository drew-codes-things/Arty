import contextlib
import io
import json
import queue
import re
import threading
import time
import wave

from process import allowed
from process import brain
from process import config as cfg
from process import parts_models
from process import screen_control
from process.asr_func import asr_push_to_talk
from process.asr_func import headphones
from process.asr_func.finished_speaking import FinishedSpeaking
from process.asr_func.listen import Ear, request_in, wake_match
from process.asr_func.primer import HearingPrimer
from process.asr_func.recorder import SAMPLERATE, close_input, open_output
from process.asr_func.vad import VAD
from process.parts_questions import ALLOWED, DECLINED, MOST_TITLE, MOST_WORDS, UNANSWERED, can_be_shown, has_unseen_characters
from process.parts_told import ANSWER, HEARD, NOTE, pieces
from process.text_func.speech import SentenceSplitter, split_reply
from process.tools import computer
from process.tools import registry as tools
from process.tts_func.engine import TTSError, synthesize
from process.vision.look_words import LOOK_DEFAULT, LOOK_NOTE
from process.wake_words import SharedWakeWords

STOP_WORDS = (["stop"], ["be", "quiet"])
LETTERS = re.compile(r"[a-z]+")
EVENT_WAIT_SECONDS = 0.25
MICROPHONE_CHECK_SECONDS = 0.1
BLOCKS_PER_SECOND = 10
LEAST_PHRASE_SECONDS = 6.0
SCREEN_STEPS = {"computer_look", "computer_click", "computer_type", "computer_key", "computer_scroll"}
SAID_WHEN_THE_BRAIN_FAILS = "Sorry, Arty can't answer right now."
PROMPT = """

On this computer you have only computer_look, computer_click, computer_type, computer_key and computer_scroll. Each works only
while the user allows it: looking and pressing are switched on by the user, one by one, in starfire Desktop's settings. For a step
that needs an OK first the user sees a card with that one step and answers there: just call the tool. When a step wasn't done, say
so in plain words."""
STOPPED = "Stopped: the user stopped this, so nothing more is done. Don't try again."
NOT_ALLOWED = ("Not done: the user hasn't allowed {kinds} now. They can allow it in starfire Desktop's settings. Tell them that and "
               "don't try another way.")
CANNOT_BE_SHOWN = ("Not done: this step needs the user's OK first, and it can't be shown to them in full: it is over {most} characters, "
                   "or it has characters that can't be seen. Do it in shorter, plain parts.")
TOLD_WHEN_UNSEEN = "Arty didn't do a step: it has characters that can't be shown to you on a card."
TOLD_WHEN_TOO_LONG = "Arty didn't do a step: it is too long to be shown to you on a card."
NOT_ALLOWED_ON_THE_CARD = {DECLINED: brain.DECLINED_STEP, UNANSWERED: brain.UNANSWERED_STEP}
NAMES_NO_WINDOW = ("Clicked ", "Pressed ", "Scrolled ")
OWN_WINDOWS = ("starfire", "starfiredesktop")
SAID_WHEN_NOTHING_WAS_HEARD = "I couldn't hear you."


class Turn:
    def __init__(self, use):
        self.use = use
        self.cut = threading.Event()
        self.ended_at = None
        self.is_heard = False
        self.is_talked_over = False

    @property
    def is_over(self):
        return self.cut.is_set() or self.use.over.is_set()

    def was_on_at(self, moment):
        return self.ended_at is None or moment <= self.ended_at


class TimedEvents(queue.Queue):
    def put(self, item, block=True, timeout=None):
        super().put((time.monotonic(), item), block, timeout)


def is_stop_word(text, words):
    request = wake_match(text, words)
    said = LETTERS.findall((text if request is None else request).lower())
    return any(said[-len(stop):] == stop for stop in STOP_WORDS)


def kinds_needed(name, arguments):
    if name == "computer_look":
        return ("look",)
    if name in ("computer_key", "computer_scroll") or (name == "computer_click" and computer.has_a_spot(arguments)):
        return ("press",)
    return ("press", "look")


def _next_event(ear):
    try:
        return ear.events.get(timeout=EVENT_WAIT_SECONDS)
    except queue.Empty:
        return None


class Voice:
    def __init__(self, uses, questions, teller):
        self._uses = uses
        self._questions = questions
        self._teller = teller
        self._here = threading.local()
        self._whisper = None
        self._whisper_lock = threading.Lock()
        self._finished = FinishedSpeaking()
        self._hearing = HearingPrimer(brain.hearing_words)
        self._wake = SharedWakeWords(brain.wake_words, brain.save_wake_words, cfg.DATA_ROOT / "wake_words.json")
        allowed.guard_with(uses.gate)
        tools.limit_to(SCREEN_STEPS, self._step, PROMPT)
        computer.count_as_own(OWN_WINDOWS)
        computer.keep_presses_in_the_front_window()
        missing = parts_models.missing_note()
        if missing:
            teller.tell(NOTE, missing)

    def work(self, use):
        if use.kind == "listen":
            self._listen(use)
            self._uses.end(use)
        elif use.kind == "look" and use.is_once and not self._uses.is_open("listen"):
            self._reply(Turn(use), LOOK_DEFAULT, look=True)
            self._uses.end(use)

    def let_go(self, use):
        if use.kind == "press":
            screen_control.control.stop(screen_control.STOPPED_BY_BUTTON if use.is_stop_asked else screen_control.FINISHED)

    def _listen(self, use):
        if parts_models.missing_for_listening():
            print("[parts] the listening model is not whole", flush=True)
            return
        threading.Thread(target=self._model, daemon=True).start()
        if not use.is_once:
            self._keep_listening(use)
            return
        audio = self._hear_one(use)
        text = "" if audio is None or use.over.is_set() else self._transcribed(audio, self._hearing.prompt())
        if text:
            self._reply(Turn(use), text)
        elif not use.over.is_set():
            self._teller.tell(NOTE, SAID_WHEN_NOTHING_WAS_HEARD, use.over)

    def _model(self):
        with self._whisper_lock:
            if self._whisper is None:
                self._whisper = asr_push_to_talk.build_model()
            return self._whisper

    def _transcribed(self, audio, prompt):
        return asr_push_to_talk.transcribe_audio(self._model(), audio, prompt=prompt)

    @contextlib.contextmanager
    def _microphone(self, use, ear):
        opened, done, problems = threading.Event(), threading.Event(), []

        def keep_open():
            try:
                with self._uses.held(use), self._uses.working_with([use]):
                    try:
                        ear.open()
                        opened.set()
                        while not done.is_set() and not use.over.wait(MICROPHONE_CHECK_SECONDS):
                            continue
                    finally:
                        ear.close()
            except Exception as error:
                problems.append(error)
            finally:
                opened.set()

        keeper = threading.Thread(target=keep_open, name="microphone", daemon=True)
        keeper.start()
        opened.wait()
        try:
            if problems:
                raise problems[0]
            yield
        finally:
            done.set()
            keeper.join()

    def _hear_one(self, use):
        ear = Ear(max_seconds=float(cfg.setting("listen", "max_seconds", 15)), pause_ms=int(cfg.setting("listen", "pause_ms", 900)),
                  new_watch=self._finished.watch_maker())
        with self._microphone(use, ear):
            while not use.over.is_set():
                event = _next_event(ear)
                if event and event[0] in ("silence", "phrase"):
                    return event[1] if event[0] == "phrase" else None
        return None

    def _keep_listening(self, use):
        wait = float(cfg.setting("wake", "listen_seconds", 10))
        vad = VAD(SAMPLERATE, margin_db=float(cfg.setting("wake", "margin_db", 10)),
                  speech_ms=int(cfg.setting("wake", "speech_ms", 200)), silence_ms=int(cfg.setting("wake", "silence_ms", 600)))
        ear = Ear(vad, max_seconds=max(wait, LEAST_PHRASE_SECONDS), new_watch=self._finished.watch_maker())
        ear.events = TimedEvents()
        turn, awake_until = None, 0.0
        with self._microphone(use, ear):
            while not use.over.is_set():
                heard_at, event = _next_event(ear) or (0.0, ("nothing",))
                if event[0] == "start" and turn is not None:
                    self._mind_talking_over(turn)
                if event[0] != "phrase":
                    continue
                began_at = heard_at - len(event[1]) / SAMPLERATE
                is_talked_over = turn is not None and turn.is_talked_over
                if not is_talked_over and turn is not None and turn.was_on_at(began_at):
                    self._mind_the_stop_word(turn, event[1])
                    continue
                is_awake = is_talked_over or began_at < awake_until
                request = self._request_in(event[1:], is_awake)
                if is_talked_over:
                    turn.is_talked_over = False
                    request = None if is_stop_word(request, self._wake.words()) else request
                if request:
                    turn, awake_until = Turn(use), 0.0
                    threading.Thread(target=self._reply, args=(turn, request), name="reply", daemon=True).start()
                elif request is not None and not is_awake:
                    awake_until = time.monotonic() + wait

    def _wake_prompt(self):
        return f"{self._wake.words()[0].capitalize()}."

    def _mind_talking_over(self, turn):
        is_speaking = turn.is_heard and not turn.is_over and turn.ended_at is None
        if is_speaking and cfg.setting("barge_in", "enabled", True) and headphones.are_worn():
            turn.is_talked_over = True
            self._cut(turn)

    def _mind_the_stop_word(self, turn, audio):
        if is_stop_word(self._transcribed(audio, self._wake_prompt()), self._wake.words()):
            self._cut(turn)

    def _cut(self, turn):
        turn.cut.set()
        self._questions.withdraw()
        screen_control.control.stop(screen_control.STOPPED_BY_BUTTON)

    def _request_in(self, phrase, is_awake):
        def read(audio):
            text = self._transcribed(audio, self._hearing.prompt(self._wake_prompt()) if is_awake else self._wake_prompt())
            return text if is_awake else wake_match(text, self._wake.words())

        return request_in(read, *phrase)

    def _reply(self, turn, text, look=False):
        self._here.turn = turn
        heard, actions = [], []
        if not look:
            self._teller.tell(HEARD, text, turn.use.over)
        try:
            self._speak_the_answer(turn, text, look, heard, actions)
        except allowed.NotAllowed:
            print("[parts] the reply was stopped", flush=True)
        except Exception as error:
            print(f"[parts] the reply failed: {type(error).__name__}", flush=True)
            self._apologise(turn)
        finally:
            turn.ended_at = time.monotonic()
        if heard or not turn.is_over:
            brain.save_turn(text, " ".join(heard), actions=actions)

    def _apologise(self, turn):
        self._teller.tell(NOTE, SAID_WHEN_THE_BRAIN_FAILS, turn.use.over)
        try:
            self._speak(turn, SAID_WHEN_THE_BRAIN_FAILS)
        except Exception as error:
            print(f"[parts] and that could not be said: {type(error).__name__}", flush=True)

    def _speak_the_answer(self, turn, text, look, heard, actions):
        note = self._look_note(text) if look else ""
        if turn.is_over:
            return
        thinking = brain.thinking_option(False if look or not turn.use.is_once else None)
        splitter = SentenceSplitter()
        with contextlib.closing(brain.llm_stream(text, note=note, **thinking, **brain.spoken_option(True))) as answer:
            for delta in answer:
                if turn.is_over:
                    return
                if isinstance(delta, brain.Activity) and delta.label:
                    actions.append(delta.label)
                for sentence in splitter.feed(delta):
                    self._say(turn, sentence, heard)
        self._say(turn, splitter.flush() or "", heard)

    def _look_note(self, question):
        seen = tools.run("computer_look", json.dumps({"question": question}))
        tools.screen_read_before_the_reply()
        return LOOK_NOTE.format(seen=brain._with_typed_tags_escaped(seen))

    def _say(self, turn, sentence, heard=None):
        if turn.is_over:
            return
        parts = split_reply(sentence)
        self._teller.tell(ANSWER, parts["display"], turn.use.over)
        self._speak(turn, parts["speech"])
        if parts["speech"] and heard is not None and not turn.is_over:
            heard.append(sentence)

    def _speak(self, turn, speech):
        if not speech or turn.is_over:
            return
        try:
            sound, _visemes = synthesize(speech)
        except TTSError as error:
            print(f"[tts] {error}", flush=True)
            return
        self._play(turn, sound)

    def _play(self, turn, sound):
        with self._uses.held(turn.use), wave.open(io.BytesIO(sound)) as reader:
            turn.is_heard = True
            stream = open_output(reader.getframerate(), reader.getnchannels())
            try:
                while not turn.is_over and (block := reader.readframes(reader.getframerate() // BLOCKS_PER_SECOND)):
                    stream.write(block)
                if turn.is_over:
                    stream.abort()
            finally:
                close_input(stream)

    def _step(self, name, arguments):
        turn = getattr(self._here, "turn", None)
        if name not in SCREEN_STEPS:
            return f"There is no tool called {name}."
        if turn is None or turn.is_over:
            return STOPPED
        kinds = kinds_needed(name, tools._args(arguments))
        try:
            with self._uses.step(kinds, lasting=turn.use) as uses:
                result = self._allowed_step(turn, uses, name, arguments)
                return STOPPED if turn.is_over or any(use.over.is_set() for use in uses) else result
        except allowed.NotAllowed:
            return NOT_ALLOWED.format(kinds=" and ".join(kinds))

    def _allowed_step(self, turn, uses, name, arguments):
        question = tools.question_before(name, arguments, {"gui"})
        args = tools._args(arguments)
        refusal = self._refused_without_a_card(turn, name, args)
        if question:
            refusal = refusal or self._refused_on_the_card(turn, uses, name, args, question)
        if refusal:
            if question:
                tools.consent_refused(name, arguments)
            return refusal
        if any(use.kind == "press" for use in uses):
            self._tell_that_the_sign_is_up()
        result = tools.run_step(name, arguments)
        if not result.startswith(NAMES_NO_WINDOW):
            tools.note_read(tools.SCREEN)
        return result

    def _refused_without_a_card(self, turn, name, args):
        refusal = computer.refused_without_asking(name, args)
        if refusal and any(has_unseen_characters(value) for value in args.values() if isinstance(value, str)):
            self._teller.tell(NOTE, TOLD_WHEN_UNSEEN, turn.use.over)
        return refusal

    def _refused_on_the_card(self, turn, uses, name, args, question):
        tools.let_go_of_the_screen_for_a_card()
        try:
            computer.hold_to_the_card(name, args)
        except allowed.NotAllowed:
            raise
        except (PermissionError, LookupError, RuntimeError) as problem:
            tools.note_read(tools.SCREEN)
            return str(problem)
        except Exception as error:
            return f"Not done: looking at it first failed ({type(error).__name__})."
        title, words = computer.words_for_the_card(name, question)
        title, words = next(pieces(title, MOST_TITLE)), tools.with_where_it_read(words)
        if not can_be_shown(title, MOST_TITLE) or not can_be_shown(words, MOST_WORDS):
            self._teller.tell(NOTE, TOLD_WHEN_UNSEEN if has_unseen_characters(title + words) else TOLD_WHEN_TOO_LONG, turn.use.over)
            return CANNOT_BE_SHOWN.format(most=MOST_WORDS)
        press = next(use for use in uses if use.kind == "press")
        others = [turn.use, *(use for use in uses if use is not press)]
        outcome = self._questions.ask(press, others, title, words, tools.what_was_read(), lambda: turn.is_over)
        return None if outcome == ALLOWED else NOT_ALLOWED_ON_THE_CARD.get(outcome, brain.WITHDRAWN_STEP)

    def _tell_that_the_sign_is_up(self):
        control = screen_control.control
        before = control.state()["version"]

        def tell():
            state = control.wait_for_change(before, screen_control.INDICATOR_SECONDS)
            control.indicator_shown(state["session"])

        threading.Thread(target=tell, name="sign", daemon=True).start()
