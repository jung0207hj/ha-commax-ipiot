"""Switch platform for COMMAX IP Home IoT.

* Lights / general switches / standby-power outlets -> switchBinary on/off.
* Gas valve ("lock" rootDevice or gasLock/gasValve sort) -> safety switch that
  can only LOCK (turn_off sends "lock"); unlocking is refused on purpose.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import CommaxApiError
from .const import (
    DOMAIN,
    LIGHT_ROOT_DEVICES,
    SUB_GAS_LOCK,
    SUB_GAS_VALVE,
    SUB_SWITCH_BINARY,
    classify_device,
    find_subdevice,
)
from .entity import CommaxEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up switch entities."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entities: list[SwitchEntity] = []

    for root_uuid, device in coordinator.devices.items():
        kind = classify_device(device)

        if kind == "switch":
            if find_subdevice(device, SUB_SWITCH_BINARY) is None:
                _LOGGER.warning(
                    "스위치 기기에 switchBinary 항목이 없어 건너뜁니다: "
                    "nickname=%s rootDevice=%s subDevice=%s",
                    device.get("nickname"),
                    device.get("rootDevice"),
                    [
                        sub.get("sort")
                        for sub in (device.get("subDevice") or [])
                        if isinstance(sub, dict)
                    ],
                )
                continue
            entities.append(CommaxSwitch(coordinator, root_uuid, device))

        elif kind == "lock":
            if find_subdevice(device, SUB_GAS_LOCK) is not None:
                lock_sort = SUB_GAS_LOCK
            elif find_subdevice(device, SUB_GAS_VALVE) is not None:
                lock_sort = SUB_GAS_VALVE
            else:
                _LOGGER.warning(
                    "가스 잠금 기기에 gasLock/gasValve 항목이 없어 건너뜁니다: "
                    "nickname=%s subDevice=%s",
                    device.get("nickname"),
                    [
                        sub.get("sort")
                        for sub in (device.get("subDevice") or [])
                        if isinstance(sub, dict)
                    ],
                )
                continue
            entities.append(CommaxGasLockSwitch(coordinator, root_uuid, device, lock_sort))

    if entities:
        _LOGGER.info("스위치 %d개를 등록합니다.", len(entities))
    async_add_entities(entities)


class CommaxSwitch(CommaxEntity, SwitchEntity):
    """Generic on/off switch (light, outlet, standby power...)."""

    _attr_name = None

    def __init__(self, coordinator: Any, root_uuid: str, device: dict[str, Any]) -> None:
        super().__init__(coordinator, root_uuid, "switch")
        root = str(device.get("rootDevice") or "").strip().lower()
        if root in LIGHT_ROOT_DEVICES:
            self._attr_icon = "mdi:lightbulb"
        elif root == "standbypowerswitch":
            self._attr_icon = "mdi:power-plug"
        else:
            self._attr_icon = "mdi:lightbulb-group"

    @property
    def is_on(self) -> bool | None:
        raw = self.subdevice_value(SUB_SWITCH_BINARY)
        if raw is None:
            return None
        return str(raw).strip().lower() in {"on", "1", "true"}

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._send("on")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._send("off")

    async def _send(self, value: str) -> None:
        sub = self.subdevice(SUB_SWITCH_BINARY, require_writable=True)
        if sub is None:
            raise HomeAssistantError(
                "이 스위치는 제어(쓰기)를 지원하지 않습니다. subDevice type을 확인해 주세요."
            )
        try:
            await self.coordinator.async_send_set(
                self._root_uuid, SUB_SWITCH_BINARY, value, sub_uuid=sub.get("subUuid")
            )
        except CommaxApiError as err:
            raise HomeAssistantError(f"명령을 보내지 못했습니다: {err}") from err


class CommaxGasLockSwitch(CommaxEntity, SwitchEntity):
    """Gas valve switch: ON means open, OFF sends "lock".

    For safety, turning it ON (unlocking the valve remotely) is not supported.
    """

    _attr_name = None
    _attr_icon = "mdi:valve"

    _LOCKED_VALUES = {"lock", "locked", "close", "closed", "off", "0", "false"}

    def __init__(
        self,
        coordinator: Any,
        root_uuid: str,
        device: dict[str, Any],
        lock_sort: str,
    ) -> None:
        super().__init__(coordinator, root_uuid, "gas_lock")
        self._lock_sort = lock_sort
        self._attr_extra_state_attributes = {"lock_only": True}

    @property
    def is_on(self) -> bool | None:
        raw = self.subdevice_value(self._lock_sort)
        if raw is None:
            return None
        return str(raw).strip().lower() not in self._LOCKED_VALUES

    async def async_turn_off(self, **kwargs: Any) -> None:
        sub = self.subdevice(self._lock_sort, require_writable=True)
        if sub is None:
            raise HomeAssistantError("가스밸브 잠금 제어 항목을 찾지 못했습니다.")
        try:
            await self.coordinator.async_send_set(
                self._root_uuid, self._lock_sort, "lock", sub_uuid=sub.get("subUuid")
            )
        except CommaxApiError as err:
            raise HomeAssistantError(f"가스밸브 잠금 명령을 보내지 못했습니다: {err}") from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        raise HomeAssistantError(
            "안전상 가스밸브 열기(해제)는 이 통합에서 지원하지 않습니다. "
            "월패드나 IPHomeIoT 앱에서 직접 열어 주세요."
        )
