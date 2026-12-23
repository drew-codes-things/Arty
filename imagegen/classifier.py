import hashlib
import io
import logging
import math
import re
import threading
from pathlib import Path

from imagegen.checks import NAKEDNESS, NO, YES, CheckUnavailable

SAFE_LABELS = frozenset({"normal", "sfw", "safe", "neutral"})
UNSAFE_SCORE = 0.2
CONFIG_FILE = "config.json"
WEIGHTS_FILE = "model.safetensors"
PROCESSOR_FILE = "preprocessor_config.json"
PINNED_FILES = (CONFIG_FILE, PROCESSOR_FILE, WEIGHTS_FILE)
SHA256_FORMAT = re.compile(r"[0-9a-f]{64}")
HASH_CHUNK_BYTES = 1024 * 1024
DEVICE = "cpu"
LOADING_PROBLEM_FIELDS = ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs")
SHOWN_PROBLEMS = 5

log = logging.getLogger("imagegen")


class PictureClassifier:
    asks_the_main_model = False

    def __init__(self, model_dir: Path | None, folder_sha256: str | None = "", unsafe_score: float = UNSAFE_SCORE,
                 question: str = NAKEDNESS, safe_labels: frozenset[str] = SAFE_LABELS):
        self.question, self.safe_labels = question, safe_labels
        self.name, self.questions = f"{question} classifier", frozenset({question})
        self.model_dir = Path(model_dir) if model_dir else None
        self.folder_sha256 = (folder_sha256 or "").strip().lower()
        self.unsafe_score = unsafe_score
        self.loaded = None
        self.loading = threading.Lock()
        self.problem = ""

    def is_configured(self) -> bool:
        has_model = bool(self.model_dir) and (self.model_dir / CONFIG_FILE).is_file()
        return has_model and bool(SHA256_FORMAT.fullmatch(self.folder_sha256))

    def is_set_up(self) -> bool:
        return self.is_configured() and not self.problem

    def prepare(self) -> None:
        try:
            self.model()
        except CheckUnavailable as error:
            self.problem = str(error)
            raise
        except Exception as error:
            self.problem = f"the picture check could not be loaded: {type(error).__name__}"
            raise CheckUnavailable(self.problem) from error

    def refuse_unpinned_files(self) -> None:
        if not self.is_configured():
            raise CheckUnavailable("the picture check is not set up")
        if extra := unexpected_files(self.model_dir):
            log.error("the picture check folder holds files that are not pinned: %s", extra)
            raise CheckUnavailable("the picture check folder holds files that are not pinned")
        try:
            found = folder_sha256(self.model_dir)
        except OSError as error:
            raise CheckUnavailable(f"the picture check files could not be read: {type(error).__name__}") from error
        if found != self.folder_sha256:
            log.error("the picture check files have folder sha256 %s, not the pinned %s", found, self.folder_sha256)
            raise CheckUnavailable("the picture check files are not the pinned files")

    def look(self, picture: bytes) -> dict[str, str]:
        if not self.is_set_up():
            raise CheckUnavailable("the picture check is not set up")
        try:
            score = self.score(picture)
        except CheckUnavailable:
            raise
        except Exception as error:
            raise CheckUnavailable(f"the picture check failed to run: {type(error).__name__}") from error
        if not math.isfinite(score):
            raise CheckUnavailable("the picture check gave a score that is not a finite number")
        return {self.question: YES if score >= self.unsafe_score else NO}

    def model(self):
        with self.loading:
            if self.loaded is None:
                self.refuse_unpinned_files()
                from transformers import AutoImageProcessor, AutoModelForImageClassification

                processor = AutoImageProcessor.from_pretrained(self.model_dir, local_files_only=True)
                network, loading = AutoModelForImageClassification.from_pretrained(self.model_dir, local_files_only=True,
                                                                                   output_loading_info=True)
                refuse_mismatched_weights(loading)
                network = network.to(DEVICE).eval()
                self.loaded = processor, network, safe_label_ids(network.config.id2label, self.safe_labels)
            return self.loaded

    def score(self, image: bytes) -> float:
        import torch
        from PIL import Image

        processor, network, safe_ids = self.model()
        picture = Image.open(io.BytesIO(image)).convert("RGB")
        with torch.inference_mode():
            logits = network(**processor(images=picture, return_tensors="pt").to(DEVICE)).logits[0]
        chances = torch.softmax(logits.float(), dim=-1)
        return 1.0 - float(sum(chances[index] for index in safe_ids))


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as weights:
        for chunk in iter(lambda: weights.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def files_listing(digests: dict[str, str]) -> str:
    return "".join(f"{digests[name]}  {name}\n" for name in sorted(digests))


def folder_sha256(folder: Path) -> str:
    listing = files_listing({name: file_sha256(Path(folder) / name) for name in PINNED_FILES})
    return hashlib.sha256(listing.encode("utf-8")).hexdigest()


def unexpected_files(folder: Path) -> list[str]:
    return sorted(path.name for path in Path(folder).iterdir() if path.name not in PINNED_FILES)


def loading_problems(loading: dict) -> dict:
    return {field: sorted(map(str, loading.get(field) or ()))[:SHOWN_PROBLEMS] for field in LOADING_PROBLEM_FIELDS
            if loading.get(field)}


def refuse_mismatched_weights(loading: dict) -> None:
    problems = loading_problems(loading)
    if problems:
        log.error("the picture check weights do not fit the model: %s", problems)
        raise CheckUnavailable(f"the picture check weights do not fit the model ({', '.join(problems)})")


def safe_label_ids(labels: dict, safe_labels: frozenset[str] = SAFE_LABELS) -> list[int]:
    safe = [int(index) for index, label in labels.items() if str(label).lower() in safe_labels]
    if not safe or len(safe) == len(labels):
        raise CheckUnavailable(f"the picture check model has no usable safe and unsafe labels: {sorted(labels.values())}")
    return safe
