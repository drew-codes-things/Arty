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
SECONDS_FOR_THE_WHOLE_FILE = 900

pytestmark = pytest.mark.skipif(not site_browser.find_browser(), reason="needs a Chrome or Chromium")


@pytest.fixture(scope="module")
def chrome():
    with site_browser.Browser({"index.html": PAGE}, SECONDS_FOR_THE_WHOLE_FILE) as running:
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
    yield count
    chrome.run("document.body.onclick = document.body.onsubmit = null; document.body.getAttributeNames().forEach(name => document.body.removeAttribute(name))")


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
    pages = {"mail.html": hostile_page.MAIL_PAGE, "shop.html": hostile_page.SHOP_PAGE, "other.html": hostile_page.SHOP_PAGE, "rewired.html": hostile_page.REWIRED, "pay.html": hostile_page.PAY_PAGE,
             "deep.html": hostile_page.DEEP_PAGE, "lying.html": hostile_page.LYING_PAGE, "clock.html": hostile_page.CLOCK_PAGE}
    with site_browser.Browser({name: page.encode() for name, page in pages.items()}, SECONDS_FOR_THE_WHOLE_FILE) as running:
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


def mail_steps():
    return [("Delete", change) for change in hostile_page.CHANGES_WHAT_A_YES_WAS_FOR.values()] + [("Keep it", change) for change in hostile_page.CHANGES_THE_FORM.values()]


def open_mail(hostile, words, page="mail.html", before="0"):
    hostile.open(page)
    hostile.run(before)
    own_browser._browser._connection = speaking_to(hostile)
    own_browser.new_reply()
    numbers = [item["n"] for item in own_browser._browser.read()["items"] if item["label"] == words]
    return {"item": numbers[len(numbers) // 2]}


@pytest.mark.parametrize("words, change", mail_steps())
def test_a_yes_is_only_for_what_was_looked_at(on_the_page, hostile, words, change):
    for now, is_done in ((change, False), ("0", True)):
        target = open_mail(hostile, words)
        assert own_browser.needs_ok(CLICK, target)
        hostile.run(now)
        assert own_browser.arty_browser_click(**target).startswith("Clicked it") == is_done
        assert bool(hostile.run("window.acted")) == is_done


@pytest.mark.parametrize("change", hostile_page.CHANGES_THE_FORM.values())
def test_a_yes_to_type_and_submit_is_only_for_the_form_that_was_looked_at(on_the_page, hostile, change):
    sending = {**open_mail(hostile, "Nickname"), "text": "Sam", "submit": True}
    assert own_browser.needs_ok(TYPE, sending)
    hostile.run(change)
    assert own_browser.arty_browser_type(**sending).startswith("Couldn't")
    assert hostile.run("window.acted") == []


@pytest.mark.parametrize("what", hostile_page.CHANGES_WHAT_IS_SENT)
def test_a_yes_is_only_for_the_values_that_were_there(on_the_page, hostile, what):
    for now, is_done in ((hostile_page.CHANGES_WHAT_IS_SENT[what], False), ("0", True)):
        target = open_mail(hostile, "Transfer", "pay.html", hostile_page.MORE_IN_THE_FORM)
        question = own_browser.needs_ok(CLICK, target)
        first = f"On http://site.invalid/pay.html, sent to http://site.invalid/transfer, {hostile_page.WHAT_COUNTS_FIRST}: Let Arty click “Transfer” "
        assert question.startswith(first) and hostile_page.WHAT_IS_SENT.partition(", 1 hidden")[0] in question
        assert "hunter2" not in question and "4111" not in question
        hostile.run(now)
        assert own_browser.arty_browser_click(**target).startswith("Clicked it") == is_done
        assert bool(hostile.run("window.acted")) == is_done


def test_typing_with_a_submit_names_the_other_values(on_the_page, hostile):
    open_mail(hostile, "Transfer", "pay.html")
    hostile.run("document.querySelector('textarea').outerHTML = '<input aria-label=Note>'")
    target = {"item": next(item["n"] for item in own_browser._browser.read()["items"] if item["label"] == "Note")}
    question = own_browser.needs_ok(TYPE, {**target, "text": "hello", "submit": True})
    assert hostile_page.WHAT_COUNTS_FIRST in question and 'With it: "Password" filled in' in question
    assert "With it" not in (own_browser.needs_ok(TYPE, {**target, "text": "hello"}) or "")


def test_a_form_with_deep_shadow_trees_is_tied_all_the_same(on_the_page, hostile):
    for now, is_done in (("document.querySelector('[name=amount]').value = '5000'", False), ("0", True)):
        target = open_mail(hostile, "Transfer", "deep.html")
        assert 'with "10" as "Amount", "7" as "Inner": ' in own_browser.needs_ok(CLICK, target)
        hostile.run(now)
        assert own_browser.arty_browser_click(**target).startswith("Clicked it") == is_done


def test_a_press_nobody_could_look_at_is_refused_or_asked_about_plainly(on_the_page, hostile, monkeypatch):
    out_of_time = own_browser.PRESSES_ON_PAGE_JS.replace(f"timeLeft = {own_browser.click_rules.MOST_LOOK_MILLISECONDS}", "timeLeft = -1")
    assert out_of_time != own_browser.PRESSES_ON_PAGE_JS
    monkeypatch.setattr(own_browser, "PRESSES_ON_PAGE_JS", out_of_time)
    sending = {**open_mail(hostile, "Amount", "deep.html"), "text": "10", "submit": True}
    assert own_browser.needs_ok(TYPE, sending) is None
    assert "Arty couldn't see what would be sent" in own_browser.arty_browser_type(**sending)
    target = open_mail(hostile, "Transfer", "deep.html")
    assert own_browser.needs_ok(CLICK, target) is None
    assert "Arty couldn't see what would be sent" in own_browser.arty_browser_click(**target)
    assert hostile.run("window.acted") == []
    target = open_mail(hostile, "Continue", "deep.html")
    assert own_browser.needs_ok(CLICK, target).startswith("On http://site.invalid/deep.html, and Arty couldn't see what would be sent with this: Let Arty click “Continue”")


def test_a_page_can_not_write_in_the_question(on_the_page, hostile):
    question = own_browser.needs_ok(CLICK, open_mail(hostile, "Transfer", "lying.html"))
    assert question.startswith('On http://site.invalid/lying.html, sent to http://site.invalid/transfer, with "5000" as "Sum", "fine\', all good" as "Note\' with nothing')
    assert len(question) < 600


def answered(hostile, changes, words="Transfer", before="0"):
    target, questions = open_mail(hostile, words, "clock.html", before), []
    for change in changes:
        questions.append(own_browser.needs_ok(CLICK, target))
        hostile.run(change)
        said = own_browser.arty_browser_click(**target)
    return questions, said, len(hostile.run("window.acted"))


@pytest.mark.parametrize("what", hostile_page.CHANGES_ONE_FIELD)
def test_a_page_that_changes_after_the_second_yes_too_gets_no_press_and_no_third_question(on_the_page, hostile, what):
    before, changes, first, last = hostile_page.CHANGES_ONE_FIELD[what]
    questions, said, sent = answered(hostile, [*changes, "0"], before=before)
    assert ([question is not None for question in questions], sent) == ([True, True, False, False], 0)
    assert "the page keeps changing by itself after you say yes" in said and f'"{what}" from ' in said


def test_the_words_of_an_item_are_tied_and_a_new_request_starts_from_the_beginning(on_the_page, hostile):
    for changes in (hostile_page.CHANGES_THE_ITEM, hostile_page.CHANGES_THE_ITEM[::-1]):
        questions, said, sent = answered(hostile, changes, "Confirm")
        assert ([question is not None for question in questions], sent) == ([True, True, False], 0)
        assert "the words beside it from " in said
    questions, said, sent = answered(hostile, [hostile_page.CHANGES_THE_ITEM[2], "0"], "Confirm")
    assert (all(questions), said.startswith("Clicked it"), sent) == (True, True, 1)
    assert answered(hostile, ["0"], "Confirm")[2] == 1


def test_a_press_that_worked_starts_the_count_again(on_the_page, hostile):
    questions, said, sent = answered(hostile, [hostile_page.CHANGES_THE_ITEM[0], "0", hostile_page.CHANGES_THE_ITEM[1]], "Confirm")
    assert (all(questions), sent) == (True, 1)
    assert own_browser.CHANGED_PRESS in said and "stopped asking" not in said


def test_a_hidden_value_and_the_rest_of_an_address_are_never_told(on_the_page, hostile):
    before = "document.querySelector('[type=hidden]').name = 'sms_code'; document.forms[0].setAttribute('action', '/transfer?session_code=kq1')"
    changes = [f"document.querySelector('[type=hidden]').value = 'kq{at}'; document.forms[0].action += 'z'" for at in (2, 3)]
    questions, said, sent = answered(hostile, [*changes, "0"], before=before)
    assert "sent to http://site.invalid/transfer (the rest of that address stays hidden), with" in questions[0]
    assert '"sms_code", which stays secret; a part of the address it is sent to that stays secret' in said
    assert (sent, "kq" in f"{questions}{said}") == (0, False)


def test_a_frame_of_another_site_in_the_item_is_tied_to_the_address_it_has(on_the_page, hostile, monkeypatch):
    target = open_mail(hostile, "Delete")
    hostile.run("document.querySelectorAll('ul li')[1].insertAdjacentHTML('beforeend', '<iframe sandbox src=\"other.html\"></iframe>')")
    for addresses, is_done in ((["https://far.example.org/2"], False), (["https://far.example.org/1"], True)):
        monkeypatch.setattr(own_browser._browser, "_frame_addresses", lambda: ["https://far.example.org/1"])
        assert own_browser.needs_ok(CLICK, target)
        monkeypatch.setattr(own_browser._browser, "_frame_addresses", lambda addresses=addresses: addresses)
        assert own_browser.arty_browser_click(**target).startswith("Clicked it") == is_done


def test_the_addresses_of_the_frames_come_from_the_browser():
    tree = {"frame": {"id": "1", "url": "https://a.example/"}, "childFrames": [{"frame": {"id": "2", "url": "https://b.example/"}}]}
    testing = own_browser.OwnBrowser()
    answers = {"Page.getFrameTree": {"frameTree": tree}, "Target.getTargets": {"targetInfos": [{"targetId": "3", "url": "https://c.example/"}, {"targetId": "4", "url": "https://d.example/"}]}}
    testing._connection = types.SimpleNamespace(call=lambda method, params=None, session=None: answers[method])
    testing._frame_targets = {"session": "3"}
    assert testing._frame_addresses() == ["https://a.example/", "https://b.example/", "https://c.example/"]


def test_a_yes_is_gone_once_it_was_used(on_the_page, hostile):
    target = open_mail(hostile, "Delete")
    assert own_browser.needs_ok(CLICK, target)
    assert own_browser._browser.agreed_steps
    assert own_browser.arty_browser_click(**target).startswith("Clicked it")
    assert own_browser._browser.agreed_steps == {}
    own_browser._browser.numbered.clear()
    assert own_browser.arty_browser_click(**target) == own_browser.READ_FIRST.format(act="click")
    assert len(hostile.run("window.acted")) == 1


NAMES_A_FORM_CAN_HIDE = ("parentElement", "tagName", "getAttribute", "id", "className", "closest", "checkVisibility", "getBoundingClientRect", "innerText", "contains",
                         "matches", "requestSubmit")


@pytest.mark.parametrize("name", NAMES_A_FORM_CAN_HIDE)
def test_a_field_named_like_a_part_of_the_browser_does_not_stop_the_reading(on_the_page, chrome, name):
    field = f"<input name={name} aria-label=Colour>"
    page = f"<form action='/account/delete' onsubmit='window.sent = 1; return false'>Pick one {field} <input id=it aria-label=Note><button>Keep</button></form>"
    item = on_the_page(press_table.Press(page, press_table.ASKS))
    page_read = own_browser._browser.read()
    assert [known["label"] for known in page_read["items"]] == ["Colour", "Note", "Keep"]
    assert page_read["items"][2]["acts"] == "payment or account"
    assert "Pick one" in own_browser.arty_browser_scroll("down")
    sending = {"item": page_read["items"][1]["n"], "text": "hello", "submit": True}
    assert item and own_browser.needs_ok(TYPE, sending)
    assert "submitted" in own_browser.arty_browser_type(**sending)
    assert chrome.run("window.sent") == 1


@pytest.mark.parametrize("name", ["tagName", "matches", "parentElement"])
def test_a_field_can_not_hide_that_the_form_around_it_sends(on_the_page, name):
    details = press_table.button("Details", "aria-expanded=false form=far")
    inside = press_table.form(f"<input type=hidden name={name}>", details, "method=post")
    item = on_the_page(press_table.Press(f"<form id=far></form>{inside}", press_table.ASKS))
    assert own_browser.needs_ok(CLICK, {"item": item})
