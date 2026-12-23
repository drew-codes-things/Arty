import ast
import importlib
import importlib.abc
import json
import os
import re
import sys
import tempfile
from functools import cache
from pathlib import Path

STORE, SETTING = "store", "BRAIN_DB"
NOT_SET = "the live database"
TESTS = Path(__file__).resolve().parent
SOURCES = tuple(Path(folder).resolve() for folder in os.environ.get("PYTHONPATH", os.pathsep.join((str(TESTS), str(TESTS.parent)))).split(os.pathsep))
NAMES_A_LIVE_DATABASE = re.compile(r"""\b(?:DB_FILE|BRAIN_DB)["']?\]?\s*[=,][^\n]*?["'](?P<database>/srv/[^"']*)""")
REPOINTS_THE_DATABASE = re.compile(r"\bDB_FILE\s*=(?!=)|setattr\([^\n]*DB_FILE")
STATE_SETTING = re.compile(r'environ\.get\("(?P<setting>\w+)", "/srv/ai/brain/state/')


@cache
def source_of(module: str) -> str:
    return next((path.read_text(encoding="utf-8") for folder in SOURCES if (path := folder / f"{module}.py").exists()), "")


@cache
def imported_by(module: str) -> frozenset[str]:
    nodes = [node for node in ast.walk(ast.parse(source_of(module))) if isinstance(node, (ast.Import, ast.ImportFrom))]
    names = [name for node in nodes for name in ([node.module or ""] if isinstance(node, ast.ImportFrom) else [each.name for each in node.names])]
    return frozenset(name.split(".")[0] for name in names)


def everything_behind(module: str, is_followed=lambda name: True) -> set[str]:
    found, waiting = set(), [module]
    while waiting:
        name = waiting.pop()
        if name not in found and is_followed(name):
            found.add(name)
            waiting += imported_by(name)
    return found


def is_a_test_file(module: str) -> bool:
    return any((folder / f"{module}.py").exists() for folder in SOURCES if folder != TESTS.parent)


def state_settings() -> list[str]:
    sources = [path for path in TESTS.parent.rglob("*.py") if TESTS.name not in path.parts]
    found = {match["setting"] for path in sources for match in STATE_SETTING.finditer(path.read_text(encoding="utf-8"))}
    return sorted(found - {SETTING})


def report_and_stop(report: int, database: str) -> None:
    left_live = [setting for setting in state_settings() if setting not in os.environ]
    os.write(report, json.dumps({"database": database, "live_state": left_live}).encode())
    os._exit(0)


class StopsAtTheStore(importlib.abc.MetaPathFinder):
    def __init__(self, report: int, is_repointed: bool):
        self.report, self.is_repointed = report, is_repointed

    def find_spec(self, name, path=None, target=None):
        if name == STORE and not (self.is_repointed and SETTING in os.environ):
            report_and_stop(self.report, os.environ.get(SETTING, NOT_SET))


def stop_before_opening_a_live_database(report: int) -> None:
    def watch(event: str, arguments: tuple) -> None:
        if event == "sqlite3.connect" and not Path(str(arguments[0]).removeprefix("file:")).is_relative_to(tempfile.gettempdir()):
            report_and_stop(report, str(arguments[0]))
    sys.addaudithook(watch)


def import_and_report(module: str, report: int) -> None:
    test_sources = [source_of(name) for name in everything_behind(module, is_a_test_file)]
    if named := next(filter(None, map(NAMES_A_LIVE_DATABASE.search, test_sources)), None):
        report_and_stop(report, named["database"])
    is_repointed = any(map(REPOINTS_THE_DATABASE.search, test_sources))
    stop_before_opening_a_live_database(report)
    sys.meta_path.insert(0, StopsAtTheStore(report, is_repointed))
    importlib.import_module(module)
    if STORE in sys.modules:
        report_and_stop(report, str(sys.modules[STORE].DB_FILE))
    if STORE in everything_behind(module):
        report_and_stop(report, os.environ.get(SETTING, NOT_SET))


def database_of(module: str) -> dict:
    reading, report = os.pipe()
    child = os.fork()
    if child == 0:
        os.close(reading)
        try:
            import_and_report(module, report)
        finally:
            os._exit(0)
    os.close(report)
    with os.fdopen(reading) as answer:
        found = answer.read()
    os.waitpid(child, 0)
    return json.loads(found) if found else {}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as compiled:
        sys.pycache_prefix, sys.dont_write_bytecode = compiled, False
        print(json.dumps({module: database_of(module) for module in sys.argv[1:]}))
