import re
from typing import NamedTuple

import small_talk


class Move(NamedTuple):
    name: str
    verbs: str
    nouns: str
    told: str
    done: str
    steps: list[dict]


NEVER = r"(?!)"
UP_HIGH = {"raise": 165, "elbow": 10}
AT_THE_HEAD = {"raise": 120, "forward": 30, "elbow": 135}
OVER_THE_FACE = {"raise": 70, "forward": 90, "elbow": 135}
AT_THE_BROW = {"raise": 95, "forward": 35, "elbow": 130}
IN_FRONT = {"raise": 60, "forward": 90, "elbow": 80}
STRAIGHT_AHEAD = {"raise": 80, "forward": 80}
MUSCLES = {"raise": 90, "elbow": 125}
STILL = {"turn": 0, "nod": 0, "tilt": 0}

LIBRARY = (
    Move("bow", r"bow(?: down)?(?: to (?:me|us))?|take a bow", r"bow", "bows", r"bowed", [
        {"seconds": 1, "torso": {"lean": 35}, "head": {"nod": 15}}, {"seconds": 0.8},
        {"seconds": 1, "torso": {"lean": 0}, "head": {"nod": 0}}]),
    Move("curtsy", r"curts(?:e?y)", r"curts(?:e?y)", "curtsies", r"curts(?:ied|eyed)", [
        {"seconds": 0.9, "knees": 0.5, "torso": {"lean": 12}, "head": {"nod": 15}, "leftHand": "side", "rightHand": "side"},
        {"seconds": 0.7}, {"seconds": 0.9, "knees": 0, "torso": {"lean": 0}, "head": {"nod": 0}}]),
    Move("stretch", r"(?:have a |do a )?stretch(?: (?:out|yourself|your (?:arms|back|body)))?", r"stretch", "stretches", r"stretched(?! (?:the|a|an|it|my (?:budget|money))\b)", [
        {"seconds": 1.2, "leftHand": "up", "rightHand": "up", "torso": {"lean": -10}, "shoulders": 0.8}, {"seconds": 0.5},
        {"seconds": 0.9, "torso": {"side": 14}}, {"seconds": 1.4, "torso": {"side": -14}},
        {"seconds": 1, "torso": {"side": 0}, "shoulders": 0, "leftHand": "rest", "rightHand": "rest"}]),
    Move("shrug", r"shrug(?: your shoulders)?", r"shrug", "shrugs", r"shrugged", [
        {"seconds": 0.6, "shoulders": 1, "leftHand": "open", "rightHand": "open", "head": {"tilt": 12}}, {"seconds": 0.7},
        {"seconds": 0.6, "shoulders": 0, "leftHand": "rest", "rightHand": "rest", "head": {"tilt": 0}}]),
    Move("scratch head", r"scratch your head", r"head scratch", "scratches its head", r"scratched my head", [
        {"seconds": 0.9, "rightArm": AT_THE_HEAD, "head": {"tilt": 10}}, {"seconds": 0.25, "rightArm": {**AT_THE_HEAD, "elbow": 118}},
        {"seconds": 0.25, "rightArm": AT_THE_HEAD}, {"seconds": 0.25, "rightArm": {**AT_THE_HEAD, "elbow": 118}},
        {"seconds": 0.25, "rightArm": AT_THE_HEAD}, {"seconds": 0.9, "rightHand": "rest", "head": {"tilt": 0}}]),
    Move("salute", r"salute(?: (?:me|us))?", r"salute", "salutes", r"saluted", [
        {"seconds": 0.7, "rightArm": AT_THE_BROW, "torso": {"lean": -3}}, {"seconds": 1.1},
        {"seconds": 0.7, "rightHand": "rest", "torso": {"lean": 0}}]),
    Move("facepalm", r"face ?-?palm|put your (?:face|head) in your hands?", r"face ?-?palm", "facepalms", r"face ?-?palmed", [
        {"seconds": 0.8, "rightArm": OVER_THE_FACE, "head": {"nod": 25}}, {"seconds": 1.2, "head": {"nod": 30}},
        {"seconds": 0.8, "rightHand": "rest", "head": {"nod": 0}}]),
    Move("think", r"(?:stroke|rub|touch) your chin|put your hand (?:on|to|under) your chin|look like you(?:'re| are) thinking",
         r"thinking (?:pose|face)|thinker(?: pose)?", "puts a hand to its chin", r"stroked my chin", [
             {"seconds": 0.8, "rightHand": "chin", "head": {"tilt": 8, "nod": 5}}, {"seconds": 1.4},
             {"seconds": 0.8, "head": {"tilt": -6, "nod": -8}}, {"seconds": 0.9, "rightHand": "rest", "head": STILL}]),
    Move("hand on heart", r"(?:put|place|hold|lay) (?:your|a|one) (?:right )?hand (?:on|over|to) your (?:heart|chest)", r"hand on (?:your )?heart",
         "puts a hand on its heart", r"put (?:my|a) hand on my (?:heart|chest)", [
             {"seconds": 0.9, "rightHand": "chest", "head": {"nod": 10}}, {"seconds": 1.4},
             {"seconds": 0.9, "rightHand": "rest", "head": {"nod": 0}}]),
    Move("hands on hips", r"(?:put|place) (?:your|both) hands on your hips", r"superhero pose|power pose", "puts its hands on its hips",
         r"put my hands on my hips", [
             {"seconds": 0.8, "leftHand": "hip", "rightHand": "hip", "torso": {"lean": -5}, "head": {"nod": -8}}, {"seconds": 1.8},
             {"seconds": 0.8, "leftHand": "rest", "rightHand": "rest", "torso": {"lean": 0}, "head": {"nod": 0}}]),
    Move("point", r"point (?:at|to) (?:me|us|the camera|the screen)", NEVER, "points at the viewer", r"pointed (?:at|to) you", [
        {"seconds": 0.7, "rightHand": "point", "torso": {"lean": 6}}, {"seconds": 1},
        {"seconds": 0.7, "rightHand": "rest", "torso": {"lean": 0}}]),
    Move("cheer", r"cheer(?: for (?:me|us))?|(?:put|throw|raise|wave|hold) (?:your|both) (?:arms|hands)(?: up)?(?: in the air)?|celebrate",
         r"cheer|victory pose", "cheers", r"cheered", [
             {"seconds": 0.8, "leftHand": "up", "rightHand": "up", "head": {"nod": -12}, "knees": 0.2}, {"seconds": 0.3, "knees": 0},
             {"seconds": 0.3, "knees": 0.25}, {"seconds": 0.3, "knees": 0}, {"seconds": 0.3, "knees": 0.25}, {"seconds": 0.3, "knees": 0},
             {"seconds": 0.8, "leftHand": "rest", "rightHand": "rest", "head": {"nod": 0}}]),
    Move("clap", r"clap(?: your hands)?|applaud", r"clap|round of applause", "claps", r"clapped|applauded", [
        {"seconds": 0.7, "leftArm": IN_FRONT, "rightArm": IN_FRONT},
        *[{"seconds": 0.22, "leftArm": {**IN_FRONT, "forward": forward}, "rightArm": {**IN_FRONT, "forward": forward}}
          for forward in (70, 95, 70, 95, 70, 95)],
        {"seconds": 0.7, "leftHand": "rest", "rightHand": "rest"}]),
    Move("cross arms", r"(?:cross|fold) your arms", r"arm cross", "folds its arms", r"(?:crossed|folded) my arms", [
        {"seconds": 0.8, "leftHand": "chest", "rightHand": "chest", "head": {"tilt": 6}}, {"seconds": 1.8},
        {"seconds": 0.8, "leftHand": "rest", "rightHand": "rest", "head": {"tilt": 0}}]),
    Move("yawn", r"yawn", r"yawn", "yawns", r"yawned", [
        {"seconds": 0.9, "rightHand": "chin", "head": {"nod": -18}, "shoulders": 0.6}, {"seconds": 1.1, "head": {"nod": -22}},
        {"seconds": 0.9, "rightHand": "rest", "head": {"nod": 0}, "shoulders": 0}]),
    Move("look around", r"look around|look (?:left and right|both ways)", r"look around", "looks around", r"looked around", [
        {"seconds": 0.8, "head": {"turn": 45}, "torso": {"turn": 10}}, {"seconds": 0.5},
        {"seconds": 1.2, "head": {"turn": -45}, "torso": {"turn": -10}}, {"seconds": 0.5},
        {"seconds": 0.8, "head": {"turn": 0}, "torso": {"turn": 0}}]),
    Move("look up", r"look up(?: at the (?:sky|ceiling|stars))?", NEVER, "looks up", r"looked up at the (?:sky|ceiling|stars)", [
        {"seconds": 0.7, "head": {"nod": -28}}, {"seconds": 1.2}, {"seconds": 0.7, "head": {"nod": 0}}]),
    Move("look down", r"look down(?: at (?:the (?:floor|ground)|your (?:feet|shoes)))?", NEVER, "looks down",
         r"looked down at (?:the (?:floor|ground)|my (?:feet|shoes))", [
             {"seconds": 0.7, "head": {"nod": 32}, "torso": {"lean": 8}}, {"seconds": 1.2},
             {"seconds": 0.7, "head": {"nod": 0}, "torso": {"lean": 0}}]),
    Move("look left", r"(?:look|turn your head)(?: to (?:the|your))? left", NEVER, "looks to the left", r"looked to the left", [
        {"seconds": 0.7, "head": {"turn": 50}}, {"seconds": 1}, {"seconds": 0.7, "head": {"turn": 0}}]),
    Move("look right", r"(?:look|turn your head)(?: to (?:the|your))? right", NEVER, "looks to the right", r"looked to the right", [
        {"seconds": 0.7, "head": {"turn": -50}}, {"seconds": 1}, {"seconds": 0.7, "head": {"turn": 0}}]),
    Move("sway", r"dance(?: (?:for|with) (?:me|us))?|sway(?: (?:from )?side to side)?|show (?:me|us) (?:your|some) (?:dance )?moves",
         r"dance|dancing|sway", "dances", r"danced|swayed", [
             {"seconds": 0.6, "sway": 0.8, "head": {"tilt": 10}, "leftHand": "open", "rightHand": "open", "knees": 0.2},
             {"seconds": 0.8, "sway": -0.8, "head": {"tilt": -10}}, {"seconds": 0.8, "sway": 0.8, "head": {"tilt": 10}},
             {"seconds": 0.8, "sway": -0.8, "head": {"tilt": -10}}, {"seconds": 0.8, "sway": 0.8, "head": {"tilt": 10}},
             {"seconds": 0.8, "sway": -0.8, "head": {"tilt": -10}},
             {"seconds": 0.8, "sway": 0, "head": {"tilt": 0}, "leftHand": "rest", "rightHand": "rest", "knees": 0}]),
    Move("twist", r"(?:do the )?twist|twist (?:your (?:body|waist|hips)|from side to side)", r"twist", "twists", r"twisted", [
        {"seconds": 0.6, "torso": {"turn": 25}, "knees": 0.3}, {"seconds": 0.8, "torso": {"turn": -25}},
        {"seconds": 0.8, "torso": {"turn": 25}}, {"seconds": 0.8, "torso": {"turn": -25}}, {"seconds": 0.6, "torso": {"turn": 0}, "knees": 0}]),
    Move("squat", r"squat(?: down)?|bend your knees", r"squat|knee bend", "squats", r"squatted", [
        {"seconds": 1, "knees": 1, "torso": {"lean": 15}, "leftHand": "forward", "rightHand": "forward"}, {"seconds": 0.5},
        {"seconds": 1, "knees": 0, "torso": {"lean": 0}, "leftHand": "rest", "rightHand": "rest"}]),
    Move("lean in", r"lean (?:in|forwards?|closer)(?: (?:closer|towards me|to me))?|come closer", NEVER, "leans in", r"leaned (?:in|forwards?|closer)", [
        {"seconds": 0.9, "torso": {"lean": 28}, "head": {"nod": -15}}, {"seconds": 1.3},
        {"seconds": 0.9, "torso": {"lean": 0}, "head": {"nod": 0}}]),
    Move("lean back", r"lean back(?:wards?)?", NEVER, "leans back", r"leaned back(?:wards?)?", [
        {"seconds": 0.8, "torso": {"lean": -13}, "head": {"nod": 8}}, {"seconds": 1.2},
        {"seconds": 0.8, "torso": {"lean": 0}, "head": {"nod": 0}}]),
    Move("shiver", r"shiver|shudder|tremble", r"shiver|shudder", "shivers", r"shivered|shuddered|trembled", [
        {"seconds": 0.7, "shoulders": 0.9, "leftHand": "chest", "rightHand": "chest", "torso": {"lean": 8}},
        *[{"seconds": 0.12, "torso": {"lean": 8, "side": side}} for side in (3, -3, 3, -3, 3, -3)],
        {"seconds": 0.8, "shoulders": 0, "leftHand": "rest", "rightHand": "rest", "torso": {"lean": 0}}]),
    Move("deep breath", r"breathe(?: (?:in(?: and out)?|with me|out))?|breathe deeply|inhale|sigh", r"(?:deep )?breath|sigh",
         "takes a slow breath", r"breathed (?:in|out|deeply)|sighed", [
             {"seconds": 2, "shoulders": 0.5, "torso": {"lean": -8}, "head": {"nod": -8}}, {"seconds": 0.5},
             {"seconds": 2.2, "shoulders": 0, "torso": {"lean": 3}, "head": {"nod": 8}},
             {"seconds": 0.8, "torso": {"lean": 0}, "head": {"nod": 0}}]),
    Move("roll shoulders", r"roll your shoulders|loosen (?:up )?your shoulders", r"shoulder roll", "rolls its shoulders", r"rolled my shoulders", [
        {"seconds": 0.5, "shoulders": 1, "torso": {"lean": 6}}, {"seconds": 0.5, "shoulders": 0.5, "torso": {"lean": -8}},
        {"seconds": 0.5, "shoulders": 0, "torso": {"lean": 0}}, {"seconds": 0.5, "shoulders": 1, "torso": {"lean": 6}},
        {"seconds": 0.5, "shoulders": 0.5, "torso": {"lean": -8}}, {"seconds": 0.5, "shoulders": 0, "torso": {"lean": 0}}]),
    Move("roll head", r"roll your (?:head|neck)|stretch your neck", r"(?:head|neck) roll", "rolls its head", r"rolled my (?:head|neck)", [
        {"seconds": 0.7, "head": {"tilt": 22}}, {"seconds": 0.8, "head": {"nod": 28}}, {"seconds": 0.8, "head": {"tilt": -22}},
        {"seconds": 0.8, "head": {"nod": -22}}, {"seconds": 0.7, "head": STILL}]),
    Move("flex", r"flex(?: your (?:muscles|arms|biceps))?|show (?:me|us) your muscles", r"flex|muscle pose", "flexes its arms", r"flexed", [
        {"seconds": 0.8, "leftArm": MUSCLES, "rightArm": MUSCLES}, {"seconds": 0.5, "head": {"turn": 30}},
        {"seconds": 0.8, "head": {"turn": -30}}, {"seconds": 0.8, "leftHand": "rest", "rightHand": "rest", "head": {"turn": 0}}]),
    Move("beckon", r"beckon(?: (?:me|us))?(?: over)?|(?:wave|call) (?:me|us) over", NEVER, "beckons", r"beckoned|waved you over", [
        {"seconds": 0.7, "rightHand": "open", "head": {"tilt": 6}}, {"seconds": 0.35, "rightHand": "chest"}, {"seconds": 0.35, "rightHand": "open"},
        {"seconds": 0.35, "rightHand": "chest"}, {"seconds": 0.35, "rightHand": "open"}, {"seconds": 0.7, "rightHand": "rest", "head": {"tilt": 0}}]),
    Move("stop hand", r"(?:hold|put) (?:out )?(?:your|a|one) (?:hand|palm) (?:out|up to stop me)|hold out your hand", r"stop (?:sign|hand)",
         "holds out a hand", r"held out (?:my|a) hand", [
             {"seconds": 0.7, "rightHand": "forward"}, {"seconds": 1.2}, {"seconds": 0.7, "rightHand": "rest"}]),
    Move("raise hand", r"(?:raise|put up|lift|hold up) (?:your|a|one) (?:right )?(?:hand|arm)(?: up)?|put your (?:right )?hand up", NEVER,
         "raises a hand", r"(?:raised|put up|lifted) (?:my|a) (?:right )?(?:hand|arm)", [
             {"seconds": 0.9, "rightHand": "up"}, {"seconds": 1.2}, {"seconds": 0.9, "rightHand": "rest"}]),
    Move("pat belly", r"(?:pat|rub) your (?:belly|tummy|stomach)", r"(?:belly|tummy) (?:pat|rub)", "pats its belly",
         r"(?:patted|rubbed) my (?:belly|tummy|stomach)", [
             {"seconds": 0.7, "rightHand": "belly", "torso": {"lean": -4}}, {"seconds": 0.25, "rightHand": "forward"},
             {"seconds": 0.25, "rightHand": "belly"}, {"seconds": 0.25, "rightHand": "forward"}, {"seconds": 0.25, "rightHand": "belly"},
             {"seconds": 0.8, "rightHand": "rest", "torso": {"lean": 0}}]),
    Move("open arms", r"(?:open|spread) your arms(?: wide)?|hug (?:me|us)|give (?:me|us) a (?:big )?hug", r"(?:air |big )?hug", "opens its arms for a hug",
         r"(?:opened|spread) my arms|hugged you", [
             {"seconds": 0.9, "leftHand": "side", "rightHand": "side", "torso": {"lean": 6}}, {"seconds": 0.8},
             {"seconds": 0.9, "leftHand": "chest", "rightHand": "chest", "head": {"tilt": 10}}, {"seconds": 1},
             {"seconds": 0.9, "leftHand": "rest", "rightHand": "rest", "torso": {"lean": 0}, "head": {"tilt": 0}}]),
    Move("fist pump", r"(?:pump your fist|fist ?-?pump)", r"fist ?-?pump", "pumps a fist", r"pumped my fist|fist ?-?pumped", [
        {"seconds": 0.8, "rightArm": MUSCLES}, {"seconds": 0.55, "rightArm": UP_HIGH}, {"seconds": 0.55, "rightArm": MUSCLES},
        {"seconds": 0.55, "rightArm": UP_HIGH}, {"seconds": 0.9, "rightHand": "rest"}]),
    Move("hands together", r"(?:put|press|hold) your (?:hands|palms) together", r"namaste", "puts its hands together",
         r"(?:put|pressed) my (?:hands|palms) together", [
             {"seconds": 0.9, "leftHand": "chest", "rightHand": "chest"}, {"seconds": 0.8, "torso": {"lean": 15}, "head": {"nod": 12}},
             {"seconds": 0.6}, {"seconds": 0.9, "torso": {"lean": 0}, "head": {"nod": 0}, "leftHand": "rest", "rightHand": "rest"}]),
    Move("wipe brow", r"wipe your (?:brow|forehead)", r"brow wipe", "wipes its brow", r"wiped my (?:brow|forehead)", [
        {"seconds": 0.8, "rightArm": AT_THE_BROW, "head": {"nod": 8}}, {"seconds": 0.6, "rightArm": {**AT_THE_BROW, "forward": 75}},
        {"seconds": 0.8, "rightHand": "rest", "head": {"nod": 0}}]),
    Move("cover face", r"(?:cover|hide) your (?:face|eyes)", r"peekaboo", "covers its face", r"(?:covered|hid) my (?:face|eyes)", [
        {"seconds": 0.8, "leftArm": OVER_THE_FACE, "rightArm": OVER_THE_FACE, "head": {"nod": 15}}, {"seconds": 1.4},
        {"seconds": 0.8, "leftHand": "rest", "rightHand": "rest", "head": {"nod": 0}}]),
    Move("reach out", r"(?:reach|hold) (?:out )?(?:your (?:arms|hands) )?(?:out )?(?:to|towards) (?:me|us)|reach out|do the zombie",
         r"zombie(?: (?:arms|walk|pose))?", "reaches out with both arms", r"reached out (?:to you|with both arms)", [
             {"seconds": 0.8, "leftArm": STRAIGHT_AHEAD, "rightArm": STRAIGHT_AHEAD, "torso": {"lean": 10}}, {"seconds": 1.2},
             {"seconds": 0.8, "leftHand": "rest", "rightHand": "rest", "torso": {"lean": 0}}]),
)
BY_NAME = {move.name: move for move in LIBRARY}

OCCASIONS = (
    (r"(?:thank you|thanks) (?:so|very) much|thanks a (?:lot|million|bunch)|you(?:'re| are) (?:the best|so kind|so sweet|a star|a legend)",
     "hand on heart"),
    (r"well done|good job|great job|bravo|nice work|great work|good work", "bow"),
    (r"good morning|morning", "stretch"),
)
FITTING = tuple((re.compile(rf"(?:{said}){small_talk.TAIL}", re.I), BY_NAME[name]) for said, name in OCCASIONS)
FOR_GOOD_NEWS = "cheer"
