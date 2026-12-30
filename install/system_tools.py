import errno
import os
import shutil
import subprocess

SYSTEM_PATH, SAFE_FOLDER = "/usr/sbin:/usr/bin:/sbin:/bin", "/"
YES = "yes"
USUAL_WINDOWS_FOLDER, LONGEST_PATH = r"C:\Windows", 260


def full_path(program: str) -> str:
    found = program if os.path.isabs(program) else shutil.which(program, path=SYSTEM_PATH)
    if not found:
        raise FileNotFoundError(errno.ENOENT, "it is not in the folders of the system", program)
    return found


def printable(text: str) -> str:
    return "".join(letter if letter == "\n" or letter.isprintable() else ascii(letter)[1:-1] for letter in text)


def told_that_nobody_is_there(wanted: str) -> str:
    if wanted == YES:
        return "nobody is there to say yes: look at the plan above, then run it again with --yes"
    return f"nobody is there to type \"{wanted}\", and --yes is not enough for that: run it again in a terminal. Nothing was changed"


def without_python_settings() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if not name.upper().startswith("PYTHON")}


def safe_environment() -> dict[str, str]:
    return {**without_python_settings(), "PATH": SYSTEM_PATH}


def run(words, **given) -> subprocess.CompletedProcess:
    return subprocess.run(words, **{"executable": full_path(words[0]), "cwd": SAFE_FOLDER, "env": safe_environment(), **given})


def windows_folder() -> str:
    if os.name != "nt":
        return USUAL_WINDOWS_FOLDER
    import ctypes
    room = ctypes.create_unicode_buffer(LONGEST_PATH)
    if not ctypes.WinDLL("kernel32", use_last_error=True).GetSystemWindowsDirectoryW(room, LONGEST_PATH):
        raise ctypes.WinError(ctypes.get_last_error())
    return room.value


def windows_system_folder() -> str:
    return rf"{windows_folder()}\System32"


def windows_tool(program: str) -> str:
    return rf"{windows_system_folder()}\{program}"


def safe_windows_environment() -> dict[str, str]:
    top = windows_folder()
    return {**without_python_settings(), "PATH": f"{windows_system_folder()};{top}", "SYSTEMROOT": top, "WINDIR": top}
