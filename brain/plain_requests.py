import re

import german_reminders
import passed_on

SOFT_GAP = r"(?:(?!,\s(?:my|i|i'm|she|he|they|we|it|the|there|this|that)\b)[^;]){1,80}?"
ANY_GAP = r"(?:(?!,\s(?:my|i|i'm|she|he|they|we|it|the|there|this|that)\b)[^;]){0,80}?"
WHOSE = r"(?:my|the|our|your|that|this)"
LEAD = (r"(?:^|[;:,]\s?|(?<![\w'])(?:"
        r"(?P<polite>please|arty|ok|okay|hey|hi|now|also|just)|(?P<modal>can you|could you|would you|will you)"
        r"|(?P<joined>and|then|but|so)|want you to|need you to|like you to|make sure you|make sure to)\b,?\s)"
        r"(?:(?:please|also|just|now|then|arty|quickly|maybe)\b,?\s){0,4}")
POINTED_AT = r"(?:this|that|it|these|those|them)\b"
NOT_A_TASK_TO_REMEMBER = r"(?!when\b|how\b|who\b|what\b|where\b|why\b|if\b|the time\b|(?:this|that) (?:time|day|one|trip)\b)"
DAY = (r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b|\btomorrow\b|\btoday\b|\btonight\b|\bnext (?:week|month)\b|\bat \d")
DOCUMENTS = (r"\b(?:documents?|docs?|docx|pdfs?|word|powerpoint|pptx|slides?|slideshow|presentation|spreadsheets?|excel|xlsx|csv|odt|"
             r"e-?books?|epub|files?|web ?page)\b")
MEDIA = (r"\b(?:png|jpe?g|webp|gif|bmp|tiff|ico|avif|heic|mp3|wav|ogg|flac|m4a|aac|opus|mp4|webm|mkv|mov|audio|images?|pictures?|"
         r"photos?|videos?|sound|txt|markdown)\b")
FILE_NAME = r"(?<![\w.])[\w-]+\.[a-z]{1,5}\b"
FILE_WORDS = rf"(?:\b(?:files?|folders?|scripts?|code|program|config\w*|desktop|directory)\b|{FILE_NAME}|(?<!\w)~?/\w)"
PLACES = r"(?:\b(?:web)?sites?\b|\bweb ?pages?\b|\bpages?\b|\blinks?\b|\burls?\b|\bbrowser\b|\btabs?\b|https?://|\bwww\.|\.(?:com|org|net|io|uk|dev|xyz)\b)"
COMPUTER_WORDS = (r"\b(?:commands?|scripts?|terminal|shell|desktop|computer|laptop|machine|apps?|applications?|programs?|windows?|browser|tabs?|"
                  r"files?|folders?|directory|disk|process(?:es)?|services?|packages?|buttons?|menus?|icons?|screen|clipboard|"
                  r"forms?|code|tests?|project|repo|server|firefox|notepad|calculator|settings|updates?)\b")
MACHINES = r"\b(?:servers?|vms?|cts?|containers?|guests?|machines?|minecraft|worlds?|services?|\d{3})\b"
MODEL_NAME = r"(?:\bmodels?\b|\bqwen\w*|\bgemma\w*|\bbonsai\w*|(?<![\w.])[a-z][\w.-]*:\d[\w.-]*)"
JOB_WORDS = r"(?:\b(?:jobs?|watchers?|briefings?|digest|tidy(?:ing)?|alerts?)\b|#\d)"

KEEP = (
    rf"remember (?:(?={POINTED_AT}|to\b|i\b|i'm\b){NOT_A_TASK_TO_REMEMBER})"
    r"|don'?t forget (?:that|this|my|i|i'm|to)\b"
    rf"|(?:save|store|record|note|jot|write) (?:down )?{POINTED_AT}(?! (?:to|in|into|on|onto) (?:a|my|the|your) (?:file|folder|drive|list)\b)"
    r"|(?:save|store|record|note|jot|write) down\b"
    r"|(?:save|store|record) my (?!life|place|seat|spot|money|time|breath|day|skin|game|work\b)\w"
    r"|new note\b|note to self\b|note:"
    r"|(?:save|make|take|keep|add|create|write|start|leave|jot|put) (?:me |down )?(?:a|another|this|that|one more) (?:[\w-]+ )?note\b"
    rf"|keep {POINTED_AT} in mind\b"
    rf"|(?:save|store|add|put|commit|write|stick|pop|jot) {SOFT_GAP}\b(?:to|in|into|on|onto) (?:{WHOSE} )?(?:memory|notes)\b")
TOLD = rf"remember:? {NOT_A_TASK_TO_REMEMBER}\w"
ADD_TO_LIST = (rf"(?:add|put|stick|pop|chuck|throw|include|write|bung) {SOFT_GAP}\b(?:to|on|onto|in|into) {WHOSE} (?:[\w'-]+ ){{0,3}}(?:list|shopping)\b"
               r"|(?:make|create|start|begin) (?:me |us )?(?:a|an|another|my|the|new) (?:[\w'-]+ ){0,3}list\b")
TICK_OFF_LIST = (rf"(?:tick|cross|strike|check) (?:{SOFT_GAP} )?off\b"
                 rf"|(?:take|remove|delete|mark|clear) {SOFT_GAP}\b(?:off|from|on) {WHOSE} (?:[\w'-]+ ){{0,3}}(?:list|shopping)\b")
CLEAR_LIST = rf"(?:clear|empty|wipe|reset|delete) (?:out )?(?:{WHOSE} )(?:[\w'-]+ ){{0,3}}list\b"
REMOVE_NOTE = rf"(?:delete|remove|bin|erase|scrap|get rid of|throw away) {ANY_GAP}\bnotes?\b"
REMIND = (r"(?:(?:(?:in|at) (?:\d\S*|an?|half|one|two|three|five|ten|fifteen|twenty|thirty)\b[^;,]{0,30}|tomorrow|tonight|every \w+),? )?"
          r"(?:remind (?:me|us)|wake (?:me|us)|nudge me|ping me|alert me)\b(?! (?:what|how|who|why|where|which|of)\b)"
          r"|i(?:'d like| need| want) (?:a|an|another) (?:[\w-]+ )?(?:reminder|alarm|timer)\b"
          r"|don'?t let me forget\b"
          rf"|{german_reminders.ORDER}|{german_reminders.SHORT_TIMER}"
          rf"|(?:set|create|make|add|put|start|new) {ANY_GAP}\b(?:reminders?|alarms?|timers?)\b"
          r"|schedule \w"
          rf"|(?:check|send|give|tell|do|run|look|search|find|summari[sz]e|write|email|let me know) {SOFT_GAP}"
          rf"(?:\bevery \w|\beach \w|\bdaily\b|\bweekly\b|\bhourly\b|\blater\b|\bin \w+ (?:minutes?|hours?|days?|weeks?)\b|{DAY})")
CANCEL = rf"(?:cancel|delete|remove|stop|turn off|scrap|drop|get rid of) {ANY_GAP}(?:\b(?:reminders?|alarms?|timers?|jobs?|schedules?|scheduled)\b|#\d)"
IN_BACKGROUND = (r"(?:do|work|research|look|find|check|compare|summari[sz]e|write|make|search|read|go|keep|start|run|put|build|prepare|collect|"
                 r"gather|plan|draft|sort|get|create|download|test|analy[sz]e|review)\b[^;]{0,120}?(?:\bin the background\b|\bbackground (?:task|job)\b|\bwhile i\b|\b(?:let me know|tell me|ping me) when\b|"
                 r"\bget back to me\b|\bwhen (?:you're|it's|you are|it is) (?:done|ready|finished)\b)")
WATCH = (rf"(?:watch|monitor|track|keep an eye on|keep checking) {ANY_GAP}(?:{PLACES}|\b(?:prices?|servers?|stock)\b|\bfor changes\b)"
         r"|(?:tell me|let me know|alert me|notify me|ping me) (?:when|if)\b")
BRIEFING = (rf"(?:set|send|give|start|turn on|turn off|create|change|make|add|schedule|stop|move) {ANY_GAP}\b(?:briefings?|digest|round-?up)\b")
TIDY = (rf"(?:tidy|clean|sort|organi[sz]e|set up|turn on|start|label|archive) {ANY_GAP}\b(?:inbox|mail|emails?|newsletters?)\b"
        r"|always (?:allow|label|archive|let)\b")
PAUSE = rf"(?:pause|hold|suspend|stop|turn off) {ANY_GAP}{JOB_WORDS}"
RESUME = rf"(?:resume|restart|unpause|start|continue|turn on) {ANY_GAP}{JOB_WORDS}"
DROP_JOB = rf"(?:delete|remove|cancel|scrap|get rid of|drop) {ANY_GAP}{JOB_WORDS}"
DROP_TASK = rf"(?:cancel|stop|drop|scrap|delete|remove|get rid of) {ANY_GAP}(?:\b(?:tasks?|jobs?|lectures?|questions?)\b|#\d|\blater \d)"
TASK_FIRST = (rf"(?:move|put|bring|push|bump|do|run|start) {ANY_GAP}(?:\b(?:tasks?|jobs?|lectures?|questions?)\b|#\d|\blater \d){ANY_GAP}"
              r"\b(?:first|front|top|next)\b")
NOTIFY = (r"(?:notify|ping|alert) me\b|(?:send|give) (?:me )?(?:a|an) (?:[\w-]+ )?(?:notification|push|alert)\b"
          r"|(?:let me know|tell me|send \w+) on my phone\b")
ADD_EVENT = (rf"(?:add|put|book(?! (?:club|group|is|was)\b)|schedule|create|set up|make|pop|stick|enter|arrange|set|log|block|new) {ANY_GAP}\b(?:calendar|diary|appointment|meeting|event)\b"
             rf"|(?:add|book(?! (?:club|group|is|was)\b)|schedule|arrange|block) {SOFT_GAP}(?:{DAY})")
MOVE_EVENT = (rf"(?:move|change|reschedule|rename|shift|push|update|bring|edit) {SOFT_GAP}(?:\b(?:calendar|diary|appointment|meeting|event|earlier|later)\b|"
              rf"{DAY}|\bto \d)")
CANCEL_EVENT = rf"(?:cancel|delete|remove|drop|scrap|clear|take) {ANY_GAP}(?:\b(?:calendar|diary|appointments?|meetings?|events?|booking)\b|{DAY})"
ADD_DEADLINE = (rf"(?:add|track|set|log|record|put|note|create|save|new) {ANY_GAP}\b(?:deadlines?|due)\b|(?:track|log) {POINTED_AT}")
END_DEADLINE = (rf"(?:mark|tick|finish|complete|remove|delete|close|clear|cross) {ANY_GAP}\b(?:deadlines?|done|finished|complete|handed in|off)\b")
ADD_CARD = (rf"(?:make|create|add|write|give|generate|build|turn) {ANY_GAP}\b(?:flash ?cards?|revision cards?|study cards?|quiz cards?|revision|cards)\b"
            r"|add a card\b|(?:quiz|test) me\b")
MARK_CARD = rf"(?:mark|record|count) {SOFT_GAP}\b(?:right|wrong|correct|incorrect)\b"
EMAIL = (r"(?:e-?mail|mail) \w|(?:reply|respond) (?:to|and|with|saying)\b|send (?:it|that|this|them)\b|forward \w"
         rf"|(?:send|write|draft|compose|prepare|answer) {ANY_GAP}\b(?:e-?mails?|mail|messages?|reply|letter)\b")
MAIL_WORDS = r"\b(?:inbox|g-?mail|e-?mail(?:s|ed)?|mail)\b"
CHECK_EMAIL = (rf"(?:check|read|open|show|find|search|look|get|fetch|list|see|go through|summari[sz]e|tell me) {ANY_GAP}{MAIL_WORDS}"
               rf"|(?:what|what's|which|who|any|have i|has|did|do i|is|are) {ANY_GAP}{MAIL_WORDS}")
MAKE_FILE = rf"(?:make|create|write|generate|export|build|produce|give|put|turn|draft|save|prepare) {ANY_GAP}{DOCUMENTS}|(?:write|create|make|generate|produce|draft) {ANY_GAP}\breport\b"
CONVERT = rf"(?:convert|turn|change|export|make|save|compress|resize|shrink|extract) {ANY_GAP}(?:{DOCUMENTS}|{MEDIA})"
WRITE_FILE = rf"(?:write|save|create|make|put|edit|change|update|fix|add|append|replace|store|generate) {ANY_GAP}{FILE_WORDS}"
TO_THE_DRIVE = rf"(?:save|upload|put|store|add|back ?up|copy|keep|move|send) {ANY_GAP}\b(?:drive|nextcloud|cloud|folder)\b"
GET_FILE = rf"(?:get|open|read|download|fetch|show|look at|check|find|summari[sz]e|copy) {ANY_GAP}(?:\bnextcloud\b|{DOCUMENTS}|{FILE_NAME})"
READ_DOCUMENT = (rf"(?:read|open|summari[sz]e|look at|check|explain|go through|find|tell me) {ANY_GAP}(?:{DOCUMENTS}|\bpaper\b|{FILE_NAME}|{PLACES})"
                 rf"|(?:what|who|when|where|how|does|is|which) {ANY_GAP}(?:{DOCUMENTS}|\bpaper\b|{FILE_NAME})")
SHARE = rf"(?:share|make|create|give|send|get) {ANY_GAP}\b(?:link|drive)\b|share (?:{POINTED_AT}|{ANY_GAP}(?:{DOCUMENTS}|{FILE_NAME}|\bfolder\b))"
SEND_FILE = rf"(?:send|give|share|show|get|attach) {ANY_GAP}(?:{DOCUMENTS}|{MEDIA}|{FILE_NAME}|\bdownload\b)|send (?:it|that|this|them)\b"
SEND_PICTURE = rf"(?:(?:show|send|find|give)|(?:get|fetch)(?= (?:me|a|an|some)\b)) {ANY_GAP}\b(?:pictures?|photos?|images?|pics?|gifs?|videos?)\b"
SCREENSHOT = rf"(?:take|send|show|give|get|share|grab) {ANY_GAP}\b(?:screen ?shots?|screen|desktop)\b"
RECORDING = (rf"(?:record|film|capture|send|show|start|make|take|stop|finish|end) {ANY_GAP}\b(?:screen|desktop|recording|video|yourself|you \w+ing)\b")
SNAPSHOT = rf"(?:take|make|create|do|grab) {ANY_GAP}\bsnapshot\b|(?:snapshot|back ?up) {ANY_GAP}\b(?:desktop|computer|vm|machine)\b"
USE_COMPUTER = (rf"(?:run|execute|open|launch|start|close|quit|update|upgrade|select|copy|paste|minimi[sz]e|maximi[sz]e|resize|switch to|go to|use|check|list|"
                rf"show|find|delete|move|rename|make|create|download|build|compile|test|fix|kill|stop|restart|set|change|fill) {ANY_GAP}(?:{COMPUTER_WORDS}|{FILE_NAME})"
                r"|(?:what|what's|how much|how many|which|is|are|does) [^;]{1,60}?\b(?:on|of|in) (?:your|the) (?:computer|desktop|machine)\b"
                r"|(?:install|uninstall|launch|execute|click|type|press) (?!me\b|on with\b)\w|log in\b|sign in\b")
SET_CLIPBOARD = rf"(?:copy|put) {ANY_GAP}\bclipboard\b|copy {POINTED_AT}"
USE_BROWSER = (rf"(?:open|go to|visit|browse|load|click|type|fill|log|sign|search|look|check|read|submit|press|show|find|book|buy|order|use) {ANY_GAP}"
               rf"(?:{PLACES}|\b(?:buttons?|forms?|box|field|online)\b)|(?:click|press|type) \w|log in\b|sign in\b|search for \w")
PLAY = r"(?:play|put on|stick on) (?!with\b|around\b|along\b|nice\b|fair\b|the kettle\b)\w|(?:watch|start|open) [^;]{0,80}?(?:\bvideo\b|\byoutube\b|\byoutu\.be)"
VIDEO_WORDS = r"(?:\bvideos?\b|\byoutube\b|\byoutu\.be|\btranscript\b)"
VIDEO_INFO = (rf"(?:summari[sz]e|watch|read|transcribe|check|look at|explain|tell me|open|get|find|show) {ANY_GAP}{VIDEO_WORDS}"
              rf"|(?:what|who|how|does|is|which|when) {ANY_GAP}{VIDEO_WORDS}")
REPO_WORDS = r"\b(?:repos?|repositor(?:y|ies)|git|github|commits?|branch(?:es)?|diff)\b"
REPO = (rf"(?:clone|pull|fetch|check|show|look|read|list|compare|diff|blame|grep|search|find|get|update|tell me) {ANY_GAP}{REPO_WORDS}|clone \w"
        rf"|(?:what|who|which|when|is|has|did|does) {ANY_GAP}{REPO_WORDS}")
SERVER_POWER = (rf"(?:start|stop|boot|turn on|turn off|shut down|power (?:on|off|up|down)|bring|switch on|switch off|launch|get|turn) {ANY_GAP}{MACHINES}"
                r"|(?:restart|reboot) \w")
REINDEX = rf"(?:re-?index|re-?scan|scan|refresh|index|update) {ANY_GAP}\b(?:library|documents|books|files)\b"
SCAN_LIBRARY = rf"(?:re-?scan|scan|refresh|update|start|run) {ANY_GAP}\b(?:media|library|libraries)\b"
REQUEST_TITLE = rf"(?:request|ask for|ask the request app for|get|add|order) {ANY_GAP}\b(?:films?|movies?|series|shows?|seasons?|request app)\b|request \w"
SWITCH_MODEL = rf"(?:switch|change|use|swap|move|set|go|run|download|install) {ANY_GAP}{MODEL_NAME}"
ASK_MODEL = rf"(?:ask|get|use|let|have|try|hand|give|see|check|compare) {ANY_GAP}(?:{MODEL_NAME}|\b(?:another|other|different) ai\b|\bsecond opinion\b)"
UNDO = r"(?:undo|reverse|revert)\b|(?:put|take|move) (?:it|that|them) back\b|take back (?:it|that)\b"
WAKE = rf"(?:wake|turn on|switch on|start|boot|power (?:on|up)|fire up|turn) {ANY_GAP}\b(?:pc|computer|machine|desktop)\b"
HOME_DEVICE = (r"(?:turn|switch|put|set|dim|brighten|lower|raise) \w|(?:lock|unlock|open|close|shut|arm|disarm) \w"
               r"|(?:run|start|activate) [^;]{0,60}?\bscene\b")
LINKEDIN = (rf"(?:show|read|get|fetch|find|check|look|list|save|summari[sz]e|tell me|download|open) {ANY_GAP}\blinkedin\b"
            rf"|(?:what|which|how many) {ANY_GAP}\blinkedin\b")
ADD_TASK = (rf"(?:add|create|make|put|set|start|log|open|stick|pop|new) {ANY_GAP}\b(?:tasks?|to-?dos?|to do)\b")
END_TASK = (rf"(?:tick|mark|complete|finish|check|cross|close) {ANY_GAP}(?:\b(?:tasks?|to-?dos?|done|complete|finished|off)\b|#\d)")
ADD_READING = (rf"(?:save|add|put|keep|stick|pop) {ANY_GAP}(?:\b(?:later|reading list|read-later|links?|articles?|pages?)\b|https?://|\bwww\.)|bookmark \w")
FORGET = rf"(?:delete|remove|erase|wipe|clear) {SOFT_GAP}\b(?:from|in) (?:your |my |the )?memory\b"
SPOKEN_THINGS = (r"(?:\bvoice ?(?:note|memo)s?\b|\baudio (?:note|story|file|version)\b|\bbreathing\b"
                 r"|\bmeditation\b|\baloud\b|\bin your voice\b|\bas audio\b)")
VOICE_NOTE = (rf"(?:make|record|create|do|tell|read|give|send|put|guide|lead|narrate|say|save|turn) {ANY_GAP}{SPOKEN_THINGS}"
              r"|breathe with me\b"
              rf"|record {ANY_GAP}\bstory\b")

WORDINGS = {
    "keep": KEEP, "forget": FORGET, "remove note": REMOVE_NOTE, "add to list": ADD_TO_LIST, "tick off list": TICK_OFF_LIST,
    "clear list": CLEAR_LIST, "add task": ADD_TASK, "end task": END_TASK, "add reading": ADD_READING, "add deadline": ADD_DEADLINE,
    "end deadline": END_DEADLINE, "add card": ADD_CARD, "mark card": MARK_CARD, "add event": ADD_EVENT, "move event": MOVE_EVENT,
    "cancel event": CANCEL_EVENT, "remind": REMIND, "cancel": CANCEL, "in background": IN_BACKGROUND, "watch": WATCH,
    "briefing": BRIEFING, "tidy inbox": TIDY, "pause job": PAUSE, "resume job": RESUME, "drop job": DROP_JOB,
    "drop task": DROP_TASK, "task first": TASK_FIRST, "notify": NOTIFY,
    "email": EMAIL, "check email": CHECK_EMAIL, "make file": MAKE_FILE, "convert": CONVERT, "write file": WRITE_FILE, "to the drive": TO_THE_DRIVE,
    "get file": GET_FILE, "read document": READ_DOCUMENT, "share": SHARE, "send file": SEND_FILE, "send picture": SEND_PICTURE,
    "screenshot": SCREENSHOT, "recording": RECORDING, "snapshot": SNAPSHOT, "computer": USE_COMPUTER, "clipboard": SET_CLIPBOARD,
    "browser": USE_BROWSER, "play": PLAY, "video": VIDEO_INFO, "repo": REPO, "server power": SERVER_POWER, "reindex": REINDEX,
    "scan library": SCAN_LIBRARY, "request title": REQUEST_TITLE,
    "switch model": SWITCH_MODEL, "ask model": ASK_MODEL, "undo": UNDO, "wake pc": WAKE, "home device": HOME_DEVICE, "linkedin": LINKEDIN, "voice note": VOICE_NOTE,
}
REQUESTS = {kind: re.compile(rf"{LEAD}(?P<asked>{wording})", re.IGNORECASE) for kind, wording in WORDINGS.items()}
TOLD_TO_REMEMBER = re.compile(rf"{LEAD}(?P<asked>{TOLD})", re.IGNORECASE)
DO_SOMETHING = (r"(?:add|append|put|save|store|record|log|write|send|post|create|make|set|start|stop|run|open|close|delete|remove|update|change|"
                r"move|copy|turn|switch|book|order|buy|share|upload|play|check|show|get|find|read|list)")

SENTENCE = re.compile(r"(?:[^.!?\n]|[.!?](?=[^\s.!?]))+[.!?]*")
CODE_BLOCK = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
QUOTED = re.compile(r'"[^"\n]*"|\u201c[^\u201d]*\u201d|`[^`\n]+`|(?<![\w\'])\'[^\'\n]+\'(?!\w)|^>.*$', re.MULTILINE)
SOMEONES_WORDS_FOLLOW = re.compile(
    r"^[^\n]{0,200}?\b(?:wrote|writes|said|says|sent|sends|texted|replied|posted|emailed|messaged|message|e-?mail|text|letter|article|post|"
    r"reads|goes|transcript|quote|pasted)\b[^\n:]{0,60}:[ ]?$", re.IGNORECASE | re.MULTILINE)
REPORTED = re.compile(r"\b(?:said|says|say|told|tells|asked|asks|wrote|writes|texted|replied|goes|reads)\b[^,;]{0,30}[,:;]?\s?$", re.IGNORECASE)
ONLY_FROM_THE_OWNER = frozenset({"voice note"})
SPEAKS_TO_ARTY = r"(?:(?:hey|hi|ok|okay|please|also|now|arty|quick one|one more thing)\b[ ,]*)+:\s*"
SOMEONES_LINE = re.compile(
    rf"^(?P<kept>(?:{SPEAKS_TO_ARTY})?+(?:[^\n:]|:(?=\d|//))*:(?!\d|//))(?P<theirs>\s*[^\n]+)", re.IGNORECASE | re.MULTILINE)
SOMEONE_ASKS = re.compile(
    r"(?P<kept>(?<!\bi )\b(?:said|says|saying|told|tells|asked|asks|wants|needs)\b)(?P<theirs>[^.!?\n]+)", re.IGNORECASE)
SOMEONES_MESSAGE = re.compile(
    r"(?P<kept>(?<!\bi )\b(?:(?:wrote|writes|texted|messaged|e-?mailed|replied)\b"
    r"|(?:sent|sends|forwarded|posted|got|received) (?:(?:me|us|you) )?"
    r"(?:this|these|the following|(?:a|an|another|the) (?:message|text|e-?mail|note|letter|request))\b"
    r"|(?:message|text|e-?mail|letter|note|request) from\b))(?P<theirs>.+)", re.IGNORECASE | re.DOTALL)
ASKED_HOW = re.compile(r"\b(?:how|what|when|why|where|which|who|if|whether)\b[^,;]{0,20}$", re.IGNORECASE)
SAME_IN_THE_PAST = re.compile(r"(?:put|set|let|cut|read|get back|run)\b", re.IGNORECASE)
STARTS_WITH_A_REQUEST = re.compile(
    r"^\s*(?:(?:please|arty|ok|okay|hey|hi|can you|could you|would you|will you),?\s){0,3}(?:find|look|check|get|make|add|tell|show|search|open|"
    r"send|write|turn|play|read|buy|book|go|save|remember|remind|create|summari[sz]e|take|download|convert|draft)\b", re.IGNORECASE)
TURNED_DOWN = re.compile(
    r"\b(?:don'?t|do not|never|not|won'?t|shouldn'?t|mustn'?t|no need to|without)\s(?:\w+\s){0,2}?"
    r"(?:(?:remember|remembering|save|saving|store|storing|keep|keeping|note|noting|record|recording|make a note|write)\b"
    r"|(?:add|put|send|set|make|create|book|do|run|delete|move|change)\s(?:it|that|this|them|any|anything)\b)", re.IGNORECASE)


def tidied(said: str) -> str:
    plain = (said or "").replace("\u2019", "'")
    return "\n".join(" ".join(line.split()) for line in plain.split("\n"))


def masked(found: re.Match) -> str:
    return "x" * len(found.group())


def own_words(text: str) -> str:
    text = QUOTED.sub(masked, CODE_BLOCK.sub(masked, text))
    follows = SOMEONES_WORDS_FOLLOW.search(text)
    return text[:follows.end()] + "x" * (len(text) - follows.end()) if follows else text


def without_what_others_ask(text: str) -> str:
    for passed_on_words in (SOMEONES_MESSAGE, SOMEONES_LINE, SOMEONE_ASKS):
        text = passed_on_words.sub(lambda found: found["kept"] + "x" * len(found["theirs"]), text)
    return text


def is_turned_down(said: str) -> bool:
    return bool(TURNED_DOWN.search(own_words(tidied(said))))


def is_a_plain_request(sentence: str, found: re.Match) -> bool:
    before = sentence[:found.start()]
    if REPORTED.search(before[-60:]) or (found.group("modal") and ASKED_HOW.search(before[-40:])):
        return False
    same_in_the_past = found.group("joined") and SAME_IN_THE_PAST.match(found.group("asked"))
    return not same_in_the_past or bool(STARTS_WITH_A_REQUEST.match(before))


def asks_in(sentence: str, wording: re.Pattern) -> bool:
    return any(is_a_plain_request(sentence, found) for found in wording.finditer(sentence))


def asks_for(sentence: str, kind: str) -> bool:
    if asks_in(sentence, REQUESTS[kind]):
        return True
    return kind == "keep" and not sentence.endswith("?") and asks_in(sentence, TOLD_TO_REMEMBER)


def names_the_tool(sentence: str, tool: str) -> bool:
    words = {word for word in re.split(r"[^a-z]+", tool.lower()) if len(word) > 3 and not re.fullmatch(DO_SOMETHING, word)}
    if not words:
        return False
    named = "|".join(sorted(words))
    return asks_in(sentence, re.compile(rf"{LEAD}(?P<asked>{DO_SOMETHING} {ANY_GAP}\b(?:{named})s?\b)", re.IGNORECASE))


def request_words(said: str, kinds: tuple, tool: str = "") -> str:
    text = tidied(said)
    if passed_on.is_quoted(said or "") or is_turned_down(text):
        return ""
    own, asked = own_words(text), []
    if not ONLY_FROM_THE_OWNER.isdisjoint(kinds):
        own = without_what_others_ask(own)
    for found in SENTENCE.finditer(own):
        sentence = found.group().strip()
        if any(asks_for(sentence, kind) for kind in kinds) or (not kinds and names_the_tool(sentence, tool)):
            asked.append(text[found.start():found.end()].strip())
    return " ".join(asked)
