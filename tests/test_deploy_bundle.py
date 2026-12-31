import fcntl
import hashlib
import json
import os
import re
import subprocess
import tarfile
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADD_ON_GOES_FIRST = "deploy the add-on first (brain/local_addon/deploy.sh), then the brain (deploy.sh)"
WHATSAPP = ROOT / "chat-bots" / "whatsapp"
LINKED_ROUTE_FILES = ["linked_route.py", "whatsapp_helper.py", "whatsapp_linking.py",
                      *(f"linked_helper/{name}" for name in ("account.go", "connection.go", "frames.go", "go.mod", "go.sum", "linking.go",
                                                             "main.go", "messages.go", "service.go"))]
OLD_PAGES = ("ios", "ios.new", "ios.old", "start.old", "authorise.old")
SECONDS_FOR_THE_LOCK = 20
KEPT_FOLDERS = ("beta/ios", "beta/quest")
NEW_START_PAGE = b"<title>Arty is running</title>"
FAKE_SYSTEMCTL = """#!/bin/bash
shift
result=3
for unit in "$@"; do
  [ "$unit" != --quiet ] || continue
  if [ "$unit" = "$STOPPED" ]; then echo failed; else echo active; result=0; fi
done
exit $result
"""
FAKE_SSH = """#!/bin/bash
printf '%s\\n' "$*" >> "$LOG_DIR/ssh.log"
case "$*" in
  *arty-deploy.lock*) echo "${LOCK_SAYS-free}"; exec cat > /dev/null ;;
  *"python3 -I -"*) echo "${COOKIE_ROWS-0}"; cat > /dev/null; exit "${COOKIE_EXIT:-0}" ;;
  *"mktemp -d"*) echo /tmp/tmp.Fake5678 ;;
  *mktemp*) echo /tmp/tmp.Fake1234.tgz ;;
esac
cat > /dev/null
exit 0
"""
FAKE_SCP = """#!/bin/bash
count=$(ls "$LOG_DIR" | grep -c '^copy' || true)
for argument in "$@"; do
  case "$argument" in -*) ;; *) sources+=("$argument") ;; esac
done
destination=${sources[-1]}
printf '%s\\n' "$destination" >> "$LOG_DIR/scp.log"
cp "${sources[0]}" "$LOG_DIR/copy$count"
exit 0
"""
HOST_SSH = """#!/bin/bash
shift
case "$*" in
  *arty-deploy.lock*) exec bash -c "${*//\\/run\\/arty-deploy.lock/$PUFFER_DIR/deploy.lock}" ;;
  *"$PUFFER_DIR"*) exec bash -c "$*" ;;
  *"mktemp -d"*) echo /tmp/tmp.Fake5678 ;;
  *mktemp*) echo /tmp/tmp.Fake1234.tgz ;;
esac
cat > /dev/null
exit 0
"""
HOST_SCP = """#!/bin/bash
destination=${@: -1}
case "$destination" in *":$PUFFER_DIR"/*) cp "${@: -2:1}" "${destination#*:}" ;; esac
"""


class PageInstall(unittest.TestCase):
    def setUp(self):
        script = (ROOT / "deploy.sh").read_text(encoding="utf-8")
        self.install = script[script.index("for page in start authorise; do"):script.index("private_group=")]
        self.after_the_start = script[script.index("systemctl is-active tool-hub brain docs-library"):script.index("'\nREMOTE\n")]
        self.folder = Path(tempfile.mkdtemp(prefix="arty-page-install-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.folder)], check=False)
        self.apps = self.folder / "apps"
        self.apps.mkdir()
        for page in ("start", "authorise"):
            (self.folder / "deploy" / "apps" / page).mkdir(parents=True)
            (self.folder / "deploy" / "apps" / page / "index.html").write_text(f"new {page}")

    def run_steps(self, steps: str, answer: bytes | None = NEW_START_PAGE, status: int = 200, stopped: str = "") -> subprocess.CompletedProcess:
        tools = self.folder / "bin"
        tools.mkdir()
        for name, body in (("systemctl", FAKE_SYSTEMCTL), ("sleep", "#!/bin/bash\n")):
            (tools / name).write_text(body)
            (tools / name).chmod(0o755)
        port = self.brain_that_answers(answer, status)
        (self.folder / "brain.env").write_text(f"OTHER=1\nBRAIN_PORT={port}\n")
        for place, own in (("/srv/ai/apps", self.apps), ("/srv/ai/secrets/brain.env", self.folder / "brain.env")):
            steps = steps.replace(place, str(own))
        return subprocess.run(["bash", "-ec", steps], cwd=self.folder, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "STOPPED": stopped}, timeout=120)

    def brain_that_answers(self, answer: bytes | None, status: int) -> int:
        class Brain(BaseHTTPRequestHandler):
            def do_GET(self):
                is_the_start_page = self.path == "/start"
                self.send_response(status if is_the_start_page else 404)
                self.end_headers()
                self.wfile.write(answer if is_the_start_page else b"")

            def log_message(self, *_):
                return None

        server = ThreadingHTTPServer(("127.0.0.1", 0), Brain)
        self.addCleanup(server.server_close)
        if answer is not None:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            return server.server_port
        server.server_close()
        return server.server_port

    def plant_the_old_page(self) -> None:
        for folder in (*OLD_PAGES, *KEPT_FOLDERS):
            (self.apps / folder).mkdir(parents=True)
            (self.apps / folder / "gone.js").write_text("old")

    def test_both_pages_are_swapped_in_and_nothing_old_is_left(self):
        self.plant_the_old_page()
        for page in ("start", "authorise"):
            (self.apps / page).mkdir()
            (self.apps / page / "index.html").write_text(f"live {page}")
        done = self.run_steps(f"{self.install}\n{self.after_the_start}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(str(path.relative_to(self.apps)) for path in self.apps.rglob("*") if path.is_file()),
                         ["authorise/index.html", *(f"{folder}/gone.js" for folder in KEPT_FOLDERS), "start/index.html"])
        self.assertIn("/beta/ios was left in place", done.stdout)
        self.assertEqual((self.apps / "authorise" / "index.html").read_text(), "new authorise")

    def test_the_old_page_stays_unless_every_unit_runs_and_the_new_brain_itself_answers(self):
        starts = {"the brain is down": {"answer": None, "stopped": "brain"}, "nothing answers": {"answer": None},
                  "an older brain answers": {"answer": b"invalid API key", "status": 401}, "another program answers": {"answer": b"hello"},
                  "the tool hub is down": {"stopped": "tool-hub"}, "the docs library is down": {"stopped": "docs-library"}}
        for name, start in starts.items():
            with self.subTest(name):
                self.setUp()
                self.plant_the_old_page()
                done = self.run_steps(self.after_the_start, **start)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIn("the old web page was left in place", done.stderr)
                self.assertEqual({path.name for path in self.apps.iterdir()}, {*OLD_PAGES, "beta"})

    def test_a_page_an_interrupted_deploy_left_aside_is_put_back_before_anything_else(self):
        (self.apps / "start.old").mkdir()
        (self.apps / "start.old" / "index.html").write_text("live start")
        (self.folder / "deploy" / "apps" / "start" / "index.html").unlink()
        (self.folder / "deploy" / "apps" / "start").rmdir()
        self.assertNotEqual(self.run_steps(self.install).returncode, 0)
        self.assertEqual((self.apps / "start" / "index.html").read_text(), "live start")

    def test_no_other_part_of_the_deploy_deletes_a_page_or_touches_the_kept_copies(self):
        lines = (ROOT / "deploy.sh").read_text(encoding="utf-8").splitlines()
        self.assertEqual([line.rstrip("'") for line in lines if "apps/beta" in line], [line for line in self.after_the_start.splitlines() if line.startswith("[ ! -d /srv/ai/apps/beta/ios ] || echo ")])
        deleted = {folder for line in lines if re.search(r"\b(rm|find|rsync)\b", line) for folder in re.findall(r"/srv/ai/apps[^\s\"';]*", line)}
        swapped = {f"/srv/ai/apps/$page.{state}" for state in ("new", "old")}
        self.assertEqual(deleted, {*swapped, *(f"/srv/ai/apps/{page}" for page in OLD_PAGES), "/srv/ai/apps/artybox/site.old"})

    def test_the_words_the_deploy_looks_for_are_on_the_start_page(self):
        self.assertIn(NEW_START_PAGE.decode(), (ROOT / "apps/start/index.html").read_text(encoding="utf-8"))


@unittest.skipUnless((ROOT / "desktop_known_hosts").is_file(), "needs the pinned desktop key file deploy.sh checks for")
class DeployBundle(unittest.TestCase):
    def setUp(self):
        self.logs = Path(tempfile.mkdtemp(prefix="arty-deploy-test-"))
        fake_bin = self.logs / "bin"
        fake_bin.mkdir()
        for name, body in (("ssh", FAKE_SSH), ("scp", FAKE_SCP)):
            (fake_bin / name).write_text(body)
            (fake_bin / name).chmod(0o755)
        env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}", "LOG_DIR": str(self.logs),
               "ARTY_HOSTS_FILE": "/dev/null", "DESKTOP_ADDRESS": "192.0.2.9", "ARTY_DISCORD_ID": "",
               "ARTY_TELEGRAM_ID": ""}
        self.run_result = subprocess.run([str(ROOT / "deploy.sh")], env=env, capture_output=True, text=True, timeout=120)

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.logs)], check=False)

    def bundle_members(self) -> list[str]:
        first_copy = self.logs / "copy0"
        with tarfile.open(first_copy) as bundle:
            return bundle.getnames()

    def test_the_host_only_egress_unit_is_not_shipped_to_the_container(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        members = self.bundle_members()
        self.assertIn("services/brain.service", members)
        self.assertNotIn("services/arty-desktop-egress.service", members)
        self.assertFalse([name for name in members if name.startswith("mcp/test_")], members)

    def test_the_tool_hub_and_its_config_are_shipped_without_its_tests(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        members = self.bundle_members()
        self.assertIn("hub/tool_hub.py", members)
        self.assertIn("hub/web_host.py", members)
        self.assertIn("hub/secret_scrub.py", members)
        self.assertIn("hub/sight_risk.py", members)
        self.assertIn("hub/public_proxy.py", members)
        self.assertIn("mcp/tool-hub.json", members)
        self.assertIn("services/tool-hub.service", members)
        self.assertFalse([name for name in members if name.startswith("hub/tests") or "mcpo" in name], members)

    def test_every_brain_module_is_shipped(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        members = set(self.bundle_members())
        modules = {f"brain/{path.name}" for path in (ROOT / "brain").glob("*.py")}
        self.assertIn("brain/agent_loop.py", modules)
        self.assertEqual(modules - members, set())

    def test_every_file_the_brain_reads_at_start_up_is_shipped(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        members = set(self.bundle_members())
        for name in ("brain/brain.json", "brain/system-prompt.md", "brain/safety-prompt.md", "brain/persona.md", "brain/crisis-examples.txt"):
            with self.subTest(name=name):
                self.assertIn(name, members)

    def test_the_sign_in_page_is_shipped_without_its_tests(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        shipped = {name for name in self.bundle_members() if name.startswith("apps/authorise/")}
        self.assertEqual(shipped, {f"apps/authorise/{name}" for name in ("index.html", "authorise.js", "authorise.css")})

    def test_the_docs_library_and_its_units_are_shipped_and_started(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        members = set(self.bundle_members())
        modules = {f"doclib/{path.name}" for path in (ROOT / "doclib").glob("*.py")}
        self.assertIn("doclib/server.py", modules)
        self.assertEqual(modules - members, set())
        self.assertTrue({"services/docs-library.service", "services/docs-library-refresh.service",
                         "services/docs-library-refresh.timer"} <= members)
        script = (ROOT / "deploy.sh").read_text()
        self.assertIn("install -m 644 deploy/doclib/*.py deploy/doclib/retrieval_set.json /srv/ai/doclib/", script)
        self.assertIn("systemctl enable docs-library docs-library-refresh.timer", script)
        self.assertIn("systemctl restart tool-hub brain docs-library", script)

    def test_the_drop_in_of_an_add_on_is_shipped_as_it_is(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        source = ROOT / "brain/local_addon/own-account-add-on.conf"
        with tarfile.open(self.logs / "copy0") as bundle:
            shipped = bundle.extractfile("own-account-add-on.conf").read()
        self.assertEqual(shipped, source.read_bytes() if source.is_file() else b"")

    def test_the_bundle_goes_to_a_fresh_temporary_path_on_the_host(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        first_destination = (self.logs / "scp.log").read_text().splitlines()[0]
        self.assertEqual(first_destination, "proxmox:/tmp/tmp.Fake1234.tgz")
        self.assertNotIn("/tmp/ai-deploy.tgz", (self.logs / "ssh.log").read_text())

    def test_the_add_on_is_named_first_and_not_again_at_the_end(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        first, *_, last = self.run_result.stdout.strip().splitlines()
        self.assertIn(ADD_ON_GOES_FIRST, first)
        self.assertEqual(last, "deployed")


CODE_RUNNER = ROOT / "code-runner/deploy.sh"
DEPLOYS = [script for script in (ROOT / "deploy.sh", ROOT / "brain/local_addon/deploy.sh", CODE_RUNNER) if script.is_file()]
DROPS_THE_LOCK = """#!/bin/bash
case "$*" in *arty-deploy.lock*) echo $$ > "$LOG_DIR/lock.pid"; echo free; exec cat > /dev/null ;; esac
printf '%s\\n' "${0##*/} ${*%%$'\\n'*}" >> "$LOG_DIR/steps"
[ "$(wc -l < "$LOG_DIR/steps")" != "${DROPS_AT-}" ] || { kill "$(cat "$LOG_DIR/lock.pid")"; sleep 0.2; }
"""
SSH_TO_A_BOT = DROPS_THE_LOCK + """case "$*" in
  *"$PUFFER_DIR"*|*docker*) shift; exec bash -c "$*" ;;
  *"mktemp -d"*) echo /tmp/tmp.Fake5678 ;;
  *mktemp*) echo /tmp/tmp.Fake1234.tgz ;;
esac
cat > /dev/null
"""
SCP_TO_A_BOT = DROPS_THE_LOCK + """destination=${@: -1}
case "$destination" in *":$PUFFER_DIR"/*) cp "${@: -2:1}" "${destination#*:}" ;; esac
"""
PCT_WITH_A_BOT = """#!/bin/bash
case "$*" in
  *"docker ps"*) echo 0123456789ab ;;
  *"docker restart"*) cat "$PUFFER_DIR/abc123/"*.py > "$LOG_DIR/runs"; echo restarted >> "$LOG_DIR/restarts" ;;
esac
"""


@unittest.skipUnless((ROOT / "desktop_known_hosts").is_file(), "needs the pinned desktop key file deploy.sh checks for")
class OneDeployAtATime(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="arty-deploy-lock-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.folder)], check=False)

    def with_tools(self, **tools: str) -> dict:
        for name, body in tools.items():
            (self.folder / name).write_text(body)
            (self.folder / name).chmod(0o755)
        return {**os.environ, "PATH": f"{self.folder}:{os.environ['PATH']}", "LOG_DIR": str(self.folder), "ARTY_HOSTS_FILE": "/dev/null",
                "DESKTOP_ADDRESS": "192.0.2.9", "ARTY_DISCORD_ID": "", "ARTY_TELEGRAM_ID": "", "ARTY_WHATSAPP_ID": "",
                "RUNNER_CT": "111", "AI_ADDRESS": "192.0.2.8"}

    def deploy(self, script: Path, ssh: str = FAKE_SSH, **settings) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(script)], env={**self.with_tools(ssh=ssh, scp=FAKE_SCP), **settings}, capture_output=True, text=True, timeout=120)

    def test_neither_script_starts_beside_a_running_deploy(self):
        for script in DEPLOYS:
            with self.subTest(script=script):
                result = self.deploy(script, LOCK_SAYS="taken")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("another deploy is running, so nothing was deployed", result.stderr)
                self.assertFalse((self.folder / "scp.log").exists())

    def test_a_deploy_goes_no_further_once_the_connection_with_the_lock_has_dropped(self):
        dropping = FAKE_SSH.replace('echo "${LOCK_SAYS-free}"; exec cat > /dev/null ;;', "echo free; exit 0 ;;")
        slow = dropping.replace("*mktemp*) echo", "*mktemp*) sleep 0.5; echo")
        for script in DEPLOYS:
            with self.subTest(script=script):
                result = self.deploy(script, slow)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("has dropped, so this deploy stopped halfway", result.stderr)
                self.assertFalse((self.folder / "scp.log").exists())

    def deploy_with_a_bot(self, script: Path, folder: Path, drops_at: int | str = "") -> tuple[subprocess.CompletedProcess, list[str]]:
        (folder / "steps").write_text("")
        environment = {**self.with_tools(), "LOG_DIR": str(folder), "DROPS_AT": str(drops_at), "ARTY_TELEGRAM_ID": "abc123",
                       "PUFFER_DIR": str(folder), "PUFFER_UID": str(os.getuid())}
        done = subprocess.run(["bash", str(script)], env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        return done, (folder / "steps").read_text().splitlines()

    def a_server_with_an_old_bot(self, name: str) -> Path:
        folder = self.folder / name
        (folder / "abc123").mkdir(parents=True)
        for part in ("arty_bot.py", "arty_telegram.py"):
            (folder / "abc123" / part).write_text("old\n")
        (folder / "runs").write_text("old\nold\n")
        return folder

    def test_a_lock_lost_at_any_step_ends_the_deploy_there_and_the_next_one_makes_up_for_it(self):
        self.with_tools(ssh=SSH_TO_A_BOT, scp=SCP_TO_A_BOT, pct=PCT_WITH_A_BOT)
        new = "".join((ROOT / "chat-bots" / part).read_text(encoding="utf-8") for part in ("shared/arty_bot.py", "telegram/arty_telegram.py"))
        for script in DEPLOYS:
            whole, steps = self.deploy_with_a_bot(script, self.a_server_with_an_old_bot(f"whole-{DEPLOYS.index(script)}"))
            self.assertEqual(whole.returncode, 0, whole.stderr)
            has_a_bot = any("docker restart" in step for step in steps)
            first_of_the_bot = next((number for number, step in enumerate(steps, 1) if "abc123" in step), len(steps) + 1)

            def lost_at(number: int, script=script, first_of_the_bot=first_of_the_bot) -> tuple:
                folder = self.a_server_with_an_old_bot(f"{DEPLOYS.index(script)}-{number}")
                stopped, taken = self.deploy_with_a_bot(script, folder, number)
                if not has_a_bot or number < first_of_the_bot:
                    return stopped, taken, None
                again, _ = self.deploy_with_a_bot(script, folder)
                third, _ = self.deploy_with_a_bot(script, folder)
                return stopped, taken, (again.returncode, (folder / "runs").read_text(), "arty_telegram.py unchanged, left running" in third.stdout)
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(lost_at, range(1, len(steps) + 1)))
            for number, (stopped, taken, made_up_for) in enumerate(results, 1):
                with self.subTest(script=script, lost_at=steps[number - 1]):
                    self.assertNotEqual(stopped.returncode, 0)
                    self.assertEqual(len(taken), number)
                    self.assertNotIn("\ndeployed", stopped.stdout)
                    named = steps[number][:20] if number < len(steps) else "the last line"
                    self.assertIn(f"stopped halfway, before: {named}", stopped.stderr.splitlines()[-1])
                    self.assertIn(made_up_for, (None, (0, new, True)))

    def test_two_deploys_never_install_at_the_same_time(self):
        lock = self.folder / "install.lock"
        for script in DEPLOYS:
            step = re.search(r"<<'REMOTE'\n(.*?)\nREMOTE\n", script.read_text(encoding="utf-8"), re.DOTALL).group(1)
            environment = self.with_tools(pct='#!/bin/bash\necho "$1" >> "$LOG_DIR/pct.log"\n')
            for is_held in (True, False):
                with self.subTest(script=script, is_held=is_held), lock.open("a") as held:
                    if is_held:
                        fcntl.flock(held, fcntl.LOCK_EX)
                    (self.folder / "bundle.tgz").write_text("")
                    (self.folder / "pct.log").write_text("")
                    result = subprocess.run(["bash", "-s", "--", "104", str(self.folder / "bundle.tgz"), "/target", "104"], env=environment, capture_output=True,
                                            input=step.replace("/run/arty-deploy-install.lock", str(lock)), text=True, timeout=120)
                    self.assertEqual(result.returncode != 0, is_held, result.stderr)
                    self.assertEqual("another deploy is installing" in result.stderr, is_held)
                    self.assertEqual((self.folder / "pct.log").read_text().split(), [] if is_held else ["push", *["exec"] * (4 if script == CODE_RUNNER else 1)])
                    self.assertFalse((self.folder / "bundle.tgz").exists())


@unittest.skipUnless((ROOT / "brain/local_addon/deploy.sh").is_file(), "needs the add-on")
class OrderOfTheAddOn(unittest.TestCase):
    def said_before_the_first_contact(self, script: Path) -> str:
        with tempfile.TemporaryDirectory(prefix="arty-deploy-order-") as folder:
            for name in ("ssh", "scp"):
                (Path(folder) / name).write_text("#!/bin/bash\necho CONTACT\nexit 1\n")
                (Path(folder) / name).chmod(0o755)
            env = {**os.environ, "PATH": f"{folder}:{os.environ['PATH']}", "ARTY_HOSTS_FILE": "/dev/null", "DESKTOP_ADDRESS": "192.0.2.9"}
            done = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(done.returncode, 0)
        return done.stdout.partition("CONTACT")[0]

    def test_both_scripts_say_that_the_add_on_goes_first_before_they_change_anything(self):
        for script in (ROOT / "deploy.sh", ROOT / "brain/local_addon/deploy.sh"):
            with self.subTest(script=str(script.relative_to(ROOT))):
                said = self.said_before_the_first_contact(script)
                self.assertIn(ADD_ON_GOES_FIRST, said)
                self.assertIn("fails every chat", said)


@unittest.skipUnless((ROOT / "desktop_known_hosts").is_file(), "needs the pinned desktop key file deploy.sh checks for")
class ChatBots(unittest.TestCase):
    def deploy(self, ssh=FAKE_SSH, scp=FAKE_SCP, **settings) -> tuple[subprocess.CompletedProcess, str]:
        with tempfile.TemporaryDirectory(prefix="arty-deploy-test-") as folder:
            logs = Path(folder)
            fake_bin = logs / "bin"
            fake_bin.mkdir()
            for name, body in (("ssh", ssh), ("scp", scp)):
                (fake_bin / name).write_text(body)
                (fake_bin / name).chmod(0o755)
            env = {key: value for key, value in os.environ.items()
                   if key not in ("ARTY_DISCORD_ID", "ARTY_TELEGRAM_ID", "ARTY_WHATSAPP_ID", "PUFFER_DIR")}
            env.update({"PATH": f"{fake_bin}:{os.environ['PATH']}", "LOG_DIR": str(logs),
                        "ARTY_HOSTS_FILE": "/dev/null", "DESKTOP_ADDRESS": "192.0.2.9", **settings})
            result = subprocess.run([str(ROOT / "deploy.sh")], env=env, capture_output=True, text=True, timeout=120)
            ssh_log = logs / "ssh.log"
            return result, ssh_log.read_text() if ssh_log.exists() else ""

    def test_no_bot_is_touched_unless_its_server_id_is_set(self):
        result, ssh_log = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("arty_discord.py skipped: no PufferPanel server id set", result.stdout)
        self.assertIn("arty_telegram.py skipped: no PufferPanel server id set", result.stdout)
        self.assertIn("arty_whatsapp.py skipped: no PufferPanel server id set", result.stdout)
        self.assertNotIn("docker", ssh_log)

    def test_a_bot_id_without_the_pufferpanel_folder_stops_before_anything_is_copied(self):
        result, ssh_log = self.deploy(ARTY_DISCORD_ID="abc123")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PUFFER_DIR", result.stderr)
        self.assertEqual(ssh_log, "")

    def test_a_pufferpanel_folder_with_shell_characters_is_refused(self):
        result, ssh_log = self.deploy(ARTY_DISCORD_ID="abc123", PUFFER_DIR="/srv/puffer'; reboot; '")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(ssh_log, "")

    def test_a_server_id_with_a_space_or_a_shell_character_is_refused_in_plain_words(self):
        for bot, server_id in (("DISCORD", "abc 123"), ("TELEGRAM", " abc123"), ("WHATSAPP", "abc'; reboot; '"), ("DISCORD", "../abc")):
            with self.subTest(bot=bot, server_id=server_id):
                result, ssh_log = self.deploy(**{f"ARTY_{bot}_ID": server_id}, PUFFER_DIR="/srv/puffer/servers")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("may only hold letters, digits and _ -, without a space: nothing was deployed", result.stderr)
                self.assertEqual(ssh_log, "")

    def test_a_deploy_beside_a_running_one_stops_in_plain_words_before_it_changes_anything(self):
        for answer, said in (("taken", "another deploy is running, so nothing was deployed"), ("", "couldn't find out")):
            with self.subTest(answer=answer):
                result, ssh_log = self.deploy(LOCK_SAYS=answer)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(said, result.stderr)
                self.assertEqual(len(ssh_log.splitlines()), 1)

    def test_a_host_that_can_not_be_reached_is_no_free_way(self):
        result, _ = self.deploy(ssh="#!/bin/bash\nexit 255\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("couldn't find out on proxmox whether another deploy is running, so nothing was deployed", result.stderr)

    def test_the_whole_deploy_holds_the_lock_and_lets_it_go_at_its_end(self):
        folder = self.bots_folder()
        lock = folder.parent / "deploy.lock"
        with lock.open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            result, _ = self.deploy(HOST_SSH, HOST_SCP, ARTY_WHATSAPP_ID=folder.name, PUFFER_DIR=str(folder.parent), PUFFER_UID=str(os.getuid()))
        self.assertIn("another deploy is running", result.stderr)
        self.assertEqual([path for path in folder.rglob("*") if path.is_file()], [])
        watching = HOST_SCP.replace("destination=${@: -1}\n", 'destination=${@: -1}\nflock -n "$PUFFER_DIR/deploy.lock" true && echo "$destination" >> "$PUFFER_DIR/unlocked"\n')
        self.deploy_whatsapp(folder, watching)
        self.assertFalse((folder.parent / "unlocked").exists())
        with lock.open("a") as free:
            self.wait_for_the_lock(free)

    def wait_for_the_lock(self, lock) -> None:
        ends = time.monotonic() + SECONDS_FOR_THE_LOCK
        while True:
            try:
                return fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.assertLess(time.monotonic(), ends)
                time.sleep(0.05)

    def test_the_bot_is_copied_into_the_configured_pufferpanel_folder(self):
        result, ssh_log = self.deploy(ARTY_DISCORD_ID="abc123", PUFFER_DIR="/srv/puffer/servers")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sha256sum '/srv/puffer/servers/abc123/arty_discord.py'", ssh_log)

    def test_every_bot_gets_the_shared_module_and_its_own_parts_only(self):
        parts = {"DISCORD": {"arty_bot.py", "arty_discord.py"}, "TELEGRAM": {"arty_bot.py", "arty_telegram.py"},
                 "WHATSAPP": {"arty_bot.py", "arty_whatsapp.py", "whatsapp_helper.py", "whatsapp_linking.py", "whatsapp_routes.py", "whatsapp_setup.py", "linked_route.py",
                              *(f"linked_helper/{name}" for name in ("account.go", "connection.go", "frames.go", "go.mod", "go.sum", "linking.go",
                                                                     "main.go", "messages.go", "service.go"))}}
        for bot, files in parts.items():
            with self.subTest(bot=bot):
                result, ssh_log = self.deploy(**{f"ARTY_{bot}_ID": "abc123"}, PUFFER_DIR="/srv/puffer/servers")
                self.assertEqual(result.returncode, 0, result.stderr)
                owned = re.findall(r"chown 100000:100000 '/srv/puffer/servers/abc123/([^']+)'", ssh_log)
                self.assertEqual((set(owned), len(owned)), (files, len(files)))
                self.assertEqual("install -d -o 100000 -g 100000 '/srv/puffer/servers/abc123/linked_helper'" in ssh_log, bot == "WHATSAPP")
                self.assertEqual(ssh_log.count("docker ps"), 1)

    def bots_folder(self) -> Path:
        servers = tempfile.TemporaryDirectory(prefix="arty-deploy-host-")
        self.addCleanup(servers.cleanup)
        folder = Path(servers.name) / "abc123"
        (folder / "linked_helper").mkdir(parents=True)
        return folder

    def deploy_whatsapp(self, folder: Path, scp: str = HOST_SCP) -> list[str]:
        result, _ = self.deploy(HOST_SSH, scp, ARTY_WHATSAPP_ID=folder.name, PUFFER_DIR=str(folder.parent), PUFFER_UID=str(os.getuid()))
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in LINKED_ROUTE_FILES:
            self.assertEqual((folder / name).read_bytes(), (WHATSAPP / name).read_bytes(), name)
        return [line for line in result.stdout.splitlines() if "kept" in line]

    def test_a_file_the_owner_wrote_is_kept_beside_the_one_of_the_linked_route(self):
        folder = self.bots_folder()
        for name in LINKED_ROUTE_FILES:
            (folder / name).write_text(f"my own {name}\n")
        told = self.deploy_whatsapp(folder)
        self.assertEqual(len(told), len(LINKED_ROUTE_FILES))
        for name in LINKED_ROUTE_FILES:
            self.assertEqual((folder / f"{name}.own-1").read_text(), f"my own {name}\n")
            self.assertEqual(len([line for line in told if f"{folder / name}.own-1" in line]), 1)

    def test_every_own_file_gets_a_number_of_its_own(self):
        folder = self.bots_folder()
        live = folder / "linked_route.py"
        for number in (1, 2):
            live.write_text(f"my own {number}\n")
            self.assertEqual(len(self.deploy_whatsapp(folder)), 1)
        live.write_bytes((WHATSAPP / "linked_route.py").read_bytes() + b"my_change = 1\n")
        self.assertEqual(len(self.deploy_whatsapp(folder)), 1)
        kept = [(folder / f"linked_route.py.own-{number}").read_text() for number in (1, 2, 3)]
        self.assertEqual(kept[:2], ["my own 1\n", "my own 2\n"])
        self.assertIn("my_change = 1", kept[2])

    def test_an_own_file_behind_a_link_is_left_as_it_is(self):
        folder = self.bots_folder()
        mine = folder / "mine.py"
        mine.write_text("my own\n")
        (folder / "linked_route.py").symlink_to(mine)
        self.assertEqual(len(self.deploy_whatsapp(folder)), 1)
        self.assertEqual((mine.read_text(), (folder / "linked_route.py.own-1").resolve()), ("my own\n", mine.resolve()))

    def test_a_link_that_leads_nowhere_is_kept_and_so_is_a_folder_that_can_not_be_read_as_a_file(self):
        folder = self.bots_folder()
        (folder / "linked_route.py").symlink_to(folder / "gone.py")
        (folder / "whatsapp_helper.py").mkdir()
        self.assertEqual(len(self.deploy_whatsapp(folder)), 2)
        self.assertEqual((folder / "linked_route.py.own-1").readlink(), folder / "gone.py")
        self.assertTrue((folder / "whatsapp_helper.py.own-1").is_dir())
        self.assertFalse((folder / "gone.py").exists())

    def test_a_number_taken_by_a_link_that_leads_nowhere_is_not_used_again(self):
        folder = self.bots_folder()
        (folder / "linked_route.py").write_text("my own\n")
        (folder / "linked_route.py.own-1").symlink_to(folder / "gone.py")
        self.assertEqual(len(self.deploy_whatsapp(folder)), 1)
        self.assertEqual((folder / "linked_route.py.own-1").readlink(), folder / "gone.py")
        self.assertEqual((folder / "linked_route.py.own-2").read_text(), "my own\n")

    def test_only_a_whole_line_of_the_list_says_that_a_file_came_from_a_deploy_and_each_is_listed_once(self):
        folder = self.bots_folder()
        put_there, mine = folder / ".arty-files.sha256", b"my own\n"
        put_there.write_text(f"{hashlib.sha256(mine).hexdigest()} not from here\n")
        (folder / "linked_route.py").write_bytes(mine)
        self.assertEqual(len(self.deploy_whatsapp(folder)), 1)
        (folder / "linked_route.py").unlink()
        self.assertEqual(self.deploy_whatsapp(folder), [])
        listed = put_there.read_text().splitlines()
        self.assertEqual(len(listed), len(LINKED_ROUTE_FILES) + 1)
        self.assertEqual(len(set(listed)), len(listed))

    def test_a_list_that_is_a_link_is_not_followed(self):
        folder = self.bots_folder()
        elsewhere, older = folder.parent / "elsewhere", b"my own\n"
        elsewhere.write_text(hashlib.sha256(older).hexdigest() + "\n")
        before = elsewhere.read_text()
        (folder / ".arty-files.sha256").symlink_to(elsewhere)
        (folder / "linked_route.py").write_bytes(older)
        self.assertEqual(len(self.deploy_whatsapp(folder)), 1)
        self.assertEqual(elsewhere.read_text(), before)
        self.assertEqual(len((folder / ".arty-files.sha256").read_text().splitlines()), len(LINKED_ROUTE_FILES))
        self.assertFalse((folder / ".arty-files.sha256").is_symlink())

    def test_a_file_an_earlier_deploy_put_there_is_replaced_without_a_copy(self):
        folder = self.bots_folder()
        self.assertEqual(self.deploy_whatsapp(folder), [])
        self.assertEqual(self.deploy_whatsapp(folder), [])
        older = b"an older version\n"
        for name in LINKED_ROUTE_FILES:
            (folder / name).write_bytes(older)
        with (folder / ".arty-files.sha256").open("a") as put_there:
            put_there.write(hashlib.sha256(older).hexdigest() + "\n")
        self.assertEqual(self.deploy_whatsapp(folder), [])
        self.assertEqual([path for path in folder.rglob("*.own-*")], [])


STDIN_KEEPING_SSH = """#!/bin/bash
case "$*" in
  *arty-deploy.lock*) echo "${LOCK_SAYS-free}"; exec cat > /dev/null ;;
esac
count=$(ls "$LOG_DIR" | grep -c '^stdin' || true)
printf '%s\\n' "$*" >> "$LOG_DIR/ssh.log"
printf '%s\\n' "$*" > "$LOG_DIR/command$count"
case "$*" in
  *"python3 -I -"*) echo 0 ;;
  *"mktemp -d"*) echo /tmp/tmp.Fake5678 ;;
  *mktemp*) echo /tmp/tmp.Fake1234.tgz ;;
esac
cat > "$LOG_DIR/stdin$count"
exit 0
"""
OWN_APPS = {"DRIVE_ADDRESS": "https://drive.example.org", "CALENDAR_ADDRESS": "https://calendar.example.org",
            "STARFIRE_ADDRESS": "https://starfire.example.org"}
OWN_APPS_WRITTEN = {"drive": "https://drive.example.org", "calendar": "https://calendar.example.org",
                    "starfire": "https://starfire.example.org"}


@unittest.skipUnless((ROOT / "desktop_known_hosts").is_file(), "needs the pinned desktop key file deploy.sh checks for")
class OwnAppAddresses(unittest.TestCase):
    def setUp(self):
        self.logs = Path(tempfile.mkdtemp(prefix="arty-deploy-test-"))
        fake_bin = self.logs / "bin"
        fake_bin.mkdir()
        for name, body in (("ssh", STDIN_KEEPING_SSH), ("scp", FAKE_SCP)):
            (fake_bin / name).write_text(body)
            (fake_bin / name).chmod(0o755)
        env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}", "LOG_DIR": str(self.logs),
               "ARTY_HOSTS_FILE": "/dev/null", "DESKTOP_ADDRESS": "192.0.2.9", "ARTY_DISCORD_ID": "",
               "ARTY_TELEGRAM_ID": "", **OWN_APPS}
        self.run_result = subprocess.run([str(ROOT / "deploy.sh")], env=env, capture_output=True, text=True, timeout=120)

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.logs)], check=False)

    def desktop_write(self) -> tuple[str, dict]:
        for command in sorted(self.logs.glob("command*")):
            if "own-apps.json" in command.read_text():
                stdin = self.logs / command.name.replace("command", "stdin")
                return command.read_text(), json.loads(stdin.read_text())
        self.fail("own-apps.json was never written on the desktop")

    def test_the_desktop_list_is_root_owned_outside_the_desktop_user_s_folders(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        command, written = self.desktop_write()
        self.assertEqual(written, OWN_APPS_WRITTEN)
        self.assertIn("sudo install -d -o root -g root -m 755 /etc/arty", command)
        self.assertIn("sudo chown root:root /etc/arty/own-apps.json.new", command)
        self.assertIn("sudo mv /etc/arty/own-apps.json.new /etc/arty/own-apps.json", command)
        self.assertNotIn("cat > ~/.local/browser-agent/own-apps.json", command)

    def test_the_brain_gets_the_same_list_so_its_cards_treat_those_hosts_as_sensitive(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        with tarfile.open(self.logs / "copy0") as bundle:
            listed = json.loads(bundle.extractfile("own-apps.json").read())
        self.assertEqual(listed, OWN_APPS_WRITTEN)
        self.assertIn("install -m 644 deploy/own-apps.json /srv/ai/brain/own-apps.json", (ROOT / "deploy.sh").read_text())

    def test_the_sign_in_launchers_are_installed_root_owned_outside_the_desktop_user_s_folders(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        copied = (self.logs / "scp.log").read_text()
        self.assertNotIn(".local/bin/sign-in-", copied)
        self.assertNotIn(".local/share/applications/sign-in-", copied)
        self.assertIn("192.0.2.9:/tmp/tmp.Fake5678/", copied)
        installed = next(stdin.read_text() for stdin in sorted(self.logs.glob("stdin*"))
                         if "/usr/local/bin/$launcher" in stdin.read_text())
        self.assertIn('sudo install -o root -g root -m 755 "$upload/$launcher" /usr/local/bin/$launcher', installed)
        self.assertIn("sudo install -o root -g root -m 644 \"$upload/$launcher.desktop\" "
                      "/usr/local/share/applications/$launcher.desktop", installed)
        self.assertIn("rm -f ~/.local/bin/$launcher ~/.local/share/applications/$launcher.desktop", installed)
        script = (ROOT / "deploy.sh").read_text()
        self.assertIn("for launcher in sign-in-browser sign-in-google sign-in-apps", script)
        self.assertIn("sudo install -o root -g root -m 755 /usr/local/share/applications/$launcher.desktop "
                      "~/Desktop/$launcher.desktop", script)
        self.assertIn('if [ "$installed_sums" != "$(printf \'%s\' "$sums" | base64 -d)" ]; then', installed)
        self.assertIn("sudo rm -f /usr/local/bin/$launcher /usr/local/share/applications/$launcher.desktop", installed)
        self.assertIn("sha256sum < /usr/local/bin/doc2text", (self.logs / "ssh.log").read_text())
        for launcher in ("sign-in-browser", "sign-in-google", "sign-in-apps"):
            self.assertIn(f"Exec=/usr/local/bin/{launcher}\n", (ROOT / "arty-pc" / f"{launcher}.desktop").read_text())

    def test_the_desktop_agent_gets_the_shared_address_check(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        self.assertIn("192.0.2.9:.local/browser-agent/web_host.py", (self.logs / "scp.log").read_text())
        self.assertIn("192.0.2.9:.local/browser-agent/page_sight.py", (self.logs / "scp.log").read_text())

    def test_the_desktop_agent_gets_the_website_grader(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        for name in ("site_check.py", "site_measures.py", "site_gate.py", "site_window.py", "public_proxy.py"):
            self.assertIn(f"192.0.2.9:.local/browser-agent/{name}", (self.logs / "scp.log").read_text())

    def test_the_browser_folder_is_made_before_anything_is_copied_there_and_set_up_at_the_end(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        commands = (self.logs / "ssh.log").read_text()
        self.assertIn("mkdir -m 700 ~/.local/browser-agent", commands)
        self.assertIn("sh ~/.local/browser-agent/setup-browser", commands)
        script = (ROOT / "deploy.sh").read_text()
        self.assertLess(script.index("mkdir -m 700 ~/.local/browser-agent"), script.index("arty-pc/page_sight.py"))
        self.assertLess(script.index("/etc/arty/own-apps.json"), script.index("sh ~/.local/browser-agent/setup-browser"))
        self.assertIn("arty-pc/setup-browser arty-pc/requirements-browser.txt arty-pc/arty-browser.service", script)

    def test_the_cookie_check_asks_about_every_own_app_host(self):
        self.assertEqual(self.run_result.returncode, 0, self.run_result.stderr)
        ssh_log = (self.logs / "ssh.log").read_text()
        self.assertIn("python3 -I - drive.example.org calendar.example.org starfire.example.org", ssh_log)


@unittest.skipUnless((ROOT / "desktop_known_hosts").is_file(), "needs the pinned desktop key file deploy.sh checks for")
class OwnAppCookieGate(unittest.TestCase):
    def deploy(self, ssh: str = FAKE_SSH, **settings) -> tuple[subprocess.CompletedProcess, Path]:
        logs = Path(tempfile.mkdtemp(prefix="arty-deploy-test-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(logs)], check=False)
        fake_bin = logs / "bin"
        fake_bin.mkdir()
        for name, body in (("ssh", ssh), ("scp", FAKE_SCP)):
            (fake_bin / name).write_text(body)
            (fake_bin / name).chmod(0o755)
        env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}", "LOG_DIR": str(logs),
               "ARTY_HOSTS_FILE": "/dev/null", "DESKTOP_ADDRESS": "192.0.2.9", "ARTY_DISCORD_ID": "",
               "ARTY_TELEGRAM_ID": "", **OWN_APPS, **settings}
        return subprocess.run([str(ROOT / "deploy.sh")], env=env, capture_output=True, text=True, timeout=120), logs

    def test_own_app_cookies_in_artys_browser_stop_the_deploy_before_anything_is_copied(self):
        result, logs = self.deploy(COOKIE_ROWS="3")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("3 cookie rows for an own app", result.stderr)
        self.assertFalse((logs / "scp.log").exists())
        self.assertEqual((logs / "ssh.log").read_text().count("\n"), 1)

    def test_a_count_that_fails_stops_the_deploy(self):
        result, logs = self.deploy(COOKIE_EXIT="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("couldn't count the own app cookies", result.stderr)
        self.assertFalse((logs / "scp.log").exists())

    def test_a_count_that_is_not_a_number_stops_the_deploy(self):
        result, logs = self.deploy(COOKIE_ROWS="")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((logs / "scp.log").exists())

    def test_a_clean_profile_lets_the_deploy_go_on(self):
        result, logs = self.deploy(COOKIE_ROWS="0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((logs / "scp.log").exists())


MORE_OWN_APPS = "https://home.example https://192.0.2.16:8451"
MORE_OWN_APPS_WRITTEN = {**OWN_APPS_WRITTEN, "private_host_1": "https://home.example",
                         "private_host_2": "https://192.0.2.16:8451"}


@unittest.skipUnless((ROOT / "desktop_known_hosts").is_file(), "needs the pinned desktop key file deploy.sh checks for")
class MoreOwnAppAddresses(unittest.TestCase):
    def deploy(self, **settings) -> tuple[subprocess.CompletedProcess, Path]:
        return OwnAppCookieGate.deploy(self, STDIN_KEEPING_SSH, **settings)

    def desktop_list(self, logs: Path) -> dict:
        for command in sorted(logs.glob("command*")):
            if "own-apps.json" in command.read_text():
                return json.loads((logs / command.name.replace("command", "stdin")).read_text())
        self.fail("own-apps.json was never written on the desktop")

    def brain_list(self, logs: Path) -> dict:
        with tarfile.open(logs / "copy0") as bundle:
            return json.loads(bundle.extractfile("own-apps.json").read())

    def test_the_brain_and_the_desktop_get_every_extra_address(self):
        result, logs = self.deploy(OWN_APP_ADDRESSES=MORE_OWN_APPS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.brain_list(logs), MORE_OWN_APPS_WRITTEN)
        self.assertEqual(self.desktop_list(logs), MORE_OWN_APPS_WRITTEN)

    def test_the_cookie_check_asks_about_the_extra_hosts_too(self):
        result, logs = self.deploy(OWN_APP_ADDRESSES=MORE_OWN_APPS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("python3 -I - drive.example.org calendar.example.org starfire.example.org home.example 192.0.2.16",
                      (logs / "ssh.log").read_text())

    def test_without_extra_addresses_the_list_is_unchanged(self):
        result, logs = self.deploy(OWN_APP_ADDRESSES="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.brain_list(logs), OWN_APPS_WRITTEN)

    def test_an_extra_address_that_is_not_a_plain_origin_stops_the_deploy(self):
        for address in ("https://home.example/path", "http://home.example", "home.example", "https://home.example\\x",
                        "https://home.example\"", "*"):
            with self.subTest(address=address):
                result, logs = self.deploy(OWN_APP_ADDRESSES=address)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("OWN_APP_ADDRESSES must be https://<host>", result.stderr)
                self.assertFalse((logs / "scp.log").exists())

    def test_an_extra_address_that_is_not_a_whole_dotted_host_stops_the_deploy(self):
        for address in ("https://.home.example", "https://home..example", "https://example", "https://home.example.",
                        "https://.home.example:8451"):
            with self.subTest(address=address):
                result, logs = self.deploy(OWN_APP_ADDRESSES=f"https://notes.example.org {address}")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("OWN_APP_ADDRESSES must name a whole host with a dot", result.stderr)
                self.assertFalse((logs / "scp.log").exists())

    def test_the_drive_calendar_starfire_and_site_addresses_may_still_be_a_short_lan_name(self):
        for setting, address in (("DRIVE_ADDRESS", "https://nas"), ("STARFIRE_ADDRESS", "https://starfire:8443"),
                                 ("CALENDAR_ADDRESS", "https://localhost:8451"), ("ARTY_SITE_ADDRESS", "https://arty")):
            with self.subTest(setting=setting):
                result, logs = self.deploy(**{setting: address})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue((logs / "scp.log").exists())


ARTYBOX_CHARACTER_BYTES = b"glTF fake character"
ARTYBOX_LIMIT_BYTES = 64 * 1024 * 1024
ARTYBOX_FOLDER_LIMIT_BYTES = 256 * 1024 * 1024
ARTYBOX_FOLDER_TOTAL_BYTES = 4 * 1024 * 1024 * 1024
ARTYBOX_PINS = ROOT / "apps" / "artybox" / "default-avatars.sha256"


def pinned_paths() -> dict[str, str]:
    return {line.split()[1]: line.split()[0] for line in ARTYBOX_PINS.read_text().splitlines() if line.strip()}


@unittest.skipUnless((ROOT / "desktop_known_hosts").is_file(), "needs the pinned desktop key file deploy.sh checks for")
class ArtyboxShipping(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="arty-deploy-artybox-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.folder)], check=False)
        self.site = self.folder / "site"
        (self.site / "assets").mkdir(parents=True)
        (self.site / "index.html").write_text("<!doctype html>")
        (self.site / "assets" / "index.js").write_text("export {};")
        self.character = self.folder / "Character.vrm"
        self.character.write_bytes(ARTYBOX_CHARACTER_BYTES)

    def deploy(self, **settings) -> tuple[subprocess.CompletedProcess, Path]:
        return OwnAppCookieGate.deploy(self, STDIN_KEEPING_SSH, **{"ARTYBOX_SITE_DIR": str(self.site), **settings})

    def members(self, logs: Path) -> list[str]:
        with tarfile.open(logs / "copy0") as bundle:
            return bundle.getnames()

    def remote_script(self, logs: Path) -> str:
        return next(stdin.read_text() for stdin in sorted(logs.glob("stdin*")) if "pct push" in stdin.read_text())

    def test_a_built_site_is_shipped_and_swapped_in_beside_the_start_page(self):
        result, logs = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue({"artybox-site/index.html", "artybox-site/assets/index.js"} <= set(self.members(logs)))
        remote = self.remote_script(logs)
        self.assertIn('cp -r deploy/artybox-site "$artybox/site.new"', remote)
        self.assertIn('mv "$artybox/site.new" "$artybox/site"', remote)

    def test_without_a_built_site_the_server_copy_is_left_alone(self):
        result, logs = self.deploy(ARTYBOX_SITE_DIR=str(self.folder / "not-built"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ArtyBox is not built", result.stdout)
        self.assertFalse([name for name in self.members(logs) if name.startswith("artybox-")])

    def test_a_site_holding_a_character_a_config_or_a_link_stops_the_deploy_before_anything_is_copied(self):
        for name in ("model.vrm", "MODEL.VRM", "idle.vrma", "config.local.json", "linked.js"):
            with self.subTest(name=name):
                planted = self.site / "assets" / name
                if name == "linked.js":
                    planted.symlink_to(self.character)
                else:
                    planted.write_text("x")
                result, logs = self.deploy()
                planted.unlink()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("would serve without a key", result.stderr)
                self.assertFalse((logs / "scp.log").exists())

    def test_a_site_without_an_index_stops_the_deploy(self):
        (self.site / "index.html").unlink()
        result, logs = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("has no index.html", result.stderr)
        self.assertFalse((logs / "scp.log").exists())

    def test_the_character_is_shipped_outside_the_site_and_kept_from_other_accounts(self):
        result, logs = self.deploy(ARTYBOX_VRM_FILE=str(self.character))
        self.assertEqual(result.returncode, 0, result.stderr)
        with tarfile.open(logs / "copy0") as bundle:
            self.assertEqual(bundle.extractfile("artybox-character.vrm").read(), ARTYBOX_CHARACTER_BYTES)
            self.assertFalse([name for name in bundle.getnames() if name.startswith("artybox-site/") and name.lower().endswith(".vrm")])
        remote = self.remote_script(logs)
        self.assertIn('install -d -m "$private_folder_mode" -o root -g "$private_group" /srv/ai/artybox', remote)
        self.assertIn('install -m "$private_file_mode" -o root -g "$private_group" deploy/artybox-character.vrm /srv/ai/artybox/character.vrm', remote)
        self.assertIn("Environment=ARTYBOX_VRM_FILE=/srv/ai/artybox/character.vrm", remote)
        self.assertLess(remote.index("brain.service.d/artybox.conf"), remote.index("systemctl daemon-reload"))
        self.assertLess(remote.index("brain.service.d/artybox.conf"), remote.index("rm -rf deploy\n"))

    def test_without_a_character_setting_none_is_shipped(self):
        result, logs = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("artybox-character.vrm", self.members(logs))

    def test_a_character_setting_that_is_not_one_plain_vrm_under_the_limit_stops_the_deploy(self):
        other = self.folder / "character.glb"
        other.write_bytes(ARTYBOX_CHARACTER_BYTES)
        linked = self.folder / "linked.vrm"
        linked.symlink_to(self.character)
        too_big = self.folder / "huge.vrm"
        with too_big.open("wb") as handle:
            handle.truncate(ARTYBOX_LIMIT_BYTES + 1)
        for path, said in ((other, "must name a .vrm file"), (self.folder / "missing.vrm", "is not a plain file"),
                           (linked, "is not a plain file"), (too_big, "is over 64 MB")):
            with self.subTest(path=path.name):
                result, logs = self.deploy(ARTYBOX_VRM_FILE=str(path))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(said, result.stderr)
                self.assertFalse((logs / "scp.log").exists())


    def plant_pinned_default(self, path: str, data: bytes) -> None:
        target = self.site / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def test_a_pinned_default_with_its_pinned_bytes_is_shipped(self):
        path = "avatars/default.vrm"
        self.plant_pinned_default(path, b"the real default")
        result, logs = self.deploy(ARTYBOX_PINS_FILE=str(self.pins_for({path: b"the real default"})))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"artybox-site/{path}", self.members(logs))

    def pins_for(self, files: dict[str, bytes]) -> Path:
        pins = self.folder / "pins.sha256"
        pins.write_text("".join(f"{hashlib.sha256(data).hexdigest()}  {path}\n" for path, data in files.items()))
        return pins

    def test_the_repo_pins_name_the_two_bundled_defaults_and_the_starter_animations(self):
        characters = sorted(path for path in pinned_paths() if not path.startswith("animations/"))
        animations = [path for path in pinned_paths() if path not in characters]
        self.assertEqual(characters, ["avatars/default.vrm", "avatars/placeholder.vrm"])
        self.assertEqual(len(animations), 15)
        self.assertTrue(all(re.fullmatch(r"animations/[a-z-]+\.vrma", path) for path in animations), animations)
        for digest in pinned_paths().values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_a_pinned_path_holding_other_bytes_stops_the_deploy(self):
        path = "avatars/default.vrm"
        self.plant_pinned_default(path, b"someone else's character")
        result, logs = self.deploy(ARTYBOX_PINS_FILE=str(self.pins_for({path: b"the real default"})))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("would serve without a key", result.stderr)
        self.assertFalse((logs / "scp.log").exists())

    def test_pinned_bytes_at_another_path_stop_the_deploy(self):
        self.plant_pinned_default("characters/default.vrm", b"the real default")
        result, logs = self.deploy(ARTYBOX_PINS_FILE=str(self.pins_for({"avatars/default.vrm": b"the real default"})))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("would serve without a key", result.stderr)
        self.assertFalse((logs / "scp.log").exists())

    def characters_folder(self, name: str = "characters") -> Path:
        folder = self.folder / name
        folder.mkdir()
        (folder / "First Look.vrm").write_bytes(b"glTF first")
        (folder / "second-look.VRM").write_bytes(b"glTF second")
        (folder / ".hidden.vrm").write_bytes(b"glTF hidden")
        (folder / "notes.json").write_text("{}")
        (folder / "previews").mkdir()
        (folder / "previews" / "nested.vrm").write_bytes(b"glTF nested")
        return folder

    def test_a_characters_folder_ships_only_its_own_plain_vrm_files(self):
        result, logs = self.deploy(ARTYBOX_VRM_DIR=str(self.characters_folder()))
        self.assertEqual(result.returncode, 0, result.stderr)
        shipped = sorted(name for name in self.members(logs) if name.startswith("artybox-characters/"))
        self.assertEqual(shipped, ["artybox-characters/First Look.vrm", "artybox-characters/second-look.VRM"])
        remote = self.remote_script(logs)
        self.assertIn('install -d -m "$private_folder_mode" -o root -g "$private_group" /srv/ai/artybox/characters.new', remote)
        self.assertIn("Environment=ARTYBOX_VRM_DIR=/srv/ai/artybox/characters", remote)
        self.assertIn("brain.service.d/artybox-characters.conf", remote)
        self.assertLess(remote.index("brain.service.d/artybox-characters.conf"), remote.index("systemctl daemon-reload"))

    def test_a_characters_folder_ships_its_wardrobe_manifest_and_installs_it(self):
        folder = self.characters_folder()
        (folder / "artybox-addons.json").write_text('{"format": "artybox-addons", "version": 2}')
        result, logs = self.deploy(ARTYBOX_VRM_DIR=str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("artybox-characters/artybox-addons.json", self.members(logs))
        remote = self.remote_script(logs)
        self.assertIn("deploy/artybox-characters/artybox-addons.json /srv/ai/artybox/characters.new/", remote)

    def wardrobe_folder(self) -> Path:
        folder = self.characters_folder("wardrobe")
        (folder / "Red-Hat.glb").write_bytes(b"glTF hat")
        (folder / "big_wave.VRMA").write_bytes(b"glTF wave")
        (folder / ".draft.glb").write_bytes(b"glTF hidden")
        (folder / "receipt.pdf").write_bytes(b"a receipt")
        (folder / "source.blend").write_bytes(b"a source")
        (folder / "previews" / "nested.glb").write_bytes(b"glTF nested")
        return folder

    def test_wardrobe_items_and_animations_are_shipped_and_nothing_else_beside_them(self):
        result, logs = self.deploy(ARTYBOX_VRM_DIR=str(self.wardrobe_folder()))
        self.assertEqual(result.returncode, 0, result.stderr)
        shipped = sorted(name for name in self.members(logs) if name.startswith("artybox-characters/"))
        self.assertEqual(shipped, [f"artybox-characters/{name}" for name in ("First Look.vrm", "Red-Hat.glb", "big_wave.VRMA", "second-look.VRM")])
        self.assertIn("2 characters and 2 wardrobe items and animations go to /srv/ai/artybox/characters, in place of what is there\n", result.stdout)

    def test_the_server_installs_every_shipped_character_item_and_animation(self):
        result, logs = self.deploy(ARTYBOX_VRM_DIR=str(self.wardrobe_folder()))
        self.assertEqual(result.returncode, 0, result.stderr)
        step = next(line.strip() for line in self.remote_script(logs).splitlines() if line.strip().startswith("find deploy/artybox-characters"))
        unpacked, installed = self.folder / "unpacked", self.folder / "installed"
        installed.mkdir()
        with tarfile.open(logs / "copy0") as bundle:
            bundle.extractall(unpacked / "deploy", [name for name in bundle.getmembers() if name.name.startswith("artybox-characters")], filter="data")
        step = step.replace('-o root -g "$private_group" ', "").replace("/srv/ai/artybox/characters.new", str(installed))
        run = subprocess.run(["bash", "-euc", f"private_file_mode=600\n{step}"], cwd=unpacked, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(sorted(path.name for path in installed.iterdir()), ["First Look.vrm", "Red-Hat.glb", "big_wave.VRMA", "second-look.VRM"])

    def test_an_item_that_is_a_link_or_has_an_odd_name_stops_the_deploy_and_a_big_one_is_left_out(self):
        for name, said in (("linked.glb", "not a plain file"), ("bad$(name).vrma", "may only use")):
            with self.subTest(name=name):
                planted = self.folder / f"for-{said[:3]}"
                planted.mkdir()
                (planted / "First.vrm").write_bytes(b"glTF first")
                if name == "linked.glb":
                    (planted / name).symlink_to(self.character)
                else:
                    (planted / name).write_bytes(b"glTF odd")
                result, logs = self.deploy(ARTYBOX_VRM_DIR=str(planted))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(said, result.stderr)
                self.assertFalse((logs / "scp.log").exists())
        folder = self.wardrobe_folder()
        with (folder / "huge.glb").open("wb") as handle:
            handle.truncate(ARTYBOX_FOLDER_LIMIT_BYTES + 1)
        result, logs = self.deploy(ARTYBOX_VRM_DIR=str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("huge.glb", result.stdout)
        self.assertNotIn("artybox-characters/huge.glb", self.members(logs))

    def test_items_never_stand_in_for_a_character_and_have_a_limit_of_their_own(self):
        only_items = self.folder / "only-items"
        only_items.mkdir()
        (only_items / "hat.glb").write_bytes(b"glTF hat")
        many = self.characters_folder("many")
        for number in range(201):
            (many / f"item {number}.glb").write_bytes(b"glTF")
        for folder, said in ((only_items, "holds no .vrm file"), (many, "more than 200 wardrobe items and animations")):
            with self.subTest(folder=folder.name):
                result, logs = self.deploy(ARTYBOX_VRM_DIR=str(folder))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(said, result.stderr)
                self.assertFalse((logs / "scp.log").exists())

    def test_a_wardrobe_manifest_that_is_not_a_small_plain_file_stops_the_deploy(self):
        linked = self.characters_folder("linked-manifest")
        (linked / "artybox-addons.json").symlink_to(self.character)
        big = self.characters_folder("big-manifest")
        with (big / "artybox-addons.json").open("wb") as handle:
            handle.truncate(1024 * 1024 + 1)
        for folder, said in ((linked, "artybox-addons.json is not a plain file"), (big, "artybox-addons.json is over 1 MB")):
            with self.subTest(said=said):
                result, logs = self.deploy(ARTYBOX_VRM_DIR=str(folder))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(said, result.stderr)
                self.assertFalse((logs / "scp.log").exists())

    def test_the_characters_install_stops_on_a_failed_copy_and_puts_the_old_folder_back(self):
        result, logs = self.deploy(ARTYBOX_VRM_DIR=str(self.characters_folder()))
        self.assertEqual(result.returncode, 0, result.stderr)
        remote = self.remote_script(logs)
        self.assertIn('-exec install -m "$private_file_mode" -o root -g "$private_group" -t /srv/ai/artybox/characters.new {} +', remote)
        self.assertNotIn('/srv/ai/artybox/characters.new/ \\;', remote)
        self.assertIn("mv /srv/ai/artybox/characters.new /srv/ai/artybox/characters || "
                      "{ [ ! -d /srv/ai/artybox/characters.old ] || mv /srv/ai/artybox/characters.old /srv/ai/artybox/characters; exit 1; }",
                      remote)

    def test_a_crashed_earlier_install_gets_its_old_characters_back_before_the_cleanup(self):
        result, logs = self.deploy(ARTYBOX_VRM_DIR=str(self.characters_folder()))
        self.assertEqual(result.returncode, 0, result.stderr)
        remote = self.remote_script(logs).splitlines()
        start = remote.index("if [ -d deploy/artybox-characters ]; then")
        cleanup = next(index for index, line in enumerate(remote) if line.strip().startswith("rm -rf /srv/ai/artybox/characters.new"))
        steps = "\n".join(line.strip() for line in remote[start + 1:cleanup + 1] if not line.strip().startswith("install "))
        server = Path(tempfile.mkdtemp(prefix="arty-artybox-server-"))
        (server / "characters.old").mkdir()
        (server / "characters.old" / "kept.vrm").write_bytes(b"glTF kept")
        (server / "characters.new").mkdir()
        run = subprocess.run(["bash", "-euc", steps.replace("/srv/ai/artybox", str(server))], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue((server / "characters" / "kept.vrm").is_file())
        self.assertEqual((server / "characters" / "kept.vrm").read_bytes(), b"glTF kept")
        self.assertFalse((server / "characters.old").exists())
        self.assertFalse((server / "characters.new").exists())

    def test_a_characters_folder_over_the_total_size_limit_stops_the_deploy(self):
        folder = self.characters_folder("too-much")
        for number in range(ARTYBOX_FOLDER_TOTAL_BYTES // ARTYBOX_FOLDER_LIMIT_BYTES + 1):
            with (folder / f"big {number}.vrm").open("wb") as handle:
                handle.truncate(ARTYBOX_FOLDER_LIMIT_BYTES)
        result, logs = self.deploy(ARTYBOX_VRM_DIR=str(folder))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("over the 4 GiB limit for all characters together", result.stderr)
        self.assertFalse((logs / "scp.log").exists())

    def test_without_a_characters_folder_none_is_shipped(self):
        result, logs = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse([name for name in self.members(logs) if name.startswith("artybox-characters")])

    def test_a_character_over_the_limit_is_skipped_and_named_not_shipped(self):
        folder = self.characters_folder()
        with (folder / "huge.vrm").open("wb") as handle:
            handle.truncate(ARTYBOX_FOLDER_LIMIT_BYTES + 1)
        with (folder / "large.vrm").open("wb") as handle:
            handle.truncate(ARTYBOX_LIMIT_BYTES + 1)
        result, logs = self.deploy(ARTYBOX_VRM_DIR=str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("huge.vrm", result.stdout)
        self.assertIn("too big", result.stdout)
        self.assertNotIn("artybox-characters/huge.vrm", self.members(logs))
        self.assertIn("artybox-characters/large.vrm", self.members(logs))

    def test_a_characters_folder_that_is_not_safe_stops_the_deploy(self):
        linked_folder = self.folder / "linked-folder"
        linked_folder.symlink_to(self.characters_folder())
        with_link = self.folder / "with-link"
        with_link.mkdir()
        (with_link / "linked.vrm").symlink_to(self.character)
        odd_name = self.folder / "odd-name"
        odd_name.mkdir()
        (odd_name / "bad$(name).vrm").write_bytes(b"glTF odd")
        nothing = self.folder / "nothing"
        nothing.mkdir()
        (nothing / "readme.txt").write_text("no characters")
        for folder, said in ((self.folder / "missing", "is not a plain folder"), (linked_folder, "is not a plain folder"),
                             (with_link, "not a plain file"), (odd_name, "may only use"), (nothing, "holds no .vrm file")):
            with self.subTest(folder=folder.name):
                result, logs = self.deploy(ARTYBOX_VRM_DIR=str(folder))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(said, result.stderr)
                self.assertFalse((logs / "scp.log").exists())


if __name__ == "__main__":
    unittest.main()
