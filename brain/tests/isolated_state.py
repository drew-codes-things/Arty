import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

FOLDER = Path(tempfile.mkdtemp(prefix="arty-test-state-"))
DATABASE = Path(tempfile.mkdtemp(prefix="arty-test-database-")) / "arty.db"
PATHS = {"RECALL_LEFT_OUT_FILE": FOLDER / "left-out-of-recall.json", "RECALL_KEY_FILE": FOLDER / "secrets" / "recall-left-out.key",
         "LEARNED_LOG": FOLDER / "learned.jsonl", "MEMORY_VERSIONS_FILE": FOLDER / "memory-versions.jsonl",
         "FAIL_CASES_DIR": FOLDER / "fail-cases", "MEMORY_EVIDENCE_FILE": FOLDER / "memory-evidence.json",
         "MEMORY_FACT_IDS_FILE": FOLDER / "memory-fact-ids.json",
         "MEMORY_DOUBTS_FILE": FOLDER / "memory-doubts.json", "PERSON_MEMORY_FILE": FOLDER / "person-memory.json",
         "PERSONA_IMPORT_FILE": FOLDER / "persona-import.json", "TURN_SOURCES_FILE": FOLDER / "turn-sources.json",
         "MOOD_NOTES_FILE": FOLDER / "mood-notes.json", "MADE_MOVES_FILE": FOLDER / "made-moves.json",
         "UNREAD_TIME_FILE": FOLDER / "unread-time.json", "COACH_RULES_FILE": FOLDER / "coach-rules.json",
         "WRITING_VOICE_FILE": FOLDER / "writing-voice.json", "CRISIS_VECTORS_FILE": FOLDER / "crisis-vectors.json",
         "OPENERS_FILE": FOLDER / "openers.json", "SETTINGS_VERSIONS_FILE": FOLDER / "settings-versions.json",
         "MODEL_DOWNLOAD_FILE": FOLDER / "model-download.json"}
ADD_ON_STATE_FILES = Path(__file__).resolve().parents[1] / "local_addon" / "tests" / "state-files.txt"
LIVE_FOLDER = Path("/srv/ai")
KEPT_BETWEEN_MODULES = Path(tempfile.mkdtemp(prefix="arty-test-files-"))
READ_WHEN_IMPORTED = {
    "APP_ACTIONS_STATE": ("app_actions", "STATE_FILE"), "CALENDAR_REMINDED": ("calendar_feed", "REMINDED_FILE"),
    "DESKTOP_LOOK_STATE": ("desktop_look", "STATE_FILE"), "EMAIL_WATCH_STATE": ("email_watch", "STATE_FILE"),
    "EXPIRY_STATE": ("expiry", "STATE_FILE"), "FOLLOW_UPS_STATE": ("follow_ups", "STATE_FILE"),
    "HELD_ACTIONS_STATE": ("held_actions", "STATE_FILE"), "MEMORY_TIDY_STATE": ("memory_tidy", "STATE_FILE"),
    "MODEL_LEVELS_STATE": ("model_levels", "STATE_FILE"),
    "PC_TAKEOVER_STATE": ("pc_takeover", "STATE_FILE"),
    "OUTBOUND_LOG": ("outbound_watch", "LOG_FILE"), "QUIET_HOURS_STATE": ("quiet_hours", "STATE_FILE"),
    "REVISION_OFFERS_STATE": ("revision_plan", "OFFERS_FILE"), "ROOM_NOTES_STATE": ("room_notes", "STATE_FILE"),
    "SERVER_ALERTS_STATE": ("server_alerts", "STATE_FILE"), "STYLE_FILE": ("style", "STYLE_FILE"),
    "WATCHERS_STATE": ("owner_watchers", "STATE_FILE"), "MEMORY_ARCHIVE_FILE": ("memory_tidy", "ARCHIVE_FILE"),
    "BRAIN_FILES": ("media", "FILES_DIR"), "BRAIN_SHARES": ("share_links", "SHARES_DIR")}
WRITTEN_BY_MANY_MODULES = {"MEMORY_ARCHIVE_FILE": KEPT_BETWEEN_MODULES / "archived-facts.jsonl", "BRAIN_FILES": KEPT_BETWEEN_MODULES / "files",
                           "BRAIN_SHARES": KEPT_BETWEEN_MODULES / "shares"}


def add_on_state_files() -> list[list[str]]:
    return [line.split() for line in ADD_ON_STATE_FILES.read_text().splitlines()] if ADD_ON_STATE_FILES.is_file() else []


def start_an_empty_record_of_earlier_replies() -> None:
    PATHS["TURN_SOURCES_FILE"].write_text("{}")


def move_out_of_the_live_folder() -> None:
    for setting, (name, constant) in READ_WHEN_IMPORTED.items():
        path = Path(os.environ.get(setting, LIVE_FOLDER))
        if path.is_relative_to(LIVE_FOLDER):
            path = WRITTEN_BY_MANY_MODULES.get(setting, FOLDER / f"{name}.state")
            os.environ[setting] = str(path)
        module = sys.modules.get(name)
        if module is not None and getattr(module, constant).is_relative_to(LIVE_FOLDER):
            setattr(module, constant, path)


def move_the_live_database() -> None:
    if Path(os.environ.get("BRAIN_DB", LIVE_FOLDER)).is_relative_to(LIVE_FOLDER):
        os.environ["BRAIN_DB"] = str(DATABASE)
    store = sys.modules.get("store")
    if store is not None and Path(store.DB_FILE).is_relative_to(LIVE_FOLDER):
        store.DB_FILE = os.environ["BRAIN_DB"]


def isolate() -> None:
    FOLDER.mkdir(exist_ok=True)
    start_an_empty_record_of_earlier_replies()
    for setting, path in PATHS.items():
        os.environ[setting] = str(path)
    for setting, name in add_on_state_files():
        os.environ.setdefault(setting, str(FOLDER / name))
    move_out_of_the_live_folder()
    move_the_live_database()
    if (memory_facts := sys.modules.get("memory_facts")) is not None:
        memory_facts.LEARNED_LOG = PATHS["LEARNED_LOG"]


def wait_for_the_turn_notes() -> None:
    import turns_taken

    turns_taken._writer.submit(int).result()


def forget_asked_turns() -> None:
    import reminder_replies
    import turns_taken

    wait_for_the_turn_notes()
    turns_taken._notes_to_save.clear()
    reminder_replies._kept.clear()


def wait_for_the_late_saving(seconds: float = 10) -> None:
    import archive

    for thread in threading.enumerate():
        if thread.name == archive.SAVES_AFTER_THE_HELP:
            thread.join(seconds)


def forget_turns() -> None:
    import store
    import turn_records
    import turns_taken

    forget_asked_turns()
    turn_records.records.clear()
    turns_taken._gone_with_their_chat.clear()
    store.init()
    with store.write_lock, store.connect() as connection:
        connection.execute("DELETE FROM turns_taken")


def clear() -> None:
    if FOLDER.exists():
        shutil.rmtree(FOLDER)
    FOLDER.mkdir()
    start_an_empty_record_of_earlier_replies()
