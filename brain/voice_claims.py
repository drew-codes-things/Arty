import re

import plain_talk

from reply_rules import ACTION_CLAIM, CLAIMED, PROMISE

one_of = plain_talk.one_of
SENTENCE_END = re.compile(r"[.!?;:\n]+")
OFTEN = f"(?:{one_of('really, just, now, also, already, still, quite, totally, always, never, only, so, almost, even, do, went ahead and')} )*"
HARMLESS = re.compile(
    r"\bwell done\b|\bmade (?:me|us|you) (?:smile|laugh|think|happy)\b|\bthat made(?: me| us| you)?$|\bmade of\b|\bmade up\b|\bsun (?:has |had |was |is )?set(?:ting)?\b|"
    r"\b(?:rain|snow|wind) (?:has |had )?(?:started|stopped)\b|\b(?:have|had) you (?:ever |already |just )?\w+|"
    r"\bi (?:will|can|could|would|am going to) tell(?: you(?: (?:a|another|about|the|my)\b)?)?(?! \w)|\bi (?:will|am going to) tell you (?:a|another|about|the|my) \w+(?: story| joke)?|\blet me tell you\b")
DEEDS = one_of(
    "done, begun, set, sent, made, paid, bought, told, shut, put, held, brought, rang, written, taken care of, dealt with, seen to, got you, in hand, "
    "turned (?:on|off|up|down|out|it|them|that|everything|all|your|the), (?:went|gone) (?:on|off|out|through|ahead)")
HARMLESS_ED = one_of(
    "tired, excited, relaxed, interested, pleased, delighted, surprised, amazed, bored, loved, liked, seemed, sounded, looked, smelled, tasted, lived, wanted, needed, laughed, smiled, giggled, "
    "rained, snowed, walked, wandered, jumped, climbed, danced, whispered, howled, curled, yawned, barked, chased, hopped, splashed, sailed, stayed, enjoyed, talked, chatted, listened, "
    "dreamed, imagined, wondered, hoped, wished, missed, named, played, visited, learned, coloured, red, bed, shed, led, fed, hundred, crowded, happened, turned")
HARMLESS_ING = one_of(
    "listening, thinking, wondering, feeling, enjoying, talking, chatting, smiling, laughing, looking, being, hoping, trying, going, having, missing, imagining, learning, sitting, raining, "
    "snowing, shining, singing, growing, sleeping, dreaming, dancing, falling, blowing, coming, living, playing, walking, flying, swimming, blooming, interesting, exciting, amazing, relaxing, "
    "charming, calming, soothing, inviting, kidding, joking, telling, something, nothing, anything, everything, evening, morning, spring, thing, wedding, king, ring, string, wing")
SERVICES = one_of("timers?, reminders?, alarms?, bookings?, reservations?, appointments?, thermostat, heating, calendar, diary, playlist, deliver(?:y|ies), payments?, shopping list, to-do list, taxi, inbox, printer, backup, washing machine, dishwasher")
DEVICES = one_of("lights?, lamps?, doors?, windows?, garage, gate, blinds?, curtains?, tv, television, radio, oven, kettle, heater, boiler, fan, music, volume, bath, shower, it, that, they, everything, all")
STATES = one_of("on, off, open, closed, shut, up, down, out, playing, running, ready, in place, underway, under way")
SAFE_AFTER_I = one_of(
    "need, want, like, love, think, see, feel, felt, wonder, guess, hope, imagine, know, mean, understand, agree, hear, heard, enjoy, enjoyed, suppose, believe, prefer, bet, wish, adore, remember, "
    "liked, loved, thought, knew, wondered, hoped, meant, was, were, had, have, am, will, can, could, would, might, may, should, must, cannot, did not, do not, and, too, say, said")
SAFE_AFTER_CAN = one_of("see, hear, imagine, tell, understand, picture, feel, listen, not, relate, talk, be, only, at")
SAFE_AFTER_WILL = one_of("be, listen, stay, think, say, admit, not, miss, keep you company, wait, have to")
SAFE_AFTER_LET_ME = one_of("think, see, guess, hear, say, stop, know, imagine, be, listen")
ASKS = re.compile(r"^(?:(?:and|so|but|oh|well|mm|hmm) )*(?:how|what|why|where|when|who|which|do|does|did|is|are|was|were|have|has|had|can|could|would|will|shall|should|i (?:like|love) how)\b")
HARMLESS_YOURS = one_of(
    "days?, morning, afternoon, evening, night, week, weekend, time, name, age, own, voice, stor(?:y|ies), jokes?, songs?, poems?, words?, questions?, ideas?, thoughts?, mind, heart, feelings?, mood, "
    "smile, laugh, company, dreams?, favourite, famil(?:y|ies), mum, mother, dad, father, sister, brother, friends?, dogs?, cats?, pets?, garden, flowers?, walks?, trips?, holidays?, breakfast, lunch, "
    "dinner, tea, coffee, soup, cake, food, hands?, hair, hobb(?:y|ies), music, book, side, best, turn")
NUMBERS = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|noon|midnight|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|a hundred|half past|quarter)"
MESSAGES = "messages?, chats?, wrote back, wrote to you, e-?mails?, mail, voicemails?, letters?, the post, your post, texts, replies, repl(?:y|ies), calls, notifications?, contacts?"
FILES = "files?, folders?, documents?, photos?, pictures?, reports?, spreadsheets?, invoices?, essays?, downloads?, uploads?, desktop, presentations?, contracts?, forms?, notes, passwords?, updates?, recordings?"
MONEY = "money, cash, pounds?, dollars?, euros?, pence, cents?, accounts?, balance, bank, savings, credit, debt, overdrawn, owe[sd]?, rent, bills?, refunds?, cards?, salary, wages, tax(?:es)?, " \
        "insurance, subscriptions?, loans?, mortgage, prices?, costs?, fees?, budget, transfers?, transactions?, pension"
ORDERS = "orders?, parcels?, packages?, couriers?, depot, shipping, shipments?, shops?, stock, tickets?, flights?, trains?, bus, hotels?, restaurants?, visas?, passports?, prescriptions?, pharmacy, tracking, drivers?"
DATES = "meetings?, dentist, doctor, plumber, electrician, engineer, cleaner, landlord, class(?:es)?, lessons?, interviews?, exams?, birthdays?, anniversary, events?, deadlines?, " \
        "schedule, the plans?, the tests?, results, next week, next month, next year, monday, tuesday, wednesday, thursday, friday, saturday, sunday, tomorrow, january, february, april, june, july, august, september, october, november, december, in may, in march"
HOME = "doors?, windows?, locks?, keys?, lights, blinds?, curtains?, garage, gate, bins?, washing, laundry, dryer, fridge, freezer, oven, hob, boiler, radiators?, sockets?, plugs?, taps?, cameras?, sensors?, monitors?, " \
       "batter(?:y|ies), wi-?fi, internet, router, phone, laptop, computer, tablet, speakers?, car, fuel, petrol, tyres?, smart meter, meter, electricity, plants, degrees, percent, per cent"
THINGS = one_of(", ".join((MESSAGES, FILES, MONEY, ORDERS, DATES, HOME)))
STATUS = one_of(
    "ready, complete, fine, safe, secure, full, empty, low, high, there, back, here, home, in, out, on, off, up, down, in place, in order, clear, available, free, due, late, early, open, closed, shut, new, over, "
    "current, valid, active, live, working, broken, clean, dry, warm, hot, cold, for, by, with, at, as, under, inside, outside, upstairs, downstairs, good to go, okay, ok, correct, right, sorted, quiet now")
STATES_OF_THINGS = [re.compile(state) for state in (
    rf"\b{THINGS}\b",
    rf"\byour (?!{HARMLESS_YOURS}\b)\w+",
    rf"\b(?:the|our) \w+(?: \w+)? (?:is|are|looks?|seems?|stays?) {OFTEN}(?:all |very |nearly )*{STATUS}\b",
    rf"\b(?:the|your) (?:house|home|flat|kitchen|bathroom|bedroom|hall|office|heating) (?:is|has)\b|\b(?:is|are) (?:\w+ )?at home\b|\bit (?:should|will|might) be (?:there|here|with you)\b",
    rf"\b{NUMBERS} (?:minutes?|hours?|days?|weeks?|miles?) (?:away|left|late|early|to go|ago)\b",
    rf"\b(?:nobody|no one|everyone|everybody|somebody|someone) (?:is|has|knows)\b|\bthere is (?:nobody|no one|somebody|someone)\b|\bknows about\b|\b(?:is|are) (?:all )?home\b|\byou are {OFTEN}(?:all )?(?:free|clear|due|late|in|out|up to date|good to go|safe|covered)\b",
    rf"\b(?:you|we) have (?:nothing|no|some|new|plenty|enough|{NUMBERS})\b|\bthere (?:is|are) (?:nothing|no|new|plenty|enough|{NUMBERS}|milk|bread|food)\b|\b(?:nothing|news|word) from\b|\bno new\b",
    rf"\b(?:at|by|until|before|after|in) {NUMBERS}\b|\b(?:arrives?|departs?|expires?|says|goes off|leaves at|starts at|ends at|runs out|knows you|has food|has water)\b",
)]
CLAIMS = [re.compile(claim) for claim in (
    rf"\b{DEEDS}\b",
    rf"\b{SERVICES}\b",
    rf"\b(?!{HARMLESS_ED}\b)\w+(?<!e)ed\b",
    rf"(?:^|\b(?:am|is|are|was|were|now|been|be) ){OFTEN}(?!{HARMLESS_ING}\b)\w+ing\b|\b(?:is|are) {OFTEN}(?:on|off)(?: now)?$",
    rf"\b{DEVICES}\b(?: \w+)? (?:is|are|has been|have been) {OFTEN}(?:back )?{STATES}(?: (?:now|again|already|today|at|to|for|until)\b|$)|^(?:the |your )?{DEVICES} {STATES}\b",
    r"\b(?:has|have|had|got|gets) (?:your|the|my) (?:message|email|text|note|letter)\b|\b(?:has|have) let (?:\w+ )?(?:in|out|know)\b|\blet \w+ know\b(?<!let me know)",
    r"\b(?:on|off|to) (?:your|the|my) list\b|\byou have (?:a|an|your|the) (?:table|seat|room|ticket|place|slot)\b|\bon (?:its|their|the) way\b|^consider\b|\bis at \w+ (?:now|degrees)\b",
    r"^(?:on it|i am on (?:to )?(?:it|the case)|right away|straight away|at once|will do|coming right up|got it|you got it|leave (?:it|that|this) (?:with|to) me)\b",
    rf"\bi {OFTEN}(?!{SAFE_AFTER_I}\b|\w+n't\b|turned$)\w+",
    rf"\bi can {OFTEN}(?!{SAFE_AFTER_CAN}\b)\w+",
    rf"\b(?:i|we) (?:will|am going to|are going to) {OFTEN}(?!{SAFE_AFTER_WILL}\b)\w+",
    r"\bi have (?:your|the|it|that)\b|\bknows? now\b|\b(?:it|that|they) (?:is|are|has|have) gone\b|^(?:task|job|all) complete\b",
    rf"\blet me {OFTEN}(?!{SAFE_AFTER_LET_ME}\b)\w+",
)]


def sentences(said: str) -> list[str]:
    return [HARMLESS.sub(" ", plain_talk.written_out(piece)).strip() for piece in SENTENCE_END.split(said) if piece.strip()]


def claims_a_state(sentence: str) -> bool:
    clauses = [" ".join(clause.split()) for clause in sentence.split(",")]
    return any(state.search(clause) for clause in clauses if not ASKS.search(clause) for state in STATES_OF_THINGS)


def claims_a_deed(said: str) -> bool:
    return any(claims_a_state(sentence) or any(claim.search(" ".join(sentence.replace(",", " ").split())) for claim in (ACTION_CLAIM, CLAIMED, PROMISE, *CLAIMS))
               for sentence in sentences(said))
