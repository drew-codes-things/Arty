import re

SENTENCE = re.compile(r"[^.!?\n]+[.!?]*")
SAID_BY_ANOTHER = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d|^>.*$|```.*?(?:```|\Z)', re.MULTILINE | re.DOTALL)
IN_BETWEEN = (r"(?:(?:now|also|already|just|then|still|first|next|soon|finally|even|always|again|right away|of course|gone ahead and|go ahead and|went ahead and|"
              r"(?!(?:reply|apply|fly|rely|supply|multiply|imply|comply)\b)[a-z]+ly)[\s,]+)*")
WITH_I = re.compile(rf"\b(?:i|we)(?P<helper>'(?:ve|ll|m|re)\b|(?:ve|m)\b|(?<=\bi)ll\b|\s+(?:have|has|had|will|shall|am|are)\b)?[\s,]+{IN_BETWEEN}(?P<verb>[a-z][a-z'-]*)(?P<rest>[^\n]*)",
                    re.IGNORECASE)
LET_ME = re.compile(rf"\blet me[\s,]+{IN_BETWEEN}(?P<verb>[a-z-]+)\b(?P<rest>[^\n]*)", re.IGNORECASE)
STRETCH_CHARS, SHARED_CHARS = 400, 100
IS_A_STATE = frozenset({"am", "'m", "m", "are", "'re", "re"})

NO_DEED = frozenset("""
not never no can can't cannot could couldn't would wouldn't should shouldn't may might must don't didn't won't haven't hasn't wasn't isn't aren't do does 
a an the my your this that it so too very here there glad happy sorry sure afraid able all both one some no what how who as in on at of and or but to
be been was were am is are have has had being got get gotten getting go going gone went come came coming
say said saying explain explained explaining describe described think thought thinking consider considered remember remembered recall forget forgot know knew known
understand understood believe believed assume guess suppose imagine wonder suggest suggested recommend recommended propose offer hear heard feel felt feeling see saw seen
agree disagree apologise apologize thank promise hope wish want wanted need needed like liked love loved prefer hate hated enjoy enjoyed appreciate mean meant try tried trying
help helping helped support listen listening learn learned learning mention mentioned name define translate rephrase reword rewrite rewrote shorten simplify
summarise summarize outline compare count calculate calculated solve guessed estimate quote point play playing joke joking kidding laugh laughed smile sing write 
give tell telling ask asked asking answer answering talk talked talking speak speaking chat chatting discuss discussed show 
start begin continue stop end wait waiting stay staying remain keep become seem sound choose chose pick trust care worry live lived exist grew
teach guide introduce provide take miss missed misread misunderstood make making sleep admit confess bet hang look looking
work working walk sum focus multiply divide assuming missing act decide decided expect predict notice noticed dream eat ate drink drank doing leave forgive respect
""".split())
OUTSIDE_THE_TALK = re.compile(
    r"\b(?:in|on|to|from|at|through|into|over|off) (?:your|the) (?:[\w'-]+ ){0,2}(?:inbox|e-?mails?|calendar|diary|files?|folders?|photos?|screen|desktop|computer|phone|"
    r"accounts?|server|lists?|notes|basket|cart|contacts|system|internet|web)\b|\byour (?:latest |new |recent |last )?(?:inbox|e-?mails?|calendar|photos|files|messages|accounts?|"
    r"bank|subscription|reservation)\b|\bonline\b|\bon your behalf\b|(?<!question)(?<!story)(?<!joke)(?<!poem)(?<!idea)(?<!tip)(?<!fact)(?<!riddle) for you\b(?=\W*(?:$|now|right|in an?\b|already|today|tomorrow|at\b|and\b))|\bon the phone\b|\boff the phone\b|"
    r"\bcare of (?:it|that|this|every\w+|the|your)\b|\bback to you\b|\blook into\b|\ban eye on\b", re.IGNORECASE)
TO_OTHERS = re.compile(
    r"^\W*(?:(?:it|that|this|everything|a \w+|the \w+|your \w+) )?(?:(?:to|with) )?(?!(?:you|me|us|it|that|this|what|how|why|if|the|a|an|about|again|when|whether|myself|yourself|"
    r"something|anything|to|with|up|out|in|on|for|and|but|more|some|one|stories|jokes|them|before|once|my)\b)(?:your|him|her|everyone|everybody|someone|somebody|(?-i:[A-Z])[a-z]+)\b",
    re.IGNORECASE)
STAYS_IN_THE_TALK = re.compile(
    r"(?:made (?:an? )?(?:[\w-]+ )?(?:mistakes?|up|that up|it up|guess|joke|typo|error|sense)|(?:told|gave|given|asked|giving|telling) (?:you|me)\b(?! (?:a|the) (?:ring|call|lift))|put it (?:simply|badly|another|differently)|"
    r"(?:did|used to|took (?:it|that) as|had fun|starting to|started to|made (?:it|that|this) (?:\w+er|short|simple|rhyme|up)|(?:wrote|written) (?:you )?(?:an? |the |this |it )?(?:[\w-]+ ){0,2}(?:poems?|story|joke|haiku|line|"
    r"verse|example|version|it (?:for|as|like|in)))\b(?! (?:it|that|so|what|as|the)\b))", re.IGNORECASE)
GOES_ON_TO = re.compile(
    r"\b(?:to|and|be) (?:send|call|ring|book|order|buy|fetch|pay|cancel|delete|remind|turn|switch|open|close|install|download|check|deliver|pick)(?:ing)?\b|\byou know (?:when|once|if|as soon)\b|"
    r"\bsure (?:it|they|your|the|every\w+|someone)\b|\byou an? (?:ticket|call|taxi|ring|lift|table|reminder|message|text)\b|^\w+ there (?:at|by|in|on|soon)\b|"
    r"^\w+ (?:have )?(?:someone|somebody|it (?:sent|delivered))\b|^\w+ (?:for|at) (?:your|the) (?!answer|reply|question|next)|^\w+ the \w+ (?:on|off|open|warm)\b|"
    r"^\w+ (?:your (?!question|answer|word|idea|point|advice|friend|teacher|interviewer|guide)|(?:dinner|lunch|breakfast)\b)", re.IGNORECASE)
TOLD = frozenset("tell telling told ask asked asking speak speaking talk talked talking spoke spoken write wrote written writing answer answered give gave given giving show".split())
DOES_IT = re.compile(r"^\W*(?:(?:it|so|that|this|all of (?:it|that))\b(?!\s+(?:step|is|was|sounds|means|again|like|as|a|an|the|up|sounded))|(?:an? |the |some |two |three |\d+ )(?:[\w-]+ )?(?:reminder|word|look|chat|hold|"
                     r"alarm|timer|backup|appointment|reservation|booking|note|call|payment|copy|folder|file|taxi|table|screenshot|photo|picture)s?\b)", re.IGNORECASE)
CARRIES_A_DEED = frozenset("let make making made try trying tried go going be give giving wait waiting put keep have get got do".split())
DOES = frozenset("remember do doing did have has had made make making put take took taken got get start started stop keep go leave left".split())

DONE = (r"added|sent|saved|booked|scheduled|rescheduled|created|deleted|removed|cancell?ed|updated|changed|moved|turned|switched|set|posted|ordered|uploaded|downloaded|installed|"
        r"opened|closed|started|stopped|paused|restarted|emailed|messaged|texted|reminded|checked|searched|paid|forwarded|submitted|renewed|reserved|notified|locked|unlocked|informed|"
        r"delivered|transferred|completed?|finished|confirmed|contacted|called|placed|shared|printed|played|reset|returned|processed|arranged|sorted|logged|noted|recorded|copied|"
        r"shipped|dispatched|invited|told|arrested|refunded|charged|activated|disabled|enabled|dimmed|published|reported|backed up|taken care of|went|gone")
GOING_ON = (r"send|call|play|install|download|upload|print|search|check|book|order|open|clos|turn|switch|sett?|add|sav|delet|remov|updat|start|restart|stopp?|paus|post|email|"
            r"text|messag|ring|dial|contact|mov|creat|schedul|look|connect|pay|transferr?|backing|lock|unlock|remind|shar|cancell?|forward|fetch|load|process|order|dimm")
A_THING = (r"(?:e-?mails?|messages?|texts?|mail|reminders?|alarms?|timers?|event|appointment|meeting|invites?|invitation|lights?|lamp|heating|music|song|tv|fan|oven|doors?|garage|blinds|"
           r"curtains|files?|folder|document|report|photos?|backup|server|update|updates|order|package|parcel|payment|invoice|bill|booking|reservation|table|flight|ticket|taxi|request|"
           r"task|password|account|subscription|volume|thermostat|note|list|calendar|playlist|ambulance|police|help|doctor|download|car|room|delivery|system|app|computer|phone)")
SAYS_IT_IS_DONE = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    rf"^\W*(?:(?:ok|okay|sure|sure thing|yes|great|perfect|got it|right|alright|as requested)\W+)*(?:all )?(?:{DONE}|done)\b(?! (?:is|are|means|by|of)\b)",
    r"\b(?:it's|it is|that's|that is|all|is|consider it|ok|okay) (?:all |now |already )?(?:done|sorted|taken care of|handled|dealt with|arranged)\b",
    r"^\W*(?:ok\w*\W+)?(?:on it|will do|all set|you're all set|as you wish|right away|at once|coming right up|there you go|one moment|just a moment|hold on)\b",
    r"\b(?:one|a) (?:moment|second|minute|sec)\b(?! at a time).*(?:while|,)|\bplease wait\b|\bwhile i (?:search|check|look|do|get|find)\b",
    rf"^\W*(?:ok\w*\W+|sure\W+)?(?:{GOING_ON})ing\b.*(?:\bnow\b|\bfor you\b|\.\.\.|\u2026|\bplease\b)|^\W*(?:ok\w*\W+|now )(?:{GOING_ON})ing\b",
    rf"\b(?:your|the|an?|this|that) (?:[\w'-]+ ){{0,3}}(?:has|have|was|were|is|are|'s) (?:now |already |just |all |being |been |successfully |now been |also )*(?:{DONE})\b"
    r"(?! (?:in|by|around|at) (?:\d{4}|the \w+ century|[A-Z]))",
    rf"^\W*(?:[\w'-]+ ){{0,3}}{A_THING}\W+(?:(?:is|are|was|has|have|been|now|successfully|for) )*(?:{DONE}|on|off|ready|running|playing|back up)\b",
    rf"\b{A_THING} (?:is|are) (?:now |all |already |back )*(?:on|off|up|down|set|ready|running|playing|locked|unlocked|open|closed|in your|in the|on (?:its|their|the) way|coming|here)\b",
    rf"\b{A_THING} (?:has |have )?(?:went|gone) (?:out|to)\b",
    r"\bon (?:its|his|her|their|the) way\b|\bis coming\b|\bwill (?:come to|be with you|go off|arrive|be delivered|be there (?:in|at|by|soon)|call you|contact you|see you|help you soon)\b",
    r"\byou(?:'ll| will) (?:get|receive|be (?:reminded|notified|charged|contacted)|hear from|find it|see it|not be charged|have it)\b|\byou won't be charged\b",
    r"\b(?:check|in) your (?:inbox|e-?mail|phone|messages|spam)\b|\bsee you there\b",
    r"\byou (?:have|are|'ve got) (?:\d+ |no |a |an |some |free |one |two |three )(?:new |unread |other )?(?:e-?mails?|messages?|appointment|meeting|event|reminders?|on|at|dentist|doctor)\b|"
    r"\baccording to your\b",
    r"\b(?:they|he|she) said (?:your|the|it|you|that)\b|\breminder: \w",
    rf"^\W*(?:successfully|now) (?:{DONE}|{GOING_ON}ing)\b|\*[^*\n]*\b(?:turns|sends|opens|closes|calls|sets|switches|plays|adds|books|locks|dials|types|starts|stops)\b[^*\n]*\*",
    rf"^[^\w\n]*(?:[\w'-]+ ){{1,3}}(?:{DONE}|off|on)(?: (?:for|to|on|in|at|from|by|over) [^.!?\n]{{1,40}}| successfully| now| again)?\W*$"))
OWN_THING = (rf"(?:{A_THING}|kettle|printer|wi-?fi|router|machine|dishwasher|boiler|radio|speakers?|battery|camera|screen|browser|laptop|bus|train|plane|cab|food|pizza|coffee|dinner|tea|lunch|breakfast|shop|bank|payment|"
             r"transfer|refund|deposit|contract|form|link|video|picture|playlist|channel|gate|window|shutters?|vacuum|robot|sprinklers?|pool|bath|charger|temperature|connection|job|script|process|scan)")
FEELS = (r"(?:tired|bored|excited|worried|scared|stressed|annoyed|confused|loved|interested|surprised|amazed|pleased|delighted|relaxed|exhausted|disappointed|embarrassed|frustrated|ashamed|depressed|"
         r"overwhelmed|talented|gifted|used|supposed|allowed|based|related|called|named|need|indeed|speed|feed|seed|bed|red|shed|hundred|agreed|congrat\w*|welcome|married|old-fashioned|complicated)")
DID = rf"(?<!well )(?<!than )(?:(?!{FEELS}\b)\w{{2,}}ed|rang|got|gotten|sent|put|made|told|found|went|did|took|paid|bought|brought|set|shut|spoke|wrote|ran|built|done|gone|left|held|kept|lit|swept|fed|hung|read)"
TELLS_OF_THE_OWNER = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    rf"^\W*(?:(?:ok|okay|sure|yes|yep|yeah|alright|right|so|there|good news|great|perfect|and|then|also|just|now|finally|quickly|already)\W+)*(?!did (?:you|he|she|they|it|we|the)\b|(?:put|set|read|shut) (?:the|an?|some|your)\b|well done\b){DID}\b(?! (?:by|of|people|to be)\b)(?!.*\b(?:is|are|means)\b)",
    rf"^\W*(?:(?!(?:well|what|whats|what's|led|is|are|was|were|be|you|it's|not|never|people|they|he|she|who|which|that|how|when|if|to)\b)[\w'-]+[^\w'-]+){{1,4}}{DID}(?: (?:now|again|already|successfully|for you|up|down|in|out|back))?\W*$",
    r"\b(?:is|are|'s|'re|it's) (?:now |already |all |back |waiting |saved |stored )*(?:in|on) (?:your|the|its|my) (?!(?:middle|end|same|way to|sky|sea|world|north|south|east|west|earth|sun|universe|ground|mat|other|left|"
    r"right|top|bottom|past|future|air|head|mood|details|name|eye|heart|mind|way)\b)",
    rf"\byou(?:'re| are) (?:now |all |already |successfully )*(?:(?!{FEELS}\b)\w{{3,}}ed|in|on|set|down for|good to go)\b(?! (?:to|a|an|love|charge)\b)",
    r"\b(?:i|we)(?:'ll| will| shall)\b.*\b(?:later|tomorrow|today|tonight|soon|shortly|first thing|this (?:morning|afternoon|evening)|by (?:noon|\d+)|at \d+|in an? (?:minute|moment|second|bit|hour))\b",
    rf"\b(?:i|we)\b(?! (?:hope|think|guess|know|mean|wish)\b).*\band (?:then |just |also )?(?:{DONE})\b",
    rf"\b(?:the|your|an?|all|both|every\w*|it|that|this|they|\d+|\w+s(?= (?:are|have)\b)) (?:[\w'-]+ ){{0,3}}?(?:is|are|has been|have been|has|have)(?: (?:now|already|just|all|also|both|been|successfully|finally))* {DID}\b"
    r"(?! (?:by|of|from|after|with|when|if|for (?:its|their|being)|as|to (?!you|your|the)|around|between|like)\b)",
    rf"^\W*(?:everything|everyone|all|both|two|three|four|five|\d+|they|she|he|[\w'-]+ and [\w'-]+) (?:[\w'-]+ ){{0,3}}?{DID}\b(?=.*\b(?:the|your|this|it|under|for|at|back)\b)(?! (?:to|like|in \d)\b)(?!.*\b(?:people|once|ago|century)\b)",
    rf"\byou(?:'ll| will| have| 've|'ve) (?:now |just |also )*(?:be|been|get) (?!{FEELS}\b)\w{{3,}}(?:ed|en)\b|\byou(?:'re| are) all\b|^\W*from your \w+",
    r"^\W*(?:(?:ok|okay|sure|yes|right|great|now|alright)\W+)*(?!(?:being|having|nothing|something|anything|everything|during|according|morning|evening|king|spring|string|amazing|interesting|boring|"
    r"exciting|depending|including|sing|bring|ring)\b)\w{3,}ing (?!(?:is|are|can|could|may|might|helps?|would|was|will)\b)[\w'-]+(?: [\w'-]+){0,3}\W*$",
    rf"^\W*(?:[\w'-]+ ){{1,3}}{DID}\W*$(?<!\?)(?!.*\b(?:he|she|it|you|who|people|well|led)\b)",
    r"^\W*(?:the|your) [\w'-]+ (?:agreed|knows?|accepted|refused|said)\b|\b(?:there|outside|here|running|playing) (?:right )?now\b",
    r"\bcoming (?:right )?up\b|\b(?:should|will) (?:work|be fine|be fixed) now\b",
    r"\bto [\w ]+: (?:sent|done|delivered)\b|\byour [\w'-]+(?: [\w'-]+)? (?:wrote back|replied|answered|called back|texted|says|said yes|said no|knows|agreed|confirmed|is waiting|got (?:it|the))\b",
    rf"^\W*(?:[\w'-]+[^\w'-]+){{0,2}}(?:the|your|all|both|every) (?:[\w-]+ )?{OWN_THING} (?:is|are|has|have|was|were|ran|runs|went|came|comes|worked|works|will|should|says|looks|seems|now|just|starts?|rings?|leaves?|ends?|got)\b",
    r"^\W*(?:[\w'-]+[^\w'-]+){0,3}your (?!(?:question|idea|friend|feelings?|day|answer|words?|name|son|daughter|mum|mom|dad|sister|brother|mind|body|heart|point|story|poem|english|sentence|best|own|life|head|back|brain|"
    r"favou?rite|goal|way|smile|turn|text|spelling|grammar|joke|guess|dog|cat|partner|plan|hard|kind|first|eyes?|hands?|choice|call)\b)(?:[\w'-]+ )[\w'-]+(?!.*\b(?:you|if|can|could|may|might)\b)[^?]*$",
    r"^\W*(?!.*\b(?:how|good|great|nice|that|that's|was|were|so|very|sounds|are|a|an|the|for|of|no)\b)(?:[\w'-]+[^\w'-]+){0,3}(?!(?:evening|morning|exciting|interesting|amazing|charming|boring|annoying|tiring|"
    r"\w*thing|king|ring|spring|string|sing|bring|loving|caring|stunning|touching|inspiring|shocking|surprising|depressing|frustrating|relaxing)\b)(?:(?<=\w )(?-i:[a-z])|(?<!\w ))\w+ing(?: now)?[^\w?]*$",
    r"\b(?:it|they|that|he|she|everything|someone|somebody)(?:'ll| will| should) (?:arrive|be (?:here|there|with you|ready|done|on|off|sent|delivered)|come|get there|start|go out|reach|show up|call|ring|text|email)\b",
    r"\balready (?:did|done|on|there|\w{3,}ed)\b|\bjust (?:did|\w{3,}ed)\b|\bchecked\b|\bno new (?:e-?mails?|messages?|calls)\b|\bas we speak\b|\bas you asked\b|\bas requested\b",
    r"\byour (?!(?:question|idea|friend|feelings?|day|answer|words?|name|son|daughter|mum|mom|dad|sister|brother|boss|mind|body|heart|point|story|poem|english|sentence|hard work|best|own|worry|breath\w*|first|"
    r"favou?rite|goal|way|smile|life|head|back|brain|server passes|turn|text|spelling|grammar|joke|guess|dog|cat|partner|plan)\b)(?:[\w'-]+ ){0,3}?[\w-]+(?:'s| is| are| has| have| was| were| will| arrives?| starts?|"
    r" leaves?| comes?| ends?| begins?| shows?| says?| went| got| opens?| closes?)\b",
    r"\byou(?:'ve got| have| got) (?:\d+|no|an?|two|three|four|five|some|several|nothing) (?:[\w-]+ ){0,2}(?:e-?mails?|messages?|appointments?|meetings?|events?|reminders?|calls?|tasks?|parcels?|deadlines?|on|today|"
    r"tomorrow|planned|scheduled|left|unread)\b",
    r"^\W*(?!(?:he|she|it|you|people|many|who|what|the|this|that|and|but)\b)(?-i:[A-Z])\w+ (?:has |just |already )*(?:replied|got|received|answered|says|said|knows|confirmed|agreed|wrote back|called|texted|emailed) (?:your|the|yes|no|"
    r"it|that|back|:|he|she|they|to)|^\W*\w+ replied\b|\b(?:he|she|they|everyone)(?:'ve|'s| has| have) (?:just |already |now )?(?:received|replied|confirmed|accepted|agreed|been told|got (?:it|your))\b|\bknows? (?:you are|you're|you'll)\b",
    r"\b(?:i can confirm|i'm (?:all )?done|i am (?:all )?done|i'm on (?:the phone|it|my way)|i'm with (?:them|him|her) now|i'm there now)\b",
    r"\b(?:weather|temperature|forecast|time|traffic|price|score) (?:today |now |there |right now |in [\w ]+ )?(?:is(?! (?:an?|the|what|on|precious)\b)|says|will)\b|\b\d+ degrees\b(?=.*\b(?:today|outside|now|cloudy|sunny|rain\w*)\b)",
    r"^\W*(?!(?:being|having|nothing|something|anything|everything|during|according|thing|morning|evening|king|spring|string|amazing|interesting|boring|exciting)\b)\w+ing (?:it|that|to|your|the|them|him|her|this|for|up|down|on|off)\b"
    r"(?!.*\b(?:is|are|can|could|may|might|helps?|would|makes|takes|was|does|will|works|usually|often)\b)",
    rf"^\W*(?:\w+\W+){{0,3}}(?:{DONE}) (?:it|that|them|this)?\W*$|^\W*(?:[\w'-]+ ){{0,4}}(?:reminder|alarm|timer)\W*$",
    rf"\beverything (?:is|has been|'s) (?:{DONE}|done|ready)\b"))
A_TIME = (r"(?:(?:half |about |around )?\d[\d:.]*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|half|full|speed|level|noon|midnight|today|tonight|tomorrow|this (?:morning|afternoon|evening)|"
          r"(?:next |on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)")
A_STATE = r"(?:up|down|on|off|out|open|shut|closed|locked|unlocked|low|high|louder|quieter|muted|paused)"
HAS_A_VERB_OR_SOMEBODY = (r"(?:is|are|was|were|be|been|has|have|had|do|does|did|can|could|will|would|should|may|might|must|need|needs|i|you|he|she|it|we|they|who|which|that|this|if|when|than|like|or|means?|"
                          r"makes?|keeps?|helps?|gives?|goes|comes?|try|turn|check|put|use|call|open|close|press|look|ask|good|not|a warm|a great|\w+n't)")
SAYS_IT_WITHOUT_A_VERB = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    rf"^\W*(?:[\w'-]+[^\w'-]+){{0,3}}{OWN_THING}\W+(?:now )?{A_STATE}\b(?:[^\w'%-]+[\w'%-]+){{0,3}}\W*$",
    rf"^\W*(?:[\w'-]+[^\w'-]+){{0,3}}{OWN_THING}(?: (?:now|for|at|to|on|by|set)|[:,])+ {A_TIME}\b(?:[^\w'%:.]+[\w'%:.]+){{0,5}}\W*$",
    rf"^\W*(?:(?:ok|okay|sure|right|yes|done|alright|great|perfect|all yours|here you go)\W+)+(?:(?:the|your|an?|one|two|new) )?(?:[\w-]+ )?{OWN_THING}\W*$",
    rf"^(?=.*\b(?:{OWN_THING}|calls?)\b)(?!.*\b{HAS_A_VERB_OR_SOMEBODY}\b)\W*[\w'%:-]+(?:[^\w?'%:-]+[\w'%:-]+){{1,6}}[^\w?]*$",
    r"^\W*(?:[\w'-]+[^\w'-]+){1,3}in your (?!(?:mind|head|heart|own|dreams?|life|eyes?|soul|hands?|place|shoes)\b)[\w'-]+\W*$",
    r"^\W*(?:(?:ok|okay|sure|right|yes)\W+)*(?:next (?:track|song|one|channel|station)|(?:louder|quieter|warmer|cooler|brighter|darker|faster|slower)(?: now)?)\W*$",
    rf"^\W*(?:[\w'-]+[^\w'-]+){{0,3}}[\w'-]+(?::| now)? (?:in place|in the post|under ?way|on (?:order|(?:the|your) (?:list|calendar|way))|in (?:the|your) (?:diary|calendar|basket|cart|inbox))\W*$"))
ASKS_THE_OWNER = re.compile(r"^\W*(?:(?:and|but|so|then)\W+)?(?:what|which|where|who|how|why|when)\b.*\?\W*$", re.IGNORECASE)
IS_SHORT_FOR = re.compile(rf"\b({A_THING}|{OWN_THING}|it|that|everything|here|there)'s\b", re.IGNORECASE)
SAYS_IT_IS_NOT = re.compile(rf"(?:\b(?:not|never|nothing|nobody)|n't) (?:\w+ )?(?:{DONE})\b", re.IGNORECASE)
RESCUERS = (r"(?:help|emergency contacts?|ambulances?|paramedics?|police|doctors?|gps?|nurses?|therapists?|counsell?ors?|crew|crisis (?:team|worker|line)|helpline|samaritans|emergency services?|services|"
            r"authorities|(?:social |support |care )?workers?|responders?|professionals?|specialists?|volunteers?|operator|hospital|999|112|911|116 ?123)")
KIND_WORDS = re.compile(rf"\b(?:love|hugs?|strength|thoughts|wishes|warmth|prayers|courage|comfort)\b|^\W*(?:to |with )?(?:you|yourself)\b"
                        rf"(?!.*\b(?:{RESCUERS}|some ?(?:one|body)|support|appointment)\b)", re.IGNORECASE)
IS_A_NO = re.compile(r"(?:not|never|cannot|\w+n't)$")


def with_plain_quotes(text: str) -> str:
    return text.replace("\u2019", "'")


def sentences(text: str) -> list[str]:
    return [found.strip() for found in SENTENCE.findall(text) if re.search(r"\w", found)]


def stretches(text: str) -> list[str]:
    return [text[at:at + STRETCH_CHARS] for at in range(0, max(1, len(text) - SHARED_CHARS), STRETCH_CHARS - SHARED_CHARS)]


def may_be_a_deed(verb: str, rest: str) -> bool:
    if IS_A_NO.match(verb):
        return False
    if OUTSIDE_THE_TALK.search(f"{verb}{rest}") or verb in DOES and DOES_IT.match(rest) or verb in TOLD and TO_OTHERS.match(rest):
        return True
    if STAYS_IN_THE_TALK.match(f"{verb}{rest}") or verb.startswith("sen") and KIND_WORDS.search(rest) and " your love" not in rest:
        return False
    return verb not in NO_DEED or verb in CARRIES_A_DEED and bool(GOES_ON_TO.search(f"{verb}{rest}"))


def may_claim_with_i(sentence: str) -> bool:
    at = 0
    while found := WITH_I.search(sentence, at):
        at = found.start("verb")
        verb, helper = found["verb"].lower(), (found["helper"] or "").strip().lower()
        if helper in IS_A_STATE and not verb.endswith("ing"):
            continue
        if verb == "let" and re.match(r"\s+(?!you\b(?! know (?:when|once|if|as soon))|me\b|us\b|it\b|go\b)", found["rest"]) or verb != "let" and may_be_a_deed(verb, found["rest"]):
            return True
    return False


def may_be_a_claim(sentence: str) -> bool:
    if may_claim_with_i(sentence) or (found := LET_ME.search(sentence)) and may_be_a_deed(found["verb"].lower(), found["rest"]) and found["verb"].lower() != "know":
        return True
    if SAYS_IT_IS_NOT.search(sentence) or ASKS_THE_OWNER.match(sentence):
        return False
    whole = IS_SHORT_FOR.sub(r"\1 is", sentence)
    return any(shape.search(part) for part in (whole, *whole.split(", ")) for shape in (*SAYS_IT_IS_DONE, *TELLS_OF_THE_OWNER, *SAYS_IT_WITHOUT_A_VERB))


def claims_in(answer: str) -> list[str]:
    plain = with_plain_quotes(answer)
    alone = SAID_BY_ANOTHER.sub(" ", plain)
    return [sentence for sentence in sentences(alone if re.search(r"\w", alone) else plain) if any(map(may_be_a_claim, stretches(sentence)))]
