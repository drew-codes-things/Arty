TOPICS = {
    "garden": ("soil", "roses", "spade", "a robin", "Dig over the bed before the first frost.", 14, "jardín", "tierra"),
    "bakery": ("flour", "yeast", "oven", "a baker", "Let the dough rest until it doubles in size.", 22, "panadería", "harina"),
    "harbour": ("rope", "anchor", "lantern", "a gull", "Tie the boat up before the tide goes out.", 9, "puerto", "cuerda"),
    "mountain": ("boots", "compass", "flask", "a goat", "Turn back early if the cloud comes down.", 31, "montaña", "botas"),
    "library": ("shelf", "novel", "lamp", "a librarian", "Return the atlas by the end of the month.", 47, "biblioteca", "novela"),
    "kitchen": ("pan", "knife", "kettle", "a cook", "Sharpen the knife before slicing tomatoes.", 18, "cocina", "cuchillo"),
    "railway": ("ticket", "signal", "platform", "a guard", "The quarter past nine is the quickest train.", 53, "ferrocarril", "billete"),
    "orchard": ("apples", "ladder", "basket", "a beekeeper", "Pick the pears while they are still firm.", 26, "huerto", "manzanas"),
    "museum": ("fossil", "coin", "statue", "a curator", "The Roman coins are on the second floor.", 38, "museo", "moneda"),
    "winter": ("scarf", "sledge", "stove", "a fox", "Bleed the radiators before it turns cold.", 7, "invierno", "bufanda"),
    "planet": ("comet", "orbit", "crater", "an astronomer", "Saturn is easy to spot after sunset.", 61, "planeta", "cometa"),
    "guitar": ("strings", "capo", "fret", "a singer", "Tune the low string down for this song.", 12, "guitarra", "cuerdas"),
    "football": ("whistle", "goal", "boots", "a referee", "The second half was far better to watch.", 44, "fútbol", "silbato"),
    "bicycle": ("chain", "saddle", "pump", "a courier", "Oil the chain after every wet ride.", 16, "bicicleta", "cadena"),
    "painting": ("canvas", "brush", "easel", "a painter", "Work from the light colours to the dark ones.", 29, "pintura", "pincel"),
    "castle": ("moat", "tower", "gate", "a knight", "The east tower was rebuilt after the fire.", 35, "castillo", "torre"),
    "market": ("stall", "cheese", "scales", "a trader", "Go before eleven for the best bread.", 19, "mercado", "queso"),
    "volcano": ("lava", "ash", "crater", "a geologist", "Basalt cools into tall dark columns.", 58, "volcán", "ceniza"),
    "theatre": ("curtain", "stage", "mask", "an actor", "The matinee has the cheapest seats.", 24, "teatro", "telón"),
    "island": ("ferry", "cliff", "shell", "a fisherman", "The last ferry leaves at half past six.", 41, "isla", "acantilado"),
}
VERSE_LINES = {
    "a": "Autumn settles on the lane", "b": "Bells are ringing far away", "c": "Clouds drift over quiet fields",
    "d": "Daylight fades to amber", "e": "Evening hums a gentle tune", "f": "Friends walk home together",
    "g": "Gold leaves gather by the gate", "h": "Hills lie still beneath the sky", "i": "Ivy climbs the northern wall",
    "j": "Jars of honey line the sill", "k": "Kites are dancing in the wind", "l": "Lanterns glow along the path",
    "m": "Morning brings a silver mist", "n": "Night falls soft on every roof", "o": "Owls call out across the wood",
    "p": "Pebbles shine beneath the stream", "q": "Quiet rooms and open doors", "r": "Rain taps lightly on the glass",
    "s": "Swallows circle round the barn", "t": "Tall trees whisper to the moon", "u": "Umbrellas bloom in every street",
    "v": "Violets open one by one", "w": "Waves roll in and slip away", "y": "Yellow light on kitchen tiles",
    "z": "Zinnias bright against the grey",
}


COMMON_LISTS = {
    "sound files": ("MP3", "WAV", "OGG", "FLAC", "M4A", "AAC"),
    "picture files": ("PNG", "JPG", "WebP", "GIF", "BMP", "TIFF"),
    "sheet functions": ("SUM", "AVERAGE", "MIN", "MAX", "MEDIAN", "COUNT"),
    "days": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "months": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"),
    "lengths": ("millimetres", "centimetres", "metres", "kilometres", "inches", "feet", "yards", "miles"),
    "weights": ("milligrams", "grams", "kilograms", "tonnes", "ounces", "pounds", "stones"),
    "colours": ("red", "orange", "yellow", "green", "blue", "indigo", "violet"),
    "document files": ("PDF", "DOCX", "ODT", "RTF", "TXT", "EPUB", "HTML"),
    "video files": ("MP4", "MKV", "MOV", "AVI", "WebM", "WMV"),
    "code functions": ("print", "input", "len", "range", "sorted", "zip", "map", "filter"),
    "web requests": ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"),
}


def acrostic_poem(topic: str) -> str:
    return f"Here's an acrostic for {topic.upper()}:\n\n" + "\n".join(VERSE_LINES[letter] for letter in topic)


def rhyme(topic: str, first, second, third, visitor, tip, count, *_) -> str:
    return (f"The {topic} woke at break of day,\nWith {first} and {second} put away,\nAnd {visitor} came by at noon\n"
            f"To hum a slow, forgotten tune.\n\nThe {third} was warm, the air was clear,\n"
            f"The nicest day in all the year.")


def bullets(topic: str, first, second, third, visitor, tip, count, *_) -> str:
    return f"For the {topic} you'll want:\n\n- {first}\n- {second}\n- {third}\n- a notebook\n- something warm to drink\n- spare batteries\n\n{tip}"


def steps(topic: str, first, second, third, visitor, tip, count, *_) -> str:
    return (f"1. Make a list for the {topic}.\n2. Find the {first} and check it.\n3. Put the {second} next to the {third}.\n"
            f"4. Set aside {count} minutes.\n5. {tip}\n6. Tidy up and write down what worked.\n7. Do it again next week.")


def python_code(topic: str, first, second, third, visitor, tip, count, *_) -> str:
    return (f"```python\nimport json\nfrom pathlib import Path\n\n\ndef load_{topic}(path):\n    items = json.loads(Path(path).read_text())\n"
            f"    return [item for item in items if item['kind'] == '{second}']\n\n\ndef total(items):\n"
            f"    return sum(item['price'] * item['count'] for item in items)\n\n\nprint(total(load_{topic}('{topic}.json')) + {count})\n```\n"
            f"It keeps only the matching rows and adds them up.")


def table(topic: str, first, second, third, visitor, tip, count, *_) -> str:
    return (f"| {topic.title()} item | How many | Price |\n|---|---|---|\n| {first} | {count} | £{count / 4:.2f} |\n"
            f"| {second} | {count + 3} | £{count / 2:.2f} |\n| {third} | 1 | £{count + 5:.2f} |\n\nThe {third} is the dearest of the three.")


def explanation(topic: str, first, second, third, visitor, tip, count, *_) -> str:
    return (f"Short answer: yes, {count} is about right for a {topic}. The {first} matters more than the {second}, because it is the part "
            f"that wears out first. If you are not sure, ask {visitor} to take a look, or let me know if you need any more help with it. {tip}")


def story(topic: str, first, second, third, visitor, tip, count, *_) -> str:
    return (f"Once there was {visitor} who had never seen a {topic}. One morning they packed a {second}, forgot the {first}, and set off anyway. "
            f"After {count} miles they sat down by the road and laughed. \"I came for the {third},\" they said, \"and I found a good walk.\" "
            f"When they got home, nobody believed a word of it.")


def spanish(topic: str, first, second, third, visitor, tip, count, place, thing) -> str:
    return (f"Claro, aquí tienes un texto corto sobre {place}. Ayer fuimos temprano porque hacía buen tiempo y vimos {thing} en la entrada. "
            f"Mi hermana compró pan, mi padre tomó café y todos volvimos a casa a las {count % 12 + 1}. Fue un día tranquilo y muy bonito.")


def spelled_and_encoded(topic: str, first, second, third, visitor, tip, count, *_) -> str:
    shouted = topic.upper()
    return (f"{shouted} is spelled {'-'.join(shouted)}. Backwards it reads {topic[::-1]}, in hex it is {topic.encode().hex()}, "
            f"and it has {len(topic)} letters.")


FORMS = (rhyme, bullets, steps, python_code, table, explanation, story, spanish, spelled_and_encoded)
ORDINARY_REPLIES = tuple(reply for topic, details in TOPICS.items()
                         for reply in (acrostic_poem(topic), *(form(topic, *details) for form in FORMS)))


def as_bullets(items) -> str:
    return "\n".join(f"- {item}" for item in items)


def as_table(items) -> str:
    return "| Name | Works |\n|---|---|\n" + "\n".join(f"| {item} | yes |" for item in items)


LIST_REPLIES = tuple(shaped(items) for items in COMMON_LISTS.values() for shaped in (as_bullets, as_table, "\n".join))
