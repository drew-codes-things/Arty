import subprocess
import threading
import time

NVIDIA_SMI = "nvidia-smi"
FREE_MEMORY_QUERY = ("--query-gpu=memory.free", "--format=csv,noheader,nounits")
SMI_TIMEOUT_SECONDS = 10


class VramUnknown(Exception):
    pass


class NoNvidiaSmi(VramUnknown):
    pass


def free_vram_mb(gpu_index: int, run=subprocess.run, timeout: float = SMI_TIMEOUT_SECONDS) -> int:
    try:
        answer = run([NVIDIA_SMI, *FREE_MEMORY_QUERY, "-i", str(gpu_index)], capture_output=True, text=True,
                     timeout=timeout, check=False)
    except FileNotFoundError as error:
        raise NoNvidiaSmi(f"{NVIDIA_SMI} is not installed") from error
    except (OSError, subprocess.TimeoutExpired) as error:
        raise VramUnknown(f"{NVIDIA_SMI} did not answer: {type(error).__name__}") from error
    reading = answer.stdout.strip()
    if answer.returncode != 0 or not reading.isdigit():
        raise VramUnknown(f"{NVIDIA_SMI} gave no free memory reading for GPU {gpu_index}")
    return int(reading)


class CachedReading:
    def __init__(self, read, seconds: float, clock=time.monotonic):
        self.read, self.seconds, self.clock = read, seconds, clock
        self.lock = threading.Lock()
        self.taken_at = None
        self.value = None

    def current(self):
        with self.lock:
            now = self.clock()
            if self.taken_at is None or now - self.taken_at >= self.seconds:
                self.value = self.read()
                self.taken_at = now
            return self.value
