import unittest
from unittest import mock

from pretend_linux import OnAPretendLinux, installer

behind_links = installer.behind_links


class LedTo(unittest.TestCase):
    folder = OnAPretendLinux.folder

    def setUp(self):
        self.root = self.folder()
        self.data, self.far = self.root / "data", self.root / "far"
        for place in (self.data, self.far):
            place.mkdir()
        (self.far / "film").write_text("mine")
        self.looked = []

    def is_the_accounts(self, place) -> bool:
        self.looked.append(place)
        return place.name == "film"

    def led_to(self) -> list:
        return behind_links.led_to([self.data], self.is_the_accounts)

    def link(self, name: str, target) -> None:
        (self.data / name).symlink_to(target, target_is_directory=True)

    @unittest.skipUnless(installer.IS_LINUX, "only Linux shows its processes as files")
    def test_what_the_kernel_makes_up_is_not_walked(self):
        self.link("a-processes", "/proc")
        self.link("b-myself", "/proc/self/task")
        self.link("c-devices", "/sys/kernel")
        self.link("d-far", self.far)
        self.assertEqual(self.led_to(), [self.far])
        self.assertEqual([place for place in self.looked if str(place).startswith(("/proc", "/sys"))], [])

    def test_a_folder_that_goes_away_during_the_look_ends_nothing(self):
        real = behind_links.Path.iterdir

        def iterdir(place):
            if place.name == "gone":
                raise FileNotFoundError(2, "No such file or directory")
            return real(place)
        (self.data / "gone").mkdir()
        self.link("far", self.far)
        with mock.patch.object(behind_links.Path, "iterdir", iterdir):
            self.assertEqual(self.led_to(), [self.far])

    def test_links_seen_before_a_closed_folder_still_count(self):
        real, closed = behind_links.Path.iterdir, self.data / "closed"
        closed.mkdir()
        self.link("far", self.far)

        def iterdir(place):
            if place == closed:
                raise PermissionError(13, "Permission denied")
            return iter(sorted(real(place)))
        with mock.patch.object(behind_links.Path, "iterdir", iterdir):
            self.assertEqual(self.led_to(), [self.far])

    def test_a_place_that_two_links_lead_to_is_looked_at_once(self):
        self.link("one", self.far)
        self.link("two", self.far)
        (self.far / "back").symlink_to(self.far, target_is_directory=True)
        self.assertEqual(self.led_to(), [self.far])
        self.assertEqual(self.looked.count(self.far), 1)

    def test_the_link_in_the_data_is_named_for_all_that_it_leads_to(self):
        next_one = self.root / "next"
        next_one.mkdir()
        (next_one / "film").write_text("mine")
        (self.far / "on").symlink_to(next_one, target_is_directory=True)
        self.link("far", self.far)
        self.assertEqual(behind_links.links_by_target([self.data], self.is_the_accounts), dict.fromkeys((self.far, next_one), self.data / "far"))

    def test_a_link_to_the_data_itself_or_to_what_is_above_it_leads_nowhere(self):
        (self.data / "film").write_text("mine")
        (self.far / "film").unlink()
        for target in (self.data, self.root):
            with self.subTest(target):
                self.link(f"to-{target.name}", target)
                self.assertEqual(self.led_to(), [])

    def test_what_the_kernel_makes_up_below_a_place_is_left_out_too(self):
        (self.far / "film").rename(self.far / "other")
        (self.far / "processes").mkdir()
        (self.far / "processes/film").write_text("made up")
        self.link("far", self.far)
        with mock.patch.object(behind_links, "MADE_UP_BY_THE_KERNEL", (f"{self.far}/processes/",)):
            self.assertEqual(self.led_to(), [])

    def test_a_place_within_another_is_not_walked_twice(self):
        (self.data / "inner").mkdir()
        real, walked = behind_links.children_of, []
        with mock.patch.object(behind_links, "children_of", lambda place: walked.append(place) or real(place)):
            behind_links.led_to([self.data, self.data / "inner"], self.is_the_accounts)
        self.assertEqual(sorted(walked), [self.data, self.data / "inner"])

    def test_a_junction_is_a_way_out_too(self):
        with mock.patch.object(behind_links.Path, "is_junction", lambda place: place.name == "far"):
            self.assertTrue(behind_links.is_a_way_out(self.far))
            self.assertFalse(behind_links.is_a_way_out(self.data))
            self.assertEqual(list(behind_links.places_in(self.far)), [self.far])


if __name__ == "__main__":
    unittest.main()
