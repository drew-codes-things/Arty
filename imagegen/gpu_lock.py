from pathlib import Path

DEFAULT_LOCK_FILE = Path("/root/gpu-lock")
UNNAMED_HOLDER = "an unnamed job"
OWN_AI_OWNER = "own-ai-synth"


def process_exists(pid: int) -> bool:
    return Path(f"/proc/{pid}").exists()


def is_dead_own_ai_holder(text: str, pid_alive=process_exists) -> bool:
    parts = text.split()
    if not parts or parts[0] != OWN_AI_OWNER:
        return False
    pids = [int(part[4:]) for part in parts if part.startswith("pid=") and part[4:].isdigit()]
    return bool(pids) and not pid_alive(pids[0])


class LockUnreadable(Exception):
    pass


class GpuLock:
    def __init__(self, path: Path = DEFAULT_LOCK_FILE, pid_alive=process_exists):
        self.path = Path(path)
        self.pid_alive = pid_alive

    def holder(self) -> str | None:
        try:
            text = self.path.read_text(encoding="utf-8").strip()
        except FileNotFoundError as error:
            if not self.path.parent.is_dir():
                raise LockUnreadable(f"the folder of the GPU lock {self.path} is missing") from error
            return None
        except (OSError, UnicodeDecodeError) as error:
            raise LockUnreadable(f"the GPU lock {self.path} could not be read ({type(error).__name__})") from error
        return None if is_dead_own_ai_holder(text, self.pid_alive) else text

    def holder_name(self) -> str:
        held = self.holder()
        if held is None:
            return ""
        return held.partition(" ")[0] or UNNAMED_HOLDER
