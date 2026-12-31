import io
import json
import logging
import re
import shutil
import sys
import time
import unittest
import unittest.mock
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import Server  # noqa: E402

import later_queue  # noqa: E402
import media  # noqa: E402
import secret_scrub  # noqa: E402
import share_links  # noqa: E402
import step_details  # noqa: E402
import store  # noqa: E402

IBAN = "DE89370400440532013000"
CARD = "4111111111111111"
TOKEN = "sk-a1B2c3D4e5F6g7H8i9J0k1L2m3N4x"
UNLUCKY_KEYS = (f"{IBAN}-a1B2c3D4e", f"a1B2c3D4e-{IBAN}", TOKEN)
UNLUCKY_SHARE = f"{IBAN}-a1B2c3D4e5F6g7H8i9J0"
PLAIN_KEY = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"
DASHED_KEY = "a1B2c3D4-5F6g7H8i9J0k_L2m3N4o5P6"
KEPT_VIEWS = (secret_scrub.scrubbed, secret_scrub.scrubbed_for_saving, secret_scrub.scrubbed_value, secret_scrub.scrubbed_with_said_passwords,
              secret_scrub.scrubbed_for_the_owner)


def printed(text: str) -> str:
    stream = io.StringIO()
    secret_scrub.ScrubbedOutput(stream).write(f"{text}\n")
    return stream.getvalue()


def logged(text: str) -> str:
    return secret_scrub.ScrubbingFormatter().format(logging.LogRecord("brain", logging.INFO, "brain.py", 1, "%s", (text,), None))


VIEWS_THAT_HIDE_KEYS = (secret_scrub.scrubbed_for_log, secret_scrub.scrubbed_for_an_opened_step, step_details.without_secrets, printed, logged)
CONTENT = b"the whole report"
MANY_CHARS = 100_000
MOST_TIMES_AS_LONG = 4
LINK_IN_AN_ANSWER = re.compile(r"\]\((https?://[^)\s]+)\)")
DAMAGED = ("[]", "42", "\"text\"", "null", "{}", "{\"created\": \"today\"}", "{", "\udcff", "[" * 100_000)


class OwnLinks(Server):
    def setUp(self):
        super().setUp()
        later_queue.init()
        share_links.init()
        self.addCleanup(secret_scrub.forget_all)

    def stored(self, key: str = PLAIN_KEY, name: str = "report.txt") -> dict:
        with unittest.mock.patch.object(media.secrets, "token_urlsafe", return_value=key):
            return media.save_bytes(CONTENT + key.encode(), name, "text/plain", "made")

    def share_path(self, token: str = UNLUCKY_SHARE) -> str:
        task = store.create_task("Guides", "find guides", "api")
        store.update_task(task["id"], status="done", result="Two guides.")
        with unittest.mock.patch.object(share_links.secrets, "token_urlsafe", return_value=token):
            made = share_links.create({"kind": share_links.TASK, "id": task["id"]})
        self.addCleanup(share_links.revoke, made["id"])
        return made["path"]


class FromATaskToTheFile(OwnLinks):
    def opened(self, text: str) -> tuple[int, bytes]:
        [address] = LINK_IN_AN_ANSWER.findall(text)
        return self.request("GET", urllib.parse.urlsplit(address).path, authorised=False)

    def test_the_file_of_a_finished_task_downloads_from_its_link(self):
        for key in (PLAIN_KEY, *UNLUCKY_KEYS):
            with self.subTest(key=key):
                task = store.create_task("Report", "write a report", "api")
                store.update_task(task["id"], status="done", result=f"Here it is: {media.link(self.stored(key))}")
                status, body = self.request("GET", f"/v1/tasks/{task['id']}")
                self.assertEqual(status, 200)
                answer = json.loads(body)
                self.assertEqual(self.opened(answer.get("task", answer)["result"]), (200, CONTENT + key.encode()))

    def test_the_file_downloads_from_every_place_that_keeps_a_result(self):
        for key in (PLAIN_KEY, *UNLUCKY_KEYS):
            text = f"Here it is: {media.link(self.stored(key))}"
            store.add_announcement("tasks", "Report", text)
            [told] = [item for item in store.list_announcements() if key in item["message"]]
            ended = store.create_task("Report", "write a report", "api")["id"]
            store.update_task(ended, status="running")
            store.finish_running_task(ended, "done", text)
            item, _ = later_queue.add({}, "Write a report", [], "app")
            later_queue.finish(item["id"], later_queue.DONE, text)
            for place, kept in (("update", told["message"]), ("task", store.get_task(ended)["result"]), ("late answer", later_queue.get(item["id"])["answer"])):
                with self.subTest(key=key, place=place):
                    self.assertEqual(kept, text)
                    self.assertEqual(self.opened(kept)[0], 200)


class WhichViewKeepsALink(OwnLinks):
    def test_a_link_arty_made_stays_whole_in_what_is_kept(self):
        for key in (PLAIN_KEY, *UNLUCKY_KEYS):
            self.assertEqual(len(key), 32)
            text = f"Here it is: {media.link(self.stored(key))} and more."
            for view in KEPT_VIEWS:
                with self.subTest(key=key, view=view.__name__):
                    self.assertEqual(view(text), text)

    def test_a_result_with_many_files_keeps_every_link(self):
        links = [media.link(self.stored(f"{number:03d}{PLAIN_KEY[3:]}")) for number in range(130)]
        kept = secret_scrub.scrubbed_for_the_owner("\n".join(f"- {link}" for link in links))
        self.assertEqual([], [link for link in links if link not in kept])

    def test_a_link_stays_whole_however_it_is_written(self):
        meta = self.stored(UNLUCKY_KEYS[0])
        path = media.download_path(meta)
        for text in (path, f'{{"download": "{path}"}}', f"<a href='{path}'>", f"<https://arty.example:8443{path}>", f"https://arty.example/home/arty{path}, there",
                     f"[one](http://192.0.2.7:8081{path}) and [two](http://[2001:db8::7]:8081{path})"):
            for view in KEPT_VIEWS:
                with self.subTest(text=text, view=view.__name__):
                    self.assertEqual(view(text), text)

    def test_a_shared_page_stays_whole_in_what_is_kept(self):
        text = f"See https://arty.example{self.share_path()} today"
        for view in KEPT_VIEWS:
            with self.subTest(view=view.__name__):
                self.assertEqual(view(text), text)

    def test_opened_steps_and_logs_hide_the_key(self):
        text = f"{media.link(self.stored())} {media.link(self.stored(DASHED_KEY))} https://arty.example{self.share_path()}"
        for view in VIEWS_THAT_HIDE_KEYS:
            with self.subTest(view=view.__name__):
                for key in (PLAIN_KEY, DASHED_KEY, UNLUCKY_SHARE):
                    self.assertNotIn(key, view(text))

    def test_an_unlucky_key_is_still_hidden_from_logs_steps_and_shared_text(self):
        for key in UNLUCKY_KEYS:
            text = media.link(self.stored(key))
            for view in (*VIEWS_THAT_HIDE_KEYS, secret_scrub.scrubbed_for_sharing):
                with self.subTest(key=key, view=view.__name__):
                    self.assertNotIn(key, view(text))


class NoWayPast(OwnLinks):
    def assertHidden(self, secret: str, text: str):
        for view in KEPT_VIEWS:
            with self.subTest(view=view.__name__, text=text):
                self.assertNotIn(secret, str(view(text)))

    def test_a_secret_written_like_a_link_is_hidden(self):
        meta, share = self.stored(TOKEN), self.share_path()
        key = f"{IBAN}-a1B2c3D4e"
        for text in (f"/arty-files/{meta['id']}/{key}/a.txt", f"/arty-files/{'0' * 24}/{key}/a.txt", f"/shared/{IBAN}-a1B2c3D4e5F6g7H8i9J1", f"{share}-{IBAN}",
                     f"/arty-files/{meta['id']}/{TOKEN}-{IBAN}/a.txt", f"/other/{meta['id']}/{key}/a.txt"):
            self.assertHidden(IBAN, text)

    def test_a_key_that_goes_on_is_not_the_key_of_a_link(self):
        self.assertHidden(f"{TOKEN}Zz9", f"/arty-files/{self.stored(TOKEN)['id']}/{TOKEN}Zz9/a.txt")
        self.assertHidden("Zz9", f"/arty-files/{self.stored(TOKEN)['id']}/{TOKEN}Zz9/a.txt")

    def test_a_secret_beside_a_link_is_hidden(self):
        link = media.link(self.stored(UNLUCKY_KEYS[0]))
        self.assertHidden("hunter2-Xy9", f"password=hunter2-Xy9 {link}")
        self.assertHidden(CARD, f"{link} {CARD}")
        self.assertHidden("GB29NWBK60161331926819", f"{link.removesuffix('report.txt)')}GB29NWBK60161331926819")

    def test_a_link_that_no_longer_opens_is_not_kept(self):
        meta = self.stored(UNLUCKY_KEYS[0])
        with unittest.mock.patch.object(media, "FILE_TTL_SECONDS", -1):
            self.assertHidden(IBAN, media.link(meta))
        path = self.share_path()
        share_links.forget_run_out(time.time() + share_links.LONGEST_HOURS * share_links.HOUR)
        self.assertHidden(IBAN, path)

    def test_a_shared_page_that_has_run_out_but_is_not_cleared_yet_is_not_kept(self):
        path = self.share_path()
        run_out = time.time() + share_links.LONGEST_HOURS * share_links.HOUR
        with unittest.mock.patch.object(share_links.time, "time", return_value=run_out):
            self.assertHidden(IBAN, path)

    def test_a_remembered_secret_inside_a_link_is_hidden(self):
        for known in (UNLUCKY_KEYS[0], UNLUCKY_KEYS[0][4:26], f"{UNLUCKY_KEYS[0][-6:]}/report.txt"):
            meta = self.stored(UNLUCKY_KEYS[0])
            secret_scrub.remember(known)
            self.assertHidden(known, media.link(meta))
            secret_scrub.forget_all()

    def test_signs_that_stand_in_for_a_link_cant_be_written_by_hand(self):
        text = f"\ue000 /\ue000 \ue0000aB\ue000 {media.link(self.stored(UNLUCKY_KEYS[0]))} \ue001"
        for view in KEPT_VIEWS:
            self.assertEqual(view(text), text)

    def test_when_a_link_cant_be_checked_it_stays_hidden(self):
        link = media.link(self.stored(UNLUCKY_KEYS[0]))
        with unittest.mock.patch.object(media, "get", side_effect=OSError("disk")), self.assertLogs("brain", "WARNING"):
            self.assertHidden(IBAN, link)

    def test_a_link_to_a_file_with_a_damaged_record_is_hidden_and_nothing_breaks(self):
        meta = self.stored(UNLUCKY_KEYS[0])
        self.addCleanup(shutil.rmtree, Path(meta["path"]).parent)
        for damaged in DAMAGED:
            (Path(meta["path"]).parent / "meta.json").write_bytes(damaged.encode(errors="surrogateescape"))
            self.assertHidden(IBAN, media.link(meta))

    def test_a_file_whose_record_is_not_a_record_is_no_file(self):
        meta = self.stored()
        self.addCleanup(shutil.rmtree, Path(meta["path"]).parent)
        for damaged in DAMAGED[:4] + ("\udcff",):
            (Path(meta["path"]).parent / "meta.json").write_bytes(damaged.encode(errors="surrogateescape"))
            with self.subTest(damaged=damaged):
                self.assertIsNone(media.get(meta["id"]))

    def test_a_value_that_goes_on_after_a_link_is_judged_with_it(self):
        meta = self.stored(DASHED_KEY)
        for start in ("token: ", "api_key: ", "password=", "password=swordfish"):
            text = f"{start}/arty-files/{meta['id']}/{DASHED_KEY}/swordfish"
            for view in KEPT_VIEWS[:-1]:
                with self.subTest(text=text, view=view.__name__):
                    self.assertNotIn("swordfish", view(text))

    def test_a_value_right_before_a_link_is_judged_with_it(self):
        path = media.download_path(self.stored(DASHED_KEY))
        for start in ("Authorization: Bearer ", "cacheKey: ", "https://a.example/?sig=", "https://a.example/?key="):
            with self.subTest(start=start):
                self.assertNotIn("hunter2", secret_scrub.scrubbed_for_the_owner(f"{start}hunter2{path}"))


class Time(OwnLinks):
    def seconds(self, view, text: str) -> float:
        started = time.process_time()
        view(text)
        return time.process_time() - started

    def test_a_long_text_of_links_takes_about_as_long_as_without_the_check(self):
        real = f"{media.link(self.stored(UNLUCKY_KEYS[0]))} "
        made_up = "".join(f"/arty-files/{number:024x}/{UNLUCKY_KEYS[0]}/a.txt /shared/{IBAN}-{number:020d} " for number in range(1000))
        for text in ((real * MANY_CHARS)[:MANY_CHARS], made_up[:MANY_CHARS]):
            plain = self.seconds(secret_scrub.without_keys_and_numbers, text)
            self.assertLess(self.seconds(secret_scrub.scrubbed, text), MOST_TIMES_AS_LONG * plain + 0.2)


if __name__ == "__main__":
    unittest.main()
