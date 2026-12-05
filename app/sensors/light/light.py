import argparse
import logging
import time

import config
from app.lib import pwm as pwm_lib


class Light:
    """The grow light, on the kernel's hardware PWM channel (see ``app/lib/pwm.py``).

    The kernel owns the waveform, so constructing a ``Light`` never changes
    what the light is doing, every process sees the real level, and the light
    keeps its level when a process exits or restarts.
    """

    def __init__(self, pin=config.LIGHT_PIN, frequency=config.LIGHT_FREQUENCY, pwm=None):
        self.pin = pin  # informational: the pin is chosen by the overlay in config.txt
        self.pwm = pwm if pwm is not None else pwm_lib.output("light")
        self.set_frequency(frequency)

    def on(self):
        """
        Turn on lights.
        """
        if self.pwm.fraction() > 0:
            logging.info("Light already on, skipping")
            return

        logging.info("Turning light on")
        self.pwm.set_fraction(1)

    def off(self):
        """
        Turn off lights.
        """
        logging.info("Turning light off")
        self.pwm.set_fraction(0)

    def set_brightness(self, brightness_percentage):
        """
        Wrapper function around set_duty_cycle. Provides more intuitive function name.

        Args:
        - brightness_percentage (int): A value between 0 (off) and 100 (max brightness).
        """
        self.set_duty_cycle(brightness_percentage)

    def get_brightness(self):
        """
        Wrapper function around get_duty_cycle. Provides more intuitive function name.

        Returns:
        - float: The current duty cycle percentage.
        """
        return self.get_duty_cycle()

    def set_frequency(self, frequency):
        logging.info(f"Setting light frequency to {frequency}")
        self.pwm.set_frequency(frequency)

    def set_duty_cycle(self, duty_cycle_percentage):
        """
        Set the duty cycle percentage, i.e. brightness level.

        Args:
        - duty_cycle_percentage (int): A value between 0 (off) and 100 (full brightness).
        """
        if 0 <= duty_cycle_percentage <= 100:
            logging.info(f"Setting light duty_cycle to {duty_cycle_percentage}%")
            self.pwm.set_fraction(duty_cycle_percentage / 100.0)
        else:
            raise ValueError("Speed must be between 0 and 100")

    def get_duty_cycle(self):
        """
        Get the current duty cycle percentage.

        Returns:
        - float: The current duty cycle percentage.
        """
        duty_cycle = round(self.pwm.fraction() * 100, 2)
        logging.info(f"Light duty_cycle is {duty_cycle}%")
        return duty_cycle

    def close(self):
        """Nothing to release: the kernel keeps driving the light at its current level."""


def ramp_to(light, target, minutes):
    """Gradually move brightness from its current level to ``target`` over
    ``minutes`` (sunrise/sunset). ``target`` of 0 ends with the light off."""
    target = max(0, min(100, int(target)))
    start = light.get_brightness()
    total = max(0, int(minutes)) * 60
    if total <= 0:
        light.set_brightness(target)
        return
    steps = max(1, min(int(total), 60))  # at most ~1 update/sec, capped at 60
    delay = total / steps
    for i in range(1, steps + 1):
        value = start + (target - start) * i / steps
        light.set_brightness(int(round(value)))
        if i < steps:
            time.sleep(delay)
    light.set_brightness(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Control an IoT light.")
    parser.add_argument("--on", action="store_true", help="Turn the light on.")
    parser.add_argument("--off", action="store_true", help="Turn the light off.")
    parser.add_argument(
        "--brightness", type=int, default=None, help="Set the brightness level (0-100)."
    )
    parser.add_argument(
        "--ramp-minutes",
        type=int,
        default=0,
        help="Gradually ramp to --brightness over this many minutes (sunrise/sunset).",
    )

    args = parser.parse_args()

    light = Light()  # pins/frequency from config

    if args.ramp_minutes and args.brightness is not None:
        ramp_to(light, args.brightness, args.ramp_minutes)
    elif args.on:
        light.on()
        if args.brightness is not None:
            light.set_brightness(args.brightness)
    elif args.off:
        light.off()
    elif args.brightness is not None:
        light.on()
        light.set_brightness(args.brightness)
    else:
        logging.info("No action specified. Use --on, --off, or --brightness.")
