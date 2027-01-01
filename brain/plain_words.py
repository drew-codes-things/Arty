import re
from dataclasses import dataclass

PLAIN_WISH = re.compile(r"[A-Za-z0-9 ,'’-]+")
SCENE_WORD = re.compile(r"[^\s,]+|,")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
SMALL_NUMBER = re.compile(r"[1-9][0-9]?")
WRITTEN_BIG = {"tv": "TV", "pc": "PC", "3d": "3D", "cnc": "CNC", "led": "LED"}
BIG_WORD = re.compile(rf"\b(?:{'|'.join(WRITTEN_BIG)})\b")
LIST_JOINT = re.compile(r" , | and ")
MOST_WORDS = 60
SAID_ANOTHER_WAY = {
    r"n['’]t\b": " not", r"\b(there|it)['’]s\b": r"\1 is", r"['’]s (?=\w+ing\b)": " is ", r"^(?:you|we) (?:can )?(?:see|spot|notice)\b": "there is", r"\bno one\b": "nobody",
    r"\benter(s?) (?=the\b)": r"come\1 into ", r"\benter(s?)$": r"come\1 in", r"\bwalk(s?) (?=(?:in|into|past|through|to|up|down|out of)\b)": r"come\1 ",
    r"\bleaves (?=the\b)": "goes out of ", r"\b(?:my|our|your|this)\b": "the", r"\bany ?(?:more|longer)\b": ""}
FILLERS = frozenset("again actually finally just now please really suddenly".split())
AND = frozenset({"and", ","})


def listed(text: str) -> frozenset[str]:
    return frozenset(part.strip() for part in text.replace("\n", " ").split(",") if part.strip())


def plural(noun: str) -> str:
    if noun.endswith(("s", "x", "ch", "sh")):
        return f"{noun}es"
    if noun.endswith("y") and noun[-2] not in "aeiou":
        return f"{noun[:-1]}ies"
    return f"{noun}s"


def each(text: str) -> frozenset[str]:
    return listed(text) | {plural(noun) for noun in listed(text)}


PAST = {"be": "been", "break": "broken", "burn": "burnt", "come": "come", "drink": "drunk", "drive": "driven", "eat": "eaten", "fall": "fallen", "fly": "flown", "freeze": "frozen",
        "get": "got", "go": "gone", "hang": "hung", "hide": "hidden", "hit": "hit", "leave": "left", "lie": "lain", "light": "lit", "ring": "rung", "rise": "risen", "run": "run",
        "set": "set", "shake": "shaken", "shut": "shut", "sing": "sung", "sit": "sat", "sleep": "slept", "spin": "spun", "stand": "stood", "swim": "swum", "swing": "swung", "wake": "woken"}
DOUBLES_ITS_END = frozenset("dig drip get hit jam pop run set shut sit spin stop swim tip".split())


def going_on(verb: str) -> str:
    if verb == "lie":
        return "lying"
    return f"{verb}{verb[-1]}ing" if verb in DOUBLES_ITS_END else f"{verb[:-1] if verb.endswith('e') else verb}ing"


def past(verb: str) -> str:
    if verb in PAST:
        return PAST[verb]
    if verb.endswith("e"):
        return f"{verb}d"
    if verb.endswith("y") and verb[-2] not in "aeiou":
        return f"{verb[:-1]}ied"
    return f"{verb}{verb[-1]}ed" if verb in DOUBLES_ITS_END else f"{verb}ed"


def now(verb: str) -> str:
    return f"{verb}es" if verb.endswith("o") else plural(verb)


IS = frozenset({"is", "are", "is not", "are not", "is no longer", "are no longer"})
THERE_IS = frozenset({"there is", "there are"})
PHASES = frozenset(form for verb in ("start", "begin", "stop", "finish") for form in (verb, now(verb))) | {
    f"{has} {done}" for has in ("has", "have") for done in ("started", "stopped", "finished")}
TURNS = IS | listed("""turn, turns, get, gets, go, goes, become, becomes, look, looks, is turning, are turning, is getting, are getting, is going, are going,
    has turned, have turned, has gone, have gone, has become, have become""")


def doing(verbs: str) -> frozenset[str]:
    told = set()
    for phrase in listed(verbs):
        verb, _, rest = phrase.partition(" ")
        forms = {verb, now(verb), f"has {past(verb)}", f"have {past(verb)}", f"starts to {verb}", f"start to {verb}", f"begins to {verb}", f"begin to {verb}"}
        told |= {f"{form} {rest}".strip() for form in forms | {f"{before} {going_on(verb)}" for before in IS | PHASES}}
    return frozenset(told)


def being(states: str | frozenset[str]) -> frozenset[str]:
    return frozenset(f"{turns} {state}" for turns in TURNS for state in (listed(states) if isinstance(states, str) else states))


COLOURS = listed("black, blue, brown, gold, golden, gray, green, grey, orange, pink, purple, red, silver, white, yellow")
LOOKS = COLOURS | listed("""big, small, little, large, long, short, round, square, open, closed, empty, full, hot, cold, warm, clean, dirty, wet, dry, wooden, metal, plastic,
    glass, paper, cardboard, dark, bright, fresh, frozen, boiled, fried, sliced, chopped, front, back, left, right, top, bottom, new, broken, free""")
NUMBERS = {word: number for number, word in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
SOME = listed("some, a few, few, several, many, a lot of, lots of, a couple of, a pair of")
ARTICLES = listed("a, an, the, no, another, both, all, all the") | SOME

ANY_DOES = being("there, here, gone, back, missing, visible, in view") | doing("move, appear, disappear, change, fall, fall over, fall down, fall off, show up, lie, sit, stand, hang") | IS
THING_DOES = ANY_DOES | being(COLOURS | listed("wet, dry, clean, dirty, broken, ready, done, finished, upright, stuck, dark, bright, hot, warm, cold, full, empty")) | doing(
    "dry, dry out, break, tip over, roll, roll away, burn, catch fire, shake, get wet")
MACHINE_DOES = THING_DOES | being("on, off, running, idle, open, closed, shut, free, busy, charged, plugged in, unplugged, jammed, locked, over, preheated, fully charged") | doing("""start, stop, finish, run, beep, ring, blink,
    flash, spin, steam, smoke, heat up, cool down, warm up, switch on, switch off, turn on, turn off, light up, jam, preheat, come on, go off, start up, shut down, open, close, print, charge, leak, drip, run out, pop up""")
SHOWN_DOES = THING_DOES | being("on, off, out, blank, frozen, lit, over, complete, at zero, loaded, locked, open, closed") | doing("""start, stop, finish, load, reach zero, hit zero, run out, blink, flash, flicker, light up,
    come on, go off, go out, switch on, switch off, turn on, turn off, ring, beep, freeze, update, open, close""")
OPENING_DOES = THING_DOES | being("open, closed, shut, locked, unlocked, up, down") | doing("open, close, shut, lock, unlock, swing open, go up, go down, stop")
VEHICLE_DOES = THING_DOES | being("parked, away, waiting, off, on, free, locked, open, closed") | doing("""come, go, arrive, leave, stop, start, park, wait, pass, drive past, drive by, drive off, drive away, pull, drive up, drive in, drive out,
    pull up, pull in, pull out, turn up, land, take off, fly past, turn""")
ANIMAL_DOES = ANY_DOES | being("awake, asleep") | doing("""come, go, arrive, leave, eat, drink, sleep, get, step, wake up, bark, meow, sing, jump, run, run away, walk, climb, scratch, play, dig, fly, fly away, land, swim, hide, want out, want in,
    want to go out, want to come in, get up""")
FOOD_DOES = THING_DOES | being("cooked, boiling, golden brown, burnt, burning, raw, melted, thawed, soft, thick, risen, over, delivered, boiled, baked, fried") | doing("""boil, boil over, simmer, bubble, double, steam, smoke, melt, rise, brown, cook, cool,
    cool down, heat up, spill, overflow, drip, run out, run over, pop, pop up, thicken, freeze, thaw, set""")
HOLDER_DOES = THING_DOES | being("half full, half empty, open, closed, boiling") | doing("overflow, fill, fill up, leak, drip, empty, spill, run over, open, close")
DELIVERY_DOES = THING_DOES | being("delivered") | doing("come, arrive, turn up, land")
OUTDOORS_DOES = ANY_DOES | being(COLOURS | listed("over, out, up, down, on, off, clear, dark, bright, high, low")) | doing("""start, stop, begin, come, come out, come up, come on, go out, go down, go off, come back, rise, set, clear, melt, spread, burn,
    drip, leak, run, flow, freeze, pass""")
SPOT_DOES = THING_DOES | being("free, clear, quiet, lit, tidy, flooded, frozen, icy") | doing("flood, freeze, clear")
IT_DOES = doing("rain, snow, hail") | being("dark, light, bright, foggy, windy, sunny, cloudy, misty")

SPOTS = each("""kitchen, living room, bedroom, bathroom, room, hall, hallway, corridor, office, garage, garden, yard, backyard, front yard, shed, workshop, house, flat, apartment, balcony,
    terrace, patio, porch, doorstep, doormat, floor, ground, ceiling, wall, roof, lawn, driveway, street, road, path, pavement, sidewalk, parking lot, parking space, parking spot, car park, corner,
    staircase, stair, basement, attic, cellar, field, park, pond, lake, playground, greenhouse, laundry room, dining room, shop""") | {"grass", "middle"}
KINDS = (
    (each("""washing machine, washer, dryer, tumble dryer, clothes dryer, dishwasher, oven, microwave, toaster, coffee machine, coffee maker, espresso machine, printer, 3d printer, laser cutter, cnc machine, cnc router, lathe,
        drill, drill press, saw, band saw, table saw, sander, compressor, air compressor, generator, pump, fan, heater, radiator, boiler, furnace, air conditioner, dehumidifier, humidifier, fridge, refrigerator, freezer,
        vacuum, vacuum cleaner, robot vacuum, lawn mower, robot mower, mower, sewing machine, bread maker, bread machine, rice cooker, slow cooker, pressure cooker, air fryer, blender, mixer, food processor, computer, laptop,
        pc, phone, tablet, router, server, scanner, soldering iron, iron, charger, battery, camera, loudspeaker, smart speaker, radio, stereo, clock, alarm, alarm clock, smoke alarm, smoke detector, doorbell, game console, projector, engine,
        motor, robot, sprinkler, hot tub, machine, kettle, stove, hob, cooker, grill, barbecue, tap, faucet, hose, welder, kiln, record player, elevator, lift, escalator, heat gun, glue gun, hood, extractor fan,
        garbage disposal, thermostat, keyboard, mouse, cable, plug, switch, remote control"""), MACHINE_DOES),
    (each("""screen, monitor, baby monitor, display, tv, television, light, lamp, led, bulb, light bulb, traffic light, warning light, status light, baby monitor light, page, web page, website, window, download, upload, progress bar,
        video, film, movie, game, timer, countdown, stopwatch, egg timer, kitchen timer, oven timer, oven light, oven clock, fridge light, porch light, hall light, desk lamp, floor lamp, candle, fairy light, indicator, headlight,
        slide, picture, program, app, installation, update, backup, scan, print, 3d print, build, chart, message, notification, counter, scoreboard, meter, gauge, needle, number, charging light""")
     | {"christmas lights"}, SHOWN_DOES),
    (each("""door, front door, back door, garage door, car door, fridge door, oven door, cat flap, gate, garden gate, garage, window, curtain, window blind, roller blind, shutter, lid, drawer, cupboard, cabinet, box, mailbox, letterbox, safe, tool chest, lock,
        barrier, hatch, valve, umbrella, book, wardrobe, toolbox, shop, tent""") | {"scissors", "blinds"}, OPENING_DOES),
    (each("""car, van, delivery van, delivery truck, post van, mail van, mail truck, taxi, cab, bus, school bus, truck, lorry, bin lorry, garbage truck, tow truck, moving van, ambulance, fire engine, police car, tram, train, bike, bicycle,
        motorbike, motorcycle, scooter, tractor, boat, ship, plane, helicopter, drone, trailer, camper, vehicle, toy car, toy train, model train, excavator"""), VEHICLE_DOES),
    (each("""cat, kitten, dog, puppy, bird, rabbit, hamster, guinea pig, hen, chicken, duck, horse, pony, goat, fish, goldfish, squirrel, hedgehog, fox, parrot, budgie, pigeon, magpie, sparrow, blackbird, woodpecker, heron,
        seagull, crow, owl, mouse, rat, insect, bee, wasp, spider, butterfly, tortoise, turtle, lizard, snake, frog, toad, moth, ant, raccoon, animal, pet, snail, swan""") | listed("fish, mice, sheep, deer, goose, geese, butterflies"), ANIMAL_DOES),
    (each("""egg, potato, cake, pizza, cookie, biscuit, muffin, onion, tomato, carrot, pepper, mushroom, apple, banana, lemon, pancake, waffle, sausage, steak, burger, chicken, turkey, roast, pie, omelette, noodle, bean,
        sandwich, meal, bun, croissant, casserole, lasagne, curry, stew, soup, sauce, pan, pot, saucepan, frying pan, kettle, wok""") | listed("""potatoes, tomatoes, water, pasta water, milk, gravy, tea, coffee, pasta, spaghetti, rice, toast, bread,
        dough, bacon, butter, chocolate, meat, dinner, lunch, breakfast, food, popcorn, porridge, cheese, sugar, flour, salt, oil, juice, ice, ice cream, jam, caramel, batter, garlic, lettuce, salad, vegetables, cereal, wax, resin, salmon,
        broccoli, spinach, chips, fries, rolls, loaf, loaves"""), FOOD_DOES),
    (each("""cup, mug, glass, bottle, water bottle, bowl, plate, bin, trash can, recycling bin, bucket, sink, bath, bathtub, tub, pool, tank, fish tank, water tank, basket, laundry basket, bag, jar, can, tray, watering can, bird bath,
        feeder, bird feeder, food bowl, water bowl, dog bowl, cat bowl, litter box, dish, jug, vase, flower pot, box, crate, gutter, drain, toilet, shower, cot, crib, bed, coffee pot, teapot, coffee cup, wine glass, paint can,
        paper tray, dust bag, rain barrel, shopping bag, suitcase, backpack, wheelbarrow, pan, pot"""), HOLDER_DOES),
    (each("parcel, package, letter, delivery, food delivery, newspaper, order, magazine, envelope, pizza delivery, postcard") | listed("post, mail, groceries, takeaway, shopping, food, dinner, lunch, pizza, pizzas"), DELIVERY_DOES),
    (each("""storm, thunderstorm, cloud, sunset, sunrise, rainbow, fire, flame, candle, puddle, leak, spark, leaf, siren, firework""") | listed("""rain, snow, hail, sun, moon, wind, fog, lightning, sky,
        smoke, steam, water, power, electricity, movement, motion, tide, leaves, frost, dust, sunlight, traffic, tap water"""), OUTDOORS_DOES),
    (each("""chair, armchair, office chair, stool, bench, table, coffee table, desk, sofa, couch, shelf, bookshelf, cushion, pillow, blanket, towel, carpet, rug, mirror, book, notebook, pen, pencil, marker, eraser, ruler, folder, plant,
        flower, tomato plant, seedling, tree, branch, christmas tree, ball, toy, toy box, puzzle, key, wallet, ladder, rope, wire, nail, screw, bolt, screwdriver, hammer, wrench, spanner, chisel, clamp, tape, tape measure, workbench, vice,
        plank, board, cutting board, brush, paint brush, broom, mop, sponge, spoon, fork, knife, spatula, whisk, ladle, peeler, rolling pin, napkin, sign, poster, pipe, tile, brick, fence, tool, part, workpiece, circuit board, sticker,
        counter, countertop, worktop, windowsill, tower, tyre, tire, wheel, stick, balloon, clothes line, washing line, bookcase, mat, wood pile, headphone, guitar, piano""")
     | listed("""shelves, knives, paper, wood, glue, paint, varnish, plaster, cement, concrete, laundry, washing, clothes, cutlery, soap, rubbish, trash, garbage, furniture, sawdust, solder, filament, tools, leaves, soil, ink, fabric, dishes, stuff,
        washing up, pliers"""), THING_DOES),
    (SPOTS, SPOT_DOES),
    (listed("something, anything"), ANY_DOES),
    (listed("it"), IT_DOES))
LIT = listed("washing machine, dryer, dishwasher, microwave, coffee machine, printer, computer, router, server, charger, alarm") | SPOTS
DOES: dict[str, frozenset[str]] = {f"{lit} light": SHOWN_DOES for lit in LIT}
for things, does in KINDS:
    for thing in things:
        DOES[thing] = DOES[thing] | does if thing in DOES else does
PLACES = frozenset(DOES) - listed("it, something, anything")
SIDES = listed("""on, in, at, into, onto, under, over, above, below, behind, by, near, next to, beside, in front of, from, off, out of, inside, outside, to, up, down, through, past, against, around, across, on top of,
    in the middle of, in the corner of""")
WAYS = listed("in, out, inside, outside, here, there, home, away, upstairs, downstairs, up, down, back, off, over, by, past, outdoors, indoors")

SOMEBODY = {"somebody": "somebody", "someone": "someone", "anybody": "somebody", "anyone": "somebody", "a person": "a person", "one person": "a person", "people": "somebody"}
NOBODY = "nobody"
SOMEBODY_DOES = {said: meant for meant, ways in {
    "comes": "come, comes, is coming, are coming, has come, have come, arrive, arrives, is arriving, are arriving, has arrived, have arrived, show up, shows up, turn up, turns up, appear, appears",
    "goes": "go, goes, is going, are going, has gone, have gone, is gone, are gone, leave, leaves, is leaving, are leaving, has left, have left, go out, goes out, go away, goes away",
    "is": "is, are"}.items() for said in listed(ways)}
FOR_MANY = {"comes": "come", "goes": "go", "is": "are"}
PEOPLE_WAYS = listed("in, inside, outside, here, there, home, back, upstairs, downstairs")
PEOPLE_SIDES = listed("at, in, into, on, to, through, near, by, outside, inside, out of, past, in front of, behind, up, down")
PEOPLE_PLACES = listed("""door, front door, back door, garage door, gate, garden gate, window, kitchen, living room, dining room, bedroom, room, hall, hallway, corridor, office, garage, garden, yard, backyard, front yard, shed, workshop, house, flat,
    apartment, balcony, terrace, patio, porch, doorstep, driveway, street, road, path, pavement, sidewalk, stairs, basement, attic, cellar, car, elevator, lift, sofa, couch, chair, bench, table, desk, stove, sink, counter, workbench""")
ONE_PERSON = listed("person, somebody, someone, adult, baby, boy, child, girl, guy, kid, lady, man, teenager, toddler, woman")
MANY_PEOPLE = listed("people, persons, adults, babies, boys, children, girls, guys, kids, ladies, men, teenagers, toddlers, women")
PEOPLE_DO = {form: going_on(verb) for verb in "clean cook drink eat read sit stand walk work write".split() for form in (f"is {going_on(verb)}", f"are {going_on(verb)}", verb, now(verb))}


def with_big_letters(text: str) -> str:
    return BIG_WORD.sub(lambda word: WRITTEN_BIG[word[0]], text)


@dataclass(frozen=True)
class Seen:
    what: str
    happens: str
    where: str = ""

    def sentence(self) -> str:
        said = (self.happens, self.what) if self.happens in THERE_IS else (self.what, self.happens)
        return with_big_letters(" ".join(filter(None, (*said, self.where))).replace(" ,", ","))


def rest_after(words: list[str], known, most: int = 4):
    for end in range(min(most, len(words)), 0, -1):
        if " ".join(words[:end]) in known:
            yield " ".join(words[:end]), words[end:]


def is_count(word: str) -> bool:
    return word in NUMBERS or SMALL_NUMBER.fullmatch(word) is not None


def without_article(words: list[str]) -> list[str]:
    words = next((rest for _, rest in rest_after(words, ARTICLES)), words)
    return words[1:] if words and is_count(words[0]) else words


def thing_in(words: list[str]) -> str:
    left = without_article(words)
    while left and " ".join(left) not in DOES and left[0] in LOOKS:
        left = left[1:]
    thing = " ".join(left)
    return thing if thing in PLACES or (thing in DOES and left == words) else ""


def is_a_place(words: list[str], ways: frozenset[str], sides: frozenset[str], is_place) -> bool:
    return " ".join(words) in ways or any(is_place(place) for _, place in rest_after(words, sides))


def is_where(words: list[str]) -> bool:
    return is_a_place(words, WAYS, SIDES, lambda place: thing_in(place) in PLACES)


def is_where_people_are(words: list[str]) -> bool:
    return is_a_place(words, PEOPLE_WAYS, PEOPLE_SIDES, lambda place: place[:1] in (["the"], ["a"], ["an"]) and " ".join(place[1:]) in PEOPLE_PLACES)


def what_it_does(words: list[str]) -> frozenset[str]:
    for joint in ("with", "of"):
        if joint in words[1:] and not thing_in(words):
            at = words.index(joint, 1)
            holder, held = thing_in(words[:at]), thing_in(words[at + 1:])
            return DOES[holder] | DOES[held] if holder and held else frozenset()
    holder = next((words[:at] for at in range(1, len(words)) if thing_in(words[:at]) in PLACES and is_where(words[at:])), words)
    return DOES.get(thing_in(holder), frozenset())


def parts_of(words: list[str]) -> list[list[str]]:
    return [part.split() for part in LIST_JOINT.split(" ".join(words))]


def what_they_do(words: list[str], known: dict[str, frozenset[str]]) -> frozenset[str]:
    said = " ".join(words)
    if said not in known:
        joint = next((at for at in range(len(words) - 2, 0, -1) if words[at] in AND), 0)
        before = what_they_do(words[:joint], known) if joint else None
        last = what_it_does(words[joint + 1:] if joint else words) if before is None or before else frozenset()
        known[said] = last if before is None else before & last
    return known[said]


def thing_seen(words: list[str], known: dict[str, frozenset[str]]) -> Seen | None:
    if " ".join(words[:2]) in THERE_IS:
        for end in range(len(words), 2, -1):
            if (end == len(words) or is_where(words[end:])) and what_they_do(words[2:end], known) & IS:
                return Seen(" ".join(words[2:end]), " ".join(words[:2]), " ".join(words[end:]))
        return None
    for start in range(len(words) - 1, 0, -1):
        for happens, where in rest_after(words[start:], what_they_do(words[:start], known), most=6):
            if is_where(where) or (not where and happens not in IS):
                return Seen(" ".join(words[:start]), happens, " ".join(where))
    return None


def somebody_seen(words: list[str]) -> Seen | None:
    if " ".join(words[:2]) in THERE_IS:
        turned = next(([*who.split(), "is", *(where or ["there"])] for who, where in rest_after(words[2:], {*SOMEBODY, NOBODY})), None)
        return somebody_seen(turned) if turned else None
    if words[:2] in ([NOBODY, "is"], [NOBODY, "are"]) and is_where_people_are(words[2:]):
        return Seen(NOBODY, "is", f"{' '.join(words[2:])} any more")
    is_many = len(words) > 1 and words[1] == "people" and is_count(words[0]) and words[0] not in ("1", "one")
    who, left = (" ".join(words[:2]), words[2:]) if is_many else next(rest_after(words, SOMEBODY), ("", []))
    for does, where in rest_after(left, SOMEBODY_DOES):
        meant = SOMEBODY_DOES[does]
        if is_where_people_are(where) or (not where and meant != "is"):
            return Seen(who, FOR_MANY[meant], " ".join(where)) if is_many else Seen(SOMEBODY[who], meant, " ".join(where))
    return None


def small_letters(words: list[str]) -> list[str]:
    return [word.lower() if word in WRITTEN_BIG.values() else word for word in words]


def said_plainly(text: str) -> str:
    for said, plain in SAID_ANOTHER_WAY.items():
        text = re.sub(said, plain, text)
    return text


def read_wish(wish: str) -> Seen | None:
    if not PLAIN_WISH.fullmatch(wish):
        return None
    words = small_letters([word for word in said_plainly(wish.replace(",", " ").replace("-", " ")).split() if word not in FILLERS])
    return (somebody_seen(words) or thing_seen(words, {})) if len(words) <= MOST_WORDS else None


def people_in(words: list[str]) -> str:
    total, is_known = 0, True
    for part in parts_of(words):
        left = without_article(part)
        said = part[:len(part) - len(left)]
        if len(left) != 1 or left[0] not in ONE_PERSON | MANY_PEOPLE or "no" in said:
            return ""
        count = said[-1] if said and is_count(said[-1]) else ""
        is_known = is_known and bool(count or left[0] in ONE_PERSON)
        total += NUMBERS.get(count) or int(count or 1)
    if words == ["the", "person"]:
        return "the person is"
    return "people are" if not is_known else "a person is" if total == 1 else f"{total} people are"


def people_told(words: list[str], may_leave_out: bool) -> str:
    if " ".join(words[:2]) in THERE_IS:
        return next((f"{who} {' '.join(words[end:]) or 'there'}" for end in range(len(words), 2, -1)
                     if (end == len(words) or is_where_people_are(words[end:])) and (who := people_in(words[2:end]))), "")
    for start in range(len(words) - 1, 0, -1):
        is_there = words[start] in ("is", "are") and is_where_people_are(words[start + 1:])
        done = list(rest_after(words[start:], PEOPLE_DO))
        who = people_in(words[:start]) if is_there or done else ""
        if who and is_there:
            return " ".join([who, *words[start + 1:]])
        for does, rest in done if who else ():
            where = next((rest[:end] for end in range(len(rest), 0, -1) if is_where_people_are(rest[:end])), [])
            if where == rest or may_leave_out:
                return " ".join([who, PEOPLE_DO[does], *where])
    return ""


def clause_told(words: list[str], known: dict[str, frozenset[str]]) -> str:
    seen = thing_seen(words, known)
    return seen.sentence() if seen else people_told(words, may_leave_out=False)


def clauses_told(words: list[str], known: dict[str, frozenset[str]]) -> str:
    if whole := clause_told(words, known):
        return whole
    for place, word in enumerate(words):
        if word in AND and (first := clause_told(words[:place], known)):
            more = clauses_told(words[place + 1:], known)
            return f"{first} and {more}" if more else ""
    return ""


def sentence_told(sentence: str) -> str:
    words = small_letters(SCENE_WORD.findall(said_plainly(sentence.rstrip(".!? ")).replace(", and ", " and ")))
    spoken = sum(word != "," for word in words)
    if not 0 < spoken <= MOST_WORDS or len(words) > 2 * spoken or words[0].lower() in DOES and plural(words[0].lower()) in DOES:
        return ""
    words[0] = words[0].lower()
    line = clauses_told(words, {}) or people_told(words, may_leave_out=True)
    return f"{line[0].upper()}{line[1:]}." if line else ""


def plainly(text: str, most_chars: int) -> str:
    told = ""
    for line in dict.fromkeys(map(sentence_told, dict.fromkeys(SENTENCE_END.split(text.strip())))):
        longer = f"{told} {line}".strip()
        if len(longer) <= most_chars:
            told = longer
    return told
