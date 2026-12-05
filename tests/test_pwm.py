import errno
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import config
from app.lib import pwm


class _Tree(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="pwm-")
        self.addCleanup(shutil.rmtree, self.root, True)
        pwm.create_fake_tree(self.root)

    def read(self, chip, name):
        with open(os.path.join(self.root, chip, "pwm0", name)) as f:
            return int(f.read())

    def write(self, chip, name, value):
        with open(os.path.join(self.root, chip, "pwm0", name), "w") as f:
            f.write(str(value))


class FindChipTestCase(_Tree):
    def test_hardware_and_software_chips_are_told_apart(self):
        self.assertEqual(pwm.find_chip(pwm.HARDWARE, self.root), "pwmchip0")
        self.assertEqual(pwm.find_chip(pwm.SOFTWARE, self.root), "pwmchip1")

    def test_missing_overlay_is_reported(self):
        shutil.rmtree(os.path.join(self.root, "pwmchip1"))
        with self.assertRaises(pwm.PWMUnavailable) as ctx:
            pwm.find_chip(pwm.SOFTWARE, self.root)
        self.assertIn("pwm-gpio", str(ctx.exception))

    def test_missing_sysfs_is_reported(self):
        with self.assertRaises(pwm.PWMUnavailable):
            pwm.find_chip(pwm.HARDWARE, os.path.join(self.root, "nope"))

    def test_output_uses_configured_chip(self):
        with (
            patch.object(config, "PUMP_PWM_CHIP", "pwmchip0"),
            patch.object(config, "PWM_SYSFS_ROOT", self.root),
        ):
            self.assertTrue(pwm.output("pump").path.startswith(os.path.join(self.root, "pwmchip0")))


class SysfsPWMTestCase(_Tree):
    def channel(self, chip="pwmchip0"):
        return pwm.SysfsPWM(chip, 0, root=self.root)

    def test_set_frequency_enables_a_fresh_channel_at_zero(self):
        ch = self.channel()
        ch.set_frequency(8000)
        self.assertEqual(self.read("pwmchip0", "period"), 125000)
        self.assertEqual(self.read("pwmchip0", "duty_cycle"), 0)
        self.assertEqual(self.read("pwmchip0", "enable"), 1)
        self.assertEqual(ch.frequency, 8000)

    def test_fraction_round_trips(self):
        ch = self.channel()
        ch.set_frequency(8000)
        ch.set_fraction(0.6)
        self.assertEqual(self.read("pwmchip0", "duty_cycle"), 75000)
        self.assertAlmostEqual(ch.fraction(), 0.6)

    def test_fraction_is_clamped(self):
        ch = self.channel()
        ch.set_frequency(50)
        ch.set_fraction(1.7)
        self.assertEqual(ch.fraction(), 1.0)
        ch.set_fraction(-1)
        self.assertEqual(ch.fraction(), 0.0)

    def test_disabled_channel_reads_zero(self):
        self.write("pwmchip0", "period", 125000)
        self.write("pwmchip0", "duty_cycle", 62500)
        self.write("pwmchip0", "enable", 0)
        self.assertEqual(self.channel().fraction(), 0.0)

    def test_same_frequency_leaves_a_running_output_untouched(self):
        self.write("pwmchip0", "period", 125000)
        self.write("pwmchip0", "duty_cycle", 75000)
        self.write("pwmchip0", "enable", 1)
        ch = self.channel()
        with patch.object(ch, "_write", wraps=ch._write) as writes:
            ch.set_frequency(8000)
        writes.assert_not_called()
        self.assertAlmostEqual(ch.fraction(), 0.6)

    def test_frequency_change_keeps_fraction_and_never_exceeds_period(self):
        ch = self.channel()
        ch.set_frequency(50)
        ch.set_fraction(0.5)
        values = {"period": ch.period_ns, "duty_cycle": ch.duty_ns}
        real_write = ch._write

        def checked(name, value):
            values[name] = int(value)
            self.assertLessEqual(values["duty_cycle"], values["period"], f"after {name}")
            real_write(name, value)

        with patch.object(ch, "_write", side_effect=checked):
            ch.set_frequency(8000)
        self.assertEqual(ch.period_ns, 125000)
        self.assertAlmostEqual(ch.fraction(), 0.5)

    def test_set_fraction_without_period_raises(self):
        with self.assertRaises(pwm.PWMUnavailable):
            self.channel().set_fraction(0.5)

    def test_rejects_non_positive_frequency(self):
        with self.assertRaises(ValueError):
            self.channel().set_frequency(0)

    def test_missing_chip_raises(self):
        with self.assertRaises(pwm.PWMUnavailable):
            pwm.SysfsPWM("pwmchip9", 0, root=self.root)

    def test_exports_channel_and_waits_for_it(self):
        channel_dir = os.path.join(self.root, "pwmchip1", "pwm0")
        shutil.rmtree(channel_dir)

        def kernel_creates_channel():
            time.sleep(0.2)
            os.makedirs(channel_dir)
            for name in ("period", "duty_cycle", "enable"):
                with open(os.path.join(channel_dir, name), "w") as f:
                    f.write("0")

        threading.Thread(target=kernel_creates_channel).start()
        ch = pwm.SysfsPWM("pwmchip1", 0, root=self.root)
        with open(os.path.join(self.root, "pwmchip1", "export")) as f:
            self.assertEqual(f.read(), "0")
        self.assertEqual(ch.fraction(), 0.0)

    def test_gives_up_when_channel_never_appears(self):
        shutil.rmtree(os.path.join(self.root, "pwmchip1", "pwm0"))
        with self.assertRaises(pwm.PWMUnavailable):
            pwm.SysfsPWM("pwmchip1", 0, root=self.root, wait=0.2)

    def test_concurrent_export_is_not_an_error(self):
        # The other process exported the channel between our check and our write.
        shutil.rmtree(os.path.join(self.root, "pwmchip1", "pwm0"))
        real = pwm.SysfsPWM._write_file
        root = self.root

        def export_busy(path, value):
            if path.endswith("export"):
                pwm.create_fake_tree(root)
                raise OSError(errno.EBUSY, "Device or resource busy")
            real(path, value)

        with patch.object(pwm.SysfsPWM, "_write_file", side_effect=export_busy):
            ch = pwm.SysfsPWM("pwmchip1", 0, root=self.root)
        self.assertEqual(ch.fraction(), 0.0)

    def test_other_export_errors_are_reported(self):
        shutil.rmtree(os.path.join(self.root, "pwmchip1", "pwm0"))
        with patch.object(
            pwm.SysfsPWM, "_write_file", side_effect=OSError(errno.EACCES, "Permission denied")
        ):
            with self.assertRaises(pwm.PWMUnavailable):
                pwm.SysfsPWM("pwmchip1", 0, root=self.root)


if __name__ == "__main__":
    unittest.main()
