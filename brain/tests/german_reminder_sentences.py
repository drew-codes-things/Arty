RUN_AT_ONCE = (
    ("Erinnere mich morgen um 9 an den Zahnarzt", "Zahnarzt.", "tomorrow at 9"),
    ("Erinner mich in 20 Minuten an die Pizza", "Pizza.", "in 20 minutes"),
    ("erinnere mich morgen um 9 uhr an den zahnarzt", "Zahnarzt.", "tomorrow at 9am"),
    ("Erinnere mich bitte in einer halben Stunde an die W\u00e4sche.", "W\u00e4sche.", "in half an hour"),
    ("Erinnere mich in einer Viertelstunde an den Tee", "Tee.", "in 15 minutes"),
    ("Erinnere mich in anderthalb Stunden an den Braten", "Braten.", "in 90 minutes"),
    ("Erinnere mich in einer Stunde an den Ofen!", "Ofen.", "in 1 hour"),
    ("Erinnere mich in einer Stunde und 20 Minuten an den Ofen", "Ofen.", "in 80 minutes"),
    ("Erinnere mich in zwanzig Minuten an die Nudeln", "Nudeln.", "in 20 minutes"),
    ("Erinnere mich morgen um Viertel nach acht an den Bus", "Bus.", "tomorrow at quarter past 8"),
    ("Erinnere mich um viertel vor zehn an das Treffen", "Treffen.", "at quarter to 10"),
    ("Erinnere mich morgen um halb acht an die M\u00fclltonne", "M\u00fclltonne.", "tomorrow at 7:30"),
    ("Erinnere mich um zehn nach acht an den Anruf", "Anruf.", "at 10 past 8"),
    ("Erinnere mich heute Abend um 8 an den M\u00fcll", "M\u00fcll.", "tonight at 8"),
    ("Erinnere mich um 20 Uhr an die Tabletten", "Tabletten.", "at 20:00"),
    ("Erinnere mich um 14:30 Uhr an Sam", "Sam.", "at 14:30"),
    ("Erinnere mich \u00fcbermorgen um 10 an die Post", "Post.", "the day after tomorrow at 10"),
    ("Erinnere mich am Freitag um 14 Uhr an die Miete", "Miete.", "on friday at 14:00"),
    ("Erinnere mich am Montagabend um 7 an das Training", "Training.", "monday evening at 7"),
    ("Erinnere mich jeden Tag um 9 an meine Tabletten", "Meine Tabletten.", "every day at 9"),
    ("Erinnere mich jeden Montag um 8 Uhr an die Tonne", "Tonne.", "every monday at 8am"),
    ("Erinnere mich am 3. Januar um 9 an die Steuer", "Steuer.", "on 3 january at 9"),
    ("Erinnere mich am 3.1. um 9 an die Steuer", "Steuer.", "on 3 january at 9"),
    ("Erinnere mich morgen fr\u00fch um 7 an den Koffer", "Koffer.", "tomorrow morning at 7"),
    ("Erinnere mich an den Zahnarzt morgen um 9", "Zahnarzt.", "tomorrow at 9"),
    ("Erinnere mich morgen um 9 daran, den Zahnarzt anzurufen", "Den Zahnarzt anrufen.", "tomorrow at 9"),
    ("Erinnere mich daran, morgen um 9 die Milch zu kaufen", "Die Milch kaufen.", "tomorrow at 9"),
    ("Erinnere mich morgen um 9 daran, dass ich die Bank anrufen muss", "Die Bank anrufen.", "tomorrow at 9"),
    ("Hey Arty, erinnere mich bitte morgen um 9 an den Zahnarzt, danke!", "Zahnarzt.", "tomorrow at 9"),
    ("Morgen um 9 erinnere mich bitte an den Zahnarzt", "Zahnarzt.", "tomorrow at 9"),
    ("Stell mir eine Erinnerung f\u00fcr morgen um 9: Zahnarzt", "Zahnarzt.", "tomorrow at 9"),
    ("Erinnere mich um 20 Uhr an die neue Lampe, bitte", "Die neue Lampe.", "at 20:00"),
    ("Erinnere mich morgen um 9 an Brot und Milch", "Brot und Milch.", "tomorrow at 9"),
    ("Erinnere mich morgen um 9 daran, die Pizza aus dem Ofen zu holen", "Die Pizza aus dem Ofen holen.", "tomorrow at 9"),
    ("Erinnere mich morgen an die Post um 9", "Post.", "tomorrow at 9"),
    ("Erinnere mich um 9 daran, ein Geschenk zu kaufen", "Ein Geschenk kaufen.", "at 9"),
    ("Erinnere mich morgen um 9 an den Termin beim Arzt", "Termin beim Arzt.", "tomorrow at 9"),
    ("Erinnere mich morgen um 9 an den M\u00fcll und die Post", "M\u00fcll und die Post.", "tomorrow at 9"),
    ("Ich brauche eine Erinnerung morgen um 9 an den Zahnarzt", "Zahnarzt.", "tomorrow at 9"),
    ("Erinnere uns um Mitternacht an das Feuerwerk", "Feuerwerk.", "at midnight"),
)
MORE_AFTER_THE_THING = (
    "Erinnere mich morgen um 9 an den Termin bei Mia", "Erinnere mich um 20 Uhr an die neue Lampe im Flur, bitte", "Erinnere mich morgen um 9 an den Anruf bei Dr. Weber",
    "Erinnere mich morgen um 9 an den Zahnarzt im Scherz", "Erinnere mich morgen um 9 an den Zahnarzt zum Spa\u00df", "Erinnere mich morgen um 9 an Milch zum Spass",
    "Erinnere mich morgen um 9 an den Zahnarzt nur ein Beispiel", "Erinnere mich morgen um 9 an den Zahnarzt als Beispiel", "Stell mir eine Erinnerung f\u00fcr morgen um 9: Zahnarzt aus Spa\u00df",
    "Weck mich um 7 im Scherz", "Wecker 7 Uhr zum Spa\u00df", "Timer 20 Minuten nur ein Beispiel",
)
TWO_TIMES = (
    "Erinnere mich um 9 an die Post jeden Tag", "Erinnere mich in 2 Tagen an die Post um 9", "Erinnere mich in 2 Tagen daran, um 9 die Post zu holen",
    "Erinnere mich jeden Tag um 9 an die Post morgen", "Erinnere mich jeden Tag an die Post um 9", "Erinnere mich abends an die Post jeden Tag um 9",
    "Erinnere mich um 9 an den Zug um 10", "Erinnere mich in 20 Minuten an den Zug um 9", "Erinnere mich in 20 Minuten an den Zug vor 8",
    "Erinnere mich in 20 Minuten daran, nach 8 die Post zu holen", "Erinnere mich an die Post am 12 um 9", "Erinnere mich morgen an die Post am Freitag um 9",
)
UNCLEAR_TIMES = (
    "Erinnere mich morgen um 9 oder 10 an den Zahnarzt", "Erinnere mich um f\u00fcnf vor halb acht an den Zug", "Erinnere mich um viertel acht an den Zug",
    "Erinnere mich um 25 Uhr an den Zug", "Erinnere mich morgen um 9 an den Zahnarzt, nein, um 10", "Erinnere mich um 9 an den Zahnarzt am Freitag",
    "Erinnere mich morgen um 9 an den Zahnarzt. Nein, um 10.", "Erinnere mich an den Zug um kurz vor acht", "Erinnere mich morgen an den Zug um kurz vor acht",
    "Erinnere mich jeden Tag an den Zug vor 8",
)
TAKEN_BACK = (
    "Erinnere mich um 9 an die Post bitte nicht", "Erinnere mich um 9 an die Post, war nur ein Scherz", "Erinnere mich um 9 an die Post, schreibt Mia",
    "Erinnere mich an das Konzert vorige Woche um 9", "Erinnere mich um 9 an die Post, Spa\u00df", "Erinnere mich um 9 an die Post, wenn du willst",
    "Erinnere mich um 9 an die Post hat Mia geschrieben", "Erinnere mich um 9 an die Post, so steht es im Brief", "erinnere mich um 9 an die blumen vielleicht",
    "Erinnere mich um 9 an die Post besser nicht", "Erinnere mich um 9 an die Post, das war Quatsch", "Erinnere mich an die Feier vergangenen Freitag um 9",
    "Kannst du mich um 9 an die Post erinnern, oder lieber nicht?", "Erinnere mich um 9 daran, die Post zu holen, war ein Witz",
    "Erinnere mich um 9 an die Post. Bitte nicht.", "Erinnere mich um 9 an die Post. War nur ein Scherz.", "Erinnere mich um 9 an die Post! Nein, doch nicht.",
    "Erinnere mich um 9 an die Post... nicht", "Weck mich um 7, war nur ein Scherz", "Weck mich um 7 bitte nicht", "Stell mir einen Wecker auf 7, schreibt Mia",
    "Weck mich um 7. Nein, doch nicht.",
)
QUESTIONS = (
    "Kannst du mich morgen um 9 an den Zahnarzt erinnern?", "K\u00f6nntest du mich bitte in 20 Minuten daran erinnern, die Pizza rauszuholen?",
    "Kannst du mir einen Wecker auf 7 stellen?", "Kannst du mich morgen um 7 wecken?",
)
NOT_MEANT = (
    "Erinnere mich nicht an den Zahnarzt morgen um 9", "Erinnere mich bitte nicht mehr an die Pizza in 20 Minuten",
    "Bitte erinnere mich morgen um 9 nicht an den Zahnarzt", "Sam sagte: Erinnere mich morgen um 9 an den Zahnarzt",
    "\u201eErinnere mich morgen um 9 an den Zahnarzt\u201c, sagte Sam", "Erinnere mich morgen um 9 an den Zahnarzt, sagte Sam zu mir",
    "Wann erinnerst du mich an den Zahnarzt?", "Erinnere mich daran, was wir gestern um 9 besprochen haben",
    "Kannst du mich daran erinnern, wie der Film um 9 hei\u00dft?", "Stell keinen Wecker auf 7", "Weck mich nicht um 7",
    "Was hei\u00dft: erinnere mich morgen um 9 an den Zahnarzt?", "Wer hat dir gesagt, du sollst mich um 7 wecken?",
    "Du sollst mich nicht um 7:30 wecken", "Tom sagt, du sollst mich um 7:30 wecken", "Tom sagt, dass du mich um 7:30 wecken sollst", "Timer 5 min nicht", "Timer in 5 min bitte nicht",
    "Timer 1 Minute, nein", "Timer 5 min im Scherz", "Wecker 7 Uhr nicht", "Kein Wecker um 7:30",
)
WISHES = (
    "Du sollst mich um 7 wecken", "Du sollst mich um 7:30 wecken", "Du sollst mich morgen um 9 an den Zahnarzt erinnern", "Sie sollen mich um 7 wecken", "Du sollst mir einen Wecker auf 7 stellen",
    "Ich will, dass du mich um 7 weckst", "Ich will, dass du mich morgen um 9 an den Zahnarzt erinnerst", "K\u00f6nnen Sie mich um 7 wecken?", "Bitte einen Wecker um 7", "Wecker 25 Uhr",
)
SEVERAL = (
    "Erinnere mich morgen um 9 an den Zahnarzt und um 10 an die Bank", "Erinnere mich morgen um 9 an den Zahnarzt und spiel Musik",
    "Erinnere mich morgen um 9 an den Zahnarzt. Wie wird das Wetter?",
)
NO_REQUEST = (
    "Das erinnert mich an den Urlaub um 9", "Du erinnerst mich an meine Mutter", "Ich erinnere mich an den Zahnarzt morgen um 9",
    "Ich erinnere mich morgen um 9 selbst an den Zahnarzt", "Erinnerst du dich an das Treffen um 9?", "Erinnerst du dich an morgen um 9?",
    "Hast du mich gestern um 9 an den Zahnarzt erinnert?", "Er hat mich um 9 an den Zahnarzt erinnert", "Woran sollst du mich morgen um 9 erinnern?",
    "Ich habe morgen um 9 einen Zahnarzttermin", "Morgen um 9 bin ich beim Zahnarzt", "Wie stelle ich einen Wecker auf 7?", "Mein Wecker geht um 7",
    "Der Wecker auf 7 war zu laut", "Stell den Wecker aus", "Ich stelle einen Wecker auf 7", "Die Erinnerung an morgen um 9 war falsch",
    "Eine Erinnerung f\u00fcr morgen um 9 habe ich schon",
)
ABOUT_THE_PAST = ("Erinnere mich an das Treffen gestern um 9", "Erinnere mich an die Pizza von gestern um 9")
ALARMS = (
    ("Stell mir einen Wecker auf 7", (7, 0)), ("Stell mir bitte einen Wecker auf 7 Uhr", (7, 0)), ("Stelle einen Wecker f\u00fcr halb acht", (7, 30)),
    ("Stell den Wecker auf Viertel nach sechs", (6, 15)), ("Weck mich um 7", (7, 0)), ("Weck mich morgen um 6:45 Uhr", (6, 45)),
    ("Wecker auf 7", (7, 0)), ("Wecker 7 Uhr", (7, 0)), ("Wecker halb acht", (7, 30)), ("Ich brauche einen Wecker um 7", (7, 0)), ("Wecker morgen um 7", (7, 0)), ("Hallo Arty, Wecker auf 7", (7, 0)), ("Hallo Wecker auf 7", (7, 0)),
)
TIMERS = (
    ("Stell einen Timer auf 20 Minuten", 1200), ("Stell mir einen Timer f\u00fcr eine halbe Stunde", 1800), ("Timer auf zehn Minuten", 600), ("Starte einen Timer f\u00fcr 10 Minuten", 600), ("Ich brauche einen Timer f\u00fcr 10 Minuten", 600), ("Timer eine halbe Stunde", 1800),
)
