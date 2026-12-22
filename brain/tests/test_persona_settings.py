import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import persona_settings  # noqa: E402

BRAIN_DIR = Path(__file__).resolve().parents[1]
READ_FROM_CONFIG = re.compile(r"\bconfig(?:\.get\(\s*|\[)\"([a-z_]+)\"")
ADD_ON_SETTINGS = BRAIN_DIR / "local_addon" / "home-owned-settings.txt"
OPENS_A_DOOR = re.compile(r"approv|tool|domain|allow|unrestricted|model|address|url|host|console|remote|crisis|safety|hidden|"
                          r"watch|name|place|mac|memory|exchanges|file|dir|console|lookups|background")


def kept_home_by_the_add_on() -> set[str]:
    listed = ADD_ON_SETTINGS.read_text().split() if ADD_ON_SETTINGS.exists() else []
    return {setting.strip(".").split(".")[0] for setting in listed}


def left_unsorted(name: str, value) -> list[str]:
    if name in persona_settings.SHARED or name in persona_settings.KEPT_HOME:
        return []
    if isinstance(value, dict) and value:
        return [missed for key, item in value.items() for missed in left_unsorted(f"{name}.{key}", item)]
    return [name]


def names_read_by_the_code() -> set[str]:
    return {name for path in BRAIN_DIR.glob("*.py") for name in READ_FROM_CONFIG.findall(path.read_text(encoding="utf-8"))}


class EverySettingIsSorted(unittest.TestCase):
    def test_every_setting_in_brain_json_is_either_shared_or_kept_home(self):
        config = json.loads((BRAIN_DIR / "brain.json").read_text())
        self.assertEqual([missed for name, value in config.items() for missed in left_unsorted(name, value)
                          if name not in kept_home_by_the_add_on()], [])

    def test_every_setting_the_code_reads_is_either_shared_or_kept_home(self):
        sorted_names = {name.split(".")[0] for name in (*persona_settings.SHARED, *persona_settings.KEPT_HOME)}
        self.assertEqual(sorted(names_read_by_the_code() - sorted_names), [])

    def test_a_new_setting_in_neither_list_is_caught(self):
        self.assertEqual(left_unsorted("brand_new", True), ["brand_new"])
        self.assertEqual(left_unsorted("options", {"temperature": 0.4, "brand_new": 1}), ["options.brand_new"])

    def test_no_setting_is_in_both_lists(self):
        self.assertEqual(set(persona_settings.SHARED) & set(persona_settings.KEPT_HOME), set())

    def test_no_setting_of_the_add_on_is_shared(self):
        self.assertEqual(kept_home_by_the_add_on() & {name.split(".")[0] for name in persona_settings.SHARED}, set())

    def test_nothing_that_opens_a_door_is_shared(self):
        self.assertEqual([name for name in persona_settings.SHARED if OPENS_A_DOOR.search(name)], [])


class Values(unittest.TestCase):
    def test_only_the_shared_settings_leave_with_their_defaults(self):
        config = {"think": "auto", "think_for": ["quiz"], "options": {"temperature": 0.4, "num_ctx": 8}, "user_name": "Robin",
                  "approval": {"domains": ["example.com"]}}
        self.assertEqual(persona_settings.shared_values(config),
                         {"think": "auto", "think_for": ["quiz"], "follow_ups": True, "options.temperature": 0.4})

    def test_values_that_do_not_fit_are_refused(self):
        for name, value in (("think", "always"), ("think", 1), ("think", {}), ("think_for", ["quiz", "weapons"]), ("think_for", "quiz"),
                            ("think_for", [["quiz"]]), ("follow_ups", "yes"), ("follow_ups", 0), ("options.temperature", 1.5),
                            ("options.temperature", -0.1), ("options.temperature", True), ("options.temperature", "0.4"),
                            ("options.temperature", float("nan")), ("options.temperature", 10 ** 400)):
            with self.subTest(name=name, value=str(value)[:20]), self.assertRaises(ValueError):
                persona_settings.cleaned(name, value)

    def test_setting_a_nested_value_leaves_the_rest_and_the_original_alone(self):
        config = {"options": {"temperature": 0.4, "num_ctx": 8}}
        changed = persona_settings.with_values(config, {"options.temperature": 0.9, "follow_ups": False})
        self.assertEqual(changed, {"options": {"temperature": 0.9, "num_ctx": 8}, "follow_ups": False})
        self.assertEqual(config, {"options": {"temperature": 0.4, "num_ctx": 8}})

    def test_a_kept_home_or_unusable_value_is_never_laid_over_the_settings(self):
        config = {"options": {"temperature": 0.4}, "approval": {"domains": ["a"]}}
        self.assertEqual(persona_settings.with_values(config, {"approval": {}, "options.temperature": 7, "nope": 1}), config)


if __name__ == "__main__":
    unittest.main()
