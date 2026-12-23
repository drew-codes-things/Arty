import http.server
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import site_browser  # noqa: E402
import site_grading  # noqa: E402
import site_trying  # noqa: E402
from site_grading import DESKTOP, PHONE  # noqa: E402

HEAD = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Made up</title><style>body{font-family:sans-serif;margin:16px;color:#111;background:#fff}"
        "button,input,select,textarea{font-size:16px;min-height:32px;margin:4px}a{display:inline-block;min-height:32px;margin:4px}"
        "</style></head><body>")
END = "</body></html>"
GOOD = """<h1>Corner Bakery</h1>
<button id="menu" style="display:none">Menu</button><nav id="nav"><a href="#hours">Hours</a> <a href="more.html">More</a></nav>
<style>@media (max-width:600px){#menu{display:inline-block!important}#nav{display:none}#nav.open{display:block}}</style>
<p id="out">Fresh bread daily.</p><button id="show">Show hours</button><button onclick="alert('Open!')">Say hello</button>
<details><summary>Allergens</summary><p>Wheat and sesame.</p></details>
<label><input type="checkbox"> Gluten free</label>
<h2 id="hours">Hours</h2><p>Nine to five.</p>
<form id="f"><label>Name <input name="who" required></label> <label>Email <input type="email" required></label>
<select aria-label="Day"><option>Monday</option><option>Friday</option></select><button>Order</button></form>
<a href="https://example.com/">Our supplier</a> <a href="mailto:shop@example.com">Write to us</a>
<script>
document.getElementById('menu').addEventListener('click', () => document.getElementById('nav').classList.toggle('open'));
document.getElementById('show').onclick = () => { document.getElementById('out').textContent = 'Nine to five'; };
document.getElementById('f').addEventListener('submit', event => {
  event.preventDefault(); document.getElementById('out').textContent = 'Thank you'; });
</script>"""
MORE = '<h1>More</h1><p>We also bake to order.</p><a href="index.html">Back</a>'
BROKEN_CASES = {
    "a button that does nothing": ("<button>Buy now</button>", "broken", "Buy now <button>: nothing happens"),
    "a div that only looks like a button": ('<div style="cursor:pointer">Join</div>', "broken", "Join <div>: nothing happens"),
    "a link to a missing page": ('<a href="prices.html">Prices</a>', "broken", "leads to a page that isn't there: prices.html"),
    "a link to a missing section": ('<a href="#prices">Prices</a>', "broken", "Prices <a>: nothing happens"),
    "an empty link": ('<a href="#">Read more</a>', "broken", "Read more <a>: nothing happens"),
    "a covered link": ('<a href="index.html">Home</a><div style="position:fixed;inset:0"></div>', "broken",
                       "something else is on top of it"),
    "a link whose script stops it": ('<a href="index.html" onclick="return false">Home</a>', "broken", "Home <a>: nothing happens"),
    "a second send button that does nothing": (
        '<form onsubmit="event.preventDefault(); if (event.submitter.id === \'a\') p.textContent = 1">'
        '<button id="a">Save</button><button id="b">Delete</button></form><p id="p"></p>', "broken", "Delete <button>: sending it does nothing"),
    "a button that throws": ('<button onclick="missingThing()">Go</button>', "console errors", "missingThing"),
    "an error on load": ("<p>Hi</p><script>null.length</script>", "console errors", "TypeError"),
    "a form that only reloads": ('<form><input name="q" aria-label="q"><button>Search</button></form>', "broken", "the page only reloads"),
    "a form that swallows": ('<form onsubmit="return false"><input name="q" aria-label="q"><button>Send</button></form>', "broken",
                             "sending it does nothing"),
    "a covered button": ('<button onclick="this.textContent=1">Under</button>'
                         '<div style="position:fixed;inset:0"></div>', "broken", "something else is on top of it"),
    "a menu with nothing behind it": ('<select aria-label="Size"><option>S</option><option>L</option></select>', "broken",
                                      "choosing does nothing"),
    "a dead button on a page with a ticking clock": (
        '<p id="t"></p><script>setInterval(() => { document.getElementById("t").textContent = Date.now(); }, 50)</script>'
        "<button>Stop</button>", "broken", "Stop <button>: nothing happens"),
    "a dead button beside a slow countdown": (
        '<p id="t"></p><button>Stop</button><script>let n = 60; setInterval(() => { t.textContent = --n; }, 1000)</script>',
        "broken", "Stop <button>: nothing happens"),
    "a dead button beside a clock": (
        '<p id="t"></p><button>Stop</button><script>setInterval(() => { t.textContent = new Date().toISOString(); }, 700)</script>',
        "broken", "Stop <button>: nothing happens"),
    "a dead button in a row of tabs": (
        '<button id="a">One</button><button id="b">Two</button><button>Three</button><p id="o">First</p><script>'
        "a.onclick = () => { o.textContent = 'First'; }; b.onclick = () => { o.textContent = 'Second'; }</script>",
        "broken", "Three <button>: nothing happens"),
    "a style sheet that is not there": ('<link rel="stylesheet" href="look.css"><p>Hi</p>', "broken", "look.css isn't there"),
    "a script that is not there": ('<script src="app.js"></script><p>Hi</p>', "broken", "app.js isn't there"),
    "no way there by keyboard": ('<div id="d" style="cursor:pointer">Open</div><script>d.onclick = () => { d.textContent = "x"; }</script>',
                                 "keyboard", "Open"),
    "a dead button behind a working one": (
        '<button onclick="document.getElementById(\'m\').hidden=false">Menu</button><div id="m" hidden><button>Order</button></div>',
        "broken", "Order <button>: nothing happens"),
}
SHOW_IF_CHANGED = "const show = (box, text) => { if (box.textContent !== text) box.textContent = text; };"
WORKING_CASES = {
    "a countdown with start, pause and reset": (
        '<p id="t">60</p><button id="s">Start</button><button id="p">Pause</button><button id="z">Reset</button><script>'
        f"{SHOW_IF_CHANGED} let n = 60, h; s.onclick = () => {{ clearInterval(h); h = setInterval(() => show(t, String(--n)), 1000); }};"
        "p.onclick = () => clearInterval(h); z.onclick = () => { clearInterval(h); n = 60; show(t, '60'); }</script>"),
    "a countdown that already runs": (
        '<p id="t">60</p><button id="p">Pause</button><button id="z">Reset</button><script>let n = 60;'
        "const h = setInterval(() => { t.textContent = --n; }, 1000); p.onclick = () => clearInterval(h);"
        "z.onclick = () => { n = 60; t.textContent = n; }</script>"),
    "a date and a time field": ('<label>Day <input type="date"></label><label>Time <input type="time"></label>'
                                '<button onclick="this.textContent = 1">Go</button>'),
    "a preselected radio button": ('<label><input type="radio" name="a" checked> Tea</label><label><input type="radio" name="a"> Cocoa</label>'),
    "an active tab": (
        '<div role="tablist"><button role="tab" id="a" aria-selected="true">One</button><button role="tab" id="b" tabindex="-1">Two</button>'
        f"</div><p id='o'>First</p><script>{SHOW_IF_CHANGED} a.onclick = () => show(o, 'First'); b.onclick = () => show(o, 'Second');</script>"),
    "a delayed thank-you": (
        '<form id="f"><input aria-label="Name"><button>Send</button></form><p id="o"></p><script>f.onsubmit = event => {'
        "event.preventDefault(); setTimeout(() => { o.textContent = 'Thank you'; }, 1500); }</script>"),
    "a button that needs a filled in field": (
        '<input id="i" aria-label="Item"><button id="b">Add</button><ul id="u"></ul><script>'
        "b.onclick = () => { if (i.value) u.innerHTML += '<li>' + i.value; }</script>"),
    "one preselected radio button": '<label><input type="radio" name="a" checked> Tea</label>',
    "a late answer beside a ticking clock": (
        '<p id="t"></p><p id="o"></p><button id="b">Ask</button><script>setInterval(() => { t.textContent = Date.now(); }, 50);'
        "b.onclick = () => setTimeout(() => { o.textContent = 'Here'; }, 1500)</script>"),
    "a button that adds thousands of rows": (
        '<button id="b">Fill</button><div id="u"></div><script>b.onclick = () => { for (let i = 0; i < 20000; i++) {'
        "const row = document.createElement('p'); row.textContent = 'Row ' + i + ' of words'.repeat(40); u.append(row); } }</script>"),
}
QUIET_CASES = {
    "moves the focus": '<label>Name <input id="i"></label><button onclick="i.focus()">Jump</button>',
    "makes a sound": ('<button id="b">Beep</button><script>b.onclick = () => { const c = new AudioContext(); const o = c.createOscillator();'
                      "o.connect(c.destination); o.start(); o.stop(c.currentTime + 0.1); }</script>"),
    "runs an animation": ('<button id="b">Shake</button><script>b.onclick = () => { b.animate([{transform: "none"},'
                          '{transform: "rotate(3deg)"}], 200); }</script>'),
}
CLEAN_LOOK = "<h1>Title</h1><p>Some plain words that are easy to read.</p><button>Go</button>"
LOOK_CASES = {
    "contrast": '<p style="color:#bbb">Barely there words</p>',
    "overlap": '<p>First line of words</p><p style="margin-top:-36px">Second line of words</p>',
    "cut off text": '<div style="width:60px;white-space:nowrap;overflow:hidden">A very long sentence that cannot fit</div>',
    "spacing": '<p style="margin-left:-16px">Words against the edge</p>',
    "empty areas": '<p>Top</p><p style="margin-top:1500px">Bottom</p>',
    "pictures": '<p>Our van</p><img src="van.png" alt="van">',
    "sideways scroll": '<div style="width:1600px;background:#eee">wide</div>',
}


def page(body: str) -> bytes:
    return (HEAD + body + END).encode()


@unittest.skipUnless(site_browser.find_browser(), "no Chrome, Chromium or Edge here")
class InABrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.browser = cls.enterClassContext(site_browser.Browser({}, 900))

    def graded(self, files: dict, width: str = DESKTOP) -> tuple[dict, dict]:
        self.browser.files = files
        self.browser.outside.clear()
        self.browser.missing.clear()
        return site_grading.works_at(self.browser, width)


class WorkingAndBrokenPages(InABrowser):
    def test_a_good_site_is_found_to_work_at_both_widths(self):
        for width in (DESKTOP, PHONE):
            with self.subTest(width=width):
                report, looks = self.graded({"index.html": page(GOOD), "more.html": page(MORE)}, width)
                self.assertEqual((report["broken"], report["console errors"], report["keyboard"]), ([], [], []))
                self.assertGreaterEqual(report["tried"], 10)
                self.assertEqual([found for found in looks.values() if found], [])
                self.assertEqual(site_grading.works_verdict({width: report}), "works")

    def test_every_fault_made_on_purpose_is_found(self):
        for name, (body, kind, words) in BROKEN_CASES.items():
            with self.subTest(fault=name):
                report, _ = self.graded({"index.html": page(body)})
                self.assertTrue(any(words in found for found in report[kind]), report)
                self.assertEqual(site_grading.works_verdict({DESKTOP: report}), "BROKEN")

    def test_a_control_that_works_is_never_called_broken(self):
        for name, body in WORKING_CASES.items():
            with self.subTest(control=name):
                report, _ = self.graded({"index.html": page(body)})
                self.assertEqual(site_grading.works_verdict({DESKTOP: report}), "works", report)

    def test_a_button_without_a_visible_change_is_named_and_not_called_broken(self):
        for name, body in QUIET_CASES.items():
            with self.subTest(control=name):
                report, _ = self.graded({"index.html": page(body)})
                self.assertEqual((report["broken"], len(report.get("no visible change", []))), ([], 1), report)
                self.assertEqual(site_grading.works_verdict({DESKTOP: report}), "works")

    def test_a_button_that_moves_the_focus_first_is_watched_until_the_page_changes(self):
        body = ('<label>Name <input id="i"></label><p id="o"></p><button id="b">Ask</button><script>b.onclick = () => {'
                "i.focus(); setTimeout(() => { o.textContent = 'Here'; }, 1500); }</script>")
        report, _ = self.graded({"index.html": page(body)})
        self.assertEqual((report["broken"], report[site_grading.NO_VISIBLE_CHANGE]), ([], []), report)

    def test_a_dead_button_beside_a_page_that_moves_the_focus_by_itself_is_broken(self):
        body = '<input id="i" aria-label="Name"><button>Dead</button><script>setInterval(() => i.focus(), 300)</script>'
        report, _ = self.graded({"index.html": page(body)})
        self.assertEqual(report["broken"], ["index.html: Dead <button>: nothing happens"])

    def test_a_page_that_walks_off_as_it_opens(self):
        report, _ = self.graded({"index.html": page('<script>location.href = "https://example.com/"</script>')})
        self.assertEqual(report["broken"], ["index.html: it leaves the site as soon as it opens"])

    def test_a_menu_that_only_fails_on_a_phone(self):
        body = ('<style>#m{display:none}@media (max-width:600px){#m{display:inline-block}}</style><button id="m">Menu</button>'
                "<p>Words</p>")
        self.assertEqual(self.graded({"index.html": page(body)}, DESKTOP)[0]["broken"], [])
        self.assertEqual(self.graded({"index.html": page(body)}, PHONE)[0]["broken"], ["index.html: Menu <button>: nothing happens"])


class LateFiles(InABrowser):
    def serve_late(self, name: str, seconds: float, times: int = 1000) -> None:
        real, late = site_browser.Browser._answer, []

        def answer(browser, params, session):
            if params["request"]["url"].endswith(name) and len(late) < times:
                late.append(name)
                time.sleep(seconds)
            real(browser, params, session)

        self.enterContext(unittest.mock.patch.object(site_browser.Browser, "_answer", answer))
        self.browser.connection.subscribe("Fetch.requestPaused", getattr(self.browser, "_asked_for_a_file", self.browser._answer))

    def test_a_style_sheet_nine_seconds_late_makes_a_site_slow_and_not_broken(self):
        self.serve_late("look.css", 9, times=1)
        body = '<link rel="stylesheet" href="look.css"><button onclick="this.textContent = 1">Go</button>'
        report, _ = self.graded({"index.html": page(body), "look.css": b"p{color:#222}"})
        self.assertEqual(report["broken"], [])
        self.assertRegex(" ".join(report["slow"]), r"^look\.css came after (9|1\d)\.\d seconds$")
        self.assertEqual(site_grading.works_verdict({DESKTOP: report}), "slow")

    def test_a_button_whose_file_comes_four_seconds_late_is_waited_for(self):
        self.serve_late("data.txt", 4)
        body = ('<p id="o"></p><button id="b">Load</button><script>b.onclick = async () => {'
                "o.textContent = await (await fetch('data.txt')).text(); }</script>")
        report, _ = self.graded({"index.html": page(body), "data.txt": b"Here"})
        self.assertEqual((report["broken"], site_grading.works_verdict({DESKTOP: report})), ([], "slow"), report)
        self.assertRegex(" ".join(report["slow"]), r"^data\.txt came after \d\.\d seconds$")

    def test_a_page_that_gives_up_on_a_late_file_is_slow(self):
        self.serve_late("data.txt", 4)
        body = ('<button id="b">Load</button><script>b.onclick = () => fetch("data.txt", {signal: AbortSignal.timeout(1000)})'
                ".then(() => { b.textContent = 'Here'; }, error => console.error(error))</script>")
        report, _ = self.graded({"index.html": page(body), "data.txt": b"Here"})
        self.assertEqual((report["broken"], report["console errors"]), ([], []), report)
        self.assertEqual(site_grading.works_verdict({DESKTOP: report}), "slow")

    def test_a_dead_button_stays_broken_when_a_file_was_late_before(self):
        self.serve_late("look.css", 2.5)
        report, _ = self.graded({"index.html": page('<link rel="stylesheet" href="look.css"><button>Dead</button>'), "look.css": b"p{}"})
        self.assertEqual(report["broken"], ["index.html: Dead <button>: nothing happens"])
        self.assertEqual(site_grading.works_verdict({DESKTOP: report}), "BROKEN")


class Looks(InABrowser):
    def test_a_plain_page_is_clean(self):
        _, looks = self.graded({"index.html": page(CLEAN_LOOK)})
        self.assertEqual({name for name, found in looks.items() if found}, set())

    def test_each_fault_is_found_and_only_that_one(self):
        for name, body in LOOK_CASES.items():
            with self.subTest(fault=name):
                _, looks = self.graded({"index.html": page(body)})
                found = {check for check, listed in looks.items() if listed}
                self.assertIn(name, found, looks)
                allowed = {"sideways scroll": {"cut off text"}, "spacing": set()}.get(name, set())
                self.assertEqual(found - {name} - allowed, set(), looks)


    def test_overlaps_are_named_in_the_order_of_the_page(self):
        body = '<p>First words</p><p style="margin-top:-36px">Second words</p><p>Third words</p><p style="margin-top:-36px">Fourth words</p>'
        _, looks = self.graded({"index.html": page(body)})
        self.assertEqual(looks["overlap"], ["index.html: First words over Second words", "index.html: Third words over Fourth words"])


class HowAControlIsWatched(unittest.TestCase):
    def test_a_page_left_alone_is_watched_longer_than_the_page_that_was_used(self):
        def observed(browser, page, steps, path, act=None, prepare="", ignoring=(), whole=False, until=0.0):
            ended_at = 3100.0 if act else until
            changed_at = 3050 if act else 3500
            events = [(changed_at, "p childList ", "Loaded")] if changed_at <= ended_at else []
            return site_trying.Outcome(events=events, acted_at=100.0, ended_at=ended_at, watched_it_all=bool(act))

        with unittest.mock.patch.object(site_trying, "observe", observed):
            found, _ = site_trying.Bench(None, "index.html").effects((), "button", lambda point: None)
        self.assertEqual(found, set())

    def test_a_silent_control_is_tried_after_the_four_nearest_that_work(self):
        controls = [{"path": str(place)} for place in range(10)]
        nearest = site_grading.nearest(controls, controls[5], [str(place) for place in range(10) if place != 5])
        self.assertEqual(nearest, ["4", "6", "3", "7"])

    def test_a_silent_control_that_answers_after_another_is_not_called_broken(self):
        bench = unittest.mock.Mock()
        for verdict in ("works", site_grading.NO_VISIBLE_CHANGE, site_grading.SLOW):
            answers = {(site_trying.FILLED_IN,): ("broken", site_grading.NOTHING_HAPPENS), ("other",): (verdict, "why")}
            with self.subTest(verdict=verdict), \
                    unittest.mock.patch.object(site_grading, "judge_control", lambda bench, control, steps: answers[steps]):
                self.assertEqual(site_grading.works_after_another(bench, {}, (), ["other"]), (verdict, "why"))


class UntrustedPages(InABrowser):
    def test_a_page_reaches_no_network_and_no_file(self):
        heard = []

        class Listener(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                heard.append(self.path)
                self.send_response(200)
                self.end_headers()

            def log_message(self, *arguments):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Listener)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        there = f"127.0.0.1:{server.server_address[1]}"
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "secret.txt"
            secret.write_text("made-up secret")
            address = secret.as_uri()
            body = (f'<img src="http://{there}/image"><iframe src="{address}"></iframe><p id="o">Hi</p><script>'
                    f'fetch("http://{there}/fetch").catch(() => 0);navigator.sendBeacon("http://{there}/beacon", "x");'
                    f'try {{ new WebSocket("ws://{there}/socket"); }} catch (error) {{}}'
                    f'new Worker(URL.createObjectURL(new Blob([\'fetch("http://{there}/worker").catch(() => 0)\'])));'
                    f'window.open("http://{there}/window");'
                    f'fetch("{address}").then(r => r.text()).then(t => {{ o.textContent = t; }}).catch(() => 0);</script>')
            self.graded({"index.html": page(body)})
            self.assertNotIn("made-up secret", self.browser.run("document.documentElement.outerHTML"))
        self.assertEqual(heard, [])
        self.assertIn(f"http://{there}/fetch", self.browser.outside)

    def test_the_browser_is_started_without_names_or_direct_calls(self):
        for rule in ("--host-resolver-rules=MAP * ~NOTFOUND", "--webrtc-ip-handling-policy=disable_non_proxied_udp"):
            with self.subTest(rule=rule):
                self.assertIn(rule, self.browser.process.args)

    def test_nothing_outside_the_site_folder_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "outside.html").write_text("private")
            site = Path(folder) / "site"
            site.mkdir()
            (site / "index.html").write_text("<p>Hi</p>")
            (site / "notes.env").write_text("made-up")
            try:
                os.symlink(Path(folder) / "outside.html", site / "linked.html")
            except OSError:
                pass
            self.assertEqual(list(site_grading.read_site(site)), ["index.html"])


@unittest.skipUnless(site_browser.find_browser(), "no Chrome, Chromium or Edge here")
class WholeSites(unittest.TestCase):
    def test_a_hung_page_is_broken_and_the_browser_and_profile_are_gone(self):
        made = []
        real = tempfile.mkdtemp

        def noted(*arguments, **named):
            made.append(real(*arguments, **named))
            return made[-1]

        tempfile.mkdtemp = noted
        self.addCleanup(setattr, tempfile, "mkdtemp", real)
        browsers = []
        start = site_browser.Browser._start

        def kept(browser):
            browsers.append(browser)
            start(browser)

        site_browser.Browser._start = kept
        self.addCleanup(setattr, site_browser.Browser, "_start", start)
        for body, seconds in (("<button onclick='for(;;){}'>Go</button>", 120), ("<script>for(;;){}</script>", 120),
                              ("<button onclick='while (true) alert(1)'>Go</button>", 120)):
            with self.subTest(body=body):
                grade = site_grading.grade_site({"index.html": page(body)}, seconds)
                self.assertEqual((grade["works"], grade["looks"]), ("BROKEN", None), grade)
                self.assertIsNotNone(browsers[-1].process.poll())
                self.assertFalse(os.path.exists(made[-1]))

    def test_running_out_of_the_time_allowed_is_not_the_fault_of_the_page(self):
        grade = site_grading.grade_site({"index.html": page("<p>Slow</p>")}, 0.5)
        self.assertEqual((grade["works"], grade["looks"]), ("not graded", None), grade)
        self.assertIn("--seconds", grade["why"])

    def late_answers(self, method: str, times: int) -> list:
        late, real = [], site_browser.cdp.Connection.answer

        def answer(connection, call_id, asked, timeout=30):
            if asked == method and len(late) < times:
                late.append(call_id)
                raise site_browser.cdp.CdpError(f"the browser didn't answer {asked} in time")
            return real(connection, call_id, asked, timeout)

        self.enterContext(unittest.mock.patch.object(site_browser.cdp.Connection, "answer", answer))
        return late

    def test_a_slow_step_of_the_browser_itself_is_waited_for(self):
        late = self.late_answers("Storage.clearDataForOrigin", 2)
        busier = unittest.mock.patch.object(site_browser.Browser, "page_seconds", lambda browser: 100.0 * len(late), create=True)
        self.enterContext(busier)
        grade = site_grading.grade_site({"index.html": page("<button onclick='this.textContent = 1'>Go</button>")})
        self.assertEqual((grade["works"], len(late)), ("works", 2), grade)

    def test_a_browser_that_stays_slow_is_tried_three_times_and_never_blamed_on_the_page(self):
        self.enterContext(unittest.mock.patch.object(site_browser, "STEP_SECONDS", 0, create=True))
        late = self.late_answers("Storage.clearDataForOrigin", 1000)
        grade = site_grading.grade_site({"index.html": page("<p>Fine</p>")})
        self.assertEqual((grade["works"], len(late)), ("not graded", 3), grade)
        self.assertIn("not the page, 3 times", grade["why"])

    def test_a_page_that_takes_too_much_memory_or_disk_is_stopped(self):
        hoard = ("<p>Hi</p><script>const kept = []; const h = setInterval(() => { kept.push(new Uint8Array(2e7).fill(1));"
                 "if (kept.length > 45) clearInterval(h); }, 50)</script>")
        fill = ("<p>Hi</p><script>const asked = indexedDB.open('d'); asked.onupgradeneeded = () => asked.result.createObjectStore('s');"
                "asked.onsuccess = () => { for (let i = 0; i < 30; i++) { const noise = new Uint8Array(2e6);"
                "for (let j = 0; j < 2e6; j += 65536) crypto.getRandomValues(noise.subarray(j, j + 65536));"
                "asked.result.transaction('s', 'readwrite').objectStore('s').put(noise, i); } };</script>")
        for body, limit, most, word in ((hoard, "MOST_MEMORY", 600_000_000, "MB of memory"), (fill, "MOST_DISK", 40_000_000, "MB of disk")):
            with self.subTest(limit=limit), unittest.mock.patch.object(site_browser, limit, most, create=True):
                grade = site_grading.grade_site({"index.html": page(body + "<button>Wait</button>")})
                self.assertEqual(grade["works"], "BROKEN")
                self.assertIn(word, grade.get("why", ""))

    def test_the_work_of_the_grader_is_not_charged_to_the_page(self):
        busy = "(() => { const ends = performance.now() + 9000; while (performance.now() < ends); })(), "
        self.enterContext(unittest.mock.patch.object(site_browser, "PAGE_SECONDS", 1.5))
        self.enterContext(unittest.mock.patch.object(site_grading, "LOOKS", busy + site_grading.LOOKS))
        grade = site_grading.grade_site({"index.html": page("<button onclick='this.textContent = 1'>Go</button>")})
        self.assertEqual(grade["works"], "works", grade)

    def test_a_grader_that_runs_over_its_own_budget_does_not_blame_the_page(self):
        self.enterContext(unittest.mock.patch.object(site_browser, "STEP_SECONDS", 3))
        self.enterContext(unittest.mock.patch.object(site_grading, "LOOKS", "(() => { for (;;); })()"))
        grade = site_grading.grade_site({"index.html": page("<button>Go</button>")})
        self.assertEqual(grade["works"], "not graded", grade)

    def test_a_page_of_ten_thousand_paragraphs_works(self):
        many = "".join(f"<p>Line {number}</p>" for number in range(10_000))
        grade = site_grading.grade_site({"index.html": page("<button onclick='this.textContent = 1'>Go</button>" + many)})
        self.assertEqual((grade["works"], grade["looks"] and grade["looks"]["findings"]), ("works", {}), grade)

    def when_clicked(self, happens) -> None:
        self.enterContext(unittest.mock.patch.object(site_browser.Browser, "click", lambda browser, x, y: happens(browser)))

    def test_a_browser_that_closes_by_itself_is_not_the_fault_of_the_page(self):
        def close(browser):
            os.killpg(browser.process.pid, signal.SIGKILL)
            browser.process.wait(10)
            browser.run("1")

        self.when_clicked(close)
        grade = site_grading.grade_site({"index.html": page("<button>Go</button>")})
        self.assertEqual(grade["works"], "not graded", grade)
        self.assertIn("not the page, 3 times: the browser closed by itself", grade["why"])

    def test_a_page_that_crashes_is_broken(self):
        self.when_clicked(lambda browser: browser.call("Page.crash"))
        grade = site_grading.grade_site({"index.html": page("<button>Go</button>")})
        self.assertEqual((grade["works"], grade.get("why")), ("BROKEN", "the page crashed"))

    def test_looks_never_hide_a_broken_button(self):
        grade = site_grading.grade_site({"index.html": page("<h1>Lovely</h1><button>Dead</button>")})
        self.assertEqual(grade["works"], "BROKEN")
        self.assertEqual(grade["looks"]["clean checks"], grade["looks"]["checks"])
        shown = site_grading.site_text("x", grade)
        self.assertIn("works: BROKEN", shown)
        self.assertIn("looks: 7 of 7 checks clean", shown)
        self.assertIsNone(grade["opinion"])


GRADES_A_SITE = f"""import sys
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
import site_grading
site_grading.grade_site({{"index.html": b"<button>One</button><button>Two</button><button>Three</button>"}})"""


@unittest.skipUnless(site_browser.find_browser() and os.path.isdir("/proc/self"), "needs a browser and /proc")
class StoppedFromOutside(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.environment = {**os.environ, "TMPDIR": str(self.folder)}
        self.groups: set = set()

    def browsers(self) -> list:
        running = {}
        for place in Path("/proc").glob("[0-9]*"):
            try:
                state, _, group = (place / "stat").read_text().rpartition(")")[2].split()[:3]
                command = (place / "cmdline").read_bytes()
            except OSError:
                continue
            if f"--user-data-dir={self.folder}/arty-site-".encode() in command:
                self.groups.add(group)
            if state != "Z":
                running[int(place.name)] = group
        return [pid for pid, group in running.items() if group in self.groups]

    def waited_for(self, is_true, seconds: float = 20) -> bool:
        ends = time.monotonic() + seconds
        while not is_true() and time.monotonic() < ends:
            time.sleep(0.1)
        return is_true()

    def stopped_with(self, number: int) -> int:
        grader = subprocess.Popen([sys.executable, "-c", GRADES_A_SITE], env=self.environment, stderr=subprocess.DEVNULL)
        self.addCleanup(self.clean_up)
        self.assertTrue(self.waited_for(lambda: len(self.browsers()) > 3))
        time.sleep(1)
        grader.send_signal(number)
        return grader.wait(30)

    def clean_up(self) -> None:
        for pid in self.browsers():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                continue

    def test_a_grader_told_to_stop_leaves_no_browser_and_no_profile(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number.name):
                self.assertEqual(self.stopped_with(number), 128 + number)
                self.assertEqual((self.browsers(), list(self.folder.glob("arty-site-*"))), ([], []))

    def test_the_documented_command_clears_up_after_a_killed_grader(self):
        self.assertEqual(self.stopped_with(signal.SIGKILL), -signal.SIGKILL)
        told = (Path(__file__).resolve().parents[1] / "docs" / "scores.md").read_text(encoding="utf-8")
        command = re.search(r"```bash\n([^`]*arty-site-[^`]*)```", told)
        self.assertIsNotNone(command)
        subprocess.run(["bash", "-c", command[1]], env=self.environment, check=True, timeout=30)
        self.assertTrue(self.waited_for(lambda: not self.browsers()), self.browsers())
        self.assertEqual(list(self.folder.glob("arty-site-*")), [])

    def test_a_signal_that_is_ignored_stays_ignored(self):
        earlier = signal.signal(signal.SIGHUP, signal.SIG_IGN)
        self.addCleanup(signal.signal, signal.SIGHUP, earlier)
        told_to_stop_before = signal.getsignal(signal.SIGTERM)
        with site_browser.Browser({}, 60):
            self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
            self.assertNotEqual(signal.getsignal(signal.SIGTERM), told_to_stop_before)
        self.assertEqual(signal.getsignal(signal.SIGTERM), told_to_stop_before)


class FromAReply(unittest.TestCase):
    def test_a_path_that_is_not_there_is_an_error_not_a_grade(self):
        with self.assertRaises(FileNotFoundError):
            site_grading.read_site(Path("no-such-site"))

    def test_code_blocks_become_the_files_the_page_asks_for(self):
        reply = ('Here:\n```html\n<html><link rel="stylesheet" href="look.css"><script src="./app.js"></script></html>\n```\n'
                 "```css\nbody{}\n```\n```javascript\nlet a = 1\n```")
        self.assertEqual(sorted(site_grading.site_in_reply(reply)), ["app.js", "index.html", "look.css"])

    def test_a_reply_without_a_page_is_no_website(self):
        self.assertEqual(site_grading.site_in_reply("I can't make websites."), {})
        self.assertEqual(site_grading.grade_site({})["works"], "BROKEN")


if __name__ == "__main__":
    unittest.main()
