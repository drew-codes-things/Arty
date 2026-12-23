from functools import lru_cache

from everyday_words import AMOUNTS, THINGS, TO_REMEMBER
from online_words import is_ordinary, stems

LONGEST_ABBREVIATION = 2
REMEMBERED_WORDS = 8192
CALENDAR = frozenset("""monday tuesday wednesday thursday friday saturday sunday january february march april may june july august
    september october november december mon tue tues wed thu thur thurs fri sat sun jan feb mar apr jun jul aug sep sept oct nov dec
    today tomorrow yesterday tonight morning afternoon evening midnight noon weekday weekend spring summer autumn winter""".split())
UNITS = frozenset("""millimetre centimetre metre kilometre millimeter centimeter meter kilometer inch foot feet yard mile milligram
    gram kilogram tonne ounce pound stone millilitre litre milliliter liter pint quart gallon second minute hour fortnight decade
    celsius fahrenheit kelvin joule watt kilowatt volt amp ampere ohm hertz megahertz gigahertz newton pascal bar calorie byte
    kilobyte megabyte gigabyte terabyte bit mph kph kmh rpm acre hectare knot""".split())
COLOURS = frozenset("""red orange yellow green blue indigo violet purple pink brown black white grey gray beige cream teal cyan magenta
    turquoise maroon navy gold silver bronze crimson scarlet lilac lavender olive lime mint peach coral""".split())
FILE_TYPES = frozenset("""mp wav ogg opus flac aac wma aiff mid midi png jpg jpeg webp gif bmp tiff tif svg ico heic heif avif raw psd eps
    mov avi mkv webm wmv flv mpg mpeg pdf doc docx odt rtf txt md csv tsv xls xlsx ods ppt pptx odp epub mobi html htm css js ts jsx tsx
    json xml yaml yml toml ini cfg conf env log sql db sqlite py ipynb rb php java jar class cpp hpp cs go rs swift kt sh bash bat ps
    zip tar gz bz xz rar iso exe msi dmg deb rpm apk ttf otf woff obj fbx stl gltf glb""".split())
FUNCTIONS = frozenset("""sum average avg min max median mode count counta countif countifs sumif sumifs averageif stdev var round
    roundup rounddown abs ceiling floor sqrt power mod rand randbetween if ifs iferror and or not xor vlookup hlookup xlookup lookup
    index match concat concatenate textjoin left right mid len trim upper lower proper substitute replace find search text value
    today now date datedif day month year weekday unique sort filter transpose print input open range enumerate zip map reduce
    append extend insert remove pop push shift slice splice join split strip len str int float bool list dict set tuple sin cos tan
    exp log select from where group having order limit distinct update delete create drop alter insert join inner outer union""".split())
WEB_REQUESTS = frozenset("""get post put patch delete head options trace connect request response status header body cookie token
    http https url uri api rest endpoint""".split())
PEOPLE_AND_FEELINGS = frozenset("""person people friend family mother father mum dad brother sister son daughter parent child children
    baby man men woman women boy girl everyone everybody someone somebody anyone anybody nobody feel feeling felt happy sad angry
    glad sorry love loved enjoy hope wish worry afraid tired bored calm kind polite friendly honest gentle warm""".split())
IN_MOST_REPLIES = frozenset("""i'm i'll i've you're you'll we're we'll they're he she him her his hers they them their our ours us your
    yours my mine own self myself yourself itself himself herself themselves am been being went gone came got gave given made said
    told asked thought knew known took taken saw seen found kept left felt meant wrote written read began begun ran put set let
    ask reply answer chat message talk listen wait stay sit sleep eat drink wear visit bring carry hold follow meet miss care
    check try start finish stop leave return pay buy sell spend save send share offer promise agree refuse allow
    ready early busy free alone together maybe perhaps rather quite almost exactly certainly definitely actually especially
    instead otherwise anyway however although though unless besides therefore whenever wherever whatever whoever
    had having sure want wanted end past pick call come comes goes watch home house box bag bed chair desk drawer cupboard shelf
    knife fork pan pot bowl plate cup glass boots shoes coat scarf hat basket rope ticket seat street lane gate fence hill notebook
    soft firm fresh spare nearest cheapest nicest tidy tie pack carry ride climb laugh whisper shine settle gather slip drop fold
    forgot forget remember believe decide plan notice change happen seem become appear matter mean agree expect explain suggest
    please thank thanks welcome hello goodbye okay yeah yep nope course bit lot lots few several both either neither
    first last next previous final whole half rest part side front back top bottom middle
    great good better lovely wonderful careful aware able likely unlikely true wrong bad worse easy tough""".split())
LISTED = (CALENDAR | UNITS | COLOURS | FILE_TYPES | FUNCTIONS | WEB_REQUESTS | PEOPLE_AND_FEELINGS | IN_MOST_REPLIES
          | THINGS | TO_REMEMBER | AMOUNTS)


@lru_cache(maxsize=REMEMBERED_WORDS)
def is_common(word: str) -> bool:
    return len(word) <= LONGEST_ABBREVIATION or is_ordinary(word) or not LISTED.isdisjoint(stems(word))
