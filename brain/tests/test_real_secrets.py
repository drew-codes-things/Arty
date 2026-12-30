import base64
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import later_queue  # noqa: E402
import leak_guard  # noqa: E402
import secret_scrub  # noqa: E402
import store  # noqa: E402

SIZES = (1, 3, 7, 64)
LONG_KEY_LINES = 50
TOKEN = "gh" + "p_" + "Zx8Qv2Lm7Rt4Wk9Bn3Hc6Yd1Pf5Sg0Jaabcd"
RANDOM_VALUE = "q7Rk2mVx9LpT4wZc"
STAYS = (
    "def sign_in(user: str, password: str) -> bool:",
    "password: Optional[str] = None",
    "class Login(BaseModel): password: SecretStr",
    "password = None",
    "password = \"\"",
    "password=''",
    "token: string;",
    "let token: string | null = null;",
    "api_key = os.environ[\"SERVICE_API_KEY\"]",
    "password = os.getenv(\"DB_PASSWORD2\")",
    "client = Client(api_key=api_key, password=user_password)",
    "connect(password=args.password, token=self.token)",
    "const secret = process.env.CLIENT_SECRET;",
    "password: ${DB_PASSWORD}",
    "password: {{ vault_password1 }}",
    "PASSWORD=$1",
    "password = \"your-password-here\"",
    "api_key: \"YOUR_API_KEY\"",
    "api_key = \"sk-xxxxxxxxxxxxxxxxxxxxxxxx\"",
    "export OPENAI_API_KEY=\"sk-your-api-key-goes-here\"",
    "aws_access_key_id = AKIAIOSFODNN7EXAMPLE",
    "Authorization: Bearer <token>",
    "curl -H \"Authorization: Bearer $TOKEN\" https://example.com",
    "{\"password\": \"string\", \"token\": \"string\"}",
    "{\"type\": \"password\", \"name\": \"password\"}",
    "{\"password\": \"must be at least 8 characters\"}",
    "password: bytes32",
    "key: Uint8Array",
    "sorted(rows, key=lambda row: row[1])",
    "sorted(words, key=str.lower)",
    "<li key=\"menu-item-12\">",
    "private_key=/etc/ssl/private/server2.key",
    "secret = secrets.token_hex(32)",
    "if password != confirm_password:",
    "password = getpass(\"Password: \")",
    "new_password2 = password1",
    "hash: sha256, signature: ed25519",
    "fetch(url, {credentials: \"same-origin\"})",
    "postgres://user:password@localhost:5432/app",
    "The password is hashed with bcrypt before it is stored.",
    "Password: reset link sent on 2026-12-24.",
    "The token is valid for 15 minutes.",
    "Your account 2026-12-24 statement is ready.",
    "max_tokens=4096, token_count: 1200",
    "-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----",
    "A key file opens with -----BEGIN PRIVATE KEY----- and the lines after it hold the key.",
    "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----")
GOES = (
    (f"password: {RANDOM_VALUE}", RANDOM_VALUE),
    ("password: bluehorse7", "bluehorse7"),
    ("**Password:** bluehorse7", "bluehorse7"),
    ("Password: `bluehorse7`", "bluehorse7"),
    ("password = \"swordfish\"", "swordfish"),
    ("password: str = \"hunter22x\"", "hunter22x"),
    ("{\"password\": \"purple horse battery\"}", "purple horse battery"),
    ("{\\\"password\\\": \\\"bluehorse7\\\"}", "bluehorse7"),
    ("DB_PASSWORD=swordfish", "swordfish"),
    ("export DB_PASSWORD=SuperSecret2024", "SuperSecret2024"),
    ("connect(password=\"Tr0ub4dor&3\")", "Tr0ub4dor"),
    (f"api_key = \"{RANDOM_VALUE}\"", RANDOM_VALUE),
    (f"SERVICE_API_KEY={RANDOM_VALUE}", RANDOM_VALUE),
    (f"token: {RANDOM_VALUE}", RANDOM_VALUE),
    (f"https://example.com/x?token={RANDOM_VALUE}&page=2", RANDOM_VALUE),
    (f"Authorization: Bearer {RANDOM_VALUE}", RANDOM_VALUE),
    (f"Cookie: theme=dark; session={RANDOM_VALUE}", RANDOM_VALUE),
    ("postgres://app:s3cretpw9@db.home:5432/app", "s3cretpw9"),
    (f"use {TOKEN} for it", TOKEN),
    (f"use {TOKEN[:12]}**{TOKEN[12:]}** for it", TOKEN[12:]),
    (f"use {TOKEN.replace('_', chr(92) + '_')} for it", TOKEN[4:]),
    (f"use {' '.join(TOKEN)} for it", " ".join(TOKEN)[8:]))
SAID = (("the wifi password is bluehorse7.", "bluehorse7"), ("the passcode is 482913", "482913"), ("The PIN is 4821.", "4821"))


def key_lines(count: int) -> list[str]:
    body = base64.b64encode(random.Random(7).randbytes(48 * count)).decode()
    return [body[start:start + 64] for start in range(0, len(body), 64)]


def streamed(text: str, size: int) -> tuple[str, str]:
    sent, guard = [], leak_guard.Guard([])
    stream = leak_guard.Stream(sent.append, guard)
    for start in range(0, len(text), size):
        stream(text[start:start + size])
    return "".join(sent), guard.finished(text)


class Tables(unittest.TestCase):
    def setUp(self):
        store.init()
        later_queue.init()

    def kept_everywhere(self, text: str) -> dict[str, str]:
        task_id = store.create_task("Look it up", "Look it up", "chat")["id"]
        store.update_task(task_id, status="done", result=text)
        ended = store.create_task("Look it up", "Look it up", "chat")["id"]
        store.update_task(ended, status="running")
        store.finish_running_task(ended, "done", text)
        item, _ = later_queue.add({}, "Look it up", [], "app")
        later_queue.finish(item["id"], "done", text)
        with store.connect() as connection:
            late = connection.execute("SELECT answer FROM later WHERE id = ?", (item["id"],)).fetchone()["answer"]
            connection.execute("DELETE FROM later")
        return {"task": store.get_task(task_id)["result"], "ended task": store.get_task(ended)["result"], "late answer": late,
                "guard": leak_guard.Guard([]).finished(text)}

    def test_ordinary_code_and_text_stays_whole(self):
        self.assertGreaterEqual(len(STAYS), 40)
        for text in STAYS:
            with self.subTest(text=text):
                self.assertEqual(secret_scrub.scrubbed_for_the_owner(text), text)
                self.assertEqual(leak_guard.Guard([]).finished(text), text)
        whole = "\n\n".join(STAYS)
        for place, kept in self.kept_everywhere(whole).items():
            with self.subTest(place=place):
                self.assertEqual(kept, whole)

    def test_real_shapes_go(self):
        for text, secret in GOES:
            with self.subTest(text=text):
                self.assertNotIn(secret, secret_scrub.scrubbed_for_the_owner(text))
                self.assertNotIn(secret, leak_guard.Guard([]).finished(text))
        for place, kept in self.kept_everywhere("\n\n".join(text for text, _ in GOES)).items():
            for _, secret in GOES:
                with self.subTest(place=place, secret=secret):
                    self.assertNotIn(secret, kept)

    def test_a_password_said_in_a_sentence_may_be_told_but_is_not_kept(self):
        for text, secret in SAID:
            with self.subTest(text=text):
                kept = self.kept_everywhere(text)
                self.assertEqual(kept.pop("guard"), text)
                for place, words in kept.items():
                    self.assertNotIn(secret, words, place)

    def test_a_stream_and_the_final_text_say_the_same(self):
        for text in (*STAYS, *(text for text, _ in GOES)):
            for size in SIZES:
                with self.subTest(text=text, size=size):
                    early, final = streamed(f"Here:\n{text}\nThat is all of it.\n", size)
                    self.assertTrue(final.startswith(early), (early, final))
                    self.assertIn("That is all", early)


class AKeyBlock(unittest.TestCase):
    def assertHidden(self, text: str, lines: list[str]):
        for size in SIZES if len(lines) < LONG_KEY_LINES else (7, 64):
            with self.subTest(text=text[:60], size=size):
                early, final = streamed(text, size)
                for shown in (early, final):
                    for line in lines:
                        self.assertNotIn(line[:12], shown)
                self.assertTrue(final.startswith(early), (early, final))
                self.assertIn("Keep it safe", early)

    def test_no_line_of_a_key_is_sent_whatever_its_length_and_wrapping(self):
        for count in (1, 12, LONG_KEY_LINES):
            lines = key_lines(count)
            for start, between, end in (("", "\n", ""), ("> ", "\n> ", ""), ("", "\\n", ""), ("", "\r\n", ""), ("", " ", ""), ('"', '",\n"', '"')):
                block = between.join(["-----BEGIN RSA PRIVATE KEY-----", *lines, "-----END RSA PRIVATE KEY-----"])
                self.assertHidden(f"Here it is:\n{start}{block}{end}\nKeep it safe, please.", lines)

    def test_a_key_with_headers_and_one_that_never_ends(self):
        lines = key_lines(4)
        headed = ["-----BEGIN RSA PRIVATE KEY-----", "Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-128-CBC,0123456789ABCDEF", "", *lines]
        self.assertHidden("\n".join([*headed, "-----END RSA PRIVATE KEY-----", "Keep it safe, please."]), lines)
        self.assertHidden("\n".join([*headed, "That is the key. Keep it safe, please."]), lines)

    def test_talk_about_a_key_goes_on_at_once_and_a_list_of_words_after_a_short_wait(self):
        text = "It opens with -----BEGIN PRIVATE KEY----- and then "
        self.assertEqual(streamed(text, 1)[0], text)
        words = "-----BEGIN PRIVATE KEY-----\n" + "word\n" * 100
        self.assertGreater(len(streamed(words, 5)[0]), len(words) // 3)
        self.assertEqual(streamed(words, 5)[1], words)


if __name__ == "__main__":
    unittest.main()
