import base64
import random
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import media  # noqa: E402
import secret_scrub  # noqa: E402
import store  # noqa: E402

WORD, WITH_A_DIGIT, RANDOM, LONG = "elephant", "hunter2", "q7Rk2mVx9LpT4wZc", "wJ4kQ9zRt7Lm2XcV8bN5sPy3HfG6dTaE1uKo"
WHATEVER_IT_IS = (
    "password={}", "export db_password={}", "DB_PASSWORD={}", "Passwort={}", "[client]\nuser = bob\npassword = {}", "password: {}", "- password: {}",
    "db:\n  user: bob\n  password: {}", "DB_PASS: {}", "DB_PASS={}", "FINAL_PASS: {}", "FINAL_PASS={}", "dbPassword = \"{}\"", "userPassword: '{}'",
    "client_secret={}", "client_secret: \"{}\"", "passphrase: {}", "SSH_PASSPHRASE={}", "{{\"password\": \"{}\"}}", "{{\"clientSecret\": \"{}\"}}",
    "{{\"name\": \"API_KEY\", \"value\": \"{}\"}}", "{{\"name\": \"DB_PASSWORD\", \"value\": \"{}\"}}",
    "{{\"value\": \"{}\", \"name\": \"CLIENT_SECRET\"}}", "{{\"key\": \"auth_token\", \"value\": \"{}\"}}",
    "{{\"header\": \"X-Api-Key\", \"value\": \"{}\"}}", "- name: DB_PASSWORD\n  value: {}", "- name: CACHE_KEY\n  value: {}",
    "- name: SESSION_TOKEN\n  value: \"{}\"", "{{\\\"password\\\": \\\"{}\\\"}}", "{{\\\\\"password\\\\\": \\\\\"{}\\\\\"}}", "tool --password {}",
    "tool --password={}", "tool --password \"{}\" run", "tool --pass {}", "tool --secret {}", "tool --client-secret {}", "tool --passphrase {}",
    "tool --db-password \"{}\" run", "$ sudo tool -v --user Bob --password {} | tee log", "Run `tool --password {}` now.",
    "docker login --password {} a.example", "docker login -u bob -p {} a.example", "podman login -p {} a.example", "LEVEL=high tool --password {}",
    "kubectl run mysql --image mysql:8 --password {}", "helm install db bitnami/mysql --password {}", "docker run --name mysql app --password {}",
    "psql -h nas --password {}", "mysql -u root --password {}", "mysql -u root --password={} shop", "mysql -u root -p{} shop",
    "mysqldump -uroot -p'{}' shop", "mariadb -u root -p{}", "mysqladmin -u root -p{} status", "sshpass -p {} ssh bob@nas",
    "sshpass -p '{}' scp a.txt bob@nas:", "sshpass -v -p {} ssh bob@nas", "echo {} | sudo -S apt update", "echo '{}' | sudo -S ls",
    "echo {} | sudo -k -S ls", "echo {} | sudo -u bob -S ls", "echo {} | sudo --user bob -S ls", "echo {} | sudo --user=bob -S ls",
    "echo {} | sudo --prompt '' -S ls", "echo {} | sudo -p '' -S ls", "echo {} | sudo LANG=C -S ls", "echo {} | sudo -E LANG=C --stdin ls",
    "echo {} | sudo --stdin ls", "printf '{}' | sudo -S ls", "sudo -S ls <<< {}", "sudo -S ls <<< \"{}\"", "sudo --user bob -S ls <<< {}",
    "sudo --prompt '' -S ls <<< {}", "echo 'bob:{}' | sudo chpasswd", "echo bob:{} | chpasswd",
    "echo {} | docker login -u bob --password-stdin a.example", "echo {} | passwd --stdin bob", "curl -u bob:{} https://a.example",
    "curl --user bob:{} https://a.example", "curl --user \"bob:{}\" https://a.example", "smbclient -U bob%{} //nas/share", "redis-cli -a {} ping",
    "redis-cli -h nas -a {} ping", "requirepass {}", "masterauth {}", "CREATE USER bob IDENTIFIED BY '{}';", "ALTER ROLE bob WITH PASSWORD '{}';",
    "machine a.example login bob password {}", "machine a.example\nlogin bob\npassword {}", "PGPASSWORD={} psql", "MYSQL_PWD={} mysql",
    "REDIS_PASSWORD={} tool", "https://bob:{}@a.example/x", "https://bob:{}/fish9@a.example/x", "postgres://app:{}@db.example:5432/app",
    "mongodb://app:{}@db.example/app", "redis://:{}@db.example:6379", "ftp://bob:{}@a.example/", "{{\"Passwort\": \"{}\"}}")
WITH_A_DIGIT_OR_RANDOM = (
    "final_pass={}", "final_pass: {}", "db_pass={}", "dbPassword: {}", "clientSecret: {}", "access_token={}", "session_token = {}", "token = {}",
    "auth_token={}", "api_key = {}", "API_KEY={}", "export API_KEY={}", "secret_key={}", "PrivateKey = {}", "[\"password\", \"{}\"]",
    "tool --token {}", "tool --api-key {}", "tool --secret-key \"{}\"", "https://a.example/?password={}",
    "https://a.example/?next=%2F%3Fpassword%3D{}", "The password is {}.", "Your new password is {}.", "The password is {}, so keep it.",
    "the wifi password is {}", "The passphrase is {}.", "the passcode is {}", "Das Passwort ist {}.", "Passwort: {}", "Kennwort: {}",
    "Das Passwort lautet: {}", "Le mot de passe est {}.", "Mot de passe : {}", "mdp: {}", "La contrase\u00f1a es {}.", "Contrase\u00f1a: {}",
    "wachtwoord: {}", "**Password:** {}", "aws_secret_access_key = {}", "SECOND_PASS={}")
WHEN_RANDOM = (
    "accessToken: {}", "refreshToken: {}", "nextPageToken: {}", "refresh_token: {}", "token: {}", "api_key: {}", "apiKey: \"{}\"", "cacheKey: {}",
    "secretKey: {}", "private_key: {}", "PresharedKey = {}", "pre-shared-key: {}", "psk={}", "wifi_psk: {}", "signature={}", "session_id={}",
    "sessionid: {}", "credentials: {}", "{{\"token\": \"{}\"}}", "{{\"api_key\": \"{}\"}}", "(\"api_key\", \"{}\")", "[\"token\", \"{}\"]",
    "tool --token={}", "tool --api-key={}", "https://a.example/?token={}&page=2", "https://a.example/?page=2&api_key={}", "https://a.example/?sig={}",
    "https://a.example/?key={}", "https://a.example/?next=%2F%3Ftoken%3D{}", "https://a.example/?next=%2Flist%3Fkey%3D{}", "Authorization: Bearer {}",
    "Authorization: Basic {}", "curl -H 'Authorization: Bearer {}' https://a.example", "X-Api-Key: {}", "X-Auth-Token: {}", "Private-Token: {}",
    "Cookie: theme=dark; session={}", "Set-Cookie: session={}; Path=/", "sent cookie session={}", "sent cookie theme={}", "set-cookie sid={}",
    "AccountKey={}")
WHEN_LONG = (
    "https://{}@a.example/x", "/arty-files/0123456789abcdef01234567/{}/a.txt", "https://a.example/arty-files/0123456789abcdef01234567/{}/a.txt",
    "https://a.example/shared/{}", "/shared/{}")
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
KEY_BODY = base64.b64encode(random.Random(7).randbytes(192)).decode()
KEY_LINES = "\n".join(KEY_BODY[start:start + 64] for start in range(0, len(KEY_BODY), 64))
OTHER_SHAPES = (
    (f"use {TOKEN} for it", TOKEN), (f"use {TOKEN[:12]}**{TOKEN[12:]}** for it", TOKEN[12:]), ("use sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2 for it", "a1B2c3D4e5F6g7H8"),
    ("AKIA" + "Q7RK2MVX9LPT4WZC", "Q7RK2MVX9LPT4WZC"), ("AIza" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R", "a1B2c3D4e5F6"), ("hf_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6", "a1B2c3D4e5F6"),
    ("xoxb-" + "482913750264-a1B2c3D4e5F6", "a1B2c3D4e5F6"), ("glpat-" + "a1B2c3D4e5F6g7H8i9J0", "a1B2c3D4e5F6"),
    (f"-----BEGIN OPENSSH PRIVATE KEY-----\n{KEY_LINES}\n-----END OPENSSH PRIVATE KEY-----", KEY_LINES[:40]), (f"-----BEGIN RSA PRIVATE KEY-----\n{KEY_LINES}", KEY_LINES[:40]),
    ("My card is 4111 1111 1111 1111.", "4111 1111 1111 1111"), ("IBAN DE89 3704 0044 0532 0130 00", "3704 0044 0532"), ("IBAN GB29NWBK60161331926819", "GB29NWBK60161331926819"),
    ("sort code 12-34-56", "12-34-56"), ("account number 31926819", "31926819"), ("The PIN is 4821.", "4821"), ("The passcode is 482913.", "482913"),
    ("echo cGFzc3dvcmQ9aHVudGVyMg== | base64 -d", "cGFzc3dvcmQ9aHVudGVyMg=="), ("echo aHVudGVyMg== | base64 --decode", "aHVudGVyMg=="),
    ("YWRtaW46cTdSazJtVng5THBUNHdaYw==", "YWRtaW46cTdSazJtVng5THBUNHdaYw=="), ("data:\n  password: aHVudGVyMg==", "aHVudGVyMg=="))
ORDINARY = (
    "The meeting is at ten on Friday.", "Bins go out tonight, paper on Thursday.", "I set the timer for 12 minutes.",
    "Your task is done: three guides found.", "The report has 42 pages and 7 tables.", "Call the dentist on Monday before noon.",
    "Bread, milk, eggs and two lemons", "The train leaves at 08:14 from platform 3.", "It is 21 degrees and sunny until 18:00.",
    "Version 2.14.3 came out on 2026-12-01.", "The password is wrong.", "The password is too short.", "Your password is required to go on.",
    "Please change your password every year.", "Forgot your password? Ask Bob for a new one.", "A good password is long and easy to remember.",
    "The password field was empty.", "Das Passwort ist falsch.", "Das Passwort ist zu kurz.", "Bitte das Passwort noch einmal eingeben.",
    "Le mot de passe est trop court.", "Le mot de passe est obligatoire.", "La contrase\u00f1a es incorrecta.",
    "La contrase\u00f1a es demasiado corta.", "The token has expired, sign in again.", "Tokens used: 1200 of 4096",
    "The secret of good bread is time.", "The key is under the mat.", "Press any key to go on.", "The key point is that backups were tested.",
    "Cookie recipe: butter, sugar, flour", "She baked cookies and shared them.", "The session starts at nine.", "The author signed the letter.",
    "Basic rules: be kind, be brief.", "password = None", "password = getpass()", "password = args.password", "password = input(\"Password: \")",
    "password = os.environ[\"DB_PASSWORD\"]", "password=<password>", "password=$PASSWORD", "password: ${DB_PASSWORD}", "password: string",
    "password=changeme", "token = next(tokens)", "token = None", "token = request.headers.get(\"Authorization\")", "const token = await getToken();",
    "const key = Object.keys(row)[0];", "api_key = os.getenv(\"API_KEY\")", "api_key: ${API_KEY}", "API_KEY=<your key>", "secret = load_secret(path)",
    "key = sorted(rows)[0]", "for key, value in rows.items():", "def sign_in(user: str, password: str) -> bool:", "if not token:",
    "    raise ValueError(\"no token\")", "parser.add_argument(\"--password\", help=\"the password\")",
    "Usage: tool [--password PASSWORD] [--token TOKEN]", "  --password string   the password to sign in with", "tool --password $PASSWORD run",
    "tool --password-file /run/secrets/db", "tool --token-file token.txt", "low_pass = filter", "RENDER_PASS: shadow", "first_pass = done",
    "render_pass = blur2x", "compass = north", "echo done | sudo tee /tmp/a", "echo hello | base64", "echo hello world | wc -w",
    "sudo systemctl restart caddy", "sudo apt install ffmpeg", "sudo -u bob ls /home/bob", "mysql -u root -p shop", "mysql -u root -p",
    "psql -h nas -U bob shop", "docker run -u 1000:1000 nginx", "docker run -u node:node -p 8080:80 app", "docker compose up -d",
    "kubectl get pods -n web", "helm list --all-namespaces", "ssh bob@nas", "scp a.txt bob@nas:/srv/files/", "curl https://a.example/health",
    "curl -s https://a.example/list | jq length", "git commit -m \"fix the sign-in page\"", "git log --oneline -5",
    "commit 1ae2127b0c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f", "Merge branch 'login-page' into main", "1ae2127 fix the token check",
    "https://a.example/reset-password?step=2", "https://a.example/list?page=2&sort=name", "http://nas.example:8080/files/",
    "https://a.example/docs/keys.md#tokens", "See [the guide](https://a.example/guide.html) for more.", "mailto:bob@a.example",
    "bob@a.example wrote on Tuesday", "Dec 30 10:12:01 nas sshd[812]: Failed password for bob from 192.0.2.7 port 52114 ssh2",
    "INFO 2026-12-30 10:12:01 refreshed the token in 31 ms", "ERROR 401: invalid token", "12 passed, 3 failed in 4.21s",
    "drwxr-xr-x 2 bob bob 4096 Dec 30 10:12 password-reset", "/dev/sda1       100G   40G   60G  40% /", "3f2a9c1b7d4e   nginx:1.27     Up 3 hours",
    "| name | password set | last seen |", "KEY       VALUE", "theme     dark", "- name: LOG_LEVEL", "- name: THEME_KEYWORD", "  value: dark",
    "{\"key\": \"theme\", \"value\": \"dark\"}", "{\"password\": \"string\"}", "{\"id\": 42, \"state\": \"done\"}",
    "{\"tokens\": 1200, \"model\": \"small\"}", "\"integrity\": \"sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU=\"",
    "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08  a.iso", "0d1f7a52-6c3e-4b8a-9f21-7e5c4d3b2a10",
    "<input type=\"password\" name=\"password\" value=\"\">", "ssh-ed25519 is the key type", "sortKey: createdAt", "max_tokens = 4096",
    "timeout = 30", "name = \"webshop\"", "port: 5432", "host: db.example", "user: bob", "theme: dark", "language = en", "Room 1204, second floor",
    "Order 48213 is on its way.", "Chapter 7, page 312", "Total: 1,249.50 euros", "The code of the project has 1,204 lines.",
    "The PIN pad is broken.", "Your account was opened in 2019.", "Invoice 2026-114 is paid.",
    "It opens with -----BEGIN PRIVATE KEY----- and ends with a line of dashes.")
GROUPS = ((WHATEVER_IT_IS, (WORD, WITH_A_DIGIT, RANDOM, LONG)), (WITH_A_DIGIT_OR_RANDOM, (WITH_A_DIGIT, RANDOM, LONG)), (WHEN_RANDOM, (RANDOM, LONG)),
          (WHEN_LONG, (LONG,)))
WITH_A_SECRET = (*((way.format(value), value) for ways, values in GROUPS for way in ways for value in values), *OTHER_SHAPES)
FEWEST_WITH_A_SECRET, FEWEST_ORDINARY = 600, 125
VIEWS = (secret_scrub.scrubbed_for_the_owner, secret_scrub.scrubbed_for_an_opened_step)
KEY_OF_A_FILE = "a1B2c3D4-5F6g7H8i9J0k_L2m3N4o5P6"


class NothingGetsWeaker(unittest.TestCase):
    def setUp(self):
        store.init()
        with unittest.mock.patch.object(media.secrets, "token_urlsafe", return_value=KEY_OF_A_FILE):
            self.link = media.link(media.save_bytes(b"the report", "report.txt", "text/plain", "made"))

    def test_the_lists_are_long(self):
        self.assertGreaterEqual(len({text for text, _ in WITH_A_SECRET}), FEWEST_WITH_A_SECRET)
        self.assertGreaterEqual(len(set(ORDINARY)), FEWEST_ORDINARY)

    def test_every_secret_of_the_list_is_hidden(self):
        for text, secret in WITH_A_SECRET:
            for view in VIEWS:
                with self.subTest(text=text, view=view.__name__):
                    self.assertNotIn(secret, view(text))

    def test_a_link_that_opens_lets_no_secret_beside_it_through(self):
        for text, secret in WITH_A_SECRET:
            path = self.link.partition("](")[2].rstrip(")").removeprefix(media.FILES_PUBLIC_URL)
            for together in (f"{self.link}\n{text}\n{self.link}", text.replace(secret, f"{secret} {self.link}"), text.replace(secret, f"{secret}{path}")):
                with self.subTest(text=together):
                    if secret not in secret_scrub.scrubbed_for_an_opened_step(together):
                        self.assertNotIn(secret, secret_scrub.scrubbed_for_the_owner(together))

    def test_ordinary_texts_stay_whole_with_a_link_that_opens(self):
        for text in ORDINARY:
            with self.subTest(text=text):
                for view in VIEWS:
                    self.assertEqual(view(text), text)
                together = f"{text}\n{self.link}"
                self.assertEqual(secret_scrub.scrubbed_for_the_owner(together), together)


if __name__ == "__main__":
    unittest.main()
