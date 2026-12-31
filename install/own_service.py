import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import behind_links
import data_places
import home_check
import setup_code
import system_tools

RECORD_VERSION = 1
ACCOUNT_FOLDERS = ("brain/state", "brain/files", "brain/shares", "brain/live-settings", "memory", "secrets/brain", "cache")
SHARED_FOLDERS = ("brain", "secrets")
SETUP_DONE = "secrets/brain/setup-done.json"
READ_BY_THE_ACCOUNT = "memory"
USUAL_PORT = 8081
SECONDS_TO_ANSWER, SECONDS_TO_STOP, SECONDS_BETWEEN_LOOKS = 90, 60, 1.0
LEAST_DISK_MB, BYTES_PER_MB = 1024, 1024 * 1024
MOST_NAMED = 20
RELEASE_NAME = re.compile(r"[0-9a-f]{16}")
INSTALLING, REMOVING = "installing", "removing"
YES, DELETE_WORDS = system_tools.YES, "delete my data"
WAY_OUT_OF_A_SETUP = "Run the installer again if Arty does not answer now: it starts Arty, and shows a new code if the setup pages are open"


class Failed(Exception):
    pass


@dataclass(frozen=True)
class Step:
    told: str
    words: tuple[str, ...] = ()
    does: Callable[[], None] | None = None
    may_fail: bool = False
    rights_of: tuple[str, ...] = ()


@dataclass(frozen=True)
class Copy:
    files: dict[str, bytes]
    release: str


@dataclass
class OwnService:
    copy: Copy
    answers: Callable[[int], bool]
    root: Path
    run: Callable = subprocess.run
    says: Callable = print
    python: str = sys.executable
    is_here: bool = True
    clock: object = field(default=time)

    SYSTEM = HOME = DATA = ACCOUNT = COMMAND = INSTALL_COMMAND = INSTALLER = ""
    TOLD_OF_A_LINK = "{place}, where a link in your data leads and which holds files of Arty's account. The link is {link}"
    MAKING_WAY = "move what is named above away, or give it to your own account"
    OLDEST_PYTHON = (3, 12)

    def at(self, path: str) -> Path:
        return self.root / path

    def shown(self, path: str) -> str:
        return f"/{path}"

    def as_typed(self, words: tuple[str, ...]) -> str:
        raise NotImplementedError

    def is_elevated(self) -> bool:
        raise NotImplementedError

    def strangers_in_the_way(self) -> list[str]:
        raise NotImplementedError

    def system_stops(self) -> list[str]:
        raise NotImplementedError

    def system_warnings(self) -> list[str]:
        return []

    def account_steps(self) -> list[Step]:
        raise NotImplementedError

    def rights_steps(self) -> list[Step]:
        raise NotImplementedError

    def service_steps(self, release: str, port: int) -> list[Step]:
        raise NotImplementedError

    def service_files(self, release: str, port: int) -> dict[str, str]:
        raise NotImplementedError

    def stop_steps(self) -> list[Step]:
        raise NotImplementedError

    def forget_service_steps(self) -> list[Step]:
        raise NotImplementedError

    def forget_account_steps(self) -> list[Step]:
        raise NotImplementedError

    def before_the_data_steps(self) -> list[Step]:
        return []

    def missing_right(self) -> str:
        return ""

    def stops_of_a_full_removal(self) -> list[str]:
        return [missing] if (missing := self.missing_right()) else []

    def what_is_stopped(self) -> str:
        raise NotImplementedError

    def is_a_strangers(self, place: Path) -> bool:
        raise NotImplementedError

    def run_setup_code(self, *words: str) -> str:
        raise NotImplementedError

    def homes(self) -> list[str]:
        raise NotImplementedError

    def answer_of_the_account(self, own: str, places: list[str]) -> dict:
        raise NotImplementedError

    def account_in_an_answer(self):
        raise NotImplementedError

    def safe_folder(self) -> str:
        return system_tools.SAFE_FOLDER

    def safe_environment(self) -> dict[str, str]:
        return system_tools.safe_environment()

    def asks(self, *words: str) -> tuple[int, str]:
        if not self.is_here:
            return 1, ""
        try:
            done = self.run(words, text=True, errors="replace", capture_output=True, stdin=subprocess.DEVNULL, cwd=self.safe_folder(), env=self.safe_environment())
        except OSError as error:
            raise Failed(f"{words[0]} could not be started ({error.strerror})") from None
        return done.returncode, f"{done.stdout or ''}{done.stderr or ''}"

    def command(self, *words: str, may_fail: bool = False) -> str:
        code, said = self.asks(*words)
        if code and not may_fail:
            raise Failed(f"{self.as_typed(words)} failed: {said.strip() or 'no details given'}")
        return said

    def carry_out(self, steps: list[Step]) -> None:
        for step in steps:
            self.refuse_links(step.rights_of)
            if step.words:
                self.command(*step.words, may_fail=step.may_fail)
            if step.does:
                step.does()

    def show_steps(self, steps: list[Step]) -> None:
        for number, step in enumerate(steps, 1):
            self.says(f"  {number}. {step.told}")
            if step.words:
                self.says(f"     {self.as_typed(step.words)}")

    def record(self) -> dict:
        place = self.at(f"{self.HOME}/install.json")
        if not os.path.lexists(place):
            return {}
        try:
            found = json.loads(place.read_text(encoding="utf-8")) if not behind_links.is_a_way_out(place) else None
        except (OSError, ValueError):
            found = None
        if not is_sound(found) or found["system"] != self.SYSTEM:
            raise Failed(f"{self.shown(f'{self.HOME}/install.json')}, the list of what this installer made, can't be read or trusted, so nothing was changed")
        return found

    def remember(self, **changes) -> None:
        kept = {**self.record(), "version": RECORD_VERSION, "system": self.SYSTEM, **changes}
        self.replace(f"{self.HOME}/install.json", json.dumps({name: value for name, value in kept.items() if value is not None}, indent=2) + "\n")

    def replace(self, path: str, text: str, mode: int = 0o644) -> None:
        place = self.at(path)
        temporary = beside(place)
        temporary.unlink(missing_ok=True)
        temporary.write_text(text, encoding="utf-8", newline="")
        temporary.chmod(mode)
        os.replace(temporary, place)

    def write(self, path: str, text: str, mode: int = 0o644) -> None:
        self.refuse_a_changed_file(path)
        marks = self.record().get("written", {})
        self.remember(written={**marks, path: [*marks.get(path, []), mark_of(text)]})
        self.replace(path, text, mode)
        self.remember(written={**marks, path: [mark_of(text)]})

    def is_changed(self, path: str) -> bool:
        place = self.at(path)
        if not os.path.lexists(place):
            return False
        is_plain = place.is_file() and not behind_links.is_a_way_out(place)
        return not is_plain or hashlib.sha256(place.read_bytes()).hexdigest() not in self.record().get("written", {}).get(path, [])

    def refuse_a_changed_file(self, path: str) -> None:
        if self.is_changed(path):
            raise Failed(f"{self.shown(path)} is not what this installer wrote: move it away first")

    def is_installed(self) -> bool:
        return "release" in self.record()

    def needs_an_install(self) -> None:
        self.refuse_without_rights()
        if not self.is_installed():
            raise Failed("Arty was not installed here by this installer")

    def refuse_without_rights(self) -> None:
        if not self.is_here:
            raise Failed(f"this is not {self.SYSTEM}: only --dry-run works here")
        if not self.is_elevated():
            raise Failed(f"run this {self.INSTALL_COMMAND}")

    def stops(self, port: int) -> list[str]:
        found = [] if self.is_elevated() else [f"run this {self.INSTALL_COMMAND}: it makes an account and a service"]
        found += self.system_stops()
        if shutil.disk_usage(self.root).free < LEAST_DISK_MB * BYTES_PER_MB:
            found.append(f"at least {LEAST_DISK_MB} MB of free disk is needed")
        if sys.version_info[:2] < self.OLDEST_PYTHON:
            found.append(f"Python {'.'.join(map(str, self.OLDEST_PYTHON))} or newer is needed")
        if not self.record():
            return found + [f"{stranger} is there already and was not made by this installer" for stranger in self.strangers_in_the_way()]
        found += [f"{self.shown(path)} is not what this installer wrote: somebody changed or replaced it"
                  for path in self.record().get("written", {}) if self.is_changed(path)]
        return found + [f"{link} is a link now" for link in self.links_at(self.our_folders())]

    def our_folders(self) -> list[str]:
        return [self.HOME, f"{self.HOME}/releases", self.DATA, *(f"{self.DATA}/{name}" for name in (*SHARED_FOLDERS, *ACCOUNT_FOLDERS))]

    def links_at(self, paths) -> list[str]:
        places = dict.fromkeys(place for path in paths for place in (path, *self.folders_above(path)))
        return [self.shown(place) for place in places if behind_links.is_a_way_out(self.at(place))]

    def folders_above(self, path: str) -> list[str]:
        return [above.as_posix() for above in PurePosixPath(path).parents if above.is_relative_to(self.HOME)]

    def refuse_links(self, paths) -> None:
        if links := self.links_at(paths):
            raise Failed(f"{links[0]} is a link now, so no rights were changed there: move the link away, then run the same command again. If Arty was stopped for this, it stays stopped until then")

    def home_of_somebody_else(self) -> list[str]:
        home, first_list = self.at(self.HOME), beside(self.at(f"{self.HOME}/install.json"))
        is_free = not os.path.lexists(home) or all(place == first_list or is_a_real_folder(place) for place in behind_links.places_in(home))
        return [] if is_free else [self.shown(self.HOME)]

    def environment(self, port: int) -> dict[str, str]:
        cache = f"{self.shown(self.DATA)}/cache"
        moved = {name: self.shown(f"{self.DATA}/{path}") for name, path in data_places.PLACES.items()}
        return {**moved, "BRAIN_HOST": "127.0.0.1", "BRAIN_PORT": str(port), "ARTY_INSTALL_COMMAND": self.command_for_later(), "DOCS_LIBRARY_URL": "", "PYTHONUNBUFFERED": "1",
                "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "HOME": cache, "TMPDIR": cache, "TEMP": cache, "TMP": cache}

    def command_for_later(self) -> str:
        return self.as_typed((self.shown(self.COMMAND),))

    def release_file(self, release: str, path: str) -> str:
        return self.shown(f"{self.HOME}/releases/{release}/{path}")

    def switch_steps(self, release: str, port: int) -> list[Step]:
        files = [Step(f"write {self.shown(path)}", does=lambda path=path, text=text: self.write(path, text, 0o755 if path == self.COMMAND else 0o644))
                 for path, text in self.service_files(release, port).items()]
        return [*files, *self.service_steps(release, port)]

    def halt_steps(self) -> list[Step]:
        return [*self.stop_steps(), Step("look for links in the place of Arty's folders, now that nothing of it runs", does=lambda: self.refuse_links(self.our_folders()))]

    def install_steps(self, port: int) -> list[Step]:
        release = self.copy.release
        return [*self.halt_steps(),
                Step(f"keep a list of all that is made in {self.shown(f'{self.HOME}/install.json')}", does=lambda: self.begin(port)),
                Step(f"copy the program files to {self.shown(f'{self.HOME}/releases/{release}')}", does=self.put_release),
                *self.account_steps(),
                Step(f"make the folders for your data in {self.shown(self.DATA)}, and leave what is in them alone", does=self.make_folders),
                *self.rights_steps(), *self.switch_steps(release, port)]

    def begin(self, port: int) -> None:
        self.at(self.HOME).mkdir(parents=True, exist_ok=True)
        record = self.record()
        now = {name: record[name] for name in ("port", "release") if name in record}
        before = record.get("before") if record.get("step") == INSTALLING else now if "release" in now else None
        self.remember(step=INSTALLING, before=before, port=port, release=self.copy.release)

    def put_release(self) -> None:
        folder = self.at(f"{self.HOME}/releases/{self.copy.release}")
        self.remember(copied={**self.record().get("copied", {}), self.copy.release: sorted(self.copy.files)})
        for name, data in self.copy.files.items():
            place = folder / name
            if place.is_file() and not place.is_symlink() and place.read_bytes() == data:
                continue
            place.parent.mkdir(parents=True, exist_ok=True)
            place.unlink(missing_ok=True)
            place.write_bytes(data)

    def make_folders(self) -> None:
        for path in (self.DATA, *(f"{self.DATA}/{name}" for name in (*SHARED_FOLDERS, *ACCOUNT_FOLDERS))):
            self.refuse_links((path,))
            self.at(path).mkdir(exist_ok=True)

    def install(self, options) -> None:
        port = options.port or (self.record().get("port") if self.is_here else None) or USUAL_PORT
        steps = self.install_steps(port)
        self.says(f"This would set Arty up on {self.SYSTEM}, with these steps:")
        self.show_steps(steps)
        stops = self.stops(port) + self.port_stops(port) if self.is_here else []
        if stops:
            self.show("It can't go ahead:", stops)
            raise Failed("nothing was changed")
        self.show("It can go ahead, but:", self.system_warnings() if self.is_here else [])
        if options.dry_run:
            return self.says("This was only a look: nothing was changed.")
        self.refuse_without_rights()
        self.ask(options.yes, "Go ahead? Type yes: ", YES)
        self.carry_out(steps)
        if not self.answers_in_time(port):
            self.go_back(port)
        self.forget_old_releases()
        self.remember(step=None, before=None)
        self.says(f"Arty runs at http://127.0.0.1:{port}")
        return None if self.at(f"{self.DATA}/{SETUP_DONE}").exists() else self.show_code(self.run_setup_code())

    def port_stops(self, port: int) -> list[str]:
        record = self.record()
        is_ours = port in (record.get("port"), record.get("before", {}).get("port"))
        return [] if is_ours or is_port_free(port) else [f"port {port} is taken: choose another with --port"]

    def answers_in_time(self, port: int) -> bool:
        return self.waits_until(lambda: self.answers(port), SECONDS_TO_ANSWER)

    def waits_until(self, is_true: Callable[[], bool], seconds: float) -> bool:
        ends = self.clock.monotonic() + seconds
        while not is_true():
            if self.clock.monotonic() > ends:
                return False
            self.clock.sleep(SECONDS_BETWEEN_LOOKS)
        return True

    def go_back(self, port: int) -> None:
        before = self.record().get("before") or {}
        if before.get("release") in (None, self.copy.release) and before.get("port") in (None, port):
            raise Failed(f"Arty does not answer on port {port}. {self.where_the_log_is()}")
        self.carry_out([*self.halt_steps(), *self.switch_steps(before["release"], before["port"])])
        is_back = self.answers_in_time(before["port"])
        self.remember(**before, step=None if is_back else INSTALLING, before=None if is_back else before)
        ending = "the version from before runs again" if is_back else "the version from before does not answer either"
        raise Failed(f"the new version did not answer, so it was taken back and {ending}. {self.where_the_log_is()}")

    def where_the_log_is(self) -> str:
        raise NotImplementedError

    def forget_old_releases(self) -> None:
        record = self.record()
        for release in [name for name in record.get("copied", {}) if name not in (record.get("release"), record.get("before", {}).get("release"))]:
            self.forget_release(release)

    def forget_release(self, release: str) -> bool:
        folder, copied = self.at(f"{self.HOME}/releases/{release}"), self.record()["copied"]
        if behind_links.is_a_way_out(folder.parent) or behind_links.is_a_way_out(folder):
            self.says(f"Left alone: {self.shown(f'{self.HOME}/releases/{release}')} is a link now")
            return False
        for name in copied[release]:
            if not any(behind_links.is_a_way_out(folder / above) for above in Path(name).parents):
                (folder / name).unlink(missing_ok=True)
        remove_empty_folders(folder)
        if left := folder.exists():
            self.says(f"Left alone: {self.shown(f'{self.HOME}/releases/{release}')} holds something that this installer did not put there")
        else:
            self.remember(copied={name: files for name, files in copied.items() if name != release})
        return not left

    def show_code(self, said: str) -> None:
        self.says("One step is left, in a browser on this machine:")
        self.says(system_tools.printable(said))

    def setup(self, options) -> None:
        self.needs_an_install()
        if self.at(f"{self.DATA}/{SETUP_DONE}").exists():
            self.says("Arty stops answering until you finish the setup pages again. Your answers from before are filled in.")
            self.ask(options.yes, "Go ahead? Type yes: ", YES)
        record = self.record()
        try:
            said = self.run_setup_code("again")
            self.carry_out([*self.halt_steps(), *self.service_steps(record["release"], record["port"])])
            if not self.answers_in_time(record["port"]):
                raise Failed(f"Arty does not answer on port {record['port']}. {self.where_the_log_is()}")
        except (Failed, OSError, KeyboardInterrupt) as error:
            raise Failed(f"{str(error) or 'stopped'}. {WAY_OUT_OF_A_SETUP}") from None
        self.show_code(said)

    def key(self, _) -> None:
        self.needs_an_install()
        self.says(system_tools.printable(self.run_setup_code("key")))

    def apps(self, options) -> None:
        self.needs_an_install()
        words = [options.switch] if options.switch else []
        if words and "step" in self.record():
            raise Failed("the last run was cut off: run the installer again to finish it. Nothing was changed")
        if not self.at(f"{self.DATA}/{SETUP_DONE}").exists():
            raise Failed(setup_code.NOT_FINISHED)
        if options.switch == setup_code.ON:
            self.says(setup_code.ABOUT_APPS)
            self.ask(False, setup_code.ASK_TO_ALLOW, setup_code.ALLOW_WORDS)
            words.append(setup_code.AGREED)
        self.says(system_tools.printable(self.run_setup_code(setup_code.APPS, *words)))

    def status(self, _) -> None:
        self.needs_an_install()
        record = self.record()
        if "step" in record:
            self.says("the last run was cut off: run the installer again to finish it")
        self.says(f"version: {record['release']}\naddress: http://127.0.0.1:{record['port']}\nanswers: {'yes' if self.answers(record['port']) else 'no'}\n"
                  f"setup finished: {'yes' if self.at(f'{self.DATA}/{SETUP_DONE}').exists() else 'no'}\nreachable from: {self.reachable_from()}")

    def reachable_from(self) -> str:
        return "this machine only"

    def check(self, _) -> None:
        self.needs_an_install()
        for path in self.record().get("written", {}):
            self.refuse_a_changed_file(path)
        tries = home_check.tries_in(self.homes())
        if trouble := home_check.nothing_to_try(tries):
            raise Failed(trouble)
        answer = self.answer_of_the_account(str(self.at(f"{self.DATA}/{READ_BY_THE_ACCOUNT}")), home_check.places_in_all(tries))
        if trouble := home_check.trouble_in(answer, self.ACCOUNT, self.account_in_an_answer()):
            raise Failed(trouble)
        self.show(f"The account {self.ACCOUNT} tried {home_check.how_many(tries)}, with the rules of the service:", home_check.told(tries))

    def parts(self, _) -> None:
        raise Failed(f"optional parts are not offered on {self.SYSTEM} yet")

    def reach(self, _) -> None:
        raise Failed(f"on {self.SYSTEM} Arty can only be reached from this machine for now")

    def show(self, title: str, lines: list[str]) -> None:
        if lines:
            self.says(title)
            for line in lines:
                self.says(f"  - {line}")

    def ask(self, is_agreed: bool, question: str, wanted: str) -> None:
        if is_agreed:
            return
        if not sys.stdin.isatty():
            raise Failed(system_tools.told_that_nobody_is_there(wanted))
        try:
            typed = input(question)
        except EOFError:
            typed = ""
        if typed.strip().lower() != wanted:
            raise Failed("nothing was changed")

    def remove_steps(self, has_data_to_go: bool) -> list[Step]:
        steps = [Step("keep on the list that this removal began", does=lambda: self.remember(step=REMOVING)),
                 *self.stop_steps(), *(self.before_the_data_steps() if has_data_to_go else []), *self.forget_service_steps(),
                 *(Step(f"delete {self.shown(path)}", does=lambda path=path: self.take_file_away(path)) for path in self.record().get("written", {}))]
        if has_data_to_go:
            steps += [Step("look again at what is in the data, now that nothing of Arty runs", does=self.refuse_what_can_not_go),
                      Step(f"DELETE {self.shown(self.DATA)} (your chats, memory, settings and keys)", does=self.delete_data),
                      *self.forget_account_steps()]
        return [*steps, Step(f"delete the program files in {self.shown(self.HOME)}", does=lambda: self.take_program_away(has_data_to_go))]

    def remove(self, options) -> None:
        self.refuse_without_rights()
        if not self.record():
            raise Failed("Arty was not installed here by this installer")
        steps = self.remove_steps(options.data)
        self.says("This would:")
        self.show_steps(steps)
        if options.dry_run:
            self.show("It can't go ahead because of these:", [*self.what_can_not_go(), *self.stops_of_a_full_removal()] if options.data else [])
            return self.says("This was only a look: nothing was changed.")
        if options.data:
            self.refuse_what_can_not_go()
            if stops := self.stops_of_a_full_removal():
                raise Failed(stops[0])
            self.ask(False, f"To delete it all, type: {DELETE_WORDS}\n", DELETE_WORDS)
        else:
            self.show("This stays:", self.what_stays())
            self.ask(options.yes, "Go ahead? Type yes: ", YES)
        try:
            self.carry_out(steps)
        except (Failed, OSError, KeyboardInterrupt):
            self.tell_of_a_cut_removal()
            raise
        self.says("Arty is removed." if options.data else f"Arty is removed. Your data is still in {self.shown(self.DATA)}: install again to carry on with it.")
        return None

    def tell_of_a_cut_removal(self) -> None:
        try:
            stopped = self.what_is_stopped()
        except Failed:
            stopped = "the system did not tell if the service still runs"
        if stopped:
            command = self.command_for_later() if self.at(self.COMMAND).exists() else f"{self.INSTALLER}, in the folder of the version you installed"
            self.says(f"The removal is not finished: {stopped}. To start Arty again: {command}")

    def what_stays(self) -> list[str]:
        return [f"{self.shown(self.DATA)} (your chats, memory, settings and keys)", f"the account {self.ACCOUNT}, which owns them",
                f"the list in {self.shown(f'{self.HOME}/install.json')}"]

    def what_can_not_go(self) -> list[str]:
        named = [f"{link} is a link now" for link in OwnService.links_at(self, self.our_folders())]
        if not named:
            named = [str(place) for place in behind_links.places_in(self.at(self.DATA)) if is_a_mount(place) or self.is_a_strangers(place)]
            led_to = behind_links.links_by_target([self.at(self.DATA)], self.is_the_accounts)
            named += [self.TOLD_OF_A_LINK.format(place=place, link=link) for place, link in sorted(led_to.items())]
        return [ascii(name)[1:-1] if not name.isprintable() else name for name in named[:MOST_NAMED]]

    def refuse_what_can_not_go(self) -> None:
        if named := self.what_can_not_go():
            self.show("This is not only Arty's, or would be left without an owner:", named)
            raise Failed(f"no data was deleted: {self.MAKING_WAY}, then run the same command again")

    def is_the_accounts(self, place: Path) -> bool:
        raise NotImplementedError

    def delete_data(self) -> None:
        if os.path.lexists(self.at(self.DATA)):
            shutil.rmtree(self.at(self.DATA))

    def take_file_away(self, path: str) -> None:
        place = self.at(path)
        if self.is_changed(path):
            kept = next(name for name in (place.with_name(f"{place.name}.changed{ending}") for ending in ("", *(f"-{number}" for number in range(2, 1000))))
                        if not os.path.lexists(name))
            os.replace(place, kept)
            self.says(f"{self.shown(path)} was changed by somebody, so it was kept as {kept.name} beside it")
        for gone in (place, beside(place)):
            gone.unlink(missing_ok=True)
        self.remember(written={name: marks for name, marks in self.record().get("written", {}).items() if name != path})

    def leftovers(self) -> tuple[str, ...]:
        return ()

    def take_program_away(self, has_data_to_go: bool) -> None:
        for release in list(self.record().get("copied", {})):
            self.forget_release(release)
        for path in self.leftovers():
            self.at(path).unlink(missing_ok=True)
        for path in dict.fromkeys(f"{self.HOME}/{name}" for name in ("releases", *(Path(path).parent.name for path in self.leftovers()))):
            remove_empty_folders(self.at(path))
        self.remember(step=None, release=None, before=None, port=None)
        if has_data_to_go and not self.record().get("copied"):
            self.at(f"{self.HOME}/install.json").unlink()
            if left := sorted(place.name for place in self.at(self.HOME).iterdir()):
                return self.says(f"Left alone: {self.shown(self.HOME)}, because this installer did not make what is still in it: {ascii(left[:MOST_NAMED])}")
            self.at(self.HOME).rmdir()
        return None


def is_sound(record) -> bool:
    return (isinstance(record, dict) and record.get("version") == RECORD_VERSION and isinstance(record.get("system"), str)
            and ("release" not in record or is_a_note(record)) and (record.get("before") is None or isinstance(record["before"], dict) and is_a_note(record["before"]))
            and all(is_inside(path) and is_a_list_of_texts(marks) for path, marks in table(record, "written"))
            and all(RELEASE_NAME.fullmatch(name) and is_a_list_of_texts(files) and all(map(is_inside, files)) for name, files in table(record, "copied"))
            and all(isinstance(record.get(name, ""), str) for name in ("reach", "tools")) and is_a_list_of_texts(record.get("parts", []))
            and (record.get("account") is None or type(record["account"]) is int and record["account"] > 0))


def table(record: dict, name: str):
    found = record.get(name, {})
    return found.items() if isinstance(found, dict) else [("..", None)]


def is_a_note(note: dict) -> bool:
    return type(note.get("port")) is int and isinstance(note.get("release"), str) and bool(RELEASE_NAME.fullmatch(note["release"]))


def is_a_list_of_texts(value) -> bool:
    return isinstance(value, list) and all(isinstance(text, str) for text in value)


def is_inside(path: str) -> bool:
    return not Path(path).anchor and ".." not in Path(path).parts


def beside(place: Path) -> Path:
    return place.with_name(f".{place.name}.arty-new")


def mark_of(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def is_a_mount(place: Path) -> bool:
    return is_a_real_folder(place) and os.path.ismount(place)


def is_a_real_folder(place: Path) -> bool:
    return place.is_dir() and not behind_links.is_a_way_out(place)


def is_port_free(port: int) -> bool:
    import socket
    with socket.socket() as probe:
        if os.name == "posix":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def remove_empty_folders(top: Path) -> None:
    if behind_links.is_a_way_out(top) or not top.is_dir():
        return
    for child in list(top.iterdir()):
        remove_empty_folders(child)
    with contextlib.suppress(OSError):
        top.rmdir()
