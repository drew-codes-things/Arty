import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import arty_voice
import kokoro_voice
import whisper_files
from speaker_match import Levels

SCRIPT = Path(__file__).resolve().parents[1] / "fetch-models.sh"
CONTENT = bytes(range(256)) * 40
DEFAULT_FOLDER = "/opt/ai-arty/models"
WHISPER_PINS = {
    "faster-whisper-tiny.en/config.json": "14b1b421a90349bc551b881461426b561a874049cb9e4c4864f2ca384f6a7cc5",
    "faster-whisper-tiny.en/tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "faster-whisper-tiny.en/vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
    "faster-whisper-tiny.en/model.bin": "1a5afae06a4db91c975c9a9d78be5cc110ee4ea022ad57d55492e4550e936b2a",
    "faster-whisper-small.en/config.json": "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae",
    "faster-whisper-small.en/tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "faster-whisper-small.en/vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
    "faster-whisper-small.en/model.bin": "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a",
}
KOKORO_PINS = {
    "kokoro/kokoro-v1.0.int8.onnx": ("92361271", "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb"),
    "kokoro/voices-v1.0.bin": ("28214398", "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
}
KOKORO_ADDRESS = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
SHA = hashlib.sha256(CONTENT).hexdigest()
NAME = "voice.bin"


class Shelf(BaseHTTPRequestHandler):
    content = CONTENT
    asked_from: list[int] = []

    def do_GET(self):
        start = int(re.search(r"\d+", self.headers.get("Range", "0")).group())
        self.asked_from.append(start)
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(self.content) - 1}/{len(self.content)}")
        self.send_header("Content-Length", str(len(self.content) - start))
        self.end_headers()
        self.wfile.write(self.content[start:])

    def log_message(self, *_):
        pass


@pytest.fixture
def shelf():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Shelf)
    Shelf.content, Shelf.asked_from = CONTENT, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/{NAME}"
    server.shutdown()
    server.server_close()


def fetch(url, folder, size=len(CONTENT), name=NAME, umask="022"):
    only_the_functions = SCRIPT.read_text(encoding="utf-8").split('\nfetch "$SMART_TURN_URL"')[0]
    return subprocess.run(["bash", "-c", f'umask {umask}\n{only_the_functions}\nfetch "$2" "{SHA}" {name} {size}', "fetch", str(folder), url],
                          capture_output=True, text=True, timeout=30)


def fetched_files(*options):
    found = {}
    listed = subprocess.run(["bash", str(SCRIPT), "--list", *options], capture_output=True, text=True, timeout=30)
    for line in listed.stdout.splitlines():
        name, size, sha, url = line.split()
        found[name] = (size, sha, url)
    return found


def test_whisper_and_piper_are_named_with_address_size_and_checksum():
    files = fetched_files()
    wanted = [f"faster-whisper-{size}.en/{part}" for size in ("tiny", "small")
              for part in ("config.json", "tokenizer.json", "vocabulary.txt", "model.bin")]
    for name in [*wanted, "en_GB-alan-medium.onnx", "en_GB-alan-medium.onnx.json"]:
        size, sha, url = files[name]
        assert int(size) > 0
        assert re.fullmatch(r"[0-9a-f]{64}", sha)
        assert url.startswith("https://") and url.endswith(name.split("/")[-1])


def test_every_whisper_file_keeps_its_checksum():
    assert {name: sha for name, (_, sha, _) in fetched_files().items() if "whisper" in name} == WHISPER_PINS


def test_every_whisper_address_is_pinned_to_one_commit():
    for name, (_, _, url) in fetched_files().items():
        if "whisper" in name:
            assert re.search(r"/resolve/[0-9a-f]{40}/", url), url


def test_the_model_that_tells_voices_apart_is_only_fetched_when_asked_for():
    assert not [name for name in fetched_files() if name.startswith("voice-id/")]
    [(name, (size, sha, url))] = fetched_files("--voice-id").items()
    assert name.startswith("voice-id/") and name.endswith(".onnx") and int(size) == 29292449
    assert re.fullmatch(r"[0-9a-f]{64}", sha) and re.search(r"/resolve/[0-9a-f]{40}/", url)


def test_the_model_that_tells_voices_apart_comes_with_the_limits_measured_with_that_very_file(tmp_path):
    [(name, (_, sha, _))] = fetched_files("--voice-id").items()
    before_the_downloads = SCRIPT.read_text(encoding="utf-8").replace("\nfetch() {", "\nreal_fetch() {").replace(
        "\nfetch_all() {", '\nfetch() { mkdir -p "$TARGET/$VOICE_ID_DIR"; }\nfetch_all() {')
    ran = subprocess.run(["bash", "-c", before_the_downloads, "fetch", "--voice-id", str(tmp_path)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    card = json.loads((tmp_path / "voice-id" / "voice-id.json").read_text(encoding="utf-8"))
    assert (f"voice-id/{card['file']}", card["sha256"], card["features"]) == (name, sha, "fbank-80")
    levels = Levels(card["same"], card["different"], card["speech_seconds"])
    assert levels.different < 0.5 <= levels.same
    assert os.listdir(tmp_path / "voice-id") == ["voice-id.json"]


def test_the_chosen_voice_is_only_fetched_when_asked_for():
    assert not [name for name in fetched_files() if name.startswith("kokoro/")]
    files = fetched_files("--kokoro")
    assert {name: (size, sha) for name, (size, sha, _) in files.items()} == KOKORO_PINS
    assert {url for _, _, url in files.values()} == {f"{KOKORO_ADDRESS}/{name.split('/')[1]}" for name in KOKORO_PINS}


def test_the_chosen_voice_lands_where_the_service_looks_for_it():
    assert Path(DEFAULT_FOLDER) / "kokoro" == Path(kokoro_voice.DEFAULT_FOLDER)
    assert list(fetched_files("--kokoro"))[-1].endswith(".onnx")


def test_the_chosen_voice_has_its_packages_pinned_in_a_file_of_its_own():
    written = (SCRIPT.parent / "requirements-kokoro.txt").read_text(encoding="utf-8").split()
    assert {row.split("==")[0] for row in written} == {"espeakng-loader", "kokoro-onnx", "phonemizer"}
    assert "kokoro" not in (SCRIPT.parent / "requirements.txt").read_text(encoding="utf-8")


def test_the_script_and_the_service_share_one_default_folder():
    assert f"TARGET=${{1:-{DEFAULT_FOLDER}}}" in SCRIPT.read_text(encoding="utf-8").splitlines()
    assert whisper_files.folder_from({}) == Path(DEFAULT_FOLDER)
    assert whisper_files.folder_from({"WHISPER_FOLDER": "/srv/models"}) == Path("/srv/models")
    assert arty_voice.WHISPER_FOLDER == whisper_files.folder_from(os.environ)


def test_the_service_knows_which_whispers_the_script_fetches():
    fetched = {name.split("/")[0].removeprefix("faster-whisper-") for name in fetched_files() if "whisper" in name}
    assert set(whisper_files.FETCHED) == fetched


def test_new_folders_and_files_are_open_to_the_service_whatever_the_umask(shelf, tmp_path):
    assert fetch(shelf, tmp_path / "models", name="faster-whisper-tiny.en/model.bin", umask="077").returncode == 0
    folder = tmp_path / "models" / "faster-whisper-tiny.en"
    assert [path.stat().st_mode & 0o777 for path in (folder.parent, folder, folder / "model.bin")] == [0o755, 0o755, 0o644]


def test_a_part_that_only_its_owner_could_read_is_opened_to_the_service(shelf, tmp_path):
    part = tmp_path / f"{NAME}.part"
    part.write_bytes(CONTENT)
    part.chmod(0o600)
    assert fetch(shelf, tmp_path).returncode == 0
    assert (tmp_path / NAME).stat().st_mode & 0o777 == 0o644


def test_the_weights_come_last_so_a_folder_with_weights_is_whole():
    names = list(fetched_files())
    for size in ("tiny", "small"):
        parts = [name for name in names if name.startswith(f"faster-whisper-{size}.en/")]
        assert parts[-1].endswith("model.bin")


def test_a_download_that_was_cut_short_goes_on_where_it_stopped(shelf, tmp_path):
    (tmp_path / f"{NAME}.part").write_bytes(CONTENT[:4000])
    assert fetch(shelf, tmp_path).returncode == 0
    assert (tmp_path / NAME).read_bytes() == CONTENT
    assert Shelf.asked_from == [4000]
    assert os.listdir(tmp_path) == [NAME]


def test_what_was_fetched_is_kept_when_the_line_breaks(tmp_path):
    (tmp_path / f"{NAME}.part").write_bytes(CONTENT[:4000])
    assert fetch("http://127.0.0.1:9/nobody-there", tmp_path).returncode != 0
    assert (tmp_path / f"{NAME}.part").read_bytes() == CONTENT[:4000]


@pytest.mark.parametrize("left_over", [CONTENT, b"x" * len(CONTENT), CONTENT + b"more"])
def test_a_part_that_is_already_long_enough_never_blocks_the_download(shelf, tmp_path, left_over):
    (tmp_path / f"{NAME}.part").write_bytes(left_over)
    assert fetch(shelf, tmp_path).returncode == 0
    assert (tmp_path / NAME).read_bytes() == CONTENT


def test_a_file_that_does_not_match_is_refused_and_not_kept(shelf, tmp_path):
    Shelf.content = b"x" * len(CONTENT)
    refused = fetch(shelf, tmp_path)
    assert refused.returncode == 1
    assert "did not match" in refused.stderr
    assert os.listdir(tmp_path) == []


def test_a_file_that_is_in_place_is_not_fetched_again(shelf, tmp_path):
    (tmp_path / NAME).write_bytes(CONTENT)
    assert "already in place" in fetch(shelf, tmp_path).stdout
    assert Shelf.asked_from == []


def test_a_wrong_part_of_a_file_of_unknown_size_never_blocks_the_download(shelf, tmp_path):
    (tmp_path / f"{NAME}.part").write_bytes(b"x" * len(CONTENT))
    assert fetch(shelf, tmp_path, "unknown").returncode == 0
    assert (tmp_path / NAME).read_bytes() == CONTENT


@pytest.fixture
def opened(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(arty_voice, "WhisperModel", lambda name, **options: calls.append((name, options.get("local_files_only"))))
    monkeypatch.setattr(arty_voice, "WHISPER_FOLDER", tmp_path)
    return calls


def test_the_service_opens_the_whisper_that_was_fetched(opened, tmp_path):
    folder = tmp_path / "faster-whisper-tiny.en"
    folder.mkdir()
    (folder / "model.bin").write_bytes(b"weights")
    arty_voice.load_whisper("tiny.en")
    assert opened == [(str(folder), True)]


def test_a_folder_without_its_weights_is_not_opened(opened, tmp_path):
    (tmp_path / "faster-whisper-tiny.en").mkdir()
    arty_voice.load_whisper("tiny.en")
    assert opened == [("tiny.en", True)]


def test_a_missing_whisper_names_the_script_instead_of_downloading(monkeypatch, tmp_path):
    def nothing_kept_here(name, **options):
        raise FileNotFoundError("not in the cache")

    monkeypatch.setattr(arty_voice, "WhisperModel", nothing_kept_here)
    monkeypatch.setattr(arty_voice, "WHISPER_FOLDER", tmp_path)
    with pytest.raises(FileNotFoundError, match="small.en.*fetch-models.sh"):
        arty_voice.load_whisper("small.en")


HALF_FILLED = RuntimeError("Unable to open file 'model.bin' in model '/home/someone/.cache/snapshots/1'")
NO_VOCABULARY = RuntimeError("Cannot load the vocabulary from the model directory")


def why_it_does_not_open(monkeypatch, tmp_path, name, error):
    def not_whole(source, **options):
        raise error

    monkeypatch.setattr(arty_voice, "WhisperModel", not_whole)
    monkeypatch.setattr(arty_voice, "WHISPER_FOLDER", tmp_path)
    with pytest.raises(FileNotFoundError) as caught:
        arty_voice.load_whisper(name)
    return str(caught.value)


@pytest.mark.parametrize("error", [HALF_FILLED, NO_VOCABULARY])
def test_a_half_filled_cache_says_what_to_do(monkeypatch, tmp_path, error):
    said = why_it_does_not_open(monkeypatch, tmp_path, "tiny.en", error)
    assert said == f"whisper tiny.en is missing or not whole in {tmp_path} and in the download cache: run fetch-models.sh {tmp_path}"


@pytest.mark.parametrize("error", [HALF_FILLED, FileNotFoundError("not in the cache")])
def test_a_size_the_script_does_not_have_is_not_sent_there(monkeypatch, tmp_path, error):
    said = why_it_does_not_open(monkeypatch, tmp_path, "medium.en", error)
    assert "run fetch-models.sh" not in said
    assert f"put its files in {tmp_path}/faster-whisper-medium.en or choose tiny.en or small.en" in said


def test_another_failure_of_whisper_keeps_its_own_words(monkeypatch, tmp_path):
    def no_room(source, **options):
        raise RuntimeError("out of memory")

    monkeypatch.setattr(arty_voice, "WhisperModel", no_room)
    monkeypatch.setattr(arty_voice, "WHISPER_FOLDER", tmp_path)
    with pytest.raises(RuntimeError, match="out of memory"):
        arty_voice.load_whisper("tiny.en")
