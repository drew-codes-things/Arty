import os
import shutil
import sys
import tempfile
from pathlib import Path

FOLDER = Path(tempfile.mkdtemp(prefix="arty-test-state-"))
PATHS = {"RECALL_LEFT_OUT_FILE": FOLDER / "left-out-of-recall.json", "RECALL_KEY_FILE": FOLDER / "secrets" / "recall-left-out.key",
         "LEARNED_LOG": FOLDER / "learned.jsonl", "MEMORY_VERSIONS_FILE": FOLDER / "memory-versions.jsonl",
         "FAIL_CASES_DIR": FOLDER / "fail-cases", "MEMORY_EVIDENCE_FILE": FOLDER / "memory-evidence.json",
         "MEMORY_DOUBTS_FILE": FOLDER / "memory-doubts.json", "PERSON_MEMORY_FILE": FOLDER / "person-memory.json",
         "PERSONA_IMPORT_FILE": FOLDER / "persona-import.json", "TURN_SOURCES_FILE": FOLDER / "turn-sources.json",
         "MADE_MOVES_FILE": FOLDER / "made-moves.json"}


def start_an_empty_record_of_earlier_replies() -> None:
    PATHS["TURN_SOURCES_FILE"].write_text("{}")


def isolate() -> None:
    FOLDER.mkdir(exist_ok=True)
    start_an_empty_record_of_earlier_replies()
    for setting, path in PATHS.items():
        os.environ[setting] = str(path)
    if (memory_facts := sys.modules.get("memory_facts")) is not None:
        memory_facts.LEARNED_LOG = PATHS["LEARNED_LOG"]


def clear() -> None:
    if FOLDER.exists():
        shutil.rmtree(FOLDER)
    FOLDER.mkdir()
    start_an_empty_record_of_earlier_replies()
