import json
import os
import shlex
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conftest import HAS_POSIX_MODES
from process import browsers_found, native_host, native_hosts, own_browser

PYTHON = "/Applications/Arty Desktop.app/Contents/Resources/python/bin/python3"
SUPPORT = Path("Library") / "Application Support"
ARTY = browsers_found.EXTENSION_ID


def packed(profile):
    version = profile / "Extensions" / ARTY / "1.7_0"
    version.mkdir(parents=True)
    (version / "manifest.json").write_text("{}")


def firefox_listing(profile):
    profile.mkdir(parents=True, exist_ok=True)
    (profile / "extensions.json").write_text(json.dumps({"addons": [{"id": browsers_found.FIREFOX_ADDON_ID}]}))


def by_name(found):
    return {item.name: item for item in found}


def test_macos_browsers_are_found_under_application_support(tmp_path):
    support = tmp_path / SUPPORT
    packed(support / "Google" / "Chrome" / "Default")
    packed(support / "Microsoft Edge" / "Profile 1")
    packed(support / "BraveSoftware" / "Brave-Browser" / "Default")
    packed(support / "Vivaldi" / "Default")
    firefox_listing(support / "Firefox" / "Profiles" / "abc.default-release")
    found = by_name(browsers_found.browsers_with_extension(home=tmp_path, platform="darwin"))
    assert set(found) == {"Chrome", "Edge", "Brave", "Vivaldi", "Firefox"}
    assert found["Chrome"].host_folder == support / "Google" / "Chrome" / "NativeMessagingHosts"
    assert found["Edge"].profiles == ["Profile 1"]
    assert found["Brave"].host_folder == support / "BraveSoftware" / "Brave-Browser" / "NativeMessagingHosts"
    assert found["Firefox"].host_folder == support / "Mozilla" / "NativeMessagingHosts"
    assert found["Firefox"].profiles == ["abc.default-release"]
    assert all(item.can_connect_natively for item in found.values())


def test_opera_on_macos_keeps_its_profile_at_the_root(tmp_path):
    root = tmp_path / SUPPORT / "com.operasoftware.Opera"
    root.mkdir(parents=True)
    (root / "Preferences").write_text(json.dumps({"extensions": {"settings": {ARTY: {"path": "/x"}}}}))
    found = by_name(browsers_found.browsers_with_extension(home=tmp_path, platform="darwin"))
    assert found["Opera"].profiles == ["com.operasoftware.Opera"]
    assert found["Opera"].host_folder == root / "NativeMessagingHosts"


def test_macos_uses_no_linux_folders_and_linux_uses_no_mac_folders(tmp_path):
    packed(tmp_path / ".config" / "google-chrome" / "Default")
    packed(tmp_path / SUPPORT / "Google" / "Chrome" / "Default")
    linux = browsers_found.browsers_with_extension(home=tmp_path, platform="linux")
    mac = browsers_found.browsers_with_extension(home=tmp_path, platform="darwin")
    assert [item.root for item in linux] == [tmp_path / ".config" / "google-chrome"]
    assert [item.root for item in mac] == [tmp_path / SUPPORT / "Google" / "Chrome"]


def test_nothing_installed_finds_nothing_on_macos(tmp_path):
    assert browsers_found.browsers_with_extension(home=tmp_path, platform="darwin") == []


def test_the_current_platform_is_used_when_none_is_given(tmp_path, monkeypatch):
    monkeypatch.setattr(browsers_found.sys, "platform", "darwin")
    assert browsers_found.places_here(home=tmp_path)[0].root == tmp_path / SUPPORT / "Google" / "Chrome"


def test_the_connector_is_a_shell_launcher_that_quotes_the_app_bundle_path(tmp_path):
    data = tmp_path / "data"
    found = [browsers_found.FoundBrowser("Chrome", browsers_found.CHROMIUM_FAMILY, "native", tmp_path, ["Default"],
                                         tmp_path / "Chrome" / "NativeMessagingHosts")]
    done = native_hosts.register(found, data, PYTHON, platform="darwin")
    files = native_hosts.host_files(data, "darwin")
    assert set(done) == {"Chrome"}
    assert files.launcher.name == "arty-native-host"
    assert files.launcher.read_text() == f"#!/bin/sh\nexec {shlex.quote(PYTHON)} -I {shlex.quote(str(files.script))} \"$@\"\n"
    assert not HAS_POSIX_MODES or stat.S_IMODE(files.launcher.stat().st_mode) == native_hosts.LAUNCHER_MODE
    manifest = json.loads((tmp_path / "Chrome" / "NativeMessagingHosts" / "app.arty.desktop.json").read_text())
    assert manifest["path"] == str(files.launcher) and manifest["allowed_origins"] == [native_host.EXTENSION_ORIGIN]
    assert native_hosts.is_registered(found[0], data, platform="darwin")


def test_a_manifest_that_is_not_ours_is_left_alone_on_macos(tmp_path):
    folder = tmp_path / "Chrome" / "NativeMessagingHosts"
    folder.mkdir(parents=True)
    (folder / "app.arty.desktop.json").write_text('{"name": "app.arty.desktop", "path": "/elsewhere"}')
    found = [browsers_found.FoundBrowser("Chrome", browsers_found.CHROMIUM_FAMILY, "native", tmp_path, ["Default"], folder)]
    assert native_hosts.register(found, tmp_path / "data", PYTHON, platform="darwin") == {}
    assert json.loads((folder / "app.arty.desktop.json").read_text())["path"] == "/elsewhere"


def test_the_python_of_the_app_is_used_as_it_is_on_macos():
    assert native_hosts.host_python(PYTHON, {}, platform="darwin") == PYTHON


MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
MAC_EDGE = "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"


def test_a_chromium_browser_is_found_in_applications_on_macos():
    assert own_browser.chromium_binary("darwin", {}, exists=lambda path: path == MAC_EDGE) == MAC_EDGE
    assert own_browser.chromium_binary("darwin", {}, exists=lambda path: path in (MAC_EDGE, MAC_CHROME)) == MAC_CHROME
    assert own_browser.chromium_binary("darwin", {}, exists=lambda path: False) == ""


def test_the_user_applications_folder_is_looked_in_only_when_it_is_safe(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    own = str(tmp_path / "Applications" / "Chromium.app" / "Contents" / "MacOS" / "Chromium")
    assert own_browser.chromium_binary("darwin", {}, exists=lambda path: path == own, safe_folder=lambda folder: True) == own
    assert own_browser.chromium_binary("darwin", {}, exists=lambda path: path == own, safe_folder=lambda folder: False) == ""


def test_a_user_applications_folder_others_can_write_to_is_not_trusted(tmp_path):
    folder = tmp_path / "Applications"
    folder.mkdir()
    folder.chmod(0o755)
    assert own_browser.user_applications_are_safe(str(folder))
    folder.chmod(0o775)
    assert not own_browser.user_applications_are_safe(str(folder))
    folder.chmod(0o757)
    assert not own_browser.user_applications_are_safe(str(folder))
    assert not own_browser.user_applications_are_safe(str(tmp_path / "missing"))
    plain = tmp_path / "file"
    plain.write_text("x")
    assert not own_browser.user_applications_are_safe(str(plain))


def test_a_user_applications_folder_owned_by_someone_else_is_not_trusted(tmp_path, monkeypatch):
    folder = tmp_path / "Applications"
    folder.mkdir()
    monkeypatch.setattr(own_browser.os, "getuid", lambda: os.stat(folder).st_uid + 1)
    assert not own_browser.user_applications_are_safe(str(folder))


def test_macos_never_looks_for_linux_programs(monkeypatch):
    looked = []
    own_browser.chromium_binary("darwin", {}, which=lambda name: looked.append(name), exists=lambda path: False)
    assert looked == []


def test_a_system_that_cannot_spawn_in_its_own_session_still_starts_the_browser(monkeypatch):
    calls = []

    def spawn(path, arguments, environ, **options):
        calls.append(options)
        if "setsid" in options:
            raise NotImplementedError("setsid")
        return 4242

    monkeypatch.setattr(own_browser.os, "posix_spawn", spawn)
    assert own_browser._spawn_in_own_session(["/bin/true"], []) == 4242
    assert [sorted(options) for options in calls] == [["file_actions", "setsid"], ["file_actions"]]


def test_a_system_that_can_spawn_in_its_own_session_does(monkeypatch):
    calls = []
    monkeypatch.setattr(own_browser.os, "posix_spawn", lambda path, arguments, environ, **options: calls.append(options) or 7)
    assert own_browser._spawn_in_own_session(["/bin/true"], []) == 7
    assert calls[0]["setsid"] is True and len(calls) == 1


@pytest.mark.skipif(os.name != "posix", reason="spawns a real process")
def test_the_real_spawn_path_still_starts_a_process_and_reaps_it():
    process, transport = own_browser.start_with_pipe(["/bin/true"])
    try:
        assert process.wait(10) == 0
    finally:
        transport.close()
