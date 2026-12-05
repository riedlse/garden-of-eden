"""Test package bootstrap.

Installs hardware stubs before any ``app`` modules import real GPIO/I2C
libraries, so the suite runs off-Pi, and points the PWM drivers at a fake
``/sys/class/pwm`` tree so no test can drive a real light or pump, even on a
Pi. Also ensures the repo root is importable.
"""

import atexit
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# The humidity/temperature drivers refuse to construct without a sensor type;
# default to one so the routes build under the stubs.
os.environ.setdefault("SENSOR_TYPE", "DHT20")

_PWM_ROOT = tempfile.mkdtemp(prefix="garden-test-pwm-")
atexit.register(shutil.rmtree, _PWM_ROOT, True)
os.environ["PWM_SYSFS_ROOT"] = _PWM_ROOT
# The MQTT service saves tank readings for the API; keep them out of the home dir.
os.environ["WATER_READING_FILE"] = os.path.join(_PWM_ROOT, "water.json")

from . import _hwstub  # noqa: E402

_hwstub.install()

from app.lib.pwm import create_fake_tree  # noqa: E402

create_fake_tree(_PWM_ROOT)
