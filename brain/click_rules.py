import json
import re
import unicodedata
from urllib.parse import unquote

COMMIT_WORDS = ("post", "send", "submit", "publish", "share", "comment", "reply", "connect", "follow", "message", "apply",
                "repost", "retweet", "tweet", "like", "invite", "accept", "confirm", "delete", "remove", "upload")
MONEY_WORDS = ("buy", "pay", "checkout", "purchase", "order", "subscribe", "donate", "bid", "book")
ACTS_IN_ENGLISH = """
    paying paid payment payments payable buying bought purchases purchasing orders ordering ordered basket cart trolley billing subscribes subscribing
    subscriber subscribers subscription subscriptions unsubscribe unsubscribed unsubscribing donating donation donations bidding bet betting wager booking bookings
    reserve reservation rent hire sell selling trade transfer transfers transferring withdraw withdrawal deposit redeem refund claim topup trial invest release tip
    sends sending resend submitting submission share sharing posting publishing commenting inviting uploading applying following unfollow unlike dislike
    vote voting upvote downvote report place create join save install download merge archive empty ok okay yes
    deletes deleted deleting deletion removes removed removing removal erase erasing wipe purge destroy discard trash drop clear uninstall detach unlink disconnect
    terminate terminating deactivate deactivating disable enable activate cancel cancels cancelling canceling cancellation
    confirming confirmation agree approve approving authorise authorize authorising authorizing authorisation authorization oauth consent allow permit permission permissions
    grant granting revoke verify block unblock reset restore revert restart reboot
    sign signin signing signup signout signoff login logon logout logoff register registering enrol enroll password account accounts membership profile"""
ACTS_IN_OTHER_LANGUAGES = """
    kaufen kauf bezahlen zahlen zahlung bestellen bestellung kasse warenkorb senden absenden versenden schicken abschicken verschicken l\u00f6schen loeschen entfernen
    abmelden anmelden einloggen ausloggen registrieren k\u00fcndigen kuendigen stornieren abbrechen best\u00e4tigen bestaetigen zustimmen akzeptieren annehmen erlauben genehmigen
    ver\u00f6ffentlichen veroeffentlichen posten teilen kommentieren antworten buchen abonnieren abbestellen spenden \u00fcberweisen ueberweisen unterschreiben hochladen folgen konto
    acheter achat payer paiement commander commande envoyer supprimer effacer retirer annuler r\u00e9silier confirmer valider accepter autoriser publier partager commenter
    r\u00e9pondre r\u00e9server abonner d\u00e9sabonner virement transf\u00e9rer signer connexion d\u00e9connexion connecter d\u00e9connecter inscrire inscription panier compte t\u00e9l\u00e9charger
    comprar compra pagar pago paga pedido pedir ordenar enviar env\u00eda eliminar elimina borrar borra quitar cancelar cancela anular confirmar confirma aceptar acepta autorizar
    permitir publicar publica compartir comparte comentar responder responde reservar reserva suscribir suscribirse suscribirme donar transferir firmar firma registrar
    registrarse reg\u00edstrate salir sesi\u00f3n desconectar carrito cuenta
    pagamento encomendar excluir apagar remover aceitar compartilhar partilhar assinar doar sair carrinho conta
    comprare acquista acquistare pagare ordina ordinare invia inviare eliminare cancella cancellare rimuovi rimuovere annulla annullare disdici conferma confermare accetta
    accettare autorizza consenti pubblica pubblicare condividi commenta rispondi prenota prenotare abbonati iscriviti dona trasferisci firmare accedi esci registrati carrello
    kopen koop betalen betaal bestel verzenden verzend versturen verstuur verwijderen verwijder wissen annuleren annuleer opzeggen bevestigen bevestig accepteren
    accepteer toestaan goedkeuren publiceren plaatsen delen reageren boeken reserveren doneren overmaken ondertekenen inloggen uitloggen afmelden aanmelden afrekenen winkelwagen
    kup kupuj kupi\u0107 zap\u0142a\u0107 zap\u0142aci\u0107 zam\u00f3w zam\u00f3wi\u0107 wy\u015blij wys\u0142a\u0107 usu\u0144 usun\u0105\u0107 skasuj anuluj anulowa\u0107 potwierd\u017a akceptuj zaakceptuj zgadzam opublikuj udost\u0119pnij
    skomentuj odpowiedz zarezerwuj subskrybuj przeka\u017c przelej podpisz zaloguj wyloguj zarejestruj koszyk
    k\u00f6p k\u00f6pa betala best\u00e4ll skicka radera tabort avbryt avsluta bekr\u00e4fta godk\u00e4nn publicera dela kommentera svara boka prenumerera donera \u00f6verf\u00f6r signera varukorg
    k\u00f8b kj\u00f8p betal bestil send slet slett fjern annuller bekr\u00e6ft bekreft godkend godkjenn offentligg\u00f8r publiser kommenter svar abonner doner overf\u00f8r underskriv logud loggut
    logind logginn loggain loggaut kurv handlekurv
    \u043a\u0443\u043f\u0438\u0442\u044c \u043a\u0443\u043f\u0438 \u043e\u043f\u043b\u0430\u0442\u0438\u0442\u044c \u043e\u043f\u043b\u0430\u0442\u0430 \u0437\u0430\u043f\u043b\u0430\u0442\u0438\u0442\u044c \u0437\u0430\u043a\u0430\u0437\u0430\u0442\u044c \u0437\u0430\u043a\u0430\u0437 \u043e\u0442\u043f\u0440\u0430\u0432\u0438\u0442\u044c \u043f\u043e\u0441\u043b\u0430\u0442\u044c \u0443\u0434\u0430\u043b\u0438\u0442\u044c \u0443\u0434\u0430\u043b\u0438 \u0443\u0431\u0440\u0430\u0442\u044c \u043e\u0447\u0438\u0441\u0442\u0438\u0442\u044c
    \u043e\u0442\u043c\u0435\u043d\u0438\u0442\u044c \u043e\u0442\u043c\u0435\u043d\u0430 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u044c \u043f\u0440\u0438\u043d\u044f\u0442\u044c \u0440\u0430\u0437\u0440\u0435\u0448\u0438\u0442\u044c \u0441\u043e\u0433\u043b\u0430\u0441\u0435\u043d \u043e\u043f\u0443\u0431\u043b\u0438\u043a\u043e\u0432\u0430\u0442\u044c \u043f\u043e\u0434\u0435\u043b\u0438\u0442\u044c\u0441\u044f \u043e\u0442\u0432\u0435\u0442\u0438\u0442\u044c \u0437\u0430\u0431\u0440\u043e\u043d\u0438\u0440\u043e\u0432\u0430\u0442\u044c
    \u043f\u043e\u0434\u043f\u0438\u0441\u0430\u0442\u044c\u0441\u044f \u043e\u0442\u043f\u0438\u0441\u0430\u0442\u044c\u0441\u044f \u043f\u0435\u0440\u0435\u0432\u0435\u0441\u0442\u0438 \u043f\u043e\u0434\u043f\u0438\u0441\u0430\u0442\u044c \u0432\u043e\u0439\u0442\u0438 \u0432\u044b\u0439\u0442\u0438 \u0432\u044b\u0445\u043e\u0434 \u0432\u0445\u043e\u0434 \u0440\u0435\u0433\u0438\u0441\u0442\u0440\u0430\u0446\u0438\u044f \u043a\u043e\u0440\u0437\u0438\u043d\u0430 \u0430\u043a\u043a\u0430\u0443\u043d\u0442
    \u043a\u0443\u043f\u0438\u0442\u0438 \u043e\u043f\u043b\u0430\u0442\u0438\u0442\u0438 \u0437\u0430\u043c\u043e\u0432\u0438\u0442\u0438 \u043d\u0430\u0434\u0456\u0441\u043b\u0430\u0442\u0438 \u0432\u0456\u0434\u043f\u0440\u0430\u0432\u0438\u0442\u0438 \u0432\u0438\u0434\u0430\u043b\u0438\u0442\u0438 \u0441\u043a\u0430\u0441\u0443\u0432\u0430\u0442\u0438 \u043f\u0456\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u0438 \u043f\u0440\u0438\u0439\u043d\u044f\u0442\u0438 \u0434\u043e\u0437\u0432\u043e\u043b\u0438\u0442\u0438 \u043e\u043f\u0443\u0431\u043b\u0456\u043a\u0443\u0432\u0430\u0442\u0438 \u0443\u0432\u0456\u0439\u0442\u0438 \u0432\u0438\u0439\u0442\u0438"""
ACTS_WITHOUT_SPACES = """
    \u8d2d\u4e70 \u8cfc\u8cb7 \u652f\u4ed8 \u4ed8\u6b3e \u4e0b\u5355 \u8ba2\u8d2d \u8a02\u8cfc \u7ed3\u8d26 \u7d50\u5e33 \u53d1\u9001 \u767c\u9001 \u63d0\u4ea4 \u5220\u9664 \u5220\u6389 \u522a\u9664 \u79fb\u9664 \u53d6\u6d88 \u786e\u8ba4 \u78ba\u8a8d \u53d1\u5e03 \u767c\u5e03 \u6388\u6743 \u6388\u6b0a \u540c\u610f \u5141\u8bb8 \u7b7e\u540d \u767b\u5f55 \u767b\u5165 \u9000\u51fa
    \u767b\u51fa \u6ce8\u518c \u8a3b\u518a \u8f6c\u8d26 \u8f49\u5e33 \u6350 \u8ba2\u9605 \u8a02\u95b1 \u9884\u8ba2 \u9810\u8a02 \u5206\u4eab \u8bc4\u8bba \u56de\u590d \u8d2d\u7269\u8f66 \u8cfc\u7269\u8eca
    \u8cfc\u5165 \u652f\u6255 \u6ce8\u6587 \u9001\u4fe1 \u9001\u3063\u3066 \u524a\u9664 \u30ad\u30e3\u30f3\u30bb\u30eb \u78ba\u5b9a \u516c\u958b \u6295\u7a3f \u627f\u8a8d \u8a31\u53ef \u7f72\u540d \u30ed\u30b0\u30a4\u30f3 \u30ed\u30b0\u30a2\u30a6\u30c8 \u30b5\u30a4\u30f3 \u767b\u9332 \u4e88\u7d04 \u5bc4\u4ed8 \u632f\u8fbc \u30ab\u30fc\u30c8 \u89e3\u7d04 \u8fd4\u4fe1 \u5171\u6709
    \uacb0\uc81c \uad6c\ub9e4 \uc8fc\ubb38 \uc804\uc1a1 \ubcf4\ub0b4 \uc0ad\uc81c \ucde8\uc18c \ud655\uc778 \uac8c\uc2dc \uc2b9\uc778 \ud5c8\uc6a9 \uc11c\uba85 \ub85c\uadf8\uc778 \ub85c\uadf8\uc544\uc6c3 \uac00\uc785 \uc608\uc57d \uae30\ubd80 \uc1a1\uae08 \uc7a5\ubc14\uad6c\ub2c8 \uacf5\uc720 \uc81c\ucd9c \ud0c8\ud1f4"""
ACTS_IN_AN_ADDRESS = """method token nonce csrf
    exe msi msix dmg pkg deb rpm apk appimage run sh bat cmd ps vbs jar zip tar gz tgz xz bz rar iso img"""
KNOWN_LANGUAGES = "en de fr es pt it nl pl sv da no nb nn ru uk ja zh ko und zxx mul"
SEARCH_WORDS = "search|find|suchen?|rechercher?|buscar|cercar?|zoeken|szukaj|s\u00f6k|s\u00f8k|s\u00f8g|\u043f\u043e\u0438\u0441\u043a|\u043d\u0430\u0439\u0442\u0438|\u691c\u7d22|\u641c\u7d22|\uac80\uc0c9"
CLOSE_WORDS = ("close|dismiss|schlie\u00dfen|fermer|cerrar|chiudi|fechar|sluiten|zamknij|st\u00e4ng|luk|lukk|\u0437\u0430\u043a\u0440\u044b\u0442\u044c|\u0437\u0430\u043a\u0440\u0438\u0442\u0438|\u9589\u3058\u308b|\u5173\u95ed|\u95dc\u9589|\ub2eb\uae30|"
               "[\u00d7\u2715\u2716\u2a2f\u2573x]")
PAGE_NUMBERS = "page|p|pg|paged|pagenum|seite|pagina"
LOOK_ALIKES = {
    **dict(zip("\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0458\u0455\u0501\u04bb\u0410\u0412\u0415\u041a\u041c\u041d\u041e\u0420\u0421\u0422\u0423\u0425\u0405\u0406", "aeopcyxijsdhABEKMHOPCTYXSI", strict=True)),
    **dict(zip("\u03bf\u03b1\u03b5\u03b9\u03ba\u03bd\u03c1\u03c4\u03c5\u03c7\u0391\u0392\u0395\u0396\u0397\u0399\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7", "oaeikvptuxABEZHIKMNOPTYX", strict=True)),
    **dict(zip("\u0131\u0251\u0261\u028b\u0433\u0442\u043c\u043a\u043d\u0475\u04cf\u051d\u057d\u0585\u0578\u0570\u0581", "iagurtmkhvlwuonhg", strict=True)),
}
DRESSED_LATIN = re.compile(r"LATIN (?:(?:SMALL|CAPITAL) LETTER|LETTER SMALL CAPITAL) ([A-Z])(?: WITH .+)?")
LATIN_BLOCKS = ((0x00c0, 0x02af), (0x1d00, 0x1dbf), (0x2c60, 0x2c7f), (0xa720, 0xa7ff))
LETTERS_NOBODY_SEES = "\u115f\u1160\u3164\uffa0\u2800"

MARK = "+"
UNCLEAR = "unclear"
OPENS_A_PAGE, SEARCHES, EXPANDS, CLOSES = "opens-a-page", "searches", "expands", "closes-a-box"
GOES_AHEAD = frozenset({OPENS_A_PAGE, SEARCHES, EXPANDS, CLOSES})
ENTER_PRESSES = "enter="
ENTER_UNCLEAR = "?"
LEFT_AS_THEY_ARE = "!'()*"
PLAIN_LINK = "a"
FIELD_KIND = re.compile(r"textbox|searchbox|textarea\b.*|select\b.*|input:(?!(?:submit|button|reset|image|checkbox|radio|file)$).*")
SEVERAL_LINES_KIND = re.compile(r"textbox|textarea\b.*")
READABLE = re.compile(r"[a-z]{2,}", re.IGNORECASE)
LINE_BREAK = re.compile(r"[\r\n]")
LOGS_OUT = r" log (?:\S+ ){0,3}(?:out|off) "
SPELLED_OUT = r"(?<![a-z])[a-z](?:[^a-z0-9]{1,2}[a-z](?![a-z])){2,}"

SHOWN_NAME_CHARS = 80
MOST_DRAWN_LETTERS = 300
KEY_SCRIPT_MARK = "data-arty-keys"


def dressed_letters() -> dict[str, str]:
    letters = {"\u00df": "ss", "\u1e9e": "ss", "\u00e6": "ae", "\u00c6": "ae"}
    for code in (code for first, last in LATIN_BLOCKS for code in range(first, last + 1)):
        dressed = DRESSED_LATIN.fullmatch(unicodedata.name(chr(code), ""))
        if dressed and chr(code) not in LOOK_ALIKES and unicodedata.normalize("NFKD", chr(code)) == chr(code):
            letters[chr(code)] = dressed[1].lower()
    return letters


DRESSED = dressed_letters()


def undressed(text) -> str:
    seen = "".join(letter for letter in unicodedata.normalize("NFKD", str(text or ""))
                   if letter not in LETTERS_NOBODY_SEES and unicodedata.category(letter) not in ("Mn", "Mc", "Me", "Cf"))
    return seen.translate(str.maketrans(DRESSED))


def readings(text) -> tuple[str, str]:
    seen = undressed(text)
    return tuple(re.sub(SPELLED_OUT, lambda spelled: re.sub(r"[^a-z]", "", spelled[0]), reading)
                 for reading in (seen.lower(), seen.translate(str.maketrans(LOOK_ALIKES)).lower()))


def words_of(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+", text)


ACTING_WORDS = frozenset(words_of(undressed(" ".join((*COMMIT_WORDS, *MONEY_WORDS, ACTS_IN_ENGLISH, ACTS_IN_OTHER_LANGUAGES))).lower()))
ACTING_PARTS = tuple(undressed(ACTS_WITHOUT_SPACES).lower().split())

NAMES_JS = r"""
  const actingWords = new Set(ACTING_WORDS), actingParts = ACTING_PARTS, actsInAnAddress = new Set(ACTS_IN_AN_ADDRESS);
  const dressed = DRESSED_LETTERS, lookAlikes = LOOK_ALIKES, knownLanguages = new Set(KNOWN_LANGUAGES);
  const searchName = new RegExp('^(?:(?:\\p{L}+ )?(?:SEARCH_WORDS)(?: \\p{L}+)?|\\u{1f50d}|\\u{1f50e})$', 'iu'), closeName = new RegExp('^(?:CLOSE_WORDS)$', 'iu');
  const pageNumber = new RegExp('^(?:PAGE_NUMBERS)$', 'i');
  const firstLetters = (text, most) => Array.from(text).slice(0, most).join('');
  const tidy = (text) => (typeof text === 'string' ? text : '').toWellFormed().replace(/\p{Cf}/gu, '').replace(/\s+/g, ' ').trim();
  const swapped = (text, letters) => Array.from(text, letter => letters[letter] || letter).join('');
  const undressed = (text) => swapped((typeof text === 'string' ? text : '').toWellFormed().normalize('NFKD').replace(/[\p{M}\p{Cf}LETTERS_NOBODY_SEES]/gu, ''), dressed);
  const readings = (text) => { const seen = undressed(text); return [seen, swapped(seen, lookAlikes)]
    .map(reading => reading.toLowerCase().replace(/SPELLED_OUT/g, spelled => spelled.replace(/[^a-z]/g, ''))); };
  const wordsOf = (text) => text.match(/\p{L}+/gu) || [];
  const ownWords = (askingWords || []).flatMap(readings).map(word => wordsOf(word).join(' ')).filter(Boolean);
  const actIn = (text) => {
    for (const reading of readings(text)) {
      const words = wordsOf(reading), line = ` ${words.join(' ')} `;
      const found = words.find((word, at) => actingWords.has(word) || at && actingWords.has(words[at - 1] + word)) || actingParts.find(part => reading.includes(part))
        || ownWords.find(word => line.includes(` ${word} `)) || (line.match(/LOGS_OUT/) || [])[0];
      if (found) return found.trim();
    }
    return '';
  };
  const controls = 'a[href], button, input, textarea, select, summary, label, [role=button], [role=link], [role=textbox], [role=menuitem], [role=tab], [contenteditable=true]';
  const pressable = 'a[href], button, input:not([type=hidden]), textarea, select, summary, form, iframe, [role=button], [role=link], [role=menuitem], [role=tab], [contenteditable=true], [onclick], [tabindex="0"]';
  const buttonTypes = ['submit', 'button', 'reset', 'image'];
  const isButton = (el) => el.tagName === 'BUTTON' || el.getAttribute('role') === 'button' || (el.tagName === 'INPUT' && buttonTypes.includes(el.type));
  const isTypedIn = (el) => (el.isContentEditable && !isButton(el) && el.tagName !== 'A') || ['TEXTAREA', 'SELECT'].includes(el.tagName)
    || (el.tagName === 'INPUT' && ![...buttonTypes, 'checkbox', 'radio', 'file'].includes(el.type));
  const hasSeveralLines = (el) => el.tagName === 'TEXTAREA' || (el.isContentEditable && el.tagName !== 'INPUT');
  const isReadable = (name) => /[a-z]{2,}/i.test(name);
  const saysAWord = (name) => /\p{L}{2,}|\p{Script=Han}/u.test(name);
  const formOf = (el) => el.form || el.closest('form');
  const told = (node, attribute) => Element.prototype.getAttribute.call(node, attribute);
  const parentOf = (node) => Object.getOwnPropertyDescriptor(Node.prototype, 'parentElement').get.call(node);
  const around = (el) => { const found = []; for (let node = parentOf(el); node; node = parentOf(node)) found.push(node); return found; };
  const usualName = (el) => tidy(el.getAttribute('aria-label') || el.innerText || el.value || el.placeholder || el.title || el.getAttribute('name') || '');
  const pointedAtBy = (el) => (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id => id && document.getElementById(id)).filter(Boolean).map(node => node.innerText);
  const drawnByStyle = (el) => [el, ...el.querySelectorAll('*')].slice(0, 30).flatMap(node => ['::before', '::after'].map(part => (/^"(.*)"$/.exec(getComputedStyle(node, part).content) || [])[1] || ''))
    .filter(text => saysAWord(tidy(text)));
  const saidNames = (el) => {
    const pictures = Array.from(el.querySelectorAll('img[alt], [aria-label], svg title, [title]')).flatMap(node => [node.getAttribute('alt'), node.getAttribute('aria-label'), node.getAttribute('title'), node.tagName === 'title' ? node.textContent : '']);
    const labels = Array.from(el.labels || []).map(node => node.innerText);
    return [el.getAttribute('aria-label'), ...pointedAtBy(el), ...labels, el.innerText, isButton(el) ? el.value : '', el.getAttribute('alt'), ...pictures, el.title, ...drawnByStyle(el)]
      .map(tidy).filter(Boolean);
  };
  const nameOf = (el) => {
    if (isTypedIn(el)) return usualName(el);
    const names = saidNames(el), usual = usualName(el);
    return names.find(name => name.length <= SHOWN_NAME_CHARS && actIn(name)) || (isReadable(usual) ? usual : names.find(isReadable)) || usual || names[0] || '';
  };
  const shownName = (el) => {
    const name = nameOf(el), start = firstLetters(name, SHOWN_NAME_CHARS), act = start === name || isTypedIn(el) || actIn(start) ? '' : actIn(name);
    return act ? start + ' ... ' + firstLetters(act, SHOWN_NAME_CHARS) : start;
  };
  const isPlainLink = (el) => el.tagName === 'A' && /^https?:$/.test(el.protocol) && !/^#?$/.test((el.getAttribute('href') || '').trim())
    && ['', 'link'].includes(el.getAttribute('role') || '');
  const isFaded = (node, el) => { for (; node && node !== el; node = node.parentElement) if (getComputedStyle(node).opacity === '0') return true; return false; };
  const boxOf = (range) => Array.from(range.getClientRects()).find(box => box.width > 0 && box.height > 0);
  const follows = (before, box) => {
    const drop = (box.top + box.bottom - before.top - before.bottom) / 2;
    if (Math.abs(drop) < Math.max(before.height, box.height) / 2) return box.left >= before.left - 1;
    return drop > 0 || box.left >= before.right - 1;
  };
  const drawnLetters = (el) => {
    const range = document.createRange(), walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let letters = '', before = null, isInOrder = true;
    for (let node = walker.nextNode(); node && letters.length < MOST_DRAWN_LETTERS; node = walker.nextNode()) {
      if (getComputedStyle(node.parentElement).visibility !== 'visible' || isFaded(node.parentElement, el)) continue;
      let at = 0;
      for (const letter of node.data) {
        range.setStart(node, at);
        range.setEnd(node, at += letter.length);
        const box = /[\p{L}\p{N}]/u.test(letter) && boxOf(range);
        if (!box) continue;
        letters += letter;
        isInOrder = isInOrder && (!before || follows(before, box));
        before = box;
      }
    }
    return {letters: letters.toLowerCase(), isInOrder};
  };
  const differ = (one, other) => {
    const [first, second] = [one, other].map(name => new Set(wordsOf(undressed(tidy(name)).toLowerCase())));
    return saysAWord(tidy(one)) && saysAWord(tidy(other)) && ![...first].every(word => second.has(word)) && ![...second].every(word => first.has(word));
  };
  const misread = new Map();
  const readsWrongly = (el) => {
    const drawn = drawnLetters(el);
    if (!drawn.isInOrder) return true;
    const said = ((el.innerText || '').match(/[\p{L}\p{N}]/gu) || []).join('').toLowerCase();
    const shown = [el.tagName === 'INPUT' ? el.value : el.innerText, ...drawnByStyle(el)].join(' ');
    return said.slice(0, MOST_DRAWN_LETTERS) !== drawn.letters.slice(0, MOST_DRAWN_LETTERS) || [el.getAttribute('aria-label'), ...pointedAtBy(el), el.title].some(name => differ(shown, name || ''));
  };
  const isMisread = (el) => {
    if (!misread.has(el)) misread.set(el, readsWrongly(el));
    return misread.get(el);
  };
  const isForeign = (el) => {
    const said = ((el.closest('[lang]') || document.documentElement).getAttribute('lang') || '').toLowerCase().split(/[-_]/)[0];
    return !!said && !knownLanguages.has(said) || saidNames(el).some(name => /[^\P{L}\p{Script=Latin}\p{Script=Cyrillic}\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}\p{Script=Common}]/u.test(name));
  };
  const isUnclear = (el) => !isTypedIn(el) && (isMisread(el) || isForeign(el) || !saidNames(el).some(saysAWord));
  const inForm = (form) => Array.from(Node.prototype.getRootNode.call(form).querySelectorAll('input, button, textarea, select, [role=button]')).filter(el => formOf(el) === form);
  const isSubmitter = (el) => ['BUTTON', 'INPUT'].includes(el.tagName) && ['submit', 'image'].includes(el.type);
  const pressedByEnter = (form) => {
    const senders = inForm(form).filter(isSubmitter), usable = senders.findIndex(el => !el.matches(':disabled'));
    return senders.length ? senders.slice(0, usable < 0 ? senders.length : usable + 1) : inForm(form).filter(isButton);
  };
  const leadsTo = (given) => { try { return new URL(given, document.baseURI); } catch { return null; } };
  const plainAddress = (text) => { const once = decodeURIComponent(text); return once === text ? text : plainAddress(once); };
  const addressActs = (given) => {
    if (given === null) return false;
    const url = leadsTo(given);
    if (!url) return true;
    try {
      const words = plainAddress((url.pathname + url.search + url.hash).replace(/\+/g, ' ')).replace(/(\p{Ll})(\p{Lu})/gu, '$1 $2');
      return !!actIn(words) || readings(words).flatMap(wordsOf).some(word => actsInAnAddress.has(word));
    } catch { return true; }
  };
  const isOfThisSite = (given) => given === null || (!!leadsTo(given) && leadsTo(given).origin === location.origin);
  const attributesOf = (node) => Element.prototype.getAttributeNames.call(node);
  const sendsByItself = (node) => attributesOf(node).some(name => /^(?:data-)?hx-|^(?:up|ng|v-on|x-on|wire)[:-]|^[@(]|^data-(?:method|confirm|remote|turbo-method|action|ajax)$|^(?:jsaction|download|ping)$/.test(name));
  const hasAScript = (node) => attributesOf(node).some(name => /^on(?!load|error)|^KEY_SCRIPT_MARK$/.test(name));
  const pressRunsAScript = (node) => attributesOf(node).some(name => /^on(?:click|auxclick|mouse(?:down|up)|pointer(?:down|up)|touch|submit)/.test(name)) || sendsByItself(node);
  const isInside = (el) => around(el).some(node => node.matches(pressable) && node.tagName !== 'FORM') || !!el.querySelector(pressable);
  const posts = (form) => !/^(?:get)?$/i.test((told(form, 'method') || '').trim());
  const isInAPostingForm = (el) => [formOf(el), ...around(el).filter(node => node.tagName === 'FORM')].some(form => !!form && posts(form)) || el.hasAttribute('formmethod');
  const tellsAnAct = (el) => {
    const addresses = [el.getAttribute('href'), el.getAttribute('formaction'), formOf(el) ? told(formOf(el), 'action') : null];
    return [...saidNames(el), usualName(el)].some(name => actIn(name)) || addresses.some(addressActs);
  };
  const turnsAPage = (url) => {
    const [there, here] = [url, location].map(({pathname, search}) => ({path: pathname.split('/'), given: new URLSearchParams(search)}));
    const names = [...new Set([...there.given.keys(), ...here.given.keys()])].filter(name => there.given.getAll(name).join('\n') !== here.given.getAll(name).join('\n'));
    const places = there.path.map((part, at) => at).filter(at => there.path[at] !== here.path[at]);
    const isNumbered = (name, value, now) => pageNumber.test(name || '') && /^\d{1,4}$/.test(value || '') && /^\d{0,4}$/.test(now || '');
    return there.path.length === here.path.length && names.length + places.length === 1
      && names.every(name => isNumbered(name, there.given.getAll(name).join(','), here.given.getAll(name).join(','))) && places.every(at => isNumbered(there.path[at - 1], there.path[at], here.path[at]));
  };
  const opensAPage = (el) => {
    if (!isPlainLink(el) || !isOfThisSite(el.getAttribute('href')) || hasAScript(el) || [el, ...around(el), ...el.querySelectorAll('*')].some(pressRunsAScript)) return false;
    const url = leadsTo(el.getAttribute('href'));
    return url.pathname + url.search !== location.pathname + location.search && (saidNames(el).some(saysAWord) || turnsAPage(url));
  };
  const isSearchForm = (form) => {
    const items = inForm(form), pressed = pressedByEnter(form), isMade = (el) => isTypedIn(el) && (el.type === 'search' || el.getAttribute('role') === 'searchbox');
    const isMarked = items.some(isMade) || [form, ...around(form)].some(node => told(node, 'role') === 'search' || node.tagName === 'SEARCH');
    const isPlain = (el) => !['password', 'file'].includes(el.type) && !['formaction', 'formmethod', 'formtarget'].some(kind => el.hasAttribute(kind));
    const says = (el) => el.type === 'hidden' ? [el.getAttribute('name') + ' ' + el.value] : isButton(el) ? saidNames(el) : [];
    return isMarked && !posts(form) && isOfThisSite(told(form, 'action')) && !addressActs(told(form, 'action')) && !hasAScript(form) && ![form, ...around(form), ...pressed].some(pressRunsAScript)
      && items.every(el => isPlain(el) && !says(el).some(name => actIn(name))) && pressed.every(el => !isMisread(el) && !isForeign(el) && saidNames(el).every(name => searchName.test(name)));
  };
  const isSearchField = (el) => isTypedIn(el) && ['INPUT', 'TEXTAREA'].includes(el.tagName) && !!el.form && isSearchForm(el.form) && !hasKeyScript(el);
  const hasKeyScript = (el) => attributesOf(el).some(name => /^onkey|^KEY_SCRIPT_MARK$/.test(name));
  const searches = (el) => isSubmitter(el) && !!formOf(el) && pressedByEnter(formOf(el)).includes(el) && isSearchForm(formOf(el));
  const staysHere = (el) => el.tagName !== 'A' || !!leadsTo(el.getAttribute('href') || '') && leadsTo(el.getAttribute('href') || '').href.split('#')[0] === location.href.split('#')[0];
  const expands = (el) => /^(?:true|false)$/.test(el.getAttribute('aria-expanded') || '') && el.tagName !== 'INPUT' && !(isSubmitter(el) && formOf(el)) && staysHere(el);
  const closesABox = (el) => {
    const box = around(el).find(node => /^(?:dialog|alertdialog|banner)$/.test(told(node, 'role') || '') || told(node, 'aria-modal') === 'true'), names = saidNames(el);
    return !!box && isButton(el) && el.tagName !== 'A' && !formOf(el) && names.length > 0 && names.every(name => closeName.test(name))
      && Array.from(box.querySelectorAll(pressable)).every(other => other === el || (opensAPage(other) && mayGoAhead(other)));
  };
  const mayGoAhead = (el) => !isMisread(el) && !isForeign(el) && !isInside(el) && !isInAPostingForm(el) && !tellsAnAct(el);
  const goesAhead = (el) => {
    if (isTypedIn(el)) return isSearchField(el) ? 'searches' : '';
    if (!mayGoAhead(el)) return '';
    if (opensAPage(el)) return 'opens-a-page';
    if (searches(el)) return 'searches';
    if (sendsByItself(el)) return '';
    return expands(el) && saidNames(el).some(saysAWord) ? 'expands' : closesABox(el) ? 'closes-a-box' : '';
  };
  const enterPresses = (pressed) => {
    const first = pressed.find(el => actIn(nameOf(el))) || pressed[0];
    return !first || isUnclear(first) || !shownName(first) ? '?' : encodeURIComponent(shownName(first));
  };
  const enterMark = (el) => {
    if (!isTypedIn(el) || el.tagName === 'SELECT' || isSearchField(el)) return '';
    return hasSeveralLines(el) || hasKeyScript(el) || !el.form ? '?' : enterPresses(pressedByEnter(el.form));
  };
  const enterHere = (at, isForced, isSpace) => {
    while (at && at.shadowRoot && at.shadowRoot.activeElement) at = at.shadowRoot.activeElement;
    if (!at || at === document.body || at === document.documentElement || ['IFRAME', 'FRAME', 'VIDEO', 'AUDIO'].includes(at.tagName)) return '';
    if (isTypedIn(at)) return isSpace ? '' : isForced && at.form && !isSearchField(at) ? enterPresses(pressedByEnter(at.form)) : enterMark(at);
    return goesAhead(at) ? '' : at.matches(controls) ? enterPresses([at]) : '?';
  };
  const pressKind = (el) => {
    const role = el.getAttribute('role') || '', tag = el.tagName.toLowerCase();
    const typed = ['input', 'button', 'textarea', 'select'].includes(tag) && el.type ? tag + ':' + el.type : tag;
    const kind = isPlainLink(el) ? 'a' : el.isContentEditable && isTypedIn(el) ? 'textbox' : /^[a-z]{2,20}$/.test(role) ? role : tag === 'a' ? 'button' : typed;
    return [kind, goesAhead(el) || (isUnclear(el) ? 'unclear' : ''), enterMark(el) && 'enter=' + enterMark(el)].filter(Boolean).join('+');
  };
"""


def in_js(words) -> str:
    return json.dumps(sorted(words))


for constant, value in (("ACTING_WORDS", in_js(ACTING_WORDS)), ("ACTING_PARTS", in_js(ACTING_PARTS)), ("ACTS_IN_AN_ADDRESS", in_js(ACTS_IN_AN_ADDRESS.split())),
                        ("DRESSED_LETTERS", json.dumps(DRESSED)), ("LOOK_ALIKES", json.dumps(LOOK_ALIKES)), ("KNOWN_LANGUAGES", in_js(KNOWN_LANGUAGES.split())),
                        ("SEARCH_WORDS", SEARCH_WORDS), ("CLOSE_WORDS", CLOSE_WORDS), ("PAGE_NUMBERS", PAGE_NUMBERS), ("LETTERS_NOBODY_SEES", LETTERS_NOBODY_SEES),
                        ("SPELLED_OUT", SPELLED_OUT), ("LOGS_OUT", LOGS_OUT), ("MOST_DRAWN_LETTERS", str(MOST_DRAWN_LETTERS)),
                        ("SHOWN_NAME_CHARS", str(SHOWN_NAME_CHARS)), ("KEY_SCRIPT_MARK", KEY_SCRIPT_MARK)):
    NAMES_JS = NAMES_JS.replace(constant, value)
MARK_SCRIPTS_JS = f"""document.querySelectorAll('input, textarea, a[href], [contenteditable=true]').forEach(el => {{
  const kinds = el.tagName === 'A' ? ['onclick', 'onauxclick', 'onmousedown', 'onmouseup', 'onpointerdown', 'onpointerup'] : ['onkeydown', 'onkeypress', 'onkeyup'];
  if (kinds.some(kind => el[kind])) el.setAttribute('{KEY_SCRIPT_MARK}', '');
}})"""


def tells_an_act(text, own_words=()) -> bool:
    own = [" ".join(words_of(reading)) for word in own_words for reading in readings(word)]
    for reading in readings(text):
        words = words_of(reading)
        line = f" {' '.join(words)} "
        pairs = {first + second for first, second in zip(words, words[1:])}
        if ACTING_WORDS & {*words, *pairs} or any(part in reading for part in ACTING_PARTS) or re.search(LOGS_OUT, line) or any(f" {word} " in line for word in own if word):
            return True
    return False


def same_name(text) -> str:
    return " ".join(str(text or "").casefold().replace('"', " ").split())


def marks_of(kind: str) -> list[str]:
    return kind.split(MARK)[1:]


def is_plain_link(kind: str) -> bool:
    return kind.split(MARK)[0] == PLAIN_LINK


def is_field(kind: str) -> bool:
    return bool(FIELD_KIND.fullmatch(kind.split(MARK)[0]))


def has_several_lines(kind: str) -> bool:
    return bool(SEVERAL_LINES_KIND.fullmatch(kind.split(MARK)[0]))


def submits(text, submit) -> bool:
    return bool(submit or LINE_BREAK.search(str(text or "")))


def presses_enter(text, submit, kind: str) -> bool:
    return bool(submit) or submits(text, submit) and not has_several_lines(kind)


def enter_presses(kind: str) -> str:
    return next((mark.removeprefix(ENTER_PRESSES) for mark in marks_of(kind) if mark.startswith(ENTER_PRESSES)), "")


def is_unclear(kind: str) -> bool:
    return UNCLEAR in marks_of(kind)


def click_asks(label: str, kind: str, own_words=()) -> bool:
    return not GOES_AHEAD & set(marks_of(kind)) or not is_field(kind) and tells_an_act(label, own_words)


def words_ask(label: str, own_words=()) -> bool:
    is_plain = bool(READABLE.search(label)) and all(letter.isascii() for letter in label if letter.isalpha())
    return not is_plain or tells_an_act(label, own_words)


def enter_asks(kind: str) -> bool:
    return SEARCHES not in marks_of(kind) or bool(enter_presses(kind))


def what_enter_does(kind: str) -> str:
    presses = enter_presses(kind)
    if not presses:
        return ""
    return "the page does not say what Enter does" if presses == ENTER_UNCLEAR else f'Enter presses "{unquote(presses)}"'
