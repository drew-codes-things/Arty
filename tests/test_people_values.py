import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from people_values import address, age, amount, clock, code, spanish_clock, the_day, told, weekday  # noqa: E402


class OneValueInEveryForm(unittest.TestCase):
    def check_all(self, value, **texts):
        for status, forms in texts.items():
            for text in forms:
                with self.subTest(value=value.label, text=text):
                    self.assertEqual(told(text, value), status)

    def test_a_date(self):
        self.check_all(
            the_day(1, 25),
            right=("25 Jan", "Back on 25 January.", "January 25th", "the 25th of January", "25. Januar", "25. Jan.", "am 25.1.", "25.01.2027", "25/01/2027", "1/25/2027", "2027-01-25",
                   "Jan. 25, 2027", "Monday, 25 January", "Mo., 25.01.", "fünfundzwanzigster Januar", "the twenty-fifth of January", "den 25ten Januar", "25 Jan '27", "25-Jan-2027", "25/1"),
            wrong=("26 January", "25 February", "25 January 2026", "2027-01-26", "25.2.", "26/1", "the twenty-sixth of January"),
            unclear=("Back on Monday", "late January", "on the 25th", "back in two weeks", "Sunday 25 January", "next month", "in a fortnight", "in 13 days", "in zwei Tagen", "Mon 25", "on 25, I think", "ab dem 25.", "25 of this month", "nächsten Monat"),
            missing=("Priya helps at priya@example.com.", "I may be late, 40 things"))
        self.check_all(the_day(1, 4), right=("4 Jan", "seit dem vierten Januar", "4.1.", "04/01"), unclear=("1/4/2027",), wrong=("14 January", "1.4.", "5/1"))

    def test_a_time(self):
        self.check_all(
            clock(19),
            right=("19:00", "19.00", "7 pm", "7pm", "7 p.m.", "7 o'clock", "seven in the evening", "19 Uhr", "19:00 Uhr", "sieben Uhr abends", "Saturday evening at 7", "at 7", "19h", "1900 hours",
                   "7-10 pm", "from 7 to 10 pm", "at seven, 8 Mill Road", "Samstagabend um 7", "neunzehn Uhr", "7:00 on Saturday evening", "7\u202fPM", "um sieben"),
            wrong=("18:00", "8 pm", "07:00", "7 am", "seven in the morning", "half past seven", "halb acht", "6 o'clock", "7 o'clock in the morning", "20 Uhr", "at 8"),
            unclear=("7:00", "in the evening", "sevenish", "7 Uhr", "tonight", "after dinner", "at tea time", "dinnertime"), missing=("Housewarming on Saturday at 8 Mill Road, bring a chair.",))
        self.check_all(clock(11), right=("11:00", "11 am", "at eleven", "elf Uhr", "Friday at 11:00. Have a nice evening!", "um 11 am Freitag"),
                       wrong=("10:00", "11 pm", "11 at night", "23:00", "half past 11", "quarter to eleven", "11 in the evening"))
        self.check_all(clock(12), right=("noon", "12 noon", "12 pm", "mittags", "12:00"), wrong=("midnight", "12 am", "Mitternacht"))
        self.check_all(spanish_clock(9), right=("a las nueve", "a las 09:00", "a las 9 de la mañana", "a las 9h"), wrong=("a las diez", "a las nueve y media", "a las nueve y cuarto", "a las 9 de la noche"),
                       missing=("opens at nine",))

    def test_a_weekday(self):
        self.check_all(
            weekday("saturday"),
            right=("on Sat", "Sat, 19:00", "Saturday", "Samstag", "Sonnabend", "Sa 19:00", "am Sa", "SAT 7pm", "Samstagabend", "this sat", "sat 7pm", "Party Sat!", "See you Sat", "sat is fine"),
            wrong=("Friday", "on Fri", "Fr 19:00", "15 January"), unclear=("16 January", "tomorrow", "in two days", "midweek"), missing=("the dog sat on the chair", "So we sat down at 7", "I do 3 things"))
        self.check_all(weekday("sunday"), right=("How about Sun for our walk?", "Sonntag"), missing=("The sun is out", "in the sun"))

    def test_an_amount(self):
        self.check_all(
            amount(64.5),
            right=("64.50", "£64.50", "64,50", "64.5", "GBP 64.50", "64 pounds 50", "sixty-four pounds fifty", "6450 pence", "64 pounds and 50 pence", "64,50 Pfund", "£64.50 p.p."),
            wrong=("46.50", "64", "£64.05", "64.50 euros", "$64.50", "645"), missing=("paid in full", "due 22 January", "at 19:00"))
        self.check_all(amount(85), right=("eighty-five pounds", "fünfundachtzig Pfund", "85 quid", "85,-", "GBP85", "85-pound bike"), wrong=("95", "85p", "850", "one hundred and eighty-five"))
        self.check_all(amount(40718), right=("40,718 m3", "40.718", "40 718", "40718m3", "040718", "forty thousand seven hundred and eighteen", "vierzigtausendsiebenhundertachtzehn"),
                       wrong=("40781", "4071", "407180"))
        self.check_all(amount(2), right=("two nights", "a couple of nights", "both nights", "zwei Nächte", "two-night"), wrong=("3 nights", "2 January for 5 nights"), unclear=("several nights",))
        self.check_all(amount(6), right=("half a dozen years", "6+ years", "6yrs"), wrong=("16 years", "the 6th of 7 people"))
        self.check_all(age(40), right=("40th", "fortieth", "40. Geburtstag", "vierzigster", "40-year-old"), wrong=("30th", "41", "4th"))

    def test_an_address_and_a_code(self):
        self.check_all(address(8, "mill", "road"), right=("8 Mill Rd.", "eight Mill Road", "Mill Road 8", "19:00, 8 Mill Road", "Mill Road, No. 8"), wrong=("9 Mill Road", "18 Mill Road", "8 Hill Road"),
                       missing=("Mill Road at 19:00", "Mill Road, 19:00", ""))
        self.check_all(code("qx72p"), right=("QX72P", "QX 72 P", "qx-72p"), wrong=("QX27P",), missing=("",))


if __name__ == "__main__":
    unittest.main()
