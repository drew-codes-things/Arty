import json
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import languages  # noqa: E402
import runner  # noqa: E402

TOKEN = "a-test-token-that-is-long-enough-0123456789"
LONGEST_FILE_NAME = 255
ODD_LANGUAGES = (["python"], {"name": "python"}, 3, None, True)


def java_with_a_class_name_of(length: int) -> str:
    name = "A" * length
    return f"public class {name} {{ public static void main(String[] args) {{ System.out.println(1); }} }}\n"


class OddLanguageValues(unittest.TestCase):
    def setUp(self):
        token = unittest.mock.patch.object(runner, "TOKEN", TOKEN)
        token.start()
        self.addCleanup(token.stop)
        checked = unittest.mock.patch.object(runner, "checked_code", side_effect=AssertionError("the code was run"))
        checked.start()
        self.addCleanup(checked.stop)
        runner.Handler.slots = threading.BoundedSemaphore(1)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), runner.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def status_for(self, payload: dict) -> tuple[int, dict]:
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}/check",
                                         data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def test_a_language_that_is_not_text_gets_a_400(self):
        for language in ODD_LANGUAGES:
            with self.subTest(language=language):
                status, body = self.status_for({"language": language, "code": "print(1)\n"})
                self.assertEqual(400, status)
                self.assertIn("unknown language", body["error"])

    def test_request_fields_refuse_a_language_that_is_not_text(self):
        for language in ODD_LANGUAGES:
            with self.subTest(language=language), self.assertRaises(runner.BadRequest):
                runner.request_fields({"language": language, "code": "print(1)\n"})


class RunFolders(unittest.TestCase):
    def setUp(self):
        runs = tempfile.TemporaryDirectory()
        self.addCleanup(runs.cleanup)
        self.runs = Path(runs.name)
        moved_runs = unittest.mock.patch.object(runner, "RUNS", self.runs)
        moved_runs.start()
        self.addCleanup(moved_runs.stop)

    def test_a_file_name_too_long_to_write_leaves_no_run_folder(self):
        plan = languages.plan_for("java", java_with_a_class_name_of(LONGEST_FILE_NAME + 50))
        with self.assertRaises(OSError):
            runner.prepared_run(plan)
        self.assertEqual([], list(self.runs.iterdir()))

    def test_a_failed_check_of_such_code_leaves_no_run_folder(self):
        with self.assertRaises(OSError):
            runner.checked_code("java", java_with_a_class_name_of(LONGEST_FILE_NAME + 50), "")
        self.assertEqual([], list(self.runs.iterdir()))

    def test_a_run_folder_that_fills_is_kept_for_the_run(self):
        plan = languages.plan_for("java", java_with_a_class_name_of(10))
        with unittest.mock.patch.object(runner.shutil, "chown"):
            run = runner.prepared_run(plan)
        self.assertEqual([f"{'A' * 10}.java"], [path.name for path in (run / "work").iterdir()])


if __name__ == "__main__":
    unittest.main()
