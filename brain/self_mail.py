import re
import unicodedata
from typing import NamedTuple

import passed_on
import phone
import plain_requests
import private_saves
import who_typed

from archive import message_text
from people_words import PEOPLE

OWN_APPS = phone.PHONE_CLIENTS | {"desktop", "web", "voice"} | who_typed.BOT_CLIENTS
MOST_CHARS = 1000
EMPTY_QUOTES = '""'
MAIL = r"(?:(?:test[- ]?)?(?:e[- ]?|g)?mails?|courriel|correo(?: electr[oó]nico)?)\b"
ADJECTIVES = r"(?:(?!(?:from|to|for|of|and|or|von|an|f[uü]r|und|de|du|[aà]|pour|et|para|y|about|with|by)\b)[\w'-]+ ){0,5}"
ARTICLE = r"(?:an?|another|one|(?:noch )?eine?n?|une?|otro|uno?)"
A_MAIL = rf"{ARTICLE} {ADJECTIVES}?{MAIL}"
THING = rf"(?:(?:the|an?|another|one|this|that|these|those|it|my|die|das|den|eine?n?|diese[nsr]?|es|le|la|les|une?|ce|cette|[cç]a|el|los|las|est[eoa]|esto)\b ?){ADJECTIVES}"
RELATIVES = "|".join(sorted(PEOPLE | {"mama", "papa", "mutter", "vater", "bruder", "schwester", "chef", "kollege", "maman", "m[eè]re", "p[eè]re", "fr[eè]re", "s[oœ]ur",
                                      "madre", "padre", "hermano", "hermana", "jefe", "boss", "him", "her", "them", "us", "everyone", "everybody", "someone", "ihn", "ihm", "ihr", "ihnen", "alle",
                                      "lui", "elle", "eux", "tous", "[eé]l", "ella", "ellos", "todos"}))
SOMEBODY = rf"(?:(?:my|our|the|his|her|their|mein(?:e[nrm]?)?|unser(?:e[nrm]?)?|der|dem|mon|ma|mes|notre|mi|mis|nuestr[oa]|al|la) )?(?:(?-i:[A-ZÄÖÜÉÁ])\w|(?:{RELATIVES})s?\b)"
LEAD = (r"[¿¡]?(?:(?:please|hey|hi|hello|ok|okay|arty|now|also|just|quickly|bitte|hallo|jetzt|mal|s'il te pla[iî]t|stp|bonjour|salut|por favor|hola|"
        r"can you|could you|would you|will you|i(?:'d| would) like you to|i (?:want|need) you to)[,!]? ){0,5}")
WITHDRAWN = re.compile(r"[.!?,;\n]\s*(?:no|wait|actually|never ?mind|don'?t|do not|cancel|stop|nein|doch nicht|warte|non|attends|annule|espera|cancela)\b", re.IGNORECASE)
COPIED = re.compile(r"@|\b(?:b?cc|cop(?:y|ies|ied)|kopien?|copies?|copias?)\b", re.IGNORECASE)


class Language(NamedTuple):
    me: str
    my_box: str
    orders: tuple
    plain_orders: tuple
    goes_on: str
    and_to: str
    towards: str
    another_order: str


def languages() -> tuple[Language, ...]:
    my_box = rf"my (?:own )?(?:{MAIL}|inbox|mailbox|address)(?: (?:address|inbox|account))?"
    send = r"(?:send|shoot|drop|write|compose|fire off)"
    english = Language(
        r"(?:me|my ?self)", my_box,
        (rf"{send} (?:me|my ?self) {A_MAIL}", rf"{send} (?:me|my ?self) {THING} ?(?:by|as|via|in) (?:an? )?{MAIL}",
         rf"{send} {THING} ?(?:by {MAIL} )?to (?:me|my ?self|{my_box})", rf"(?:e-?)?mail (?:me|my ?self)", rf"(?:e-?)?mail {THING} ?to (?:me|my ?self|{my_box})"),
        (rf"{send} {A_MAIL}",),
        r"with|saying|says|that|which|where|about|containing|titled|called|headed|subject|please|now|today|right now|just|reading|as a|again|thanks|thank you|quickly|using|the|this|these|those|"
        r"what|a|an|my|some|it|in (?:english|german|french|spanish)|to (?:test|check|see|remind|say|try|confirm|remember|show)|for (?:me|testing|a test|the test)|"
        r"and (?:say|put|write|tell me|include|make|use|call it|give it)",
        r"\b(?:and|also|plus|&) (?:also |one |another )*to\b|\b(?:one|another|the same|it|this|that) to (?!me\b|my ?self\b|my (?:own )?(?:e?-?mail|inbox|mailbox|address)\b)",
        r"to", rf"(?:send|e-?mail|mail|forward|text|tell|message|reply to|write to|ask|call) (?!(?:(?:it|this|that) to )?(?:me|my ?self)\b)")
    mir = r"(?:mir|mich)(?: selbst| selber)?"
    mein_fach = r"mein(?:e|en|em)? (?:eigene[nsm]? )?(?:postfach|posteingang|(?:e-?)?mail-?(?:adresse|konto)|adresse)"
    small = r"(?:(?:bitte|mal|kurz|doch|schnell|eben) ){0,4}"
    schick = r"(?:schicke?|sende?|schreibe?)"
    german = Language(
        mir, mein_fach,
        (rf"{schick} {mir} {small}{A_MAIL}", rf"{schick} {small}{THING} ?(?:per {MAIL} )?an (?:{mir}|{mein_fach})", rf"maile? {mir}",
         rf"(?:kannst|k[oö]nntest|w[uü]rdest) du {mir} {small}{A_MAIL}(?=.*\b(?:schicken|senden|schreiben)\b)"),
        (rf"{schick} {small}{A_MAIL}",),
        r"mit|[uü]ber|dass|in der|in dem|wo|zum testen?|als|bitte|jetzt|gleich|nochmal|danke|betreff|und (?:schreib|sag)|schicken|senden|schreiben|eine?n?|die|das|den",
        r"\b(?:und|auch|sowie) (?:auch |eine )*an\b", r"an|f[uü]r", rf"(?:schicke?|sende?|maile?|sage?|schreibe?) (?!(?:{small}|{THING} ?)(?:an )?(?:mir|mich)\b)")
    moi = r"(?:moi|moi-m[eê]me)"
    ma_boite = r"(?:ma (?:propre )?(?:bo[iî]te(?: mail| de r[eé]ception)?|adresse(?: e-?mail| mail)?)|mon (?:propre )?(?:adresse(?: e-?mail| mail)?|e-?mail|courriel))"
    envoie = r"(?:envoies?|envoyez|[eé]cris|[eé]crivez)"
    french = Language(
        moi, ma_boite,
        (rf"{envoie}[- ]{moi} {A_MAIL}", rf"{envoie} {THING} ?(?:par {MAIL} )?[aà] (?:{moi}|{ma_boite})",
         rf"(?:peux-tu|tu peux|pourrais-tu|pouvez-vous|pourriez-vous) m'(?:envoyer|[eé]crire) {A_MAIL}"),
        (rf"{envoie} {A_MAIL}",),
        r"avec|qui|que|disant|sur|pour (?:tester|moi|un test|v[eé]rifier)|s'il (?:te|vous)|stp|svp|maintenant|merci|objet|intitul[eé]|et (?:dis|mets|[eé]cris)|court|bref|rapide|au sujet|[aà] propos|de test",
        r"\b(?:et|aussi|ainsi qu') ?(?:aussi )?[aà]\b", r"[aà]", rf"(?:envoies?|envoyez|dis|[eé]cris|transf[eè]re)(?!-moi\b| {THING} ?[aà] moi\b) ")
    a_mi = r"m[ií](?: mism[oa])?"
    mi_correo = r"mi (?:propi[oa] )?(?:correo|bandeja(?: de entrada)?|buz[oó]n|direcci[oó]n(?: de correo)?|e-?mail)"
    envia = r"(?:env[ií]a|manda|escribe|env[ií]e|mande)"
    spanish = Language(
        a_mi, mi_correo,
        (rf"(?:env[ií]ame|m[aá]ndame|escr[ií]beme|env[ií]eme|m[aá]ndeme) {A_MAIL}", rf"{envia} {THING} ?(?:por {MAIL} )?a (?:{mi_correo}|{a_mi})",
         rf"(?:puedes|podr[ií]as|puede|podr[ií]a) (?:enviarme|mandarme|escribirme) {A_MAIL}"),
        (rf"{envia} {A_MAIL}",),
        r"con|que|diciendo|sobre|para (?:probar|m[ií]|una prueba|recordarme|comprobar)|por favor|ahora|gracias|asunto|titulado|corto|breve|r[aá]pido|y (?:di|pon|escribe)|acerca|de prueba",
        r"\b(?:y|e|tambi[eé]n) (?:tambi[eé]n )?a\b", r"a", r"(?:env[ií]a|manda|dile|escribe a|env[ií]ale|m[aá]ndale) ")
    return english, german, french, spanish


class Wordings(NamedTuple):
    order: re.Pattern
    plain_order: re.Pattern
    names_another: re.Pattern


def wordings_of(language: Language) -> Wordings:
    ends = rf"(?=\s*(?:$|[.!?:;\x22\n]|,? ?(?:{language.goes_on})\b))"
    starts = rf"(?:\A|(?<=[.!?] )){LEAD}"
    joins = r"(?:\A|[.;,!?\n]|\b(?:and|then|also|und|dann|et|puis|y|luego)\b)\s*(?:(?:then|also|please|bitte|auch|aussi|tambi[eé]n) ){0,2}"
    return Wordings(
        re.compile(rf"{starts}(?:{'|'.join(language.orders)}){ends}", re.IGNORECASE),
        re.compile(rf"{starts}(?:{'|'.join(language.plain_orders)}){ends}", re.IGNORECASE),
        re.compile(rf"{language.and_to}|\b(?:{language.towards}) {SOMEBODY}|\b{language.me}\b ?(?:,|and|&|und|et|y|plus|as well as) ?{SOMEBODY}|{joins}{language.another_order}",
                   re.IGNORECASE))


LANGUAGES = languages()
WORDINGS = tuple(map(wordings_of, LANGUAGES))
ONESELF = "|".join(f"{language.me}|{language.my_box}" for language in LANGUAGES)
ONLY_ONESELF = re.compile(rf"\W*(?:(?:just|only|to|it's|please|an|nur|[aà]|juste|solo) ){{0,3}}(?:{ONESELF})(?:,? (?:please|thanks|bitte|danke|stp|merci|por favor|gracias))?\W*", re.IGNORECASE)


def in_plain_signs(text: str) -> str:
    plain = unicodedata.normalize("NFC", text).replace("\u2019", "'")
    return "\n".join(" ".join(line.split()) for line in plain.splitlines()).strip()


def asks(said: str, kind: str) -> bool:
    text = in_plain_signs(said)
    if not text or len(text) > MOST_CHARS or passed_on.is_quoted(said) or COPIED.search(text) or WITHDRAWN.search(text):
        return False
    text = plain_requests.QUOTED.sub(EMPTY_QUOTES, text)
    for wordings in WORDINGS:
        if found := getattr(wordings, kind).search(text):
            rest = f"{text[:found.start()]}\n{text[found.end():]}"
            return not any(other.names_another.search(rest.strip()) for other in (wordings, WORDINGS[0]))
    return False


def asks_for_a_mail_to_oneself(said: str) -> bool:
    return asks(said, "order")


def asks_for_a_mail_to_nobody_named(said: str) -> bool:
    return asks(said, "plain_order")


def means_oneself(text) -> bool:
    return bool(ONLY_ONESELF.fullmatch(in_plain_signs(str(text or ""))))


def follows_a_question(messages: list[dict], asked_at: int) -> bool:
    before = [message for message in messages[:asked_at] if message.get("role") in ("user", "assistant")]
    return bool(before) and before[-1]["role"] == "assistant" and "?" in message_text(before[-1])


def is_asked_for(typed: list[str], messages: list[dict]) -> bool:
    if not typed:
        return False
    request = private_saves.since_the_request(typed, messages)[0]
    if asks_for_a_mail_to_oneself(request):
        return True
    asked_at = [at for at, message in enumerate(messages) if message.get("role") == "user"]
    first = len(typed) - len(private_saves.since_the_request(typed, messages))
    return first > 0 and len(asked_at) == len(typed) and means_oneself(request) and follows_a_question(messages, asked_at[first]) \
        and asks_for_a_mail_to_nobody_named(typed[first - 1])
