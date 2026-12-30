from pathlib import Path
from typing import Callable

import numpy

WHISPER_RATE = 16000
FRAME_MS = 30
END_SILENCE_FRAMES = 27
MIN_SPEECH_FRAMES = 10
PAUSE_FRAMES = 10
RECHECK_FRAMES = 10
TURN_WAIT_FRAMES = 1600 // FRAME_MS
SMART_TURN_SECONDS = 8
SMART_TURN_SAMPLES = SMART_TURN_SECONDS * WHISPER_RATE
SMART_TURN_MEL_BINS = 80
SMART_TURN_THRESHOLD = 0.5
NORMALISE_EPSILON = 1e-7
SILERO_CHUNK = 512
SILERO_CONTEXT = 64
SILERO_STATE_SHAPE = (2, 1, 128)
SILERO_THRESHOLD = 0.5
SILERO_RATE = numpy.array(WHISPER_RATE, dtype=numpy.int64)


def to_float(audio: bytes) -> numpy.ndarray:
    return numpy.frombuffer(audio, dtype=numpy.int16).astype(numpy.float32) / 32768.0


def quiet_ends_turn(silence_run: int, speech_frames: int, has_judge: bool, pause_frames: int = PAUSE_FRAMES,
                    turn_wait_frames: int = TURN_WAIT_FRAMES) -> bool | None:
    if not has_judge or speech_frames < MIN_SPEECH_FRAMES:
        return silence_run >= END_SILENCE_FRAMES
    if silence_run >= turn_wait_frames:
        return True
    since_pause = silence_run - pause_frames
    is_judging_point = since_pause >= 0 and since_pause % RECHECK_FRAMES == 0
    return None if is_judging_point else False


class SileroSpeech:

    def __init__(self, session, threshold: float = SILERO_THRESHOLD):
        self.session = session
        self.threshold = threshold
        self.state = numpy.zeros(SILERO_STATE_SHAPE, dtype=numpy.float32)
        self.context = numpy.zeros(SILERO_CONTEXT, dtype=numpy.float32)
        self.waiting = numpy.zeros(0, dtype=numpy.float32)
        self.probability = 0.0

    def is_speech(self, frame: bytes) -> bool:
        self.waiting = numpy.concatenate([self.waiting, to_float(frame)])
        while len(self.waiting) >= SILERO_CHUNK:
            chunk, self.waiting = self.waiting[:SILERO_CHUNK], self.waiting[SILERO_CHUNK:]
            self.probability = self._score(chunk)
        return self.probability >= self.threshold

    def _score(self, chunk: numpy.ndarray) -> float:
        window = numpy.concatenate([self.context, chunk])[numpy.newaxis, :]
        output, self.state = self.session.run(None, {"input": window, "state": self.state, "sr": SILERO_RATE})
        self.context = window[0, -SILERO_CONTEXT:]
        return float(numpy.asarray(output).reshape(-1)[0])


class SmartTurn:

    def __init__(self, session, features: Callable[[numpy.ndarray], numpy.ndarray],
                 threshold: float = SMART_TURN_THRESHOLD):
        self.session = session
        self.features = features
        self.threshold = threshold

    def finished(self, audio: bytes) -> bool:
        return self.probability(audio) > self.threshold

    def probability(self, audio: bytes) -> float:
        window = fit_to_window(to_float(audio))
        normalised = (window - window.mean()) / numpy.sqrt(window.var() + NORMALISE_EPSILON)
        mel = self.features(normalised.astype(numpy.float32))
        [scores] = self.session.run(None, {"input_features": mel[numpy.newaxis].astype(numpy.float32)})
        return float(numpy.asarray(scores).reshape(-1)[0])


def fit_to_window(samples: numpy.ndarray) -> numpy.ndarray:
    recent = samples[-SMART_TURN_SAMPLES:]
    padding = numpy.zeros(SMART_TURN_SAMPLES - len(recent), dtype=numpy.float32)
    return numpy.concatenate([padding, recent])


def load_silero(path: Path) -> Callable[[], SileroSpeech]:
    session = onnx_session(path)
    return lambda: SileroSpeech(session)


def load_smart_turn(path: Path) -> SmartTurn:
    from faster_whisper.feature_extractor import FeatureExtractor
    extractor = FeatureExtractor(feature_size=SMART_TURN_MEL_BINS, chunk_length=SMART_TURN_SECONDS)
    return SmartTurn(onnx_session(path), lambda audio: extractor(audio, padding=0))


def onnx_session(path: Path):
    import onnxruntime
    options = onnxruntime.SessionOptions()
    options.execution_mode = onnxruntime.ExecutionMode.ORT_SEQUENTIAL
    options.inter_op_num_threads = 1
    options.intra_op_num_threads = 1
    return onnxruntime.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
