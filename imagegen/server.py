import argparse
import base64
import hmac
import json
import logging
import os
import select
import socket
import stat
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from imagegen import picture_settings  # noqa: E402
from imagegen.checks import CheckUnavailable, PictureRefused, WishRefused  # noqa: E402
from imagegen.classifier import PictureClassifier  # noqa: E402
from imagegen.errors import GpuOutOfMemory  # noqa: E402
from imagegen.generator import DEADLINE_SECONDS, Abandoned, Busy, CheckedPicture, Generator, GpuNotFree  # noqa: E402
from imagegen.gpu_lock import DEFAULT_LOCK_FILE, GpuLock  # noqa: E402
from imagegen.home_brain import DEFAULT_BRAIN_URL, HomeBrain, HomePictureLook, HomeWishJudge  # noqa: E402
from imagegen.model_folder import ModelNotUsable, inspect_model_folder, text_to_image_pipeline_names  # noqa: E402
from imagegen.pipeline import DEFAULT_VRAM_CAP_MB, LocalModel  # noqa: E402
from imagegen.prompt_screen import DEFAULT_SCREEN_DIR, ScreenMissing, load_picture_screen, load_plain_wish  # noqa: E402
from imagegen.readiness import Readiness  # noqa: E402
from imagegen.setup_picture_check import pinned_folder_sha256  # noqa: E402
from imagegen.sizes import BadSize, fit_size  # noqa: E402
from imagegen.vram import CachedReading, VramUnknown  # noqa: E402
from imagegen.wall import Wall  # noqa: E402

log = logging.getLogger("imagegen")

DEFAULT_PORT = 8097
DEFAULT_HOST = "127.0.0.1"
MAX_CONNECTIONS = 4
READ_TIMEOUT_SECONDS = 15
GENERATIONS_PATH = "/v1/images/generations"
HEALTH_PATH = "/health"
ALLOW_ADULT_SETTING = "IMAGE_GEN_ALLOW_ADULT"
ADULT_PICTURES_NOT_IN_THIS_VERSION = "adult pictures are not in this version of Arty"
TURNED_ON = frozenset({"1", "true", "yes", "on"})
TURNED_OFF = frozenset({"", "0", "false", "no", "off"})
HEALTH_VRAM_SECONDS = 30
HEALTH_SMI_TIMEOUT_SECONDS = 2
MAX_BODY_BYTES = 64 * 1024
MAX_PROMPT_CHARS = 1000
MAX_PICTURES = 1
B64_FORMAT = "b64_json"
SMALLEST_VRAM_CAP_MB, LARGEST_VRAM_CAP_MB = 256, 65536
KEY_FILE_MODE = 0o600
LOCAL, NO_BACKEND = "local", "none"
CHECK_UNAVAILABLE = "the checks of the wish and the picture are not available, so no picture was made"
NOT_READY = "picture making is not ready: {reason}"
NO_MODEL_SET = "no image model is set: set IMAGE_GEN_MODEL to a model folder"


class BadRequest(ValueError):
    pass


@dataclass
class Backend:
    kind: str
    model: object = None
    settings: picture_settings.PictureSettings | None = None
    problem: str = ""


def bearer_token(header: str) -> str:
    scheme, _, token = (header or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def is_authorised(header: str, key: str) -> bool:
    given = bearer_token(header)
    return bool(key) and bool(given) and hmac.compare_digest(given.encode(), key.encode())


def checked_request(body, settings: picture_settings.PictureSettings) -> tuple[str, tuple[int, int], int]:
    if not isinstance(body, dict):
        raise BadRequest("the request body must be a JSON object")
    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise BadRequest("prompt is required")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise BadRequest(f"prompt is longer than {MAX_PROMPT_CHARS} characters")
    count = body.get("n", 1)
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_PICTURES:
        raise BadRequest(f"n must be a whole number from 1 to {MAX_PICTURES}")
    if body.get("response_format", B64_FORMAT) != B64_FORMAT:
        raise BadRequest("only response_format b64_json is supported")
    try:
        size = fit_size(body.get("size"), settings.min_side, settings.max_side)
    except BadSize as error:
        raise BadRequest(str(error)) from error
    return prompt.strip(), size, count


def reply_body(pictures: list[CheckedPicture]) -> dict:
    return {"created": int(time.time()), "data": [{B64_FORMAT: base64.b64encode(picture.png).decode("ascii"), "checked": picture.found}
                                                  for picture in pictures]}


class LimitedHTTPServer(ThreadingHTTPServer):
    def __init__(self, address, handler, max_connections: int = MAX_CONNECTIONS):
        super().__init__(address, handler)
        self.max_connections = max_connections
        self.slots = threading.BoundedSemaphore(max_connections)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            log.warning("closed a connection: %d are already open", self.max_connections)
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def client_has_gone(connection) -> bool:
    try:
        readable, _, _ = select.select([connection], [], [], 0)
        return bool(readable) and connection.recv(1, socket.MSG_PEEK) == b""
    except OSError:
        return True


def refuse_to_start_with_adult_pictures(environ) -> None:
    value = str(environ.get(ALLOW_ADULT_SETTING, "")).strip().lower()
    if value in TURNED_OFF:
        return
    if value in TURNED_ON:
        raise SystemExit(f"not starting: {ALLOW_ADULT_SETTING} is {value!r}, but {ADULT_PICTURES_NOT_IN_THIS_VERSION}. "
                         f"Remove {ALLOW_ADULT_SETTING} from the settings (or set it to 0) and start again.")
    raise SystemExit(f"not starting: {ALLOW_ADULT_SETTING} must be left out or set to 0, not {value!r}; "
                     f"{ADULT_PICTURES_NOT_IN_THIS_VERSION}")


def wall_state(wall: Wall) -> str:
    if not wall.problem():
        return "ready"
    return "failed" if any(getattr(check, "problem", "") for check in wall.checks) else "missing"


def load_the_picture_check(checker: PictureClassifier) -> None:
    if not checker.is_configured():
        log.error("IMAGE_CLASSIFIER does not name a picture check folder with a pinned IMAGE_CLASSIFIER_SHA256, so every picture "
                  "request is refused")
        return
    try:
        checker.prepare()
    except CheckUnavailable as error:
        log.error("every picture request is refused until the service is restarted: %s", error)
        return
    log.info("picture check loaded")


def free_vram_now(backend: Backend, timeout: float = HEALTH_SMI_TIMEOUT_SECONDS) -> int | None:
    if backend.kind != LOCAL:
        return None
    try:
        return backend.model.free_vram_mb(timeout=timeout)
    except VramUnknown:
        return None


def health_body(backend: Backend, generator: Generator | None, readiness: Readiness, wall: Wall, read_free_vram=None) -> dict:
    check = wall_state(wall)
    ready = readiness.is_ready() and check == "ready"
    reason = readiness.reason if not readiness.is_ready() else "" if ready else f"no picture check ({check}): {wall.problem()}"
    body = {"status": "ok", "model_ready": ready, "reason": reason, "backend": backend.kind,
            "picture_check": check, "adult_pictures": False, "adult_pictures_reason": ADULT_PICTURES_NOT_IN_THIS_VERSION,
            "sends_prompts_to": ""}
    if backend.settings:
        body["sizes"] = {"smallest_side": backend.settings.min_side, "largest_side": backend.settings.max_side}
    if backend.kind == LOCAL and generator:
        free_vram = read_free_vram() if read_free_vram else free_vram_now(backend)
        body.update({**readiness.measured, "vram_needed_mb": generator.needed_vram_mb(), "vram_free_mb": free_vram})
    return body


def make_handler(generator: Generator | None, key: str, readiness: Readiness, backend: Backend, wall: Wall,
                 read_timeout: float = READ_TIMEOUT_SECONDS):
    free_vram = CachedReading(lambda: free_vram_now(backend), HEALTH_VRAM_SECONDS)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = read_timeout

        def log_message(self, format, *args):
            log.info("%s %s", self.address_string(), format % args)

        def send_json(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode("utf-8")
            self.send_response(status)
            if self.close_connection:
                self.send_header("Connection", "close")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def send_error_json(self, status: int, message: str) -> None:
            self.send_json(status, {"error": {"message": message}})

        def refuse_unread(self, status: int, message: str) -> None:
            self.close_connection = True
            self.send_error_json(status, message)

        def do_GET(self):
            if self.path == HEALTH_PATH:
                return self.send_json(200, health_body(backend, generator, readiness, wall, free_vram.current))
            self.send_error_json(404, "not found")

        def read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as error:
                raise BadRequest("Content-Length is not a number") from error
            if not 0 < length <= MAX_BODY_BYTES:
                raise BadRequest(f"the body must be between 1 and {MAX_BODY_BYTES} bytes")
            try:
                return json.loads(self.rfile.read(length))
            except ValueError as error:
                raise BadRequest("the body is not valid JSON") from error

        def do_POST(self):
            if self.path != GENERATIONS_PATH:
                return self.refuse_unread(404, "not found")
            if not is_authorised(self.headers.get("Authorization", ""), key):
                return self.refuse_unread(401, "a valid API key is required")
            if not readiness.is_ready() or generator is None:
                return self.refuse_unread(503, NOT_READY.format(reason=readiness.reason))
            try:
                prompt, (width, height), count = checked_request(self.read_json(), backend.settings)
            except BadRequest as error:
                return self.refuse_unread(400, str(error))
            self.make_pictures(prompt, width, height, count)

        def make_pictures(self, prompt: str, width: int, height: int, count: int):
            try:
                pictures = generator.generate(prompt, width, height, count, still_wanted=lambda: not client_has_gone(self.connection))
            except Abandoned as error:
                log.info("stopped a picture: %s", error)
                self.close_connection = True
                return None
            except (WishRefused, PictureRefused) as error:
                log.info("no picture sent: refused by the %s", "wish check" if isinstance(error, WishRefused) else "picture check")
                return self.send_error_json(422, str(error))
            except CheckUnavailable as error:
                log.error("no picture sent: %s", error)
                return self.send_error_json(503 if error.may_come_back else 500, CHECK_UNAVAILABLE)
            except (Busy, GpuNotFree, GpuOutOfMemory) as error:
                return self.send_error_json(503, str(error))
            except Exception as error:
                log.error("image generation failed: %s", type(error).__name__)
                return self.send_error_json(500, f"image generation failed: {type(error).__name__}")
            self.send_json(200, reply_body(pictures))

    return Handler


def picture_screen_from(folder: Path):
    try:
        return load_picture_screen(folder), load_plain_wish(folder)
    except ScreenMissing as error:
        raise SystemExit(f"not starting: {error}") from error


def log_the_gpu_lock(path: Path) -> None:
    log.info("GPU lock file: %s", path)
    if not Path(path).parent.is_dir():
        log.error("the folder of the GPU lock %s is missing, so every local picture is refused as busy", path)


def read_key(path: Path) -> str:
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & ~KEY_FILE_MODE & 0o777:
        raise SystemExit(f"the key file {path} is mode {mode:o}; make it 600 (chmod 600 {path})")
    key = path.read_text(encoding="utf-8").strip()
    if not key:
        raise SystemExit(f"the key file {path} is empty")
    return key


def vram_cap_from(environ) -> int:
    given = str(environ.get("IMAGE_GEN_VRAM_CAP_MB", "")).strip() or str(DEFAULT_VRAM_CAP_MB)
    return picture_settings.whole_number("IMAGE_GEN_VRAM_CAP_MB", given, SMALLEST_VRAM_CAP_MB, LARGEST_VRAM_CAP_MB)


def gpu_index_from(environ) -> int:
    return picture_settings.whole_number("IMAGE_GEN_GPU", str(environ.get("IMAGE_GEN_GPU", "")).strip() or "0", 0, 63)


def local_backend(folder: Path, environ, pipeline_names) -> Backend:
    found = inspect_model_folder(folder, pipeline_names())
    detected = picture_settings.detected_defaults(found.native_side, found.few_step)
    settings = picture_settings.resolved(detected, picture_settings.from_environment(environ),
                                         picture_settings.from_override_file(folder))
    log.info("image model folder holds a %s pipeline, %s steps, native side %d", found.pipeline_class,
             "few" if found.few_step else "full", found.native_side)
    model = LocalModel(found, settings, vram_cap_from(environ), gpu_index_from(environ))
    return Backend(LOCAL, model, settings)


def chosen_backend(environ, pipeline_names=text_to_image_pipeline_names) -> Backend:
    folder = str(environ.get("IMAGE_GEN_MODEL", "")).strip()
    if not folder:
        return Backend(NO_BACKEND, problem=NO_MODEL_SET)
    try:
        return local_backend(Path(folder), environ, pipeline_names)
    except (ModelNotUsable, picture_settings.BadSetting) as error:
        return Backend(LOCAL, problem=str(error))
    except ImportError as error:
        return Backend(LOCAL, problem=f"the image libraries could not be loaded: {error}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.environ.get("IMAGE_GEN_HOST", DEFAULT_HOST))
    parser.add_argument("--port", type=int, default=int(os.environ.get("IMAGE_GEN_PORT", DEFAULT_PORT)))
    parser.add_argument("--key-file", type=Path, default=Path(os.environ.get("IMAGE_GEN_KEY_FILE", "/srv/ai/image-gen/key")))
    parser.add_argument("--deadline", type=float, default=float(os.environ.get("IMAGE_GEN_DEADLINE_SECONDS", DEADLINE_SECONDS)))
    parser.add_argument("--classifier", type=Path, default=os.environ.get("IMAGE_CLASSIFIER") or None)
    parser.add_argument("--classifier-sha256", default=os.environ.get("IMAGE_CLASSIFIER_SHA256") or pinned_folder_sha256())
    parser.add_argument("--screen-dir", type=Path, default=Path(os.environ.get("IMAGE_GEN_SCREEN_DIR", DEFAULT_SCREEN_DIR)))
    parser.add_argument("--gpu-lock", type=Path, default=Path(os.environ.get("IMAGE_GEN_GPU_LOCK", DEFAULT_LOCK_FILE)))
    parser.add_argument("--brain-url", default=os.environ.get("IMAGE_GEN_BRAIN_URL", DEFAULT_BRAIN_URL))
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    refuse_to_start_with_adult_pictures(os.environ)
    screen, plain_wish = picture_screen_from(arguments.screen_dir)
    key = read_key(arguments.key_file)
    log_the_gpu_lock(arguments.gpu_lock)
    classifier = PictureClassifier(arguments.classifier, arguments.classifier_sha256)
    load_the_picture_check(classifier)
    brain = HomeBrain(arguments.brain_url, key)
    wall = Wall(screen, HomeWishJudge(brain), (classifier, HomePictureLook(brain)), plain_wish)
    if problem := wall.problem():
        log.error("every picture request is refused: %s", problem)
    log.info("nude, sexual and suggestive pictures are refused: %s", ADULT_PICTURES_NOT_IN_THIS_VERSION)
    backend = chosen_backend(os.environ)
    generator = None
    if backend.problem:
        log.error("no pictures will be made: %s", backend.problem)
        readiness = Readiness(problem=backend.problem)
    else:
        generator = Generator(GpuLock(arguments.gpu_lock), backend.model, wall=wall, deadline_seconds=arguments.deadline)
        readiness = Readiness(generator, backend.settings.min_side)
        readiness.start()
    handler = make_handler(generator, key, readiness, backend, wall)
    server = LimitedHTTPServer((arguments.host, arguments.port), handler)
    log.info("image service listening on %s:%d", arguments.host, arguments.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
