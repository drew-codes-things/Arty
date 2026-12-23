import json
import math
from dataclasses import dataclass
from pathlib import Path

FEW_STEP_STEPS = 4
FULL_STEPS = 25
FEW_STEP_GUIDANCE = 0.0
FULL_GUIDANCE = 7.0
LARGEST_SIDE_FACTOR = 1.5
SIDE_STEP = 8
FEWEST_STEPS, MOST_STEPS = 1, 100
LOWEST_GUIDANCE, HIGHEST_GUIDANCE = 0.0, 30.0
SMALLEST_SIDE, LARGEST_SIDE = 256, 2048
OVERRIDE_FILE = "arty-image.json"
SETTING_NAMES = {"steps": "IMAGE_GEN_STEPS", "guidance": "IMAGE_GEN_GUIDANCE", "min_side": "IMAGE_GEN_MIN_SIDE",
                 "max_side": "IMAGE_GEN_MAX_SIDE"}


class BadSetting(ValueError):
    pass


@dataclass(frozen=True)
class PictureSettings:
    steps: int
    guidance: float
    min_side: int
    max_side: int


def largest_side_for(native: int) -> int:
    side = int(native * LARGEST_SIDE_FACTOR)
    return min(LARGEST_SIDE, side - side % SIDE_STEP)


def detected_defaults(native_side: int, few_step: bool) -> dict:
    return {"steps": FEW_STEP_STEPS if few_step else FULL_STEPS, "guidance": FEW_STEP_GUIDANCE if few_step else FULL_GUIDANCE,
            "min_side": native_side, "max_side": largest_side_for(native_side)}


def whole_number(label: str, value, lowest: int, highest: int) -> int:
    text = str(value).strip()
    if isinstance(value, bool) or not text.isdigit() or not lowest <= int(text) <= highest:
        raise BadSetting(f"{label} must be a whole number from {lowest} to {highest}, not {value!r}")
    return int(text)


def decimal_number(label: str, value, lowest: float, highest: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if isinstance(value, bool) or not math.isfinite(number) or not lowest <= number <= highest:
        raise BadSetting(f"{label} must be a number from {lowest:g} to {highest:g}, not {value!r}")
    return number


def side(label: str, value) -> int:
    number = whole_number(label, value, SMALLEST_SIDE, LARGEST_SIDE)
    if number % SIDE_STEP:
        raise BadSetting(f"{label} must be a multiple of {SIDE_STEP}, not {number}")
    return number


def checked(values: dict, labels: dict) -> dict:
    readers = {"steps": lambda label, value: whole_number(label, value, FEWEST_STEPS, MOST_STEPS),
               "guidance": lambda label, value: decimal_number(label, value, LOWEST_GUIDANCE, HIGHEST_GUIDANCE),
               "min_side": side, "max_side": side}
    unknown = sorted(set(values) - set(readers))
    if unknown:
        raise BadSetting(f"unknown picture settings: {', '.join(unknown)}; use {', '.join(readers)}")
    return {key: readers[key](labels[key], value) for key, value in values.items()}


def from_environment(environ) -> dict:
    given = {key: environ[name] for key, name in SETTING_NAMES.items() if str(environ.get(name, "")).strip()}
    return checked(given, SETTING_NAMES)


def from_override_file(model_folder: Path) -> dict:
    path = Path(model_folder) / OVERRIDE_FILE
    if not path.is_file():
        return {}
    try:
        given = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BadSetting(f"{path} is not readable JSON: {error}") from error
    if not isinstance(given, dict):
        raise BadSetting(f"{path} must hold a JSON object")
    return checked(given, {key: f"{key} in {path}" for key in given})


def resolved(detected: dict, environment: dict, override: dict) -> PictureSettings:
    chosen = {**detected, **environment, **override}
    if chosen["min_side"] > chosen["max_side"]:
        raise BadSetting(f"the smallest side ({chosen['min_side']}) is larger than the largest side ({chosen['max_side']})")
    return PictureSettings(chosen["steps"], chosen["guidance"], chosen["min_side"], chosen["max_side"])
