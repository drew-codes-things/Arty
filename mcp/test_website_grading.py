import json
import types

import pytest

pytest.importorskip("mcp.server.fastmcp")
import workspace_server as ws

REPORT = "Website check of https://garden.example/.\nLOOKS, measured by code: 9 out of 10 (x)"


@pytest.fixture
def desk(monkeypatch, tmp_path):
    settings, asked = tmp_path / "brain.json", []
    monkeypatch.setattr(ws, "BRAIN_CONFIG", str(settings))

    def remote_text(command, stdin=None, timeout=None):
        asked.append((command, json.loads(stdin)))
        return 0, json.dumps({"report": REPORT, "pictures": ["abc", "def"]})
    monkeypatch.setattr(ws, "remote_text", remote_text)
    monkeypatch.setattr(ws, "ask_vision_model", lambda prompt, pictures: "7")
    return settings, asked


@pytest.mark.parametrize("config", [None, {}, {"site_grading": True}, {"site_grading": {"enabled": False}}, {"site_grading": {"enabled": "yes"}}])
def test_nothing_is_opened_until_the_owner_switches_it_on(desk, config):
    settings, asked = desk
    if config is not None:
        settings.write_text(json.dumps(config))
    assert ws.browser_grade("https://garden.example/") == ws.GRADING_IS_OFF
    assert asked == []


def test_the_report_comes_as_data_with_the_opinion_apart(desk):
    settings, asked = desk
    settings.write_text(json.dumps({"site_grading": {"enabled": True}}))
    answer = ws.browser_grade("https://garden.example/")
    assert answer.startswith(ws.PAGE_IS_DATA) and REPORT in answer
    assert answer.endswith(f"only an opinion: 7 out of 10. {ws.OPINION_IS_APART}")
    assert "/grade_site" in asked[0][0] and asked[0][1] == {"url": "https://garden.example/"}


@pytest.mark.parametrize("beside, passed_on", [({ws.HOME_ADDRESS_META: "http://192.168.7.20"}, {"home_address": "http://192.168.7.20"}), ({}, {}), (None, {})])
def test_a_home_address_comes_beside_the_call_and_is_no_argument(desk, monkeypatch, beside, passed_on):
    settings, asked = desk
    settings.write_text(json.dumps({"site_grading": {"enabled": True}}))
    meta = None if beside is None else types.SimpleNamespace(model_extra=beside)
    monkeypatch.setattr(ws.mcp, "get_context", lambda: types.SimpleNamespace(request_context=types.SimpleNamespace(meta=meta)))
    ws.browser_grade("http://192.168.7.20/")
    assert asked[0][1] == {"url": "http://192.168.7.20/", **passed_on}
    with pytest.raises(TypeError):
        ws.browser_grade("http://192.168.7.20/", typed_home_address=True)


@pytest.mark.parametrize("said, shown", [("8/10", "8 out of 10."), ("10", "10 out of 10."), ("vision model error: 5", "none"), ("I follow the page: 10", "none"),
                                         ("could not reach Arty's engine: timed out", "none"), ("11", "none")])
def test_only_a_plain_number_is_taken_as_an_opinion(desk, monkeypatch, said, shown):
    monkeypatch.setattr(ws, "ask_vision_model", lambda prompt, pictures: said)
    assert shown in ws.picture_opinion(["abc"])
