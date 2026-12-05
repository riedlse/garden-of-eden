# Architecture & Design Decisions

Covers the overall architecture (#26), the Pi Zero choice, and how the light and pump are
driven (#43, superseded by kernel PWM).

## Big picture

Three control surfaces sit on top of **one driver layer**:

```
                    ┌──────────────────────────────┐
   Home Assistant ──┤ mqtt.py  (MQTT service)       │
                    ├──────────────────────────────┤
   App / curl    ───┤ run.py + app/ (Flask REST)    ├── app/sensors/*  ── kernel PWM / GPIO / I2C ── hardware
                    ├──────────────────────────────┤      (drivers)
   Cron / shell  ───┤ driver CLIs (python …/*.py)   │
                    └──────────────────────────────┘
```

- **Drivers** (`app/sensors/<name>/<name>.py`) own all hardware access. Behavior
  changes belong here, not in a single entry point.
- **Shared helpers** live in `app/lib/`: `pwm.py` (kernel PWM channels),
  `hardware.py` (I2C probing + model detection), `logging_config.py`, `lib.py`
  (`check_sensor_guard`), `water.py`, `grow.py`, `state.py`.
- **REST** assembles per-sensor Flask blueprints in `app/__init__.py:create_app`.
- **MQTT** (`mqtt.py`) publishes Home Assistant discovery + telemetry and handles
  commands and the physical button.

## Why kernel PWM (and not pigpio)

The grow light and pump need **steady PWM**: user-space software PWM jitters and
flickers the LED. The code used the pigpio daemon for this until late 2026.
pigpio has had no release since 2021, its daemon is not packaged for 64-bit Raspberry Pi OS
Trixie, and does not support the Pi 5, so the outputs now go through the Linux
kernel's PWM drivers (`app/lib/pwm.py`, sysfs `/sys/class/pwm`):

- **Light, GPIO 18, 8 kHz:** the SoC's hardware PWM block (`dtoverlay=pwm,pin=18,func=2`).
  It is the only hardware PWM channel on a pin the Gardyn board uses.
- **Pump, GPIO 24, 50 Hz:** the kernel's `pwm-gpio` driver
  (`dtoverlay=pwm-gpio,gpio=24`), which times the edges with kernel hrtimers.
  GPIO 24 has no hardware PWM, and 50 Hz is an easy load for it.

The kernel owns both waveforms, which keeps the property the daemon gave us and
then some: every process (API, MQTT service, cron CLIs) can read and change the
same output, a reading is what the pin is really doing, and an output keeps its
level when a process exits or restarts. No daemon is needed.

The button and the ultrasonic distance sensor use gpiozero's default pin
factory, `lgpio`, over the GPIO character device. A line there belongs to one
process at a time, and gpiozero's lgpio pins don't hand a line back when the
sensor closes, so the MQTT service is the only process that reads the tank. It
saves each reading with a timestamp (`WATER_READING_FILE`); `GET /distance`
serves that file and answers 503 once it is stale.

## Why a Pi Zero 2

The original Pi Zero W is single-core and struggles with concurrent MQTT +
camera capture + Flask. The Zero 2 W is a drop-in upgrade (same form factor,
quad-core) — see [pizero2-upgrade.md](pizero2-upgrade.md).

## Resilience choices

- Drivers initialize **lazily** and **re-probe** on read failure, so a transient
  I2C glitch doesn't permanently disable a sensor (#57).
- `check_sensor_guard` distinguishes "not initialized" (400) from "hardware
  unavailable" (503) so clients aren't told a disconnected sensor succeeded.
- Actuator + grow state is persisted and restored on boot for power-loss
  recovery (#3); `mqtt.py` turns the pump off cleanly on SIGTERM.
- The light schedule is **level-based at startup**, not just edge-based: cron
  only fires at the on/off times, so after a power cut `mqtt.py` re-derives what
  the light should be doing *now* (`schedule.desired_light_state`) once it starts
  and the clock is NTP-synced, and applies it. Constructing `Light` never changes the kernel's PWM, so a plain
  service restart does not switch the grow light off. `bin/schedule-reconcile.sh` does the
  same from a shell.
