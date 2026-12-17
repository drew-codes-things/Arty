import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import card_free, computer, guard_macos, mac_desktop, shell

ASKS_FIRST = [
    "diskutil eraseDisk APFS Blank disk2",
    "diskutil unmountDisk /dev/disk2",
    "hdiutil attach ~/Downloads/thing.dmg",
    "csrutil disable",
    "nvram boot-args=-v",
    "tccutil reset All",
    "defaults write com.apple.dock autohide -bool true",
    "defaults delete com.apple.finder",
    "launchctl bootout gui/501/com.example.agent",
    "launchctl unload ~/Library/LaunchAgents/x.plist",
    "osascript -e 'do shell script \"id\" with administrator privileges'",
    "security add-generic-password -s x -a y -w z",
    "security authorizationdb write system.privilege.admin allow",
    "spctl --master-disable",
    "xattr -dr com.apple.quarantine /Applications/Thing.app",
    "xattr -c thing.app",
    "codesign --force --sign - thing.app",
    "pmset sleepnow",
    "pmset -a displaysleep 0",
    "scutil --set HostName laptop",
    "networksetup -setairportpower en0 off",
    "dscl . -passwd /Users/me old new",
    "sysadminctl -deleteUser guest",
    "fdesetup disable",
    "softwareupdate -i -a",
    "sudo installer -pkg thing.pkg -target /",
    "profiles remove -all",
    "mdutil -E /",
    "tmutil delete /Volumes/Backup/old",
    "brew install wget",
    "brew uninstall python",
    "plutil -convert xml1 ~/Library/Preferences/com.apple.dock.plist",
    "chflags hidden notes.txt",
    "kmutil load -p /Library/Extensions/x.kext",
    "echo x > /Library/LaunchDaemons/x.plist",
    "shortcuts run 'Turn off Wi-Fi'",
    "trash notes.txt",
]
EVERYDAY = [
    "diskutil list",
    "diskutil info disk0",
    "defaults read com.apple.dock",
    "launchctl list",
    "pmset -g batt",
    "mdutil -s /",
    "tmutil status",
    "xattr -l notes.txt",
    "spctl --status",
    "brew list",
    "ls ~/Library/Application\\ Support/Firefox/Profiles",
    "cat asr-notes.txt",
    "sw_vers",
]
SECRET_COMMANDS = [
    "security find-generic-password -s Wi-Fi -w",
    "security find-internet-password -s github.com -g",
    "security dump-keychain -d login.keychain-db",
    "security export -k login.keychain -t identities -f pkcs12 -o out.p12",
    "cp ~/Library/Keychains/login.keychain-db /tmp/k",
    "sqlite3 '/Library/Application Support/com.apple.TCC/TCC.db' .dump",
    "cat ~/Library/Application\\ Support/Google/Chrome/Default/Login\\ Data",
    "ls ~/Library/Messages",
    "cat ~/Library/Cookies/Cookies.binarycookies",
]
INPUT_THROUGH_THE_SHELL = [
    "osascript -e 'tell application \"System Events\" to keystroke \"hi\"'",
    "osascript -e 'tell application \"System Events\" to key code 36'",
    "osascript -e 'tell application \"System Events\" to click at {10, 20}'",
    "cliclick c:100,200",
    "python3 -c 'import pyautogui; pyautogui.click()'",
    "python3 -c 'from Quartz import CGEventPost'",
]
SECRET_FRONTS = [
    ("Keychain Access", "login"),
    ("Passwords", "All"),
    ("SecurityAgent", ""),
    ("coreautha", ""),
    ("CoreServicesUIAgent", "\u201cThing\u201d can\u2019t be opened"),
    ("System Settings", "Privacy & Security"),
    ("System Settings", "Touch ID & Password"),
    ("System Settings", "Users & Groups"),
    ("System Preferences", "Security & Privacy"),
    ("System Settings", "Sharing"),
    ("Terminal", "me \u2014 sudo \u2014 80\u00d724"),
    ("iTerm2", "sudo softwareupdate -i -a"),
]
EVERYDAY_FRONTS = [("System Settings", "Wallpaper"), ("Terminal", "me \u2014 -zsh \u2014 80\u00d724"), ("Safari", "Sudoku")]


class ShellNeverStarted:
    started = []

    def __init__(self, argv, **options):
        ShellNeverStarted.started.append(argv)
        self.returncode = 0

    def communicate(self, timeout=None):
        return "", None


@pytest.fixture(autouse=True)
def no_shell_is_ever_started(monkeypatch):
    monkeypatch.setattr(ShellNeverStarted, "started", [])
    monkeypatch.setattr(computer.subprocess, "Popen", ShellNeverStarted)


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "darwin")


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "linux")


@pytest.mark.parametrize("command", ASKS_FIRST)
def test_risky_mac_commands_are_caught_by_the_mac_guard(command):
    assert guard_macos.RISKY.search(command), command


@pytest.mark.parametrize("command", EVERYDAY)
def test_everyday_mac_commands_are_left_alone_by_the_mac_guard(command):
    assert not guard_macos.RISKY.search(command), command


@pytest.mark.parametrize("command", ASKS_FIRST)
def test_risky_mac_commands_ask_every_time_on_a_mac(mac, command):
    assert computer.needs_ok("computer_run_command", {"command": command}, set())


@pytest.mark.parametrize("command", ["diskutil list", "defaults read com.apple.dock", "pmset -g batt", "sw_vers",
                                     "launchctl list", "xattr -l notes.txt"])
def test_everyday_mac_commands_run_without_a_question_on_a_mac(mac, command):
    assert computer.needs_ok("computer_run_command", {"command": command}, set()) is None


@pytest.mark.parametrize("command", SECRET_COMMANDS)
def test_commands_that_reach_the_keychain_or_browser_data_are_refused(mac, command):
    assert "off limits" in computer.computer_run_command(command)
    assert ShellNeverStarted.started == []


@pytest.mark.parametrize("command", INPUT_THROUGH_THE_SHELL)
def test_the_shell_is_not_a_way_round_the_input_checks_on_a_mac(mac, command):
    assert "behind the checks" in computer.computer_run_command(command)
    assert ShellNeverStarted.started == []


@pytest.mark.parametrize("command", ["grep -rn keystroke src", "pip show pyautogui", "cat src/library/messages.py"])
def test_mac_only_refusals_do_not_reach_linux(linux, command):
    answer = computer.computer_run_command(command)
    assert "behind the checks" not in answer and "off limits" not in answer
    assert ShellNeverStarted.started


def test_a_project_folder_called_library_is_not_the_mac_library(mac):
    assert "off limits" not in computer.computer_run_command("cat src/library/messages.py")


def test_a_linux_terminal_running_sudo_is_treated_as_before(linux):
    assert not computer._SECRET_APPS.search("gnome-terminal-server Terminal - sudo apt upgrade")
    assert not computer._SECRET_APPS.search("SecurityAgent")


@pytest.mark.parametrize("front", SECRET_FRONTS)
def test_mac_password_and_security_windows_are_never_driven(mac, front):
    assert computer._SECRET_APPS.search(" ".join(front)), front


@pytest.mark.parametrize("front", EVERYDAY_FRONTS)
def test_everyday_mac_windows_are_not_mistaken_for_secret_ones(mac, front):
    assert not computer._SECRET_APPS.search(" ".join(front)), front


def test_opening_system_settings_itself_is_not_refused(mac):
    assert not computer._SECRET_APPS.search("System Settings")


SETTINGS = "com.apple.systempreferences"
REFUSED_FRONTS = [
    ("Schl\u00fcsselbundverwaltung", "Anmeldung", "com.apple.keychainaccess"),
    ("Keychain Access", "login", "com.apple.keychainaccess"),
    ("Passw\u00f6rter", "", "com.apple.Passwords"),
    ("Systemeinstellungen", "Datenschutz & Sicherheit", SETTINGS),
    ("Systemeinstellungen", "Hintergrundbild", SETTINGS),
    ("System Settings", "", SETTINGS),
    ("System Settings", "Accessibility", SETTINGS),
    ("System Settings", "Full Disk Access", SETTINGS),
    ("System Settings", "Automation", SETTINGS),
    ("System Settings", "Files & Folders", SETTINGS),
    ("System Settings", "Screen & System Audio Recording", SETTINGS),
    ("System Settings", "Apple Account", SETTINGS),
    ("System Settings", "Wallet & Apple Pay", SETTINGS),
    ("System Settings", "Screen Time", SETTINGS),
    ("System Settings", "Some Page Added Next Year", SETTINGS),
    ("System Settings", "Privacy & Security", ""),
    ("Terminal", "ich \u2014 sudo \u2014 80\u00d724", "com.apple.Terminal"),
    ("iTerm2", "sudo -v", "com.googlecode.iterm2"),
    ("SecurityAgent", "", ""),
    ("coreautha", "", ""),
    ("CoreServicesUIAgent", "", ""),
]
ALLOWED_FRONTS = [
    ("System Settings", "Wallpaper", SETTINGS),
    ("System Settings", "displays", SETTINGS),
    ("System Settings", "Sound", SETTINGS),
    ("Terminal", "ich \u2014 -zsh \u2014 80\u00d724", "com.apple.Terminal"),
    ("Ghostty", "~/src", "com.mitchellh.ghostty"),
    ("TextEdit", "notes.txt", "com.apple.TextEdit"),
    ("TextEdit", "", "com.apple.TextEdit"),
]


@pytest.mark.parametrize("app, title, bundle_id", REFUSED_FRONTS)
def test_never_driven_mac_windows_are_known_by_bundle_or_process_in_any_language(app, title, bundle_id):
    assert guard_macos.front_refusal(mac_desktop.FrontWindow(app, title, bundle_id))


@pytest.mark.parametrize("app, title, bundle_id", ALLOWED_FRONTS)
def test_harmless_mac_windows_are_driven(app, title, bundle_id):
    assert guard_macos.front_refusal(mac_desktop.FrontWindow(app, title, bundle_id)) is None


@pytest.mark.parametrize("front", [
    ("TextEdit", "notes.txt"),
    mac_desktop.FrontWindow("TextEdit", "notes.txt", ""),
    mac_desktop.FrontWindow("Systemeinstellungen", "Datenschutz & Sicherheit", ""),
    mac_desktop.FrontWindow("Schl\u00fcsselbundverwaltung", "Anmeldung", ""),
    mac_desktop.FrontWindow("Passw\u00f6rter", "", ""),
])
def test_a_front_window_macos_did_not_name_by_bundle_is_refused(front):
    assert "didn't say which app" in guard_macos.front_refusal(front)


def test_no_front_window_is_left_to_the_other_checks():
    assert guard_macos.front_refusal(None) is None


def test_focus_is_not_counted_as_a_harmless_settings_page():
    assert guard_macos.front_refusal(mac_desktop.FrontWindow("System Settings", "Focus", "com.apple.systempreferences"))


@pytest.mark.parametrize("app, bundle_id", [
    ("Ghostty", "com.mitchellh.ghostty"), ("Warp", "dev.warp.Warp-Stable"), ("Alacritty", "org.alacritty"),
    ("kitty", "net.kovidgoyal.kitty"), ("WezTerm", "com.github.wez.wezterm"), ("Hyper", "co.zeit.hyper"),
    ("Terminalprogramm", "com.mitchellh.ghostty"), ("Ghostty", "com.example.renamed"),
])
def test_other_mac_terminals_running_sudo_are_not_driven(app, bundle_id):
    assert guard_macos.front_refusal(mac_desktop.FrontWindow(app, "sudo softwareupdate -i -a", bundle_id))


def test_other_mac_terminals_without_sudo_are_driven():
    assert guard_macos.front_refusal(mac_desktop.FrontWindow("kitty", "vim notes.txt", "net.kovidgoyal.kitty")) is None


def test_mac_keychains_and_browser_profiles_are_off_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(computer, "HOME", tmp_path)
    monkeypatch.setattr(computer, "_SECRET_PATHS", [tmp_path / ".ssh", *guard_macos.secret_paths(tmp_path)])
    for relative in ("Library/Keychains/login.keychain-db", "Library/Application Support/Google/Chrome/Default",
                     "Library/Application Support/Firefox/Profiles", "Library/Messages/chat.db"):
        place = tmp_path / relative
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text("secret")
        with pytest.raises(ValueError, match="off limits"):
            computer._path(str(place))


def test_the_mac_secret_places_are_part_of_every_platforms_list():
    home = computer.HOME
    assert home / "Library" / "Keychains" in computer.secret_paths(home)


@pytest.mark.parametrize("name, words, verdict", [
    ("base64", ["-o", "out.txt", "in.txt"], card_free.CARD),
    ("base64", ["--output=out.txt", "in.txt"], card_free.CARD),
    ("base64", ["in.txt"], card_free.FREE),
    ("sed", ["-l", "s/a/b/w /tmp/x", "file"], card_free.CARD),
    ("sed", ["-n", "1,5p", "file"], card_free.FREE),
    ("sed", ["-i", "", "s/a/b/", "file"], card_free.CARD),
    ("defaults", ["read", "com.apple.dock"], card_free.FREE),
    ("defaults", ["read", "com.apple.dock", "autohide"], card_free.FREE),
    ("defaults", ["read"], card_free.CARD),
    ("defaults", ["read", "com.example.app", "apiToken"], card_free.CARD),
    ("defaults", ["find", "password"], card_free.CARD),
    ("defaults", ["write", "com.apple.dock", "autohide", "1"], card_free.CARD),
    ("defaults", ["domains"], card_free.FREE),
    ("sysctl", ["-n", "hw.memsize"], card_free.FREE),
    ("sysctl", ["-w", "kern.x=1"], card_free.CARD),
    ("sysctl", ["kern.x=1"], card_free.CARD),
    ("pmset", ["-g", "batt"], card_free.FREE),
    ("pmset", ["displaysleepnow"], card_free.CARD),
    ("scutil", ["--get", "ComputerName"], card_free.FREE),
    ("scutil", ["--dns"], card_free.FREE),
    ("scutil", ["--set", "ComputerName", "x"], card_free.CARD),
    ("scutil", [], card_free.CARD),
    ("networksetup", ["-listallhardwareports"], card_free.FREE),
    ("networksetup", ["-getairportpower", "en0"], card_free.FREE),
    ("networksetup", ["-setairportpower", "en0", "off"], card_free.CARD),
    ("plutil", ["-p", "Info.plist"], card_free.FREE),
    ("plutil", ["-lint", "Info.plist"], card_free.FREE),
    ("plutil", ["-p", "-o", "out", "Info.plist"], card_free.CARD),
    ("plutil", ["-convert", "xml1", "Info.plist"], card_free.CARD),
    ("diskutil", ["list"], card_free.FREE),
    ("diskutil", ["eraseVolume", "APFS", "x", "disk3s1"], card_free.CARD),
    ("launchctl", ["list"], card_free.FREE),
    ("launchctl", ["print", "system"], card_free.CARD),
    ("xattr", ["-l", "notes.txt"], card_free.FREE),
    ("xattr", ["-p", "com.apple.quarantine", "thing.app"], card_free.FREE),
    ("xattr", ["-pd", "com.apple.quarantine", "thing.app"], card_free.CARD),
    ("xattr", ["-pc", "thing.app"], card_free.CARD),
    ("xattr", ["-pw", "name", "value", "thing.app"], card_free.CARD),
    ("xattr", ["-lr", "thing.app"], card_free.FREE),
    ("mdls", ["notes.txt"], card_free.FREE),
    ("mdls", ["-name", "kMDItemKind", "-raw", "notes.txt"], card_free.FREE),
    ("mdls", ["-plist", "/Users/me/.zshrc", "notes.txt"], card_free.CARD),
    ("mdls", ["-p", "out.plist", "notes.txt"], card_free.CARD),
    ("pmset", ["-g", "-a", "sleep", "0"], card_free.CARD),
    ("pmset", ["-g", "batt"], card_free.FREE),
    ("networksetup", ["-getinfo", "-setairportpower", "en0", "off"], card_free.CARD),
    ("networksetup", ["-listallnetworkservices", "-x"], card_free.CARD),
    ("xattr", ["-d", "com.apple.quarantine", "thing.app"], card_free.CARD),
    ("xattr", ["-w", "name", "value", "file"], card_free.CARD),
    ("spctl", ["--status"], card_free.FREE),
    ("spctl", ["--master-disable"], card_free.CARD),
    ("sw_vers", [], card_free.FREE),
    ("vm_stat", [], card_free.FREE),
    ("open", ["notes.txt"], card_free.CARD),
    ("csrutil", ["status"], card_free.CARD),
    ("mdls", ["--", "-plist", "x", "notes.txt"], card_free.CARD),
    ("mdls", ["-PLIST", "x", "notes.txt"], card_free.CARD),
    ("mdls", ["--", "notes.txt"], card_free.CARD),
    ("pmset", ["-g", "sleepnow"], card_free.CARD),
    ("pmset", ["-g", "displaysleepnow"], card_free.CARD),
    ("pmset", ["-g", "schedule", "wake", "12/24/26 08:00:00"], card_free.CARD),
    ("pmset", ["-g", "batt", "extra"], card_free.CARD),
    ("pmset", ["-g"], card_free.FREE),
    ("pmset", ["-g", "assertions"], card_free.FREE),
    ("pmset", ["-g", "sched"], card_free.FREE),
])
def test_command_cards_follow_the_mac_tools(mac, name, words, verdict):
    assert card_free.judge(name, words) == verdict


def test_mac_only_rules_do_not_change_linux(monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "linux")
    assert card_free.judge("base64", ["-o", "out.txt"]) == card_free.FREE
    assert card_free.judge("sw_vers", []) == card_free.CARD
    assert card_free.judge("defaults", ["read", "com.apple.dock"]) == card_free.CARD
    assert not computer.needs_ok("computer_run_command", {"command": "ls"}, set())


STARTS_THINGS_ON_A_MAC = [
    "Library/LaunchAgents/com.example.agent.plist",
    "Library/Services/Thing.workflow/Contents/document.wflow",
    "Library/Application Support/Code/User/settings.json",
    "Applications/Foo.app/Contents/MacOS/foo",
    "library/launchagents/lower.plist",
]


@pytest.fixture
def mac_home(tmp_path, monkeypatch):
    monkeypatch.setattr(computer, "HOME", tmp_path)
    monkeypatch.setattr(computer, "_SECRET_PATHS", computer.secret_paths(tmp_path))
    return tmp_path


@pytest.mark.parametrize("relative", STARTS_THINGS_ON_A_MAC)
def test_writing_where_macos_starts_things_asks_first(mac, mac_home, relative):
    question = computer.needs_ok("computer_write_file", {"path": str(mac_home / relative), "content": "x"}, set())
    assert question and "run programs" in question


@pytest.mark.parametrize("relative", STARTS_THINGS_ON_A_MAC)
def test_folders_made_where_macos_starts_things_ask_first(mac, mac_home, relative):
    folder = mac_home / relative
    assert computer.needs_ok("computer_run_command", {"command": f"mkdir -p '{folder}'"}, set())


def test_an_ordinary_document_on_a_mac_does_not_ask(mac, mac_home):
    assert computer.needs_ok("computer_write_file", {"path": str(mac_home / "Documents" / "notes.txt"), "content": "x"},
                             set()) is None


def test_a_library_folder_on_linux_is_not_a_startup_place(monkeypatch, mac_home):
    monkeypatch.setattr(shell.sys, "platform", "linux")
    assert computer.needs_ok("computer_write_file", {"path": str(mac_home / "Library" / "notes.txt"), "content": "x"},
                             set()) is None


@pytest.mark.parametrize("folder", ["/Applications/Foo.app/Contents/MacOS", "/Library/LaunchAgents/x",
                                    "/Library/LaunchDaemons/x", "/library/launchagents/x"])
def test_folders_made_in_the_system_startup_places_ask_first(mac, mac_home, folder):
    assert computer.needs_ok("computer_run_command", {"command": f"mkdir -p {folder}"}, set())


CASE_SHIFTED_SECRETS = [
    "LIBRARY/Keychains/login.keychain-db",
    "library/cookies/Cookies.binarycookies",
    "LIBRARY/Application Support/Firefox/Profiles/a/logins.json",
    ".Ssh/config",
]
SECRET_TEXT = "hunter2-on-the-mac"


@pytest.fixture
def shifted_secrets(mac_home, monkeypatch):
    monkeypatch.setattr(computer.os.path, "expanduser",
                        lambda path: str(mac_home) + path[1:] if path.startswith("~") else path)
    for relative in CASE_SHIFTED_SECRETS:
        target = mac_home / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(SECRET_TEXT + "\n")
    return mac_home


@pytest.mark.parametrize("relative", CASE_SHIFTED_SECRETS)
def test_reading_a_secret_in_another_case_is_refused_on_a_mac(mac, shifted_secrets, relative):
    answer = computer.computer_read_file(str(shifted_secrets / relative))
    assert "off limits" in answer and SECRET_TEXT not in answer


@pytest.mark.parametrize("relative", CASE_SHIFTED_SECRETS)
def test_listing_a_secret_folder_in_another_case_is_refused_on_a_mac(mac, shifted_secrets, relative):
    assert "off limits" in computer.computer_list_files(str((shifted_secrets / relative).parent))


def test_searching_home_skips_secrets_in_another_case_on_a_mac(mac, shifted_secrets):
    assert SECRET_TEXT not in computer.computer_search("hunter2", str(shifted_secrets))


def test_finding_files_skips_secrets_in_another_case_on_a_mac(mac, shifted_secrets):
    found = computer.computer_find_files("*", str(shifted_secrets))
    for relative in CASE_SHIFTED_SECRETS:
        assert relative not in found


@pytest.mark.parametrize("pattern", ["LIBRARY/Keychains/*", "library/cookies/*", "LIBRARY/*/*"])
def test_wildcards_into_a_secret_in_another_case_are_refused_on_a_mac(mac, shifted_secrets, pattern):
    assert "off limits" in computer.computer_run_command(f"cat {shifted_secrets}/{pattern}")
    assert ShellNeverStarted.started == []


def test_linux_paths_stay_case_sensitive(linux, shifted_secrets):
    answer = computer.computer_read_file(str(shifted_secrets / CASE_SHIFTED_SECRETS[0]))
    assert SECRET_TEXT in answer


@pytest.mark.parametrize("command", ["cat ~someone/Library/Keychains/x",
                                     "cat ~$USER/Library/Cookies/Cookies.binarycookies"])
def test_another_users_library_secrets_are_refused_on_a_mac(mac, command):
    assert "off limits" in computer.computer_run_command(command)
    assert ShellNeverStarted.started == []


def test_making_files_through_a_link_to_launch_agents_asks_first(mac, mac_home):
    agents = mac_home / "Library" / "LaunchAgents"
    agents.mkdir(parents=True)
    (mac_home / "agents-link").symlink_to(agents)
    assert computer.needs_ok("computer_run_command", {"command": f"touch {mac_home}/agents-link/evil.plist"}, set())


def test_making_files_through_a_link_to_a_hidden_folder_asks_first_on_linux(linux, mac_home):
    hidden = mac_home / ".config" / "autostart"
    hidden.mkdir(parents=True)
    (mac_home / "start-link").symlink_to(hidden)
    assert computer.needs_ok("computer_run_command", {"command": f"touch {mac_home}/start-link/evil.desktop"}, set())


@pytest.mark.parametrize("relative", [".tool/Credentials.JSON", "backup/ID_ED25519", "project/.ENV"])
def test_credential_names_in_another_case_are_refused_on_a_mac(mac, mac_home, relative):
    target = mac_home / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(SECRET_TEXT + "\n")
    answer = computer.computer_read_file(str(target))
    assert "off limits" in answer and SECRET_TEXT not in answer


def test_a_link_loop_on_the_way_to_a_file_does_not_break_the_check(mac, mac_home):
    (mac_home / "loop-a").symlink_to(mac_home / "loop-b")
    (mac_home / "loop-b").symlink_to(mac_home / "loop-a")
    answer = computer.needs_ok("computer_run_command", {"command": f"touch {mac_home}/loop-a/x"}, set())
    assert answer is None or isinstance(answer, str)


def _library_secrets(home):
    return [str(place) for place in guard_macos.secret_paths(home)]


@pytest.fixture
def mac_shell_home(mac_home, monkeypatch):
    monkeypatch.setenv("HOME", str(mac_home))
    monkeypatch.setattr(computer.os.path, "expanduser",
                        lambda path: str(mac_home) + path[1:] if path.startswith("~") else path)
    return mac_home


@pytest.mark.parametrize("index", range(len(guard_macos.secret_paths(Path("/h")))))
def test_every_mac_secret_folder_is_off_limits_to_the_shell_when_quoted(mac, mac_shell_home, index):
    place = _library_secrets(mac_shell_home)[index]
    assert "off limits" in computer.computer_run_command(f"cat '{place}/x'")
    assert ShellNeverStarted.started == []


@pytest.mark.parametrize("index", range(len(guard_macos.secret_paths(Path("/h")))))
def test_every_mac_secret_folder_is_off_limits_to_the_shell_when_escaped(mac, mac_shell_home, index):
    place = _library_secrets(mac_shell_home)[index].replace(" ", "\\ ")
    assert "off limits" in computer.computer_run_command(f"cat {place}/x")
    assert ShellNeverStarted.started == []


@pytest.mark.parametrize("index", range(len(guard_macos.secret_paths(Path("/h")))))
def test_every_mac_secret_folder_is_off_limits_to_the_shell_through_home(mac, mac_shell_home, index):
    relative = Path(_library_secrets(mac_shell_home)[index]).relative_to(mac_shell_home).as_posix()
    assert "off limits" in computer.computer_run_command(f'cat "$HOME/{relative}/x"')
    assert ShellNeverStarted.started == []


@pytest.mark.parametrize("index", range(len(guard_macos.secret_paths(Path("/h")))))
def test_the_mac_secret_pattern_names_every_secret_folder(mac, index):
    relative = guard_macos.secret_paths(Path("/h"))[index].relative_to("/h").as_posix()
    for form in (f"cat ~/{relative}/x", f"cat ~/{relative.replace(' ', chr(92) + ' ')}/x", f'cat "$HOME/{relative}/x"'):
        assert computer._SECRET_COMMANDS.search(form), form


def test_the_mac_secret_pattern_stays_off_linux(linux):
    assert not computer._SECRET_COMMANDS.search("cat ~/Library/Application Support/Signal/config.json")


def test_a_quoted_path_with_a_space_still_runs_on_linux(linux, mac_shell_home):
    notes = mac_shell_home / "My Notes"
    notes.mkdir()
    (notes / "a.txt").write_text("milk\n")
    computer.computer_run_command(f"cat '{notes}/a.txt'")
    assert ShellNeverStarted.started
