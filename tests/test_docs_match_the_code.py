import json
import re
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
APPS_WITH_STEPS = {"desktop": "apps/desktop/server/process/reply_steps.py", "Android": "apps/android/core/src/main/kotlin/app/arty/core/ArtyClient.kt",
                   "iPhone": "apps/ios/js/api.js"}
OUTSIDE_ADDRESS = re.compile(r"[a-z]+:")
RELEASES_ON_THE_PROJECT_SITE = re.compile(r"(?:\.\./)+releases$")
CODE_IN_A_PAGE = re.compile(r"^```.*?^```|`[^`\n]*`", re.M | re.S)
WHERE_TO_FIND_IT = "**Where to find it:**"
SITE_PAGES = ("downloads/public_site/index.html", "downloads/public_site/features.html")
DAILY_FEATURES = ("digest", "check-in", "plugin", "voice note", "live camera", "take over")
FURTHER_FEATURES = ("Home Assistant", "Trusted online model", "ArtyCode")


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def point(page: str, title: str) -> str:
    found = re.search(rf"^- \*\*{re.escape(title)}\*\*(.*?)(?=^- \*\*|\Z)", read(f"docs/{page}.md"), re.M | re.S)
    return " ".join(found[1].split())


def readme_point(title: str) -> str:
    return " ".join(re.search(rf"^- \*\*{re.escape(title)}\*\*(.*?)(?=^- \*\*|^$)", read("README.md"), re.M | re.S)[1].split())


def section(path: str, title: str) -> str:
    return " ".join(re.search(rf"^#+ {re.escape(title)}\n(.*?)(?=^#+ |\Z)", read(path), re.M | re.S)[1].split())


def anchors_of(page: str) -> set[str]:
    seen, anchors = {}, set()
    for heading in re.findall(r"^#{1,6} (.+)$", re.sub(r"^```.*?^```", "", page, flags=re.M | re.S), re.M):
        shown = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading.strip())
        anchor = re.sub(r"[^\w\- ]", "", shown.lower()).replace(" ", "-")
        anchors.add(f"{anchor}-{seen[anchor]}" if anchor in seen else anchor)
        seen[anchor] = seen.get(anchor, 0) + 1
    return anchors


def why_a_link_is_dead(page: Path, address: str) -> str:
    if OUTSIDE_ADDRESS.match(address) or RELEASES_ON_THE_PROJECT_SITE.match(address):
        return ""
    path, _, anchor = address.partition("#")
    target = page.parent / unquote(path) if path else page
    if not target.exists():
        return "no such file"
    is_a_page = target.suffix == ".md"
    return "no such heading" if anchor and is_a_page and anchor not in anchors_of(target.read_text(encoding="utf-8")) else ""


def pages_of_the_docs() -> list[Path]:
    return [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]


class WhatTheDocsSayExists(unittest.TestCase):
    def test_every_system_with_an_installer_is_named(self):
        self.assertIn('OTHER_SYSTEMS = {"darwin": MACOS, "win32": WINDOWS}', read("install/arty_install.py"))
        for system in ("Linux", "Mac", "Windows", "Docker"):
            with self.subTest(system):
                self.assertIn(system, point("features", "Easy to install"))

    def test_every_app_that_shows_the_steps_is_named(self):
        for app, source in APPS_WITH_STEPS.items():
            with self.subTest(app):
                self.assertIn("arty_steps", read(source))
                self.assertIn(app, point("features", "See what it is doing"))

    def test_the_desktop_app_works_away_from_home(self):
        self.assertIn("CF-Access-Client-Id", read("apps/desktop/server/process/route.py"))
        away, at_home = point("limitations", "Home network for most things").split("(through Cloudflare)")
        self.assertIn("Arty Desktop", away)
        self.assertNotIn("Arty Desktop", at_home)

    def test_an_online_model_may_take_over(self):
        self.assertIn("takeover_model", read("brain/online_models.py"))
        self.assertIn("online model", point("limitations", "Home network for most things"))
        self.assertNotIn("no cloud fallback", point("limitations", "Home network for most things"))

    def test_the_main_model_looks_at_pictures_itself_as_shipped(self):
        shipped = json.loads(read("brain/brain.json"))
        self.assertEqual((True, shipped["model"]), (shipped["one_model"], shipped["vision_model"]))
        self.assertIn("as shipped, the main model looks at pictures itself", point("limitations", "One model on the GPU at a time"))

    def test_the_chat_window_is_the_shipped_one(self):
        shipped = json.loads(read("brain/brain.json"))
        window = f'{shipped["model_windows"]["num_ctx"][shipped["model"]]:,} tokens'
        others = f'{shipped["options"]["num_ctx"]:,}'
        self.assertIn(window, point("limitations", "Short memory within a chat"))
        self.assertIn(f"{others} with another model", point("limitations", "Short memory within a chat"))
        self.assertIn(window, " ".join(read("README.md").split()))

    def test_no_page_says_that_arty_can_not_send_email(self):
        self.assertIn('"email_send"', read("brain/policy.py") + read("brain/message_source.py"))
        for page in ("README.md", "docs/features.md", "docs/limitations.md", "docs/product.md"):
            with self.subTest(page):
                self.assertNotIn("Email is read-only", " ".join(read(page).split()))

    def test_the_readme_names_the_browser_extension_of_today(self):
        version = json.loads(read("extensions/browser/manifest.json"))["version"]
        row = next(line for line in read("README.md").splitlines() if line.startswith("| [Arty for your browser]"))
        self.assertIn(f"Released: {version} |", row)

    def test_a_fact_check_is_not_said_to_keep_everything_private(self):
        self.assertNotIn("nothing private is sent out", " ".join(read("README.md").split()))
        self.assertIn("what is left goes out as a web search", readme_point("Fact check"))

    def test_the_approvals_name_the_message_that_goes_without_a_question(self):
        self.assertIn("goes out without a question only when it is exactly what you typed", " ".join(read("docs/using-arty.md").split()))
        for told in (readme_point("Approvals"), point("features", "Approvals")):
            self.assertIn("exactly what you typed", told)
            self.assertNotIn("anything that sends", told)

    def test_the_easy_way_needs_the_same_everywhere(self):
        needs = section("docs/product.md", "What it needs")
        self.assertLess(needs.index("easy-install.md"), needs.index("Proxmox"))
        for amount in ("2 GB of memory", "1 GB of free disk"):
            with self.subTest(amount):
                self.assertIn(amount, section("docs/easy-install.md", "What You Need"))
                self.assertIn(amount, needs)

    def test_the_chat_bots_are_not_said_to_need_the_home_network(self):
        self.assertIn('telegram("getUpdates"', read("chat-bots/telegram/arty_telegram.py"))
        self.assertNotIn("the chat bots need the LAN", point("limitations", "Home network for most things"))

    def test_taking_over_the_pc_is_told_with_the_words_on_its_buttons(self):
        told, page = section("docs/using-arty.md", "Taking over Arty's own PC"), read("apps/ios/js/ownpcpage.js")
        for button in ("Watch", "Take over", "Tap again to take over", "Hand back"):
            with self.subTest(button):
                self.assertIn(f'"{button}"', page)
                self.assertIn(f"**{button}**", told)
        self.assertIn('"pc_takeover": {"enabled": true}', told)

    def test_waking_a_pc_is_told_with_every_setting_it_has(self):
        told = section("docs/setup.md", "Waking Your PC")
        for name in json.loads(read("brain/brain.json"))["wake_pc"]:
            with self.subTest(name):
                self.assertIn(f'"{name}"', told)
        for words in ("ipconfig /all", "Physical Address", "BIOS"):
            with self.subTest(words):
                self.assertIn(words, told)
        self.assertIn("setup.md#waking-your-pc", section("docs/using-arty.md", "Waking your PC"))

    def test_each_optional_feature_says_where_a_person_finds_it(self):
        menu = read("apps/ios/js/app.js")
        for page, button in (("plugins", "Plugins"), ("settings-in-apps", "Arty's settings"), ("online-models", "Arty's settings"), ("background-jobs", "Schedules")):
            with self.subTest(page):
                first_words = read(f"docs/{page}.md").split("\n## ")[0]
                self.assertIn(WHERE_TO_FIND_IT, first_words)
                self.assertIn(f"More > {button}", first_words)
                self.assertIn(f'"{button}"', menu)

    def test_the_pages_for_plugins_and_the_voice_key_are_told_with_the_words_on_them(self):
        pages = {"docs/plugins.md": ("pluginspage", "Installing One", ("Use plugins", "Show what it may do", "Allow", "Remove")),
                 "extensions/home-assistant/README.md": ("homevoicepage", "Setup", ("Make a key", "Copy the key", "Take back"))}
        for path, (script, title, buttons) in pages.items():
            told, page = section(path, title), read(f"apps/ios/js/{script}.js")
            for button in buttons:
                with self.subTest(path=path, button=button):
                    self.assertIn(f'"{button}"', page)
                    self.assertIn(f"**{button}**", told)
        self.assertIn('page("homevoice", "Home Assistant")', read("apps/ios/js/app.js"))
        self.assertIn("More > Home Assistant", section("extensions/home-assistant/README.md", "Setup"))

    def test_the_readme_and_the_feature_list_name_every_daily_feature(self):
        for place, told in (("README.md", section("README.md", "What it can do")), ("docs/features.md", read("docs/features.md"))):
            for feature in DAILY_FEATURES:
                with self.subTest(place=place, feature=feature):
                    self.assertIn(feature, told.lower())

    def test_the_website_names_every_daily_feature(self):
        for path in SITE_PAGES:
            if not (ROOT / path).exists():
                self.skipTest("the website is not in this copy")
            shown = " ".join(re.sub(r"<[^>]+>", " ", read(path)).split()).lower()
            for feature in DAILY_FEATURES:
                with self.subTest(path=path, feature=feature):
                    self.assertIn(feature, shown)

    def test_the_feature_list_names_the_home_trusted_models_and_coding_jobs(self):
        for feature in FURTHER_FEATURES:
            with self.subTest(feature):
                self.assertIn(feature, read("docs/features.md"))

    def test_what_ships_switched_off_is_told_as_off(self):
        shipped = json.loads(read("brain/brain.json"))
        for setting, title in (("live_camera", "Live camera"), ("pc_takeover", "Take over Arty's PC")):
            with self.subTest(title):
                self.assertFalse(shipped[setting]["enabled"])
                self.assertIn("off until", readme_point(title).lower())

    def test_the_live_camera_page_says_what_it_was_not_tried_with(self):
        self.assertIn("not yet with a real camera", section("docs/live-camera.md", "What it can't do"))

    def test_small_models_are_not_told_apart_by_a_size_the_code_does_not_use(self):
        told = section("docs/product.md", "Who it is for")
        self.assertNotIn("7B", told)
        self.assertIn("check-up", told)

    def test_the_terminal_program_is_not_said_to_need_arty(self):
        told = " ".join(read("docs/arty-cli-and-starfire.md").split())
        self.assertNotIn("Arty CLI needs Arty", told)
        self.assertNotIn("Talks only to Arty", told)
        self.assertIn("any engine", told)

    def test_every_app_with_a_page_to_take_over_is_named(self):
        self.assertIn("fun OwnPcScreen", read("apps/android/app/src/main/kotlin/app/arty/ui/OwnPcScreen.kt"))
        self.assertIn('"/own-pc"', read("apps/desktop/server/process/brain.py"))
        told = section("docs/using-arty.md", "Taking over Arty's own PC")
        self.assertNotIn("Only the iPhone app has the page", told)
        for app in ("iPhone", "Android", "Arty Desktop"):
            with self.subTest(app):
                self.assertIn(app, told)

    def test_check_ins_are_not_said_to_have_no_page(self):
        first_words = " ".join(read("docs/background-jobs.md").split("\n## ")[0].split())
        self.assertNotIn("Digests and check-ins:** no page", first_words)
        for place in ("More > Check-ins", "Check-ins..."):
            with self.subTest(place):
                self.assertIn(place, first_words)

    def test_the_model_engine_is_told_with_the_licence_it_has(self):
        for place, told in (("how-it-works", section("docs/how-it-works.md", "How Arty Works")), ("product", section("docs/product.md", "Licence"))):
            with self.subTest(place):
                self.assertRegex(told, r"(?:ArtyEngine|model engine) is a separate (?:repository|project)[^.]*\. Since its release 1\.0\.0 it is under the[^.]*Apache License 2\.0")
        for page in [*pages_of_the_docs(), *(ROOT / "downloads" / "public_site").glob("*.html")]:
            with self.subTest(page.name):
                self.assertNotRegex(page.read_text(encoding="utf-8"), r"(?i)polyform|a stricter licence|a different licence")

    def test_every_app_with_the_pages_for_online_models_is_named(self):
        self.assertIn("fun ConnectionsField", read("apps/android/app/src/main/kotlin/app/arty/ui/ConnectionFields.kt"))
        self.assertIn('TITLE = "Trusted online models"', read("apps/android/core/src/main/kotlin/app/arty/core/OnlineTrust.kt"))
        self.assertIn("label: 'Arty\u2019s settings\u2026'", read("apps/desktop/app/main.js"))
        for script in ("apps/ios/js/settingspages.js", "apps/desktop/app/renderer/iphonepages.js"):
            self.assertIn('TRUST = "Trusted online models"', read(script))
        first_words = " ".join(read("docs/online-models.md").split("\n## ")[0].split())
        for wrong in ("have no page for it", "in no app yet"):
            with self.subTest(wrong):
                self.assertNotIn(wrong, first_words)
        self.assertIn("[iPhone app](../apps/ios-native/README.md)", first_words)
        for title, told in (("first words", first_words), *((title, section("docs/online-models.md", title)) for title in ("Adding One", "Trusting a Model"))):
            for app in ("iPhone", "Android", "Arty Desktop"):
                with self.subTest(place=title, app=app):
                    self.assertIn(app, told)


class LinksOfTheDocs(unittest.TestCase):
    def test_every_link_leads_to_a_file_and_a_heading(self):
        for page in pages_of_the_docs():
            with self.subTest(page.name):
                addresses = re.findall(r"\]\(([^)\s]+)\)", CODE_IN_A_PAGE.sub("", page.read_text(encoding="utf-8")))
                self.assertEqual({}, {address: why for address in addresses if (why := why_a_link_is_dead(page, address))})

    def test_a_dead_link_is_seen(self):
        page = ROOT / "docs" / "features.md"
        self.assertEqual(["no such file", "no such heading", ""],
                         [why_a_link_is_dead(page, address) for address in ("gone.md", "setup.md#gone", "setup.md#backups")])


if __name__ == "__main__":
    unittest.main()
