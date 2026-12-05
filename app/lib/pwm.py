"""PWM outputs through the Linux kernel's sysfs PWM interface.

The grow light and the pump are driven by kernel PWM drivers instead of the
pigpio daemon:

- light: the SoC's hardware PWM on GPIO 18 (``dtoverlay=pwm,pin=18,func=2``)
- pump: the kernel's software PWM driver on GPIO 24
  (``dtoverlay=pwm-gpio,gpio=24``); 50 Hz is well within its range

``bin/setup.sh`` adds both overlays to ``config.txt``. Because the kernel owns
the waveform, any process may read or change it, a reading reflects what the
pin is really doing, and the output keeps running when a process exits. That
is what lets the API, the MQTT service and the cron CLIs share the light and
pump without a daemon. Raspberry Pi OS's udev rules give the ``gpio`` group
write access to exported channels.

Layout used (``/sys/class/pwm``)::

    pwmchipN/export            write a channel number to create pwmM/
    pwmchipN/device/driver     -> .../bcm2835-pwm (hardware) or .../pwm-gpio
    pwmchipN/pwmM/period       nanoseconds
    pwmchipN/pwmM/duty_cycle   nanoseconds, never more than period
    pwmchipN/pwmM/enable       0 or 1
"""

import errno
import logging
import os
import time

import config

logger = logging.getLogger(__name__)

HARDWARE = "hardware"
SOFTWARE = "gpio"

# Which kind of PWM chip each output uses when no chip is configured.
_OUTPUT_KIND = {"light": HARDWARE, "pump": SOFTWARE}


class PWMUnavailable(RuntimeError):
    """The PWM chip or channel is missing, usually because the overlay is not loaded."""


def _driver_name(chip_path):
    try:
        return os.path.basename(os.path.realpath(os.path.join(chip_path, "device", "driver")))
    except OSError:
        return ""


def find_chip(kind, root=None):
    """Return the name of the first ``pwmchipN`` of ``kind`` (``hardware``/``gpio``)."""
    root = root or config.PWM_SYSFS_ROOT
    try:
        names = [n for n in os.listdir(root) if n.startswith("pwmchip")]
    except OSError as exc:
        raise PWMUnavailable(f"No PWM sysfs at {root}: {exc}") from exc
    for name in sorted(names, key=lambda n: int(n[len("pwmchip") :] or 0)):
        is_software = "gpio" in _driver_name(os.path.join(root, name))
        if (kind == SOFTWARE) == is_software:
            return name
    overlay = "pwm-gpio" if kind == SOFTWARE else "pwm"
    raise PWMUnavailable(
        f"No {kind} PWM chip under {root}; is dtoverlay={overlay} in config.txt "
        "(bin/setup.sh adds it) and has the Pi been rebooted since?"
    )


class SysfsPWM:
    """One kernel PWM channel, addressed as a duty fraction (0..1)."""

    def __init__(self, chip, channel=0, root=None, wait=2.0):
        self.root = root or config.PWM_SYSFS_ROOT
        self.chip_path = os.path.join(self.root, chip)
        self.path = os.path.join(self.chip_path, f"pwm{channel}")
        if not os.path.isdir(self.chip_path):
            raise PWMUnavailable(f"{self.chip_path} does not exist")
        if not os.path.isdir(self.path):
            try:
                self._write_file(os.path.join(self.chip_path, "export"), channel)
            except OSError as exc:
                if exc.errno != errno.EBUSY:  # another process exported it first
                    raise PWMUnavailable(f"Cannot export {self.path}: {exc}") from exc
        # The kernel creates pwmM/ on export, and udev then hands it to the gpio
        # group a moment later; wait for both.
        deadline = time.monotonic() + wait
        enable = os.path.join(self.path, "enable")
        while not (os.path.isfile(enable) and os.access(enable, os.W_OK)):
            if time.monotonic() >= deadline:
                raise PWMUnavailable(f"{self.path} is missing or not writable by this user")
            time.sleep(0.05)

    def __repr__(self):
        return f"SysfsPWM({self.path!r})"

    @staticmethod
    def _write_file(path, value):
        with open(path, "w") as f:
            f.write(str(value))

    def _read(self, name):
        with open(os.path.join(self.path, name)) as f:
            return int(f.read().strip() or 0)

    def _write(self, name, value):
        self._write_file(os.path.join(self.path, name), int(value))

    @property
    def period_ns(self):
        return self._read("period")

    @property
    def duty_ns(self):
        return self._read("duty_cycle")

    @property
    def enabled(self):
        return self._read("enable") == 1

    @property
    def frequency(self):
        period = self.period_ns
        return round(1e9 / period) if period > 0 else 0

    def fraction(self):
        """Duty as 0..1 of what the pin is doing now (0 when disabled)."""
        period = self.period_ns
        if period <= 0 or not self.enabled:
            return 0.0
        return max(0.0, min(1.0, self.duty_ns / period))

    def set_fraction(self, fraction):
        fraction = max(0.0, min(1.0, float(fraction)))
        period = self.period_ns
        if period <= 0:
            raise PWMUnavailable(f"{self.path} has no period; call set_frequency first")
        self._write("duty_cycle", round(fraction * period))
        if not self.enabled:
            self._write("enable", 1)

    def set_frequency(self, hz):
        """Set the PWM frequency, keeping the current duty fraction."""
        if hz <= 0:
            raise ValueError("frequency must be positive")
        new_period = round(1e9 / hz)
        if self.period_ns == new_period:
            return  # already running at this frequency: leave the output untouched
        fraction = self.fraction()
        # duty_cycle may never exceed period, so park it at 0 while the period changes.
        self._write("duty_cycle", 0)
        self._write("period", new_period)
        self._write("duty_cycle", round(fraction * new_period))
        self._write("enable", 1)


def output(name):
    """The configured PWM channel for ``light`` or ``pump``.

    ``LIGHT_PWM_CHIP``/``PUMP_PWM_CHIP`` (e.g. ``pwmchip0``) pick the chip
    explicitly; when empty, the light gets the first hardware PWM chip and the
    pump the first pwm-gpio chip.
    """
    prefix = name.upper()
    chip = getattr(config, f"{prefix}_PWM_CHIP") or find_chip(_OUTPUT_KIND[name])
    channel = getattr(config, f"{prefix}_PWM_CHANNEL")
    return SysfsPWM(chip, channel)


def create_fake_tree(root):
    """Build a fake ``/sys/class/pwm`` under ``root`` for the simulator and tests.

    ``pwmchip0`` looks like the hardware PWM block and ``pwmchip1`` like the
    pwm-gpio driver, each with channel 0 already exported.
    """
    drivers = os.path.join(root, "_drivers")
    for index, driver in ((0, "bcm2835-pwm"), (1, "pwm-gpio")):
        chip = os.path.join(root, f"pwmchip{index}")
        os.makedirs(os.path.join(chip, "device"), exist_ok=True)
        os.makedirs(os.path.join(drivers, driver), exist_ok=True)
        link = os.path.join(chip, "device", "driver")
        if not os.path.lexists(link):
            os.symlink(os.path.join(drivers, driver), link)
        channel = os.path.join(chip, "pwm0")
        os.makedirs(channel, exist_ok=True)
        for name, value in (("export", ""), ("unexport", ""), ("npwm", "1")):
            path = os.path.join(chip, name)
            if not os.path.exists(path):
                SysfsPWM._write_file(path, value)
        for name, value in (("period", 0), ("duty_cycle", 0), ("enable", 0)):
            path = os.path.join(channel, name)
            if not os.path.exists(path):
                SysfsPWM._write_file(path, value)
    return root
