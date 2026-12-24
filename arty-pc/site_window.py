import contextlib
import json
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import site_gate

START_SECONDS = 20
LOOK_SECONDS = 0.05
MOST_MEMORY_MB = 1024
KILOBYTES = 1024
MEGABYTE = 1024 * 1024
FAMILY_MEMORY = ("RssAnon", "RssShmem")
TOO_MUCH_MEMORY = f"the page used more than {MOST_MEMORY_MB} MB of memory, the most I allow for one check"
ARGUMENTS = (
    "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-extensions",
    "--disable-default-apps", "--disable-background-networking", "--disable-component-update", "--disable-domain-reliability",
    "--disable-back-forward-cache", "--password-store=basic", "--mute-audio",
    f"--gaia-url=https://{site_gate.THE_BROWSER_ITSELF}",
    "--disable-features=MediaRouter,DialMediaRouteProvider,OptimizationHints,Translate,HttpsUpgrades,HttpsFirstBalancedModeAutoEnable")
ONLY_THROUGH_THE_GATE = (
    "--proxy-bypass-list=<-loopback>", "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", "--disable-quic",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp")


def tree_memory(root: int) -> int:
    parents, used = {}, {}
    for status in Path("/proc").glob("[0-9]*/status"):
        try:
            fields = dict(line.split(":", 1) for line in status.read_text().splitlines() if ":" in line)
        except OSError:
            continue
        if "PPid" not in fields:
            continue
        pid = int(status.parent.name)
        parents[pid] = int(fields["PPid"])
        used[pid] = sum(int(fields.get(kind, "0").split()[0]) * KILOBYTES for kind in FAMILY_MEMORY)
    family = {root}
    while more := {pid for pid, parent in parents.items() if parent in family} - family:
        family |= more
    return sum(used.get(pid, 0) for pid in family)


def stop_tree(process: subprocess.Popen) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait(START_SECONDS)


class GradingWindow:
    def __init__(self, binary: str, gate, more_arguments: tuple = (), stop=stop_tree, memory=tree_memory):
        self.binary, self.gate, self.more_arguments, self.stop, self.memory = binary, gate, more_arguments, stop, memory
        self.process = None
        self.port = self.path = ""

    def __enter__(self):
        self.folder = tempfile.TemporaryDirectory(prefix="arty-site-", ignore_cleanup_errors=True)
        try:
            self.keep_downloads_inside()
            self.process = subprocess.Popen(
                [self.binary, f"--user-data-dir={self.folder.name}", *ARGUMENTS, f"--proxy-server={self.gate.url}", *ONLY_THROUGH_THE_GATE,
                 f"--ignore-certificate-errors-spki-list={self.gate.certificate.fingerprint}", *self.more_arguments, "about:blank"],
                env={**os.environ, **dict.fromkeys(("TEMP", "TMP", "TMPDIR"), self.folder.name)}, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            self.port, self.path = self.debugging_address()
        except BaseException:
            self.__exit__()
            raise
        return self

    def keep_downloads_inside(self) -> None:
        settings = Path(self.folder.name) / "Default" / "Preferences"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"download": {"default_directory": str(Path(self.folder.name) / "downloads"), "prompt_for_download": False}}))

    def debugging_address(self) -> tuple[str, str]:
        written, ends = Path(self.folder.name) / "DevToolsActivePort", time.monotonic() + START_SECONDS
        while time.monotonic() < ends and self.process.poll() is None:
            if written.is_file() and len(lines := written.read_text().split()) == 2:
                return lines[0], lines[1]
            time.sleep(LOOK_SECONDS)
        raise RuntimeError("the browser window for grading did not start")

    def __exit__(self, *exception):
        self.close()
        self.folder.cleanup()

    def close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.stop(self.process)

    def trouble(self) -> str:
        return TOO_MUCH_MEMORY if self.memory(self.process.pid) > MOST_MEMORY_MB * MEGABYTE else ""
