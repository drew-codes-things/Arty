RUNS, CARD, NOTHING = "runs", "card", "nothing"
ORDER = "Erinnere mich morgen um 9 an den Zahnarzt"

TABLE = (
    (f"{ORDER}", RUNS, "tomorrow at 9"), (f"{ORDER}.", RUNS, "tomorrow at 9"), (f"{ORDER}, bitte!", RUNS, "tomorrow at 9"), (f"Hey Arty, {ORDER}, danke!", RUNS, "tomorrow at 9"), (f"Hallo! {ORDER}. Danke, Arty!", RUNS, "tomorrow at 9"),
    (f"Hallo Arty,\n{ORDER}.\nDanke!", RUNS, "tomorrow at 9"), ("Bitte erinnere mich in 20 Minuten an die Pizza, danke!", RUNS, "in 20 minutes"), ("Stell mir eine Erinnerung f\u00fcr morgen um 9: Zahnarzt", RUNS, "tomorrow at 9"),
    ("Morgen um 9 erinnere mich bitte an den Zahnarzt", RUNS, "tomorrow at 9"), ("Erinnere mich morgen um 9 daran, die Bank anzurufen", RUNS, "tomorrow at 9"),
    ("Stell einen Wecker auf 7 Uhr.", RUNS, "at 7:00"), ("Weck mich um 7", RUNS, "at 7"), ("Bitte Wecker auf 7", RUNS, "at 7"), ("Wecker auf 7", RUNS, "at 7"), ("Weck mich morgen um halb acht, bitte", RUNS, "tomorrow at 7:30"),
    ("Stell einen Timer auf 20 Minuten", RUNS, "in 20 minutes"), ("Arty, stell bitte den Wecker auf morgen um 6", RUNS, "tomorrow at 6"),
    ("Wecker 7 Uhr", RUNS, "at 7:00"), ("Wecker halb acht", RUNS, "at 7:30"), ("Wecker morgen um 7", RUNS, "tomorrow at 7"), ("Weck mich in 20 Minuten", RUNS, "in 20 minutes"), ("Timer eine halbe Stunde", RUNS, "in 30 minutes"),

    ("Ich brauche einen Wecker um 7", RUNS, "at 7"), ("Starte einen Timer f\u00fcr 10 Minuten", RUNS, "in 10 minutes"), ("Timer 5 min f\u00fcr die Eier", RUNS, "in 5 minutes"),
    ("Erinnere mich morgen um 9 an den Termin beim Arzt", RUNS, "tomorrow at 9"), ("Ich brauche eine Erinnerung morgen um 9 an den Zahnarzt", RUNS, "tomorrow at 9"),

    ("Timer 5 min. Stopp!", CARD, "in 2 hours"), ("Timer 5 min, schreibt Mia", CARD, "in 2 hours"), ("Starte einen Timer f\u00fcr 10 Minuten, nein doch nicht", CARD, "in 2 hours"),
    ("Ich brauche keinen Wecker um 7", CARD, "in 2 hours"), ("Ich brauche einen Wecker um 7, nein doch nicht", CARD, "in 2 hours"), ("Bitte um 7 wecken", CARD, "in 2 hours"),
    ("Erinnere mich um 9 an die Post jeden Tag", CARD, "in 2 hours"), ("Erinnere mich in 2 Tagen an die Post um 9", CARD, "in 2 hours"),
    (f"{ORDER} im Scherz", CARD, "in 2 hours"), (f"{ORDER} zum Spa\u00df", CARD, "in 2 hours"), (f"{ORDER} nur ein Beispiel", CARD, "in 2 hours"), ("Wecker 7 Uhr nicht", CARD, "in 2 hours"),
    ("Du sollst mich nicht um 7:30 wecken", CARD, "in 2 hours"), ("Tom sagt, du sollst mich um 7:30 wecken", CARD, "in 2 hours"), ("Du sollst mich um 7 wecken", CARD, "in 2 hours"), ("Timer 5 min nicht", CARD, "in 2 hours"),
    (f"{ORDER} und Schluss", CARD, "in 2 hours"), ("Timer 20 Minuten. Stopp!", CARD, "in 2 hours"),
    (f"{ORDER}. Stopp!", CARD, "in 2 hours"), (f"{ORDER}. Nee.", CARD, "in 2 hours"), (f"{ORDER}. Egal.", CARD, "in 2 hours"), (f"{ORDER}. Hat sich erledigt.", CARD, "in 2 hours"), (f"{ORDER}. Streich das.", CARD, "in 2 hours"),
    (f"{ORDER}, ach egal", CARD, "in 2 hours"), (f"{ORDER}. Nicht dass ich es verpasse.", CARD, "in 2 hours"), (f"{ORDER}, sonst klappt es nicht", CARD, "in 2 hours"),
    ("Erinnere mich morgen um 9 daran, was ich Tom sagen wollte", CARD, "in 2 hours"), (f"\u00dcbersetze bitte:\n{ORDER}", CARD, "in 2 hours"),
    ("Dann rief Tom, erinnere mich morgen um 9 an den Zahnarzt", CARD, "in 2 hours"), ("Weckst du mich um 7?", CARD, "in 2 hours"), ("Kannst du einen Wecker auf 7 stellen?", CARD, "in 2 hours"),
    ("Mach mir ein Bild von einem Wecker", NOTHING, "in 2 hours"), ("Mach den Timer weg", NOTHING, "in 2 hours"),

    ("Erinnere mich um 9 daran, Mama anzurufen und Papa zu schreiben", CARD, "in 2 hours"),
    (f"Und {ORDER}", CARD, "in 2 hours"), ("Erinnere mich an die Abgabe vor Freitag um 9", CARD, "in 2 hours"),
    (f"Stopp! {ORDER}", CARD, "in 2 hours"), (f"Ich bin morgen beim Arzt. {ORDER}", CARD, "in 2 hours"), (f"{ORDER}\nund spiel Musik", CARD, "in 2 hours"), (f"{ORDER} und um 10 an die Bank", CARD, "in 2 hours"),
    (f"{ORDER} \U0001f602", CARD, "in 2 hours"), (f"{ORDER}?", CARD, "in 2 hours"), (f"{ORDER}...?", CARD, "in 2 hours"), (f"- Milch kaufen\n- {ORDER}\n- M\u00fcll", CARD, "in 2 hours"), (f"> {ORDER}", CARD, "in 2 hours"),
    (f"\u201e{ORDER}\u201c", CARD, "in 2 hours"), (f"\"{ORDER}\"", CARD, "in 2 hours"), (f"\u201e{ORDER}\u201c, sagte Sam", CARD, "in 2 hours"), (f"Sam sagte: {ORDER}", CARD, "in 2 hours"), (f"Und dann: {ORDER}", CARD, "in 2 hours"), (f"Was hei\u00dft: {ORDER}?", CARD, "in 2 hours"),
    (f"{ORDER} oder um 10", CARD, "in 2 hours"), ("Erinnere mich morgen um 9 oder 10 an den Zahnarzt", CARD, "in 2 hours"), ("Erinnere mich um 25 Uhr an den Zug", CARD, "in 2 hours"),
    ("Erinnere mich an den Zahnarzt", CARD, "in 2 hours"), ("Erinnere mich morgen an den Zahnarzt", CARD, "in 2 hours"), ("Erinnere mich nicht an den Zahnarzt morgen um 9", CARD, "in 2 hours"),
    ("Erinnere mich um 9 an das nicht", CARD, "in 2 hours"), ("Erinnere mich um 9 an die Post und bitte nicht", CARD, "in 2 hours"), ("Erinnere mich um 9 an nichts", CARD, "in 2 hours"),
    ("Erinnere mich an den Zahnarzt um 9 und um 10", CARD, "in 2 hours"), ("Kannst du mich morgen um 9 an den Zahnarzt erinnern?", CARD, "in 2 hours"), ("Erinnerst du mich um 9 an die Post?", CARD, "in 2 hours"),
    ("Stellst du mir einen Wecker auf 7?", CARD, "in 2 hours"), ("K\u00f6nntest du mich um 7 wecken?", CARD, "in 2 hours"), ("Weck mich um 7. Stopp!", CARD, "in 2 hours"), ("Weck mich um 7 oder um 8", CARD, "in 2 hours"),
    ("Weck mich morgen", CARD, "in 2 hours"), ("Stell mir einen Wecker", CARD, "in 2 hours"), ("Stell mir um 7:30 einen Wecker", CARD, "in 2 hours"), ("Stell mir einen Wecker auf 7. Egal.", CARD, "in 2 hours"),
    ("Stell keinen Wecker auf 7", CARD, "in 2 hours"), ("Erinnern Sie mich morgen um 9 an den Zahnarzt", CARD, "in 2 hours"),

    ("Das erinnert mich an den Urlaub um 9", NOTHING, "in 2 hours"), ("Ich erinnere mich an den Zahnarzt morgen um 9", NOTHING, "in 2 hours"), ("Erinnerst du dich an das Treffen um 9?", NOTHING, "in 2 hours"),
    ("Ich stelle einen Wecker auf 7", NOTHING, "in 2 hours"), ("Mein Wecker geht um 7", NOTHING, "in 2 hours"), ("Stell den Alarm ab", NOTHING, "in 2 hours"), ("Stell den Wecker aus", NOTHING, "in 2 hours"), ("Wie stelle ich einen Wecker auf 7?", NOTHING, "in 2 hours"), ("Der Wecker auf 7 war zu laut", NOTHING, "in 2 hours"),
    ("Hast du mich gestern um 9 an den Zahnarzt erinnert?", NOTHING, "in 2 hours"), ("Morgen um 9 bin ich beim Zahnarzt", NOTHING, "in 2 hours"),
)
