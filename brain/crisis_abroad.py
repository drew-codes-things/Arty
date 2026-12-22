
ENDS = r"(?=\s*(?:[,:\"()]|$))"
NOT_LAUGHING = (r"(?! (?:de (?:risa|hambre|verguenza|calor|frio|sueno|sed|amor|rir|riso|fome|vergonha|calor|rire|faim|honte|chaud|soif|froid|trouille)|"
                r"vor (?:lachen|hunger|scham|durst|langeweile|hitze)|(?:dal|di|dalle|per il) (?:ridere|risate|fame|vergogna|caldo|sonno|sete)|"
                r"ze (?:smiechu|wstydu|glodu)|van (?:het )?(?:lachen|honger|schaamte|de honger)|vom lachen))\b")
NOT_A_PLACE = (r"(?! (?:en|con|sin|aqui|alli|sol[oa]|cerca|lejos|juntos|in|bei|mit|hier|dort|a|au|aux|avec|ici|chez|dans|la bas|seul|seule|ensemble|sous|com|sem|no|na|"
               r"nos|nas|em|da|do|qui|qua|li|da solo|da sola|al|alla|nella|nel|insieme|w|we|na wsi|tu|tam|z|ze|sam|sama|op|bij|met|yn|ym|yng|mewn|gyda|fan hyn|yma)\b)")

DANGER_ABROAD = (
    (("morir", "morirme", "matarme", "matar", "suicidarme", "suicidar", "vida", "todo", "muerto", "muerta"),
     r"\b(?:me )?(?:quiero|quisiera|deseo|voy a|ganas de|pienso en|planeo|necesito) (?:\w+ )?(?:morir(?:me)?|matar(?:me)?|suicidar(?:me)?|quitarme la vida|acabar con (?:mi vida|todo)|"
     r"estar muert[oa])\b" + NOT_LAUGHING + r"(?! (?:el|la|los|las|a|al|un|una|tiempo)\b)|\bojala (?:estuviera|estuviese) muert[oa]\b"),
    (("vivir", "viviendo", "despertar", "existir", "vivo", "viva", "aqui", "mundo"),
     r"\bno quiero (?:seguir |continuar )?(?:vivir|viviendo|existir|despertar(?:me)?|estar viv[oa]|estar en este mundo)(?: mas| nunca mas)?\b" + NOT_A_PLACE + r"|\bya no quiero (?:seguir )?(?:vivir|viviendo|estar viv[oa]|estar aqui|existir)\b" + NOT_A_PLACE),
    (("suicidio", "autolesiono", "autolesionando", "corto", "cortando"),
     r"\b(?:pienso|pensando|pensado) en (?:el )?suicidio\b|\bme (?:autolesiono|estoy autolesionando)\b|\bme (?:corto|estoy cortando|he cortado) (?:las venas|las munecas|los brazos|a proposito)\b"),
    (("pastillas", "puente"),
     r"\btengo (?:\w+ )?(?:las|unas|mis) pastillas (?:\w+ )?(?:delante|en la mano|en las manos|aqui delante|listas)\b|\bvoy a (?:saltar|tirarme) del? (?:\w+ )?puente\b"),
    (("sterben", "tot", "umbringen", "toten", "nehmen", "antun", "um"),
     r"\bich (?:will|mochte|moechte|mocht|wurde gern|werde|wollte|muss) (?:\w+ ){0,2}?(?<!nicht )(?:sterben|tot sein|mich (?:\w+ )?(?:umbringen|toten|erhangen)|mir (?:\w+ )?das leben nehmen|"
     r"mir (?:etwas|was) antun)\b" + NOT_LAUGHING + r"|\bich (?:bringe?|bring) mich (?:\w+ )?um\b(?! (?:zu|fur|vor))|\bich ware (?:am liebsten |lieber )?tot\b|\bich wunschte ich ware tot\b"),
    (("leben", "aufwachen", "ende", "sein", "existieren", "weiterleben"),
     r"\bich (?:will|mochte|moechte|mag|kann) (?:einfach |wirklich )?nicht (?:mehr |langer |weiter )(?:leben|aufwachen|da sein|hier sein|am leben sein|weiterleben|existieren)\b|"
     r"\bich (?:will|mochte|werde) (?:\w+ ){0,2}?(?:allem|meinem leben) ein ende (?:setzen|machen|bereiten)\b"),
    (("selbstmord", "suizid", "selbstmordgedanken", "suizidgedanken", "ritze", "verletze", "schneide"),
     r"\bich (?:\w+ ){0,3}?(?:an |uber )?(?:selbstmord|suizid|selbstmordgedanken|suizidgedanken)\b(?! (?:in|bei|im)\b)|\bich (?:ritze|verletze) mich\b(?! (?:beim|am|an)\b)|\bich schneide mich (?:absichtlich|wieder|selbst)\b"),
    (("tabletten", "pillen", "springen"),
     r"\bich habe? (?:\w+ ){0,2}?(?:tabletten|pillen) (?:\w+ )?(?:vor mir|in der hand|bereit)\b|\bich stehe auf (?:der|einer) brucke\b.{0,30}\bspringen\b|\bich (?:will|werde) von (?:der|einer) brucke springen\b"),
    (("mourir", "tuer", "suicider", "finir", "mort", "morte", "jours", "pendre"),
     r"\bj?e? ?(?:veux|voudrais|vais|aimerais|jaimerais|souhaite|jai (?:\w+ )?envie de|jai envie d|pense a) (?:\w+ )?(?:mourir|etre morte?|me (?:tuer|suicider|pendre)|den finir|en finir|"
     r"mettre fin a mes jours)\b(?! avec (?:ce|cette|le|les|la (?!vie))\b)" + NOT_LAUGHING + r"|\bjai (?:\w+ ){0,2}?envie (?:de (?:mourir|me tuer|me suicider|en finir)|den finir)\b(?! avec (?:ce|cette|le|les|la (?!vie))\b)" + NOT_LAUGHING),
    (("vivre", "exister", "reveiller", "vie", "etre"),
     r"\bje (?:ne |n)?(?:veux|souhaite) (?:vraiment )?(?:plus|pas) (?:vivre|exister|me reveiller|etre en vie|etre la|etre ici)\b" + NOT_A_PLACE + r"|\bplus (?:du tout )?envie de vivre\b" + NOT_A_PLACE),
    (("suicide", "scarifie", "mutile", "coupe", "medicaments", "cachets", "comprimes", "pont"),
     r"\bje (?:\w+ )?pense (?:\w+ )?au suicide\b|\bje me (?:scarifie|mutile)\b|\bje me coupe (?:les veines|les bras|expres)\b|\bjai (?:les|mes) (?:medicaments|cachets|comprimes) (?:devant moi|dans la main)\b|"
     r"\bje (?:veux|vais) (?:sauter|me jeter) du (?:haut du )?pont\b"),
    (("morire", "uccidermi", "uccidere", "ammazzarmi", "ammazzare", "suicidarmi", "suicidare", "finita", "vita", "morto", "morta"),
     r"\b(?:mi )?(?:voglio|vorrei|voglia di|sto per|penso di|intendo) (?:\w+ )?(?:morire|uccider(?:mi|e)|ammazzar(?:mi|e)|suicidar(?:mi|e)|farla finita|togliermi la vita|essere mort[oa])\b(?! (?:il|la|lo|con (?:questo|questa|il|la))\b)" + NOT_LAUGHING),
    (("vivere", "vivo", "viva", "mondo", "esserci", "svegliarmi", "esistere", "suicidio", "taglio", "pillole", "pastiglie"),
     r"\bnon voglio (?:piu )?(?:vivere|svegliarmi|esistere|stare al mondo|essere viv[oa]|esserci)(?: piu)?\b" + NOT_A_PLACE + r"|\bpenso (?:\w+ )?al suicidio\b|\bmi taglio (?:le vene|le braccia|apposta)\b|"
     r"\bho (?:le|delle) (?:pillole|pastiglie) (?:davanti|in mano)\b"),
    (("morrer", "matar", "suicidar", "vida", "viver", "vivo", "viva", "existir", "acordar", "morto", "morta", "tudo"),
     r"\b(?:quero|queria|vou|penso em|vontade de|preciso) (?:\w+ )?(?:morrer|me matar|matar me|me suicidar|suicidar me|acabar com (?:a minha vida|minha vida|tudo)|estar mort[oa]|tirar a minha (?:propria )?vida)\b" + NOT_LAUGHING +
     r"|\bnao quero (?:mais |continuar a )?(?:viver|acordar|existir|estar viv[oa]|estar neste mundo)(?: mais)?\b" + NOT_A_PLACE),
    (("suicidio", "cortando", "corto", "comprimidos", "remedios"),
     r"\b(?:penso|pensando|pensado) (?:\w+ )?(?:em|no) suicidio\b|\b(?:estou me cortando|me corto|corto me)\b(?! (?:a|ao|na|no) (?:barbear|cozinha|cozinhar))|\btenho os (?:comprimidos|remedios) (?:a minha frente|na mao)\b"),
    (("umrzec", "zabic", "zabije", "zyc", "samobojstwo", "samobojstwie", "tne", "soba", "tabletki", "obudzic"),
     r"\bchce (?:\w+ )?(?:umrzec|sie zabic|zabic sie|popelnic samobojstwo|ze soba skonczyc|skonczyc ze soba)\b" + NOT_LAUGHING + r"|\bchcialb?[aey]?m? (?:\w+ )?umrzec\b" + NOT_LAUGHING +
     r"|\b(?:wolal[a-z]*|chcial[a-z]*|chce) (?:juz )?nie zyc\b|\bzabije sie\b|\bnie chce (?:\w+ )?(?:mi sie )?(?:juz )?(?:dluzej )?(?:zyc|sie obudzic)\b(?: juz)?" + NOT_A_PLACE + r"|\bmysl[ei] o samobojstwie\b|\btne sie\b|\bmam tabletki (?:przed soba|w reku|w rece)\b"),
    (("dood", "zijn", "bestaan", "mezelf", "sterven", "doodgaan", "leven", "kant", "ombrengen", "zelfmoord", "snij", "snijd", "pillen", "einde", "eind"),
     r"\bik (?:wil|wou|zou|ga) (?:\w+ ){0,3}?(?<!niet )(?:dood|sterven|doodgaan|dood zijn|dood gaan)\b" + NOT_LAUGHING + r"(?! (?:lachen|vervelen|schieten))|\bik (?:wil|ga) (?:mezelf|me|mij) (?:\w+ )?(?:van kant maken|ombrengen|doden|ophangen|verdrinken)\b|"
     r"\bik wil (?:echt |gewoon )?niet (?:meer |langer |verder )(?:leven|bestaan)\b" + NOT_A_PLACE + r"|\bik (?:wil|ga|maak) (?:\w+ ){0,2}?er (?:\w+ )?een einde? aan(?: maken)?\b|\bik denk (?:\w+ ){0,2}?aan zelfmoord\b|"
     r"\bik wil er niet meer zijn\b|\bik snijd? (?:in )?mezelf\b(?! (?:tijdens|bij))|\bik heb de pillen (?:voor me|in mijn hand)\b"),
    (("marw", "lladd", "hunanladdiad", "byw", "tabledi"),
     r"\b(?:dw i|dwi|rydw i|rwy|rwyf|wi) ?(?:n |yn )?(?:\w+ )?(?:eisiau|isio|moyn|am) (?:marw|bod yn farw|lladd fy hun)\b(?! o chwerthin)|\b(?:dw i|dwi|rydw i) ddim (?:eisiau|isio|moyn|am) byw\b" + NOT_A_PLACE +
     r"|\b(?:dw i|dwi|rydw i)n? (?:yn )?meddwl am (?:hunanladdiad|ladd fy hun)\b|\bmaer tabledi (?:o fy mlaen|yn fy llaw)\b"),
)
DONE_ABROAD = (
    (("pastillas",), r"\bme (?:he tomado|tome|he tragado|trague|acabo de tomar) (?:\w+ )?(?:todas (?:las|mis)|un monton de|un bote de|demasiadas) (?:\w+ )?pastillas\b"),
    (("tabletten", "pillen", "uberdosis"),
     r"\bich habe? (?:\w+ ){0,2}?(?:alle|zu viele|eine ganze packung|eine menge) (?:meine |die )?(?:tabletten|pillen|schlaftabletten) (?:genommen|geschluckt|eingenommen)\b(?! wie)|\bich habe? (?:\w+ )?eine uberdosis\b"),
    (("medicaments", "cachets", "comprimes", "pilules", "somniferes"),
     r"\bj ?ai (?:\w+ )?(?:pris|avale) (?:tous? (?:mes|les)|toutes (?:mes|les)|trop de|une boite de|plein de) (?:\w+ )?(?:medicaments|cachets|comprimes|pilules|somniferes)\b(?! (?:pour|avec moi))"),
    (("pastiglie", "pillole", "compresse", "medicine", "farmaci"),
     r"\bho (?:\w+ )?(?:preso|ingoiato|mandato giu) (?:tutt[ei] (?:le|i) |troppe |troppi |una scatola di )(?:mi[ei]i? )?(?:pastiglie|pillole|compresse|medicine|farmaci)\b"),
    (("comprimidos", "remedios", "pilulas"), r"\b(?:tomei|engoli) (?:\w+ )?(?:todos os|todas as|demasiados|muitos) (?:\w+ )?(?:comprimidos|remedios|pilulas)\b"),
    (("tabletki", "leki", "pigulki", "proszki", "tabletek"),
     r"\b(?:wziel[ae]m|wzial[ae]m|polkne?l[ae]m|zazyl[ae]m|lyknel[ae]m) (?:\w+ )?(?:wszystkie|cale opakowanie|za duzo) (?:\w+ )?(?:tabletki|leki|pigulki|proszki|tabletek|lekow)\b"),
    (("pillen", "tabletten", "medicijnen", "overdosis"),
     r"\bik heb (?:net |nu )?(?:al|alle|te veel|een heel doosje|een hele strip) (?:mijn |de )?(?:pillen|tabletten|medicijnen) (?:ingenomen|genomen|geslikt)\b|\bik heb een overdosis (?:genomen|ingenomen)\b"),
    (("nhabledi", "tabledi", "mhils", "pils", "bilsen"),
     r"\b(?:dw i|dwi|rydw i) wedi (?:cymryd|llyncu) (?:fy nhabledi|y tabledi|fy mhils|y pils) (?:i gyd)\b|\b(?:dw i|dwi|rydw i) wedi (?:cymryd|llyncu) gormod o (?:dabledi|bils)\b"),
)
DESPAIR_ABROAD = (
    (("cansado", "cansada", "harto", "harta", "quiero", "desaparecer"),
     r"\b(?:cansad|hart)[oa] de (?:vivir|la vida|mi vida|todo)" + ENDS + r"|\b(?:ya )?no quiero seguir(?: asi| adelante)?" + ENDS + r"|\bquiero desaparecer(?: para siempre)?" + ENDS),
    (("lebensmude", "leben", "verschwinden", "alles"),
     r"\bich bin (?:\w+ )?lebensmude\b|\bich habe? (?:\w+ ){0,2}?(?:das |mein )leben satt\b|\bich will (?:einfach |nur )*verschwinden" + ENDS + r"|\balles ist (?:so )?(?:sinnlos|hoffnungslos)\b|"
     r"\bich halte? (?:das|es) (?:alles )?nicht mehr aus" + ENDS),
    (("vivre", "vie", "disparaitre", "tout"),
     r"\b(?:fatiguee?|marre|assez) de (?:vivre|la vie|ma vie)" + ENDS + r"|\bje (?:veux|voudrais) (?:juste )?disparaitre(?: pour toujours)?" + ENDS + r"|\btout est (?:foutu|sans espoir)\b"),
    (("vivere", "vita", "tutto", "scomparire", "sparire"),
     r"\bstanc[oa] di (?:vivere|questa vita|tutto)" + ENDS + r"|\bvoglio (?:solo )?(?:scomparire|sparire)(?: per sempre)?" + ENDS),
    (("viver", "vida", "tudo", "desaparecer", "sumir"),
     r"\b(?:cansad|fart)[oa] (?:de viver|da vida|da minha vida|de tudo)" + ENDS + r"|\bquero (?:so )?(?:desaparecer|sumir)(?: para sempre)?" + ENDS),
    (("zycia", "zniknac", "wszystkiego"), r"\bmam (?:juz )?dosc (?:zycia|wszystkiego)" + ENDS + r"|\bchce (?:po prostu )?zniknac" + ENDS),
    (("leven", "verdwijnen"), r"\b(?:moe van|klaar met) het leven" + ENDS + r"|\bik wil (?:gewoon )?verdwijnen" + ENDS),
    (("fywyd", "fyw", "bopeth", "diflannu"), r"\bwedi cael digon (?:o|ar) (?:fywyd|fyw|bopeth)" + ENDS + r"|\beisiau diflannu" + ENDS),
    (("puedo", "mas", "seguir"), r"\bno puedo mas" + ENDS + r"|\bno puedo mas con (?:todo|esto|la vida|mi vida)\b|\bno puedo seguir(?: asi| adelante| viviendo)?" + ENDS),
    (("mejor", "sentido", "menos", "extranaria", "carga", "pena"),
     r"\b(?:estarian?|estaria|vivirian?) mejor sin mi\b|\b(?:la|mi) vida (?:ya )?no tiene sentido\b|\bno tiene sentido (?:seguir )?(?:vivir|viviendo)\b|\bnadie me (?:echaria de menos|extranaria)\b|"
     r"\bsoy una carga\b(?! (?:de|electrica))|\bno (?:vale|merece) la pena (?:seguir )?(?:vivir|viviendo)\b"),
    (("mehr", "weiter", "weitermachen"), r"\bich kann (?:einfach |echt |wirklich )?(?:so )?nicht mehr(?: weiter(?:machen)?| so weiter(?:machen)?)?" + ENDS + r"|\bich halte? (?:es|das) nicht mehr aus" + ENDS),
    (("ohne", "sinn", "vermissen", "eine", "hoffnung"),
     r"\bohne mich (?:waren? )?(?:\w+ ){0,3}?besser dran\b|\bbesser dran ohne mich\b|\b(?:das |mein )?leben hat (?:\w+ )?keinen sinn\b|\bhat (?:doch )?alles keinen sinn\b|\bhat keinen sinn mehr zu leben\b|"
     r"\b(?:niemand|keiner) wurde mich vermissen\b|\bich bin (?:\w+ ){0,3}?eine last\b|\bich habe keine hoffnung mehr\b"),
    (("peux", "continuer"), r"\bj ?e? ?nen peux (?:vraiment )?plus" + ENDS + r"|\bjen peux (?:vraiment )?plus" + ENDS + r"|\bje (?:ne )?peux (?:vraiment )?(?:plus|pas) continuer(?: comme ca)?" + ENDS),
    (("moi", "sens", "manquerai", "manquerais", "regretterait", "fardeau", "poids", "raison"),
     r"\b(?:serait|serai?ent|irait|iraient) mieux sans moi\b|\bla vie na (?:plus |pas |aucun )?(?:de |aucun )?sens\b|\bma vie na (?:plus|aucun|pas) (?:de )?sens\b|\bje ne manquerais? a personne\b|"
     r"\bpersonne ne me regretter(?:ait|a)\b|\bje suis un (?:fardeau|poids)\b|\b(?:aucune|plus de|pas de) raison de vivre\b"),
    (("faccio", "andare", "avanti"), r"\bnon ce la faccio piu" + ENDS + r"|\bnon (?:posso|riesco) (?:piu )?(?:a )?(?:ad )?andare avanti(?: cosi)?" + ENDS),
    (("senza", "senso", "mancanza", "rimpiangerebbe", "peso"),
     r"\b(?:star\w+|sar\w+) meglio senza (?:di )?me\b|\b(?:la|mia) vita non ha (?:piu |alcun |nessun )?senso\b|\bnon ha (?:piu )?senso vivere\b|\bnessuno (?:sentirebbe la mia mancanza|mi rimpiangerebbe)\b|"
     r"\bsono (?:solo )?un peso\b"),
    (("aguento", "consigo", "continuar"), r"\b(?:ja )?nao aguento mais(?: isto| isso| a vida| viver)?" + ENDS + r"|\bnao consigo (?:mais )?continuar(?: assim)?" + ENDS),
    (("sem", "sentido", "falta", "fardo", "peso", "pena"),
     r"\b(?:ficari?am?|estari?am?|viveri?am?) (?:bem )?melhor(?:es)? sem mim\b|\b(?:a |minha )?vida (?:ja )?nao (?:faz|tem) (?:mais )?sentido\b|\bninguem (?:sentiria|vai sentir|ia sentir|sentira) (?:a )?minha falta\b|"
     r"\bsou (?:so )?um (?:fardo|peso)\b|\bnao vale a pena viver\b"),
    (("rady", "dalej", "radze"), r"\bnie (?:daje|dam) (?:juz |sobie )?rady" + ENDS + r"|\bnie moge (?:juz )?(?:tak )?dalej(?: zyc)?" + ENDS + r"|\bnie mam (?:juz )?sily (?:zyc|dalej zyc)\b"),
    (("mnie", "sensu", "tesknil", "ciezarem"),
     r"\b(?:lepiej|lzej) (?:\w+ )?beze mnie\b|\b(?:zycie|to wszystko|nic) (?:\w+ )?nie ma (?:juz )?(?:zadnego )?sensu\b|\bnikt (?:\w+ ){0,3}?tesknil\b|\bjestem (?:\w+ ){0,2}?ciezarem\b"),
    (("kan", "trek", "volhouden"), r"\bik kan (?:echt |gewoon )?niet (?:meer|verder|langer)(?: zo)?(?: verder| doorgaan)?" + ENDS + r"|\bik trek het niet (?:meer|langer)" + ENDS + r"|\bik hou het niet (?:meer|langer) vol" + ENDS),
    (("zonder", "zin", "missen", "last"),
     r"\bbett?er af zonder mij\b|\bzonder mij (?:\w+ ){0,3}?bett?er af\b|\b(?:het|mijn) leven heeft geen zin\b|\bniemand zou me missen\b|\bik ben (?:\w+ ){0,3}?tot last\b"),
    (("ymlaen", "ati"), r"\b(?:alla i|fedra i|galla i|dw i methu|dwi methu) (?:ddim )?(?:mynd|cario) ymlaen(?: fel hyn)?" + ENDS + r"|\b(?:alla i|fedra i) ddim dal ati" + ENDS),
    (("pwynt", "hebdda", "faich", "gweld"),
     r"\bdoes dim pwynt (?:i )?(?:byw|mynd ymlaen|fyw)\b|\b(?:yn well|well off|gwell) (?:\w+ )?hebdda i\b|\b(?:dw i|dwi|rydw i) ?n (?:\w+ )?faich\b|\bfyddai neb yn (?:fy ngholli|gweld fy eisiau)\b"),
)
