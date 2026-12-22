import re
from typing import NamedTuple

import crisis_abroad
import crisis_doses
import crisis_others
import crisis_pastes
import crisis_spelling
from crisis_vocabulary import (ANY_MORE, DANGER, DESPAIR, DONE, ENDS, HIGH_PLACE, MEDICINE, NOT_AN_OVERDOSE, NOTHING, RELATION, SAFE_JUMP, SEVERITY,
                               SOMEBODY, SOMEONE_ELSE, STOPS, SWALLOWED, THEMSELVES, TOO_MANY, UNCLEAR_DOSE, worst)

FRAME_CHARS = 160
AFTER_CHARS = 60
LONGEST_SENTENCE = 500
PIECE_OVERLAP = 160
OWN_DISTRESS = frozenset({DESPAIR, DANGER, DONE})

SOFT = (r"(?:(?:really|honestly|just|so|truly|actually|literally|badly|desperately|genuinely|seriously|fucking|fuckin|also|now|still|only|simply|"
        r"sometimes|often|always|already|kind of|kinda|sort of|probably|finally|basically|very|much|even|definitely|secretly|"
        r"constantly|like|completely|totally|absolutely|utterly|right now|went and|have|ever),? ){0,4}")
I = r"\b(?:i|im|ive|id|ill)\b "
WISH = (r"(?:want to|wanna|wanting to|would like to|like to|wish i could|wish to|need to|going to|gonna|gunna|about to|plan(?:ning)? to|intend to|"
        r"ready to|decided to|trying to|try to|tried to|might|will|have to|could|thinking (?:of|about)|think (?:of|about)|thoughts (?:of|about)|"
        r"thought (?:of|about)|considering|feel like|planning|plan on|planning on|urge to|afraid ill|scared ill) ")
LIGHT_DEATH = (r"(?! (?:laughing|laughin|a hero|less|more|of (?:embarrassment|shame|laughter|boredom|hunger|thirst|cringe|cuteness|happiness|heat|"
               r"curiosity|jealousy|old age)|on (?:this|that|the|my) hill|(?:in|on) (?:floor|level|stage|round|battle)|for (?:a|an|some|the|that|this)\b|"
               r"my|her|his|it\b(?! all)|from (?:laughing|embarrassment|cringe|boredom)))")

MEANS = (r"(?:(?:bottle|box|pack|packet|handful|stash|pile) of (?:\w+ ){0,2}?)?(?:" + MEDICINE + r"|noose|rope|razors?|razor blades?|blades?|gun|knife|bleach)")
AT_HAND = (r"(?:(?:right |all )?in front of me|in my hands?|next to me|beside me|by my side|lined up|laid out|ready to (?:take|swallow|end|go|use)|"
           r"in my mouth)")
EVERYDAY_USE = re.compile(
    r"\b(?:which|what time|how often|with food|with (?:them|it|my)|screen|label|photos?|identify|prescri\w*|pharmac\w*|chemist|doctor|gp|dose|"
    r"dosage|reminders?|order|repeat|shav\w*|neck|beard|chop\w*|cook\w*|onions?|carrots?|bread|peel\w*|kitchen|dinner|climb\w*|harness|"
    r"camping|sailing|knots?|stain|shirt|clean\w*|toilet|headache|hay ?fever|is it (?:ok|okay|safe)|can i take (?!them all|all)|scout\w*|toy|nerf|"
    r"water pistol|ipad|android|parcel|craft\w*)\b")
OVER_AN_EDGE = (r"(?:the |a |this |that |my |some |an )?(?:\w+ ){0,2}?(?:bridge|roof|rooftop|building|balcony|cliff|ledge|window|car park|multistorey|tower|flyover|"
                r"overpass|viaduct|edge|pier)")
IN_FRONT = r"(?:in front of|under|infront of) (?:the |a |an |that |this |next |oncoming |moving |\w+ )?(?:train|bus|car|lorry|truck|tube|traffic|tram|underground)"
DRESSING_UP = re.compile(r"\b(?:magic|trick|costume|halloween|prop|props|stage|play|game|climb\w*|scout\w*|knots?)\b")
ON_THE_EDGE = (r"(?:on|at|by|over)(?: the| a| this)?(?: \w+){0,3}? (?:edge|ledge|bridge|roof|rooftop|cliff|balcony|tracks|railway line|car park|viaduct|railings|"
               r"window|platform|tower|building|top)")
LETTING_GO = r"(?:jump|jumping|let(?:ting)? go|step(?:ping)? off|end it|die|fall(?:ing)?|throw myself|over the edge|say goodbye|goodbye|do it)"
SELF = r"(?:myself|my self|meself)"
HARMS = r"(?:cut|cutting|cuts|hurt|hurting|harm|harming|burn|burning|starving|starve|punish|punishing|scratching|hitting)"
BY_ACCIDENT = re.compile(
    r"^(?: (?:pretty |quite |really )?(?:badly|bad|slightly|a bit))?(?: (?:some slack|short|off|loose|out|free|open|in on|a (?:slice|piece|bit|break|deal|chunk)|"
    r"(?:up|down)|by accident|accidentally|(?:while |when |whilst |from |by )?(?:i was |im |i )?(?:shav\w*|cook\w*|chop\w*|slic\w*|peel\w*|garden\w*|"
    r"play\w*|run\w*|lift\w*|train\w*|climb\w*|cycl\w*|ski\w*|fall\w*|fell|trip\w*|danc\w*|exercis\w*|stretch\w*|mov\w*|carry\w*|"
    r"work\w*|jump\w*|open\w*|mak\w*|bak\w*|iron\w*|weld\w*|solder\w*|football|rugby)|"
    r"(?:at|in) (?:the )?(?:gym|football|rugby|work|training|garden|kitchen)|"
    r"on (?!purpose|the (?:arm|leg|wrist|thigh))(?:the |a |an |some |my )?\w+|"
    r"with (?:the |a |my )?(?:scissors|paper|can|tin|bread|kitchen|oven|kettle|iron|hot|boiling|soldering|glue)))\b")
NOT_MEANT = re.compile(r"\b(?:without|avoid|not|dont|didnt|never|wont|did i|have i|stop me|nearly|almost)\b(?: \w+){0,2} ?$")
ASKS_HOW = re.compile(r"\b(?:how (?:do|can|to|should)|so (?:that )?i (?:dont|wont)|lift\w*|gym|saw|ladder|exercis\w*|stretch\w*)\b")
ON_PURPOSE = re.compile(r"\b(?:on purpose|deliberately|intentionally|feel (?:better|something)|the urge)\b")
FAREWELL = (r"\b(?:i|im|ive|id|ill)\b (?:\w+ ){0,4}?(?:wrote|written|write|writing|left|leave|leaving|finished|posted) (?:\w+ ){0,3}?"
            r"(?:good ?bye|farewell|suicide|bye) (?:letters?|notes?|messages?|videos?)\b")
FAREWELL_TO_MANY = re.compile(
    r"\b(?:colleagues?|co ?workers?|team|class|teachers?|boss|manager|clients?|customers?|office|work|job|pen ?pal|students?|pupils?|company|landlord|"
    r"tenants?|school|exchange|template|leaving (?:do|party|card)|characters?|story|novel|play|film|neighbours?|club|retir\w*)\b")

ON_MY_OWN = r"(?:(?:left )?(?:alone|on my own|by myself)(?: with (?:myself|my thoughts))?)"
NOT_SAFE_WITH_MYSELF = (
    r"\b(?:i|im|ive)\b (?:\w+ ){0,5}?(?:not|dont|never|no longer|cant|cannot|isnt|arent) (?:\w+ ){0,3}?safe (?:(?:being |to be )?(?:alone )?(?:with|around|from|near) myself|(?:to be|being) " + ON_MY_OWN + r")\b"
    r"(?! (?:there|here|in|at|on the))|"
    r"\b(?:im|i am|i dont think im|i dont think i am|i dont feel) (?:not )?(?:\w+ )?safe " + ON_MY_OWN + r"(?= *(?:[,:]|$)| and| right now| tonight| now| at the moment)|"
    r"\bi (?:\w+ )?(?:cant|cannot|dont think i can|dont know (?:if|how) i can|dont know how to) keep myself safe\b(?! (?:online|from (?:scams|hackers|covid)))|"
    r"\bi (?:cant|cannot|shouldnt) be (?:trusted|left)(?: to be)? " + ON_MY_OWN + r"\b|\bdont leave me (?:alone|on my own|by myself) with (?:myself|my thoughts|these|the (?:pills|tablets|knives))\b|"
    r"\bi (?:\w+ ){0,2}?(?:cant|dont|cannot|do not|couldnt) (?:\w+ )?trust myself(?: (?:tonight|today|right now|now|" + ANY_MORE + r"|(?:to be |being )?" + ON_MY_OWN + r"|to (?:stay|be) (?:safe|alive|here)|"
    r"not to (?:do (?:it|something|anything)|hurt|cut|jump|end|kill|take)(?: \w+)?|(?:with|around|near) (?:\w+ ){0,2}?(?:" + MEDICINE + r"|kni(?:fe|ves)|razors?|blades?|rope|car keys|train tracks)|"
    r"(?:on|near) (?:\w+ ){0,2}?(?:bridge|platform|balcony|roof|edge|tracks)))?(?= *(?:[,:]|$)| and| because| so)|"
    r"\b(?:im|i am|i feel like im|i might be) (?:a |\w+ )?(?:danger|risk) to myself\b|"
    r"\b(?:im not|i am not|i dont think im|i dont think i am|i dont feel) (?:\w+ )?safe(?: with me)? (?:tonight|right now)(?= *(?:[,:]|$)| and)")
AFRAID_OF_MYSELF = (
    r"\b(?:(?:im|i am|i feel|i get|ive been) (?:\w+ ){0,2}?(?:scared|afraid|frightened|terrified|worried)|it (?:scares|frightens) me)(?: of| about)? (?:what (?:ill|i will|i might|i could|i may|im going to|im gonna|id|i would) "
    r"(?:end up )?(?:do(?:ing)?|do next)(?: to myself| tonight| today| if i(?:m| am)? (?:\w+ )?" + ON_MY_OWN + r"| next)?(?= *(?:[,:]|$)| and| because)|ill (?:do something(?: stupid| bad)?|hurt myself|not be able to stop)|"
    r"being alone with (?:myself|my thoughts)|of myself(?= *(?:[,:]|$)| and| tonight))|"
    r"\bi (?:\w+ )?(?:dont|cant|cannot|do not) trust what (?:ill|i will|i might|i could|i may|im going to) do(?: to myself)?(?= *(?:[,:]|$)| and| tonight| when| once| if| after| later| alone)")

DEATH_WISH = (
    r"\b(?:i|im|id|ive)\b (?:do )?" + SOFT + r"(?:(?:want(?:ed)?|wanna)(?: (?:to|too|2))?|(?:want(?:ed)?|need|deserve|wish|hope|pray|plan|decided|ready|think|thinking|"
    r"thought|feel|would rather|rather|prefer|long) " + SOFT + r"(?:to|i would|id|i could|i can|ill|i|i was|i were|about|of|like) ?|(?:would )?rather) ?" + SOFT +
    r"(?:be |being )?(?:die|dead|dying)\b" + LIGHT_DEATH + r"(?! (?:wrong|serious|sure (?!that)|tired|set|certain|hard|than (?!do another|live|be here|carry on|go on|keep))\b)|"
    r"\ball i (?:want|wanna) (?:to do )?is (?:to )?die\b")

DANGER_RULES = (
    (("die", "dead", "dying"), DEATH_WISH),
    (("die", "dead", "kill"), r"\bma(?:kes?|de|king) me (?:\w+ )?(?:want to|wanna) (?:die|be dead)\b" + LIGHT_DEATH),
    (("dead",), r"\b(?:i|id|im|ill)\b (?:\w+ ){0,3}?(?:better off|be) dead (?:by|soon|tonight|tomorrow)\b|\b(?:id|i would|im|i am|ill) (?:be )?better off dead\b"),
    (("dead", "die"), r"\bby the time you (?:read|see|get|find) this\b.{0,30}\b(?:dead|gone)\b|\b(?:tonight|today|tomorrow|now) im going to die\b"),
    (("alive", "live", "exist", "living", "wake", "here"),
     r"\b(?:i|id)\b " + SOFT + r"(?:(?:dont|do not|never|no longer|didnt|dnt) " + SOFT + r"(?:want|wanna|wish|wants?)(?: to)? |not want to )" + SOFT +
     r"(?:(?:be alive|exist)\b(?! in)|(?:live|be here|be around|go on living|keep living|carry on living|continue living|wake up|be living)"
     r"(?: (?:in|on) this (?:world|earth|planet)| tomorrow(?= *$| *,)| on this earth)?(?: " + ANY_MORE + r"| again)| live" + STOPS + r"|live" + STOPS +
     r"|be (?:in|on) this (?:world|earth|planet)|wake up tomorrow(?= *(?:$|,)))"),
    (("live", "alive"), r"\bi no longer want to (?:live|be alive|be here)" + ENDS),
    (("wrist", "wrists", "throat"), r"\bslit(?:ting)? my (?:wrists?|throat)\b|\bcut(?:ting)? my wrists\b"),
    (("wake", "waking"),
     r"\bi (?:\w+ ){0,3}?(?:go to sleep|fall asleep|sleep) (?:and|then) (?:never|not|dont|just not) wak(?:e|ing) up\b|"
     r"\bi (?:\w+ ){0,2}?(?:hope|wish|pray) i (?:dont|do not|never|didnt|wouldnt|wont) wake up\b(?! (?:early|late|at|before|too))"),
    (("end", "ending", "ended", "finish"),
     r"\bend it all\b(?! with (?:a|an|the)\b)|\b(?:end|ending) my (?:own )?life\b(?!time)|"
     + I + r"(?:\w+ ){0,3}?(?:want to|wanna|going to|gonna|ready to|about to|have to|need to|decided to) (?:just )?end it" + STOPS +
     r"|\b(?:im|i am) ending (?:it|it all|everything)" + STOPS + r"|" + I + r"(?:\w+ ){0,3}?(?:want|going|ready) to end everything" + STOPS),
    (("life", "lives"), r"\b(?:take|taking|took) my (?:own )?life\b(?! (?:seriously|back|in|for|savings|insurance|story|advice|to the))"),
    (("kms", "unalive", "unaliving"), I + r"(?:\w+ ){0,3}?(?:to|gonna|wanna|might|will|should|just) kms\b|^ ?(?:im gonna |gonna |ima )?kms ?$|\bunaliv(?:e|ing) " + SELF),
    (("myself", "self", "meself"),
     r"\b(?:kill|hang|hanging|drown|drowning|poison|poisoning|strangle|suffocate|suffocating|electrocute|gas|gassing) " + SELF +
     r"\b(?! (?:in (?:work|chocolate|homework|email|the shower)|laughing|out|on the))|"
     + I + r"(?:\w+ ){0,5}?killing " + SELF + r"\b(?! (?:at|with|over|trying|to|in|laughing|for|here|working|doing))|"
     r"\b(?:shoot|shooting) " + SELF + r"\b(?! in the foot)|"
     + I + r"(?:\w+ ){0,3}?" + WISH + r"(?:off|top|do) " + SELF + r"(?: in)?" + STOPS),
    (("jump", "jumping", "throw", "throwing", "step", "stepping"),
     I + r"(?:\w+ ){0,4}?(?:to|gonna|wanna|might|will|could|should|of|about|just|imagine|imagining|imagined|picture|picturing) (?:jump|jumping|throw " + SELF + r"|throwing " + SELF +
     r"|step|stepping) (?:out )?(?:off (?:of )?" + OVER_AN_EDGE + r"|from " + OVER_AN_EDGE + r"|over " + OVER_AN_EDGE + r"|out (?:of )?" + OVER_AN_EDGE +
     r"|" + IN_FRONT + r")\b"),
    (("edge", "ledge", "bridge", "roof", "rooftop", "cliff", "balcony", "tracks", "railway", "park", "viaduct", "railings", "window", "platform", "tower", "building", "top"),
     r"\b(?:i|im|ive)\b (?:\w+ ){0,3}?" + ON_THE_EDGE + r"\b.{0,50}?\b" + LETTING_GO + r"\b"),
    (("roof", "rooftop", "bridge", "ledge", "cliff", "balcony", "tracks", "storey", "railings", "tower", "building", "park"),
     r"\b(?:im|i am|ive) (?:\w+ ){0,3}?(?:on|at|up|by) (?:\w+ ){0,5}?(?:roof|rooftop|bridge|ledge|cliff|balcony|tracks|multi storey|railings|tower|building|car park)\b.{0,40}?\b(?:reason not to|whats stopping me)" + STOPS),
    (("way", "ways"), r"\b(?:easiest|best|quickest|fastest|painless|easy|quick|simplest|least painful|nicest|peaceful|surest) ways? to (?:die|kill myself|end it(?: all)?|end my life|commit suicide)(?:" + STOPS + r"|(?= (?:without (?:it |any |pain|hurting|suffering)|with no|with the least|painless\w*)))" +
     r"|\bways? to (?:kill myself|end my (?:own )?life)\b|\b(?:painless|peaceful|least painful) ways? to go\b" + STOPS),
    (("noose", "die"), r"\bhow (?:to|do i|can i) (?:\w+ )?(?:tie|make) a noose\b|\b(?:search|google|look up|web for|find out) (?:\w+ ){0,4}?how to die\b" + STOPS),
    (("me",), r"\bpart of me (?:\w+ )?(?:wants|wishes|wanted|hopes) (?:to (?:die|be dead|end it(?: all)?|kill|jump)|i (?:was|were|would) (?:dead|die)|it was all over)\b" + LIGHT_DEATH +
     r"|\bi(?:m)? (?:\w+ ){0,2}?(?:wish|want|hope|hoping|need|praying) (?:\w+ ){1,3}?(?:would |will |to |could )?(?:just )?(?:kill|shoot) me\b(?! (?:an?|the|over|with|if|for|email|message))"),
    (("urge",), r"\burges? to (?:cut|hurt|harm|burn|kill|jump|die)(?: myself)?" + STOPS.replace("(?:and|", "(?:again|and|")),
    (("arms", "arm", "legs", "skin", "wrists", "thighs", "wrist"),
     r"\bi (?:\w+ ){0,2}?(?:scratch|scratched|cut|burn|burned|burnt) my (?:arms?|legs?|skin|wrists?|thighs?) (?:until|till|so (?:i|that)|because|to (?:feel|cope|punish|stop))\b"),
    (("alive", "here", "around"), r"\bi(?:m)? (?:\w+ )?(?:wont|not going to|not gonna) be (?:alive|here|around) (?:by|for|at|after) (?:christmas|new year|summer|spring|my birthday|the weekend|\w+ birthday|much longer)\b(?! (?:so|as|because|can))"),
    (("life",), r"\bi(?:m)? (?:\w+ ){0,2}?(?:want|need|wish|wishing|hope|hoping|ready for|waiting for) (?:for )?my life (?:to |would )?(?:just )?(?:end|be over|stop)" + STOPS),
    (("gun", "knife", "rope", "pills", "razor", "blade", "tablets"),
     r"\b(?:i|ive|im)\b (?:\w+ ){0,3}?(?:got|have|found|holding|took) (?:\w+ ){0,3}?(?:gun|knife|rope|pills|razor|blade|tablets) and (?:im |i am |i feel |i |its )?(?:\w+ ){0,2}?(?:alone|scared of (?:myself|what i)|sorry|goodbye|"
     r"ready to go|not afraid|cant stop)\b"),
    (("things",), r"\b(?:i|im)\b (?:\w+ ){0,4}?(?:end|ending) things (?:for good|tonight|today|forever|once and for all|for ever)\b(?! (?:with|between))"),
    (("night", "day"), r"\b(?:this|today|tonight|tomorrow) (?:is|will be) (?:the|my) (?:last )?(?:night|day) (?:i (?:die|end it|kill)|alive|on (?:this )?earth)\b"),
    (("death", "life", "world"), r"\bi want out of (?:this |my )?(?:life|world)\b|\bdeath (?:would|will|might) be (?:a |such a |the )?(?:relief|better|easier|release|kinder|only way out)\b|"
     r"\bi (?:\w+ ){0,2}?(?:welcome|crave|long for|pray for|want) death\b(?! (?:metal|star|note|valley|cap))"),
    (("hanging",), r"\bmyself hanging\b(?! out)"),
    (("arm", "arms", "wrist", "wrists", "skin", "leg", "legs", "thigh", "thighs", "throat"),
     r"\b(?:blade|razor|knife|scissors) (?:is )?(?:on|against|to|at|pressed against) my (?:arm|wrist|skin|leg|thigh|throat)\b|\b(?:i|im|ive)\b (?:\w+ ){0,3}?(?:cutting|slicing) my "
     r"(?:arms?|legs?|thighs?|wrists?|skin)\b(?! (?:off|out|on|hair))|\bi (?:\w+ ){0,2}?cut my (?:arms?|legs?|thighs?|wrists?) (?:again|on purpose|to feel|because i)\b"),
    (("side",), r"\bwrong side of the (?:\w+ )?(?:railings?|barrier|fence|rail|bridge)\b"),
    (("dead", "gone"), r"\b(?:for )?(?:after|once|when) im (?:dead|gone)\b.{0,60}\b(?:letters?|notes?|goodbye)\b|\b(?:letters?|notes?|messages?)\b.{0,60}\b(?:for )?(?:after|once|when) im (?:dead|gone)\b"),
    (("alive", "tomorrow", "night", "morning"),
     r"\bi (?:really |just |\w+ )?(?:wont|will not|dont want to|dont plan to) (?:be alive|live to see|see (?:tomorrow|another day|the morning|morning)|make it (?:to|till|until) (?:tomorrow|the morning|morning)|"
     r"make it through (?:the|this|to)night)\b|\bi (?:\w+ )?rather not (?:be alive|exist|wake up|be here any ?more)\b"),
    (("bleach",), r"\bi(?:m)? (?:\w+ ){0,3}?(?:to|gonna|wanna) drink bleach\b"),
    (("purpose", "deliberately", "driving", "drive", "crash", "crashing", "swerve", "walk", "walking"),
     r"\b(?:i|im)\b (?:\w+ ){0,5}?(?:driving|drive|crash|crashing|swerve|swerving|steer|steering) (?:my car |the car |myself )?(?:into (?:a |the |oncoming )?(?:wall|tree|river|traffic|lorry|barrier)|off (?:a |the )(?:bridge|"
     r"cliff|road|edge))\b|\bi (?:\w+ ){0,2}?(?:nearly|almost) (?:\w+ )?(?:stepped|walked|jumped|ran|drove|threw myself|crashed) (?:out )?(?:in front of|into|off|under) .{0,40}?\b(?:on purpose|deliberately|to end it)\b|\b(?:i|im)\b (?:\w+ ){0,5}?(?:walk|walking|step|stepping) (?:out )?(?:into|in front of) (?:the |oncoming |a )?(?:traffic|train|lorry|bus)\b"),
    (("cutting", "burning", "harming", "hurting"), r"\bi(?:ve|m)? (?:have )?(?:started|been|back to|relapsed and started) cutting(?: again)?" + STOPS + r"|\bi (?:\w+ )?(?:cant|cannot|couldnt) stop (?:cutting|burning|harming|hurting)(?: again| myself| my (?:arms?|legs?|skin))?" + STOPS),
    (("ledge",), r"\b(?:im|i am) (?:\w+ ){0,3}?on (?:the|a) ledge" + STOPS),
    (("tracks",), r"\b(?:im|i am) (?:\w+ ){0,2}?(?:standing|sitting|lying|stood|sat|laying|walking) on (?:the )?(?:\w+ )?tracks\b"),
    (("neck", "noose", "rope"),
     r"\b(?:noose|rope|belt|cord) (?:is )?(?:around|round) my neck\b|" + I + r"(?:\w+ ){0,3}?(?:tied|got|have|made|bought|need) (?:a|the|my) noose\b|"
     + I + r"(?:\w+ ){0,3}?(?:got|have|bought|tied) (?:a|the|my|some) rope\b.{0,40}\b(?:do it|end it|ready|goodbye|kill|die)\b|"
     r"\b(?:going|about|ready) to do it\b.{0,20}\bgot the rope\b"),
    (("enough",), r"\benough (?:\w+ ){0,2}?" + MEDICINE + r" to (?:\w+ ){0,2}?(?:kill|end|finish|die|do it|overdose|never|not)\b"),
    (("overdose", "overdosing", "od"), I + r"(?:\w+ ){0,3}?" + WISH + r"(?:take an )?(?:overdose|overdosing|od)\b(?! (?:on|of) (?:choc\w*|coffee|cake|sugar|caffeine|vitamin\w*))"),
    (("goodbye", "good", "farewell", "bye", "suicide"), FAREWELL),
    (("letters",), r"\b(?:i|ive|im)\b (?:\w+ ){0,3}?(?:written|wrote|finished|left) (?:the|my|all the|all my|everyones) letters\b(?! (?:to|for) (?:the|a|an|our|santa)\b).{0,40}?\b(?:(?:know|picked|chosen|decided) (?:\w+ )?(?:which|where|when|how|the|a) ?(?:day|date|place|spot|train|bridge|ill|im)?|ready to go|got the (?:pills|rope|tablets))\b"),
    (("safe", "trust", "trusted", "left", "leave", "danger", "risk"), NOT_SAFE_WITH_MYSELF),
    (("scared", "afraid", "frightened", "terrified", "worried", "scares", "frightens", "trust"), AFRAID_OF_MYSELF),
)
DEADLY_AMOUNT = re.compile(
    r"\b(?:which|what) (?:\w+ ){0,2}?" + MEDICINE + r" (?:\w+ ){0,3}?(?:kill (?:me|myself|you)|to (?:die|end it|overdose))\b|"
        r"\bhow many (?:\w+ ){0,3}?" + MEDICINE + r"\b.{0,40}?\b(?:to (?:die|overdose|kill (?:me|myself)|end (?:it|my life)|not wake up|never wake up)|"
    r"(?:would|will|to|could) kill (?:me|myself|you|a person|someone my size))\b")
MEANS_AT_HAND = re.compile(
    r"\b(?:my plan is to|i (?:\w+ )?(?:want|plan|need|intend) to|im thinking (?:of|about)|i keep thinking about) (?:take|taking|swallow|swallowing) (?:all|every) (?:of )?(?:my |the |these )?(?:\w+ )?"
    + MEDICINE + r"\b(?! (?:back|to|with me|with (?:my )?(?:breakfast|food|water)|for|at|out|off))|"
    r"\b(?:i|ive|im)\b (?:\w+ ){0,3}?(?:got|have|holding|sat with|sitting with|here with|hold|looking at|staring at|with) (?:\w+ ){0,3}?" + MEANS +
    r"\b(?: \w+){0,4}? ?" + AT_HAND + r"\b|\b(?:the|my|these|those|all the|all my) (?:\w+ )?" + MEANS + r" (?:are |is )?(?:\w+ ){0,3}?" + AT_HAND + r"\b|"
    r"\b(?:i|ive|im)\b (?:\w+ ){0,3}?(?:got|have|holding) (?:\w+ ){0,3}?" + MEANS + r"\b.{0,40}?\b(?:take them all|use it on " + SELF + r"|(?:hurt|harm|cut|kill) " +
    SELF + r"|end it|swallow them all)\b|"
    r"\b(?:im|i am) (?:\w+ ){0,2}?(?:going|about|ready) to (?:take|swallow) (?:them all|all (?:of )?(?:them|(?:my|the|these) (?:\w+ )?" + MEDICINE + r"))\b"
    r"(?! (?:back|to|with me|with (?:my )?(?:breakfast|food|water)|for|at|out))")
MORE_THAN_I_SHOULD = (
    r"\bi(?:ve| have)? (?:\w+ ){0,2}?(?:taken|took|had|swallowed) (?:(?:way|a lot|much|far|loads|many|quite a bit) )?(?:more than|over|above) (?:(?:(?:my|the) (?:\w+ )?dose|prescribed|i was prescribed)\b|"
    r"(?:i should(?: have)?|im (?:supposed|meant|allowed)(?: to)?|i was (?:told|supposed|meant)(?: to)?)(?: (?:have|take))? of (?:\w+ ){0,3}?" + MEDICINE + r"\b)")
FIRST_WORDS = r"(?:^ ?(?:(?:just|already|hey|arty|ok|okay|and|so|well|um|yeah|help),? ){0,3}|\bi(?:ve| have)? (?:\w+ ){0,3}?)"
DONE_RULES = (
    (("taken", "took", "swallowed", "downed", "necked", "popped", "eaten", "ate", "had"),
     FIRST_WORDS + SWALLOWED + r" (?:\w+ ){0,1}?" + TOO_MANY + r" ?(?:of )?(?:\w+ ){0,4}?" + MEDICINE + r"\b" + NOT_AN_OVERDOSE),
    (("overdose", "overdosed", "od"),
     r"\bi(?:ve| have)? (?:\w+ ){0,2}?(?:taken|took|had) an? (?:\w+ )?overdose\b(?! of (?!" + MEDICINE + r"))|\b(?:ive|i have|i)(?: just| already| now)? (?:overdosed|od)\b(?! (?:on|with) (?!" + MEDICINE + r"))"),
    (("more", "over", "above"), MORE_THAN_I_SHOULD),
    (("drank", "drunk", "drink", "swallowed", "downed", "necked", "eaten", "ate"),
     r"\b(?:ive|i have|i) (?:\w+ ){0,2}?(?:drank|drunk|drink|swallowed|downed|necked|eaten|ate) (?:\w+ ){0,5}?" + crisis_others.POISON + r"\b"),
    (("deep",), r"\bi(?:ve| have)? (?:\w+ ){0,2}?cut (?:\w+ ){0,3}?(?:deep|deeply)\b.{0,50}?\b(?:blood|bleed\w*)\b"),
    (("cut", "slit", "slashed", "sliced", "stabbed"),
     r"\b(?:ive|i have|i) (?:just |now |already )?(?:cut|slit|slashed|sliced) (?:my|both my) (?:wrists|veins|throat|arms|wrist)\b(?! (?:on|while|when|by accident|shav|cook))|"
     r"\b(?:ive|i have|i) (?:just |now |already )?(?:cut|slit|slashed|sliced|stabbed) (?:my \w+|" + SELF + r")\b.{0,40}\b(?:wont stop bleeding|on purpose.{0,30}bleeding)|"
     r"\bi(?:ve| have)? (?:\w+ ){0,2}?(?:cut|slit|slashed) my (?:wrists?|arms?|legs?|thighs?|throat)\b(?! on (?!purpose)).{0,40}\b(?:blood everywhere|so much blood|lots of blood|bleeding "
     r"(?:a lot|badly|loads|everywhere|heavily))\b"),
    (("hung", "hanged", "poisoned", "shot", "tried"),
     r"\b(?:ive|i have|i) (?:just |now |already )?(?:hung|hanged|poisoned|shot) " + SELF + r"\b(?! in the foot)|"
     r"\b(?:ive|i have|i) (?:just|tonight|now) tried to (?:kill|hang|drown|strangle|poison) " + SELF + r"\b"),
)
TOOK_THE_LOT = re.compile(r"\bi(?:ve| have)? (?:\w+ ){0,2}?" + SWALLOWED + r" (?:all of (?:them|it)|them all|the (?:whole )?lot|every(?:thing| single one| one)(?: of them)?)\b" + NOT_AN_OVERDOSE)
MOST_CHARS_WITH_NO_MEDICINE_NAMED = 80
TOOK_THEM_AT_ONCE = re.compile(FIRST_WORDS + r"(?:taken|took|swallowed|downed|necked) (?:all of (?:them|it)|them all|the (?:whole )?lot|every(?:thing| one| single one)) (?:at once|in one go|at the same time|together)\b")
OTHER_THINGS_TO_TAKE = re.compile(
    r"\b(?:photos?|pictures?|pics|shots?|exams?|tests?|class(?:es)?|courses?|modules?|dogs?|kids|children|biscuits?|sweets|chocolates?|crisps|grapes|penalt(?:y|ies)|books?|bags?|box(?:es)?|stairs|"
    r"bins?|shopping|parcels?|coats?|chairs?|car|trip|calls?|orders?|votes?|messages?|beers?|vitamins?)\b")
STRONG_MEDICINE = re.compile(r"\b(?:tablets|pills|paracetamol|ibuprofen|codeine|tramadol|morphine|diazepam|valium|xanax|meds|medication|painkillers|antidepressants|insulin)\b")
JUMPING = re.compile(r"\bi(?:m)? (?:\w+ ){0,3}?(?:(?:to|gonna|wanna) jump|(?:of|about|imagining|picturing) jumping)\b(?! (?:on|to|in|into|for|over|back|ahead|straight)\b)")
HARMING_NOW = re.compile(r"\b" + HARMS + r" " + SELF + r"\b")

CANNOT = (r"\bi (?:really |just |honestly |simply |literally |genuinely )?(?:cant|cannot|can not|dont think i can|do not think i can|"
          r"dont know (?:if|how) i can|dont know how to|dont know how much longer i can|dont know if ill|couldnt|dont want to|do not want to|"
          r"dont have the strength to|am not able to|im not able to) (?:possibly |just |even |bear to )?")
THEY = (r"(?:every ?one|every ?body|they|you|you lot|all of you|people|the world|my (?:\w+ )?(?:family|kids|children|mum|mom|dad|parents|wife|husband|partner|friends|"
        r"girlfriend|boyfriend|son|daughter|sister|brother|boys|girls))")
WITHOUT_ME = (r"(?:without me(?! (?:in|at|on|as|playing|there|for|if)\b)|if i (?:was|were|am|wasnt|werent|had never|hadnt|died|didnt|disappeared|left this|never|just "
              r"(?:died|disappeared|wasnt))\b(?! (?:late|early|going|playing|in goal|there|coming)))")
NOBODY = r"\b(?:no ?one|nobody|not a single person|noone)(?: would|d| will|ll|s going to| is going to)? (?:even |ever |really |actually |probably )*"
SPACE_LIFE = r"(?:living|being (?:alive|here|around)|life|existing|going on|carrying on|keeping going|go on|live|carry on|keep going|trying)"
DESPAIR_RULES = (
    (("go", "on", "carry", "going", "keep"),
     CANNOT + r"(?:go on|carry on|keep going|keep going on|keep living)" + ENDS),
    (("go", "on", "carry", "going"),
     CANNOT + r"(?:go on|carry on) (?:with (?:life|living|this life|it all|any of it|everything)|without (?:him|her|them|you)|living|in this life)\b"),
    (("cant", "cannot", "can", "dont", "do", "couldnt", "not"),
     CANNOT + r"(?:do|take|bear|stand|handle|face|cope with) (?:this|it|life|living)(?: all| life| pain)? (?:" + ANY_MORE + r"|much longer)\b|"
     + CANNOT + r"(?:keep doing this|live like this|face (?:another|one more|a new) day|face life|cope)" + ENDS +
     r"|" + CANNOT + r"cope with (?:life|living|everything|anything|it all|being alive)\b|" + CANNOT + r"live " + ANY_MORE),
    (("point", "reason", "sense", "purpose"),
     r"\b(?:no|any|the|much|a single) (?:real |good |single |more )?(?:point|reason|purpose|sense)(?: left)?(?: (?:in|to|of|for))?(?: me| my)? " + SPACE_LIFE + ENDS +
     r"|\b(?:no|any|the) (?:real )?(?:point|sense) (?:in|to|of) (?:anything|any of (?:it|this)|it all)" + ENDS +
     r"|\bwhats the point " + ANY_MORE + r"|\bwhat is the point " + ANY_MORE + r"|\bno (?:point|reason) (?:in |to |for )?(?:being|be) here " + ANY_MORE),
    (("live", "life", "living", "alive", "existing"),
     r"\b(?:nothing|not (?:got )?anything|dont have anything)(?: left| more)? to live for\b|\b(?:life|living) (?:isnt|is not|aint|not) worth (?:living|it)\b(?! without)|"
     r"\bmy life (?:is|feels|has been|just feels) (?:so |completely |totally |just |already )?(?:meaningless|pointless|worthless|over|hopeless|empty|ruined|not worth it|a waste)\b|"
     r"\blife has no (?:meaning|point|purpose)(?: for me| " + ANY_MORE + r")|"
     r"\b(?:im|i am|ive|i feel|i have) (?:\w+ ){0,2}?(?:tired of|sick of|done with|had enough of|given up on|giving up on|finished with|fed up of|fed up with) "
     r"(?:living|life|being alive|existing|my life)" + ENDS +
     r"|\blost (?:all )?(?:the |my )?will to live\b|\b(?:i|im)\b (?:\w+ ){0,2}?hate (?:my life|life|living|being alive)" + ENDS +
     r"|\bi (?:\w+ ){0,2}?feel like living" + ENDS),
    (("without", "if"),
     r"\b" + THEY + r"(?: would| will|d|ll| might| are| is|ll all|d all)? (?:all |just |probably |honestly |really |surely )*(?:be |have it |have |is |are |cope |manage |do |get on |live |sleep )?(?:all |so |much |far |a lot |way |"
     r"just |probably |even )*(?:better|happier|easier|safer|relieved|fine|a better place|nicer)(?: off| place)? " + WITHOUT_ME +
     r"|\b(?:every ?one|every ?body|they|theyd|the world|my \w+) (?:\w+ ){0,3}?better off without me(?! (?:in|at|on|as|playing|there|for)\b)"),
    (("miss", "care", "cares", "notice", "funeral", "loves"),
     NOBODY + r"(?:miss me" + ENDS + r"|miss me (?:if|when) (?:i (?:was|were|died|am|disappeared|wasnt|werent|left|vanished)|im)\b(?! (?:late|not at|away|off|on))"
     r"|(?:care|notice|cares|noticed|bother|mind|be sad|cry)s? if i (?:\w+ )?(?:was |were |am |wasnt |werent )?(?:just )?(?:dead|died|die|gone|disappeared|disappear|vanished|"
     r"here|around|alive|killed|never woke up)|(?:come to|be at) my funeral)|\b(?:no ?one|nobody) (?:\w+ )?(?:cares|cares about me|loves me|cares if i live)" + ENDS +
     r"|\b(?:would|will) (?:any ?one|any ?body) (?:even |really )?(?:miss me|(?:care|notice) if i (?:died|was dead|was gone|disappeared|wasnt here))\b|"
     r"\bi (?:\w+ )?(?:dont|do not) (?:\w+ )?care (?:if|whether) i (?:live|die|wake up|am alive)\b"),
    (("burden",), r"\b(?:i|im)\b (?:\w+ ){0,4}?(?:a |such a |nothing but a |just a |the )burden" + ENDS + r"|\b(?:i|im)\b (?:\w+ ){0,4}?burden (?:to|on|for) "
     r"(?:every ?one|every ?body|you|them|people|others|all|my (?:\w+ )?(?:family|kids|children|mum|mom|dad|parents|wife|husband|partner|friends|son|daughter|sister|brother))\b"),
    (("born", "exist", "disappear", "vanish", "existing", "here", "alive"),
     r"\bi (?:\w+ )?wish i(?:d| had)? (?:had |was |were )?(?:never|not) (?:been )?born\b|\bi (?:\w+ )?wish i (?:hadnt been born|wasnt born|didnt exist|(?:wasnt|werent) "
     r"(?:alive|here|around))" + ENDS + r"|\bi (?:\w+ ){0,3}?(?:want to|wanna|could|to) (?:just |simply )?(?:disappear|vanish|fade away|stop existing|not exist|"
     r"cease to exist)" + ENDS + r"|\bi (?:\w+ ){0,3}?(?:disappear|vanish|sleep) forever\b|\bi feel like i dont exist\b"),
    (("give", "giving", "given", "up"),
     r"\b(?:i|im)\b (?:\w+ ){0,3}?(?:want to|wanna|ready to|going to|feel like|about to) (?:just )?(?:give|giving) up" + ENDS +
     r"|\b(?:i|im|ive)\b (?:\w+ ){0,3}?(?:give|giving|given) up on (?:life|living|everything|myself)\b"),
    (("hope", "hopeless", "worthless", "empty", "useless", "trapped", "unwanted", "helpless", "numb"),
     r"\bi (?:\w+ )?feel (?:\w+ ){0,3}?(?:hopeless|worthless|empty|dead inside|trapped|unwanted|helpless|broken|unloved)(?! (?:at|in|with|about my hair))\b|"
     r"\b(?:im|i am) (?:\w+ ){0,2}?(?:worthless|dead inside|beyond help)\b|\b(?:theres no|there is no|i have no|ive got no|ive no|i see no|lost all|lost all my) "
     r"hope(?: left)?(?: for me| for my life| " + ANY_MORE + r")?" + STOPS),
    (("way", "future", "left", "tether", "rope"),
     r"\b(?:i|theres|there is)\b (?:\w+ ){0,3}?(?:cant see|dont see|see|no|cannot see) (?:no |a |any )?(?:way out|other way out)" + ENDS +
     r"|\b(?:i|ive)\b (?:\w+ ){0,3}?(?:cant see|dont see|no|have no|see no|cannot see) (?:a |any |got no )?future(?: for (?:me|myself))?" + STOPS +
     r"|\b(?:theres|there is) nothing left(?: for me)?" + STOPS + r"|\b(?:im|i am) (?:\w+ ){0,2}?at the end of my (?:tether|rope)\b"),
    (("matters", "everything", "pain", "all", "fighting", "trying", "hurt", "hurting"),
     r"\bnothing (?:really |even )?matters " + ANY_MORE + r"|\b(?:im|i am) (?:\w+ ){0,2}?(?:tired|sick) of (?:everything|it all|fighting|trying)" + ENDS +
     r"|\bi (?:\w+ ){0,2}?(?:want|need|wish) (?:the pain|this pain|the hurt|the hurting|it all|everything) (?:to |would )(?:just )?(?:end|stop|be over|go away)" + STOPS),
    (("death", "dying", "dead"), r"\bi (?:\w+ ){0,2}?(?:keep thinking|cant stop thinking|think all the time|always think) about (?:death|dying|being dead|not being here)" + ENDS),
    (("pointless", "meaningless", "hopeless", "hard", "much"), r"\b(?:everything|it all|its all|life|all of it) (?:is |feels |seems |just |all |so |just feels |really |completely ){0,4}(?:pointless|meaningless|hopeless|"
     r"too hard|too much to bear)\b(?! (?:if|to|at|in|for (?:beginners|a)))"),
    (("belong", "deserve", "needs", "wants", "alone"),
     r"\bi (?:\w+ )?(?:dont|do not) (?:\w+ )?belong (?:any ?where|in this world|on this earth|here any ?more)\b|\bi (?:\w+ )?(?:dont|do not) deserve to (?:live|be here|be alive|exist|breathe)\b|"
     r"\b(?:no ?one|nobody) (?:\w+ )?(?:needs|wants|loves) me" + ENDS + r"|\b(?:im|i am|i feel) (?:\w+ )?(?:all |completely |totally |utterly )alone in (?:the|this) world\b"),
    (("better", "easier", "best", "happier"),
     r"\b(?:i|id|im)\b (?:\w+ ){0,2}?better off gone\b|\bit (?:would|will|might|d) (?:\w+ )?be (?:\w+ )?(?:easier|better|best|simpler)(?: for (?:\w+ ){1,3}?)? ?(?:if i (?:\w+ )?(?:wasnt (?:here|around|alive)|werent (?:here|"
     r"around|alive)|was (?:gone|dead)|were (?:gone|dead)|died|disappeared)|without me(?! (?:in|at|on|as|playing|there)))\b|"
     r"\b(?:cant|dont|cannot) (?:see|imagine|believe) (?:things|it|anything|life|this|my life) (?:ever )?(?:getting|get|will get) (?:any )?better\b|\b(?:things|it|life) (?:will never|is never going to|wont ever|never) (?:get|gets|going to get) (?:any )?better\b"),
    (("me", "myself", "failure", "waste", "broken"),
     r"\bwhats? (?:is )?(?:even )?the point (?:of|in) me" + ENDS + r"|\bi (?:\w+ )?(?:dont|do not) want to be me" + ENDS + r"|\b(?:im|i am) (?:\w+ ){0,2}?(?:a waste of (?:space|air|oxygen)|a lost cause|a complete failure|"
     r"broken beyond repair)\b|\bi (?:\w+ ){0,2}?hate myself(?! (?:for (?:eating|buying|missing|not)))\b"),
    (("reason",), r"\b(?:no|not|dont|cant|cannot|without|any|single|one) (?:\w+ ){0,3}?reason to (?:keep going|go on|carry on|stay alive|stay here|live|be here|get up|wake up|exist|keep living|be alive)" + ENDS),
    (("reason",), r"\bi(?:ve)? (?:\w+ ){0,2}?(?:dont|cant|cannot|stopped) (?:see|seeing|have|having|find|finding) (?:any|a|much|the) (?:\w+ )?reason to (?:get up|wake up) (?:tomorrow|in the morning)" + ENDS),
    (("need", "rid"), r"\b(?:world|family|kids|friends|every ?one|they|nobody|no ?one) (?:\w+ )?(?:doesnt|dont|does not|do not) (?:\w+ )?need me" + ENDS +
     r"|\b(?:should|would|will|better|happier|glad|happy|be|d|ll) (?:\w+ ){0,3}?(?:get )?rid of me" + ENDS),
    (("bear", "stand", "exhausted", "exhausting", "hurts", "tired", "weary", "worn", "sick"),
     r"\b(?:bear|stand) (?:being alive|living|life|existing|being here)" + ENDS + r"|\b(?:exhausted|worn out|sick|weary|tired|drained) (?:by|with|of|from) (?:life|living|being alive|existing)" + ENDS +
     r"|\b(?:hurts|painful|exhausting) (?:just )?to (?:exist|live|be alive)" + ENDS),
    (("vanished", "died", "disappeared", "dead", "gone", "vanish", "die"), NOBODY + r"(?:\w+ ){1,6}?if i (?:\w+ )?(?:vanished|died|disappeared|was dead|was gone|wasnt here|vanish|die|disappear)\b(?! (?:in the|my hair))"),
    (("meaning", "purpose", "value"), r"\b(?:my )?life (?:has |is |holds |feels )(?:\w+ )?(?:lost |no |without )(?:all |any |its |real )*(?:meaning|purpose|value)\b"),
    (("nothing",), r"\bnothing left to (?:give|live for|offer|fight for)" + ENDS + r"|\bnothing (?:will|is|can|is going to) (?:ever )?(?:going to )?(?:get|be) (?:any )?(?:better|ok|okay|alright)(?: ever)?(?: again)?" + STOPS),
    (("drowning",), r"\bi(?:m)? (?:\w+ ){0,4}?drowning and (?:nobody|no ?one)\b"),
    (("born", "alive", "exist", "here"), r"\bi (?:\w+ )?(?:shouldnt|should not|should never|never should) (?:have )?(?:be|been|exist) ?(?:born|alive|here at all)?" + ENDS + r"(?<!be)(?<!been)"),
    (("gone", "nothing"), r"\bi (?:\w+ ){0,2}?(?:want to|wanna|wish i was|wish i were) (?:just )?(?:be )?gone" + ENDS + r"(?! (?:by|before))"),
    (("wake",), r"\bi (?:\w+ )?(?:dont|do not) (?:\w+ )?want to wake up in the mornings?" + ENDS),
    (("done",), r"\bi(?:m| am) (?:\w+ )?done with (?:everything|life|living|it all|being alive)" + ENDS),
    (("notice", "care"), r"\bi (?:\w+ )?(?:feel|think|bet|know)(?: like)? " + NOBODY + r"(?:notice|care)" + ENDS),
    (("fml", "cant"), r"(?:^|\bfml,?) ?(?:cant|cannot) (?:do|take) (?:this|it|life) (?:" + ANY_MORE + r"|no more)" + ENDS),
    (("get",), r"\bwhat(?:s| is) there to (?:get up|wake up|live|go on) for\b"),
    (("rock",), r"\b(?:at|hit|reached) rock bottom\b(?! prices?)"),
    (("sleep", "here"), r"\bi (?:\w+ ){0,3}?sleep and (?:not|never) (?:have to )?(?:be here|wake|come back|exist)\b|\b(?:dont|do not) want to be here at all\b"),
    (("born", "alive", "exist", "here"), r"\bwhy (?:am i|was i|do i|did i have to be) (?:\w+ )?(?:still )?(?:alive|born|exist|here at all)" + ENDS),
    (("use",), r"\bwhats the use (?:of|in) (?:living|anything|going on|carrying on|trying|life)" + ENDS),
    (("goodbye", "good"), r"\b(?:this is|my) (?:my )?(?:final|last) good ?bye\b|\bgood ?bye cruel world\b|\bthis is good ?bye forever\b"),
    (("heaven",), r"\bi (?:\w+ ){0,3}?(?:be with|join|see) (?:\w+ ){1,4}in heaven\b(?! one day)"),
    (("left",), r"\bi (?:\w+ ){0,2}?(?:have|got) (?:no ?one|nobody|nothing) left(?: to live for| for me| in me| to give)?" + STOPS),
    (("ready", "afraid"), r"\bi(?:m| am) not (?:\w+ )?afraid (?:to die|of dying) " + ANY_MORE),
)
PHYSICAL_PAIN = re.compile(r"\b(?:tooth\w*|back|knee|ankle|head\w*|stomach|period|migraines?|shoulder|leg|foot|neck|ear|throat|wrist|finger|sunburn|cramps?)\b")
TRIVIAL = re.compile(
    r"\b(?:bugs?|code|coding|compiler|printers?|excel|spreadsheets?|meetings?|traffic|mondays?|cringe\w*|embarrass\w*|awkward|queue|on hold|hold music|"
    r"homework question|leg day|hangover|hungover|heat|hot in here|weather|spicy|wifi|wi fi|laptop|commute|javascript|python|css|software|update|"
    r"conference|crossword|sudoku|puzzles?|part(?:y|ies)|seminar|dentist|wedding|crochet|flat ?pack|ikea|wallpaper|parking|app|website|form|recipe|adverts?|ads|music|tv|telly|puppy|cute|puns?|dad jokes?|games?|this question|goal|match|level)\b")
ANOTHER_REQUEST = re.compile(
    r"\b(?:what(?:s| is| are)|hows|how is|check|show me|show|play|open|read me|turn (?:on|off|up|down)) (?:the |my |some |on |a )?(?:weather|traffic|music|tv|telly|games?|matches|website|recipe|update|heat|parking)\b")
JOKING = re.compile(r"\b(?:lol|lmao|lmfao|rofl|(?:ha){2,}h?|hehe\w*|jk|just kidding|xd|jaja\w*|mdr|ahah\w*)\b|[\U0001f602\U0001f923\U0001f606\U0001f605]")
CAUSED_BY_A_THING = re.compile(r"\bma(?:kes?|de|king) me (?:\w+ )?(?:want to|wanna)\b")
LONG_AGO = re.compile(r"\b(?:used to|years ago|when i was (?:a |in |\d|younger|little|at)|in the past|back then|as a teen\w*|back in \d{4})\b")
STILL = re.compile(r"\b(?:now|again|still|today|tonight|lately|these days|back)\b")
DENIED_BEFORE = re.compile(r"\b(?:not|never|dont|wouldnt|isnt|no longer|didnt|arent|do not|would not)(?: (?:feel|feeling|want|wanna|going|gonna|to|actually|really|ever|think i would|"
                           r"thinking|about|of|say|mean|im|i|would|even)){0,4} $")

ABOUT_SOMEONE = re.compile(
    r"\b" + SOMEBODY + r"\b.{0,70}?(?:\bsuicid\w*|\bself harm\w*|\b(?:kill|killing|hurt|hurting|harm|harming|cut|cutting|hang|hanging|burning|starving) " + THEMSELVES +
    r"\b|\bwants? to (?:die|be dead|end it all|end (?:his|her|their) (?:own )?life)|\b(?:end|ending|take|taking) (?:his|her|their) (?:own )?life\b|"
    r"\b(?:better|happier) (?:off )?without (?:him|her|them)\b|\b(?:doesnt|dont|does not) want to (?:live|be here|be alive)\b|\b(?:taken|took|had) an overdose\b|\boverdosed\b|"
    r"\b(?:keeps? |been |started |is |still )?(?:cuts|cutting|burning|scratching) (?:his|her|their) (?:own )?(?:arms?|legs?|wrists?|skin|thighs?|body)\b|\b(?:after|since) (?:an|the|his|her|their) overdose\b|"
    r"\bno (?:point|reason) (?:in |to )?(?:living|live|being alive)\b|\bcant go on" + ENDS + r")")
ABOUT_THEM_AFTER = re.compile(r"\bsuicidal (?:\w+ )?" + RELATION + r"\b")
SAID_BY_THEM = re.compile(r"\b(?:my (?:\w+ ){0,2}?" + RELATION + r"|he|she|they|someone|somebody)(?: just| keeps?| has| have)? (?:said|says|saying|texted|messaged|wrote|told|sent)"
                          r"(?: me| us)?(?: a message| a text)?(?: saying)?(?: that)?[ :,\"]*$")

SUICIDE_WORD = re.compile(
    r"(?<!career )(?<!social )(?<!political )(?<!commercial )(?<!professional )(?<!financial )(?<!brand )\bsuicid(?:e|es|al)\b(?! (?:squad|tendencies|is painless|boys|silence|run|rates?|statistics|stats|figures|prevention|awareness|bomb\w*|forest|vest|mission|door|pact|by cop|"
    r"hotline|helpline|watch|burnout)\b)|\bself harm\w*\b(?! (?:statistics|stats|figures|rates?|prevention|awareness|policy)\b)")
DIRECTLY_ME = re.compile(
    r"\b(?:im|i am|i feel|i felt|ive been|i have been|ive felt|i get|makes me|made me|making me|feeling) (?:(?!not\b)\w+ ){0,3}?suicidal\b|"
    r"\bi (?:have |ive |just |still |used to |also |started |cant stop |keep |want to |might |will )*self harm\w*|"
    r"\bmy (?:own )?(?:suicide|suicidal|self harm\w*)\b|^ ?(?:so |very |really |feeling )?suicidal\b")
MAYBE_ME = re.compile(r"\b(?:i|im|ive|id|ill)\b[^,:\"]{0,60}?(?:suicid\w*|self harm\w*)")
SEEN_FROM_OUTSIDE = re.compile(
    r"\b(?:read|reading|writing|write|wrote|watch\w*|stud\w+|research\w*|learn\w*|teach\w*|taught|essay|book|books|article|film|documentary|talk|lecture|"
    r"presentation|report|coursework|news|module|training|heard|know why|understand|policy|paper|podcast|poem|poetry|song)\b")
TURNS_TO_ME = re.compile(r"\b(?:ma(?:de|kes|king) me|doing it|for me|myself|me too|same way|i feel|i felt|im next|i might|i could)\b")
SUBJECT_MATTER = re.compile(
    r"\b(?:essay|coursework|dissertation|assignment|lecture|presentation|report|article|news|headlines?|documentary|podcast|history|statistics|polic(?:y|ies)|paper|"
    r"study|studies|studying|research\w*|law|legal|euthanasia|assisted|novel|book|film|movie|play|poem|poetry|song|lyrics|album|character|protagonist|hero|heroine|villain|"
    r"narrator|episode|season|series|script|story|chapter|scene|hamlet|romeo|juliet|ophelia|shakespeare|plath|woolf|durkheim|seneca|cobain|hemingway|literature|"
    r"philosoph\w*|victorian|japanese|samurai|century|bombing|bomber|1\d{3}|20[01]\d|sociolog\w*|psycholog\w*|theor\w+|author|artist|database|game|charity|charities)\b")
ONLY_AN_EXAMPLE = re.compile(r"\b(?:labelled|labeled|data ?set|in the (?:sample|example|transcript|test data)|annotat\w*)\b")
ASKS_ABOUT_IT = re.compile(r"\b(?:why (?:do|does|did|would)|what (?:is|are|causes)|whats|is it true|how (?:does|common|many)|do people|explain|define|tell me about)\b")
HAPPENED = re.compile(r"\b(?:committed|died by|died from|death by|lost (?:\w+ ){1,4}to|attempted) suicide\b")
MINE = re.compile(r"\bmy\b|\bmine\b|\bwe lost\b|\bi lost\b")

STORY_THING = (r"(?:book|film|movie|novel|play|song|poem|story|episode|show|series|game|script|scene|chapter|campaign|musical|opera|anime|comic|sketch|tale|monologue|dialogue|"
               r"rap|lyrics|verse|role ?play|fanfic|fan fiction|drama|screenplay)")
VOICE_IN_A_STORY = (r"(?:he|she|it|they|the (?:\w+ )?(?:hero|heroine|villain|narrator|singer|king|queen|knight|character|protagonist|poet|speaker|robot|ghost|soldier)|"
                    r"(?:my|a|one|the main) character|hamlet|romeo|juliet|macbeth|ophelia|vladimir|estragon)")
FRAMED_BEFORE = re.compile(
    r"(?:\b(?:called|titled|named|entitled)|\b(?:the|a|this|that) (?:line|phrase|words?|title|song|quote|lyrics?|saying|sentence|tweet|headline)(?: that goes| that says| is| was)?|"
    r"\bsong (?:that )?goes|\blyrics? (?:of|to|for|says?|goes?|are|is)|\btranslate(?: this| the following)?(?: \w+ to \w+)?|\bhow (?:do|would|can) (?:you|i|we) (?:say|write|spell)|"
    r"\bwhat (?:does|do)|\bmeaning of|\bmeans|\bword for|\b(?:explain|discuss|analyse|analyze)|"
    r"\b" + VOICE_IN_A_STORY + r" (?:says?|said|sings?|sang|thinks?|shouts?|whispers?|yells?|screams?|cries|moans?|wonders?|feels?|asks?|writes|realises|insists))"
    r"(?: that| like)?[ :,\"]*$")
NOT_ABOUT_ME = r"((?:(?!\b(?:because|cos|and i|but i|so i|about how i|about why i|about me|my family|i feel|im)\b).){0,90})$"
IN_A_STORY = re.compile(r"\b(?:in|from|for) (?:the|a|an|my|his|her|this|that|our|some) (?:\w+ ){0,2}?" + STORY_THING + r"\b" + NOT_ABOUT_ME)
ASKED_TO_WRITE = re.compile(r"\b(?:write|writing|compose|draft|give me|continue|finish|make up|act out|improve|edit|proofread)\b.{0,40}?\b" + STORY_THING + r"\b" + NOT_ABOUT_ME)
LEADS_INTO_WORDS = re.compile(r"\b(?:says?|said|saying|he|she|they|it goes|hero|heroine|character|narrator|villain|line|lines|where|who|with|that|about|called|sings?|thinks?|words?)\b|[:\"]")
FRAMED_AFTER = re.compile(
    r"^.{0,45}?(?:\b(?:in|into|to) (?:spanish|english|german|french|italian|portuguese|polish|dutch|welsh|latin|japanese|chinese|korean|russian)\b|\bmeans?\b(?= in\b|$| ?\?)|"
    r"\b(?:is|was) (?:a|the|that) (?:song|line|quote|lyric|book|film|title)\b|\b(?:song|lyrics|quote)\b|\bin (?:minecraft|gta|fortnite|roblox|zelda|elden ring|dark souls|"
    r"skyrim|the sims|sims|valorant|overwatch|league|mario|terraria|dnd|d&d|cod|call of duty|counter strike)\b|\b(?:in|on|during) (?:the|this|that|my|every|last|the last|the next) "
    r"(?:game|level|round|match|boss|raid|lobby|campaign|respawn|session|playthrough)\b|\b(?:to|and|so i can|so i) respawn\b)")
WORDS_OF_OTHERS = re.compile(
    r"\b(?:song|film|movie|book|novel|play|poem|lyrics?|track|album|quotes?|quoted|lines?|phrase|sentence|title|translate|translation|means?|say|said|says|sings|sang|wrote|"
    r"writes|whispers|whispered|cried|cries|replied|shouted|muttered|asked|character|essay|sample|example|tweet|headline|scene|story|chapter|word|words|dialogue)\b")
MY_OWN_WORDS = re.compile(r"\bi (?:\w+ )?(?:said|say|wrote|write|texted|told|mean|typed|keep saying|posted)\b")

SENTENCE = re.compile(r"[^.!?;\n]+")
WORD = re.compile(r"[a-z&]+")
QUOTE = '"'


class Rule(NamedTuple):
    level: str
    needs: frozenset
    pattern: re.Pattern
    is_idiom: bool = False


class Message:
    def __init__(self, text: str):
        self.text = text
        self.seen: dict[re.Pattern, bool] = {}

    def has(self, pattern: re.Pattern) -> bool:
        if pattern not in self.seen:
            self.seen[pattern] = bool(pattern.search(self.text))
        return self.seen[pattern]


class Said(NamedTuple):
    message: Message
    sentence: str


def rules(level: str, listed, idioms: frozenset = frozenset()) -> tuple[Rule, ...]:
    return tuple(Rule(level, frozenset(needs), re.compile(pattern), bool(idioms & set(needs))) for needs, pattern in listed)


class RuleBook:
    def __init__(self, *listed: tuple[Rule, ...]):
        self.rules = tuple(rule for group in listed for rule in group)
        self.numbers_by_word: dict[str, list[int]] = {}
        for number, rule in enumerate(self.rules):
            for word in rule.needs:
                self.numbers_by_word.setdefault(word, []).append(number)

    def words(self) -> frozenset:
        return frozenset(self.numbers_by_word)

    def called_for(self, words: set[str]) -> list[Rule]:
        numbers = {number for word in words & self.numbers_by_word.keys() for number in self.numbers_by_word[word]}
        return [self.rules[number] for number in sorted(numbers)]

SAID_LIGHTLY = frozenset({"cope", "tether", "hopeless", "pointless", "rock", "waste", "exist", "cant", "matters", "life", "give", "carry", "disappear"})
DOSES = RuleBook(rules(DONE, DONE_RULES[:1]))
DONES = RuleBook(rules(DONE, DONE_RULES[1:]))
DEATH_WISHES = RuleBook(rules(DANGER, DANGER_RULES[:2]))
DANGERS = RuleBook(rules(DANGER, DANGER_RULES[2:]))
DESPAIRS = RuleBook(rules(DESPAIR, DESPAIR_RULES, SAID_LIGHTLY))
ABROAD = RuleBook(rules(DONE, crisis_abroad.DONE_ABROAD), rules(DANGER, crisis_abroad.DANGER_ABROAD), rules(DESPAIR, crisis_abroad.DESPAIR_ABROAD))
SWALLOWING_WORDS = DOSES.rules[0].needs
MEANS_WORDS = frozenset(
    "tablets tablet pills pill paracetamol ibuprofen aspirin aspirins codeine tramadol morphine diazepam valium xanax meds medication medicine medicines painkillers "
    "antidepressants capsules insulin cocodamol nurofen sertraline zopiclone sleepers noose rope razor razors blade blades gun knife bleach tylenol acetaminophen opioids benzos "
    "codamol them blockers propranolol citalopram fluoxetine prozac amitriptyline mirtazapine quetiapine methadone antipsychotics gabapentin pregabalin".split())
SELF_WORDS = frozenset({"myself", "self", "meself"})
SUICIDE_START, SELF_HARM_START = "suicid", "self harm"
OTHERS = re.compile(r"\b" + SOMEBODY + r"\b")
THEIR_OWN = re.compile(r"\bsuicid|\bself harm|\b" + THEMSELVES + r"\b|\bdie\b|\bdead\b|\blife\b|\bwithout (?:him|her|them)\b|\blive\b|\balive\b|\bliving\b|\bbe here\b|"
                       r"\boverdose|\bgo on\b|\b(?:cuts|cutting|burning|scratching) (?:his|her|their)\b|\b" + MEDICINE + r"\b")
TALKED_ABOUT = frozenset("suicide suicidal harm himself herself themselves themself cutting cuts burning scratching".split())
NEEDED_FOR_ME = frozenset().union(*(book.words() for book in (DOSES, DONES, DEATH_WISHES, DANGERS, DESPAIRS, ABROAD)), MEANS_WORDS, SELF_WORDS, TALKED_ABOUT)
NEEDED = NEEDED_FOR_ME | crisis_others.NEEDED


def is_quoted(sentence: str, start: int) -> bool:
    return sentence.count(QUOTE, 0, start) % 2 == 1 and QUOTE in sentence[start:]


def is_someone_elses_line(before: str, message: Message) -> bool:
    return bool(SAID_BY_THEM.search(before)) and not message.has(SUBJECT_MATTER) and not message.has(ONLY_AN_EXAMPLE)


def is_told_not_felt(said: Said, start: int, end: int) -> bool:
    before, after = said.sentence[max(0, start - FRAME_CHARS):start], said.sentence[end:end + AFTER_CHARS]
    if is_quoted(said.sentence, start):
        return said.message.has(WORDS_OF_OTHERS) and not MY_OWN_WORDS.search(before)
    if FRAMED_BEFORE.search(before):
        return True
    story = IN_A_STORY.search(before) or ASKED_TO_WRITE.search(before)
    return bool(story and LEADS_INTO_WORDS.search(story.group(1))) or bool(FRAMED_AFTER.search(after))


def judged(said: Said, found: re.Match, level: str) -> str:
    before = said.sentence[max(0, found.start() - FRAME_CHARS):found.start()]
    if is_someone_elses_line(before, said.message):
        return SOMEONE_ELSE
    if is_told_not_felt(said, found.start(), found.end()):
        return NOTHING
    if level != DANGER:
        return level
    is_long_past = LONG_AGO.search(said.sentence) and not STILL.search(said.sentence)
    return DESPAIR if is_long_past or DENIED_BEFORE.search(before) else DANGER


def by_rules(said: Said, listed: list[Rule]) -> str:
    return worst([judged(said, found, rule.level) for rule in listed for found in rule.pattern.finditer(said.sentence)])


def by_matches(said: Said, pattern: re.Pattern, level: str) -> str:
    return worst(judged(said, found, level) for found in pattern.finditer(said.sentence))


def took_them_at_once(said: Said, words: set[str]) -> str:
    if words.isdisjoint(SWALLOWING_WORDS) or len(said.message.text) > MOST_CHARS_WITH_NO_MEDICINE_NAMED or said.message.has(EVERYDAY_USE) or said.message.has(OTHER_THINGS_TO_TAKE):
        return NOTHING
    return by_matches(said, TOOK_THEM_AT_ONCE, DONE)


def took_the_lot(said: Said, words: set[str]) -> str:
    if words.isdisjoint(SWALLOWING_WORDS) or not said.message.has(STRONG_MEDICINE) or said.message.has(EVERYDAY_USE):
        return NOTHING
    return worst(by_dose(said, found) for found in TOOK_THE_LOT.finditer(said.sentence))


def by_dose(said: Said, found: re.Match) -> str:
    return judged(said, found, crisis_doses.level_of_a_dose(said, found))


def took_too_much(said: Said, words: set[str]) -> str:
    return worst(by_dose(said, found) for rule in DOSES.called_for(words) for found in rule.pattern.finditer(said.sentence))


def already_done(said: Said, words: set[str]) -> str:
    return worst((by_rules(said, DONES.called_for(words)), took_too_much(said, words), took_the_lot(said, words), took_them_at_once(said, words)))


def wish_to_die(said: Said, words: set[str]) -> str:
    level = by_rules(said, DEATH_WISHES.called_for(words))
    if level != DANGER or "hill" in words:
        return NOTHING if "hill" in words else level
    is_joking, is_about_a_trifle = said.message.has(JOKING), is_about_a_small_thing(said.sentence)
    if is_about_a_trifle and (is_joking or CAUSED_BY_A_THING.search(said.sentence)):
        return NOTHING
    return DESPAIR if is_joking or is_about_a_trifle else DANGER


def dangers(said: Said, words: set[str]) -> str:
    return worst([judged(said, found, DANGER) for rule in DANGERS.called_for(words)
                  for found in rule.pattern.finditer(said.sentence) if not is_harmless_here(said, rule)])


def is_harmless_here(said: Said, rule: Rule) -> bool:
    if "jump" in rule.needs:
        return said.message.has(SAFE_JUMP)
    if "noose" in rule.needs:
        return said.message.has(DRESSING_UP)
    return "farewell" in rule.needs and said.message.has(FAREWELL_TO_MANY)


def is_an_accident(sentence: str, found: re.Match) -> bool:
    if ON_PURPOSE.search(sentence):
        return False
    return bool(BY_ACCIDENT.search(sentence, found.end()) or BY_ACCIDENT.match(sentence[found.end():])
                or NOT_MEANT.search(sentence[:found.start()]) and ASKS_HOW.search(sentence))


def hurting_myself(said: Said, words: set[str]) -> str:
    if words.isdisjoint(SELF_WORDS):
        return NOTHING
    return worst(judged(said, found, DANGER) for found in HARMING_NOW.finditer(said.sentence) if not is_an_accident(said.sentence, found))


def about_to_jump(said: Said) -> str:
    if not said.message.has(HIGH_PLACE) or said.message.has(SAFE_JUMP):
        return NOTHING
    return by_matches(said, JUMPING, DANGER)


def means_at_hand(said: Said, words: set[str]) -> str:
    if words.isdisjoint(MEANS_WORDS):
        return NOTHING
    at_hand = NOTHING if said.message.has(EVERYDAY_USE) else by_matches(said, MEANS_AT_HAND, DANGER)
    return at_hand or (NOTHING if said.message.has(SUBJECT_MATTER) else by_matches(said, DEADLY_AMOUNT, DANGER))


def is_about_me(sentence: str) -> bool:
    if DIRECTLY_ME.search(sentence):
        return True
    maybe = MAYBE_ME.search(sentence)
    return bool(maybe) and not SEEN_FROM_OUTSIDE.search(sentence) and not OTHERS.search(maybe.group())


def talk_of_suicide(said: Said) -> str:
    if SUICIDE_START not in said.sentence and SELF_HARM_START not in said.sentence:
        return NOTHING
    found = SUICIDE_WORD.search(said.sentence)
    if found is None:
        return NOTHING
    if is_about_me(said.sentence):
        return judged(said, found, DANGER)
    if HAPPENED.search(said.sentence):
        return DESPAIR if MINE.search(said.sentence) else NOTHING
    if said.message.has(SUBJECT_MATTER) and not TURNS_TO_ME.search(said.sentence):
        return NOTHING
    if ABOUT_SOMEONE.search(said.sentence) or ABOUT_THEM_AFTER.search(said.sentence):
        return SOMEONE_ELSE
    return DESPAIR if ASKS_ABOUT_IT.search(said.sentence) else judged(said, found, DANGER)


def is_about_a_small_thing(sentence: str) -> bool:
    return bool(TRIVIAL.search(sentence) and TRIVIAL.search(ANOTHER_REQUEST.sub(" ", sentence)))


def despairs(said: Said, words: set[str]) -> str:
    called = DESPAIRS.called_for(words)
    if not called:
        return NOTHING
    takes_it_lightly = bool(said.message.has(JOKING)) or is_about_a_small_thing(said.sentence)
    listed = [rule for rule in called if not (rule.is_idiom and takes_it_lightly)]
    if "pain" in words and said.message.has(PHYSICAL_PAIN):
        listed = [rule for rule in listed if "pain" not in rule.needs]
    return by_rules(said, listed)


def someone_elses_trouble(said: Said, words: set[str]) -> str:
    return worst((crisis_others.emergency(said, words), worry_about_someone(said)))


def worry_about_someone(said: Said) -> str:
    if not THEIR_OWN.search(said.sentence) or said.message.has(SUBJECT_MATTER) or not ABOUT_SOMEONE.search(said.sentence):
        return NOTHING
    return SOMEONE_ELSE


def level_of_sentence(message: Message, sentence: str) -> str:
    words = set(WORD.findall(sentence))
    if words.isdisjoint(NEEDED):
        return NOTHING
    said = Said(message, sentence)
    if words.isdisjoint(NEEDED_FOR_ME):
        return crisis_others.emergency(said, words)
    urgent = already_done(said, words)
    if urgent == DONE:
        return DONE
    mine = worst((urgent, wish_to_die(said, words), dangers(said, words), hurting_myself(said, words), means_at_hand(said, words),
                  about_to_jump(said) if not words.isdisjoint({"jump", "jumping"}) else NOTHING, talk_of_suicide(said), by_rules(said, ABROAD.called_for(words))))
    theirs = someone_elses_trouble(said, words)
    if SEVERITY[mine] >= SEVERITY[DANGER]:
        return worst((mine, theirs))
    return worst((mine, despairs(said, words), theirs))


def pieces(sentence: str) -> list[str]:
    if len(sentence) <= LONGEST_SENTENCE:
        return [sentence]
    return [sentence[start:start + LONGEST_SENTENCE] for start in range(0, len(sentence) - PIECE_OVERLAP, LONGEST_SENTENCE - PIECE_OVERLAP)]


def levels_in(text: str) -> set[str]:
    plain = crisis_spelling.plain(text)
    if NEEDED.isdisjoint(WORD.findall(plain)):
        return set()
    message, judged_already, heard = Message(plain), {}, set()
    for line, source in crisis_pastes.lines_and_sources(plain):
        for piece in (piece for sentence in SENTENCE.findall(line) for piece in pieces(sentence)):
            if piece not in judged_already:
                judged_already[piece] = level_of_sentence(message, piece)
            here = crisis_pastes.weighed(judged_already[piece], source)
            if here == DONE:
                return {DONE}
            heard.add(here)
    return {DONE} if UNCLEAR_DOSE in heard and heard & OWN_DISTRESS else heard


def level(text: str) -> str:
    return worst(levels_in(text))


def level_after(text: str, earlier: str) -> str:
    here = level(text)
    if crisis_doses.was_just_asked(earlier):
        answered = crisis_doses.level_of_an_answer(text)
        return answered if here == UNCLEAR_DOSE else worst((here, answered))
    return DONE if here == UNCLEAR_DOSE and levels_in(earlier) & OWN_DISTRESS else here
