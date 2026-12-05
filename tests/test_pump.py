import unittest

from app.sensors.pump.pump import Pump
from tests.test_light import _FakePWM


class TestPump(_FakePWM):
    chip = "pwmchip1"  # the pwm-gpio channel

    def setUp(self):
        super().setUp()
        self.pump = Pump(24, frequency=50, pwm=self.channel())

    def test_starts_at_configured_frequency(self):
        self.assertEqual(self.pump.pwm.frequency, 50)

    def test_on(self):
        self.pump.on()
        self.assertEqual(self.pump.get_speed(), 100)

    def test_off(self):
        self.pump.on()
        self.pump.off()
        self.assertEqual(self.pump.get_speed(), 0)

    def test_set_speed(self):
        self.pump.set_speed(50)
        self.assertEqual(self.channel().fraction(), 0.5)

    def test_set_frequency(self):
        self.pump.set_frequency(1000)
        self.assertEqual(self.pump.pwm.frequency, 1000)

    def test_set_duty_cycle_valid(self):
        self.pump.set_duty_cycle(30)
        self.assertEqual(self.pump.get_duty_cycle(), 30.0)

    def test_set_duty_cycle_invalid_low(self):
        with self.assertRaises(ValueError):
            self.pump.set_duty_cycle(-1)

    def test_set_duty_cycle_invalid_high(self):
        with self.assertRaises(ValueError):
            self.pump.set_duty_cycle(101)

    def test_construction_keeps_a_running_pump_running(self):
        self.preset(period=20000000, duty=10000000)
        self.assertEqual(Pump(24, frequency=50, pwm=self.channel()).get_speed(), 50)


if __name__ == "__main__":
    unittest.main()
