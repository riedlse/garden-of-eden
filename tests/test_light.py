import os
import shutil
import tempfile
import unittest

from app.lib import pwm
from app.sensors.light.light import Light


class _FakePWM(unittest.TestCase):
    chip = "pwmchip0"

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="light-")
        self.addCleanup(shutil.rmtree, self.root, True)
        pwm.create_fake_tree(self.root)

    def channel(self):
        return pwm.SysfsPWM(self.chip, 0, root=self.root)

    def preset(self, period, duty, enable=1):
        base = os.path.join(self.root, self.chip, "pwm0")
        for name, value in (("period", period), ("duty_cycle", duty), ("enable", enable)):
            with open(os.path.join(base, name), "w") as f:
                f.write(str(value))


class TestLight(_FakePWM):
    def setUp(self):
        super().setUp()
        self.light = Light(18, frequency=8000, pwm=self.channel())

    def test_starts_at_configured_frequency(self):
        self.assertEqual(self.light.pwm.frequency, 8000)

    def test_turn_on_from_0(self):
        self.light.on()
        self.assertEqual(self.light.get_duty_cycle(), 100)

    def test_turn_on_from_nonzero_keeps_level(self):
        self.light.set_brightness(50)
        self.light.on()
        self.assertEqual(self.light.get_duty_cycle(), 50)

    def test_off(self):
        self.light.on()
        self.light.off()
        self.assertEqual(self.light.get_duty_cycle(), 0)

    def test_set_brightness_valid(self):
        self.light.set_brightness(70)
        self.assertEqual(self.light.get_brightness(), 70)

    def test_set_brightness_invalid(self):
        with self.assertRaises(ValueError):
            self.light.set_brightness(110)

    def test_set_frequency_keeps_brightness(self):
        self.light.set_brightness(40)
        self.light.set_frequency(10000)
        self.assertEqual(self.light.pwm.frequency, 10000)
        self.assertEqual(self.light.get_brightness(), 40)

    def test_close_leaves_the_light_on(self):
        self.light.set_brightness(60)
        self.light.close()
        self.assertEqual(self.channel().fraction(), 0.6)


class TestLightSharedAcrossProcesses(_FakePWM):
    """The kernel owns the PWM, so a new Light (another process, a restart)
    must see and keep the level that is already running."""

    def test_construction_keeps_running_level(self):
        self.preset(period=125000, duty=75000)
        light = Light(18, frequency=8000, pwm=self.channel())
        self.assertEqual(light.get_brightness(), 60)

    def test_level_set_elsewhere_is_visible(self):
        light = Light(18, frequency=8000, pwm=self.channel())
        Light(18, frequency=8000, pwm=self.channel()).set_brightness(30)
        self.assertEqual(light.get_brightness(), 30)


if __name__ == "__main__":
    unittest.main()
