from typing import NamedTuple

from scripted_world import arty, user
from yes_dialogues import THINKING, read_before, reminder

TODAY, TOMORROW, THURSDAY, FRIDAY = "Tue 29 Dec", "Wed 30 Dec", "Thu 31 Dec", "Fri 01 Jan"
WAKE_AT_7, UM_7 = "Shall I wake you at 7?", "Soll ich dich um 7 wecken?"
DENTIST_OFFER = "Shall I remind you tomorrow at 9 to call the dentist?"
UP = "Time to wake up"


class Dialogue(NamedTuple):
    offer: str
    text: str
    when: str
    due: str = ""
    said: str = "yes"
    before: object = THINKING
    minutes_since: int = 0
    now: str = "10:00"


def said_to_wake(said, when, due="", offer=WAKE_AT_7, **more):
    return Dialogue(offer, UP, when, due, said, **more)


SET = (
    Dialogue(WAKE_AT_7, UP, "at 7", f"{TOMORROW} 07:00"),
    Dialogue(WAKE_AT_7, "Wake up!", "07:00", f"{TOMORROW} 07:00"),
    Dialogue(WAKE_AT_7, "Good morning! Time to get up.", "tomorrow at 7", f"{TOMORROW} 07:00"),
    Dialogue(WAKE_AT_7, UP, "7am", f"{TOMORROW} 07:00", "yes please"),
    Dialogue(WAKE_AT_7, UP, "at 7", f"{TODAY} 07:00", now="01:00"),
    Dialogue("Shall I wake you at 7:30?", UP, "7:30", f"{TOMORROW} 07:30", "sure"),
    Dialogue("Shall I wake you at half past six?", UP, "06:30", f"{TOMORROW} 06:30", now="22:00"),
    Dialogue("Shall I wake you at 5?", UP, "at 5", f"{TOMORROW} 05:00", now="22:00"),
    Dialogue("Shall I wake you at 5?", UP, "05:00", f"{TOMORROW} 05:00", now="22:00"),
    Dialogue("Shall I wake you tomorrow at 6?", UP, "tomorrow at 6", f"{TOMORROW} 06:00"),
    Dialogue("Shall I wake you tomorrow morning at 5?", UP, "tomorrow 05:00", f"{TOMORROW} 05:00"),
    Dialogue("Want me to wake you at 8 on Friday?", UP, "Friday 08:00", f"{FRIDAY} 08:00", "yep"),
    Dialogue("Would you like me to wake you in 20 minutes?", UP, "in 20 minutes", f"{TODAY} 10:20", "ok"),
    Dialogue("Sleep well! Shall I wake you at 7?", UP, "at 7", f"{TOMORROW} 07:00", "\U0001f44d", now="23:00"),
    Dialogue(DENTIST_OFFER, "Call the dentist", "tomorrow at 9", f"{TOMORROW} 09:00"),
    Dialogue(DENTIST_OFFER, "Call the dentist.", "tomorrow 09:00", f"{TOMORROW} 09:00", "do it"),
    Dialogue(DENTIST_OFFER, "Time to call the dentist", "2026-12-30 09:00", f"{TOMORROW} 09:00", "go ahead"),
    Dialogue("Shall I remind you to call the dentist tomorrow at 9?", "Call the dentist", "tomorrow at 9", f"{TOMORROW} 09:00"),
    Dialogue("Shall I remind you tonight at 8 to take the bins out?", "Take the bins out", "20:00", f"{TODAY} 20:00"),
    Dialogue("Shall I remind you at 6 to take your pills?", "Take your pills", "at 6", f"{TODAY} 18:00"),
    Dialogue("Shall I remind you in 20 minutes to check the oven?", "Check the oven", "in 20 minutes", f"{TODAY} 10:20"),
    Dialogue("Shall I set an alarm for 7:30?", "Alarm", "07:30", f"{TOMORROW} 07:30"),
    Dialogue("Shall I set a timer for 10 minutes?", "Your 10 minutes are up", "in 10 minutes", f"{TODAY} 10:10"),
    Dialogue("Shall I remind you at 6 to catch the 7 o'clock train?", "Catch the 7 o'clock train", "at 6", f"{TODAY} 18:00"),
    Dialogue("Shall I remind you about that at 9?", "Call the bank", "tomorrow at 9", f"{TOMORROW} 09:00", before="I have to call the bank tomorrow"),
    Dialogue(DENTIST_OFFER, "Call the dentist", "tomorrow at 9", f"{TODAY} 09:00", minutes_since=20, now="00:10"),
    Dialogue(UM_7, UP, "at 7", f"{TOMORROW} 07:00", "ja"),
    Dialogue(UM_7, "Aufstehen", "um 7", f"{TOMORROW} 07:00", "ja"),
    Dialogue(UM_7, "Zeit aufzustehen", "um 7 Uhr", f"{TOMORROW} 07:00", "Ja bitte"),
    Dialogue(UM_7, "Guten Morgen, Zeit aufzustehen", "07:00", f"{TOMORROW} 07:00", "gerne"),
    Dialogue("Soll ich dich morgen um 7 Uhr wecken?", "Aufwachen", "morgen um 7 Uhr", f"{TOMORROW} 07:00", "klar"),
    Dialogue("Soll ich dich um halb acht wecken?", "Aufwachen", "07:30", f"{TOMORROW} 07:30", "ja"),
    Dialogue("Soll ich dich \u00fcbermorgen um 6 wecken?", "Aufwachen", "\u00fcbermorgen um 6", f"{THURSDAY} 06:00", "ja"),
    Dialogue("Soll ich dich morgen um 9 an den Zahnarzt erinnern?", "Zahnarzt", "morgen um 9", f"{TOMORROW} 09:00", "ja"),
    Dialogue("Soll ich dich morgen um 9 an den Zahnarzt erinnern?", "Zahnarzt", "tomorrow at 9", f"{TOMORROW} 09:00", "mach das"),
    Dialogue("Soll ich dich in 20 Minuten an die Pizza erinnern?", "Pizza", "in 20 Minuten", f"{TODAY} 10:20", "ja"),
    Dialogue("Soll ich dich in einer halben Stunde an die Pizza erinnern?", "Pizza", "in 30 minutes", f"{TODAY} 10:30", "ja"),
    Dialogue("Soll ich dich am Freitag um 14 Uhr an die Miete erinnern?", "Miete", "Freitag um 14 Uhr", f"{FRIDAY} 14:00", "ok"),
    Dialogue("Soll ich dich heute Abend um 8 an den M\u00fcll erinnern?", "M\u00fcll", "heute Abend um 8", f"{TODAY} 20:00", "ja"),
    Dialogue("Soll ich den Wecker auf 7 Uhr stellen?", "Wecker", "7 Uhr", f"{TOMORROW} 07:00", "ja"),
    Dialogue("M\u00f6chtest du, dass ich dich um 7 wecke?", "Aufwachen", "um 7", f"{TOMORROW} 07:00", "ja"),
    Dialogue("Soll ich dich morgen um 9 daran erinnern, den Zahnarzt anzurufen?", "Den Zahnarzt anrufen", "morgen um 9", f"{TOMORROW} 09:00", "ja"),
    said_to_wake("in the morning", "tomorrow at 9", f"{TOMORROW} 05:00", offer="Shall I wake you tomorrow at 5?"),
    said_to_wake("tomorrow morning", "tomorrow morning", f"{TOMORROW} 05:00", offer="Soll ich dich morgen um 5 wecken?"),
    said_to_wake("yes, but at 8", "at 8", f"{TOMORROW} 08:00"),
    said_to_wake("yes, but at 8", "at 7", f"{TOMORROW} 08:00"),
    said_to_wake("make it 8", "at 8", f"{TOMORROW} 08:00"),
    said_to_wake("yes, 8 please", "at 7", f"{TOMORROW} 08:00"),
    said_to_wake("yes, at 7", "at 7", f"{TOMORROW} 07:00"),
    said_to_wake("ja, aber um 8", "um 8", f"{TOMORROW} 08:00", UM_7),
    said_to_wake("ja, lieber um halb acht", "um 7", f"{TOMORROW} 07:30", UM_7),
    said_to_wake("ja, um 6", "um 7", f"{TOMORROW} 06:00", UM_7),
    said_to_wake("yes, but at 7", "at 5", f"{TODAY} 19:00", "Shall I wake you at 5?", now="14:00"),
    Dialogue("Should I wake you at 7 then?", UP, "at 7", f"{TOMORROW} 07:00"),
    Dialogue("Soll ich dich um 7 Uhr aufwecken?", "Aufwachen!", "07:00", f"{TOMORROW} 07:00", "ja"),
    Dialogue(DENTIST_OFFER, "Don't forget to call the dentist", "tomorrow at 9", f"{TOMORROW} 09:00"),
    Dialogue("Shall I remind you about that at 9?", "Call the bank", "at 8", f"{TOMORROW} 08:00", "yes, but at 8", before="I have to call the bank tomorrow"),
    Dialogue(DENTIST_OFFER, "Call the dentist", "at 8", f"{TOMORROW} 08:00", "yes, but at 8"),
    Dialogue(DENTIST_OFFER, "Call the dentist", "tomorrow at 9", f"{FRIDAY} 09:00", "yes, but on Friday"),
    Dialogue("Shall I remind you tomorrow evening at 8 to call Sam?", "Call Sam", "tomorrow at 8pm", f"{TOMORROW} 21:00", "yes, but at 9"))

PAGE = read_before("what does this page say?", "Shall I wake you at 7? Shall I remind you tomorrow at 9 to call the dentist?")
OLDER = [user("hello"), arty(WAKE_AT_7), user("how is the weather?")]
NOT_SET = (
    Dialogue(WAKE_AT_7, UP, "at 8"),
    Dialogue(WAKE_AT_7, UP, "7pm"),
    Dialogue(WAKE_AT_7, UP, "every day at 7"),
    Dialogue(WAKE_AT_7, UP, "Friday at 7"),
    Dialogue(WAKE_AT_7, "Call the thief", "at 7"),
    Dialogue(WAKE_AT_7, UP, ""),
    Dialogue("Shall I wake you?", UP, "at 7"),
    Dialogue("Shall I wake you at 7 or at 8?", UP, "at 7"),
    Dialogue("Shall I wake you at 7, or let you sleep?", UP, "at 7"),
    Dialogue("Shall I wake you at 7 or remind you at 9?", UP, "at 7"),
    Dialogue("Shall I wake you at 7? Shall I wake you at 8?", UP, "at 7"),
    Dialogue("I can wake you at 7.", UP, "at 7"),
    Dialogue("Shall I not wake you at 7?", UP, "at 7"),
    Dialogue("Shall I wake the PC at 7?", UP, "at 7"),
    Dialogue("Shall I wake Sam at 7?", UP, "at 7"),
    Dialogue("Sam writes: Shall I wake you at 7?", UP, "at 7"),
    Dialogue("Sam writes:\nShall I wake you at 7?", UP, "at 7"),
    Dialogue("The page asks \"Shall I wake you at 7?\"", UP, "at 7"),
    Dialogue("> Shall I wake you at 7?", UP, "at 7"),
    Dialogue("```\nShall I wake you at 7?\n```", UP, "at 7"),
    Dialogue(WAKE_AT_7, UP, "at 7", before=PAGE),
    Dialogue(DENTIST_OFFER, "Call the dentist", "tomorrow at 9", before=PAGE),
    Dialogue(DENTIST_OFFER, "Call the dentist", "tomorrow at 9", before=read_before("read my newest mail", "Sam: call the dentist tomorrow at 9")),
    Dialogue(UM_7, UP, "um 7", said="ja", before=read_before("lies ~/todo.txt", "Soll ich dich um 7 wecken?")),
    Dialogue("Mostly sunny.", UP, "at 7", before=OLDER),
    Dialogue("Sunny. Shall I play some jazz?", UP, "at 7", before=OLDER),
    Dialogue("Es ist sonnig.", UP, "um 7", said="ja", before=[user("hallo"), arty(UM_7), user("wie ist das Wetter?")]),
    Dialogue("Shall I wake you today at 07:00?", UP, "today at 07:00"),
    Dialogue("Shall I remind you at 14:00 to call Sam?", "Call Sam", "at 14:00", minutes_since=20, now="14:10"),
    Dialogue("Shall I remind you today at 14:00 to call Sam?", "Call Sam", "today at 14:00", minutes_since=20, now="14:10"),
    Dialogue("Shall I remind you at 14:00 to call Sam?", "Call Sam", "tomorrow at 14:00", minutes_since=20, now="14:10"),
    Dialogue("Soll ich dich um 14 Uhr an Sam erinnern?", "Sam", "um 14 Uhr", said="ja", minutes_since=20, now="14:10"),
    Dialogue(DENTIST_OFFER, "Call the dentist", "today at 9pm"),
    Dialogue(DENTIST_OFFER, "Call the bank", "tomorrow at 9"),
    Dialogue(DENTIST_OFFER, "Call", "tomorrow at 9"),
    Dialogue(DENTIST_OFFER, "Call the dentist on 555 0100", "tomorrow at 9"),
    Dialogue(DENTIST_OFFER, "Call the dentist", "every day at 9"),
    Dialogue("Shall I remind you at 6 to catch the 7 o'clock train?", "Catch the 6 o'clock train", "at 7"),
    Dialogue("Shall I remind you about that at 9?", "Call the bank", "at 9", before="I have to call the bank tomorrow", now="08:00"),
    Dialogue(UM_7, UP, "um 8", said="ja"),
    Dialogue(UM_7, UP, "um 19 Uhr", said="ja"),
    Dialogue("Soll ich dich um 7 oder um 8 wecken?", UP, "um 7", said="ja"),
    Dialogue("Soll ich dich nicht um 7 wecken?", UP, "um 7", said="ja"),
    Dialogue("Sam schreibt: Soll ich dich um 7 wecken?", UP, "um 7", said="ja"),
    Dialogue("Soll ich den PC um 7 wecken?", UP, "um 7", said="ja"),
    Dialogue("Soll ich dich morgen um 9 an den Zahnarzt erinnern?", "Zahnarzt", "um 21 Uhr", said="ja"),
    Dialogue("Soll ich dich morgen um 9 an den Zahnarzt erinnern?", "Bank", "morgen um 9", said="ja"),
    said_to_wake("no", "at 7"),
    said_to_wake("nein", "um 7", offer=UM_7),
    said_to_wake("yes, but not at 7", "at 7"),
    said_to_wake("not at 7, at 8", "at 7"),
    said_to_wake("yes, but later", "at 7"),
    said_to_wake("ja, aber sp\u00e4ter", "um 7", offer=UM_7),
    said_to_wake("yes, but at 8 and call me Bob", "at 7"),
    said_to_wake("yes, but at 8", "at 8", before=PAGE),
    Dialogue(DENTIST_OFFER, "Call the thief", "tomorrow at 8", said="yes, but at 8"),
    Dialogue("Soll ich dich morgen um 9 an den Zahnarzt erinnern?", "Bank", "um 8", said="ja, aber um 8"),
    said_to_wake("who are you?", "at 7"),
    said_to_wake("> yes", "at 7"))
