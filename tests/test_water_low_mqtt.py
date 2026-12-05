"""Water-low alert robustness in the MQTT service (offline).

Covers the false-alarm fixes: a single ultrasonic spike must not trip the alert
(median rejection), and a genuine low reading must be confirmed (debounce)
before the retained state flips to ON.
"""

import os
import unittest
from unittest import mock


class FakeClient:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload=None, **kwargs):
        self.published.append((topic, payload))

    def last_low(self):
        vals = [p for t, p in self.published if t.endswith("/water/low/state")]
        return vals[-1] if vals else None


class WaterLowTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import mqtt

        cls.mqtt = mqtt

    def setUp(self):
        self.mqtt.WATER_LOW_CM = 11.0
        self.mqtt._water_low_streak = 0
        self.client = FakeClient()

    def _readings(self, values):
        """Patch safe_distance_measure to yield the given per-call values."""
        it = iter(values)
        return mock.patch.object(self.mqtt, "safe_distance_measure", side_effect=lambda: next(it))

    def test_single_spike_does_not_trip_alert(self):
        # Four good full-tank reads (5cm) and one spurious spike (99cm): the
        # median is well under threshold, so the tank is NOT reported low.
        with self._readings([5, 5, 99, 5, 5]):
            self.mqtt.evaluate_water_low(self.client)
        self.assertEqual(self.client.last_low(), "OFF")

    def test_genuine_low_needs_confirmation_then_trips(self):
        # Consistently high distance (tank low). First pass arms the debounce,
        # second confirms and flips the alert ON.
        with self._readings([18] * 5):
            self.mqtt.evaluate_water_low(self.client)
        self.assertEqual(self.client.last_low(), "OFF")  # debounced on first hit
        with self._readings([18] * 5):
            self.mqtt.evaluate_water_low(self.client)
        self.assertEqual(self.client.last_low(), "ON")

    def test_recovery_clears_immediately(self):
        self.mqtt._water_low_streak = 5  # pretend it was low
        with self._readings([5] * 5):  # tank refilled
            self.mqtt.evaluate_water_low(self.client)
        self.assertEqual(self.client.last_low(), "OFF")

    def test_disabled_threshold_reports_not_low(self):
        self.mqtt.WATER_LOW_CM = None
        self.mqtt.evaluate_water_low(self.client)
        self.assertEqual(self.client.last_low(), "OFF")

    def test_all_reads_failing_publishes_nothing(self):
        with self._readings([None] * 5):
            result = self.mqtt.evaluate_water_low(self.client)
        self.assertIsNone(result)
        self.assertIsNone(self.client.last_low())


class WaterLevelRecordTestCase(unittest.TestCase):
    """The MQTT service owns the sensor and saves each reading for the API."""

    @classmethod
    def setUpClass(cls):
        import mqtt

        cls.mqtt = mqtt

    def test_reading_is_published_and_saved_for_the_api(self):
        import config
        from app.lib.water import load_reading

        client = FakeClient()
        self.mqtt.record_water_level(client, 8.87)
        self.addCleanup(
            lambda: os.path.exists(config.WATER_READING_FILE)
            and os.remove(config.WATER_READING_FILE)
        )
        self.assertIn((self.mqtt.BASE_TOPIC + "/water/level", "8.87"), client.published)
        self.assertEqual(load_reading(config.WATER_READING_FILE, 60)["distance"], 8.87)

    def test_save_failure_still_publishes(self):
        client = FakeClient()
        with mock.patch.object(self.mqtt, "save_reading", side_effect=OSError("disk full")):
            self.mqtt.record_water_level(client, 8.87)
        self.assertEqual(len(client.published), 1)

    def test_mqtt_has_its_own_distance_driver(self):
        from app.sensors.distance.distance import Distance

        self.assertIsInstance(self.mqtt.distance_sensor, Distance)


if __name__ == "__main__":
    unittest.main()
