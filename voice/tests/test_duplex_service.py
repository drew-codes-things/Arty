import asyncio
import os
import sys
import time

import numpy
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "duplex"))

import engine
import events
import service
import vram

KEY = "service-test-secret-of-32-letters"
NONCE = "0123456789abcdef" * 2
SILENT_FRAME = bytes(engine.StandIn.frame_samples * 2)
WAIT_SECONDS = 5


def loud_sound(seconds):
    count = int(seconds * engine.RATE)
    return (numpy.sin(numpy.arange(count) * 0.2) * 12000).astype("<i2").tobytes()


class Desk:

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.proof = ""

    async def greet(self):
        await self.send("hello", {"nonce": NONCE})
        kind, data, _ = await self.next()
        assert kind == "hello" and data["proof"] == events.proof(KEY, "service", NONCE, data["nonce"])
        self.proof = events.proof(KEY, "caller", NONCE, data["nonce"])

    async def send(self, kind, data=None, payload=b""):
        self.writer.write(events.encode(kind, data, payload))
        await self.writer.drain()

    async def sound(self, pcm):
        for start in range(0, len(pcm), len(SILENT_FRAME)):
            await self.send("audio-chunk", payload=pcm[start:start + len(SILENT_FRAME)])

    async def next(self):
        return await asyncio.wait_for(events.read(self.reader), WAIT_SECONDS)

    async def until(self, wanted):
        seen = []
        async with asyncio.timeout(WAIT_SECONDS):
            while not seen or seen[-1][0] != wanted:
                seen.append(await self.next())
        return seen

    async def talk(self):
        await self.send("start", {"proof": self.proof})
        kind, data, _ = await self.next()
        assert kind == "started", data


def settings(**changes):
    return service.Settings(**{"key": KEY, "port": 0, "needed_mb": 1000, **changes})


def with_service(scenario, engine_maker=engine.StandIn, free_mb=lambda: 5000, wanted=True, **changes):
    async def run():
        duplex = service.Service(settings(**changes), engine_maker, free_mb)
        server = await duplex.open()
        port = server.sockets[0].getsockname()[1]
        desks = []

        async def desk(greets=True):
            opened = Desk(*await asyncio.open_connection("127.0.0.1", port))
            desks.append(opened)
            if greets:
                await opened.greet()
            return opened

        try:
            if wanted:
                await duplex.follow_wish(True)
                await asyncio.wait_for(duplex.loading, WAIT_SECONDS)
            return await scenario(duplex, desk)
        finally:
            for opened in desks:
                opened.writer.close()
            await duplex.close(server)

    return asyncio.run(run())


def test_it_only_listens_on_this_machine():
    async def scenario(duplex, desk):
        return [name.getsockname()[0] for name in duplex.server.sockets]

    assert with_service(scenario) == ["127.0.0.1"]


@pytest.mark.parametrize("environment", [{}, {"DUPLEX_SECRET": " "}, {"DUPLEX_SECRET": "short"}, {"ARTY_API_KEY": KEY}])
def test_it_does_not_start_without_a_secret_of_its_own(environment):
    with pytest.raises(SystemExit, match="DUPLEX_SECRET"):
        service.settings_from(environment)


@pytest.mark.parametrize("key", [None, "", "wrong", "s\u00e9rvice", 7, KEY, events.proof(KEY, "service", NONCE, NONCE)])
@pytest.mark.parametrize("kind", ["status", "start"])
def test_a_wrong_key_gets_nothing(kind, key):
    async def scenario(duplex, desk):
        caller = await desk()
        await caller.send(kind, {} if key is None else {"proof": key})
        answer = await caller.next()
        with pytest.raises(events.HungUp):
            await caller.next()
        return answer[:2], duplex.talks

    assert with_service(scenario) == (("refused", {"note": service.WRONG_KEY}), 0)


@pytest.mark.parametrize("kind, data", [("status", {}), ("start", {"proof": KEY}), ("start", {"key": KEY}), ("hello", {}), ("hello", {"nonce": "short"}), ("hello", {"nonce": 5})])
def test_a_caller_that_does_not_greet_first_gets_nothing(kind, data):
    async def scenario(duplex, desk):
        caller = await desk(greets=False)
        await caller.send(kind, data)
        answer = await caller.next()
        with pytest.raises(events.HungUp):
            await caller.next()
        return answer[:2], duplex.talks

    assert with_service(scenario) == (("refused", {"note": service.WRONG_KEY}), 0)


def test_a_proof_is_only_good_for_the_connection_it_was_made_for():
    async def scenario(duplex, desk):
        first, second = await desk(), await desk()
        await second.send("status", {"proof": first.proof})
        return (await second.next())[0]

    assert with_service(scenario) == "refused"


@pytest.mark.parametrize("free, words", [
    (lambda: 400, ["1000 MB", "400 MB"]), (lambda: (_ for _ in ()).throw(vram.NoNvidiaSmi("none")), ["no NVIDIA graphics card"]),
    (lambda: (_ for _ in ()).throw(vram.VramUnknown("odd")), ["couldn't read"])])
def test_it_says_in_one_sentence_why_it_is_not_offered_and_loads_nothing(free, words):
    made = []

    async def scenario(duplex, desk):
        await duplex.follow_wish(True)
        caller = await desk()
        await caller.send("status", {"proof": caller.proof})
        kind, status, _ = await caller.next()
        await caller.send("start", {"proof": caller.proof})
        refused = await caller.next()
        return kind, status, refused[:2]

    kind, status, refused = with_service(scenario, lambda: made.append("loaded"), free, wanted=False)
    assert kind == "status" and status["available"] is False and status["ready"] is False
    assert all(word in status["note"] for word in words)
    assert status["note"].count(". ") == 0 and status["note"].endswith(".")
    assert refused[0] == "refused" and made == []


def test_the_model_is_loaded_only_when_it_is_wanted_and_let_go_when_not():
    made = []

    def make():
        made.append("loaded")
        return engine.StandIn()

    async def scenario(duplex, desk):
        caller = await desk()
        await caller.send("status", {"proof": caller.proof, "wanted": False})
        before = (await caller.next())[1], list(made)
        await caller.send("status", {"proof": caller.proof, "wanted": True})
        await caller.next()
        await asyncio.wait_for(duplex.loading, WAIT_SECONDS)
        await caller.send("status", {"proof": caller.proof, "wanted": True})
        loaded = (await caller.next())[1]
        await caller.send("status", {"proof": caller.proof, "wanted": False})
        return before, loaded, (await caller.next())[1], duplex.engine

    before, loaded, after, left = with_service(scenario, make, wanted=False)
    assert before == ({"available": True, "ready": False, "note": ""}, [])
    assert loaded["ready"] is True and made == ["loaded"]
    assert after["ready"] is False and left is None


def test_a_loaded_model_is_still_offered_though_it_fills_the_card():
    free = [5000]

    async def scenario(duplex, desk):
        free[0] = 10
        return duplex.status()

    assert with_service(scenario, free_mb=lambda: free[0]) == {"available": True, "ready": True, "note": ""}


def test_a_model_nobody_asks_for_any_more_is_let_go():
    async def scenario(duplex, desk):
        for _ in range(100):
            if duplex.engine is None:
                return True
            await asyncio.sleep(0.02)
        return False

    assert with_service(scenario, wish_seconds=0.05, tidy_seconds=0.02)


def test_a_model_that_cannot_load_is_not_offered():
    def broken():
        raise OSError("/a/private/path is gone")

    async def scenario(duplex, desk):
        return duplex.status()

    status = with_service(scenario, broken)
    assert status["available"] is False and "couldn't be loaded" in status["note"] and "private" not in status["note"]


def test_sound_goes_in_and_comes_back_while_still_talking():
    async def scenario(duplex, desk):
        caller = await desk()
        await caller.talk()
        await caller.sound(loud_sound(0.5) + SILENT_FRAME * 12)
        frames = []
        while not any(data.get("text") for _, data, _ in frames):
            frames.append(await caller.next())
        return frames

    frames = with_service(scenario)
    assert {kind for kind, _, _ in frames} == {"audio-chunk"}
    assert all(len(payload) == len(SILENT_FRAME) for _, _, payload in frames)
    assert any(any(payload) for _, _, payload in frames)


def test_stop_sends_no_sound_after_it():
    async def scenario(duplex, desk):
        caller = await desk()
        await caller.talk()
        await caller.sound(loud_sound(0.5) + SILENT_FRAME * 30)
        await caller.until("audio-chunk")
        await asyncio.sleep(0.05)
        await caller.send("stop")
        seen = await caller.until("ended")
        with pytest.raises(events.HungUp):
            await caller.next()
        return seen, duplex.talks

    seen, talks = with_service(scenario, lambda: engine.StandIn(step_seconds=0.2))
    assert seen == [("ended", {"why": "stopped"}, b"")] and talks == 0


def test_the_last_word_reaches_a_caller_that_is_still_sending():
    async def scenario(duplex, desk):
        caller = await desk()
        await caller.talk()
        caller.writer.write(events.encode("stop") + events.encode("audio-chunk", None, SILENT_FRAME) * 40)
        return (await caller.until("ended"))[-1][1]

    for _ in range(10):
        assert with_service(scenario) == {"why": "stopped"}


def test_only_one_talk_at_a_time():
    async def scenario(duplex, desk):
        first, second = await desk(), await desk()
        await first.talk()
        await second.send("start", {"proof": second.proof})
        refused = (await second.next())[:2]
        await first.send("stop")
        await first.until("ended")
        third = await desk()
        await third.talk()
        return refused

    assert with_service(scenario) == ("refused", {"note": service.BUSY})


def test_too_many_callers_are_turned_away():
    async def scenario(duplex, desk):
        waiting = [await desk() for _ in range(3)]
        await asyncio.sleep(0.05)
        with pytest.raises((events.HungUp, ConnectionError)):
            await (await desk()).next()
        return len(waiting)

    assert with_service(scenario, most_callers=3) == 3


def test_a_caller_that_says_nothing_is_hung_up_on():
    async def scenario(duplex, desk):
        with pytest.raises(events.HungUp):
            await (await desk(greets=False)).next()

    with_service(scenario, hello_seconds=0.1)


@pytest.mark.parametrize("limit, sound, why", [
    ({"talk_seconds": 0.3}, SILENT_FRAME, "time"), ({"quiet_seconds": 0.2}, b"", "no sound"),
    ({"backlog_seconds": 0.5}, SILENT_FRAME * 8, "too much sound")])
def test_a_talk_ends_at_its_limits(limit, sound, why):
    async def scenario(duplex, desk):
        caller = await desk()
        await caller.talk()

        async def keep_sending():
            while sound:
                await caller.send("audio-chunk", payload=sound)
                await asyncio.sleep(0.05)

        sender = asyncio.create_task(keep_sending())
        ended = (await caller.until("ended"))[-1][1]
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)
        return ended, duplex.talks

    assert with_service(scenario, **limit) == ({"why": why}, 0)


@pytest.mark.parametrize("sent", [
    b"not json\n", b'{"type": "audio-chunk", "payload_length": 99999999}\n', b'{"type": "audio-chunk", "payload_length": -1}\n',
    b"x" * 9000 + b"\n", events.encode("audio-chunk", None, b"odd"), events.encode("dance"), b"[1]\n",
    b'{"type": "audio-chunk", "payload_length": 65538}\n' + bytes(65538)])
def test_nonsense_ends_the_talk_and_the_service_goes_on(sent):
    async def scenario(duplex, desk):
        caller = await desk()
        await caller.talk()
        caller.writer.write(sent)
        ended = (await caller.until("ended"))[-1][1]
        again = await desk()
        await again.talk()
        return ended

    assert with_service(scenario) == {"why": "bad request"}


def test_a_failing_model_ends_the_talk_with_a_word_and_not_its_details():
    class Failing(engine.StandIn):
        def talk(self):
            raise RuntimeError("secret detail")

    async def scenario(duplex, desk):
        caller = await desk()
        await caller.send("start", {"proof": caller.proof})
        return (await caller.next())[:2], duplex.talks

    assert with_service(scenario, Failing) == (("ended", {"why": "failed"}), 0)


@pytest.mark.parametrize("last_words", [b"", events.encode("stop")])
def test_a_caller_that_leaves_frees_the_place(last_words, caplog):
    async def scenario(duplex, desk):
        caller = await desk()
        await caller.talk()
        await caller.sound(SILENT_FRAME * 5)
        caller.writer.write(last_words)
        caller.writer.transport.abort() if not last_words else caller.writer.close()
        for _ in range(100):
            if duplex.talks == 0:
                return True
            await asyncio.sleep(0.02)
        return False

    assert with_service(scenario)
    assert "Unhandled" not in caplog.text


def test_nothing_that_was_heard_or_said_is_kept(tmp_path, monkeypatch, caplog):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    caplog.set_level("DEBUG")

    async def scenario(duplex, desk):
        caller = await desk()
        await caller.talk()
        await caller.sound(loud_sound(0.5) + SILENT_FRAME * 12)
        said = ""
        while not said:
            said = (await caller.next())[1].get("text", "")
        await caller.send("stop")
        await caller.until("ended")
        return said

    said = with_service(scenario)
    assert list(tmp_path.iterdir()) == []
    assert said.strip() and said.strip() not in caplog.text


def test_the_stand_in_is_only_used_when_it_is_asked_for():
    env = {"DUPLEX_SECRET": KEY}
    assert service.engine_from({**env, "DUPLEX_ENGINE": "stand-in"}) is engine.StandIn
    assert service.engine_from(env) is not engine.StandIn
    with pytest.raises(SystemExit, match="DUPLEX_ENGINE"):
        service.engine_from({**env, "DUPLEX_ENGINE": "other"})


def test_a_slow_model_never_holds_up_a_status_question():
    async def scenario(duplex, desk):
        caller, asker = await desk(), await desk()
        await caller.talk()
        await caller.send("audio-chunk", payload=SILENT_FRAME * 3)
        await asyncio.sleep(0.05)
        began = time.monotonic()
        await asker.send("status", {"proof": asker.proof})
        await asker.next()
        return time.monotonic() - began

    assert with_service(scenario, lambda: engine.StandIn(step_seconds=0.6)) < 0.5
