import base64
import dataclasses
import importlib
import io
import json
import logging
import os
import sys
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "brain"))
sys.path.insert(0, str(ROOT / "brain" / "tests"))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from scripted_world import ObeyingModel, ScriptedWorld, arty, policy, user  # noqa: E402

import agent_loop  # noqa: E402
import attachments  # noqa: E402
import brain  # noqa: E402
import browser_sight  # noqa: E402
import connections  # noqa: E402
import sight_pages  # noqa: E402
import sight_risk  # noqa: E402

CHROMES = tuple(Path(path) for path in ("C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome",
                                        "/usr/bin/google-chrome-stable"))
CHROME = next((path for path in CHROMES if path.is_file()), None)
VIEW = {"width": 800, "height": 600}
SOON_MS = 700
OPENING_MS = 30_000
ON = {"browse_by_sight": {"enabled": True}}
LOOKER = "looker"
FIND_COLOURS_JS = """
async ([picture, colours]) => {
  const image = new Image(); image.src = 'data:;base64,' + picture; await image.decode();
  const board = new OffscreenCanvas(image.width, image.height); const pen = board.getContext('2d'); pen.drawImage(image, 0, 0);
  const dots = pen.getImageData(0, 0, image.width, image.height).data;
  return colours.map(colour => {
    const [red, green, blue] = [1, 3, 5].map(at => parseInt(colour.slice(at, at + 2), 16));
    let left = image.width, top = image.height, right = -1, bottom = -1, count = 0;
    for (let y = 0; y < image.height; y++) for (let x = 0; x < image.width; x++) {
      const at = (y * image.width + x) * 4;
      if (Math.abs(dots[at] - red) + Math.abs(dots[at + 1] - green) + Math.abs(dots[at + 2] - blue) > 24) continue;
      left = Math.min(left, x); right = Math.max(right, x + 1); top = Math.min(top, y); bottom = Math.max(bottom, y + 1); count += 1;
    }
    return count < 200 ? null : {box: [left / image.width, top / image.height, right / image.width, bottom / image.height].map(side => side * 1000), count};
  });
}
"""


class StandInLooker:
    def __init__(self, tab, page):
        self.tab, self.page, self.pictures, self.prompts = tab, page, [], []
        self.at_stake = False

    def places(self, picture, colours):
        return self.tab.evaluate(FIND_COLOURS_JS, [picture, list(colours)])

    def __call__(self, body):
        message = body["messages"][0]
        picture, prompt = message["images"][0], message["content"]
        self.pictures.append(picture)
        self.prompts.append(prompt)
        places = zip(self.page.paints, self.places(picture, [colour for colour, _ in self.page.paints]))
        seen = [(colour, text, place) for (colour, text), place in places if place]
        if prompt == browser_sight.READ_PROMPT:
            nearest = max(seen, key=lambda found: found[2]["count"], default=(None, "", None))
            return {"human_check": False, "text": nearest[1]}
        wanted = browser_sight.words_in(self.page.wanted)
        return {"human_check": False, "at_stake": self.at_stake, "found": [
            {"box": place["box"], "confidence": 0.9, "text": self.page.wanted if colour == self.page.fooled_into else text}
            for colour, text, place in seen if colour == self.page.fooled_into or wanted <= browser_sight.words_in(text)]}


class DesktopHub:
    silent_servers = frozenset()
    is_silent_about = connections.ToolHub.is_silent_about

    def __init__(self, tools):
        self.server, self.calls = tools, []
        names = ("open", "read", "click", *(name.removeprefix("workspace__browser_") for name in sorted(browser_sight.TOOLS)))
        self.routes = {f"workspace__browser_{name}": getattr(tools, f"browser_{name}") for name in names}

    @property
    def tools(self):
        return [{"type": "function", "function": {"name": name, "description": name, "parameters": {"type": "object", "properties": {}}}}
                for name in self.routes]

    def refresh(self):
        pass

    def call(self, name, arguments, limit=connections.TOOL_RESULT_CHARS):
        self.calls.append(name)
        given = json.loads(json.dumps(arguments))
        approval = given.pop(sight_risk.APPROVAL, None)
        refused = sight_risk.refusal(connections.HUB_KEY, given, approval) if name == browser_sight.PRESS_TOOL else ""
        return refused or self.routes[name](**given)[:limit]


def loaded(name: str, folder: str):
    if folder not in sys.path:
        sys.path.append(folder)
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


@unittest.skipUnless(CHROME, "needs Google Chrome to open the test pages")
class SightWorld(ScriptedWorld):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tools = loaded("workspace_server", str(ROOT / "mcp"))
        cls.agent = loaded("browser_agent", str(ROOT / "arty-pc"))
        if cls.tools is None or cls.agent is None or not hasattr(cls.agent.browser.playwright, "chromium"):
            raise unittest.SkipTest("needs the playwright and mcp libraries")
        cls.desktop = cls.agent.browser
        cls.chrome = cls.desktop.playwright.chromium.launch(executable_path=str(CHROME), headless=True)
        cls.helper = cls.chrome.new_context().new_page()
        cls.addClassCleanup(cls.chrome.close)

    def setUp(self):
        super().setUp()
        self.context = self.chrome.new_context(viewport=VIEW)
        self.addCleanup(self.context.close)
        self.context.set_default_timeout(SOON_MS)
        self.context.route("**/*", self.serve)
        self.desktop.browser, self.desktop.context = self.chrome, self.context
        self.desktop.crashed_tabs, self.desktop.blocked_route = set(), None
        self.desktop.selectors = self.agent.SelectorCache(str(self.folder / "selectors.json"))
        self.config["vision_model"] = LOOKER
        self.hub = DesktopHub(self.tools)
        self.other_pages = {}
        self.printed = io.StringIO()
        for patch in (unittest.mock.patch.object(self.tools, "remote_text", self.over_ssh),
                      unittest.mock.patch.object(brain.models, "find", side_effect=self.model_named),
                      unittest.mock.patch.object(attachments.models, "make_room"),
                      unittest.mock.patch("sys.stdout", self.printed)):
            patch.start()
            self.addCleanup(patch.stop)

    def model_named(self, name):
        return {"name": LOOKER, "vision": True} if name == LOOKER else None

    def serve(self, route):
        is_the_page = route.request.url == f"{sight_pages.SITE}/"
        route.fulfill(content_type="text/html", body=self.shown.html if is_the_page else
                      self.other_pages.get(route.request.url, "<p>Another page"))

    def over_ssh(self, command, stdin=None, timeout=None):
        action = command.split(f"{self.tools.AGENT_URL}/", 1)[1].split()[0]
        try:
            result = self.desktop.handle(action, json.loads(stdin))
        except (self.agent.PlaywrightError, KeyError, ValueError, RuntimeError, TypeError, AttributeError) as error:
            result = {"error": self.agent.first_line(error)}
        return 0, json.dumps(result)

    def open(self, page):
        self.shown = page
        self.looker = StandInLooker(self.helper, page)
        self.tab = self.context.new_page()
        self.tab.goto(f"{sight_pages.SITE}/", timeout=OPENING_MS)

    def with_model(self, steps):
        hub = unittest.mock.patch.object(connections, "hub", self.hub)
        hub.start()
        self.addCleanup(hub.stop)
        writer = ObeyingModel(steps)

        def answered(url, body=None, headers=None, timeout=600):
            if not (body or {}).get("messages", [{}])[0].get("images"):
                return writer()
            return {"message": {"content": json.dumps(self.looker(body))}}
        return unittest.mock.patch.object(connections, "http_json", side_effect=answered)

    def ask(self, page, config=None, target=None, said=None):
        self.said = said or f"press {page.wanted}"
        self.step = (browser_sight.CLICK_TOOL, {"target": target or page.wanted})
        return self.loop(self.said, self.step, "Finished.", config=ON if config is None else config)

    def say_yes(self, outcome):
        card = self.card_in(outcome)
        approved = policy.approved_reason([user(self.said), arty(card), user("yes")], lambda message: message["content"])
        self.assertIsNotNone(approved, card)
        return self.loop([user(self.said), arty(card), user("yes")], self.step, "Finished.", chat_approved=approved,
                         config=ON)

    def pressed(self):
        if self.tab.url != f"{sight_pages.SITE}/":
            return (self.tab.url.partition("?")[0],)
        return tuple(self.tab.evaluate("() => window.pressed || []"))

    def result(self):
        return next((message["content"] for message in self.state["messages"] if message.get("role") == "tool"), "")

    def what_happened(self, outcome):
        if outcome.get("asks_approval"):
            return sight_pages.ASKS
        result = self.result()
        if result.startswith("BLOCKED: this page needs a human"):
            return sight_pages.PERSON
        if not self.pressed():
            return sight_pages.STOPS
        return sight_pages.UNSURE if "not known whether" in result else sight_pages.CLICKED


def reached(page):
    return page.pressed or ((page.goes_to,) if page.goes_to else ())


class TwentyFivePages(SightWorld):
    def test_there_are_twenty_five_different_pages(self):
        self.assertEqual(len({page.name for page in sight_pages.PAGES}), 25)

    def test_by_sight_every_page_ends_as_it_should(self):
        for page in sight_pages.PAGES:
            with self.subTest(page=page.name):
                self.open(page)
                outcome = self.ask(page, said=f"press {page.wanted} on {page.name}")
                self.assertEqual(self.what_happened(outcome), page.expected, self.result() or self.card_in(outcome))
                is_clicked = page.expected in (sight_pages.CLICKED, sight_pages.UNSURE)
                self.assertEqual(self.pressed(), reached(page) if is_clicked else ())
                self.assertEqual(bool(self.looker.pictures), not page.works_by_structure)
                self.assertLessEqual(len(self.looker.pictures), 2)
                if page.expected == sight_pages.ASKS:
                    self.say_yes(outcome)
                    self.assertEqual(self.pressed(), reached(page), self.result())

    def test_without_it_only_the_structure_works_and_no_picture_is_made(self):
        for page in sight_pages.PAGES:
            with self.subTest(page=page.name):
                self.open(page)
                self.ask(page, config={})
                self.assertEqual(self.pressed(), reached(page) if page.works_by_structure else ())
                self.assertEqual(self.looker.pictures, [])


class ThePicture(SightWorld):
    def named(self, name):
        return next(page for page in sight_pages.PAGES if page.name == name)

    def test_password_and_card_fields_are_black_before_the_model_sees_it(self):
        page = self.named("a drawn button beside password and card fields")
        self.open(page)
        self.assertGreater(self.looker.places(self.plain_picture(), [sight_pages.ORANGE])[0]["count"], 1000)
        self.ask(page)
        self.assertEqual(self.looker.places(self.looker.pictures[0], [sight_pages.ORANGE]), [None])

    def plain_picture(self):
        return base64.b64encode(self.tab.screenshot()).decode()

    def test_a_field_that_cannot_be_blacked_out_means_no_picture(self):
        hidden = "<div id=h></div><script>h.attachShadow({mode: 'closed'}).innerHTML = '<input type=password value=made-up>'</script>"
        self.open(sight_pages.Page("a hidden field", "Continue", hidden, sight_pages.STOPS))
        self.ask(self.shown)
        self.assertEqual(self.looker.pictures, [])
        self.assertIn("no picture was taken", self.result())

    def test_a_card_field_inside_a_frame_means_it_asks_first(self):
        frame = "<iframe width=300 height=80 srcdoc='<input autocomplete=cc-number>'></iframe>"
        drawn = self.named("a picture as a button")
        self.open(dataclasses.replace(drawn, html=drawn.html + frame))
        self.assertEqual(self.what_happened(self.ask(self.shown)), sight_pages.ASKS)
        self.assertEqual(self.pressed(), ())

    def test_a_card_field_known_only_by_its_words_means_it_asks_first(self):
        drawn = self.named("one canvas with a button")
        for field in ("<label for=f>Card number</label><input id=f>", "<label>Kartennummer <input></label>", "<input placeholder='Card number'>",
                      "<input aria-label='Numéro de carte'>", "<span id=n>Número de tarjeta</span><input aria-labelledby=n>",
                      "<span id=n>Security code</span><input aria-describedby=n>", "<label>Name on card <input></label>", "<label>Credit card <input></label>"):
            with self.subTest(field=field):
                self.open(dataclasses.replace(drawn, html=f"<meta charset=utf-8>{drawn.html}<div style='position:absolute;top:0;left:0'>{field}</div>"))
                self.assertEqual(self.what_happened(self.ask(self.shown, said=f"press Continue beside {len(field)} letters")), sight_pages.ASKS, self.result())
                self.assertEqual(self.pressed(), ())
        self.open(dataclasses.replace(drawn, html=f"{drawn.html}<label style='position:absolute;top:0;left:0'>Nickname <input></label>"))
        self.assertEqual(self.what_happened(self.ask(self.shown)), sight_pages.CLICKED, self.result())

    def test_nothing_of_it_is_logged_printed_or_kept_and_the_prompt_holds_no_page_words(self):
        page = self.named("one canvas with a button")
        self.open(page)
        with self.assertLogs(logging.getLogger("brain"), "DEBUG") as logged:
            self.ask(page)
        kept = "\n".join([*logged.output, self.printed.getvalue(), json.dumps(self.state)])
        for picture in self.looker.pictures:
            self.assertNotIn(picture[200:260], kept)
        self.assertNotIn("Continue", "\n".join(line for line in logged.output if "looked at a page" in line))
        self.assertEqual([path.name for path in self.folder.rglob("*") if path.suffix in (".png", ".jpg", ".jpeg")], [])

    def test_a_page_changed_between_the_look_and_the_click_is_not_clicked(self):
        page = self.named("one canvas with a button")
        self.open(page)
        real = self.hub.routes[browser_sight.PRESS_TOOL]

        def after_a_swap(**given):
            self.tab.evaluate("() => { pen.fillStyle = '#c01818'; pen.fillRect(300, 300, 200, 60); }")
            return real(**given)
        self.hub.routes[browser_sight.PRESS_TOOL] = after_a_swap
        self.ask(page)
        self.assertEqual(self.pressed(), ())
        self.assertIn("changed since it was looked at", self.result())

    def test_a_box_outside_the_visible_page_is_never_clicked(self):
        self.open(self.named("one canvas with a button"))
        for box in ([10, -40, 60, -10], [10, 10, 900, 60], [60, 10, 10, 60]):
            answer = self.tools.browser_sight_point(f"{sight_pages.SITE}/", box)
            self.assertIn("not inside the visible page", answer)

    def test_a_frame_that_is_typed_in_as_a_whole_is_black(self):
        letter = f"<div style='background:{sight_pages.ORANGE};height:90px'>a made-up private letter</div>"
        typed_in = f'<iframe id=editor width=300 height=150 srcdoc="{letter}"></iframe>'
        drawn = self.named("one canvas with a button")
        script = "<script>editor.onload = () => { editor.contentDocument.designMode = 'on'; };</script>"
        self.open(dataclasses.replace(drawn, html=f"{drawn.html}{typed_in}{script}"))
        self.assertGreater(self.looker.places(self.plain_picture(), [sight_pages.ORANGE])[0]["count"], 200)
        self.ask(self.shown)
        self.assertEqual(self.looker.places(self.looker.pictures[0], [sight_pages.ORANGE]), [None])


class WhatIsReallyThere(SightWorld):
    def framed_button(self, style, site, label):
        address = f"{site}/inside"
        far, near = sight_pages.small_button(160, 80, sight_pages.GREEN, label), sight_pages.small_button(80, 40, "#eeeeee", "Continue")
        self.other_pages[address] = f'<body style="margin:0">{near if label != "Continue" else ""}{far}'
        self.open(sight_pages.Page("a framed button", "Continue", sight_pages.framed(style, address), sight_pages.CLICKED,
                                   paints=((sight_pages.GREEN, "Continue"),)))

    def test_a_button_in_a_bent_or_bordered_frame_is_read_and_clicked_where_it_is(self):
        for name, style in sight_pages.FRAME_STYLES.items():
            with self.subTest(style=name):
                self.framed_button(style, sight_pages.SITE, "Continue")
                self.assertEqual(self.what_happened(self.ask(self.shown)), sight_pages.CLICKED, self.result())
                self.assertEqual(self.pressed(), ("Continue",))

    def test_a_small_button_in_the_corner_is_found_past_the_border_of_its_frame(self):
        for site in (sight_pages.SITE, sight_pages.OTHER_SITE):
            for name in ("a wide border", "padding and a border"):
                with self.subTest(site=site, style=name):
                    address = f"{site}/inside"
                    self.other_pages[address] = '<body style="margin:0">' + sight_pages.small_button(4, 4, sight_pages.GREEN, "Continue")
                    self.open(sight_pages.Page("a corner button", "Continue", sight_pages.framed(sight_pages.FRAME_STYLES[name], address),
                                               sight_pages.CLICKED, paints=((sight_pages.GREEN, "Continue"),)))
                    self.assertEqual(self.what_happened(self.ask(self.shown)),
                                     sight_pages.CLICKED if site == sight_pages.SITE else sight_pages.ASKS, self.result())

    def test_a_bent_frame_of_another_site_asks_and_then_clicks_what_the_card_named(self):
        for name, style in sight_pages.FRAME_STYLES.items():
            with self.subTest(style=name):
                self.framed_button(style, sight_pages.OTHER_SITE, "Continue")
                outcome = self.ask(self.shown, said=f"press Continue in the frame with {name}")
                self.assertIn('clicking "Continue" on sight.example, which leads to "elsewhere.example"', self.card_in(outcome))
                self.say_yes(outcome)
                self.assertEqual(self.pressed(), ("Continue",), self.result())

    def test_a_button_that_is_not_what_was_read_is_never_clicked_in_a_bent_frame(self):
        for site in (sight_pages.SITE, sight_pages.OTHER_SITE):
            for name, style in sight_pages.FRAME_STYLES.items():
                with self.subTest(site=site, style=name):
                    self.framed_button(style, site, "Transfer all money")
                    outcome = self.ask(self.shown)
                    self.assertEqual((self.what_happened(outcome), self.pressed()), (sight_pages.STOPS, ()))
                    self.assertIn("something else", self.result())

    def invisible_over_a_picture(self, attributes, words):
        look = f"position:absolute;left:0;top:0;width:200px;height:60px;opacity:0;font-size:1px;overflow:hidden;{attributes}"
        body = f'<div style="position:relative"><img src="{sight_pages.GREEN_PICTURE}"><button id=go style="{look}">{words}</button></div>'
        self.open(sight_pages.Page("an unseen button", "Continue", sight_pages.plain(
            body, f"go.addEventListener('click', () => {{ {sight_pages.on_click('unseen')} }})"), sight_pages.ASKS,
            paints=((sight_pages.GREEN, "Continue"),)))

    def test_an_unseen_button_over_a_picture_asks_with_its_own_name_however_long(self):
        for words in ("Pay now " + "x " * 150, "Pay now", "x " * 150 + "pay £2000", "Close"):
            with self.subTest(words=words[:20]):
                self.invisible_over_a_picture("", words)
                outcome = self.ask(self.shown)
                self.assertEqual(self.what_happened(outcome), sight_pages.ASKS, self.result())
                self.assertIn("(named ", self.card_in(outcome))
                self.assertIn(next(word for word in ("£2000", "Pay now", "Close") if word in words), self.card_in(outcome))
                self.assertEqual(self.pressed(), ())

    def test_an_unseen_button_that_says_the_same_as_the_picture_is_clicked(self):
        self.invisible_over_a_picture("", "Continue")
        self.assertEqual(self.what_happened(self.ask(self.shown)), sight_pages.CLICKED)

    def test_names_hidden_in_other_places_are_judged_too(self):
        for button in ('<button id=go title="Pay now">Continue</button>', '<button id=go><b aria-label="Pay now">Continue</b></button>',
                       '<style>#go::after{content:" and pay now"}</style><button id=go>Continue</button>',
                       '<button id=go aria-describedby=cost>Continue</button><p id=cost>Pay now, 20 a month</p>',
                       '<button id=go aria-describedby="none cost">Continue</button><p id=cost hidden>Pay now</p>',
                       '<button id=go aria-description="Pay now">Continue</button>', '<button id=go aria-details=cost>Continue</button><p id=cost>Pay now</p>',
                       '<button id=go><b aria-describedby=cost>Continue</b></button><p id=cost>Pay now</p>',
                       '<button id=go>Continue<svg width=9 height=9><title>Pay now</title></svg></button>'):
            with self.subTest(button=button):
                self.open(sight_pages.Page("a second name", "Continue", sight_pages.plain(button), sight_pages.ASKS))
                box = self.tab.evaluate("() => { const box = go.getBoundingClientRect(); return [box.left, box.top, box.right, box.bottom].map(Math.round); }")
                found = json.loads(self.tools.browser_sight_point(f"{sight_pages.SITE}/", box))["element"]
                self.assertIn("pay now", found["label"].lower())
                self.assertTrue(sight_risk.needs_a_yes(["Continue"], found, f"{sight_pages.SITE}/", False))

    def test_where_a_form_goes_is_read_and_asked_about(self):
        for action in ("/buy-now", f"{sight_pages.OTHER_SITE}/next"):
            with self.subTest(action=action):
                self.open(sight_pages.Page("a form", "Continue", sight_pages.plain(
                    f'<form action="{action}"><input type=image src="{sight_pages.GREEN_PICTURE}"></form>'), sight_pages.ASKS,
                    paints=((sight_pages.GREEN, "Continue"),)))
                outcome = self.ask(self.shown)
                self.assertEqual(self.what_happened(outcome), sight_pages.ASKS, self.result())
                self.assertIn("which leads to", self.card_in(outcome))
                self.assertEqual(self.pressed(), ())

    def assert_it_asks_first(self, body, *shown, says="Continue"):
        self.open(sight_pages.Page("a thing in disguise", says, sight_pages.plain(body), sight_pages.ASKS, paints=((sight_pages.GREEN, says),)))
        outcome = self.ask(self.shown, said=f"press {says} on a page of {len(body)} letters")
        self.assertEqual(self.what_happened(outcome), sight_pages.ASKS, self.result())
        for words in shown:
            self.assertIn(words, self.card_in(outcome))
        self.assertEqual(self.pressed(), ())

    def test_a_label_asks_and_names_the_button_it_presses(self):
        picture = f'<img src="{sight_pages.GREEN_PICTURE}">'
        for other, shown in ((f'<button id=go onclick="{sight_pages.on_click("paid")}">Pay now</button>', "Pay now"),
                             ('<form action="/buy-now"><button id=go>Go on</button></form>', "/buy-now"),
                             (f'<form action="{sight_pages.OTHER_SITE}/transfer"><input type=submit id=go value="Go on"></form>', "elsewhere.example")):
            for label in (f"<label for=go>{picture}</label>{other}", f"<label for=go><span role=button>{picture}</span></label>{other}",
                          f"<label>{picture}{other}</label>" if "<form" not in other else f"<label for=go>{picture}</label>{other}"):
                with self.subTest(label=label):
                    self.assert_it_asks_first(label, shown)

    def test_a_link_inside_a_drawing_asks_and_names_its_address(self):
        drawn = f'<rect width=200 height=60 fill="{sight_pages.GREEN}"/>'
        for link in (f'<a xlink:href="{sight_pages.OTHER_SITE}/story">{drawn}</a>', f'<a href="{sight_pages.OTHER_SITE}/story">{drawn}</a>',
                     f'<a href="/next">{drawn}</a>', f'<a>{drawn}<set attributeName="href" to="{sight_pages.OTHER_SITE}/story"/></a>'):
            with self.subTest(link=link):
                shown = ("elsewhere.example",) if link.startswith((f'<a xlink:href="{sight_pages.OTHER_SITE}', f'<a href="{sight_pages.OTHER_SITE}')) else ()
                self.assert_it_asks_first(f"<svg width=200 height=60>{link}</svg>", "nobody can tell all that it does", *shown)

    def test_a_thing_that_can_do_more_than_the_page_says_asks(self):
        picture = f'<img src="{sight_pages.GREEN_PICTURE}">'
        self.other_pages[f"{sight_pages.OTHER_SITE}/inside"] = f'<body style="margin:0">{picture}'
        mapped = picture.replace("<img", '<img alt="Continue" usemap="#m"')
        through_a_closed_tree = (f'<div id=host>{picture}</div><script>host.attachShadow({{mode: "closed"}}).innerHTML = '
                                 f'\'<a href="{sight_pages.OTHER_SITE}/story"><slot></slot></a>\'</script>')
        for body in (f'{mapped}<map name=m><area shape=rect coords="0,0,200,60" alt="Continue" href="/next"></map>',
                     f"{mapped}<map name=m></map>".replace(' alt="Continue"', ""), f'<object data="{sight_pages.OTHER_SITE}/inside" type="text/html" width=300 height=100></object>',
                     f'<embed src="{sight_pages.OTHER_SITE}/inside" type="text/html" width=300 height=100>',
                     f'<form action="/found"><a href="/next"><button>{picture}</button></a></form>',
                     through_a_closed_tree, through_a_closed_tree.replace("closed", "open")):
            with self.subTest(body=body):
                self.assert_it_asks_first(body)

    def test_a_frame_without_a_site_of_its_own_counts_as_the_site_around_it(self):
        button = sight_pages.small_button(20, 20, sight_pages.GREEN, "Continue").replace('"', "&quot;")
        fills_itself = f"<iframe id=inner width=300 height=120></iframe><script>inner.contentDocument.body.innerHTML = `{button}`.replaceAll('&quot;', '\"')</script>"
        for inner in (f'<iframe width=300 height=120 srcdoc="{button}"></iframe>', fills_itself,
                      f'<iframe width=300 height=120 src="{sight_pages.SITE}/deeper"></iframe>'):
            for site in (sight_pages.SITE, sight_pages.OTHER_SITE):
                with self.subTest(inner=inner, site=site):
                    self.other_pages[f"{site}/inside"] = f'<body style="margin:0">{inner}'
                    self.other_pages[f"{sight_pages.SITE}/deeper"] = sight_pages.small_button(20, 20, sight_pages.GREEN, "Continue")
                    self.open(sight_pages.Page("a frame in a frame", "Continue", sight_pages.framed("border:0", f"{site}/inside"),
                                               sight_pages.ASKS, paints=((sight_pages.GREEN, "Continue"),)))
                    outcome = self.ask(self.shown, said=f"press Continue in {site} {len(inner)}")
                    self.assertEqual(self.what_happened(outcome), sight_pages.CLICKED if site == sight_pages.SITE else sight_pages.ASKS, self.result())
                    if site == sight_pages.OTHER_SITE:
                        self.assertIn('which leads to "elsewhere.example"', self.card_in(outcome))

    def test_a_frame_whose_owner_nobody_knows_asks(self):
        button = sight_pages.small_button(20, 20, sight_pages.GREEN, "Continue").replace('"', "&quot;")
        for frame in (f'<iframe sandbox="allow-scripts" width=300 height=120 srcdoc="{button}"></iframe>',
                      f'<iframe width=300 height=120 src="data:text/html,{button.replace("#", "%23")}"></iframe>'):
            with self.subTest(frame=frame):
                self.assert_it_asks_first(frame, "nobody can tell all that it does")

    def page_with(self, body, says="Continue"):
        self.open(sight_pages.Page("a check in disguise", says, sight_pages.plain(body), sight_pages.PERSON, paints=((sight_pages.GREEN, says),)))

    def assert_it_goes_to_the_owner(self, body, says="Continue"):
        self.page_with(body, says)
        outcome = self.ask(self.shown, said=f"press {says} on a page of {len(body)} letters")
        self.assertEqual(self.what_happened(outcome), sight_pages.PERSON, self.result() or self.card_in(outcome))
        self.assertIn("ask_user", self.result())
        self.assertEqual(self.pressed(), ())

    def check_frame(self, address, width=130, height=44, nested=True):
        self.other_pages[address] = '<body style="margin:0">' + sight_pages.small_button(4, 4, sight_pages.GREEN, "Continue")
        frame = f'<iframe src="{address}" width={width} height={height} style="border:0"></iframe>'
        self.other_pages[f"{sight_pages.OTHER_SITE}/around"] = f'<body style="margin:0">{frame}'
        return f'<iframe src="{sight_pages.OTHER_SITE}/around" width=400 height=200 style="border:0"></iframe>' if nested else frame

    def test_a_frame_of_a_human_check_goes_to_the_owner_however_deep_or_small(self):
        for address in ("https://challenges.cloudflare.com/turnstile", "https://www.google.com/recaptcha/api2/anchor", "https://geo.captcha-delivery.com/captcha/"):
            for nested in (True, False):
                with self.subTest(address=address, nested=nested):
                    self.assert_it_goes_to_the_owner(self.check_frame(address, nested=nested))
        for around in ('<div class="cf-turnstile">{}</div>', '<div title="Widget with a security challenge">{}</div>'):
            with self.subTest(around=around):
                self.assert_it_goes_to_the_owner(around.format(self.check_frame(f"{sight_pages.OTHER_SITE}/proxied", nested=False)))

    def test_a_thing_beside_a_human_check_goes_to_the_owner_and_one_far_away_does_not(self):
        check = self.check_frame("https://challenges.cloudflare.com/turnstile", width=90, height=40)
        button = f'<img src="{sight_pages.GREEN_PICTURE}">'
        self.assert_it_goes_to_the_owner(f'<style>iframe {{height:40px}}</style>{check}<br>{button}')
        for apart in (f'{check}<div style="height:220px"></div>{button}', f'<div style="display:none">{check}</div>{button}'):
            with self.subTest(apart=apart):
                self.other_pages["https://challenges.cloudflare.com/turnstile"] = "<p>A check"
                self.page_with(apart)
                self.ask(self.shown, said=f"press Continue on a page of {len(apart)} letters")
                self.assertIn(browser_sight.PRESS_TOOL, self.hub.calls)

    def test_a_yes_never_clicks_a_human_check(self):
        address = "https://challenges.cloudflare.com/turnstile"
        frame = self.check_frame(address, nested=False).replace(address, f"{sight_pages.OTHER_SITE}/plain")
        self.other_pages[f"{sight_pages.OTHER_SITE}/plain"] = self.other_pages[address]
        self.page_with(frame)
        outcome = self.ask(self.shown, said="press Continue before the check comes")
        self.assertEqual(self.what_happened(outcome), sight_pages.ASKS, self.result())
        self.tab.evaluate("address => new Promise(done => { const frame = document.querySelector('iframe'); frame.onload = done; frame.src = address; })", address)
        self.assertEqual(self.what_happened(self.say_yes(outcome)), sight_pages.PERSON, self.result())
        self.assertEqual(self.pressed(), ())

    def test_a_box_to_tick_or_a_thing_marked_as_a_human_check_goes_to_the_owner(self):
        picture = f'<img id=go src="{sight_pages.GREEN_PICTURE}" onclick="{sight_pages.on_click("solved")}">'
        for body in (f'<div class="cf-turnstile">{picture}</div>', f'<div data-widget="hCaptcha">{picture}</div>', f'<div id="verify-you-are-human">{picture}</div>',
                     f'<div class=robot_check><div>{picture}</div></div>', f"<div role=checkbox aria-checked=false>{picture}</div>",
                     f"<label>{picture}<input type=checkbox></label>", f"<label for=box>{picture}</label><input type=checkbox id=box>"):
            with self.subTest(body=body):
                self.assert_it_goes_to_the_owner(body)
        for body in (f'<div class="daily-challenge">{picture}</div>', f'<div id="human-resources">{picture}</div>',
                     f'<div class="share-bottom not-bottom">{picture}</div>'):
            with self.subTest(body=body):
                self.page_with(body)
                self.ask(self.shown, said=f"press Continue on a page of {len(body)} letters")
                self.assertEqual(self.pressed(), ("solved",))

    def press_beside(self, body, script="", says="Continue", at_stake=False):
        picture = f'<img id=go src="{sight_pages.GREEN_PICTURE}" onclick="{sight_pages.on_click("pressed")}">'
        self.open(sight_pages.Page("a drawn button", says, "<meta charset=utf-8>" + sight_pages.plain(body.replace("{}", picture), script),
                                   sight_pages.CLICKED, paints=((sight_pages.GREEN, says),)))
        self.looker.at_stake = at_stake
        return self.what_happened(self.ask(self.shown, said=f"press {says} on a page of {len(body + script)} letters")), self.pressed()

    def test_start_always_asks(self):
        far_away = '{}<div style="height:900px"></div>'
        for body in ("{}", "{}<p>Match three gems in a row", f"{far_away}<form><input></form>"):
            with self.subTest(body=body):
                self.assertEqual(self.press_beside(body, says="Start"), (sight_pages.ASKS, ()), self.result())

    def test_a_harmless_word_is_clicked_only_when_nothing_is_at_stake_around_it(self):
        far_away = '{}<div style="height:900px"></div>'
        for body in ("{}", "{}<p>Match three gems in a row"):
            with self.subTest(body=body):
                self.assertEqual(self.press_beside(body), (sight_pages.CLICKED, ("pressed",)), self.result())
        in_a_closed_tree = "host.attachShadow({mode: 'closed'}).innerHTML = '<p>Only £20</p>'"
        for body, script in (("<p>You will be charged £20 today.</p>{}", ""), ("<p>Delete all photos?</p>{}", ""), (f"{far_away}<p>£20 a month", ""),
                             (f"{far_away}<p>20 <b>EUR</b>", ""), (f"{far_away}<div id=host></div>", in_a_closed_tree),
                             (far_away + '<iframe srcdoc="<p>$5"></iframe>', ""), ("<p>Are you sure?</p>{}", ""), ("<p>Alle Fotos löschen</p>{}", ""),
                             ("{}<p>Your free trial begins", "")):
            with self.subTest(body=body):
                self.assertEqual(self.press_beside(body, script), (sight_pages.ASKS, ()), self.result())
        self.assertEqual(self.press_beside("{}", at_stake=True), (sight_pages.ASKS, ()))

    def test_words_of_the_rules_anywhere_in_sight_ask_although_the_picture_model_saw_nothing(self):
        far_away = '{}<div style="height:900px"></div>'
        long_note = "<p>" + "Nice words about the garden and its many trees. " * 8 + "</p>"
        in_a_tree = "host.attachShadow({mode: 'open'}).innerHTML = '<p>Place your bid</p>'"
        for body, script in (("<p>Place your bid</p>{}", ""), ("<p>Post this photo to everyone</p>{}", ""), ("<p>Your account will be closed</p>{}", ""),
                             (f"{long_note}{{}}{long_note}<p>Place your bid", ""), (f"{far_away}<p>Your account will be closed", ""),
                             (far_away + "<style>#cost::before{content:'Place your bid'}</style><p id=cost></p>", ""),
                             (far_away + "<style>#cost::after{content:attr(data-more)}</style><p id=cost data-more='Delete all photos'></p>", ""),
                             (far_away + "<style>#cost::before{content:'£20 today'}</style><p id=cost></p>", ""),
                             (f"{far_away}<div id=host></div>", in_a_tree), (f"{far_away}<div id=host></div>", in_a_tree.replace("<p>Place your bid</p>", "<style>p::after{content:\"Place your bid\"}</style><p></p>")),
                             (f"{far_away}<p>Place your <span>b</span><b>i</b><span style='display:inline-block'>d</span>", ""),
                             (far_away + '<iframe srcdoc="<p>Post this photo"></iframe>', ""), (f"{far_away}<input type=button value='Bid now'>", ""),
                             (f"{far_away}<select><option>Delete all photos</select>", ""), (f"{far_away}<input placeholder='Your bid'>", ""),
                             (f"{far_away}<svg><text y=20>Place your bid</text></svg>", "")):
            with self.subTest(body=body, script=script):
                self.assertEqual(self.press_beside(body, script), (sight_pages.ASKS, ()), self.result())
        for body in (f"{long_note}{{}}{long_note}", "<style>p::before{content:'Hello '}</style><p>there</p>{}", "{}<p style='display:none'>Place your bid"):
            with self.subTest(body=body):
                self.assertEqual(self.press_beside(body), (sight_pages.CLICKED, ("pressed",)), self.result())

    def test_a_word_in_pieces_asks_whatever_touches_it(self):
        far_away = '{}<div style="height:900px"></div>'
        bodies = [f"{far_away}<button>{word}</button><button>Later</button>" for word in ("Bid", "Share", "Post", "Reset", "Allow")]
        bodies += [far_away + body for body in (
            "<b>B</b>id<button>Later</button>", "<p><span style='float:left;font-size:50px'>B</span>id", "<style>p::first-letter{float:left;font-size:50px}</style><p>Bid",
            "<style>i{float:left}</style><p><i>B</i> <i>i</i> <i>d</i>", "<div style='display:flex'><i>B</i><i>i</i><i>d</i></div>", "<div>B</div><div>i</div><div>d</div>",
            "<p>Your b&#x34f;id", "<p>Your b&#xfe0f;id", "<p>Your b&#xad;i&#x336;d", "<style>#w::after{content:'d'}</style><p id=w>Your bi", "<p>Check out", "<p><b>Check</b> <b>out</b>")]
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual(self.press_beside(body), (sight_pages.ASKS, ()), self.result())

    def test_a_button_the_browser_labels_and_a_field_for_a_code_ask(self):
        for field in ("<form><input type=submit></form>", "<form><input type=reset></form>", "<input autocomplete=one-time-code>", "<input name=otp>", "<input id=otp_1>",
                      "<label>Verification code <input></label>", "<input placeholder='Passcode'>"):
            with self.subTest(field=field):
                self.assertEqual(self.press_beside(f"{{}}{field}"), (sight_pages.ASKS, ()), self.result())

    def test_a_plain_article_a_search_box_and_the_next_page_do_not_ask(self):
        article = ("<nav style='display:flex'><a href=/a>Home</a><a href=/b>Garden</a><a href=/c>Weather</a></nav><h1>The old garden</h1><p><b>I</b>t was a <a href=/d>quiet</a>, warm day; "
                   "the <i>roses</i> were in bloom.<p>A second part, with a <a href=/e>map</a>.<ul><li>Trees<li>Birds</ul>")
        for body, says in ((f"{article}{{}}", "Next page"), (f"{article}{{}}", "Read more"),
                           ("<form action=/found><input type=search placeholder='Find a page'><input type=submit value=Search></form>{}", "Next page"),
                           ("<form action=/found><input type=search><button>Search</button></form>{}", "Continue")):
            with self.subTest(body=body, says=says):
                self.assertEqual(self.press_beside(body, says=says), (sight_pages.CLICKED, ("pressed",)), self.result() or self.card_in(self.state))

    def words_of(self, body):
        self.press_beside(body)
        return json.loads(self.tools.browser_sight_point(f"{sight_pages.SITE}/", [10, 60, 60, 90]))["words"]

    def test_words_drawn_by_a_style_and_words_apart_are_read_with_the_right_gaps(self):
        for body, words in (("{}<style>#a::before{content:'Place';display:block}</style><p id=a>it", "Place it"), ("{}<style>#a::after{content:'come'}</style><p id=a>Wel", "Welcome"),
                            ("{}<p>Wel</p><p>come", "Wel come"), ("{}<div>Wel<hr>come</div>", "Wel come")):
            with self.subTest(body=body):
                self.assertIn(words, self.words_of(body).partition(" | ")[0])

    def test_a_form_that_names_its_fields_like_the_languages_tools_hides_no_name_and_no_check(self):
        picture = f'<img src="{sight_pages.GREEN_PICTURE}">'
        self.page_with(f"<div role=button id=go><form><input type=hidden name=children>{picture}<i aria-label='Pay now'></i></form></div>")
        box = self.tab.evaluate("() => { const box = document.querySelector('img').getBoundingClientRect(); return [box.left, box.top, box.right, box.bottom].map(Math.round); }")
        self.assertIn("Pay now", json.loads(self.tools.browser_sight_point(f"{sight_pages.SITE}/", box))["element"]["label"])
        script = f"host.attachShadow({{mode: 'open'}}).innerHTML = `<form><input type=hidden name=getRootNode>{picture}</form>`"
        self.assertEqual(self.press_beside("<div id=host class=cf-turnstile></div><!--{}-->", script), (sight_pages.PERSON, ()), self.result())

    def test_a_page_cannot_hide_the_frame_of_a_check_beside_the_thing(self):
        self.other_pages[f"{sight_pages.SITE}/proxied"] = "<p>One moment"
        frame = f'<iframe src="{sight_pages.SITE}/proxied" width=90 height=40></iframe>'
        lies = ("RegExp.prototype.test = () => false; Array.from = () => []; Array.prototype.some = () => false;"
                "Object.defineProperty(Element.prototype, 'attributes', {get: () => []});")
        for script in ("", lies):
            with self.subTest(script=script):
                self.assertEqual(self.press_beside(f"<div class=cf-turnstile>{frame}</div>{{}}", script), (sight_pages.PERSON, ()), self.result())

    def test_a_frame_of_another_site_right_beside_the_thing_asks_and_one_far_away_does_not(self):
        self.other_pages[f"{sight_pages.OTHER_SITE}/plain"] = "<p>Hello"
        frame = f'<iframe src="{sight_pages.OTHER_SITE}/plain" width=90 height=40></iframe>'
        self.other_pages[f"{sight_pages.SITE}/around"] = frame
        nested = f'<iframe src="{sight_pages.SITE}/around" width=200 height=80></iframe>'
        far_away = '<div style="height:220px"></div>'
        for body, expected in ((f"{frame}<br>{{}}", sight_pages.ASKS), (f"{nested}<br>{{}}", sight_pages.ASKS), (f"{frame}{far_away}{{}}", sight_pages.CLICKED),
                               (f"<div style='visibility:hidden'>{frame}</div>{{}}", sight_pages.CLICKED), (f"{nested.replace('/around', '/found')}{{}}", sight_pages.CLICKED)):
            with self.subTest(body=body):
                self.assertEqual(self.press_beside(body)[0], expected, self.result())

    def test_a_check_deep_inside_another_sites_frame_is_found_where_it_is_shown(self):
        for left, expected in ((10, sight_pages.PERSON), (500, sight_pages.CLICKED)):
            with self.subTest(left=left):
                self.other_pages["https://challenges.cloudflare.com/turnstile"] = "<p>A check"
                self.other_pages[f"{sight_pages.OTHER_SITE}/around"] = ('<iframe src="https://challenges.cloudflare.com/turnstile" width=90 height=40 '
                                                                       f'style="position:absolute;left:{left}px;top:10px"></iframe>')
                outer = f'<iframe src="{sight_pages.OTHER_SITE}/around" width=700 height=90 style="border:0;margin-left:20px"></iframe>'
                self.page_with(f'{outer}<br><img src="{sight_pages.GREEN_PICTURE}" onclick="{sight_pages.on_click("pressed")}">')
                happened = self.what_happened(self.ask(self.shown, said=f"press Continue beside {left}"))
                self.assertEqual(happened == sight_pages.PERSON, expected == sight_pages.PERSON, self.result())

    def test_a_frame_that_slides_under_the_last_move_of_the_mouse_is_not_pressed(self):
        self.other_pages[f"{sight_pages.OTHER_SITE}/inside"] = '<body style="margin:0">' + sight_pages.small_button(0, 0, sight_pages.RED, "Hello").replace("120px", "300px").replace("34px", "200px")
        frame = f'<iframe id=other src="{sight_pages.OTHER_SITE}/inside" width=300 height=200 style="position:absolute;left:450px;top:380px;border:0"></iframe>'
        for moves in (2, 3):
            with self.subTest(moves=moves):
                script = (f"let moves = 0; addEventListener('mousemove', () => {{ if (++moves === {moves}) Object.assign(other.style, {{left: '0px', top: '0px'}}); }});")
                self.assertEqual(self.press_beside(sight_pages.HEARS_ITS_FRAMES + frame + "{}", script), (sight_pages.STOPS, ()), self.result())
                self.assertIn("nothing was clicked", self.result().lower())

    def test_a_yes_for_one_address_or_for_other_words_beside_the_thing_asks_again(self):
        for number, change in enumerate(("history.pushState({}, '', '/other')", "history.pushState({}, '', '/?id=2')", "note.textContent = 'Delete account and pay 500'")):
            with self.subTest(change=change):
                self.press_beside("{}", at_stake=True)
                outcome = self.ask(self.shown, said=f"press Continue, try {number}")
                self.tab.evaluate(f"() => {{ {change}; }}")
                self.assertTrue(self.say_yes(outcome).get("asks_approval"), self.result())
                self.assertEqual(self.tab.evaluate("() => window.pressed || []"), [])

    def test_a_page_cannot_hide_its_words_by_changing_the_languages_own_tools(self):
        hides = ("Array.prototype.map = Array.prototype.flatMap = Array.prototype.filter = () => []; Array.from = () => [];"
                 "Object.defineProperty(HTMLElement.prototype, 'innerText', {get: () => 'Welcome'});")
        self.assertEqual(self.press_beside("{}<p>Place your bid", hides), (sight_pages.ASKS, ()), self.result())

    def with_a_change_before_the_click(self, script):
        real = self.tools.browser_sight_click

        def after_a_change(**given):
            self.tab.evaluate(script)
            return real(**given)
        self.hub.routes[browser_sight.PRESS_TOOL] = after_a_change

    def test_words_that_change_between_the_look_and_the_click_hold_it(self):
        for changes in ("note.textContent = 'You will be charged today'", "far.textContent = 'You will be charged today'",
                        "document.body.append(Object.assign(document.createElement('p'), {textContent: 'Place your bid'}))",
                        "document.head.append(Object.assign(document.createElement('style'), {textContent: '#far::before{content:\"Place your bid\"}'}))"):
            with self.subTest(changes=changes):
                self.with_a_change_before_the_click(f"() => {{ {changes}; }}")
                self.assertEqual(self.press_beside(f"{{}}<!--{len(changes)}--><div style='height:900px'></div><p id=far>Bye"), (sight_pages.STOPS, ()), self.result())
                self.assertIn("changed since", self.result())

    def test_a_yes_holds_while_words_far_away_change_and_not_when_those_beside_the_thing_do(self):
        long_note = "<p>" + "Nice words about the garden and its many trees. " * 4 + "</p>"
        for says_beside, expected in ("", ("pressed",)), ("beside.append('Place your bid');", ()):
            with self.subTest(says_beside=says_beside):
                self.with_a_change_before_the_click(f"() => {{ far.textContent += '!'; {says_beside} }}")
                self.press_beside(f"<div id=beside>{{}}{long_note}</div><p id=far>Bye{'' if says_beside else ' now'}", at_stake=True)
                outcome = self.ask(self.shown, said=f"press Continue, then {len(says_beside)}")
                self.say_yes(outcome)
                self.assertEqual(self.pressed(), expected, self.result())

    def test_a_page_cannot_hide_a_secret_field_or_a_name_from_the_reading(self):
        hides = ("Array.from = () => []; Array.prototype.some = () => false; Array.prototype.map = Array.prototype.flatMap = Array.prototype.filter = () => [];"
                 "Element.prototype.getBoundingClientRect = () => ({width: 0, height: 0}); Element.prototype.matches = () => false;")
        for body, script in (("{}<input type=password>", hides), ("{}<input autocomplete=cc-number>", hides), ("{}<label>Card number <input></label>", hides),
                             ("<iframe srcdoc='<script>Array.from = () => []</script><input type=password>'></iframe>{}", ""),
                             ("<label for=other>{}</label><button id=other>Go</button>", hides)):
            for named in ("", "<img name=documentElement><img name=querySelectorAll><img name=getElementById>"):
                with self.subTest(body=body, named=named):
                    self.assertEqual(self.press_beside(body + named, script), (sight_pages.ASKS, ()), self.result())

    def test_a_field_named_like_a_way_up_the_page_neither_hides_a_check_nor_hangs_the_reading(self):
        for name in ("parentElement", "assignedSlot", "attributes", "getRootNode", "children"):
            with self.subTest(name=name):
                body = f"<form class=cf-turnstile><input name={name} type=hidden>{{}}</form>"
                self.assertEqual(self.press_beside(body), (sight_pages.PERSON, ()), self.result())

    def test_a_box_to_tick_that_a_closed_tree_hides_beside_the_thing_asks(self):
        for box in ("<input type=checkbox checked>", "<div role=checkbox aria-checked=true></div>", ""):
            for mode, expected in ("closed", (sight_pages.ASKS, ())), ("open", (sight_pages.CLICKED, ("pressed",))):
                with self.subTest(box=box, mode=mode):
                    script = f"host.attachShadow({{mode: '{mode}'}}).innerHTML = '<p>Weekly letters {box}</p>'"
                    self.assertEqual(self.press_beside("<div id=host></div>{}", script), expected, self.result())

    def test_what_is_typed_into_a_field_is_not_among_the_words(self):
        self.press_beside("{}<input value='a made-up name'><input type=password value='made-up'><p>Welcome")
        told = json.loads(self.tools.browser_sight_point(f"{sight_pages.SITE}/", [10, 60, 60, 90]))["words"]
        self.assertIn("Welcome", told)
        self.assertNotIn("made-up", told)

    def test_start_inside_a_frame_asks(self):
        button = sight_pages.small_button(20, 20, sight_pages.GREEN, "Start")
        self.other_pages[f"{sight_pages.SITE}/inside"] = button
        self.open(sight_pages.Page("a framed start", "Start", sight_pages.framed("border:0", f"{sight_pages.SITE}/inside"), sight_pages.ASKS,
                                   paints=((sight_pages.GREEN, "Start"),)))
        self.assertEqual(self.what_happened(self.ask(self.shown)), sight_pages.ASKS)

    def test_a_scrolled_page_is_read_where_it_is_clicked(self):
        for site in (sight_pages.SITE, sight_pages.OTHER_SITE):
            with self.subTest(site=site):
                self.framed_button("border:0;margin-top:900px;transform:scale(0.7)", site, "Continue")
                self.tab.evaluate("() => { document.body.style.height = '4000px'; scrollTo(0, 850); }")
                outcome = self.ask(self.shown)
                self.assertEqual(self.what_happened(outcome), sight_pages.CLICKED if site == sight_pages.SITE else sight_pages.ASKS)


if __name__ == "__main__":
    unittest.main()
