import logging
from datetime import datetime, timezone

from flask import Blueprint, jsonify

import config
from app.lib.water import gallons_remaining, load_reading

logger = logging.getLogger(__name__)

distance_blueprint = Blueprint("distance", __name__)

# The API never touches the sensor. With lgpio a GPIO line belongs to one process,
# so the MQTT service owns the trigger/echo lines, measures every
# WATER_CHECK_SECONDS and saves the reading to WATER_READING_FILE; this route
# serves that reading.


@distance_blueprint.route("", methods=["GET"])
@distance_blueprint.route("/measure", methods=["GET"])
def get_distance():
    reading = load_reading(config.WATER_READING_FILE, config.WATER_READING_MAX_AGE)
    if reading is None:
        return (
            jsonify(
                error="No recent water-level reading; the MQTT service measures the tank "
                "(is mqtt.service running?)"
            ),
            503,
        )
    distance_value = reading["distance"]
    gallons = gallons_remaining(
        distance_value,
        config.WATER_FULL_CM,
        config.WATER_EMPTY_CM,
        config.TANK_CAPACITY_GALLONS,
    )
    measured_at = datetime.fromtimestamp(reading["measured_at"], timezone.utc).isoformat()
    return jsonify(distance=distance_value, gallons=gallons, measured_at=measured_at), 200
