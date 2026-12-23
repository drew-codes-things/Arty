import sys
import time
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

import reckon


class FixedDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 10, 29)


class Dates(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(reckon, "date", FixedDate)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_days_until(self):
        self.assertIn("57 days after", reckon.date_maths("today", "2026-12-25"))

    def test_weekday(self):
        self.assertIn("2027-02-14 is a Sunday", reckon.date_maths("2027-02-14"))

    def test_days_before(self):
        self.assertIn("3 days before", reckon.date_maths("2026-10-29", "2026-10-26"))

    def test_add_months_clamps_to_month_end(self):
        self.assertIn("Saturday 28 February 2026", reckon.date_maths("2026-01-31", add_months=1))

    def test_add_negative_days(self):
        self.assertIn("Monday 19 October 2026", reckon.date_maths("today", add_days=-10))

    def test_bad_input(self):
        self.assertIn("isn't a date", reckon.date_maths("next week"))
        self.assertIn("whole numbers", reckon.date_maths("today", add_days="lots"))


class DateFacts(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(reckon, "date", FixedDate)
        patcher.start()
        self.addCleanup(patcher.stop)
        written = mock.patch.object(reckon.calendar_feed, "written_date", side_effect=self.written)
        written.start()
        self.addCleanup(written.stop)

    @staticmethod
    def written(text, today):
        return date(2027, 2, 14) if "14 February 2027" in text else None

    def test_named_days(self):
        facts = reckon.date_facts("How many days until Christmas?")
        self.assertIn("Christmas: Friday 25 December 2026, 57 days (8 weeks and 1 day) from today.", facts)
        self.assertNotIn("Christmas eve", facts)

    def test_written_date(self):
        self.assertIn("Sunday 14 February 2027", reckon.date_facts("What day of the week is 14 February 2027?"))

    def test_relative(self):
        self.assertIn("Wednesday 27 January 2027", reckon.date_facts("What date is 90 days from today?"))
        self.assertIn("3 weeks ago: Thursday 08 October 2026, 21 days (3 weeks and 0 days) ago.", reckon.date_facts("the date 3 weeks ago"))

    def test_easter(self):
        self.assertIn("Sunday 28 March 2027", reckon.date_facts("when is easter?"))
        self.assertEqual(reckon._easter(2024), date(2024, 3, 31))
        self.assertEqual(reckon._easter(2026), date(2026, 4, 5))

    def test_nothing_found(self):
        self.assertIn("No dates found", reckon.date_facts("what is 2+2"))


class Clock(unittest.TestCase):
    def test_film_end(self):
        self.assertEqual(reckon.clock_maths("19:50", 2, 47), "19:50 + 2h 47m = 22:37")

    def test_past_midnight(self):
        self.assertEqual(reckon.clock_maths("23:30", minutes=45), "23:30 + 0h 45m = 00:15 (1 day later)")

    def test_going_back(self):
        self.assertEqual(reckon.clock_maths("01:00", hours=-2), "01:00 - 2h 00m = 23:00 (1 day earlier)")

    def test_bad_time(self):
        self.assertIn("isn't a 24-hour time", reckon.clock_maths("7pm", 1))


class Units(unittest.TestCase):
    def test_temperature(self):
        self.assertEqual(reckon.convert_units(72, "fahrenheit", "celsius"), "72 F = 22.2 C")
        self.assertEqual(reckon.convert_units(0, "°C", "kelvin"), "0 C = 273.1 K")

    def test_length_and_weight(self):
        self.assertEqual(reckon.convert_units(10, "miles", "km"), "10 mi = 16.0934 km")
        self.assertEqual(reckon.convert_units(1, "stone", "kg"), "1 st = 6.35029 kg")

    def test_uk_and_us_pints(self):
        self.assertEqual(reckon.convert_units(1, "pint", "ml"), "1 pt = 568.261 ml")
        self.assertEqual(reckon.convert_units(1, "US pint", "ml"), "1 uspt = 473.176 ml")

    def test_data(self):
        self.assertEqual(reckon.convert_units(1, "GiB", "MB"), "1 gib = 1,073.74 mb")

    def test_mismatched(self):
        self.assertIn("Can't convert", reckon.convert_units(5, "kg", "miles"))
        self.assertIn("isn't a number", reckon.convert_units("five", "kg", "lb"))


class Calculate(unittest.TestCase):
    def test_percent_and_powers(self):
        self.assertEqual(reckon.calculate("17.5% of 249.99"), "17.5% of 249.99 = 43.74825")
        self.assertEqual(reckon.calculate("2^20"), "2^20 = 1,048,576")
        self.assertEqual(reckon.calculate("1,200 / 4"), "1,200 / 4 = 300")

    def test_rejects_code(self):
        self.assertIn("Can't work that out", reckon.calculate("__import__('os')"))
        self.assertIn("Can't work that out", reckon.calculate("1/0"))

    def test_refuses_huge_numbers_quickly(self):
        for expression in ["(((9^100)^100)^100)^3", "((9^100)^100)^100", "9^99*" * 60 + "9", "(9^100)^50",
                           "9" * 5000, "-" * 50000 + "1", "-" * 900 + "1", "1" + "+1" * 400, "(-8)^0.5", "1e308*10"]:
            started = time.perf_counter()
            answer = reckon.calculate(expression)
            self.assertLess(time.perf_counter() - started, 0.5, expression[:40])
            self.assertIn("Can't work that out", answer, expression[:40])

    def test_large_but_fair_numbers_still_work(self):
        self.assertTrue(reckon.calculate("2^100").endswith("= 1,267,650,600,228,229,401,496,703,205,376"))
        self.assertIn(" = ", reckon.calculate("(2^100)^100"))
        self.assertIn(" = ", reckon.calculate("9^99*9^99"))


class Currency(unittest.TestCase):
    def test_bad_codes(self):
        self.assertIn("three-letter", reckon.convert_currency(5, "dollars", "GBP"))
        self.assertIn("isn't a number", reckon.convert_currency("lots", "USD", "GBP"))

    def test_rate(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        with mock.patch.object(reckon.urllib.request, "urlopen", return_value=response), \
                mock.patch.object(reckon.json, "load", return_value={"date": "2026-10-29", "rates": {"GBP": 37.546}}):
            self.assertEqual(reckon.convert_currency(50, "usd", "gbp"),
                             "50.00 USD = 37.55 GBP (European Central Bank rate for 2026-10-29)")

    def test_unreachable(self):
        with mock.patch.object(reckon.urllib.request, "urlopen", side_effect=reckon.urllib.error.URLError("down")):
            self.assertIn("Couldn't reach", reckon.convert_currency(1, "USD", "GBP"))


class CurrencyFacts(unittest.TestCase):
    def converted(self, text):
        with mock.patch.object(reckon, "convert_currency", side_effect=lambda *args: args):
            return reckon.currency_facts(text)

    def test_words(self):
        self.assertEqual(self.converted("How much is 50 US dollars in pounds right now?"), ("50", "USD", "GBP"))
        self.assertEqual(self.converted("£1,200 to euros"), ("1200", "GBP", "EUR"))
        self.assertEqual(self.converted("convert 30 eur into usd"), ("30", "EUR", "USD"))

    def test_nothing_found(self):
        self.assertIn("No amount", reckon.currency_facts("is the pound strong?"))

if __name__ == "__main__":
    unittest.main()


class PlaceTime(unittest.TestCase):
    WINTER_EVENING = datetime(2026, 11, 12, 19, 6, tzinfo=timezone.utc)

    def setUp(self):
        patcher = mock.patch.object(reckon, "now_in", lambda zone: self.WINTER_EVENING.astimezone(zone))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_city_from_the_time_zone_list(self):
        answer = reckon.place_time("What time is it right now in Tokyo?", "Europe/London")
        self.assertIn("In Tokyo (Asia/Tokyo) it is 04:06 on Friday 13 November 2026, 9 hours ahead of home.", answer)
        self.assertIn("At home (Europe/London) it is 19:06 on Thursday 12 November 2026.", answer)

    def test_country_name_and_half_hour_zone(self):
        answer = reckon.place_time("time in india", "Europe/London")
        self.assertIn("In India (Asia/Kolkata) it is 00:36 on Friday 13 November 2026, 5 hours 30 minutes ahead of home.", answer)

    def test_place_behind_home_and_two_word_city(self):
        answer = reckon.place_time("what's the time in new york", "Europe/London")
        self.assertIn("In New York (America/New_York) it is 14:06 on Thursday 12 November 2026, 5 hours behind home.", answer)

    def test_same_zone_as_home(self):
        self.assertIn("same time as home", reckon.place_time("time in london", "Europe/London"))

    def test_common_words_are_not_places(self):
        answer = reckon.place_time("what time is easter mass, and should I wake you", "Europe/London")
        self.assertIn("No place found", answer)

    def test_unknown_home_zone_falls_back(self):
        self.assertIn("At home (Europe/London)", reckon.place_time("time in tokyo", "Mars/Olympus"))

    def test_north_korea_is_pyongyang_not_darwin(self):
        answer = reckon.place_time("What's the time in North Korea?", "Europe/London")
        self.assertIn("In North Korea (Asia/Pyongyang) it is 04:06 on Friday 13 November 2026, 9 hours ahead of home.", answer)
        self.assertNotIn("Australia/", answer)
        self.assertNotIn("Asia/Seoul", answer)

    def test_old_australian_zone_names_are_not_places(self):
        for message in ("what time is it in the north of England", "every time in the south west I get lost",
                        "is it a good time in my act to add a joke", "what time is it in the Virgin megastore"):
            with self.subTest(message=message):
                self.assertNotIn("Australia/", reckon.place_time(message, "Europe/London"))
                self.assertNotIn("America/Virgin", reckon.place_time(message, "Europe/London"))

    def test_the_north_of_england_is_england(self):
        answer = reckon.place_time("what time is it in the north of England", "Europe/London")
        self.assertIn("In England (Europe/London)", answer)

    def test_words_that_are_also_zone_cities_are_not_places(self):
        for message in ("time difference between christmas and easter", "is the oral exam at the same time in the morning",
                        "a resolute time in my life", "a family reunion time in June"):
            with self.subTest(message=message):
                self.assertIn("No place found", reckon.place_time(message, "Europe/London"))

    def test_old_names_of_real_places_still_work_under_their_current_zone(self):
        for message, line in (("time in Kiev", "In Kiev (Europe/Kyiv)"), ("time in Buenos Aires", "(America/Argentina/Buenos_Aires)"),
                              ("time in Calcutta", "In Calcutta (Asia/Kolkata)"), ("time in Saigon", "(Asia/Ho_Chi_Minh)"),
                              ("time in Queensland", "(Australia/Brisbane)"), ("time in New Jersey", "In New Jersey (America/New_York)")):
            with self.subTest(message=message):
                self.assertIn(line, reckon.place_time(message, "Europe/London"))

    def test_every_place_maps_to_a_current_zone(self):
        current = reckon.current_zones()
        self.assertIn("Asia/Tokyo", current)
        self.assertNotIn("Australia/North", current)
        stale = {name: zone for name, zone in reckon._place_zones().items() if zone not in current}
        self.assertEqual(stale, {})
