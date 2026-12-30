package app.arty.core

object ScreenWords {
    const val PAYING =
        """\w*pay|pay(?!load|roll)\w*|buy\w*|purchas\w*|(?<!in )(?:pre|re)?orders?|(?:pre|re)?order(?:ed|ing)|check ?out|transfer\w*|subscri\w*|donat\w*|""" +
            """(?<!address )book|book(?:ing|ings|ed)|bids?|bidding|reserv\w*|rent|top[ -]?up|withdraw\w*|deposit\w*|invest|free trial|""" +
            """(?:send|request) (?:money|cash)|money|geld|argent|dinero|dinheiro|denaro|soldi|pieniadze|pengar|penge|penger|""" +
            """\w*bezahl\w*|\w*zahlen|zahle|\w*zahlung\w*|(?:ver)?kauf(?:en|e|t|preis)?|\w*bestell(?:en|e|t|ung|ungen)|uberweis\w*|\w*buchen|buch(?:e|ung|ungen)|""" +
            """kasse|abon\w*|abos?|spenden?|bieten|gebot|mieten|""" +
            """\w*betal\w*|betaal\w*|afreken\w*|(?:aan|ver)?ko(?:op|pen)|bestel(?:ling|lingen)?|overmak\w*|overboek\w*|overschrijv\w*|doneer\w*|doneren|boek(?:en|ing|ingen)|bieden|huren|""" +
            """paiements?|regler|achet\w*|achats?|command(?:e|es|er|ez)|vir(?:er|ement|ements)|faire un don|donner|encher\w*|louer|souscri\w*|""" +
            """pag(?:o|os|a|ar|are|ue|uem|hi|ato|ament\w*)|compr(?:a|as|ar|are|e|o|ado)|pedidos?|pedir|encarg\w*|tramitar|transfier\w*|trasfer\w*|bonific\w*|suscri\w*|puja|pujar|alquil\w*|""" +
            """acquist\w*|ordin(?:a|are|e|i)|prenot\w*|iscriv\w*|versa(?:re|mento)|donar|donare|dona|donacion\w*|donazion\w*|offerta|noleggi\w*|""" +
            """encomend\w*|assin(?:ar|e|atura\w*)|doar|doacao|doacoes|alugar|dar lance|""" +
            """zaplac\w*|oplac\w*|place z|platnosc\w*|kup|kup(?:uj|uje|ic)|zakup\w*|zamow\w*|zamawia\w*|przele\w*|przekaz\w*|subskry\w*|wesprzyj|darowizn\w*|rezerw\w*|zarezerw\w*|licyt\w*|""" +
            """kop|kopa|kob|kobe|kjop|kjope|bestall\w*|bestil\w*|overfor\w*|prenumer\w*|boka|bokning\w*|bestilling\w*|swisha?|vipps|kassan"""

    const val CONFIRMING =
        """confirm\w*|continue|proceed|accept\w*|agree|submit|slide|swipe|authori[sz]\w*|approve|start|finish|""" +
            """bestatig\w*|weiter|fortfahren|absenden|zustimm\w*|akzept\w*|starten|bevestig\w*|doorgaan|verder|akkoord|""" +
            """valider|continuer|accepter|confirmer|commencer|confirmar|continuar|aceptar|aceitar|empezar|conferma\w*|continua|accetta|inizia|""" +
            """potwierd\w*|dalej|kontynuuj|akcept\w*|bekraft\w*|fortsatt|fortsaet|godkann|godkend|godta|ga vidare|""" +
            """freigeben|freigabe|abschliessen|finali\w*|terminer|terminar|termina|concluir|conclu\w*|complet\w*|completa\w*|prosseguir|avancar|procedi|procedere|proceder|prosegui|""" +
            """afronden|voltooi\w*|goedkeuren|zatwierdz\w*|zakoncz\w*|autoryzuj|slutfor\w*|gennemfor\w*|afslut\w*|fullfor\w*|avslutt|godkjenn|bekreft\w*|bekraeft\w*"""

    const val SENDING =
        """send|senden|verschicken|verstuur|versturen|verzenden|envoyer|enviar|invia|wyslij|skicka"""

    const val TOTALS =
        """total\w*|totaal|gesamt\w*|(?:zwischen)?summe|importe|razem|suma|amount due|price|preis|prijs|prix|precio|prezzo|preco|cena|pris"""

    const val MONEY_BOXES =
        """amount|betrag|bedrag|montant|importe|importo|valor|kwota|belopp|belop|belob|recipient|payee|empfanger|beneficiary|beneficiaire|beneficiario|odbiorca"""

    const val CARDS =
        """card (?:number|no)|kartennummer|kaartnummer|numero (?:de |du |della |do |da )?(?:la )?(?:carte|tarjeta|carta|cartao)|numer karty|kortnummer|kortnr|""" +
            """credit card|debit card|kreditkarte\w*|carte bancaire|tarjeta de credito|carta di credito|cartao de credito|karta kredytowa|""" +
            """cvv2?|cvc2?|cvn|security code|expiry date|expiration date|ablaufdatum|date d'expiration|sort code|account number|kontonummer|iban|routing number|""" +
            """payment method|zahlungsart|pay with|pay now|google pay|gpay|apple pay|samsung pay|add (?:a )?card|billing address"""

    const val SECRETS =
        """passwords?|pass ?code|passphrase|pin|pin[ -]?code|otp|totp|2fa|mfa|\w*passwort\w*|\w*kennwort\w*|geheimzahl|(?:sms|push|photo|chip|mobile|m)-?tan|tan[ -](?:code|nummer)|""" +
            """wachtwoord\w*|toegangscode|pincode|mots? de passe|contrasenas?|clave|senhas?|palavra[ -]passe|parola d'ordine|hasl[oa]|losenord\w*|adgangskode\w*|passord\w*|""" +
            """(?:one[ -]?time|single[ -]use|verification|security|auth\w*|log ?in|sign[ -]?in|sms|confirmation|access|recovery|backup|activation|\w+[ -]digit)[ -]?(?:\w+ )?(?:code|pin|key)|""" +
            """(?:enter|type|input|got|sent|receive|received|your)(?: \w+){0,5} code|code(?: \w+){0,4} (?:sent|eingeben|invoeren|saisir)|""" +
            """\w*(?:bestatigungs|verifizierungs|sicherheits|einmal|anmelde|zugangs|freigabe)[ -]?code|(?:verificatie|beveiligings|bevestigings)code|""" +
            """code de (?:verification|securite|confirmation|validation|acces)|(?:saisi\w*|entre[rz])(?: \w+){0,4} code|""" +
            """codigo de (?:verificac\w*|seguridad|seguranca|confirmac\w*|acceso|acesso)|(?:introdu\w*|ingres\w*|digite|insira)(?: \w+){0,4} codigo|""" +
            """codice (?:di )?(?:verifica|sicurezza|conferma|accesso|otp|monouso|segreto)|inserisci(?: \w+){0,4} codice|kod (?:weryfikac\w*|sms|bezpiecz\w*|autoryzac\w*)|(?:wpisz|podaj)(?: \w+){0,4} kod|""" +
            """(?:verifierings|engangs|sakerhets|bekraftelses|sikkerheds|sikkerhets|bekreftelses)kode?|""" +
            """tan (?:eingeben|eintippen|eintragen)|(?:bitte|ihre|deine|die|neue) tan|(?:geben|gib)(?: \w+){0,5} code|(?:vul|voer|typ|toets)(?: \w+){0,5} code|""" +
            """(?:ange|skriv|fyll)(?: \w+){0,5} kod(?:en)?|(?:indtast|angiv|tast|oppgi|skriv)(?: \w+){0,5} koden?|""" +
            """\d+[ -]?(?:digits?|stellig\w*|cijfer\w*|chiffres?|digitos?|cifras?|cifre|cyfr\w*|siffr\w*|ciffer|cifret|siffer|sifret)"""

    const val BOX_NAMES =
        """(?<!zip )(?!post|zip|bar|source)\w*code|codigo|codice|kod|kode|tan|pin|key"""

    const val PHRASES =
        """(?:recovery|seed|secret|backup|wallet|security) (?:phrase|words)|mnemonic\w*|wiederherstellungs(?:phrase|worter|satz)|sicherungs(?:phrase|worter)|seed[ -]?phrase|""" +
            """herstel(?:zin|woorden|frase)|geheime (?:zin|woorden)|phrase (?:de recuperation|secrete|de sauvegarde|mnemo\w*)|mots de recuperation|""" +
            """frase (?:de recuperac\w*|di recupero|semilla|semente|secreta|segreta|mnemo\w*)|(?:palabras|palavras) de recuperac\w*|parole di recupero|""" +
            """fraz[aey] (?:odzyskiwania|seed|bezpieczenstwa)|slowa odzyskiwania|aterstallnings(?:fras\w*|ord\w*)|gendannelses(?:frase\w*|saetning\w*|ord\w*)|gjenopprettings(?:frase\w*|ord\w*)"""

    const val ENTRY_WORDS =
        """\w*codes?|pins?|tans?|numbers?|digits?|\w*phrases?|\w*nummern?|ziffern?|zahl(?:en)?|cijfers?|getal(?:len)?|zin|numeros?|chiffres?|codigos?|digitos?|cifras?|frases?|""" +
            """codic[ei]|numer[oiyu]?|cifr[ae]|kod(?:u|y|en|er|erna)?|kode[nr]?|cyfr\w*|fraz\w*|siffr\w*|\w*nummer|\w*nummret|ciffer|cifre\w*|siffer|sifre\w*|tal(?:let)?|tallet|\w*fras\w*"""

    const val MONEY_CODES =
        """eur|usd|gbp|chf|sek|nok|dkk|pln|czk|huf|aud|cad|nzd|jpy|inr|isk|ron|bgn|rub|uah|ils|aed|sar|egp|zar|cny|rmb|hkd|sgd|krw|thb|mxn|brl|ars|clp|btc|eth|usdt|""" +
            """afn|aoa|awg|azn|bbd|bdt|bhd|bif|bmd|bov|bwp|byn|bzd|cdf|crc|djf|dzd|etb|fjd|fkp|ghs|gmd|gnf|gtq|gyd|hnl|htg|idr|iqd|irr|jmd|jod|kes|ksh|khr|kmf|kpw|kwd|kyd|kzt|lbp|lkr|lrd|lsl|lyd|mdl|mga|mkd|mmk|mru|mvr|mwk|myr|mzn|ngn|npr|omr|pgk|pkr|pyg|qar|rsd|rwf|sbd|srd|ssp|syp|szl|tjs|tmt|tnd|ttd|twd|tzs|ugx|uyu|uzs|vnd|vuv|wst|xaf|xcd|xcg|xof|xpf|yer|zmw|zwg|xrp|ltc|usdc|""" +
            """euros?|dollars?|dolar\w*|dollari|pounds?|pfund|pond|sterline|libras|pence|cents?|ct|centimes?|centimos?|centavos?|centesimi|quid|francs?|franken|rappen|franchi|francos|""" +
            """kr|kroner|kronor|kronur|kc|korun\w*|zl|zloty\w*|grosz\w*|lei|tl|rs|rupees?|yen|yuan|reais"""

    const val YES =
        """yes|yep|yeah|ok|okay|sure|go ahead|do it|allow|done|next|ja|jawohl|jep|einverstanden|erlauben|fertig|oke|toestaan|klaar|volgende|oui|d.?accord|autoriser|suivante?|""" +
            """si|vale|de acuerdo|permitir|hecho|siguiente|va bene|d.?accordo|consenti|fatto|avanti|sim|pronto|feito|seguinte|tak|zgoda|zezwol|gotowe|tillat|tillad|klar|nasta|naeste|neste|faerdig|ferdig"""

    const val MONEY_NAMES =
        """euros?|dollars?|dolar\w*|dollari|bucks|pounds?|pfund|sterling|sterline|libras?|pence|quid|cents|centimes?|centimos?|centavos?|centesimi|francs?|franken|rappen|franchi|francos|""" +
            """kron(?:e|er|en|a|or|ur)|korun\w*|zlot\w*|grosz\w*|rupees?|rupien|yen|yuan|reais|pesos?|eur|usd|gbp|chf|sek|nok|dkk|pln|kr|zl|""" +
            """(?:een|twee|drie|vier|vijf|zes|zeven|acht|negen|elf|twaalf|\w*tien|\w*tig|\w*honderd|\w*duizend) pond"""

    const val CODES_IN_CAPITALS =
        """ALL|AMD|ANG|BAM|BND|BOB|BSD|BTN|COP|CUP|CVE|DOP|ERN|GEL|GIP|KGS|LAK|MAD|MNT|MOP|MUR|NAD|NIO|PAB|PEN|PHP|SCR|SDG|SHP|SLE|SOS|STN|SVC|TOP|TRY|VES"""

    const val IDENTITY_NUMBERS =
        """passports?|(?:national )?identity (?:number|card|no|document)|id[ -]?(?:number|card|no|nr|nummer|kort\w*)|national id|national insurance\w*|social security\w*|ssn|nino|driv(?:ing|er.?s) licen[cs]e|tax (?:id|number)|nhs number|""" +
            """reisepass\w*|pass(?:nummer|nr)|\w*ausweis\w*|sozialversicherungs\w*|steuer[ -]?(?:id\w*|nummer)|fuhrerschein\w*|paspoort\w*|bsn|burgerservice\w*|identiteits\w*|rijbewijs\w*|""" +
            """passeport|(?:carte|piece|numero) (?:nationale )?d.?identite|securite sociale|permis de conduire|pasaporte|dni|numero de nie|(?:documento|numero|carnet) (?:nacional )?de identi(?:dad|dade|ficac\w*)|seguridad social|curp|""" +
            """passaporto|codice fiscale|(?:carta|documento) d.?identita|passaporte|cpf|nif|cartao de cidadao|bilhete de identidade|paszport\w*|pesel|dowod\w*|""" +
            """personnummer\w*|samordningsnummer|pas(?:nummer|nr)|cpr(?:[ -]?(?:nummer|nr))?|fodselsnummer"""

    const val IT_IS_ME =
        """it.?s me|(?:it|this|that) (?:is|was) me|that.?s me|das (?:bin|war) ich|ich (?:bin|war) (?:es|das)|(?:ik ben|dat ben ik|ik was|dat was ik)(?: het)?|c.?est (?:bien )?moi|c.?etait (?:bien )?moi|""" +
            """soy yo|fui yo|sono (?:stat[oa] )?io|sou eu|fui eu|to ja|to bylem ja|to bylam ja|det (?:ar|var) jag|jag ar det|det (?:er|var) (?:mig|meg)"""
}
