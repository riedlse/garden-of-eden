# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Control software for a **Gardyn** hydroponic tower, running on a Raspberry Pi (Zero 2 W / Zero W)
inside the unit. It drives the hardware over GPIO and I2C: grow light (PWM), water pump (PWM),
ultrasonic water-level sensor, air temp/humidity (AM2320 on Gardyn 1.0/2.0, DHT20 on 3.0+), PCB
temperature (PCT2075), pump power monitor (INA219), two USB cameras (`fswebcam`), and a momentary
button.

Three control surfaces sit on **one driver layer** (`app/sensors/*`):
- **MQTT service** (`mqtt.py`) — long-running, Home Assistant auto-discovery; `mqtt.service`.
- **Flask REST API + built-in web UI** (`run.py` → `app.create_app`) — `garden-api.service`
  (waitress, `:5000`). The UI is a single self-contained page, `app/web/index.html`, served at `/`.
- **CLI** — every driver module runs standalone with argparse flags; the `light`/`water` shell
  wrappers (`bin/light.sh`, `bin/water.sh`) are what cron and the schedule feature call.
  Without a terminal, `water.sh` sends its output to the system log (`journalctl -t
  garden-water`) instead of stdout, so cron doesn't mail every run to the local mailbox.

Upstream is `iot-root/garden-of-eden` (`main`); this repository is a fork of it: upstream's `main`
plus merged feature branches. Upstream rebuilt its `main` in autumn 2026: the earlier squash
commit (`883af53`, "feat/2.0.0") lives on as `upstream/archive/pre-rollforward-main` and is
**not** an ancestor of the current `main`, so never rebase onto or diff against it. The
roll-forward dropped CLAUDE.md, the boot-indicator service, release-please and `CHANGELOG.md`;
upstream's open branch `chore/restore-rollforward-drops` would put all four back (its CLAUDE.md is
the old 105-line one), so expect an add/add conflict on this file if that lands. `docs/INSTALL.md`
still clones the `HeatherFlux` fork URL. `docs/design.md` has the architecture rationale;
`docs/maintenance.md` is the ops runbook.

## Commands

### Off-Pi (dev laptop, CI)

The hardware libraries do not install off-Pi. `tests/_hwstub.py` (run by `tests/__init__.py`)
injects fake `board`/`busio`/`gpiozero`/`adafruit_*`/`smbus`/`ina219` modules into
`sys.modules` — only when the real ones are absent — so the full suite runs on any machine.
`tests/__init__.py` also points `PWM_SYSFS_ROOT` at a temporary fake `/sys/class/pwm` tree
(`app.lib.pwm.create_fake_tree`), always, so no test can drive a real light or pump even on a Pi.

```bash
python -m venv .venv-dev && .venv-dev/bin/pip install -r requirements-dev.txt
source .venv-dev/bin/activate

# CI gate — exactly what .github/workflows/ci.yml runs (Python 3.9 and 3.11)
ruff check . && black --check .
python -m unittest discover -t . -s tests -p 'test_*.py'

# One module / one test
python -m unittest tests.test_water -v
python -m unittest tests.test_schedule.<TestCase>.<test_name> -v
```

Use the `discover -t . -s tests` form or the dotted `tests.<module>` form: both import the `tests`
package first, which installs the stubs and defaults `SENSOR_TYPE=DHT20` so the humidity and
temperature routes can build. Plain `python -m unittest` from the repo root imports `app` before
the stubs exist and fails with dozens of errors.

Style: black, line length 100; ruff `E,F,I` with `E501`/`E402` ignored (`pyproject.toml`).
`E402` is ignored on purpose — simulator and test bootstraps must seed env vars / stubs before
importing `config` or `app`.

### Simulator (off-Pi manual testing)

```bash
python -m simulator.serve      # web UI + REST on http://localhost:5000 with fake hardware
python -m simulator.mqtt_sim   # runs mqtt.py via runpy against a local broker (docker compose up broker)
```

`simulator/fake_hardware.install()` injects *stateful* fakes (actuators remember values, the water
level oscillates through the low threshold) and must run before `app` is imported — unlike
`tests/_hwstub.py`, which is bare mocks. Both entry points keep state files under
`simulator/.sim/`, return a placeholder JPEG for cameras, and stub the crontab reader/writer so
schedules never touch the host. See `docs/simulator.md`.

### On the Pi

```bash
./bin/setup.sh [--dry-run] [--yes] [--verbose]   # installer; see "Deployment" below
source venv/bin/activate
python run.py                  # Flask debug server (dev only; the service runs waitress)
python mqtt.py                 # normally started by systemd
./bin/api-test.sh              # curls every REST endpoint on localhost:5000

python app/sensors/light/light.py [--on] [--off] [--brightness 0-100] [--ramp-minutes N]
python app/sensors/pump/pump.py  [--on] [--off] [--speed 0-100] [--factory-host H --factory-port P]
python app/sensors/distance/distance.py        # temperature / humidity / pcb_temp likewise
# The driver scripts `import config` from the repo root but do not fix up sys.path, so run them
# with PYTHONPATH=$PWD (bin/light.sh and bin/water.sh set it for you); otherwise
# ModuleNotFoundError: No module named 'config'.
light <off|on|0-100> | light ramp <brightness> <minutes> | water <off|on|seconds>
./bin/schedule-reconcile.sh    # put the light where the saved schedule says it should be right now
garden-update                  # bin/update.sh: git pull --ff-only, pip install, restart both services
sudo -n /usr/bin/systemctl restart mqtt.service        # the two restarts the auto-update sudoers rule
sudo -n /usr/bin/systemctl restart garden-api.service  # allows without a password (one unit per command)
```

## Architecture

### Sensor module pattern (the core convention)
Every hardware sensor lives in `app/sensors/<name>/` with the same shape:
- `<name>.py` — the driver: a class (`Light`, `Pump`, `Distance`, `TemperatureSensor`, …) or
  functions, plus an argparse `__main__` block. GPIO drivers accept a `pin_factory` argument.
- `routes.py` — a Flask `Blueprint`. It instantiates the driver **once at import** inside
  `try/except` (→ `None` on failure) and wraps each route with `check_sensor_guard`.
- `__init__.py`.

Not everything under `app/sensors/` is hardware: `grow`, `pods`, `schedule`, and `system` are
route-only modules backed by `app/lib/` (`grow.py`, `pods.py`) or their own logic module
(`schedule/schedule.py`); `camera/camera.py` shells out to `fswebcam`/`ffmpeg`.

`app/__init__.py` (`create_app`) applies CORS, registers optional API-key auth, and mounts the
blueprints: `/light`, `/pump`, `/distance`, `/temperature`, `/humidity`, `/pcb-temp`, `/camera`,
`/schedule`, `/grow`, `/pods`, `/system`, the web UI at `/`, and `/health`. The route modules are
imported **inside** `create_app`, not at package level, so importing `app` or a logic module such
as `app.sensors.schedule.schedule` builds no hardware; importing a `routes` module or `mqtt` still
does. Keep it that way — the CLIs and `bin/schedule-reconcile.sh` rely on it. Adding a sensor = a
new folder following the pattern + one import and `register_blueprint` line inside `create_app`.
The README's endpoint table is incomplete — `grep -rn '\.route(' app/` is the source of truth
(e.g. `POST /pump/run`, `/camera/timelapse/<cam>`, `/pods`).

### Shared helpers (`app/lib/`)
- `pwm.py` — `SysfsPWM`, one kernel PWM channel as a 0..1 fraction, and `output("light"|"pump")`,
  which picks the chip (`LIGHT_PWM_CHIP`/`PUMP_PWM_CHIP`, else auto-detected by driver: the
  hardware block for the light, `pwm-gpio` for the pump). See "Kernel PWM" under Hardware notes.
- `hardware.py` — I2C probing and `detect_model()`, which infers the Gardyn model from I2C
  presence / `SENSOR_TYPE`, short-circuited by `GARDYN_MODEL`. It no longer builds a pin factory.
- `lib.py` — `check_sensor_guard(sensor, name)`: 400 if the driver is `None`, 400 on
  `ValueError` (validation), pass-through for Flask `HTTPException`, **503** for anything else
  (hardware unavailable). `parse_level()` validates 0–100 request bodies.
- `logging_config.py` — `configure_logging()`; level from `LOG_LEVEL`. Each process passes its
  own file: `mqtt.py` → `mqtt.log`, `run.py` → `garden-api.log` (rotating 1 MB × 3). Call it
  **before** importing anything that constructs a driver: `run.py` does; `mqtt.py` still imports
  the route modules first, so the drivers' import-time INFO lines (the "Preserving light
  duty_cycle" message among them) never reach `mqtt.log`.
- `persist.py` — `write_json_atomic()` (temp file + fsync + `os.replace`) used by every store
  below, so a power cut mid-write can't corrupt the SD card copy.
- `state.py` (actuator state, `~/.garden_state.json`), `grow.py` (grow cycle + reminders,
  `~/.garden_grow.json`), `pods.py` (per-pod plant names/symbols, `~/.garden_pods.json`, catalog
  in `plants.json`), `water.py` (`is_water_low`, `gallons_remaining` — pure functions).

### Configuration is centralized
All pins, I2C addresses, thresholds, file paths, and feature flags live in `config.py`
(env-driven via `python-dotenv`, hex-aware int parsing) and are documented in `.env-dist`.
Drivers default from `config.*` — don't hardcode. `config` reads the environment **at import**,
so anything that needs different values (simulator, tests) must set env vars before importing
`config`/`app`. `SENSOR_TYPE` unset makes the temperature/humidity drivers fail to init.

### Scheduling writes the Pi's crontab
`app/sensors/schedule/schedule.py` persists a per-weekday lights/pump schedule
(`~/.garden_schedule.json`), migrates legacy single-window shapes on load, and compiles it into
crontab lines tagged `# garden-of-eden` that invoke `/usr/local/bin/light` and
`/usr/local/bin/water`. Only lines with that marker are rewritten. Vacation mode swaps in a
reduced profile plus a nightly `bin/schedule-refresh.sh` entry so it auto-expires. The MQTT
service's `schedule/*/set` topics call the same `apply_schedule`.

Cron is edge-triggered, so the schedule is also evaluated as a **level**:
`desired_light_state(schedule, now)` returns the brightness of the most recent light edge in the
past week (`None` with no schedule) and `reconcile_light()` does that for the saved schedule.
`mqtt.py` applies it once per service start (see below) and `bin/schedule-reconcile.sh` does the
same from a shell; both touch only the light, never the pump.

### Pump run cap
`MAX_PUMP_RUN_SECONDS` (default **900** since the roll-forward; it was 300) is enforced
independently in four places: the pump routes (auto-off timer on `/on`, `/speed`, `/run`; `/run`
rejects longer requests with 400), `schedule.py` (`_pump_seconds` clamp), `mqtt.py`
(`_arm_pump_safety`, and the maximum of the HA "Pump Run Duration" number), and `bin/water.sh`,
which reads `MAX_PUMP_RUN_SECONDS` from the environment or the repo `.env` and falls back to 900.
The web UI (`app/web/index.html`) hardcodes 900 s / 15 min in its inputs and hints, so a unit
whose `.env` pins a lower cap (installs from before the roll-forward have `300`) keeps that cap
everywhere except the UI's input limits, and the API answers 400 to a too-long `/run`.

### mqtt.py specifics
- Reuses the **singleton drivers created by the route modules** (`from app.sensors.light.routes
  import light_control`, etc.). Constructing a second driver on the same pin raises
  `GPIOPinInUse` and crash-loops the service. Importing `mqtt` also constructs the `gpiozero.Button`
  at module scope.
- Subscribes to `BASE_TOPIC/#` and dispatches on the topic suffix inside `on_message`. Command
  topics: `light/command` (`ON`/`OFF`), `light/brightness/set`, `pump/command`, `pump/speed/set`,
  `*/get` triggers for each sensor, `water/low/cm/set`, `grow/stage/set`, `grow/start/set`, and the
  `schedule/{lights,pump,vacation}/…/set` family. Adding a controllable thing = a branch in
  `on_message` + an entity in `send_discovery_messages` + the expectation in `tests/test_discovery.py`.
- Home Assistant discovery (`send_discovery_messages`) reports `detect_model()` as the device
  model; availability/LWT on `BASE_TOPIC/availability`; WARNING+ log records are mirrored to
  `BASE_TOPIC/log` for an HA "Last Log" sensor (`MqttLogHandler`).
- Telemetry runs in six daemon threads (`while True: … sleep`), not timers: PCB temp, air temp,
  humidity (30 min each), water level (`WATER_CHECK_SECONDS`), camera images
  (`IMAGE_INTERVAL_SECONDS`, published retained), grow reminders.
- Physical button: single press → toggle light, double → toggle pump, hold → event only. The
  toggles flip the **real** level read from the kernel (`_is_running`), so a press after cron, HA
  or the API changed the light does the expected thing; the cached `light_state`/`pump_state` is
  only a fallback if the read fails. All three
  publish `{"event_type": …}` to `BASE_TOPIC/button/event` (an HA `event` entity). Gotcha:
  `hold_time` (2 s) is longer than the double-press window (1 s), so a long press also fires the
  single-press light toggle first.
- Power-loss recovery: `_on_connect_and_restore` (assigned to `client.on_connect` *after*
  `client.connect()` but before `loop_forever()` — keep that ordering) runs `on_connect`, then
  `restore_actuator_state`, then — once per process — `reconcile_schedule` in a daemon thread.
  That waits up to 5 min for `timedatectl` to report `NTPSynchronized=yes` (a Zero W has no RTC
  and boots with a stale clock), then sets the light to `sched_lib.reconcile_light()`, publishes
  the light topics and saves state: the schedule wins over persisted state when it has an opinion
  and does nothing when it has none. `graceful_shutdown` turns the pump off on SIGTERM/SIGINT and
  deliberately leaves the light alone (the kernel keeps the PWM running after the process exits).
  State is persisted by the REST routes and the button toggles via `app.lib.state`; the MQTT
  command handlers currently do **not** persist, and `water/low/cm/set` only mutates a module
  global (lost on restart). The pump is never restarted from
  saved state: `restore_actuator_state` reads the real pump level, arms the safety cap if a run is
  still going (started by cron or the API, or `mqtt.py` crashed mid-run), and otherwise clears a
  stale `pump_on: true` (a power cut or service restart mid-run, which `/pump/on` and `/pump/run`
  leave behind) and lets cron do the next watering. Verified on a Zero 2 W bench (2026-12-04): a
  power pull mid-run left the pump pin low through boot and the stale flag was cleared.
- **Driver construction never touches an output.** `Light` and `Pump` are kernel PWM channels:
  constructing one only sets the frequency, and only if it differs, so a new process or CLI run
  leaves the light and a running pump exactly as they were, and `get_duty_cycle()` reads what
  the pin is really doing in every process. The light survives every service restart. The pump
  does not survive a stop of `mqtt.service` (`graceful_shutdown` turns it off, so a restart
  or the nightly auto-update ends a run early), but it does survive a crash of whatever started
  it and any `garden-api` restart, whose auto-off timer dies with the old process. So both
  processes re-bound a run they find at startup: `restore_actuator_state` arms the MQTT safety
  cap and `create_app` calls `arm_auto_off_if_running()` (a 20 s API run kept going for over a
  minute after an API restart before that was added). `mqtt.py` still uses a blocking `client.connect()`, so an
  unreachable broker kills the process and systemd (`Restart=always`, `RestartSec=5`, no start
  limit) relaunches it forever, burning CPU and turning the pump off on every exit via
  `graceful_shutdown`. Keep `MQTT_BROKER=localhost` (the Pi's own mosquitto) until this is fixed;
  reach Home Assistant through a mosquitto bridge or a password-protected LAN listener on the
  Pi's broker instead. Cron-driven changes are never persisted, which is why the light is
  reconciled from the schedule rather than from `~/.garden_state.json`. Upstream still runs on
  pigpio; its open branch `fix/light-state-button` patches the pigpio `Light` and will conflict
  with this fork's `light.py`.
- **Only `mqtt.py` reads the distance sensor; the API serves its saved reading.** With lgpio a
  GPIO line belongs to one process, and gpiozero 2.0.1's `LGPIOPin.close()` re-claims the line
  as an input instead of freeing it, so whichever process measured first held GPIO 19/26 until it
  exited and the other got "GPIO19 already in use" forever (seen on the tower, 2026-12-05).
  Closing the whole `LGPIOFactory` per measurement does free them, but lgpio's callback thread
  then crashes (`NoneType & int`) and breaks later readings, so that was reverted. Now `mqtt.py`
  constructs its own `Distance()`, and `record_water_level()` publishes each median reading and
  saves it with a timestamp to `WATER_READING_FILE` (`~/.garden_water.json`, via
  `app.lib.water.save_reading`). `GET /distance` builds no driver: it returns that reading plus
  `measured_at`, or **503** once it is older than `WATER_READING_MAX_AGE` (default
  2 × `WATER_CHECK_SECONDS` + 60 = 420 s), i.e. `mqtt.service` is down. The API can't force a
  fresh reading; `water/level/get` over MQTT can. `Distance` still opens a `DistanceSensor` per
  measurement (no stale queue: the frozen readings of 2026-10-28); a `distance.py` CLI run while
  `mqtt.service` is up fails after its retries. `simulator/serve.py` runs a thread that writes
  the reading in place of `mqtt.py`.
- Tests drive it offline: `tests/test_mqtt_control.py` and `tests/test_discovery.py` import
  `mqtt` under the stubs and call `on_message` / `send_discovery_messages` with a fake client.

### REST routes are a public contract
The built-in UI (`app/web/index.html`), `bin/api-test.sh`, and `tests/test_integration.py`
(which smoke-tests every GET route for 500s) consume these routes; changing one means updating
the UI page and `api-test.sh` too. Optional API-key auth (`GARDEN_API_KEY`, `X-API-Key` header)
exempts localhost, CORS preflight, `/`, `/health`, and `/static/*`.

A third-party Electron controller, `garden-of-eden-app` (checked out as a sibling at
`../garden-of-eden-app`; one static `index.html`, REST only, manual IP entry), predates v2 and
is already out of sync: it calls `/camera/timelapse/{status,start,stop,…}` routes that don't
exist here and can't parse the per-weekday `GET /schedule` shape. Its README says to replace
this repo's `run.py` with its `pi/run.py` — **don't** on a v2 install: that wrapper re-adds a
subset of what `create_app` already provides and drops `/grow`, `/pods`, `/system`, `/pump/run`,
and the schedule validation. The built-in web UI is a superset of the app.

## Deployment & packaging

- `bin/setup.sh` — one-shot Pi installer with `--dry-run`. Installs apt deps (i2c-tools,
  fswebcam, ffmpeg, mosquitto, avahi, openssh), creates `venv/`, enables I2C, adds the kernel PWM
  overlays to `config.txt` (`setup_pwm_overlays`: a managed block with `dtoverlay=pwm,pin=18,func=2`
  and `dtoverlay=pwm-gpio,gpio=24`, `dtparam=audio=off`, and disables an old `pigpiod`),
  auto-detects `SENSOR_TYPE` (writes it to `.env`), enables SSH and mDNS (`GARDEN_HOSTNAME`, default `gardyn`),
  symlinks `light`/`water`/`garden-update`, installs camera udev rules, and installs systemd units:
  `mqtt.service`, `garden-api.service` (waitress), and `garden-autoupdate.timer` (~03:30 nightly
  `bin/autoupdate.sh`, with a sudoers rule limited to restarting the two services — also the
  password-less deploy path listed under "On the Pi"). The boot-indicator service (lights pulsed
  on power-on) was removed in the roll-forward; a unit installed before it still has
  `garden-boot-indicator.service` enabled and pointing at a script that no longer exists —
  disable it. `bin/uninstall.sh` reverses the install. It installs **no cron jobs**; the only
  crontab writer is the schedule feature. **Its last step (`verify_api`) runs `bin/api-test.sh`
  with output discarded, and that script drives real hardware**: light to 30 %, 0, full on, off;
  pump to 30 %, 0, `/pump/on` (**100 % duty**), off, then 30 % and 10 %, about a second each. So a
  plain install is not output-safe; nothing warns the user.
- setup.sh **regenerates the git-tracked** `services/etc/systemd/system/mqtt.service` with
  machine-specific paths, so a deployed Pi has a permanently dirty working tree there; keep that in
  mind if `garden-update`'s `git pull --ff-only` fails.
- `Dockerfile` (`python:3.11-slim` + fswebcam + tini) and `docker-compose.yml` run `api`, `mqtt`,
  and an optional mosquitto `broker`; the hardware services run `privileged` so they can write the
  host's `/sys/class/pwm` and open `/dev/gpiochip0`. The container path has not been run on a Pi
  since the move off pigpio.
- `requirements.txt` is the pinned Pi/runtime set (versions chosen for ARM wheels — be cautious
  bumping); `requirements-dev.txt` is pure-Python for CI. Upstream's roll-forward dropped
  `waitress` while `setup.sh` still serves the API with `waitress-serve`; this fork pins it again
  (`waitress==3.0.0`, as upstream's `fix/api-waitress-dependency` branch does). Tooling targets Python 3.9+ (`pyproject`, CI
  matrix 3.9/3.11; `logging.basicConfig(force=True)` needs ≥3.8). Verified on hardware 2026-09: a
  Pi Zero W on Raspberry Pi OS Lite **Trixie** 32-bit
  (Python 3.13) installs and runs cleanly, and every compiled pin, `lgpio` 0.2.2.0 included, has a
  cp313 armv6l wheel on piwheels. (Under pigpio the daemon came from the Raspbian repo only;
  64-bit Trixie ships pigpio's client libraries but no `pigpiod`, one reason for the move.)
  On 64-bit there is no lgpio wheel for Python 3.13 (PyPI stops at cp312, piwheels builds no
  aarch64), so pip builds it from source; `install_packages` adds `build-essential python3-dev
  swig liblgpio-dev` on aarch64 for that. On aarch64 `setup_python_env` also writes
  `venv/pip.conf` blanking the piwheels `extra-index-url` from `/etc/pip.conf`, since piwheels can
  only fail there (it returned a transient 404 that broke the first 64-bit install); `update.sh`
  and `autoupdate.sh` use the same venv pip, so they inherit it. A failed venv or `pip install`
  now stops `setup.sh` before any service is installed. Verified on hardware 2026-12-04: a Pi
  Zero 2 W on 64-bit Trixie installs, and both PWM outputs, pump jitter under full load and a
  power pull mid-run checked out on a scope. On a stock image `sudo` prompts for a password, so
  `setup.sh` can stall on a prompt after the long pip stage.
- `app/integrations/` (Alexa, ThingsBoard) are documented no-op scaffolds behind `*_ENABLED` flags.
- `app/sensors/pcb_temp/over_temp_monitor.py` is a standalone demo script (own `Button` on
  GPIO 25, blocking loop) that nothing imports or installs; don't run it alongside the services.

## Hardware notes that affect code

- **Kernel PWM, no daemon.** Light: the SoC's hardware PWM channel 0 on GPIO 18 at 8 kHz
  (`dtoverlay=pwm,pin=18,func=2`; the only hardware-PWM pin the board uses, and analogue audio
  must be off because it shares the block). Pump: the `pwm-gpio` kernel driver on GPIO 24 at
  50 Hz. Both appear under `/sys/class/pwm` only after the overlays are in `config.txt` and the Pi
  has rebooted; until then the drivers raise `PWMUnavailable` and the routes answer 400. Raspberry
  Pi OS's udev rule (`99-com.rules`) gives the `gpio` group write access after export; `SysfsPWM`
  waits up to 2 s for that. The button and distance sensor use gpiozero's default factory, lgpio.
  The overlays and the 6.18 kernel (`pwm-gpio.ko`, `pwm-bcm2835.ko`) were confirmed present on the
  Zero W image on 2026-11-29; the outputs had not yet been driven on hardware.
- Pins (BCM, from `config.py`): distance echo 19 / trigger 26, button 13, over-temp alert 25.
  The README hardware section has drifted from `config.py` in places; config is what runs.
- I2C addresses: PCT2075 `0x48` (PCB temp), INA219 `0x40` (pump power), DHT20 `0x38`,
  AM2320 `0x5C`. The AM2320 needs a wakeup sequence and won't reliably show in `i2cdetect`,
  which is why `detect_model()` also falls back to `SENSOR_TYPE`.
- Pump `speed` maps 1:1 to PWM duty (0–100 %) and **nothing in code caps it**: `on()` sets 100 %
  despite its "30 percent" docstring (true since the first commit), `DEFAULT_PUMP_SPEED` is 100,
  and the HA pump entity commands 0–100. The README's "max duty 30 %, full on overdraws the
  supply" claim is unenforced and, measured on a Gardyn 3.0-style unit (2026-09), unfounded:
  100 % draws 0.77 A with the 12 V rail unmoved, even with the lights at full. The INA219 sees
  only the pump, and `pump_power.py` samples it single-shot against 50 Hz PWM, so `/pump/stats`
  reads ~0 mA at any duty below 100 %; real measurements need `ADC_128SAMP` averaging. The distance driver averages the median of several samples and raises `MeasurementError`.
- Cameras are `/dev/video0` / `/dev/video2` by default; `services/etc/udev/rules.d/` pins them to
  `/dev/gardyn-upper` / `/dev/gardyn-lower` by USB port once edited for the unit.

## Commit & PR conventions

- Conventional Commits (`CONTRIBUTORS.md`): `<type>(<scope>): <description>` with type ∈
  `feat|fix|docs|style|refactor|test|chore`, `!` + `BREAKING CHANGE:` footer for breaking changes,
  `Refs: #<issue>` in the footer. There is no release automation or changelog on `main` any more
  (release-please and `CHANGELOG.md` went with the roll-forward).
- PR titles are checked by `enforce-pr-title.yml`: must start with one of
  `feat, fix, hotfix, jira, doc, test, proj-, ci` (case-insensitive) and be 5–50 characters.
  Note `chore:`/`refactor:`/`style:` PR titles **fail** this check even though they are valid
  commit types.
- The README's "Developing" section says to branch from and open PRs against `dev`, merging with
  merge commits rather than squashes. As of November 2026 upstream's `dev` is a 2023 branch that
  is not an ancestor of `main`, while CI and the title check run on `main`; confirm the target
  with upstream before opening a PR there. In this fork, feature branches merge into `main` with
  `--no-ff` merge commits.
- `tasks/` (plans and bench notes that include LAN and login details) is kept out of the
  repository through `.git/info/exclude`; never force-add it.
