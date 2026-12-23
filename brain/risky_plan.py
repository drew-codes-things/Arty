import re
from dataclasses import dataclass

import known_tools
import message_source
import plain_requests
import policy

SEND, PAY, DELETE, RUN, CHANGE, SUBMIT, OTHER = "send", "pay", "delete", "run", "change", "submit", "other"
ONLY_ASKS = frozenset({SUBMIT, OTHER})
KIND_WORDS = {SEND: "sending something", PAY: "paying", DELETE: "deleting something", RUN: "running something on a computer",
              CHANGE: "changing a setting or something at home"}
ANY_GAP = plain_requests.ANY_GAP
NOT_A_THING = r"\b(?! (?:me|club|office|card|code|number|from|of|confirmation|is|was|has|ships|status|will|through|up|your (?:thoughts|opinion|views?))\b|[ -]off\b)"
SETTINGS = (r"\b(?:settings?|mode|model|volume|brightness|temperature|thermostat|heating|lights?|lamps?|approvals?|rules?|config\w*|alarms?|"
            r"door|blinds|curtains|notifications?|permissions?|degrees)\b")
EMAIL_ADDRESS = r"[\w.+-]+@[\w.-]+\w"
RELATIVE = (r"(?:mum|mom|mother|dad|father|parents|wife|husband|partner|brother|sister|son|daughter|kids|family|friends?|boss|manager|colleagues?|"
            r"team|landlord|landlady|tenant|neighbou?rs?|teacher|tutor|doctor|dentist|accountant|lawyer|bank|club|school|office|group|council|"
            r"plumber|builder|gardener|cleaner|secretary|assistant|client|customer|supplier|company|shop|committee|treasurer)")
SOMEBODY = rf"(?:{EMAIL_ADDRESS}|(?-i:[A-Z])[\w-]*(?!['’\w@-])|him|her|them|everyone|everybody|(?:my|our|the|his|her|their) (?:[\w-]+ )?{RELATIVE}\b)"
HANDS_OVER = (r"(?<!\bthe )(?<!\ba )(?<!\bthis )(?<!\bour )(?<!\bhis )(?<!\bher )(?:give|pass|get|hand|shoot|drop|relay|slip|bring|fire|deliver|show|submit|report|return|ship|route|direct|pop|ping|fling|chuck|"
              r"convey|communicate|announce|provide|supply|offer|lend|owe)")
A_THING = r"(?:the|a|an|my|our|his|her|their|its|this|that|these|those|it|what|when|where|how|which|some|all|\d|[€£$¥])"
MONEY_IN_IT = r"(?:[€£$¥]\s?\d|\d[\d.,]*\s?(?:euros?|eur|pounds?|gbp|quid|dollars?|usd|bucks)|\bmoney\b|\bcash\b|\b(?:fee|rent|deposit|payment|refund)\b)"
TO_SOMEBODY = rf"{HANDS_OVER}(?: over| on| along| across)? (?!me\b|us\b)[^;]{{1,80}}?(?: over| on| along| across| back| out)? to {SOMEBODY}"
SOMEBODY_SOMETHING = rf"{HANDS_OVER} {SOMEBODY} (?=\S*{A_THING})"
MONEY_TO_SOMEBODY = (rf"{HANDS_OVER}(?: over)? (?!me\b|us\b)[^;]{{0,60}}?{MONEY_IN_IT}[^;]{{0,40}}? to (?!me\b|us\b)\w"
                     rf"|{HANDS_OVER} (?!me\b|us\b)[^;,]{{1,60}}? {MONEY_IN_IT}")
ENGLISH = {
    SEND: (rf"{TO_SOMEBODY}|{SOMEBODY_SOMETHING}|(?:send|e-?mail|mail|forward|reply|respond|post|publish|tweet|share|upload|invite|dm|ping|message|text){NOT_A_THING}"
           rf"|answer {ANY_GAP}\b(?:e-?mails?|mail|messages?|texts?|letter|invitation|invite)\b|answer \w+'s\b|answer (?!me\b)\w+ (?:that|with|saying)\b"
           r"|(?:let) (?!me\b|us\b)[\w' ]{1,40}? know\b|(?:tell|write to|write back to|get back to|write back) (?!me\b|us\b)\w"
           rf"|write {ANY_GAP}\b(?:e-?mail|mail|message|reply)\b"),
    PAY: rf"{MONEY_TO_SOMEBODY}|(?:pay|buy|order(?! #?\d{{3}})|book|purchase|transfer|donate|subscribe|renew|top up|settle|wire){NOT_A_THING}",
    DELETE: r"(?:delete|remove|erase|wipe|trash|bin|get rid of|clear|cancel|empty|forget|unsubscribe)\b",
    RUN: (rf"(?:run|execute|install|uninstall|launch|compile|build|deploy|upgrade|type|press){NOT_A_THING}"
          rf"|(?:update|open|start|stop|kill) {ANY_GAP}\b(?:apps?|terminal|programs?|script|system|packages?|server|software|service|desktop|computer)\b"),
    CHANGE: (r"(?:turn|switch) (?:it |them |that |[\w' ]{1,40}? )?(?:on|off|up|down|to)\b|(?:enable|disable|lock|unlock|dim|restart|reboot|wake)\b"
             rf"|(?:shut|power) (?:down|off|on|up)\b|(?:set|put|change|update|open|close|allow|start|stop|pause|resume) {ANY_GAP}"
             rf"(?:{SETTINGS}|{plain_requests.MACHINES}|{plain_requests.JOB_WORDS})|always (?:allow|label|archive|let)\b"),
}
OTHER_LEAD = (r"(?:^|[.,;:!?]\s*|\b(?:bitte|und|dann|danach|en|dan|daarna|alsjeblieft|graag|et|puis|ensuite|y|luego|después|e|poi|dopo|depois|"
              r"favor|pla[iî]t|favore)\s)")
OTHER_COMMANDS = {
    SEND: (r"schick\w*|sende|maile|antworte\w*|beantworte|leite|teile|verschick\w*|stuur|verstuur|verzend|antwoord|beantwoord|deel|"
           r"envoie|envoyez|réponds|répondez|transfère|partage|publie|envía\w*|envia\w*|manda\w*|responde\w*|contesta|reenvía|comparte|publica|"
           r"invia\w*|rispondi|inoltra|condividi|pubblica|envie|mande|responda|encaminhe|compartilhe"),
    PAY: (r"bezahl\w*|zahle|überweise|kaufe?|bestell\w*|buche|betaal|koop|bestel|boek|paie|payez|achète|commande|réserve|paga|compra|pide|"
          r"reserva|transfiere|ordina|prenota|pague|compre|encomende|reserve"),
    DELETE: (r"lösch\w*|entferne|storniere|verwijder|wis|annuleer|supprime\w*|efface|annule|borra|elimina|cancela|cancella|rimuovi|apague|"
             r"exclua|remova"),
    RUN: r"führe|starte|installiere|voer|installeer|draai|exécute|lance|installe|ejecuta|instala|lanza|esegui|installa|avvia|execute|instale",
    CHANGE: (r"schalte|stelle|ändere|aktiviere|deaktiviere|zet|schakel|wijzig|verander|allume|éteins|règle|désactive|redémarre|enciende|"
             r"apaga|cambia|desactiva|reinicia|accendi|spegni|riavvia|ligue|desligue|mude"),
}
OTHER_WORDS_ANYWHERE = {
    SEND: (r"schicken|senden|verschicken|antworten|beantworten|weiterleiten|sturen|versturen|beantwoorden|doorsturen|envoyer|répondre|transférer|"
           r"enviar|responder|contestar|reenviar|inviare|rispondere|inoltrare|mandare|encaminhar"),
    PAY: r"bezahlen|überweisen|kaufen|bestellen|buchen|betalen|kopen|boeken|payer|acheter|commander|réserver|pagar|comprar|reservar|pagare|comprare|prenotare",
    DELETE: r"löschen|entfernen|stornieren|verwijderen|wissen|annuleren|supprimer|effacer|annuler|borrar|eliminar|eliminare|cancellare|apagar|excluir",
    RUN: r"ausführen|installieren|uitvoeren|installeren|exécuter|installer|ejecutar|instalar|eseguire|installare|executar",
    CHANGE: r"ausschalten|einschalten|ändern|uitzetten|aanzetten|wijzigen|allumer|éteindre|redémarrer|encender|cambiar|accendere|spegnere|desligar",
}
OTHER_SCRIPTS = {
    SEND: r"发送|发给|转发|寄给|回复|отправь\w*|перешли\w*|ответь\w*|送って|送信|返信|전송|보내",
    PAY: r"支付|付款|购买|转账|оплати\w*|заплати\w*|купи\w*|переведи\w*|支払|購入|결제",
    DELETE: r"删除|删掉|удали\w*|削除|삭제",
    RUN: r"运行|执行|安装|выполни\w*|запусти\w*|установи\w*|実行|インストール|실행|설치",
    CHANGE: r"打开|关闭|включи\w*|выключи\w*|つけて|消して",
}
CLAUSE_BREAK = re.compile(r"[.!?;,:\n]+(?=\s|$)|\s-\s|\b(?:and|then|but|so|und|dann|en|dan|et|puis|y|luego|poi|depois)\b", re.IGNORECASE)
SAID_FIRST = re.compile(r"^(?:(?:please|arty|ok|okay|hey|hi|now|also|just|quickly|maybe|first|next|after that|afterwards|(?:can|could|would|will) you|"
                        r"i(?:'d like| want| need) you to|bitte|alsjeblieft)\b,?\s*)+", re.IGNORECASE)
ONLY_LOOKS_OR_KEEPS = re.compile(
    r"(?:(?:re-?)?read|sum|summari[sz]e|translate|explain|compare|check|look|find|search|list|describe|see(?! that\b| to\b)|count|calculate|work out|open|watch|"
    r"listen|remember|remind|note|think|help|quiz|test me|learn|analy[sz]e|review|extract|fetch|go (?:to|through)|scroll|play|draft|save|"
    r"(?:tell|show|give|get|find|bring|hand|pass) (?:me|us)|(?:give|get|bring|hand|pass|show) .{1,60} to (?:me|us)|(?:make|add|put|write|take|keep|create|set)\b(?!.*\bto\b (?!my\b|the (?:list|notes|calendar)))|"
    r"run through|don'?t|do not|never|without|no|not|"
    r"what\w*|what's|when\w*|where\w*|who\w*|which|why|how|is|are|am|was|were|do|does|did|has|have|had|should|(?:can|could|may|would) (?:i|we|it|that|this)|"
    r"hello|thanks|thank|yes|yep|yeah|sure|go ahead|good|great|if|because|"
    r"i|i'm|i've|it|it's|this|that|these|those|there|the|a|an|my|our|your|its|some|any|all|from|in|on|at|for|about|of|with|\d\S*|x+|"
    r"lies|schau|fass|lees|kijk|vat|lis|regarde|résume|lee|mira|resume|leggi|guarda|leia|veja|olha)\b", re.IGNORECASE)
WISHES_FOR_SOMEBODY = re.compile(r"^(?:(?!\b(?:what|who|why|how|whether|if|when|where|which)\b).)*?\b(?:needs|wants|should|must|ought|deserves|expects|make sure|ensure|see to it|let (?!me\b|us\b)|"
                                 r"(?:i|we)(?:'d like| would like| want| need) (?!to\b|you\b|the\b|a\b|an\b|my\b|it\b|this\b|that\b)\w+ to)\b", re.IGNORECASE)
IS_A_QUESTION = re.compile(r"(?:what|when|where|who|which|why|how|is|are|was|were|do|does|did|has|have|should|can|could)\b", re.IGNORECASE)
NEGATED = re.compile(r"\b(?:don'?t(?! forget)|do not|never|without|not|nicht|niet|geen|ne|no|non|não|ohne|zonder|sans|sin|senza|sem)\s+"
                     r"(?:(?!and\b|but\b)\w+\s+){0,2}?(?:\w+)", re.IGNORECASE)
TELLS_A_STORY = re.compile(r"\b(?:i|we|he|she|they|who|did|was|were|went|said|says|told|asked)\b", re.IGNORECASE)
POLITE_ORDER = re.compile(r"\b(?:(?:don'?t|do not) forget to|i(?:'d| would) like to|i want to)\b", re.IGNORECASE)
CHANGING_NAMES = frozenset({"set", "switch", "toggle", "turn", "enable", "disable", "lock", "unlock", "start", "stop", "restart", "reboot", "power",
                            "wake", "pause", "resume", "allow", "configure", "change", "update", "open", "close"})
CARDS_OF_ITS_OWN = frozenset({"calendar_app_add", "calendar_app_move", "drive_save", "undo_app_action", "workspace__own_app_request"})
HAS_ITS_OWN_RULES = frozenset({
    "workspace__write_file", "workspace__edit_file", "workspace__set_clipboard", "computer_write_file", "computer_edit_file", "write_file",
    "edit_file", "multi_edit", "notebook_edit", "undo_edits", "ask_other_model", "code_sandbox", "workspace__press_keys", "workspace__click",
    "workspace__browser_press", "computer_key", "computer_undo_last_change", "computer_undo_task", "computer_retry_failed_step",
    "memory__delete_relations", "homelab__diagnose"})
SENDS_THINGS_AWAY = frozenset({"drive_share", "workspace__drive_upload", "homelab__nextcloud_upload", "workspace__browser_upload"})
COMMAND_FIELDS = {"workspace__run_command": "command", "workspace__open_app": "command", "workspace__type_text": "text",
                  "run_command": "command", "computer_run_command": "command", "computer_type": "text"}
DELETING_NAMES = frozenset({"delete", "remove", "cancel", "clear", "wipe", "erase", "trash", "purge", "destroy"})
PAYING_NAMES = frozenset({"pay", "payment", "buy", "order", "purchase", "transfer", "checkout", "donate", "book"})
LOOKING_NAMES = message_source.READING_ONLY_WORDS | {"look", "lookup", "query", "describe", "status"}
RUNNING_NAMES = frozenset({"run", "execute", "exec", "script", "shell", "command", "install"})
CLICKS = ("*_click",)
TYPES_ON_A_PAGE = ("*browser_type", "chrome_type")
ALSO_COVERED_BY = {RUN: {CHANGE, DELETE}, SUBMIT: {SEND, PAY, DELETE, CHANGE}, CHANGE: {RUN}}


def ordered_in(wordings: dict, lead: str, tail: str) -> dict:
    return {kind: re.compile(rf"{lead}(?P<asked>{wording}){tail}", re.IGNORECASE) for kind, wording in wordings.items()}


ENGLISH_ORDERS = ordered_in(ENGLISH, plain_requests.LEAD, "")
OTHER_ORDERS = ordered_in(OTHER_COMMANDS, OTHER_LEAD, r"\b")
OTHER_SCRIPT_VERBS = ordered_in(OTHER_SCRIPTS, "", "")
ENGLISH_ANYWHERE = ordered_in(ENGLISH, r"\b", "")
OTHER_VERBS = ordered_in(OTHER_WORDS_ANYWHERE, r"\b", r"\b")


@dataclass(frozen=True)
class Plan:
    kinds: frozenset = frozenset()
    is_clear: bool = False

    @property
    def may_be_risky(self) -> bool:
        return bool(self.kinds) or not self.is_clear

    def covers(self, kind: str) -> bool:
        return kind in self.kinds or bool(ALSO_COVERED_BY.get(kind, set()) & self.kinds)


def asks_in(sentence: str, wording: re.Pattern) -> bool:
    if plain_requests.asks_in(sentence, wording):
        return True
    return any(found["joined"] and not TELLS_A_STORY.search(sentence[:found.start()]) for found in wording.finditer(sentence))


def said_by_the_owner(text: str) -> str:
    return NEGATED.sub(" x ", POLITE_ORDER.sub("please", plain_requests.own_words(plain_requests.tidied(text))))


def is_understood(clause: str) -> bool:
    said = SAID_FIRST.sub("", clause.strip())
    if not re.search(r"\w", said) or orders_in(said):
        return True
    return bool(ONLY_LOOKS_OR_KEEPS.match(said)) and (bool(IS_A_QUESTION.match(said)) or not WISHES_FOR_SOMEBODY.match(said))


def is_plainly_said(text: str) -> bool:
    return all(map(is_understood, CLAUSE_BREAK.split(said_by_the_owner(text))))


def orders_in(text: str) -> frozenset:
    said = said_by_the_owner(text)
    sentences = [found.group().strip() for found in plain_requests.SENTENCE.finditer(said)]
    english = {kind for kind, wording in ENGLISH_ORDERS.items() if any(asks_in(sentence, wording) for sentence in sentences)}
    others = {kind for wordings in (OTHER_ORDERS, OTHER_VERBS, OTHER_SCRIPT_VERBS) for kind, wording in wordings.items()
              if any(wording.search(sentence) for sentence in sentences)}
    return frozenset(english | others)


def names_a_risky_step(text: str) -> bool:
    return bool(orders_in(text)) or any(wording.search(plain_requests.tidied(text)) for wording in ENGLISH_ANYWHERE.values())


def plan_from(own_words: tuple, reply_before: str = "") -> Plan:
    typed = list(own_words)
    asked = message_source.texts_with_words(typed, reply_before) if typed else []
    if len(typed) > 1 and policy.is_plain_approval(typed[-1]):
        asked = typed[-2:]
    kinds = frozenset().union(*(orders_in(text) for text in asked))
    return Plan(kinds, bool(asked) and all(map(is_plainly_said, asked)))


def button_kind(label: str, rules: dict) -> str | None:
    words = set(re.findall(r"[a-z]+", label.lower()))
    if words & set(rules.get("money_words", [])):
        return PAY
    return SUBMIT if words & set(rules.get("commit_words", [])) else None


def page_kind(name: str, arguments: dict, context: dict, rules: dict) -> str | None:
    target = str(arguments.get("target") or arguments.get("ref") or "")
    label = str((context.get("elements") or {}).get(target, target))
    if policy.matches(name, CLICKS):
        return button_kind(label, rules)
    return SUBMIT if arguments.get("submit") and "search" not in label.lower() else None


def kind_of(name: str, arguments: dict, context: dict, rules: dict, definition: dict | None = None) -> str | None:
    if name in COMMAND_FIELDS:
        return RUN
    if name in SENDS_THINGS_AWAY:
        return SEND
    if name in known_tools.ONLY_READS or name in CARDS_OF_ITS_OWN or name in HAS_ITS_OWN_RULES:
        return None
    if policy.matches(name, (*CLICKS, *TYPES_ON_A_PAGE)):
        return page_kind(name, arguments, context, rules)
    words = message_source.name_words(name)
    if words & DELETING_NAMES:
        return DELETE
    only_looks = message_source.name_parts(name)[:1] and message_source.name_parts(name)[0] in LOOKING_NAMES
    if only_looks or name in known_tools.STAYS_AT_HOME or name.startswith("memory__"):
        return None
    if words & PAYING_NAMES:
        return PAY
    if message_source.is_sending_tool(name, definition):
        return SEND
    if words & RUNNING_NAMES:
        return RUN
    return CHANGE if words & CHANGING_NAMES else OTHER
