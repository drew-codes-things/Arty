import json
import os
import struct
import sys
import time
from pathlib import Path

LENGTHS = struct.Struct(">II")
STATE = Path(sys.argv[2])
PLAN = json.loads((STATE / "plan.json").read_text())
MESSAGE = {"id": "M1", "chat": "4915550000001@s.whatsapp.net", "sender": "4915550000001", "sent_at": 1_800_000_000, "text": "hi",
           "is_readable": True, "is_vouched_for": True, "is_passed_on": False, "is_recorded": False}


def say(header, data=b""):
    written = json.dumps(header).encode()
    sys.stdout.buffer.write(LENGTHS.pack(len(written), len(data)) + written + data)
    sys.stdout.buffer.flush()


def heard():
    lengths = sys.stdin.buffer.read(LENGTHS.size)
    if len(lengths) < LENGTHS.size:
        return None
    header_bytes, data_bytes = LENGTHS.unpack(lengths)
    header = json.loads(sys.stdin.buffer.read(header_bytes))
    data = sys.stdin.buffer.read(data_bytes)
    with (STATE / "heard.jsonl").open("a") as kept:
        kept.write(json.dumps({**header, "bytes": len(data)}) + "\n")
    return header


def answer_all():
    sent = 0
    while (asked := heard()) is not None:
        if asked["do"] == "taken":
            continue
        if PLAN.get("is_silent"):
            continue
        sent += asked["do"] in ("text", "file")
        planned = PLAN.get("answers", {}).get(asked["do"], {})
        say({"say": "answer", "call": asked["call"], "id": f"SENT{sent}", **planned}, b"x" * PLAN.get("file_bytes", 0) if asked["do"] == "fetch" else b"")


def main():
    with (STATE / "started").open("a") as kept:
        kept.write(f"{sys.argv[1]}\n")
    (STATE / "settings.json").write_text(json.dumps(sorted(os.environ)))
    print(PLAN.get("cries", ""), end="", file=sys.stderr, flush=True)
    say({"say": "hello", "version": PLAN.get("version", 1)})
    sys.stdout.buffer.write(bytes.fromhex(PLAN.get("raw", "")))
    sys.stdout.buffer.flush()
    for header in PLAN.get("says", []):
        say(header)
    for number, message in enumerate(PLAN.get("messages", []), 1):
        say({"say": "message", "number": number, "message": {**MESSAGE, **message}})
    if PLAN.get("is_deaf"):
        time.sleep(60)
    if "why" in PLAN:
        say({"say": "ended", "why": PLAN["why"]})
        return
    if not PLAN.get("dies"):
        answer_all()


main()
