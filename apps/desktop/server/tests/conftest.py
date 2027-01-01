import os
import threading

import pytest

STARFIRE_NAME = "starfire Desktop"
REAL_SCREEN_CONTROL = "real_screen_control"
INTERNET_ADDRESS = "93.184.215.14"
HAS_POSIX_MODES = os.name == "posix"
IS_WINDOWS = os.name == "nt"


def pytest_configure(config):
    config.addinivalue_line("markers", f"{REAL_SCREEN_CONTROL}: run with the real screen control session and field checks")


STEP_SECONDS = 5


def run_in_a_reply(step, is_stopped):
    from process import stoppable

    results, is_over = [], threading.Event()

    def act():
        try:
            results.append(step())
        finally:
            is_over.set()

    try:
        stoppable.StoppableWork(is_stopped.is_set).do(act)
    except stoppable.Stopped:
        assert is_over.wait(STEP_SECONDS)
    return results[0]


class PassThroughControl:
    def run(self, step):
        return step()

    def chunks(self, text):
        return [text]

    def inject(self, action):
        return action()

    def let_go(self, release):
        return release()

    def close(self, release):
        return release()

    def new_reply(self):
        return None

    def stop(self, reason):
        return False


@pytest.fixture(autouse=True)
def screen_control_out_of_the_way(request, monkeypatch):
    if request.node.get_closest_marker(REAL_SCREEN_CONTROL):
        return
    from process import screen_control
    from process.tools import computer

    monkeypatch.setattr(screen_control, "control", PassThroughControl())
    monkeypatch.setattr(computer, "_private_typing_refusal", lambda text: None)


@pytest.fixture(autouse=True)
def site_names_lead_to_the_internet(monkeypatch):
    from process import home_network

    monkeypatch.setattr(home_network, "resolve", lambda host, port: [(2, 1, 6, "", (INTERNET_ADDRESS, 0))])


@pytest.fixture(autouse=True)
def no_tools_used_before_the_test(monkeypatch):
    from process.tools import registry

    monkeypatch.setattr(registry, "_last_used", {})


@pytest.fixture(autouse=True)
def a_new_conversation_never_asks_a_real_brain_about_pictures(monkeypatch):
    from process import brain

    monkeypatch.setattr(brain, "forget_pictures", lambda chat: None)


@pytest.fixture(autouse=True)
def every_test_starts_a_fresh_reply(monkeypatch):
    from process.tools import registry

    for key, value in list(registry._reply.items()):
        monkeypatch.setitem(registry._reply, key, type(value)())


@pytest.fixture
def linux(monkeypatch):
    from process.tools import shell

    monkeypatch.setattr(shell.sys, "platform", "linux")


def pair_like_starfire(store, code=None, name=STARFIRE_NAME):
    from process import spake2

    code = store.start_pairing()["code"] if code is None else code
    secret = spake2.new_secret()
    app_share = spake2.share_hex(secret, code, spake2.APP)
    answer = store.begin_pair(name, app_share)
    key = spake2.shared_key(secret, code, spake2.APP, app_share, answer["share"])
    if answer["proof"] != spake2.proof(key, spake2.ARTY):
        raise AssertionError("Arty Desktop did not prove it knows the code")
    store.finish_pair(answer["session"], spake2.proof(key, spake2.APP))
    return spake2.link_token(key)


@pytest.fixture(autouse=True)
def no_real_windows_are_named_or_raised(monkeypatch):
    from process.tools import computer

    monkeypatch.setattr(computer, "_front_window_id", lambda: None)
    monkeypatch.setattr(computer, "_activate_window", lambda window_id: False)
    monkeypatch.setattr(computer, "_listed_windows", lambda: [])


@pytest.fixture(autouse=True)
def the_real_windows_desktop_is_never_read_or_typed_into(monkeypatch):
    from process.tools import win_desktop

    def not_touched():
        raise RuntimeError("the real Windows desktop is not used in tests")

    if IS_WINDOWS:
        monkeypatch.setattr(win_desktop, "_user", not_touched)
        monkeypatch.setattr(win_desktop, "front_window", lambda: None)
        monkeypatch.setattr(win_desktop, "window_titles", dict)


@pytest.fixture(autouse=True)
def the_real_session_is_never_asked_if_it_is_locked(monkeypatch):
    monkeypatch.delenv("XDG_SESSION_ID", raising=False)


@pytest.fixture(autouse=True)
def the_real_kwin_is_never_asked_for_windows(monkeypatch):
    from process.tools import desktop

    def not_asked(*args):
        raise desktop.DesktopError("KWin is not asked in tests")

    monkeypatch.setattr(desktop, "window_records", lambda: not_asked())
    monkeypatch.setattr(desktop, "front_window_record", lambda: not_asked())
    monkeypatch.setattr(desktop, "activate_window_by_id", not_asked)


@pytest.fixture(autouse=True)
def the_front_window_is_not_asked_of_kwin_by_default(monkeypatch):
    from process.tools import session

    monkeypatch.setattr(session, "kwin_names_the_front", lambda: False)
    session.forget_front_window()


@pytest.fixture(autouse=True)
def the_real_accessibility_bus_is_never_asked(monkeypatch):
    from process.tools import accessibility, session

    monkeypatch.setattr(accessibility, "open_dbus_connection", None)
    session.forget_last_known_front()


@pytest.fixture(autouse=True)
def restore_points_stay_in_the_test_folder(tmp_path, monkeypatch):
    from process.tools import restore_points

    monkeypatch.setattr(restore_points, "RESTORE_FOLDER", tmp_path / "restore_points")


@pytest.fixture(autouse=True)
def edit_journals_stay_in_the_test_folder(tmp_path, monkeypatch):
    from process.tools import edit_journal

    monkeypatch.setattr(edit_journal, "JOURNAL_FOLDER", tmp_path / "edit_journals")
    monkeypatch.setattr(edit_journal, "_current", {"task": None, "last": 0.0, "fresh": True})


@pytest.fixture(autouse=True)
def the_list_of_files_arty_wrote_stays_in_the_test_folder(tmp_path, monkeypatch):
    from process.tools import written_files

    monkeypatch.setattr(written_files, "LIST_PATH", tmp_path / "written_by_arty.json")


@pytest.fixture(autouse=True)
def the_projects_with_a_yes_stay_in_the_test_folder(tmp_path, monkeypatch):
    from process.tools import trusted_projects

    monkeypatch.setattr(trusted_projects, "LIST_PATH", tmp_path / "projects_allowed.json")


def say_yes_to(*folders):
    from process.tools import computer, trusted_projects

    trusted_projects.allow({project: computer._state_of(project) for project in map(os.path.realpath, folders)})


@pytest.fixture
def projects_count_as_unchanged(monkeypatch):
    from process.tools import project_state

    monkeypatch.setattr(project_state, "is_as_it_was", lambda seen, project, git_folders: True)


@pytest.fixture
def all_of_home_has_a_yes(monkeypatch):
    from process.tools import computer

    monkeypatch.setattr(computer, "_project_of", lambda place: os.path.realpath(computer.HOME))
    monkeypatch.setattr(computer, "_has_a_yes", lambda project: True)
    monkeypatch.setattr(computer, "_projects_held_by", lambda project: ([], True))


@pytest.fixture(autouse=True)
def no_file_written_by_arty_before_the_test(monkeypatch):
    from process.tools import computer

    monkeypatch.setattr(computer, "_written_this_session", set())


@pytest.fixture(autouse=True)
def no_learning_page_seen_before_the_test():
    from process import learning_pages

    learning_pages.forget()
    yield
    learning_pages.forget()


@pytest.fixture(autouse=True)
def chat_ids_stay_in_the_test_folder(tmp_path, monkeypatch):
    from process import brain

    monkeypatch.setattr(brain, "_chat_id_path", lambda: tmp_path / "chat.chat-id")
    monkeypatch.setitem(brain._unsaved_chat, "id", "")
