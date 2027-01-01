"""Constants and pure helpers for the COMMAX IP Home IoT (Ruvie) integration.

This module deliberately has no Home Assistant imports so the device
classification and value parsing helpers can be unit-tested on their own.
"""

from __future__ import annotations

from typing import Any

DOMAIN = "commax_ipiot"
NAME = "COMMAX IP Home IoT (Ruvie)"
VERSION = "0.1.3"

# Config entry data / options keys
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_UPDATE_INTERVAL = "update_interval"
CONF_API_BASE = "api_base"
CONF_DEVICE_UUID = "device_uuid"

DEFAULT_UPDATE_INTERVAL = 30
MIN_UPDATE_INTERVAL = 10
MAX_UPDATE_INTERVAL = 600

# Ruvie cloud endpoints used by the IPHomeIoT 3.x app (com.commax.ipiot).
# Reference: jaebong-human/commax-mcp src/providers/cloud.ts
DEFAULT_AUTH_URL = "https://biz.ruvie.co.kr:4000/oauth/authorize"
DEFAULT_API_BASE = "https://api.ruvie.co.kr:4100"
CLIENT_ID = "APP-AND-com.commax.ipiot"
CLIENT_SECRET = "uqPDprbr0tt1SzegBIhE-a"
# cmx-app-version header value expected by biz.ruvie.co.kr (4-part format).
APP_VERSION = "0.0.0.1"
DEVICE_OS = "AND"

PLATFORMS = ["climate", "switch", "fan", "sensor"]

# rootDevice values seen across the two Commax cloud generations.
# Older Ruvie API uses switch/thermostat/lock/meter; the newer gauth-v2 API
# uses light/boiler/standbyPowerSwitch/fanSystem. Both are handled.
CLIMATE_ROOT_DEVICES = {"boiler", "thermostat"}
FAN_ROOT_DEVICES = {"fansystem", "fan", "ventilation"}
LOCK_ROOT_DEVICES = {"lock", "gasvalve", "gaslock"}
LIGHT_ROOT_DEVICES = {"light"}
SWITCH_ROOT_DEVICES = {"switch", "standbypowerswitch", "outlet"}
SENSOR_ONLY_ROOT_DEVICES = {"meter", "measurementsensors"}

# subDevice "sort" values
SUB_SWITCH_BINARY = "switchBinary"
SUB_THERMOSTAT_MODE = "thermostatMode"
SUB_THERMOSTAT_SETPOINT = "thermostatSetpoint"
SUB_AIR_TEMPERATURE = "airTemperature"
SUB_CURRENT_TEMPERATURE = "currentTemperature"
SUB_FAN_SPEED = "fanSpeed"
SUB_FAN_MODE = "modeBinary"
SUB_GAS_LOCK = "gasLock"
SUB_GAS_VALVE = "gasValve"

# Read-only numeric sensor definitions. "device_class" / "state_class" hold the
# upper-case member names of SensorDeviceClass / SensorStateClass in HA.
SENSOR_MAPPING: dict[str, dict[str, Any]] = {
    "electricMeter": {
        "key": "electric_meter",
        "label": "전력",
        "device_class": "power",
        "unit": "W",
        "state_class": "measurement",
        "icon": "mdi:flash",
    },
    "gasMeter": {
        "key": "gas_meter",
        "label": "가스",
        "device_class": "gas",
        "unit": "m³",
        "state_class": "total_increasing",
        "icon": "mdi:fire",
    },
    "waterMeter": {
        "key": "water_meter",
        "label": "수도",
        "device_class": "water",
        "unit": "m³",
        "state_class": "total_increasing",
        "icon": "mdi:water",
    },
    "warmMeter": {
        "key": "warm_meter",
        "label": "온수",
        "device_class": "water",
        "unit": "m³",
        "state_class": "total_increasing",
        "icon": "mdi:water-boiler",
    },
    "heatMeter": {
        "key": "heat_meter",
        "label": "난방열량",
        "device_class": "power",
        "unit": "kW",
        "state_class": "measurement",
        "icon": "mdi:radiator",
    },
    "airQuality10": {
        "key": "pm10",
        "label": "미세먼지 PM10",
        "device_class": "pm10",
        "unit": "µg/m³",
        "state_class": "measurement",
        "icon": "mdi:blur",
    },
    "airQuality2.5": {
        "key": "pm25",
        "label": "초미세먼지 PM2.5",
        "device_class": "pm25",
        "unit": "µg/m³",
        "state_class": "measurement",
        "icon": "mdi:blur",
    },
    "co2": {
        "key": "co2",
        "label": "이산화탄소",
        "device_class": "co2",
        "unit": "ppm",
        "state_class": "measurement",
        "icon": "mdi:molecule-co2",
    },
    "airTemperature": {
        "key": "air_temperature",
        "label": "실내온도",
        "device_class": "temperature",
        "unit": "°C",
        "state_class": "measurement",
        "icon": "mdi:thermometer",
    },
    "humidity": {
        "key": "humidity",
        "label": "습도",
        "device_class": "humidity",
        "unit": "%",
        "state_class": "measurement",
        "icon": "mdi:water-percent",
    },
}

KNOWN_SUBDEVICE_SORTS: set[str] = {
    SUB_SWITCH_BINARY,
    SUB_THERMOSTAT_MODE,
    SUB_THERMOSTAT_SETPOINT,
    SUB_AIR_TEMPERATURE,
    SUB_CURRENT_TEMPERATURE,
    SUB_FAN_SPEED,
    SUB_FAN_MODE,
    SUB_GAS_LOCK,
    SUB_GAS_VALVE,
    *SENSOR_MAPPING.keys(),
}


def is_writable(subdevice: dict[str, Any] | None) -> bool:
    """Return True when a subDevice accepts write commands."""
    if not isinstance(subdevice, dict):
        return False
    raw_type = subdevice.get("type")
    if raw_type is None or str(raw_type).strip() == "":
        # The API omits "type" on some devices; treat as writable like cloud.ts does.
        return True
    return str(raw_type).strip().lower() in {"readwrite", "write", "rw", "writeread"}


def find_subdevice(
    device: dict[str, Any] | None,
    sort: str,
    *,
    require_writable: bool = False,
) -> dict[str, Any] | None:
    """Find a subDevice by its "sort" name.

    Prefers the writable entry when the same sort appears more than once.
    """
    if not isinstance(device, dict):
        return None
    matches: list[dict[str, Any]] = []
    for sub in device.get("subDevice") or []:
        if isinstance(sub, dict) and sub.get("sort") == sort:
            matches.append(sub)
    if require_writable:
        matches = [sub for sub in matches if is_writable(sub)]
    if not matches:
        return None
    for sub in matches:
        if is_writable(sub):
            return sub
    return matches[0]


def parse_number(
    subdevice: dict[str, Any] | None,
    default: float | None = None,
) -> float | None:
    """Parse a subDevice value into a float, honouring the "precision" field.

    Commax reports scaled integers for some sensors (e.g. value 235 with
    precision 1 means 23.5), which is how the newer integration handles it too.
    """
    if not isinstance(subdevice, dict):
        return default
    raw = subdevice.get("value")
    if raw is None or isinstance(raw, bool):
        return default
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    try:
        precision = int(str(subdevice.get("precision") or 0))
    except (TypeError, ValueError):
        precision = 0
    if precision > 0:
        value = value / (10**precision)
    return value


def classify_device(device: dict[str, Any] | None) -> str:
    """Classify a raw Commax device into one HA platform.

    Returns one of: "climate", "fan", "lock", "switch", "sensor", "unknown".
    Never raises on unexpected shapes; unknown devices are skipped safely.
    """
    if not isinstance(device, dict):
        return "unknown"

    root = str(device.get("rootDevice") or "").strip().lower()
    sorts = {
        str(sub.get("sort"))
        for sub in (device.get("subDevice") or [])
        if isinstance(sub, dict) and sub.get("sort")
    }

    if root in CLIMATE_ROOT_DEVICES or {
        SUB_THERMOSTAT_MODE,
        SUB_THERMOSTAT_SETPOINT,
    } & sorts:
        return "climate"

    if root in FAN_ROOT_DEVICES or SUB_FAN_SPEED in sorts:
        return "fan"

    if root in LOCK_ROOT_DEVICES or {SUB_GAS_LOCK, SUB_GAS_VALVE} & sorts:
        return "lock"

    if SUB_SWITCH_BINARY in sorts and root not in SENSOR_ONLY_ROOT_DEVICES:
        return "switch"

    if sorts & set(SENSOR_MAPPING):
        return "sensor"

    if root in LIGHT_ROOT_DEVICES or root in SWITCH_ROOT_DEVICES:
        # A switch-like device without switchBinary: switch.py will skip it
        # with a warning instead of crashing.
        return "switch"

    return "unknown"
