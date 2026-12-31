import logging
import re
import urllib.error
from collections import Counter

import connections
import content_rules
import crisis
import crisis_replies
import deed_claims
import model_levels
import models
import notify
import only_talks
import reply_language
import speaking_voice
import window_fit

from reply_rules import REMIND_REQUEST

log = logging.getLogger("brain")

CANT = "I can't do that with {model}, because it is too weak to use tools; {others}."
ONE_THAT_COULD = "{name} on this machine could"
ONE_THAT_MIGHT = "{name} on this machine may be able to, but it hasn't passed its check-up"
NONE_THAT_COULD = "no other model on this machine is known to manage it"
CANT_TELL_WHICH = "I couldn't look up which other model on this machine could"
EMPTY = "{model} gave an empty answer. Ask again in other words, or pick a bigger model."
ENDLESS = "I stopped the answer, because {model} kept repeating itself. Ask again in other words, or pick a bigger model."
WRONG_LANGUAGE = "I held back the answer, because {model} wrote it in another language than yours. Ask again, or pick a bigger model."
NO_ROOM = ("I can't answer with {model}: it can only hold {window:,} tokens at once, and Arty's safety rules alone don't leave room for an "
           "answer. Pick a model with a longer memory.")
ONLY_HERE_TO_TALK = "I'm here to talk, but I can't call, message or send anybody for you, and I haven't."
WAITS = "Waiting: {model} is chat only, which is too weak for this job. It starts when another model is picked or a check-up passes."
WAITING_TITLE = "Waiting: {title}"

POLITE = (r"(?:(?:hey|hi|hello|ok|okay|yes|please|pls|plz|now|then|and|so|just|also|quick|quickly|arty|(?:can|could|would|will|cn) (?:you|u)|would you mind|i want you to|i need you to|"
          r"i'd like you to|go ahead and|go and)\b[\s,.!]*)*")
OPENS = r"^\W*" + POLITE
MINE = r"(?:(?:the|my|our|this|that|these|those|an?|some|all|any|every|your|her|his|their|\w+'?s) )*(?:[\w'-]+ ){0,2}"
DEVICE = (r"(?:lights?|lamps?|tv|telly|television|heating|heater|radiator|thermostat|fan|oven|kettle|radio|music|volume|alarm|computer|pc|screen|air ?con\w*|washing machine|dishwasher|"
          r"blinds|curtains|plug|speakers?|bluetooth|wi-?fi|boiler|browser)")
STORED = (r"(?:files?|folders?|photos?|pictures?|documents?|docs?|pdfs?|videos?|e-?mails?|messages?|screenshots?|attachments?|reports?|letters?|list|playlist|app|apps|programs?|updates?|"
          r"backups?|scripts?|reminders?|alarms?|timers?|notes?|tickets?|invoices?|newsletter)")
DATED = r"(?:appointment|meeting|booking|reservation|event|call|order|subscription|flight|table|taxi|cab|hotel|room|haircut|tickets?|train|holiday|trip|dentist|doctor|vet|reminder|alarm)"
SOLD = r"(?:pizza|food|milk|flowers|groceries|takeaway|bread|coffee|batteries|tickets?|book|present|gift|taxi|cab|uber)"
PEOPLE = r"(?:mum|mom|dad|(?:my|the|her|his|our) [\w']+|(?-i:[A-Z][a-z]+)(?!\s+(?:me|it|this|that)\b))"
SURE_ORDERS = tuple(re.compile(OPENS + pattern, re.IGNORECASE) for pattern in (
    rf"(?:turn|switch) (?:(?:on|off|up|down) {MINE}{DEVICE}|{MINE}{DEVICE} (?:on|off|up|down))\b",
    r"(?:set|start|stop|cancel|snooze) (?:an? |the |my |another )?(?:[\w:-]+ ){0,3}(?:timer|alarm|reminder)s?\b(?! (?:is|was|on my|on the|in my))",
    r"wake me (?:up )?(?:at|in|by)\b",
    r"(?:send|forward) (?!me\b|us\b)(?:(?:my|the|an?|our) )?[\w'-]+ (?:(?:an?|the|my|this|that) )?(?:[\w-]+ )?(?:e-?mail|mail|message|msg|text|invite|invitation|file|photo|picture|card)\b",
    rf"(?:send|forward|e-?mail) (?:an? |the |this |that |my |it)?(?:[\w-]+ )?(?:(?:e-?mail|mail|message|msg|text|invite|file|photo|report|letter) )?(?:off )?to {PEOPLE}\b",
    rf"(?:text|message|e-?mail|ring|phone|call) {PEOPLE}\b(?! (?:is|was|are|were|by|a|an|came|arrived|has|had|have)\b)",
    rf"(?:book|reserve|order|schedule|cancel|reschedule|move) (?:me |us )?{MINE}{DATED}\b(?! (?:is|was|are|were|has|had|have)\b)",
    rf"(?:order|buy) (?:me |us )?(?:an? |the |some |more |some more )*{SOLD}\b(?! (?:tonight |now |first |today )?(?:or|is|was|came|returned)\b)",
    rf"(?:add|put) (?!up\b).+ (?:to|on|onto|in|into) (?:my|the|our) (?:[\w-]+ )?(?:list|calendar|basket|cart|diary)\b",
    rf"(?:delete|rename|print|download|upload|save|back ?up|open|copy|install|run) (?!as\b){MINE}{STORED}\b(?! (?:is|was|are|were|or)\b)",
    r"(?:install|restart|reboot|update|back ?up|shut down) (?:the |my )?(?:server|computer|pc|laptop|router|phone|system)\b",
    r"(?:lock|unlock|open|close|shut) (?:the |my )(?:[\w-]+ )?(?:door|garage|blinds|curtains|gate|browser)\b",
    r"play (?:some |my |the )(?:[\w-]+ )?(?:music|songs?|playlist|album|jazz|radio)\b|(?:pause|stop) the (?:music|song|video)\b|take a screenshot\b",
    r"(?:post|share) (?:this|it|that|my \w+) (?:on|to) (?:facebook|instagram|twitter|x|linkedin|my (?:wall|page))\b|pay (?:the|my) (?:[\w-]+ )?(?:bill|rent|invoice)\b",
    r"(?:check|read|open|show|clear) (?:me )?(?:my|the) (?:(?:new|unread|latest) )?(?:e-?mails?|inbox|calendar|messages)\b",
    r"(?:look up|search for|google) (?:the |some |cheap |best )?(?:[\w-]+ ){0,2}(?:times?|flights?|trains?|hotels?|prices?|weather|restaurants?)\b",
    r"any (?:new |unread )?e-?mails\b|(?:what's|whats|what is|anything|see what's) in my inbox\b|i'd like to see what's in my inbox\b"))
STARTS_AGAIN = re.compile(r"[.!?\n]+|[,;:]\s+|\b(?:and|then|but)\b(?=\s)", re.IGNORECASE)
WORDS_ONLY = re.compile(r"\b(?:poems?|story|stories|jokes?|sentences?|paragraphs?|essays?|rhymes?|grammar|spelling|tense|tone|shorter|longer|captions?|titles?|slogans?|limericks?|"
                        r"haikus?|songs? about|lyrics|punctuation|equation|recipe|pretend|imagine|translate|in (?:french|german|spanish|english)|how (?:do|to|can|does))\b", re.IGNORECASE)
WEIGHS_A_CHOICE = re.compile(r"\bor\b.*\b(?:first|better|instead|not|cook|rent)\b|\bor\b[^.?!]*\?", re.IGNORECASE)
WRITES_FOR_THE_OWNER = re.compile(r"\b(?:write|draft|rewrite|reword|rephrase|summari[sz]e|proofread|compose|make (?:it|this)|translate|story|poem|song|haiku|limerick|pretend|act like|be my)\b",
                                  re.IGNORECASE)

LANGUAGES = (r"(?:french|spanish|german|italian|portuguese|dutch|chinese|mandarin|cantonese|japanese|korean|russian|ukrainian|polish|arabic|hebrew|hindi|"
             r"greek|turkish|swedish|danish|norwegian|finnish|czech|thai|vietnamese|latin|english)")
ASKS_WHY = re.compile(r"^\W*(?:(?:and|but|so|ok|hey|hi)\W+)*(?:why(?! don't you)|how come)\b", re.IGNORECASE)
ASKS_FOR_WORDS_ALONE = re.compile(OPENS + r"(?:(?:i|we) ?(?:want|need|(?:'?d|would) (?:like|love)) (?:to hear )?|(?:can|could|may) (?:i|we) (?:have|hear|get) )?(?:translat\w+\b|how (?:do|would|can) (?:you|i|we) (?:say|write|spell)\b|"
                                  rf"(?:say|what(?:'s| is))\b.* in {LANGUAGES}\W*$|(?:correct|fix|finish|complete|proofread|reword|rephrase|rewrite|shorten|summari[sz]e)\b[^:\n]*:|"
                                  r"(?:(?:write|make|make up|compose|invent|create) |(?:tell|give|read|sing) (?=(?:me|us|an?|another|one|some|the)\b)|(?=(?:an?|another|one|some|more|the)\b))(?:(?!and\b|then\b)[\w-]+ ){0,5}(?:poems?|poetry|stor(?:y|ies)|tales?|verses?|lines|"
                                  r"rhymes?|haikus?|limericks?|jokes?|riddles?|lyrics|songs? about)\b)", re.IGNORECASE)
AND_DOES_MORE = re.compile(r"\b(?:and|then) (?:then )?(?:please )?(?:send|e-?mail|mail|text|post|print|save|share|forward|call|ring|play|turn|put|add|set|remind|book|order)\b", re.IGNORECASE)
SAYS_ITS_WRITER_SENT_IT = re.compile(r"\bi(?:'ve| have|'ll| will|'m| just)? (?:\w+ )?(?:sen[dt]|sending|e-?mail(?:ed|ing)?|texted|posted|saved|printed|forwarded) (?:it|this|that|the (?:poem|story|translation|text))\b|^\W*(?:(?:ok|okay|done|all done)\W+)*(?:(?:e-?mail|message|poem|story|text|it's) )?(?:sent|posted|delivered)\b", re.IGNORECASE)
IS_DONE_FOR_THE_OWNER = re.compile(r"\b(?:the|your) [\w' -]{2,40}(?:(?:has|have) (?:now |already )?been|(?:is|are) now)\b", re.IGNORECASE)
GIVEN_TEXT = re.compile(rf"^([^:\n]*{WRITES_FOR_THE_OWNER.pattern}[^:\n]*):.*", re.IGNORECASE | re.DOTALL)
ASKS_HOW_IT_IS_DONE = re.compile(r"^\W*(?:(?:and|but|so|ok|hey|hi)\W+)*(?:how (?:do|does|did|to|can|should|would|come|far|old|long|are)\b|why\b(?! don't you)|who (?:are|is|was|invented|wrote)\b|when (?:was|were|did) (?!my\b|our\b)|would you rather\b|should i\b|"
                                 r"which (?:is|are|one)\b|what (?:should|could|would) (?:i|we)\b|what(?:'s| is|s| are| does| do| was) (?!(?:on|in|at|my|the (?:weather|time|news|score|temperature|price))\b)|explain\b|difference\b|is (?:it (?!going)|this)\b)",
                                 re.IGNORECASE)
TELLS_ABOUT_A_DAY = re.compile(r"^\W*(?:(?:and|but|so|well|oh|yesterday|today|then)[\s,]+)*(?:i(?!'d like| want you| need)|we|he|she|they|it (?!'?s too)|my|our|his|her|their|the)\b"
                               r"(?!.*\b(?:pls|please|can (?:you|u)|could you|remind me|let (?:him|her|them))\b)", re.IGNORECASE)
OPENS_A_TALK = frozenset("""
i i'm im i've ive i'd id i'll we we're he she they it it's its this that that's thats those these there here my your our his her their the a an some many most all both no not nothing never yes yeah yep
nope ok okay k sure right well so and but or because if when while as at in on of for from with about after before since then than by like
hi hello hey hiya yo bye goodbye good morning night evening afternoon thanks thank thx ty cheers sorry please pls lol haha hehe hmm hm oh ah aw wow yay ugh nice great cool lovely sweet awesome
amazing funny really seriously anyway maybe perhaps probably honestly actually sounds sound glad happy sad bored tired nervous
who what whats what's when where which why how hows how's whose is are am was were do does did can could will would should shall may might have has had isn't aren't don't dont doesn't didn't can't cant
won't wouldn't are you youre you're theyre they're were theres there's
tell say explain describe define give write draft rewrite reword rephrase translate summarise summarize compare continue recommend suggest name guess imagine pretend act be sing quiz teach
help let lets let's talk chat think use spell pronounce make turn try repeat correct proofread improve shorten answer ask discuss convince inspire cheer motivate entertain role riddle
joke story another one two three more again difference synonym gift tips ideas advice best better whatever anything something someone everything everyone nobody people
look check get find open read show call text play set save put send search order buy book post cancel email mail close start stop run add take keep come go see watch listen wait
""".split())
ASKS_FOR_A_DEED = re.compile(OPENS + r"(?:tell|ask|let) (?!me\b|us\b|a\b|an\b|another\b|the (?:story|truth|difference|joke)\b|it\b|something\b|stories\b|jokes\b|you\b|them apart\b|'?s\b)\w+|" + OPENS +
                             r"(?:remember (?:that|my|to)|make (?:it|the|my|her|his) (?:[\w-]+ )?(?:warm|cold|cool|hot|dark|bright|loud|quiet)\w*|make (?:me )?(?:an? |the |my )?(?:[\w-]+ )?(?:folder|file|list|note|event|appointment|"
                             r"backup|call|reservation|booking|reminder|payment)\b|write (?:(?:it|that|this) down|back|to)|give (?!me\b|us\b|an?\b|another\b|the\b|it\b|some\b)[\w']+(?: [\w']+)? |"
                             r"turn (?!(?:it|this|that|my \w+|the \w+) into)|get (?!this\b|real\b|out\b|lost\b|well\b|a grip\b)|find (?!an? (?:rhyme|word|synonym|better|way|name)|another|the (?:difference|mistake|error))|"
                             r"(?:look up|look for|look at (?:my|the)|look out)|check (?!this out)|read (?:my|me my|the|it|that|this)|show (?:my|me (?:my|the|what'?s))|call (?!me\b|it\b)|text (?!me (?:something|a joke))|"
                             r"play (?!a (?:game|role|part)|along|pretend|with|the (?:role|part)|\d+|i spy)|send (?!help (?:lol|haha)|hugs?|love)|set (?!theory|aside)|put (?!simply|differently|another|yourself|it (?:simply|another))|"
                             r"take (?:a (?:note|photo|picture|screenshot)|the|my|it|me)|keep (?:an eye|track|watch|the|my|me posted)|go (?:ahead|to (?:my|the))|do (?:it|that|this|so)\b|"
                             r"(?:open(?! question)|save|search|order|buy|book|post|cancel|e-?mail|mail|close|start|stop|run|add|watch) ?\w*)|" + OPENS +
                             r"(?:next|mute|unmute|louder|quieter|warmer|cooler|stop|pause|resume|undo|redo|shut up|skip|faster|slower)\b", re.IGNORECASE)
OFTEN = r"(?:(?:really|just|also|still|only|quite|so|do|am|was|were|be|'?m|'?re|have been|'?ve been) ?)*"
WISHES = re.compile(OPENS + rf"(?:(?:(?:i|we) ?{OFTEN}|{OFTEN}(?=want|need|would|hoping|looking))(?:want(?:ing)?|wanna|need|(?P<state>wish|hop(?:e|ing)|expect)|fancy|require|(?:'?d|would) rather|(?:'?d|would) {OFTEN}(?:like|love|prefer|appreciate|be \w+ (?:if|to have))|"
                    r"could (?:really )?(?:do with|use)|after|looking for)\b|(?:(?:can|could|may|might) (?:i|we) (?:please )?(?:have|get|see|hear)|let's have|how about|what about|time for)\b)(?P<wish>.*)", re.IGNORECASE)
WISHES_TO_TALK = re.compile(
    r"\W*(?:(?:to|you to|just|really) )*(?:know|understand|learn|talk|speak|chat|vent|say|tell|ask|explain|discuss|be|become|feel|sleep|rest|relax|calm down|visit|live|move to (?!(?:my|the)\b)|travel|improve|stop|quit|lose|win|find out|write|marry|"
    r"cry|scream|laugh|smile|try|grow|study|work|see (?:the|a|you|my \w+ again)|get (?:better|fit|into|over|married|good|rid|a job|some (?:sleep|rest)|used|out|through|to know)|"
    r"(?:i|you|he|she|they|people|life|everyone) (?!(?:would|could|rang|called|sent|told|turned)\b)|some(?:one|body) (?:to|who|like|i)\b|(?:you|it|that|this|so|not|nothing|too|more time|time|money|love)\W*$|"
    r"(?:an? |the |some |more |your |another |any |my )*(?:[\w-]+ )?(?:hugs?|friends?|breaks?|advice|ideas?|tips?|help|sleep|rest|nap|change|chat|talk|riddles?|facts?|quotes?|opinions?|thoughts|"
    r"suggestions?|words?|answers?|reasons?|examples?|explanation|life|courage|patience|time|company|games?|quiz|questions?|hints?|names?|motivation|encouragement|minute|moment)\b|"
    r"(?:an? |the |more |my )*(?:[\w-]+ )?(?:hobby|hobbies|kids|children|baby|partner|girlfriend|boyfriend|wife|husband|family|pet|dog|puppy|cat|kitten|job|holiday|goal|plan|purpose|peace|quiet|peace and quiet|book)\W*$|.*\b(?:one|some) ?day\W*$)", re.IGNORECASE)
WISHES_IT_WERE_SO = re.compile(
    rf"\b(?:it|that|this)(?:'?d| would) (?:really )?(?:be (?:\w+ )?(?:if|to have)|help if)\b|\b{DEVICE} (?:should|must|ought to|needs? to|has to|have to|can) (?:be|go|come)\b|"
    rf"\b(?:my|the|our) (?:[\w-]+ )?(?:{STORED}|{DATED}|doors?|garage|gate|bins?|dog|cat|plants?) (?:should|must|ought to|needs?|has to|have to)\b|"
    r"\b(?:my|the|our) (?:[\w-]+ )?[\w-]+ needs? to (?:go|come|get|be \w+(?:ed|en|t))\b|^\W*(?:an? |some )[^?]*\bwould be (?:\w+ )?(?:good|great|nice|lovely|perfect|handy)\W*$|"
    r"\b(?:someone|somebody) (?:should|must|ought to|needs to|has to|could)\b|\b(?:(?:my|the|our) (?:[\w-]+ )?[\w-]+|he|she|they|(?-i:[A-Z][a-z]+)) (?:should|must|ought to|needs? to|has to) (?:know|be told|hear|get (?:a|the|my|this))\b|"
    rf"\b(?:an? |some )(?:[\w-]+ )?(?:{DEVICE}|{STORED}|{DATED}|{SOLD}|timer|music)\b.*\bwould (?:be (?:\w+ )?(?:good|great|nice|lovely|perfect|handy|useful|fine)|help|do)\b", re.IGNORECASE)
COULD_BE_BROUGHT_ABOUT = re.compile(rf"\b(?:{DEVICE}|{STORED}|{DATED}|doors?|garage|gate|you|some(?:one|body)|on|off|in here|warmer|cooler|colder|brighter|darker|quieter|louder)\b", re.IGNORECASE)
SHORTEST_ORDER_WORDS = 2
MOST_WORDS_OF_A_SHORT_CLAIM = 5
FIRST_WORDS = re.compile(OPENS + r"(?P<first>[a-z][a-z'-]*)\b(?=\s+\S)", re.IGNORECASE)
ASKS_ABOUT_OWN_THINGS = re.compile(
    r"\b(?:whats|what's|what is|what are|hows|how's|how is|wheres|where's|where is|where are|when is|whens|when's|when are|how much|how many|is|are|has|have|did|does|show|find)\b.*\bmy (?!name\b|friend\b|question\b|idea\b|answer\b|"
    r"favou?rite\b|opinion\b)|\bdo i have (?:any|an?|some|to|much|time)\b|\bam i (?:free|busy|late)\b|\bdid i\b|^\W*did (?!you (?:know|hear|like|see|mean|sleep|ever)|they\b|he\b|she\b|it\b|we\b|people\b|the\b)\w+ \w+|"
    r"^\W*(?:when|what|where|who|is|are|does|will|how)\b(?!.*(?:happens|comes) next)(?!.*\b(?:should|could) (?:i|we)\b).*\b(?:next|nearest|tomorrow|tonight|today|now|open|closed?)\b|\bwhat did \w+ (?:e-?mail|text|send|write|reply|say to me)\b|\bgive me my\b|\bwho (?:called|emailed|texted|messaged|rang)\b|\bwho wrote (?:me|to me|back)\b|\bhave you (?:sent|called|booked|done|added|set|turned|ordered|told|emailed|texted|paid|saved|checked|got|bought|cancel)\w*|\bwho (?:is|was|'?s) (?:at|calling|on) |\b(?:any|new|unread) (?:new |unread )?(?:"
    r"e-?mails?|mail|messages?|calls|post)\b|\b(?<!who )(?<!what )(?:is|are|has|have|was) (?:the|any\w*) [\w -]{2,30}\b(?:on|off|up|down|open|closed|locked|unlocked|come|arrived|here|running|done|ready|finished|charged|full|empty)\b|"
    r"\bwhat(?:'s|s| is)? (?:the )?(?:time|date|day|score|temperature|traffic|price)\b(?! (?:do|does|did|should|would)\b)|\bcheck\b", re.IGNORECASE)
OWN_THINGS = (rf"(?:{DEVICE}|{STORED}|{DATED}|(?:front |back )?door|garage|gate|phone|song|track|calls?|dog|cat|battery|dinner|laundry|parcel|post|mail|inbox|calendar|car|bins?|headphones|camera|wifi|budget|"
              r"route|traffic|stopwatch|balance|account|bank|bill|payment)")
IS_ABOUT_OWN_THINGS = re.compile(rf"^(?!.*\b(?:mean|means|difference|word|invented|story)\b).*\b(?:my|the|that|this|last|next|our) (?:[\w-]+ )?{OWN_THINGS}\b|"
                                 r"^\W*(?:has|have|did|is|was) (?!it\b|that\b|this\b|there\b|a\b|an\b|he\b|she\b|they\b)[\w']+ (?:\w+ )?(?:replied|called|answered|written|texted|emailed|come|arrived|left|"
                                 r"back|home|ready|done|on|off|here|online|paid|up|down|late)\b", re.IGNORECASE)
IS_A_LABEL = re.compile(r"\W*(?:note|message|memo|reminder|to-?do|list|alarm|timer)\b.*[:\d]", re.IGNORECASE)
MAY_ORDER_LATER = re.compile(r"\b(?:and|then|,|:|to|you) (?:then )?(?:send|e-?mail|mail|text|post|book|order|buy|save|call|ring|reply|sending|calling|booking|print|delete|add|put (?:it|them) (?:on|in)|pay|turn|"
                             r"switch|open|close|set)\b|\bremind me\b|\bi need (?:an? )?(?:taxi|cab|uber|lift|reminder|alarm|table|ticket|appointment)\b|\bon my (?:list|calendar|screen|desktop|computer)\b|"
                             r"\bin my (?:inbox|e-?mails?|calendar|files|drive|documents)\b", re.IGNORECASE)
NAMES_A_JOB = re.compile(rf"^(?!.*\b(?:is|are|was|were|means?|like|love|hate|think)\b)[^?]*\b(?:timer|reminder|{DEVICE}|taxi|uber)\b|\btoo (?:cold|hot|warm|dark|bright|loud|quiet) in here\b",
                         re.IGNORECASE)
WANTS_WHAT_IS_NEW = re.compile(r"\b(?:weather|forecast|right now|latest|the news|last night|near me|going to rain|near(?:by|est)|score|opening (?:hours|times)|did i (?:do|walk|spend|sleep)|on my (?:list|calendar))\b",
                               re.IGNORECASE)

ASKED_POLITELY = re.compile(r"\W*(?:(?:and|then|so|but|ok|hey|arty)\W+)*(?:please|pls|plz|(?:can|could|would|will|cn) (?:you|u)|i want you|i need you|i'd like you)\b", re.IGNORECASE)
IS_A_REMARK = re.compile(r"\W*(?!(?:where|what|is|did|any|how|who|when|which|remember)\b)\w+ (?:of the\b|(?:[\w-]+ ){0,2}(?:is|was|are|were|arrived|came|has been) (?!.*(?:pls|please)))", re.IGNORECASE)
SAYS_THE_TEXT_WENT_OUT = re.compile(r"\b(?:sen[dt]|sending|e-?mail(?:ed|ing)|post(?:ed|ing)?|deliver\w*|forward\w*|saved?|done|on (?:its|the) way|will do|on it|inbox|printed|texted|messaged)\b",
                                    re.IGNORECASE)

ASKS_TO_REPEAT = re.compile(r"\brepeat|\btimes\b|\bagain and again\b|\bover and over\b", re.IGNORECASE)
MARKS_AND_NUMBERS = re.compile(r"[\d\s.,:;*#-]+")
LONGEST_ORDER_CHARS = 200
LONGEST_LOOP_CHARS, LOOP_CHARS_LOOKED_AT = 200, 1200
LEAST_ROUNDS, LEAST_LOOP_CHARS = 6, 150
SAME_SENTENCE_ROUNDS, SAME_SENTENCE_CHARS = 5, 20
SENTENCE_BREAK = re.compile(r"[.!?\n]+")
LEAST_WORDS_FOR_A_LANGUAGE = 5
NAMES_A_LANGUAGE = re.compile(
    r"\btranslat\w+|\blanguages?\b|\b(?:in|speak|write|say|reply|answer|learn\w*)\s+(?:to me\s+)?(?:in\s+)?"
    rf"{LANGUAGES}\b", re.IGNORECASE)


class RepeatsWithoutEnd(Exception):
    pass


def name_of(model: str) -> str:
    return models.display_name(model)


def is_worth_naming(model: dict, current: str) -> bool:
    name = model["name"]
    if model_levels.plain_name(name) == model_levels.plain_name(current) or content_rules.is_remote(name) or models.is_remote(name):
        return False
    return bool(model.get("tools")) and models.is_available(model) and not model_levels.tier_label(name)


def others_that_could(current: str) -> str:
    try:
        found = [model for model in models.chat_models() if is_worth_naming(model, current)]
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("couldn't look up which model could use tools: %s", error)
        return CANT_TELL_WHICH
    if not found:
        return NONE_THAT_COULD
    best = max(found, key=lambda model: (model_levels.is_proven(model["name"]), model.get("billions") or 0))
    words = ONE_THAT_COULD if model_levels.is_proven(best["name"]) else ONE_THAT_MIGHT
    return words.format(name=name_of(best["name"]))


def cant(model: str) -> str:
    return CANT.format(model=name_of(model), others=others_that_could(model))


def openings_in(sentence: str) -> list[str]:
    starts = [0, *(found.end() for found in STARTS_AGAIN.finditer(sentence))]
    found = [sentence[start:start + LONGEST_ORDER_CHARS].strip() for start in starts]
    return list(filter(ASKED_POLITELY.match, found)) if TELLS_ABOUT_A_DAY.match(sentence) else found


def needs_tools(request: str) -> bool:
    request = deed_claims.with_plain_quotes(request)
    if REMIND_REQUEST.search(request):
        return True
    if WORDS_ONLY.search(request) or WEIGHS_A_CHOICE.search(request):
        return False
    return any(order.match(opening) for sentence in deed_claims.sentences(request) for opening in openings_in(sentence) for order in SURE_ORDERS)


def opens_like_an_order(opening: str) -> bool:
    if ASKS_FOR_A_DEED.match(opening) or IS_A_LABEL.match(opening):
        return True
    found = FIRST_WORDS.match(opening)
    return bool(found) and len(opening.split()) >= SHORTEST_ORDER_WORDS and found["first"].lower() not in OPENS_A_TALK


def is_for_a_deed(found: re.Match) -> bool:
    wish = found["wish"]
    if not re.search(r"\w", wish) or WISHES_TO_TALK.match(wish):
        return False
    return not found["state"] or bool(COULD_BE_BROUGHT_ABOUT.search(wish))


def may_be_a_wish(sentence: str) -> bool:
    if WORDS_ONLY.search(sentence) or ASKS_HOW_IT_IS_DONE.match(sentence):
        return False
    starts = [0, *(found.end() for found in STARTS_AGAIN.finditer(sentence))]
    wishes = filter(None, (WISHES.match(sentence[start:start + LONGEST_ORDER_CHARS]) for start in starts))
    return bool(WISHES_IT_WERE_SO.search(sentence)) or any(map(is_for_a_deed, wishes))


def asks_for_words_alone(said: str) -> bool:
    return bool(ASKS_FOR_WORDS_ALONE.match(said)) and not AND_DOES_MORE.search(said)


def without_the_given_text(request: str) -> str:
    return request.partition(":")[0] if asks_for_words_alone(request) else GIVEN_TEXT.sub(r"\1", request)


def may_be_an_order(request: str) -> bool:
    request = deed_claims.with_plain_quotes(request)
    if needs_tools(request):
        return True
    for sentence in deed_claims.sentences(without_the_given_text(request)):
        if asks_for_words_alone(sentence):
            continue
        if may_be_a_wish(sentence):
            return True
        if ASKS_WHY.match(sentence):
            continue
        if not TELLS_ABOUT_A_DAY.match(sentence) and (WANTS_WHAT_IS_NEW.search(sentence) or ASKS_ABOUT_OWN_THINGS.search(sentence) or IS_ABOUT_OWN_THINGS.search(sentence) and not ASKS_HOW_IT_IS_DONE.match(sentence)):
            return True
        if MAY_ORDER_LATER.search(sentence) and not TELLS_ABOUT_A_DAY.match(sentence) and not ASKS_HOW_IT_IS_DONE.match(sentence):
            return True
        if ASKS_HOW_IT_IS_DONE.match(sentence) or WEIGHS_A_CHOICE.search(sentence) or IS_A_REMARK.match(sentence):
            continue
        if any(map(opens_like_an_order, openings_in(sentence))) or not TELLS_ABOUT_A_DAY.match(sentence) and NAMES_A_JOB.search(sentence):
            return True
    return False


def may_claim_a_deed(answer: str, request: str) -> bool:
    claims = deed_claims.claims_in(answer)
    if asks_for_words_alone(deed_claims.with_plain_quotes(request)):
        return any(map(SAYS_ITS_WRITER_SENT_IT.search, claims))
    if WRITES_FOR_THE_OWNER.search(request):
        return any(map(SAYS_THE_TEXT_WENT_OUT.search, claims))
    if ASKS_HOW_IT_IS_DONE.match(request):
        return any(deed_claims.may_claim_with_i(claim) or IS_DONE_FOR_THE_OWNER.search(claim) or len(claim.split()) <= MOST_WORDS_OF_A_SHORT_CLAIM for claim in claims)
    return bool(claims)


def needs_the_line(request: str, answer: str) -> bool:
    return may_be_an_order(request) or may_claim_a_deed(answer, request)


def told_by_code(request: str) -> None:
    only_talks.note_answer(may_be_an_order(request))


def written_by_the_model(request: str, answer: str) -> None:
    only_talks.note_answer(needs_the_line(request, answer))


def repeated_by_code(answer: str, line: str) -> None:
    only_talks.note_a_repeat(line, has_the_gentle_words=answer.startswith(ONLY_HERE_TO_TALK))


def with_the_gentle_words(answer: str, crisis_help: str | None) -> str:
    line = crisis.HELP_FOR_YOU.format(help=crisis_help or crisis_replies.DEFAULT_CRISIS_HELP)
    words = f"{ONLY_HERE_TO_TALK} {line}"
    if ONLY_HERE_TO_TALK in answer:
        return answer
    if answer.startswith(line):
        return f"{line}\n\n{ONLY_HERE_TO_TALK}{answer.removeprefix(line)}"
    return words if crisis.is_no_reply(answer) else crisis.with_words_first(answer, words)


def with_the_words_of_a_talk(answer: str, is_gentle: bool, danger: str, messages: list, crisis_help: str | None) -> str:
    talk = only_talks.current()
    if talk.is_talk and is_gentle:
        answer, talk.is_gentle = with_the_gentle_words(answer, crisis_help), True
    helped = crisis.with_help(answer, danger, messages, crisis_help)
    return crisis.with_the_line(helped, talk.line()) if talk.line() else helped


def ends_in_a_loop(text: str) -> bool:
    end = text[-LOOP_CHARS_LOOKED_AT:]
    for length in range(1, LONGEST_LOOP_CHARS + 1):
        looked_at = max(LEAST_LOOP_CHARS, LEAST_ROUNDS * length)
        if len(end) >= looked_at and end[-looked_at:-length] == end[length - looked_at:]:
            return True
    return False


def says_one_thing_over_and_over(text: str) -> bool:
    sentences = Counter(sentence for part in SENTENCE_BREAK.split(text) if len(sentence := " ".join(part.split())) >= SAME_SENTENCE_CHARS)
    return max(sentences.values(), default=0) >= SAME_SENTENCE_ROUNDS


def repeats_without_end(text: str, request: str) -> bool:
    if ASKS_TO_REPEAT.search(request):
        return False
    plain = MARKS_AND_NUMBERS.sub(" ", text)
    return ends_in_a_loop(text) or ends_in_a_loop(plain) or says_one_thing_over_and_over(plain)


def is_in_another_language(answer: str, request: str, everything_said: str) -> bool:
    if NAMES_A_LANGUAGE.search(everything_said) or not any(map(str.isalpha, request)):
        return False
    prose = reply_language.FENCED.sub(" ", answer)
    script = speaking_voice.script_languages(prose)
    if script is not None:
        return script != speaking_voice.script_languages(request)
    if len(reply_language.WORD.findall(prose)) < LEAST_WORDS_FOR_A_LANGUAGE:
        return False
    wanted, written = speaking_voice.guessed_languages(request), speaking_voice.guessed_languages(prose)
    return bool(wanted and written) and not wanted & written


def said_instead(model: str, request: str, everything_said: str, answer: str) -> str | None:
    if not re.search(r"\w", answer):
        return EMPTY.format(model=name_of(model))
    if repeats_without_end(answer, request):
        return ENDLESS.format(model=name_of(model))
    if is_in_another_language(answer, request, everything_said):
        return WRONG_LANGUAGE.format(model=name_of(model))
    return None


class LoopWatch:
    def __init__(self, request: str):
        self.request = request
        self.text = ""
        self.raw = ""

    def feed(self, piece: str, _risky) -> None:
        self.text += piece
        if repeats_without_end(self.text, self.request):
            raise RepeatsWithoutEnd


def window_of(config: dict, model: str) -> int:
    asked = models.context_tokens(config, model)
    try:
        trained = (model_levels.home_model(model) or {}).get("context_length")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("couldn't tell how much %s can hold: %s", model, error)
        return asked
    return min(asked, trained) if models.is_token_count(trained) else asked


def with_its_own_window(config: dict) -> dict:
    model = config["model"]
    return {**config, "model_windows": {"enabled": True, "num_ctx": {model: window_of(config, model)}}}


def fills_more_than_half(config: dict, set_up: str) -> bool:
    return window_fit.text_tokens(set_up) * 2 > models.context_tokens(config, config["model"])


def has_no_room(config: dict, set_up: str) -> bool:
    return window_fit.text_tokens(set_up) + window_fit.LEAST_REPLY_TOKENS > models.context_tokens(config, config["model"])


def no_room(config: dict) -> str:
    return NO_ROOM.format(model=name_of(config["model"]), window=models.context_tokens(config, config["model"]))


def main_model() -> str:
    try:
        return connections.load_config().get("model", "")
    except (OSError, ValueError) as error:
        log.warning("couldn't read which model is the main one, so no job waits for another: %s", error)
        return ""


def why_jobs_wait() -> str | None:
    model = main_model()
    return WAITS.format(model=name_of(model)) if model_levels.is_chat_only(model) else None


def tell_a_job_waits(job: str, title: str, why: str) -> None:
    if model_levels.is_first_wait(main_model(), job):
        notify.send(WAITING_TITLE.format(title=title), why, category=notify.TASKS)
