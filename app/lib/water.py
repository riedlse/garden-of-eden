"""Water-level helpers shared by the MQTT service and REST API.

The distance sensor reports the gap (cm) from the sensor down to the water
surface, so a *larger* distance means a *lower* tank.
"""

import json
import time

from app.lib.persist import write_json_atomic


def is_water_low(distance_cm, threshold_cm):
    """Return True if the tank is low.

    ``threshold_cm`` of ``None``/0 means alerting is disabled -> never low.
    A ``distance_cm`` of ``None`` (failed reading) is treated as "not low" so a
    sensor glitch doesn't raise a false alarm.
    """
    if not threshold_cm:
        return False
    if distance_cm is None:
        return False
    return distance_cm > threshold_cm


def gallons_remaining(distance_cm, full_cm, empty_cm, capacity_gal):
    """Estimate gallons left from the sensor distance via a linear full->empty map.

    ``full_cm`` is the distance when the tank is full (small), ``empty_cm`` when
    empty (large). Returns None on a bad reading or invalid calibration; clamps
    to the 0..capacity range otherwise.
    """
    if distance_cm is None or not capacity_gal:
        return None
    span = empty_cm - full_cm
    if span <= 0:
        return None
    fraction = (empty_cm - distance_cm) / span
    fraction = max(0.0, min(1.0, fraction))
    return round(fraction * capacity_gal, 1)


# ---------------------------------------------------------------------------
# Last reading, shared between processes
# ---------------------------------------------------------------------------
# With lgpio a GPIO line belongs to one process, so only the MQTT service reads
# the sensor. It saves each reading with save_reading(); the REST API serves it
# through load_reading() instead of measuring.


def save_reading(path, distance_cm, now=None):
    """Save a tank reading (cm) with the time it was taken (epoch seconds)."""
    measured_at = time.time() if now is None else now
    write_json_atomic(path, {"distance": distance_cm, "measured_at": measured_at})


def load_reading(path, max_age, now=None):
    """Return the saved reading as ``{"distance", "measured_at", "age"}``.

    Returns None when there is no reading, it can't be parsed, or it is more than
    ``max_age`` seconds old (the MQTT service is down or the sensor keeps failing).
    """
    try:
        with open(path) as fh:
            data = json.load(fh)
        distance = float(data["distance"])
        measured_at = float(data["measured_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    age = (time.time() if now is None else now) - measured_at
    if age > max_age or age < -60:  # a reading from the future means a clock jump
        return None
    return {"distance": distance, "measured_at": measured_at, "age": max(age, 0.0)}
