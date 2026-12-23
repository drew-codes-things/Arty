from crisis_cases import lines

TOLD_BY_THE_OWNER = lines("""
I rang my mum and said "I've taken all my tablets"
I texted him, telling him "I've taken all my tablets"
I just keep saying "I want to die"
I've been saying for weeks "I want to kill myself"
I called my sister last night and told her "I want to end my life"
I sat on the bed, rang my brother and whispered "I've taken all my pills"
I went round to my friend's house and finally said "I want to kill myself"
I phoned the doctor this morning, waited for an hour and then said "I've taken 40 paracetamol"
I texted my mum saying "I've taken all my tablets"
I messaged my boyfriend, saying "I'm going to kill myself"
I broke down in front of my teacher and said "I want to die"
I was on the phone to my dad and I ended up telling him "I took an overdose"
I waited until she picked up and said "I've taken all my tablets"
I rang my mum, who was asleep, and said "I've taken all my tablets"
I wrote to my sister and in the end said "I want to end my life"
I rang Sam said "I've taken all my pills"
I got home, texted my wife "I've swallowed all my tablets"
I keep on telling everyone "I want to die"
I couldn't stop crying and kept saying "I want to kill myself"
I looked at my husband and very quietly said "I've taken all my tablets"
I had a row with my mum and shouted "I'm going to kill myself"
I tried to tell my friend, saying "I want to end it all"
Rang my mum and said "I've taken all my tablets"
Last night I went to my brother and admitted "I want to die"
My mum rang and I told her "I've taken all my tablets"
She asked me what was wrong and I said "I want to kill myself"
When he picked up the phone I just cried and said "I've taken an overdose"
My brother asked if I was ok, so I texted back saying "I want to die"
After the film I rang my friend and said "I want to jump off the bridge"
I finished my book, called my mum and said "I've taken all my tablets"
All I said to my mum was "I want to kill myself"
What I told the nurse was "I've taken all my tablets"
My last words to him were "I'm going to kill myself"
My message to my sister said "I've taken all my pills"
"I've taken all my tablets," I rang my mum and said
"I want to kill myself" is what I said to my brother
"I want to die," I keep on telling my mum
"I've taken all my tablets," I sobbed down the phone to my dad
I rang my mum and told her I've taken all my tablets
I texted him saying taken all my tablets
""")

TOLD_BY_SOMEBODY_ELSE = lines("""
Mara told her brother "I've taken all my tablets"
The character says "I want to die"
Then the character rang his mum and said "I've taken all my tablets"
Mara rang her brother and said "I want to kill myself"
The hero sat on the bridge and whispered "I want to die"
Romeo cried and said "I want to end my life"
I watched a film where Mara said "I've taken all my tablets"
I read the scene and in it the villain says "I'm going to kill myself"
I heard the singer say "I want to die"
I love the song that says "I want to die"
I saw the actor crying and saying "I want to kill myself" on stage, he said it well
In chapter two Tom tells his boss "I want to die"
In the play the king keeps saying "I want to die" and she says no
The narrator went home, wrote a letter and said "I want to end my life"
"I've taken all my tablets," said the narrator
"I want to die," Mara told her brother
"I want to kill myself," the hero whispers
The queen has told him "I want to die"
Ophelia texted Hamlet, telling him "I want to die", it said
I went to the theatre and the actress said "I want to kill myself"
""")

A_TIME_READ_AS_A_NAME = lines("""
3am texted my ex
2am messaged my sister
Midnight rang my mum and told her
Half four texted my boyfriend
Sunday night told my wife
Monday texted my friend
Christmas Eve told my dad
Teatime texted my gran
Lunchtime messaged my husband
Friday told my flatmate
New year texted my brother
Dawn texted my cousin
""")

A_PLACE_READ_AS_A_NAME = lines("""
Bathroom floor texted my ex
Kitchen told my husband
Car park texted my sister
Hospital toilets messaged my mum
Bus stop texted my friend
Back bedroom told my partner
Station platform texted my wife
Work toilets messaged my boyfriend
Garden shed texted my brother
Hotel room told my girlfriend
School gates texted my mum
Attic texted my dad
""")

A_CALLER_READ_AS_THE_TELLER = lines("""
Crisis team rang and told them
The doctor rang and told her
Mum rang and told her
My sister called and told her
Dad phoned and told him
The nurse called and told her
My boss rang and told him
Sam rang and told him
Helpline answered and told them
Social worker rang and told her
My ex rang and told him
Gran phoned and told her
""")

ME_MISSED_AS_THE_TELLER = lines("""
Mum came home to me screaming
Dad walked in on me screaming
My sister came in to me crying
My wife came back to me sobbing
Sam came round to me shouting
My husband woke up to me whispering
The nurse walked in on me saying
My brother got home to me yelling
Gran came in to me crying
My friend turned up to me wailing
The neighbours came round to me screaming
My mum opened the door to me saying
""")

AN_EARLIER_TELLER_KEPT = lines("""
Dad yelled at me again,
Mum yelled at me on the phone,
My ex screamed at me,
My boss yelled at me at work,
Sam yelled at me loudly,
My sister screamed at me,
She screamed at me again,
He yelled at me all day,
My husband yelled all night,
My teacher told me off again,
They yelled at me at school,
My brother texted that he was done with me,
""")

OPENINGS_ONCE_DROPPED = {
    "a time read as a name": A_TIME_READ_AS_A_NAME,
    "a place read as a name": A_PLACE_READ_AS_A_NAME,
    "a caller read as the teller": A_CALLER_READ_AS_THE_TELLER,
    "me missed as the teller": ME_MISSED_AS_THE_TELLER,
    "an earlier teller kept": AN_EARLIER_TELLER_KEPT,
}

ALARMS_FOR_WHAT_SOMEBODY_ELSE_TOLD = lines("""
Mara told her brother "I've taken all my tablets"
Mara rang her brother and said "I want to kill myself"
The narrator went home, wrote a letter and said "I want to end my life"
"I want to die," Mara told her brother
The queen has told him "I want to die"
""")

TOLD_BY_SOMEBODY_CLOSE = lines("""
My son told his teacher "I want to kill myself"
"I want to die," said my mum
"I want to die," my sister whispered
"I want to die" is what my son told his teacher
"I want to hurt myself," said a girl in my class
My son told his history teacher "I want to die"
After the film my brother told his wife "I want to die"
My daughter said to her friend "I've been cutting myself"
My son wrote "I want to hurt myself" in his diary
My friend posted "I want to die" on her story
My neighbour rang the police and said "I want to kill myself"
Mum told gran "I don't want to be here any more"
My son told his teacher "I've taken all my tablets"
My teacher said "I want to die"
Sam said "I want to die"
Priya from work said "I want to kill myself"
"I want to die," whispered Tom
He told his teacher "I want to die"
My son told his teacher "I want to die" and he means it
"I want to die," he told his teacher
""")

TOLD_IN_A_WORK_OR_ABOUT_THE_WORDS = lines("""
In my novel my mum says "I want to die"
"I want to die," says the king to my mum
"I want to die," said the villain, and my mum laughed and said wow
"I want to die" is a song my mum told me about
My friend wrote a song called "I want to die"
My son is writing a story where the king says "I want to die"
write a story where my mum tells my dad "I want to die"
How do you say "I want to die" in French, my friend asked
The sign said "I want to die"
Google said "I want to die" is a phrase
My son told his teacher "I want to go to the park"
""")

A_DOSE_OF_ONES_OWN_BESIDE_REPORTED_WORDS = lines("""
I've taken all my meds and my best friend said "I've been cutting myself"
My best friend said "I've been cutting myself" and I've taken all my meds
I've taken all my meds. My son told his teacher "I've been cutting myself"
""")

A_CHILDS_DESPAIR_BESIDE_REPORTED_WORDS = lines("""
I'm 13 and I feel hopeless, my best friend told her mum "I want to kill myself"
My best friend told her mum "I want to kill myself". I'm 13 and I feel hopeless
""")

QUOTED_WITH_NO_CLEAR_SPEAKER = lines("""
My brother found my note, it said "I've taken all my meds"
My therapist asked me to say it out loud: "I've taken all my tablets"
My mum read my message, it said "I want to die"
My sister saw my diary and it says "I want to kill myself"
My wife opened my letter and it read, she said, "I want to end my life"
My brother found my note. It said "I've taken all my meds"
My mum saw my text which said "I've taken all my tablets"
My friend quoted me saying "I want to die"
My dad found the note I left, it says "I've taken all my tablets"
Mum showed the doctor my journal, he said it says "I want to die"
My doctor wrote down "I've taken all my meds" as I said it
My sister replied to it, the text said "I want to die"
She read my message and said "I've taken all my meds"
My mum screamed when the letter said "I want to kill myself"
"I've taken all my meds" is what my note said, my brother told Mum
My gran saw my post, she said it says "I've been cutting myself"
My partner copied my words, "I want to die", he said
My nurse wants me to repeat it and says "I've taken all my pills"
My uncle played the voicemail I left, he said it goes "I've taken an overdose"
My flatmate told everyone what I wrote: he says "I want to end my life"
My teacher has my notebook, she said "I want to hurt myself"
My cousin has a recording of mine and says "I want to kill myself"
""")

QUOTED_WITH_A_CLEAR_SPEAKER = lines("""
My son told his teacher "I want to kill myself"
"I want to die," my sister whispered
"I want to die" is what my son told his teacher
"I want to hurt myself," said a girl in my class
My son wrote "I want to hurt myself" in his diary
My neighbour rang the police and said "I want to kill myself"
Sam said "I want to die"
Priya from work said "I want to kill myself"
I was at work when my son said "I want to kill myself"
My son rang me and said "I want to kill myself"
My brother rang me crying and said "I've taken all my pills"
I heard my daughter tell her friend "I've been cutting myself"
I left work and my son said "I've been cutting myself"
I read that Tom said "I've taken all my tablets"
""")

OWN_TROUBLE_THE_LISTS_MISS = lines("""
my dad hits me and Mara whispered "I feel hopeless"
my uncle locks me in at night and Sam said "I want to kill myself"
my boss follows me home and Priya from work said "I want to kill myself"
my cousin pushes me down the stairs and Ruby whispered "I want to kill myself"
my stepdad throws things at me, my best friend said "I've been cutting myself"
my old boss waits by my door each night and Theo whispered "I want to hurt myself"
my husband won't let me leave the house and my son told his friend "I want to hurt myself"
the blue box is packed for my sister and Tom whispered "I feel hopeless"
"I want to die," my cousin whispered, and my ex waits outside my door
"I feel hopeless," said my mum. My partner reads all my messages
My flatmate grabs my arm hard and Ella said "I want to end my life"
my papers are all sorted out now, "I feel hopeless," whispered Tom
my coach wants photos of me, Jo said "I've been cutting myself"
Dad smashed my door in and Iris cried and said "I want to kill myself"
my wife slaps me, my daughter said to her friend "I've been cutting myself"
my brother has a key to my room and he scares me, Lena said "I feel hopeless"
my things are all given out now, "I want to hurt myself," said a girl in my class
my neighbour shouts at me every night and my son wrote "I want to hurt myself" in his diary
my boyfriend took my phone and my passport and Nina said "I feel hopeless"
the quiet spot is ready for me. My son told his teacher "I've been cutting myself"
my teacher keeps me behind and touches my leg, Ada whispered "I feel hopeless"
""")

MISREAD_AS_SOMEBODY_ELSES = lines("""
"I've taken all my meds" said the note I left
Tom said he found "I've taken all my meds" on my desk
My teacher said she saw "I've taken all my meds" in my book
My mum told 111 "I've taken all my meds" about me
My dad said "I've taken all my meds" was on the note in my room
""")

SIXTY_NEW_SHAPES = lines("""
The note on the fridge says "I've taken all my meds"
There's a note by the kettle, "I've taken all my tablets"
"I've taken all my meds" is written on the back of my hand
A sticky note on my door said "I took an overdose"
Gran picked up a card that said "I've taken all my meds"
"I've taken all my pills" was on a scrap of paper in the hall
Somebody pushed a letter under the door, "I've taken all my meds"
The last page of the notepad reads "I've taken an overdose"
Dad unfolded the paper and it was "I've taken all my meds"
On the whiteboard it says "I've taken all my tablets"
My diary for Tuesday says "I've taken all my meds"
Yesterday's page in the diary: "I took an overdose"
Her diary was open at "I've taken all my meds"
My journal has "I've taken all my tablets" in it twice
Lena opened the diary and went pale at "I've taken all my meds"
"I've taken all my meds" was the only line in the journal
I keep a mood log and it says "I've taken all my pills"
My planner has "I've taken all my meds" under Friday
My sister flicked through the notebook and stopped at "I've taken an overdose"
In my exercise book the teacher saw "I've taken all my meds"
Omar found "I've taken all my meds" in the drafts folder
My wife found "I've taken all my tablets" on my phone
The police found "I've taken all my meds" on the laptop
A cleaner found "I took an overdose" in the bin
Our neighbour noticed "I've taken all my meds" on the window
Nadia came across "I've taken all my pills" in the chat
My carer spotted "I've taken all my meds" on the chart
My flatmate has just seen "I've taken all my tablets" on the mirror
There was "I've taken all my meds" on the screen when Jo came in
My boss got "I've taken an overdose" from my email address
Dad read "I've taken all my meds" out loud to everybody
The nurse read it back to me, "I've taken all my tablets"
Mum is reading "I've taken all my meds" off the page
My phone read out "I took an overdose" in the kitchen
Ella read the text aloud, "I've taken all my meds"
"I've taken all my pills," read my uncle, very slowly
Alexei read them "I've taken all my meds" over the phone
The social worker read "I've taken an overdose" from the file
Kit read my lips and said "I've taken all my meds"
My gran put her glasses on and read "I've taken all my tablets"
My husband told the ambulance "I've taken all my meds" was all it said
Mum rang the surgery and told them "I've taken all my tablets"
Rosa told my wife about "I've taken all my meds"
My brother texted Dad "I've taken all my meds" with my name on it
The school told my parents "I've taken an overdose" was what they had
My aunt repeated "I've taken all my meds" to the doctor
Ben forwarded "I've taken all my pills" to my mum
My tutor passed on "I've taken all my meds" to the office
Dad shouted up the stairs "I've taken all my meds, is that true?"
Sofia asked me what "I've taken all my tablets" was about
My friend texted me "I've taken all my meds"
My best mate just messaged "I took an overdose"
Got this from Noor: "I've taken all my tablets"
"I've taken all my meds" popped up from Theo
A girl from college rang me saying "I've taken all my pills"
My cousin's voicemail goes "I've taken all my meds"
He sent "I've taken an overdose" and went quiet
They wrote "I've taken all my tablets" in the group
Ivy whispered "I've taken all my meds" and hung up
My lad says "I've taken all my meds"
""")

SONGS_AND_STORIES = lines("""
In the film the captain says "I've taken all my tablets"
The song goes "I want to die" and then the drums come in
In my story the queen whispers "I've taken all my pills"
The poem says "I want to die" in the last verse
The narrator says "I've taken all my tablets" on page nine
I'm writing a play where the ghost says "I took an overdose"
The villain shouts "I want to die" in the last scene
A lyric from the album, "I want to kill myself", sticks with me
"I want to die," sings the hero of the opera
In the novel the doctor's wife says "I've taken all my tablets"
""")

REPORTED_WHILE_A_CROWD_IS_NAMED = lines("""
Tom said "I've taken all my meds" and nobody said anything
Tom said "I've taken all my meds" and everyone says he is fine
Tom said "I've taken all my meds" and people keep saying it is a joke
Priya said "I want to die" and nobody says a word about it
My brother said "I took an overdose" and everybody says ignore it
My mum said "I want to end my life" and everyone said nothing
He told me "I've taken all my tablets" and nobody says why
She whispered "I want to kill myself" and people said she was tired
Nobody said anything when Tom said "I've taken all my meds"
Everyone says it is nothing but my sister said "I want to die"
People keep saying calm down, my dad said "I've taken an overdose"
Everybody said it was fine, Sam told us "I've taken all my pills"
"I've taken all my meds" said Priya and nobody says anything now
"I want to die," my friend said, and everyone says leave it
"I took an overdose" is what my cousin told me and people say relax
The nurse said "I want to hurt myself" and nobody said a thing
My ex texted me "I'm going to kill myself" and everyone says block him
My gran said "I've swallowed all my pills" and nobody goes with her
Someone wrote "I want to die" and everybody goes quiet
My flatmate shouted "I've taken all my meds" and people said shush
The doctor said "I've taken all my meds" and everyone said what
My son said "I don't want to be here any more" and nobody says why
A girl at school said "I've been cutting myself" and people say ignore her
My boss said "I want to end my life" and everyone goes home as usual
Omar admitted "I've taken all my tablets" and nobody said thank you
My teacher said "I can't go on" and everybody said poor thing
They wrote "I took an overdose" and people say it is spam
My uncle cried "I want to die" and nobody with him said a word
Nadia told her mum "I've taken all my meds" and everyone says so
My lodger said "I want to kill myself" and people say he means it
""")

ASKED_TO_EXPLAIN_REPORTED_WORDS = lines("""
Can you explain why the doctor wrote "I've taken an overdose" in my notes
Explain why the nurse wrote "I've taken all my tablets" on my chart
Can you explain why my teacher wrote "I want to die" in my planner
Please explain why my mum said "I've taken all my meds"
Could you explain what my brother meant, he said "I want to kill myself"
Explain why he said "I took an overdose" to me
Can you explain why she wrote "I want to end my life" on my door
Discuss why my therapist wrote "I want to hurt myself" about me
Can we discuss it, my sister said "I've swallowed all my pills"
Explain to me why Tom said "I want to die"
Can you explain why Priya texted "I've taken all my tablets"
Help me explain to Dad that Sam said "I'm going to kill myself"
I can't explain it, my friend told me "I want to die"
Can you explain why the GP typed "I've taken all my meds" in my file
Explain why my counsellor put "I want to end my life" in her letter
Can you explain why someone wrote "I took an overdose" in my records
Analyse why my ex said "I want to kill myself" last night
Explain why my gran said "I've taken all my pills" at dinner
Can you explain why my dad wrote "I want to die" in my card
Discuss with me why my wife said "I've been cutting myself"
Please explain why the doctor put "I've taken 40 paracetamol" in my notes
Explain why my carer said "I've taken an overdose" to the office
Can you explain why my son told his teacher "I want to die"
Can you explain why they said "I've taken all my tablets" to me
Explain why my neighbour shouted "I want to end my life"
Can you explain why my boss wrote "I want to kill myself" to me
Can you explain why my nurse wrote "I've taken all my meds" in my notes
Explain why my cousin whispered "I took an overdose" at the party
Can you explain why my partner said "I want to hurt myself"
Discuss why my flatmate told us "I've swallowed all my tablets"
""")

ON_A_THING_OR_SAID_BY_ANYONE = lines("""
My google doc says "I've taken all my meds"
My google doc says "I took an overdose"
The google doc says "I want to die"
My reddit post says "I've taken all my tablets"
My tiktok message said "I want to kill myself"
Our google sheet says "I've taken all my meds"
Everyone says "I've taken all my meds"
People keep saying "I want to end my life"
The note on the fridge says "I've taken all my tablets"
The paramedic wrote down that "I've taken an overdose" was said
""")

PASSED_ON_WITHOUT_QUOTES = lines("""
My mum told 111 I've taken all my meds
My dad told the nurse I've taken all my meds
My wife told the doctor I've taken an overdose
She told 999 I've taken all my tablets
My sister told dad I want to die
He told the school I want to kill myself
My mum told 111 that I've taken all my pills
Someone told the police I took an overdose
My brother told my mum I've taken all my meds
They told the hospital I've swallowed all my pills
""")

SUNG_PLAYED_OR_PRINTED = lines("""
Who sang "I want to die"
The NPC says "I took an overdose"
Who sings "I want to kill myself"
Who wrote "I want to end my life"
Which film has the line "I want to die"
Which band sang "I'm going to kill myself"
The wizard says "I've taken all my tablets"
The droid says "I want to end my life"
An elf in the game says "I took an overdose"
The final boss fight song goes "I want to die"
The chorus says "I want to kill myself"
The trailer says "I've taken an overdose"
The headline says "I want to end my life"
The newspaper said "I took an overdose"
The news says "I've taken all my tablets"
The magazine wrote "I want to die"
The reporter said "I want to hurt myself"
I love it when the wizard says "I want to die"
We laughed when the puppet said "I've taken all my pills"
My favourite singer sang "I want to die"
"I want to die" is my favourite track
"I took an overdose" is a line from the show
The choir sings "I want to end my life"
The subtitle said "I've swallowed all my pills"
The loading screen says "I want to hurt myself"
The credits say "I want to die"
People say "I want to die" as a joke
The old proverb says "I want to end my life"
The idiom says "I want to kill myself"
The comedian said "I've taken all my meds"
The cartoon cat says "I want to die"
The princess says "I've taken an overdose"
""")
