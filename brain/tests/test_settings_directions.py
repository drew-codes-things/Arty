import dataclasses
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from online_fakes import CHAT, KEY as SERVICE_KEY, NAME, PROVIDER, provider_settings  # noqa: E402
from settings_fakes import FREE, INSTALLED, KEY, MAIN, SEER, SettingsCase, model  # noqa: E402

import models  # noqa: E402
import online_models  # noqa: E402
import remote_tools  # noqa: E402
import settings_catalogue as catalogue  # noqa: E402

FREE_SEER, OTHER_SEER = "eyes-abl:9b", "eyes:9b"
TOOL = "workspace__calendar_add"
KEPT_HOME, SENT_ONLINE, SIZED = "never send anything about chess online", "chess can go online", "coding goes to the big model"
ADDRESS = "https://api.example.com/v1"
OTHER_KEY, SECRET = "another-made-up-key-88", "made-up-team-secret"


@dataclasses.dataclass(frozen=True)
class Rule:
    strict: object
    loose: object
    config: dict = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class NoRule:
    one: object
    other: object
    config: dict = dataclasses.field(default_factory=dict)


ALL_MODELS = {"arty_models": []}
UNRULED_PICKS = {**ALL_MODELS, "coding_model": FREE, "vision_model": FREE_SEER}
CASES = {
    "model": Rule(MAIN, FREE, ALL_MODELS),
    "arty_models": Rule([MAIN, SEER], [MAIN, SEER, FREE]),
    "one_model": Rule(True, False, UNRULED_PICKS),
    "coding_model": Rule(MAIN, FREE, ALL_MODELS),
    "route_coding_chats": Rule(False, True, UNRULED_PICKS),
    "vision_model": Rule(SEER, FREE_SEER, ALL_MODELS),
    "route_picture_chats": Rule(False, True, UNRULED_PICKS),
    "audio_model": Rule(OTHER_SEER, FREE_SEER, ALL_MODELS),
    "manual_rpc_models": NoRule([], [SEER]),
    "model_labels": NoRule({MAIN: "Home"}, {MAIN: "House", SEER: "Looker"}),
    "model_windows.enabled": NoRule(True, False),
    "model_windows.num_ctx": NoRule({MAIN: 8192}, {MAIN: 4096}),
    "agent_options.models": NoRule({MAIN: {"temperature": 1}}, {MAIN: {"temperature": 0.5}}),
    "options.num_ctx": NoRule(8192, 4096),
    "vram_budget_mb": NoRule(8000, 9000),
    "approval.always": Rule([*catalogue.ALWAYS_ASK_TOOLS, TOOL], [*catalogue.ALWAYS_ASK_TOOLS]),
    "approval.domains": Rule(["shop.example", "bank.example"], ["shop.example"]),
    "approval.commit_words": Rule([*catalogue.COMMIT_WORDS, "launch"], [*catalogue.COMMIT_WORDS]),
    "approval.money_words": Rule([*catalogue.MONEY_WORDS, "tip"], [*catalogue.MONEY_WORDS]),
    "hidden_tools": Rule([TOOL, "homelab__*"], ["homelab__*"]),
    "remote_tools": Rule([remote_tools.SEARCH], list(remote_tools.ALLOWED)),
    "undo_window": Rule(60, 5),
    "max_tool_rounds": NoRule(12, 20),
    "background.max_rounds": NoRule(30, 40),
    "background.snapshot_before_desktop_work": Rule(True, False),
    "split_reader.enabled": Rule(True, False),
    "browse_by_sight": Rule(False, True),
    "unrestricted_models": Rule(["*-abl"], ["*-abl", "*-free"]),
    "request_router.enabled": Rule(False, True, {"request_router": {"enabled": False, "rules": [SENT_ONLINE]}}),
    "request_router.rules": Rule([KEPT_HOME, SIZED], [SIZED]),
    "providers": Rule({PROVIDER: {"monthly_cap": 5}}, {PROVIDER: {"monthly_cap": 9}}),
    "auto_model": Rule("", NAME),
    "takeover_model": Rule("", NAME),
    "home_devices": Rule({"lock.front": "allowed"}, {"lock.front": "may change"}),
}
ASKS_BOTH_WAYS = {"solo_models": ([], [FREE]), "helper_models": ([], [FREE]), "approval.only_named_apps_approve": (False, True)}
ONLY_EVER_ON = {"unrestricted_approvals"}


class Directions(SettingsCase):
    def setUp(self):
        super().setUp()
        both = {"vision": True, "audio": True}
        installed = [*INSTALLED, model(FREE_SEER, **both), model(OTHER_SEER, **both)]
        self.patch(models, "engine_models", lambda refresh=False: installed)
        self.start = self.config()

    def begin(self, name, value, config):
        self.write_config({**self.start, **config})
        self.group = catalogue.SETTINGS[name].group
        if self.group == catalogue.CONNECTIONS_GROUP:
            online_models.save_choices({"auto_model": "", "takeover_model": ""})
            online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, monthly_cap=5))
        status, answer = self.save_agreed(self.group, {name: self.sent(name, value)})
        self.assertEqual(status, 200, answer.get("error"))

    def sent(self, name, value):
        if name != "providers":
            return value
        return {item: {**shown, **value[item]} for item, shown in self.value(name, self.group).items()}

    def change(self, name, value, asks):
        value = self.sent(name, value)
        before = self.value(name, self.group)
        self.assertNotEqual(value, before)
        self.assert_asks(asks, *self.save(self.group, {name: value}), name)
        if asks:
            self.assertEqual(self.value(name, self.group), before)
            self.assertEqual(self.save_agreed(self.group, {name: value})[0], 200)

    def undo_the_last(self, name, asks):
        last = next(version for version in self.versions() if name in [change["setting"] for change in version["changes"]])
        path = f"/versions/{last['id']}"
        plan = self.ask("POST", f"{path}/check", {})[1]
        self.assert_asks(asks, *self.ask("POST", f"{path}/undo", {"revision": plan["revision"], "via": "iphone"}), name)

    def assert_asks(self, asks, status, answer, name):
        found = (status, answer.get("type"), [ask["setting"] for ask in answer.get("asks", [])])
        self.assertEqual(found, (409, "needs_yes", [name]) if asks else (200, None, []), answer.get("error"))

    def test_every_setting_says_which_direction_is_stricter_and_is_in_this_table(self):
        self.assertEqual({*CASES, *ASKS_BOTH_WAYS, *ONLY_EVER_ON}, set(catalogue.SETTINGS))
        self.assertEqual([name for name, setting in catalogue.SETTINGS.items() if setting.stricter not in catalogue.LOOSENS], [])
        without_a_rule = {name for name, setting in catalogue.SETTINGS.items() if setting.stricter == catalogue.NO_RULE}
        self.assertEqual(without_a_rule, {name for name, case in CASES.items() if isinstance(case, NoRule)})

    def test_loosening_asks_and_tightening_does_not_also_when_undone(self):
        for name, case in CASES.items():
            if isinstance(case, NoRule):
                continue
            with self.subTest(name, undone="tightening"):
                self.begin(name, case.loose, case.config)
                self.change(name, case.strict, asks=False)
                self.undo_the_last(name, asks=True)
            with self.subTest(name, undone="loosening"):
                self.begin(name, case.strict, case.config)
                self.change(name, case.loose, asks=True)
                self.undo_the_last(name, asks=False)

    def test_a_setting_without_a_rule_asks_in_neither_direction(self):
        for name, case in CASES.items():
            if isinstance(case, Rule):
                continue
            for first, second in ((case.one, case.other), (case.other, case.one)):
                with self.subTest(name, to=second):
                    self.begin(name, first, case.config)
                    self.change(name, second, asks=False)
                    self.undo_the_last(name, asks=False)

    def test_moving_a_model_without_safety_rules_between_lists_asks_both_ways(self):
        for name, (first, second) in ASKS_BOTH_WAYS.items():
            for start, end in ((first, second), (second, first)):
                with self.subTest(name, to=end):
                    self.begin(name, start, {})
                    self.change(name, end, asks=True)
                    self.undo_the_last(name, asks=True)

    def test_a_setting_that_does_not_know_its_direction_asks_for_every_change(self):
        unknown = dataclasses.replace(catalogue.SETTINGS["max_tool_rounds"], stricter=None)
        self.enterContext(unittest.mock.patch.dict(catalogue.SETTINGS, {"max_tool_rounds": unknown}))
        for rounds in (11, 13):
            self.assert_asks(True, *self.save("rules", {"max_tool_rounds": rounds}), "max_tool_rounds")

    def test_the_approvals_of_unruled_models_can_only_be_on(self):
        self.write_config({**self.start, "unrestricted_approvals": False})
        self.assertEqual(self.save("rules", {"unrestricted_approvals": True})[0], 200)
        status, answer = self.look_at_the_undo()
        self.assertEqual((status, list(answer["problems"])), (400, ["unrestricted_approvals"]))
        status, answer = self.save("rules", {"unrestricted_approvals": False}, owner_key=KEY)
        self.assertEqual((status, list(answer["problems"])), (400, ["unrestricted_approvals"]))
        self.assertIs(self.config()["unrestricted_approvals"], True)

    def look_at_the_undo(self):
        return self.ask("POST", f"/versions/{self.versions()[0]['id']}/check", {})

    def test_replacing_or_resetting_a_list_that_protects_asks(self):
        fixed = [*catalogue.COMMIT_WORDS]
        self.write_config({**self.start, "approval": {**self.start["approval"], "commit_words": [*fixed, "launch"]}, "hidden_tools": [TOOL]})
        for name, value in (("approval.commit_words", [*fixed, "start"]), ("hidden_tools", ["homelab__*"]), ("hidden_tools", None)):
            with self.subTest(name, to=value):
                self.assert_asks(True, *self.save("rules", {name: value}), name)

    def test_a_new_order_of_rules_that_may_send_online_asks(self):
        self.save_agreed("rules", {"request_router.rules": [SIZED, SENT_ONLINE]})
        self.assert_asks(True, *self.save("rules", {"request_router.rules": [SENT_ONLINE, SIZED]}), "request_router.rules")

    def test_a_connection_that_moves_or_can_cost_more_asks(self):
        prices = {"input_price": 2, "output_price": 2}
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, monthly_cap=5, **prices))
        online_models.save_choices({"auto_model": NAME})
        self.group = "connections"
        shown = self.value("providers", self.group)[PROVIDER]
        cheaper = [{**shown["models"][0], "output_price": 1}]
        for changes in ({"address": "https://other.example.com/v1", "key": SERVICE_KEY}, {"address": f"{ADDRESS}/other"},
                        {"monthly_cap": None}, {"models": cheaper}):
            with self.subTest(changes=list(changes)):
                self.assert_asks(True, *self.save(self.group, {"providers": {PROVIDER: {**shown, **changes}}}), "providers")
        for changes in ({"name": "Renamed"}, {"timeout_seconds": 9}, {"monthly_cap": 4}):
            with self.subTest(changes=list(changes)):
                self.assert_asks(False, *self.save(self.group, {"providers": {PROVIDER: {**shown, **changes}}}), "providers")

    def test_another_key_or_other_extra_headers_ask_and_the_same_ones_do_not(self):
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, headers={"X-Team": SECRET}))
        self.group = "connections"
        shown = self.value("providers", self.group)[PROVIDER]
        for changes, told in (({"key": OTHER_KEY}, "another key"), ({"headers": {"X-Team": OTHER_KEY}}, "other extra headers"),
                              ({"headers": {}}, "other extra headers"), ({"key": OTHER_KEY, "name": "Renamed"}, "another key")):
            with self.subTest(changes=list(changes)):
                values = {"providers": {PROVIDER: {**shown, **changes}}}
                status, answer = self.save(self.group, values)
                self.assert_asks(True, status, answer, "providers")
                self.assertIn(told, answer["asks"][0]["sentence"])
                self.assertNotIn(OTHER_KEY, str(answer))
                kept = online_models.find(NAME)
                self.assertEqual((kept.key, kept.headers), (SERVICE_KEY, {"X-Team": SECRET}))
                self.assertEqual(self.save(self.group, values, agreed=[answer["asks"][0]["sentence"]])[1].get("type"), "needs_key")
        for changes in ({"key": SERVICE_KEY, "name": "Renamed"}, {"headers": {"X-Team": SECRET}, "timeout_seconds": 9}):
            with self.subTest(changes=list(changes)):
                self.assert_asks(False, *self.save(self.group, {"providers": {PROVIDER: {**shown, **changes}}}), "providers")
        self.assertEqual(self.save_agreed(self.group, {"providers": {PROVIDER: {**shown, "key": OTHER_KEY}}})[0], 200)
        self.assertEqual(online_models.find(NAME).key, OTHER_KEY)

    def test_a_model_without_a_price_that_gets_a_price_of_nothing_asks_under_a_limit(self):
        self.group = "connections"
        for cap, earlier, now, asks in ((5, (None, None), (0, 0), True), (5, (2, None), (2, 0), True), (5, (None, None), (2, 2), False),
                                        (None, (None, None), (0, 0), False), (5, (0, 0), (0, 0), False)):
            with self.subTest(cap=cap, earlier=earlier, now=now):
                online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, monthly_cap=cap, input_price=earlier[0], output_price=earlier[1]))
                shown = self.value("providers", self.group)[PROVIDER]
                priced = [{**shown["models"][0], "input_price": now[0], "output_price": now[1]}]
                status, answer = self.save(self.group, {"providers": {PROVIDER: {**shown, "models": priced}}})
                self.assert_asks(asks, status, answer, "providers")
                self.assertEqual("has a price of 0" in str(answer.get("asks")), asks)

    def test_a_model_added_with_a_price_of_nothing_asks_under_a_limit(self):
        self.group = "connections"
        other = {"model": "vendor/other", "label": None}
        for cap, price, asks in ((5, 0, True), (5, 2, False), (None, 0, False)):
            with self.subTest(cap=cap, price=price):
                online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, monthly_cap=cap, input_price=2, output_price=2))
                shown = self.value("providers", self.group)[PROVIDER]
                added = [*shown["models"], {**other, "input_price": price, "output_price": price}]
                status, answer = self.save(self.group, {"providers": {PROVIDER: {**shown, "models": added}}})
                self.assert_asks(asks, status, answer, "providers")
                self.assertIn("vendor/other" if asks else "", str(answer.get("asks")))

    def route_to(self, big_model, **router):
        self.group = "rules"
        self.write_config({**self.start, "one_model": False,
                           "request_router": {"enabled": True, "rules": [], "big_model": big_model, **router}})

    def test_rules_that_can_pick_a_big_model_without_safety_rules_ask(self):
        for big_model, asks in ((FREE, True), (SEER, False)):
            with self.subTest(big_model, change="rule added"):
                self.route_to(big_model)
                self.assert_asks(asks, *self.save(self.group, {"request_router.rules": [SIZED]}), "request_router.rules")
            with self.subTest(big_model, change="switched on"):
                self.route_to(big_model, enabled=False, rules=[SIZED])
                self.assert_asks(asks, *self.save(self.group, {"request_router.enabled": True}), "request_router.enabled")

    def test_a_rule_that_cannot_pick_the_unruled_big_model_does_not_ask(self):
        self.route_to(FREE)
        self.assert_asks(False, *self.save(self.group, {"request_router.rules": ["coding goes to the small model"]}), "request_router.rules")

    def test_letting_go_of_the_one_model_asks_when_rules_can_pick_an_unruled_one(self):
        for enabled, asks in ((True, True), (False, False)):
            with self.subTest(enabled=enabled):
                self.write_config({**self.start, "one_model": True, "request_router": {"enabled": enabled, "rules": [SIZED], "big_model": FREE}})
                self.assert_asks(asks, *self.save("models", {"one_model": False}), "one_model")


if __name__ == "__main__":
    unittest.main()
