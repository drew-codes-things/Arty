import pytest
from test_wave6 import BRAIN, HEADERS, Answer, arty_server, brain, brain_calls, client  # noqa: F401


def test_undo_and_answer_next_use_the_brains_routes(brain_calls):  # noqa: F811
    brain_calls["answers"] += [Answer(200, {"items": []}), Answer(200, {"undone": True}), Answer(200, {"undone": True}), Answer(200, {"id": 3})]
    assert brain.undo_list() == (200, {"items": []})
    assert brain.undo_one("held-ab12") == (200, {"undone": True})
    assert brain.undo_one("list_items-4-0123456789abcdef") == (200, {"undone": True})
    assert brain.answer_next(3) == (200, {"id": 3})
    assert [(method, url) for method, url, *_ in brain_calls["sent"]] == [
        ("GET", f"{BRAIN}/undo"), ("POST", f"{BRAIN}/undo/held-ab12"), ("POST", f"{BRAIN}/undo/list_items-4-0123456789abcdef"), ("POST", f"{BRAIN}/later/3/front")]


@pytest.mark.parametrize("undo_id", ["", ".", "..", "held-", "held-XY", "../tasks/1", "reminders-4/x", "reminders-", "Reminders-4", "notes-4-", "notes-4-xy", "held-ab\n"])
def test_an_undo_id_outside_the_pattern_never_reaches_the_brain(brain_calls, undo_id):  # noqa: F811
    with pytest.raises(ValueError):
        brain.undo_one(undo_id)
    assert brain_calls["sent"] == []


def test_the_window_undoes_through_the_local_service(monkeypatch):
    asked = []
    monkeypatch.setattr(arty_server.brain, "undo_one", lambda value: asked.append(value) or (409, {"error": {"message": "too late"}}))
    monkeypatch.setattr(arty_server.brain, "undo_list", lambda: (200, {"items": []}))
    monkeypatch.setattr(arty_server.brain, "answer_next", lambda item_id: (200, {"id": item_id}))
    assert client.get("/undo", headers=HEADERS).json() == {"items": []}
    assert client.post("/undo/cards-4", headers=HEADERS).status_code == 409
    assert client.post("/undo/..%2Ftasks", headers=HEADERS).status_code == 404
    assert client.post("/later/3/front", headers=HEADERS).json() == {"id": 3}
    assert client.get("/undo").status_code == 403
    assert asked == ["cards-4"]
