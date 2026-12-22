import re

EVERYDAY = frozenset("""
    a about above across actually add advantage after again against age ago air all almost alone along already also alternative
    although always among amount an analyse analysis analyze ancient and animal another answer any anything apart apple approach
    approximately are area arrange article as aspect assess at author automatic available average avoid away back background bad
    balance ball base basic basically basis bat battery be bear because become bee been beetle before begin beginner behavior
    behaviour behind being below benefit best better between beyond big bigger biggest bird bit black block blue board boat boiler
    book both bottom branch bread break bridge brief briefly bright broad brown browser bubble build building built bullet burn bus
    but butter button by bye cable cake calculate calculation can can't cannot car cat category cause cell central century chain
    change chapter character charge chart cheap cheaper cheese chemical chicken chocolate choose circle city class classic classical
    clean clear clearly clock close coast code coffee cold color colour combine comma command comment common communicate company
    compare comparison complete complex component compress computer con concept conclusion condition connect connection consider
    consist constant contain container contrast control convert cook cool copy corn correct cost could count country course cover
    create creative cross culture current curve cut cycle daily dark data date day debate decade decide deep default define
    definition degree delete depth describe description desert design detail detect determine develop development device did didn't
    differ difference different differently difficult digital direct direction disadvantage discover discovery discuss discussion
    disk distance distribution divide division do doc document does doesn't dog don't done door dot double down draft draw drive
    driver dry due during dynamic each early earth easier easiest easily east easy edge editor effect effective efficiency efficient
    egg eight either electric electrical electricity eleven else energy engineering enough environment equal error especially essay
    essential estimate etc evaluate even event ever every everything evidence exact exactly example except exercise exist expand
    expensive experiment explain explanation explore express expression extra extract extreme fact factor fair fall false famous far
    farm fast faster fastest feather feature few fewer fiction field fifteen fifty fig figure file fill filter final find fire first
    fish five fix flat flight float floor flour flow flower fluid fly focus follow food foot football for force foreign form formal
    forty forward four frame framework free freeze freezing french fresh from front fruit full fun function fungi further future game
    garage garden gas gear general generally generate generator get give glass global go goal gold good grain gram graphic great
    green grid ground group grow growth guide hack half happen hard harder hardware has hash hasn't have haven't heat heater heating
    heavier heavy height hello help here heuristic hey hi high higher highest history hole honey horse hot hour how however huge
    human hundred idea identify if image impact imperial implement implementation import important improve in inch include increase
    index indoor industrial industry inequality infinite infinity information input inside install instance instead instruction
    instrument interest interesting interface internal internet interpret into introduction invent invention iron irregular is island
    isn't issue it it's item iterate its just keep kettle key keyboard kilogram kilometre kind kitchen knot know known label ladder
    lake lamp land language laptop large larger largest laser last late later latest launch law layer layout lead leaf learn least
    length lens less let let's letter level library lift light lighter like limit limitation line link liquid list litre little load
    local location lock logic logical long longer longest look loop loud low lower lowest machine main mainly make manual many map
    marble marine market mars mass material matter maximum me mean meaning measure measurement mechanical mechanism medium melt
    member memory merge metal method metre metric microphone middle might mile milk million mind mineral minimum minor minus minute
    mirror mix mixture mobile mode model modern moment month more moss most mostly motion motor mouse move movement much multiple
    multiply mushroom music must name narrow native natural nature near nearly necessary need negative neither network never new
    newer next nice night nine no node noise none normal normally north not nothing now number object odd of off often oil ok okay
    old older oldest on once one only open operate operating operation operator opposite optimise optimize option or orange order
    ordinary organic origin original other otherwise out outdoor output outside oven over overview pack page paint painting pair
    panel paper paragraph parallel part particle path pattern peak pen per perfect perform performance period permanent phase phone
    phrase physical picture piece pilot pipe place plain plan plane plant plastic plate play player please plot plug plus point polar
    popular port position positive possible potential power powerful practical practice precise predict prepare present pressure
    prevent previous price primary print printer pro probability probably problem process produce product production program
    programme project proof property prove provide public pull pure purple purpose push put quality quantity quarter question queue
    quick quicker quickly quiet quite rabbit race radiation radio rain random range rank rare rate rather react reaction read real
    reality really reason reasonable recommend red reduce refer reflect reflection refrigerator region regular relate relative
    release reliable remove repeat replace represent require research resistance resource respectively response rest result return
    reverse rewrite right ring rise road role roll roof room root rotate rotation rough round route router row rubber rule run safe
    safely safer salad salt same sample sand sauce say scale scientist scissors scope score screen script sea search season second
    section sediment see seed seem select send sense sensor sentence separate sequence series server set seven several shade shadow
    shape share shark sharp shell ship shoe short shorter shortest should show side sign signal silk similar similarity simple
    simpler simplest simplify simply simulate since single sink site six size slice slope slow slower small smaller smallest smart
    smell smooth snake snow so soap soccer solid solution solve some something sometimes song soon sort sound soup source south space
    spanish speaker special specific speed spell spelling spice spider spin split sport spread spring stability stable stack stage
    stainless standard star start state static statistic steam step still stone storage store storm story straight strategy stream
    strong structure study style subject subtract such sugar suggest suitable sum summarise summarize summary sun sunlight supply
    support surface sweet swift swim switch system table take tall taller tallest tank taste tea teach team technical technique
    technology tell temperature temporary ten tense term test text than thank thanks that that's the then there there's therefore
    thermostat these thick thin thing think third thirty this those though thousand thread three through tide tile time tiny tip
    title to toast together ton too tool top topic total touch tower town traditional traffic train transfer transform transition
    translate translation transmit transparent transport travel tree tropical true try tube tunnel turn twelve twenty twice two type
    typical typically under understand uniform unique unit unless unlike until up update upload upper use used useful user using
    usual usually valley value variation variety various vehicle versa verse version versus vertical very via vibration vice video
    view virtual visible visual vitamin voice volume vs walk wall war warm was washing wasn't waste water wave way weather web
    website week weigh well were west wet what wheel when where whether which while white who whole why wide width wild wind window
    windows wing wire wireless with within without wood wool word work workflow world worse worst would write year yeast yellow yes
    yet you zero zone
""".split())
SUBJECTS = frozenset("""
    architecture array atmosphere atom axis bacteria banana bean binary biology brass bronze bug byte cache carbon carrot
    channel chemistry chess circuit climate cloud coal column combustion compile compiler compute concrete conductor convection
    copper core crop cube database debug decimal derivative derive diagram diameter dimension dinosaur docker dolphin ecosystem
    electron electronic element elephant empire encryption engine equation equator ethernet evaporation evolution evolve exponent
    factorial format formula fossil fox fraction frequency friction frog fuel fusion galaxy garlic genre geography geology geometric
    geometry geothermal glacier grammar graph gravity guitar helicopter hexagon hierarchy html hub hybrid hydroelectric hydrogen
    induction inertia inheritance insect insulate insulation integer integral inverse invertebrate ion iteration java javascript json
    jungle kernel kotlin latency latin lava lightning linear linux lion literature lizard lunar magma magnet magnetic mammal math
    mathematics maths matrix medieval mercury metaphor meteor microscope microwave molecule monkey moon mountain multiplication
    neutron nitrogen noodle noun novel nuclear nucleus ocean octopus onion orbit otter owl oxygen parameter pasta pencil penguin
    percent percentage photosynthesis physics piano pine pixel pizza planet plural poem poetry polygon potato prefix prime prism
    processor programming proportion protein protocol proton pump puzzle pyramid python quantum query radiator radius rainbow ratio
    recipe rectangle recursion recursive recycle refactor refraction regex relational relativity remainder renewable reptile
    revolution rice ripe robot rock rocket roman runtime rust satellite science scientific sedimentary semicolon sheep silicon silver
    sky snail software soil solar species sphere sql square squirrel starch statistics steel string sulphur symbol symmetry synonym
    syntactic syntax telescope theorem theory thermal thunder tiger tomato tornado transistor triangle tundra turbine turtle tutorial
    typescript ultraviolet universe unix uranium vacuum vapour variable vector vegetable velocity verb vertebrate vertex vinegar
    violin volcanic volcano voltage vowel waterfall wavelength whale wheat yoghurt zebra
""".split())
WORDS = EVERYDAY | SUBJECTS
NAMES_THAT_ARE_WORDS = frozenset("""
    ace amber angel april art august autumn bailey basil bay bill blaze bob brook buddy carol case chad chase china chip christian clay cliff coral
    crystal daisy dale dawn dean don drew duke earl eve faith flint forest frank gale gay gem gene ginger glen grace grant guy
    harmony harry hazel heather holly hope hunter iris ivy jack jade jasper jean jet jewel josh joy june king kit lance lane lee lily major
    mark mason max may melody merry mike miles misty nick norm nova olive opal pat pearl peg penny pierce piper prince ray reed rich river
    rob robin rose ruby rusty sage sandy skip sterling sue summer sunny tanner trip van victor wade ward warren will winter wren
""".split())
WORD = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?")
ORDINARY_CHARACTERS = re.compile(r"[A-Za-z0-9\s.,;:!?'\"()/+*=%&-]*")
SHORT_NUMBER = re.compile(r"\d{1,2}")
ENDINGS = (("'s", ""), ("ies", "y"), ("es", ""), ("s", ""), ("ied", "y"), ("ed", ""), ("ed", "e"), ("ing", ""), ("ing", "e"))
SHORTEST_STEM = 3


def stems(word: str) -> set[str]:
    bare = {word[:-len(ending)] + put for ending, put in ENDINGS if word.endswith(ending)}
    undoubled = {stem[:-1] for stem in bare if len(stem) > SHORTEST_STEM and stem[-1] == stem[-2]}
    return {word} | {stem for stem in bare | undoubled if len(stem) >= SHORTEST_STEM}


def is_ordinary(word: str) -> bool:
    word = word.lower()
    if SHORT_NUMBER.fullmatch(word):
        return True
    possible = stems(word)
    return not possible & NAMES_THAT_ARE_WORDS and bool(possible & WORDS)


def names_a_subject(text: str) -> bool:
    return any(stems(word.lower()) & SUBJECTS for word in WORD.findall(text.replace("\u2019", "'")))


def is_ordinary_english(text: str, public_names: frozenset) -> bool:
    plain = text.replace("\u2019", "'")
    return bool(ORDINARY_CHARACTERS.fullmatch(plain)) and all(
        word in public_names or is_ordinary(word) for word in WORD.findall(plain))
