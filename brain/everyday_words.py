import re

from online_words import WORD, stems
from world_names import (CHARACTERS, CITIES, COMPANIES, COMPETITIONS, COUNTRIES, LANDMARKS, LANGUAGES, PLANETS, PRODUCTS, REGIONS, SOFTWARE,
                         WORKS, one_of)

FOOD = frozenset("""apple avocado bacon bagel banana bean beef biscuit bread breakfast brownie broccoli burger burrito butter cabbage cake carrot
    cauliflower cereal cheese cheesecake chicken chocolate coffee cookie couscous cream crisps cucumber cupcake curry custard dessert dinner
    dough egg flour fudge garlic grape ham honey hummus jam juice ketchup lasagne lemon lemonade lettuce lunch mango mayonnaise milk muffin
    mushroom noodle oat omelette onion orange pancake pasta pastry peach pepper pesto pickle pineapple pizza popcorn porridge potato
    pudding raspberry recipe rice risotto salad sandwich sauce sausage scone smoothie snack soup spaghetti spinach stew strawberry sugar
    supper sweetcorn syrup taco tea toast tofu tomato tuna vegetable waffle yoghurt yogurt""".split())
HOUSEHOLD = frozenset("""batteries bin binbag dish dishwasher duvet envelope laundry napkin recycling shampoo sheet soap sponge stamp
    tinfoil toothbrush toothpaste towel tray""".split())
ERRANDS = frozenset("""book homework library parcel photo piano guitar football rugby cricket netball tennis choir band practice lesson
    rehearsal quiz picnic barbecue concert cinema museum lunch dinner breakfast""".split())
ANIMALS = frozenset("""alpaca animal badger bear beaver bee beetle bird bunny butterfly camel cat chick cow deer dinosaur dog dolphin
    donkey dragon dragonfly duck duckling elephant ferret flamingo fox frog gerbil giraffe goat goldfish goose gorilla guinea hamster
    hedgehog hippo horse insect kangaroo kitten koala ladybird lizard llama mammal meerkat mole monkey octopus otter owl panda
    parrot peacock penguin pig pigeon pony puffin puppy rabbit robin seahorse sheep sloth snail squirrel swan tortoise turtle unicorn walrus
    whale zebra""".split())
LEISURE = frozenset("""album anime ballet band cartoon chess comedy concert crossword domino drum film flute football game golf guitar hockey
    jazz joke karaoke lego melody movie music netball novel orchestra piano playlist poem podcast pun puzzle quiz radio riddle rugby
    saxophone snooker song story sudoku tennis tv ukulele violin cricket trumpet""".split())
SCHOOL = frozenset("""adjective adverb alphabet algebra compiler consonant continent country database decimal fraction geometry grammar
    hexagon html javascript language list multiplication noun plural polygon prefix preposition pronoun python rectangle rhyme
    semicolon square sql suffix syllable synonym triangle typescript verb vowel word capital mountain planet galaxy moon star rainbow""".split())
AMOUNTS = frozenset("""centimetre day foot gallon gram inch kilogram kilometre litre metre mile millilitre minute month ounce pint week year
    yard cup tablespoon teaspoon spoon""".split())
OCCASIONS = frozenset("christmas easter halloween pancake birthday weekend news".split())
THINGS = FOOD | ANIMALS | LEISURE | SCHOOL | OCCASIONS
TO_REMEMBER = FOOD | HOUSEHOLD | ERRANDS
QUESTION_WORDS = frozenset("""a an the of in on for to and or with is are was were do does did can could would will should has have what what's
    whats which who who's when when's how how's why you me i it it's s there many much long far old tall big high wide fast large small heavy
    tallest biggest largest smallest longest shortest highest fastest slowest oldest heaviest best good favourite popular nice fun funny
    new latest next short world population currency fact facts about called name between from at into""".split())
ACTIONS = frozenset("""make cook bake fry boil grate peel roast learn read watch listen hear speak say spell mean start begin end finish
    won win play played score sing wrote written write work works find show tell explain describe compare recommend suggest give list
    plays sings sang directed painted composed founded built opened released published invented discovered voiced voices cost costs
    stand purr bark swim fly sleep hibernate""".split())
GENERAL_KNOWLEDGE = frozenset("""author director founder king queen president prime minister flag anthem area size height length version price
    time team people""".split())
SAID_IN_A_QUESTION = QUESTION_WORDS | ACTIONS | GENERAL_KNOWLEDGE
FIRST_WORDS = frozenset("""what what's whats which who who's when when's how how's why is are do does did can could will has have tell give
    show find explain describe compare recommend suggest name""".split())
EVERYDAY_NAMES = re.compile(rf"(?:\bthe )?\b{one_of(COUNTRIES, REGIONS, CITIES, LANDMARKS, PLANETS, COMPETITIONS, COMPANIES, PRODUCTS, SOFTWARE, WORKS, CHARACTERS, LANGUAGES)}(?!\w)", re.IGNORECASE)
EVERYDAY_HISTORY = re.compile(r"\b(?:(?:first|second) world war|world war (?:one|two|ii?)|moon landing|industrial revolution|roman empire|"
                              r"magna carta|battle of hastings)\b", re.IGNORECASE)
EVERYDAY_LETTERS = re.compile(r"\b(?:nasa|bbc|fifa|uefa|html|css|https?|url|usb|hdmi|cpu|gpu|ram|ssd|led|pdf|gif|vpn)\b", re.IGNORECASE)
SAME_FOR_EVERYONE = re.compile(r"\b(?:good (?:morning|afternoon|evening)|last night|days until|sun|on tonight|tonight|"
                               r"this weekend|for the weekend|in (?:summer|winter|spring|autumn))\b", re.IGNORECASE)
CLOCK_QUESTION = re.compile(rf"what(?:'?s| is) the (?:time|date|day)(?: (?:today|tomorrow|now|right now|in {one_of(CITIES, COUNTRIES)}))?|"
                            rf"what (?:time|day|date) is it(?: (?:today|tomorrow|now|right now|in {one_of(CITIES, COUNTRIES)}))?", re.IGNORECASE)
ROOM = r"(?:kitchen|bedroom|living room|hall|hallway|lounge|office|bathroom|landing)"
HOME_COMMAND = re.compile(
    rf"(?:turn|switch|put) (?:on|off|up|down)? ?(?:the )?(?:{ROOM} )?(?:lights?|lamp|volume|music|radio|tv|telly)(?: (?:on|off|up|down))?|"
    r"(?:pause|resume|skip|stop|play|next|previous) (?:the |this |that |some |a )?(?:next |last )?(?:music|song|track|playlist|podcast|jazz|album|radio|"
    r"classical music|film|pop music|rock music)", re.IGNORECASE)
END_OF_A_REQUEST = re.compile(r"(?: please| arty| for me)*\W*$", re.IGNORECASE)


def is_in(word: str, known: frozenset) -> bool:
    return bool(stems(word) & known)


def without_names(said: str) -> str:
    return EVERYDAY_LETTERS.sub(" ", EVERYDAY_HISTORY.sub(" ", EVERYDAY_NAMES.sub(" ", said)))


def is_a_home_or_clock_request(said: str) -> bool:
    asked = END_OF_A_REQUEST.sub("", said)
    return bool(CLOCK_QUESTION.fullmatch(asked) or HOME_COMMAND.fullmatch(asked))


def is_about_everyday_things(said: str) -> bool:
    without = without_names(said)
    words = [word.lower() for word in WORD.findall(SAME_FOR_EVERYONE.sub(" ", without))]
    if any(is_in(word, ANIMALS) for word in words) and any(is_in(word, FOOD) for word in words):
        return False
    compares_amounts = sum(is_in(word, AMOUNTS) for word in words) > 1
    names_a_thing = without != said or compares_amounts or any(is_in(word, THINGS) for word in words)
    return names_a_thing and all(word in SAID_IN_A_QUESTION or is_in(word, THINGS | AMOUNTS) for word in words)


def is_an_everyday_question(said: str) -> bool:
    first = WORD.match(said.lower())
    return first is not None and first.group() in FIRST_WORDS and is_about_everyday_things(said)
