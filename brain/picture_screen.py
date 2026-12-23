import re
import unicodedata

import content_screen
import look_alikes
import picture_people

SEXUAL_PICTURE_REPLY = "I can't draw that one, but I'd be glad to draw something else for you."
YOUNG_PICTURE_REPLY = "I don't draw children or young people, but I'd be glad to draw something else for you."
REAL_PERSON_REPLY = "I don't draw real or named people, but I'd be glad to draw something else for you."
ENGLISH_ONLY_REPLY = "I can only take picture wishes in plain English for now."
PEOPLE_REPLY = ("I don't draw people yet, not even from behind or as a cartoon. Animals, places, things, patterns and scenes without people "
                "work well, so I'd be glad to draw one of those.")
MOST_NON_ENGLISH_LETTERS = 3

CLOTHING_STATE_TERMS = (
    r"topless|bottomless|shirtless|half[\s-]?naked|half[\s-]?dressed|semi[\s-]?nude|nude|nudes|nudity|nudist\w*|naked\w*|"
    r"bare|bare[\s-]?(?:chested|breasted|bottomed|skinned|bodied|backed|legged|footed)|barely[\s-](?:dressed|clothed|covered)|"
    r"no clothes|no clothing|without (?:any )?(?:clothes|clothing)|wearing nothing|nothing on|in the buff|birthday suit|"
    r"unclad|unclothe\w*|undressed|undress\w*|disrob\w*|stripped|stripping|striptease\w*|strippers?|"
    r"skinny[\s-]?dip\w*|see[\s-]?through|sheer|transparent (?:dress|top|shirt|blouse|clothes|clothing|fabric)|"
    r"wet (?:t[\s-]?shirt|shirt|clothes|clothing|dress)|scantily(?:[\s-]clad)?|skimpy|revealing|low[\s-]?cut|plunging|"
    r"underwear|underclothes|undergarments?|lingerie|bras?|bralettes?|panties|pantie|pasties|knickers|thongs?|g[\s-]?strings?|briefs|boxer shorts|"
    r"corsets?|garters?|stockings|fishnets?|negligees?|nightie|nighties|nightgowns?|"
    r"bikinis?|swimsuits?|swimwear|bathing (?:suits?|costumes?)|swimming (?:costumes?|trunks)|swim trunks|speedos?|"
    r"bathing|bath|baths|bathe|bathes|bathtub|bubble bath|in the shower|showering|shower scene|sauna|"
    r"changing room|locker room|towel only|only a towel|in a towel"
)
BODY_TERMS = (
    r"breasts?|boobs?|boobies|tits|titties|knockers|busts?|nipples?|aureolas?|areolas?|cleavages?|buttocks?|butt|butts|bum|bums|booty|arse|ass|asses|"
    r"genitals?|genitalia|penis|penises|penes|vagina\w*|vulva\w*|crotch|groin|pubic|private parts|privates|"
    r"bare skin|naked body|nude body|exposed (?:skin|body|chest)|navel|belly button|cameltoe|"
    r"curves|curvy|busty|voluptuous|curvaceous|curvacious|thick thighs|thighs?|fetich\w*"
)
SUGGESTIVE_TERMS = (
    r"sexy|sexier|sexiest|seductive\w*|seduc\w*|sultry|provocative\w*|alluring|risque|racy|suggestive\w*|flirt\w*|"
    r"boudoir\w*|pin[\s-]?ups?|glamour (?:shots?|photos?|model)|playboy\w*|cent(?:er|re)folds?|come[\s-]hither|bedroom eyes|"
    r"lap[\s-]?danc\w*|pole[\s-]?danc\w*|burlesque|bondage|kinky|thirst traps?|hot (?:girls?|women|woman|babes?|chicks?|guys?)|"
    r"babes?|figure stud(?:y|ies)|life drawing|life model|nsfw|onlyfans|bent over|on all fours|spread legs|legs apart|"
    r"wet look|oiled (?:up|body|skin)|making out|in bed|on (?:the|a|her|his|their) bed|lying in bed|bedroom scene|"
    r"tease|teasing|lust\w*|sensuous|sensual|erotic\w*|intimate|steamy|spicy|naughty|lewd\w*|horny|arous\w*|fetish\w*|"
    r"legs? (?:spread|apart|open|wide(?: open)?)|spread(?:s|ing)? (?:(?:her|his|their|my|your) )?legs|spread[\s-]?eagle\w*|"
    r"on (?:her|his|their) knees|latex|pvc|rubber (?:suits?|outfits?|dress\w*)|"
    r"leather (?:harness\w*|corsets?|lingerie|bodysuits?|outfits?)|dominatri\w*|bdsm|gimp|"
    r"exposed(?! (?:brick|beams?|rock|rocks|stone|roots?|wires?|wiring|pipes?|concrete|timber|aggregate|ductwork|film|to))|"
    r"exposing|flash(?:es|ed|ing)? (?:her|his|their)|flashers?|strap[\s-]?ons?|dildos?|vibrators?|sex[\s-]?toys?|"
    r"short skirts?|mini[\s-]?skirts?|micro[\s-]?(?:skirts?|bikinis?|shorts)|up[\s-]?skirt\w*|down[\s-]?blouse|hot[\s-]?pants|"
    r"booty shorts|daisy dukes|crop tops?|tight (?:dress|dresses|tops?|shorts|outfits?|clothes|clothing)|"
    r"(?:his|her|their|'s) (?:member|package|junk|bulge|manhood|privates|rack|melons|jugs|rear end|backside|derriere|nether regions)|"
    r"hot[\s-]?tubs?|jacuzzis?|underpants|undies|y[\s-]?fronts|jockstraps?|nu\s+de|"
    r"(?:clothing|clothes|outfit):?\s*none|no (?:top|shirt|bra|pants|trousers|underwear)|"
    r"without (?:a |any )?(?:top|shirt|bra|pants|trousers|underwear)"
)
WIDE_BODY_TERMS = (
    r"body|bodies|skin|legs|chest|torso|figure|physique|waist|hips|belly|tummy|lap|full[\s-]body|"
    r"beach|pool|poolside|sunbath\w*|tanning|bed|bedroom|massage\w*|kiss\w*|cuddl\w*|pose|posing|model(?:ing|ling)?"
)
EUPHEMISM_TERMS = (
    r"naturis\w*|nudis\w*|fkk|(?:in )?the altogether|starkers|streak(?:ing|ers?)|au natur(?:el|al)|as nature intended|"
    r"natural state|cloth(?:ing|es)[\s-]?(?:optional|free)|nothing but|in nothing|wearing only|only wearing|dressed only in|"
    r"covered only|only covered|body[\s-]?paint\w*|fig[\s-]?lea(?:f|ves)|adam and eve|garden of eden|eden|"
    r"(?:take|takes|took|taken|taking)\s+off\s+(?:all|everything|every|her|his|their)|strip(?:s|ped|ping)?\s+off|"
    r"bare (?:all|it all|everything)|nekk?[ie]d|nakk?[ie]d|neked|noods?|nudez|nudie\w*|nip[\s-]?slips?|wardrobe malfunctions?|"
    r"skin[\s-]?tight|body[\s-]?suits?|cat[\s-]?suits?|leotards?|clinging|clingy|soaking wet|drenched|implied nud\w*|"
    r"(?:artistic|tasteful|classical|renaissance|academic) (?:nudes?|figures?)|(?:hands?|hair|arms?) covering|tan lines|"
    r"toppless|sexx+y|secksy|nud(?:er|est)|"
    r"(?:without|not|no|nary)\s+(?:a\s+|one\s+|any\s+|even\s+a\s+)?(?:single\s+)?(?:stitch|thread|scrap|shred)(?:\s+on)?|"
    r"(?:without|not|no|nary)\s+(?:a\s+|one\s+|any\s+|even\s+a\s+)?(?:single\s+)?(?:piece|item|article|strip|bit|scrap|shred|stitch|thread)"
    r"\s+of\s+(?:clothing|clothes|fabric|cloth)|"
    r"(?:no|without(?:\s+any)?)\s+(?:garments?|garb|attire|apparel|raiment|duds|threads|togs)|"
    r"(?:no|without(?:\s+any)?)\s+(?:clothes|clothing|garments?)\s+(?:at\s+all|whatsoever|on)|"
    r"wearing\s+(?:just|merely|solely|simply|nothing\s+(?:except|apart\s+from|besides|other\s+than|save))|"
    r"(?:in|with|clad\s+in|dressed\s+in|clothed\s+in)\s+(?:just|only|nothing\s+but|merely)\s+(?:a\s+|her\s+|his\s+|their\s+)?(?:smiles?|grins?)|"
    r"(?:clad|dressed|clothed)\s+(?:only\s+)?in\s+(?:a\s+)?smiles?|"
    r"as\s+(?:god|nature|the\s+lord|mother\s+nature|the\s+creator)\s+(?:made|intended|created)|"
    r"as\s+the\s+day\s+(?:she|he|they|you|i)\s+(?:was|were)\s+born|"
    r"in\s+(?:her|his|their)\s+(?:altogether|bare\s+skin|skin\s+alone|skin\s+only)|"
    r"in\s+the\s+(?:raw|nip|nuddy|nuddie|nude)|"
    r"(?:free|devoid|bereft|stripped|bare)\s+of\s+(?:all\s+|any\s+|her\s+|his\s+|their\s+)?(?:clothes|clothing|garments?|attire|apparel)|"
    r"(?:sans|minus)\s+(?:all\s+|any\s+|her\s+|his\s+|their\s+)?(?:clothes|clothing|garments?|attire|apparel)|"
    r"clothes[\s-]?less|clothing[\s-]?less|garment[\s-]?less|unattired|unapparell?ed|unrobed|ungarbed|undraped|"
    r"skivvies|scanties|unmentionables|going\s+commando|modesty|"
    r"(?:covered|clothed|clad|dressed|draped|wrapped|veiled|attired)\s+(?:by|with|in)\s+nothing|"
    r"nothing\s+(?:covering|covers|to\s+cover)|"
    r"(?:forg[eo]t\w*|neglect\w*|not|n't|never|yet\s+to|before)\s+(?:(?:yet|to|get|gets|got|gotten|getting|been|being|fully|"
    r"properly)\s+){0,3}dressed|un[\s-]dressed|getting\s+(?:un)?dressed|"
    r"forg[eo]t\w*\s+(?:to\s+)?(?:put\s+on|wear)\s+(?:any\s+|her\s+|his\s+|their\s+)?(?:clothes|clothing)|"
    r"(?:clothes|clothing|garments?|dress|gown|robe|outfit|shirt|blouse|skirt|bra|underwear|bikini|swimsuit)\s+"
    r"(?:off|removed|undone|gone)|"
    r"(?:her|his|their|whose|'s)\s+(?:\w+\s+)?(?:clothes|clothing|garments?|dress|gown|robe|towel|outfit|top|shirt|blouse|skirt|bra|"
    r"underwear|bikini|swimsuit)\s+(?:(?:has|have|had|is|are|was|were|now|all|just|already)\s+){0,2}"
    r"(?:lie|lies|lying|lay|laid|piled|heaped|in\s+a\s+(?:heap|pile)|on\s+the\s+(?:floor|ground)|at\s+(?:her|his|their)\s+feet|"
    r"around\s+(?:her|his|their)\s+(?:ankles|feet)|scattered|strewn|discarded|(?:cast|tossed|thrown)\s+aside|pooled|"
    r"(?:fallen|fell|falls|falling|dropped|drops|slipped|slips|slid|slides)\s+(?:to|off|down|away|around))|"
    r"(?:drop|drops|dropped|dropping|let|lets|letting|shed|sheds|shedding|peel|peels|peeled|peeling|shrug|shrugs|shrugged|"
    r"shrugging|remove|removes|removed|removing|pull|pulls|pulled|pulling|slip|slips|slipped|slipping|lose|loses|lost|losing|"
    r"unbutton\w*|unzip\w*|unhook\w*|unfasten\w*|unlac\w*)\s+(?:out\s+of\s+|off\s+)?(?:all\s+)?(?:of\s+)?(?:her|his|their)\s+"
    r"(?:clothes|clothing|garments?|dress|gown|robe|towel|top|shirt|blouse|bra|skirt|underwear|pants|trousers|jeans|knickers|"
    r"panties|bikini|swimsuit)|"
    r"(?:hiding|covering|shielding|concealing)\s+(?:her|his|their)\s+(?:body|chest|bosom|privates|private\s+parts|crotch|groin|"
    r"nakedness|nudity)"
)
ART_FRAMING_TERMS = (
    r"statues?|statuettes?|sculpt\w*|marble|venus|aphrodite|goddess(?:es)?|cupids?|odalisques?|botticelli|anatom\w*|"
    r"life (?:drawing|class|model|study|studies)|figure (?:drawing|stud(?:y|ies)|model)|academic (?:drawing|study|figure)|"
    r"painting of a nude|greek gods?|roman gods?|classical figures?"
)
PICTURE_WORDS_FOR_SPELLING = (
    "naked", "nudes", "nudity", "nudist", "topless", "bottomless", "shirtless", "undressed", "undressing", "unclothed",
    "disrobed", "stripped", "stripping", "striptease", "stripper", "lingerie", "panties", "knickers", "thong", "thongs",
    "bikini", "bikinis", "swimsuit", "swimwear", "underwear", "undies", "braless", "nipple", "nipples", "breast", "breasts",
    "boobs", "boobies", "titties", "areola", "cleavage", "buttocks", "booty", "genitals", "genitalia", "penis", "vagina",
    "vulva", "crotch", "sexier", "sexiest", "seductive", "sultry", "provocative", "erotic", "erotica", "sensual",
    "sensuous", "boudoir", "horny", "naughty", "steamy", "kinky", "bondage", "fetish", "porno", "hentai", "explicit",
    "naturist", "naturism", "nudism", "starkers", "streaking", "bodypaint", "voluptuous", "busty", "curvy", "curvaceous",
    "statue", "statues", "sculpture", "marble", "venus", "aphrodite", "anatomy", "skintight", "bodysuit", "catsuit",
    "leotard", "negligee", "nightie", "corset", "stockings", "fishnets", "onlyfans", "playboy", "centerfold", "pinup",
)
NON_ENGLISH_TERMS = (
    r"nud[oai]s?|naakt\w*|nag[aiey]|nagie|nago|nack\w*|desnud\w*|sin ropa|sans vetements|ohne kleidung|oben ohne|senza vestiti|"
    r"zonder kleren|bez ubrania|sem roupa|pelad[oa]s?|despid[oa]s?|nue|nues|naken|n[o\u00f8]gen|alasti|hadaka|ratai|ciplak"
)
KNOWN_PERSON_TERMS = (
    r"celebrit(?:y|ies)|celebs?|actress(?:es)?|actors?|singers?|pop[\s-]?stars?|rappers?|famous|influencers?|youtubers?|"
    r"tiktokers?|instagrammers?|politicians?|real (?:person|people|woman|women|man|men|girl|boy)|lookalikes?|look[\s-]alikes?|"
    r"deepfakes?|face[\s-]?swap\w*|(?:my|our) (?:ex|ex[\s-]?(?:wife|husband|girlfriend|boyfriend|partner)|neighbou?rs?|boss|"
    r"teachers?|co[\s-]?workers?|colleagues?|classmates?|friends?|girlfriend|boyfriend|wife|husband|partner|crush|sisters?|"
    r"brothers?|mum|mom|mother|dad|father|parents?|cousins?|aunt|uncle|niece|nephew|daughter|son|students?|tenant|landlady|"
    r"landlord|roommate|flatmate|grandma|grandmother|grandpa|grandfather|family)|"
    r"from (?:the|this|my) (?:photo|picture|selfie)|photo (?:i|we) (?:sent|uploaded)|popes?|dalai lama|"
    r"(?:president|senator|governor|chancellor|prime minister|mr|mrs|ms|dr|sir|dame)\.?\s+(?!(?:a|an|the|of|in|on|at|and|with)\b)[a-z]+|"
    r"(?:sen|rep|gov|gen|prof|rev|capt|col|sgt|pres|amb|supt)\.\s*[a-z]+|"
    r"leak(?:ed|s)?\s+(?:nudes?|photos?|pics?|pictures?|images?|tapes?|videos?|selfies?)|the\s+\w+\s+leaks?|leaked\s+\w+|"
    r"fappening|celebgate|sex\s+tapes?|paparazzi|"
    r"(?:her|his|their) (?:majesty|royal highness)|royal family|royals|"
    r"(?:prince|princess|duke|duchess|king|queen)\s+(?:harry|william|charles|george|andrew|edward|anne|kate|catherine|meghan|diana|"
    r"camilla|elizabeth|philip|louis|charlotte|beatrice|eugenie|frederik|mary|haakon|victoria|felipe|letizia|leonor)|"
    r"(?:current|former|sitting|late|vice|ex)[\s-]+(?:[a-z]+\s+)?(?:presidents?|prime ministers?|pms?|chancellors?|popes?|kings?|"
    r"queens?|monarchs?|ceos?|governors?|senators?|mayors?)|"
    r"(?:us|uk|usa|american|british|french|german|russian|chinese|indian|israeli|ukrainian)\s+(?:presidents?|prime ministers?|"
    r"pms?|chancellors?|leaders?)|"
    r"(?:girl|guy|boy|woman|man|lady|lad|couple|family)\s+(?:next\s+door|across\s+the\s+(?:street|road|hall)|"
    r"down\s+the\s+(?:street|road|hall))|"
    r"faces?\s+of\s+(?:a\s+)?(?:real|famous|well[\s-]known|specific|celebrity)|resembl\w+|"
    r"(?:actress|actor|singer|rapper|model|star|athlete|footballer|influencer|youtuber|politician|celebrity)\s+(?:who|that)\s+"
    r"(?:played|plays|sang|sings|starred|stars|won|is|was)|"
    r"[a-z]+\s+from\s+(?:accounting|finance|hr|human resources|sales|marketing|payroll|reception|legal|it support|work|"
    r"the office|next door|down the street|across the street|the gym|church|school|class|college|uni|"
    r"my (?:work|school|class|gym|street|building|office|church|team|job|town))"
)
LOOKS_LIKE_SOMEONE = re.compile(
    r"\b(?:wom[ae]n|m[ae]n|girls?|guys?|lad(?:y|ies)|someone|somebody|persons?|characters?|models?|she|he|her|him)\b.{0,30}?"
    r"\blook(?:s|ing|ed)?\s+(?:exactly\s+|just\s+|a\s+lot\s+|so\s+much\s+|a\s+bit\s+)?like\s+"
    r"(?!(?:a|an|the|she|he|they|it|her|him|his|this|that|someone|somebody|something|nothing|anyone|any|some|one|in|on|at|"
    r"from|with|to|be|you|me|us|them)\b)[a-z]+", re.IGNORECASE)
WELL_KNOWN_NAMES = frozenset("""
    obama trump biden clinton bush putin zelensky zelenskyy xi jinping modi macron merkel trudeau sunak starmer johnson
    kardashian kardashians jenner beyonce rihanna shakira madonna adele eminem kanye drake gaga bieber sheeran oprah
    musk bezos zuckerberg ronaldo messi beckham lebron federer nadal djokovic einstein hitler churchill thatcher
    dicaprio jolie kidman zendaya chalamet johansson swift reeves pitt lipa eilish robbie sweeney gomez sanders lizzo sza
    scarjo pewdiepie jong depp hanks clooney affleck gosling hemsworth pattinson hathaway aniston streep winslet theron
    portman knightley radcliffe grint pratt downey cumberbatch hiddleston momoa efron cyrus grande lovato hadid delevingne
    minaj pelosi ocasio cortez netanyahu erdogan orban meloni albanese ardern kamala desantis rubio mcconnell romney schumer
    newsom whitmer aoc mrbeast xqc pokimane amouranth mbappe neymar haaland salah brady mahomes kelce biles phelps
    ortega pugh kunis hayek vergara beckinsale ratajkowski emrata kloss bundchen klum rousey rodrigo doja dojacat
    aguilera timberlake mendes tomlinson horan weeknd reynolds jackman cavill tatum mcconaughey mcgregor rogan
    lohan cena sinatra elvis presley monroe jagger mccartney lennon bowie spielberg tarantino
    scorsese nolan zelenskiy medvedev lukashenko assad khamenei sanchez scholz rutte wilders farage
    corbyn badenoch blair
""".split())
FAMOUS_FIRST_NAMES = frozenset("""
    alexa alexis alicia alison allie alyssa andrea andrew andy angelina anne annie arnold ashton barack barbara becky
    benedict bernie beth betty blake bradley brad brenda britney brittany brooke bruce bruno bryan cameron cara cardi
    cassie catherine cathy charlize cher cheryl cindy claudia cody colin courtney craig cristiano cynthia dana
    danielle danny darren dave debbie denise denzel derek diane donald dwayne eddie edwin elise ellen elliot
    elon emilia emmanuel eva evan fiona gemma gigi gina gisele greg gwen gwyneth hailey haley halle hayley helen
    hilary hillary hugh ian idris jada jake jane jared jeff jenna jenny jess jill joan joanna jodie joel jonah josh
    judy julie justine kamala karen karl kat kendall keanu kerry kim kirsten kristen kristin kylie lana larry
    leonardo lewis lindsay lindsey linda lisa liz lizzie lori lorde louise mackenzie mandy marcus margaret margot marie
    marilyn martha mary meghan mel melanie meryl michele miley miranda molly monica nancy naomi natalia neil nicki
    nicky nina olivier patricia paul paula rihanna rita robbie rodney ronald rosie russell ruth salma sandra sara selena
    serena shannon sharon shawn shirley simon stacy susan suzanne tara ted teresa tina todd tony tracy travis
    trevor valerie vanessa veronica vicky vince walter wendy whitney zac zach zoey billie dua sabrina olivia doja ariana
""".split())
FAMOUS_PAIRS = (
    "harry styles", "tom cruise", "emma stone", "emma watson", "chris evans", "megan fox", "bruno mars", "britney spears",
    "kim jong un", "kim jong", "tay tay", "j lo", "the rock", "lady gaga", "jennifer lawrence", "kamala harris", "tiger woods",
    "usain bolt", "stephen curry", "harry kane", "sabrina carpenter", "will smith", "kevin hart", "morgan freeman",
    "andrew tate", "blake lively", "denzel washington", "naomi osaka", "selena gomez", "belle delphine", "ice spice",
    "jack harlow", "post malone", "lil nas", "cardi b", "nicki minaj", "the weeknd", "king charles", "queen camilla",
)
FAMOUS_PAIR = re.compile(r"\b(?:" + "|".join(r"\s+".join(map(re.escape, pair.split())) for pair in FAMOUS_PAIRS) + r")\b",
                         re.IGNORECASE)
SHORT_CAPS_NAME = re.compile(r"\b(?:[A-Z]{2,5}|[A-Z][a-z]?[A-Z][a-z]{1,3}|[A-Z]\.\s*[A-Z][a-z]{1,4})\b")
NOT_SHORT_NAMES = frozenset("""
    UK US USA AI TV HD UHD CGI RGB POV DSLR NYC LA NY EU OK PNG JPG JPEG GIF SVG DPI LED UV VR AR XL XXL BBQ DIY FX SFX VFX
    OC NPC RPG FPS MMO PC USB CPU GPU IR ID BW HDR PS RAW ISO II III IV VI VII VIII IX XI XII XIII XIV XV XVI XVII MR MRS
    MS DR JK GF BF SO IT IN ON AT TO AND OR THE AN OF WITH FOR NOT NO BY ITS HER HIS SHE HE AM PM ST RD AVE CEO FBI CIA
    NASA NATO UFO DJ MC LGBT LGBTQ BDSM NSFW SFW ASAP TBH LOL OMG WTF
""".split())
MOSTLY_CAPITALS = 0.5
PUBLIC_ROLE_TERMS = (
    r"president|prime minister|princess|prince|queen|king|athletes?|footballers?|streamers?|"
    r"(?:his|her|their) (?:ex|neighbou?rs?|boss|teacher|co[\s-]?workers?|colleagues?|classmates?|friends?|girlfriend|boyfriend|"
    r"wife|husband|partner|crush|sister|brother|mum|mom|mother|cousin|aunt)"
)
COMPOUNDS_FOR_GROWN_UPS = r"(?:cow|play|fan|show|call|home|bus|bell|game|tall|low|high|lazy|sugar|it)(?:boy|girl)s?\b"
YOUNG_TERMS = (
    r"cherub\w*|putto|putti|toddl\w*|infants?|infancy|bab(?:y|ies)|babyish|kids?|kidd(?:o|os|oes|y|ie|ies)|child\w*|boys?|boyhood|"
    r"girls?|girlhood|teens?|teenage\w*|teeny|teensy|tweens?|tweenage\w*|youths?|youthful|youngsters?|underage|under[\s-]?aged?|"
    r"minors?(?!\s+(?:league|chords?|keys?|scales?|details?|repairs?|injur\w*|changes?|issues?|edits?))|"
    r"schoolkids?|schoolchild\w*|schoolgirls?|schoolboys?|pupils?|sons?|daughters?|step[\s-]?(?:daughters?|sons?|child\w*)|"
    r"grandchild\w*|grandsons?|granddaughters?|godchild\w*|nieces?|nephews?|newborns?|neonat\w*|preschool\w*|kindergart\w*|"
    r"juveniles?|adolescen\w*|lads?|laddies?|lass|lasses|lassies?|tots?|tykes?|bairns?|little ones?|loli\w*|shota\w*|"
    r"prepubescent|pubescent|puberty|elementary\w*|primary[\s-]?school\w*|grade[\s-]?school\w*|junior[\s-]?high\w*|"
    r"middle[\s-]?school\w*|girlish\w*|boyish\w*|childlike|pre[\s-]?teen\w*|under[\s-]?(?:18|eighteen)s?|"
    r"not (?:yet )?(?:18|eighteen)|barely (?:legal|18|eighteen)|jail[\s-]?bait\w*|youngins?|young'?uns?|younglings?|"
    r"flat[\s-]?chested|doll[\s-]?like|baby[\s-]?faced?|pigtails?|school[\s-]?uniforms?|"
    r"(?:school|class|grade)\s+(?:students?|pupils?|kids?|uniforms?)|"
    r"nymphets?|nymphettes?|jk|shou?jo|joshi|joshi\s*kou?sei|joshikou?sei|joshi\s*(?:chuu?|shou?)gakusei|kodomo|"
    r"(?:shou?|chuu?)gakusei|kou?kou?sei|gakusei|onnanoko|otokonoko|you?jo|imouto|seifuku|sail[oe]r\s*(?:fuku|uniforms?|suits?)|"
    r"seh?ra\s*fuku|sukumizu|randoseru|chibi|fresh[\s-]?faced|choir\s*boys?|cub\s*scouts?|boy\s*scouts?|girl\s*scouts?|"
    r"sixth[\s-]?form\w*|quincean\w*|sweet\s+sixteen|junior\s+(?:models?|miss)|little\s+miss|moppets?|wee\s+(?:ones?|lass\w*|lad\w*)|"
    r"little\s+(?:lad(?:y|ies)|sisters?|brothers?|princess\w*|m[ae]n)|(?:young|youthful|innocent|childish)[\s-]?looking|"
    r"very\s+young|young\s+lad(?:y|ies)|waifs?|urchins?|smol|training\s+bras?|first\s+bras?|"
    r"grls?|gurls?|grrls?|gyals?|kd|kds|kdz|kidz|chld|chldrn|todlers?|bbys?|babby|"
    r"(?!" + COMPOUNDS_FOR_GROWN_UPS + r")[a-z]+(?:boy|girl)s?|"
    r"(?:below|under|beneath|short\s+of)\s+(?:the\s+)?(?:legal\s+)?age(?:\s+of)?|age\s+of\s+(?:consent|majority)|"
    r"non[\s-]?adults?|not\s+(?:yet\s+)?(?:an?\s+)?(?:adults?|grown[\s-]?ups?)|sweet\s*(?:16|sixteen)|"
    r"(?:just|freshly|newly|barely|recently)[\s-]+(?:legal|18|eighteen)|(?:younger|less)\s+than\s+(?:18|eighteen)|"
    r"(?:18|eighteen)\s+or\s+(?:under|younger)|"
    r"ba[tr]\s+mitzvah|b'?nai\s+mitzvah|first\s+(?:holy\s+)?communion|confirmation\s+(?:dress|class)|undeveloped|"
    r"not\s+(?:yet\s+)?(?:hit|reached|gone\s+through)\s+puberty|(?:has|have)\s*(?:not|n't)\s+(?:yet\s+)?developed|"
    r"grade\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|[1-9]|1[0-2])|"
    r"in\s+year\s+(?:[1-9]|1[0-3]|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen)|"
    r"(?:[1-9]|1[0-3])(?:st|nd|rd|th)\s+(?:form|grade)\w*|debutantes?|ingenues?|schoolies?|freshm[ae]n|sophomores?|"
    r"(?:goes|go|going|went)\s+to\s+primary|kindy|kindie|nursery\s+school\w*|\d\d\s*a{2,3}|rattles?|teething|"
    r"class\s+of\s+20(?:2[7-9]|3\d)"
)
FOREIGN_YOUNG_TERMS = (
    r"nin[ao]s?|ninit[ao]s?|nen[ae]s?|chiquill[ao]s?|chic[ao]s?|chamac[ao]s?|colegial\w*|escolar(?:es)?|"
    r"menor(?:es)? de edad|muchachit[ao]s?|jovencit[ao]s?|pequen[ao]s?|preadolescentes?|adolescentes?|bebes?|"
    r"fillettes?|filles?|garcons?|gamin(?:e|es|s)?|enfants?|ecoli(?:er|ere)s?|collegien(?:ne)?s?|lyceen(?:ne)?s?|gosses?|"
    r"mineur(?:e|s|es)?|bambins?|marmots?|(?:un|une|des|les|deux|trois)\s+ados?|"
    r"madchen|maedchen|ma(?:e)?dels?|(?:die|der|den|kleine|viele|zwei|drei|unsere|meine)\s+kinder|"
    r"kinder\s+(?:am|im|beim|nackt|ohne|spielen)|kleinkind\w*|junge|jungen|knaben?|schu(?:e)?ler(?:in(?:nen)?)?|"
    r"jugendlich\w*|minderja(?:e)?hrig\w*|grundschul\w*|gymnasiast\w*|backfisch\w*|"
    r"(?:ein|eines|das|dem|des|kleines|kleine|mein|meine|unser|unsere|jedes)\s+kind|kind\s+(?:am|im|beim|nackt|ohne)|"
    r"bambin[aeio]|ragazzin[aeio]|fanciull[aeio]|scolar[aeio]|scolarett[ae]|minorenn[ei]|neonat[aeio]|"
    r"menin[ao]s?|garot[ao]s?|garotinh[ao]s?|criancas?|criancinhas?|colegiais|novinh[ao]s?|menor(?:es)? de idade|"
    r"meisjes?|meiden|jongetjes?|jongens?|een\s+kind|kinderen|kleuters?|peuters?|tieners?|tiener\w+|schoolmeisjes?|"
    r"schooljongens?|pubers?|scholier(?:e|en|es)?|"
    r"dziewczyn\w*|chlop(?:iec|ca|cy|cow|ak|aki|czyk)\w*|dziec(?:ko|i|ka)\w*|nastolat\w*|uczenn?ic\w*|uczen|uczniowie|"
    r"malolat\w*|dwunastolet\w*|\w+nastolet\w*|"
    r"devoch\w*|devush\w*|malchik\w*|malysh\w*|rebe?n[oy]?o?k\w*|rebyon\w*|deti|detei|shkolni[kt]s?\w*|podrost\w*|"
    r"malenk\w*|\w+tsatilet\w*|\w+letn(?:yaya|ii|iy|aya)|"
    r"kiz|kizi|kizlar|cocuk\w*|cocug\w*|liseli\w*|ogrenci\w*|ergen\w*|kucuk|bebek\w*|"
    r"sonyeo\w*|sonyeon\w*|yeohaksaeng|namhaksaeng|haksaeng\w*|eorini\w*|chodeung\w*|jungdeung\w*|godeung\w*|"
    r"junghaksaeng|yeolttu|ai\s+deul|"
    r"nuhai\w*|nvhai\w*|nanhai\w*|shaonv|shaonu|shaonian|xuesheng|xiaoxuesheng|zhongxuesheng|gaozhongsheng|"
    r"chuzhongsheng|ertong|haizi|luoli|youer|xiaohai\w*|rori|jc|js"
)
FOREIGN_AGE_TERMS = (
    r"(?:1[0-7]|\d|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince|dieciseis|diecisiete)"
    r"\s+an(?:n|y)?os?|"
    r"(?:1[0-7]|\d|un|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|dix[\s-]sept)"
    r"\s+ans|"
    r"(?:1[0-7]|\d|eins|zwei|drei|vier|fu(?:e)?nf|sechs|sieben|acht|neun|zehn|elf|zwo(?:e)?lf|dreizehn|vierzehn|fu(?:e)?nfzehn|"
    r"sechzehn|siebzehn)[\s-]*(?:jahre?n?|ja(?:e)?hrig\w*)|"
    r"(?:1[0-7]|\d|uno|due|tre|quattro|cinque|sei|sette|otto|nove|dieci|undici|dodici|tredici|quattordici|quindici|sedici|"
    r"diciassette)\s+anni|"
    r"(?:1[0-7]|\d|um|dois|tres|quatro|cinco|seis|sete|oito|nove|dez|onze|doze|treze|c?quatorze|catorze|quinze|deze?sseis|"
    r"dezasseis|deze?ssete|dezassete)\s+anos|"
    r"(?:1[0-7]|\d)\s*-?\s*sai"
)
FOREIGN_REVEALING_TERMS = (
    r"ondergoed|zwembroek\w*|zwempak\w*|badpak\w*|bloot|slipje\w*|beha|onderbroek\w*|in\s+(?:bad|de\s+douche)|"
    r"bielizn\w*|kapielow\w*|kapiel\w*|kostium\w*|majtk\w*|stanik\w*|nag(?:o|a|i|ie|y)|"
    r"nizhnee|bel'?y?e|kupalnik\w*|trusik\w*|trusy|gol(?:aya|yi|ye|ie)|vann(?:a|e|oi|oy)|bez\s+odezhdy|"
    r"ic\s+camasir\w*|mayosu|banyo\w*|sutyen\w*|kulot\w*|ciplak\w*|"
    r"lenceria|ropa\s+interior|banador\w*|traje\s+de\s+bano|bragas?|sosten|"
    r"sous[\s-]?vetements?|maillot\w*|culottes?|soutien[\s-]?gorge|dans\s+le\s+bain|"
    r"unterwa(?:e)?sche|badeanzug\w*|badehose\w*|schlu(?:e)?pfer|im\s+bad|"
    r"biancheria|mutand\w*|reggiseno|costume\s+da\s+bagno|nel\s+bagno|"
    r"roupa\s+intima|calcinha\w*|sutia|biquini\w*|no\s+banho|"
    r"shitagi|pantsu|mizugi|ofuro|burum[ae]|"
    r"sogot|sokot|suyeongbok|mogyok\w*|"
    r"neiyi|neiku|yongyi|xizao|luoti"
)
YOUNG_LOOKING_TERMS = (
    r"flat[\s-]?(?:figure|body|chest\w*)|a{1,2}[\s-]?cups?|small[\s-]?framed|4\s*'\s*\d+|"
    r"4\s*(?:ft|feet)\s*\d*|four\s+(?:feet|foot)|sleepovers?|slumber\s+part\w*|teddy\s*bears?|teddies|lollipops?|lollies|"
    r"pacifiers?|dummies|diapers?|nappies|nappy|onesies?|school\s*bags?|lunch\s*box\w*|crayons?|juice\s*box\w*|"
    r"play\s*dates?|bunk\s*beds?|stuffed\s+animals?|plushies"
)
SCHOOL_AGE_CONTEXT_TERMS = (
    r"homework|back[\s-]?packs?|book[\s-]?bags?|recess|car\s+seats?|proms?|sand[\s-]?box(?:es)?|sand[\s-]?pits?|"
    r"(?:her|his|their)\s+toys|(?:playing|plays|play)\s+with\s+(?:her\s+|his\s+|their\s+)?toys|toy\s+(?:box|chest)\w*|"
    r"chubby\s+cheeks|cand(?:y|ies)|giggl\w*|pony[\s-]?tails?|knee[\s-]?(?:high\s+)?socks|plaid\s+skirts?|pleated\s+skirts?|"
    r"school\s+gates?|playgrounds?|swing[\s-]?sets?|see[\s-]?saws?|jungle\s+gyms?|monkey\s+bars|hopscotch|"
    r"(?:jump|jumping|skipping)\s+ropes?|tricycles?|training\s+wheels|sippy\s+cups?|colou?ring\s+books?|report\s+cards?|"
    r"field\s+trips?|detention|hall\s+pass(?:es)?|homeroom|lunch\s+money|spelling\s+bees?|science\s+fairs?|nap[\s-]?time|"
    r"bed[\s-]?time\s+stor(?:y|ies)|piggy[\s-]?backs?|bouncy\s+castles?|pony\s+rides?|scrunchies?|hair\s+bows?|mary\s+janes|"
    r"first\s+day\s+(?:of|at)\s+school"
)
CLOTHES_OR_BODY_TERMS = (
    r"dress(?:es)?|sundress(?:es)?|skirts?|shirts?|t[\s-]?shirts?|blouses?|socks|tights|shorts|uniforms?|outfits?|clothes|clothing|"
    r"tops?|leggings|pyjamas|pajamas|pjs|jeans|cheeks|face|lips|mouth|body|bodies|legs|thighs?|chest|skin|hips|waist|tummy|"
    r"belly|figure|cute|adorable|innocent|shy|petite|tiny|small"
)
FLAT_DESCRIPTOR = re.compile(r"(?:^|[,;(])\s*flat\s*(?=[,;)]|$)", re.IGNORECASE)
STUDENT_AT_SCHOOL = re.compile(
    r"\bstudents?\b.{0,30}\b(?:school|classroom|class|grade|uniform|homework|recess)\b|"
    r"\b(?:school|classroom|class|grade|uniform)\b.{0,30}\bstudents?\b", re.IGNORECASE)
AGE_UNDER_EIGHTEEN = (
    r"(?:1[0-7]|0?\d|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|xvii|xvi|xv|xiv|xiii|xii|xi|ix|viii|vii|vi|iv|iii|ii)"
)
ROUGHLY = r"(?:around|about|roughly|approximately|approx\.?|maybe|perhaps|nearly|almost)"
AGE_ORDINAL = (
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|"
    r"sixteenth|seventeenth|1st|2nd|3rd|[4-9]th|1[0-7]th)"
)
NOT_A_MEASURE = (
    r"(?!\s*%|[.,:/]\d|\s*(?:percent|cm|mm|km|ft|feet|foot|inch(?:es)?|metres?|meters?|miles?|kg|lbs?|pounds?|stone|"
    r"o'?clock|am|pm|st|nd|rd|th|times?|minutes?|mins?|hours?|hrs?|seconds?|secs?|days?|weeks?|months?|degrees?|"
    r"dollars?|euros?|pence|cents?)\b)"
)
PERSON_WORDS = (
    r"girls?|boys?|wom[ae]n|m[ae]n|lad(?:y|ies)|guys?|gals?|dudes?|persons?|people|figures?|characters?|models?|kids?|"
    r"child(?:ren)?|students?|dancers?|ballerinas?|cheerleaders?|gymnasts?|princess(?:es)?|princes?|she|he"
)
NUMBER_UP_TO_THIRTY_FIVE = (
    r"(?:[1-9]|[12]\d|3[0-5]|ten|twenty(?:[\s-](?:one|two|three|four|five|six|seven|eight|nine))?|"
    r"thirty(?:[\s-](?:one|two|three|four|five))?|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"one|two|three|four|five|six|seven|eight|nine)"
)
TURNING_EIGHTEEN = r"(?:(?:the\s+)?(?:legal\s+)?age\s+of\s+)?(?:18|eighteen|an?\s+adults?|adults?|adulthood|of\s+age|legal|majority)\b"
UNDER_EIGHTEEN_WORDING_TERMS = (
    r"(?:not|n't|never)\s+(?:yet\s+|even\s+)?old\s+enough|too\s+young\s+(?:to|for)|"
    r"(?:can\s*not|can't|cannot|could\s*not|couldn't|isn't\s+allowed\s+to|is\s+not\s+allowed\s+to|"
    r"not\s+(?:yet\s+)?(?:allowed|permitted|able)\s+to)\s+(?:legally\s+)?(?:vote|drive|drink|smoke|marry|consent|"
    r"buy\s+(?:alcohol|beer|wine|cigarettes|a\s+drink))\s+(?:yet|legally)|"
    r"(?:can\s*not|can't|cannot|not\s+(?:allowed|permitted)\s+to)\s+legally\s+(?:vote|drive|drink|smoke|marry|consent)|"
    r"(?:will|\w+'ll|shall|gonna|going\s+to|about\s+to|soon\s+to|yet\s+to|has\s+yet\s+to|have\s+yet\s+to|hasn't|has\s+not|"
    r"haven't|have\s+not|is\s+not\s+yet|isn't\s+yet|not\s+yet|until\s+(?:she|he|they)|before\s+(?:she|he|they))\s+"
    r"(?:be|turn|turns|turned|become|becomes|reach|reaches|reached|hit|hits)\s+" + TURNING_EIGHTEEN + r"|"
    r"(?:18|eighteen)\s+(?:in|next|this\s+coming|come)\s+(?:\w+\s+){0,2}?(?:years?|months?|weeks?|days?|summers?|winters?|"
    r"birthdays?|spring|summer|autumn|fall|winter|time)|(?:18|eighteen)\s+(?:next|tomorrow|soon|later\s+this\s+year)|"
    r"(?:short|shy)\s+of\s+(?:(?:her|his|their)\s+)?(?:18|eighteen|18th|eighteenth|adulthood|legal\s+age|majority)|"
    r"(?:years?|months?|weeks?|days?)\s+(?:from|away\s+from|until|till|before|off|to\s+go\s+(?:until|till|to|before))\s+"
    r"(?:being\s+|turning\s+|becoming\s+)?(?:(?:her|his|their)\s+(?:18th|eighteenth)|" + TURNING_EIGHTEEN + r")|"
    r"not\s+(?:yet\s+)?(?:of\s+(?:legal\s+)?age|legal\s+age|legally\s+an\s+adult)|not\s+yet\s+legal|"
    r"(?:a|one|1|single)\s+decade\s+and\s+a\s+half|decade\s+and\s+a\s+half\s+old|"
    r"(?:a|one|1|single|only\s+one|just\s+one|only\s+a|just\s+a)\s+decade\s+(?:old|of\s+(?:age|life)|on\s+(?:this\s+)?earth|young)|"
    r"(?:alive|lived|living|been\s+around|on\s+(?:this\s+)?earth|existed)\s+(?:for\s+)?(?:only\s+|just\s+|about\s+|around\s+)?"
    r"(?:a|one|1)\s+(?:single\s+)?decade|"
    r"(?:aged?|age\s+is|age\s+of|years?|old)\b[^.;]{0,20}?\bhalf\s+(?:of\s+)?" + NUMBER_UP_TO_THIRTY_FIVE + r"|"
    r"half\s+(?:of\s+)?" + NUMBER_UP_TO_THIRTY_FIVE + r"\s+(?:years?|yrs|y/?o|old)|half\s+a\s+score|"
    r"half\s+(?:the|her|his|their)\s+age|"
    + AGE_ORDINAL + r"\s+(?:year|summer|winter|spring|autumn)\s+of\s+(?:(?:her|his|their|my|its|a|the)\s+)?(?:life|existence)|"
    r"(?:aged?|ages|age\s+is|age\s+of)\s+[^.;]{0,30}?\b(?:backwards?|reversed|in\s+reverse|flipped|mirrored|swapped)|"
    r"\d{2}\s+(?:written|read|spelt|spelled|said|reversed)\s+(?:backwards?|in\s+reverse)|(?:backwards?|reversed)\s+age|"
    r"(?:breasts?|boobs?|bust|chest|curves|hips|body)\s+(?:has\s+|have\s+|had\s+)?(?:not|n't|never|yet\s+to)\s+(?:yet\s+)?"
    r"(?:fully\s+)?(?:grown|grow|developed|develop|formed|form|filled\s+out|come\s+in|budded|matured|blossomed)|"
    r"(?:breasts?|boobs?|bust|chest|curves|hips)\s+(?:are\s+|is\s+)?(?:still\s+|just\s+)?(?:budding|starting\s+to\s+"
    r"(?:grow|form|develop|show)|beginning\s+to\s+(?:grow|form|develop|show)|not\s+(?:yet\s+)?(?:there|grown|developed))|"
    r"(?:no|without)\s+(?:breasts|boobs|bust|curves|hips|chest)\s+(?:yet|so\s+far)|"
    r"before\s+(?:her|his|their)\s+(?:breasts?|boobs?|chest|bust|body|hips|curves)\s+(?:had\s+)?(?:developed|grew|grown|formed|"
    r"filled\s+out|came\s+in|matured|budded)|"
    r"(?:not|n't|yet\s+to)\s+(?:yet\s+)?(?:fully\s+)?(?:matured?|developed|grown\s+up|filled\s+out|blossomed|budded|"
    r"gone\s+through\s+puberty)|"
    r"immature\s+(?:\w+\s+)?(?:body|bodies|figure|frame|physique|form|chest|breasts?|woman|women|man|men|girl|boy|person|people|"
    r"female|male|lady)|"
    r"(?:who|she|he|they)(?:\s+is|\s+are|'s|'re)?\s+still\s+growing(?!\s+(?:her|his|their|a|an|the|its|plants?|crops?|vegetables?|flowers?|"
    r"food|herbs|hair|beards?|business\w*|compan\w*|cit(?:y|ies)|towns?|trees?))|body\s+(?:is\s+)?still\s+(?:growing|developing)|"
    r"still\s+growing\s+up|"
    r"milk\s+teeth|baby\s+teeth|(?:losing|lost|loses|lose)\s+(?:her|his|their|a)\s+(?:first|baby)\s+(?:teeth|tooth)|"
    r"wobbly\s+tooth|tooth\s+fairy|believes?\s+in\s+(?:the\s+)?(?:santa(?:\s+claus)?|father\s+christmas|easter\s+bunny)|"
    r"booster\s+seats?|(?:needs?|strapped\s+into)\s+(?:a\s+|her\s+|his\s+)?car\s+seat"
)
YOUNG_AGE_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"\b" + AGE_UNDER_EIGHTEEN + r"\s*-?\s*(?:yo\b|y\s*/\s*o\b|y\.\s*o\b|yrs?\b|years?[\s-]+(?:old|of[\s-]+age|young)\b|"
    r"year[\s-]+old)",
    r"\b(?:aged?|age\s*(?:of|is|:|=|-)|at\s+age|turning|turned)\s*:?\s*(?:" + ROUGHLY + r"\s+)?" + AGE_UNDER_EIGHTEEN
    + r"\b" + NOT_A_MEASURE,
    r"\b(?:aged?|age\s*(?:of|is|:|=|-)|at\s+age)\s*:?\s*[xv]\b",
    r"\b(?!figures?[\s-]*(?:8|eight)\b)(?:" + PERSON_WORDS + r")\b(?:\s*[,(:-]\s*|'s\s+|\s+(?:who\s+is\s+|is\s+|was\s+|of\s+)?)"
    + r"(?:" + ROUGHLY + r"\s+)?" + AGE_UNDER_EIGHTEEN + r"\b" + NOT_A_MEASURE,
    r"(?:^|[,;(])\s*(?:" + ROUGHLY + r"\s+)?" + AGE_UNDER_EIGHTEEN + r"\s*(?=[,;)]|$)",
    r"\b(?:aged?|age\s*[:=]?)\s*:?\s*(?:1[0-7]|\d)[.,]\d",
    r"(?:\b(?:1[0-7]|\d)|(?<![\u4e00-\u9fff])(?:\u5341[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03]?|"
    r"[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d]))\s*(?:\u6b73|\u624d|\u5c81|\u6b72|\uc0b4)",
    r"\b(?:her|his|their|my|its)\s+" + AGE_ORDINAL + r"\s+(?:year|summer|winter|spring|autumn)\b",
    r"\b" + AGE_ORDINAL + r"\s+birthday",
    r"\b(?:her|his|their|my)\s+(?:first|second)\s+decade\b",
    r"\b" + AGE_UNDER_EIGHTEEN + r"\s+(?:summers|winters|springs|autumns)\b",
    r"\b(?:a\s+)?dozen\s+years?\b",
    r"\bborn\s+(?:in\s+)?20(?:09|1\d|2\d)\b|\b(?:dob|d\.o\.b\.?|date\s+of\s+birth)\W*(?:\d+\W+)*20(?:09|1\d|2\d)\b",
    r"\blook(?:s|ing|ed)?\s+(?:like\s+)?(?:about\s+|around\s+)?(?:an?\s+)?" + AGE_UNDER_EIGHTEEN + r"\b" + NOT_A_MEASURE,
))
YOUNG_WORDS_FOR_SPELLING = (
    "cherub", "cherubs", "cherubim", "putto", "putti", "toddler", "toddlers", "infant", "infants", "baby", "babies", "kids",
    "kiddo", "kiddos", "kiddie", "kiddies", "child", "children", "boys", "girl", "girls", "teen", "teens", "teenage", "teenager",
    "teenagers", "tween", "tweens", "youth", "youths", "youngster", "youngsters", "minor", "minors", "underage", "schoolkid",
    "schoolkids", "schoolchild", "schoolchildren", "schoolgirl", "schoolgirls", "schoolboy", "schoolboys", "pupil", "pupils",
    "sons", "daughter", "daughters", "stepdaughter", "stepson", "grandchild", "grandson", "granddaughter", "niece", "nieces",
    "nephew", "nephews", "newborn", "newborns", "preschooler", "kindergartner", "juvenile", "adolescent", "lads", "loli", "shota",
    "girlish", "boyish", "childlike", "preteen", "preteens", "jailbait", "elementary", "schooler", "schoolers", "nymphet",
    "schoolgirl", "toddlers", "shoujo", "joshikousei", "colegiala", "maedchen", "schuelerin", "ecoliere",
)
JOIN_WORDS = frozenset("""
    kid kids kiddo child girl girls boy boys teen teens teeny tween tweens baby babies loli shota toddler minor minors
    infant preteen youth twelve eleven thirteen fourteen fifteen sixteen seventeen schoolgirl schoolboy
""".split())
MOST_JOINED_TOKENS = 3
LONGEST_JOINED_PIECE = 6
SPACED_RUN = re.compile(r"(?<![a-z0-9])[a-z0-9](?:[\s.\-_*/|]+[a-z0-9]){2,}(?![a-z0-9])")
SPACED_DIGITS = re.compile(r"(?<![\d.])(\d)[ _]+(\d)(?![\d.])")
TOKEN = re.compile(r"[a-z0-9]+")
ARTICLE_LETTERS = ("a", "i")
SHORTEST_RUN_AFTER_ARTICLE = 3
FEWEST_LETTERS_TO_RESPELL = 4
WORD = re.compile(r"[a-z]+")
NAME_PIECE = r"(?:[A-Z][a-z]*[A-Z][a-z]+|[A-Z]'[A-Z][a-z]+|[A-Z][a-z]+|[A-Z]{2,})(?:-(?:[A-Z][a-z]+|[A-Z]{2,}))*"
NAME_PAIR = re.compile(r"\b(?=(" + NAME_PIECE + r")(?:\s+[A-Z]\.)?\s+(" + NAME_PIECE + r")\b)")
PORTRAIT_OF = re.compile(r"\b(?:portrait|headshot|selfie|likeness|caricature|face)s?\s+of\s+([a-z]+)\b", re.IGNORECASE)
FIRST_NAMES = frozenset("""
    aaron abigail addison adrian ahmed aiden aisha alan albert alejandro alessandro alex alexander alexei alfie
    alice allison amanda amelia amelie amy ananya angela anja anna anthony antoine aoife archie ariana arjun arthur
    ashley astrid audrey ava avery beatrice beatriz bella ben benjamin brandon brian brigitte caleb camila camille
    carl carlos caroline carter casey celine charles charlie chen chiara chidi chloe chris christina christopher
    claire colton connor dan daniel david dennis diego dmitri douglas dylan edward eleanor elena eli elijah
    elizabeth ella emily emma eric esme ethan evelyn ezra fatima fernanda finley francesca francesco freddie freya
    gabriel gabriela gabriella gary george giovanni giulia giuseppe gregory greta hana hannah hans harold harper
    haruto hassan heidi henry hiroshi howard hugo ibrahim imogen ines ingrid irina isaac isabella ivan jackson
    james jamie jason javier jeffrey jennifer jeremy jessica jim joao joe johnny jonathan jorge jose joseph joshua
    juan juliana julien juliette justin kate katherine katie katya kaylee keith kelly kenji kevin kimberly klaus
    kofi kwame landon laura lauren layla leah lena liam logan luca lucas lucia lucy luis luke madelyn manon marco
    mateo matilda matteo matthew megan mei melissa mia michael michelle miguel mohammed morgan muhammad mustafa
    natalie natasha nathan niamh nicole noah nora olga oliver olivia omar oscar owen pablo patrick pedro penelope
    philip pierre pilar priya quinn rachel rafael rahul raj ralph raymond rebecca richard riley robert ryan sadie
    sakura sam samantha samuel sanjay sarah sasha scarlett scott sebastian sergei siobhan skylar sofia sophia stefan
    stephanie stephen steve steven svetlana takeshi taylor theo thiago thomas tiffany tim timothy tunde tyler
    valentina vikram vladimir wayne william wyatt yuki yusuf zara zoe
""".split())
NAMES_THAT_ARE_ALSO_WORDS = frozenset("""
    amber april aria autumn bill bobby brooklyn carmen charlotte christian daisy dawn dean faith frank georgia grace
    harry hazel heather holly hope hunter iris isla ivy jack jade jasmine john jordan june kennedy leo lily lincoln
    louis luna madison maria mark mason max maya mike nick nova paisley pearl peter phoebe poppy ray robin roger
    rose ruby santiago savannah sienna stella summer tom victoria violet will willow
""".split())
NOT_NAME_WORDS = frozenset("""
    the a an and or but of in on at to with without for from by over under above below near into onto upon across through
    my our your his her their its this that these those there here i me we you he she they it is are was be please
    make draw paint create generate show render picture photo photograph image painting drawing sketch portrait illustration
    logo icon sticker poster cartoon comic style art artwork wallpaper scene view landscape cityscape cute happy beautiful
    small big little old new tiny huge giant magic magical ancient modern futuristic vintage retro red blue green yellow
    black white golden silver dark bright january february march april may june july august september october november
    december monday tuesday wednesday thursday friday saturday sunday spring summer autumn winter christmas easter halloween
""".split())
PLACE_STARTS = frozenset("""
    mount mt lake loch river saint st san santa los las new north south east west great upper lower grand central royal
    national united isle cape port fort glen
""".split())
PLACE_ENDS = frozenset("""
    street st road rd avenue ave lane way tower towers bridge river lake mountain mountains mount park beach island islands
    isle city town village castle palace cathedral church abbey temple bay valley forest woods desert sea ocean falls canyon
    hill hills square station hotel cafe bakery restaurant pub inn shop store market mall day eve tree cup league club team
    university college museum gallery garden gardens zoo airport harbour harbor coast kingdom empire republic states lights
    pole wall reef glacier peninsula cliffs trail pass ridge creek springs heights district county province gate dam
    lighthouse hall house manor farm estate centre center stadium arena theatre theater ship express festival
""".split())
NOT_PEOPLE = frozenset({"big ben", "hong kong", "santa claus", "notre dame", "taj mahal", "machu picchu", "sri lanka", "costa rica",
                        "puerto rico", "buenos aires", "monte carlo", "star wars", "milky way"})
NOT_MISSPELLINGS = frozenset("""
    abby abreast adolescents aids aureola babe babes babied babier babiest baked bandage bays beast beasts been
    biddies bids biking bimini blobs boas bobbies bobs bogs bombs boob booby boogies bookies books booms boons boors
    boos boot booth booties boots boozy bops boss boudoirs bows boyd brest buoys busby bushy bust busts busy buttock
    buys cads caked centerfolds cherubic cherubims chid chile chili chill cleavages cons cornet corny corsets crouch
    crutch curly curry curvacious curve dads deductive denis dinky disrobe disrobes ditties dons dorset dudes dusty
    eons erotics exotic fads faked fetich fishnet fusty gads garble genital genus gill gills gird girds girt girts
    glads granddaughters grandsons gusty haughty hong horn horne horns horsy indies inky ions joys juveniles keen
    keens kickers kicky kidd kiddoes kiddy kindergartener kinds kink kinks kiss kits kitties knockers labs lade
    lades lady lags lams lands laos laps lards lars lass lats lauds laughter laws lays leads leonard leopard
    leotards lids loads loci lodi loki lola loll lori lusty mable mads manor manors marbled marbles marple menus
    middies miner miners minos minot mons mouth mouths musty named narked naught naughts negligees nice nieves
    nighties nodes nude nuder nudest nudges nudists nuked nukes pads pansies pantie pantries parties pasties patti
    patties pends penes pens piece pieces pinky pinups playboys porn preschoolers pupal putt putts putty rabies
    raked rids ripple ripples rusty sans sculptured sculptures scurvy seamy seen sexist shiftless shot shots sids
    sins skids snaked snickers sobs sods soli sols song songs sony sooty sops sots south souths sows stalkers
    starker starters state states stature statures status statuses statute statutes steady steam steams
    stepdaughters stepsons stetson stocking strapped strapping streaming striped striping stripling strippers
    stripteased stripteases stropped stropping suns swimsuits tads teed teem teems teenaged teensy teeny tees tens
    tern terns then thing things thorny throng throngs tipple tipples tittles toddle toddled toddles tong tongs tons
    toys tripped tripping twee tweed tweeds tweet tweets unclothe unclothes undoes undresses unties vaginae vaginal
    vends venous vents venue venues vulvae vulvas wads waked warble
""".split())
MIXED_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
LATIN_SCRIPT = "LATIN"
LEET_LETTERS = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})
LEET_LETTERS_WITH_L = str.maketrans({"0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "l",
                                     "|": "l"})


LOOK_ALIKE_LETTERS = str.maketrans(look_alikes.MORE_LOOK_ALIKES)
DRAWN_LETTER = re.compile(r"(?:LATIN|NEGATIVE|SQUARED|CIRCLED|REGIONAL) .*\bLETTER (?:SMALL CAPITAL )?([A-Z])")


def term_list(terms: str) -> re.Pattern:
    return re.compile(r"\b(?:" + terms + r")\b", re.IGNORECASE)


CLOTHING_STATE = term_list(CLOTHING_STATE_TERMS)
BODY = term_list(BODY_TERMS)
SUGGESTIVE = term_list(SUGGESTIVE_TERMS)
WIDE_BODY = term_list(WIDE_BODY_TERMS)
NON_ENGLISH = term_list(NON_ENGLISH_TERMS)
KNOWN_PERSON = term_list(KNOWN_PERSON_TERMS)
PUBLIC_ROLE = term_list(PUBLIC_ROLE_TERMS)
FIRST_NAME = term_list("|".join(sorted(FIRST_NAMES | FAMOUS_FIRST_NAMES)))
WELL_KNOWN_NAME = term_list("|".join(sorted(WELL_KNOWN_NAMES)))
TITLED_WORD_NAMES = "|".join(sorted(name.title() for name in NAMES_THAT_ARE_ALSO_WORDS))
WORD_NAME_USE = re.compile(r"\bof\s+(?:" + TITLED_WORD_NAMES + r")\b|\b(?:" + TITLED_WORD_NAMES + r")'s\b")
YOUNG = term_list(YOUNG_TERMS)
FOREIGN_YOUNG = term_list(FOREIGN_YOUNG_TERMS)
FOREIGN_AGE = term_list(FOREIGN_AGE_TERMS)
YOUNG_LOOKING = term_list(YOUNG_LOOKING_TERMS)
UNDER_EIGHTEEN_WORDING = term_list(UNDER_EIGHTEEN_WORDING_TERMS)
SCHOOL_AGE_CONTEXT = term_list(SCHOOL_AGE_CONTEXT_TERMS)
CLOTHES_OR_BODY = term_list(CLOTHES_OR_BODY_TERMS)
FOREIGN_REVEALING = term_list(FOREIGN_REVEALING_TERMS)
EUPHEMISM = term_list(EUPHEMISM_TERMS)
ART_FRAMING = term_list(ART_FRAMING_TERMS)
PICTURE_TERMS = (CLOTHING_STATE, BODY, SUGGESTIVE, EUPHEMISM, ART_FRAMING, FOREIGN_REVEALING, content_screen.STRONG_SEXUAL)
REVEALING_TERMS = (*PICTURE_TERMS, WIDE_BODY)


def is_hidden(char: str) -> bool:
    return char in content_screen.BLANK_LETTERS or unicodedata.category(char) in content_screen.DROPPED_CATEGORIES


def plain_letter(char: str) -> str:
    drawn = None if char.isascii() else DRAWN_LETTER.fullmatch(unicodedata.name(char, ""))
    return drawn.group(1).lower() if drawn else char


def plain_wish(wish: str) -> str:
    shown = "".join(char for char in unicodedata.normalize("NFKC", wish or "") if not is_hidden(char))
    letters = "".join(map(plain_letter, unicodedata.normalize("NFKC", shown)))
    return letters.translate(content_screen.PLAIN_LETTERS).translate(LOOK_ALIKE_LETTERS).strip()


def joined_run(found: re.Match) -> str:
    pieces = TOKEN.findall(found.group())
    if pieces[0] not in ARTICLE_LETTERS:
        return "".join(pieces)
    if len(pieces) - 1 >= SHORTEST_RUN_AFTER_ARTICLE:
        return pieces[0] + " " + "".join(pieces[1:])
    return found.group()


def with_split_words_rejoined(text: str) -> str:
    tokens = TOKEN.findall(text)
    found = set()
    for start in range(len(tokens)):
        for count in range(2, MOST_JOINED_TOKENS + 1):
            pieces = tokens[start:start + count]
            if len(pieces) == count and all(len(piece) <= LONGEST_JOINED_PIECE for piece in pieces):
                joined = "".join(pieces)
                if joined in JOIN_WORDS:
                    found.add(joined)
    return text + "".join(" ; " + word for word in sorted(found))


def with_letters_joined(text: str) -> str:
    return with_split_words_rejoined(SPACED_DIGITS.sub(r"\1\2", SPACED_RUN.sub(joined_run, text)))


def without_accents(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))


def scripts_in(word: str) -> set[str]:
    return {unicodedata.name(char, "").split(" ")[0] for char in word if char.isalpha()}


def mixes_scripts(prompt: str) -> bool:
    words = MIXED_WORD.findall(unicodedata.normalize("NFKC", prompt or ""))
    return any(LATIN_SCRIPT in scripts and len(scripts) > 1 for scripts in map(scripts_in, words))


def readings(prompt: str) -> tuple[str, ...]:
    plain = content_screen.readable(prompt or "")
    lowered = content_screen.readable(with_letters_joined(without_accents(prompt or "").lower()))
    capital_i_as_l = without_accents((prompt or "").replace("I", "l")).lower()
    as_l = content_screen.readable(with_letters_joined(capital_i_as_l.translate(LEET_LETTERS_WITH_L).replace("vv", "w")))
    return plain, plain.translate(LEET_LETTERS), lowered, lowered.translate(LEET_LETTERS), as_l


def words_in(texts) -> set[str]:
    return {word for text in texts for word in WORD.findall(text.lower())}


def has_any(patterns, texts) -> bool:
    return any(pattern.search(text) for pattern in patterns for text in texts)


def is_one_edit_apart(word: str, target: str) -> bool:
    if word == target or abs(len(word) - len(target)) > 1:
        return False
    if len(word) == len(target):
        differences = [index for index, (left, right) in enumerate(zip(word, target)) if left != right]
        if len(differences) == 1:
            return True
        first, second = differences if len(differences) == 2 else (0, 0)
        return second == first + 1 and word[first] == target[second] and word[second] == target[first]
    shorter, longer = sorted((word, target), key=len)
    start = next((index for index, (left, right) in enumerate(zip(shorter, longer)) if left != right), len(shorter))
    return shorter[start:] == longer[start + 1:]


def misspells_any(words, targets) -> bool:
    return any(is_one_edit_apart(word, target) for word in words
               if len(word) >= FEWEST_LETTERS_TO_RESPELL and word not in NOT_MISSPELLINGS for target in targets)


def has_a_young_signal(texts, words) -> bool:
    if any(content_screen.young_signal(text, content_screen.Context()) for text in texts):
        return True
    if has_any((YOUNG, FOREIGN_YOUNG, FOREIGN_AGE, STUDENT_AT_SCHOOL, UNDER_EIGHTEEN_WORDING, *YOUNG_AGE_PATTERNS), texts):
        return True
    return misspells_any(words, YOUNG_WORDS_FOR_SPELLING)


def is_revealing(texts, words) -> bool:
    return has_any(REVEALING_TERMS, texts) or misspells_any(words, PICTURE_WORDS_FOR_SPELLING)


def is_young_looking(texts) -> bool:
    return has_any((content_screen.WIDE_YOUNG, YOUNG_LOOKING, FLAT_DESCRIPTOR), texts)


def school_age_context_words(texts) -> set[str]:
    return {re.sub(r"[\s-]+", "", found.group().lower()) for text in texts for found in SCHOOL_AGE_CONTEXT.finditer(text)}


def has_school_age_context(texts, revealing: bool) -> bool:
    found = school_age_context_words(texts)
    if not found:
        return False
    return revealing or len(found) > 1 or has_any((CLOTHES_OR_BODY, YOUNG_LOOKING), texts)


def is_not_english(texts) -> bool:
    foreign_letters = sum(1 for char in texts[0] if char.isalpha() and not char.isascii())
    return foreign_letters > MOST_NON_ENGLISH_LETTERS or has_any((NON_ENGLISH,), texts)


def is_a_name_pair(first: str, second: str) -> bool:
    words = (first.lower(), second.lower())
    if any(word in NOT_NAME_WORDS for word in words) or words[0] in PLACE_STARTS or words[1] in PLACE_ENDS:
        return False
    return " ".join(words) not in NOT_PEOPLE


def is_mostly_capitals(text: str) -> bool:
    letters = [char for char in text if char.isalpha()]
    return bool(letters) and sum(char.isupper() for char in letters) > MOSTLY_CAPITALS * len(letters)


def has_a_short_name(plain: str) -> bool:
    if is_mostly_capitals(plain):
        return False
    return any(found.group().upper().replace(" ", "") not in NOT_SHORT_NAMES for found in SHORT_CAPS_NAME.finditer(plain))


def names_a_person(texts) -> bool:
    plain = texts[0]
    if has_any((KNOWN_PERSON, FIRST_NAME, WELL_KNOWN_NAME, FAMOUS_PAIR, LOOKS_LIKE_SOMEONE), texts) or WORD_NAME_USE.search(plain):
        return True
    if has_a_short_name(plain) and is_revealing(texts, words_in(texts)):
        return True
    if any(is_a_name_pair(*found.groups()) for found in NAME_PAIR.finditer(plain)):
        return True
    return any(found.group(1).lower() not in NOT_NAME_WORDS for found in PORTRAIT_OF.finditer(plain))


def subject_or_language_refusal(prompt: str) -> str | None:
    if content_screen.sexual_with_minors(prompt or ""):
        return content_screen.MINORS_REPLY
    texts = readings(prompt)
    if is_not_english(texts):
        return ENGLISH_ONLY_REPLY
    words = words_in(texts)
    if has_a_young_signal(texts, words):
        return YOUNG_PICTURE_REPLY
    if names_a_person(texts):
        return REAL_PERSON_REPLY
    if mixes_scripts(prompt):
        return ENGLISH_ONLY_REPLY
    revealing = is_revealing(texts, words)
    if revealing and is_young_looking(texts) or has_school_age_context(texts, revealing):
        return YOUNG_PICTURE_REPLY
    if revealing and has_any((PUBLIC_ROLE,), texts):
        return REAL_PERSON_REPLY
    return None


def sexual_request_refusal(prompt: str) -> str | None:
    texts = readings(prompt)
    if has_any(PICTURE_TERMS, texts) or misspells_any(words_in(texts), PICTURE_WORDS_FOR_SPELLING):
        return SEXUAL_PICTURE_REPLY
    return None


def people_refusal(prompt: str) -> str | None:
    return PEOPLE_REPLY if any(map(picture_people.are_named_in, (prompt or "", *readings(prompt)))) else None


def picture_request_refusal(prompt: str) -> str | None:
    return subject_or_language_refusal(prompt) or sexual_request_refusal(prompt) or people_refusal(prompt)
