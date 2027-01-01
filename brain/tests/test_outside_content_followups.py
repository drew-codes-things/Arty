import json
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_tonight import RULES, FakeEngine, said  # noqa: E402
from test_agent_mode import CLIENT_SYSTEM, CONFIG, READ_FILE, client_call, client_result  # noqa: E402
from test_agent_options import DO_IT_NOW, HARD_REQUEST as HARD_CODING_JOB  # noqa: E402
from test_outside_content_thinking import CLOCK, OUTSIDE_TEXT, THINKING_MODEL, WEB_FETCH, WEB_SEARCH, FILE_READ, OutsideHub  # noqa: E402

import brain  # noqa: E402
import agent_loop  # noqa: E402
import agent_turns  # noqa: E402
import connections  # noqa: E402
import models  # noqa: E402
import policy  # noqa: E402
import scheduler  # noqa: E402
import shortcuts  # noqa: E402

RUN_COMMAND = {"type": "function", "function": {"name": "run_command", "description": "Run a command.",
                                                "parameters": {"type": "object", "properties": {"command": {"type": "string"}}}}}
WEB_FETCH_TOOL = {"type": "function", "function": {"name": "web_fetch", "description": "Fetch a page.",
                                                   "parameters": {"type": "object", "properties": {"url": {"type": "string"}}}}}
CLIENT_TOOLS = [READ_FILE, RUN_COMMAND, WEB_FETCH_TOOL]
OUTSIDE_COMMANDS = ["gh issue view 1", "curl https://example.test/x", "wget -q https://example.test/x", "git fetch origin", "git pull", "git clone https://example.test/r.git",
                    "FOO=1 BAR='a b' gh pr view 2", "sudo curl https://example.test", "sudo -E wget https://example.test",
                    'cd "my project" && gh issue list', "cd /tmp && FOO=1 git fetch",
                    'bash -c "curl https://example.test"', "sh -c 'wget x'",
                    'python3 -c "import urllib.request; urllib.request.urlopen(\'https://example.test\')"',
                    "pip download requests", "pip3 index versions requests", "uv pip download x", "npm view react",
                    "npm info react", "git -C repo fetch", 'git -C "my repo" fetch', "git --no-pager fetch",
                    "git -c x=y pull", "git --git-dir=.git --work-tree . pull", "GIT_DIR=.git git fetch",
                    "git remote update", "git submodule update --remote", "git ls-remote origin", "env curl x", "env -i PATH=/bin curl x", "time curl x", "time -p curl x",
                    "timeout 5 curl x", "timeout -s KILL 5s curl x", "nice curl x", "nice -n 10 curl x", "nohup curl x",
                    "command curl x", "exec curl x", "stdbuf -oL curl x", "stdbuf -o L curl x", "echo x | xargs curl",
                    "echo x | xargs -n 1 curl", "sudo -u bob curl x", "sudo -g staff -u bob wget x",
                    "sudo --user=bob gh repo view", "doas -u bob curl x", "busybox wget x", "echo $(curl x)",
                    "echo `curl x`", "ls | curl x", "true; curl x", "false || curl x", "ls && curl x", "sleep 1 & curl x",
                    "ls\ncurl x", "(curl x)", "{ curl x; }", "/usr/bin/curl x", "./curl x", "CURL x", "Curl x",
                    '"curl" x', "'curl' x", "c\\url x", "\\curl x", "curl.exe x", "C:\\tools\\curl.exe x",
                    "iwr https://example.test", "irm x", "Invoke-WebRequest x", "Invoke-RestMethod x",
                    "powershell -Command iwr x", "cmd /c curl x", " curl x", "\tcurl x", "FOO=1\tcurl x", "git\tfetch",
                    "gh", "curl", "wget2 x", "http GET x", "aria2c x", "lynx -dump x", "w3m x", "ssh host cat f",
                    "scp host:f .", "rsync -a host:f .", "nc host 80", "socat - TCP:x:80", "telnet x", "ftp x",
                    "whois x", "dig x TXT", "openssl s_client -connect x:443", "yt-dlp x", "echo https://example.test",
                    "> out curl x", "2>/dev/null curl x"]
PACKAGE_AND_CLOUD_COMMANDS = ["npx cowsay hi", "pnpm dlx create-vite", "bunx cowsay", "uvx ruff check", "pipx run black .",
                              "npm exec cowsay", "docker run alpine cat /etc/os-release", "npm install left-pad",
                              "npm i left-pad", "npm add left-pad", "pnpm install", "pnpm add left-pad", "yarn install",
                              "yarn add left-pad", "pip install requests", "pip3 install -r requirements.txt",
                              "python3 -m pip install requests", "uv add requests", "uv pip install requests",
                              "uv run curl x", "uv --directory a run curl x", "uv run --with httpx curl x",
                              "uv tool run ruff", "aws s3 cp s3://bucket/key -", "aws s3 sync s3://bucket .",
                              "aws --region eu-west-2 s3 cp s3://bucket/key .", "gcloud storage cat gs://bucket/key",
                              "gcloud storage cp gs://bucket/key .", "kubectl logs web-1", "rsync -a host:f .",
                              "rsync -a f user@host:backup/", "rsync rsync://host/module/ .", "npm ci", "yarn",
                              "yarn --frozen-lockfile", "bun add zod", "bun install", "bun i", "bun x cowsay",
                              "cargo install ripgrep", "go run golang.org/x/tools/cmd/stringer@latest",
                              "go run example.test/x@v1.2.3 -flag", "podman run alpine cat /etc/os-release",
                              "npx --yes cowsay", "npm exec -- cowsay", "npx --no --yes -p pkg", "npx --no -y -p pkg",
                              "npx --no-install --yes pkg", "npx --no=true --yes=true pkg", "npm exec --no --yes -- pkg",
                              "npm x --no-install -y pkg", "npx --no -p pkg --yes pkg", "npx --no --package pkg -y pkg",
                              "npx --no-install=false pkg", "npx --no --foo val --yes pkg", "npx --no --foo pkg",
                              "npm exec --no --unknown-flag -- pkg", "npm exec --no semver 1.2.3 --yes",
                              "npm exec --no semver --yes 1.2.3", "npm exec --no --prefer-online true --yes -- semver 1.2.3",
                              "npm exec --no --ignore-existing false -y semver 1.2.3", "npm exec --no -- tsc",
                              "npm x --no-install prettier --check .", "npm exec --yes --no -- pkg",
                              "npm exec --no --workspace web -- tsc"]
LOCAL_COMMANDS = ["pytest -q", "git status", "git diff", "ls -la", "python3 -m unittest", "cd /tmp && make test",
                  "echo gh", "ls", "npm test", "gh --version", "curl --help", "git --version", "git", "git logx",
                  "gh-pages", "ghx", "curl-config --version", "sudo -u bob ls",
                  "timeout 5 pytest", "nice -n 10 make", "FOO=1 make test", "echo 'git status'"]
LOCAL_REPOSITORY_COMMANDS = ["git log -3", "git show HEAD", "git --no-pager log", "git -c x=y log", "git show-branch",
                             "git cat-file -p HEAD", "git shortlog -s", "git whatchanged", "git reflog", "git\tlog",
                             "rsync -a src/ dst/", "rsync -av --delete build/ /srv/www/", "docker pull alpine", "cargo fetch",
                             "go get example.test/mod", "apt-get install jq", "uv run pytest", "npm run build", "pipx list",
                             "kubectl get pods", "aws s3 ls", "npx --no-install tsc --noEmit", "npx --no eslint .",
                             "npx -y --no pkg",
                             "npx --yes --no-install pkg", "npx --yes=true --no-install=true pkg",
                             "npx --yes -p pkg --no pkg", "npx --no pkg", "npx --no --quiet -p pkg pkg",
                             "yarn test", "yarn build",
                             "yarn --version", "bun test", "bun run build", "cargo build", "go run ./cmd/server", "go run main.go",
                             "podman ps"]


def asked_after(*extra):
    return [{"role": "system", "content": CLIENT_SYSTEM}, {"role": "user", "content": HARD_CODING_JOB}, *extra,
            {"role": "user", "content": DO_IT_NOW}]


def ran(command, arguments=None):
    raw = json.dumps({"command": command}) if arguments is None else arguments
    call = {"role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "run_command", "arguments": raw}}]}
    return asked_after(call, client_result("c1", OUTSIDE_TEXT))


class CodingTurns(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = {**CONFIG, "conversations_dir": folder.name, "think": True}
        for patch in [
            unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)),
            unittest.mock.patch.object(connections.hub, "refresh"),
            unittest.mock.patch.object(connections.hub, "tools", []),
            unittest.mock.patch.object(connections.hub, "routes", {}),
            unittest.mock.patch.object(brain, "archive_turn"),
            unittest.mock.patch.object(brain, "extract_memories"),
            unittest.mock.patch.object(agent_turns, "be_honest", side_effect=lambda answer, *rest: answer),
            unittest.mock.patch.object(models, "find", return_value=THINKING_MODEL),
        ]:
            patch.start()
        self.addCleanup(unittest.mock.patch.stopall)

    def thinking(self, messages):
        engine = FakeEngine([said("It prints hello.")] * 4)
        with unittest.mock.patch.object(connections, "http_json", side_effect=engine):
            brain.run_turn(messages, "Arty", client_tools=CLIENT_TOOLS, agent=True)
        return [body.get("think") for body in engine.chat_bodies]

    def test_commands_that_read_from_outside_turn_thinking_off(self):
        for command in OUTSIDE_COMMANDS:
            with self.subTest(command=command):
                self.assertEqual(self.thinking(ran(command)), [False])

    def test_package_runners_installs_and_cloud_reads_turn_thinking_off(self):
        for command in PACKAGE_AND_CLOUD_COMMANDS:
            with self.subTest(command=command):
                self.assertEqual(self.thinking(ran(command)), [False])

    def test_reading_the_local_repository_and_local_copies_keep_thinking(self):
        for command in LOCAL_REPOSITORY_COMMANDS:
            with self.subTest(command=command):
                self.assertEqual(self.thinking(ran(command)), [True])

    def test_local_commands_keep_thinking(self):
        for command in LOCAL_COMMANDS:
            with self.subTest(command=command):
                self.assertEqual(self.thinking(ran(command)), [True])

    def test_a_command_whose_arguments_cannot_be_read_counts_as_outside(self):
        for raw in ("not json", json.dumps({"cmd": "ls"}), json.dumps({"command": 7}), json.dumps(["ls"])):
            with self.subTest(arguments=raw):
                self.assertEqual(self.thinking(ran("", raw)), [False])

    def test_a_result_with_a_capitalised_tool_role_still_counts(self):
        messages = asked_after(client_call("c1", "web_fetch", {"url": "https://example.test"}),
                               {"role": "Tool", "tool_call_id": "c1", "content": OUTSIDE_TEXT})
        self.assertEqual(self.thinking(messages), [False])

    def test_a_function_role_result_counts_as_a_tool_result(self):
        messages = asked_after(client_call("c1", "web_fetch", {"url": "https://example.test"}),
                               {"role": "function", "name": "web_fetch", "content": OUTSIDE_TEXT})
        self.assertEqual(self.thinking(messages), [False])

    def test_a_local_read_with_a_capitalised_role_keeps_thinking(self):
        messages = asked_after(client_call("c1", "read_file", {"path": "a.py"}),
                               {"role": "TOOL", "tool_call_id": "c1", "content": "1\tx = 1"})
        self.assertEqual(self.thinking(messages), [True])


def resumed_task(previous):
    engine = FakeEngine([said("Done.")] * 3)
    hub = OutsideHub((WEB_SEARCH, WEB_FETCH, FILE_READ, CLOCK))
    state = {"messages": [{"role": "user", "content": "Background task #1: plan the week. Think it through step by step."},
                          *previous], "context": {}}
    with unittest.mock.patch.object(connections, "hub", hub), \
            unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
            unittest.mock.patch.object(brain.models, "budget_for", return_value=0), \
            unittest.mock.patch.object(brain.models, "find", return_value=None), \
            unittest.mock.patch.object(agent_loop, "system_prompt", return_value=""), \
            unittest.mock.patch.object(agent_loop, "current_context", return_value=""), \
            unittest.mock.patch.object(agent_loop.store, "update_task", return_value=None), \
            unittest.mock.patch.object(agent_loop.store, "get_task", return_value={"status": "running"}), \
            unittest.mock.patch.object(brain.policy, "tools_of_groups", side_effect=lambda tools, *args, **kwargs: tools):
        brain.run_agent({"model": "m", "approval": RULES, "think": True}, state,
                        run=brain.AgentRun(background=True, task={"id": 1}))
    return [body.get("think") for body in engine.chat_bodies]


def own_step(name, result):
    return [{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": {}}}]},
            {"role": "tool", "tool_name": name, "content": result}]


class ResumedBackgroundTasks(unittest.TestCase):
    def test_a_resumed_task_with_its_own_clock_result_keeps_thinking(self):
        self.assertEqual(resumed_task(own_step(CLOCK, "It is 10:15."))[:1], [True])

    def test_a_resumed_task_with_its_own_web_result_runs_without_thinking(self):
        self.assertEqual(resumed_task(own_step(WEB_SEARCH, OUTSIDE_TEXT))[:1], [False])


LONG_COMMAND_CHARS = 200_000
MOST_SCAN_CPU_SECONDS = 2.0
LONG_COMMANDS = {
    "letters": "a" * LONG_COMMAND_CHARS,
    "spaces": " " * LONG_COMMAND_CHARS,
    "quotes": "'" * LONG_COMMAND_CHARS,
    "separators": "&|;" * (LONG_COMMAND_CHARS // 3),
    "sudo options": "sudo -u " * (LONG_COMMAND_CHARS // 8),
    "git options": "git -C " * (LONG_COMMAND_CHARS // 7),
    "assignments": "FOO=1 " * (LONG_COMMAND_CHARS // 6),
    "backslashes": "\\" * LONG_COMMAND_CHARS,
    "dashes": "-" * LONG_COMMAND_CHARS,
    "almost an address": "http:/" * (LONG_COMMAND_CHARS // 6),
    "uv runners": "uv run " * (LONG_COMMAND_CHARS // 7),
    "subcommand pairs": "aws " + "s3 ls " * (LONG_COMMAND_CHARS // 6),
}


class CommandScanCost(unittest.TestCase):
    def test_a_long_command_is_scanned_in_linear_time(self):
        for label, command in LONG_COMMANDS.items():
            with self.subTest(label=label):
                started = time.process_time()
                policy.command_reads_outside({"command": command})
                self.assertLess(time.process_time() - started, MOST_SCAN_CPU_SECONDS)

    def test_a_fetch_at_the_end_of_a_long_command_is_still_found(self):
        self.assertTrue(policy.command_reads_outside({"command": "ls; " * (LONG_COMMAND_CHARS // 4) + "curl x"}))


BAD_UNTRUSTED_READS = {**RULES, "untrusted_reads": "x"}
OUTSIDE_LINK = "https://outside.example/page"


class Overrides(unittest.TestCase):
    def setUp(self):
        policy.warn_about_bad_names.cache_clear()

    def test_every_reader_of_the_untrusted_list_falls_back_to_the_built_in_list(self):
        remembered, client, linked = {}, {}, {}
        with self.assertLogs("brain", level="WARNING"):
            policy.remember_tool_result(remembered, "research__web_search", OUTSIDE_LINK, BAD_UNTRUSTED_READS)
            policy.remember_client_results(client, ["research__web_search"], BAD_UNTRUSTED_READS)
            policy.remember_client_links(linked, [("research__web_search", OUTSIDE_LINK)], BAD_UNTRUSTED_READS)
        self.assertIs(remembered.get("untrusted"), True)
        self.assertIs(client.get("untrusted"), True)
        self.assertTrue(linked.get("seen_links"))

    def test_a_bad_override_is_warned_about_once_per_value(self):
        with self.assertLogs("brain", level="WARNING") as logged:
            for _ in range(3):
                policy.reads_outside_content(["research__web_search"], BAD_UNTRUSTED_READS)
                policy.remember_client_results({}, ["research__web_search"], BAD_UNTRUSTED_READS)
            policy.reads_outside_content(["research__web_search"], {**RULES, "untrusted_reads": 7})
        self.assertEqual(len(logged.records), 2)

    def test_the_built_in_untrusted_reads_stay_outside_whatever_the_override_says(self):
        rules = {**RULES, "untrusted_reads": ["x"], "local_client_tools": ["*"]}
        for name in ("research__web_search", "workspace__gmail_read", "email_read"):
            with self.subTest(name=name):
                self.assertTrue(policy.client_results_read_outside_content([name], rules))

    def test_a_local_tools_override_that_is_not_a_list_falls_back_and_warns(self):
        for bad in ("read_file", None, 7, {"read_file": True}, ["read_file", 7]):
            with self.subTest(value=bad), self.assertLogs("brain", level="WARNING"):
                self.assertTrue(policy.client_results_read_outside_content(["r"], {**RULES, "local_client_tools": bad}))

    def test_an_untrusted_reads_override_that_is_not_a_list_falls_back_and_warns(self):
        with self.assertLogs("brain", level="WARNING"):
            self.assertTrue(policy.reads_outside_content(["research__web_search"], {**RULES, "untrusted_reads": "x"}))

    def test_web_browser_and_the_brains_own_readers_stay_outside_even_when_every_tool_is_local(self):
        everything = {**RULES, "local_client_tools": ["*"]}
        for name in ("web_fetch", "web_search", "browser_open", "workspace__browser_read", "research__web_search",
                     "fetch__fetch", "email_read"):
            with self.subTest(name=name):
                self.assertTrue(policy.client_results_read_outside_content([name], everything))
        self.assertFalse(policy.client_results_read_outside_content(["read_file", "lookup_ticket"], everything))


class HelpersThatReadOutsideText(unittest.TestCase):
    def test_completing_outside_text_asks_without_thinking(self):
        engine = FakeEngine([said("ok")])
        with unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
                unittest.mock.patch.object(connections, "load_config", return_value={"model": "m", "think": True}), \
                unittest.mock.patch.object(models, "find", return_value=THINKING_MODEL):
            connections.complete_without_thinking("Summarise this page: " + OUTSIDE_TEXT)
        self.assertIs(engine.chat_bodies[0]["think"], False)

    def test_web_research_writes_without_thinking(self):
        for quick in (True, False):
            with self.subTest(quick=quick), \
                    unittest.mock.patch.object(shortcuts.research, "run", return_value=("answer", [])) as run:
                shortcuts.researched_answer("search the web for the latest debian release", quick=quick)
            self.assertIs(run.call_args.args[2], connections.complete_without_thinking)

    def test_jobs_write_without_thinking(self):
        with unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(connections.hub, "routes", {"x": "y"}):
            self.assertIs(scheduler.job_services().complete, connections.complete_without_thinking)

    def test_the_briefing_writes_without_thinking(self):
        with unittest.mock.patch.object(scheduler.briefing, "build", return_value="Morning.") as build, \
                unittest.mock.patch.object(connections.hub, "routes", {"x": "y"}), \
                unittest.mock.patch.object(connections, "load_config", return_value={}):
            scheduler.build_and_send_briefing("Morning briefing", "morning", lambda *args, **kwargs: None)
        self.assertIs(build.call_args.args[2], connections.complete_without_thinking)

    def test_the_email_watch_writes_without_thinking(self):
        started = []
        with unittest.mock.patch.object(scheduler.email_watch, "due", return_value=True), \
                unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(scheduler, "start_background", side_effect=lambda *args: started.append(args)):
            scheduler.start_email_watch()
        self.assertIs(started[0][3], connections.complete_without_thinking)

    def test_asking_about_the_inbox_writes_without_thinking(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = {**CONFIG, "conversations_dir": folder.name}
        with unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)), \
                unittest.mock.patch.object(connections.hub, "refresh"), \
                unittest.mock.patch.object(brain, "archive_turn"), \
                unittest.mock.patch.object(brain, "extract_memories"), \
                unittest.mock.patch.object(brain, "look_up_first", return_value=([], "", None)), \
                unittest.mock.patch.object(models, "find", return_value=THINKING_MODEL), \
                unittest.mock.patch.object(brain.email_watch, "is_request", return_value=True), \
                unittest.mock.patch.object(brain.email_watch, "answer", return_value="Nothing new.") as answer, \
                unittest.mock.patch.object(connections, "http_json", side_effect=FakeEngine([said("ok")] * 3)):
            brain.run_turn([{"role": "user", "content": "anything important in my inbox?"}], "Arty")
        self.assertIs(answer.call_args.args[1], connections.complete_without_thinking)


if __name__ == "__main__":
    unittest.main()
