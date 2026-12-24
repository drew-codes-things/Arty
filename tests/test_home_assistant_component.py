import asyncio
import importlib
import json
import logging
import sys
import time
import types
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[1] / "extensions" / "home-assistant" / "custom_components"
KEY = "arty_home_" + "k" * 40
ADDRESS = "http://192.0.2.9:8081"


class Answer:
    def __init__(self, status=200, body=None):
        self.status, self.body = status, body

    async def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class Session:
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def request(self, method, url, **sent):
        self.sent.append((method, url, sent))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Opened(answer)


class Opened:
    def __init__(self, answer, waits=None):
        self.answer, self.waits = answer, waits

    async def __aenter__(self):
        if self.waits:
            await self.waits
        return self.answer

    async def __aexit__(self, *problem):
        return False


class ConfigFlow:
    def __init_subclass__(cls, domain):
        cls.domain = domain

    def _async_abort_entries_match(self, found):
        self.matched = found

    def async_create_entry(self, title, data):
        return {"type": "create_entry", "title": title, "data": data}

    def async_show_form(self, step_id, data_schema, errors):
        return {"type": "form", "step_id": step_id, "errors": errors}


class ConversationEntity:
    entity_id = "conversation.arty"


class ChatLog:
    def __init__(self, *said):
        self.content = [types.SimpleNamespace(role=role, content=text) for role, text in said]

    def async_add_assistant_content_without_tools(self, content):
        self.content.append(content)


def module(name, **contents):
    made = types.ModuleType(name)
    made.__dict__.update(contents)
    return made


@pytest.fixture
def arty(monkeypatch):
    conversation = module("homeassistant.components.conversation", ConversationEntity=ConversationEntity, ConversationInput=object,
                          ChatLog=ChatLog, ConversationResult=object,
                          AssistantContent=lambda agent_id, content: types.SimpleNamespace(role="assistant", content=content),
                          async_get_result_from_chat_log=lambda user_input, chat_log: chat_log.content[-1].content)
    stand_ins = (
        module("aiohttp", ClientError=type("ClientError", (Exception,), {})),
        module("voluptuous", Schema=lambda fields: fields, Required=lambda name: name),
        module("homeassistant"), module("homeassistant.components", conversation=conversation), conversation,
        module("homeassistant.config_entries", ConfigEntry=object, ConfigFlow=ConfigFlow, ConfigFlowResult=dict),
        module("homeassistant.const", MATCH_ALL="*", Platform=types.SimpleNamespace(CONVERSATION="conversation")),
        module("homeassistant.core", HomeAssistant=object), module("homeassistant.helpers"),
        module("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda hass: hass.session),
        module("homeassistant.helpers.entity_platform", AddConfigEntryEntitiesCallback=object))
    for stand_in in stand_ins:
        monkeypatch.setitem(sys.modules, stand_in.__name__, stand_in)
    monkeypatch.setitem(sys.modules, "probatio", None)
    monkeypatch.syspath_prepend(str(FOLDER))
    loaded = types.SimpleNamespace(**{name: importlib.import_module(f"arty.{name}") for name in ("client", "config_flow", "conversation")},
                                   setup=importlib.import_module("arty"), aiohttp=stand_ins[0])
    yield loaded
    for name in [name for name in sys.modules if name == "arty" or name.startswith("arty.")]:
        del sys.modules[name]


def entity_for(arty, session):
    added = []
    entry = types.SimpleNamespace(entry_id="one", data={"address": ADDRESS, "key": KEY})
    asyncio.run(arty.conversation.async_setup_entry(types.SimpleNamespace(session=session), entry, added.extend))
    return added[0]


def ask(entity, text, *before):
    log = ChatLog(*before, ("user", text))
    return asyncio.run(entity._async_handle_message(types.SimpleNamespace(text=text), log)), log


def connect(arty, session, address=ADDRESS, key=KEY):
    flow = arty.config_flow.ArtyConfigFlow()
    flow.hass = types.SimpleNamespace(session=session)
    return asyncio.run(flow.async_step_user({"address": address, "key": key})), flow


def test_the_manifest_and_texts_fit_the_component(arty):
    manifest = json.loads((FOLDER / "arty" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == arty.config_flow.ArtyConfigFlow.domain == "arty"
    assert manifest["config_flow"] and manifest["version"] and manifest["dependencies"] == ["conversation"]
    texts = json.loads((FOLDER / "arty" / "translations" / "en.json").read_text(encoding="utf-8"))["config"]
    assert set(texts["error"]) == {"bad_address", "invalid_auth", "cannot_connect"}
    assert set(texts["step"]["user"]["data"]) == {"address", "key"}


def test_what_was_said_goes_to_arty_with_the_key_and_the_reply_is_spoken(arty):
    session = Session(Answer(200, {"reply": "A small falcon."}))
    entity = entity_for(arty, session)
    spoken, log = ask(entity, "What does it eat?", ("system", "Home names"), ("user", "What is a kestrel?"), ("assistant", "A bird."),
                      ("tool_result", "x"))
    assert spoken == "A small falcon." and log.content[-1].role == "assistant"
    method, url, sent = session.sent[0]
    assert (method, url) == ("POST", f"{ADDRESS}/v1/home-voice/chat")
    assert sent["headers"] == {"Authorization": f"Bearer {KEY}"} and sent["allow_redirects"] is False
    assert sent["json"] == {"messages": [{"role": "user", "content": "What is a kestrel?"}, {"role": "assistant", "content": "A bird."},
                                         {"role": "user", "content": "What does it eat?"}]}
    assert entity.supported_languages == "*"


def test_only_the_last_messages_are_sent(arty):
    session = Session(Answer(200, {"reply": "Yes."}))
    ask(entity_for(arty, session), "last", *[("user", f"number {index}") for index in range(40)])
    messages = session.sent[0][2]["json"]["messages"]
    assert len(messages) == 12 and messages[-1]["content"] == "last"


def test_every_failure_is_said_plainly_and_the_key_is_never_logged(arty, caplog):
    caplog.set_level(logging.DEBUG)
    down = arty.aiohttp.ClientError(f"cannot connect with {KEY}")
    cases = ((Answer(401), arty.conversation.KEY_REFUSED), (Answer(403), arty.conversation.KEY_REFUSED), (Answer(429), arty.conversation.BUSY),
             (Answer(302), arty.conversation.NOT_REACHED), (Answer(503), arty.conversation.NOT_REACHED), (down, arty.conversation.NOT_REACHED),
             (TimeoutError(), arty.conversation.NOT_REACHED), (Answer(200, ValueError("not JSON")), arty.conversation.NOT_REACHED),
             (Answer(200, {"reply": " "}), arty.conversation.NOT_REACHED), (Answer(200, []), arty.conversation.NOT_REACHED))
    for answer, expected in cases:
        assert ask(entity_for(arty, Session(answer)), "hi")[0] == expected
    assert caplog.records and KEY not in caplog.text


def test_an_answer_that_never_comes_ends_after_the_set_time(arty, monkeypatch):
    class Silent(Session):
        def request(self, method, url, **sent):
            return Opened(None, asyncio.sleep(30))
    monkeypatch.setattr(arty.client, "ANSWER_SECONDS", 0.05)
    monkeypatch.setattr(arty.client, "CHECK_SECONDS", 0.05)
    started = time.monotonic()
    assert ask(entity_for(arty, Silent()), "hi")[0] == arty.conversation.NOT_REACHED
    assert connect(arty, Silent())[0]["errors"] == {"base": "cannot_connect"}
    assert time.monotonic() - started < 10


def test_connecting_checks_the_key_before_saving(arty):
    session = Session(Answer(200, {"ok": True}))
    result, flow = connect(arty, session, f" {ADDRESS}/ ", f" {KEY}\n")
    assert result == {"type": "create_entry", "title": "Arty", "data": {"address": ADDRESS, "key": KEY}}
    assert flow.matched == {"address": ADDRESS}
    assert session.sent[0][:2] == ("GET", f"{ADDRESS}/v1/home-voice")


def test_connecting_says_what_is_wrong(arty):
    for answer, errors in ((Answer(401), {"key": "invalid_auth"}), (Answer(500), {"base": "cannot_connect"}),
                           (arty.aiohttp.ClientError("down"), {"base": "cannot_connect"})):
        assert connect(arty, Session(answer))[0]["errors"] == errors


def test_the_key_is_never_sent_in_the_clear_across_the_internet_or_to_an_odd_address(arty):
    for address in ("http://arty.example.org", "http://203.0.114.7:8081", "ftp://192.0.2.9", "192.0.2.9:8081", "https://", "http://a@192.0.2.9",
                    "https://arty.example.org/other?x=1", "http://192.0.2.9:port", "", "http://134744072:8081", "http://0x8080808",
                    "http://8\u30028\u30028\u30028", "http://arty\u3002example\u3002org", "http://010.8.8.8", "http://8.2056"):
        session = Session()
        assert connect(arty, session, address)[0]["errors"] == {"address": "bad_address"}, address
        assert session.sent == []
    for address in ("https://arty.example.org", "http://arty.local:8081", "http://arty:8081", "http://[::1]:8081", "http://3dprinter", "http://10.0.0.4"):
        assert arty.client.cleaned_address(address) == address


def test_the_entry_brings_and_takes_away_only_the_conversation_agent(arty):
    calls = []

    async def forwards(entry, platforms):
        calls.append(("set up", platforms))

    async def unloads(entry, platforms):
        calls.append(("unload", platforms))
        return True
    hass = types.SimpleNamespace(config_entries=types.SimpleNamespace(async_forward_entry_setups=forwards, async_unload_platforms=unloads))
    assert asyncio.run(arty.setup.async_setup_entry(hass, None)) and asyncio.run(arty.setup.async_unload_entry(hass, None))
    assert calls == [("set up", ["conversation"]), ("unload", ["conversation"])]
