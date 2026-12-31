import hashlib
import json
import os
import re
import unicodedata
from urllib.parse import unquote, urlsplit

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
MORE_FORMS_OF_THEM = """
    achetez ach\xe8te payez commandez envoyez supprimez effacez annulez confirmez validez acceptez autorisez publiez partagez commentez r\xe9pondez r\xe9servez abonnez
    d\xe9sabonnez connectez d\xe9connectez inscrivez r\xe9siliez retirez t\xe9l\xe9chargez signez transf\xe9rez donnez
    kaufe bezahle bestelle sende schicke l\xf6sche entferne k\xfcndige storniere best\xe4tige akzeptiere erlaube ver\xf6ffentliche buche abonniere \xfcberweise unterschreibe
    compre compren pague env\xede elimine borre cancele confirme acepte autorice publique comparta comente responda suscr\xedbete suscr\xedbase transfiera firme reg\xedstrese
    inscr\xedbete encomende exclua apague remova autorize compartilhe partilhe assine saia inscreva
    compri paghi acquisti iscrivi iscriversi abbonarsi prenoti
    verzend betaal boeken reserveer doneer abonneer onderteken
    kupuj\u0119 zamawiam p\u0142ac\u0119
    \u043a\u0443\u043f\u0438\u0442\u0435 \u043e\u043f\u043b\u0430\u0442\u0438\u0442\u0435 \u0437\u0430\u043a\u0430\u0436\u0438\u0442\u0435 \u043e\u0442\u043f\u0440\u0430\u0432\u044c\u0442\u0435 \u0443\u0434\u0430\u043b\u0438\u0442\u0435 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u0435 \u043f\u043e\u0434\u043f\u0438\u0448\u0438\u0442\u0435\u0441\u044c \u043a\u0443\u043f\u0456\u0442\u044c \u043e\u043f\u043b\u0430\u0442\u0456\u0442\u044c \u0437\u0430\u043c\u043e\u0432\u0442\u0435 \u0432\u0438\u0434\u0430\u043b\u0456\u0442\u044c"""
ACTS_WITHOUT_SPACES = """
    \u4e70 \u6ce8\u9500 \u8a3b\u92b7 \u9000\u8ba2 \u9000\u8a02 \u5145\u503c \u6253\u8d4f \u7533\u8bf7 \u7533\u8acb \u8cb7\u3046 \u8cb7\u3044 \u8cb7\u3063\u3066 \u652f\u6255 \u8cfc\u8aad \u9000\u4f1a \u7533\u8fbc \u7533\u3057\u8fbc \uad6c\ub3c5 \uc2e0\uccad \ud574\uc9c0 \ud6c4\uc6d0 \ucda9\uc804 \uc785\uae08 \uc774\uccb4 \ub3d9\uc758 \uad6c\uc785
    \u8d2d\u4e70 \u8cfc\u8cb7 \u652f\u4ed8 \u4ed8\u6b3e \u4e0b\u5355 \u8ba2\u8d2d \u8a02\u8cfc \u7ed3\u8d26 \u7d50\u5e33 \u53d1\u9001 \u767c\u9001 \u63d0\u4ea4 \u5220\u9664 \u5220\u6389 \u522a\u9664 \u79fb\u9664 \u53d6\u6d88 \u786e\u8ba4 \u78ba\u8a8d \u53d1\u5e03 \u767c\u5e03 \u6388\u6743 \u6388\u6b0a \u540c\u610f \u5141\u8bb8 \u7b7e\u540d \u767b\u5f55 \u767b\u5165 \u9000\u51fa
    \u767b\u51fa \u6ce8\u518c \u8a3b\u518a \u8f6c\u8d26 \u8f49\u5e33 \u6350 \u8ba2\u9605 \u8a02\u95b1 \u9884\u8ba2 \u9810\u8a02 \u5206\u4eab \u8bc4\u8bba \u56de\u590d \u8d2d\u7269\u8f66 \u8cfc\u7269\u8eca
    \u8cfc\u5165 \u652f\u6255 \u6ce8\u6587 \u9001\u4fe1 \u9001\u3063\u3066 \u524a\u9664 \u30ad\u30e3\u30f3\u30bb\u30eb \u78ba\u5b9a \u516c\u958b \u6295\u7a3f \u627f\u8a8d \u8a31\u53ef \u7f72\u540d \u30ed\u30b0\u30a4\u30f3 \u30ed\u30b0\u30a2\u30a6\u30c8 \u30b5\u30a4\u30f3 \u767b\u9332 \u4e88\u7d04 \u5bc4\u4ed8 \u632f\u8fbc \u30ab\u30fc\u30c8 \u89e3\u7d04 \u8fd4\u4fe1 \u5171\u6709
    \uacb0\uc81c \uad6c\ub9e4 \uc8fc\ubb38 \uc804\uc1a1 \ubcf4\ub0b4 \uc0ad\uc81c \ucde8\uc18c \ud655\uc778 \uac8c\uc2dc \uc2b9\uc778 \ud5c8\uc6a9 \uc11c\uba85 \ub85c\uadf8\uc778 \ub85c\uadf8\uc544\uc6c3 \uac00\uc785 \uc608\uc57d \uae30\ubd80 \uc1a1\uae08 \uc7a5\ubc14\uad6c\ub2c8 \uacf5\uc720 \uc81c\ucd9c \ud0c8\ud1f4"""
JOINED_ENDINGS = "now it all me here today"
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
UNSEEN_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Zl", "Zp"})
UNSEEN_LETTERS = frozenset(["\u034f", *LETTERS_NOBODY_SEES, "\u17b4", "\u17b5", "\u2065", *map(chr, range(0x180b, 0x1810)),
                            *map(chr, range(0xfe00, 0xfe10)), *map(chr, range(0xfff0, 0xfff9)), *map(chr, range(0xe0000, 0xe1000))])
LOOKS_BLANK = frozenset(LETTERS_NOBODY_SEES)
ENDS_A_QUOTE = frozenset("\"\u201c\u201d\u201e\u201f\u2033\u2036\u02ba\u02ee\u02dd\u05f4\u00ab\u00bb\u275d\u275e\u301d\u301e\u301f\uff02")

MARK = "+"
UNCLEAR = "unclear"
OPENS_A_PAGE, SEARCHES, EXPANDS, CLOSES = "opens-a-page", "searches", "expands", "closes-a-box"
GOES_AHEAD = frozenset({OPENS_A_PAGE, SEARCHES, EXPANDS, CLOSES})
ENTER_PRESSES = "enter="
ENTER_UNCLEAR = "?"
TIED_TO = "#"
TIES = "values with their parts, shadow trees, frames, what could not be seen and what changed"
MARK_LETTERS = 12
LEFT_AS_THEY_ARE = "!'()*"
PLAIN_LINK = "a"
FIELD_KIND = re.compile(r"textbox|searchbox|textarea\b.*|select\b.*|input:(?!(?:submit|button|reset|image|checkbox|radio|file)$).*")
SEVERAL_LINES_KIND = re.compile(r"textbox|textarea\b.*")
READABLE = re.compile(r"[a-z]{2,}", re.IGNORECASE)
LINE_BREAK = re.compile(r"[\r\n]")
LOGS_OUT = r" log (?:\S+ ){0,3}(?:out|off) "
SPELLED_OUT = r"(?<![a-z])[a-z](?:[^a-z0-9]{1,2}[a-z](?![a-z])){2,}"

SECRET_FIELD = ("passw|pwd|pass.?(?:phrase|code)|kennwort|mot de passe|contrase|senha|wachtwoord|has[l\u0142]o|\u043f\u0430\u0440\u043e\u043b|\u5bc6\u7801|\u5bc6\u78bc|\u30d1\u30b9\u30ef\u30fc\u30c9|\ube44\ubc00\ubc88\ud638|"
                r"\bpin\b|pin.?(?:code|number|nummer)|\bt?otp\b|\b[imp]?tan\b|2fa|one.?time.?(?:pass|code|pin|token|key)|\bcc-|card.?(?:number|num|no\b|holder)|cvc|cvv|\bcsc\b|(?:security|verification).?code|"
                "kartennummer|kreditkarte|kaartnummer|kortnummer|num[e\u00e9]ro de (?:la )?carte|n[u\u00fa]mero d[eoa] (?:la )?(?:tarjeta|cart[a\u00e3]o)|numero (?:della |di )?carta|"
                "numer karty|\u043d\u043e\u043c\u0435\u0440 \u043a\u0430\u0440\u0442\u044b|\u30ab\u30fc\u30c9\u756a\u53f7|\u5361\u53f7|\u5361\u865f|"
                r"\bpass\b|\bpw\b|\bpsw|passord|l[\u00f6o]senord|heslo|jelsz|salasan|\bparol|[\u015fs]ifre|m\u1eadt kh\u1ea9u|kata sandi|\u03ba\u03c9\u03b4\u03b9\u03ba|\u0643\u0644\u0645\u0629 (?:\u0627\u0644\u0645\u0631\u0648\u0631|\u0627\u0644\u0633\u0631)|\u05e1\u05d9\u05e1\u05de|"
                r"kart numara|[\u010dc][\u00edi]slo karty|k\u00e1rtyasz\u00e1m|kortin numero|\uce74\ub4dc ?\ubc88\ud638|"
                r"(?<!(?:post|posta|postal|zip|country|area|region|bank|sort|branch|ifsc|swift|bic|currency|language|colou?r|bar|product|item|article|l\u00e4nder|landes|w\u00e4hrungs|\u043f\u043e\u0447\u0442\u043e\u0432\u044b\u0439)[ _.-]?)"
                r"(?:code|kode|kodu?|k\u00f3d|koodi|c[o\u00f3]digo|codice|\u043a\u043e\u0434)(?!\p{L}|.?(?:post|poczt))|\u9a8c\u8bc1\u7801|\u9a57\u8b49\u78bc|\u8a8d\u8a3c|\u6697\u8a3c|\u78ba\u8a8d\u30b3\u30fc\u30c9|\uc778\uc99d|\u0631\u0645\u0632|"
                r"token(?!s|.?(?:amount|count|quantity))|csrf|xsrf|\bnonce\b|secret(?!ar)|captcha|(?:api|private|access|licen[sc]e|recovery).?key|session.?(?:id|key)|\bsid\b|\bjwt\b|(?:seed|recovery).?phrase")
CANNOT_BE_READ = "that can't be read"
AMOUNT_FIELD = ("amount|total|\\bsum\\b|price|cost|\\bfee|charge|quantit|\\bqty\\b|\\bbid\\b|\\btip\\b|donat|\\bpay|spend|balance|betrag|summe|preis|anzahl|menge|spende|"
                "montant|prix|somme|importe|cantidad|precio|monto|importo|prezzo|quantia|pre\u00e7o|bedrag|prijs|aantal|kwota|cena|belopp|bel\u00f8b|bel\u00f8p|\u0441\u0443\u043c\u043c|\u0446\u0435\u043d\u0430|\u91d1\u989d|\u91d1\u984d|\uae08\uc561")
RECEIVER_FIELD = ("\\bto\\b|recipient|receiver|payee|beneficiary|iban|ifsc|account|address|mail|phone|street|city|\\bzip\\b|post.?code|destination|wallet|\\burl\\b|website|\\bname\\b|\\bcc\\b|"
                  "\\ban\\b|empf|konto|adress|stra\u00dfe|telefon|destinat|compte|direcci|cuenta|indirizz|conto|ontvanger|rekening|adres|odbiorca|mottag|\u043f\u043e\u043b\u0443\u0447\u0430\u0442|\u0430\u0434\u0440\u0435\u0441")
MOST_LOOK_MILLISECONDS = 10_000
SENT_LETTERS = 400
SENT_ADDRESS_LETTERS = 4000
MOST_FRAMES_NAMED = 3
SHOWN_PATH_CHARS = 80
SHOWN_FIELD_CHARS = 40
SHOWN_VALUE_CHARS = 60
MOST_FIELDS_NAMED = 12
SHOWN_NAME_CHARS = 80
SHOWN_LABEL_CHARS = 170
SENDING_KINDS = frozenset({"button:submit", "input:submit", "input:image"})
CANNOT_SEE = ", and Arty couldn't see what would be sent with this"
NOT_DONE_UNSEEN = ("nothing was done: Arty couldn't see what would be sent with that, and a press that may pay, send or delete is refused then, not asked about. "
                   "Tell the owner so; they can do it by hand in the browser")
MOST_FIELDS_COMPARED = 200
HIDDEN_SECRET = "(hidden)"
LONG_SECRET = 4
HIDDEN_IN_THE_ADDRESS = " (the rest of that address stays hidden)"
MOST_CHANGES_NAMED = 6
FAILED_YESES = 2
NOT_AS_AGREED = re.compile(r"browser error: nothing was \w+: (?:that is no longer what the owner said yes to|the page or that item is not what it was)")
PAGE_KEEPS_CHANGING = ("I've pressed nothing and I've stopped asking: the page keeps changing by itself after you say yes. What changed: {what}. "
                       "You have to press it yourself in the browser. If you ask me for it again, I start from the beginning.")
CHANGED_UNNAMED = "something on the page that I can't name"
MOST_DRAWN_LETTERS = 300
KEY_SCRIPT_MARK = "data-arty-keys"
PRESS_SCRIPT_MARK = "data-arty-presses"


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


def taken_apart(text: str) -> str:
    kinds = [unicodedata.category(letter) for letter in text] + [""]
    starts = [at > 0 and kinds[at] == "Lu" and (kinds[at - 1] == "Ll" or kinds[at - 1] == "Lu" and kinds[at + 1] == "Ll") for at in range(len(text))]
    return "".join(f" {letter}" if is_start else letter for letter, is_start in zip(text, starts))


def without_its_ending(word: str) -> str:
    return next((word.removesuffix(ending) for ending in JOINED_ENDINGS.split() if word.endswith(ending) and word.removesuffix(ending) in ACTING_WORDS), word)


def readings(text) -> tuple[str, ...]:
    seen = undressed(text)
    alike = seen.translate(str.maketrans(LOOK_ALIKES))
    return tuple(re.sub(SPELLED_OUT, lambda spelled: re.sub(r"[^a-z]", "", spelled[0]), reading)
                 for reading in map(str.lower, (seen, alike, taken_apart(seen), taken_apart(alike))))


def words_of(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+", text)


ACTING_WORDS = frozenset(words_of(undressed(" ".join((*COMMIT_WORDS, *MONEY_WORDS, ACTS_IN_ENGLISH, ACTS_IN_OTHER_LANGUAGES, MORE_FORMS_OF_THEM))).lower()))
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
  const takenApart = (text) => text.replace(/(?<=\p{Ll})(?=\p{Lu})|(?<=\p{Lu})(?=\p{Lu}\p{Ll})/gu, ' ');
  const readings = (text) => { const seen = undressed(text), alike = swapped(seen, lookAlikes); return [seen, alike, takenApart(seen), takenApart(alike)]
    .map(reading => reading.toLowerCase().replace(/SPELLED_OUT/g, spelled => spelled.replace(/[^a-z]/g, ''))); };
  const joinedEndings = JOINED_ENDINGS;
  const isJoined = (word) => joinedEndings.some(ending => word.endsWith(ending) && actingWords.has(word.slice(0, -ending.length)));
  const wordsOf = (text) => text.match(/\p{L}+/gu) || [];
  const ownWords = (askingWords || []).flatMap(readings).map(word => wordsOf(word).join(' ')).filter(Boolean);
  const actIn = (text) => {
    for (const reading of readings(text)) {
      const words = wordsOf(reading), line = ` ${words.join(' ')} `;
      const found = words.find((word, at) => actingWords.has(word) || isJoined(word) || at && actingWords.has(words[at - 1] + word)) || actingParts.find(part => reading.includes(part))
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
  const readOnce = (known, node, read) => { if (!known.has(node)) known.set(node, read(node)); return known.get(node); };
  const formOf = (el) => el.form || el.closest('form');
  const partOf = (kind, part) => { const read = Object.getOwnPropertyDescriptor(kind.prototype, part).get; return (node) => read.call(node); };
  const [parentIn, documentOf, baseOf] = ['parentElement', 'ownerDocument', 'baseURI'].map(part => partOf(Node, part));
  const [slotOf, shadowOf, tagOf, languageOf] = ['assignedSlot', 'shadowRoot', 'localName', 'namespaceURI'].map(part => partOf(Element, part)), shadowHost = partOf(ShadowRoot, 'host');
  const rootOf = (node) => Node.prototype.getRootNode.call(node);
  const hostOf = (node) => { try { return shadowHost(rootOf(node)); } catch { return null; } };
  const isForm = (node) => tagOf(node) === 'form';
  const isAFrame = (node) => ['iframe', 'frame'].includes(tagOf(node));
  const isTheWholePage = (node) => ['body', 'html'].includes(tagOf(node));
  const told = (node, attribute) => Element.prototype.getAttribute.call(node, attribute);
  const allIn = (node, wanted) => Array.from((node.nodeType === 9 ? Document : node.nodeType === 11 ? DocumentFragment : Element).prototype.querySelectorAll.call(node, wanted));
  const parentOf = (node) => slotOf(node) || parentIn(node) || hostOf(node);
  let timeLeft = MOST_LOOK_MILLISECONDS, lookEnds = Infinity;
  const goOn = () => { if (performance.now() > lookEnds) throw new Error('the look took too long'); };
  const nodesAround = new Map(), wordsWritten = new Map();
  const around = (el) => readOnce(nodesAround, el, () => { const above = []; for (let node = parentOf(el); node; node = parentOf(node)) { goOn(); above.push(node); } return above; });
  const innerTextOf = partOf(HTMLElement, 'innerText'), isOfHtml = (node) => languageOf(node) === 'http://www.w3.org/1999/xhtml';
  const writtenIn = (node) => readOnce(wordsWritten, node, () => { goOn(); return isOfHtml(node) ? innerTextOf(node) : ''; });
  const usualName = (el) => tidy(el.getAttribute('aria-label') || (isSecret(el) ? '' : writtenIn(el) || el.value) || el.placeholder || el.title || el.getAttribute('name') || '');
  const nodesPointedAt = (el) => (told(el, 'aria-labelledby') || '').split(/\s+/).map(id => id && rootOf(el).querySelector('#' + CSS.escape(id))).filter(Boolean);
  const pointedAtBy = (el) => nodesPointedAt(el).map(node => node.innerText);
  const secretField = new RegExp(SECRET_FIELD, 'iu');
  const isACardNumber = (value) => {
    const digits = value.replace(/[\s.\-\u2010-\u2015_\/]/g, '');
    return /^\d{13,19}$/.test(digits) && Array.from(digits).reverse().reduce((sum, digit, at) => sum + (at % 2 ? [0, 2, 4, 6, 8, 1, 3, 5, 7, 9][digit] : Number(digit)), 0) % 10 === 0;
  };
  const isAnAccount = (text) => Array.from(text.replace(/ /g, '').replace(/^(.{4})(.*)$/, '$2$1')).reduce((rest, letter) => Number(`${rest}${parseInt(letter, 36)}`) % 97, 0) === 1;
  const cardNumbers = /(?<!\d)\d{13,19}(?!\d)|\d{4}(?:[\s.\-\u2010-\u2015_\/]{1,3}\d{4}){3}|\d{4}[\s.\-\u2010-\u2015_\/]{1,3}\d{6}[\s.\-\u2010-\u2015_\/]{1,3}\d{5}/g;
  const withoutCardNumbers = (text) => text.split(/(\b[A-Z]{2}\d{2}(?: ?[A-Z\d]{4}){2,7}(?: ?[A-Z\d]{1,3})?\b)/).map((part, at) => at % 2 && isAnAccount(part) ? part : part.replace(cardNumbers, digits => isACardNumber(digits) ? 'HIDDEN_SECRET' : digits)).join('');
  const holdsACardNumber = (value) => isACardNumber(value) || withoutCardNumbers(value) !== value;
  const labelsOf = (el) => Array.from(el.labels || []).map(label => shownIn(label).replace(Node.prototype.contains.call(label, el) && shownIn(el) || '\n', ''));
  const namesRead = (el) => [...['autocomplete', 'placeholder', 'aria-label', 'title'].map(kind => told(el, kind)), ...pointedAtBy(el), ...labelsOf(el)].join('\n');
  const namesInside = (el) => [told(el, 'name'), told(el, 'id')].join('\n');
  const namesGiven = (el) => [namesInside(el), namesRead(el)].join('\n');
  const secrets = new Map();
  const saysASecret = (names) => [names, takenApart(names).replace(/[_\d.-]+/g, ' ')].some(said => secretField.test(said));
  const isATickedPart = (el) => /^(?:checkbox|radio|switch)$/.test(told(el, 'role') || '');
  const saysOnlyItsName = (el) => !seenIn(el) || namesGiven(el).split('\n').map(tidy).includes(seenIn(el));
  const holdsText = (el) => isTypedIn(el) || el.matches(fields) && isAValue(el) && !isATick(el) && !(isATickedPart(el) && saysOnlyItsName(el));
  const saidIn = (el) => el.tagName === 'SELECT' ? Array.from(el.options).flatMap(option => [option.value, option.text]) : [typeof el.value === 'string' ? el.value : writtenIn(el)];
  const isReadAsAnAmount = (el) => amountField.test(namesRead(el)) && saidIn(el).every(isAMoneyValue);
  const isSecret = (el) => holdsText(el) && readOnce(secrets, el, () => el.type === 'password' || saidIn(el).some(holdsACardNumber) || saysASecret(namesRead(el)) || saysASecret(namesInside(el)) && !isReadAsAnAmount(el));
  const drawnByStyle = (el) => [el, ...el.querySelectorAll('*')].slice(0, 30).flatMap(node => ['::before', '::after'].map(part => (/^"(.*)"$/.exec(getComputedStyle(node, part).content) || [])[1] || ''))
    .filter(text => saysAWord(tidy(text)));
  const saidNames = (el) => {
    const pictures = Array.from(el.querySelectorAll('img[alt], [aria-label], svg title, [title]')).flatMap(node => [node.getAttribute('alt'), node.getAttribute('aria-label'), node.getAttribute('title'), node.tagName === 'title' ? node.textContent : '']);
    const labels = Array.from(el.labels || []).map(node => node.innerText);
    return [el.getAttribute('aria-label'), ...pointedAtBy(el), ...labels, el.innerText, isButton(el) ? el.value : '', el.getAttribute('alt'), ...pictures, el.title, ...drawnByStyle(el)]
      .map(tidy).filter(Boolean);
  };
  const nameOf = (el) => fitToShow([el, ...nodesPointedAt(el), ...Array.from(el.labels || [])], wholeNameOf(el));
  const wholeNameOf = (el) => {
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
  const isFaded = (node, el) => { for (; node && node !== el; node = parentOf(node)) if (getComputedStyle(node).opacity === '0') return true; return false; };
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
  const itemsOfForms = new Map(), itemsIn = new Map();
  const inForm = (form) => readOnce(itemsOfForms, form, () => readOnce(itemsIn, rootOf(form), root => allIn(root, 'input, button, textarea, select, [role=button]')).filter(el => formOf(el) === form));
  const isSubmitter = (el) => ['BUTTON', 'INPUT'].includes(el.tagName) && ['submit', 'image'].includes(el.type);
  const enterButtons = new Map(), searchForms = new Map();
  const pressedByEnter = (form) => readOnce(enterButtons, form, buttonsForEnter);
  const buttonsForEnter = (form) => {
    const senders = inForm(form).filter(isSubmitter), usable = senders.findIndex(el => !el.matches(':disabled'));
    return senders.length ? senders.slice(0, usable < 0 ? senders.length : usable + 1) : inForm(form).filter(isButton);
  };
  const leadsTo = (given) => { try { return new URL(given, document.baseURI); } catch { return null; } };
  const plainAddress = (text) => { let plain = text, before; do { before = plain; plain = decodeURIComponent(before); } while (plain !== before); return plain; };
  const addressActs = (given) => {
    if (given === null) return false;
    const url = leadsTo(given);
    if (!url) return true;
    try {
      const words = plainAddress((url.pathname + url.search + url.hash).replace(/\+/g, ' '));
      return !!actIn(words) || readings(words).flatMap(wordsOf).some(word => actsInAnAddress.has(word));
    } catch { return true; }
  };
  const isOfThisSite = (given) => given === null || (!!leadsTo(given) && leadsTo(given).origin === location.origin);
  const attributesOf = (node) => Element.prototype.getAttributeNames.call(node);
  const sendsByItself = (node) => attributesOf(node).some(name => /^(?:data-)?hx-|^(?:up|ng|v-on|x-on|wire)[:-]|^[@(]|^data-(?:method|confirm|remote|turbo-method|action|ajax)$|^(?:jsaction|download|ping)$/.test(name));
  const hasAScript = (node) => attributesOf(node).some(name => /^on(?!load|error)|^KEY_SCRIPT_MARK$/.test(name));
  const pressRunsAScript = (node) => attributesOf(node).some(name => /^on(?:click|auxclick|mouse(?:down|up)|pointer(?:down|up)|touch|submit)|^PRESS_SCRIPT_MARK$/.test(name)) || sendsByItself(node);
  const listOrForm = 'ul, ol, dl, menu, table, form, [role=list], [role=listbox], [role=menu], [role=table], [role=grid], [role=tree], [role=feed], [role=form], [role=search]';
  const pressables = new Map();
  const holdsThePage = (node) => isTheWholePage(node) || !!parentOf(node) && tagOf(parentOf(node)) === 'body' && !attributesOf(node).some(name => name.startsWith('on'))
    && readOnce(pressables, node, () => allIn(node, pressable).length) > 1;
  const aroundOnThePage = (el) => around(el).filter(node => !holdsThePage(node));
  const upToItsList = (el) => { const above = aroundOnThePage(el), end = above.findIndex(node => Element.prototype.matches.call(node, listOrForm)); return end < 0 ? above : above.slice(0, end + 1); };
  const isInside = (el) => around(el).some(node => !isForm(node) && node.matches(pressable)) || !!el.querySelector(pressable);
  const posts = (form) => !/^(?:get)?$/i.test((told(form, 'method') || '').trim());
  const isInAPostingForm = (el) => [formOf(el), ...around(el).filter(isForm)].some(form => !!form && posts(form)) || el.hasAttribute('formmethod');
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
  const boxActs = (box) => [shownIn(box), told(box, 'aria-label'), ...pointedAtBy(box)].some(words => actIn(words));
  const isADialog = (node) => /^(?:alert)?dialog$/.test(told(node, 'role') || '') || told(node, 'aria-modal') === 'true' || tagOf(node) === 'dialog';
  const opensAPage = (el) => {
    if (!isPlainLink(el) || !isOfThisSite(el.getAttribute('href')) || hasAScript(el) || [el, ...upToItsList(el), ...el.querySelectorAll('*')].some(pressRunsAScript) || aroundOnThePage(el).some(sendsByItself) || around(el).some(node => isADialog(node) && boxActs(node))) return false;
    const url = leadsTo(el.getAttribute('href'));
    return url.pathname + url.search !== location.pathname + location.search && (saidNames(el).some(saysAWord) || turnsAPage(url));
  };
  const isSearchForm = (form) => readOnce(searchForms, form, onlySearches);
  const onlySearches = (form) => {
    const items = inForm(form), pressed = pressedByEnter(form), isMade = (el) => isTypedIn(el) && (el.type === 'search' || el.getAttribute('role') === 'searchbox');
    const isMarked = items.some(isMade) || [form, ...around(form)].some(node => told(node, 'role') === 'search' || !isForm(node) && node.tagName === 'SEARCH');
    const isPlain = (el) => !['password', 'file'].includes(el.type) && !['formaction', 'formmethod', 'formtarget'].some(kind => el.hasAttribute(kind));
    const says = (el) => el.type === 'hidden' ? [el.getAttribute('name') + ' ' + el.value] : isButton(el) ? saidNames(el) : [];
    return isMarked && !posts(form) && isOfThisSite(told(form, 'action')) && !addressActs(told(form, 'action')) && !hasAScript(form) && ![form, ...aroundOnThePage(form), ...pressed].some(pressRunsAScript)
      && items.every(el => isPlain(el) && !says(el).some(name => actIn(name))) && pressed.every(el => !isMisread(el) && !isForeign(el) && saidNames(el).every(name => searchName.test(name)));
  };
  const isSearchField = (el) => isTypedIn(el) && ['INPUT', 'TEXTAREA'].includes(el.tagName) && !!el.form && isSearchForm(el.form) && !hasKeyScript(el);
  const hasKeyScript = (el) => attributesOf(el).some(name => /^onkey|^KEY_SCRIPT_MARK$/.test(name));
  const searches = (el) => isSubmitter(el) && !!formOf(el) && pressedByEnter(formOf(el)).includes(el) && isSearchForm(formOf(el));
  const staysHere = (el) => el.tagName !== 'A' || !!leadsTo(el.getAttribute('href') || '') && leadsTo(el.getAttribute('href') || '').href.split('#')[0] === location.href.split('#')[0];
  const expands = (el) => /^(?:true|false)$/.test(el.getAttribute('aria-expanded') || '') && el.tagName !== 'INPUT' && !(isSubmitter(el) && formOf(el)) && staysHere(el);
  const closesABox = (el) => {
    const box = around(el).find(node => /^(?:dialog|alertdialog|banner)$/.test(told(node, 'role') || '') || told(node, 'aria-modal') === 'true'), names = saidNames(el);
    return !!box && !boxActs(box) && isButton(el) && el.tagName !== 'A' && !formOf(el) && names.length > 0 && names.every(name => closeName.test(name))
      && Array.from(box.querySelectorAll(pressable)).every(other => other === el || (opensAPage(other) && mayGoAhead(other)));
  };
  const mayGoAhead = (el) => !isMisread(el) && !isForeign(el) && !isInside(el) && !isInAPostingForm(el) && !tellsAnAct(el);
  const freely = new Map();
  const goesAhead = (el) => readOnce(freely, el, whyItGoesAhead);
  const whyItGoesAhead = (el) => {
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
  const pageIn = (frame) => { const inner = frame.contentDocument; return inner && inner.body ? inner : null; };
  const focusIn = (at) => shadowOf(at) ? shadowOf(at).activeElement : isAFrame(at) && pageIn(at) ? pageIn(at).activeElement : null;
  const innermost = (start) => { let at = start; for (let inner = at && focusIn(at); inner; inner = focusIn(at)) at = inner; return at; };
  const enterHere = (at, isForced, isSpace) => {
    while (at && at.shadowRoot && at.shadowRoot.activeElement) at = at.shadowRoot.activeElement;
    if (!at || at === document.body || at === document.documentElement || ['IFRAME', 'FRAME', 'VIDEO', 'AUDIO'].includes(at.tagName)) return '';
    if (isTypedIn(at)) return isSpace ? '' : isForced && at.form && !isSearchField(at) ? enterPresses(pressedByEnter(at.form)) : enterMark(at);
    return goesAhead(at) ? '' : at.matches(controls) ? enterPresses([at]) : '?';
  };
  const wordsShown = new Map(), wordsSeen = new Map(), usualNames = new Map(), speaking = new Map(), holders = new Map(), sameNamed = new Map(), timesHeld = new Map();
  const shownIn = (node) => readOnce(wordsShown, node, () => tidy(writtenIn(node)));
  const siteOf = (frame) => { const url = leadsTo(told(frame, 'src') || 'about:blank'); return url && url.host || 'no address'; };
  const unread = (frame) => `a frame of ${siteOf(frame)} CANNOT_BE_READ`;
  const isDrawn = (node) => { const box = node.getBoundingClientRect(); return box.width > 2 && box.height > 2 && getComputedStyle(node).visibility === 'visible' && !isFaded(node, null); };
  const holdersIn = (root) => readOnce(holders, root, () => allIn(root, '*').filter(node => shadowOf(node) || isAFrame(node)));
  const holdersBelow = (node) => holdersIn(rootOf(node)).filter(holder => holder === node || Node.prototype.contains.call(node, holder));
  const heldBy = (holder) => shadowOf(holder) ? Array.from(shadowOf(holder).childNodes) : pageIn(holder) ? [pageIn(holder).body] : [];
  const isLeftOut = (node) => ['style', 'script', 'template', 'link'].includes(tagOf(node)) || getComputedStyle(node).display === 'none';
  const wordsOrNode = (node) => node.nodeType === 3 ? node.data : node.nodeType !== 1 || isLeftOut(node) ? '' : node;
  const partsHeld = new Map();
  const partsIn = (node) => readOnce(partsHeld, node, () => holdersBelow(node).flatMap(holder => isAFrame(holder) && !pageIn(holder) ? isDrawn(holder) ? [unread(holder)] : [] : heldBy(holder).map(wordsOrNode)));
  const seenIn = (node) => {
    const waiting = [node];
    while (waiting.length) {
      goOn();
      const next = waiting[waiting.length - 1], unknown = partsIn(next).filter(part => typeof part !== 'string' && !wordsSeen.has(part));
      if (unknown.length) { for (const part of unknown) waiting.push(part); continue; }
      wordsSeen.set(next, tidy([shownIn(next), ...partsIn(next).map(part => typeof part === 'string' ? part : wordsSeen.get(part))].join(' ')));
      waiting.pop();
    }
    return wordsSeen.get(node);
  };
  const everyOne = (node, wanted) => {
    const found = [], waiting = [node];
    while (waiting.length) {
      goOn();
      const next = waiting.pop(), held = (next.nodeType === 1 ? holdersBelow(next) : holdersIn(next)).flatMap(heldBy).filter(inner => inner.nodeType === 1);
      if (next !== node && Element.prototype.matches.call(next, wanted)) found.push(next);
      for (const inner of allIn(next, wanted)) found.push(inner);
      for (const inner of held.reverse()) waiting.push(inner);
    }
    return found;
  };
  const saysMoreThanButtons = (node) => readOnce(speaking, node, () => {
    const buttons = everyOne(node, 'button, [role=button]').map(seenIn);
    return saysAWord(buttons.reduce((left, words) => left.replace(words, ' '), seenIn(node)));
  });
  const itemRows = 'li, tr, article, dialog, [role=row], [role=listitem], [role=article], [role=option], [role=treeitem], [role=dialog], [role=alertdialog]';
  const itemsNamed = (page, tag) => readOnce(readOnce(sameNamed, page, () => new Map()), tag, () => {
    const named = new Map();
    for (const node of everyOne(page, CSS.escape(tag)).filter(node => documentOf(node) === page)) readOnce(named, readOnce(usualNames, node, usualName), () => []).push(node);
    return named;
  });
  const timesIn = (twins) => readOnce(timesHeld, twins, () => {
    const times = new Map();
    for (const twin of twins) for (const node of around(twin)) times.set(node, (times.get(node) || 0) + 1);
    return times;
  });
  const itemAround = (el) => {
    const above = around(el).filter(node => !isTheWholePage(node)), twins = itemsNamed(documentOf(el), tagOf(el)).get(readOnce(usualNames, el, usualName)) || [];
    if (twins.length < 2) return above.find(node => Element.prototype.matches.call(node, itemRows) && saysMoreThanButtons(node)) || above.find(saysMoreThanButtons);
    const shared = above.findIndex(node => timesIn(twins).get(node) > 1), own = shared < 0 ? above[above.length - 1] : above[shared - 1];
    return own && saysMoreThanButtons(own) ? own : above[shared];
  };
  const frameAround = (el) => { try { return documentOf(el).defaultView.frameElement; } catch { return null; } };
  const writtenSecrets = new Map();
  const isWithin = (el, node) => { for (let at = el; at; at = frameAround(at)) if (at === node || around(at).includes(node)) return true; return false; };
  const secretsWrittenIn = (node) => readOnce(writtenSecrets, documentOf(node), () => everyOne(documentOf(node).body, fields).filter(el => !['INPUT', 'TEXTAREA'].includes(el.tagName) && isSecret(el)))
    .filter(el => isWithin(el, node));
  const asWritten = (text) => text.replace(/[\\^$.*+?()[\]{}|\/]/g, '\\$&');
  const textBeside = (el, step) => {
    const walker = documentOf(el).createTreeWalker(rootOf(el), NodeFilter.SHOW_TEXT), place = documentOf(el).createRange();
    walker.currentNode = el;
    for (let text = walker[step](); text; text = walker[step]()) {
      goOn();
      place.selectNode(text);
      if (!Node.prototype.contains.call(el, text) && place.getClientRects().length) return text.data.replace(/\p{Cf}/gu, '');
    }
    return '';
  };
  const wordsHolding = (el) => {
    const secret = asWritten(seenIn(el));
    if (seenIn(el).length >= LONG_SECRET) return new RegExp(`(?<![\\p{L}\\p{N}])[\\p{L}\\p{N}]*${secret}[\\p{L}\\p{N}]*`, 'gu');
    const [before] = textBeside(el, 'previousNode').match(/\S{0,20}$/), [after] = textBeside(el, 'nextNode').match(/^\S{0,20}/);
    const starts = '(?<![\\p{L}\\p{N}]|\\p{N}[.,])' + (before && `|(?<=${asWritten(before)})`), ends = '(?![\\p{L}\\p{N}]|[.,]\\p{N})' + (after && `|(?=${asWritten(after)})`);
    return new RegExp(`(?:${starts})${secret}(?:${ends})`, 'giu');
  };
  const longestFirst = (secrets) => secrets.sort((one, other) => seenIn(other).length - seenIn(one).length);
  const fitToShow = (nodes, words) => withoutCardNumbers(longestFirst(nodes.flatMap(secretsWrittenIn).filter(seenIn)).reduce((left, secret) => left.replace(wordsHolding(secret), 'HIDDEN_SECRET'), words));
  const withoutSecrets = (node) => fitToShow([node], seenIn(node));
  const boxAround = (el) => isAFrame(el) ? el : itemAround(el) || (frameAround(el) ? documentOf(el).body : null);
  const wordsAround = (el) => { const box = boxAround(el); return box ? withoutSecrets(box) : ''; };
  const identityOf = (node) => {
    const things = globalThis.artyThings = globalThis.artyThings || new WeakMap();
    return readOnce(things, node, () => Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-'));
  };
  const goesTo = (el) => {
    const form = formOf(el), sender = isSubmitter(el) ? el : form && pressedByEnter(form).slice(-1)[0];
    const given = (own, ofTheForm) => sender && sender.hasAttribute(own) ? sender.getAttribute(own) : form ? told(form, ofTheForm) : null;
    return [given('formaction', 'action'), given('formmethod', 'method'), el.getAttribute('href')].map((said, at) => said === null || at === 1 || !leadsTo(said) ? said : leadsTo(said).href);
  };
  const shownAddress = (address) => {
    const url = leadsTo(address);
    if (!url) return 'an address nobody can read';
    return url.host ? `${url.protocol}//${url.host}${url.pathname.replace(/;[^\/]*/g, '')}` : /^(?:mailto|tel|sms):$/.test(url.protocol) ? url.protocol + url.pathname : url.protocol;
  };
  const addressSent = (el) => {
    const [to, , link] = goesTo(el), whole = (formOf(el) ? to : link) || '', shown = whole && shownAddress(whole);
    return {to: firstLetters(shown, SENT_ADDRESS_LETTERS), ...(shown === whole ? {} : {toStamp: stampOf(el, whole, 'artyAddresses')})};
  };
  const stampOf = (node, said, kind = 'artyStamps') => {
    const stamps = globalThis[kind] = globalThis[kind] || new WeakMap(), kept = stamps.get(node);
    if (!kept || kept.said !== said) stamps.set(node, {said, stamp: crypto.getRandomValues(new Uint32Array(4)).join('-')});
    return stamps.get(node).stamp;
  };
  const choices = '[role=combobox], [role=listbox], [role=radio], [role=checkbox], [role=switch], [role=slider], [role=spinbutton], [aria-haspopup=listbox]';
  const fields = `input, textarea, select, [contenteditable]:not([contenteditable=false]), [role=textbox], ${choices}, output`;
  const isATick = (el) => el.tagName === 'INPUT' && ['checkbox', 'radio'].includes(el.type);
  const isUnseenField = (el) => el.tagName === 'INPUT' && el.type === 'hidden';
  const isASlider = (el) => el.tagName === 'INPUT' && el.type === 'range' || told(el, 'role') === 'slider';
  const isAValue = (el) => !(el.tagName === 'INPUT' && buttonTypes.includes(el.type));
  const valueIn = (el) => {
    if (isATick(el)) return el.checked ? 'ticked' : '';
    if (el.tagName === 'INPUT' && el.type === 'file') return Array.from(el.files).map(file => file.name).join(', ');
    if (el.tagName === 'SELECT') return Array.from(el.selectedOptions).map(option => tidy(option.text)).join(', ');
    if (['INPUT', 'TEXTAREA', 'OUTPUT'].includes(el.tagName)) return tidy(el.value);
    if (['aria-checked', 'aria-pressed'].some(kind => told(el, kind) !== null)) return ['aria-checked', 'aria-pressed'].some(kind => told(el, kind) === 'true') ? 'ticked' : '';
    return seenIn(el) || tidy(told(el, 'aria-valuenow') || told(el, 'aria-valuetext'));
  };
  const saidBeside = (el, value) => [...new Set(['aria-valuenow', 'aria-valuetext'].map(kind => tidy(told(el, kind) || '')))].filter(said => said && said !== value).join(', ');
  const wholeValueOf = (el) => [told(el, 'name'), el.type, el.value, el.checked, valueIn(el), saidBeside(el, valueIn(el)), el.matches(':disabled'),
    el.tagName === 'SELECT' ? Array.from(el.selectedOptions).map(option => option.value) : null,
    el.tagName === 'INPUT' && el.type === 'file' ? Array.from(el.files).map(file => [file.name, file.size, file.lastModified]) : null];
  const fieldName = (el) => fitToShow([...nodesPointedAt(el), ...Array.from(el.labels || [])], wholeFieldName(el));
  const wholeFieldName = (el) => {
    const said = [...labelsOf(el), ...pointedAtBy(el), told(el, 'aria-label'), told(el, 'placeholder'), told(el, 'title'), told(el, 'name'), 'a field without a name'];
    return said.map(tidy).find(Boolean);
  };
  const cleaned = (text) => tidy(text.replace(/[LETTERS_NOBODY_SEES]/gu, ' ')), brief = (text) => firstLetters(withoutCardNumbers(cleaned(text)), SENT_LETTERS);
  const sized = (value) => ({value: brief(value), letters: Array.from(cleaned(value)).length}), stampOfField = (el) => stampOf(el, JSON.stringify(wholeValueOf(el)));
  const mayBeShown = (el) => !isUnseenField(el) && !isSecret(el);
  const [amountField, receiverField] = [AMOUNT_FIELD, RECEIVER_FIELD].map(words => new RegExp(words, 'iu'));
  const isAMoneyValue = (value) => /\d/.test(value) && /^[\p{Sc}\s\d.,'+-]*(?:[A-Z]{3}|\p{Sc})?$/u.test(value);
  const holderOf = (el) => formOf(el) || around(el).find(node => isForm(node) || told(node, 'role') === 'form' || isADialog(node)) || documentOf(el).body;
  const heldFields = new Map(), heldFrames = new Map(), stampsNow = new Map();
  const fieldsOf = (holder) => readOnce(heldFields, holder, () => {
    const found = [...new Set([...(isForm(holder) ? inForm(holder).filter(el => el.matches(fields)) : []), ...everyOne(holder, fields)])].filter(isAValue);
    const plays = tagOf(holder) === 'body' && !!holder.querySelector('video, audio');
    return found.filter(el => !(plays && isASlider(el))).map(el => { goOn(); return {el, whole: wholeValueOf(el), value: valueIn(el), isLeftOut: el.matches(':disabled')}; });
  });
  const framesOf = (holder) => readOnce(heldFrames, holder, () => everyOne(holder, 'iframe, frame').filter(node => !pageIn(node) && isDrawn(node)));
  const elementsOf = partOf(HTMLFormElement, 'elements'), heldParts = new Map();
  const isUnreadable = (node) => !shadowOf(node) && Element.prototype.matches.call(node, ':defined') && isDrawn(node) && !saysAWord(seenIn(node)) && !allIn(node, `${fields}, ${pressable}, img, svg, canvas`).length;
  const partsUnread = (holder) => readOnce(heldParts, holder, () => {
    const keepsItsValue = new Set(isForm(holder) ? Array.from(elementsOf(holder)).map(tagOf).filter(tag => tag.includes('-')) : []);
    return [...new Set([...keepsItsValue, ...everyOne(holder, '*').filter(node => tagOf(node).includes('-') && isUnreadable(node)).map(tagOf)])];
  });
  const sendsNothing = (el) => ['opens-a-page', 'expands', 'closes-a-box'].includes(goesAhead(el)) || isPlainLink(el) && !pressRunsAScript(el) && !hasAScript(el);
  const rankOf = ({el, value}) => {
    const names = isATick(el) ? fieldName(el) : namesGiven(el), holdsANumber = /\p{N}/u.test(isATick(el) ? names : value);
    return isSecret(el) ? 3 : holdsANumber && amountField.test(names) ? 0 : isAMoneyValue(value) || isATick(el) && holdsANumber ? 1 : receiverField.test(names) ? 2 : 3;
  };
  const partSent = (field) => {
    const {el, value} = field, rank = rankOf(field);
    return {name: brief(fieldName(el)), isFirst: rank < 3, ...(mayBeShown(el) ? {...sized(value), beside: brief(saidBeside(el, value))} : {isSecret: true}),
      isDrawn: isATick(el) || isDrawn(el)};
  };
  const sentWith = (el) => {
    if (sendsNothing(el)) return null;
    const holder = holderOf(el), full = fieldsOf(holder).filter(field => field.el !== el && field.value && !field.isLeftOut);
    const shown = full.filter(field => !isUnseenField(field.el)), ranked = shown.map(field => [rankOf(field), field]).sort(([one], [other]) => one - other).map(([, field]) => field);
    const sites = [...new Set(framesOf(holder).map(siteOf))], parts = partsUnread(holder);
    return {...addressSent(el), fields: ranked.slice(0, MOST_FIELDS_NAMED).map(partSent), more: Math.max(0, shown.length - MOST_FIELDS_NAMED),
      hidden: full.length - shown.length, frames: sites.slice(0, MOST_FRAMES_NAMED).map(site => firstLetters(site, SENT_LETTERS)), moreFrames: Math.max(0, sites.length - MOST_FRAMES_NAMED),
      parts: parts.slice(0, MOST_FRAMES_NAMED).map(tag => firstLetters(tag, SENT_LETTERS)), moreParts: Math.max(0, parts.length - MOST_FRAMES_NAMED)};
  };
  const detailOf = (el) => {
    const kept = sendsNothing(el) ? [] : fieldsOf(holderOf(el)).filter(field => field.el !== el && !field.isLeftOut);
    return {name: shownName(el), ...addressSent(el), words: firstLetters(wordsAround(el), SENT_ADDRESS_LETTERS),
      fields: kept.slice(0, MOST_FIELDS_COMPARED).map(({el: field, value}) => ({name: brief(fieldName(field)), ...(mayBeShown(field) ? sized(value) : {stamp: stampOfField(field)})}))};
  };
  const stampOfAll = (holder) => readOnce(stampsNow, holder, () => stampOf(holder, JSON.stringify([fieldsOf(holder).map(({whole}) => whole), framesOf(holder).map(frame => told(frame, 'src'))])));
  const pressedAlong = (el) => isButton(el) ? [el] : formOf(el) ? pressedByEnter(formOf(el)) : [];
  const valuesNow = (el) => sendsNothing(el) ? null
    : [stampOfAll(holderOf(el)), pressedAlong(el).map(button => [...['name', 'formaction', 'formmethod'].map(kind => told(button, kind)), button.value, button.matches(':disabled')])];
  const layerOf = (el) => {
    const page = documentOf(el);
    return [identityOf(page), identityOf(el), page.defaultView.location.href, pressKind(el), stampOf(el, JSON.stringify([...saidNames(el), usualName(el)]), 'artyNames'), stampOf(el, seenIn(boxAround(el) || el), 'artyWords'), seenIn(boxAround(el) || el).includes("CANNOT_BE_READ") ? "CANNOT_BE_READ" : '', wordsAround(el), goesTo(el), baseOf(el), isTypedIn(el) ? '' : withoutSecrets(el),
      isAFrame(el) ? told(el, 'src') : null, valuesNow(el), secretsWrittenIn(boxAround(el) || el).map(stampOfField)];
  };
  const lookedAt = (el) => {
    const outside = [];
    for (let inner = el, frame = frameAround(el); frame; inner = frame, frame = frameAround(frame)) { goOn(); outside.push([withoutSecrets(documentOf(inner).body), stampOf(documentOf(inner).body, seenIn(documentOf(inner).body), 'artyFrames'), layerOf(frame)]); }
    return JSON.stringify([...layerOf(el), outside]);
  };
  const lookOver = (el, isMeant = false) => {
    const start = performance.now();
    lookEnds = start + timeLeft;
    try {
      return {looked: lookedAt(el), around: wordsAround(el), sent: sentWith(el), ...(isMeant ? {detail: detailOf(el)} : {})};
    } catch { return null; } finally {
      lookEnds = Infinity;
      timeLeft -= performance.now() - start;
    }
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
                        ("JOINED_ENDINGS", in_js(JOINED_ENDINGS.split())), ("DRESSED_LETTERS", json.dumps(DRESSED)), ("LOOK_ALIKES", json.dumps(LOOK_ALIKES)), ("KNOWN_LANGUAGES", in_js(KNOWN_LANGUAGES.split())),
                        ("SEARCH_WORDS", SEARCH_WORDS), ("CLOSE_WORDS", CLOSE_WORDS), ("PAGE_NUMBERS", PAGE_NUMBERS), ("LETTERS_NOBODY_SEES", LETTERS_NOBODY_SEES),
                        ("SPELLED_OUT", SPELLED_OUT), ("LOGS_OUT", LOGS_OUT), ("MOST_DRAWN_LETTERS", str(MOST_DRAWN_LETTERS)),
                        ("SHOWN_NAME_CHARS", str(SHOWN_NAME_CHARS)), ("SECRET_FIELD", json.dumps(SECRET_FIELD)), ("CANNOT_BE_READ", CANNOT_BE_READ), ("HIDDEN_SECRET", HIDDEN_SECRET), ("LONG_SECRET", str(LONG_SECRET)),
                        ("AMOUNT_FIELD", json.dumps(AMOUNT_FIELD)), ("RECEIVER_FIELD", json.dumps(RECEIVER_FIELD)),
                        ("MOST_LOOK_MILLISECONDS", str(MOST_LOOK_MILLISECONDS)), ("SENT_LETTERS", str(SENT_LETTERS)), ("SENT_ADDRESS_LETTERS", str(SENT_ADDRESS_LETTERS)), ("MOST_FRAMES_NAMED", str(MOST_FRAMES_NAMED)),
                        ("MOST_FIELDS_NAMED", str(MOST_FIELDS_NAMED)), ("MOST_FIELDS_COMPARED", str(MOST_FIELDS_COMPARED)), ("KEY_SCRIPT_MARK", KEY_SCRIPT_MARK), ("PRESS_SCRIPT_MARK", PRESS_SCRIPT_MARK)):
    NAMES_JS = NAMES_JS.replace(constant, value)
MARK_SCRIPTS_JS = f"""document.querySelectorAll('input, textarea, [contenteditable=true]').forEach(el => {{
  if (['onkeydown', 'onkeypress', 'onkeyup'].some(kind => el[kind])) el.setAttribute('{KEY_SCRIPT_MARK}', '');
}});
{{
  const kinds = ['onclick', 'onauxclick', 'onmousedown', 'onmouseup', 'onpointerdown', 'onpointerup', 'ontouchstart', 'ontouchend', 'onsubmit'];
  const mark = (node) => Element.prototype.setAttribute.call(node, '{PRESS_SCRIPT_MARK}', '');
  document.querySelectorAll('*').forEach(node => {{ if (kinds.some(kind => node[kind])) mark(node); }});
  if ([window, document].some(node => kinds.some(kind => node[kind]))) mark(document.documentElement);
}}"""


def tells_an_act(text, own_words=()) -> bool:
    own = [" ".join(words_of(reading)) for word in own_words for reading in readings(word)]
    for reading in readings(text):
        words = words_of(reading)
        line = f" {' '.join(words)} "
        pairs = {first + second for first, second in zip(words, words[1:])}
        if ACTING_WORDS & {*words, *pairs, *map(without_its_ending, words)} or any(part in reading for part in ACTING_PARTS) or re.search(LOGS_OUT, line) or any(f" {word} " in line for word in own if word):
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


def mark_of(looked: str) -> str:
    return hashlib.sha256(looked.encode("utf-8", "surrogateescape")).hexdigest()[:MARK_LETTERS]


def with_the_frames(looked: str, addresses) -> str:
    return looked + json.dumps(sorted(addresses)) if CANNOT_BE_READ in looked else looked


def shortened(words: str) -> str:
    return words if len(words) <= SHOWN_NAME_CHARS else f"{words[:SHOWN_NAME_CHARS]}... ({len(words)} characters)"


def seen_letter(letter: str) -> str:
    if letter.isspace() or letter in LOOKS_BLANK:
        return " "
    if letter in UNSEEN_LETTERS or unicodedata.category(letter) in (*UNSEEN_CATEGORIES, "Cs"):
        return ""
    return "'" if letter in ENDS_A_QUOTE else letter


def one_line(text) -> str:
    return " ".join("".join(map(seen_letter, str(text or ""))).split())


def quoted(text, most: int = SHOWN_LABEL_CHARS, marks: str = '""') -> str:
    line = one_line(text)
    return f"{marks[0]}{line if len(line) <= most else line[:most].rstrip() + '...'}{marks[1]}"


def shown_place(url: str) -> str:
    try:
        there = urlsplit(url)
        host = f"{(there.hostname or '').lower()}{f':{there.port}' if there.port else ''}"
    except ValueError:
        return ""
    if host and there.scheme == "http":
        host = f"http://{host}"
    if not host or there._replace(scheme="", netloc="").geturl() in ("", "/"):
        return host
    if len(there.path) <= SHOWN_PATH_CHARS and not there.query and not there.fragment:
        return f"{host}{there.path}"
    return f"{host}{there.path[:SHOWN_PATH_CHARS]}... (address {hashlib.sha256(url.encode('utf-8', 'surrogateescape')).hexdigest()[:12]})"


def shown_value(field: dict, most: int) -> str:
    length = field.get("letters") if isinstance(field.get("letters"), int) else 0
    return quoted(field.get("value"), most) + (f" ({length} characters)" if length > most else "")


def told_field(field: dict) -> str:
    name = quoted(field.get("name"), SHOWN_FIELD_CHARS)
    if field.get("isSecret"):
        return f"{name} filled in"
    beside = f" (the page calls it {quoted(field['beside'], SHOWN_VALUE_CHARS)})" if field.get("beside") else ""
    return f"{shown_value(field, SHOWN_VALUE_CHARS)}{beside} as {name}{'' if field.get('isDrawn') else ' (not drawn on the page)'}"


def fields_in(sent: dict, is_first: bool) -> list[str]:
    fields = sent.get("fields") if isinstance(sent.get("fields"), list) else []
    return [told_field(field) for field in fields if isinstance(field, dict) and bool(field.get("isFirst")) == is_first]


def what_counts_first(page: str, sent: dict, is_unseen: bool = False) -> str:
    to = str(sent.get("to") or "")
    goes_to = (shown_place(to) or quoted(to, SHOWN_VALUE_CHARS)) if to else ""
    fields, rest = fields_in(sent, True), HIDDEN_IN_THE_ADDRESS if sent.get("toStamp") else ""
    return f"on {page}" + (CANNOT_SEE if is_unseen else "") + (f", sent to {goes_to}{rest}" if goes_to and (rest or goes_to != page) else "") + (f", with {', '.join(fields)}" if fields else "")


def what_else_goes(sent: dict) -> str:
    counted = [f"{sent[kind]} {word}" for kind, word in (("more", "more"), ("hidden", "hidden")) if isinstance(sent.get(kind), int) and sent[kind] > 0]
    frames = [f"a frame of {quoted(site, SHOWN_FIELD_CHARS)} {CANNOT_BE_READ}" for site in sent.get("frames") or []]
    more_frames = [f"{sent['moreFrames']} more such frames"] if sent.get("moreFrames") else []
    parts = [f"a part {quoted(tag, SHOWN_FIELD_CHARS)} {CANNOT_BE_READ}" for tag in sent.get("parts") or []]
    more_parts = [f"{sent['moreParts']} more such parts"] if sent.get("moreParts") else []
    return ", ".join([*fields_in(sent, False), *counted, *frames, *more_frames, *parts, *more_parts])


def from_and_to(before: str, now: str) -> str:
    return " ".join(f"{word} {shown_value({'value': text, 'letters': len(str(text or ''))}, SENT_LETTERS)}" for word, text in (("from", before), ("to", now)))


def changed_words(before: str, now: str) -> str:
    was, is_now = before.split(), now.split()
    start = len(os.path.commonprefix([was, is_now]))
    alike = len(os.path.commonprefix([was[start:][::-1], is_now[start:][::-1]]))
    return from_and_to(" ".join(was[start:len(was) - alike]), " ".join(is_now[start:len(is_now) - alike]))


def fields_by_name(detail: dict) -> dict:
    named = {}
    for field in detail.get("fields") or []:
        name = quoted(field.get("name"), SHOWN_FIELD_CHARS)
        named[name, sum(name == known for known, _ in named)] = field
    return named


def changed_field(name: str, before: dict | None, now: dict | None) -> str:
    if "stamp" in (before or {}) or "stamp" in (now or {}):
        return f"{name}, which stays secret"
    if before is None or now is None:
        return f"{name} with {shown_value(now or before, SENT_LETTERS)} {'came' if now else 'went'}"
    return f"{name} from {shown_value(before, SENT_LETTERS)} to {shown_value(now, SENT_LETTERS)}"


def what_changed(before: dict | None, now: dict | None) -> str:
    if not before or not now:
        return CHANGED_UNNAMED
    was, is_now = fields_by_name(before), fields_by_name(now)
    changed = [changed_field(key[0], was.get(key), is_now.get(key)) for key in dict.fromkeys([*was, *is_now]) if was.get(key) != is_now.get(key)]
    places = [{**detail, "page": shown_place(detail.get("page") or "")} for detail in (before, now)]
    changed += [f"{told} {from_and_to(places[0].get(kind), places[1].get(kind))}" for kind, told in (("page", "the address of the page"), ("to", "the address it is sent to"), ("name", "its name"))
                if places[0].get(kind) != places[1].get(kind)]
    if before.get("toStamp") != now.get("toStamp") and before.get("to") == now.get("to"):
        changed.append("a part of the address it is sent to that stays secret")
    if before.get("words") != now.get("words"):
        changed.append(f"the words beside it {changed_words(str(before.get('words') or ''), str(now.get('words') or ''))}")
    return "; ".join([*changed[:MOST_CHANGES_NAMED], *([f"{len(changed) - MOST_CHANGES_NAMED} more"] if len(changed) > MOST_CHANGES_NAMED else [])]) or CHANGED_UNNAMED


def may_do_harm(label: str, kind: str, own_words=()) -> bool:
    return is_unclear(kind) or not one_line(label) or kind.split(MARK)[0] in SENDING_KINDS or tells_an_act(label, own_words)


def tied_to(press: str, mark: str) -> str:
    return f"{press}{TIED_TO}{mark}" if mark else press


def press_and_mark(approved: str) -> tuple[str, str]:
    press, _, mark = approved.partition(TIED_TO)
    return press, mark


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
    return "the page does not say what Enter does" if presses == ENTER_UNCLEAR else f"Enter presses {quoted(unquote(presses))}"
