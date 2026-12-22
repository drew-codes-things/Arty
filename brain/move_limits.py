import json
import math

VERSION = 1
MAX_STEPS = 12
MAX_SECONDS = 10
MIN_STEP_SECONDS = 0.1
MAX_CHARACTERS = 4000
MAX_NAME_CHARACTERS = 40
HAND_TARGETS = ("rest", "chin", "chest", "belly", "hip", "open", "forward", "point", "side", "up")
HEAD, TORSO, ARM = "head", "torso", "arm"
ANGLES = {
    HEAD: {"turn": (-60, 60), "nod": (-30, 35), "tilt": (-25, 25)},
    TORSO: {"lean": (-15, 50), "turn": (-30, 30), "side": (-20, 20)},
    ARM: {"raise": (0, 170), "forward": (-20, 100), "elbow": (0, 140)},
}
AMOUNTS = {"shoulders": (0, 1), "knees": (0, 1), "sway": (-1, 1)}
FASTEST_DEGREES_A_SECOND = 229
SECONDS = "seconds"
HANDS = ("leftHand", "rightHand")
JOINTS = {HEAD: ANGLES[HEAD], TORSO: ANGLES[TORSO], "leftArm": ANGLES[ARM], "rightArm": ANGLES[ARM]}
PARTS = (*JOINTS, *HANDS, *AMOUNTS)
SIDES = (("leftHand", "leftArm"), ("rightHand", "rightArm"))
KEPT_DECIMALS = 2
LARGEST_NUMBER = 1_000_000


class NotAMove(ValueError):
    pass


def number(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not -LARGEST_NUMBER <= value <= LARGEST_NUMBER:
        raise NotAMove("a number is missing or is not one")
    return value


def tidy_number(value: float) -> int | float:
    rounded = round(value, KEPT_DECIMALS)
    return int(rounded) if rounded == int(rounded) else rounded


def within(value, limits: tuple[float, float]) -> int | float:
    lowest, highest = limits
    return tidy_number(min(highest, max(lowest, number(value))))


def fitted_angles(given, limits: dict) -> dict:
    if not isinstance(given, dict) or set(given) - set(limits):
        raise NotAMove("a joint holds something other than its angles")
    return {name: within(value, limits[name]) for name, value in given.items()}


def fitted_part(name: str, given):
    if name in JOINTS:
        return fitted_angles(given, JOINTS[name])
    if name in AMOUNTS:
        return within(given, AMOUNTS[name])
    if not isinstance(given, str) or given not in HAND_TARGETS:
        raise NotAMove("a hand goes somewhere unknown")
    return given


def fitted_step(step) -> dict:
    if not isinstance(step, dict) or set(step) - {SECONDS, *PARTS}:
        raise NotAMove("a step has an unknown part")
    if any(hand in step and arm in step for hand, arm in SIDES):
        raise NotAMove("a step names one side twice")
    seconds = tidy_number(max(MIN_STEP_SECONDS, number(step.get(SECONDS))))
    return {SECONDS: seconds, **{name: fitted_part(name, given) for name, given in step.items() if name != SECONDS}}


def slowest_turn(before: dict, step: dict) -> float:
    turns = [abs(step[joint].get(angle, 0) - before.get(joint, {}).get(angle, 0))
             for joint, angles in JOINTS.items() if joint in step for angle in angles]
    return max(turns, default=0) / FASTEST_DEGREES_A_SECOND


def paced(steps: list[dict]) -> list[dict]:
    pose, slowed = {}, []
    for step in steps:
        needed = math.ceil(slowest_turn(pose, step) * 100) / 100
        slowed.append({**step, SECONDS: tidy_number(max(step[SECONDS], needed))})
        pose = {**pose, **step}
    return slowed


def fitted_steps(steps) -> list[dict]:
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise NotAMove("the number of steps is wrong")
    fitted = paced([fitted_step(step) for step in steps])
    if not any(set(step) - {SECONDS} for step in fitted):
        raise NotAMove("nothing moves")
    if sum(step[SECONDS] for step in fitted) > MAX_SECONDS:
        raise NotAMove("it takes too long")
    if len(json.dumps({"steps": fitted})) > MAX_CHARACTERS:
        raise NotAMove("it is too big")
    return fitted
