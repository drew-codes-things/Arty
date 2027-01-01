import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1] / "deploy.sh"
LIVE_FOLDER = "/srv/ai/brain"
SETTINGS_BLOCK = re.compile(r"^cd /root && rm -rf deploy .*?\n(.*?)^mkdir -p /srv/ai/brain/state$", re.MULTILINE | re.DOTALL)
BIG = "hf.co/owner/big-a3b-gguf:iq4_xs"
MAIN = "hf.co/owner/main-27b-gguf:q2_k_xl"
SPARE = "hf.co/owner/spare-27b-gguf:iq2_s"
PC_ONLY = "pc-dual:latest"
SHIPPED = {
    "model": MAIN,
    "allow_toolless_models": False,
    "arty_models": [MAIN, BIG],
    "max_tool_rounds": 8,
    "new_setting": {"on": True},
    "model_labels": {MAIN: "Main 27B", BIG: "Big 35B"},
    "model_aliases": {MAIN: ["27b"], BIG: ["35b"]},
    "model_windows": {"num_ctx": {MAIN: 32768, BIG: 24576}},
    "manual_rpc_models": ["qwen3-dual-gpu:latest"],
    "side_jobs": {"every_minutes": 30},
}
LIVE = {
    "model": BIG,
    "allow_toolless_models": True,
    "arty_models": [MAIN, BIG, SPARE],
    "max_tool_rounds": 5,
    "model_labels": {MAIN: "Main 27B (live)", SPARE: "Spare 27B"},
    "model_aliases": {SPARE: ["27b", "spare"]},
    "model_windows": {"num_ctx": {MAIN: 16384, SPARE: 16384}},
    "manual_rpc_models": ["qwen3-dual-gpu:latest", PC_ONLY],
    "side_jobs": {"skip": ["remote/*", PC_ONLY], "every_minutes": 10},
    "jobs": {"trainer_url": "http://trainer.example:8790"},
}
HOME_OWNED_WHOLE = ("model", "allow_toolless_models", "arty_models", "manual_rpc_models")


TOOLS_BESIDES_JQ = ("install", "cp", "mv", "grep", "paste")
EXTRA_HOME_OWNED = "home-owned-extra.txt"
UTF8_LOCALE = "en_US.UTF-8"


def run_settings_block(folder: Path, live, shipped: dict, without_jq: bool = False,
                       extra_home_owned: str = "", locale: str = "", changed=str) -> tuple[Path, subprocess.CompletedProcess]:
    (folder / "live").mkdir(exist_ok=True)
    (folder / "deploy" / "brain").mkdir(parents=True)
    if live is not None:
        (folder / "live" / "brain.json").write_text(live if isinstance(live, str) else json.dumps(live))
    (folder / "deploy" / "brain" / "brain.json").write_text(json.dumps(shipped))
    (folder / "deploy" / EXTRA_HOME_OWNED).write_text(extra_home_owned)
    (folder / "deploy" / "bin").mkdir()
    shutil.copy(DEPLOY.parent / "bin" / "arty-settings-file", folder / "deploy" / "bin")
    block = SETTINGS_BLOCK.search(DEPLOY.read_text()).group(1)
    block = "\n".join(line for line in block.splitlines() if "own-apps.json" not in line)
    script = changed(block.replace(LIVE_FOLDER, str(folder / "live")))
    environment = None
    if without_jq:
        tools = folder / "bin"
        tools.mkdir()
        for name in TOOLS_BESIDES_JQ:
            (tools / name).symlink_to(shutil.which(name))
        environment = {"PATH": str(tools)}
    if locale:
        environment = {**os.environ, "LC_ALL": locale}
    done = subprocess.run([shutil.which("bash"), "-euo", "pipefail", "-c", script], cwd=folder, capture_output=True,
                          text=True, env=environment)
    return folder / "live" / "brain.json", done


@unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq and bash")
class LiveSettingsSurviveADeploy(unittest.TestCase):
    def run_block(self, live, shipped: dict, without_jq: bool = False,
                  extra_home_owned: str = "", locale: str = "") -> tuple[Path, subprocess.CompletedProcess]:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        return run_settings_block(folder, live, shipped, without_jq, extra_home_owned, locale)

    def deployed(self, live, shipped: dict, extra_home_owned: str = "") -> dict:
        installed, done = self.run_block(live, shipped, extra_home_owned=extra_home_owned)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.output = done.stdout
        return json.loads(installed.read_text())

    def test_live_labels_are_kept_over_the_shipped_ones(self):
        live = {"model": BIG, "model_labels": {BIG: "Live name", "side:35b": "Side name"}}
        shipped = {"model": "qwen3:14b", "model_labels": {BIG: "Shipped name", "other:9b": "Other"}}
        result = self.deployed(live, shipped)
        self.assertEqual(result["model"], BIG)
        self.assertEqual(result["model_labels"], {BIG: "Live name", "side:35b": "Side name", "other:9b": "Other"})

    def test_a_live_file_without_labels_takes_the_shipped_ones(self):
        result = self.deployed({"model": BIG}, {"model": "qwen3:14b", "model_labels": {BIG: "Shipped name"}})
        self.assertEqual(result["model_labels"], {BIG: "Shipped name"})

    def test_settings_only_the_live_file_has_are_kept(self):
        result = self.deployed(LIVE, SHIPPED)
        self.assertEqual(result["jobs"], {"trainer_url": "http://trainer.example:8790"})
        self.assertEqual(result["side_jobs"]["skip"], LIVE["side_jobs"]["skip"])
        self.assertEqual(result["model_windows"], {"num_ctx": {MAIN: 16384, BIG: 24576, SPARE: 16384}})
        self.assertEqual(result["model_labels"], {MAIN: "Main 27B (live)", BIG: "Big 35B", SPARE: "Spare 27B"})
        self.assertEqual(result["model_aliases"], {MAIN: ["27b"], BIG: ["35b"], SPARE: ["27b", "spare"]})

    def test_home_owned_settings_keep_the_live_value(self):
        result = self.deployed(LIVE, SHIPPED)
        self.assertEqual({key: result[key] for key in HOME_OWNED_WHOLE}, {key: LIVE[key] for key in HOME_OWNED_WHOLE})

    def test_website_grading_stays_as_the_owner_switched_it(self):
        for live, shipped in ((True, False), (False, True)):
            with self.subTest(live=live):
                result = self.deployed({"model": BIG, "site_grading": {"enabled": live, "old": 1}},
                                       {"model": BIG, "site_grading": {"enabled": shipped, "new": 2}})
                self.assertEqual((result["site_grading"]["enabled"], result["site_grading"]["new"]), (live, 2))
        self.assertEqual(self.deployed({"model": BIG}, {"model": BIG, "site_grading": {"enabled": False}})["site_grading"], {"enabled": False})
        self.assertNotIn("site_grading", self.deployed({"model": BIG}, {"model": BIG}))

    def test_the_address_of_the_owners_pc_is_kept(self):
        shipped = {**SHIPPED, "wake_pc": {"name": "your PC", "mac": "", "broadcast": "255.255.255.255"}}
        pc = {"name": "my PC", "mac": "02:00:00:00:00:01"}
        path, done = self.run_block({**LIVE, "wake_pc": pc}, shipped)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(path.read_text())["wake_pc"], {**pc, "broadcast": "255.255.255.255"})

    def test_the_home_devices_ticked_in_the_app_stay_ticked(self):
        shipped = json.loads((DEPLOY.parent / "brain" / "brain.json").read_text())
        for ticked in ({"light.desk": "allowed", "lock.front": "risky"}, {}):
            with self.subTest(ticked=ticked):
                self.assertEqual(self.deployed({"model": BIG, "home_devices": ticked}, shipped)["home_devices"], ticked)

    def test_every_other_setting_both_files_have_takes_the_shipped_value(self):
        result = self.deployed(LIVE, SHIPPED)
        self.assertEqual((result["max_tool_rounds"], result["side_jobs"]["every_minutes"]), (8, 30))
        self.assertEqual(result["new_setting"], {"on": True})

    def test_the_merge_is_the_shipped_file_with_the_live_values_on_top(self):
        expected = {**SHIPPED, **{key: LIVE[key] for key in HOME_OWNED_WHOLE}, "jobs": LIVE["jobs"],
                    "model_labels": {**SHIPPED["model_labels"], **LIVE["model_labels"]},
                    "model_aliases": {**SHIPPED["model_aliases"], **LIVE["model_aliases"]},
                    "model_windows": {"num_ctx": {**SHIPPED["model_windows"]["num_ctx"], **LIVE["model_windows"]["num_ctx"]}},
                    "side_jobs": {**SHIPPED["side_jobs"], "skip": LIVE["side_jobs"]["skip"]}}
        self.assertEqual(self.deployed(LIVE, SHIPPED), expected)

    def test_every_setting_that_picks_a_model_keeps_the_live_pick(self):
        picked = "bonsai-27b:q2"
        live = {"model": picked, "coding_model": picked, "vision_model": picked, "audio_model": "voice:1b",
                "helper_models": ["looker:7b", "live-helper"], "solo_models": ["plain:9b"], "model_strengths": {picked: "fast"},
                "model_windows": {"num_ctx": {MAIN: 16384, picked: 65536}},
                "agent_options": {"num_predict": 4096, "models": {MAIN: {"temperature": 0.2}, picked: {"temperature": 0.7}}},
                "unrestricted_models": ["live-pattern*"]}
        shipped = {"model": MAIN, "coding_model": MAIN, "vision_model": MAIN, "audio_model": "",
                   "helper_models": ["looker:7b"], "solo_models": [], "model_strengths": {BIG: "big"},
                   "model_windows": {"enabled": True, "num_ctx": {MAIN: 32768, BIG: 24576}},
                   "agent_options": {"num_predict": 8192, "models": {MAIN: {"temperature": 1.0}, BIG: {"temperature": 0.3}}},
                   "unrestricted_models": ["*-abl"]}
        result = self.deployed(live, shipped)
        kept = {key: result[key] for key in ("model", "coding_model", "vision_model", "audio_model", "helper_models",
                                             "solo_models")}
        self.assertEqual(kept, {key: live[key] for key in kept})
        self.assertEqual(result["model_strengths"], {BIG: "big", picked: "fast"})
        self.assertEqual(result["model_windows"], {"enabled": True, "num_ctx": {MAIN: 16384, BIG: 24576, picked: 65536}})
        self.assertEqual(result["agent_options"], {"num_predict": 8192, "models": {MAIN: {"temperature": 0.2},
                                                                                  BIG: {"temperature": 0.3},
                                                                                  picked: {"temperature": 0.7}}})
        self.assertEqual(result["unrestricted_models"], ["*-abl"])

    def test_the_live_exact_name_words_keep_their_extras_and_gain_every_shipped_word(self):
        shipped = SHIPPED | {"exact_name_words": ["unfiltered", "freeform", "unruled"]}
        for live_words, expected in ((["unfiltered", "zesty", "mellow"], ["unfiltered", "zesty", "mellow", "freeform", "unruled"]),
                                     (["zesty"], ["zesty", "unfiltered", "freeform", "unruled"]),
                                     ([], shipped["exact_name_words"]),
                                     ("unfiltered,zesty", shipped["exact_name_words"]),
                                     (5, shipped["exact_name_words"]),
                                     (None, shipped["exact_name_words"])):
            with self.subTest(live_words=live_words):
                self.assertEqual(self.deployed(LIVE | {"exact_name_words": live_words}, shipped)["exact_name_words"], expected)
        self.assertEqual(self.deployed(LIVE, shipped)["exact_name_words"], shipped["exact_name_words"])
        self.assertEqual(self.deployed(LIVE | {"exact_name_words": ["zesty"]}, SHIPPED)["exact_name_words"], ["zesty"])

    def test_a_live_setting_of_another_shape_never_stops_the_merge(self):
        live = {"model": BIG, "model_windows": "off", "side_jobs": [1], "agent_options": {"models": "none"}}
        result = self.deployed(live, SHIPPED | {"agent_options": {"models": {BIG: {"temperature": 0.3}}}},
                               extra_home_owned=".side_jobs.models\n")
        self.assertEqual(result["model"], BIG)

    def test_paths_listed_next_to_the_deploy_are_home_owned_too(self):
        live = {"model": BIG, "side_jobs": {"models": [SPARE], "every_minutes": 10, "roles": {"code": [SPARE]}}}
        shipped = SHIPPED | {"side_jobs": {"models": [MAIN], "every_minutes": 30, "roles": {"code": [BIG], "look": [MAIN]}}}
        result = self.deployed(live, shipped, extra_home_owned=".side_jobs.models\n.side_jobs.roles\n")
        self.assertEqual(result["side_jobs"], {"models": [SPARE], "every_minutes": 30,
                                               "roles": {"code": [SPARE], "look": [MAIN]}})
        self.assertIn("the add-on keeps these live values too: .side_jobs.models .side_jobs.roles", self.output)
        self.assertEqual(self.deployed(live, shipped)["side_jobs"]["models"], [MAIN])
        self.assertNotIn("the add-on keeps", self.output)

    def test_an_extra_path_may_only_keep_a_model_setting(self):
        for listed in (".unrestricted_models\n", ".unrestricted_approvals\n", ".hidden_tools\n", ".tools\n",
                       ".tools.approval.always\n", ".side_jobs.models\n.allow_toolless_models\n", ".api_key\n",
                       ".side_jobs.every_minutes\n", ".side_jobs\n", ".1models\n"):
            with self.subTest(listed=listed):
                installed, done = self.run_block(LIVE, SHIPPED, extra_home_owned=listed)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("deploy stopped before installing anything", done.stderr)
                self.assertEqual(json.loads(installed.read_text()), LIVE)

    def test_a_listed_path_that_is_not_a_plain_setting_path_stops_the_deploy(self):
        for listed in (".a | del(.model)\n", "model\n", ".a.b\n.x[0]\n", ".a;rm\n"):
            with self.subTest(listed=listed):
                installed, done = self.run_block(LIVE, SHIPPED, extra_home_owned=listed)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("deploy stopped before installing anything", done.stderr)
                self.assertEqual(json.loads(installed.read_text()), LIVE)

    def test_a_nul_byte_or_an_accented_letter_stops_the_deploy_at_the_path_check(self):
        for listed, locale in ((".side_jobs.models\x00.tools\n", ""), (".side_jobs.models\x00.tools\n", UTF8_LOCALE),
                               (".r\u00e9seau.models\n", UTF8_LOCALE)):
            with self.subTest(listed=listed, locale=locale):
                installed, done = self.run_block(LIVE, SHIPPED, extra_home_owned=listed, locale=locale)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("is not a setting path", done.stderr)
                self.assertEqual(json.loads(installed.read_text()), LIVE)

    def test_the_public_list_names_no_add_on_setting(self):
        listed = re.search(r'^home_owned="(.*)"$', DEPLOY.read_text(), re.MULTILINE).group(1)
        self.assertNotIn("side_jobs", listed)
        self.assertTrue(all(re.fullmatch(r"\.[a-z_]+(\.[a-z_]+)?", path) for path in listed.split(", ")), listed)

    def test_without_a_live_file_the_shipped_one_is_installed(self):
        self.assertEqual(self.deployed(None, SHIPPED), SHIPPED)

    def test_a_live_file_that_does_not_parse_stops_the_deploy_and_stays_as_it_is(self):
        for live in ("not json", "[1, 2]", "", "null", '{"model": "big", "jobs": {"trainer_url": "http://x"',
                     '{"model": "big", "arty_models": ["main", "big", "priv"],}'):
            with self.subTest(live=live):
                installed, done = self.run_block(live, SHIPPED)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("deploy stopped before installing anything", done.stderr)
                self.assertEqual(installed.read_text(), live)

    def test_a_deploy_stops_while_another_program_changes_the_settings(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "live").mkdir()
        handle = os.open(folder / "live", os.O_RDONLY)
        self.addCleanup(os.close, handle)
        fcntl.flock(handle, fcntl.LOCK_EX)
        installed, done = run_settings_block(folder, LIVE, SHIPPED, changed=lambda script: script.replace("flock -w 20", "flock -w 1"))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("another program is changing", done.stderr)
        self.assertEqual(json.loads(installed.read_text()), LIVE)

    def test_nobody_else_changes_the_settings_until_the_deploy_has_written_them(self):
        def with_looks(script):
            look = "if flock -n \"$PWD/live\" true; then echo open; else echo held; fi"
            read = 'settings_file read "$live_settings" > "$live_copy"'
            written = re.search(r"^install -m 644 deploy/brain/\* .*$", script, re.MULTILINE).group(0)
            self.assertEqual((script.count(read), script.count(written)), (1, 1))
            return script.replace(read, f"{look}; {read}").replace(written, f"{written}\n{look}") + f"\n{look}"
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        _, done = run_settings_block(folder, LIVE, SHIPPED, changed=with_looks)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([line for line in done.stdout.splitlines() if line in ("open", "held")], ["held", "held", "open"])

    def test_without_jq_the_deploy_stops(self):
        for live in (LIVE, None):
            with self.subTest(live=bool(live)):
                installed, done = self.run_block(live, SHIPPED, without_jq=True)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("jq is needed", done.stderr)
                self.assertEqual(installed.exists() and json.loads(installed.read_text()), bool(live) and LIVE)

    def test_the_live_file_is_kept_as_it_was_before_the_deploy(self):
        installed, done = self.run_block(LIVE, SHIPPED)
        self.assertEqual(done.returncode, 0, done.stderr)
        backup = installed.with_name("brain.json.before-deploy")
        self.assertEqual(json.loads(backup.read_text()), LIVE)

    def test_live_values_taken_back_to_the_repo_value_are_listed(self):
        live = {**LIVE, "tools": {"approval": {"always": ["a", "b", "live-only"]}}, "helper_models": ["h", "live-helper"]}
        shipped = {**SHIPPED, "tools": {"approval": {"always": ["a", "b"]}}, "helper_models": ["h"]}
        self.deployed(live, shipped)
        listed = sorted(line.strip() for line in self.output.splitlines()[1:])
        self.assertTrue(self.output.startswith("brain.json: these live values now take the repo value"), self.output)
        self.assertEqual(listed, ["max_tool_rounds: 5 -> 8",
                                  "side_jobs.every_minutes: 10 -> 30",
                                  'tools.approval.always: ["a","b","live-only"] -> ["a","b"]'])

    def test_nothing_is_listed_when_no_live_value_changes(self):
        self.deployed({"model": BIG, "jobs": {"trainer_url": "http://x"}}, SHIPPED)
        self.assertEqual(self.output, "")


if __name__ == "__main__":
    unittest.main()
