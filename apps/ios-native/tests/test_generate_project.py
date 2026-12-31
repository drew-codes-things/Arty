import plistlib
import re
import sys
import tempfile
import unittest
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(FOLDER))

import generate_project  # noqa: E402


class GenerateProjectTest(unittest.TestCase):
    def setUp(self):
        self.text, self.target_id, self.product_ref = generate_project.build_project_text()

    def test_every_source_file_exists_and_is_compiled(self):
        for path in generate_project.SOURCES:
            self.assertTrue((FOLDER / path).is_file(), path)
            self.assertIn(f"{Path(path).name} in Sources", self.text)

    def test_every_swift_file_on_disk_is_in_the_project(self):
        on_disk = {p.relative_to(FOLDER).as_posix() for p in (FOLDER / "Arty").rglob("*.swift")}
        self.assertEqual(on_disk, set(generate_project.SOURCES))

    def test_the_app_carries_the_page_but_not_its_tests_or_offline_worker(self):
        web = FOLDER.parent / "ios"
        carried = {(FOLDER / path).resolve() for path in generate_project.PAGE_FILES}
        for path in generate_project.PAGE_FILES:
            self.assertTrue((FOLDER / path).exists(), path)
            self.assertIn(f"{Path(path).name} in Resources", self.text)
        self.assertEqual({web / name for name in ("tests", "sw.js", "README.md")} & carried, set())
        page = (web / "index.html").read_text()
        wanted = [name for name in re.findall(r'(?:src|href)="([^"#]+)"', page) if name != "manifest.webmanifest"]
        for name in wanted:
            self.assertTrue(any((web / name).resolve().is_relative_to(place) for place in carried), name)
        swift = (FOLDER / "Arty" / "Logic" / "AppPage.swift").read_text()
        for place in carried:
            self.assertIn(f'"{place.name}"', swift.replace('appStartPath, "app.css"', '"index.html", "app.css"'))

    def test_the_info_file_names_what_the_code_asks_for(self):
        info = plistlib.loads((FOLDER / generate_project.INFO_PLIST).read_bytes())
        self.assertEqual(set(info["UIBackgroundModes"]), {"audio", "fetch"})
        notifier = (FOLDER / "Arty" / "Notifier.swift").read_text()
        for name in info["BGTaskSchedulerPermittedIdentifiers"]:
            self.assertIn(f'refreshTaskName = "{name}"', notifier)
        for need in ("NSMicrophoneUsageDescription", "NSSpeechRecognitionUsageDescription", "NSCameraUsageDescription", "NSLocalNetworkUsageDescription"):
            self.assertTrue(info[need], need)
        self.assertNotIn("NSAllowsArbitraryLoads", info["NSAppTransportSecurity"])

    def swift_files(self):
        return {path.name: path.read_text() for path in (FOLDER / "Arty").rglob("*.swift")}

    def test_only_one_place_changes_the_shared_sound(self):
        changing = {name for name, text in self.swift_files().items() if re.search(r"setCategory\(|setActive\(", text)}
        self.assertEqual(changing, {"AudioOwner.swift"})

    def test_web_view_delegates_have_the_shape_every_sdk_calls(self):
        for name in ("WebView.swift", "ArtyBoxView.swift"):
            text = self.swift_files()[name]
            self.assertNotIn("decisionHandler", text, name)
            self.assertIn("decidePolicyFor navigationAction: WKNavigationAction) async -> WKNavigationActionPolicy", text, name)

    def test_a_load_that_was_cancelled_shows_no_error_whichever_handler_hears_of_it(self):
        view, rules = self.swift_files()["WebView.swift"], self.swift_files()["AppPage.swift"]
        for handler in ("didFail", "didFailProvisionalNavigation"):
            with self.subTest(handler):
                body = view.split(f"{handler} navigation: WKNavigation!, withError error: Error) {{\n")[1].split("\n        }")[0]
                self.assertEqual(body.strip(), "showUnlessCancelled(error)")
        self.assertRegex(view, r"if !isCancelledLoad\(domain: failure\.domain, code: failure\.code\) \{ loadError\.wrappedValue = failure\.localizedDescription \}")
        self.assertIn("if !isCancelledLoad(domain: failure.domain, code: failure.code) { problem.wrappedValue", self.swift_files()["ArtyBoxView.swift"])
        self.assertIn("domain == NSURLErrorDomain && code == NSURLErrorCancelled", rules)
        self.assertIn("domain == webKitErrorDomain && code == frameLoadInterrupted", rules)

    def test_the_page_and_the_app_agree_on_the_shape_of_a_request_id(self):
        shape = re.search(r'requestIdPattern = "(.+)"', self.swift_files()["PageRequest.swift"]).group(1)
        page_test = (FOLDER.parent / "ios" / "tests" / "native.test.js").read_text()
        self.assertIn(f"/{shape}/", page_test)

    def test_a_link_question_waits_until_the_scanner_has_closed(self):
        self.assertIn(".sheet(isPresented: $isScanning, onDismiss: readScanned)", self.swift_files()["SetupView.swift"])

    def test_forgetting_everything_takes_the_recordings_along(self):
        forget = self.swift_files()["AppParts.swift"].split("func forget(everything")[1].split("} else {")[0]
        self.assertIn("lectures.forgetAll()", forget)

    def test_the_page_and_the_app_speak_the_same_bridge(self):
        page = "".join(path.read_text() for path in (FOLDER.parent / "ios" / "js").glob("*.js"))
        bridge = (FOLDER / "Arty" / "PageBridge.swift").read_text()
        asked = set(re.findall(r'(?:post|tellNative)\(\{ kind: "(\w+)"', page)) | {"listen", "stopListening"}
        taken = set(re.findall(r'^        case "(\w+)":', bridge.split("private func lecture")[0], re.M))
        self.assertEqual(asked, taken)
        self.assertIn('const HANDLER_NAME = "arty";', page)
        self.assertIn('let bridgeName = "arty"', bridge)

    def test_braces_and_parentheses_balance(self):
        self.assertEqual(self.text.count("{"), self.text.count("}"))
        self.assertEqual(self.text.count("("), self.text.count(")"))

    def test_every_referenced_id_is_defined(self):
        defined = set(re.findall(r"^\t\t([0-9A-F]{24}) ", self.text, re.M))
        used = set(re.findall(r"(?:fileRef|baseConfigurationReference|buildConfigurationList|productReference|mainGroup|productRefGroup|rootObject) = ([0-9A-F]{24})", self.text))
        self.assertFalse(used - defined)

    def test_ids_are_unique(self):
        ids = re.findall(r"^\t\t([0-9A-F]{24}) ", self.text, re.M)
        self.assertEqual(len(ids), len(set(ids)))

    def test_bundle_id_comes_from_the_one_config_file(self):
        self.assertIn('PRODUCT_BUNDLE_IDENTIFIER = "$(ARTY_BUNDLE_ID)"', self.text)
        config = (FOLDER / generate_project.CONFIG_FILE).read_text()
        self.assertEqual(len(re.findall(r"^ARTY_BUNDLE_ID = ", config, re.M)), 1)
        self.assertNotIn("app.arty", self.text)

    def test_deployment_target_is_ios_16(self):
        self.assertIn("IPHONEOS_DEPLOYMENT_TARGET = 16.0;", self.text)

    def test_output_is_deterministic(self):
        self.assertEqual(self.text, generate_project.build_project_text()[0])

    def test_committed_project_matches_the_generator(self):
        committed = (FOLDER / "Arty.xcodeproj" / "project.pbxproj").read_text()
        self.assertEqual(committed, self.text)

    def test_write_all_writes_project_scheme_and_icon(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            generate_project.write_all(root)
            self.assertTrue((root / "Arty.xcodeproj" / "project.pbxproj").is_file())
            self.assertTrue((root / "Arty.xcodeproj" / "xcshareddata" / "xcschemes" / "Arty.xcscheme").is_file())
            icon = (root / generate_project.ICON_PATH).read_bytes()
            self.assertTrue(icon.startswith(b"\x89PNG"))

    def test_no_entitlements_or_push_in_the_project(self):
        self.assertNotIn("CODE_SIGN_ENTITLEMENTS", self.text)
        info = (FOLDER / generate_project.INFO_PLIST).read_text()
        self.assertNotIn("aps-environment", info)
        self.assertNotIn("remote-notification", info)

    def test_qr_versions_match_the_web_app(self):
        web = (FOLDER.parent / "ios" / "js" / "setupcode.js").read_text()
        swift = (FOLDER / "Arty" / "Logic" / "ServerAddress.swift").read_text()
        first = re.search(r"SETUP_CODE_VERSION = (\d+)", web).group(1)
        last = re.search(r"LINK_CODE_VERSION = (\d+)", web).group(1)
        self.assertIn(f"setupCodeFirstVersion = {first}", swift)
        self.assertIn(f"setupCodeLastVersion = {last}", swift)


if __name__ == "__main__":
    unittest.main()
