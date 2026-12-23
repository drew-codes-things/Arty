import sys
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixed_clock  # noqa: E402


class TheClock(unittest.TestCase):
    def test_modules_see_the_fixed_time_only_while_it_is_fixed(self):
        with fixed_clock.fixed():
            self.assertEqual((time.strftime("%Y-%m-%d"), datetime.now().date(), datetime.fromtimestamp(time.time()).year),
                             ("2027-01-12", fixed_clock.START.date(), 2027))
            self.assertIsInstance(fixed_clock.real_datetime.now(), datetime)
        self.assertIs(datetime, fixed_clock.real_datetime)
        self.assertLess(abs(time.time() - fixed_clock.real_time()), 1)


if __name__ == "__main__":
    unittest.main()
