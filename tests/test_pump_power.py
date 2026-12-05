import unittest
from unittest.mock import patch

from app.sensors.pump import pump_power


class PumpPowerTestCase(unittest.TestCase):
    @patch("app.sensors.pump.pump_power.time.sleep")
    @patch("app.sensors.pump.pump_power.is_ina219_present", return_value=True)
    @patch("app.sensors.pump.pump_power.INA219")
    def test_ina219_is_given_the_i2c_bus(self, mock_ina, _present, _sleep):
        # Without an explicit bus the library reads /proc/cpuinfo's "Hardware"
        # line, which 64-bit Raspberry Pi OS lacks, and fails.
        mock_ina.return_value.voltage.return_value = 12.5
        data = pump_power.fetch_ina219_data()
        self.assertEqual(mock_ina.call_args.kwargs["busnum"], pump_power.I2C_BUS)
        self.assertEqual(data["BusVoltage"], 12.5)


if __name__ == "__main__":
    unittest.main()
