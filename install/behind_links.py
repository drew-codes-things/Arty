import contextlib
import os
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

MADE_UP_BY_THE_KERNEL = ("/proc/", "/sys/")


def is_a_way_out(place: Path) -> bool:
    return place.is_symlink() or place.is_junction()


def is_made_up_by_the_kernel(place: Path) -> bool:
    return f"{place}/".startswith(MADE_UP_BY_THE_KERNEL)


def children_of(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except FileNotFoundError:
        return []


def places_in(top: Path, left_out: frozenset[str] = frozenset()) -> Iterator[Path]:
    waiting = [top]
    while waiting:
        place = waiting.pop()
        yield place
        if place.is_dir() and not is_a_way_out(place):
            waiting += [child for child in children_of(place) if str(child) not in left_out and not is_made_up_by_the_kernel(child)]


def holds_files_of(top: Path, is_the_accounts: Callable[[Path], bool], left_out: frozenset[str] = frozenset()) -> bool:
    try:
        return os.path.lexists(top) and any(is_the_accounts(place) for place in places_in(top, left_out))
    except PermissionError:
        return True


def real_place(place: Path) -> Path:
    return Path(os.path.realpath(place.parent), place.name)


def links_in(top: Path, left_out: frozenset[str]) -> list[Path]:
    found = []
    with contextlib.suppress(OSError):
        for place in places_in(top, left_out):
            if is_a_way_out(place):
                found.append(place)
    return found


def led_to(tops: Iterable[Path], is_the_accounts: Callable[[Path], bool]) -> list[Path]:
    return sorted(links_by_target(tops, is_the_accounts))


def links_by_target(tops: Iterable[Path], is_the_accounts: Callable[[Path], bool]) -> dict[Path, Path]:
    ours = {real_place(top) for top in tops}
    left_out = frozenset(map(str, ours))
    waiting, first_links, found = [top for top in ours if not ours.intersection(top.parents)], {}, {}
    while waiting:
        top = waiting.pop()
        for link in links_in(top, left_out if top in first_links else frozenset()):
            target = Path(os.path.realpath(link))
            if target in first_links or is_made_up_by_the_kernel(target) or ours.intersection((target, *target.parents)):
                continue
            first_links[target] = first_links.get(top, link)
            waiting.append(target)
            if holds_files_of(target, is_the_accounts, left_out):
                found[target] = first_links[target]
    return found
