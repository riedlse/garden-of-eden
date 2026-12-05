# distance.py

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

    def _open(self):
        last_error = None
        for attempt in range(self.OPEN_ATTEMPTS):
            try:
                return DistanceSensor(
                    echo=config.DISTANCE_ECHO_PIN,
                    trigger=config.DISTANCE_TRIGGER_PIN,
                    pin_factory=self.pin_factory,
                )
            except Exception as e:  # e.g. the lines are busy in the other process
                last_error = e
                if attempt + 1 < self.OPEN_ATTEMPTS:
                    time.sleep(self.RETRY_DELAY)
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
        sensor = self._open()
        try:
            return self._read(sensor)
        finally:
            sensor.close()

    def measure(self, samples=10):
        """
        Measures the distance several times and returns the median.

        Returns:
            float: The median distance measurement in cm.

        Raises:
            MeasurementError: If no successful measurements are obtained.
        """
        sensor = self._open()
        measurements = []
        try:
            for _ in range(samples):
                try:
                    measurements.append(self._read(sensor))
                except MeasurementError:
                    pass  # Handle individual measurement errors gracefully
        finally:
            sensor.close()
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
