import re
from pathlib import Path

SETTINGS_APPS = frozenset({"system settings", "system preferences"})
SETTINGS_BUNDLE = "com.apple.systempreferences"
SECRET_BUNDLES = frozenset({"com.apple.keychainaccess", "com.apple.passwords"})
TERMINAL_BUNDLES = frozenset({
    "com.apple.terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty", "dev.warp.warp-stable", "dev.warp.warp",
    "org.alacritty", "io.alacritty", "net.kovidgoyal.kitty", "com.github.wez.wezterm", "co.zeit.hyper"})
TERMINAL_APPS = frozenset({
    "terminal", "iterm2", "iterm", "ghostty", "warp", "alacritty", "kitty", "wezterm", "wezterm-gui", "hyper"})
SYSTEM_PROMPT_PROCESSES = frozenset({"securityagent", "coreautha", "coreservicesuiagent"})
HARMLESS_SETTINGS_PAGES = frozenset({
    "wallpaper", "appearance", "displays", "sound", "notifications", "battery", "energy saver", "control centre",
    "control center", "desktop & dock", "keyboard", "trackpad", "mouse", "screen saver", "menu bar"})
RUNS_SUDO = re.compile(r"(?<![\w-])sudo(?![\w-])", re.I)
SECRET_APP_REFUSAL = "{app} is in front, and that's where their passwords live"
SUDO_REFUSAL = ("Didn't: {app} in front is running sudo, which may be asking for their password. Nothing was done.")
UNNAMED_APP_REFUSAL = ("Didn't: macOS didn't say which app {app} is (it gave no bundle id), so Arty can't tell it "
                       "isn't a password, keychain or settings window. Nothing was done.")
SETTINGS_REFUSAL = ("Didn't: System Settings is in front on a page Arty doesn't know to be harmless (it may be a "
                    "privacy, security or password page, or one whose name Arty can't read). Nothing was done. "
                    "Open the page yourself, or ask for something on Wallpaper, Displays, Sound or another everyday page.")


def _words(*names):
    return r"(?<![\w-])(?:" + "|".join(names) + r")(?![\w-])"


def _run_as_commands(*names):
    return (r"(?:^|[;&|(`]|\b(?:sudo|exec|env|nohup|xargs|time)\b)\s*(?:[^\s;&|(`]*/)?(?:" + "|".join(names)
            + r")(?![\w-])")


_CHANGES_DISKS_OR_BOOT = "|".join([
    r"(?<![\w-])diskutil\s+(?:-\S+\s+)*(?!list(?![\w-])|info(?![\w-]))[\w-]",
    r"(?<![\w-])hdiutil\s+(?:attach|detach|eject|create|convert|resize|burn|erasekeys|makehybrid|mount|unmount)(?![\w-])",
    _words("csrutil", "nvram", "fdesetup", "kmutil", "kextload", "kextunload", "createinstallmedia"),
    _run_as_commands("bless", "asr"),
    r"(?<![\w-])tmutil\s+(?!status(?![\w-])|listbackups(?![\w-])|latestbackup(?![\w-])|destinationinfo(?![\w-])"
    r"|version(?![\w-]))[\w-]",
    r"(?<![\w-])mdutil\s+(?!-s(?![\w-]))\S",
])
_CHANGES_SETTINGS_OR_SERVICES = "|".join([
    r"(?<![\w-])defaults\s+(?:-\S+\s+)*(?:write|delete|import|rename)(?![\w-])",
    r"(?<![\w-])launchctl\s+(?!list(?![\w-])|help(?![\w-])|version(?![\w-]))[\w-]",
    r"(?<![\w-])pmset\s+(?!-g(?![\w-]))\S",
    r"(?<![\w-])scutil\s+--set(?![\w-])",
    r"(?<![\w-])networksetup\s+-(?:set|create|remove|delete|add|switch|import|order)\w*",
    r"(?<![\w-])plutil\s+(?:-\S+\s+)*-(?:convert|insert|replace|remove)(?![\w-])",
    _words("systemsetup", "tccutil", "sysadminctl", "dseditgroup", "softwareupdate", "chflags", "ditto"),
    _run_as_commands("profiles", "installer"),
    r"(?<![\w-])dscl\s+\S+\s+-(?:create|delete|append|merge|passwd|change)\w*",
])
_CHANGES_TRUST_OR_SOFTWARE = "|".join([
    r"(?<![\w-])spctl\s+(?:-\S+\s+)*--(?:master-disable|global-disable|add|remove|enable|disable|reset-default)",
    r"(?<![\w-])xattr\s+(?:-\S+\s+)*-\w*[dcw]",
    r"(?<![\w-])codesign\b[^|;&]*\s(?:-s|--sign|--remove-signature|-f|--force)(?![\w-])",
    r"(?<![\w-])security\s+(?:-\S+\s+)*(?:add|delete|import|set|create|unlock|authorizationdb|trust-settings|install"
    r"|remove|change)[\w-]*",
    r"(?<![\w-])brew\s+(?:-\S+\s+)*(?:install|reinstall|uninstall|remove|rm|upgrade|untap|tap|cleanup|link|unlink"
    r"|services|autoremove|bundle)(?![\w-])",
    r"(?<![\w-])port\s+(?:-\S+\s+)*(?:install|uninstall|upgrade|selfupdate|activate|deactivate)(?![\w-])",
])
_RUNS_SCRIPTS = "|".join([
    _words("osascript"),
    _run_as_commands("automator", "shortcuts", "trash"),
])
_WRITES_INTO_SYSTEM_FOLDERS = r">>?\s*['\"]?/(?:System|Library|Applications|private)(?:/|\b)"

RISKY = re.compile("|".join([
    _CHANGES_DISKS_OR_BOOT, _CHANGES_SETTINGS_OR_SERVICES, _CHANGES_TRUST_OR_SOFTWARE, _RUNS_SCRIPTS,
    _WRITES_INTO_SYSTEM_FOLDERS]), re.I)

_LIBRARY = "Library"
_SUPPORT = "Application Support"


def secret_paths(home):
    library = Path(home) / _LIBRARY
    support = library / _SUPPORT
    return [
        library / "Keychains", library / "Cookies", library / "Safari", library / "Messages", library / "Mail",
        library / "Containers" / "com.apple.Safari", support / "com.apple.TCC", support / "com.apple.sharedfilelist",
        support / "Google" / "Chrome", support / "Chromium", support / "Microsoft Edge", support / "BraveSoftware",
        support / "Vivaldi", support / "com.operasoftware.Opera", support / "Firefox", support / "1Password",
        support / "Bitwarden", support / "KeePassXC", support / "Signal", support / "discord", support / "Slack",
        support / "Telegram Desktop", support / "Code" / "User" / "globalStorage", support / "Arty",
    ]


_ANY_HOME = Path("/")
_LIBRARY_SECRETS = [place.relative_to(_ANY_HOME / _LIBRARY) for place in secret_paths(_ANY_HOME)]
_HOME_PREFIX = r"(?<![\w.-])(?:~[\w.${}-]*|\$\{?home\}?|/users/[^/\s'\"]+)?"


def _place_pattern(parts):
    return "/".join(re.escape(part).replace("\\ ", r"\\?\s+") for part in parts)


def _places_pattern(places):
    return "(?:" + "|".join(_place_pattern(parts) for parts in places) + ")"


_SECRETS_UNDER_LIBRARY = _places_pattern(place.parts for place in _LIBRARY_SECRETS)
_SECRETS_UNDER_SUPPORT = _places_pattern(place.parts[1:] for place in _LIBRARY_SECRETS if place.parts[0] == _SUPPORT)

SECRET_COMMANDS = re.compile(
    r"(?<![\w-])security\s+(?:-\S+\s+)*(?:find-\w+-password|dump-keychain|export|unlock-keychain|set-key-partition-list"
    r"|add-\w+-password|delete-\w+-password)(?![\w-])"
    r"|\.keychain(?:-db)?\b|\btcc\.db\b"
    rf"|{_HOME_PREFIX}/library/{_SECRETS_UNDER_LIBRARY}\b"
    rf"|[\\/]application\\?\s+support[\\/]{_SECRETS_UNDER_SUPPORT}\b", re.I)

DRIVES_INPUT = re.compile(
    r"\bcliclick\b|\bkeystroke\b|\bkey\s+code\s+\{?\d|\bclick\s+at\b|\bCGEvent(?:Post|Create)\w*|\bpyautogui\b|\bpynput\b",
    re.I)

SECRET_APPS = re.compile(
    r"securityagent|coreautha|coreservicesuiagent"
    r"|system (?:settings|preferences)\b.*(?:privacy|security|password|users & groups|lock screen|internet accounts"
    r"|filevault|sharing|device management|profiles|login items)"
    r"|\b(?:terminal|iterm2?)\b.*\bsudo\b", re.I)


def is_secret_bundle(bundle_id):
    return (bundle_id or "").casefold() in SECRET_BUNDLES


def _front_parts(front):
    app, title = front[0] or "", front[1] or ""
    return app.strip().casefold(), title.strip(), (getattr(front, "bundle_id", "") or "").casefold()


def front_refusal(front):
    if not front:
        return None
    app, title, bundle_id = _front_parts(front)
    if bundle_id in SECRET_BUNDLES or app in SYSTEM_PROMPT_PROCESSES:
        return SECRET_APP_REFUSAL.format(app=front[0])
    if not bundle_id:
        return UNNAMED_APP_REFUSAL.format(app=front[0])
    if (bundle_id in TERMINAL_BUNDLES or app in TERMINAL_APPS) and RUNS_SUDO.search(title):
        return SUDO_REFUSAL.format(app=front[0])
    is_settings = bundle_id == SETTINGS_BUNDLE or app in SETTINGS_APPS
    if is_settings and title.casefold() not in HARMLESS_SETTINGS_PAGES:
        return SETTINGS_REFUSAL
    return None
