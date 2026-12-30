import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

NOTE_SETTING = "ARTY_MACHINE_FILE"
LIVE_NOTE = "/opt/arty/machine.json"
KIB, MIB = 1024, 1024 * 1024
CARD_COMMAND = ("nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits")
CARD_SECONDS = 15
OTHER_CARDS = "sys/class/drm/card*/device/mem_info_vram_total"
AMD_CARD = "AMD card"
FEWEST_BILLIONS = 7
MIB_PER_BILLION, MIB_BESIDE_THE_MODEL = 600, 2048
FILE_OVERHEAD = 1.2
MEMORY_LEFT_FOR_THE_REST_MB = 4096
ON_THE_CARD, IN_MEMORY, TOO_BIG, TOO_SMALL, NOT_KNOWN = "card", "memory", "too big", "too small", "not known"


class WindowsMemory(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32), ("memory", ctypes.c_uint64), ("others", ctypes.c_uint64 * 6)]


def memory_of_windows_mb() -> int:
    told = WindowsMemory(size=ctypes.sizeof(WindowsMemory))
    is_told = ctypes.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx(ctypes.byref(told))
    return told.memory // MIB if is_told else 0


def memory_of_a_mac_mb() -> int:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // MIB
    except (OSError, ValueError):
        return 0


def memory_mb(root: Path) -> int:
    try:
        lines = (root / "proc/meminfo").read_text().splitlines()
        return next(int(line.split()[1]) // KIB for line in lines if line.startswith("MemTotal:"))
    except (OSError, ValueError, IndexError, StopIteration):
        return ASKED_MEMORY.get(sys.platform, int)()


ASKED_MEMORY = {"darwin": memory_of_a_mac_mb, "win32": memory_of_windows_mb}


def nvidia_cards(run=subprocess.run) -> list[dict]:
    try:
        listed = run(CARD_COMMAND, capture_output=True, text=True, timeout=CARD_SECONDS, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    cards = []
    for line in listed.splitlines():
        name, _, size = line.rpartition(",")
        if size.strip().isdigit():
            cards.append({"name": name.strip(), "memory_mb": int(size)})
    return cards


def amd_cards(root: Path) -> list[dict]:
    cards = []
    for path in sorted(root.glob(OTHER_CARDS)):
        try:
            cards.append({"name": AMD_CARD, "memory_mb": int(path.read_text()) // MIB})
        except (OSError, ValueError):
            continue
    return cards


def free_disk_mb(folder: Path) -> int:
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return shutil.disk_usage(folder).free // MIB


def look(root: Path = Path("/"), data: str = "srv/ai", run=subprocess.run) -> dict:
    return {"system": platform.system(), "processor": platform.machine(), "python": list(sys.version_info[:3]),
            "memory_mb": memory_mb(root), "disk_free_mb": free_disk_mb(root / data), "cards": nvidia_cards(run) or amd_cards(root)}


def noted() -> dict:
    try:
        found = json.loads(Path(os.environ.get(NOTE_SETTING) or LIVE_NOTE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return look()
    return found if isinstance(found, dict) else look()


def card_mb(machine: dict) -> int:
    return max((card["memory_mb"] for card in machine.get("cards") or []), default=0)


def needed_mb(billions: float, size_bytes: int = 0) -> int:
    if size_bytes:
        return int(size_bytes * FILE_OVERHEAD / MIB) + MIB_BESIDE_THE_MODEL
    return int(billions * MIB_PER_BILLION) + MIB_BESIDE_THE_MODEL if billions else 0


def fit(machine: dict, billions: float, size_bytes: int = 0) -> str:
    needed = needed_mb(billions, size_bytes)
    if billions and billions < FEWEST_BILLIONS:
        return TOO_SMALL
    if not needed or not machine.get("memory_mb"):
        return NOT_KNOWN
    if needed <= card_mb(machine):
        return ON_THE_CARD
    return IN_MEMORY if needed <= machine["memory_mb"] - MEMORY_LEFT_FOR_THE_REST_MB else TOO_BIG


def largest_that_fits(machine: dict) -> tuple[int, str]:
    for place, room in ((ON_THE_CARD, card_mb(machine)), (IN_MEMORY, machine.get("memory_mb", 0) - MEMORY_LEFT_FOR_THE_REST_MB)):
        billions = (room - MIB_BESIDE_THE_MODEL) // MIB_PER_BILLION
        if billions >= FEWEST_BILLIONS:
            return billions, place
    return 0, TOO_BIG


def best_of(machine: dict, models: list[dict]) -> str:
    fitting = {place: [model for model in models if model["fit"] == place] for place in (ON_THE_CARD, IN_MEMORY)}
    if fitting[ON_THE_CARD]:
        return max(fitting[ON_THE_CARD], key=lambda model: model["billions"])["name"]
    return min(fitting[IN_MEMORY], key=lambda model: model["billions"])["name"] if fitting[IN_MEMORY] else ""
