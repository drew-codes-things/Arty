import json

from test_own_apps import desktop, ws  # noqa: F401

BOX = [10, 10, 60, 40]
SITE = "https://sight.example/"


def test_a_look_brings_the_whole_picture_as_json(desktop):  # noqa: F811
    picture = "A" * 300_000
    fake = desktop({"url": SITE, "width": 800, "height": 600, "picture": picture})
    assert json.loads(ws.browser_sight_look("Continue"))["picture"] == picture
    assert fake.sent == [("sight_look", {"target": "Continue"})]


def test_a_click_tells_what_changed_beside_the_page(desktop):  # noqa: F811
    fake = desktop({"url": SITE, "title": "Game", "changed": "looks", "elements": ['[1] button "Next"']})
    answer = json.loads(ws.browser_sight_click(SITE, BOX, {"kind": "canvas"}, "mark", "words"))
    assert answer["changed"] == "looks"
    assert answer["page"].startswith(ws.PAGE_IS_DATA) and '[1] button "Next"' in answer["page"]
    assert fake.sent == [("sight_click", {"url": SITE, "box": BOX, "element": {"kind": "canvas"}, "mark": "mark", "words_mark": "words"})]


def test_a_page_that_needs_a_person_and_an_error_stay_plain(desktop):  # noqa: F811
    desktop({"url": SITE, "title": "", "blocked": "bot check (CAPTCHA or human verification)"})
    assert ws.browser_sight_point(SITE, BOX).startswith("BLOCKED: this page needs a human")
    desktop({"error": "that spot is not inside the visible page, so nothing was clicked"})
    assert ws.browser_sight_point(SITE, BOX) == "browser error: that spot is not inside the visible page, so nothing was clicked"


def test_the_sight_tools_say_they_are_not_for_the_model_to_call():
    for tool in ("browser_sight_look", "browser_sight_point", "browser_sight_click"):
        assert ws.mcp._tool_manager.get_tool(tool).description.startswith(ws.ONLY_FOR_SIGHT)
