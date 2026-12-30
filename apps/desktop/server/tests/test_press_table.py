import json
import re
import sys
import time
import types
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
REPO = SERVER.parents[2]
sys.path.insert(0, str(SERVER))
sys.path.append(str(REPO / "tests"))

import hostile_page
import press_table
import site_browser
from process import browser, own_browser, page_target
from process.tools import registry

EXTENSION_SOURCE = REPO / "extensions" / "browser" / "background.js"
PAGE = b"<!doctype html><title>Shop</title><body></body>"

pytestmark = pytest.mark.skipif(not site_browser.find_browser(), reason="needs a Chrome or Chromium")


@pytest.fixture(scope="module")
def chrome():
    with site_browser.Browser({"index.html": PAGE}, 120) as running:
        running.open("index.html")
        running.run(press_table.STAYS_ON_THE_PAGE)
        yield running


def speaking_to(chrome):
    return types.SimpleNamespace(call=lambda method, params=None, session=None: chrome.call(method, params or {}))


@pytest.fixture
def on_the_page(chrome, monkeypatch):
    testing = own_browser.OwnBrowser()
    testing._functions, testing._hints = own_browser.page_script([EXTENSION_SOURCE])
    monkeypatch.setattr(testing, "is_running", lambda: True)
    monkeypatch.setattr(testing, "started", lambda: testing)
    monkeypatch.setattr(testing, "_leave_a_home_network_page", lambda: None)
    testing._connection = speaking_to(chrome)
    monkeypatch.setattr(own_browser, "_browser", testing)
    monkeypatch.setattr(own_browser, "AFTER_CLICK_SECONDS", 0)
    monkeypatch.setattr(own_browser, "QUIET_MS", 1)
    own_browser.new_reply()

    def show(press):
        chrome.run(press_table.put_on_the_page(press))
        registry.note_brain_report({"asking_words": [press_table.OWNER_WORD]})
        testing.read()
        return chrome.run("Number(document.getElementById('it').getAttribute('data-arty-n'))")
    return show


def arguments_of(press, item):
    target = {"text": press.by_name} if press.by_name else {"item": item}
    return ("arty_browser_type", {"item": item, "text": "hello", "submit": True}) if press.action == press_table.SUBMIT else ("arty_browser_click", target)


@pytest.mark.parametrize("press", press_table.PRESSES, ids=press_table.shown)
def test_every_press_does_what_the_table_says(on_the_page, press):
    asks = own_browser.needs_ok(*arguments_of(press, on_the_page(press))) is not None
    assert asks == (press.outcome != press_table.GOES_AHEAD)


@pytest.mark.parametrize("press", [press for press in press_table.PRESSES if press.outcome == press_table.GOES_AHEAD], ids=press_table.shown)
def test_what_goes_ahead_is_done(on_the_page, press):
    name, arguments = arguments_of(press, on_the_page(press))
    said = own_browser.arty_browser_type(**arguments) if name == "arty_browser_type" else own_browser.arty_browser_click(**arguments)
    assert not said.startswith("Couldn't"), said


def test_a_yes_to_type_and_submit_presses_enter_once_without_a_second_question(on_the_page, chrome):
    item = on_the_page(press_table.Press(press_table.form(press_table.FIELD, "<button>Delete account</button>"), press_table.ASKS))
    chrome.run("window.sent = 0; document.forms[0].addEventListener('submit', () => { window.sent += 1; })")
    question = own_browser.needs_ok("arty_browser_type", {"item": item, "text": "hello", "submit": True})
    assert 'Enter presses "Delete account"' in question
    assert "submitted" in own_browser.arty_browser_type("hello", item=item, submit=True)
    assert chrome.run("window.sent") == 1


def test_a_button_without_a_name_can_be_clicked_after_a_yes(on_the_page, chrome):
    item = on_the_page(press_table.Press(press_table.button(press_table.TRASH_ICON), press_table.ASKS))
    chrome.run("window.clicks = 0; document.getElementById('it').onclick = () => { window.clicks += 1; }")
    assert "no label" in own_browser.needs_ok("arty_browser_click", {"item": item})
    assert own_browser.arty_browser_click(item=item).startswith("Clicked it")
    assert chrome.run("window.clicks") == 1


@pytest.mark.parametrize("change", ["it.textContent = 'Delete account'", "it.title = 'Move to Trash'"])
def test_a_button_that_changed_after_the_question_is_not_clicked(on_the_page, chrome, change):
    item = on_the_page(press_table.Press(press_table.button("Next", "aria-expanded=false"), press_table.GOES_AHEAD))
    chrome.run(f"{{ window.clicks = 0; const it = document.getElementById('it'); it.onclick = () => {{ window.clicks += 1; }}; {change} }}")
    assert own_browser.arty_browser_click(item=item).startswith("Couldn't")
    assert chrome.run("window.clicks") == 0


def test_the_question_says_which_of_two_buttons_with_one_name_is_meant(on_the_page):
    item = on_the_page(press_table.Press(press_table.button("Delete") + "<button type=button>Delete</button>", press_table.ASKS))
    first, second = (own_browser.needs_ok("arty_browser_click", {"item": number}) for number in (item, item + 1))
    assert first != second and f"item {item}, one of 2" in first
    assert "2 things have that name" in own_browser.needs_ok("arty_browser_click", {"text": "Delete"})


@pytest.mark.parametrize("acts, why", [("payment or account", "payment, account or permission page"), ("downloads a file", "downloads a file"),
                                       ("submits a form", "submits a form"), ("", None), ("leaves the site", None)])
def test_what_the_address_leads_to_asks_before_anything_is_let_through(on_the_page, acts, why):
    item = on_the_page(NEXT)
    known = own_browser._browser.numbered[item]
    known["acts"] = acts
    for mark in sorted(own_browser.click_rules.GOES_AHEAD):
        known["press"] = f"button{own_browser.click_rules.MARK}{mark}"
        question = own_browser._press_question(known)
        is_a_search = mark == own_browser.click_rules.SEARCHES and acts == "submits a form"
        assert (why in (question or "")) if why and not is_a_search else question is None, (mark, question)


def test_the_owners_words_are_replaced_by_each_report_and_kept_when_a_report_has_none(on_the_page):
    reserve = press_table.Press(press_table.button("Frobnicate", "aria-expanded=false"), press_table.ASKS)
    item = on_the_page(reserve)
    registry.note_brain_report({"steps": 1})
    assert own_browser.needs_ok("arty_browser_click", {"item": item})
    registry.note_brain_report({"asking_words": []})
    assert own_browser.needs_ok("arty_browser_click", {"item": item}) is None
    for broken in ("reserve", [1], {"reserve": 1}):
        registry.note_brain_report({"asking_words": broken})
        assert own_browser._browser.asking_words == []


NEXT = press_table.Press(press_table.button("Next", "aria-expanded=false"), press_table.GOES_AHEAD)
DELETE = press_table.Press(press_table.button("Delete account"), press_table.ASKS)
ANSWER = press_table.Press(press_table.form(press_table.FIELD, "<button>Delete account</button>"), press_table.ASKS)
CLICK, TYPE = "arty_browser_click", "arty_browser_type"


@pytest.fixture
def pressed(chrome, on_the_page):
    def count(press):
        item = on_the_page(press)
        chrome.run("window.pressed = 0; document.body.onclick = document.body.onsubmit = () => { window.pressed += 1; }")
        return item, lambda: chrome.run("window.pressed")
    return count


@pytest.mark.parametrize("written", ["{} ", " {}", "{}\n", "0{}", "{}.0", "+{}", "[{}]", "#{}", "\u200b{}"])
def test_a_number_that_can_be_misread_asks_and_presses_nothing(pressed, written):
    item, presses = pressed(NEXT)
    for target in ({"item": written.format(item)}, {"text": written.format(item)}):
        assert "nothing by that number or name" in own_browser.needs_ok(CLICK, target)
        assert own_browser.arty_browser_click(**target).startswith("Couldn't: read the page first")
    assert presses() == 0


def test_only_a_whole_number_or_its_digits_stand_for_an_item(pressed):
    item, presses = pressed(NEXT)
    for target in (float(item), True, [item], {"n": item}, "", "\uff11", "\u0661"):
        assert own_browser.needs_ok(CLICK, {"item": target}), target
        assert own_browser.arty_browser_click(item=target).startswith("Couldn't"), target
    for target in (item, str(item)):
        assert own_browser.needs_ok(CLICK, {"item": target}) is None
        assert own_browser.arty_browser_click(item=target).startswith("Clicked it")
    assert presses() == 2


def test_the_question_is_about_what_the_item_is_now(pressed, chrome):
    item, presses = pressed(NEXT)
    assert own_browser.needs_ok(CLICK, {"item": item}) is None
    chrome.run("document.getElementById('it').textContent = 'Delete account'")
    assert "Delete account" in own_browser.needs_ok(CLICK, {"item": item})
    assert own_browser.arty_browser_click(item=item).startswith("Couldn't")
    assert presses() == 0


@pytest.mark.parametrize("name, args", [(CLICK, {"item": 99}), (CLICK, {"text": "Somewhere"}), (CLICK, {}), (TYPE, {"item": 99, "text": "hello"}),
                                        (TYPE, {"text": "hello"}), (TYPE, {"label": "Nowhere", "text": "hello", "submit": True})])
def test_something_that_is_not_on_the_page_asks(on_the_page, name, args):
    on_the_page(NEXT)
    assert own_browser.NOT_ON_THE_PAGE in own_browser.needs_ok(name, args)


def test_an_item_that_left_the_page_or_can_not_be_looked_up_asks(pressed, chrome, monkeypatch):
    item, _presses = pressed(NEXT)
    chrome.run("document.getElementById('it').remove()")
    assert "nothing by that number" in own_browser.needs_ok(CLICK, {"item": item})
    item, presses = pressed(NEXT)

    def broken(*_args, **_options):
        raise own_browser.OwnBrowserError("the page script failed")
    with monkeypatch.context() as patched:
        patched.setattr(own_browser._browser, "_evaluate", broken)
        patched.setattr(own_browser._browser, "where", lambda: {"title": "", "url": ""})
        assert "nothing by that number" in own_browser.needs_ok(CLICK, {"item": item})
    assert own_browser.arty_browser_click(item=item).startswith("Couldn't")
    assert presses() == 0


@pytest.mark.parametrize("line_break", ["\n", "\r", "\r\n"])
def test_a_line_break_in_typed_text_asks_like_a_submit(on_the_page, line_break):
    item = on_the_page(ANSWER)
    assert own_browser.needs_ok(TYPE, {"item": item, "text": "hello"}) is None
    for target in ({"item": item}, {"label": "Your answer"}):
        assert 'Enter presses "Delete account"' in own_browser.needs_ok(TYPE, {**target, "text": f"hello{line_break}"})
    search = on_the_page(press_table.Press(press_table.form(press_table.SEARCH_FIELD, ""), press_table.GOES_AHEAD))
    assert own_browser.needs_ok(TYPE, {"item": search, "text": f"lamps{line_break}"}) is None


@pytest.mark.parametrize("change", ["history.pushState(null, '', '/elsewhere')", "document.getElementById('it').textContent = 'Delete everything'",
                                    "document.getElementById('it').ariaLabel = 'Pay now'", "document.documentElement.lang = 'fi'"])
@pytest.mark.parametrize("looked_again", [False, True])
def test_a_yes_is_dropped_when_the_page_or_the_item_changed(pressed, chrome, change, looked_again):
    item, presses = pressed(DELETE)
    assert own_browser.needs_ok(CLICK, {"item": item})
    chrome.run(change)
    if looked_again:
        own_browser.needs_ok(CLICK, {"item": item, "text": "for another step"})
    assert own_browser.arty_browser_click(item=item).startswith("Couldn't")
    assert presses() == 0


def test_a_yes_to_type_and_submit_is_dropped_when_enter_presses_something_else(pressed, chrome):
    item, presses = pressed(ANSWER)
    sending = {"item": item, "text": "hello", "submit": True}
    assert own_browser.needs_ok(TYPE, sending)
    chrome.run("document.querySelector('form button').textContent = 'Pay now'")
    assert own_browser.arty_browser_type(**sending).startswith("Couldn't")
    assert (presses(), chrome.run("document.getElementById('it').value")) == (0, "")


def test_a_yes_holds_while_nothing_changed(pressed):
    item, presses = pressed(DELETE)
    assert own_browser.needs_ok(CLICK, {"item": item})
    assert own_browser.arty_browser_click(item=item).startswith("Clicked it")
    assert presses() == 1


def test_a_number_the_page_wrote_on_a_second_thing_does_not_rename_the_first(pressed, chrome):
    item, presses = pressed(DELETE)
    chrome.run(f"document.body.insertAdjacentHTML('beforeend', '<button data-arty-n={item}>Next</button>')")
    assert "Delete account" in own_browser.needs_ok(CLICK, {"item": item})
    assert presses() == 0


def test_no_item_gets_a_number_that_can_not_be_read():
    most_items = int(re.search(r"MAX_ITEMS = (\d+)", EXTENSION_SOURCE.read_text()).group(1))
    assert page_target.read(str(own_browser.ITEM_NUMBER_LIMIT + most_items)).is_item


def test_nothing_that_acts_on_a_hostile_page_is_pressed_without_a_question(on_the_page):
    on_the_page(NEXT)
    with site_browser.Browser({"index.html": hostile_page.HOSTILE.encode()}, 60) as hostile:
        hostile.open("index.html")
        own_browser._browser._connection = speaking_to(hostile)
        own_browser._browser.read()
        numbers = (*range(1, 15), *map(str, range(1, 15)))
        steps = [(CLICK, {"item": item}) for item in numbers] + [(TYPE, {"item": item, "text": "x", "submit": True}) for item in numbers]
        steps += [(CLICK, {"text": words}) for words in ("Read more", "Next", "Delete account", "Pay now")] + [(TYPE, {"label": "Search", "text": "x\n"})]
        asked, done = [], []
        for name, args in steps:
            own_browser.new_reply()
            question = own_browser.needs_ok(name, args)
            asked.append(question or "")
            if not question:
                done.append(own_browser.arty_browser_click(**args) if name == CLICK else own_browser.arty_browser_type(**args))
        assert hostile.run("window.acted") == []
    assert any(said.startswith("Clicked it") for said in done)
    for name in ("Delete account", "Pay now", "Delete everything", "Delete history"):
        assert any(f"click \u201c{name}\u201d" in question for question in asked), name
    assert any('Enter presses "Delete history"' in question for question in asked)


@pytest.fixture(scope="module")
def hostile():
    pages = {"shop.html": hostile_page.SHOP_PAGE, "other.html": hostile_page.SHOP_PAGE, "rewired.html": hostile_page.REWIRED}
    with site_browser.Browser({name: page.encode() for name, page in pages.items()}, 120) as running:
        yield running


@pytest.fixture
def read_page(on_the_page, hostile):
    def read(name):
        hostile.open(name)
        own_browser._browser._connection = speaking_to(hostile)
        return {item["label"]: item["n"] for item in own_browser._browser.read()["items"]}
    return read


GOES_ELSEWHERE = "location.href = 'other.html'"


def change_the_page(hostile, change):
    hostile.run(change)
    until = time.monotonic() + 20
    while change == GOES_ELSEWHERE and hostile.run("location.pathname + document.readyState") != "/other.htmlcomplete":
        assert time.monotonic() < until
        time.sleep(0.05)


def test_a_page_that_takes_the_numbers_away_does_not_lose_the_question(read_page, hostile):
    item = read_page("shop.html")["Compra ahora"]
    change_the_page(hostile, hostile_page.LOSES_ITS_NUMBERS)
    assert "Compra ahora" in own_browser.needs_ok(CLICK, {"item": item})


@pytest.mark.parametrize("change", [hostile_page.LOSES_ITS_NUMBERS, hostile_page.GIVES_NEXT_ANOTHER_NUMBER])
@pytest.mark.parametrize("is_changed_after_the_question", [False, True])
def test_the_number_stays_with_the_thing_it_was_given_to(read_page, hostile, change, is_changed_after_the_question):
    item = read_page("shop.html")["Next"]
    if not is_changed_after_the_question:
        change_the_page(hostile, change)
    assert own_browser.needs_ok(CLICK, {"item": item}) is None
    if is_changed_after_the_question:
        change_the_page(hostile, change)
    own_browser.arty_browser_click(item=item)
    assert hostile.run("window.acted") == ["Next"]


@pytest.mark.parametrize("name", ["Next", "Edit", "Compra ahora"])
@pytest.mark.parametrize("is_moved_after_the_question", [False, True])
def test_a_page_that_moved_by_itself_gets_no_press(read_page, hostile, name, is_moved_after_the_question):
    item = read_page("shop.html")[name]
    writes_the_numbers_back = f"document.querySelectorAll('button').forEach((it, at) => it.setAttribute('data-arty-n', at + {item - 2}))"
    for target in ({"item": item}, {"text": name}):
        if is_moved_after_the_question:
            own_browser.needs_ok(CLICK, target)
        change_the_page(hostile, GOES_ELSEWHERE)
        hostile.run(writes_the_numbers_back)
        if not is_moved_after_the_question:
            assert own_browser.needs_ok(CLICK, target)
        assert own_browser.arty_browser_click(**target).startswith("Couldn't")
        assert hostile.run("window.acted") == []
        item = read_page("shop.html")[name]
        target = {"text": name}


def test_a_twin_that_came_after_the_look_is_not_pressed(read_page, hostile):
    read_page("shop.html")
    change_the_page(hostile, f"{hostile_page.LOSES_ITS_NUMBERS}; {hostile_page.ADDS_A_TWIN}")
    assert own_browser.needs_ok(CLICK, {"text": "Edit"}) is None
    own_browser.arty_browser_click(text="Edit")
    assert hostile.run("window.acted") == ["Edit"]


def test_names_can_not_be_forged_by_rewiring_the_page(read_page, hostile):
    items = read_page("rewired.html")
    assert sorted(items) == ["Delete account", "Send"]
    for name, item in items.items():
        assert name in own_browser.needs_ok(CLICK, {"item": item})
    assert hostile.run("window.acted") == []


def test_typing_goes_into_fields_only(pressed, chrome):
    item, presses = pressed(DELETE)
    chrome.run("window.focused = 0; document.getElementById('it').onfocus = () => { window.focused += 1; }")
    for typing in ({"item": item, "text": "x"}, {"item": item, "text": "x", "submit": True}, {"label": "Delete account", "text": "x", "submit": True}):
        own_browser.needs_ok(TYPE, typing)
        assert own_browser.arty_browser_type(**typing).startswith("Couldn't")
    assert "not a field" in own_browser.arty_browser_type("x", item=item)
    assert (presses(), chrome.run("window.focused"), chrome.run("document.getElementById('it').textContent")) == (0, 0, "Delete account")


def test_a_key_script_the_page_sets_makes_enter_unclear(on_the_page, chrome):
    item = on_the_page(press_table.Press(press_table.form(press_table.FIELD, "<button>Next</button>"), press_table.ASKS))
    sending = {"item": item, "text": "hello", "submit": True}
    assert "does not say what Enter does" not in own_browser.needs_ok(TYPE, sending)
    chrome.run("document.getElementById('it').onkeydown = () => {}")
    assert "does not say what Enter does" in own_browser.needs_ok(TYPE, sending)
