import importlib.util
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "install"
FILE = (FOLDER / "Dockerfile").read_text(encoding="utf-8")
COMPOSE = (FOLDER / "compose.yaml").read_text(encoding="utf-8")
ALLOWED = (FOLDER / "Dockerfile.dockerignore").read_text(encoding="utf-8").splitlines()
GUIDE = (ROOT / "docs" / "easy-install.md").read_text(encoding="utf-8")
JOINED = FILE.replace("\\\n", " ")


def lines(word: str) -> list[str]:
    return [line.split(None, 1)[1] for line in JOINED.splitlines() if line.startswith(f"{word} ")]


def settings() -> dict[str, str]:
    return dict(pair.partition("=")[::2] for line in lines("ENV") for pair in shlex.split(line))


def is_sent(path: str) -> bool:
    sent = True
    for line in ALLOWED:
        pattern, keeps = line.lstrip("!"), line.startswith("!")
        parts = [PurePosixPath(path), *PurePosixPath(path).parents[:-1]]
        if any(re.fullmatch(as_words(pattern), str(part)) for part in parts):
            sent = keeps
    return sent


def as_words(pattern: str) -> str:
    return re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*")


def installer_files() -> set[str]:
    spec = importlib.util.spec_from_file_location("arty_install_for_docker", FOLDER / "arty_install.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return set(module.source_files(ROOT))


class TheImage(unittest.TestCase):
    def test_the_base_can_not_be_left_unpinned(self):
        self.assertEqual(lines("FROM"), ["docker.io/library/python:3.13-slim-trixie@${ARTY_PYTHON_DIGEST}"])
        self.assertIn("ARG ARTY_PYTHON_DIGEST\n", FILE)
        self.assertRegex(COMPOSE, r"ARTY_PYTHON_DIGEST: \$\{ARTY_PYTHON_DIGEST:\?")

    def test_nothing_is_fetched_but_signed_system_packages(self):
        self.assertNotRegex(JOINED, r"curl|wget|pip |npm |git clone|https?://(?!127\.0\.0\.1)|allow-unauthenticated|(?m:^ADD )")

    def test_it_does_not_run_as_root(self):
        self.assertEqual(lines("USER"), ["10001:10001"])
        self.assertGreater(JOINED.index("\nUSER "), JOINED.rindex("\nRUN "))

    def test_no_secret_is_in_the_image(self):
        self.assertEqual([name for name in settings() if re.search(r"KEY$|TOKEN|PASSWORD|SECRET", name)], [])
        self.assertNotRegex(JOINED, r"ARG [A-Z_]*(?:KEY|TOKEN|PASSWORD|SECRET)")

    def test_it_holds_the_same_files_as_the_installer(self):
        listed = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout.splitlines()
        only_for_systemd = {*(path for path in listed if path.startswith("install/")), "services/brain.service", "services/own-account/brain.service.conf"}
        self.assertEqual({path for path in listed if is_sent(path)}, installer_files() - only_for_systemd)

    def test_every_file_sent_to_the_build_is_copied_into_the_image(self):
        copied = [as_words(f"{source}**" if source.endswith("/") else source) for line in lines("COPY") for source in line.split()[:-1]]
        listed = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout.splitlines()
        left_behind = [path for path in listed if is_sent(path) and not any(re.fullmatch(source, path) for source in copied)]
        self.assertEqual(left_behind, [])

    def test_a_folder_is_copied_to_the_place_it_had(self):
        folders = [line.split() for line in lines("COPY") if line.split()[0].endswith("/")]
        self.assertIn(["apps/authorise/", "apps/authorise/"], folders)
        self.assertEqual([pair for pair in folders if len(pair) != 2 or pair[0] != pair[1]], [])

    def test_the_guide_says_that_the_characters_page_is_not_in_it_and_where_it_is(self):
        self.assertEqual([path for path in installer_files() if path.startswith("apps/artybox/")], [])
        missing = GUIDE.partition("\n## What You Don't Get Yet\n")[2]
        [said] = [line for line in missing.split("\n- ") if "`/artybox/`" in line]
        for place in ("https://github.com/drew-codes-things/ArtyBox", "../apps/artybox/README.md#build"):
            self.assertIn(f"]({place})", said)

    def test_the_sign_in_page_an_app_is_sent_to_is_there(self):
        page = {f"apps/authorise/{name}" for name in ("index.html", "authorise.js", "authorise.css")}
        self.assertLessEqual(page, installer_files())

    def test_the_start_page_is_there_and_the_phone_app_is_not(self):
        page = {f"apps/start/{name}" for name in ("index.html", "start.js", "start.css", "qrcode-generator.js", "moved.html", "moved.js", "oldchats.js", "sw.js")}
        self.assertLessEqual(page, installer_files())
        self.assertEqual([path for path in installer_files() if path.startswith("apps/ios/")], [])

    def test_private_files_are_not_sent_to_the_build(self):
        for path in ("brain/persona.md", "brain/personal-notes.json", "brain/local_addon/x.py", ".git/config", "hosts.env", "brain/.env",
                     "apps/start/.env", "apps/ios/index.html", "brain/tests/test_brain.py", "brain/state/arty.db", "install/.env"):
            with self.subTest(path):
                self.assertFalse(is_sent(path))

    def test_the_brains_files_are_named_one_by_one(self):
        self.assertFalse({"brain/", "brain", ".", "./"} & {word for line in lines("COPY") for word in line.split()[:-1]})

    def test_every_data_path_is_in_the_volume(self):
        self.assertEqual(lines("VOLUME"), ["/srv/ai"])
        for name in ("BRAIN_CONFIG", "ONLINE_MODELS_FILE", "RECALL_KEY_FILE"):
            self.assertTrue(settings()[name].startswith("/srv/ai/"), name)

    def test_the_parts_line_finds_the_packages(self):
        code = re.search(r"python3 -B -c '([^']+)'", JOINED)[1]

        def packages(*names):
            return subprocess.run([sys.executable, "-B", "-c", code, *names], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(packages().stdout.strip(), "")
        self.assertEqual(packages("sound", "pictures").stdout.split(), ["ffmpeg", "imagemagick"])
        self.assertNotEqual(packages("sound;rm").returncode, 0)

    def test_the_health_check_asks_the_brain(self):
        self.assertIn("http://127.0.0.1:8081/health", JOINED)
        code = re.search(r'"-c", "(import json.+?)"\]', JOINED)[1]
        compile(code, "health", "exec")


class TheComposeFile(unittest.TestCase):
    def test_only_this_machine_can_reach_it(self):
        self.assertEqual(re.findall(r'"([^"]+:8081)"', COMPOSE), ["127.0.0.1:${ARTY_PORT:-8081}:8081"])
        self.assertNotIn("network_mode", COMPOSE)

    def test_it_has_no_extra_powers(self):
        for line in ("read_only: true", "cap_drop:\n      - ALL", "no-new-privileges:true"):
            self.assertIn(line, COMPOSE)
        self.assertNotRegex(COMPOSE, r"privileged|cap_add|docker\.sock|user: ")

    def test_the_data_outlives_the_container(self):
        self.assertIn("- arty-data:/srv/ai", COMPOSE)
        self.assertRegex(COMPOSE, r"(?m)^volumes:\n  arty-data:")

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "pyyaml is not installed")
    def test_it_is_valid_yaml(self):
        import yaml
        service = yaml.safe_load(COMPOSE)["services"]["arty"]
        self.assertEqual(service["build"]["dockerfile"], "install/Dockerfile")
        self.assertEqual(service["environment"], {"ARTY_PUBLIC_PORT": "${ARTY_PORT:-8081}"})


if __name__ == "__main__":
    unittest.main()
