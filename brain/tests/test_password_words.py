import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_real_secrets  # noqa: E402

import brain  # noqa: E402
import content_screen  # noqa: E402
import later_queue  # noqa: E402
import leak_guard  # noqa: E402
import private_text  # noqa: E402
import reply_steps  # noqa: E402
import secret_scrub  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402

SET_WORDS = ("elephant", "chocolate", "payment", "mountain", "monkey", "tiger", "Elefant", "Schl\u00fcssel", "Schokolade", "chocolat", "\u00e9l\u00e9phant", "elefante",
             "mariposa", "ma\u00f1ana")
WAYS_TO_SET = ("password={}", "export db_password={}", "DB_PASSWORD={}", "Passwort={}", "contrase\u00f1a={}", "[client]\nuser = bob\npassword = {}\nhost = nas",
               "password: {}", "db:\n  user: bob\n  password: {}\n  port: 5432", "- password: {}", "DB_PASSWORD: {}", "DB_PASS: {}", "tool --password {}", "tool --pass {}",
               "tool --password={}", "tool --password {} run", "tool --db-password \"{}\" run", "$ sudo tool -v --user Bob --password {} | tee log", "Run `tool --password {}` now.",
               "docker login --password {} a.example", "LEVEL=high tool --password {}", "/usr/bin/tool --password={} --port 80", "tool login \\\n  --password {} \\\n  --port 80", "--password {}")
SET_IN_ONE_WAY = (("password=wrong", "wrong"), ("password=different", "different"), ("tool --pass hunter2", "hunter2"), ("SECOND_PASS=hunter2", "hunter2"),
                  ("mysql -u root --password=elephant shop", "elephant"), ("mysql -u root --password hunter2-Xy9", "hunter2-Xy9"),
                  ("psql -l | tool --password elephant", "elephant"), ("mysql -l; mongosh --password elephant", "elephant"))
SENTENCES = (
    "The password is elephant.", "The password is elephant", "Your password is different.", "If the password is stolen, change it.", "The password is wrong.",
    "The password is unique.", "The password is required, so type it.", "The password is too short.", "The password is important, so keep it.",
    "The password is incorrect. Try again.", "Your password is temporary. Change it soon.", "The password is weak!", "Is the password correct?", "The passphrase is optional.",
    "Leave --password out", "Leave --password out and it asks you.", "Use --password again if it asks.", "Use --password or --token to sign in.", "The --password flag takes a word.",
    "Try --password first", "With --password both ways work.", "the option --password works", "you can run tool with --password alone", "error: --password required", "tool Bob: --password works", "siehe Abschnitt --password unten", "tool --password works. Try it!", "tool --password works today.",
    "tool --password takes a word", "tool --password asks twice.", "Tool --password works, too.", "Add --pass here", "Never type --password=elephant in a shared shell.",
    "The --password option expects a word.", "Put the password under the mat.", "Choose a password: long and easy to remember.", "Write the password down, then hide the paper.",
    "Password: Confirm", "Password: Change", "Password: Show", "Password: Forgot?", "New password: twice, please", "Password: hidden", "Your password: ask Bob", "Password strength: weak",
    "Das Passwort ist schwach", "Das Passwort ist Elefant.", "Das Passwort ist wichtig.", "Das Passwort ist gestohlen, bitte \u00e4ndern.", "Das Passwort ist falsch. Bitte noch einmal.",
    "Das Passwort ist zu kurz.", "Das Passwort ist unsicher.", "Das Kennwort ist abgelaufen.", "Das Passwort ist verschl\u00fcsselt.", "Das Passwort lautet anders.",
    "Die Option --password setzt das Passwort", "Mit --password wird das Passwort \u00fcbergeben.", "Die Option --password fehlt", "Lass --password weg", "Ohne --password fragt es nach.",
    "Die Option --password ist optional.", "Bitte --password weglassen", "Passwort: vergessen", "Passwort: erforderlich", "Passwort: Best\u00e4tigen", "Kennwort: siehe unten",
    "Neues Passwort: zweimal eingeben", "Wenn das Passwort bekannt ist, \u00e4ndere es.", "Ein gutes Passwort ist lang.", "Der Schl\u00fcssel liegt unter der Matte.",
    "Le mot de passe est refus\u00e9", "Le mot de passe est chocolat.", "Le mot de passe est important.", "Le mot de passe est vol\u00e9, changez-le.", "Le mot de passe est trop court.",
    "Le mot de passe est obligatoire.", "Le mot de passe est invalide. R\u00e9essayez.", "Le mot de passe est oubli\u00e9 ?", "Si le mot de passe est perdu, demandez-en un autre.",
    "L'option --password peut servir", "L'option --password va bien", "Utilisez --password pour vous connecter.", "Sans --password rien ne marche", "Oubliez --password ici",
    "Mot de passe : temporaire", "Mot de passe : confirmer", "Mot de passe : obligatoire", "Un bon mot de passe est long.", "mdp: voir plus bas",
    "La contrase\u00f1a es importante", "La contrase\u00f1a es elefante.", "La contrase\u00f1a es d\u00e9bil.", "La contrase\u00f1a es robada, c\u00e1mbiala.", "La contrase\u00f1a es obligatoria.",
    "La contrase\u00f1a es demasiado corta.", "La contrase\u00f1a es incorrecta. Int\u00e9ntalo otra vez.", "Si la contrase\u00f1a es vieja, cambia todo.", "La contrase\u00f1a es nueva",
    "La opci\u00f3n --password pide una palabra", "La opci\u00f3n --password sirve", "Use --password para entrar.", "Quita --password ahora", "Sin --password falla dos veces.",
    "Contrase\u00f1a: temporal", "Contrase\u00f1a: confirmar", "Una buena contrase\u00f1a es larga.", "Escribe la contrase\u00f1a otra vez.")
CODE = (
    "password = result", "password = response", "password = payment", "password = new_password", "password = userPassword", "password=userPassword", "password = None", "password=None",
    "password = getpass()", "password = read(path)", "password = args.password", "    password = entered", "    password=entered", "connect(user, password=entered)",
    "login({\n  password: entered\n})", "login({\n  user: name,\n  password: typed\n})", "const form = { user: name, password: typed };", "DB_PASSWORD=TODO", "DB_PASSWORD=CHANGEME",
    "DB_PASSWORD: TODO", "password=changeme", "password=<password>", "password=$PASSWORD", "password=${DB_PASSWORD}", "password=********", "password: ${DB_PASSWORD}",
    "password: string", "password: required", "password: invalid", "password: str", "secret: github", "secret: vault", "secret: true", "  secret: kubernetes",
    "low_pass = filter", "low_pass=filter", "high_pass: filter", "LOW_PASS: filter", "RENDER_PASS: shadow", "render_pass = shadow", "first_pass = done", "db_pass = ok", "DB_PASSWORD: HIERHIN", "password=entryPassword", "tool --password twice", "db_password: typedPassword",
    "compass = north", "compass: north", "bypass: granted", "token = line", "token: next", "password = 48213", "token = 90417263", "tool --password <password>",
    "tool --password $PASSWORD run", "tool --password=$PASSWORD run", "tool --password ********", "tool --password string", "tool --password=string", "Usage: tool --password PASS --token TOKEN",
    "  --password string   the password to sign in with", "  --password=PASSWORD   for the sign-in", "  --password-file path   read it from a file", "parser.add_option(\"--password\", help=text)",
    "docker run -u node:node app", "for password in passwords:\n    check(password)", "12 passed, 3 failed in 4.21s", "src/login.py:7: password = input(\"Password: \")",
    "passwd: password updated successfully", "git commit -m \"password: change the form\"", "{\"password\": \"string\"}")
STEPS_OF_A_DRAWING = ("render_pass = blur2x", "RENDER_PASS=blur2x", "shadow_pass: depth32f")
TOLD_ABOUT = ("password=dummy", "42 --password elephant", f"tool {'-v ' * 200}--password elephant")
VIEWS = (secret_scrub.scrubbed_for_the_owner, secret_scrub.scrubbed_for_an_opened_step)
KEPT = (*SENTENCES, *CODE, *STEPS_OF_A_DRAWING, *TOLD_ABOUT)
LANGUAGES = {"English": "The password", "German": "Das Passwort", "French": "Le mot de passe", "Spanish": "La contrase\u00f1a"}
FEWEST_LINES_THAT_STAY = 120


class GuardThatStopsAtTheEnd:
    def add(self, text):
        return False

    def finish(self):
        return True


class Words(unittest.TestCase):
    def setUp(self):
        store.init()
        later_queue.init()

    def test_a_word_that_is_set_as_a_password_is_hidden_whatever_it_is(self):
        for way in WAYS_TO_SET:
            for word in SET_WORDS:
                with self.subTest(way=way, word=word):
                    for view in VIEWS:
                        self.assertEqual(view(way.format(word)), way.format(secret_scrub.MASK))

    def test_a_word_that_tells_about_a_password_is_hidden_where_it_is_set(self):
        for text, secret in SET_IN_ONE_WAY:
            with self.subTest(text=text):
                for view in VIEWS:
                    self.assertEqual(view(text), text.replace(secret, secret_scrub.MASK))

    def test_harmless_words_stay(self):
        for text in KEPT:
            with self.subTest(text=text):
                for view in VIEWS:
                    self.assertEqual(view(text), text)
                self.assertEqual(leak_guard.Guard([]).finished(text), text)

    def test_harmless_words_stay_in_every_place_that_keeps_an_answer(self):
        whole = "\n\n".join(KEPT)
        for place, kept in test_real_secrets.Tables.kept_everywhere(self, whole).items():
            with self.subTest(place=place):
                self.assertEqual(kept, whole)

    def test_the_table_of_harmless_lines_is_long_and_speaks_four_languages(self):
        self.assertGreaterEqual(len(SENTENCES) + len(CODE), FEWEST_LINES_THAT_STAY)
        self.assertEqual(len(set(KEPT)), len(KEPT))
        for language, opening in LANGUAGES.items():
            with self.subTest(language=language):
                self.assertTrue(any(text.startswith(opening) for text in SENTENCES))


class ContentOfAStep(unittest.TestCase):
    def test_a_guard_that_stops_only_at_the_end_stops_the_whole_text(self):
        screen = content_screen.RepeatedScreen()
        screen.unread_guard = GuardThatStopsAtTheEnd()
        self.assertTrue(screen.crosses_the_line_as_a_whole("a line about the sea"))

    def opened_with(self, crosses):
        timeline = brain.timeline_for([{"role": "user", "content": "tides"}], turn_limits.Limits(), may_open=True)
        timeline.details.open_with(private_text.NOTHING_HIDDEN)
        with reply_steps.recording(timeline), reply_steps.tool("workspace__run_command", {"command": "ls"}) as ran:
            ran.came_back("a line about the sea")
        with unittest.mock.patch.object(content_screen.RepeatedScreen, "texts_that_matter", return_value=("a line",)), \
                unittest.mock.patch.object(content_screen.RepeatedScreen, "crosses_the_line_as_a_whole", return_value=crosses):
            return timeline.opened("1")["calls"][0]["output"]["text"]

    def test_an_opened_step_goes_through_the_content_check(self):
        self.assertEqual(self.opened_with(crosses=False), "a line about the sea")
        self.assertEqual(self.opened_with(crosses=True), "(not shown)")


if __name__ == "__main__":
    unittest.main()
