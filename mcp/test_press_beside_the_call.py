import json
import types

import pytest

pytest.importorskip("mcp.server.fastmcp")
import workspace_server as ws


@pytest.fixture
def asked(monkeypatch, tmp_path):
    sent, settings = [], tmp_path / "brain.json"
    monkeypatch.setattr(ws, "BRAIN_CONFIG", str(settings))
    monkeypatch.setattr(ws, "remote_text", lambda command, stdin=None, timeout=None: sent.append(json.loads(stdin)) or (0, json.dumps({"title": "Shop"})))
    settings.write_text(json.dumps({"approval": {"commit_words": ["post", "reserve"], "money_words": ["buy"]}}))
    return sent


def beside(monkeypatch, meta):
    context = types.SimpleNamespace(request_context=types.SimpleNamespace(meta=types.SimpleNamespace(model_extra=meta)))
    monkeypatch.setattr(ws.mcp, "get_context", lambda: context)


def test_every_page_action_carries_the_words_of_the_settings(asked):
    ws.browser_read()
    ws.browser_click("4")
    ws.browser_listed()
    assert asked == [{"asking_words": ["post", "reserve", "buy"]}, {"target": "4", "asking_words": ["post", "reserve", "buy"]},
                     {"asking_words": ["post", "reserve", "buy"]}]


def test_the_press_a_yes_was_for_is_handed_on_only_when_it_came_beside_the_call(asked, monkeypatch):
    beside(monkeypatch, {ws.APPROVED_PRESS_META: "Delete%20account"})
    ws.browser_type("2", "bye", submit=True)
    ws.browser_press("Enter")
    beside(monkeypatch, {})
    ws.browser_type("2", "bye", submit=True)
    assert [sent.get("approved_press") for sent in asked] == ["Delete%20account", "Delete%20account", None]
    with pytest.raises(TypeError):
        ws.browser_type("2", "bye", approved_press="Delete%20account")


def test_a_click_and_an_upload_take_the_yes_along_too(asked, monkeypatch, tmp_path):
    beside(monkeypatch, {ws.APPROVED_PRESS_META: "?"})
    ws.browser_click("Reserve now")
    ws.browser_upload("Attach", str(tmp_path / "cv.pdf"))
    beside(monkeypatch, {})
    ws.browser_click("Reserve now")
    assert [sent.get("approved_press") for sent in asked] == ["?", "?", None]


def test_the_listing_says_that_the_page_moved_and_where_the_focus_is(monkeypatch):
    plain, focus = {"url": "https://shop.example/", "names": {}, "kinds": {}}, {"name": "Answer", "enter": "?"}
    for answer, told in ((plain, plain), ({**plain, "moved": True, "focus": focus, "more": 1}, {**plain, "moved": True, "focus": focus})):
        monkeypatch.setattr(ws, "_agent_json", lambda *given, answer=answer, **more: answer)
        assert json.loads(ws.browser_listed()) == told


def test_the_listing_is_asked_about_words_and_keys_and_hands_on_what_was_looked_at(monkeypatch):
    asked, answer = [], {"url": "https://shop.example/", "names": {}, "kinds": {}, "looks": {"aimed": ["0123456789ab", "Ann: photos"]},
                         "sends": {"aimed": {"more": 1}}, "details": {"aimed": {"words": "Ann"}}, "ties": "values", "unseen": ["4"]}
    monkeypatch.setattr(ws, "_agent_json", lambda action, seconds, **more: asked.append(more) or answer)
    monkeypatch.setattr(ws, "asking_words", dict)
    assert json.loads(ws.browser_listed(target="Erase")) == answer
    ws.browser_listed(keys="#")
    ws.browser_listed()
    assert asked == [{"target": "Erase"}, {"keys": "#"}, {}]


def test_a_download_takes_the_yes_along_too(asked, monkeypatch):
    beside(monkeypatch, {ws.APPROVED_PRESS_META: "#0123456789ab"})
    ws.browser_download("4")
    assert asked[0]["approved_press"] == "#0123456789ab"
