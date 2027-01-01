"""Minimal in-memory Home Assistant stubs for the end-to-end smoke tests.

The integration imports a handful of Home Assistant (HA) modules when it is
loaded. Home Assistant is not installed in the test environment, so this module
registers tiny stand-ins for those modules in ``sys.modules``. With them the
whole integration (config entry setup, coordinator refresh, every entity
platform, entity commands, diagnostics and the config flow) can be executed for
real without a running Home Assistant or a network connection.

Only the behaviour the integration touches is modelled; this is not a general
Home Assistant emulator.
"""

from __future__ import annotations

import asyncio
import enum
import importlib
import json
import logging
import sys
import types
from pathlib import Path

REDACTED = "**REDACTED**"

PACKAGE = "custom_components.commax_ipiot"

_INSTALLED = False


# ---------------------------------------------------------------------------
# Errors / small helpers
# ---------------------------------------------------------------------------


class HomeAssistantError(Exception):
    """Mirror of homeassistant.exceptions.HomeAssistantError."""


class ConfigEntryNotReady(Exception):
    """Mirror of homeassistant.exceptions.ConfigEntryNotReady."""


class UpdateFailed(Exception):
    """Mirror of homeassistant.helpers.update_coordinator.UpdateFailed."""


def callback(func):
    """Mirror of homeassistant.core.callback (no-op decorator)."""
    return func


def DeviceInfo(**kwargs):  # noqa: N802 - HA exposes this as a TypedDict callable
    """DeviceInfo(...) -> plain dict, like HA's TypedDict constructor."""
    return dict(kwargs)


def async_redact_data(data, to_redact):
    """Recursively replace the values of the given keys with **REDACTED**."""
    if isinstance(data, dict):
        return {
            key: (
                REDACTED
                if key in to_redact
                else async_redact_data(value, to_redact)
            )
            for key, value in data.items()
        }
    if isinstance(data, list):
        return [async_redact_data(item, to_redact) for item in data]
    return data


# ---------------------------------------------------------------------------
# Enums / feature flags used by the platforms
# ---------------------------------------------------------------------------


class HVACMode(str, enum.Enum):
    OFF = "off"
    HEAT = "heat"
    COOL = "cool"
    AUTO = "auto"
    DRY = "dry"
    FAN_ONLY = "fan_only"
    HEAT_COOL = "heat_cool"


class ClimateEntityFeature(enum.IntFlag):
    TARGET_TEMPERATURE = enum.auto()
    TARGET_TEMPERATURE_RANGE = enum.auto()
    TARGET_HUMIDITY = enum.auto()
    FAN_MODE = enum.auto()
    PRESET_MODE = enum.auto()
    SWING_MODE = enum.auto()
    TURN_OFF = enum.auto()
    TURN_ON = enum.auto()
    AUX_HEAT = enum.auto()


class FanEntityFeature(enum.IntFlag):
    SET_SPEED = enum.auto()
    OSCILLATE = enum.auto()
    DIRECTION = enum.auto()
    PRESET_MODE = enum.auto()
    TURN_OFF = enum.auto()
    TURN_ON = enum.auto()


class UnitOfTemperature(str, enum.Enum):
    CELSIUS = "°C"
    FAHRENHEIT = "°F"
    KELVIN = "K"


class SensorDeviceClass(str, enum.Enum):
    POWER = "power"
    ENERGY = "energy"
    GAS = "gas"
    WATER = "water"
    PM10 = "pm10"
    PM25 = "pm25"
    CO2 = "co2"
    TEMPERATURE = "temperature"
    HUMIDITY = "humidity"


class SensorStateClass(str, enum.Enum):
    MEASUREMENT = "measurement"
    TOTAL = "total"
    TOTAL_INCREASING = "total_increasing"


# ---------------------------------------------------------------------------
# Entity hierarchy
# ---------------------------------------------------------------------------


class Entity:
    """Very small subset of homeassistant.helpers.entity.Entity."""

    _attr_name = None
    _attr_unique_id = None
    _attr_icon = None
    _attr_has_entity_name = False
    _attr_device_info = None
    _attr_extra_state_attributes = None
    _attr_supported_features = 0

    # Set per instance in __init__; class defaults let static checks see them.
    hass = None
    entity_id = None
    platform = None

    def __init__(self) -> None:
        self.hass = None
        self.entity_id = None
        self.platform = None
        self._on_remove = []

    @property
    def name(self):
        return self._attr_name

    @property
    def unique_id(self):
        return self._attr_unique_id

    @property
    def device_info(self):
        return self._attr_device_info

    @property
    def icon(self):
        return self._attr_icon

    @property
    def extra_state_attributes(self):
        return self._attr_extra_state_attributes

    @property
    def available(self) -> bool:
        return True

    def async_write_ha_state(self) -> None:
        return None

    def async_on_remove(self, func) -> None:
        self._on_remove.append(func)


class CoordinatorEntity(Entity):
    """Mirror of homeassistant.helpers.update_coordinator.CoordinatorEntity."""

    coordinator = None

    def __init__(self, coordinator) -> None:
        super().__init__()
        self.coordinator = coordinator

    @property
    def available(self) -> bool:
        return bool(self.coordinator.last_update_success)

    @property
    def should_poll(self) -> bool:
        return False


class ClimateEntity(Entity):
    """Subset of homeassistant.components.climate.ClimateEntity."""

    _attr_temperature_unit = None
    _attr_hvac_modes = []
    _attr_min_temp = None
    _attr_max_temp = None
    _attr_target_temperature_step = None
    _enable_turn_on_off_backwards_compatibility = True

    _attr_supported_features = ClimateEntityFeature(0)

    @property
    def supported_features(self):
        return self._attr_supported_features


class SwitchEntity(Entity):
    """Subset of homeassistant.components.switch.SwitchEntity."""


class FanEntity(Entity):
    """Subset of homeassistant.components.fan.FanEntity."""

    _attr_speed_count = None
    _attr_preset_modes = None

    _attr_supported_features = FanEntityFeature(0)

    @property
    def supported_features(self):
        return self._attr_supported_features

    @property
    def speed_count(self):
        return self._attr_speed_count

    @property
    def preset_modes(self):
        return self._attr_preset_modes


class SensorEntity(Entity):
    """Subset of homeassistant.components.sensor.SensorEntity."""

    _attr_device_class = None
    _attr_state_class = None
    _attr_native_unit_of_measurement = None

    @property
    def device_class(self):
        return self._attr_device_class

    @property
    def state_class(self):
        return self._attr_state_class

    @property
    def native_unit_of_measurement(self):
        return self._attr_native_unit_of_measurement


# ---------------------------------------------------------------------------
# Coordinator
# ---------------------------------------------------------------------------


class DataUpdateCoordinator:
    """Mirror of homeassistant.helpers.update_coordinator.DataUpdateCoordinator."""

    hass = None
    logger = None
    name = None
    config_entry = None
    update_interval = None
    data = None
    last_update_success = True

    def __init__(
        self,
        hass,
        logger,
        *,
        name,
        update_interval=None,
        config_entry=None,
        **kwargs,
    ) -> None:
        self.hass = hass
        self.logger = logger
        self.name = name
        self.config_entry = config_entry
        self.update_interval = update_interval
        self.data = None
        self.last_update_success = True
        self._listeners = []

    def async_add_listener(self, update_callback, context=None):
        self._listeners.append(update_callback)

        def remove_listener():
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return remove_listener

    def async_update_listeners(self) -> None:
        for update_callback in list(self._listeners):
            update_callback()

    async def _async_update_data(self):
        raise NotImplementedError

    async def _async_refresh(self):
        try:
            self.data = await self._async_update_data()
        except UpdateFailed as err:
            self.last_update_success = False
            # HA's first refresh turns UpdateFailed into ConfigEntryNotReady.
            raise ConfigEntryNotReady(str(err)) from err
        self.last_update_success = True
        self.async_update_listeners()
        return None

    async def async_config_entry_first_refresh(self) -> None:
        await self._async_refresh()

    async def async_refresh(self) -> None:
        await self._async_refresh()

    async def async_request_refresh(self) -> None:
        await self._async_refresh()


# ---------------------------------------------------------------------------
# Config entries / config flow
# ---------------------------------------------------------------------------


class EntryState(enum.Enum):
    NOT_LOADED = "not_loaded"
    SETUP_IN_PROGRESS = "setup_in_progress"
    LOADED = "loaded"
    SETUP_ERROR = "setup_error"
    SETUP_RETRY = "setup_retry"
    FAILED_UNLOAD = "failed_unload"


class ConfigEntry:
    """Subset of homeassistant.config_entries.ConfigEntry."""

    def __init__(
        self,
        entry_id: str = "entry-test",
        data: dict | None = None,
        options: dict | None = None,
        title: str = "COMMAX IPHomeIoT (test-user)",
        state: EntryState = EntryState.LOADED,
    ) -> None:
        self.entry_id = entry_id
        self.data = dict(data or {})
        self.options = dict(options or {})
        self.title = title
        self.state = state
        self._update_listeners = []
        self._on_unload = []

    def add_update_listener(self, listener):
        self._update_listeners.append(listener)
        return listener

    def async_on_unload(self, func) -> None:
        self._on_unload.append(func)

    def fire_unload(self) -> None:
        for func in list(self._on_unload):
            func()
        self._on_unload.clear()


class ConfigFlow:
    """Subset of homeassistant.config_entries.ConfigFlow."""

    VERSION = 1
    hass = None


    def __init_subclass__(cls, domain=None, **kwargs):
        super().__init_subclass__(**kwargs)
        cls.domain = domain

    def __init__(self) -> None:
        self.hass = None
        self.context = {}
        self.unique_id = None

    async def async_set_unique_id(self, unique_id, raise_on_progress: bool = True):
        self.unique_id = unique_id

    def _abort_if_unique_id_configured(self, updates=None) -> None:
        return None

    def async_create_entry(self, *, title, data, options=None):
        return {
            "type": "create_entry",
            "title": title,
            "data": data,
            "options": options,
        }

    def async_show_form(
        self,
        *,
        step_id,
        data_schema=None,
        errors=None,
        description_placeholders=None,
    ):
        return {
            "type": "form",
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders,
        }


class OptionsFlow:
    """Subset of homeassistant.config_entries.OptionsFlow."""

    hass = None
    config_entry = None


    def __init__(self) -> None:
        self.hass = None
        self.config_entry = None

    def async_create_entry(self, *, title, data, options=None):
        return {
            "type": "create_entry",
            "title": title,
            "data": data,
            "options": options,
        }

    def async_show_form(
        self,
        *,
        step_id,
        data_schema=None,
        errors=None,
        description_placeholders=None,
    ):
        return {
            "type": "form",
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders,
        }


ConfigFlowResult = dict


# ---------------------------------------------------------------------------
# HomeAssistant core stub
# ---------------------------------------------------------------------------


class ConfigEntriesManager:
    """Forward platform setups to the integration's platform modules."""

    def __init__(self, hass) -> None:
        self.hass = hass
        self.platform_entities: dict[str, list] = {}
        self.forwarded: list[str] = []
        self.unloaded: list[list[str]] = []
        self.reloaded: list[str] = []

    async def async_forward_entry_setups(self, entry, platforms):
        for platform in platforms:
            module = importlib.import_module(f"{PACKAGE}.{platform}")
            added = self.platform_entities.setdefault(platform, [])

            def add_entities(entities, _added=added):
                for entity in entities:
                    entity.hass = self.hass
                    entity.platform = platform
                    _added.append(entity)

            await module.async_setup_entry(self.hass, entry, add_entities)
            self.forwarded.append(platform)

    async def async_unload_platforms(self, entry, platforms):
        self.unloaded.append(list(platforms))
        return True

    async def async_reload(self, entry_id):
        self.reloaded.append(entry_id)
        return True

    async def async_forward_entry_unload(self, entry, platform):
        return True


class HomeAssistant:
    """Tiny subset of the HomeAssistant core object."""

    def __init__(self) -> None:
        self.data: dict = {}
        self.config_entries = ConfigEntriesManager(self)
        self.clientsession = None
        self.scheduled: list[tuple[float, object]] = []


def async_get_clientsession(hass, verify_ssl: bool = True):
    if hass.clientsession is None:
        raise AssertionError("test must attach a fake aiohttp session to hass")
    return hass.clientsession


def async_call_later(hass, delay, action):
    hass.scheduled.append((delay, action))

    def cancel():
        return None

    return cancel


# ---------------------------------------------------------------------------
# Fake aiohttp-like session used by CommaxRuvieApi
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status: int, body):
        self.status = status
        self._body = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)

    async def text(self) -> str:
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False


class FakeSession:
    """Records every request and plays back queued (status, body) responses."""

    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls: list[dict] = []

    def queue(self, *responses) -> None:
        self.responses.extend(responses)

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, "kwargs": kwargs})
        if not self.responses:
            raise AssertionError(f"unexpected request without queued response: {method} {url}")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        status, body = response
        return FakeResponse(status, body)


# ---------------------------------------------------------------------------
# Sample responses for the Ruvie cloud API
# ---------------------------------------------------------------------------


def auth_response(token: str = "tok-test-1"):
    return (
        200,
        {
            "access_token": token,
            "user": {"resourceNo": "res-test"},
            "server": {"iot": {"ip": "api.ruvie.co.kr", "port": 4100}},
        },
    )


def gateways_response(gateway_no: str = "gw-test-1"):
    return (200, {"gateways": [{"gatewayNo": gateway_no}]})


def sub(sub_uuid, sort, value, type_="readWrite", **extra):
    item = {
        "subUuid": sub_uuid,
        "sort": sort,
        "value": value,
        "type": type_,
    }
    item.update(extra)
    return item


def sample_devices() -> list[dict]:
    """One visible device of every kind the integration supports, plus noise."""
    return [
        # boiler / thermostat -> climate (its airTemperature becomes current_temperature)
        {
            "rootUuid": "uuid-boiler",
            "rootDevice": "thermostat",
            "nickname": "보일러",
            "visible": "true",
            "subDevice": [
                sub("sub-boiler-mode", "thermostatMode", "heat"),
                sub("sub-boiler-setpoint", "thermostatSetpoint", "24"),
                sub("sub-boiler-air", "airTemperature", "235", "readOnly", precision="1"),
                sub("sub-boiler-current", "currentTemperature", "23", "readOnly"),
            ],
        },
        # light / switch -> switch
        {
            "rootUuid": "uuid-light",
            "rootDevice": "switch",
            "nickname": "거실등",
            "visible": "true",
            "subDevice": [sub("sub-light-power", "switchBinary", "off")],
        },
        # gas valve -> lock (lock-only safety switch)
        {
            "rootUuid": "uuid-gas",
            "rootDevice": "lock",
            "nickname": "가스밸브",
            "visible": "true",
            "subDevice": [sub("sub-gas-lock", "gasLock", "lock")],
        },
        # ventilation -> fan
        {
            "rootUuid": "uuid-fan",
            "rootDevice": "fanSystem",
            "nickname": "환기시스템",
            "visible": "true",
            "subDevice": [
                sub("sub-fan-power", "switchBinary", "on"),
                sub(
                    "sub-fan-speed",
                    "fanSpeed",
                    "low",
                    subOption=["low", "medium", "high"],
                ),
                sub(
                    "sub-fan-mode",
                    "modeBinary",
                    "auto",
                    subOption=["auto", "bypass", "manual"],
                ),
            ],
        },
        # meter -> sensors only
        {
            "rootUuid": "uuid-meter",
            "rootDevice": "meter",
            "nickname": "검침기",
            "visible": "true",
            "subDevice": [
                sub("sub-meter-power", "electricMeter", "1234.5", "readOnly"),
                sub("sub-meter-gas", "gasMeter", "12.3", "readOnly"),
            ],
        },
        # environment sensor -> sensors only
        {
            "rootUuid": "uuid-env",
            "rootDevice": "measurementSensors",
            "nickname": "환경센서",
            "visible": "true",
            "subDevice": [
                sub("sub-env-co2", "co2", "650", "readOnly"),
                sub("sub-env-humidity", "humidity", "45", "readOnly"),
                sub("sub-env-pm25", "airQuality2.5", "12", "readOnly"),
            ],
        },
        # hidden device: filtered out by api.filter_visible_devices
        {
            "rootUuid": "uuid-hidden",
            "rootDevice": "switch",
            "nickname": "숨김기기",
            "visible": "false",
            "subDevice": [sub("sub-hidden", "switchBinary", "off")],
        },
        # unknown device: classified "unknown" and skipped without crashing
        {
            "rootUuid": "uuid-unknown",
            "rootDevice": "spaceship",
            "nickname": "미지의 기기",
            "visible": "true",
            "subDevice": [sub("sub-unknown", "warpCore", "1")],
        },
    ]


def devices_response(devices=None, gateway_no: str = "gw-test-1"):
    return (
        200,
        {
            "gateway": {
                "gatewayNo": gateway_no,
                "devices": {"object": sample_devices() if devices is None else devices},
            }
        },
    )


def command_ok_response():
    return (200, {"result": "ok"})


# ---------------------------------------------------------------------------
# Installation
# ---------------------------------------------------------------------------


def _module(name: str) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__path__ = []  # let submodules resolve as packages
    sys.modules[name] = mod
    parent_name, _, child = name.rpartition(".")
    if parent_name and parent_name in sys.modules:
        setattr(sys.modules[parent_name], child, mod)
    return mod


def install() -> None:
    """Register all stub modules in sys.modules (idempotent)."""
    global _INSTALLED
    if _INSTALLED:
        return

    ha = _module("homeassistant")
    ha.__version__ = "2025.1.0"

    core = _module("homeassistant.core")
    core.HomeAssistant = HomeAssistant
    core.callback = callback

    config_entries = _module("homeassistant.config_entries")
    config_entries.ConfigEntry = ConfigEntry
    config_entries.ConfigFlow = ConfigFlow
    config_entries.ConfigFlowResult = ConfigFlowResult
    config_entries.OptionsFlow = OptionsFlow
    config_entries.ConfigEntryState = EntryState

    const = _module("homeassistant.const")
    const.ATTR_TEMPERATURE = "temperature"
    const.UnitOfTemperature = UnitOfTemperature

    exceptions = _module("homeassistant.exceptions")
    exceptions.HomeAssistantError = HomeAssistantError
    exceptions.ConfigEntryNotReady = ConfigEntryNotReady

    helpers = _module("homeassistant.helpers")
    helpers.__path__ = []

    aiohttp_client = _module("homeassistant.helpers.aiohttp_client")
    aiohttp_client.async_get_clientsession = async_get_clientsession

    event = _module("homeassistant.helpers.event")
    event.async_call_later = async_call_later

    entity = _module("homeassistant.helpers.entity")
    entity.DeviceInfo = DeviceInfo
    entity.Entity = Entity

    entity_platform = _module("homeassistant.helpers.entity_platform")
    entity_platform.AddEntitiesCallback = object

    update_coordinator = _module("homeassistant.helpers.update_coordinator")
    update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
    update_coordinator.CoordinatorEntity = CoordinatorEntity
    update_coordinator.UpdateFailed = UpdateFailed

    components = _module("homeassistant.components")
    components.__path__ = []

    climate = _module("homeassistant.components.climate")
    climate.ClimateEntity = ClimateEntity
    climate.ClimateEntityFeature = ClimateEntityFeature
    climate.HVACMode = HVACMode

    switch = _module("homeassistant.components.switch")
    switch.SwitchEntity = SwitchEntity

    fan = _module("homeassistant.components.fan")
    fan.FanEntity = FanEntity
    fan.FanEntityFeature = FanEntityFeature

    sensor = _module("homeassistant.components.sensor")
    sensor.SensorEntity = SensorEntity
    sensor.SensorDeviceClass = SensorDeviceClass
    sensor.SensorStateClass = SensorStateClass

    diagnostics = _module("homeassistant.components.diagnostics")
    diagnostics.async_redact_data = async_redact_data

    # voluptuous is only imported by config_flow.py for schema construction.
    vol = _module("voluptuous")

    class _VoluptuousMarker:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs

    vol.Schema = _VoluptuousMarker
    vol.Required = _VoluptuousMarker
    vol.Optional = _VoluptuousMarker
    vol.All = _VoluptuousMarker
    vol.Coerce = _VoluptuousMarker
    vol.Range = _VoluptuousMarker

    # The package logs warnings for unknown devices; keep test output quiet.
    logging.getLogger(PACKAGE).addHandler(logging.NullHandler())

    _INSTALLED = True


def import_integration():
    """Install the stubs and import the integration package."""
    install()
    build_dir = str(Path(__file__).resolve().parents[1])
    if build_dir not in sys.path:
        sys.path.insert(0, build_dir)
    return importlib.import_module(PACKAGE)
