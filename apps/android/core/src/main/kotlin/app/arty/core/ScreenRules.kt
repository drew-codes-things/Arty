package app.arty.core

data class AppFacts(
    val packageName: String,
    val label: String,
    val takesPayments: Boolean = false,
    val keepsPasswords: Boolean = false,
    val isAStoreOrSettings: Boolean = false,
    val isABrowser: Boolean = false,
    val offersAVpn: Boolean = false,
    val opensOtherComputers: Boolean = false,
    val managesTheDevice: Boolean = false,
    val provesIdentity: Boolean = false,
) {
    val shownLabel: String get() = ScreenList.shown(label).take(MOST_SHOWN)

    private companion object {
        const val MOST_SHOWN = 40
    }
}

data class ScreenField(
    val role: Role,
    val label: String = "",
    val everythingItSays: String = label,
    val id: String = "",
    val isPassword: Boolean = false,
    val isSensitive: Boolean = false,
    val isEnabled: Boolean = true,
    val alsoThere: String = "",
    val typed: String = "",
    val takesOnlyDigits: Boolean = false,
    val mostCharacters: Int = 0,
    val isInHeader: Boolean = false,
    val isWritten: Boolean = false,
    val isSelected: Boolean = false,
    val isChecked: Boolean = false,
) {
    enum class Role(val word: String) { BUTTON("button"), TEXT_BOX("text box"), TEXT("text") }

    val shownLabel: String get() = ScreenList.shown(label)

    fun isNamedLike(other: ScreenField): Boolean = role == other.role && shownLabel.equals(other.shownLabel, ignoreCase = true)

    val isATitle: Boolean get() = role == Role.TEXT_BOX && TITLES.matches(ScreenWatch.plain(label))

    fun apartFromTheTime(): ScreenField =
        copy(label = withoutTimes(label), everythingItSays = withoutTimes(everythingItSays), alsoThere = withoutTimes(alsoThere), isEnabled = true)

    private fun withoutTimes(text: String) = text.replace(CLOCK_TIME, "0:00")

    fun look(): Triple<Role, String, String> = Triple(role, label, everythingItSays)

    private companion object {
        val TITLES = Regex("title|titel|titre|titulo|titolo|tytul|rubrik|tittel|overskrift")
        val CLOCK_TIME = Regex("""(?<![\d:])\d{1,2}(?::\d{2}){1,2}(?![\d:])""")
    }
}

data class ScreenSeen(val packages: Set<String>, val fields: List<ScreenField>, val isComplete: Boolean = true, val title: String = "") {
    fun nameOfWhatIsOpen(app: AppFacts): String {
        val names = fields.filter { it.isInHeader && it.isWritten }.map { it.shownLabel } + fields.filter { it.isATitle }.map { ScreenList.shown(it.typed) }
        fun saysMoreThanTheApp(name: String) = name.isNotEmpty() && !name.equals(app.shownLabel, ignoreCase = true)
        return names.filter(::saysMoreThanTheApp).distinct().ifEmpty { listOf(ScreenList.shown(title)).filter(::saysMoreThanTheApp) }.joinToString(", ")
    }

    fun whatIsOpen(): List<List<String>> = listOf(listOf(title)) +
        fields.filter { it.isInHeader || it.isSelected || it.isATitle }.map { listOf(it.role.word, it.everythingItSays, it.alsoThere, it.typed) }

    fun isStill(read: ScreenSeen): Boolean = whatIsOpen() == read.whatIsOpen() && everything() == read.everything()

    fun hasLostSomethingOf(earlier: ScreenSeen): Boolean {
        val now = things().groupingBy { it }.eachCount()
        return earlier.things().groupingBy { it }.eachCount().any { (thing, count) -> (now[thing] ?: 0) < count }
    }

    fun withTyped(index: Int, text: String): ScreenSeen = copy(fields = fields.mapIndexed { at, field -> if (at == index) field.copy(typed = text) else field })

    private fun everything(): List<ScreenField> = fields.map { it.copy(isEnabled = true) }

    private fun things(): List<ScreenField> = fields.map { it.apartFromTheTime() }

    fun around(index: Int): IntRange {
        val alike = fields.indices.filter { it != index && fields[it].isNamedLike(fields[index]) }
        if (alike.isEmpty()) return maxOf(0, index - NEAR)..minOf(fields.lastIndex, index + NEAR)
        val first = maxOf(alike.lastOrNull { it < index }?.plus(1) ?: 0, index - WIDEST_ROW)
        val last = minOf(alike.firstOrNull { it > index }?.minus(1) ?: fields.lastIndex, index + WIDEST_ROW)
        return first..last
    }

    fun looksTheSameAround(index: Int, other: ScreenSeen, otherIndex: Int): Boolean =
        around(index).map { fields[it].look() } == other.around(otherIndex).map { other.fields[it].look() }

    private companion object {
        const val NEAR = 3
        const val WIDEST_ROW = 12
    }
}

class ScreenRules(private val ownPackage: String, private val ticked: Collection<String>) {
    fun refusalOfApp(app: AppFacts): String? = whyItCannotBeTicked(app)
        ?: if (app.packageName in ticked) null else "${app.shownLabel} isn't ticked under More, Work other apps, so I can't see or press anything in it."

    fun whyItCannotBeTicked(app: AppFacts): String? = when {
        app.packageName.isBlank() -> "I can't tell which app that is."
        app.packageName == ownPackage || OWN_APP.containsMatchIn(app.packageName) -> "I never work my own app."
        app.isAStoreOrSettings || SYSTEM_PACKAGES.containsMatchIn(app.packageName) -> "I never work app stores or Android's settings, permission and install screens."
        app.takesPayments || app.keepsPasswords || BANKS_WITHOUT_THE_WORD.containsMatchIn(app.packageName) || MONEY_OR_SECRETS.containsMatchIn(app.packageName) || MONEY_OR_SECRETS_NAMES.containsMatchIn(app.label) ->
            "${app.shownLabel} looks like a bank, payment, password or sign-in code app, and I never work those."
        app.managesTheDevice || app.provesIdentity || app.opensOtherComputers || (app.offersAVpn && !app.isABrowser) ||
            NEVER_WORKED.containsMatchIn(app.packageName) || NEVER_WORKED_NAMES.containsMatchIn(app.label) || NEVER_WORKED_WHOLE_NAMES.matches(app.label.trim()) ->
            "${app.shownLabel} looks like a government, tax, identity, credit score, insurance, pension, investing, private vault, terminal, remote control, VPN or " +
                "device management app, and I never work those."
        else -> null
    }

    fun losingTheirTick(apps: List<AppFacts>): Set<String> = apps.filter { it.packageName in ticked && whyItCannotBeTicked(it) != null }.map { it.packageName }.toSet()

    fun isStillOpening(packages: Set<String>, app: AppFacts): Boolean =
        packages.isEmpty() || (ownPackage in packages && (packages - ownPackage - app.packageName).isEmpty())

    fun refusalOfScreen(screen: ScreenSeen): String? =
        if (screen.isComplete) ScreenWatch.refusal(screen.fields) else "There was too much on the screen to check it all, so I stopped. Please do that step yourself."

    fun refusalToPress(screen: ScreenSeen): String? = ScreenWatch.refusalToPress(screen.fields)

    companion object {
        const val BROWSER_WARNING = "This is a browser. If you tick it, Arty can read and press things on any website that is open in it, also where you are signed in. " +
            "It stops at pages that look like paying, transferring or signing in, but it can miss one, on your bank's website too."
        private val OWN_APP = Regex("""^app\.arty(\.|$)""")
        private val SYSTEM_PACKAGES = Regex(
            """^android$|^com\.android\.(systemui|vending|providers|keyguard)|^com\.google\.android\.gms|settings|permission|installer|""" +
                """securitycenter|safecenter|devicepolicy|accessibility|samsungapps|fdroid|appmarket|appstore""", RegexOption.IGNORE_CASE)
        private val MONEY_OR_SECRETS = Regex(
            """bank|wallet|paypal|pay(\.|$)|\.pay|payment|revolut|monzo|starling|n26|transferwise|\.wise|venmo|squareup\.cash|klarna|clearpay|""" +
                """coinbase|binance|kraken|metamask|crypto|bitcoin|trading212|robinhood|etoro|barclay|hsbc|lloyds|natwest|santander|halifax|""" +
                """nationwide|chase|amex|americanexpress|mastercard|\.visa|sparkasse|creditkarma|finance|money|keepass|bitwarden|1password|""" +
                """onepassword|agilebits|lastpass|dashlane|enpass|nordpass|protonpass|proton\.android\.pass|password|authenticator|authy|""" +
                """\botp|yubi|duosecurity|twofas|aegis""", RegexOption.IGNORE_CASE)
        private val MONEY_OR_SECRETS_NAMES = Regex(
            """\b(\w*bank|banking|banco|banque|sparkasse|wallet|\w*pay|paypal|payments?|credit|crypto|finance|money|passwords?|keepass\w*|1pass\w*|lastpass|nordpass|""" +
                """proton pass|passkeys?|authenticator|2fa|otp)\b""", RegexOption.IGNORE_CASE)
        internal val BANKS_WITHOUT_THE_WORD = Regex(
            """\.bofa|wellsfargo|citimobile|capitalone|\.pnc\.|\.usaa\.|navyfederal|(^|\.)truist(\.|$)|\.rbs\.|\.ing\.|rabomobiel|comdirect|\.dkb\.|\.bbva|lacaixa|\.bunq|onedebit|""" +
                """discoverfinancial|\.sofi\.|\.nordea|unicredit|intesasanpaolo|pkobp""", RegexOption.IGNORE_CASE)
        internal val NEVER_WORKED = Regex(
            """(^|\.)(gov|gob|gouv|govt|bund)(\.|$)|hmrc|(?<!syn)tax(?!i|o)|steuer(?!ung)|belastingdienst|impots|digid|mitid|ausweis|mobywatel|onelogin|nhsonline|\.yoti\.|hrblock|""" +
                """clearscore|creditscore|experian|equifax|transunion|schufa|insur|versicherung|verzeker|assurance|assicura|seguros|aviva|allianz|geico|statefarm|""" +
                """(?<!sus)pension|retirement|invest(?!ig)|trading(?!card)|traderepublic|freetrade|degiro|vanguard|webull|(^|\.)schwab(\.|$)|ledger\.live|trezor|blockchain|bitpanda|""" +
                """vault|applock|keepsafe|lockmypix|securefolder|hidephoto|privatephoto|hld\.anzenbokusu|flatfish\.cal|hideitpro|kii\.safe|netqin\.ps|""" +
                """calculator[._]?(?:hide|hidden|lock|secret|private|privacy|safe)|(?:hide|hidden|(?<![bc])lock|secret|private|privacy|safe)[._]?calculator|""" +
                """termux|terminal|connectbot|juicessh|termius|(^|[._])ssh|shizuku|magisk|userland|""" +
                """teamviewer|anydesk|rustdesk|remotedesktop|\.rdc(\.|$)|vnc|splashtop|airdroid|limelight|steamlink|vpn|wireguard|tailscale|zerotier|psiphon|torproject|""" +
                """companyportal|clouddpc|airwatch|mobileiron|maas360|hexnode""", RegexOption.IGNORE_CASE)
        internal val NEVER_WORKED_NAMES = Regex(
            """\b(hmrc|gov\.uk|irs2go|\w*(?<!syn)tax(?:es)?|elster|\w*steuer(?:erklärung)?|belastingdienst|impots|impôts|digid|mitid|\w*ausweis\w*|mobywatel|digital id|e-id|(?-i:\w*eID|(?!Eid)[Ee][Ii][Dd])|id\.me|one login|nhs app|yoti|h&r block|""" +
                """clearscore|experian|equifax|transunion|schufa|\w*insurance|\w*versicherung(?:en)?|verzekering(?:en)?|assurances?|assicurazion[ei]|seguros?|aviva|allianz|geico|state farm|""" +
                """pension\w*|retirement|invest(?:ing|ments?|or)?|stocks|trading(?! cards?)|trade republic|freetrade|degiro|vanguard|webull|schwab|bitcoin|ledger live|trezor|""" +
                """\w*vault|app ?lock\w*|keepsafe|secure folder|(?:private|secret|hide) (?:photos?|pictures|videos|gallery|files|space|album)|hidden (?:photos?|videos|gallery|files|space|album)|""" +
                """calculator\W+(?:(?:\w+\W+)*(?:hide|hidden|lock|secret)|private|privacy|safe)|(?:hide|hidden|lock|secret|private|privacy|safe)\W+calculator|""" +
                """terminal|termux|ssh|shizuku|magisk|teamviewer|anydesk|rustdesk|remote (?:desktop|support|access|pc)|vnc|splashtop|airdroid|steam link|""" +
                """\w*vpn|wireguard|tailscale|zerotier|company portal|device policy)\b""", RegexOption.IGNORE_CASE)
        internal val NEVER_WORKED_WHOLE_NAMES = Regex("admiral|progressive|plum|shares|eid", RegexOption.IGNORE_CASE)
    }
}

object ScreenList {
    const val MAX_FIELDS = 500
    const val MAX_LINES = 60
    const val MAX_CHARS = 4000
    const val LEFT_OUT = "(more was on the screen than fits here)"
    private const val MOST_SHOWN = ScreenPlan.MAX_LABEL_CHARS
    private val SPACES = Regex("""[\s\p{Cc}\p{Cf}\p{Zl}\p{Zp}]+""")
    private val HAS_A_CODE = Regex("""(?<!\d)\d(?:[ -]?\d){3,7}(?!\d)""")
    private val IS_ONLY_A_CODE = Regex("""(?=.*\d)[A-Z\d]{1,8}(?:[ -][A-Z\d]{1,8}){0,3}""")
    private val SPEAKS_OF_A_CODE = Regex(
        """\b((?<!zip )(?!post|zip|bar)\w*code|c[oó]digo|codice|kod|otp|pin|passcode|passwor[dt]|kennwort|wachtwoord|mot de passe|contraseña|senha|hasło|verif\w*|tan)\b""", RegexOption.IGNORE_CASE)

    fun wholly(label: String): String = label.replace(SPACES, " ").trim().replace('<', '‹').replace('>', '›').replace('"', '\'')

    fun shown(label: String): String = wholly(label).take(MOST_SHOWN).trim()

    fun mayBeListed(field: ScreenField, screen: ScreenSeen): Boolean =
        !field.isPassword && !field.isSensitive && !(holdsACode(field) && screen.fields.any(::speaksOfACode))

    private fun speaksOfACode(field: ScreenField): Boolean = SPEAKS_OF_A_CODE.containsMatchIn(field.everythingItSays)

    private fun holdsACode(field: ScreenField): Boolean =
        HAS_A_CODE.containsMatchIn(field.everythingItSays) || IS_ONLY_A_CODE.matches(field.everythingItSays.trim())

    fun lines(screen: ScreenSeen): List<String> {
        val all = screen.fields.withIndex().filter { (_, field) -> mayBeListed(field, screen) && (field.role != ScreenField.Role.TEXT || field.shownLabel.isNotEmpty()) }
            .map { (index, field) -> "${index + 1}. ${field.role.word} \"${field.shownLabel}\"" + if (field.isEnabled) "" else " (greyed out)" }
        val kept = mutableListOf<String>()
        var chars = 0
        for (line in all) {
            chars += line.length + 1
            if (kept.size == MAX_LINES || chars > MAX_CHARS) return kept + LEFT_OUT
            kept += line
        }
        return kept
    }
}
