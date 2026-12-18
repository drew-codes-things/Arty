import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import arty_server
from process import brain, confirm

WINDOW = {"X-Arty-Token": arty_server.TOKEN}
client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")


def test_interrupting_withdraws_an_open_ask_so_the_waiting_step_is_not_run():
    ask = confirm.request("Let Arty click Place order?")
    outcome = []
    waiter = threading.Thread(target=lambda: outcome.append(confirm.wait(ask, timeout=10)))
    waiter.start()
    assert client.post("/interrupt", json={"chunks": 0}, headers=WINDOW).json()["withdrawn"] == 1
    waiter.join(5)
    assert outcome == [False]
    assert confirm.was_withdrawn(ask)
    assert not confirm.was_answered(ask)
    assert brain.withheld_step_result(ask) == brain.WITHDRAWN_STEP


def test_an_answer_after_the_interrupt_is_refused_as_withdrawn():
    ask = confirm.request("Let Arty send the message?")
    client.post("/interrupt", json={"chunks": 0}, headers=WINDOW)
    late = client.post("/confirm", json={"id": ask.id, "ok": True}, headers=WINDOW).json()
    assert late == {"ok": False, "withdrawn": True, "message": confirm.WITHDRAWN_MESSAGE}
    assert not ask.ok


def test_an_allow_racing_an_interrupt_is_either_taken_or_withdrawn_never_both():
    for _ in range(50):
        ask = confirm.request("Let Arty click Buy?")
        start = threading.Barrier(2)
        answered = []
        threads = [threading.Thread(target=lambda: (start.wait(), answered.append(confirm.answer(ask.id, True)))),
                   threading.Thread(target=lambda: (start.wait(), confirm.withdraw_all()))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        taken = answered == [True]
        assert taken != confirm.was_withdrawn(ask)
        assert ask.ok == taken


def test_withdrawn_is_not_reported_as_a_no_or_as_no_answer():
    ask = confirm.request("Let Arty type the address?")
    confirm.withdraw_all()
    result = brain.withheld_step_result(ask)
    assert "withdrawn" in result and "said no" not in result.replace("that they said no", "")
    assert result not in (brain.DECLINED_STEP, brain.UNANSWERED_STEP)
