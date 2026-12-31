import itertools
import json
import secrets
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "brain"))
import web_app  # noqa: E402

PAGE_PREFIX = "ios"
PAGE_FOLDER = Path(__file__).resolve().parents[1]
TEST_KEY = "fake-brain-test-key"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
POLLS_BEFORE_ANSWER = 2
MAX_FAKE_WAIT_SECONDS = 3
ANNOUNCEMENT_CHECK_SECONDS = 0.2
PNG_PIXEL = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                          "1f15c4890000000d4944415478da63f8cfc0f01f0005000201a5f1b3e70000000049454e44ae426082")
FILE_TOKEN = "t0k"
ANSWER = ("Here's what I found:\n\n- **Weather:** dry, 12C\n- Bins tonight\n\n"
          f"[report.txt](http://192.0.2.13:8443/arty-files/f1/{FILE_TOKEN}/report.txt)\n\n"
          f"![chart](http://192.0.2.13:8443/arty-files/f2/{FILE_TOKEN}/chart.png)\n\n<script>alert(1)</script>")

AUTO_LISTING = {"id": "auto", "name": "Arty Auto", "object": "model",
                "description": "Picks the model for each message: pictures and videos on looker:7b, code on qwen3:14b, "
                               "everything else on qwen3:14b with Arty's tools"}
FAKE_WINDOW = 24576
FAKE_USAGE = {"prompt_tokens": 6120, "completion_tokens": 88, "context_tokens": 6208, "cached_tokens": 5900, "tokens_per_second": 27.4}

ids = itertools.count(100)
lock = threading.Lock()
jobs: dict[str, dict] = {}
requests_seen: list[dict] = []
tasks = [
    {"id": 1, "title": "Delete old backups", "instructions": "Delete backups older than 30 days", "status": "waiting",
     "waiting": {"kind": "approval", "message": "Delete 3 backups from October?"}, "result": None, "updated": time.time()},
    {"id": 2, "title": "Summarise Proxmox guides", "instructions": "Find guides", "status": "done",
     "waiting": None, "result": "Guide one says " + "x" * 200, "updated": time.time() - 3600},
]
schedules = [{"id": 1, "title": "Morning briefing", "instructions": "Brief me", "description": "weekdays 08:00",
              "next_run": time.time() + 7200, "enabled": 1}]
events = [
    {"id": 5, "title": "Dentist", "start": "2026-11-05T15:00:00+00:00", "end": "2026-11-05T15:30:00+00:00", "all_day": False,
     "location": "Town hall", "repeats": False, "calendar": "Arty"},
    {"id": None, "title": "Bank holiday", "start": "2026-11-06T00:00:00+00:00", "end": "", "all_day": True,
     "location": "", "repeats": False, "calendar": "Google"},
]
announcements = [
    {"id": 1, "kind": "reminder", "title": "Bins", "message": "Put the bins out", "task_id": None, "actions": [], "created": time.time() - 600},
    {"id": 2, "kind": "approval", "title": "Task #1 needs you", "message": "Delete 3 backups from October?", "task_id": 1,
     "actions": ["approve", "deny"], "created": time.time() - 60},
]
lectures = [{"id": 1, "title": "Networking week 6", "status": "done", "duration": 3000, "cards": 12, "error": None,
             "created": time.time() - 86400, "notes": "## Subnetting\n- /24 has 254 hosts", "transcript": "..."}]
HOLD_SECONDS = 25
wait_state = {"busy": True}
ratings_state = {"refuse": False}
held_items: list[dict] = []
later_items = [
    {"id": 1, "message": "Compare three NAS boxes for the homelab and say which suits a small flat", "status": "waiting", "answer": None,
     "tools_used": [], "client": "ios", "created": time.time() - 600, "finished": None},
    {"id": 2, "message": "What changed in the last Proxmox release?", "status": "done",
     "answer": "**Version 9.1** added:\n\n- a new backup option\n- a storage fix\n\n<b>No markup here</b>", "tools_used": ["web_search"], "client": "ios",
     "created": time.time() - 7200, "finished": time.time() - 3600},
]
ratings: dict[int, dict] = {}
learned = [
    {"entity": "Sam", "type": "person", "fact": "Lives nearby", "learned": time.time() - 90, "source": "chat"},
    {"entity": "Garden", "type": "topic", "fact": "Has a pond <i>and</i> a shed", "learned": time.time() - 3000, "source": "tool"},
    {"entity": "Sam", "type": "person", "fact": "Plays five-a-side on Thursdays", "learned": time.time() - 90000, "source": "app"},
]
memory = {"entities": [{"name": "Sam", "entityType": "person", "observations": ["Plays five-a-side on Thursdays", "Lives nearby"]}]}


def fake_memory_edit(action, body):
    entity = next((e for e in memory["entities"] if e["name"].lower() == str(body.get("entity", "")).lower()), None)
    if action == "add":
        if entity is None:
            memory["entities"].append({"name": body["entity"], "entityType": "topic", "observations": [body["fact"]]})
        else:
            entity["observations"].append(body["fact"])
        return 201, {"entity": body["entity"], "fact": body["fact"]}
    if entity is None:
        return 404, {"error": {"message": f"nothing is saved about {body.get('entity')}"}}
    if action == "edit":
        entity["observations"] = [body["new"] if fact == body["old"] else fact for fact in entity["observations"]]
        return 200, {"entity": entity["name"], "fact": body["new"]}
    if action == "delete" and "fact" in body:
        entity["observations"].remove(body["fact"])
        return 200, {"entity": entity["name"], "removed": "fact"}
    if action == "delete":
        memory["entities"].remove(entity)
        return 200, {"entity": entity["name"], "removed": "entity"}
    return 404, {"error": {"message": "not found"}}


def held_view(item):
    left = max(0.0, item["runs_at"] - time.time())
    state = item["state"]
    if state == "counting" and left <= 0:
        state = "done"
    return {"id": item["id"], "tool": item["tool"], "kind": item["kind"], "summary": item["summary"], "state": state,
            "created": item["created"], "runs_at": item["runs_at"], "seconds_left": left if state == "counting" else None}


def hold_for(said):
    if "email" not in said.lower():
        return
    held_items.append({"id": f"h{next(ids)}", "tool": "email_send", "kind": "send", "summary": "Email to Robin: lunch on Friday",
                       "state": "counting", "created": time.time(), "runs_at": time.time() + HOLD_SECONDS})


def fake_pick(body: dict) -> dict:
    said = json.dumps((body.get("messages") or [{}])[-1].get("content", "")).lower()
    auto = body.get("model") == "auto"
    role = ("code" if "python" in said else "agent" if "weather" in said or "calendar" in said else "chat") if auto else None
    return {"model": "qwen3:14b", "role": role, "auto": auto, "context_window": FAKE_WINDOW}


class FakeBrain(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("fake-brain %s\n" % (fmt % args))

    def send_json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_bytes(self, data, content_type, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        parts = urllib.parse.urlsplit(self.path)
        return [s for s in parts.path.split("/") if s], urllib.parse.parse_qs(parts.query)

    def authorised(self):
        if secrets.compare_digest(self.headers.get("Authorization", ""), f"Bearer {TEST_KEY}"):
            return True
        self.send_json(401, {"error": {"message": "invalid API key"}})
        return False

    def json_body(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        segments, query = self.route()
        if segments[:1] == [PAGE_PREFIX]:
            if urllib.parse.urlsplit(self.path).path == "/ios":
                self.send_response(301)
                self.send_header("Location", "/ios/")
                self.end_headers()
                return
            found = web_app.find(segments, PAGE_FOLDER)
            if found is None:
                return self.send_json(404, {"error": {"message": "not found"}})
            return self.send_bytes(found.read_bytes(), web_app.content_type(found), web_app.SECURITY_HEADERS)
        if not self.authorised():
            return
        if segments[:1] == ["arty-files"]:
            if segments[-1] == "chart.png":
                return self.send_bytes(PNG_PIXEL, "image/png")
            return self.send_bytes(b"report body", "text/plain")
        if segments == ["v1", "models"]:
            return self.send_json(200, {"auto": AUTO_LISTING, "data": [
                {"id": "Arty", "object": "model", "model": "qwen3:14b"},
                {"id": "arty/qwen3:14b", "name": "Arty (qwen3:14b)", "object": "model", "model": "qwen3:14b"},
                {"id": "arty/private:8b", "name": "Arty (Private 8B)", "object": "model", "model": "private:8b", "private": True},
                {"id": "solo/side-model:12b", "name": "side-model:12b (on its own: no Arty, no memory)", "object": "model", "model": "side-model:12b"},
            ]})
        if segments == ["v1", "held"]:
            return self.send_json(200, {"held": [held_view(item) for item in held_items]})
        if segments == ["v1", "wait"]:
            busy = wait_state["busy"]
            return self.send_json(200, {"busy": busy, "reason": "training" if busy else None, "message": "the GPU is training my own model" if busy else "",
                                        "free_at": None, "ahead": 0, "delayed": busy, "estimate_seconds": 150 if busy else None,
                                        "estimate": "about 3 minutes" if busy else None, "samples": 4})
        if segments == ["v1", "later"]:
            return self.send_json(200, {"items": later_items, "waiting": sum(1 for item in later_items if item["status"] == "waiting")})
        if segments == ["v1", "memory", "facts"]:
            offset = int(query.get("offset", ["0"])[0])
            limit = int(query.get("limit", ["50"])[0])
            page = learned[offset:offset + limit]
            following = offset + limit
            return self.send_json(200, {"facts": page, "total": len(learned), "offset": offset, "limit": limit,
                                        "next_offset": following if following < len(learned) else None})
        if len(segments) == 4 and segments[:3] == ["v1", "chat", "jobs"]:
            with lock:
                job = jobs.get(segments[3])
                if job is None:
                    return self.send_json(404, {"error": {"message": "no such chat job"}})
                job["polls"] += 1
                if job["polls"] <= POLLS_BEFORE_ANSWER:
                    busy = wait_state["busy"]
                    wait = {"busy": busy, "reason": "training" if busy else None, "delayed": busy, "estimate": "about 3 minutes" if busy else None}
                    return self.send_json(200, {"status": "running", "partial": "Here's what I found:", "arty": job["pick"], "wait": wait})
                report = {**job["pick"], "steps": 2, "usage": FAKE_USAGE}
                return self.send_json(200, {"status": "done", "answer": ANSWER, "tools_used": ["weather", "calendar"], "arty": report})
        if segments == ["v1", "announcements"]:
            after = int(query.get("after", ["0"])[0])
            deadline = time.time() + min(float(query.get("wait", ["0"])[0]), MAX_FAKE_WAIT_SECONDS)
            found = [a for a in announcements if a["id"] > after]
            while not found and time.time() < deadline:
                time.sleep(ANNOUNCEMENT_CHECK_SECONDS)
                found = [a for a in announcements if a["id"] > after]
            last = found[-1]["id"] if found else max([after] + [a["id"] for a in announcements])
            return self.send_json(200, {"announcements": found[-50:], "last": last})
        if segments == ["v1", "tasks"]:
            return self.send_json(200, {"tasks": tasks})
        if segments == ["v1", "schedules"]:
            return self.send_json(200, {"schedules": [s for s in schedules if s["enabled"]]})
        if segments == ["v1", "calendar"]:
            return self.send_json(200, {"events": events})
        if segments == ["v1", "memory"]:
            return self.send_json(200, memory)
        if segments == ["v1", "lectures"]:
            return self.send_json(200, {"lectures": lectures})
        if len(segments) == 3 and segments[:2] == ["v1", "lectures"]:
            return self.send_json(200, next(l for l in lectures if l["id"] == int(segments[2])))
        if segments == ["test", "requests"]:
            return self.send_json(200, {"requests": requests_seen})
        return self.send_json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        segments, _ = self.route()
        if not self.authorised():
            return
        if segments == ["v1", "files"]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            self.rfile.read(length)
            name = urllib.parse.unquote_plus(self.headers.get("X-Filename", "upload"))
            return self.send_json(201, {"id": f"file{next(ids)}", "name": name, "mime": self.headers.get("Content-Type"), "kind": "other", "size": length})
        body = self.json_body()
        requests_seen.append({"path": self.path, "body": body})
        if segments == ["test", "announce"]:
            announcements.append({"id": announcements[-1]["id"] + 1, "kind": "alert", "title": body.get("title", "Alert"),
                                  "message": body.get("message", ""), "task_id": None, "actions": [], "created": time.time()})
            return self.send_json(201, {"ok": True})
        if segments == ["v1", "chat", "jobs"]:
            job_id = f"job{next(ids)}"
            with lock:
                jobs[job_id] = {"polls": 0, "pick": fake_pick(body)}
            hold_for(json.dumps((body.get("messages") or [{}])[-1].get("content", "")))
            return self.send_json(202, {"id": job_id})
        if segments == ["test", "ratings"]:
            ratings_state["refuse"] = bool(body.get("refuse", False))
            return self.send_json(200, ratings_state)
        if segments == ["test", "wait"]:
            wait_state["busy"] = bool(body.get("busy", True))
            return self.send_json(200, wait_state)
        if len(segments) == 4 and segments[:2] == ["v1", "held"] and segments[3] == "undo":
            item = next((held for held in held_items if held["id"] == segments[2]), None)
            if item is None:
                return self.send_json(404, {"error": {"message": "nothing held with that id"}})
            if item["state"] != "counting" or item["runs_at"] <= time.time():
                return self.send_json(409, {"error": {"message": "That already went through."}})
            item["state"] = "cancelled"
            return self.send_json(200, {"undone": [held_view(item)]})
        if segments == ["v1", "memory", "forget-recent"]:
            cutoff = time.time() - int(body["minutes"]) * 60
            gone = [item for item in learned if item["learned"] >= cutoff]
            learned[:] = [item for item in learned if item["learned"] < cutoff]
            return self.send_json(200, {"minutes": body["minutes"], "removed": len(gone), "facts": [{"entity": i["entity"], "fact": i["fact"]} for i in gone],
                                        "entities_removed": []})
        if len(segments) == 3 and segments[:2] == ["v1", "memory"]:
            return self.send_json(*fake_memory_edit(segments[2], body))
        if segments == ["v1", "ratings"]:
            if ratings_state["refuse"] or body.get("private"):
                return self.send_json(403, {"error": {"message": "ratings are not kept for private chats"}})
            rating_id = next(ids)
            ratings[rating_id] = body
            return self.send_json(201, {"id": rating_id, "rating": body["rating"]})
        if segments == ["v1", "tasks"]:
            task = {"id": next(ids), "title": body["instructions"][:40], "instructions": body["instructions"], "status": "queued",
                    "waiting": None, "result": None, "updated": time.time()}
            tasks.insert(0, task)
            return self.send_json(201, task)
        if len(segments) == 4 and segments[:2] == ["v1", "tasks"]:
            task = next(t for t in tasks if t["id"] == int(segments[2]))
            task["status"] = {"approve": "running", "deny": "cancelled", "done": "running", "cancel": "cancelled"}[segments[3]]
            task["waiting"] = None
            return self.send_json(200, {"message": f"Task #{task['id']}: {segments[3]} recorded."})
        if segments == ["v1", "schedules"]:
            schedules.append({"id": next(ids), "title": body["instructions"], "instructions": body["instructions"],
                              "description": body["when"], "next_run": time.time() + 3600, "enabled": 1})
            return self.send_json(201, {"message": f"Scheduled: {body['instructions']} ({body['when']})."})
        if segments == ["v1", "calendar"]:
            events.append({"id": next(ids), "title": body["title"], "start": "2026-11-07T10:00:00+00:00", "end": "", "all_day": False,
                           "location": body.get("location", ""), "repeats": False, "calendar": "Arty"})
            return self.send_json(201, {"message": f"Added {body['title']}."})
        if segments == ["v1", "lectures"]:
            lecture = {"id": next(ids), "title": body["title"], "status": "queued", "duration": None, "cards": 0, "error": None, "created": time.time()}
            lectures.insert(0, lecture)
            return self.send_json(202, lecture)
        return self.send_json(404, {"error": {"message": "not found"}})

    def do_DELETE(self):
        segments, _ = self.route()
        if not self.authorised():
            return
        if len(segments) == 3 and segments[:2] == ["v1", "ratings"]:
            ratings.pop(int(segments[2]), None)
            return self.send_json(200, {"ok": True})
        if len(segments) == 3 and segments[:2] == ["v1", "later"]:
            item = next((later for later in later_items if str(later["id"]) == segments[2]), None)
            if item is None:
                return self.send_json(404, {"error": {"message": "no such item"}})
            if item["status"] != "waiting":
                return self.send_json(409, {"error": {"message": "It is already being answered."}})
            item["status"] = "cancelled"
            return self.send_json(200, item)
        if len(segments) == 3 and segments[:2] == ["v1", "schedules"]:
            for schedule in schedules:
                if schedule["id"] == int(segments[2]):
                    schedule["enabled"] = 0
            return self.send_json(200, {"ok": True})
        if len(segments) == 3 and segments[:2] == ["v1", "calendar"]:
            events[:] = [e for e in events if e["id"] != int(segments[2])]
            return self.send_json(200, {"ok": True})
        return self.send_json(404, {"error": {"message": "not found"}})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), FakeBrain).serve_forever()
