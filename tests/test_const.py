"""Standalone unit tests for custom_components/commax_ipiot/const.py helpers."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "commax_ipiot"

spec = importlib.util.spec_from_file_location("commax_ipiot_const_test", PKG_DIR / "const.py")
const = importlib.util.module_from_spec(spec)
sys.modules["commax_ipiot_const_test"] = const
spec.loader.exec_module(const)


def dev(root_device, sorts):
    return {
        "rootUuid": "u1",
        "rootDevice": root_device,
        "nickname": "기기",
        "subDevice": [{"subUuid": f"sub-{i}", "sort": s, "value": "0"} for i, s in enumerate(sorts)],
    }


class ClassifyDeviceTest(unittest.TestCase):
    def test_climate_by_root_device(self):
        self.assertEqual(const.classify_device(dev("boiler", ["thermostatMode", "thermostatSetpoint"])), "climate")
        self.assertEqual(const.classify_device(dev("thermostat", ["thermostatMode"])), "climate")

    def test_climate_by_subdevice_sort(self):
        self.assertEqual(const.classify_device(dev("mystery", ["thermostatSetpoint"])), "climate")

    def test_fan_by_root_device_and_sort(self):
        self.assertEqual(const.classify_device(dev("fanSystem", ["switchBinary", "fanSpeed"])), "fan")
        self.assertEqual(const.classify_device(dev("fan", ["switchBinary"])), "fan")
        # Older Ruvie API exposes ventilation as root "switch" with fanSpeed.
        self.assertEqual(const.classify_device(dev("switch", ["switchBinary", "fanSpeed"])), "fan")

    def test_switch_light_standby(self):
        self.assertEqual(const.classify_device(dev("switch", ["switchBinary"])), "switch")
        self.assertEqual(const.classify_device(dev("light", ["switchBinary"])), "switch")
        self.assertEqual(const.classify_device(dev("standbyPowerSwitch", ["switchBinary", "electricMeter"])), "switch")

    def test_lock_by_root_or_sort(self):
        self.assertEqual(const.classify_device(dev("lock", ["gasLock"])), "lock")
        self.assertEqual(const.classify_device(dev("gasValve", ["switchBinary"])), "lock")
        self.assertEqual(const.classify_device(dev("switch", ["gasLock"])), "lock")

    def test_sensor_only_devices(self):
        self.assertEqual(const.classify_device(dev("meter", ["electricMeter", "waterMeter"])), "sensor")
        self.assertEqual(const.classify_device(dev("measurementSensors", ["co2", "airQuality2.5"])), "sensor")
        self.assertEqual(const.classify_device(dev("boiler", ["airTemperature"])), "climate")

    def test_unknown_is_safe(self):
        self.assertEqual(const.classify_device(dev("spaceship", ["warpCore"])), "unknown")
        self.assertEqual(const.classify_device({}), "unknown")
        self.assertEqual(const.classify_device(None), "unknown")

    def test_no_subdevice_on_switch_root_is_still_switch(self):
        self.assertEqual(const.classify_device({"rootDevice": "switch", "subDevice": []}), "switch")
        self.assertEqual(const.classify_device({"rootDevice": "light"}), "switch")


class SubdeviceHelpersTest(unittest.TestCase):
    def test_find_prefers_writable(self):
        d = {
            "subDevice": [
                {"subUuid": "ro", "sort": "thermostatSetpoint", "type": "read"},
                {"subUuid": "rw", "sort": "thermostatSetpoint", "type": "readWrite"},
            ]
        }
        self.assertEqual(const.find_subdevice(d, "thermostatSetpoint")["subUuid"], "rw")
        self.assertEqual(const.find_subdevice(d, "thermostatSetpoint", require_writable=True)["subUuid"], "rw")
        self.assertIsNone(const.find_subdevice(d, "nope"))

    def test_find_missing_type_counts_as_writable(self):
        d = {"subDevice": [{"subUuid": "x", "sort": "switchBinary"}]}
        self.assertTrue(const.is_writable(d["subDevice"][0]))
        self.assertEqual(const.find_subdevice(d, "switchBinary", require_writable=True)["subUuid"], "x")

    def test_require_writable_excludes_read_only(self):
        d = {"subDevice": [{"subUuid": "ro", "sort": "thermostatSetpoint", "type": "readOnly"}]}
        self.assertFalse(const.is_writable(d["subDevice"][0]))
        self.assertIsNone(const.find_subdevice(d, "thermostatSetpoint", require_writable=True))
        self.assertEqual(const.find_subdevice(d, "thermostatSetpoint")["subUuid"], "ro")

    def test_parse_number_with_precision(self):
        self.assertEqual(const.parse_number({"value": "235", "precision": "1"}), 23.5)
        self.assertEqual(const.parse_number({"value": "24"}), 24.0)
        self.assertEqual(const.parse_number({"value": "24", "precision": 0}), 24.0)
        self.assertIsNone(const.parse_number({"value": "on"}))
        self.assertIsNone(const.parse_number({"value": None}))
        self.assertIsNone(const.parse_number(None))
        self.assertEqual(const.parse_number({"value": "bad"}, default=-1), -1)
        self.assertIsNone(const.parse_number({"value": True}))


class VersionConstantsTest(unittest.TestCase):
    def test_app_version_header_format(self):
        # biz.ruvie.co.kr rejects the 3-part value with HTTP 412 (0113).
        self.assertEqual(const.APP_VERSION, "0.0.0.1")

    def test_const_version_matches_manifest(self):
        import json

        manifest = json.loads((PKG_DIR / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(const.VERSION, manifest["version"])
        self.assertEqual(const.VERSION, "0.1.3")


if __name__ == "__main__":
    unittest.main()
