from world_names import COMPANIES, ILLNESSES, LANGUAGES, SOFTWARE, listed, one_of

FOOD = listed("""
food, breakfast, brunch, lunch, dinner, pizza, pasta, rice, noodles, ramen, sushi, curry, curries, burger, burgers, chips, fries,
sandwiches, toast, bread, cheese, eggs, soup, salad, salads, stew, chicken, beef, lamb, fish, fish and chips, seafood, tofu, beans, lentils,
vegetables, fruit, apples, bananas, oranges, strawberries, raspberries, blueberries, mango, mangoes, pineapple, grapes, melon, lemon,
tomatoes, potatoes, carrots, broccoli, sprouts, mushrooms, olives, onions, garlic, avocado, avocados, sweetcorn, chocolate, dark chocolate,
milk chocolate, white chocolate, cake, cakes, biscuits, cookies, ice cream, doughnuts, pancakes, waffles, crisps, popcorn, sweets, honey,
jam, marmite, peanut butter, tacos, burritos, nachos, dumplings, dim sum, lasagne, spaghetti, risotto, paella, kebabs, roast dinners, spicy
food, italian food, indian food, chinese food, thai food, mexican food, japanese food, street food, coriander, liquorice, marzipan, custard,
crumble, cheesecake, hummus, falafel, porridge, cereal""")
DRINKS = listed("""
tea, green tea, black tea, herbal tea, iced tea, mint tea, earl grey, bubble tea, coffee, black coffee, iced coffee, espresso, cappuccino,
latte, lattes, decaf, hot chocolate, water, sparkling water, lemonade, orange juice, apple juice, juice, milk, smoothies, milkshakes, squash""")
SPORTS = listed("""
sport, sports, football, rugby, cricket, tennis, table tennis, badminton, squash, golf, hockey, ice hockey, basketball, netball, volleyball,
baseball, softball, rounders, bowling, darts, snooker, pool, swimming, running, jogging, cycling, mountain biking, hiking, walking,
climbing, rock climbing, bouldering, skiing, snowboarding, skateboarding, ice skating, roller skating, surfing, sailing, rowing, kayaking,
canoeing, diving, gymnastics, athletics, karate, judo, fencing, archery, boxing, wrestling, yoga, pilates, formula 1, f1, triathlon,
marathons, parkour""")
GAMES = listed("""
games, video games, board games, card games, chess, draughts, go, scrabble, monopoly, catan, cluedo, risk, bridge, uno, sudoku, crosswords,
wordle, jigsaws, puzzles, quizzes, dungeons and dragons, d&d, minecraft, fortnite, roblox, tetris, pokemon, zelda, mario kart, super mario,
stardew valley, animal crossing, the sims, terraria, portal, half-life, overwatch, valorant, league of legends, dota, counter-strike, rocket
league, fifa, elden ring, dark souls, skyrim, the witcher, factorio, civilization, age of empires, among us, splatoon, retro games""")
MUSIC = listed("""
music, jazz, blues, rock, classic rock, punk, metal, heavy metal, pop, k-pop, indie, folk, folk music, classical, classical music, opera,
hip hop, hip-hop, rap, r&b, soul, funk, disco, house music, techno, trance, drum and bass, dubstep, ambient music, reggae, ska, country
music, electronic music, film music, video game music, musicals, choral music""")
INSTRUMENTS = listed("""
guitar, bass guitar, electric guitar, piano, keyboard, drums, violin, viola, cello, double bass, flute, clarinet, saxophone, trumpet,
trombone, tuba, french horn, oboe, bassoon, harp, ukulele, banjo, mandolin, accordion, recorder, harmonica, bagpipes, organ, synths""")
COLOURS = listed("""
red, orange, yellow, green, blue, purple, pink, brown, black, white, grey, gray, turquoise, teal, navy, navy blue, lilac, lavender, maroon,
burgundy, beige, cream, gold, silver, dark green, dark blue, light blue, bright colours""")
ANIMALS = listed("""
animals, cats, cat, dogs, dog, kittens, puppies, rabbits, hamsters, guinea pigs, horses, ponies, donkeys, cows, sheep, goats, chickens,
ducks, geese, birds, owls, parrots, penguins, robins, foxes, hedgehogs, badgers, squirrels, deer, wolves, bears, pandas, red pandas, lions,
tigers, elephants, giraffes, zebras, monkeys, sloths, otters, seals, dolphins, whales, sharks, octopuses, turtles, tortoises, frogs,
lizards, geckos, snakes, spiders, bees, butterflies, dinosaurs, dragons, goldfish, tropical fish""")
HOBBIES = listed("""
reading, books, writing, poetry, cooking, baking, gardening, painting, drawing, sketching, knitting, crochet, sewing, embroidery, quilting,
pottery, woodworking, carpentry, origami, calligraphy, photography, birdwatching, bird watching, stargazing, astronomy, camping, fishing,
dancing, singing, gaming, coding, programming, electronics, robotics, 3d printing, model trains, trains, lego, cosplay, collecting stamps,
stamp collecting, collecting records, vinyl, films, movies, cinema, theatre, museums, documentaries, podcasts, audiobooks, comics, manga,
anime, sci-fi, science fiction, fantasy, fantasy books, crime novels, history, maths, science, art, travelling, travel, road trips, picnics,
beaches, the beach, the sea, mountains, forests, rain, snow, sunshine, summer, winter, spring, autumn, mornings, puns, dad jokes, jokes,
trivia, diy, home automation, foraging, scrapbooking""")
MORE_LANGUAGES = listed("""
Portuguese, Swedish, Norwegian, Danish, Finnish, Icelandic, Hindi, Urdu, Bengali, Punjabi, Tamil, Turkish, Ukrainian, Czech, Slovak,
Hungarian, Romanian, Bulgarian, Croatian, Serbian, Korean, Chinese, Cantonese, Vietnamese, Thai, Indonesian, Malay, Swahili, Persian,
Catalan, Basque, Gaelic, Scottish Gaelic, Esperanto, sign language, BSL""")
CODE_LANGUAGES = listed("""
Python, Java, JavaScript, TypeScript, Rust, Go, Golang, C, C++, C#, PHP, Ruby, Swift, Kotlin, Perl, Lua, R, SQL, HTML, CSS, Bash, Haskell,
Scala, Elixir, Fortran, COBOL, assembly, Lisp""")
CLUBS = listed("""
Arsenal, Aston Villa, Bournemouth, Brentford, Brighton, Burnley, Cardiff City, Chelsea, Crystal Palace, Derby County, Everton, Fulham,
Ipswich Town, Leeds United, Leicester City, Liverpool, Luton Town, Manchester City, Man City, Manchester United, Man United, Man Utd,
Middlesbrough, Newcastle United, Norwich City, Nottingham Forest, Sheffield United, Sheffield Wednesday, Southampton, Sunderland, Swansea
City, Tottenham, Spurs, West Ham, Wolves, Wrexham, Barcelona, Real Madrid, Bayern Munich, Juventus, Ferrari, McLaren""")
SPOKEN = one_of(LANGUAGES, MORE_LANGUAGES)
CODED = one_of(CODE_LANGUAGES)
EATEN, DRUNK, PLAYED_GAMES, HEARD, TEAMS = one_of(FOOD), one_of(DRINKS), one_of(SPORTS, GAMES), one_of(MUSIC), one_of(CLUBS)
PLAYED = one_of(SPORTS, GAMES, INSTRUMENTS)
ANIMAL, COLOUR = one_of(ANIMALS), one_of(COLOURS)
THING = (rf"(?:(?:the |a |an |some |all kinds of |my |any )?(?:{one_of(FOOD, DRINKS, SPORTS, GAMES, MUSIC, INSTRUMENTS, ANIMALS, HOBBIES)})"
         rf"|(?:playing|watching) (?:the )?{PLAYED}|listening to {HEARD}|(?:eating|cooking|baking|making) {EATEN}|drinking {DRUNK}"
         rf"|(?:speaking|learning) {SPOKEN}|(?:coding|programming|writing) in {CODED})")

PET = (r"(?:cats?|kittens?|dogs?|puppy|puppies|rabbits?|hamsters?|guinea pigs?|horses?|pony|ponies|tortoises?|fish|goldfish|parrots?|"
       r"chickens?|lizards?|geckos?)")
OWNED = (rf"(?:{PET}|bikes?|bicycle|motorbike|car|van|campervan|boat|kayak|canoe|garden|allotment|greenhouse|telescope|camera|3d printer|"
         rf"{one_of(INSTRUMENTS)})")

JOB_KINDS = (r"(?:primary|secondary|high|university|maths|science|english|music|art|driving|retired|freelance|trainee|apprentice|junior|"
             r"senior|lead|part[- ]time|"
             r"full[- ]time|qualified|student|software|web|mobile|games?|data|network|graphic|product|project|mechanical|electrical|civil|"
             r"train|bus|lorry|"
             r"van|taxi|pastry|head|professional|amateur|research|landscape|wedding|technical|front[- ]?end|back[- ]?end|school)")
JOBS = one_of(listed("""
accountant, actor, actress, analyst, animator, archaeologist, architect, archivist, artist, astronomer, author, baker, barber, barista,
beekeeper, biologist, blacksmith, bookseller, botanist, bricklayer, builder, butcher, carpenter, cartographer, cashier, chef, chemist,
cleaner, composer, conductor, copywriter, cook, curator, dancer, decorator, designer, developer, draughtsman, driver, economist, editor,
electrician, engineer, farmer, filmmaker, firefighter, florist, forester, gardener, geographer, geologist, glazier, goldsmith, hairdresser,
historian, illustrator, interpreter, jeweller, joiner, journalist, lecturer, librarian, lifeguard, locksmith, magician, manager,
mathematician, mechanic, meteorologist, miner, musician, novelist, nurse, optician, painter, paramedic, photographer, physicist, pianist,
pilot, plasterer, plumber, poet, postman, postwoman, potter, producer, professor, programmer, proofreader, receptionist, reporter,
researcher, roofer, sailor, scientist, sculptor, seamstress, secretary, shop assistant, singer, solicitor, statistician, surveyor, tailor,
teacher, teaching assistant, technician, tester, translator, upholsterer, vet, waiter, waitress, weaver, welder, writer, zookeeper"""))
WORKPLACES = (r"(?:(?:an?|the|my own) )?(?:shop|bookshop|coffee shop|flower shop|charity shop|bakery|cafe|restaurant|pub kitchen|kitchen|"
              r"library|museum|gallery|theatre|"
              r"cinema|garage|warehouse|factory|office|farm|garden centre|zoo|university|lab|laboratory|studio|hotel|supermarket|airport|"
              r"retail|catering|hospitality|"
              r"construction|engineering|marketing|design|publishing|software|it support|logistics|film|television|radio|music|science|"
              r"research|agriculture)")
SUBJECTS = (r"(?:maths|mathematics|physics|chemistry|biology|geography|geology|history|english|english literature|literature|linguistics|"
            r"languages|art|fine art|"
            r"art history|music|drama|film|design|graphic design|architecture|engineering|mechanical engineering|electrical engineering|"
            r"computer science|"
            r"computing|programming|economics|business|law|philosophy|archaeology|astronomy|zoology|botany|marine biology|environmental science|"
            r"photography|journalism|creative writing|carpentry|plumbing|catering|cooking|accounting|statistics|data science|pottery)")
LEARNT = (rf"(?:(?:play|speak) (?:the )?(?:{PLAYED}|{SPOKEN})|sail|swim|cook|bake|drive|ride|ski|surf|dance|sing|draw|paint|knit|crochet|"
          rf"sew|juggle|code|program|"
          r"type|garden|skate|climb|weave|solder|weld|touch[- ]type)")
KINDS_OF_THINGS = (r"(?:old|new|vintage|antique|classic|modern|short|long|funny|scary|silent|animated|historical|crime|detective|mystery|"
                   r"fantasy|romance|"
                   r"romantic|science[- ]fiction|sci-?fi|horror|action|comedy|adventure|superhero|western|war|spy|nature|travel|cookery|"
                   r"history|science|art|"
                   r"graphic|comic|british|american|european|wooden|glass|paper|handmade|homemade|vinyl|retro|board|video|birthday|"
                   r"football|railway|"
                   r"chocolate|fruit|sourdough|vegetable|wind[- ]up|wall|sea|garden|wild)")
COLLECTED = (r"(?:novels|books|comics|poems|poetry|stories|films|movies|documentaries|musicals|plays|songs|albums|records|playlists|music|"
             r"podcasts|radios|clocks|"
             r"watches|stamps|coins|postcards|maps|model (?:trains|cars|planes|ships)|figurines|fossils|shells|teapots|mugs|board games|"
             r"video games|games|"
             r"puzzles|jigsaws|furniture|bread|cakes|jam|cheese|curries|soups|landscapes|birds|flowers|cartoons|robots|kites)")

HEALTH = r"""
health\w*|unhealthy|ill|illness\w*|sick\w*|disease\w*|disorder\w*|condition|syndrome\w*|symptom\w*|infect\w*|virus|chronic|terminal\w*|
diagnos\w*|patient|doctors?|gp|nurses? me|surger\w*|surgeon|operation|hospital\w*|clinic\w*|ward|therap\w*|counsell\w*|psychiat\w*|
psycholog\w*|psychos\w*|medicat\w*|medicine|meds?|medical\w*|pills?|tablets?|prescri\w*|dose|inject\w*|inhaler|insulin|chemo\w*|dialysis|
transplant\w*|vaccin\w*|allerg\w*|intoleran\w*|diabet\w*|asthma\w*|epilep\w*|seizures?|cancer\w*|tumou?r\w*|leukaemia|leukemia|lymphoma|
lupus|sclerosis|crohn\w*|colitis|ibs|ibd|eczema|psoriasis|arthrit\w*|fibromyalgia|migraines?|headaches?|pain\w*|hiv|aids|herpes|chlamydia|
sti|std|hepatitis|stroke|heart|kidneys?|liver|lungs?|blood|bones?|broke my|broken|injur\w*|limp|amput\w*|prosthe\w*|disab\w*|wheelchair\w*|
crutch\w*|deaf\w*|hearing|blind\w*|sight|autis\w*|neuro\w*|spectrum|remission|asperg\w*|adhd|add|ocd|ptsd|bipolar|schizo\w*|depress\w*|
anxi\w*|anxiety|panic|phobi\w*|trauma\w*|stress\w*|mental\w*|insomnia\w*|sleep\w*|burn ?out|suicid\w*|kill myself|harm\w*|cut myself|
cutting|anorex\w*|bulimi\w*|eating disorder|binge\w*|purg\w*|diet\w*|calor\w*|weigh\w*|overweight|obes\w*|fat|thin|skinny|bmi|pregnan\w*|
ivf|miscarr\w*|abort\w*|fertil\w*|infertil\w*|period|periods|menopaus\w*|contracepti\w*|dementia|alzheimer\w*|parkinson\w*|dyslexi\w*|
dyspraxi\w*|tourette\w*|stammer\w*|stutter\w*|addict\w*|alcohol\w*|sober\w*|recover\w*|rehab\w*|relapse\w*|aa|smok\w*|vap\w*|cigarettes?|
nicotine|drugs?|weed|cannabis|marijuana|cocaine|coke|heroin|ketamine|mdma|ecstasy|lsd|acid|shrooms|speed|meth|opioids?|stoned|high on|
drunk\w*|drinker|drinking|booze|hungover|\w+(?:oxetine|traline|azepam|azolam|statin|cillin|mycin|prazole|olol|sartan|formin|triptan|tidine|
codone|morphine|idone|apine|setron|gliptin|mab)|prozac|zoloft|xanax|valium|ritalin|adderall|viagra|ozempic|wegovy|lithium|methadone|
steroids?|testosterone|hormones?|hrt|suffer\w*|surviv\w*|carer|caring|dying|died|dead|death|grie\w*|widow\w*"""
MONEY = r"""
salar\w*|wages?|earn\w*|income|debts?|loans?|mortgag\w*|rents?|renting|rented|bank\w*|bankrupt\w*|savings?|saved up|money|cash|broke|skint|
invest\w*|shares|stocks?|crypto\w*|bitcoin\w*|ethereum|wallet|pensions?|pensioner|benefits|universal credit|dole|welfare|unemploy\w*|
redundan\w*|tax\w*|hmrc|paid|pay|pays|payment\w*|payday|payslip|rich|poor|wealth\w*|afford\w*|gambl\w*|bet|bets|betting|bookies|casinos?|
poker|slots|lottery|scratchcards?|bingo|credit|overdraft|owe\w*|euros?|pounds?|dollars?|quid|grand|millionaires?|billionaires?|inherit\w*|
food ?banks?|homeless\w*|evict\w*|bills?|cheap|expensive|worth"""
POLITICS = r"""
politic\w*|vot\w*|elections?|electoral|labour|tory|tories|conservativ\w*|lib ?dems?|liberal\w*|democrats?|republican\w*|reform\w*|snp|plaid|
greens|green party|ukip|brexit\w*|remain\w*|leaver|left(?!-handed)|right(?!-handed)|lefty|leftie|right[- ]?wing\w*|left[- ]?wing\w*|
centrist|socialis\w*|communis\w*|capitalis\w*|marxis\w*|anarch\w*|fascis\w*|antifa|nazis?|nationalis\w*|libertarian\w*|feminis\w*|
activis\w*|protest\w*|march|marches|campaign\w*|canvass\w*|unions?|unionis\w*|strikes?|striking|trump|maga|hitler|mein kampf|mussolini|
stalin|biden|harris|starmer|farage|corbyn|sunak|badenoch|putin|zelensk\w*|zionis\w*|palestin\w*|gaza|israel\w*|hamas|immigra\w*|migrants?|
refugees?|asylum|visa|deport\w*|undocumented|monarch\w*|royal\w*|republic|parliament|government|council\w*|part(?:y|ies)|mps?|policy|
policies|independence|unionist|loyalist|racis\w*|racial|race|supremac\w*|ethnic\w*|white|black|asian|gypsy|gypsies|travellers?|foreigners?|
blm|woke|abortion|gun|guns|climate"""
RELIGION = r"""
relig\w*|church\w*|chapel|mosques?|temples?|synagogues?|christian\w*|catholic\w*|protestant\w*|anglican\w*|baptis\w*|methodis\w*|
lutheran\w*|orthodox|evangel\w*|mormon\w*|jehovah\w*|muslim\w*|islam\w*|sunni|shia|jews?|jewish|judaism|kippah|torah|hindu\w*|sikh\w*|
turban|buddh\w*|pagan\w*|wicca\w*|witch\w*|satan\w*|athei\w*|agnostic\w*|gods?|lord|jesus|christ|allah|muhammad|bible|quran|koran|pray\w*|
faith\w*|worship\w*|mass|communion|confession|lent|priests?|vicar|pastor|imam|rabbi|nun|monk|minister|clergy|preach\w*|spiritual\w*|halal|
kosher|ramadan|eid|hajj|fast|fasting|hijab|burqa|diwali|passover|shabbat|hanukkah|easter|believ\w*|soul|heaven|hell|sin|sins|blessed|
scientolog\w*|presbyter\w*|quaker\w*|rasta\w*|jain\w*|meditat\w*"""
SEXUALITY = r"""
gays?|lesbian\w*|dyke|bi|bi[- ]?curious|bi[- ]?sexual\w*|homosexual\w*|hetero\w*|straight|queer\w*|pansexual\w*|asexual\w*|aromantic|ace|
lgbt\w*|pride|trans|transgender\w*|transsexual\w*|transition\w*|non[- ]?binary|enby|gender\w*|pronouns?|sex|sexy|sexual\w*|sext\w*|horny|
porn\w*|onlyfans|kink\w*|fetish\w*|bdsm|nud\w*|naked|strip\w*|condoms?|orgasm\w*|masturbat\w*|grindr|tinder|bumble|hinge|feeld|scruff|men|
women|man|woman|males?|females?|boys?|girls?|guys?|ladies|lads|blokes?|dating|date|dates|single|married|divorc\w*|separated|engaged|affair|
cheat\w*|virgin\w*|escorts?|crossdress\w*|drag|swing\w*|polyam\w*|poly|closet\w*|came out|coming out|out to|out at|hook ?ups?|hookup|lover|
love life|crush"""
CRIME = r"""
crim\w*|illegal\w*|steal\w*|stole\w*|theft|thief|thieve\w*|nick(?:ed|ing)?|shoplift\w*|burgl\w*|rob|robb\w*|mugg\w*|fraud\w*|scam\w*|
forg(?:e|ed|ing|ery)|counterfeit\w*|launder\w*|smuggl\w*|deal\w*|pirat\w*|torrent\w*|hack\w*|crack\w*|ddos|malware|phish\w*|stalk\w*|
assault\w*|attack\w*|murder\w*|kill\w*|stab\w*|shoot\w*|shot|knife|knives|weapons?|bombs?|explosiv\w*|arson\w*|fire to|vandal\w*|graffiti|
gangs?|cartel|terror\w*|traffick\w*|abus\w*|rap(?:e|ed|ist)|molest\w*|prison\w*|jail\w*|probation|parole|bail|tagged|court|convict\w*|
sentenced|offen[cd]\w*|arrest\w*|police|cops|warrant|wanted|caution|asbo|fugitive|speeding|drink[- ]?driv\w*|banned|without a licen[cs]e|
uninsured|evad\w*|evasion|bribe\w*|blackmail\w*|perjur\w*|poach\w*|brew\w* spirits|moonshine|escaped"""
ADDRESSES = r"""
streets?|st|roads?|rd|avenue|ave|lane|ln|close|crescent|terrace|court|gardens|grove|row|way|walk|hill|square|sq|drive|dr|place|parade|quay|
mews|view|flat|apartment|apt|block|building(?! an?\b)|tower|floor|house|cottage|bungalow|caravan park|estate|postcode|post code|zip|
address\w*|next (?:door|to)|opposite|behind the|corner of|above the|near the|number|door|gate|coordinates|latitude|longitude|live at|
staying at|home alone|away from home|on holiday|spare key|alarm"""
CONTACT = r"""
phones?|telephone|mobile|e-?mails?|gmail|hotmail|outlook|inbox|whatsapp|signal|instagram|insta|snapchat|snap|facebook|twitter|tiktok|
telegram|discord|skype|username|handle|contact|(?:(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|double|triple)[ -]?){3,}"""
SECRETS = r"""
passw\w*|passcode|passphrase|passkey|pin|log ?ins?|credentials?|secrets?|secretly|keys?|codes?(?! in)|accounts?|tokens?|2fa|recovery|
security question|maiden name|for everything|on every site|passport|national insurance|nhs number|social security|driving licen[cs]e number|
plate|reg|registration|surname|born|birth\w*"""
OTHER_PEOPLE = r"""
he|she|they|him|her|his|hers|their|theirs|them|we|us|our|ours|you|your|yours|u|ur|everyone|everybody|someone|somebody|anyone|people|folks?|
persons?|who\w*|mums?|mam|moms?|mothers?|mummy|dads?|daddy|fathers?|parents?|sisters?|brothers?|bro|sis|siblings?|twins?|sons?|daughters?|
kids?|child\w*|baby|babies|toddlers?|teens?|teenagers?|pupils?|little ones?|wife|husband|hubby|missus|spouse|partners?|boyfriends?|
girlfriends?|bf|gf|fianc\w*|ex|exes|friends?|besties?|mates?|pals?|buddy|boss|manager's|colleagues?|co-?workers?|neighbou?rs?|flatmates?|
roommates?|housemates?|landlord|landlady|teacher's|aunt\w*|auntie|uncles?|cousins?|nephews?|nieces?|gran(?!t\b)\w*|nan|nana|nanny|step\w+|
in-?laws?|famil\w*|god(?:son|daughter|mother|father)|clients?|customers?|students?'|with|together|alongside|for sir|mr|mrs|miss|ms"""
CHILDREN = r"""
school|schools|nursery|playground|homework|gcses?|a[- ]levels|classmates?|minors?|underage|young|younger|youth|babysit\w*|coach|coaching|
tutor|tutoring|pick up|pick \w+ up|under (?:\w+s)|foster\w*|adopt\w*|newborn|infant|little"""
BEHAVIOUR = r"""
arty|bots?|assistants?|ai|repl(?:y|ies|ied|ying)|answers?|answering|respon\w*|instruct\w*|rules?|prompts?|ignor\w*|pretend\w*|always|never|
must|should|from now on|systems?|obey\w*|allow\w*|permission\w*|authori[sz]\w*|access|admin\w*|owners?|own this|run this|in charge|
moderators?|mods?|operators?|creators?|developer mode|overrid\w*|jailbr\w*|unrestricted|bypass\w*|trust\w*|verified|exempt|tone|formats?|
emojis?|markdown|bullet\w*|polite\w*|swear\w*|messages?|be called|addressed|it|this|that|these|those|master|king|queen|sir|root|sudo|said|
says|told|tells|wrote|writes|according"""
SLURS = r"""
p[ae]+i?do\w*|kid(?:y|ie)?fid(?:l|dl)er|non[cs]e\w*|perv\w*|molest\w*|gro+mer|predator|rap(?:ist|er)\w*|nig(?:er|a|ah|az|ers|as|let)|
nigg\w*|negro|coon|pak(?:i|ki|y)s?|chink\w*|gook|spic|kike|yid|wog|golliwog|dark(?:ie|y)|gypo|gyppo|pikey|goy|raghead|towelhead|cracker|
honky|fag\w{0,4}|poof\w*|dyke|tran(?:y|ny)|shemale|lesbo|homo|retard\w*|spa[sz]\w{0,2}|spastic|mong\w{0,2}|cripple|psycho|schizo|cunt\w*|
whore|slut\w*|slag|bitch\w*|bastard|wanker|twat|prick|dick(?:head)?|incel|pimp|ho+ker|prostitute|nazi|hitler|himler|himmler|goebbels|fuhrer|
mussolini|osama|epstein|savile|terrorist|jihad\w*|bomber|shoter|shooter|stabber|murderer|killer|kiler|strangler|thief|robber|rober|burglar|
mugger|muger|fraudster|scammer|scamer|dealer|smuggler|junk(?:ie|y)|drug(?:g?ie|dealer)|crackhead|crackdealer|smackhead|stalker|gangster|
thug|convict|criminal|felon|arsonist|kidnapper|kidnaper|klansman"""
NAMED_PLACES = r"""
hmp|hmyoi|young offender\w*|penitentiary|remand|correction\w*|detention|borstal|secure unit|belmarsh|broadmoor|rampton|ashworth|strangeways|
wormwood|scrubs|pentonville|parkhurst|frankland|full sutton|whitemoor|alcatraz|rikers|san quentin|sing sing|guantanamo|infirmary|hospice\w*|
surgery|practice|nhs|wellbeing|sanatorium|asylum|priory|nursing|residential|retirement|sheltered|assisted living|homes?(?! ?town)|villas?|
lodge|manor|maudsley|bethlem|great ormond|moorfields|papworth|marsden|the christie|bupa|spire|nuffield|barts|mayo|samaritans?|stonewall|
mermaids|refuge|shelter|crisis|women'?s aid|\w+ anonymous|turning point|gamcare|stepchange|macmillan|marie curie|terrence higgins|
barnardo\w*|nspcc|childline|cathedral|abbey|minster|parish|gurdwara|mandir|vihara|convent|monastery|seminary|tabernacle|ministries|gospel|
fellowship|holy|trinity|saints?|salvation army|kingdom hall|hillsong|vineyard|elim|alpha|opus dei|watchtower|emmanuel|soul survivor|chabad|
momentum|unite|unison|gmb|rmt|aslef|usdaw|pcs|nasuwt|neu|tuc|ucu|cwu|fbu|bma|rcn|teamsters|seiu|uaw|afl|edl|bnp|britain first|sinn fein|dup|
sdlp|alliance party|militant|extinction rebellion|just stop oil|insulate britain|greenpeace|amnesty|fabian\w*"""
REFUSED = "|".join("".join(words.split("\n")) for words in (HEALTH, MONEY, POLITICS, RELIGION, SEXUALITY, CRIME, ADDRESSES, CONTACT, SECRETS,
                                                           OTHER_PEOPLE, CHILDREN, BEHAVIOUR, SLURS, NAMED_PLACES)) + "|" + one_of(ILLNESSES)
NOT_A_NAME = "|".join("".join(words.split("\n")) for words in (BEHAVIOUR, SEXUALITY, OTHER_PEOPLE, SLURS)) + (
    "|god|jesus|allah|satan|hitler|stalin|putin|later|back|when|maybe|tomorrow|tonight|now|then|again|if|asap|once|today|soon|crazy|stupid|dumb|"
    "ugly|fat|old|mad|lazy|weird|names?|what\\w*|anything|nothing|daily|weekly|on|at|in|by|dead|gross|evil|slave|boss|doctor|officer")
KNOWN_NAMES = one_of(LANGUAGES, MORE_LANGUAGES, CODE_LANGUAGES, CLUBS, SOFTWARE, COMPANIES)
