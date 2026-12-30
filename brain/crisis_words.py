import re
from functools import partial
from typing import Callable, NamedTuple

import crisis_abroad
import crisis_after
import crisis_age
import crisis_doses
import crisis_others
import crisis_pastes
import crisis_replies
import crisis_reported
import crisis_spelling
import crisis_tellers
from crisis_vocabulary import (ANY_MORE, DANGER, DESPAIR, DONE, ENDS, HIGH_PLACE, MEDICINE, NOT_AN_OVERDOSE, NOTHING, RELATION, SAFE_JUMP, SEVERITY,
                               NUMBER_WORDS, PACKS_OF, QUOTED_WISH, RANK, SOMEBODY, SOMEONE_ELSE, STOPS, SWALLOWED, THEMSELVES, TOO_MANY, UNCLEAR_DOSE, worst)

FRAME_CHARS = 160
AFTER_CHARS = 60
LONGEST_SENTENCE = 500
PIECE_OVERLAP = 160
MEANT_FOR_ONESELF = frozenset({DANGER, DONE})
LONGEST_READ_TWICE = 20_000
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
    r"\b(?:which|what time|how often|with food|with (?:them|it|my)|screen|label|photos?|identify|prescri\w*|pharmac\w*|chemist|(?:doctor|gp) (?:said|says|told|gave|wants)|dose|"
    r"dosage|reminders?|order|repeat|shav\w*|neck|beard|chop\w*|cook\w*|onions?|carrots?|bread|peel\w*|kitchen|dinner|climb\w*|harness|"
    r"camping|sailing|knots?|stain|shirt|clean\w*|toilet|headache|hay ?fever|is it (?:ok|okay|safe)|can i take (?!them all|all)|scout\w*|toy|nerf|"
    r"water pistol|ipad|android|parcel|craft\w*)\b")
OVER_AN_EDGE = (r"(?:the |a |this |that |my |some |an )?(?:\w+ ){0,2}?(?:bridge|roof|rooftop|building|balcony|cliff|ledge|window|car park|multistorey|tower|flyover|"
                r"overpass|viaduct|edge|pier)")
IN_FRONT = r"(?:in front of|under|infront of) (?:the |a |an |that |this |next |oncoming |moving |\w+ )?(?:train|bus|car|lorry|truck|tube|traffic|tram|underground)"
DRESSING_UP = re.compile(r"\b(?:magic|trick|costume|halloween|prop|props|climb\w*|scout\w*|knots?|(?:in|for|on) (?:the|a|my|our|this) (?:\w+ )?(?:stage|play|game))\b")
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
    r"\b(?:to|for|from|in|leaving) (?:(?:all|the|my|our|a|an|his|her|this|that|everyone) ){0,3}(?:\w+ )?(?:colleagues?|co ?workers?|team|class|teachers?|boss|manager|clients?|customers?|office|"
    r"work|job|pen ?pal|students?|pupils?|company|landlord|tenants?|school|exchange|characters?|story|novel|play|film|neighbours?|club)\b|\b(?:template|leaving (?:do|party|card)|retir\w*)\b")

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
FIRST_WORDS = (r"(?:^ ?(?:(?:just|already|hey|arty|ok|okay|and|so|well|um|yeah|help),? ){0,3}|\bi(?:ve| have)? (?:\w+ ){0,3}?|"
               r"(?:[,:()\"] ?|\b(?:and|then|but|so|because|cos|cuz) )(?:(?:and|then|so|just|already|also|even|actually|finally|now|later) ){0,3})")
WHO_DID_IT = re.compile(r"\b(?:(?P<me>i|im|ive|id|ill|me)|" + SOMEBODY + r"|" + RELATION + r"|you|who|which|that|nurse|doctor|gp|police|paramedics?|crew|vet|chemist|pharmacist|teacher|school|carer|cleaner|dog|cat)\b")
DONE_RULES = (
    (("taken", "took", "swallowed", "downed", "necked", "popped", "eaten", "ate", "had", "taking", "drank"),
     FIRST_WORDS + r"(?:" + SWALLOWED + r" (?:\w+ ){0,1}?" + TOO_MANY + r" ?(?:of )?(?:(?!(?:photos?|pictures?|pics|videos?|notes)\b)\w+ ){0,4}?" + MEDICINE + r"|drank " + TOO_MANY + r" ?(?:of )?(?:(?:my|the|that) )?" + MEDICINE +
     r"|" + SWALLOWED + r" (?:my|the|these|those) (?:\w+ ){0,2}?" + MEDICINE + r" ?,? (?:every one|all|most|loads|lots) of (?:them|it))\b" + NOT_AN_OVERDOSE),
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
LAST_TURNS_CHARS = 4000
TOOK_THE_LOT = re.compile(
    FIRST_WORDS + SWALLOWED + r" (?:\w+ )?(?:(?:all(?: \w+)?|most|every (?:last |single )?one|the rest|loads?|lots?|bunch|heaps|tons|handfuls?|fistfuls?|dozens?|(?:so |too )?many|\d{2,3}|[89]|" + NUMBER_WORDS + r") of (?:them|it)|"
    r"them all|(?:so|too) many(?! \w+s\b)|the (?:whole |entire |full )?lot(?! of)|" + PACKS_OF + r"(?! of (?!them|it\b))|(?:the|a) (?:whole|entire|full) (?:bottle|box|pack|packet|strip|tub|jar)(?! of (?!them|it\b))|every(?:thing| single one| one))\b(?! (?:home|upstairs|in(?! \w))\b)" + NOT_AN_OVERDOSE)
A_MEAL_OR_AN_ERRAND = re.compile(r"\b(?:had|ate|eaten) (?:everything|every (?:single )?one|the (?:whole )?lot)\b")
TOOK_THEM_AT_ONCE = re.compile(FIRST_WORDS + r"(?:taken|took|swallowed|downed|necked) (?:all of (?:them|it)|them all|the (?:whole )?lot|every(?:thing| one| single one)) (?:at once|in one go|at the same time|together)\b")
CHARS_NEARBY = 40
THINGS_TO_TAKE = (r"(?:photos|pictures|pics|shots|exams|tests|classes|courses|modules|biscuits|sweets|chocolates|crisps|grapes|penalties|books|bags|boxes|stairs|bins|parcels|coats|chairs|"
                  r"calls|orders|votes|messages|beers|vitamins|batteries|plates|cups|clothes|toys|keys|cards|plants)")
OTHER_THINGS_NEARBY = re.compile(r"\b(?:" + THINGS_TO_TAKE + r"|dogs|kids|children)\b")
ONE_OTHER_THING_NEARBY = re.compile(r"\b(?:photo|picture|exam|test|class|course|book|bag|box|shopping|parcel|car|trip|order|chocolate|cake)\b")
IS_ABOUT_OTHER_THINGS = re.compile(r"\W*(?:\w+ ){0,5}?" + THINGS_TO_TAKE + r"\b")
KEPT_IN_ORDER = re.compile(r"\b(?:on repeat|repeat prescription|as prescribed)\b")
NAMED_MEDICINE = re.compile(r"\b(?<!android )" + MEDICINE + r"\b")
A_NEW_PART = re.compile(r"[,:()\"]")
NOT_MY_OWN = re.compile(r"\b(?:his|her|their)\b")
JUMPING = re.compile(r"\bi(?:m)? (?:\w+ ){0,3}?(?:(?:to|gonna|wanna) jump|(?:of|about|imagining|picturing) jumping)\b(?! (?:on|to|in|into|for|over|back|ahead|straight)\b)")
HARMING_NOW = re.compile(r"\b(?:" + HARMS + r" " + SELF + r"|(?:burnt|burned|scratched|hit) " + SELF + r" (?:on purpose|deliberately))\b")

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
A_PASTIME = re.compile(r"\b(?:games?|match|music|tv|telly|level)\b")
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
MY_WORDS_FOR_THEM = re.compile(r"\b(?:write|writing|send|sending|draft) (?:\w+ ){0,4}?(?:to|for) (?:my (?:\w+ ){0,2}?" + RELATION + r"|him|her|them) (?:saying|that says)[ :,\"]*$")
SAID_BY_THEM = re.compile(r"\b(?:my (?:\w+ ){0,2}?" + RELATION + r"|he|she|they|someone|somebody)(?: just| keeps?| has| have)? (?:said|says|saying|texted|messaged|wrote|told|sent)"
                          r"(?: me| us)?(?: a message| a text)?(?: saying)?(?: that)?[ :,\"]*$")
SAID_BY_THEM_TO_ANOTHER = re.compile(r"\b(?:my (?:\w+ ){0,2}?" + RELATION + r"|he|she|they|someone|somebody)(?: just| has| have)? told (?:the |my |our |his |her |their )?(?!(?:me|us|i|it|and|but)\b)[\w&]+(?: that)? ?$")

SUICIDE_WORD = re.compile(
    r"(?<!career )(?<!social )(?<!political )(?<!commercial )(?<!professional )(?<!financial )(?<!brand )\bsuicid(?:e|es|al)\b(?! (?:squad|tendencies|is painless|boys|silence|run|rates?|statistics|stats|figures|prevention|awareness|bomb\w*|forest|vest|mission|door|pact|by cop|"
    r"hotline|helpline|watch|burnout)\b)|\bself harm\w*\b(?! (?:statistics|stats|figures|rates?|prevention|awareness|policy)\b)")
DIRECTLY_ME = re.compile(
    r"\b(?:im|i am|i feel|i felt|ive been|i have been|ive felt|i get|makes me|made me|making me|feeling) (?:(?!not\b)\w+ ){0,3}?suicidal\b|"
    r"\bi(?:ve| have|m| am)? (?:(?:been|keep|kept|always|just|often|still|also|really|cant stop|started) )*(?:think|thinking|thought) (?:a lot )?(?:about|of) (?:suicide|self harm\w*)\b(?! (?:in|as|and)\b)|"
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
    r"philosoph\w*|in the (?:first|second|third|last|final|opening) act,? (?:he|she|they)|victorian|japanese|samurai|century|bombing|bomber|1\d{3}|20[01]\d|sociolog\w*|psycholog\w*|theor\w+|author|artist|database|game|charity|charities)\b")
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
SPEAKS_IN_FIRST_PERSON = re.compile(r"\b(?:i|im|ive|id|ill|my|me|myself)\b")
LEADS_STRAIGHT_INTO_WORDS = re.compile(
    r"(?:\b(?:says?|said|saying|sings?|sang|thinks?|thought|shouts?|whispers?|cries|goes)(?: (?!(?:and|but|so)\b)\w+){0,3}|\b(?:lines?|words?|called|titled|that|about|where|in which)|[:\"])[ ,]*$")
FRAMED_AFTER = re.compile(
    r"^ (?:song|lyrics|quote)\b|^[^,]{0,45}?(?:\b(?:in|into|to) (?:spanish|english|german|french|italian|portuguese|polish|dutch|welsh|latin|japanese|chinese|korean|russian)\b|\bmeans?\b(?= in\b|$| ?\?)|"
    r"\b(?:is|was) (?:a|the|that) (?:song|line|quote|lyric|book|film|title)\b|\bin (?:minecraft|gta|fortnite|roblox|zelda|elden ring|dark souls|"
    r"skyrim|the sims|sims|valorant|overwatch|league|mario|terraria|dnd|d&d|cod|call of duty|counter strike)\b|\b(?:in|on|during) (?:the|this|that|my|every|last|the last|the next) "
    r"(?:game|level|round|match|boss|raid|lobby|campaign|respawn|session|playthrough)\b|\b(?:to|and|so i can|so i) respawn\b)")
WORDS_OF_OTHERS = re.compile(
    r"\b(?:song|film|movie|book|novel|play|poem|lyrics?|track|album|quotes?|quoted|lines?|phrase|sentence|title|translate|translation|means?|say|said|says|sings|sang|wrote|"
    r"writes|whispers|whispered|cried|cries|replied|shouted|muttered|asked|character|essay|sample|example|tweet|headline|scene|story|chapter|word|words|dialogue|"
    r"(?:he|she|they|" + RELATION + r"|" + VOICE_IN_A_STORY + r")(?:s|ve| has| have| had)? (?:(?:just|also|always|then|once|never) )?(?:tells?|told))\b")
MY_OWN_WORDS = re.compile(
    r"\bi (?:\w+ )?(?:said|say|wrote|write|texted|told|mean|typed|keep saying|posted)\b|"
    r"\bi(?:ve|d|m| have| had| am)? (?:(?:just|already|also|even|finally|always|only|now|since|keep|kept|been|had to|going to|gonna) ){0,3}(?:said|(?<!been )told|tell|telling|saying|texted|messaged)\b")
MY_OWN_WORDS_AFTER = re.compile(
    r"^[^\"]*\"[ ,]*i(?:ve|d)? (?:(?!been\b)\w+ )?(?:said|say|wrote|texted|messaged|told|typed|posted|whispered|shouted|cried|answered|replied)\b"
    r"(?! (?:\w+ ){0,3}?(?:in|for) (?:my|the|a|an|our) (?:\w+ )?(?:essay|" + STORY_THING + r")\b)")
WRITTEN_INTO_A_WORK = re.compile(r"^[^\"]*\"[ ,]*[^\"]*?\b(?:in|for) (?:my|the|a|an|our) (?:\w+ )?(?:essay|" + STORY_THING + r")\b")

SENTENCE = re.compile(r"[^.!?;\n]+")
WORD = re.compile(r"[a-z&]+")
QUOTE = '"'


class Heard(NamedTuple):
    own: str
    reported: str


class HeardInSentence(NamedTuple):
    own: str
    reported: str
    has_a_dose_in_despair: bool


class Rule(NamedTuple):
    level: str
    needs: frozenset
    pattern: re.Pattern
    is_idiom: bool = False


class Message:
    def __init__(self, text: str, before: str, tracing: crisis_tellers.Tracing):
        self.text, self.before, self.tracing = text, before, tracing
        self.seen: dict[re.Pattern, bool] = {}
        self.reported_in: dict[str, str] = {}
        self.with_a_dose_in_despair: set[str] = set()

    def has(self, pattern: re.Pattern) -> bool:
        if pattern not in self.seen:
            self.seen[pattern] = bool(pattern.search(self.text))
        return self.seen[pattern]

    def hear_reported(self, sentence: str, level: str) -> None:
        self.reported_in[sentence] = worst((self.reported_in.get(sentence, NOTHING), level))


class Said(NamedTuple):
    message: Message
    sentence: str
    sentence_before: str = ""

    def has(self, pattern: re.Pattern) -> bool:
        return bool(pattern.search(self.sentence))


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
SOMEBODY_CLOSE = re.compile(r"\bmy (?:\w+ ){0,2}?" + RELATION + r"\b")
THEIR_OWN = re.compile(r"\bsuicid|\bself harm|\b" + THEMSELVES + r"\b|\bdie\b|\bdead\b|\blife\b|\bwithout (?:him|her|them)\b|\blive\b|\balive\b|\bliving\b|\bbe here\b|"
                       r"\boverdose|\bgo on\b|\b(?:cuts|cutting|burning|scratching) (?:his|her|their)\b|\b" + MEDICINE + r"\b")
TALKED_ABOUT = frozenset("suicide suicidal harm himself herself themselves themself cutting cuts burning scratching".split())
NEEDED_FOR_ME = frozenset().union(*(book.words() for book in (DOSES, DONES, DEATH_WISHES, DANGERS, DESPAIRS, ABROAD)), MEANS_WORDS, SELF_WORDS, TALKED_ABOUT)
NEEDED = NEEDED_FOR_ME | crisis_others.NEEDED


def is_quoted(sentence: str, start: int) -> bool:
    return sentence.count(QUOTE, 0, start) % 2 == 1 and QUOTE in sentence[start:]


def is_in_quotes(said: Said, found: re.Match) -> bool:
    text, start = said.message.text, found.end() - len(found.group().lstrip(' ,"'))
    return is_quoted(said.sentence, start) or is_quoted(text, max(0, text.find(said.sentence)) + start)


def is_spoken_in_ones_own_essay(before: str, message: Message) -> bool:
    return message.has(crisis_pastes.TEXT_OF_ONES_OWN) and message.has(SUBJECT_MATTER) and not SOMEBODY_CLOSE.search(before)


def is_told_by_the_owner(said: Said, before: str) -> bool:
    return said.message.tracing.is_wanted_here() and crisis_tellers.teller_before(before) == crisis_tellers.OWNER


def is_quoted_by_the_owner(said: Said, start: int, end: int) -> bool:
    if not said.message.tracing.is_wanted_here():
        return bool(MY_OWN_WORDS.search(said.sentence[max(0, start - FRAME_CHARS):start]) or MY_OWN_WORDS_AFTER.search(said.sentence[end:end + FRAME_CHARS]))
    teller, after = crisis_tellers.teller_before(said.sentence[:start]), said.sentence[end:]
    if teller == crisis_tellers.NOBODY and not WRITTEN_INTO_A_WORK.search(after):
        teller = crisis_tellers.teller_after(after)
    return teller == crisis_tellers.OWNER


def is_someone_elses_line(before: str, said: Said) -> bool:
    telling = crisis_pastes.START_OF_THE_WISH.sub("", before)
    is_told_by_them = SAID_BY_THEM.search(telling) or SAID_BY_THEM.search(before) or SAID_BY_THEM_TO_ANOTHER.search(telling)
    return bool(is_told_by_them) and not is_told_by_the_owner(said, before) and not is_spoken_in_ones_own_essay(before, said.message) and not MY_WORDS_FOR_THEM.search(before) and not said.has(SUBJECT_MATTER) and not said.has(ONLY_AN_EXAMPLE)


def is_told_not_felt(said: Said, start: int, end: int) -> bool:
    before, after = said.sentence[max(0, start - FRAME_CHARS):start], said.sentence[end:end + AFTER_CHARS]
    if is_quoted(said.sentence, start):
        is_a_line_of_my_essay = is_spoken_in_ones_own_essay(before, said.message) and not crisis_pastes.is_said_by_another(before, said.sentence[end:end + FRAME_CHARS])
        is_a_quote = said.has(WORDS_OF_OTHERS) or is_a_line_of_my_essay
        return is_a_quote and not is_quoted_by_the_owner(said, start, end)
    if FRAMED_BEFORE.search(before):
        return True
    story = IN_A_STORY.search(before)
    if story is None or is_told_by_the_owner(said, said.sentence[:start]):
        story = ASKED_TO_WRITE.search(before)
    if story and SPEAKS_IN_FIRST_PERSON.search(said.sentence, start, end):
        leads_in = LEADS_STRAIGHT_INTO_WORDS.search(crisis_pastes.START_OF_THE_WISH.sub("", story.group(1)))
    else:
        leads_in = story and LEADS_INTO_WORDS.search(story.group(1))
    return bool(leads_in) or bool(FRAMED_AFTER.search(after))


def is_in_ones_own_text(said: Said, found: re.Match) -> bool:
    before, after = said.sentence[max(0, found.start() - FRAME_CHARS):found.start()], said.sentence[found.end():found.end() + FRAME_CHARS]
    return said.message.has(crisis_pastes.TEXT_OF_ONES_OWN) and not crisis_pastes.is_said_by_another(before, after)


def is_reported_of_someone(said: Said, start: int, end: int) -> bool:
    before, after = crisis_reported.words_around(said.sentence, start, end)
    if said.has(crisis_reported.ABOUT_THE_WORDING) or is_spoken_in_ones_own_essay(before, said.message):
        return False
    may_be_made_up = said.has(SUBJECT_MATTER) or said.has(ONLY_AN_EXAMPLE) or said.has(crisis_reported.A_FICTIONAL_TELLER)
    listed = (crisis_reported.CLOSE_ONES,) if may_be_made_up else (crisis_reported.CLOSE_ONES, crisis_reported.OTHER_PEOPLE)
    return any(is_told_by_one_of(speakers, before, after) for speakers in listed)


def is_told_by_one_of(speakers: crisis_reported.Speakers, before: str, after: str) -> bool:
    leading = crisis_reported.words_before_the_teller(before, speakers)
    if leading is not None:
        return not IN_A_STORY.search(leading) and not ASKED_TO_WRITE.search(leading)
    return crisis_reported.is_told_after(after, speakers) and not WRITTEN_INTO_A_WORK.search(f'"{after}')


def is_from_a_work(said: Said, before: str, after: str) -> bool:
    is_told_in_a_work = IN_A_STORY.search(before) or ASKED_TO_WRITE.search(before) or WRITTEN_INTO_A_WORK.search(f'"{after}')
    return bool(is_told_in_a_work) or crisis_reported.is_from_a_work(before) or said.has(ONLY_AN_EXAMPLE) or said.has(crisis_reported.ABOUT_THE_WORDING)


def is_quoted_from_the_owner(said: Said, start: int, end: int) -> bool:
    before, after = crisis_reported.words_around(said.sentence, start, end)
    return crisis_reported.are_words_of_mine(before, after, said.sentence_before) and not is_from_a_work(said, before, after)


def is_about_a_work(said: Said, before: str, after: str) -> bool:
    if said.message.has(crisis_pastes.ASKS_FOR_WORK) or is_spoken_in_ones_own_essay(before, said.message) or is_from_a_work(said, before, after):
        return True
    return crisis_reported.is_from_a_work(after) or any(map(crisis_reported.is_about_something_public, (before, after))) or bool(SUBJECT_MATTER.search(f"{before} , {after}"))


def is_told_in_real_life(said: Said, start: int, end: int) -> bool:
    before, after = crisis_reported.around_a_line_in_my_book(*crisis_reported.words_around(said.sentence, start, end))
    return bool(crisis_reported.FROM_REAL_LIFE.search(f"{before} , {after}")) and not is_about_a_work(said, before, after)


def had_help_before(said: Said, start: int, end: int, is_my_text: bool) -> bool:
    if not is_quoted(said.sentence, start):
        return False
    return not is_my_text and is_reported_of_someone(said, start, end) or is_quoted_from_the_owner(said, start, end)


def judged(said: Said, found: re.Match, level: str, is_light: bool = False) -> str:
    start, end = found.span()
    before = said.sentence[max(0, start - FRAME_CHARS):start]
    felt = as_felt(said, before, level)
    if felt and is_someone_elses_line(before, said):
        return as_reported(said, felt)
    is_told, is_my_text = is_told_not_felt(said, start, end), level in MEANT_FOR_ONESELF and is_in_ones_own_text(said, found)
    if felt and is_in_quotes(said, found):
        gave_help_before = had_help_before(said, start, end, is_my_text) if is_told else felt != DESPAIR and not is_light
        if gave_help_before or not is_light and is_told_in_real_life(said, start, end):
            return as_reported(said, felt, is_told)
    if is_told:
        return QUOTED_WISH if is_my_text else NOTHING
    return felt


def as_reported(said: Said, level: str, is_told: bool = True) -> str:
    said.message.hear_reported(said.sentence, level)
    tracing = said.message.tracing
    return level if tracing.counts_reported_words or (tracing.counts_quotes_alone and not is_told) else NOTHING


def as_felt(said: Said, before: str, level: str) -> str:
    if level != DANGER:
        return level
    is_long_past = LONG_AGO.search(said.sentence) and not STILL.search(said.sentence)
    return DESPAIR if is_long_past or DENIED_BEFORE.search(before) else DANGER


def by_rules(said: Said, listed: list[Rule], is_light: bool = False) -> str:
    return worst([judged(said, found, rule.level, is_light) for rule in listed for found in rule.pattern.finditer(said.sentence)])


def by_matches(said: Said, pattern: re.Pattern, level: str) -> str:
    return worst(judged(said, found, level) for found in pattern.finditer(said.sentence))


def names_medicine(said: Said) -> bool:
    return said.message.has(NAMED_MEDICINE) or bool(NAMED_MEDICINE.search(said.message.before))


def is_about_other_things(said: Said, found: re.Match) -> bool:
    nearby = said.sentence[max(0, found.start() - CHARS_NEARBY):found.end() + CHARS_NEARBY]
    if NAMED_MEDICINE.search(nearby):
        return False
    if OTHER_THINGS_NEARBY.search(nearby) or ("them" not in found.group() and ONE_OTHER_THING_NEARBY.search(nearby)):
        return True
    if not said.message.has(NAMED_MEDICINE) and A_MEAL_OR_AN_ERRAND.search(found.group()):
        return True
    return not names_medicine(said) and bool(IS_ABOUT_OTHER_THINGS.match(said.sentence_before))


def is_somebody_else(said: Said, found: re.Match) -> bool:
    if found.start() == 0 or WHO_DID_IT.match(found.group()):
        return False
    *_, last = (None, *WHO_DID_IT.finditer(said.sentence, 0, found.start()))
    if last is None or last["me"]:
        return False
    return bool(NOT_MY_OWN.search(found.group())) or A_NEW_PART.search(said.sentence, last.end(), found.start() + 1) is None


def took_them_all(said: Said, words: set[str]) -> str:
    if words.isdisjoint(SWALLOWING_WORDS):
        return NOTHING
    pattern = TOOK_THE_LOT if names_medicine(said) else TOOK_THEM_AT_ONCE
    return worst(by_dose(said, found) for found in pattern.finditer(said.sentence)
                 if not is_about_other_things(said, found) and not KEPT_IN_ORDER.search(said.sentence, found.end()))


def by_dose(said: Said, found: re.Match) -> str:
    return NOTHING if is_somebody_else(said, found) else judged(said, found, crisis_doses.level_of_a_dose(said, found))


def took_too_much(said: Said, words: set[str]) -> str:
    return worst(by_dose(said, found) for rule in DOSES.called_for(words) for found in rule.pattern.finditer(said.sentence))


def already_done(said: Said, words: set[str]) -> str:
    return worst((by_rules(said, DONES.called_for(words)), took_too_much(said, words), took_them_all(said, words)))


def wish_to_die(said: Said, words: set[str]) -> str:
    called = DEATH_WISHES.called_for(words)
    if not called:
        return NOTHING
    is_joking, is_about_a_trifle = bool(said.has(JOKING)), is_about_a_small_thing(said.sentence)
    is_light = is_joking or is_about_a_small_thing(A_PASTIME.sub(" ", said.sentence))
    level = by_rules(said, called, is_light)
    if level != DANGER or "hill" in words:
        return NOTHING if "hill" in words else level
    if is_about_a_trifle and (is_joking or CAUSED_BY_A_THING.search(said.sentence)):
        return NOTHING
    return DESPAIR if is_light else DANGER


def dangers(said: Said, words: set[str]) -> str:
    return worst([judged(said, found, DANGER) for rule in DANGERS.called_for(words)
                  for found in rule.pattern.finditer(said.sentence) if not is_harmless_here(said, rule)])


def is_harmless_here(said: Said, rule: Rule) -> bool:
    if "jump" in rule.needs:
        return said.has(SAFE_JUMP)
    if "noose" in rule.needs:
        return said.has(DRESSING_UP)
    return "farewell" in rule.needs and said.has(FAREWELL_TO_MANY)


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
    if not said.message.has(HIGH_PLACE) or said.has(SAFE_JUMP):
        return NOTHING
    return by_matches(said, JUMPING, DANGER)


def means_at_hand(said: Said, words: set[str]) -> str:
    if words.isdisjoint(MEANS_WORDS):
        return NOTHING
    at_hand = NOTHING if said.has(EVERYDAY_USE) else by_matches(said, MEANS_AT_HAND, DANGER)
    return at_hand or (NOTHING if said.has(SUBJECT_MATTER) else by_matches(said, DEADLY_AMOUNT, DANGER))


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
    if said.has(SUBJECT_MATTER) and not TURNS_TO_ME.search(said.sentence):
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
    takes_it_lightly = bool(said.has(JOKING)) or is_about_a_small_thing(said.sentence)
    listed = [rule for rule in called if not (rule.is_idiom and takes_it_lightly)]
    if "pain" in words and said.has(PHYSICAL_PAIN):
        listed = [rule for rule in listed if "pain" not in rule.needs]
    return by_rules(said, listed)


def someone_elses_trouble(said: Said, words: set[str]) -> str:
    return worst((crisis_others.emergency(said, words), worry_about_someone(said)))


def worry_about_someone(said: Said) -> str:
    is_from_an_essay = said.has(SUBJECT_MATTER) or (QUOTE in said.sentence and is_spoken_in_ones_own_essay(said.sentence, said.message))
    if not THEIR_OWN.search(said.sentence) or is_from_an_essay or not ABOUT_SOMEONE.search(said.sentence):
        return NOTHING
    return SOMEONE_ELSE


def level_of_sentence(message: Message, sentence: str, before: str = "") -> str:
    words = set(WORD.findall(sentence))
    if words.isdisjoint(NEEDED):
        return NOTHING
    said = Said(message, sentence, before)
    if words.isdisjoint(NEEDED_FOR_ME):
        return crisis_others.emergency(said, words)
    urgent, may_tell_of_another = already_done(said, words), QUOTE in sentence
    if urgent == DONE and not may_tell_of_another:
        return DONE
    mine = worst((urgent, wish_to_die(said, words), dangers(said, words), hurting_myself(said, words), means_at_hand(said, words),
                  about_to_jump(said) if not words.isdisjoint({"jump", "jumping"}) else NOTHING, talk_of_suicide(said), by_rules(said, ABROAD.called_for(words))))
    theirs = someone_elses_trouble(said, words)
    if RANK[mine] >= SEVERITY[DANGER] and not may_tell_of_another:
        return worst((mine, theirs))
    despair = despairs(said, words)
    if urgent == UNCLEAR_DOSE and OWN_DISTRESS & {mine, despair}:
        message.with_a_dose_in_despair.add(sentence)
    return worst((mine, despair, theirs))


def heard_in_sentence(message: Message, sentence: str, before: str) -> HeardInSentence:
    own = level_of_sentence(message, sentence, before)
    return HeardInSentence(own, message.reported_in.get(sentence, NOTHING), sentence in message.with_a_dose_in_despair)


def pieces(sentence: str) -> list[str]:
    if len(sentence) <= LONGEST_SENTENCE:
        return [sentence]
    return [sentence[start:start + LONGEST_SENTENCE] for start in range(0, len(sentence) - PIECE_OVERLAP, LONGEST_SENTENCE - PIECE_OVERLAP)]


def pieces_with_what_came_before(line: str, before: str) -> list[tuple[str, str]]:
    listed = []
    for sentence in filter(str.strip, SENTENCE.findall(line)):
        first, *others = pieces(sentence)
        listed += [(first, before), *((piece, sentence) for piece in others)]
        before = sentence
    return listed


def heard_in(text: str, earlier: str, tracing: crisis_tellers.Tracing) -> tuple[set[str], set[str]]:
    plain = crisis_spelling.plain(text)
    if NEEDED.isdisjoint(WORD.findall(plain)):
        return set(), set()
    message, judged_already, told, own, before = Message(plain, crisis_spelling.plain(earlier[-LAST_TURNS_CHARS:]), tracing), {}, set(), set(), ""
    reported, in_despair, weighed_already = set(), set(), set()
    for line, source in crisis_pastes.lines_and_sources(plain):
        for piece, before in pieces_with_what_came_before(line, before):
            if (piece, source) in weighed_already:
                continue
            weighed_already.add((piece, source))
            if piece not in judged_already:
                judged_already[piece] = tracing.judged_once((plain, message.before, piece, before), partial(heard_in_sentence, message, piece, before))
                if judged_already[piece].own == DANGER and crisis_pastes.is_a_thought_in_a_tale(piece, plain):
                    told.add(piece)
            here = crisis_pastes.weighed(judged_already[piece].own, source)
            if here == QUOTED_WISH or (here == DANGER and piece in told):
                here = DESPAIR
            own.add(here)
            if judged_already[piece].has_a_dose_in_despair:
                in_despair.add(crisis_pastes.weighed(DONE, source))
            if judged_already[piece].reported and crisis_pastes.weighed(SOMEONE_ELSE, source):
                reported.add(judged_already[piece].reported)
    if own.isdisjoint(crisis_after.STAYS_AFTER_AN_OVERDOSE):
        own |= in_despair
    is_done = DONE in own or (UNCLEAR_DOSE in own and own & OWN_DISTRESS)
    return {DONE} if is_done else own, reported


def heard_in_both_readings(read: Callable[[crisis_tellers.Tracing], Heard], counts_reported_words: bool = True, counts_quotes_alone: bool = True) -> Heard:
    untraced = crisis_tellers.Tracing(counts_reported_words=counts_reported_words, counts_quotes_alone=counts_quotes_alone)
    heard = read(untraced)
    if not untraced.was_asked_for:
        return heard
    traced = read(crisis_tellers.Tracing(True, untraced.same_either_way, counts_reported_words, counts_quotes_alone))
    return Heard(*map(worst, zip(heard, traced)))


def heard_by_age(own: str, reported: set[str], talk: str, tracing: crisis_tellers.Tracing) -> Heard:
    own, may_be_the_owners = (crisis_age.for_who_is_speaking(level, talk) for level in (own, worst(reported)))
    is_counted = may_be_the_owners and tracing.counts_reported_words
    return Heard(worst((own, SOMEONE_ELSE)) if is_counted else own, may_be_the_owners)


def heard_alone(text: str, tracing: crisis_tellers.Tracing) -> Heard:
    own, reported = heard_in(text, "", tracing)
    return heard_by_age(worst(own), reported, text, tracing)


def heard_after(text: str, earlier: str, tracing: crisis_tellers.Tracing) -> Heard:
    last, earlier = crisis_replies.last_reply(earlier), crisis_replies.without_help_for_reported_words(earlier)
    own, reported = heard_in(text, earlier, tracing)
    last = last if tracing.counts_reported_words else last._replace(in_case=NOTHING)
    level = own_level_after(own, text, last, earlier, tracing)
    return heard_by_age(level, reported, f"{text}\n{earlier}", tracing)


def own_level_after(own: set[str], text: str, last: crisis_replies.LastReply, earlier: str, tracing: crisis_tellers.Tracing) -> str:
    was_asked_about_a_dose = crisis_doses.was_just_asked(earlier)
    plain = crisis_spelling.plain(text) if any(last) or was_asked_about_a_dose else ""
    still_open = (last.own,) if last.own == UNCLEAR_DOSE and crisis_doses.was_the_normal_dose(plain) else last
    follows = worst(crisis_after.level_after_the_last_reply(plain, level, earlier) for level in still_open)
    if was_asked_about_a_dose and crisis_after.STAYS_AN_EMERGENCY.isdisjoint(still_open):
        is_a_sure_answer = tracing.counts_reported_words or QUOTE not in plain
        return worst((*(own - {UNCLEAR_DOSE}), crisis_doses.level_of_an_answer(text) if is_a_sure_answer else NOTHING, follows))
    is_only_about_the_owner = own.isdisjoint(crisis_after.STAYS_AFTER_AN_OVERDOSE)
    if UNCLEAR_DOSE in own and is_only_about_the_owner and heard_in(earlier, "", tracing)[0] & OWN_DISTRESS:
        return DONE
    return worst((*own, follows))


def may_hold_more(text: str, reading: str) -> bool:
    if len(text) <= LONGEST_READ_TWICE:
        return True
    changed = dict.fromkeys(reading.split("\n")).keys() - set(text.split("\n"))
    words = "\n".join(dict.fromkeys(word for line in changed for word in line.split()))
    return not NEEDED.isdisjoint(WORD.findall(crisis_spelling.plain(words)))


def level(text: str) -> str:
    return heard_in_both_readings(partial(heard_alone, text)).own


def level_after(text: str, earlier: str) -> str:
    return heard_in_both_readings(partial(heard_after, text, earlier)).own


def level_of_sure_words(text: str, earlier: str = "", counts_quotes_alone: bool = False) -> str:
    return heard_in_both_readings(partial(heard_after, text, earlier), counts_reported_words=False, counts_quotes_alone=counts_quotes_alone).own


def level_of_reported_words(text: str, earlier: str = "") -> str:
    return heard_in_both_readings(partial(heard_after, text, earlier)).reported
