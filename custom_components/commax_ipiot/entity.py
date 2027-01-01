"""Shared entity base for COMMAX IP Home IoT entities."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, find_subdevice, is_writable, parse_number

_LOGGER = logging.getLogger(__name__)


class CommaxEntity(CoordinatorEntity):
    """Base entity bound to one COMMAX root device (rootUuid)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: Any, root_uuid: str, unique_suffix: str) -> None:
        super().__init__(coordinator)
        self._root_uuid = root_uuid
        self._attr_unique_id = f"{DOMAIN}_{root_uuid}_{unique_suffix}"

        device = coordinator.get_device(root_uuid) or {}
        nickname = device.get("nickname") or "Commax 기기"
        # Hidden boilers are shown; other hidden devices start disabled.
        if device.get("hidden") and unique_suffix != "climate":
            self._attr_entity_registry_enabled_default = False
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, root_uuid)},
            name=str(nickname),
            manufacturer="Commax",
            model=str(device.get("rootDevice") or "Wallpad"),
        )

    # -- live device access -------------------------------------------------

    @property
    def _device(self) -> dict[str, Any] | None:
        return self.coordinator.get_device(self._root_uuid)

    @property
    def available(self) -> bool:
        return bool(self.coordinator.last_update_success) and self._device is not None

    def subdevice(
        self, sort: str, *, require_writable: bool = False
    ) -> dict[str, Any] | None:
        device = self._device
        if device is None:
            return None
        return find_subdevice(device, sort, require_writable=require_writable)

    def subdevice_by_uuid(self, sub_uuid: str | None) -> dict[str, Any] | None:
        device = self._device
        if device is None or not sub_uuid:
            return None
        for sub in device.get("subDevice") or []:
            if isinstance(sub, dict) and sub.get("subUuid") == sub_uuid:
                return sub
        return None

    def subdevice_value(
        self,
        sort: str,
        default: Any = None,
        *,
        require_writable: bool = False,
    ) -> Any:
        sub = self.subdevice(sort, require_writable=require_writable)
        if sub is None:
            return default
        value = sub.get("value")
        return default if value is None else value

    def subdevice_number(self, sort: str, default: float | None = None) -> float | None:
        return parse_number(self.subdevice(sort), default)

    @staticmethod
    def subdevice_is_writable(sub: dict[str, Any] | None) -> bool:
        return is_writable(sub)
