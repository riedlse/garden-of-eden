"""Drive mqtt.on_message for the HA grow/schedule control topics (offline).

Verifies that commands published by Home Assistant mutate the persisted grow
state / schedule toggles and echo the new state back. crontab writes are stubbed
so nothing touches the host, and the state files live in a temp dir.
"""

import datetime
import os
import tempfile
import unittest


class FakeClient:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload=None, **kwargs):
        self.published.append((topic, payload))


class FakeMsg:
    def __init__(self, topic, payload):
        self.topic = topic
        self.payload = payload.encode() if isinstance(payload, str) else payload


class MqttControlTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import config
        import mqtt

        cls.mqtt = mqtt
        cls.config = config
        cls.base = mqtt.BASE_TOPIC

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.config.SCHEDULE_FILE = os.path.join(self.tmp, "sched.json")
        self.config.GROW_STATE_FILE = os.path.join(self.tmp, "grow.json")
        # Never touch the host crontab.
        self.mqtt.sched_lib._read_crontab = lambda: []
        self.mqtt.sched_lib._write_crontab = lambda lines: None
        self.client = FakeClient()

    def send(self, suffix, payload):
        self.mqtt.on_message(self.client, None, FakeMsg(f"{self.base}/{suffix}", payload))

    def published_for(self, suffix):
        topic = f"{self.base}/{suffix}"
        return [p for t, p in self.client.published if t == topic]

    # --- schedule toggles ---
    def test_lights_and_pump_and_vacation_toggle(self):
        self.send("schedule/lights/enabled/set", "ON")
        self.send("schedule/pump/enabled/set", "ON")
        self.send("schedule/vacation/enabled/set", "ON")

        sched = self.mqtt.sched_lib.load_schedule()
        self.assertTrue(sched["lights"]["enabled"])
        self.assertTrue(sched["pump"]["enabled"])
        self.assertTrue(sched["vacation"]["enabled"])
        self.assertIn("ON", self.published_for("schedule/lights/enabled"))
        self.assertIn("ON", self.published_for("schedule/vacation/enabled"))

    def test_lights_toggle_off(self):
        self.send("schedule/lights/enabled/set", "ON")
        self.send("schedule/lights/enabled/set", "OFF")
        self.assertFalse(self.mqtt.sched_lib.load_schedule()["lights"]["enabled"])
        self.assertIn("OFF", self.published_for("schedule/lights/enabled"))

    def test_toggle_preserves_per_day_windows(self):
        # A saved per-day schedule must survive an enable toggle from HA.
        self.mqtt.sched_lib.save_schedule(
            {
                "lights": {
                    "enabled": False,
                    "days": {"mon": [{"onTime": "23:00", "offTime": "07:00", "brightness": 80}]},
                },
                "pump": {"enabled": False, "days": {"mon": [{"time": "02:00", "duration": 5}]}},
            }
        )
        self.send("schedule/lights/enabled/set", "ON")
        sched = self.mqtt.sched_lib.load_schedule()
        self.assertTrue(sched["lights"]["enabled"])
        self.assertEqual(sched["lights"]["days"]["mon"][0]["onTime"], "23:00")
        self.assertEqual(sched["pump"]["days"]["mon"][0]["time"], "02:00")

    # --- everyday schedule setters (write one window/run to all 7 days) ---
    def test_set_everyday_light_window(self):
        self.send("schedule/lights/on/set", "23:00:00")
        self.send("schedule/lights/off/set", "07:00:00")
        self.send("schedule/lights/brightness/set", "80")

        days = self.mqtt.sched_lib.load_schedule()["lights"]["days"]
        for day in self.mqtt.sched_lib.DAYS:
            self.assertEqual(days[day][0]["onTime"], "23:00")
            self.assertEqual(days[day][0]["offTime"], "07:00")
            self.assertEqual(days[day][0]["brightness"], 80)
        self.assertIn("23:00:00", self.published_for("schedule/lights/on"))
        self.assertIn("80", self.published_for("schedule/lights/brightness"))

    def test_set_everyday_pump_run(self):
        self.send("schedule/pump/time/set", "02:30:00")
        self.send("schedule/pump/duration/set", "4")

        days = self.mqtt.sched_lib.load_schedule()["pump"]["days"]
        for day in self.mqtt.sched_lib.DAYS:
            self.assertEqual(days[day][0]["time"], "02:30")
            self.assertEqual(days[day][0]["duration"], 4)

    def test_pump_duration_clamped_to_safety_cap(self):
        self.send("schedule/pump/duration/set", "99")  # above the 15-min cap
        run = self.mqtt.sched_lib.load_schedule()["pump"]["days"]["mon"][0]
        self.assertEqual(run["duration"], 15)

    def test_setting_one_light_field_preserves_others(self):
        self.send("schedule/lights/on/set", "23:00:00")
        self.send("schedule/lights/brightness/set", "60")  # must keep onTime 23:00
        mon = self.mqtt.sched_lib.load_schedule()["lights"]["days"]["mon"][0]
        self.assertEqual(mon["onTime"], "23:00")
        self.assertEqual(mon["brightness"], 60)

    # --- grow cycle ---
    def test_grow_stage_set(self):
        self.send("grow/stage/set", "thinning")
        self.assertEqual(self.mqtt.grow_lib.load_state()["stage"], "thinning")
        self.assertIn("thinning", self.published_for("grow/stage"))

    def test_grow_stage_invalid_is_rejected(self):
        self.send("grow/stage/set", "thinning")
        self.send("grow/stage/set", "not_a_stage")  # ValueError -> ignored
        self.assertEqual(self.mqtt.grow_lib.load_state()["stage"], "thinning")

    def test_grow_start_resets(self):
        self.send("grow/stage/set", "harvest")
        self.send("grow/start/set", "PRESS")
        self.assertEqual(self.mqtt.grow_lib.load_state()["stage"], "germination")


if __name__ == "__main__":
    unittest.main()


class ReconcileScheduleTestCase(unittest.TestCase):
    """After a (re)start the light is put where the schedule says it should be."""

    @classmethod
    def setUpClass(cls):
        import config
        import mqtt

        cls.mqtt = mqtt
        cls.config = config
        cls.base = mqtt.BASE_TOPIC

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.config.SCHEDULE_FILE = os.path.join(self.tmp, "sched.json")
        self.config.STATE_FILE = os.path.join(self.tmp, "state.json")
        self.client = FakeClient()
        self.mqtt.light.off()

    def _save_everyday(self, on="06:00", off="21:00", brightness=60, enabled=True):
        self.mqtt.sched_lib.save_schedule(
            {
                "lights": {
                    "enabled": enabled,
                    "days": {
                        d: [{"onTime": on, "offTime": off, "brightness": brightness}]
                        for d in self.mqtt.sched_lib.DAYS
                    },
                },
                "pump": {"enabled": False},
            }
        )

    def published(self, suffix):
        return [p for t, p in self.client.published if t == f"{self.base}/{suffix}"]

    def test_turns_light_on_inside_window(self):
        self._save_everyday()
        noon = datetime.datetime(2026, 11, 5, 12, 0)
        self.assertEqual(
            self.mqtt.reconcile_schedule(self.client, now=noon, wait_for_clock=False), 60
        )
        self.assertEqual(self.mqtt.light.get_brightness(), 60)
        self.assertIn("ON", self.published("light/state"))
        self.assertIn("60", self.published("light/brightness/state"))
        self.assertTrue(self.mqtt.state_lib.load_state()["light_on"])

    def test_turns_light_off_outside_window(self):
        self._save_everyday()
        self.mqtt.light.set_duty_cycle(60)  # e.g. restored from persisted state
        late = datetime.datetime(2026, 11, 5, 23, 0)
        self.assertEqual(
            self.mqtt.reconcile_schedule(self.client, now=late, wait_for_clock=False), 0
        )
        self.assertEqual(self.mqtt.light.get_brightness(), 0)
        self.assertIn("OFF", self.published("light/state"))

    def test_no_schedule_leaves_light_alone(self):
        self._save_everyday(enabled=False)
        self.mqtt.light.set_duty_cycle(40)
        noon = datetime.datetime(2026, 11, 5, 12, 0)
        self.assertIsNone(self.mqtt.reconcile_schedule(self.client, now=noon, wait_for_clock=False))
        self.assertEqual(self.mqtt.light.get_brightness(), 40)
        self.assertEqual(self.client.published, [])


class _ActuatorTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import config
        import mqtt

        cls.mqtt = mqtt
        cls.config = config
        cls.base = mqtt.BASE_TOPIC

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved_state_file = self.config.STATE_FILE
        self.config.STATE_FILE = os.path.join(self.tmp, "state.json")
        self.addCleanup(setattr, self.config, "STATE_FILE", self.saved_state_file)
        self.client = FakeClient()
        self.had_client = hasattr(self.mqtt, "client")
        self.old_client = getattr(self.mqtt, "client", None)
        self.mqtt.client = self.client  # the button callbacks publish via the module global
        self.addCleanup(self._restore_client)
        self.mqtt.light.off()
        self.mqtt.pump.off()
        self.addCleanup(self.mqtt._cancel_pump_safety)
        self.addCleanup(self.mqtt.pump.off)

    def _restore_client(self):
        if self.had_client:
            self.mqtt.client = self.old_client
        else:
            del self.mqtt.client

    def published_for(self, suffix):
        topic = f"{self.base}/{suffix}"
        return [p for t, p in self.client.published if t == topic]


class ButtonToggleTestCase(_ActuatorTestCase):
    """A press flips what the light/pump is really doing, not a cached guess."""

    def test_press_turns_off_a_light_cron_turned_on(self):
        self.mqtt.light_state = False  # the button never saw cron's change
        self.mqtt.light.set_duty_cycle(60)  # cron: light 60
        self.mqtt.toggle_light()
        self.assertEqual(self.mqtt.light.get_duty_cycle(), 0)
        self.assertEqual(self.published_for("light/state"), ["OFF"])

    def test_press_turns_on_a_light_turned_off_elsewhere(self):
        self.mqtt.light_state = True  # stale: HA or the API turned it off
        self.mqtt.brightness = 40
        self.mqtt.toggle_light()
        self.assertEqual(self.mqtt.light.get_duty_cycle(), 40)
        self.assertEqual(self.published_for("light/state"), ["ON"])

    def test_press_stops_a_pump_started_elsewhere(self):
        self.mqtt.pump_state = False
        self.mqtt.pump.set_speed(50)  # cron watering run
        self.mqtt.toggle_pump()
        self.assertEqual(self.mqtt.pump.get_speed(), 0)
        self.assertEqual(self.published_for("pump/state"), ["OFF"])

    def test_unreadable_level_falls_back_to_last_known_state(self):
        from unittest.mock import patch

        self.mqtt.light_state = True
        with patch.object(self.mqtt.light, "get_duty_cycle", side_effect=OSError("sysfs gone")):
            self.mqtt.toggle_light()
        self.assertFalse(self.mqtt.light_state)


class RestoreActuatorStateTestCase(_ActuatorTestCase):
    def test_power_cut_mid_run_does_not_restart_the_pump(self):
        self.mqtt.state_lib.save_state(pump_on=True, speed=80)  # recorded before the power cut
        self.mqtt.restore_actuator_state(self.client)  # after reboot the pump is off
        self.assertEqual(self.mqtt.pump.get_speed(), 0)
        self.assertFalse(self.mqtt.pump_state)
        self.assertFalse(self.mqtt.state_lib.load_state()["pump_on"])
        self.assertEqual(self.published_for("pump/state"), ["OFF"])

    def test_restart_mid_run_leaves_the_run_going_with_the_cap_armed(self):
        self.mqtt.pump.set_speed(50)  # still running: a service restart, not a power cut
        self.mqtt.restore_actuator_state(self.client)
        self.assertEqual(self.mqtt.pump.get_speed(), 50)
        self.assertTrue(self.mqtt.pump_state)
        self.assertIsNotNone(self.mqtt._pump_off_timer)
        self.assertEqual(self.published_for("pump/state"), ["ON"])

    def test_idle_pump_stays_off(self):
        self.mqtt.restore_actuator_state(self.client)
        self.assertEqual(self.mqtt.pump.get_speed(), 0)
        self.assertEqual(self.published_for("pump/state"), ["OFF"])

    def test_light_is_still_restored(self):
        self.mqtt.state_lib.save_state(light_on=True, brightness=70)
        self.mqtt.restore_actuator_state(self.client)
        self.assertEqual(self.mqtt.light.get_duty_cycle(), 70)
