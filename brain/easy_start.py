import logging
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import first_run
import secret_scrub
import settings_file
import setup_code
import setup_settings
import setup_state

from engine_bridge import free_port

CODE = Path(__file__).parent
BRIDGE, BRAIN = "engine_bridge.py", "brain.py"
ENGINE_SETTING, ENGINE_KEY_SETTING, BRIDGE_PORT_SETTING = "ARTY_ENGINE_URL", "ARTY_ENGINE_KEY", "ARTY_BRIDGE_PORT"
SHOWS_CODE_SETTING = "ARTY_SHOWS_SETUP_CODE"
KEY_BYTES = 32
SECONDS_TO_END = 20
SECONDS_BETWEEN_LOOKS = 0.5
SECONDS_BETWEEN_WRITES = 5

log = logging.getLogger("brain.easy_start")


class Stopped(Exception):
    pass


def with_a_bridge(environment: dict) -> dict:
    port = free_port()
    return {**environment, BRIDGE_PORT_SETTING: str(port), ENGINE_SETTING: f"http://127.0.0.1:{port}",
            ENGINE_KEY_SETTING: secrets.token_hex(KEY_BYTES)}


def programs(environment: dict) -> tuple[list[str], dict]:
    if environment.get(ENGINE_SETTING):
        return [BRAIN], environment
    return [BRIDGE, BRAIN], with_a_bridge(environment)


def stop(running: list[subprocess.Popen]) -> None:
    for program in running:
        if program.poll() is None:
            program.terminate()
    ends = time.monotonic() + SECONDS_TO_END
    for program in running:
        try:
            program.wait(max(0.0, ends - time.monotonic()))
        except subprocess.TimeoutExpired:
            program.kill()
            program.wait()


def run_together(names: list[str], environment: dict, is_stopping: threading.Event, output=None) -> int:
    running: list[subprocess.Popen] = []
    try:
        for name in names:
            running.append(subprocess.Popen([sys.executable, str(CODE / name)], env=environment, stdout=output, stderr=output))
        while not is_stopping.wait(SECONDS_BETWEEN_LOOKS):
            ended = next((program for program in running if program.poll() is not None), None)
            if ended is not None:
                log.error("%s ended by itself, so everything stops", names[running.index(ended)])
                return ended.returncode or 1
        return 0
    finally:
        stop(running)


def stop_on_a_signal(is_stopping: threading.Event) -> None:
    def note(*_):
        is_stopping.set()
        if not setup_state.is_done():
            raise Stopped
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, note)


def write_the_settings_later(is_stopping: threading.Event) -> None:
    while not is_stopping.wait(SECONDS_BETWEEN_WRITES):
        try:
            setup_settings.bring_up_to_date()
        except settings_file.BusySettingsFile:
            continue
        except (OSError, ValueError) as error:
            log.error("the settings file couldn't be brought up to date: %s", error)
            return
        log.info("the settings file is up to date now")
        return


def bring_settings_up_to_date(is_stopping: threading.Event) -> None:
    try:
        setup_settings.bring_up_to_date()
    except settings_file.BusySettingsFile as error:
        if setup_state.is_done() and not setup_settings.live_file().is_file():
            raise
        log.warning("starting with the settings as they are, and writing what this version adds later: %s", error)
        threading.Thread(target=write_the_settings_later, args=(is_stopping,), daemon=True).start()


def set_up_and_run(is_stopping: threading.Event, output=None) -> int:
    keys = setup_state.keys()
    bring_settings_up_to_date(is_stopping)
    if not setup_state.is_done():
        if os.environ.get(SHOWS_CODE_SETTING) and not setup_state.has_code():
            setup_code.show_new_code()
        secret_scrub.guard_output()
        first_run.serve_until_done(keys[setup_state.APP_KEY_NAME])
    names, environment = programs({**os.environ, **keys})
    return run_together(names, environment, is_stopping, output)


def main() -> int:
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    is_stopping = threading.Event()
    stop_on_a_signal(is_stopping)
    try:
        return set_up_and_run(is_stopping)
    except Stopped:
        return 0


if __name__ == "__main__":
    sys.exit(main())
