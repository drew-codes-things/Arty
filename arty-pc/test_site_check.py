import types

import pytest

import site_check
import site_measures
from test_browser_agent import FakeContext, FakePlaywrightError, agent, attached_browser  # noqa: F401

PAGE = "https://garden.example/"
EMPTY_CHECK = {"checked": 0, "count": 0, "failed": [], "skipped": 0}


def control(**changes):
    return {"path": "html>a", "name": "Show hours", "hints": "Show hours", "tag": "button", "type": "button", "raw": "", "href": "", "shown": True,
            "disabled": False, "download": False, "autocomplete": "", "submits": False, "chosen": False, "option": -1, "optionName": "", **changes}


def link(href, **changes):
    return control(tag="a", type="", raw=href, href=href, **changes)


@pytest.mark.parametrize("asked, reason", [
    (control(disabled=True), "switched off"),
    (control(submits=True), "sends a form"),
    (control(tag="input", type="file"), "chooses a file"),
    (control(tag="input", type="password"), "private details"),
    (control(tag="input", type="text", autocomplete="cc-number"), "private details"),
    (control(hints="Continue payNow()"), '"pay"'),
    (control(name="", hints=""), "no name"),
    (control(name="Купить", hints="Купить"), "letters I can't check"),
    (control(tag="input", type="date"), "a picker"),
    (control(tag="select", type="select-one", optionName="Delete it"), '"delete"'),
    (link("https://other.example/"), "leads off the site"),
    (link("https://garden.example/account/close"), "looks like it signs in"),
    (link("https://garden.example/tool.exe"), "downloads a file"),
    (link("mailto:sam@example.com"), "another app"),
])
def test_what_is_not_safe_is_not_tried(asked, reason):
    assert reason in site_check.why_not_tried(asked, PAGE)


@pytest.mark.parametrize("asked", [control(), link("https://www.garden.example/more"), link("#hours"), control(tag="textarea", type="textarea", hints="Message")])
def test_what_is_safe_is_tried(asked):
    if asked["raw"].startswith("#"):
        asked["href"] = PAGE + asked["raw"]
    assert site_check.why_not_tried(asked, PAGE) == ""


def measured(texts=10, **counts):
    checks = {name: {**EMPTY_CHECK, "checked": 10, "count": counts.get(name.replace(" ", "_"), 0)} for name in site_check.WEIGHTS}
    return {"checks": checks, "texts": texts, "leftOut": 0}


def test_the_looks_score_follows_the_worse_size_and_never_rounds_up_to_full_marks():
    assert site_check.looks_score({"desktop": measured(), "phone": measured()})[0] == 10
    assert site_check.looks_score({"desktop": measured(), "phone": measured(contrast=10)})[0] == 0
    assert site_check.looks_score({"desktop": measured(missing_alt_text=1)})[0] == 9
    assert site_check.looks_score({"desktop": measured(texts=0)})[0] is None
    assert site_check.looks_score({})[0] is None


def test_what_was_not_tried_or_not_clear_never_counts_in_the_works_score():
    def tried(*kinds):
        return [site_check.Tried("button", "desktop", "", kind) for kind in kinds]
    assert site_check.works_score(tried("works", "not tried", "unclear"), 0)[0] == 10
    assert site_check.works_score(tried("works", "broken"), 0)[0] == 5
    assert site_check.works_score(tried(*["works"] * 30), 1)[0] == 9
    assert site_check.works_score(tried("not tried"), 3)[0] is None


class FakeGate:
    stopped, limit = (), ""

    def __init__(self, places, certificate):
        self.places = places

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.closed = True


class FakeWindow:
    port = "1234"

    def __init__(self, binary, gate, arguments):
        self.gate, self.is_open = gate, False

    def __enter__(self):
        self.is_open = True
        return self

    def __exit__(self, *exception):
        self.is_open = False

    def close(self):
        self.is_open = False

    def trouble(self):
        return ""


@pytest.fixture
def grading(attached_browser, monkeypatch):  # noqa: F811
    browser, usual = attached_browser
    context, asked = FakeContext(open_tabs=0), {}
    browser.page()
    throwaway = types.SimpleNamespace(new_context=lambda **settings: asked.update(settings) or context, close=lambda: asked.update(let_go=True))
    browser.playwright.chromium.connect_over_cdp = lambda address: asked.update(address=address) or throwaway
    monkeypatch.setattr(agent.site_gate, "made_certificate", lambda: None)
    monkeypatch.setattr(agent.site_gate, "Gate", FakeGate)
    monkeypatch.setattr(agent.site_window, "GradingWindow", FakeWindow)

    class Check:
        def __init__(self, tab, url, is_bot_check):
            asked.update(tab=tab, url=url, window=tab.close.__self__)

        def grade(self):
            if asked.get("fails"):
                raise FakePlaywrightError("Target closed")
            return {"page": asked["url"], "problem": "", "looks": 9, "looks why": "x", "measures": {}, "works": None, "works why": "y", "tried": [],
                    "console errors": [], "errors after a stop": 0, "notes": [], "pictures": ["abc"]}
    monkeypatch.setattr(agent.site_check, "SiteCheck", Check)
    monkeypatch.setattr(agent, "own_app_hosts", lambda: frozenset({"drive.example.org"}))
    return types.SimpleNamespace(browser=browser, usual=usual, context=context, asked=asked)


def test_a_grade_uses_its_own_window_and_closes_it(grading):
    before = [tab.url for tab in grading.usual.pages]
    answer = grading.browser.handle("grade_site", {"url": "garden.example"})
    assert grading.asked["url"] == "https://garden.example/"
    assert "LOOKS, measured by code: 9 out of 10" in answer["report"] and answer["pictures"] == ["abc"]
    assert not grading.asked["window"].is_open and grading.asked["tab"].gate.closed and [tab.url for tab in grading.usual.pages] == before
    assert grading.asked["address"].endswith(":1234") and grading.asked["accept_downloads"] is False
    assert grading.asked["tab"].gate.places.own_apps == agent.OWN_APPS_FILE


def test_the_window_is_closed_after_a_failure_too(grading):
    grading.asked["fails"] = True
    with pytest.raises(FakePlaywrightError):
        grading.browser.handle("grade_site", {"url": PAGE})
    assert not grading.asked["window"].is_open and grading.asked["let_go"]


def test_a_window_the_page_opens_is_closed(grading):
    grading.browser.handle("grade_site", {"url": PAGE})
    popup = grading.context.new_page()
    assert popup.closed


@pytest.mark.parametrize("url", ["https://drive.example.org/", "https://files.drive.example.org/", "http://localhost:9333/", "http://127.1/",
                                 "http://0.0.0.0:9333/", "http://[::1]/", "http://a.localhost/", "https://sam@garden.example/", "evil.example://garden.example/",
                                 "ftp://garden.example/", "file:///etc/passwd", "https://garden.example\\@evil.example/", ""])
def test_own_apps_this_computer_and_unclear_addresses_are_refused(grading, url):
    with pytest.raises(ValueError):
        grading.browser.handle("grade_site", {"url": url})
    assert "url" not in grading.asked


def test_a_request_to_an_own_app_is_refused(grading):
    grading.browser.handle("grade_site", {"url": PAGE})
    assert grading.asked["tab"].is_refused("https://files.drive.example.org/")
    assert not grading.asked["tab"].is_refused("https://garden.example/x.css")


@pytest.mark.parametrize("beside, home", [
    ({"home_address": "http://192.168.7.20:8080"}, ("http", "192.168.7.20", 8080)), ({"typed_home_address": True}, None), ({}, None),
    *(({"home_address": other}, None) for other in (True, "", None, "https://192.168.7.20:8080", "http://192.168.7.20", "http://192.168.7.21:8080"))])
def test_the_home_network_is_open_only_for_the_address_that_was_typed(grading, beside, home):
    grading.browser.handle("grade_site", {"url": "http://192.168.7.20:8080/", **beside})
    assert grading.asked["tab"].gate.places.home == home


def test_no_window_of_the_grading_browser_can_make_a_call(grading):
    grading.browser.handle("grade_site", {"url": PAGE})
    assert grading.context.before_every_page == [site_measures.WITHOUT_CALLS]


def test_a_tab_closed_while_it_waits_ends_the_check_with_a_report():
    class Session:
        def on(self, event, handler):
            pass

        def send(self, method, params):
            return {"Page.getFrameTree": {"frameTree": {"frame": {"id": "F"}}}, "Page.createIsolatedWorld": {"executionContextId": 1},
                    "Runtime.evaluate": {"result": {"value": "complete"}}}.get(method, {})

    def pause(milliseconds):
        raise FakePlaywrightError("Target page, context or browser has been closed")
    tab = site_check.Tab(Session(), pause, lambda: None, (FakePlaywrightError,), FakeGate(None, None))
    report = site_check.SiteCheck(tab, PAGE).grade()
    assert "has been closed" in report["problem"] and report["looks"] is None and report["works"] is None
