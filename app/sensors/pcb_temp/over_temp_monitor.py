import time

import adafruit_pct2075
import board
from gpiozero import Button

button = Button(25, pull_up=False)  # pull-down; gpiozero's default (lgpio) pin factory

i2c = board.I2C()  # uses board.SCL and board.SDA
pct = adafruit_pct2075.PCT2075(i2c, address=0x48)
pct.high_temperature_threshold = 36  # Set over_temp pin high when temp goes above this level
pct.temperature_hysteresis = 34  # Set over_temp pin to low after temp drops below this level
pct.high_temp_active_high = True  # Active high on alert

print("High temp alert active high? %s" % pct.high_temp_active_high)


def gpio_callback(channel):
    if button.is_pressed:
        print("Trigger HIGH - Temperature: %.2f C" % pct.temperature)
    else:
        print("Trigger LOW - Temperature: %.2f C" % pct.temperature)


# Set up the GPIO event detection
button.when_pressed = gpio_callback

try:
    while True:
        if button.is_pressed:
            print("HIGH Temperature: %.2f C" % pct.temperature)
        else:
            print("LOW Temperature: %.2f C" % pct.temperature)
        time.sleep(0.5)

except KeyboardInterrupt:
    # Clean up pin settings on Ctrl+C
    button.close()
