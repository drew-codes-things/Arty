import errno
import json
import os
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from settings_fakes import KEY, MAIN, SHIPPED, SettingsCase  # noqa: E402

import brain  # noqa: E402
import persona_settings  # noqa: E402
import settings_book  # noqa: E402
import settings_catalogue as catalogue  # noqa: E402
import settings_file  # noqa: E402
import settings_routes  # noqa: E402

SECRET = "made-up-secret-value-771"
SITE = "linkedin.com"
ADD_ON_SETTINGS = SHIPPED.parent / "local_addon" / "home-owned-settings.txt"
GUIDE = SHIPPED.parent.parent / "docs" / "settings-in-apps.md"


def add_on_settings() -> set[str]:
    if not ADD_ON_SETTINGS.exists():
        return set()
    return {path.split(".")[1] for path in ADD_ON_SETTINGS.read_text(encoding="utf-8").split()}


def shipped():
    return json.loads(SHIPPED.read_text(encoding="utf-8"))


class Catalogue(unittest.TestCase):
    def test_every_shipped_setting_is_known(self):
        unknown = {name for name, value in shipped().items() if not catalogue.is_known(name, value)}
        self.assertEqual(unknown - add_on_settings(), set())

    def test_the_page_of_what_only_the_file_can_change_names_each_setting(self):
        self.assertEqual([name for name in catalogue.FILE_ONLY if f"`{name}`" not in GUIDE.read_text(encoding="utf-8")], [])

    def test_every_setting_the_persona_file_sorts_is_known(self):
        names = {name.split(".")[0] for name in persona_settings.KEPT_HOME | set(persona_settings.SHARED)}
        known = {name.split(".")[0] for name in [*catalogue.SETTINGS, *catalogue.FILE_ONLY]}
        self.assertEqual(names - known, set())

    def test_a_setting_is_changed_in_the_apps_or_in_the_file_never_both(self):
        self.assertEqual(catalogue.SETTINGS.keys() & catalogue.FILE_ONLY.keys(), set())

    def test_the_fixed_entries_are_the_shipped_ones(self):
        rules = shipped()["approval"]
        for name in ("always", "commit_words", "money_words"):
            self.assertEqual(sorted(catalogue.SETTINGS[f"approval.{name}"].fixed), sorted(rules[name]))

    def test_every_setting_has_plain_words_and_a_group(self):
        groups = {"models", "rules", "connections", "home"}
        for setting in catalogue.SETTINGS.values():
            self.assertTrue(setting.label and setting.group in groups, setting.name)
            self.assertNotIn("_", setting.label)

    def test_no_safety_text_or_switch_can_be_changed_in_the_apps(self):
        for name in ("safety_prompt", "safety_prompt_file", catalogue.IN_APPS_SWITCH, "approval.command_patterns"):
            self.assertNotIn(name, catalogue.SETTINGS)


class OnlyNamedApps(unittest.TestCase):
    setting = catalogue.SETTINGS.get("approval.only_named_apps_approve")

    def test_switching_it_on_warns_what_stops_and_switching_it_off_asks_too(self):
        warned = catalogue.weakening(self.setting, False, True, None)
        self.assertIn("browser chat", warned)
        self.assertIn("no longer count", warned)
        self.assertTrue(catalogue.weakening(self.setting, True, False, None))
        self.assertIsNone(catalogue.weakening(self.setting, True, True, None))


class Reading(SettingsCase):
    def test_the_overview_names_the_groups_the_file_only_settings_and_only_whether_a_key_is_set(self):
        with unittest.mock.patch.dict(os.environ, {"CODE_RUNNER_TOKEN": SECRET, "IMAGE_GEN_KEY": ""}):
            status, view = self.ask("GET", "")
        self.assertEqual((status, [group["id"] for group in view["groups"]]), (200, ["models", "rules", "connections", "home"]))
        self.assertNotIn(SECRET, json.dumps(view))
        is_set = {service["name"]: service["is_set"] for service in view["services"]}
        self.assertEqual((is_set["CODE_RUNNER_TOKEN"], is_set["IMAGE_GEN_KEY"]), (True, False))
        self.assertTrue(next(entry for entry in view["file_only"] if entry["name"] == "user_name")["needs_restart"])

    def test_only_arty_s_own_key_may_look_or_change(self):
        with unittest.mock.patch.object(brain, "is_device_key", return_value=True):
            for method, path in (("GET", ""), ("GET", "/rules"), ("PUT", "/rules"), ("POST", "/rules/check"),
                                 ("POST", "/connections/test"), ("POST", "/versions/1/undo")):
                status, answer = self.ask(method, path, None if method == "GET" else {}, headers={"Authorization": "Bearer arty_dev_made_up"})
                self.assertEqual((status, answer["error"]["message"]), (403, settings_routes.NEEDS_MAIN_KEY), path)
        self.assertEqual(self.ask("GET", "", authorised=False)[0], 401)

    def test_nothing_can_be_changed_until_it_is_switched_on_in_the_file(self):
        config = {name: value for name, value in self.config().items() if name != "settings_in_apps"}
        for switch in ({}, {"settings_in_apps": False}, {"settings_in_apps": "yes"}, {"settings_in_apps": 1}):
            self.write_config({**config, **switch})
            view = self.view("rules")
            self.assertEqual((view["can_change"], view["why_not"]), (False, settings_routes.why_not()))
            self.assertEqual(self.save("rules", {"max_tool_rounds": 20})[0], 403)
            for path in ("/rules/check", "/connections/test", "/versions/1/undo"):
                self.assertEqual(self.ask("POST", path, {"values": {}})[0], 403)
            self.assertEqual(self.config(), {**config, **switch})

    def test_the_way_to_switch_it_on_is_a_command_of_this_kind_of_arty(self):
        self.write_config({**self.config(), "settings_in_apps": False})
        cases = ((False, {}, "ai-app-settings on"), (True, {}, "sudo arty-install apps on"),
                 (True, {"ARTY_INSTALL_COMMAND": "sudo /Library/Arty/arty-install"}, "sudo /Library/Arty/arty-install apps on"),
                 (True, {"ARTY_IN_A_CONTAINER": "1"}, "docker compose exec arty python3 brain/setup_code.py apps on"))
        for has_setup_pages, given, command in cases:
            with self.subTest(command), unittest.mock.patch.dict(os.environ, given), \
                    unittest.mock.patch.object(settings_routes.setup_state, "is_done", return_value=has_setup_pages):
                told = [self.ask("GET", "")[1]["why_not"], self.view("rules")["why_not"], self.save("rules", {})[1]["error"]["message"]]
                self.assertEqual(told, [settings_routes.SWITCHED_OFF.format(command=command)] * 3)

    def test_the_switch_itself_is_no_setting_of_a_page(self):
        status, answer = self.save("rules", {"settings_in_apps": False})
        self.assertEqual((status, list(answer["problems"])), (400, ["settings_in_apps"]))

    def test_an_unreadable_file_is_said_and_never_overwritten(self):
        self.config_file.write_text("{broken")
        self.assertEqual(self.ask("GET", "/rules")[0], 503)
        self.assertEqual(self.ask("PUT", "/rules", {"values": {}})[0], 503)
        self.assertEqual(self.config_file.read_text(), "{broken")

    def test_unknown_paths_are_not_found(self):
        for method, path in (("GET", "/nothing"), ("PUT", "/nothing"), ("POST", "/rules/nothing"), ("PUT", "")):
            self.assertEqual(self.request(method, f"/v1/settings{path}", None if method == "GET" else {"values": {}})[0], 404, path)


class Saving(SettingsCase):
    def leftovers(self):
        return [path.name for path in self.folder.iterdir() if path.name.startswith((".", "brain.json."))]

    def test_a_group_is_saved_at_once_and_the_rest_of_the_file_stays(self):
        before = self.config()
        status, view = self.save("rules", {"max_tool_rounds": 20, "background.max_rounds": 40})
        self.assertEqual((status, view["saved"], view["warning"]), (200, True, ""))
        after = self.config()
        self.assertEqual((after["max_tool_rounds"], after["background"]["max_rounds"]), (20, 40))
        same = {"max_tool_rounds": 0, "background": 0}
        self.assertEqual({**after, **same}, {**before, **same})
        self.assertEqual({**after["background"], "max_rounds": 0}, {**before["background"], "max_rounds": 0})
        self.assertEqual(self.leftovers(), [])

    def test_one_wrong_value_refuses_the_whole_group_with_the_reason_beside_it(self):
        before = self.config()
        status, answer = self.save("rules", {"max_tool_rounds": 20, "background.max_rounds": 0, "approval.domains": ["not a site"]})
        self.assertEqual((status, sorted(answer["problems"])), (400, ["approval.domains", "background.max_rounds"]))
        self.assertEqual(self.config(), before)

    def test_two_devices_that_change_the_same_page_are_noticed(self):
        opened = self.view("rules")["revision"]
        self.assertEqual(self.save("rules", {"max_tool_rounds": 20})[0], 200)
        status, answer = self.ask("PUT", "/rules", {"revision": opened, "values": {"max_tool_rounds": 30}, "via": "iphone"})
        self.assertEqual((status, answer["type"]), (409, "changed_elsewhere"))
        self.assertEqual(self.config()["max_tool_rounds"], 20)

    def test_a_save_that_breaks_off_leaves_the_old_file(self):
        before, replace, broken = self.config_file.read_text(), os.replace, []

        def breaks_off(source, target):
            if Path(target).name != self.config_file.name:
                return replace(source, target)
            broken.append(target)
            raise OSError("disk")

        with unittest.mock.patch.object(settings_file.os, "replace", breaks_off), self.assertLogs("brain", "ERROR"):
            self.assertGreaterEqual(self.save("rules", {"max_tool_rounds": 20})[0], 500)
        self.assertEqual((len(broken), self.config_file.read_text()), (1, before))
        self.assertEqual(self.leftovers(), [])

    def test_a_save_is_on_the_disk_before_it_takes_the_place_of_the_old_file(self):
        steps, fsync, replace = [], os.fsync, os.replace
        self.patch(settings_file.os, "fsync", lambda handle: (steps.append("on the disk"), fsync(handle)))
        self.patch(settings_file.os, "replace", lambda source, target: (steps.append(Path(target).name), replace(source, target)))
        settings_file.write(self.config_file, self.config())
        self.assertEqual(steps, ["on the disk", self.config_file.name])

    def test_a_full_disk_is_said_and_changes_nothing(self):
        self.view("rules")
        before = self.config()
        for target in (settings_file.os, settings_book.settings_versions.memory_versions.os):
            with unittest.mock.patch.object(target, "fsync", side_effect=OSError(errno.ENOSPC, "full")), self.assertLogs("brain", "ERROR"):
                for status, answer in (self.save("rules", {"max_tool_rounds": 20}), self.ask("GET", "/versions")):
                    self.assertEqual((status, answer["error"]["message"]), (503, settings_routes.NOT_WRITTEN))
        self.assertEqual((self.config(), self.leftovers()), (before, []))

    def test_a_character_that_cannot_be_saved_is_refused_before_anything_is_written(self):
        before = self.config()
        for group, values in (("models", {"model_labels": {"\ud800": "Name"}}), ("models", {"model_labels": {MAIN: "\ud800"}}),
                              ("rules", {"\ud800": 1}), ("rules", {"approval.domains": ["\ud800"]})):
            with self.subTest(values):
                self.assertEqual(self.save(group, values)[0], 400)
                self.assertEqual(self.ask("POST", f"/{group}/check", {"values": values})[0], 400)
        self.assertEqual((self.config(), self.versions()), (before, []))
        self.assertEqual(self.ask("GET", "/models")[0], 200)

    def test_the_model_of_a_name_has_to_be_plain_too(self):
        for name in ("", "a\nb", "x" * 201):
            self.assertEqual(self.save("models", {"model_labels": {name: "Name"}})[0], 400, name)

    def test_a_value_of_the_wrong_kind_gets_a_clear_answer(self):
        for name, setting in catalogue.SETTINGS.items():
            for value in (10**400, -10**400, float("inf"), {"x": 10**400}, {"x": {}}, [{}], [[]], {"x": {"style": {}}}, "nonsense\n"):
                with self.subTest(name, value=str(value)[:20]):
                    status, answer = self.save(setting.group, {name: value})
                    self.assertEqual((status, answer["problems"] != {}), (400, True))

    def test_a_list_holds_a_limited_number_of_entries(self):
        sites = [f"site{number}.example" for number in range(201)]
        self.assertIn("at most 200", self.save("rules", {"hidden_tools": [f"tool{number}" for number in range(201)]})[1]["problems"]["hidden_tools"])
        self.assertIn("at most 200", self.save("rules", {"approval.domains": sites})[1]["problems"]["approval.domains"])
        self.assertEqual(self.save_agreed("rules", {"approval.domains": sites[:200]})[0], 200)
        rules = [f"never send anything about subject{number} online" for number in range(31)]
        self.assertIn("at most 30", self.save("rules", {"request_router.rules": rules})[1]["problems"]["request_router.rules"])

    def test_a_change_between_the_check_and_the_write_is_noticed(self):
        revision, change = self.view("rules")["revision"], settings_file.change

        def after_another(path, changed):
            self.write_config({**self.config(), "max_tool_rounds": 33})
            return change(path, changed)

        with unittest.mock.patch.object(settings_file, "change", after_another):
            status, answer = self.ask("PUT", "/rules", {"revision": revision, "values": {"max_tool_rounds": 20}, "via": "iphone"})
        self.assertEqual((status, answer["type"], self.config()["max_tool_rounds"]), (409, "changed_elsewhere", 33))

    def test_a_history_that_is_not_written_is_said_beside_the_saved_change(self):
        self.save("rules", {"max_tool_rounds": 19})
        with unittest.mock.patch.object(settings_book.settings_versions, "write", side_effect=OSError("full")), self.assertLogs("brain", "ERROR"):
            status, view = self.save("rules", {"max_tool_rounds": 20})
        self.assertEqual((status, view["warning"], self.config()["max_tool_rounds"]), (200, settings_book.HISTORY_NOT_WRITTEN, 20))

    def test_a_save_has_to_name_the_app_it_comes_from(self):
        for via in ("camera", None):
            self.assertEqual(self.save("rules", {"max_tool_rounds": 20}, via=via)[0], 403)
        self.assertEqual(self.versions(), [])


class SafetyRules(SettingsCase):
    def test_a_fixed_rule_stays_whatever_is_sent(self):
        for name in ("approval.always", "approval.commit_words", "approval.money_words"):
            entries = self.value(name, "rules")
            for wanted in (entries[1:], []):
                status, answer = self.save("rules", {name: wanted}, owner_key=KEY, agreed=["anything"])
                self.assertEqual((status, list(answer["problems"])), (400, [name]))
        for wanted in (0, 4, -1, True, "10"):
            self.assertEqual(self.save("rules", {"undo_window": wanted}, owner_key=KEY)[0], 400, wanted)
        self.assertEqual(self.config()["approval"], shipped()["approval"])

    def test_only_tools_of_the_short_list_are_for_models_on_other_servers(self):
        for wanted in ("workspace__gmail_send", "*", "nothing"):
            status, answer = self.save("rules", {"remote_tools": [wanted]})
            self.assertEqual((status, list(answer["problems"])), (400, ["remote_tools"]))

    def test_loosening_a_rule_asks_and_wants_the_key_typed_again(self):
        sites = [site for site in self.value("approval.domains", "rules") if site != SITE]
        status, asked = self.save("rules", {"approval.domains": sites})
        self.assertEqual((status, asked["type"], asked["asks"][0]["setting"]), (409, "needs_yes", "approval.domains"))
        self.assertIn(SITE, asked["asks"][0]["sentence"])
        agreed = [asked["asks"][0]["sentence"]]
        for key in (None, "wrong"):
            status, answer = self.save("rules", {"approval.domains": sites}, agreed=agreed, owner_key=key)
            self.assertEqual((status, answer["type"]), (403, "needs_key"))
        self.assertIn(SITE, self.config()["approval"]["domains"])
        self.assertEqual(self.save("rules", {"approval.domains": sites}, agreed=agreed, owner_key=KEY)[0], 200)
        self.assertNotIn(SITE, self.config()["approval"]["domains"])

    def test_a_yes_to_one_change_is_no_yes_to_another(self):
        sites = self.value("approval.domains", "rules")
        _, asked = self.save("rules", {"approval.domains": sites[1:]})
        agreed = [asked["asks"][0]["sentence"]]
        self.assertEqual(self.save("rules", {"approval.domains": sites[2:]}, agreed=agreed, owner_key=KEY)[0], 409)

    def test_every_way_to_weaken_a_rule_asks(self):
        self.write_config({**self.config(), "hidden_tools": ["workspace__run_command"], "split_reader": {"enabled": True},
                           "request_router": {"enabled": False, "rules": ["never send anything about chess online"]}})
        weaker = {"hidden_tools": [], "split_reader.enabled": False, "request_router.rules": [], "browse_by_sight": True,
                  "unrestricted_models": ["*-abl", "*-free"], "undo_window": 5, "background.snapshot_before_desktop_work": False}
        for name, value in weaker.items():
            with self.subTest(name):
                status, plan = self.ask("POST", "/rules/check", {"values": {name: value}})
                self.assertEqual((status, [ask["setting"] for ask in plan.get("asks", [])]), (200, [name]), plan)
                self.assertTrue(plan["needs_key"])

    def test_tightening_a_rule_does_not_ask(self):
        tighter = {"hidden_tools": ["workspace__run_command"], "undo_window": 60, "unrestricted_models": [],
                   "approval.domains": [*self.value("approval.domains", "rules"), "bank.example"],
                   "request_router.rules": ["never send anything about chess online"]}
        status, plan = self.ask("POST", "/rules/check", {"values": tighter})
        self.assertEqual((status, plan.get("asks")), (200, []), plan)

    def test_a_pattern_that_would_match_every_model_or_tool_is_refused(self):
        for name in ("unrestricted_models", "hidden_tools"):
            for pattern in ("*", "**"):
                self.assertEqual(self.save("rules", {name: [pattern]})[0], 400, (name, pattern))


class EarlierVersions(SettingsCase):
    def test_each_change_says_who_and_when_and_can_be_undone(self):
        start = self.config()
        self.save("rules", {"max_tool_rounds": 20})
        self.save("rules", {"background.max_rounds": 40})
        latest, first = self.versions()
        change = first["changes"][0]
        self.assertEqual((first["who"], first["source"], change["before"], change["after"]),
                         ("the iPhone app", "app", start["max_tool_rounds"], 20))
        self.assertGreater(first["time"], 0)
        self.assertEqual(self.undo(first["id"])[0], 200)
        self.assertEqual((self.config()["max_tool_rounds"], self.config()["background"]["max_rounds"]), (start["max_tool_rounds"], 40))
        self.assertEqual(self.versions()[0]["source"], "undo")
        self.assertGreaterEqual(self.undo(first["id"])[0], 400)
        self.assertEqual(self.undo(latest["id"] + 90)[0], 404)

    def test_an_undo_leaves_later_changes_to_the_same_list(self):
        self.save("rules", {"hidden_tools": ["workspace__run_command"]})
        first = self.versions()[0]["id"]
        self.save("rules", {"hidden_tools": ["workspace__run_command", "homelab__*"]})
        self.assertEqual(self.undo(first)[0], 200)
        self.assertEqual(self.config()["hidden_tools"], ["homelab__*"])

    def test_an_undo_that_weakens_a_rule_asks_like_any_change(self):
        self.save("rules", {"undo_window": 60})
        version = self.versions()[0]["id"]
        body = {"revision": self.view("rules")["revision"], "via": "iphone"}
        status, answer = self.ask("POST", f"/versions/{version}/undo", body)
        self.assertEqual((status, answer.get("type")), (409, "needs_yes"), answer)
        self.assertEqual(self.undo(version)[0], 200)

    def test_an_undo_never_goes_under_a_safety_floor(self):
        self.write_config({**self.config(), "undo_window": False})
        self.save("rules", {"undo_window": 30})
        self.assertEqual(self.undo(self.versions()[0]["id"])[0], 400)
        self.assertEqual(self.config()["undo_window"], {"seconds": 30})

    def test_the_order_of_your_own_rules_comes_back(self):
        rules = ["coding goes to the big model", "never send anything about chess online"]
        self.save_agreed("rules", {"request_router.rules": rules})
        self.save_agreed("rules", {"request_router.rules": rules[::-1]})
        self.assertEqual(self.config()["request_router"]["rules"], rules[::-1])
        self.assertEqual(self.undo(self.versions()[0]["id"])[0], 200)
        self.assertEqual(self.config()["request_router"]["rules"], rules)

    def test_an_undo_of_your_own_rules_leaves_later_ones(self):
        first, second, third, later = (f"never send anything about {topic} online" for topic in ("chess", "golf", "opera", "sailing"))
        self.save_agreed("rules", {"request_router.rules": [first, second]})
        for changed, now, undone in (([first, second, third], [later, first, second, third], [later, first, second]),
                                     ([second], [second, later], [first, second, later]),
                                     ([second, first], [second, later, first], [first, later, second]),
                                     (None, [later], [first, second, later])):
            with self.subTest(changed):
                self.save_agreed("rules", {"request_router.rules": [first, second]})
                self.save_agreed("rules", {"request_router.rules": changed})
                version = self.versions()[0]["id"]
                self.save_agreed("rules", {"request_router.rules": now})
                self.assertEqual(self.undo(version)[0], 200)
                self.assertEqual(self.config()["request_router"]["rules"], undone)

    def test_a_change_of_a_group_or_setting_that_is_gone_is_not_undone(self):
        self.save("rules", {"max_tool_rounds": 20})
        file = self.folder / "state" / "versions.json"
        saved = json.loads(file.read_text())
        kept = saved["versions"][0]
        change = {**kept["changes"][0], "setting": "gone"}
        file.write_text(json.dumps({**saved, "versions": [{**kept, "group": "gone"}, {**kept, "id": 2, "changes": [change]}]}))
        self.assertEqual([self.undo(1)[0], self.ask("POST", "/versions/1/undo", {"via": "iphone"})[0]], [404, 404])
        self.assertEqual(self.undo(2)[0], 400)
        self.assertEqual(self.config()["max_tool_rounds"], 20)

    def test_a_change_made_outside_the_apps_is_listed_and_can_be_undone(self):
        self.save("rules", {"background.max_rounds": 40})
        self.write_config({**self.config(), "max_tool_rounds": 9})
        found = self.versions()[0]
        self.assertEqual(found["source"], "outside")
        self.assertEqual(self.undo(found["id"])[0], 200)
        self.assertEqual(self.config()["max_tool_rounds"], shipped()["max_tool_rounds"])

    def test_a_change_made_outside_is_noted_before_the_next_save(self):
        self.save("rules", {"background.max_rounds": 40})
        self.write_config({**self.config(), "max_tool_rounds": 9})
        self.save("rules", {"background.max_rounds": 41})
        self.assertEqual([version["source"] for version in self.versions()], ["app", "outside", "app"])
        self.assertEqual([change["setting"] for change in self.versions()[1]["changes"]], ["max_tool_rounds"])

    def test_only_the_last_changes_are_kept(self):
        self.patch(settings_book.settings_versions, "KEPT_VERSIONS", 3)
        for rounds in range(20, 26):
            self.save("rules", {"max_tool_rounds": rounds})
        self.assertEqual([version["changes"][0]["after"] for version in self.versions()], [25, 24, 23])

    def test_a_broken_history_stops_a_change_instead_of_losing_it(self):
        self.save("rules", {"max_tool_rounds": 20})
        (self.folder / "state" / "versions.json").write_text("{broken")
        self.assertEqual(self.save("rules", {"max_tool_rounds": 21})[0], 503)
        self.assertEqual(self.config()["max_tool_rounds"], 20)


if __name__ == "__main__":
    unittest.main()
