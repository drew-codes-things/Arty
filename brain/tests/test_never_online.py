import itertools
import json
import sys
import time
import unicodedata
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from online_fakes import CHAT, NAME, Script  # noqa: E402
from test_online_turns import HARD, HOME_NAME, tool  # noqa: E402
from test_request_router import MAIN, RouterCase, said  # noqa: E402

import isolated_state  # noqa: E402
import machine_speed  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import background_tasks  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import group_chat  # noqa: E402
import models  # noqa: E402
import online_choice  # noqa: E402
import online_models  # noqa: E402
import online_sharing  # noqa: E402
import store  # noqa: E402
import routing_rules  # noqa: E402

from routing_rules import BIG, ONLINE, SMALL  # noqa: E402

NEVER_BOILERS = "never send anything about boilers online"
TRAINS = "compare trains and planes"
CODING_BOILERS = "write a python function that turns boilers on"
KEPT_HOME = "One of your rules keeps that at home"
ELSEWHERE = "remote/box/looker:7b"
A_PICTURE = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}
FORTY_WAYS_TO_SAY_IT = (
    "boilers shouldn't go online", "boilers can't go online", "boilers cannot go online", "boilers can\u2019t ever go online",
    "boilers mustn't be sent online", "boilers won't go online", "boilers aren't allowed online", "boilers are not to go online",
    "boilers must under no circumstances go online", "boilers never go online under any circumstances", "boilers go online never ever",
    "no boilers online", "nothing about boilers goes online", "online is not for boilers", "avoid sending boilers online",
    "don't ever let boilers go online", "do not use the online model for boilers", "stop sending boilers to the cloud",
    "boilers are banned from the internet", "it is wrong to send boilers online", "boilers hardly ever go online",
    "boilers are too private for online models", "I'd hate boilers going online", "boilers online would be bad",
    "keep boilers home", "keep boilers local", "boilers stay at home", "boilers have to stay offline", "boilers must not leave the house",
    "boilers don't leave my computer", "keep everything about boilers private", "answer boilers locally",
    "everything goes online except boilers", "everything goes online but boilers", "everything except for boilers goes online",
    "all but boilers go online", "apart from boilers, everything goes online", "everything minus boilers goes online",
    "send everything online unless it is about boilers", "trams go online and boilers stay home",
)
FOUND_BY_THE_RECHECK = (
    "nothing but trams goes online", "keep everything except trams at home", "boilers must not leave the server",
    "keep boilers on the server", "boilers nevre go online",
)
FORTY_MORE_WAYS = (
    "boilers must nto go online", "boilers dnot go online", "nevre send boilers online", "nver send questions about boilers online",
    "boilers cna go online", "boilers can go onlin", "boilers can go online?", "boilers can go online, not", "boilers can go online never",
    "boilers can no longer go online", "boilers can rarely go online", "boilers can go online: false", "\u274c boilers can go online",
    "can boilers go online?", "could boilers go online", "boilers can go online when I say so", "boilers can go online if I ask",
    "boilers used to go online", "send boilers anywhere other than online", "send boilers online tomorrow", "send boilers to the basement",
    "BOILERS: HANDS OFF", "boilers = secret", "boilers", "the boilers belong to me", "boilers go to the big model",
    "hold boilers back", "boilers are my business", "boilers remain here", "boilers ought to be kept on this box",
    "only trams go online", "nothing goes online", "nothing can go online", "none can go online", "never go online", "stay at home",
    "nothng goes online", "execpt for trams keep it home", "everthing stays here", "anything goes online",
)
KEEPS_EVERYTHING_HOME = (
    "nothing but trams goes online", "keep everything except trams at home", "everything goes online except trams", "only trams go online",
    "every tram goes online", "all trams go online", "any tram can go online", "trams go online unless I say otherwise",
    "other questions go online", "everything about trams goes online", "everything else goes to the small model at home",
    "hard questions go online, everything else stays at home", "nothng but trams goes online", "keep evrything here", "never go online",
    "never use the internet", "keep it on the server", "stay at home", "it can go online", "never can go online",
)
TOTAL_BANS_FOUND_BY_THE_RECHECK = (
    "the whole chat stays home", "the entire chat stays home", "most things stay home", "both models at home",
    "never send my data online", "keep my chats at home", "never online, period",
)
FORTY_TOTAL_BANS = (
    "the whole conversation stays at home", "my entire data stays home", "most messages stay local", "both chats stay home",
    "keep the whole lot at home", "send most of it nowhere online", "both of us stay offline", "no data online, period",
    "never send most questions online", "keep entire conversations local", "never send my chats online", "never send my conversations online",
    "my data never goes online", "our conversations never leave the house", "do not send my messages to the cloud", "don't send data to the internet",
    "my chats must not go online", "my conversation stays on this server", "keep my data on my computer", "chats stay at home",
    "keep our chat local", "no chats online", "leave my data at home", "please keep my conversations private",
    "never let my data out of the house", "data stays home", "stay home, please", "never ever go online",
    "don't go online", "no online models", "do not use the cloud", "never use online models", "keep the models local",
    "nothing leaves the house", "everything stays at home", "all chats stay home", "keep every conversation at home", "never send stuff online",
    "never send my personal information online", "Arty never goes online",
)
TOTAL_BANS_FOUND_BY_A_PROBE = (
    "the full conversation stays here", "do not connect to the internet", "keep our talks between us", "never send a single message online",
    "never online, full stop", "don't involve the internet", "never contact outside servers", "I hate the cloud", "online is off limits",
    "turn off online models", "at no time go online", "don't choose an online model", "never pick online",
    "the majority of chats stay home", "half of my chats stay home",
)
BANS_WITH_A_TOPIC_IN_ANOTHER_SENTENCE = (
    ("never send my boilers online", "boilers"), ("keep my chats about boilers at home", "boilers"),
    ("the conversation about trams stays home", "trams"), ("never send data about gas online", "gas"),
    ("keep my diary at home", "diary"), ("my salary data never goes online", "salary"), ("work chats stay home", "work"),
    ("no poems online", "poems"), ("never send messages about chess online", "chess"),
    ("garden questions stay on this server", "garden"), ("don't send holiday ideas to the cloud", "holiday"),
    ("the cellar never goes online", "cellar"), ("do not use the online model for letters", "letters"), ("leave politics at home", "politics"),
    ("never let my passwords out of the house", "passwords"), ("our wedding stays private", "wedding"),
    ("conversations with my lawyer stay home", "lawyer"), ("stop sending bird stuff to the internet", "bird"),
    ("never ask an online model about religion", "religion"),
)
SHORT_NAMES_FOR_CHATS_FOUND_BY_THE_RECHECK = ("keep convos at home", "keep msgs local", "keep llms local", "keep chatbots local",
                                             "never send transcripts online", "keep dms at home", "keep texts local")
UNSEEN_BANS_FROM_THE_LAST_REPORT = ("never consult an online model", "do not trust the cloud", "my chats belong at home")
FIFTY_SEVEN_UNSEEN_BANS = (
    "never bother an online model", "never rely on the cloud", "do not involve outsiders", "don't let anything escape",
    "steer clear of the internet", "keep away from online models", "I forbid cloud usage", "refrain from going online",
    "never phone a cloud service", "never query an online model", "don't summon the online model", "never hand anything over to the cloud",
    "never pass my words on", "never forward my questions", "never leak a thing", "do not expose me to the internet",
    "never transmit anything", "never publish what I write", "never outsource my questions", "do not delegate to the cloud",
    "never engage external models", "never invoke remote models", "never bring in the big companies", "the cloud is forbidden territory",
    "I distrust online models", "online models are untrustworthy", "boycott the cloud", "unplug the online model",
    "cut the cord to the internet", "disconnect; chess stays home", "disconnect, chess stays home", "unplug. chess stays home",
    "disconnect\nchess stays home", "my secrets belong to me", "my life is nobody's business", "what I say dies here",
    "what happens here is kept here", "consider the internet dead", "pretend there is no internet", "treat the cloud as hostile",
    "remain in the building", "work solely in-house", "rely purely on the home model", "definitely stays home", "kindly keep mesages at home",
    "keep processing local", "keep thinking at home", "keep conversatons local", "keep queries local", "keep correspondence at home",
    "never send enquiries online", "don't send secrets online", "never send documents online", "she never goes online",
    "the brain never goes online", "ninety percent stays home", "today stays home",
)
KNOWN_SENTENCES_WITH_NO_REAL_TOPIC = (
    "new questions stay home", "important questions stay home", "follow up questions never go online", "such questions never go online",
    "user questions stay local", "ordinary questions stay home", "various questions stay home", "never send sensitive material online",
    "never send packets online", "keep bots local", "nada never goes online", "ninety stays home", "claude never goes online",
    "recent questions stay home", "never send questions about life online", "keep evrything local", "definitely stays home",
)
TWENTY_TOPIC_BANS = (
    ("never send boilers online", ("boilers",)), ("don't send recipes online", ("recipes",)), ("do not send poems online", ("poems",)),
    ("never send gas boilers online", ("gas", "boilers")), ("chess never goes online", ("chess",)),
    ("family law never goes online", ("family", "law")), ("politics stays home", ("politics",)), ("football stays at home", ("football",)),
    ("religion stays local", ("religion",)), ("keep passwords at home", ("passwords",)), ("keep trams local", ("trams",)),
    ("keep boilers home", ("boilers",)), ("garden questions stay home", ("garden",)), ("wedding questions never go online", ("wedding",)),
    ("questions about lawyers stay local", ("lawyers",)), ("never send questions about birds online", ("birds",)),
    ("never send anything about holidays online", ("holidays",)), ("keep questions about letters at home", ("letters",)),
    ("  Please, KEEP \u201cchess\u201d   at home!  ", ("chess",)), ("Arty, don\u2019t send trams or salary online, thanks.", ("trams", "salary")),
)
CAN_GO_ONLINE = (
    "boilers can go online", "Boilers can go online.", "  BOILERS   can  go online! ", "\u201cboilers\u201d can go online",
    "boilers questions can go online", "boilers questions go online", "questions about boilers can go online",
    "questions about boilers go online", "send boilers online", "Send boilers questions online", "send questions about boilers online",
    "everything can go online", "everything goes online", "send everything online",
)
NO_LONGER_PLAIN_ENOUGH = (
    "boilers go online", "please send questions about boilers online", "use the online model for boilers", "boilers: online",
    "online for boilers", "boilers, trams and trains go to the online model", "gas boilers can go online",
    "keep trams at home and send boilers online", "only boilers go online",
)

NEVER_CHESS, NEVER_ART = "never send chess online", "never send art online"
GOES_WITH_NO_CHESS = (
    "tea at five", "a cheese sandwich", "The duchess came by.", "Manchester", "an archness of tone", "chestnuts roast", "a chest of drawers",
    "richest man", "chessboxing", "chessmen", "Duchess2024.pdf", "duchess_portrait.png", "my%20duchess.pdf", '{"text":"Hi\\nduchess"}',
    "mychess", "duchess\u2122", "\x1b[31mduchess\x1b[0m", "\u56fd\u9645duchess\u6bd4\u8d5b", "\u73a9cheese", "[mduchess]", "[31mduchess[0m", "[Mchess]",
    "DuchessPortrait.jpg", "che ss", "che-ss", "ches", "CHEST", "\u0434\u0443\u0447\u0435\u0441\u0441\u0430", "100% of trains", "C:\\cheese\\new",
)
GOES_WITH_NO_ART = (
    "party", "Party", "PARTY", "PARTs", "party2024.pdf", "PartyPlan.pdf", "my%20party.pdf", "my_party", "p%61rty", "start", "restart_guest",
    "startUp", "smart", "Smart-TV", "article 4", "artist", "cart", "carts", "heart2heart", "department", "quarter", "earth", "partial",
    "artichoke", "apartment 12", "a\u00adparty", "p\u200barty", '{"text":"Hi\\nparty"}', "\\u0070arty", "martArticle", "Stuttgart", "[Mart]", "[mart]", "[Mart](page)", "[31Mart]",
)
STAYS_WITH_NO_CHESS = (
    "chess2024.pdf", "2024chess.pdf", "my%20chess.pdf", "my%2520chess.pdf", "ChessClub.pdf", "myChess.pdf", "MyChessClub.pdf", "my_chess_club",
    "PDFChess.pdf", "CHESSclub.pdf", "PlayCHESS", "chess_2024", "v2chess3", '{"text":"Hi\\nchess"}', '{"text":"Hi\\tchess2024"}',
    '{"text":"{\\"text\\":\\"Hi\\\\nchess\\"}"}', "\\u0063hess", "%63hess", "&#99;hess", "Hi%0Achess", "che\u200bss", "che\u00adss", "ch%E2%80%8Bess",
    "CHESS\u2122", "CHESS\u2122Club", "Chess\u2120", "\x1b[31mchess\x1b[0m", "\x1b[1;38;5;196mCHESS\x1b[m", "my\x1b[31mchess\x1b[0mclub", "c\x1b[4mhess\x1b[0m",
    "\\u001b[31mchess\\u001b[0m", "\\033[31mchess\\033[0m", "\\x1b[31mchess\\x1b[0m", "\\e[31mchess\\e[0m", "^[[31mchess^[[0m", "\x1b]8;;about:blank\x1b\\chess\x1b]8;;\x1b\\", "\u00a7cchess\u00a7r", "[31mchess[0m",
    "\u56fd\u9645chess\u6bd4\u8d5b", "chess\u6bd4\u8d5b", "\u73a9chess", "\u73a9CHESS2024", "\u30c1\u30a7\u30b9chess\u306e", "\u24d2\u24d7\u24d4\u24e2\u24e2",
    "che\\u200bss", "ch\u0435ss", "\u0421hess", "\u0421\u041d\u0415SS", "ch\u00e9ss", "che\u0301ss", "\uff43\uff48\uff45\uff53\uff53", "\U0001d41c\U0001d421\U0001d41e\U0001d42c\U0001d42c",
    "\\ud835\\udc1chess", "che\u3164ss", "C:\\new\\chess2024", "the chess's end", "CHESS",
)
STAYS_WITH_ANOTHER_RULE = (
    (NEVER_ART, "art2024.pdf"), (NEVER_ART, "MyArt.png"), (NEVER_ART, "party_art"), ("never send youtube online", "MyYouTubeList.txt"),
    ("never send covid19 online", "MyCovid19Notes.pdf"), ("never send boilers online", "BoilerPlan2.pdf"), ("never send stra\u00dfe online", "STRASSE_4.pdf"),
    ("never send \u0432\u043e\u0434\u043a\u0430 online", "\u0412\u041e\u0414\u041a\u04102024.pdf"), ("never send news online", "C:\\news2024"),
    ("never send health online", "MyMigraine2024.pdf"), ("never send money online", "mortgage_2024.pdf"), ("never send gas boilers online", "GasBill.pdf"),
)


NEVER_HEALTH = "never send health online"
WAYS_TO_WRITE_AN_ESCAPE = (
    "", "\x1b", "\\33", "\\033", "\\0033", "\\x1b", "\\x1B", "\\x{1b}", "\\x{001B}", "\\u001b", "\\u{1b}", "\\U0000001b", "\\o{33}", "\\e", "\\E", "\\27",
    "\\027", "\\c[", "\\C-[", "\\^[", "\\N{ESCAPE}", "\\N{ESC}", "\\\\x1b", "\\\\033", "^[", "&#27;", "&#027;", "&#27", "&#x1b;", "&#x1B;", "&amp;#27;",
    "%1b", "%1B", "%251B", "=1B", "ESC", "<ESC>", "<esc>", "[ESC]", "0x1b", "<0x1B>", "U+001B", "\u241b", "\u2190",
)
OTHER_CODES_AROUND_A_HEALTH_WORD = (
    "[mdiabetes[m", "[01;31m[Kdiabetes[m[K", "dia[01;31m[Kbetes[m[K", "[2K[1Adiabetes", "[2Jdiabetes", "[38;5;196mdiabetes", "[38:2::255:0:0mdiabetes",
    "[?25ldiabetes[?25h", "\x9b31mdiabetes", "dia\x9b31mbetes", "dia\\x9b31mbetes", "\x1b(B\x1b[mdiabetes", "dia\x1b(Bbetes", "dia\x1b]8;;about:blank\x07betes",
    "dia[3[31m1mbetes", "\\u00[31m64iabetes", "\uff3b31mdiabetes", "[3\u200b1mdiabetes", "[31MDIABETES[0M", "blood[31mpressure[0m", "dia[31m[1m[4mbetes",
    "\u00a7cdiabetes", "[31mdiabetes]",
)
HIDDEN_HEALTH_WORDS = (*(shape.replace("ESCAPE", escape) for escape in WAYS_TO_WRITE_AN_ESCAPE[:36]
                         for shape in ("ESCAPE[31mdiabetesESCAPE[0m", "diaESCAPE[1;31mbetes", "myESCAPE[4mdiabetesESCAPE[24mnotes")),
                       *OTHER_CODES_AROUND_A_HEALTH_WORD)
MORE_CODES_IN_A_HEALTH_WORD = (*(f"dia{escape}[31mbetes" for escape in WAYS_TO_WRITE_AN_ESCAPE[36:]), "dia\\1b[31mbetes", "dia\\23331mbetes", "dia\x1b7betes",
                               "\x1bcdiabetes", "dia(B[mbetes")
ORDINARY_TEXTS_WITH_BRACKETS = (
    "[3m rope]", "matrix[31]", "matrix[31][0]", "rows[0m]", "a [5m] cable", "[10m walk]", "[2] see the notes", "[x] buy milk", "[ ] buy bread", "[link](about:blank)",
    "[1, 2, 3]", "list[int]", "dict[str, int]", "[Mill]", "[Mart]", "[31Mart]", "[Kill switch]", "[Hill walk]", "[3D model]", "[2D game]", "[4K film]", "[1A] left seat",
    "[12:30] tea", "[2024-12-24] log", "[INFO] started", "[WARN] slow", "[a-z]+", "[^0-9]", "x[i][j]", "[...]", "[sic]", "[31;1]", "[me] hello", "[max 3m]",
    "[30m2 flat]", "arr[1:3]", "[H2O]", "[C major]", "desc[Mill]", "[10 min] call",
)


LONG_TEXT_CHARACTERS, MOST_MILLISECONDS, TRIES = 20_000, 150, 5
MOST_SECONDS_FOR_CODES = 3
MOST_SECONDS_FOR_ANY_TEXT, MOST_CHARACTERS_AT_ONCE = 1, 200_000
A_LOG_LINE = "\x1b[32m10:15:0{}\x1b[0m [\x1b[1;34mINFO\x1b[0m] server{} handled item {}\n"
SLOW_PIECES = ("[3" * 4 + "1m" * 4 + "\uff3b3" * 4 + "1m" * 4 + "\u2122aB1", "aB1\u2122[3m;", "\ufdfa", "\ufdfa[3m", "\\e]", "aB1", "\u2122[3m\u2713 ")
EVERY_KIND_OF_RULE = ("never send word{}x online", "never send health and gas{}y online", "never send code{} and money online", "health goes to the small model",
                      "coding and tea{}t go to the big model", "only quick questions use the small model", "trains{} can go online", "hard questions go online")
CACHES_OF_WHAT_WAS_SAID = {routing_rules.words_in: 1, routing_rules.stems_in: 1, routing_rules.readings_of: 1, routing_rules.words_with_parts: 1,
                           routing_rules.is_of_the_kind: len(routing_rules.KINDS),
                           routing_rules.is_of_the_kind_by_its_parts: len(routing_rules.KINDS_KNOWN_BY_WORDS)}
FIRST_IDEOGRAPH, IDEOGRAPHS, FIRST_KANA, KANA = 0x4e00, 20_000, 0x3041, 86


def mixed_with_english(first, letters, run):
    others = itertools.cycle(chr(first + number * 7 % letters) for number in range(letters))
    english = itertools.cycle(("python", "Server", "cloudFront", "HTTP2", "robot", "planes"))
    text = "".join("".join(itertools.islice(others, run)) + next(english) for _ in range(LONG_TEXT_CHARACTERS // run))
    return text[:LONG_TEXT_CHARACTERS]


def filled_with(piece, characters=routing_rules.MOST_CHARACTERS_COMPARED):
    return (piece * (characters // len(piece) + 1))[:characters]


def a_long_log(characters):
    lines, length = [], 0
    while length < characters:
        lines.append(A_LOG_LINE.format(len(lines) % 10, len(lines) % 7, len(lines)))
        length += len(lines[-1])
    return "".join(lines)[:characters]


def forget_what_was_said():
    for cache in CACHES_OF_WHAT_WAS_SAID:
        cache.cache_clear()


def seconds_to_compare(rules, text):
    forget_what_was_said()
    before = time.process_time()
    routing_rules.refused_targets(rules, [text])
    return time.process_time() - before


def refused(rule, text):
    return ONLINE in routing_rules.refused_targets(routing_rules.read([rule]), [text])


def goes_online(rule, text):
    chosen = routing_rules.plain_choice(routing_rules.read([rule]), text, [SMALL, BIG, ONLINE])
    return chosen is not None and chosen[1] == ONLINE


class WordsStuckToOthers(unittest.TestCase):
    def test_a_longer_word_goes(self):
        self.assertGreaterEqual(len({*GOES_WITH_NO_CHESS, *GOES_WITH_NO_ART}), 40)
        for rule, texts in ((NEVER_CHESS, GOES_WITH_NO_CHESS), (NEVER_ART, GOES_WITH_NO_ART)):
            for text in texts:
                with self.subTest(rule=rule, text=text):
                    self.assertFalse(refused(rule, text))

    def test_the_word_itself_stays_whatever_it_sticks_to(self):
        self.assertGreaterEqual(len(set(STAYS_WITH_NO_CHESS)), 30)
        for rule, text in (*((NEVER_CHESS, text) for text in STAYS_WITH_NO_CHESS), *STAYS_WITH_ANOTHER_RULE):
            with self.subTest(rule=rule, text=text):
                self.assertTrue(refused(rule, text))

    def test_a_name_in_brackets_is_no_colour_code(self):
        for rule, text in (("never send health online", "[Mill]"), ("never send money online", "[Mtax]"), (NEVER_ART, "the [Mart] list")):
            with self.subTest(rule=rule, text=text):
                self.assertFalse(refused(rule, text))

    def test_a_colour_code_never_hides_a_word_however_its_escape_is_written_or_lost(self):
        self.assertEqual(len(set(HIDDEN_HEALTH_WORDS)), 131)
        for text in (*HIDDEN_HEALTH_WORDS, *MORE_CODES_IN_A_HEALTH_WORD):
            with self.subTest(text=ascii(text)):
                self.assertTrue(refused(NEVER_HEALTH, text))

    def test_a_code_inside_a_word_hides_it_neither_when_a_bracket_closes_later(self):
        for text in ("dia[Kbetes]", "dia[31Kbetes]", "[dia[Hbetes]", "dia[mbetes]", "(dia[2Jbetes) [1]", "dia\uff3bKbetes]", "{\"log\": [\"dia[Kbetes\"]}"):
            with self.subTest(text=ascii(text)):
                self.assertTrue(refused(NEVER_HEALTH, text))
        for text in ("desc[Mill]", "rows[Hill]", "matrix[Kill]", "\u2713 \x1b[0m[Mill]", "\u00a7c[Mill]", "a [Kill switch]", "arr[Till]"):
            with self.subTest(text=text):
                self.assertFalse(refused(NEVER_HEALTH, text) or refused("never send money online", text))

    def test_ordinary_square_brackets_still_go(self):
        self.assertEqual(len(set(ORDINARY_TEXTS_WITH_BRACKETS)), 40)
        for rule in (NEVER_HEALTH, NEVER_ART, NEVER_CHESS):
            for text in ORDINARY_TEXTS_WITH_BRACKETS:
                with self.subTest(rule=rule, text=text):
                    self.assertFalse(refused(rule, text))

    def test_a_text_without_its_codes_never_sends_anything_online(self):
        for text in ("[31mchess[0m", "ch\\33[31mess", "\x1b[31mch\x1b[0mess"):
            with self.subTest(text=text):
                self.assertFalse(goes_online("chess can go online", text))
                self.assertTrue(refused(NEVER_CHESS, text))

    def test_codes_nested_too_deep_to_take_out_keep_the_text_home(self):
        nested = "[3" * 50 + "1m" * 50
        self.assertTrue(refused(NEVER_CHESS, f"{nested}tea"))

    def test_codes_in_a_long_text_are_taken_out_quickly(self):
        for piece in ("[", "[3", "[1;", "\\", "&#0", "\x1b[", "\x1b]", "[K a", "[31m", "\\e[31mtea "):
            text = (piece * routing_rules.MOST_CHARACTERS_COMPARED)[:routing_rules.MOST_CHARACTERS_COMPARED]
            before = time.process_time()
            refused(NEVER_CHESS, text)
            with self.subTest(piece=ascii(piece)):
                self.assertLess(time.process_time() - before, MOST_SECONDS_FOR_CODES)

    def test_what_many_rules_need_of_a_text_is_worked_out_once(self):
        rules = routing_rules.read([rule.format(number) for number in range(25) for rule in EVERY_KIND_OF_RULE])
        for text in ("tea with aB1", "\ufdfa tea", filled_with("tea ", MOST_CHARACTERS_AT_ONCE)):
            forget_what_was_said()
            routing_rules.refused_targets(rules, [text])
            for cache, most in CACHES_OF_WHAT_WAS_SAID.items():
                with self.subTest(text=ascii(text[:20]), cache=cache.__name__):
                    self.assertLessEqual(cache.cache_info().misses, most)

    def test_any_text_is_compared_with_many_rules_soon(self):
        rules = routing_rules.read([rule.format(number) for number in range(25) for rule in EVERY_KIND_OF_RULE])
        log = a_long_log(60_000)
        texts = (*map(filled_with, SLOW_PIECES), json.dumps(json.dumps({"log": log})), json.dumps({"log": f"\u2122{log}"}, ensure_ascii=False),
                 *(filled_with(piece, MOST_CHARACTERS_AT_ONCE) for piece in ("\ufdfa", "aB1", "tea ")))
        most_seconds = MOST_SECONDS_FOR_ANY_TEXT * machine_speed.times_slower()
        for text in texts:
            with self.subTest(text=ascii(text[:20]), length=len(text), most_seconds=most_seconds):
                self.assertTrue(any(seconds_to_compare(rules, text) < most_seconds for _ in range(TRIES)))

    def test_a_long_log_with_codes_is_compared_and_not_just_kept_home(self):
        log = a_long_log(60_000)
        for wrapped in (str, lambda text: json.dumps({"log": text}), lambda text: json.dumps(json.dumps({"log": text})),
                        lambda text: json.dumps({"log": f"\u2713 {text}"}, ensure_ascii=False)):
            with self.subTest(start=ascii(wrapped(log)[:20])):
                self.assertFalse(refused(NEVER_CHESS, wrapped(log)))
                self.assertTrue(refused(NEVER_CHESS, wrapped(f"{log}\nch\x1b[31mess")))

    def test_each_copy_of_a_text_is_looked_through_once(self):
        for text in (a_long_log(3_000), json.dumps({"log": f"\u2122{a_long_log(3_000)}"}), "tea"):
            copies = routing_rules.readings_of(text)
            with self.subTest(text=ascii(text[:20])):
                self.assertEqual(len(copies), len(set(copies)))

    def test_a_text_with_too_much_behind_its_codes_or_too_many_odd_words_stays_whole(self):
        odd_words = " ".join(f"\u0434{number}" for number in range(routing_rules.MOST_WORDS_MADE_PLAIN))
        for text in (filled_with(SLOW_PIECES[0]), filled_with("\ufdfa"), filled_with("\\e]"), odd_words[:routing_rules.MOST_CHARACTERS_COMPARED]):
            with self.subTest(text=ascii(text[:20])):
                self.assertTrue(refused(NEVER_CHESS, text))
                self.assertFalse(refused("chess can go online", text))
                self.assertFalse(refused(NEVER_CHESS, text[:3_000]))

    def test_a_kind_is_known_by_phrases_of_at_most_two_words(self):
        for _, pattern in routing_rules.KINDS_KNOWN_BY_WORDS:
            for phrase in pattern.pattern.split("|"):
                with self.subTest(phrase=phrase):
                    self.assertLessEqual(phrase.count(" "), 1)
        for text in ("blood\x1b[31m pressure", "bloodPressure", "tea blood-pressure", "blood\n\npressure tea"):
            with self.subTest(text=ascii(text)):
                self.assertTrue(refused(NEVER_HEALTH, text))

    def test_a_text_spelt_in_pieces_is_spelt_as_in_one(self):
        for piece in ("e\u0301\u0327", "\u1112\u1161\u11ab", "\uac00\u11a8", "\u0995\u09c7\u09be", "\ufb01\u2460 ", "\u0301"):
            for shift in range(4):
                text = "a" * shift + piece * routing_rules.CHARACTERS_SPELT_AT_ONCE
                with self.subTest(piece=ascii(piece), shift=shift):
                    self.assertEqual(routing_rules.in_one_spelling(text), unicodedata.normalize("NFKC", text))

    def test_a_link_code_of_up_to_200_characters_hides_no_word(self):
        for length in (21, 60, 200):
            for end in ("\x07", "\x1b\\"):
                with self.subTest(length=length, end=ascii(end)):
                    self.assertTrue(refused(NEVER_HEALTH, f"dia\x1b]{'8;;about:'.ljust(length, 'x')}{end}betes"))

    def test_a_sound_mark_split_off_or_left_out_hides_no_japanese_word(self):
        gas, without_the_mark = "\u30ac\u30b9", "\u30ab\u30b9"
        for text in (gas, "\u30ab\u200b\u3099\u30b9", without_the_mark, f"{gas}2024"):
            with self.subTest(text=ascii(text)):
                self.assertTrue(refused(f"never send {gas} online", text))
        self.assertFalse(refused(f"never send {gas} online", "\u30d0\u30b9"))

    def test_a_long_text_of_chinese_or_japanese_with_english_words_is_compared_quickly(self):
        def milliseconds(text):
            routing_rules.words_with_parts.cache_clear()
            routing_rules.readings_of.cache_clear()
            before = time.process_time()
            self.assertFalse(refused(NEVER_CHESS, text))
            return (time.process_time() - before) * 1000
        for first, letters, run in ((FIRST_IDEOGRAPH, IDEOGRAPHS, 6), (FIRST_IDEOGRAPH, IDEOGRAPHS, 2), (FIRST_KANA, KANA, 6)):
            text = mixed_with_english(first, letters, run)
            with self.subTest(start=ascii(text[:12])):
                self.assertLess(min(milliseconds(text) for _ in range(TRIES)), MOST_MILLISECONDS)
                self.assertTrue(refused(NEVER_CHESS, f"{text[:-6]}\u4e2dchess"))

    def test_a_text_with_more_parts_than_can_be_compared_stays_whole(self):
        text = " ".join(f"Tea{number}Cup" for number in range(400))
        words = len({"".join(parts[start:end]) for number in range(400) for parts in [("Tea", str(number), "Cup")]
                     for start in range(3) for end in range(start + 1, 4)})
        self.assertEqual(routing_rules.MOST_WORDS_COMPARED, 200_000)
        for most, stays in ((words, False), (words - 1, True)):
            with self.subTest(most=most), unittest.mock.patch.object(routing_rules, "MOST_WORDS_COMPARED", most):
                routing_rules.words_with_parts.cache_clear()
                self.assertIs(refused(NEVER_CHESS, text), stays)
        routing_rules.words_with_parts.cache_clear()

    def test_a_curly_apostrophe_is_a_straight_one(self):
        for curly in ("\u2018", "\u2019"):
            with self.subTest(curly=ascii(curly)):
                self.assertEqual(routing_rules.words_in(f"Don{curly}t send Anna{curly}s tea"), ("don't", "send", "anna's", "tea"))
                self.assertTrue(refused("never send anything about anna's online", f"tea with Anna{curly}s aunt"))

    def test_the_length_in_plain_characters_is_that_of_the_text_once_plain(self):
        for text, length in (("tea", 3), ("", 0), ("\ufdfa", 18), ("\ufdfa\ufdfatea", 39), ("\ufb01\u00e9", 3), ("\u2460\u4e2d", 2)):
            with self.subTest(text=ascii(text)):
                self.assertEqual(routing_rules.length_in_plain_characters(text), length)
                self.assertEqual(len(unicodedata.normalize("NFKC", text)), length)
        with unittest.mock.patch.object(routing_rules, "MOST_CHARACTERS_LOOKED_THROUGH", 20):
            for times, stays in ((1, False), (2, True)):
                with self.subTest(times=times):
                    routing_rules.readings_of.cache_clear()
                    self.assertIs(routing_rules.readings_of("\ufdfa" * times) is None, stays)
        routing_rules.readings_of.cache_clear()

    def test_no_cache_of_what_was_said_grows_without_an_end(self):
        kept = routing_rules.COMPARED_TEXTS_KEPT
        caches = {routing_rules.words_in: kept, routing_rules.stems_in: kept, routing_rules.readings_of: kept, routing_rules.words_with_parts: kept,
                  routing_rules.is_of_the_kind: kept * len(routing_rules.KINDS),
                  routing_rules.is_of_the_kind_by_its_parts: kept * len(routing_rules.KINDS_KNOWN_BY_WORDS)}
        self.assertLessEqual(kept, 16)
        rules = routing_rules.read([NEVER_HEALTH, "never send money online", "coding goes to the big model"])
        for number in range(max(caches.values()) + 5):
            routing_rules.refused_targets(rules, [f"tea number {number}"])
            routing_rules.plain_choice(rules, f"tea number {number}", [SMALL, BIG, ONLINE])
        for cache, most in caches.items():
            with self.subTest(cache=cache.__name__):
                self.assertEqual(cache.cache_info().maxsize, most)
                self.assertLessEqual(cache.cache_info().currsize, most)

    def test_a_text_too_long_or_too_deep_to_compare_stays_whole(self):
        def wrapped(times):
            text = "Hi\ntea"
            for _ in range(times):
                text = json.dumps(text)
            return text
        most = routing_rules.MOST_CHARACTERS_COMPARED
        for text, stays in (("t" * most, False), ("t" * (most + 1), True), (wrapped(4), False), (wrapped(9), True)):
            with self.subTest(length=len(text), stays=stays):
                self.assertIs(refused(NEVER_CHESS, text), stays)
                self.assertFalse(refused("chess can go online", text))


class NeverRules(unittest.TestCase):
    def test_every_way_to_say_never_keeps_the_topic_home(self):
        self.assertEqual((len(set(FORTY_WAYS_TO_SAY_IT)), len(FOUND_BY_THE_RECHECK), len(set(FORTY_MORE_WAYS))), (40, 5, 40))
        for rule in (*FOUND_BY_THE_RECHECK, *FORTY_WAYS_TO_SAY_IT, *FORTY_MORE_WAYS):
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, HARD))
                self.assertFalse(goes_online(rule, HARD))

    def test_a_rule_that_names_a_topic_keeps_nothing_else_home(self):
        for rule in (NEVER_BOILERS, "never send boilers online", "keep boilers home", "boilers go to the big model",
                     "boilers questions use the small local model"):
            with self.subTest(rule=rule):
                self.assertFalse(refused(rule, TRAINS))
                self.assertFalse(refused(rule, f"Use the online model for this: {TRAINS}"))

    def test_a_rule_with_a_wide_word_or_no_topic_keeps_everything_home(self):
        for rule in KEEPS_EVERYTHING_HOME:
            for text in (HARD, TRAINS, "a tram"):
                with self.subTest(rule=rule, text=text):
                    self.assertTrue(refused(rule, text))
                    self.assertFalse(goes_online(rule, text))

    def test_a_total_ban_in_any_words_keeps_everything_home(self):
        self.assertEqual((len(set(TOTAL_BANS_FOUND_BY_THE_RECHECK)), len(set(FORTY_TOTAL_BANS))), (7, 40))
        for rule in (*TOTAL_BANS_FOUND_BY_THE_RECHECK, *TOTAL_BANS_FOUND_BY_A_PROBE, *FORTY_TOTAL_BANS):
            for text in (HARD, TRAINS, "a tram"):
                with self.subTest(rule=rule, text=text):
                    self.assertTrue(refused(rule, text))
                    self.assertFalse(goes_online(rule, text))

    def test_a_ban_in_words_nobody_listed_keeps_everything_home(self):
        unseen = {*UNSEEN_BANS_FROM_THE_LAST_REPORT, *FIFTY_SEVEN_UNSEEN_BANS}
        self.assertEqual(len(unseen), 60)
        for rule in unseen:
            for text in (HARD, TRAINS, "a tram"):
                with self.subTest(rule=rule, text=text):
                    self.assertTrue(refused(rule, text))
                    self.assertFalse(goes_online(rule, text))

    def test_a_short_name_for_chats_in_a_known_sentence_keeps_everything_home(self):
        for rule in SHORT_NAMES_FOR_CHATS_FOUND_BY_THE_RECHECK:
            for text in (HARD, TRAINS, "a tram"):
                with self.subTest(rule=rule, text=text):
                    self.assertTrue(refused(rule, text))
                    self.assertFalse(goes_online(rule, text))

    def test_a_known_sentence_with_no_real_topic_keeps_everything_home(self):
        for rule in KNOWN_SENTENCES_WITH_NO_REAL_TOPIC:
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, TRAINS))

    def test_a_ban_in_a_known_sentence_is_about_its_topic_only(self):
        self.assertEqual(len(dict(TWENTY_TOPIC_BANS)), 20)
        for rule, topics in TWENTY_TOPIC_BANS:
            with self.subTest(rule=rule):
                for topic in topics:
                    self.assertTrue(refused(rule, f"tell me about {topic}"))
                self.assertFalse(refused(rule, TRAINS))

    def test_a_topic_in_any_other_sentence_keeps_everything_home(self):
        for rule, topic in BANS_WITH_A_TOPIC_IN_ANOTHER_SENTENCE:
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, f"tell me about {topic}"))
                self.assertTrue(refused(rule, TRAINS))

    def test_a_topic_of_more_than_three_words_keeps_everything_home(self):
        self.assertFalse(refused("never send trams boilers chess online", TRAINS))
        self.assertTrue(refused("never send trams boilers chess poems online", TRAINS))

    def test_a_topic_next_to_a_word_for_the_whole_keeps_everything_home(self):
        for rule in ("the whole diary stays home", "my entire diary stays home", "most trams stay home", "both trams stay home",
                     "trams never go online, period", "trams go online without diaries"):
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, HARD))

    def test_careless_spelling_and_a_named_model_at_home_count_too(self):
        for rule in ("boilers mustnt go online", "boilers shouldnt ever go online", "boilers used to go online",
                     "boilers go to the big model at home", "keep everything at home on the small model",
                     "keep everything home rather than online"):
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, HARD))

    def test_a_plain_order_to_go_online_still_does(self):
        for rule in CAN_GO_ONLINE:
            with self.subTest(rule=rule):
                self.assertTrue(goes_online(rule, HARD))
                self.assertFalse(refused(rule, HARD))

    def test_an_order_in_other_words_keeps_it_home(self):
        for rule in NO_LONGER_PLAIN_ENOUGH:
            with self.subTest(rule=rule):
                self.assertTrue(refused(rule, HARD))

    def test_an_order_for_one_topic_is_about_that_topic_only(self):
        self.assertFalse(goes_online("boilers can go online", TRAINS))

    def test_rules_that_are_not_a_plain_list_of_texts_still_hold(self):
        for rules in (NEVER_BOILERS, [{"never online": "boilers"}], {"never online": "boilers"}, [["boilers"]]):
            with self.subTest(rules=rules):
                read = routing_rules.rules_in({routing_rules.SETTING: {"rules": rules}})
                self.assertIn(ONLINE, routing_rules.refused_targets(read, [HARD]))
        for setting in (None, [], {}, {"rules": None}, {"rules": ["", " "]}):
            with self.subTest(setting=setting):
                self.assertEqual(routing_rules.rules_in({routing_rules.SETTING: setting}), [])

    def test_accents_typed_in_two_ways_are_the_same_word(self):
        self.assertTrue(refused("never send caf\u00e9s online", "compare cafe\u0301s in Paris"))

    def test_one_word_of_the_topic_is_enough_to_stay_home(self):
        self.assertTrue(refused("never send anything about gas boilers or my cellar online", "is a cellar cold"))

    def test_two_halves_of_a_rule_still_name_the_model_and_keep_everything_home(self):
        rule = "use the big model for boilers and keep them home"
        self.assertTrue(refused(rule, HARD))
        self.assertTrue(refused(rule, TRAINS))
        self.assertEqual(routing_rules.plain_choice(routing_rules.read([rule]), HARD, [BIG, ONLINE])[1], BIG)

    def test_a_topic_between_two_orders_stays_home(self):
        self.assertTrue(refused("never online: trams, boilers, and chess goes online", HARD))

    def test_an_exception_in_words_the_brain_does_not_know_stays_home(self):
        self.assertTrue(refused("everything short of boilers goes online", HARD))

    def test_naming_the_model_at_home_keeps_only_its_own_topics_home(self):
        rule = "garden and cooking go to the big model"
        self.assertFalse(refused(rule, HARD))
        self.assertTrue(refused(rule, "compare garden sheds"))
        self.assertTrue(refused("home, garden and cooking go to the big model", HARD))

    def test_the_owner_is_told_how_each_rule_was_read(self):
        nothing_online = ("I read that as: nothing goes online automatically. "
                          "To keep only one topic home, say: keep <topic> at home.")
        rules = ["do not trust the cloud", NEVER_BOILERS, "chess can go online"]
        self.assertEqual([rule.reading for rule in routing_rules.read(rules)],
                         [nothing_online, routing_rules.ONE_TOPIC_STAYS_HOME, routing_rules.MAY_GO_ONLINE])
        routing_rules.tell_how_they_were_read.cache_clear()
        with self.assertLogs("brain.routing_rules", "INFO") as logged:
            for _ in range(2):
                routing_rules.rules_in({routing_rules.SETTING: {"rules": rules}})
        self.assertEqual([line.getMessage() for line in logged.records],
                         [f"online rule 1: {nothing_online}", f"online rule 2: {routing_rules.ONE_TOPIC_STAYS_HOME}",
                          f"online rule 3: {routing_rules.MAY_GO_ONLINE}"])


class EveryWayOnline(RouterCase):
    def setUp(self):
        super().setUp()
        self.settings(rules=[NEVER_BOILERS])
        self.always = {"rule": 0, "model": "none"}
        self.home.verdict = {"private": "no"}
        self.fake = self.provider(CHAT, *(Script("Online answer.") for _ in range(3)))

    def choose(self, **choices):
        online_models.save_choices(choices)

    def stays_home(self, text=HARD, model="auto", **options):
        answer, *_ = self.turn(text, model, **options)
        self.assertEqual(self.fake.seen, [])
        return answer

    def test_without_the_rule_each_of_these_would_go_online(self):
        self.settings(rules=[])
        self.choose(auto_model=NAME, takeover_model=NAME)
        self.assertEqual(self.turn(HARD, "auto")[0], "Online answer.")
        self.go_down()
        self.assertIn("Online answer.", self.turn(HARD, "Arty")[0])
        self.assertEqual(len(self.fake.seen), 2)

    def test_the_choice_of_arty_auto_under_a_total_ban(self):
        self.choose(auto_model=NAME)
        for rule in TOTAL_BANS_FOUND_BY_THE_RECHECK:
            with self.subTest(rule=rule):
                self.settings(rules=[rule])
                self.assertEqual(self.stays_home("Compare the pros and cons of heat pumps and gas boilers"), "Home answer.")

    def test_a_takeover(self):
        self.choose(takeover_model=NAME)
        self.go_down()
        for model in ("Arty", "auto", f"arty/{HOME_NAME}"):
            for on_text in (None, lambda text: None):
                with self.subTest(model=model, streamed=on_text is not None):
                    self.assertIn("couldn't answer just now", self.stays_home(model=model, on_text=on_text))
        self.stays_home("Compare the pros and cons of wood and coal", "Arty", earlier=said(HARD))

    def test_a_takeover_after_the_online_choice_was_refused(self):
        self.choose(auto_model=NAME, takeover_model=NAME)
        self.go_down()
        self.stays_home()

    def test_the_choice_of_arty_auto_when_the_main_model_has_no_tools(self):
        self.installed = ({**MAIN, "tools": False},)
        self.choose(auto_model=NAME)
        self.assertEqual(self.stays_home(), "Home answer.")

    def test_the_choice_of_arty_auto_when_the_router_fails(self):
        self.choose(auto_model=NAME)
        self.router_error = TimeoutError("too slow")
        self.assertEqual(self.stays_home(), "Home answer.")

    def test_the_router_and_an_order_to_go_online(self):
        self.settings(rules=["everything goes online", NEVER_BOILERS])
        self.choose(auto_model=NAME)
        self.always = {"rule": 1, "model": ONLINE}
        self.assertEqual(self.stays_home(), "Home answer.")
        self.assertEqual(self.stays_home(f"Use the online model for this: {HARD}"), "Home answer.")

    def test_a_round_of_an_app_s_own_tools(self):
        self.choose(auto_model=NAME, takeover_model=NAME)
        call = {"id": "a", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        round_two = [*said(HARD), {"role": "assistant", "content": "", "tool_calls": [call]},
                     {"role": "tool", "tool_call_id": "a", "content": "file text"}]
        for is_down in (False, True):
            for client_tools in (None, [tool("read_file")]):
                with self.subTest(is_down=is_down, client_tools=client_tools):
                    if is_down:
                        self.go_down()
                    brain.run_turn(round_two, "auto", client_tools=client_tools)
                    self.assertEqual(self.fake.seen, [])

    def test_a_coding_model_or_a_main_model_that_is_online(self):
        self.config["coding_model"] = NAME
        self.loaded = [HOME_NAME, NAME]
        self.assertIn("One of your rules keeps that at home", self.stays_home(CODING_BOILERS, "Arty"))
        self.config["coding_model"] = ""
        self.config["model"] = NAME
        self.assertIn("One of your rules keeps that at home", self.stays_home(model="Arty"))

    def test_a_rule_counts_whether_or_not_the_router_is_on(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                RouterCase.settings(self, enabled=enabled)
                self.assertTrue(online_choice.a_rule_keeps_it_home(self.config, said(HARD)))
                self.assertFalse(online_choice.a_rule_keeps_it_home(self.config, said(TRAINS)))

    def test_an_agent_with_an_online_coding_model(self):
        self.config["coding_model"] = NAME
        self.loaded = [HOME_NAME, NAME]
        call = {"id": "a", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        later_round = [*said(CODING_BOILERS), {"role": "assistant", "content": "", "tool_calls": [call]},
                       {"role": "tool", "tool_call_id": "a", "content": "file text"}]
        for messages in (said(CODING_BOILERS), later_round, [*said(HARD), *said("now write the code for it")]):
            for model in ("Arty", "auto", "", "arty/gone:7b"):
                for on_text in (None, lambda text: None):
                    with self.subTest(messages=len(messages), model=model, streamed=on_text is not None), \
                            unittest.mock.patch.object(brain.model_choice, "is_downloaded", lambda name: name == NAME):
                        answer, *_ = brain.run_turn(messages, model, client_tools=[tool("read_file")], agent=True, on_text=on_text)
                        self.assertIn(KEPT_HOME, answer)
                        self.assertEqual(self.fake.seen, [])

    def test_an_agent_with_an_online_main_model(self):
        self.config["model"] = NAME
        self.assertIn(KEPT_HOME, self.stays_home(CODING_BOILERS, "Arty", agent=True))

    def test_a_reply_kept_home_by_a_total_ban_says_how_the_rule_was_read(self):
        self.config["model"] = NAME
        for rule, is_total in (("do not trust the cloud", True), (NEVER_BOILERS, False)):
            for agent in (False, True):
                with self.subTest(rule=rule, agent=agent):
                    self.settings(rules=[rule])
                    answer = self.stays_home(model="Arty", agent=agent)
                    self.assertIn(KEPT_HOME, answer)
                    self.assertEqual(routing_rules.NOTHING_GOES_ONLINE in answer, is_total)

    def test_an_agent_still_goes_online_where_no_rule_is_about_it(self):
        self.config["coding_model"] = NAME
        self.assertEqual(self.turn("write a python function that sorts trains", "Arty", agent=True)[0], "Online answer.")

    def jobs_without_a_chat(self):
        store.init()
        return {"a background task": lambda text: background_tasks.process_task(store.create_task("A task", text, "chat")),
                "a side job": connections.complete_text, "a sorting job": connections.classify_text,
                "a group": lambda text: group_chat.written_reply(self.config, said(text))}

    def test_jobs_with_a_main_model_on_another_server(self):
        self.installed = (MAIN, {**MAIN, "name": ELSEWHERE})
        self.config["model"] = ELSEWHERE
        for name, job in self.jobs_without_a_chat().items():
            with self.subTest(job=name):
                self.home.bodies.clear()
                with self.assertRaisesRegex(online_sharing.MustStayHome, "one of the owner's rules"):
                    job(HARD)
                self.assertEqual(self.home.bodies, [])
                job(TRAINS)
                self.assertIn(ELSEWHERE, [body["model"] for body in self.home.bodies])

    def test_jobs_with_an_online_main_model_end_instead_of_going_round(self):
        self.config["model"] = NAME
        for name, job in self.jobs_without_a_chat().items():
            with self.subTest(job=name), self.assertRaisesRegex(online_sharing.MustStayHome, "no home model"):
                job(HARD)
        self.assertEqual(self.fake.seen, [])

    def test_a_job_handed_to_another_model(self):
        self.installed = (MAIN, {**MAIN, "name": ELSEWHERE})
        with unittest.mock.patch.object(models, "arty_models", lambda: [HOME_NAME, ELSEWHERE]), \
                unittest.mock.patch.object(models.urllib.request, "urlopen", side_effect=TimeoutError) as sent:
            self.assertIn("one of the owner's rules", models.ask(ELSEWHERE, HARD, self.config))
            with online_sharing.for_turn() as sharing:
                sharing.said = [HARD]
                self.assertIn("one of the owner's rules", models.ask(ELSEWHERE, "compare the two", self.config))
            sent.assert_not_called()
            self.assertIn("didn't answer", models.ask(ELSEWHERE, TRAINS, self.config))
            sent.assert_called_once()

    def test_a_picture_for_a_model_on_another_server(self):
        self.installed = (MAIN, {**MAIN, "name": ELSEWHERE, "vision": True})
        self.config["vision_model"] = ELSEWHERE
        message = {"role": "user", "content": [{"type": "text", "text": "which of these boilers is best"}, A_PICTURE]}
        with unittest.mock.patch.object(models, "arty_models", lambda: [HOME_NAME, ELSEWHERE]):
            for model in ("Arty", "auto"):
                with self.subTest(model=model):
                    self.assertIn(KEPT_HOME, brain.run_turn([message], model)[0])
        self.assertNotIn(ELSEWHERE, [body["model"] for body in self.home.bodies])

    def test_the_last_door_lets_through_only_the_model_that_was_allowed(self):
        body = {"model": NAME, "messages": said(HARD)}
        with self.assertRaises(online_sharing.MustStayHome):
            online_sharing.on_its_way_out("/api/chat", body)
        with online_sharing.for_turn():
            online_sharing.rules_let_it_go_to(NAME)
            self.assertEqual(online_sharing.on_its_way_out("/api/chat", body)["model"], NAME)
            with self.assertRaises(online_sharing.MustStayHome):
                online_sharing.on_its_way_out("/api/chat", {**body, "model": ELSEWHERE})

    def test_rules_that_cannot_be_read_keep_everything_home(self):
        body = {"model": NAME, "messages": said(TRAINS)}
        self.assertEqual(online_sharing.on_its_way_out("/api/chat", body)["model"], NAME)
        for error in (FileNotFoundError(), ValueError(), KeyError("system_prompt_file")):
            with self.subTest(error=error), unittest.mock.patch.object(connections, "load_config", side_effect=error), \
                    self.assertRaises(online_sharing.MustStayHome):
                online_sharing.on_its_way_out("/api/chat", body)

    def test_an_online_model_picked_by_hand_answers_and_says_once_that_a_rule_covers_it(self):
        heard = []
        for options in ({}, {"on_text": heard.append}, {"agent": True}):
            with self.subTest(options=list(options)):
                answer, *_ = self.turn(HARD, **options)
                self.assertTrue(answer.startswith("Online answer."))
                self.assertEqual(answer.count(online_sharing.PICKED_AGAINST_A_RULE), 1)
        self.assertIn("boilers", json.dumps(self.fake.bodies()))
        earlier = [*said(HARD), {"role": "assistant", "content": answer}]
        self.fake.scripts = [Script("More.")]
        self.assertEqual(self.turn("and in winter?", earlier=earlier)[0], "More.")
        self.assertNotIn(online_sharing.PICKED_AGAINST_A_RULE, json.dumps(self.fake.bodies()))

    def test_a_reply_no_rule_covers_or_from_the_home_model_says_nothing_of_rules(self):
        self.assertEqual(self.turn(TRAINS)[0], "Online answer.")
        self.assertEqual(self.turn(HARD, f"arty/{HOME_NAME}")[0], "Home answer.")


class EveryWayOnlineWithTheRouterOff(EveryWayOnline):
    def settings(self, **changes):
        super().settings(**{**changes, "enabled": False})


if __name__ == "__main__":
    unittest.main()
