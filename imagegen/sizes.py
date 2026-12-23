import re

SIZE_STEP = 8
SIZE_FORMAT = re.compile(r"^(\d{2,5})x(\d{2,5})$")


class BadSize(ValueError):
    pass


def snapped(value: float) -> int:
    return max(SIZE_STEP, round(value / SIZE_STEP) * SIZE_STEP)


def clamped(value: float, min_side: int, max_side: int) -> float:
    return min(max_side, max(min_side, value))


def fit_size(size: str | None, min_side: int, max_side: int) -> tuple[int, int]:
    if not size:
        return min_side, min_side
    found = SIZE_FORMAT.match(str(size).strip().lower())
    width, height = (int(found.group(1)), int(found.group(2))) if found else (0, 0)
    if not width or not height:
        raise BadSize(f"size must look like {min_side}x{min_side}, not {size!r}")
    shrink = min(1.0, max_side / max(width, height))
    width, height = width * shrink, height * shrink
    grow = max(1.0, min_side / min(width, height))
    width, height = width * grow, height * grow
    shrink = min(1.0, max_side / max(width, height))
    return (snapped(clamped(width * shrink, min_side, max_side)),
            snapped(clamped(height * shrink, min_side, max_side)))
