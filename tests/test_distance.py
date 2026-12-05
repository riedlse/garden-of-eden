import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Add the root directory to the Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.sensors.distance.distance import Distance, MeasurementError


class TestDistance(unittest.TestCase):

    def setUp(self):
        # The sensor is opened per measurement, so keep DistanceSensor patched
        # for the whole test.
        patcher = patch("app.sensors.distance.distance.DistanceSensor", autospec=True)
        self.MockDistanceSensor = patcher.start()
        self.addCleanup(patcher.stop)
        self.mock_sensor = self.MockDistanceSensor.return_value
        self.mock_sensor.distance = 0.5
        self.distance = Distance()

    def assertAlmostEqual(self, a, b, places=5):
        # An epsilon check for floating-point comparisons
        self.assertTrue(abs(a - b) < 10 ** (-places))

    def test_measure_once(self):
        measured_distance = self.distance.measure_once()
        self.assertAlmostEqual(measured_distance, 50.00)

    def test_median_odd_length(self):
        data = [1, 2, 3, 4, 5]
        median_value = self.distance.median(data)
        self.assertEqual(median_value, [3])

    def test_median_even_length(self):
        data = [1, 2, 3, 4, 5, 6]
        median_value = self.distance.median(data)
        self.assertEqual(median_value, [3.5])

    def test_median_with_empty_data(self):
        with self.assertRaises(MeasurementError):
            self.distance.median([])

    def test_median_with_non_list(self):
        with self.assertRaises(MeasurementError):
            self.distance.median("string")

    def test_measure_is_median_of_samples(self):
        with patch.object(Distance, "_read", side_effect=[10, 20, 30, 40, 50, 60, 70, 80, 90, 100]):
            measured_distance = self.distance.measure()
        self.assertAlmostEqual(measured_distance, 55.00)

    def test_lines_are_released_after_each_measurement(self):
        self.distance.measure_once()
        self.distance.measure()
        self.assertEqual(self.MockDistanceSensor.call_count, 2)
        self.assertEqual(self.mock_sensor.close.call_count, 2)

    def test_nothing_is_claimed_at_construction(self):
        self.MockDistanceSensor.reset_mock()
        Distance()
        self.MockDistanceSensor.assert_not_called()

    @patch("app.sensors.distance.distance.time.sleep")
    def test_busy_lines_are_retried(self, _sleep):
        self.MockDistanceSensor.side_effect = [Exception("GPIO busy"), self.mock_sensor]
        self.assertAlmostEqual(self.distance.measure_once(), 50.00)

    @patch("app.sensors.distance.distance.time.sleep")
    def test_gives_up_after_retries(self, _sleep):
        self.MockDistanceSensor.side_effect = Exception("GPIO busy")
        with self.assertRaises(MeasurementError):
            self.distance.measure_once()
        self.assertEqual(self.MockDistanceSensor.call_count, Distance.OPEN_ATTEMPTS)


class TestDistanceFactory(unittest.TestCase):
    """lgpio frees a line only when its factory closes, so each measurement
    must close the private factory it opened, on success and on failure."""

    def setUp(self):
        patcher = patch("app.sensors.distance.distance.DistanceSensor", autospec=True)
        self.MockDistanceSensor = patcher.start()
        self.addCleanup(patcher.stop)
        self.MockDistanceSensor.return_value.distance = 0.5

    def test_owned_factory_is_closed_after_each_measurement(self):
        factories = [MagicMock(), MagicMock()]
        with patch.object(Distance, "_factory", side_effect=[(f, True) for f in factories]):
            d = Distance()
            d.measure_once()
            d.measure(samples=3)
        for f in factories:
            f.close.assert_called_once()
        self.assertIs(self.MockDistanceSensor.call_args.kwargs["pin_factory"], factories[1])

    @patch("app.sensors.distance.distance.time.sleep")
    def test_owned_factory_is_closed_when_the_lines_are_busy(self, _sleep):
        busy, ok = MagicMock(), MagicMock()
        self.MockDistanceSensor.side_effect = [
            Exception("GPIO busy"),
            self.MockDistanceSensor.return_value,
        ]
        with patch.object(Distance, "_factory", side_effect=[(busy, True), (ok, True)]):
            self.assertEqual(Distance().measure_once(), 50.0)
        busy.close.assert_called_once()
        ok.close.assert_called_once()

    def test_owned_factory_is_closed_when_reading_fails(self):
        factory = MagicMock()
        with (
            patch.object(Distance, "_factory", return_value=(factory, True)),
            patch.object(Distance, "_read", side_effect=MeasurementError("no echo")),
        ):
            with self.assertRaises(MeasurementError):
                Distance().measure_once()
        factory.close.assert_called_once()
        self.MockDistanceSensor.return_value.close.assert_called_once()

    def test_caller_factory_is_used_and_never_closed(self):
        factory = MagicMock()
        Distance(pin_factory=factory).measure_once()
        self.assertIs(self.MockDistanceSensor.call_args.kwargs["pin_factory"], factory)
        factory.close.assert_not_called()


if __name__ == "__main__":
    unittest.main()
