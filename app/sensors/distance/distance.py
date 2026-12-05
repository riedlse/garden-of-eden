# distance.py

import contextlib
import time

from gpiozero import DistanceSensor

import config


class MeasurementError(Exception):
    """
    Raised when there's an error in distance measurement.
    """

    def __init__(self, message):
        super().__init__(message)


class Distance:
    """
    Ultrasonic water-level sensor (HC-SR04 style) read through gpiozero.

    The trigger/echo lines are claimed only for the duration of a measurement
    and released afterwards. With gpiozero's lgpio backend a GPIO line belongs
    to one process at a time, and both the REST API and the MQTT service read
    the tank, so neither may hold the lines between readings. A fresh sensor
    per measurement also means a reading can never be a stale value left in a
    long-lived sensor's queue.

    Closing the sensor is not enough to release the lines: gpiozero's lgpio
    pins "reset" a line on close by claiming it again as an input, and only
    closing the factory's chip handle frees it. Each measurement therefore gets
    its own pin factory, closed afterwards. Without that, whichever process
    measured first kept the lines until it exited and the other got "GPIO
    busy" forever (seen on the tower 2026-12-05: the API could never read the
    tank while mqtt.py could). A failed construction's leaked pin reservation
    (gpiozero records it before opening the pin) is discarded with the factory.
    """

    OPEN_ATTEMPTS = 5
    RETRY_DELAY = 0.3  # seconds; another process may be mid-measurement

    def __init__(self, pin_factory=None):
        """
        Args:
            pin_factory (gpiozero Factory, optional): custom pin factory; defaults to
                gpiozero's own choice (lgpio on Raspberry Pi OS).
        """
        self.pin_factory = pin_factory

    def _factory(self):
        """Return ``(factory, owned)`` for one measurement.

        A caller-supplied factory is used as is and never closed. Otherwise a
        private lgpio factory is created (``owned``), to be closed after the
        measurement so its lines are really freed. Off-Pi there is no lgpio
        backend, and gpiozero's default (or a test/simulator stub) is used.
        """
        if self.pin_factory is not None:
            return self.pin_factory, False
        try:
            from gpiozero.pins.lgpio import LGPIOFactory
        except ImportError:
            return None, False
        return LGPIOFactory(), True

    @contextlib.contextmanager
    def _sensor(self):
        """Open the sensor for one measurement and release its lines afterwards."""
        last_error = None
        for attempt in range(self.OPEN_ATTEMPTS):
            factory, owned = None, False
            try:
                factory, owned = self._factory()
                sensor = DistanceSensor(
                    echo=config.DISTANCE_ECHO_PIN,
                    trigger=config.DISTANCE_TRIGGER_PIN,
                    pin_factory=factory,
                )
            except Exception as e:  # e.g. the lines are busy in the other process
                last_error = e
                if owned:
                    factory.close()
                if attempt + 1 < self.OPEN_ATTEMPTS:
                    time.sleep(self.RETRY_DELAY)
                continue
            try:
                yield sensor
            finally:
                sensor.close()
                if owned:
                    factory.close()
            return
        raise MeasurementError(f"Failed to initialize DistanceSensor: {last_error}")

    @staticmethod
    def _read(sensor):
        try:
            return round(sensor.distance * 100, 2)  # metres -> cm
        except Exception as e:
            raise MeasurementError(f"Measurement failed: {e}")

    def measure_once(self):
        """
        Measures the distance once.

        Returns:
            float: The measured distance in centimeters.

        Raises:
            MeasurementError: If the sensor cannot be opened or read.
        """
        with self._sensor() as sensor:
            return self._read(sensor)

    def measure(self, samples=10):
        """
        Measures the distance several times and returns the median.

        Returns:
            float: The median distance measurement in cm.

        Raises:
            MeasurementError: If no successful measurements are obtained.
        """
        measurements = []
        with self._sensor() as sensor:
            for _ in range(samples):
                try:
                    measurements.append(self._read(sensor))
                except MeasurementError:
                    pass  # Handle individual measurement errors gracefully
        if not measurements:
            raise MeasurementError("No successful measurements")
        median_value = self.median(measurements)
        return round(sum(median_value) / len(median_value), 2)

    def median(self, data):
        """
        Returns the median value from a list of numbers.

        Args:
            data (list): A list of distance measurements.

        Returns:
            list[float]: A list containing the median value.

        Raises:
            MeasurementError: If the data is invalid.
        """
        if not isinstance(data, list) or not data:
            raise MeasurementError("Invalid data for median calculation")
        sorted_data = sorted(data)
        data_length = len(data)
        if data_length % 2 > 0:
            return [sorted_data[data_length // 2]]
        else:
            mid = data_length // 2
            return [(sorted_data[mid - 1] + sorted_data[mid]) / 2]


if __name__ == "__main__":
    """
    If the module is executed as a standalone script, it will return the distance in a telegraf friendly format.
    """
    try:
        distance_instance = Distance()
        distance = distance_instance.measure()
        print(f"distance, value={distance:.2f}")
    except MeasurementError as e:
        print(f"Error: {e}")
    except KeyboardInterrupt:
        print("Script interrupted.")
