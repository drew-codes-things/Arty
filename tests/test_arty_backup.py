import importlib.machinery
import importlib.util
import io
import json
import os
import signal
import sqlite3
import stat
import subprocess
import tarfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin" / "arty-backup"
BRAIN = ROOT / "brain"
KEY_TEXT = "correct horse battery staple, long enough to be a key\n"
MEMORY_LINES = [{"type": "entity", "name": "Sam"}, {"type": "entity", "name": "Arty"}]


def load_script():
    loader = importlib.machinery.SourceFileLoader("arty_backup", str(SCRIPT))
    spec = importlib.util.spec_from_loader("arty_backup", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    module.BRAIN_CODE_DIR = BRAIN
    return module


@pytest.fixture
def backup():
    return load_script()


@pytest.fixture
def home(tmp_path):
    root = tmp_path / "ai"
    state = root / "brain" / "state"
    state.mkdir(parents=True)
    (root / "memory" / "conversations").mkdir(parents=True)
    (root / "secrets").mkdir()
    (root / "mcp").mkdir()
    (root / "brain" / "files").mkdir()
    with sqlite3.connect(state / "arty.db") as database:
        database.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT)")
        database.execute("CREATE TABLE later (id INTEGER PRIMARY KEY, message TEXT)")
        database.executemany("INSERT INTO tasks (title) VALUES (?)", [("one",), ("two",), ("three",)])
        database.execute("INSERT INTO later (message) VALUES ('read this')")
        database.execute("CREATE TABLE group_facts (id INTEGER PRIMARY KEY, fact TEXT)")
        database.execute("INSERT INTO group_facts (fact) VALUES ('I like jazz')")
        database.execute("CREATE TABLE skills (id INTEGER PRIMARY KEY, name TEXT)")
        database.execute("INSERT INTO skills (name) VALUES ('train time to note')")
    (state / "learned.jsonl").write_text('{"about": "Sam", "fact": "likes tea"}\n')
    (state / "follow-ups.json").write_text('{"open": []}')
    (root / "memory" / "memory.json").write_text("".join(json.dumps(line) + "\n" for line in MEMORY_LINES))
    (root / "memory" / "conversations" / "chat.json").write_text('{"messages": []}')
    (root / "secrets" / "brain.env").write_text("BRAIN_API_KEY=abc\n")
    (root / "mcp" / "workspace_key").write_text("private\n")
    (root / "brain" / "brain.json").write_text('{"jobs": {"max_jobs": 15}}')
    (root / "brain" / "files" / "upload.bin").write_bytes(b"\x00\x01\x02")
    (root / "models").mkdir()
    (root / "models" / "huge.gguf").write_bytes(b"model")
    return root


@pytest.fixture
def key(tmp_path):
    path = tmp_path / "outside" / "backup.key"
    path.parent.mkdir()
    path.write_text(KEY_TEXT)
    path.chmod(0o600)
    return path


def nothing_left_behind(tmp_path):
    backups, scratch = tmp_path / "backups", tmp_path / "scratch"
    leftovers = [*backups.glob("arty-backup-*"), *backups.glob(".arty-backup-*"), *backups.glob(".work-*"), *backups.glob(".restore-*")]
    leftovers += list(scratch.iterdir()) if scratch.exists() else []
    return leftovers == []


def make(backup, home, tmp_path, key, keep=7):
    return backup.make_backup(home, tmp_path / "backups", key, keep, tmp_path / "scratch")


def verify(backup, archive, key, tmp_path):
    backup.verify_backup(archive, key, tmp_path / "backups", tmp_path / "scratch")


def restore(backup, archive, key, destination, tmp_path):
    backup.restore_backup(archive, key, destination, tmp_path / "backups", tmp_path / "scratch")


def test_round_trip_restores_every_covered_file_and_opens_the_stores(backup, home, tmp_path, key, capsys):
    archive = make(backup, home, tmp_path, key)
    output = capsys.readouterr().out
    assert "restore check passed" in output
    assert "arty.db:tasks: 3" in output
    assert "arty.db:later: 1" in output
    assert "arty.db:group_facts: 1" in output
    assert "arty.db:skills: 1" in output
    assert "memory/memory.json: 2" in output
    destination = tmp_path / "real-restore"
    restore(backup, archive, key, destination, tmp_path)
    assert (destination / "memory" / "memory.json").read_text() == (home / "memory" / "memory.json").read_text()
    assert (destination / "secrets" / "brain.env").read_text() == "BRAIN_API_KEY=abc\n"
    assert (destination / "brain" / "files" / "upload.bin").read_bytes() == b"\x00\x01\x02"
    with sqlite3.connect(destination / "brain" / "state" / "arty.db") as database:
        assert database.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 3


def test_big_model_files_outside_the_covered_state_are_left_out(backup, home, tmp_path, key):
    archive = make(backup, home, tmp_path, key)
    destination = tmp_path / "restored"
    restore(backup, archive, key, destination, tmp_path)
    assert not (destination / "models").exists()


def test_the_archive_is_encrypted(backup, home, tmp_path, key):
    archive = make(backup, home, tmp_path, key)
    raw = archive.read_bytes()
    assert b"BRAIN_API_KEY" not in raw
    assert b"likes tea" not in raw
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600


def test_a_changed_byte_in_the_archive_fails_the_check(backup, home, tmp_path, key):
    archive = make(backup, home, tmp_path, key)
    data = bytearray(archive.read_bytes())
    data[len(data) // 2] ^= 0xFF
    archive.write_bytes(bytes(data))
    with pytest.raises(backup.BackupError):
        verify(backup, archive, key, tmp_path)


def test_a_changed_file_in_a_restored_tree_fails_the_checksum(backup, home, tmp_path, key):
    archive = make(backup, home, tmp_path, key)
    restored = tmp_path / "scratch"
    backup.restore_and_check(archive, key, restored)
    (restored / "payload" / "secrets" / "brain.env").write_text("BRAIN_API_KEY=abd\n")
    with pytest.raises(backup.BackupError, match="differ"):
        backup.check_files_against_manifest(restored)


def test_a_missing_file_in_a_restored_tree_fails_the_check(backup, home, tmp_path, key):
    archive = make(backup, home, tmp_path, key)
    restored = tmp_path / "scratch"
    backup.restore_and_check(archive, key, restored)
    (restored / "payload" / "memory" / "memory.json").unlink()
    with pytest.raises(backup.BackupError, match="missing"):
        backup.check_files_against_manifest(restored)


def test_a_wrong_key_fails_loudly(backup, home, tmp_path, key):
    archive = make(backup, home, tmp_path, key)
    other = tmp_path / "other.key"
    other.write_text("another key entirely\n")
    other.chmod(0o600)
    with pytest.raises(backup.BackupError):
        verify(backup, archive, other, tmp_path)


def test_a_store_the_brain_cannot_open_fails_the_backup(backup, home, tmp_path, key):
    (home / "brain" / "state" / "arty.db").write_bytes(b"this is not a database" * 100)
    with pytest.raises(backup.BackupError):
        make(backup, home, tmp_path, key)
    assert nothing_left_behind(tmp_path)


def test_broken_memory_json_fails_the_backup(backup, home, tmp_path, key):
    (home / "memory" / "memory.json").write_text("{not json\n")
    with pytest.raises(backup.BackupError, match="memory.json"):
        make(backup, home, tmp_path, key)


def test_a_missing_key_is_refused(backup, home, tmp_path):
    with pytest.raises(backup.BackupError, match="missing"):
        make(backup, home, tmp_path, tmp_path / "nokey")


def test_a_world_readable_key_is_refused_without_printing_it(backup, home, tmp_path, key):
    key.chmod(0o644)
    with pytest.raises(backup.BackupError) as error:
        make(backup, home, tmp_path, key)
    assert "read by others" in str(error.value)
    assert KEY_TEXT.strip() not in str(error.value)


def test_a_group_readable_key_is_refused(backup, home, tmp_path, key):
    key.chmod(0o640)
    with pytest.raises(backup.BackupError):
        make(backup, home, tmp_path, key)


def test_a_key_inside_the_backup_set_is_refused(backup, home, tmp_path):
    inside = home / "secrets" / "backup.key"
    inside.write_text(KEY_TEXT)
    inside.chmod(0o600)
    with pytest.raises(backup.BackupError, match="inside the backup set"):
        make(backup, home, tmp_path, inside)


def test_retention_keeps_only_the_newest(backup, tmp_path):
    folder = tmp_path / "kept"
    folder.mkdir()
    names = [f"arty-backup-2026010{day}T000000Z.tar.gz.enc" for day in range(1, 7)]
    for name in names:
        (folder / name).write_bytes(b"x")
    (folder / "notes.txt").write_text("not a backup")
    removed = backup.prune_old_backups(folder, 3)
    assert sorted(path.name for path in removed) == names[:3]
    assert sorted(path.name for path in backup.existing_backups(folder)) == names[3:]
    assert (folder / "notes.txt").exists()


def test_a_backup_run_prunes_to_the_limit(backup, home, tmp_path, key):
    folder = tmp_path / "backups"
    folder.mkdir()
    for day in range(1, 5):
        (folder / f"arty-backup-2020010{day}T000000Z.tar.gz.enc").write_bytes(b"x")
    backup.make_backup(home, folder, key, 2, tmp_path / "scratch")
    kept = backup.existing_backups(folder)
    assert len(kept) == 2
    assert kept[0].name == "arty-backup-20200104T000000Z.tar.gz.enc"


def test_restore_refuses_a_folder_that_is_not_empty(backup, home, tmp_path, key):
    archive = make(backup, home, tmp_path, key)
    destination = tmp_path / "full"
    destination.mkdir()
    (destination / "keep.txt").write_text("mine")
    with pytest.raises(backup.BackupError, match="not empty"):
        restore(backup, archive, key, destination, tmp_path)


def test_the_command_exits_non_zero_when_the_key_is_missing(tmp_path, home):
    import subprocess
    environment = {**os.environ, "ARTY_ROOT": str(home), "ARTY_BACKUP_DIR": str(tmp_path / "b"),
                   "ARTY_BACKUP_KEY": str(tmp_path / "absent.key")}
    result = subprocess.run([str(SCRIPT), "backup"], env=environment, capture_output=True, text=True)
    assert result.returncode == 1
    assert "FAILED" in result.stderr


def test_the_timer_and_service_units_exist_and_deploy_installs_the_command():
    service = (ROOT / "services" / "arty-backup.service").read_text()
    timer = (ROOT / "services" / "arty-backup.timer").read_text()
    deploy = (ROOT / "deploy.sh").read_text()
    assert "ExecStart=/usr/bin/python3 -I /usr/local/bin/arty-backup backup" in service
    for line in ("NoNewPrivileges=yes", "PrivateTmp=yes", "ProtectSystem=strict", "UMask=0077"):
        assert line in service
    assert "ReadWritePaths=/srv/ai/backups /srv/ai/brain/state" in service
    assert "OnCalendar=" in timer and "Persistent=true" in timer
    assert "bin/arty-backup" in deploy
    assert "install -d -m 700 /srv/ai/backups" in deploy
    assert "if [ -f /etc/arty-backup.key ]; then systemctl enable arty-backup.timer; systemctl start arty-backup.timer; else" in deploy


def run_command(home, tmp_path, key, *arguments, extra=None):
    environment = {**os.environ, "ARTY_ROOT": str(home), "ARTY_BACKUP_DIR": str(tmp_path / "backups"), "ARTY_BACKUP_KEY": str(key),
                   "ARTY_BACKUP_SCRATCH": str(tmp_path / "scratch"), "ARTY_BRAIN_DIR": str(BRAIN), **(extra or {})}
    environment.pop("ALERT_TOKEN", None)
    return subprocess.Popen([str(SCRIPT), *arguments], env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


@pytest.mark.parametrize("sent", [signal.SIGTERM, signal.SIGHUP])
def test_a_signal_mid_run_leaves_no_plaintext_scratch_or_partial(home, tmp_path, key, sent):
    (home / "brain" / "files" / "big.bin").write_bytes(os.urandom(60 * 1024 * 1024))
    process = run_command(home, tmp_path, key, "backup")
    scratch = tmp_path / "scratch"
    deadline = time.time() + 60
    seen = False
    while time.time() < deadline and process.poll() is None:
        if scratch.exists() and any(scratch.iterdir()):
            seen = True
            break
        time.sleep(0.002)
    assert seen
    process.send_signal(sent)
    process.communicate(timeout=60)
    assert process.returncode != 0
    assert nothing_left_behind(tmp_path)


def test_a_later_run_clears_stale_scratch_left_by_a_killed_run(backup, home, tmp_path, key):
    scratch, folder = tmp_path / "scratch", tmp_path / "backups"
    stale_work = scratch / "arty-backup-work-old" / "tree" / "payload" / "secrets"
    stale_work.mkdir(parents=True)
    (stale_work / "brain.env").write_text("BRAIN_API_KEY=old\n")
    (scratch / "arty-restore-old").mkdir()
    (scratch / "unrelated").mkdir()
    folder.mkdir()
    (folder / ".arty-backup-20200101T000000Z.tar.gz.enc.partial").write_bytes(b"x")
    (folder / ".work-old").mkdir()
    (folder / ".restore-old").mkdir()
    make(backup, home, tmp_path, key)
    assert sorted(path.name for path in scratch.iterdir()) == ["unrelated"]
    assert [path.name for path in folder.iterdir() if path.name.startswith(".") and path.name != ".arty-backup.lock"] == []


def tar_with(member_builder):
    def fill(bundle):
        member_builder(bundle)
    return fill


def add_bytes(bundle, name, data=b"x", member_type=tarfile.REGTYPE, link=""):
    info = tarfile.TarInfo(name)
    info.type = member_type
    info.linkname = link
    info.size = len(data) if member_type == tarfile.REGTYPE else 0
    bundle.addfile(info, io.BytesIO(data) if member_type == tarfile.REGTYPE else None)


UNSAFE_MEMBERS = {
    "parent-folder": lambda bundle: add_bytes(bundle, "../escaped.txt"),
    "absolute-path": lambda bundle: add_bytes(bundle, "/tmp/escaped-absolute.txt"),
    "outside-symlink": lambda bundle: add_bytes(bundle, "payload/link", member_type=tarfile.SYMTYPE, link="/etc/passwd"),
    "device-file": lambda bundle: add_bytes(bundle, "payload/null", member_type=tarfile.CHRTYPE),
}


@pytest.mark.parametrize("kind", sorted(UNSAFE_MEMBERS))
def test_a_correctly_encrypted_archive_with_an_unsafe_member_is_refused(backup, tmp_path, key, kind):
    archive = tmp_path / "evil.tar.gz.enc"
    backup.seal_stream(archive, key, tar_with(UNSAFE_MEMBERS[kind]))
    with pytest.raises(backup.BackupError, match="damaged or unsafe"):
        backup.open_stream(archive, key, tmp_path / "out")
    assert not (tmp_path / "escaped.txt").exists()
    assert not Path("/tmp/escaped-absolute.txt").exists()


def test_a_key_owned_by_another_user_is_refused(backup, key, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: os.stat(key).st_uid + 1)
    with pytest.raises(backup.BackupError, match="another user"):
        backup.refuse_unsafe_key(key)


def test_an_empty_key_is_refused(backup, tmp_path):
    empty = tmp_path / "empty.key"
    empty.write_text("")
    empty.chmod(0o600)
    with pytest.raises(backup.BackupError, match="empty"):
        backup.refuse_unsafe_key(empty)


def test_a_symlinked_key_is_refused(backup, key, tmp_path):
    link = tmp_path / "link.key"
    link.symlink_to(key)
    with pytest.raises(backup.BackupError, match="symbolic link"):
        backup.refuse_unsafe_key(link)


def test_symlinks_in_a_covered_folder_are_skipped(backup, home, tmp_path, key):
    outside = tmp_path / "outside.txt"
    outside.write_text("not part of the backup")
    (home / "brain" / "state" / "linked.json").symlink_to(outside)
    archive = make(backup, home, tmp_path, key)
    destination = tmp_path / "restored"
    restore(backup, archive, key, destination, tmp_path)
    assert not (destination / "brain" / "state" / "linked.json").exists()
    assert (destination / "brain" / "state" / "follow-ups.json").exists()


def test_the_backups_folder_is_made_private(backup, home, tmp_path, key):
    folder = tmp_path / "backups"
    folder.mkdir()
    folder.chmod(0o755)
    make(backup, home, tmp_path, key)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_restored_folders_stay_private(backup, home, tmp_path, key):
    archive = make(backup, home, tmp_path, key)
    destination = tmp_path / "restored"
    restore(backup, archive, key, destination, tmp_path)
    folders = [destination, *(path for path in destination.rglob("*") if path.is_dir())]
    assert folders
    assert [(str(p), oct(stat.S_IMODE(p.stat().st_mode))) for p in folders if stat.S_IMODE(p.stat().st_mode) & 0o077] == []


def test_unfinished_temporary_files_are_left_out(backup, home, tmp_path, key):
    state = home / "brain" / "state"
    (state / "learned.tmp").write_text("half")
    (home / "brain" / "files" / ".meta-abc.json").write_text("{")
    (home / "brain" / "files" / ".upload-abc").mkdir()
    (home / "brain" / "files" / ".upload-abc" / "part").write_text("half")
    archive = make(backup, home, tmp_path, key)
    destination = tmp_path / "restored"
    restore(backup, archive, key, destination, tmp_path)
    names = {path.name for path in destination.rglob("*")}
    assert not names & {"learned.tmp", ".meta-abc.json", ".upload-abc", "part"}


def test_a_file_that_vanishes_while_copying_is_skipped(backup, home, tmp_path, key, monkeypatch):
    real_copy = backup.copy_file

    def vanishing(source, target):
        if source.name == "follow-ups.json":
            raise FileNotFoundError(source)
        real_copy(source, target)

    monkeypatch.setattr(backup, "copy_file", vanishing)
    archive = make(backup, home, tmp_path, key)
    destination = tmp_path / "restored"
    restore(backup, archive, key, destination, tmp_path)
    assert not (destination / "brain" / "state" / "follow-ups.json").exists()
    assert (destination / "brain" / "state" / "learned.jsonl").exists()


def test_an_open_test_is_left_out(backup, home, tmp_path, key):
    folder = home / "brain" / "state" / "tests" / "check-one~0a1b2c3d"
    folder.mkdir(parents=True)
    (folder / "test.json").write_text("{}")
    (folder / "arty.db").write_bytes(b"half copied")
    (home / "brain" / "files" / "tests").mkdir()
    (home / "brain" / "files" / "tests" / "kept.txt").write_text("kept")
    destination = tmp_path / "restored"
    restore(backup, make(backup, home, tmp_path, key), key, destination, tmp_path)
    assert not (destination / "brain" / "state" / "tests").exists()
    assert (destination / "brain" / "files" / "tests" / "kept.txt").read_text() == "kept"


def test_a_database_that_vanishes_while_copying_is_skipped(backup, home, tmp_path, key, monkeypatch):
    passing = home / "brain" / "state" / "passing.db"
    sqlite3.connect(passing).close()
    passing.touch()
    copy = backup.copy_file

    def vanishing(source, target):
        if source.name == passing.name:
            source.unlink()
        copy(source, target)

    monkeypatch.setattr(backup, "copy_file", vanishing)
    destination = tmp_path / "restored"
    restore(backup, make(backup, home, tmp_path, key), key, destination, tmp_path)
    assert not (destination / "brain" / "state" / "passing.db").exists()


def test_a_half_written_conversation_line_is_tolerated_like_the_brain_does(backup, home, tmp_path, key):
    (home / "memory" / "conversations" / "2026-12.jsonl").write_text('{"user": "hi"}\n{"user": "half')
    make(backup, home, tmp_path, key)


def test_a_broken_learned_log_is_not_tolerated(backup, home, tmp_path, key):
    (home / "brain" / "state" / "learned.jsonl").write_text('{"about": "x"}\n{broken')
    with pytest.raises(backup.BackupError, match="learned.jsonl"):
        make(backup, home, tmp_path, key)


def test_an_old_python_without_extraction_filters_gives_a_clear_error(backup, home, tmp_path, key, monkeypatch):
    archive = make(backup, home, tmp_path, key)

    def old_extractall(self, path=".", members=None, *, numeric_owner=False):
        return None

    monkeypatch.setattr(tarfile.TarFile, "extractall", lambda self, *args, **kwargs: old_extractall(self, *args, **kwargs))
    with pytest.raises(backup.BackupError, match="damaged or unsafe"):
        verify(backup, archive, key, tmp_path)


@pytest.mark.parametrize("where", ["body", "tag"])
def test_a_flipped_byte_fails_the_integrity_check_before_anything_is_unpacked(backup, home, tmp_path, key, monkeypatch, where):
    archive = make(backup, home, tmp_path, key)
    data = bytearray(archive.read_bytes())
    data[len(data) // 2 if where == "body" else -1] ^= 0x01
    archive.write_bytes(bytes(data))

    def unpacking_must_not_start(*args, **kwargs):
        raise AssertionError("unpacking started")

    monkeypatch.setattr(backup.tarfile, "open", unpacking_must_not_start)
    monkeypatch.setattr(backup.subprocess, "Popen", unpacking_must_not_start)
    with pytest.raises(backup.BackupError, match="integrity check"):
        verify(backup, archive, key, tmp_path)


def test_only_exactly_named_backups_are_counted_and_pruned(backup, tmp_path):
    folder = tmp_path / "kept"
    folder.mkdir()
    real = [f"arty-backup-2026010{day}T000000Z.tar.gz.enc" for day in range(1, 4)]
    lookalikes = ["arty-backup-notes.tar.gz.enc", "arty-backup-20260101T000000Z.tar.gz.enc.bak", "arty-backup-zzz.tar.gz.enc"]
    for name in real + lookalikes:
        (folder / name).write_bytes(b"x")
    backup.prune_old_backups(folder, 1)
    assert sorted(path.name for path in folder.iterdir()) == sorted([real[-1], *lookalikes])


def test_two_runs_cannot_overlap(backup, home, tmp_path, key):
    folder = tmp_path / "backups"
    folder.mkdir()
    with backup.RunLock(folder):
        with pytest.raises(backup.BackupError, match="in progress"):
            make(backup, home, tmp_path, key)


@pytest.mark.parametrize("text", ["0", "-2", "many", ""])
def test_a_bad_keep_setting_gets_a_clear_error(backup, text):
    with pytest.raises(backup.BackupError, match="ARTY_BACKUP_KEEP"):
        backup.validated_keep(text)


def test_a_failed_nightly_run_alerts_the_brain(backup, monkeypatch):
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received["path"] = self.path
            received["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *arguments):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    monkeypatch.setattr(backup, "ALERT_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(backup, "ALERT_TOKEN", "alert-token")
    backup.alert_failure("The nightly backup failed: boom")
    thread.join(timeout=10)
    server.server_close()
    assert received["path"] == "/hooks/notify?token=alert-token"
    assert received["body"]["title"] == "Arty backup failed"
    assert "boom" in received["body"]["message"]



def test_a_conversation_line_cut_inside_a_character_is_tolerated(backup, home, tmp_path, key):
    (home / "memory" / "conversations" / "x.jsonl").write_bytes(b'{"user": "hi"}\n{"user": "caf\xc3')
    make(backup, home, tmp_path, key)


def test_bytes_that_are_not_text_in_a_strict_file_fail_with_a_clear_error(backup, home, tmp_path, key):
    (home / "brain" / "state" / "learned.jsonl").write_bytes(b'{"about": "caf\xc3')
    with pytest.raises(backup.BackupError, match="learned.jsonl"):
        make(backup, home, tmp_path, key)


def test_an_unexpected_error_in_the_nightly_run_still_alerts_and_exits_one(backup, monkeypatch, capsys):
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *arguments):
            pass

    def explode(*arguments):
        raise RuntimeError("surprise")

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    monkeypatch.setattr(backup, "ALERT_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(backup, "ALERT_TOKEN", "t")
    monkeypatch.setattr(backup, "make_backup", explode)
    assert backup.main(["backup"]) == 1
    thread.join(timeout=10)
    server.server_close()
    assert "RuntimeError: surprise" in capsys.readouterr().err
    assert "surprise" in received["body"]["message"]


def test_a_key_shorter_than_thirty_two_characters_is_refused(backup, tmp_path):
    short = tmp_path / "short.key"
    short.write_text("too short\n")
    short.chmod(0o600)
    with pytest.raises(backup.BackupError, match="openssl rand -base64 48"):
        backup.refuse_unsafe_key(short)


def test_openssl_dying_while_sealing_reports_what_it_said(backup, tmp_path, key, monkeypatch):
    monkeypatch.setattr(backup, "openssl_command", lambda mode, key_file: ["sh", "-c", "echo cipher exploded >&2; exit 3"])

    def fill(bundle):
        add_bytes(bundle, "payload/big", os.urandom(4 * 1024 * 1024))

    with pytest.raises(backup.BackupError, match="cipher exploded"):
        backup.seal_stream(tmp_path / "out.enc", key, fill)
