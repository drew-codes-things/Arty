import html
import json
import os
import re
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

import chat_engine  # noqa: E402
import extras_engine  # noqa: E402
import first_run  # noqa: E402
import home_engine  # noqa: E402
import online_models  # noqa: E402
import settings_file  # noqa: E402
import setup_settings  # noqa: E402
import setup_state  # noqa: E402

from chat_engine import MODEL, SAID  # noqa: E402

APP_KEY = "sk-arty-made-up-for-this-test"
ONLINE_KEY = "made-up-online-key"
MACHINE = {"memory_mb": 32000, "cards": [{"name": "Made-up card", "memory_mb": 12288}], "family": "debian", "part_sizes": {"sound": "123 MB"}}
YOU = {"name": "Sam <b>", "time_zone": "Europe/London", "crisis_help": "Call 112."}


class StayHere(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class Answer:
    def __init__(self, status, headers, text):
        self.status, self.headers, self.text = status, headers, text
        self.goes_to = headers.get("Location") or ""


class WizardCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        settings = mock.patch.dict(os.environ, {
            setup_state.FOLDER_SETTING: str(self.folder / "secrets"), setup_settings.SETTINGS_SETTING: str(self.folder / "live" / "brain.json"),
            setup_settings.TALKS_SETTING: str(self.folder / "talks"), home_engine.FILE_SETTING: str(self.folder / "secrets" / "home-engine.json"),
            online_models.FILE_SETTING: str(self.folder / "secrets" / "online-models.json")})
        settings.start()
        self.addCleanup(settings.stop)
        zones = mock.patch.object(first_run.zoneinfo, "ZoneInfo", side_effect=self.zone)
        zones.start()
        self.addCleanup(zones.stop)
        self.start()

    def zone(self, name):
        if name not in ("Europe/London", "Europe/Oslo"):
            raise ValueError(name)

    def start(self):
        self.server = first_run.SetupServer(("127.0.0.1", 0), first_run.Setup(MACHINE, "8081", APP_KEY))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.host = f"127.0.0.1:{self.server.server_address[1]}"
        self.cookie = ""

    def ask(self, path: str, fields: dict | list | None = None, **headers) -> Answer:
        data = urllib.parse.urlencode(fields).encode() if fields is not None else None
        sent = {"Cookie": self.cookie, **({"Origin": f"http://{self.host}"} if data is not None else {}), **headers}
        request = urllib.request.Request(f"http://{self.host}{path}", data=data, headers=sent)
        try:
            with urllib.request.build_opener(StayHere).open(request, timeout=60) as answer:
                return Answer(answer.status, answer.headers, answer.read().decode())
        except urllib.error.HTTPError as answer:
            with answer:
                return Answer(answer.code, answer.headers, answer.read().decode())

    def sign_in(self) -> None:
        answer = self.ask("/setup/code", {"code": setup_state.new_code()})
        self.assertEqual((answer.status, answer.goes_to), (303, "/setup/you"))
        self.cookie = answer.headers["Set-Cookie"].split(";")[0]

    def engine(self, **options) -> chat_engine.ChatEngine:
        made = chat_engine.ChatEngine(**options)
        self.addCleanup(made.close)
        return made

    def go_through(self, *steps) -> Answer:
        for step, fields in steps:
            answer = self.ask(f"/setup/{step}", fields)
            self.assertIn(answer.status, (200, 303), answer.text)
        return answer

    def live(self) -> dict:
        return json.loads(setup_settings.live_file().read_text(encoding="utf-8"))


class Door(WizardCase):
    PAGES = ("you", "engine", "model", "parts", "finish")

    def test_nothing_is_shown_or_taken_without_the_code(self):
        for page in self.PAGES:
            with self.subTest(page):
                self.assertEqual(self.ask(f"/setup/{page}").status, 403)
                self.assertEqual(self.ask(f"/setup/{page}", YOU).status, 403)
        self.assertEqual(self.server.setup.draft["name"], "")

    def test_a_wrong_or_used_code_opens_nothing(self):
        code = setup_state.new_code()
        self.assertEqual(self.ask("/setup/code", {"code": "WRNG-WRNG-WRNG-WRNG-WRNG"}).status, 403)
        self.assertEqual(self.ask("/setup/code", {"code": code}).status, 303)
        self.assertEqual(self.ask("/setup/code", {"code": code}).status, 403)

    def test_a_guessed_cookie_opens_nothing(self):
        self.sign_in()
        self.cookie = f"{first_run.COOKIE}=guess"
        self.assertEqual(self.ask("/setup/you").status, 403)

    def test_a_page_from_elsewhere_can_not_send_answers(self):
        self.sign_in()
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:1"},
                        {"Host": "evil.example", "Origin": "http://evil.example"}):
            with self.subTest(headers):
                self.assertEqual(self.ask("/setup/you", YOU, **headers).status, 403)
        self.assertEqual(self.server.setup.draft["name"], "")

    def test_a_name_that_leads_here_shows_nothing(self):
        self.sign_in()
        answer = self.ask("/setup/you", Host="evil.example")
        self.assertEqual(answer.status, 421)
        self.assertNotIn("Your name", answer.text)

    def test_too_much_is_refused_before_it_is_read(self):
        for length in (first_run.MOST_BODY_BYTES + 1, "-1", "many"):
            with self.subTest(length), socket.create_connection(self.server.server_address, timeout=10) as line:
                line.sendall(f"POST /setup/code HTTP/1.0\r\nHost: {self.host}\r\nOrigin: http://{self.host}\r\nContent-Length: {length}\r\n\r\n".encode())
                self.assertIn(b" 413 ", line.makefile("rb").read())

    def test_it_only_listens_on_this_machine_unless_told_otherwise(self):
        for given, expected in (({}, "127.0.0.1"), ({first_run.HOST_SETTING: "0.0.0.0"}, "0.0.0.0")):
            kept = {name: value for name, value in os.environ.items() if name not in (first_run.HOST_SETTING, first_run.PORT_SETTING)}
            with self.subTest(given), mock.patch.dict(os.environ, {**kept, **given}, clear=True), \
                    mock.patch.object(first_run, "SetupServer", side_effect=InterruptedError) as server, self.assertRaises(InterruptedError):
                first_run.serve_until_done(APP_KEY)
            self.assertEqual(server.call_args.args[0], (expected, 8081))

    def test_the_cookie_and_the_pages_are_locked_down(self):
        answer = self.ask("/setup/code", {"code": setup_state.new_code()})
        self.assertIn("HttpOnly", answer.headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", answer.headers["Set-Cookie"])
        page = self.ask("/setup")
        self.assertIn("default-src 'none'", page.headers["Content-Security-Policy"])
        self.assertNotIn("<script", page.text)

    def test_the_health_check_answers_while_it_waits(self):
        self.assertEqual(json.loads(self.ask("/health").text), {"ok": True, "setting_up": True})


class HomeEngine(WizardCase):
    def test_the_whole_way_with_an_engine_at_home(self):
        engine = self.engine(key=chat_engine.KEY, window=16384, models=(MODEL, "Quill-70B-Q4", "Quill-3B-Q4", "quill-embed"))
        missing = mock.patch.object(first_run.setup_parts, "missing_programs", return_value=["ffmpeg"])
        missing.start()
        self.addCleanup(missing.stop)
        self.sign_in()
        self.go_through(("you", YOU))
        self.assertIn("Sam &lt;b&gt;", self.ask("/setup/you").text)
        self.go_through(("engine", {"kind": "home", "address": engine.root, "key": chat_engine.KEY}))
        page = self.ask("/setup/model").text
        self.assertIn(f"{MODEL} - fits on your card <b>(suggested)</b>", page)
        self.assertIn("Quill-70B-Q4 - looks too big", page)
        self.assertNotIn("quill-embed", page)
        self.go_through(("model", {"model": MODEL, "vision": "yes"}))
        page = self.ask("/setup/parts").text
        self.assertIn(SAID, page)
        self.assertIn("size: 123 MB", page)
        last = self.go_through(("parts", [("parts", "sound"), ("parts", "made-up")]), ("finish", {}))
        self.assertIn(APP_KEY, last.text)
        self.assertIn("sudo arty-install parts sound", last.text)
        told = last.text[last.text.index(APP_KEY):last.text.index('<a href="/start">')]
        self.assertIn("only time this page shows it", told)
        self.assertIn("<code>sudo arty-install key</code>", told)
        self.assertIn("<code>docker compose exec arty python3 brain/setup_code.py key</code>", told)
        self.assertIn("connect your phone, Arty Desktop and starfire", last.text)
        self.assertNotIn("/ios", last.text)
        self.assertNotIn(chat_engine.KEY, last.text)
        live = self.live()
        self.assertEqual((live["user_name"], live["time_zone"], live["crisis_help"]), (YOU["name"], YOU["time_zone"], YOU["crisis_help"]))
        self.assertEqual({live[name] for name in ("model", "coding_model", "vision_model")}, {MODEL})
        self.assertEqual((live["options"]["num_ctx"], live["vram_budget_mb"], live["allow_toolless_models"]), (16384, 11673, False))
        saved = home_engine.saved()
        self.assertEqual((saved.address, saved.key, saved.models[MODEL]), (engine.address, chat_engine.KEY,
                                                                          {"tools": True, "vision": True, "context_tokens": 16384}))
        self.assertTrue(self.server.setup.done.wait(5))
        self.assertTrue(setup_state.is_done())

    def test_after_the_end_the_same_browser_and_a_new_code_open_nothing(self):
        engine = self.engine()
        self.sign_in()
        self.go_through(("you", YOU), ("engine", {"address": engine.root}), ("model", {"model": MODEL}), ("parts", {}), ("finish", {}))
        self.assertEqual(self.ask("/setup/you").status, 403)
        self.assertEqual(self.ask("/setup/code", {"code": setup_state.new_code()}).status, 403)

    def test_a_model_that_uses_no_tools_is_said_and_noted(self):
        engine = self.engine(uses_tools=False)
        self.sign_in()
        self.go_through(("you", YOU), ("engine", {"address": engine.root}), ("model", {"model": MODEL}))
        self.assertIn("did not use a tool", self.ask("/setup/parts").text)
        self.go_through(("parts", {}), ("finish", {}))
        self.assertTrue(self.live()["allow_toolless_models"])

    def test_an_engine_that_answers_something_else_is_explained(self):
        self.sign_in()
        self.go_through(("you", YOU))
        for answer in ({"status": "ok"}, {"data": "none"}, ["ok"]):
            with self.subTest(answer), mock.patch.object(home_engine, "asked", return_value=answer):
                page = self.ask("/setup/engine", {"address": "http://127.0.0.1:1"})
                self.assertEqual(page.status, 400)
                self.assertIn("model list can&#x27;t be read", page.text)

    def test_the_docker_command_keeps_the_parts_that_are_built_in(self):
        engine = self.engine()
        self.sign_in()
        with mock.patch.object(first_run.setup_parts, "missing_programs", side_effect=lambda part: [] if part.name == "documents" else ["x"]), \
                mock.patch.dict(os.environ, {first_run.CONTAINER_SETTING: "1"}):
            page = self.go_through(("you", YOU), ("engine", {"address": engine.root}), ("model", {"model": MODEL}), ("parts", {"parts": "sound"}),
                                   ("finish", {})).text
        self.assertIn("put this line in the file <code>.env</code> in the <code>install</code> folder", page)
        self.assertIn("<code>ARTY_PARTS=documents sound</code>", page)
        self.assertIn("<code>docker compose up -d --build</code>", page)
        self.assertNotRegex(page, "ARTY_PARTS=[^<]*docker")

    def test_on_windows_the_pages_name_the_command_that_is_there_and_offer_no_parts(self):
        command = '"C:\\Program Files\\Arty\\arty-install.cmd"'
        engine = self.engine()
        self.assertIn("run <code>sudo arty-install setup</code>", self.ask("/setup").text)
        with mock.patch.dict(os.environ, {setup_state.COMMAND_SETTING: command}), mock.patch.object(first_run.setup_parts, "missing_programs", return_value=["x"]):
            self.assertIn(f"run <code>{html.escape(command)} setup</code>", self.ask("/setup").text)
            self.sign_in()
            with mock.patch.object(first_run, "sys", SimpleNamespace(platform="win32")):
                self.go_through(("you", YOU), ("engine", {"address": engine.root}), ("model", {"model": MODEL}))
                page = self.ask("/setup/parts").text
                self.assertIn("not offered on this system yet", page)
                self.assertNotIn('type="checkbox"', page)
                self.go_through(("parts", {"parts": "sound"}))
                self.assertIn("<b>Optional parts</b>: none", self.ask("/setup/finish").text)
            last = self.go_through(("finish", {})).text
        self.assertIn(f"<code>{html.escape(command)} setup</code> opens these pages again", last)
        self.assertIn(f"<code>{html.escape(command)} key</code>", last)
        self.assertNotIn("sudo", last)
        self.assertNotIn("Your optional parts", last)

    def test_on_a_mac_the_pages_offer_the_parts_of_homebrew_and_name_the_command(self):
        command = "sudo /Library/Arty/arty-install"
        engine = self.engine()
        self.sign_in()
        with mock.patch.dict(os.environ, {setup_state.COMMAND_SETTING: command}), mock.patch.object(first_run.setup_parts, "missing_programs", return_value=["x"]), \
                mock.patch.object(first_run, "sys", SimpleNamespace(platform="darwin")):
            self.go_through(("you", YOU), ("engine", {"address": engine.root}), ("model", {"model": MODEL}))
            page = self.ask("/setup/parts").text
            self.assertEqual(page.count('type="checkbox"'), len(first_run.setup_parts.PARTS))
            self.assertIn("Needs: poppler, ghostscript, tesseract, Homebrew", page)
            last = self.go_through(("parts", {"parts": "sound"}), ("finish", {})).text
        self.assertIn(f"<code>{command} parts sound</code>", last)

    def test_no_step_can_be_skipped(self):
        self.sign_in()
        for step, fields in (("engine", {"address": "http://127.0.0.1:1"}), ("model", {"model": MODEL}), ("parts", {}), ("finish", {})):
            with self.subTest(step):
                self.assertEqual(self.ask(f"/setup/{step}", fields).goes_to, "/setup/you")
        self.assertFalse(setup_state.is_done())

    def test_a_failing_engine_is_told_and_nothing_is_saved(self):
        engine = self.engine()
        self.sign_in()
        self.go_through(("you", YOU), ("engine", {"address": engine.root}))
        engine.broken = "status"
        answer = self.ask("/setup/model", {"model": MODEL})
        self.assertEqual(answer.status, 400)
        self.assertIn("exceeds the available context", answer.text)
        self.assertEqual(self.ask("/setup/finish", {}).goes_to, "/setup/you")
        self.assertFalse(home_engine.settings_path().exists())

    def test_a_key_in_the_words_of_an_engine_is_not_shown(self):
        self.sign_in()
        self.go_through(("you", YOU))
        words = home_engine.EngineError(500, f"refused: Authorization: Bearer {APP_KEY}-2468")
        with mock.patch.object(home_engine, "asked", side_effect=words):
            page = self.ask("/setup/engine", {"address": "http://127.0.0.1:1"}).text
        self.assertIn("refused:", page)
        self.assertNotIn(APP_KEY, page)

    def test_wrong_answers_are_explained_and_kept_in_the_form(self):
        self.sign_in()
        answer = self.ask("/setup/you", {**YOU, "time_zone": "Mars/Base"})
        self.assertEqual(answer.status, 400)
        self.assertIn("time zone I know", answer.text)
        self.assertIn("Mars/Base", answer.text)
        self.go_through(("you", YOU))
        for address in ("http://api.example.com/v1", "not an address", "http://127.0.0.1:1"):
            with self.subTest(address):
                self.assertEqual(self.ask("/setup/engine", {"address": address}).status, 400)

    def test_an_engine_that_cannot_be_used_is_told_in_plain_words(self):
        locked = self.engine(key=chat_engine.KEY)
        self.sign_in()
        self.go_through(("you", YOU))
        for address, told, raw in (("http://127.0.0.1:1", "Check that it is running", "ConnectionRefusedError"),
                                   (locked.root, "didn&#x27;t accept the key", None),
                                   (f"http://{self.host}/v1", "a web page answered there", "doctype html&gt;&lt;html")):
            with self.subTest(address):
                answer = self.ask("/setup/engine", {"address": address})
                self.assertEqual(answer.status, 400)
                self.assertIn(told, answer.text)
                if raw:
                    self.assertNotIn(raw, answer.text)

    def test_a_long_help_line_is_shown_whole_and_kept_on_one_line(self):
        self.sign_in()
        self.go_through(("you", {**YOU, "crisis_help": "Call 112.\r\nOr text 85258."}))
        self.assertIn(">Call 112. Or text 85258.</textarea>", self.ask("/setup/you").text)

    def test_a_help_line_can_not_end_its_field(self):
        self.sign_in()
        self.go_through(("you", {**YOU, "crisis_help": "Call 112.</textarea><b>x</b>"}))
        page = self.ask("/setup/you").text
        self.assertIn(">Call 112.&lt;/textarea&gt;&lt;b&gt;x&lt;/b&gt;</textarea>", page)
        self.assertNotIn("<b>x</b>", page)

    def test_earlier_steps_can_be_opened_again_and_later_ones_not(self):
        self.sign_in()
        self.go_through(("you", YOU), ("engine", {"address": self.engine().root}))
        page = self.ask("/setup/model").text
        self.assertIn('<a href="/setup/you">You</a>', page)
        self.assertIn('<a href="/setup/engine">Engine</a>', page)
        for step in ("model", "parts", "finish"):
            self.assertNotIn(f'href="/setup/{step}"', page)

    def test_buttons_and_choices_are_big_enough_for_a_thumb(self):
        rules = dict(re.findall(r"^([^{}]+?) \{ ([^}]*)\}", first_run.setup_pages.STYLE, re.MULTILINE))
        for name in ("button", ".choice"):
            self.assertIn("min-height: 2.75rem", rules[name])
        self.assertIn("display: block", rules["button"])

    def test_an_outside_address_gets_no_request_as_a_home_engine(self):
        self.sign_in()
        self.go_through(("you", YOU))
        with mock.patch.object(home_engine, "with_its_style", side_effect=home_engine.EngineError(502, "asked")) as asked:
            answer = self.ask("/setup/engine", {"kind": "home", "address": "https://api.example.com/v1", "key": "a-key"})
        asked.assert_not_called()
        self.assertIn("Choose the online service instead", answer.text)

    def test_the_answers_can_be_changed_later_and_the_key_stays_with_its_address(self):
        engine, other = self.engine(key=chat_engine.KEY), self.engine()
        self.sign_in()
        self.go_through(("you", YOU), ("engine", {"address": engine.root, "key": chat_engine.KEY}), ("model", {"model": MODEL}), ("parts", {}), ("finish", {}))
        setup_state.open_again()
        self.start()
        self.sign_in()
        page = self.ask("/setup/engine").text
        self.assertIn(engine.address, page)
        self.assertNotIn(chat_engine.KEY, page)
        self.go_through(("engine", {"address": engine.address}))
        self.go_through(("engine", {"address": other.address}))
        self.assertEqual({sent for _, _, sent in other.heard}, {""})


class ExtraRuntimes(WizardCase):
    TOLD = "Extra runtimes"

    def model_page(self, engine) -> str:
        self.sign_in()
        self.go_through(("you", YOU), ("engine", {"kind": "home", "address": engine.root, "key": engine.key}))
        return self.ask("/setup/model").text

    def extras(self) -> extras_engine.ExtrasEngine:
        engine = extras_engine.ExtrasEngine()
        self.addCleanup(engine.close)
        return engine

    def test_the_model_step_names_the_page_when_the_engine_offers_some(self):
        engine = self.extras()
        page = self.model_page(engine)
        self.assertEqual(page.count(f">{self.TOLD}<"), 1)
        self.assertIn("in its apps, under <b>Extra runtimes</b> in Arty's settings", page)
        self.assertNotIn("/ios", page)
        self.assertNotIn("Quick runtime", page)
        self.assertEqual([path for _, path, _ in engine.heard if path == extras_engine.PATH], [extras_engine.PATH])

    def test_nothing_is_said_when_there_are_none_or_the_answer_is_no_list(self):
        for raw in ((200, {"runtimes": []}), (200, {"error": "x"}), (200, b"<html>"), (404, {}), (403, {}), (302, {})):
            with self.subTest(raw):
                engine = self.extras()
                engine.raw = raw
                self.assertNotIn(self.TOLD, self.model_page(engine))

    def test_a_slow_answer_does_not_hold_the_step_up(self):
        engine = self.extras()
        engine.trickle = 0.1
        with mock.patch.object(first_run.engine_extras, "SETUP_SECONDS", 0.5):
            self.assertNotIn(self.TOLD, self.model_page(engine))

    def test_another_engine_is_not_even_asked(self):
        engine = self.engine()
        self.assertNotIn(self.TOLD, self.model_page(engine))
        self.assertFalse(any(extras_engine.PATH in path for _, path, _ in engine.heard))


class SettingsInTheApps(WizardCase):
    SWITCH = "settings_in_apps"

    def to_the_last_page(self, **you) -> None:
        self.sign_in()
        self.go_through(("you", {**YOU, **you}), ("engine", {"address": self.engine().root}), ("model", {"model": MODEL}), ("parts", {}))

    def chosen(self) -> list[str]:
        page = self.ask("/setup/finish").text
        return re.findall(rf'name="{self.SWITCH}" value="(\w+)" checked', page)

    def live_with(self, **more) -> None:
        setup_settings.bring_up_to_date()
        setup_settings.live_file().write_text(json.dumps({**self.live(), **more}), encoding="utf-8")

    def test_it_is_asked_in_plain_words_with_off_chosen(self):
        self.to_the_last_page()
        page = self.ask("/setup/finish").text
        self.assertIn("Changing Arty&#x27;s settings from the apps", page)
        self.assertIn("Keep it off", page)
        self.assertEqual(self.chosen(), ["no"])

    def test_it_is_only_switched_on_by_a_clear_yes(self):
        for sent, expected in (({}, None), ({self.SWITCH: "no"}, None), ({self.SWITCH: "true"}, None), ({self.SWITCH: ""}, None),
                               ({self.SWITCH: "yes"}, True)):
            with self.subTest(sent):
                self.to_the_last_page()
                self.go_through(("finish", sent))
                self.assertIs(self.live().get(self.SWITCH), expected)
                setup_state.open_again()
                self.start()

    def test_an_earlier_choice_stays_until_it_is_answered(self):
        for before, sent, expected in ((True, {}, True), (True, {self.SWITCH: "no"}, False), (False, {}, False), ("yes", {}, "yes"),
                                       ("yes", {self.SWITCH: "yes"}, True), ("yes", {self.SWITCH: "no"}, "yes"), (None, {self.SWITCH: "yes"}, True)):
            with self.subTest(before=before, sent=sent):
                self.live_with(**{self.SWITCH: before})
                self.start()
                self.to_the_last_page()
                self.assertEqual(self.chosen(), ["yes" if before is True else "no"])
                self.go_through(("finish", sent))
                self.assertEqual(self.live()[self.SWITCH], expected)
                setup_state.open_again()

    def test_an_update_alone_changes_nothing(self):
        self.live_with()
        before = self.live()
        setup_settings.bring_up_to_date()
        self.assertEqual(self.live(), before)
        self.assertNotIn(self.SWITCH, before)

    def test_no_other_step_page_or_caller_switches_it_on(self):
        yes = {self.SWITCH: "yes"}
        self.to_the_last_page(**yes)
        self.assertEqual(self.chosen(), ["no"])
        self.assertEqual(self.ask("/setup/finish", yes, Origin="https://evil.example").status, 403)
        self.assertEqual(self.ask("/setup/finish", yes, Host="192.0.2.7:8081", Origin="http://192.0.2.7:8081").status, 403)
        session, self.cookie = self.cookie, ""
        self.assertEqual(self.ask("/setup/finish", yes).status, 403)
        self.cookie = session
        self.assertFalse(setup_state.is_done())
        self.go_through(("finish", {}))
        self.assertNotIn(self.SWITCH, self.live())
        self.assertEqual(self.ask("/setup/finish", yes).status, 403)
        self.assertNotIn(self.SWITCH, self.live())

    def test_the_answer_stays_in_the_form_when_saving_fails(self):
        self.to_the_last_page()
        with mock.patch.object(setup_settings, "change", side_effect=OSError(28, "full")), self.assertLogs("brain.first_run", "ERROR"):
            page = self.ask("/setup/finish", {self.SWITCH: "yes"})
        self.assertEqual(page.status, 400)
        self.assertIn(f'name="{self.SWITCH}" value="yes" checked', page.text)

    def test_a_settings_file_that_is_busy_is_told_in_plain_words(self):
        self.to_the_last_page()
        with mock.patch.object(setup_settings, "change", side_effect=settings_file.BusySettingsFile(settings_file.BUSY)):
            page = self.ask("/setup/finish", {self.SWITCH: "yes"})
        self.assertEqual(page.status, 400)
        self.assertIn(html.escape(settings_file.BUSY), page.text)

    def test_the_answers_are_worked_out_and_saved_under_one_lock(self):
        self.to_the_last_page()
        real, seen = setup_settings.answers_for_a_model, []

        def answers(*given):
            seen.append(set(settings_file._folders_held))
            return real(*given)
        with mock.patch.object(setup_settings, "answers_for_a_model", answers):
            self.assertEqual(self.ask("/setup/finish", {}).status, 200)
        self.assertEqual(seen, [{settings_file.folder_of(setup_settings.live_file())}])

    def test_the_page_names_the_command_for_later(self):
        self.to_the_last_page()
        for given, command in (({}, "sudo arty-install apps on"), ({"ARTY_INSTALL_COMMAND": "sudo /Library/Arty/arty-install"}, "sudo /Library/Arty/arty-install apps on"),
                               ({first_run.CONTAINER_SETTING: "1"}, "docker compose exec arty python3 brain/setup_code.py apps on")):
            with self.subTest(command), mock.patch.dict(os.environ, given):
                self.assertIn(f"<code>{command}</code>", self.ask("/setup/finish").text)

    def test_nothing_that_answers_a_request_can_reach_the_command_for_the_switch(self):
        code = Path(first_run.__file__).parent
        using = {path.name for path in code.glob("*.py") if re.search(r"^(?:import|from) setup_code\b", path.read_text(encoding="utf-8"), re.MULTILINE)}
        self.assertEqual(using, {"easy_start.py"})

    def test_only_the_setup_pages_and_the_command_write_the_switch(self):
        code = Path(first_run.__file__).parent
        naming = {path.name for path in code.glob("*.py") if re.search(r"settings_in_apps|IN_APPS_SWITCH", path.read_text(encoding="utf-8"))}
        self.assertEqual(naming, {"first_run.py", "setup_code.py", "setup_pages.py", "settings_catalogue.py", "settings_routes.py", "switch_commands.py"})


class OnlineModel(WizardCase):
    def setUp(self):
        super().setUp()
        self.sign_in()
        self.go_through(("you", YOU))

    def test_an_online_model_is_saved_behind_the_filter_for_online_models(self):
        service = self.engine(key=ONLINE_KEY)
        self.go_through(("engine", {"kind": "online", "address": service.address, "key": ONLINE_KEY}),
                        ("model", {"model": MODEL, "monthly_cap": "5", "input_price": "1", "output_price": "2"}), ("parts", {}), ("finish", {}))
        name = online_models.full_name(first_run.ONLINE_PROVIDER, MODEL)
        self.assertEqual(self.live()["model"], name)
        choice = online_models.find(name)
        self.assertEqual((choice.address, choice.key, choice.monthly_cap, choice.input_price), (service.address, ONLINE_KEY, 5.0, 1.0))
        self.assertIsNone(home_engine.saved())

    def test_a_service_needs_https_and_a_key(self):
        for fields in ({"address": "http://api.example.com/v1", "key": ONLINE_KEY}, {"address": "https://api.example.com/v1", "key": ""}):
            with self.subTest(fields), mock.patch.object(home_engine, "asked") as asked:
                self.assertEqual(self.ask("/setup/engine", {"kind": "online", **fields}).status, 400)
                asked.assert_not_called()

    def test_a_limit_without_prices_is_refused(self):
        service = self.engine(key=ONLINE_KEY)
        self.go_through(("engine", {"kind": "online", "address": service.address, "key": ONLINE_KEY}))
        answer = self.ask("/setup/model", {"model": MODEL, "monthly_cap": "5"})
        self.assertEqual(answer.status, 400)
        self.assertIn("needs both prices", answer.text)


if __name__ == "__main__":
    unittest.main()
