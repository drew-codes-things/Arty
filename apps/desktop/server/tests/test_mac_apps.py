import plistlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import mac_apps, session


def make_app(folder, name, bundle_id=None, plist=True):
    bundle = folder / f"{name}.app"
    contents = bundle / "Contents"
    contents.mkdir(parents=True)
    if plist:
        info = {"CFBundleName": name}
        if bundle_id:
            info["CFBundleIdentifier"] = bundle_id
        (contents / "Info.plist").write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
    return bundle


def test_installed_apps_are_read_from_app_bundles(tmp_path):
    applications = tmp_path / "Applications"
    make_app(applications, "Safari", "com.apple.Safari")
    make_app(applications / "Utilities", "Terminal", "com.apple.Terminal")
    make_app(applications, "Old Thing", plist=False)
    make_app(applications, "Uninstall Old Thing", "com.example.uninstall")
    (applications / "notes.app").write_text("not a bundle")
    entries = mac_apps.installed_apps([applications, tmp_path / "missing"])
    assert set(entries) == {"safari", "terminal", "old thing"}
    assert entries["safari"] == {"id": "com.apple.Safari", "path": applications / "Safari.app", "name": "Safari",
                                 "exec": ""}
    assert entries["old thing"]["id"] == "Old Thing"


def test_a_broken_info_plist_does_not_stop_the_listing(tmp_path):
    bundle = make_app(tmp_path, "Broken", plist=False)
    (bundle / "Contents" / "Info.plist").write_text("<plist><dict><key>")
    assert mac_apps.installed_apps([tmp_path])["broken"]["id"] == "Broken"


def test_apps_inside_app_bundles_are_not_listed(tmp_path):
    outer = make_app(tmp_path, "Outer", "com.example.outer")
    make_app(outer, "Helper", "com.example.helper")
    assert set(mac_apps.installed_apps([tmp_path])) == {"outer"}


def test_the_first_folder_wins_when_an_app_is_in_two(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    make_app(first, "Notes", "com.example.first")
    make_app(second, "Notes", "com.example.second")
    assert mac_apps.installed_apps([first, second])["notes"]["id"] == "com.example.first"


def test_the_users_own_applications_folder_is_searched_too(tmp_path):
    assert mac_apps.application_folders(tmp_path)[-1] == tmp_path / "Applications"


def test_an_app_and_a_link_are_handed_to_open_as_separate_arguments(tmp_path):
    entry = {"path": tmp_path / "Evil $(reboot) `x`; rm -rf ~.app"}
    url = "https://example.com/?q=$(reboot)&x=`id`"
    assert mac_apps.launch_command(entry, url) == ["open", "-a", str(entry["path"]), url]
    assert mac_apps.launch_command(entry) == ["open", "-a", str(entry["path"])]
    assert mac_apps.open_command(url) == ["open", url]


def test_launching_spawns_open_without_a_shell(tmp_path, monkeypatch):
    spawned = []
    monkeypatch.setattr(session, "spawn", lambda command: spawned.append(command) or True)
    entry = {"path": tmp_path / "Safari.app"}
    assert mac_apps.launch(entry, "https://example.com") is True
    assert spawned == [["open", "-a", str(tmp_path / "Safari.app"), "https://example.com"]]
