import json
import os
import shutil
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_own_account_script import (  # noqa: E402
    ARTY_IDS,
    MARKER,
    ROOT_IDS,
    convert,  # noqa: F401
    owner_and_mode,
    picture_of,
    server,  # noqa: F401
)

LIST = "srv/ai/brain/local_addon/own-account.json"
DROP_IN = "etc/systemd/system/brain.service.d/91-own-account-add-on.conf"
RECORD = "var/backups/arty-own-account/now/record.json"
WRITTEN, READ, HIDDEN = "srv/ai/example-models", "srv/ai/brain/local_addon/example-models", "srv/ai/hidden-models"
LISTED = {"folders": [{"path": f"/{WRITTEN}", "kind": "own"}, {"path": f"/{READ}", "kind": "shown"}, {"path": f"/{HIDDEN}", "kind": "closed"}],
          "settings": ["example_dir"]}


DROP_IN_TEXT = f"[Service]\nReadWritePaths=-/{WRITTEN}\n"


def folder(path: object, kind: object = "own") -> dict:
    return {"folders": [{"path": path, "kind": kind}]}


def with_an_add_on(server, listed=LISTED) -> None:  # noqa: F811
    for name in (WRITTEN, READ, HIDDEN):
        server.write(f"{name}/one.json", "{}", 0o644)
    server.write(LIST, listed if isinstance(listed, str) else json.dumps(listed))


ENTRY = f'{{"path": "/{WRITTEN}", "kind": "own"}}'
REPEATED = {
    "folders": f'{{"folders": [], "folders": [{ENTRY}]}}', "settings": '{"settings": [], "settings": ["example_dir"]}',
    "a path": f'{{"folders": [{{"path": "/etc", "path": "/{WRITTEN}", "kind": "own"}}]}}',
    "a kind": f'{{"folders": [{{"path": "/{WRITTEN}", "kind": "closed", "kind": "own"}}]}}',
    "the same value": f'{{"folders": [{{"path": "/{WRITTEN}", "kind": "own", "kind": "own"}}]}}',
}


@pytest.mark.parametrize("listed", REPEATED.values(), ids=REPEATED)
def test_a_list_that_names_a_part_twice_is_refused(server, convert, listed):  # noqa: F811
    with_an_add_on(server, listed)
    assert_refused_before_any_change(server, convert, "names the same part twice")


def assert_refused_before_any_change(server, convert, why: str) -> None:  # noqa: F811
    before = picture_of(server, convert.owners)
    for arguments in ((), ("--apply",), ("--undo",)):
        status, shown = convert(*arguments)
        assert status == 1, shown
        assert why in shown
        assert picture_of(server, convert.owners) == before
    assert "systemctl stop" not in server.log() and "useradd" not in server.log()


def test_the_folders_in_the_list_get_the_owner_and_mode_of_their_kind(server, convert):  # noqa: F811
    with_an_add_on(server)
    status, shown = convert("--apply")
    assert status == 0, shown
    found = {name: (owner_and_mode(server, convert.owners, name), owner_and_mode(server, convert.owners, f"{name}/one.json"))
             for name in (WRITTEN, READ, HIDDEN)}
    assert found == {WRITTEN: ((ARTY_IDS, 0o700), (ARTY_IDS, 0o600)), READ: (((0, ARTY_IDS[1]), 0o750), ((0, ARTY_IDS[1]), 0o640)),
                     HIDDEN: ((ROOT_IDS, 0o700), (ROOT_IDS, 0o600))}
    assert (server.root / DROP_IN).read_text() == DROP_IN_TEXT
    assert stat.S_IMODE((server.root / DROP_IN).stat().st_mode) == 0o644
    assert "already" in convert("--apply")[1]


def test_undo_puts_the_folders_back_and_takes_out_the_drop_in(server, convert):  # noqa: F811
    with_an_add_on(server)
    before = picture_of(server, convert.owners)
    assert convert("--apply")[0] == 0
    status, shown = convert("--undo")
    assert status == 0, shown
    assert picture_of(server, convert.owners) == before


def test_a_change_that_fails_puts_the_folders_back_too(server, convert):  # noqa: F811
    with_an_add_on(server)
    before = picture_of(server, convert.owners)
    server.breaks_when_converted = True
    assert convert("--apply")[0] == 1
    assert picture_of(server, convert.owners) == before


def test_without_a_list_there_is_no_second_drop_in(server, convert):  # noqa: F811
    assert convert("--apply")[0] == 0
    assert not os.path.lexists(server.root / DROP_IN)


def test_a_list_that_comes_later_is_taken_over_by_the_next_apply(server, convert):  # noqa: F811
    assert convert("--apply")[0] == 0
    with_an_add_on(server)
    server.write(DROP_IN, DROP_IN_TEXT)
    status, shown = convert("--apply")
    assert status == 0, shown
    assert owner_and_mode(server, convert.owners, WRITTEN) == (ARTY_IDS, 0o700)
    assert (server.root / DROP_IN).is_file()
    assert convert("--undo")[0] == 0
    assert convert.owners.of((server.root / WRITTEN).stat()) == ROOT_IDS
    assert not os.path.lexists(server.root / DROP_IN)


@pytest.mark.parametrize("left", [None, "", "[Service]\nReadWritePaths=-/srv/ai/other-models\n"])
def test_apply_waits_while_the_drop_in_of_a_converted_server_is_missing_or_stale(server, convert, left):  # noqa: F811
    with_an_add_on(server)
    assert convert("--apply")[0] == 0
    (server.root / DROP_IN).unlink() if left is None else server.write(DROP_IN, left)
    assert_apply_waits_for_both_deploys(server, convert)
    server.write(DROP_IN, DROP_IN_TEXT)
    status, shown = convert("--apply")
    assert status == 0 and "already" in shown, shown


def test_apply_between_the_two_deploys_keeps_the_write_access(server, convert):  # noqa: F811
    assert convert("--apply")[0] == 0
    server.write(DROP_IN, DROP_IN_TEXT)
    (server.root / "srv/ai/brain/state/arty.db").chmod(0o644)
    assert_apply_waits_for_both_deploys(server, convert)
    assert (server.root / DROP_IN).read_text() == DROP_IN_TEXT


def assert_apply_waits_for_both_deploys(server, convert) -> None:  # noqa: F811
    before, log = picture_of(server, convert.owners), len(server.log())
    for arguments in ((), ("--apply",)):
        status, shown = convert(*arguments)
        assert status == 1
        assert f"PROBLEM: /{DROP_IN} is not what /{LIST} asks for" in shown and "add-on's own deploy.sh first" in shown
        assert picture_of(server, convert.owners) == before
    assert "stop" not in server.log()[log:]


def without_the_folders_in_the_record(server) -> None:  # noqa: F811
    record = json.loads((server.root / RECORD).read_text())
    del record["add_on_folders"]
    (server.root / RECORD).write_text(json.dumps(record))


def test_a_record_from_before_the_list_is_undone_with_the_list(server, convert):  # noqa: F811
    with_an_add_on(server)
    before = picture_of(server, convert.owners)
    assert convert("--apply")[0] == 0
    without_the_folders_in_the_record(server)
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before


def assert_undo_waits_for_the_list(server, convert, *names: str) -> None:  # noqa: F811
    before, record, log = picture_of(server, convert.owners), (server.root / RECORD).read_bytes(), len(server.log())
    status, shown = convert("--undo")
    assert status == 1, shown
    assert f"/{LIST} does not name it" in shown and "deploy.sh again" in shown and "from a backup" in shown
    assert all(name in shown for name in names)
    assert picture_of(server, convert.owners) == before and (server.root / RECORD).read_bytes() == record
    assert not os.path.lexists(server.root / MARKER)
    assert "stop" not in server.log()[log:] and "userdel" not in server.log()


@pytest.mark.parametrize("is_an_older_record", [True, False])
def test_undo_waits_for_the_list_and_works_once_it_is_back(server, convert, is_an_older_record):  # noqa: F811
    with_an_add_on(server)
    before = picture_of(server, convert.owners)
    assert convert("--apply")[0] == 0
    if is_an_older_record:
        without_the_folders_in_the_record(server)
    (server.root / LIST).unlink()
    assert_undo_waits_for_the_list(server, convert, WRITTEN, READ, HIDDEN)
    server.write(LIST, json.dumps(LISTED))
    status, shown = convert("--undo")
    assert status == 0, shown
    assert picture_of(server, convert.owners) == before


def test_undo_waits_when_the_list_names_only_some_of_the_folders(server, convert):  # noqa: F811
    with_an_add_on(server)
    assert convert("--apply")[0] == 0
    server.write(LIST, json.dumps({"folders": LISTED["folders"][:1]}))
    assert_undo_waits_for_the_list(server, convert, READ, HIDDEN)


@pytest.mark.parametrize("name", [WRITTEN, f"{WRITTEN}/one.json"])
def test_undo_waits_for_a_folder_that_only_a_later_apply_gave_away(server, convert, name):  # noqa: F811
    assert convert("--apply")[0] == 0
    with_an_add_on(server)
    record = json.loads((server.root / RECORD).read_text())
    assert not [path for path in record["tops"] if path.startswith(WRITTEN)]
    record["owners"][name] = [0, 0, 0o755]
    (server.root / RECORD).write_text(json.dumps(record))
    for path in (server.root / WRITTEN, server.root / WRITTEN / "one.json"):
        convert.owners.table[path.stat().st_dev, path.stat().st_ino] = ARTY_IDS
    (server.root / LIST).unlink()
    assert_undo_waits_for_the_list(server, convert, name)


def test_apply_stops_nothing_while_it_could_not_go_back_without_the_list(server, convert):  # noqa: F811
    with_an_add_on(server)
    assert convert("--apply")[0] == 0
    (server.root / LIST).unlink()
    (server.root / "srv/ai/brain/state/arty.db").chmod(0o644)
    before, log = picture_of(server, convert.owners), len(server.log())
    for arguments in ((), ("--apply",)):
        status, shown = convert(*arguments)
        assert status == 1
        assert f"/{LIST} does not name it" in shown
    assert picture_of(server, convert.owners) == before and "stop" not in server.log()[log:]


def test_an_unfinished_run_is_not_put_back_without_the_list(server, convert):  # noqa: F811
    with_an_add_on(server)
    assert convert("--apply")[0] == 0
    (server.root / LIST).unlink()
    (server.root / MARKER).touch()
    (server.root / "etc/systemd/system/tool-hub.service.d/90-own-account.conf").unlink()
    before = picture_of(server, convert.owners)
    status, shown = convert("--apply")
    assert status == 1
    assert f"/{LIST} does not name it" in shown
    assert picture_of(server, convert.owners) == before and "userdel" not in server.log()


def test_a_folder_keeps_its_kind_until_undo(server, convert):  # noqa: F811
    with_an_add_on(server)
    assert convert("--apply")[0] == 0
    server.write(LIST, json.dumps(folder(f"/{WRITTEN}", "shown")))
    for arguments in ((), ("--apply",), ("--undo",)):
        status, shown = convert(*arguments)
        assert status == 1
        assert "only --undo can end that" in shown
    assert owner_and_mode(server, convert.owners, WRITTEN) == (ARTY_IDS, 0o700)


def test_a_setting_in_the_list_has_to_name_a_folder_the_account_may_write(server, convert):  # noqa: F811
    with_an_add_on(server)
    server.write("srv/ai/brain/brain.json", json.dumps({"model": "main", "example_dir": "/srv/ai/elsewhere"}))
    status, shown = convert()
    assert status == 1
    assert "example_dir in brain.json names a place the account may not write" in shown
    server.write("srv/ai/brain/brain.json", json.dumps({"model": "main", "example_dir": f"/{WRITTEN}/inside"}))
    assert convert()[0] == 0


MALFORMED = {
    "not json": "{", "not a group": [], "an unknown part": {"folder": []}, "folders that are no list": {"folders": {}},
    "a folder that is only a name": {"folders": [f"/{WRITTEN}"]}, "a folder without a kind": {"folders": [{"path": f"/{WRITTEN}"}]},
    "a folder with more": {"folders": [{"path": f"/{WRITTEN}", "kind": "own", "mode": "777"}]}, "a path that is a number": folder(7),
    "an unknown kind": folder(f"/{WRITTEN}", "everyone"), "a kind that is a list": folder(f"/{WRITTEN}", ["own"]),
    "settings that are no list": {"settings": "example_dir"}, "a setting that is a path": {"settings": ["../example"]},
    "a good folder before a bad one": {"folders": [{"path": f"/{WRITTEN}", "kind": "own"}, {"path": "/etc", "kind": "own"}]},
}


@pytest.mark.parametrize("listed", MALFORMED.values(), ids=MALFORMED)
def test_a_malformed_list_is_refused_before_any_change(server, convert, listed):  # noqa: F811
    with_an_add_on(server, listed if isinstance(listed, str) else json.dumps(listed))
    assert_refused_before_any_change(server, convert, f"/{LIST}")


NOT_PLAIN = ("/etc", "/srv/other", "/srv/ai", "/srv/ai/", "/srv/aim/example-models", "srv/ai/example-models", "/srv/ai/../example-models",
             "/srv/ai/example-models/../../../etc", "/srv/ai//example-models", "/srv/ai/./example-models", "/srv/ai/example-models/",
             "/srv/ai/.hidden-models", "/srv/ai/example two-models", "/srv/ai/example-models\n", "/srv/ai/example\nUser=root-models", "/srv/ai/%h-models",
             "", "/srv/ai/-models", "/srv/ai/example-models.set-aside-1", "/srv/ai/example-models/inside")
CODE_KEYS_AND_CACHES = ("/srv/ai/key-proxy", "/srv/ai/image-gen", "/srv/ai/hub", "/srv/ai/hub/__pycache__", "/srv/ai/brain", "/srv/ai/brain/__pycache__",
                        "/srv/ai/brain/local_addon", "/srv/ai/brain/local_addon/__pycache__", "/srv/ai/mcp", "/srv/ai/mcp/__pycache__", "/srv/ai/doclib",
                        "/srv/ai/media", "/srv/ai/media/models", "/srv/ai/media/venv/lib", "/srv/ai/secrets", "/srv/ai/secrets/more", "/srv/ai/secrets/remote-access",
                        "/srv/ai/secrets/example-models", "/srv/ai/hub/example-models", "/srv/ai/brain/example-models", "/srv/ai/brain/state/more", "/srv/ai/apps",
                        "/srv/ai/artybox", "/srv/ai/backups", "/srv/ai/backups/more", "/srv/ai/anything-else")


@pytest.mark.parametrize("path", [*NOT_PLAIN, *CODE_KEYS_AND_CACHES])
def test_only_the_places_for_an_add_ons_data_are_accepted(server, convert, path):  # noqa: F811
    for kind in ("own", "shown", "closed"):
        with_an_add_on(server, folder(path, kind))
        with pytest.raises(convert.module.Failed, match="is not a place where an add-on may have a folder"):
            convert.module.add_on_folders_in(folder(path, kind)["folders"])
    assert_refused_before_any_change(server, convert, "is not a place where an add-on may have a folder")


def test_the_account_never_owns_a_folder_beside_the_add_ons_code(server, convert):  # noqa: F811
    with_an_add_on(server, folder(f"/{READ}", "own"))
    assert_refused_before_any_change(server, convert, "is not a place where an add-on may have a folder that is own")


def test_a_folder_that_is_in_the_list_twice_is_refused(server, convert):  # noqa: F811
    with_an_add_on(server, {"folders": [*folder(f"/{WRITTEN}")["folders"], *folder(f"/{WRITTEN}", "closed")["folders"]]})
    assert_refused_before_any_change(server, convert, "is in the list twice")


def test_a_file_is_not_a_folder(server, convert):  # noqa: F811
    with_an_add_on(server)
    shutil.rmtree(server.root / WRITTEN)
    server.write(WRITTEN, "text")
    assert_refused_before_any_change(server, convert, "is not a folder")


def test_a_folder_that_is_a_link_is_refused(server, convert, tmp_path):  # noqa: F811
    with_an_add_on(server)
    shutil.rmtree(server.root / WRITTEN)
    (tmp_path / "elsewhere").mkdir()
    (server.root / WRITTEN).symlink_to(tmp_path / "elsewhere")
    assert_refused_before_any_change(server, convert, f"{WRITTEN} is a link")


@pytest.mark.parametrize("linked", [LIST, "srv/ai/brain/local_addon"])
def test_a_list_that_is_a_link_or_behind_one_is_refused(server, convert, tmp_path, linked):  # noqa: F811
    with_an_add_on(server)
    os.rename(server.root / linked, tmp_path / "moved")
    (server.root / linked).symlink_to(tmp_path / "moved")
    assert_refused_before_any_change(server, convert, f"{linked} is a link")


def test_a_list_with_a_second_name_is_refused(server, convert, tmp_path):  # noqa: F811
    with_an_add_on(server)
    os.link(server.root / LIST, tmp_path / "second-name")
    assert_refused_before_any_change(server, convert, "can't be read as a list")


@pytest.mark.parametrize(("ids", "mode"), [(ARTY_IDS, 0o644), (ROOT_IDS, 0o664), (ROOT_IDS, 0o646)])
def test_a_list_someone_else_can_change_is_refused(server, convert, ids, mode):  # noqa: F811
    with_an_add_on(server)
    (server.root / LIST).chmod(mode)
    details = (server.root / LIST).stat()
    convert.owners.table[details.st_dev, details.st_ino] = ids
    assert_refused_before_any_change(server, convert, "can be changed by someone who is not root")
