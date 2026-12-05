"""Shared hardware helpers: I2C probing and runtime Gardyn model detection.

GPIO is not set up here any more. The light and pump use kernel PWM
(``app/lib/pwm.py``), and the button and distance sensor use gpiozero's default
pin factory, which is lgpio on Raspberry Pi OS.
"""

import logging

import config

logger = logging.getLogger(__name__)

# Known I2C addresses and which Gardyn models expose them. Used both for
# presence checks and for inferring the hardware model at runtime (#72, #84).
PCT2075_ADDRESS = config.PCB_TEMP_ADDRESS  # PCB temperature (all models)
INA219_ADDRESS = config.INA219_ADDRESS  # pump power monitor
DHT20_ADDRESS = 0x38  # temp/humidity on Gardyn 3.0+
AM2320_ADDRESS = 0x5C  # temp/humidity on Gardyn 1.0/2.0


def i2c_device_present(address):
    """Return True if an I2C device ACKs at ``address`` on bus 1."""
    try:
        import smbus

        bus = smbus.SMBus(1)
        try:
            bus.read_byte_data(address, 0)
            return True
        finally:
            bus.close()
    except Exception:
        return False


def detect_model():
    """Best-effort Gardyn model inference.

    Returns a string like ``"gardyn 3.0"``. ``GARDYN_MODEL`` (config
    ``MODEL_OVERRIDE``) short-circuits detection. Falls back to the configured
    ``MODEL`` when hardware can't be probed (e.g. off-Pi).
    """
    if config.MODEL_OVERRIDE:
        return config.MODEL_OVERRIDE

    # The temp/humidity chip distinguishes generations: DHT20 -> 3.0+,
    # AM2320 -> 1.0/2.0. AM2320 needs a wakeup and won't always ACK, so we
    # also fall back to the configured SENSOR_TYPE.
    if i2c_device_present(DHT20_ADDRESS) or config.SENSOR_TYPE == "DHT20":
        return "gardyn 3.0"
    if config.SENSOR_TYPE == "AM2320":
        return "gardyn 2.0"
    return config.MODEL
