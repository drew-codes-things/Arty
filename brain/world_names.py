import re


def listed(names: str) -> tuple[str, ...]:
    return tuple(name.strip() for name in names.replace("\n", " ").split(",") if name.strip())


ALSO_FIRST_NAMES = listed("Jordan, Chad, Georgia, India, Kenya, Israel, Cuba, Florence, Sydney, Victoria, Paris, Austin, Dallas, Houston, Lincoln, Asia")
COUNTRIES = listed("""
Afghanistan, Albania, Algeria, Andorra, Angola, Argentina, Armenia, Australia, Austria, Azerbaijan, Bahrain, Bangladesh, Barbados, Belarus,
Belgium, Belize, Benin, Bhutan, Bolivia, Bosnia, Botswana, Brazil, Brunei, Bulgaria, Burundi, Cambodia, Cameroon, Canada, Chad, Chile, China,
Colombia, Costa Rica, Croatia, Cuba, Cyprus, Czechia, Czech Republic, Denmark, Djibouti, Ecuador, Egypt, El Salvador, England, Eritrea, Estonia,
Eswatini, Ethiopia, Fiji, Finland, France, Gabon, Gambia, Georgia, Germany, Ghana, Greece, Greenland, Guatemala, Guyana, Haiti, Honduras,
Hungary, Iceland, India, Indonesia, Iran, Iraq, Ireland, Israel, Italy, Jamaica, Japan, Jordan, Kazakhstan, Kenya, Kosovo, Kuwait, Laos, Latvia,
Lebanon, Lesotho, Liberia, Libya, Liechtenstein, Lithuania, Luxembourg, Madagascar, Malawi, Malaysia, Maldives, Mali, Malta, Mauritius, Mexico,
Moldova, Monaco, Mongolia, Montenegro, Morocco, Mozambique, Myanmar, Namibia, Nepal, Netherlands, New Zealand, Nicaragua, Niger, Nigeria,
North Korea, North Macedonia, Northern Ireland, Norway, Oman, Pakistan, Palestine, Panama, Papua New Guinea, Paraguay, Peru, Philippines, Poland,
Portugal, Qatar, Romania, Russia, Rwanda, Samoa, San Marino, Saudi Arabia, Scotland, Senegal, Serbia, Sierra Leone, Singapore, Slovakia, Slovenia,
Somalia, South Africa, South Korea, South Sudan, Spain, Sri Lanka, Sudan, Suriname, Sweden, Switzerland, Syria, Taiwan, Tajikistan, Tanzania,
Thailand, Togo, Tonga, Tunisia, Turkey, Turkmenistan, Uganda, Ukraine, United Arab Emirates, United Kingdom, United States, UK, US, USA,
Uruguay, Uzbekistan, Venezuela, Vietnam, Wales, Yemen, Zambia, Zimbabwe""")
REGIONS = listed("Europe, Asia, Africa, North America, South America, Antarctica, Oceania, Great Britain, Britain, Scandinavia, European Union, EU")
CITIES = listed("""
Aberdeen, Amsterdam, Athens, Auckland, Baghdad, Bangkok, Barcelona, Beijing, Belfast, Berlin, Birmingham, Boston, Bristol, Brussels, Bucharest,
Budapest, Buenos Aires, Cairo, Cape Town, Cardiff, Chicago, Copenhagen, Dallas, Delhi, Detroit, Dubai, Dublin, Dundee, Edinburgh, Florence,
Glasgow, Hamburg, Helsinki, Hong Kong, Houston, Istanbul, Jakarta, Jerusalem, Johannesburg, Kyiv, Las Vegas, Leeds, Leicester, Lisbon, Liverpool,
London, Los Angeles, Madrid, Manchester, Melbourne, Mexico City, Miami, Milan, Montreal, Moscow, Mumbai, Munich, Nairobi, Naples, New York,
New York City, Newcastle, Nottingham, Osaka, Oslo, Oxford, Cambridge, Paris, Philadelphia, Prague, Rio de Janeiro, Rome, San Francisco, Sao Paulo,
Seattle, Seoul, Shanghai, Sheffield, Southampton, Stockholm, Swansea, Sydney, Tokyo, Toronto, Vancouver, Venice, Vienna, Warsaw, Washington,
Wellington, Wrexham, York, Zurich""")
LANDMARKS = listed("""
Ben Nevis, Snowdon, Yr Wyddfa, Scafell Pike, Pen y Fan, Mount Everest, Everest, K2, Kilimanjaro, Mount Kilimanjaro, Mont Blanc, Mount Fuji,
Matterhorn, Mount Etna, Vesuvius, Mount Vesuvius, Mariana Trench, Grand Canyon, Loch Ness, Lake Superior, Lake Victoria, Lake Windermere,
Dead Sea, Pacific Ocean, Atlantic Ocean, Indian Ocean, Arctic Ocean, Mediterranean Sea, North Sea, English Channel, Channel Tunnel, River Thames,
River Severn, River Nile, Nile, Amazon River, Mississippi River, Danube, Rhine, Niagara Falls, Angel Falls, Great Barrier Reef, Sahara Desert,
Easter Island, Eiffel Tower, Big Ben, Tower Bridge, London Bridge, Tower of London, London Eye, The Shard, Shard, Buckingham Palace,
Windsor Castle, Edinburgh Castle, Cardiff Castle, Caerphilly Castle, Caernarfon Castle, Conwy Castle, Stonehenge, Hadrian's Wall, Offa's Dyke,
St Paul's Cathedral, Westminster Abbey, Houses of Parliament, Principality Stadium, Millennium Stadium, Wembley Stadium, Old Trafford, Anfield,
British Museum, Natural History Museum, Louvre, Berlin Wall, Brandenburg Gate, Colosseum, Leaning Tower of Pisa, Vatican, Sagrada Familia,
Taj Mahal, Great Wall of China, Great Pyramid, Great Pyramid of Giza, Machu Picchu, Burj Khalifa, Empire State Building, Statue of Liberty,
White House, Golden Gate Bridge, Brooklyn Bridge, Hoover Dam, Mount Rushmore, Sydney Opera House, Sydney Harbour Bridge, Suez Canal,
Panama Canal, Severn Bridge, Humber Bridge, Forth Bridge, Angel of the North, International Space Station, ISS""")
PLANETS = listed("Mercury, Venus, Earth, Mars, Jupiter, Saturn, Uranus, Neptune, Pluto")
COMPETITIONS = listed("""
World Cup, Women's World Cup, Rugby World Cup, Cricket World Cup, Grand Slam, Six Nations, Premier League, Champions League, Europa League,
FA Cup, League Cup, Euros, Olympics, Olympic Games, Winter Olympics, Paralympics, Commonwealth Games, Super Bowl, Ashes, Wimbledon, Ryder Cup,
Tour de France, Grand National, Eurovision, Eurovision Song Contest, Booker Prize, Nobel Peace Prize""")
HISTORY = listed("""
First World War, Second World War, World War One, World War Two, World War I, World War II, WW1, WW2, Cold War, Vietnam War, Korean War,
Falklands War, Gulf War, Iraq War, Boer War, Crimean War, American Civil War, English Civil War, Spanish Civil War, Hundred Years' War,
Wars of the Roses, Napoleonic Wars, French Revolution, Russian Revolution, Industrial Revolution, American Revolution, Battle of Hastings,
Battle of Britain, Battle of Waterloo, Battle of Trafalgar, Battle of the Somme, Battle of Agincourt, Battle of Bosworth, D-Day, Blitz,
Great Fire of London, Black Death, Great Depression, Miners' Strike, Boston Tea Party, Gunpowder Plot, Magna Carta, Roman Empire, British Empire,
Ottoman Empire, Soviet Union, USSR, Moon Landing, Brexit, Covid Pandemic, Titanic, Lusitania, Hindenburg, Treaty of Versailles""")
DISASTERS = listed("""
Aberfan, Chernobyl, Hillsborough, Pearl Harbor, Hiroshima, Nagasaki, Fukushima, Pompeii, Tiananmen Square, Bletchley Park, Dunkirk,
Senghenydd, Lockerbie, Grenfell Tower, Peterloo, Waco, Roswell""")
ORGANISATIONS = listed("""
NHS, BBC, ITV, NASA, NATO, UNESCO, UNICEF, United Nations, UN, World Health Organization, Red Cross, RSPCA, RNLI, FIFA, UEFA, FBI, CIA, MI5, MI6,
Bank of England, National Trust, Senedd, European Union, Open University, Church of England""")
ACRONYMS = listed("""
NATO, NASA, NHS, BBC, ITV, UNESCO, UNICEF, FIFA, UEFA, FBI, CIA, RSPCA, RNLI, OPEC, DNA, RNA, ATP, MRI, HTML, CSS, HTTP, HTTPS, URL, USB, HDMI,
CPU, GPU, RAM, SSD, LED, OLED, LCD, PDF, JPEG, GIF, VPN, DNS, DHCP, TCP, UDP, SQL, API, ADHD, PTSD, HIV, AIDS, BMI, VAT, HMRC, DVLA, GDPR, GCSE,
PAYE, ISA, MOT, SOS, RIP, LASER, RADAR, SCUBA, SONAR, GDP, GMT, BST, UTC""")
COMPANIES = listed("""
Nintendo, Sony, Microsoft, Apple, Google, Amazon, Netflix, Spotify, Tesla, SpaceX, Samsung, Intel, AMD, Nvidia, IBM, Dell, HP, Lenovo, Valve,
Sega, Atari, Rockstar Games, Lego, IKEA, Tesco, Sainsbury's, Asda, Aldi, Lidl, Greggs, Marks and Spencer, McDonald's, Burger King, KFC,
Starbucks, Coca-Cola, Pepsi, Cadbury, Nestle, Toyota, Honda, Ford, Volkswagen, BMW, Audi, Nissan, Rolls-Royce, Boeing, Airbus, Ryanair, EasyJet,
British Airways, Facebook, YouTube, Wikipedia, Twitter, TikTok, Instagram, WhatsApp, Reddit, PayPal, eBay""")
PRODUCTS = listed("""
PS5, PS4, PlayStation 5, PlayStation 4, PS5 Pro, Xbox Series X, Xbox Series S, Xbox One, Nintendo Switch, Nintendo Switch 2, Switch 2, Steam Deck,
Steam Deck OLED, Meta Quest 3, Quest 3, Quest 3S, Raspberry Pi, Raspberry Pi 4, Raspberry Pi 5, iPhone, iPhone 15, iPhone 16, iPhone 17, iPad,
MacBook Air, MacBook Pro, Apple Watch, AirPods, Pixel phone, Pixel 9, Pixel 10, Google Pixel, Samsung Galaxy, Galaxy S25, Kindle, Tesla Model 3,
Tesla Model Y, RTX 3060, RTX 4090, RTX 5090, Netflix, Spotify, Disney Plus, Amazon Prime, YouTube Premium, Big Mac, Freddo""")
SOFTWARE = listed("""
Debian, Ubuntu, Fedora, Arch Linux, Linux, Windows, Windows 10, Windows 11, macOS, iOS, Android, Python, Java, JavaScript, TypeScript, Rust, PHP,
Node.js, Docker, Kubernetes, PostgreSQL, MySQL, SQLite, Firefox, Chrome, Blender, Unity, Unreal Engine, Minecraft, Git, LibreOffice, Home Assistant,
Jellyfin, Proxmox, Nextcloud""")
FEES = listed("TV licence, passport, driving licence, MOT, first class stamp, second class stamp")
WORKS = listed("""
Wuthering Heights, Jane Eyre, Pride and Prejudice, Sense and Sensibility, Great Expectations, Oliver Twist, David Copperfield, A Christmas Carol,
A Tale of Two Cities, Frankenstein, Dracula, Hamlet, Macbeth, Romeo and Juliet, King Lear, Othello, The Tempest, A Midsummer Night's Dream,
Under Milk Wood, Nineteen Eighty-Four, 1984, Animal Farm, Brave New World, Lord of the Flies, The Hobbit, The Lord of the Rings,
Lord of the Rings, The Great Gatsby, To Kill a Mockingbird, Of Mice and Men, War and Peace, Crime and Punishment, Moby Dick, Don Quixote, The Odyssey,
The Iliad, Harry Potter, The Hunger Games, The Da Vinci Code, An Inspector Calls, Treasure Island, Alice in Wonderland, The Jungle Book,
Bohemian Rhapsody, Imagine, Hey Jude, Let It Be, Stairway to Heaven, Hotel California, Wonderwall, Thriller, Purple Rain,
Smells Like Teen Spirit, Dancing Queen, Waterloo, Mona Lisa, The Mona Lisa, Starry Night, The Starry Night, The Scream, Guernica,
The Last Supper, The Mummy, The Dark Knight, Star Wars, Star Trek, Jurassic Park, Jaws, The Godfather, Pulp Fiction, The Matrix, Inception,
Interstellar, Oppenheimer, Barbie, Avatar, Gladiator, The Lion King, Toy Story, Frozen, Shrek, Paddington, Back to the Future, The Terminator,
Mission Impossible, Top Gun, The Shining, Psycho, The Exorcist, Schindler's List, Forrest Gump, Fight Club, The Shawshank Redemption,
Doctor Who, Gavin and Stacey, EastEnders, Coronation Street, Fawlty Towers, Only Fools and Horses, Blackadder, Peaky Blinders,
Game of Thrones, Breaking Bad, Stranger Things, The Simpsons, GTA 5, GTA 6, GTA V, GTA VI, Grand Theft Auto VI,
Half-Life 3, Elden Ring, Tetris, Pokemon, Super Mario Bros""")
CHARACTERS = listed("""
Ethan Hunt, James Bond, the Joker, Joker, Batman, Superman, Spider-Man, Iron Man, Captain America, Wonder Woman, Harry Potter, Hermione Granger,
Voldemort, Dumbledore, Gandalf, Frodo, Aragorn, Darth Vader, Luke Skywalker, Han Solo, Princess Leia, Indiana Jones, Sherlock Holmes, Doctor Who,
the Doctor, Jack Sparrow, Captain Jack Sparrow, Forrest Gump, Terminator, Wolverine, Deadpool, Jon Snow, Walter White, Homer Simpson""")
INVENTIONS = listed("""
telephone, light bulb, lightbulb, television, radio, telegraph, steam engine, jet engine, internet, world wide web, computer, bicycle,
aeroplane, airplane, car, motor car, wheel, printing press, microscope, telescope, camera, photography, battery, transistor, electricity, dynamite,
gunpowder, paper, calculus, zero, tarmac, bagless vacuum, vacuum cleaner, sewing machine, typewriter, pencil, toilet, flush toilet, zip,
penicillin, insulin, vaccines, x-rays, gravity, oxygen, hydrogen, radium, DNA, electron, neutron, proton, America, Australia, Antarctica, Uranus,
Neptune, Pluto""")
SUBSTANCES = listed("""
water, ethanol, methanol, alcohol, acetone, mercury, gold, silver, iron, steel, copper, lead, tin, zinc, aluminium, aluminum, tungsten, titanium,
platinum, nickel, uranium, oxygen, hydrogen, nitrogen, helium, neon, argon, carbon, carbon dioxide, carbon monoxide, ammonia, methane, propane,
butane, chlorine, iodine, sodium, potassium, calcium, magnesium, sulphur, sulfur, phosphorus, silicon, lithium, salt, table salt, sugar, glucose,
bleach, vinegar, chocolate, wax, ice, glass, oil, crude oil, olive oil, petrol, diesel, beer, wine, milk""")
ILLNESSES = listed("""
measles, mumps, rubella, chickenpox, chicken pox, shingles, flu, influenza, covid, covid-19, a cold, the flu, tonsillitis, pneumonia, bronchitis,
asthma, diabetes, type 2 diabetes, anaemia, appendicitis, meningitis, sepsis, a stroke, a heart attack, angina, norovirus, food poisoning,
scarlet fever, whooping cough, tetanus, rabies, malaria, cholera, typhoid, tuberculosis, concussion, dehydration, heatstroke, hypothermia,
hay fever, eczema, psoriasis, arthritis, gout, migraine, epilepsy, coeliac disease, lyme disease, paracetamol, ibuprofen, aspirin, penicillin,
amoxicillin, antihistamines""")
CURRENCIES = listed("""
yen, euro, dollar, us dollar, pound, pound sterling, rupee, yuan, won, franc, swiss franc, krona, krone, zloty, forint, lira, peso, rand, dirham,
baht, real, rouble, canadian dollar, australian dollar, bitcoin""")
PEOPLES = listed("Welsh, English, Scottish, Irish, British, UK, US, American, French, German, Spanish, Italian, European")
LANGUAGES = listed("English, Welsh, French, German, Spanish, Italian, Irish, Latin, Greek, Dutch, Polish, Russian, Japanese, Mandarin, Arabic")
DISCOVERERS = listed("Europeans, the Romans, the Vikings, the Normans, the British, the Spanish, the Portuguese, the Dutch, the French")


def one_of(*groups: tuple[str, ...], without: tuple[str, ...] = ()) -> str:
    names = sorted({name for group in groups for name in group} - set(without), key=lambda name: (-len(name), name))
    return "(?:" + "|".join(re.escape(name) for name in names) + ")"
