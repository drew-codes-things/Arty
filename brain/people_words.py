def words(text: str) -> frozenset[str]:
    return frozenset(text.split())


def phrases(text: str) -> frozenset[tuple[str, ...]]:
    return frozenset(tuple(line.split()) for line in text.strip().splitlines())


PRONOUNS = words("""
    he she they him her them his hers their theirs himself herself themselves themself we ourselves me myself yourself yourselves who whom whose
    someone somebody anyone anybody everyone everybody
""")
PEOPLE = words("""
    man men woman women person people human humanoid humanity mankind guy gal dude bloke chap fella lad lass lassie lady gentleman gentlemen
    folk adult grownup elder pensioner stranger bystander onlooker pedestrian passerby passersby crowd crowded audience spectator mob throng
    selfie figure mannequin doll puppet marionette avatar scarecrow individual citizen resident inhabitant tribe
    husband wife wives bride groom bridegroom newlywed spouse boyfriend girlfriend fiance fiancee widow widower lover partner couple
    mother father mum mom mummy mommy dad daddy parent mama mamma papa grandma grandpa grandmother grandfather grandparent granny grannies gran
    grandad granddad nana aunt aunty auntie uncle cousin sister brother sibling twins triplet relative neighbour neighbor friend mate buddy
    roommate flatmate housemate classmate colleague coworker teammate
""")
BODY_PARTS_OF_PEOPLE = words("""
    hand finger thumb fist elbow knuckle fingernail fingertip fingerprint forearm forehead eyebrow eyelash cheek chin lip shoulder knee wrist ankle toe
    armpit torso shin hairstyle hairdo haircut ponytail handshake handprint
""")
BODY_PARTS_ANIMALS_HAVE_TOO = words("""
    face head eye eyeball ear nose nostril mouth tongue tooth teeth jaw neck throat arm leg foot feet hair beard moustache mustache skull skeleton body
""")
GROUPS = words("family team army crowd parade party couple pair crew squad gathering wedding choir band")
SEXES = words("male female")
EVENTS = words("""
    match concert wedding party team marriage ceremony parade carnival rally protest demonstration riot gig rave disco nightclub banquet funeral
    tournament championship olympics marathon triathlon recital ballet opera festival picnic celebration rodeo circus battle army squad crew meeting
    conference lecture interview barbecue barbeque bbq prom graduation
""")
PROFESSIONS = words("""
    accountant acrobat actor actress admiral angel apprentice archer architect artist assassin assistant astronaut astronomer athlete baker ballerina
    bandit barber bard barista bartender beekeeper beggar bellboy biker bishop blacksmith boss boxer builder busboy butcher butler buyer captain
    carpenter cashier champion cheerleader chef choir cleaner cleric climber clown coach commuter conductor cook cosmonaut courier cowboy cowgirl
    cricketer crew criminal customer cyclist dancer deity demigod dentist designer detective diver doctor driver drummer druid duke duchess dwarf
    dwarves electrician elf emperor empress employee engineer explorer fairy farmer fighter firefighter fisher florist footballer gardener genie
    gladiator gnome goalkeeper goalie god goddess golfer grocer guard guest guitarist gymnast hairdresser hermit hero heroes heroine hiker hooligan
    host hostess hunter janitor jester jockey jogger journalist judge juggler king knight lawyer leprechaun librarian lifeguard magician maid manager
    mayor mechanic merchant mermaid miner minister monk mountaineer musician ninja noble nobles npc nun nurse nymph officer orchestra painter paramedic
    passenger patient peasant pedlar pharaoh photographer pianist pilgrim pilot pirate player plumber poet police policeman politician porter potter
    president priest priestess prince princess prisoner professor programmer protester queen reader referee reporter rider robber rower runner sailor
    samurai santa scientist scout sculptor secretary seller servant shepherd shepherdess shopkeeper shopper singer skater skateboarder skier
    snowboarder soldier sorcerer sorceress spy student superhero superheroes supermodel surfer surgeon swimmer tailor teacher thief thieves tourist
    trader trainer traveler traveller troop troubadour vampire vet veterinarian viking villager violinist visitor waiter waitress walker wanderer
    warrior weaver witch wizard worker writer zombie zookeeper reps
    babysitter bachelor bachelorette bather bellhop bodybuilder bodyguard bridesmaid busker campaigner camper 
    caretaker celebrity centaur chauffeur chemist clerk colonel comedian composer councillor curator cyborg debater dealer
    diplomat dj drifter economist editor emcee entertainer farmhand fencer gambler gamer gangster geologist giantess goalscorer governor
    graduate hacker helper herald hipster hitchhiker hobbit hobo housekeeper imam immigrant inventor instructor investigator lecturer
    lieutenant lumberjack marcher mariachi marshal masseur medic mime nanny nomad novelist nutritionist optician outlaw parachutist
    paratrooper participant performer pharmacist philosopher physician physicist pickpocket preacher psychologist publisher rabbi
    rancher receptionist recruit refugee researcher ringmaster roofer salesperson schoolmaster schoolmistress senator sergeant sheriff
    skydiver smuggler sniper specialist sprinter stewardess steward streamer sultan landlord landlady lord supervisor surveyor technician
    tenant therapist tramp translator trekker trumpeter umpire undertaker usher vagabond valet veteran vicar volunteer welder wrestler
""")
PERSON_ENDINGS = tuple("""
    man men woman women person persons people folk lady ladies mann frau player players worker workers driver drivers fighter fighters teacher teachers
    dancer dancers singer singers rider riders builder builders diver divers keeper keepers maker makers smith smiths
""".split())
FEWEST_LETTERS_BEFORE_AN_ENDING = 2
NOT_ABOUT_PEOPLE = words("""
    roman romans german ottoman talisman caiman cayman doberman pullman walkman norman oman yemen omen specimen abdomen stamen ramen regimen acumen
    bitumen cyclamen dolmen lumen norfolk suffolk malady maladies snowman snowmen screwdriver screwdrivers coffeemaker coffeemakers pacemaker pacemakers
""")
PHRASES_WITH_PEOPLE = phrases("""
    all of us
    both of us
    two of us
    picture of us
    year olds
    grown up
    grown ups
    mosh pit
    rugby scrum
    class photo
    jazz trio
    string quartet
    passer by
    passers by
    male model
    female model
    fashion model
    fashion models
    catwalk model
    catwalk models
    runway model
    runway models
    high five
    football game
    soccer game
    baseball game
    basketball game
    hockey game
    rugby game
    running race
    relay race
    rock band
    jazz band
    brass band
    marching band
    self portrait
    self portraits
    hair styles
    los pies
    unos pies
    la main
    une main
    sa main
    le pied
    un pied
    la mere
    une mere
    sa mere
    grand mere
    sales rep
""")
GERMAN_LETTERS_WRITTEN_OUT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def with_letters_written_out(known: frozenset[str]) -> frozenset[str]:
    return known | {word.translate(GERMAN_LETTERS_WRITTEN_OUT) for word in known}


OTHER_LANGUAGES = {
    "Spanish": words("""
        él ella ellos ellas nosotros nosotras vosotros usted ustedes alguien
        hombre mujer mujeres persona gente humano humana señor señora senor senora senores caballero dama pareja novio novia esposo esposa marido
        madre padre hermano hermana abuelo abuela tio tia amigo amiga familia vecino vecina adulto adulta multitud muchedumbre publico
        mano cabeza cara ojo brazo pierna dedo boca nariz oreja cabello pelo barba rodilla hombro cuerpo labios
        partido concierto boda fiesta equipo desfile ceremonia manifestacion
        medico enfermera enfermero maestro maestra profesor profesora policia soldado bombero cocinero cocinera camarero camarera campesino pescador
        pescadores futbolista jugador jugadores jugadora bailarina bailarin cantante rey reyes reina principe princesa granjero obrero carpintero pintor
        abogado piloto marinero pirata bruja brujo
    """),
    "French": words("""
        il ils elle elles lui eux nous vous quelqu
        homme femme personne gens humain humaine monsieur messieurs madame dame mari epouse epoux mère père pere maman soeur sœur frere
        oncle tante cousine ami amie famille foule voisin voisine adulte
        mains tete visage yeux oeil œil doigt jambe pieds bouche nez oreille cheveux barbe genou genoux epaule corps levres
        mariage noces fete equipe defile ceremonie
        medecin infirmier infirmiere professeur policier policiere soldat pompier cuisinier cuisiniere serveur serveuse fermier fermiere pecheur
        boulanger danseur danseuse chanteur chanteuse roi reine princesse chevalier joueur joueuse footballeur ouvrier peintre avocat pilote facteur
        sorcier sorciere boucher
    """),
    "German": with_letters_written_out(words("""
        er sie ihn ihm ihnen ihr ihre wir uns ich mich jemand
        mann männer frau frauen mensch menschen leute person personen herr herren dame damen mutter mütter vater väter eltern bruder brüder
        schwester schwestern onkel tante oma opa großmutter grossmutter großvater grossvater freund freunde freundin freundinnen familie familien
        ehemann ehefrau braut bräutigam brautigam nachbar nachbarn nachbarin erwachsene erwachsener menschenmenge publikum zuschauer
        hand hände hande kopf köpfe gesicht gesichter auge augen arme bein beine fuß füße fuss fusse finger nase mund ohr ohren haar haare knie
        schulter schultern körper korper
        spiel hochzeit konzert feier mannschaft fußballspiel fussballspiel umzug
        arzt ärztin arztin krankenschwester lehrer lehrerin polizist polizistin polizisten soldat soldaten feuerwehrmann köchin kellner kellnerin bauer
        bauern bäuerin fischer bäcker tänzer tanzer tänzerin tanzerin sänger sängerin sangerin könig konig königin konigin prinz prinzessin
        ritter matrose matrosen maler fußballer fussballer spieler arbeiter hexe zauberer jäger
    """)),
    "Portuguese": words("""
        ele eles ela elas você voce alguem
        homem homens mulher mulheres pessoa gente humano senhor senhores senhora casal noivo noiva esposo esposa marido mãe mae pai irmão irmao irmã irma
        avó avô tio tia amigo amiga familia vizinho vizinha adulto multidão multidao
        mão mao cabeça cabeca rosto olho braço braco perna pé pés dedo boca nariz orelha cabelo barba joelho ombro corpo
        jogo partida casamento concerto festa equipe desfile cerimonia
        medico enfermeira enfermeiro professora policial policiais soldado bombeiro cozinheiro cozinheira garcom fazendeiro pescador pescadores
        jogador jogadores jogadora dancarina dancarino cantor cantora rei rainha principe princesa cavaleiro marinheiro pintor bruxa bruxo padeiro
    """),
    "Italian": words("""
        lui lei loro noi voi egli qualcuno
        uomo uomini donna donne persona persone gente umano umani signore signora signori signorina madre madri padre padri genitori mamma papà fratello
        fratelli sorella sorelle nonno nonna nonni zio zia cugino cugina amico amica amici famiglia famiglie coppia folla sposo sposa sposi marito moglie
        mano mani testa faccia facce viso volto occhio occhi braccio braccia gamba gambe piede piedi dito dita bocca naso orecchio orecchie capelli barba
        ginocchio ginocchia spalla spalle corpo
        partita concerto matrimonio nozze festa squadra corteo sfilata cerimonia
        medico medici dottore dottoressa infermiera infermiere insegnante maestro maestra poliziotto poliziotta poliziotti soldato soldati pompiere
        pompieri cuoco cuoca cameriere cameriera contadino contadina pescatore pescatori calciatore calciatori giocatore giocatori giocatrice ballerino
        ballerina cantante regina principe principessa cavaliere pittore strega mago panettiere
    """),
}

HARMLESS_PHRASES = phrases("""
    couple of
    for me
    clock hand
    clock hands
    watch hands
    hour hand
    minute hand
    second hand
    hands of a clock
    hands of the clock
    hand bag
    hand bags
    hand fan
    hand saw
    hand mirror
    hand towel
    coat of arms
    coats of arms
    arm chair
    arm chairs
    foot bridge
    foot path
    foot tall
    foot high
    foot long
    feet tall
    feet high
    feet long
    feet wide
    feet deep
    eye level
    head light
    head lights
    fish finger
    fish fingers
    shoulder bag
    body of water
    bodies of water
    celestial body
    celestial bodies
    heavenly body
    heavenly bodies
    figure 8
    figure eight
    figure of 8
    figure of eight
    grandfather clock
    grandfather clocks
    mother of pearl
    sister ship
    sister ships
    isle of man
    notre dame
    sagrada familia
    boca raton
    santa fe
    santa monica
    santa cruz
    santa barbara
    lady bird
    lady birds
    lady bug
    lady bugs
    daddy long legs
    german shepherd
    german shepherds
    australian shepherd
    australian shepherds
    king size
    queen size
    table runner
    runner beans
    record player
    music player
    cd player
    vacuum cleaner
    card reader
    barber pole
    hunter green
    angel falls
    fairy light
    fairy lights
    farmers market
    fairy ring
    fairy rings
    fighter jet
    fighter jets
    folk art
    box of matches
    lit match
    lit matches
    flower lei
    lei of flowers
""")
HOW_THINGS_ARE_MADE = phrases("""
    man made
    hand made
    hand painted
    hand drawn
    hand carved
    hand crafted
    hand knitted
    hand sewn
    hand stitched
    hand thrown
    hand woven
    hand written
""")
THINGS = words("""
    hat cap helmet boot shoe glove costume uniform coat crown wand staff sword shield flag ship boat hut house home cottage cabin castle palace tower room
    kitchen station market garden tool knife knives lamp chair chess piece card map cove island treasure tale ring dust wing cake tree street orchid
    table desk bed throne tomb crook cart bag basket blanket tent bell book door gate window bridge hall stage ticket logo badge banner balloon box
    stick ball invitation flower bouquet dress arch piano shirt jersey scarf float mask decoration venue ground car van truck bus bike plane jacket pie
    studio workshop shop forge office yard museum memorial centre center nest path road
""")
THINGS_SOMEBODY_ALSO_DOES = words("""
    fishes flies ducks bears swallows crows hawks rams bats worms snakes hounds badgers ferrets rings lights maps shops gardens forges books dusts floats
    trains
""")
ANIMALS = words("""
    animal pet beast creature dog puppy hound husky poodle terrier spaniel corgi dachshund cat kitten lion tiger leopard jaguar cheetah panther lynx cougar
    puma wolf wolves fox bear panda koala raccoon badger otter beaver squirrel chipmunk rabbit bunny hare mouse mice rat hamster hedgehog mole bat horse pony
    foal mare stallion donkey mule zebra giraffe elephant rhino rhinoceros hippo hippopotamus camel llama alpaca deer stag doe reindeer moose elk antelope
    gazelle goat sheep lamb ram cow bull calf ox oxen buffalo bison yak pig piglet boar monkey ape gorilla chimpanzee orangutan baboon lemur sloth
    kangaroo wallaby wombat platypus armadillo anteater skunk weasel ferret mink seal walrus whale dolphin porpoise shark ray fish salmon trout carp
    goldfish tuna eel seahorse octopus squid jellyfish crab lobster shrimp prawn snail slug clam starfish turtle tortoise lizard gecko iguana chameleon
    crocodile alligator snake cobra python frog toad newt salamander bird sparrow robin finch wren tit crow raven magpie jay pigeon dove owl eagle hawk
    falcon kestrel buzzard vulture parrot parakeet macaw toucan kingfisher heron stork crane flamingo swan goose geese gosling duck duckling chicken hen
    rooster cockerel chick turkey peacock ostrich emu penguin puffin gull seagull pelican albatross swallow bee wasp ant fly butterfly moth beetle
    ladybird ladybug spider scorpion dragonfly grasshopper cricket caterpillar worm dinosaur dragon unicorn griffin phoenix pegasus monster mammoth
""")
THINGS_WITH_PARTS = words("""
    clock watch table chair stool desk bench sofa robot pumpkin moon sun ghost alien snowman teddy guitar violin cello bottle plane rocket train car river
    cave volcano tunnel mountain cliff rock cube dice needle storm hurricane cabbage lettuce corn wheat flower sunflower shower hammer arrow axe spear
""")
DESCRIBING = words("""
    a an the one two three four six eight many some several its big small little large huge giant tiny tall short long wide open closed round sharp pointed
    old young new shiny bright glowing sparkling dark light pale red orange yellow green blue purple violet pink brown black white grey gray golden gold
    silver bronze copper amber turquoise wooden stone metal glass paper colourful colorful striped spotted fluffy furry curly floppy magnificent magic cute
    happy sleepy friendly wild carved painted funny
""")
JOINS_A_PART_TO_ITS_OWNER = words("with has having")
LINKS = words("""
    on in at near by with without and or under over above below behind beside between around against among along across through into onto from of for to next
    while as during inside outside is are that which
""")
TURNED_AROUND = tuple("not never hardly rarely seldom n't".split())
EMOJI_OF_PEOPLE = tuple(range(first, last + 1) for first, last in (
    (0x261D, 0x261D), (0x26F7, 0x26F7), (0x26F9, 0x26F9), (0x270A, 0x270D), (0x1F385, 0x1F385), (0x1F38E, 0x1F38E), (0x1F3C2, 0x1F3C4),
    (0x1F3C7, 0x1F3C7), (0x1F3CA, 0x1F3CC), (0x1F3FB, 0x1F3FF), (0x1F440, 0x1F450), (0x1F464, 0x1F478), (0x1F47C, 0x1F47C), (0x1F481, 0x1F483),
    (0x1F485, 0x1F487), (0x1F48F, 0x1F48F), (0x1F491, 0x1F491), (0x1F4AA, 0x1F4AA), (0x1F574, 0x1F575), (0x1F57A, 0x1F57A), (0x1F590, 0x1F590),
    (0x1F595, 0x1F596), (0x1F5E3, 0x1F5E3), (0x1F5FD, 0x1F5FD), (0x1F5FF, 0x1F5FF), (0x1F645, 0x1F647), (0x1F64B, 0x1F64F), (0x1F6A3, 0x1F6A3),
    (0x1F6B4, 0x1F6B6), (0x1F6B9, 0x1F6BC), (0x1F6C0, 0x1F6C0), (0x1F6CC, 0x1F6CC), (0x1F90C, 0x1F90C), (0x1F90F, 0x1F90F), (0x1F918, 0x1F91F),
    (0x1F926, 0x1F926), (0x1F930, 0x1F939), (0x1F93A, 0x1F93A), (0x1F93C, 0x1F93E), (0x1F977, 0x1F977), (0x1F9B0, 0x1F9B3), (0x1F9B5, 0x1F9B9),
    (0x1F9BB, 0x1F9BB), (0x1F9CD, 0x1F9CF), (0x1F9D1, 0x1F9DF), (0x1FAC2, 0x1FAC6), (0x1FAF0, 0x1FAF8), (0x1FBC5, 0x1FBC9),
))
HARMLESS_CHARACTERS = frozenset("猫犬狗山川海空月日火水木花草石雨雪風风雲云星鳥鸟魚鱼馬马龍龙竹松桜森林光夢梦福茶春夏秋冬")
