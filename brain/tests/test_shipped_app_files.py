import ast
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "brain"))
sys.path.append(str(ROOT / "tests"))

import isolated_state  # noqa: E402

isolated_state.isolate()

import test_easy_docker  # noqa: E402

import brain  # noqa: E402
import web_app  # noqa: E402

tearDownModule = isolated_state.clear
SENDERS = {"web_app_file", "send_app_file"}
BUILT_APART_AND_SHIPPED_BY_ITS_OWN_STEP = {"artybox"}
READS_FROM_THE_APPS_FOLDER = re.compile(r'parents\[1\] / "apps"')
DEPLOY = (ROOT / "deploy.sh").read_text(encoding="utf-8")
OWN_APPS_FILES = ("own-apps.json", "home-owned-extra.txt", "own-account-add-on.conf")


def compared_prefix(test: ast.expr) -> str | None:
    found = re.fullmatch(r"segments\[:1\] == \[(\w+)\.PREFIX\]", ast.unparse(test))
    return found[1] if found else None


def sent_modules(branch: ast.If) -> list[str]:
    calls = [node for node in ast.walk(branch) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SENDERS]
    return [ast.unparse(call.args[1]) if len(call.args) > 1 else web_app.__name__ for call in calls]


def app_routes() -> dict[str, object]:
    tree = ast.parse((ROOT / "brain" / "brain.py").read_text(encoding="utf-8"))
    branches = [node for node in ast.walk(tree) if isinstance(node, ast.If) and compared_prefix(node.test)]
    return {getattr(brain, compared_prefix(branch.test)).PREFIX: getattr(brain, name) for branch in branches for name in sent_modules(branch)}


def served_files(served) -> set[str]:
    return {path.relative_to(ROOT).as_posix() for path in served.ROOT.rglob("*")
            if served.find([served.PREFIX, *path.relative_to(served.ROOT).parts]) is not None}


def deployed_files() -> set[str]:
    pack = DEPLOY[DEPLOY.index('tar czf "$bundle"'):DEPLOY.index("\nremote_bundle=")]
    with tempfile.TemporaryDirectory() as folder:
        for name in OWN_APPS_FILES:
            Path(folder, name).touch()
        subprocess.run(["bash", "-euc", f'bundle=$1/bundle.tgz own_apps_folder=$1 PINNED_DESKTOP_KEY=LICENSE artybox_parts=()\n{pack}', "pack", folder],
                       cwd=ROOT, check=True, capture_output=True, text=True)
        with tarfile.open(Path(folder, "bundle.tgz")) as bundle:
            return set(bundle.getnames())


def copied_into_the_image(name: str) -> bool:
    folders = [word for line in test_easy_docker.lines("COPY") for word in line.split()[:-1] if word.endswith("/")]
    return any(name.startswith(folder) for folder in folders)


def offline_files() -> set[str]:
    listed = re.search(r"const SHELL = \[(.*?)\];", (ROOT / "apps/ios/sw.js").read_text(encoding="utf-8"), re.S)[1]
    return {f"apps/ios/{name}" for name in re.findall(r'"([^"]+)"', listed) if name != "./"}


def linked_files(page: str) -> set[str]:
    text = (ROOT / "apps" / page / "index.html").read_text(encoding="utf-8")
    return {f"apps/{page}/{link.removeprefix(f'/{page}/')}" for link in re.findall(r'<(?:link|script)[^>]* (?:href|src)="([^"]+)"', text)}


class EveryRouteThatSendsAnAppFile(unittest.TestCase):
    def test_each_way_to_ship_arty_holds_every_file_it_sends(self):
        routes = app_routes()
        reading = {path.stem for path in (ROOT / "brain").glob("*.py") if READS_FROM_THE_APPS_FOLDER.search(path.read_text(encoding="utf-8"))}
        self.assertEqual({served.__name__ for served in routes.values()}, reading)
        in_the_repository = {prefix: served for prefix, served in routes.items() if prefix not in BUILT_APART_AND_SHIPPED_BY_ITS_OWN_STEP}
        put_in_place = re.search(r"^for page in (.+); do$", DEPLOY, re.M)[1].split()
        self.assertEqual(sorted(in_the_repository), sorted(put_in_place))
        installed, deployed = test_easy_docker.installer_files(), deployed_files()
        for prefix, served in in_the_repository.items():
            files = served_files(served)
            asked_for = linked_files(prefix) | (offline_files() if served is web_app else set())
            self.assertEqual((asked_for | {f"apps/{prefix}/index.html"}) - files, set())
            in_the_image = {name for name in files if test_easy_docker.is_sent(name) and copied_into_the_image(name)}
            for way, shipped in (("deploy.sh", deployed), ("the installer", installed), ("the image", in_the_image)):
                with self.subTest(route=prefix, way=way):
                    self.assertEqual(files - shipped, set())


if __name__ == "__main__":
    unittest.main()
