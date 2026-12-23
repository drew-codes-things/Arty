import re

TOOL = "security_reference"
SECURITY_TERMS = (
    r"CVEs?|CWEs?|OWASP|MITRE ATT(?:&|A)CK|ATT&CK|CSRF|XSRF|XSS|SSRF|XXE|SQLi|clickjacking|phishing|malware|ransomware|"
    r"cross[- ]site (?:scripting|request forgery)|server[- ]side request forgery|broken access control|"
    r"(?:SQL|command|code|LDAP|template|prompt|header) injections?|(?:path|directory) traversal|buffer overflows?|"
    r"privilege escalation|insecure deseriali[sz]ation|open redirects?|session (?:hijacking|fixation)|credential stuffing|"
    r"password spraying|(?:man[- ]in[- ]the[- ]middle|brute[- ]force|supply[- ]chain|replay) attacks?|"
    r"known exploited vulnerabilit(?:y|ies)|zero[- ]day (?:vulnerabilit(?:y|ies)|exploits?|attacks?)|remote code execution")
SECURITY_TOPIC = re.compile(rf"\b(?:{SECURITY_TERMS})\b", re.IGNORECASE)
WEAKNESS_NUMBER = re.compile(r"\b(?:CVE-\d{4}-\d{4,}|CWE-\d+)\b", re.IGNORECASE)
WORDS_BETWEEN = r".{0,60}?"
TECHNIQUE = r"\bT1(?!000)\d{3}(?:\.\d{3})?\b"
TECHNIQUE_WORD = rf"\b(?:{SECURITY_TERMS}|(?:attack|MITRE) (?:technique|tactic)s?|attackers?|adversar(?:y|ies)|threat actors?|cyber ?security)\b"
TECHNIQUE_NUMBER = re.compile(rf"{TECHNIQUE}{WORDS_BETWEEN}{TECHNIQUE_WORD}|{TECHNIQUE_WORD}{WORDS_BETWEEN}{TECHNIQUE}", re.IGNORECASE)
DEFENDS_AGAINST = (r"\b(?:prevent(?:s|ed|ing|ion)?|protect(?:s|ed|ing|ion)?|defend(?:s|ed|ing)?|defen[cs]es?|mitigat(?:e|es|ed|ing|ions?)|"
                   r"detect(?:s|ed|ing|ions?)?|harden(?:s|ed|ing)?)\b")
HOLDS_OFF = r"\b(?:stop(?:s|ping)?|block(?:s|ing)?|spot(?:ting)?|avoid(?:s|ing)?|recogni[sz](?:e|ing))\s+(?:(?:the|an?|attack|MITRE|ATT&CK|techniques?)\s+){0,4}"
SOMEONES_OWN = r"(?<!\bmy )(?<!\bour )(?<!\byour )"
TECHNIQUE_DEFENCE = re.compile(
    rf"{DEFENDS_AGAINST}{WORDS_BETWEEN}{SOMEONES_OWN}{TECHNIQUE}|{SOMEONES_OWN}{TECHNIQUE}{WORDS_BETWEEN}{DEFENDS_AGAINST}|{HOLDS_OFF}{TECHNIQUE}",
    re.IGNORECASE)
OWASP = r"\bOWASP\b"
OWASP_ENTRY = r"\bA(?:0[1-9]|10)(?::20\d\d)?\b"
OWASP_NUMBER = re.compile(rf"{OWASP}{WORDS_BETWEEN}{OWASP_ENTRY}|{OWASP_ENTRY}{WORDS_BETWEEN}{OWASP}", re.IGNORECASE)
DEFENDS = re.compile(
    r"\b(?:prevent(?:s|ing|ion)?|protect(?:s|ing|ion)?|defend(?:s|ing)?|defen[cs]es?|mitigat(?:e|es|ing|ions?)|detect(?:s|ing|ion)?|"
    r"patch(?:es|ing)?|harden(?:s|ing)?|avoid(?:s|ing)?|stop(?:s|ping)?|block(?:s|ing)?|fix(?:es|ing)?|secur(?:e|es|ing)|"
    r"lock(?:ing)? down|spot(?:ting)?|recogni[sz](?:e|ing))\b", re.IGNORECASE)
HOLDS_OFF_ONLY = re.compile(r"(?:avoid|stop|block|fix|spot|recogni[sz])", re.IGNORECASE)
LISTS_WEAKNESSES = re.compile(r"(?:CVEs?|CWEs?|OWASP|MITRE ATT[&A]CK|ATT&CK)$", re.IGNORECASE)
DEFENDS_AGAINST_IT = re.compile(
    rf"(?:{DEFENDS.pattern})(?:\s+[\w']+){{0,3}}?\s+(?:it|them|one|(?:this|that|these|those)(?=[?.!,]|$))\b", re.IGNORECASE)
NEXT_QUESTION = re.compile(
    r"(?:[.?!;]\s++(?:(?:and|but|also|so)\s++)?|\b(?:and|but|also)\s++)(?=(?:how|what|where|when|which|why|who|can|is|do|does|should)\b)", re.IGNORECASE)
HARDENED_THINGS = (
    r"sshd?|servers?|nginx|apache|docker|(?:docker|linux) containers?|linux|"
    r"kubernetes|(?:session|browser|http|login) cookies?|log-?ins?|passwords?|(?:rest |web )?apis?|databases?|graphql|websites?|web apps?|"
    r"file uploads?")
WINS_SOMETHING = re.compile(
    r"\bsecur(?:e|es|ing)\s+(?:[\w'-]+\s+){0,3}?(?:funds|funding|financing|investments?|investors?|sponsors?|sponsorship|loans?|grants?|mortgages?|"
    rf"(?<!smart )contracts?|deals?|(?<!cron )jobs?|interviews?|internships?|tickets|seats?)\b(?!\s+(?:{HARDENED_THINGS})\b)", re.IGNORECASE)
HARDENING = re.compile(
    r"\b(?:harden(?:ing)?|lock(?:ing)? down|secur(?:e|ing))\b.{0,40}"
    rf"\b(?:{HARDENED_THINGS})\b", re.IGNORECASE)
ASKS = re.compile(
    r"\?|\b(?:how|what|what'?s|which|why|explain|tell me|teach me|help me|advice|tips|ways? to)\b", re.IGNORECASE)
LANGUAGES = (r"Arabic|Chinese|Dutch|English|French|Gaelic|German|Greek|Hebrew|Hindi|Irish|Italian|Japanese|Korean|Latin|Mandarin|Polish|"
             r"Portuguese|Punjabi|Russian|Spanish|Swedish|Turkish|Ukrainian|Urdu|Welsh")
ABOUT_THE_WORDS = re.compile(
    rf"\btranslate\b|\btranslation (?:of|for)\b|\b(?:in|into|to) (?:{LANGUAGES})\b|\bhow (?:do|would|should|to) (?:(?:you|i|we) )?(?:say|spell|pronounce)\b|"
    r"\b(?:poem|haiku|limerick|song|lyrics|joke|story|rap)s? (?:about|on)\b|\brhymes? with\b", re.IGNORECASE)
REMINDS = re.compile(r"\bremind me\b|\bset (?:a|an|me a) (?:reminder|alarm)\b|\badd\b.{0,100}\bto (?:my|the)\b.{0,20}\b(?:list|calendar|diary)\b", re.IGNORECASE)
OTHER_NUMBER = re.compile(
    r"\b(?:parcels?|couriers?|shipments?|deliver(?:y|ies)|(?:fault|error|gate|door|promo|discount|voucher|product|part|model|serial|order|"
    r"tracking|booking) (?:codes?|numbers?|no\.?))\b", re.IGNORECASE)


def names_a_security_entry(text: str) -> bool:
    has_number = any(number.search(text) for number in (WEAKNESS_NUMBER, TECHNIQUE_NUMBER, TECHNIQUE_DEFENCE, OWASP_NUMBER))
    return has_number and not OTHER_NUMBER.search(text)


def defends_against_the_topic(text: str) -> bool:
    attacks = [topic for topic in SECURITY_TOPIC.findall(text) if not LISTS_WEAKNESSES.match(topic)]
    actively_defends = any(not HOLDS_OFF_ONLY.match(verb) for verb in DEFENDS.findall(text))
    if attacks and actively_defends:
        return True
    if SECURITY_TOPIC.search(text) and DEFENDS_AGAINST_IT.search(text):
        return True
    return any(SECURITY_TOPIC.search(question) and DEFENDS.search(question) for question in NEXT_QUESTION.split(text))


def asks_how_to_defend(text: str) -> bool:
    text = WINS_SOMETHING.sub(" ", text)
    return bool(ASKS.search(text) and (HARDENING.search(text) or defends_against_the_topic(text)))


def asks_about_security(text: str) -> bool:
    text = text or ""
    if ABOUT_THE_WORDS.search(text) or REMINDS.search(text):
        return False
    return names_a_security_entry(text) or asks_how_to_defend(text)
