import hashlib
import http.client
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import unittest.mock
import urllib.parse
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_review_brain import Server  # noqa: E402

import api_keys  # noqa: E402
import brain  # noqa: E402
import later_queue  # noqa: E402
import scheduler  # noqa: E402
import secret_scrub  # noqa: E402
import media  # noqa: E402
import room  # noqa: E402
import share_links  # noqa: E402
import store  # noqa: E402

DOCS = Path(__file__).resolve().parents[2] / "docs"
HOUR = 3600
NOW = 1_800_000_000.0
RESULT = "Three good backup guides:\n1. Keep two copies.\n2. Test a restore."
SCRIPTED = "<script>alert('shared')</script><img src=x onerror=alert(1)>"
ROOM_SECRET = "room-test-key-share-links"
MARKED = {"X-Arty-Other-Account": "1"}
SECRET_IN_RESULT = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
PRIVATE_CHAT = "my bank pin is 4321 and this stays in the chat"
TIMING_FREE_HEADERS = ("Content-Type", "Content-Security-Policy", "Referrer-Policy", "X-Robots-Tag",
                       "X-Content-Type-Options", "X-Frame-Options", "Cache-Control", "Content-Length")


def finished_task(result: str = RESULT, title: str = "Backup guides", history: dict | None = None) -> dict:
    task = store.create_task(title, "find backup guides and summarise them", "api")
    store.update_task(task["id"], status="done", result=result, **({"history": history} if history else {}))
    return store.get_task(task["id"])


def finished_later(answer: str = "A coast redwood.", context: list | None = None) -> dict:
    item, _ = later_queue.add({}, "What is the tallest tree?", context or [], "phone")
    later_queue.finish(item["id"], later_queue.DONE, answer)
    return item


def token_of(made: dict) -> str:
    return made["path"].rsplit("/", 1)[1]


class ShareState(unittest.TestCase):
    def setUp(self):
        store.init()
        later_queue.init()
        share_links.init()
        self.folder = Path(tempfile.mkdtemp(prefix="arty-share-test-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        for target, name, value in ((share_links, "SHARES_DIR", self.folder / "shares"),
                                    (media, "FILES_DIR", self.folder / "files")):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM share_links")
        share_links.address_limit.clear()
        share_links.link_limit.clear()
        self.addCleanup(share_links.address_limit.clear)
        self.addCleanup(share_links.link_limit.clear)

    def share(self, source: dict, kind: str = share_links.TASK, now: float = NOW, **more) -> dict:
        return share_links.create({"kind": kind, "id": source["id"], **more}, now)

    def page_text(self, token: str, now: float = NOW) -> str:
        served = share_links.view([share_links.PREFIX, token], "203.0.113.9", now)
        self.assertEqual(served.status, 200)
        return served.data.decode()


class Tokens(ShareState):
    def test_each_link_gets_a_long_random_token(self):
        task = finished_task()
        tokens = {token_of(self.share(task)) for _ in range(20)}
        self.assertEqual(len(tokens), 20)
        for token in tokens:
            self.assertGreaterEqual(len(token), 43)
            self.assertTrue(share_links.TOKEN_SHAPE.fullmatch(token))

    def test_only_the_tokens_hash_is_kept(self):
        token = token_of(self.share(finished_task()))
        with store.connect() as connection:
            rows = [dict(row) for row in connection.execute("SELECT * FROM share_links")]
        self.assertNotIn(token, json.dumps(rows))
        self.assertEqual(rows[0]["token_hash"], hashlib.sha256(token.encode()).hexdigest())
        self.assertNotIn(token.encode(), Path(store.DB_FILE).read_bytes())

    def test_the_list_never_shows_a_token_or_its_hash(self):
        made = self.share(finished_task())
        listed = json.dumps(share_links.listed(NOW))
        self.assertNotIn(token_of(made), listed)
        self.assertNotIn("token_hash", listed)
        self.assertNotIn(hashlib.sha256(token_of(made).encode()).hexdigest(), listed)


class Snapshot(ShareState):
    def test_later_changes_to_the_task_never_reach_the_link(self):
        task = finished_task()
        token = token_of(self.share(task))
        store.update_task(task["id"], result="changed after sharing", title="new title")
        page = self.page_text(token)
        self.assertIn("Keep two copies", page)
        self.assertNotIn("changed after sharing", page)
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM tasks WHERE id = ?", (task["id"],))
        self.assertIn("Keep two copies", self.page_text(token))

    def test_a_task_shares_its_title_and_result_and_nothing_else(self):
        task = finished_task(history={"messages": [{"role": "user", "content": PRIVATE_CHAT}]})
        page = self.page_text(token_of(self.share(task)))
        self.assertIn("Backup guides", page)
        self.assertNotIn(PRIVATE_CHAT, page)
        self.assertNotIn("find backup guides and summarise them", page)

    def test_a_later_answer_shares_the_question_and_answer_but_not_the_chat_before_it(self):
        item = finished_later(context=[{"role": "user", "content": PRIVATE_CHAT}])
        page = self.page_text(token_of(self.share(item, share_links.LATER)))
        self.assertIn("What is the tallest tree?", page)
        self.assertIn("A coast redwood.", page)
        self.assertNotIn(PRIVATE_CHAT, page)

    def test_only_a_finished_result_can_be_shared(self):
        running = store.create_task("Still going", "work", "api")
        store.update_task(running["id"], status="running")
        waiting, _ = later_queue.add({}, "Not yet answered", [], "phone")
        for kind, source, status in ((share_links.TASK, running, 409), (share_links.LATER, waiting, 409),
                                     (share_links.TASK, {"id": 99999}, 404), (share_links.LATER, {"id": 99999}, 404)):
            with self.subTest(kind=kind, id=source["id"]), self.assertRaises(share_links.ApiError) as refused:
                self.share(source, kind)
            self.assertEqual(refused.exception.status, status)

    def test_bad_requests_are_refused(self):
        task = finished_task()
        for body in ({"kind": "chat", "id": task["id"]}, {"kind": "task"}, {"kind": "task", "id": "1"},
                     {"kind": "task", "id": task["id"], "hours": 0},
                     {"kind": "task", "id": task["id"], "hours": share_links.LONGEST_HOURS + 1},
                     {"kind": "task", "id": task["id"], "hours": "soon"},
                     {"kind": "task", "id": task["id"], "files": "abc"},
                     {"kind": "task", "id": task["id"], "title": 5}):
            with self.subTest(body=body), self.assertRaises(share_links.ApiError) as refused:
                share_links.create(body, NOW)
            self.assertEqual(refused.exception.status, 400)

    def test_a_result_too_long_to_share_is_refused(self):
        task = finished_task(result="x" * (share_links.MOST_BODY_CHARS + 1))
        with self.assertRaises(share_links.ApiError) as refused:
            self.share(task)
        self.assertEqual(refused.exception.status, 413)


class Expiry(ShareState):
    def test_the_default_is_a_week_and_the_owner_can_pick_up_to_the_longest(self):
        task = finished_task()
        self.assertEqual(self.share(task)["expires"], NOW + share_links.DEFAULT_HOURS * HOUR)
        self.assertEqual(self.share(task, hours=2)["expires"], NOW + 2 * HOUR)
        self.assertEqual(self.share(task, hours=share_links.LONGEST_HOURS)["expires"],
                         NOW + share_links.LONGEST_HOURS * HOUR)

    def test_a_link_stops_working_when_it_runs_out(self):
        token = token_of(self.share(finished_task(), hours=1))
        self.assertEqual(share_links.view([share_links.PREFIX, token], "a", NOW + HOUR - 1).status, 200)
        self.assertEqual(share_links.view([share_links.PREFIX, token], "b", NOW + HOUR).status, 404)

    def test_run_out_links_leave_the_list_and_are_cleared(self):
        self.share(finished_task(), hours=1)
        self.assertEqual(len(share_links.listed(NOW)), 1)
        self.assertEqual(share_links.listed(NOW + HOUR), [])
        with store.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM share_links").fetchone()[0], 0)

    def test_only_so_many_links_can_be_live(self):
        task = finished_task()
        with unittest.mock.patch.object(share_links, "MOST_ACTIVE", 2):
            self.share(task)
            self.share(task)
            with self.assertRaises(share_links.ApiError) as refused:
                self.share(task)
        self.assertEqual(refused.exception.status, 429)


class Revoke(ShareState):
    def test_a_revoked_link_stops_at_once_and_its_copy_is_gone(self):
        made = self.share(finished_task())
        self.assertTrue(share_links.revoke(made["id"]))
        self.assertEqual(share_links.view([share_links.PREFIX, token_of(made)], "a", NOW).status, 404)
        self.assertEqual(share_links.listed(NOW), [])
        with store.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM share_links").fetchone()[0], 0)

    def test_a_revoked_links_id_is_never_given_to_a_new_link(self):
        task = finished_task()
        first = self.share(task)
        share_links.revoke(first["id"])
        self.assertGreater(self.share(task)["id"], first["id"])

    def test_revoking_an_unknown_link_says_so(self):
        self.assertFalse(share_links.revoke(4242))


class Escaping(ShareState):
    def test_a_script_in_a_result_is_shown_as_text(self):
        task = finished_task(result=SCRIPTED, title="<b>bold</b> title")
        page = self.page_text(token_of(self.share(task)))
        self.assertNotIn("<script", page)
        self.assertNotIn("<img", page)
        self.assertNotIn("<b>", page)
        self.assertIn("&lt;script&gt;", page)

    def test_a_title_the_owner_gives_is_escaped_too(self):
        page = self.page_text(token_of(self.share(finished_task(), title="<i>mine</i>")))
        self.assertIn("&lt;i&gt;mine&lt;/i&gt;", page)

    def test_a_secret_in_a_result_is_hidden(self):
        page = self.page_text(token_of(self.share(finished_task(result=f"key: {SECRET_IN_RESULT}"))))
        self.assertNotIn(SECRET_IN_RESULT, page)


class Files(ShareState):
    def stored(self, name: str = "report.txt", data: bytes = b"the report") -> dict:
        return media.save_bytes(data, name, "text/plain", "made")

    def linked(self, meta: dict) -> str:
        return f"Here it is: [{meta['name']}]({media.FILES_PUBLIC_URL}{urllib.parse.quote(media.download_path(meta))})"

    def test_a_file_link_in_a_result_never_carries_its_download_token(self):
        meta = self.stored()
        page = self.page_text(token_of(self.share(finished_task(result=self.linked(meta)))))
        self.assertNotIn(meta["token"], page)
        self.assertNotIn(media.DOWNLOAD_PREFIX, page)
        self.assertIn("report.txt", page)

    def test_files_are_only_served_when_the_owner_includes_them(self):
        meta = self.stored()
        token = token_of(self.share(finished_task(result=self.linked(meta))))
        self.assertEqual(share_links.view([share_links.PREFIX, token, share_links.FILES, "0"], "a", NOW).status, 404)

    def test_an_included_file_is_a_copy_served_as_a_download(self):
        meta = self.stored()
        made = self.share(finished_task(result=self.linked(meta)), files=[meta["id"]])
        self.assertEqual(made["files"], ["report.txt"])
        Path(meta["path"]).write_bytes(b"changed later")
        served = share_links.view([share_links.PREFIX, token_of(made), share_links.FILES, "0"], "a", NOW)
        self.assertEqual((served.status, served.data), (200, b"the report"))
        headers = dict(served.headers)
        self.assertTrue(headers["Content-Disposition"].startswith("attachment"))
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn(f"/{share_links.PREFIX}/{token_of(made)}/{share_links.FILES}/0", self.page_text(token_of(made)))

    def test_a_file_the_result_does_not_link_is_refused(self):
        other = self.stored("private.txt", b"not part of it")
        for files in ([other["id"]], ["0123456789abcdef0123"], ["../../etc"]):
            with self.subTest(files=files), self.assertRaises(share_links.ApiError) as refused:
                self.share(finished_task(), files=files)
            self.assertEqual(refused.exception.status, 400)

    def test_too_many_or_too_big_files_are_refused(self):
        metas = [self.stored(f"part{n}.txt") for n in range(share_links.MOST_FILES + 1)]
        result = "\n".join(self.linked(meta) for meta in metas)
        with self.assertRaises(share_links.ApiError) as refused:
            self.share(finished_task(result=result), files=[meta["id"] for meta in metas])
        self.assertEqual(refused.exception.status, 400)
        with unittest.mock.patch.object(share_links, "MOST_FILE_BYTES", 3), self.assertRaises(share_links.ApiError) as big:
            self.share(finished_task(result=self.linked(metas[0])), files=[metas[0]["id"]])
        self.assertEqual(big.exception.status, 413)

    def test_revoking_removes_the_copied_files(self):
        meta = self.stored()
        made = self.share(finished_task(result=self.linked(meta)), files=[meta["id"]])
        self.assertTrue(any(share_links.SHARES_DIR.iterdir()))
        share_links.revoke(made["id"])
        self.assertFalse(any(share_links.SHARES_DIR.iterdir()))


class Reach(ShareState):
    def test_without_a_share_address_the_link_is_for_the_home_network(self):
        with unittest.mock.patch.object(share_links, "SHARE_URL", ""):
            made = self.share(finished_task())
            listed = share_links.listed(NOW)
        self.assertEqual(made["reach"], share_links.HOME_REACH)
        self.assertEqual([share["reach"] for share in listed], [share_links.HOME_REACH])
        self.assertEqual(made["url"], f"{share_links.settings.PUBLIC_URL}{made['path']}")

    def test_a_public_https_address_makes_a_link_that_works_anywhere(self):
        with unittest.mock.patch.object(share_links, "SHARE_URL", "https://share.example.org"):
            made = self.share(finished_task())
            listed = share_links.listed(NOW)
        self.assertEqual(made["reach"], share_links.ANYWHERE_REACH)
        self.assertEqual([share["reach"] for share in listed], [share_links.ANYWHERE_REACH])
        self.assertEqual(made["url"], f"https://share.example.org{made['path']}")

    def test_only_an_https_address_off_the_home_network_counts_as_anywhere(self):
        anywhere = ("https://share.example.org", "https://arty.example.com:8443", "https://9.9.9.9",
                    "https://[2606:4700::1111]")
        home = ("", "http://share.example.org", "https://192.168.77.20", "https://10.0.0.5:8081", "https://127.0.0.1",
                "https://localhost", "https://arty.local", "https://arty.lan", "https://box.home.arpa", "https://arty",
                "https://[fd12:3456:789a::1]", "https://[::1]", "https://100.64.0.9", "ftp://share.example.org",
                "https://", "not a url", "https://192.168.0.200.", "https://localhost.", "https://arty.lan.", "https://arty.")
        for address in anywhere:
            with self.subTest(address=address):
                self.assertEqual(share_links.link_reach(address), share_links.ANYWHERE_REACH)
        for address in home:
            with self.subTest(address=address):
                self.assertEqual(share_links.link_reach(address), share_links.HOME_REACH)


class RateLimit(ShareState):
    def test_one_address_is_slowed_after_too_many_views(self):
        token = token_of(self.share(finished_task()))
        statuses = [share_links.view([share_links.PREFIX, token], "203.0.113.5", NOW).status
                    for _ in range(share_links.VIEWS_PER_ADDRESS + 1)]
        self.assertEqual(statuses[-1], 429)
        self.assertEqual(set(statuses[:-1]), {200})
        self.assertEqual(share_links.view([share_links.PREFIX, token], "203.0.113.6", NOW).status, 200)

    def test_guessing_from_one_address_is_slowed_too(self):
        statuses = {share_links.view([share_links.PREFIX, f"{n:043d}"], "203.0.113.7", NOW).status
                    for n in range(share_links.VIEWS_PER_ADDRESS + 1)}
        self.assertEqual(statuses, {404, 429})

    def test_one_link_is_slowed_however_many_addresses_ask(self):
        token = token_of(self.share(finished_task()))
        statuses = [share_links.view([share_links.PREFIX, token], f"198.51.100.{n}", NOW).status
                    for n in range(share_links.VIEWS_PER_LINK + 1)]
        self.assertEqual(statuses[-1], 429)
        self.assertEqual(set(statuses[:-1]), {200})

    def test_the_window_moves_on(self):
        clock = [0.0]
        limit = share_links.ViewLimit(2, clock=lambda: clock[0])
        self.assertEqual([limit.allows("a"), limit.allows("a"), limit.allows("a")], [True, True, False])
        clock[0] = share_links.LIMIT_WINDOW_SECONDS + 1
        self.assertTrue(limit.allows("a"))

    def test_the_limit_keeps_a_bounded_number_of_callers(self):
        limit = share_links.ViewLimit(5, most_keys=10)
        for n in range(50):
            limit.allows(str(n))
        self.assertLessEqual(len(limit.seen), 10)


class OverHttp(ShareState, Server):
    def setUp(self):
        ShareState.setUp(self)
        Server.setUp(self)
        for patch in (unittest.mock.patch.object(api_keys, "ROOM_KEY", ROOM_SECRET),
                      unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({"127.0.0.1"})),
                      unittest.mock.patch.object(brain, "room_gate", room.Gate())):
            patch.start()
            self.addCleanup(patch.stop)

    def made(self, **more) -> dict:
        status, body = self.request("POST", "/v1/shares", body={"kind": "task", "id": finished_task()["id"], **more})
        self.assertEqual(status, 201, body)
        return json.loads(body)

    def view(self, path: str, headers: dict | None = None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()

    def test_the_owner_makes_lists_and_revokes_a_link(self):
        made = self.made(hours=3)
        self.assertTrue(made["url"].endswith(made["path"]))
        self.assertIn(made["reach"], (share_links.ANYWHERE_REACH, share_links.HOME_REACH))
        status, body = self.request("GET", "/v1/shares")
        self.assertEqual(status, 200)
        listed = json.loads(body)["shares"]
        self.assertEqual([share["id"] for share in listed], [made["id"]])
        self.assertNotIn(token_of(made), body.decode())
        self.assertEqual(self.view(made["path"])[0], 200)
        self.assertEqual(self.request("DELETE", f"/v1/shares/{made['id']}")[0], 200)
        self.assertEqual(self.view(made["path"])[0], 404)
        self.assertEqual(self.request("DELETE", f"/v1/shares/{made['id']}")[0], 404)
        self.assertEqual(self.request("DELETE", "/v1/shares/not-a-number")[0], 404)

    def test_the_view_has_strict_headers_and_no_scripts(self):
        status, headers, body = self.view(self.made()["path"])
        self.assertEqual(status, 200)
        policy = headers["Content-Security-Policy"]
        self.assertIn("default-src 'none'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertNotIn("script-src", policy)
        self.assertNotIn(b"<script", body)
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertIn("noindex", headers["X-Robots-Tag"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn(b"noindex", body)

    def test_the_view_ignores_keys_and_cookies_and_sets_none(self):
        path = self.made()["path"]
        status, headers, _ = self.view(path, {"Authorization": "Bearer wrong", "Cookie": "session=abc"})
        self.assertEqual(status, 200)
        self.assertNotIn("Set-Cookie", headers)
        status, headers, _ = self.view(path, {"Authorization": f"Bearer {os.environ['BRAIN_API_KEY']}"})
        self.assertEqual(status, 200)
        self.assertNotIn("Set-Cookie", headers)

    def test_unknown_run_out_and_revoked_links_answer_the_same(self):
        revoked = self.made()
        self.request("DELETE", f"/v1/shares/{revoked['id']}")
        run_out = self.made(hours=1)
        answers = []
        with unittest.mock.patch.object(share_links.time, "time", return_value=NOW + 10 * share_links.LONGEST_HOURS * HOUR):
            for path in (revoked["path"], run_out["path"], f"/{share_links.PREFIX}/{'A' * 43}",
                         f"/{share_links.PREFIX}/short", f"/{share_links.PREFIX}",
                         f"{run_out['path']}/{share_links.FILES}/0", f"/{share_links.PREFIX}/{'A' * 43}/{share_links.FILES}/0"):
                status, headers, body = self.view(path)
                answers.append((status, {name: headers.get(name) for name in TIMING_FREE_HEADERS}, body))
        self.assertEqual(len({json.dumps([a[0], a[1], a[2].decode()]) for a in answers}), 1, answers)
        self.assertEqual(answers[0][0], 404)

    def test_only_the_owner_can_make_list_or_revoke_links(self):
        task = finished_task()
        requests = (("POST", "/v1/shares", {"kind": "task", "id": task["id"]}), ("GET", "/v1/shares", None),
                    ("DELETE", "/v1/shares/1", None))
        for method, path, body in requests:
            with self.subTest(method=method, path=path):
                self.assertEqual(self.request(method, path, body=body, authorised=False)[0], 401)
                self.assertEqual(self.request(method, path, body=body, headers=MARKED)[0], 403)
                room_key = {"Authorization": f"Bearer {ROOM_SECRET}"}
                self.assertEqual(self.request(method, path, body=body, headers=room_key, authorised=False)[0],
                                 401 if method == "DELETE" else 403)
        with store.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM share_links").fetchone()[0], 0)

    def test_a_device_key_of_the_owner_can_share(self):
        device_key = brain.make_device_key("Phone", "203.0.113.9")["api_key"]
        status, _ = self.request("POST", "/v1/shares", body={"kind": "task", "id": finished_task()["id"]},
                                 headers={"Authorization": f"Bearer {device_key}"}, authorised=False)
        self.assertEqual(status, 201)

    def test_the_checks_in_the_cloudflare_guide_are_refused_by_the_brain_too(self):
        status, _, body = self.view("/shared/../v1/models")
        self.assertIn(status, (400, 404))
        self.assertNotIn(b'"data"', body)
        self.assertEqual(self.view("/sharedx")[0], 401)

    def test_a_device_is_still_revoked_when_its_links_cannot_be_cleared_yet(self):
        device = brain.make_device_key("Phone", "203.0.113.9")
        status, body = self.request("POST", "/v1/shares", body={"kind": "task", "id": finished_task()["id"]},
                                    headers={"Authorization": f"Bearer {device['api_key']}"}, authorised=False)
        self.assertEqual(status, 201)
        with unittest.mock.patch.object(share_links, "forget_where", side_effect=sqlite3.OperationalError("locked")), \
                self.assertLogs("brain", "ERROR"):
            self.assertEqual(self.request("DELETE", f"/v1/devices/{device['id']}")[0], 200)
        self.assertEqual(self.view(json.loads(body)["path"])[0], 404)

    def test_revoking_a_device_ends_its_links_but_not_the_main_keys(self):
        device = brain.make_device_key("Phone", "203.0.113.9")
        status, body = self.request("POST", "/v1/shares", body={"kind": "task", "id": finished_task()["id"]},
                                    headers={"Authorization": f"Bearer {device['api_key']}"}, authorised=False)
        self.assertEqual(status, 201)
        from_device = json.loads(body)
        from_main = self.made()
        self.assertEqual(self.request("DELETE", f"/v1/devices/{device['id']}")[0], 200)
        self.assertEqual(self.view(from_device["path"])[0], 404)
        self.assertEqual(self.view(from_main["path"])[0], 200)
        listed = json.loads(self.request("GET", "/v1/shares")[1])["shares"]
        self.assertEqual([share["id"] for share in listed], [from_main["id"]])

    def test_a_share_token_is_never_written_to_the_log(self):
        path = self.made()["path"]
        with self.assertLogs("brain", "INFO") as logged:
            self.view(path)
            self.view(f"{path}/{share_links.FILES}/0")
        self.assertFalse(any(token_of({"path": path}) in line for line in logged.output))

    def test_a_storage_fault_is_a_plain_try_again(self):
        path = self.made()["path"]
        with unittest.mock.patch.object(share_links, "found", side_effect=sqlite3.OperationalError("locked")):
            status, headers, body = self.view(path)
        self.assertEqual(status, 503)
        self.assertNotIn(b"locked", body)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")


class CreatorAndSweep(ShareState):
    def made_by(self, creator: str, **more) -> dict:
        return share_links.create({"kind": share_links.TASK, "id": finished_task()["id"], **more}, NOW, creator)

    def test_a_link_from_a_device_stops_when_the_device_is_revoked(self):
        device_id = brain.make_device_key("Old phone", "203.0.113.9")["id"]
        from_device = self.made_by(f"{share_links.DEVICE_CREATOR}{device_id}")
        from_main = self.made_by(share_links.MAIN_CREATOR)
        store.revoke_device(device_id)
        self.assertEqual(share_links.view([share_links.PREFIX, token_of(from_device)], "a", NOW).status, 404)
        self.assertEqual(share_links.view([share_links.PREFIX, token_of(from_main)], "a", NOW).status, 200)
        self.assertEqual(share_links.forget_device(device_id), 1)
        self.assertEqual([share["id"] for share in share_links.listed(NOW)], [from_main["id"]])

    def test_the_sweep_clears_run_out_links_and_links_of_revoked_devices(self):
        device_id = brain.make_device_key("Spare", "203.0.113.9")["id"]
        meta = media.save_bytes(b"x", "a.txt", "text/plain", "made")
        link = f"[a.txt]({media.FILES_PUBLIC_URL}{urllib.parse.quote(media.download_path(meta))})"
        run_out = share_links.create({"kind": "task", "id": finished_task(result=link)["id"], "hours": 1,
                                      "files": [meta["id"]]}, NOW, share_links.MAIN_CREATOR)
        self.made_by(f"{share_links.DEVICE_CREATOR}{device_id}")
        kept = self.made_by(share_links.MAIN_CREATOR)
        store.revoke_device(device_id)
        self.assertTrue(share_links.share_folder(run_out["id"]).exists())
        share_links.sweep(NOW + HOUR)
        with store.connect() as connection:
            ids = [row["id"] for row in connection.execute("SELECT id FROM share_links")]
        self.assertEqual(ids, [kept["id"]])
        self.assertFalse(share_links.share_folder(run_out["id"]).exists())

    def test_every_scheduler_tick_sweeps_share_links(self):
        with unittest.mock.patch.object(scheduler, "due_schedules_now", return_value=[]), \
                unittest.mock.patch.object(scheduler, "guarded") as guarded:
            scheduler.scheduler_tick(datetime(2026, 12, 18, 4, 0))
        self.assertIn("share links", [call.args[0] for call in guarded.call_args_list])

    def test_the_brain_sweeps_share_links_when_it_starts(self):
        with unittest.mock.patch.object(share_links, "sweep") as swept, \
                unittest.mock.patch.object(brain.personal, "init"), unittest.mock.patch.object(brain.lectures, "init"), \
                unittest.mock.patch.object(brain.media, "init"):
            brain.init_storage({})
        swept.assert_called_once_with()


class ShareScrubbing(unittest.TestCase):
    def test_service_tokens_are_hidden_everywhere(self):
        for secret in ("sk_live_" + "4eC39HqLyjWDarjtT1zdp7dc", "sk_test_" + "4eC39HqLyjWDarjtT1zdp7dc",
                       "rk_live_" + "4eC39HqLyjWDarjtT1zdp7dc", "npm_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
                       "SG." + "abcdefghijklmnopqrstuv" + "." + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopq",
                       "ya29." + "a0AfH6SMBx1y2z3A4b5C6d7E8f9G0h",
                       "123456789:" + "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw1",
                       "MTA1Mjk4NjQ1NjE5MDQ2MDAwMA" + ".GmS3zx." + "abcdefghijklmnopqrstuvwxyz0123456789AB"):
            with self.subTest(secret=secret[:6]):
                self.assertNotIn(secret, secret_scrub.scrubbed(f"use {secret} here"))

    def test_an_azure_account_key_is_hidden_and_its_name_kept(self):
        text = "DefaultEndpointsProtocol=https;AccountName=box;AccountKey=" + "Zm9vYmFyYmF6cXV4cXV1eA9+Zm9v/YmFyYmF6==" + ";"
        cleaned = secret_scrub.scrubbed(text)
        self.assertIn(f"AccountKey={secret_scrub.MASK};", cleaned)
        self.assertNotIn("Zm9vYmFyYmF6", cleaned)

    def test_the_share_pass_also_hides_prose_passwords_emails_and_home_addresses(self):
        text = ("The wifi password is hunter2, the door passcode: 4815. Mail first.last+x@example.org. "
                "The NAS is at 192.168.77.20, the router 10.0.0.1 and the box fd12:3456:789a::1 and fe80::1ff:fe23:4567:890a. "
                "Public DNS 9.9.9.9 stays.")
        cleaned = secret_scrub.scrubbed_for_sharing(text)
        for gone in ("hunter2", "4815", "first.last+x@example.org", "192.168.77.20", "10.0.0.1", "fd12:3456:789a::1",
                     "fe80::1ff:fe23:4567:890a"):
            self.assertNotIn(gone, cleaned)
        self.assertIn("9.9.9.9", cleaned)
        self.assertIn("The wifi password is", cleaned)

    def test_a_prose_password_already_hidden_is_not_hidden_twice(self):
        for text in ("password: hunter2!", "the password is hunter22.", "passcode: [hidden]"):
            with self.subTest(text=text):
                cleaned = secret_scrub.scrubbed_for_sharing(text)
                self.assertEqual(cleaned.count(secret_scrub.MASK), 1)
                self.assertNotIn(f"{secret_scrub.MASK}]", cleaned)

    def test_ordinary_scrubbing_keeps_prose_emails_and_addresses(self):
        text = "The password is fine and mail goes to someone@example.org from 192.168.77.20."
        self.assertEqual(secret_scrub.scrubbed(text), text)

    def test_a_shared_result_goes_through_the_share_pass(self):
        self.assertEqual(share_links.snapshot_text("ask someone@example.org"), f"ask {secret_scrub.MASK}")


class Documented(unittest.TestCase):
    def test_the_api_and_the_user_docs_describe_share_links(self):
        api = (DOCS / "API.md").read_text()
        for needle in ("POST /v1/shares", "GET /v1/shares", "DELETE /v1/shares/{id}", "/shared/{token}",
                       "BRAIN_SHARE_URL", "likely secrets are masked; check before sharing"):
            self.assertIn(needle, api)
        using = (DOCS / "using-arty.md").read_text()
        self.assertIn("Share", using)
        self.assertIn("home network", using)
        trust = (DOCS / "tools-trust-boundary.md").read_text()
        self.assertIn("/shared/{token}", trust)
        cloudflare = (DOCS / "cloudflare.md").read_text()
        self.assertIn("/shared/*", cloudflare)
        self.assertIn("--path-as-is", cloudflare)
        self.assertIn("/shared/../v1/models", cloudflare)
        self.assertIn("/sharedx", cloudflare)


if __name__ == "__main__":
    unittest.main()
