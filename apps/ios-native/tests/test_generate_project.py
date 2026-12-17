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
