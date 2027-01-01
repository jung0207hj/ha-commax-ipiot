"""Fan platform (ventilation system) for COMMAX IP Home IoT."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import CommaxApiError
from .const import (
    DOMAIN,
    SUB_FAN_MODE,
    SUB_FAN_SPEED,
    SUB_SWITCH_BINARY,
    classify_device,
    find_subdevice,
)
from .entity import CommaxEntity

_LOGGER = logging.getLogger(__name__)

DEFAULT_SPEEDS = ["low", "medium", "high"]
DEFAULT_PRESETS = ["auto", "bypass", "manual"]


def _options_from(subdevice: dict[str, Any] | None, default: list[str]) -> list[str]:
    """Read the allowed values from a subDevice when the API provides them."""
    if not isinstance(subdevice, dict):
        return []
    for key in ("subOption", "options", "option", "enum"):
        options = subdevice.get(key)
        if isinstance(options, list) and options:
            values = [str(opt).strip() for opt in options if str(opt).strip()]
            if values:
                return values
        if isinstance(options, str) and options.strip():
            values = [part.strip() for part in options.split(",") if part.strip()]
            if values:
                return values
    return list(default)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ventilation fan entities."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entities: list[CommaxFan] = []

    for root_uuid, device in coordinator.devices.items():
        if classify_device(device) != "fan":
            continue
        if (
            find_subdevice(device, SUB_SWITCH_BINARY) is None
            and find_subdevice(device, SUB_FAN_SPEED) is None
        ):
            _LOGGER.warning(
                "환기 기기에 switchBinary/fanSpeed 항목이 없어 건너뜁니다: "
                "nickname=%s rootDevice=%s",
                device.get("nickname"),
                device.get("rootDevice"),
            )
            continue
        entities.append(CommaxFan(coordinator, root_uuid, device))

    if entities:
        _LOGGER.info("환기시스템 %d개를 등록합니다.", len(entities))
    async_add_entities(entities)


class CommaxFan(CommaxEntity, FanEntity):
    """Commax ventilation system (fanSystem)."""

    _attr_name = None
    _attr_icon = "mdi:fan"

    def __init__(self, coordinator: Any, root_uuid: str, device: dict[str, Any]) -> None:
        super().__init__(coordinator, root_uuid, "fan")

        speed_sub = find_subdevice(device, SUB_FAN_SPEED)
        mode_sub = find_subdevice(device, SUB_FAN_MODE)
        self._speeds: list[str] = _options_from(speed_sub, DEFAULT_SPEEDS) if speed_sub else []
        self._presets: list[str] = _options_from(mode_sub, DEFAULT_PRESETS) if mode_sub else []

        features = FanEntityFeature(0)
        for flag_name in ("TURN_ON", "TURN_OFF"):
            flag = getattr(FanEntityFeature, flag_name, None)
            if flag is not None:
                features |= flag
        if speed_sub is not None and self._speeds:
            features |= FanEntityFeature.SET_SPEED
            self._attr_speed_count = len(self._speeds)
        if mode_sub is not None and self._presets:
            features |= FanEntityFeature.PRESET_MODE
            self._attr_preset_modes = self._presets
        self._attr_supported_features = features

    # -- state --------------------------------------------------------------

    @property
    def _is_on(self) -> bool | None:
        raw = self.subdevice_value(SUB_SWITCH_BINARY)
        if raw is not None:
            return str(raw).strip().lower() in {"on", "1", "true"}
        speed = self.subdevice_value(SUB_FAN_SPEED)
        if speed is None:
            return None
        return str(speed).strip().lower() not in {"off", "none", "0", ""}

    @property
    def is_on(self) -> bool | None:
        return self._is_on

    @property
    def percentage(self) -> int | None:
        if self._is_on is False:
            return 0
        if not self._speeds:
            return None
        speed = self.subdevice_value(SUB_FAN_SPEED)
        if speed is None:
            return None
        try:
            index = self._speeds.index(str(speed))
        except ValueError:
            return None
        return round((index + 1) * 100 / len(self._speeds))

    @property
    def preset_mode(self) -> str | None:
        if not self._presets:
            return None
        raw = self.subdevice_value(SUB_FAN_MODE)
        if raw is None:
            return None
        value = str(raw)
        return value if value in self._presets else None

    # -- commands -----------------------------------------------------------

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        if percentage is not None and percentage <= 0:
            await self.async_turn_off()
            return

        switch_sub = self.subdevice(SUB_SWITCH_BINARY, require_writable=True)
        if switch_sub is not None and not self._is_on:
            await self._send(SUB_SWITCH_BINARY, "on", switch_sub.get("subUuid"))

        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
        if percentage is not None:
            await self.async_set_percentage(percentage)

    async def async_turn_off(self, **kwargs: Any) -> None:
        sub = self.subdevice(SUB_SWITCH_BINARY, require_writable=True)
        if sub is not None:
            await self._send(SUB_SWITCH_BINARY, "off", sub.get("subUuid"))
            return
        # No power switch: fall back to asking the speed channel to turn off.
        speed_sub = self.subdevice(SUB_FAN_SPEED, require_writable=True)
        if speed_sub is not None:
            await self._send(SUB_FAN_SPEED, "off", speed_sub.get("subUuid"))
            return
        raise HomeAssistantError("환기시스템 전원 제어 항목을 찾지 못했습니다.")

    async def async_set_percentage(self, percentage: int) -> None:
        if percentage <= 0:
            await self.async_turn_off()
            return

        speed = self._percentage_to_speed(percentage)
        sub = self.subdevice(SUB_FAN_SPEED, require_writable=True)
        if sub is None or speed is None:
            raise HomeAssistantError("환기 풍량을 설정할 수 없습니다.")
        await self._send(SUB_FAN_SPEED, speed, sub.get("subUuid"))

        switch_sub = self.subdevice(SUB_SWITCH_BINARY, require_writable=True)
        if switch_sub is not None and self._is_on is not True:
            await self._send(SUB_SWITCH_BINARY, "on", switch_sub.get("subUuid"))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        if preset_mode not in self._presets:
            raise HomeAssistantError(f"지원하지 않는 환기 모드입니다: {preset_mode}")
        sub = self.subdevice(SUB_FAN_MODE, require_writable=True)
        if sub is None:
            raise HomeAssistantError("환기 모드를 설정할 수 없습니다.")
        await self._send(SUB_FAN_MODE, preset_mode, sub.get("subUuid"))

    # -- helpers ------------------------------------------------------------

    def _percentage_to_speed(self, percentage: int) -> str | None:
        if not self._speeds:
            return None
        pct = max(1, min(100, int(round(percentage))))
        display = [
            round((index + 1) * 100 / len(self._speeds))
            for index in range(len(self._speeds))
        ]
        best = min(range(len(self._speeds)), key=lambda i: abs(pct - display[i]))
        return self._speeds[best]

    async def _send(self, sort: str, value: str, sub_uuid: str | None) -> None:
        try:
            await self.coordinator.async_send_set(
                self._root_uuid, sort, value, sub_uuid=sub_uuid
            )
        except CommaxApiError as err:
            raise HomeAssistantError(f"명령을 보내지 못했습니다: {err}") from err
