import argparse

import config
from app.lib import pwm as pwm_lib


class Pump:
    """The water pump, on the kernel's pwm-gpio channel (see ``app/lib/pwm.py``).

    Constructing a ``Pump`` leaves a running pump running, so a CLI run or a new
    process never disturbs a watering run in progress. Stopping ``mqtt.service``
    does: its ``graceful_shutdown`` turns the pump off, so a service restart
    ends any run early (a cron run still finishes with its own ``--off``).
    """

    def __init__(self, pin=config.PUMP_PIN, frequency=config.PUMP_FREQUENCY, pwm=None):
        self.pin = pin  # informational: the pin is chosen by the overlay in config.txt
        self.pwm = pwm if pwm is not None else pwm_lib.output("pump")
        self.set_frequency(frequency)

    def on(self):
        """
        Turn pump on at 100 % duty.
        """
        print("Turning pump on")
        self.pwm.set_fraction(1)

    def off(self):
        """
        Turn pump off.
        """
        print("Turning pump off")
        self.pwm.set_fraction(0)

    def set_speed(self, speed_percentage):
        """
        Wrapper function around set_duty_cycle. Provides more intuitive function name.

        Args:
        - speed_percentage (int): A value between 0 (stopped) and 100 (max speed).
        """
        self.set_duty_cycle(speed_percentage)

    def get_speed(self):
        """
        Wrapper function around get_duty_cycle. Provides more intuitive function name.

        Returns:
        - float: The current duty cycle percentage.
        """
        return self.get_duty_cycle()

    def set_frequency(self, frequency):
        """
        Change driving frequency.
        """
        print(f"Setting pump frequency to {frequency}")
        self.pwm.set_frequency(frequency)

    def set_duty_cycle(self, duty_cycle_percentage):
        """
        Adjust the speed of the pump.

        Args:
        - duty_cycle_percentage (int): A value between 0 (off) and 100 (full brightness).
        """
        if 0 <= duty_cycle_percentage <= 100:
            print(f"Setting pump duty_cycle to {duty_cycle_percentage}%")
            self.pwm.set_fraction(duty_cycle_percentage / 100.0)
        else:
            raise ValueError("Speed must be between 0 and 100")

    def get_duty_cycle(self):
        """
        Get the current duty cycle percentage.

        Returns:
        - float: The current duty cycle percentage.
        """
        duty_cycle_percentage = round(self.pwm.fraction() * 100, 2)
        print(f"Pump duty_cycle is {duty_cycle_percentage}%")
        return duty_cycle_percentage

    def close(self):
        """Nothing to release; call ``off()`` first to stop the pump."""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Control a pump.")
    parser.add_argument("--on", action="store_true", help="Turn the pump on.")
    parser.add_argument("--off", action="store_true", help="Turn the pump off.")
    parser.add_argument("--speed", type=int, default=None, help="Set the pump speed (0-100).")

    args = parser.parse_args()

    pump = Pump()  # chip/frequency from config

    if args.on:
        pump.on()
        if args.speed is not None:
            pump.set_speed(args.speed)
    elif args.off:
        pump.off()
    elif args.speed is not None:
        pump.on()
        pump.set_speed(args.speed)
    else:
        print("No action specified. Use --on, --off, or --speed.")
