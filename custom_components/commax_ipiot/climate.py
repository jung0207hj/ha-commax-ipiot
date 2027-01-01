"""Climate platform (boiler / thermostat) for COMMAX IP Home IoT."""

from __future__ import annotations

import logging
import math
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import CommaxApiError
from .const import (
    DOMAIN,
    SUB_AIR_TEMPERATURE,
    SUB_CURRENT_TEMPERATURE,
    SUB_THERMOSTAT_MODE,
    SUB_THERMOSTAT_SETPOINT,
    classify_device,
    find_subdevice,
    is_writable,
    parse_number,
)
from .entity import CommaxEntity

_LOGGER = logging.getLogger(__name__)

MIN_TEMP = 5.0
MAX_TEMP = 40.0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up boiler / thermostat climate entities."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entities: list[CommaxClimate] = []

    for root_uuid, device in coordinator.devices.items():
        if classify_device(device) != "climate":
            continue
        mode_sub = find_subdevice(device, SUB_THERMOSTAT_MODE)
        setpoint_sub = find_subdevice(device, SUB_THERMOSTAT_SETPOINT)
        if mode_sub is None and setpoint_sub is None:
            _LOGGER.warning(
                "보일러 기기에 thermostatMode/thermostatSetpoint가 없어 건너뜁니다: "
                "nickname=%s rootDevice=%s",
                device.get("nickname"),
                device.get("rootDevice"),
            )
            continue
        entities.append(CommaxClimate(coordinator, root_uuid, device))

    if entities:
        _LOGGER.info("보일러/온도조절기 %d개를 등록합니다.", len(entities))
    async_add_entities(entities)


class CommaxClimate(CommaxEntity, ClimateEntity):
    """Commax boiler / thermostat."""

    _attr_name = None
    _attr_icon = "mdi:radiator"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_min_temp = MIN_TEMP
    _attr_max_temp = MAX_TEMP
    # The wallpad boiler only accepts integer degrees (5–40 °C).
    _attr_target_temperature_step = 1.0
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, coordinator: Any, root_uuid: str, device: dict[str, Any]) -> None:
        super().__init__(coordinator, root_uuid, "climate")

        features = ClimateEntityFeature(0)
        setpoint_sub = find_subdevice(device, SUB_THERMOSTAT_SETPOINT)
        if setpoint_sub is not None:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE
        if find_subdevice(device, SUB_THERMOSTAT_MODE) is not None:
            for flag_name in ("TURN_ON", "TURN_OFF"):
                flag = getattr(ClimateEntityFeature, flag_name, None)
                if flag is not None:
                    features |= flag
        self._attr_supported_features = features

    # -- state --------------------------------------------------------------

    @property
    def current_temperature(self) -> float | None:
        value = self.subdevice_number(SUB_AIR_TEMPERATURE)
        if value is None:
            value = parse_number(self.subdevice(SUB_CURRENT_TEMPERATURE))
        return value

    @property
    def target_temperature(self) -> float | None:
        return self.subdevice_number(SUB_THERMOSTAT_SETPOINT)

    @property
    def hvac_mode(self) -> HVACMode:
        raw = self.subdevice_value(SUB_THERMOSTAT_MODE)
        if raw is None:
            return HVACMode.OFF
        if str(raw).strip().lower() in {"heat", "on", "1", "true"}:
            return HVACMode.HEAT
        return HVACMode.OFF

    # -- commands -----------------------------------------------------------

    async def async_set_temperature(self, **kwargs: Any) -> None:
        temperature = kwargs.get(ATTR_TEMPERATURE)
        requested_mode = kwargs.get("hvac_mode")

        if temperature is not None:
            try:
                target = float(temperature)
            except (TypeError, ValueError) as err:
                raise HomeAssistantError("온도 값이 올바르지 않습니다.") from err
            target = max(MIN_TEMP, min(MAX_TEMP, target))
            value = str(int(math.floor(target + 0.5)))
            await self._send(SUB_THERMOSTAT_SETPOINT, value)

        if requested_mode is not None:
            await self.async_set_hvac_mode(requested_mode)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.HEAT:
            mode_value = "heat"
        elif hvac_mode == HVACMode.OFF:
            mode_value = "off"
        else:
            raise HomeAssistantError(f"지원하지 않는 보일러 모드입니다: {hvac_mode}")
        await self._send(SUB_THERMOSTAT_MODE, mode_value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def _send(self, sort: str, value: str) -> None:
        sub = self.subdevice(sort, require_writable=True)
        if sub is None:
            writable_any = self.subdevice(sort)
            if writable_any is not None and not is_writable(writable_any):
                raise HomeAssistantError(
                    f"'{sort}' 항목이 읽기 전용이라 제어할 수 없습니다."
                )
            raise HomeAssistantError(f"기기에서 '{sort}' 제어 항목을 찾지 못했습니다.")

        try:
            await self.coordinator.async_send_set(
                self._root_uuid, sort, value, sub_uuid=sub.get("subUuid")
            )
        except CommaxApiError as err:
            raise HomeAssistantError(f"명령을 보내지 못했습니다: {err}") from err
