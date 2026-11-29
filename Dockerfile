# Garden of Eden — container image for the REST API and the MQTT service.
#
# The containers drive the Pi's kernel PWM (/sys/class/pwm) and GPIO character
# device directly, so docker-compose.yml runs them privileged on the Pi host.
FROM python:3.11-slim

# fswebcam is needed for the camera endpoints; tini for clean signal handling.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fswebcam tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first for better layer caching.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PYTHONUNBUFFERED=1

EXPOSE 5000

ENTRYPOINT ["/usr/bin/tini", "--"]
# Default to the REST API; docker-compose overrides the command for the MQTT service.
CMD ["python", "run.py"]
