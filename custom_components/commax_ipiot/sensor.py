"""Sensor platform for COMMAX IP Home IoT (meters, air quality, temperature)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    SENSOR_MAPPING,
    SUB_AIR_TEMPERATURE,
    classify_device,
    find_subdevice,
    parse_number,
)
from .entity import CommaxEntity

_LOGGER = logging.getLogger(__name__)


def _enum_member(enum_cls: Any, name: Any) -> Any:
    if not name:
        return None
    return getattr(enum_cls, str(name).upper(), None)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up read-only numeric sensors from every subDevice sort we know."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entities: list[CommaxSensor] = []

    for root_uuid, device in coordinator.devices.items():
        kind = classify_device(device)

        # The boiler's airTemperature is already exposed as the climate entity's
        # current_temperature; avoid creating a duplicate sensor for it.
        consumed_uuids: set[str] = set()
        if kind == "climate":
            air_sub = find_subdevice(device, SUB_AIR_TEMPERATURE)
            if air_sub is not None and air_sub.get("subUuid"):
                consumed_uuids.add(str(air_sub.get("subUuid")))

        for index, sub in enumerate(device.get("subDevice") or []):
            if not isinstance(sub, dict):
                continue
            sort = str(sub.get("sort") or "")
            info = SENSOR_MAPPING.get(sort)
            if info is None:
                continue
            sub_uuid = sub.get("subUuid")
            if sort == SUB_AIR_TEMPERATURE and sub_uuid and str(sub_uuid) in consumed_uuids:
                continue
            entities.append(
                CommaxSensor(coordinator, root_uuid, device, sub, sort, info, index)
            )

    if entities:
        _LOGGER.info("센서 %d개를 등록합니다.", len(entities))
    async_add_entities(entities)


class CommaxSensor(CommaxEntity, SensorEntity):
    """Read-only numeric sensor backed by one subDevice."""

    def __init__(
        self,
        coordinator: Any,
        root_uuid: str,
        device: dict[str, Any],
        subdevice: dict[str, Any],
        sort: str,
        info: dict[str, Any],
        index: int,
    ) -> None:
        self._sub_uuid = subdevice.get("subUuid")
        self._sort = sort
        unique_part = self._sub_uuid or f"{sort}_{index}"
        super().__init__(coordinator, root_uuid, f"sensor_{unique_part}")

        self._attr_name = str(info.get("label") or sort)
        self._attr_icon = info.get("icon")
        self._attr_device_class = _enum_member(
            SensorDeviceClass, info.get("device_class")
        )
        self._attr_state_class = _enum_member(
            SensorStateClass, info.get("state_class")
        )
        self._attr_native_unit_of_measurement = info.get("unit")

    @property
    def native_value(self) -> float | None:
        sub = self.subdevice_by_uuid(self._sub_uuid)
        if sub is None:
            sub = self.subdevice(self._sort)
        return parse_number(sub, None)
