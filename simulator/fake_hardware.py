"""Realistic, stateful fake hardware for off-Pi simulation.

Unlike the test stubs (tests/_hwstub.py, which are bare MagicMocks for unit
tests), these fakes behave like the real devices so the web UI and Home
Assistant feel alive:

- The light and pump write to a fake ``/sys/class/pwm`` tree under
  ``simulator/.sim/pwm`` (the same files the kernel exposes on a Pi), so
  brightness/speed reads reflect what you set, and the web and MQTT simulators
  share one light and pump just like the real services do.
- The distance sensor oscillates slowly through the low-water threshold so you
  can watch the alert toggle.
- Temp/humidity/PCB/power sensors return believable values with light noise.
"""

import math
import os
import sys
import time
import types

_START = time.time()


def _noise(amplitude):
    # Deterministic-ish wobble without random (keeps logs stable-ish).
    t = time.time() - _START
    return amplitude * math.sin(t / 7.0)


class FakeDistanceSensor:
    def __init__(self, *args, echo=None, trigger=None, pin_factory=None, **kwargs):
        pass

    @property
    def distance(self):
        # Metres. Oscillate 4..12 cm over a ~2 min period so the low-water
        # alert (default 11 cm) trips and clears for testing.
        t = time.time() - _START
        cm = 8 + 4 * math.sin(t / 120.0)
        return cm / 100.0

    def close(self):
        pass


class FakeButton:
    def __init__(self, *args, **kwargs):
        self.when_pressed = None
        self.when_held = None
        self.when_released = None

    def close(self):
        pass


class _FakeTempHumidity:
    def __init__(self, *args, **kwargs):
        pass

    @property
    def temperature(self):
        return round(22.0 + _noise(1.5), 2)

    @property
    def relative_humidity(self):
        return round(55.0 + _noise(5.0), 2)


class _FakePCT2075:
    def __init__(self, *args, **kwargs):
        pass

    @property
    def temperature(self):
        return round(30.0 + _noise(1.0), 2)


class _FakeSMBus:
    def __init__(self, *args, **kwargs):
        pass

    def read_byte_data(self, addr, reg):
        return 0  # any device "present"

    def close(self):
        pass


class _FakeINA219:
    def __init__(self, *args, **kwargs):
        pass

    def configure(self, *args, **kwargs):
        pass

    def voltage(self):
        return round(12.0 + _noise(0.2), 3)

    def current(self):
        return round(150.0 + _noise(15.0), 2)

    def power(self):
        return round(1800.0 + _noise(80.0), 2)

    def shunt_voltage(self):
        return round(0.012 + _noise(0.001), 4)


class _DeviceRangeError(Exception):
    pass


def _module(name):
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    return mod


def install():
    """Inject the fakes into sys.modules. Call before importing ``app``."""
    board = _module("board")
    board.I2C = lambda *a, **k: object()
    board.SCL = object()
    board.SDA = object()

    busio = _module("busio")
    busio.I2C = lambda *a, **k: object()

    ahtx0 = _module("adafruit_ahtx0")
    ahtx0.AHTx0 = _FakeTempHumidity
    am2320 = _module("adafruit_am2320")
    am2320.AM2320 = _FakeTempHumidity
    pct = _module("adafruit_pct2075")
    pct.PCT2075 = _FakePCT2075

    gpiozero = _module("gpiozero")
    gpiozero.DistanceSensor = FakeDistanceSensor
    gpiozero.Button = FakeButton

    smbus = _module("smbus")
    smbus.SMBus = _FakeSMBus

    ina219 = _module("ina219")
    ina219.INA219 = _FakeINA219
    ina219.DeviceRangeError = _DeviceRangeError

    # Fake kernel PWM for the light and pump. Set before ``config`` is imported.
    pwm_root = os.environ.setdefault(
        "PWM_SYSFS_ROOT", os.path.join(os.path.dirname(__file__), ".sim", "pwm")
    )
    from app.lib.pwm import create_fake_tree

    create_fake_tree(pwm_root)
