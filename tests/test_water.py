import os
import shutil
import tempfile
import unittest

from app.lib.water import gallons_remaining, is_water_low, load_reading, save_reading


class WaterLowTestCase(unittest.TestCase):
    def test_low_when_distance_exceeds_threshold(self):
        # 15cm gap to the surface, alert above 11cm -> low.
        self.assertTrue(is_water_low(15.0, 11.0))

    def test_not_low_when_distance_within_threshold(self):
        self.assertFalse(is_water_low(8.0, 11.0))

    def test_equal_is_not_low(self):
        self.assertFalse(is_water_low(11.0, 11.0))

    def test_disabled_threshold_never_low(self):
        self.assertFalse(is_water_low(99.0, 0))
        self.assertFalse(is_water_low(99.0, None))

    def test_failed_reading_not_low(self):
        self.assertFalse(is_water_low(None, 11.0))


class GallonsRemainingTestCase(unittest.TestCase):
    def test_linear_map(self):
        # full=5cm -> capacity, empty=20cm -> 0, midpoint -> half.
        self.assertEqual(gallons_remaining(5, 5, 20, 5), 5.0)
        self.assertEqual(gallons_remaining(20, 5, 20, 5), 0.0)
        self.assertEqual(gallons_remaining(12.5, 5, 20, 5), 2.5)

    def test_clamps_out_of_range(self):
        self.assertEqual(gallons_remaining(2, 5, 20, 5), 5.0)  # over-full
        self.assertEqual(gallons_remaining(99, 5, 20, 5), 0.0)  # past empty

    def test_guards(self):
        self.assertIsNone(gallons_remaining(None, 5, 20, 5))  # bad reading
        self.assertIsNone(gallons_remaining(10, 5, 20, 0))  # no capacity
        self.assertIsNone(gallons_remaining(10, 20, 20, 5))  # zero span


if __name__ == "__main__":
    unittest.main()


class SavedReadingTestCase(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.path = os.path.join(d, "water.json")

    def test_round_trip(self):
        save_reading(self.path, 8.87, now=1000.0)
        self.assertEqual(
            load_reading(self.path, max_age=420, now=1100.0),
            {"distance": 8.87, "measured_at": 1000.0, "age": 100.0},
        )

    def test_stale_reading_is_none(self):
        save_reading(self.path, 8.87, now=1000.0)
        self.assertIsNone(load_reading(self.path, max_age=420, now=1421.0))

    def test_reading_from_the_future_is_none(self):
        # The clock jumped backwards (e.g. before NTP sync): don't trust it.
        save_reading(self.path, 8.87, now=1000.0)
        self.assertIsNone(load_reading(self.path, max_age=420, now=900.0))

    def test_missing_or_corrupt_file_is_none(self):
        self.assertIsNone(load_reading(self.path, max_age=420))
        with open(self.path, "w") as fh:
            fh.write("{not json")
        self.assertIsNone(load_reading(self.path, max_age=420))
