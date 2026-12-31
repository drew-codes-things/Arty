import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("brain", "voice/assistant", "mcp", "arty-pc", "chat-bots/telegram", "chat-bots/discord", "chat-bots/whatsapp",
           "apps/desktop/server", "install")
READERS_OF_THE_VOICE = ("tests/voice_scores.py",)


def targets_of(node: ast.AST) -> list[str]:
    return [part.id for part in ast.walk(node) if isinstance(part, ast.Name)]


def names_made_by(statements: list[ast.stmt]) -> set[str]:
    names = set()
    for statement in statements:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(statement.name)
        elif isinstance(statement, (ast.Import, ast.ImportFrom)):
            names.update((alias.asname or alias.name).split(".")[0] for alias in statement.names)
        elif isinstance(statement, ast.Assign):
            names.update(name for target in statement.targets for name in targets_of(target))
        elif isinstance(statement, (ast.AnnAssign, ast.AugAssign, ast.TypeAlias)):
            names.update(targets_of(statement.name if isinstance(statement, ast.TypeAlias) else statement.target))
        elif isinstance(statement, (ast.For, ast.While, ast.If, ast.With, ast.Try)):
            names.update(targets_of(statement.target) if isinstance(statement, ast.For) else ())
            handlers = [line for handler in getattr(statement, "handlers", []) for line in handler.body]
            names.update(names_made_by([*statement.body, *getattr(statement, "orelse", []), *handlers, *getattr(statement, "finalbody", [])]))
    return names


def missing_names(reader: Path, folder: Path) -> list[str]:
    missing = []
    for node in ast.walk(ast.parse(reader.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.ImportFrom) or node.level or not node.module:
            continue
        source = folder / f"{node.module}.py"
        if not source.is_file():
            continue
        made = names_made_by(ast.parse(source.read_text(encoding="utf-8")).body)
        missing += [f"{reader.relative_to(ROOT)}:{node.lineno} {node.module}.{alias.name}" for alias in node.names
                    if alias.name != "*" and alias.name not in made and "__getattr__" not in made]
    return missing


class NamesBetweenFiles(unittest.TestCase):
    def test_every_name_a_file_takes_from_its_neighbour_is_there(self):
        for folder in FOLDERS:
            readers = sorted((ROOT / folder).glob("*.py"))
            self.assertTrue(readers, folder)
            for reader in readers:
                with self.subTest(reader=str(reader.relative_to(ROOT))):
                    self.assertEqual(missing_names(reader, ROOT / folder), [])

    def test_the_voice_measurements_find_what_they_take(self):
        for reader in READERS_OF_THE_VOICE:
            with self.subTest(reader=reader):
                self.assertEqual(missing_names(ROOT / reader, ROOT / "voice/assistant"), [])


if __name__ == "__main__":
    unittest.main()
