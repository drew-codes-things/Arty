import json
from dataclasses import dataclass
from pathlib import Path

MOST_TRIED_IN_A_HOME = 50


def is_worth_a_try(place: Path) -> bool:
    return not place.is_symlink() and (place.is_file() or place.is_dir())


@dataclass(frozen=True)
class Tries:
    places: tuple[str, ...] = ()
    there: int = 0
    is_listed: bool = True

    def __str__(self) -> str:
        if not self.places:
            return "not tried, because it is not a home folder on this machine"
        if not self.is_listed:
            return "can't be read (only the folder itself was tried, because what is in it can't be listed)"
        tried = len(self.places)
        return f"can't be read ({tried if tried == self.there else f'{tried} of {self.there}'} places tried)"


def tries_in_home(home: str) -> Tries:
    if not Path(home).is_dir() or Path(home) == Path(Path(home).anchor):
        return Tries()
    try:
        inside = [str(place) for place in sorted(Path(home).iterdir()) if is_worth_a_try(place)]
    except OSError:
        return Tries((home,), 1, is_listed=False)
    return Tries((home, *inside)[:MOST_TRIED_IN_A_HOME], 1 + len(inside))


def tries_in(homes) -> dict[str, Tries]:
    return {home: tries_in_home(home) for home in sorted(set(homes))}


def places_in_all(tries: dict[str, Tries]) -> list[str]:
    return [place for found in tries.values() for place in found.places]


def how_many(tries: dict[str, Tries]) -> str:
    tried = sum(bool(found.places) for found in tries.values())
    return f"{tried} home folder{'' if tried == 1 else 's'}"


def nothing_to_try(tries: dict[str, Tries]) -> str:
    return "" if places_in_all(tries) else "no home folder of a person was found on this machine, so nothing was tried and nothing is proven"


def read_answer(said: str) -> dict:
    try:
        found = json.loads(said)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def trouble_in(answer: dict, account: str, wanted) -> str:
    opened = answer.get("opened")
    if not isinstance(opened, list) or answer.get("account") != wanted or answer.get("reads_its_own") is not True:
        return f"the look as the account {account} gave no usable answer, so it proves nothing"
    return f"the account {account} can read {opened[0]}, and it must not" if opened else ""


def told(tries: dict[str, Tries]) -> list[str]:
    return [f"{home}: {found}" for home, found in tries.items()]
