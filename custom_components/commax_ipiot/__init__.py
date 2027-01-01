"""COMMAX IP Home IoT (Ruvie cloud) integration for Home Assistant.

This is a custom integration for the older Ruvie cloud API used by the
IPHomeIoT 3.x (com.commax.ipiot) Android app. It is independent from the
`commax_iot` integration that targets the newer gauth-v2.commaxcloud.net API.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import CommaxApiError, CommaxAuthError, CommaxRuvieApi
from .const import (
    CONF_API_BASE,
    CONF_DEVICE_UUID,
    CONF_PASSWORD,
    CONF_UPDATE_INTERVAL,
    CONF_USERNAME,
    DEFAULT_API_BASE,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    KNOWN_SUBDEVICE_SORTS,
    MAX_UPDATE_INTERVAL,
    MIN_UPDATE_INTERVAL,
    NAME,
    PLATFORMS,
    classify_device,
    find_subdevice,
)

_LOGGER = logging.getLogger(__name__)


class CommaxCoordinator(DataUpdateCoordinator):
    """Polls the Ruvie cloud REST API and holds the current device snapshot."""

    def __init__(
        self,
        hass: HomeAssistant,
        api: CommaxRuvieApi,
        update_interval_seconds: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=NAME,
            update_interval=timedelta(seconds=update_interval_seconds),
        )
        self.api = api

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            raw_devices = await self.api.list_devices()
        except CommaxAuthError as err:
            raise UpdateFailed(f"COMMAX 로그인에 실패했습니다: {err}") from err
        except CommaxApiError as err:
            raise UpdateFailed(f"COMMAX 기기 목록을 가져오지 못했습니다: {err}") from err

        devices: dict[str, dict[str, Any]] = {}
        for device in raw_devices:
            root_uuid = device.get("rootUuid")
            if not root_uuid:
                _LOGGER.warning(
                    "rootUuid가 없는 기기를 건너뜁니다: rootDevice=%s nickname=%s",
                    device.get("rootDevice"),
                    device.get("nickname"),
                )
                continue
            # Two devices can share one rootUuid; keep both instead of overwriting.
            key = str(root_uuid)
            number = 2
            while key in devices:
                key = f"{root_uuid}#{number}"
                number += 1
            devices[key] = device

        return {
            "devices": devices,
            "raw": raw_devices,
            "gateway_no": self.api.gateway_no,
            "server_iot": self.api.server_iot,
        }

    # -- data access helpers ------------------------------------------------

    @property
    def devices(self) -> dict[str, dict[str, Any]]:
        data = self.data if isinstance(self.data, dict) else {}
        devices = data.get("devices")
        return devices if isinstance(devices, dict) else {}

    def get_device(self, root_uuid: str) -> dict[str, Any] | None:
        return self.devices.get(root_uuid)

    def get_subdevice_by_sort(
        self,
        root_uuid: str,
        sort: str,
        *,
        require_writable: bool = False,
    ) -> dict[str, Any] | None:
        return find_subdevice(
            self.get_device(root_uuid), sort, require_writable=require_writable
        )

    def get_subdevice_by_uuid(
        self, root_uuid: str, sub_uuid: str | None
    ) -> dict[str, Any] | None:
        device = self.get_device(root_uuid)
        if not device or not sub_uuid:
            return None
        for sub in device.get("subDevice") or []:
            if isinstance(sub, dict) and sub.get("subUuid") == sub_uuid:
                return sub
        return None

    # -- commands -----------------------------------------------------------

    async def async_send_set(
        self,
        root_uuid: str,
        sort: str,
        value: Any,
        *,
        sub_uuid: str | None = None,
    ) -> None:
        """Send a set command for one subDevice and optimistically update state."""
        device = self.get_device(root_uuid)
        if device is None:
            raise CommaxApiError("기기 정보를 찾을 수 없습니다. 잠시 후 다시 시도해 주세요.")

        sub: dict[str, Any] | None = None
        if sub_uuid:
            sub = self.get_subdevice_by_uuid(root_uuid, sub_uuid)
        if sub is None:
            sub = find_subdevice(device, sort, require_writable=True)
        if sub is None:
            if sub_uuid:
                sub = self.get_subdevice_by_uuid(root_uuid, sub_uuid)
            else:
                sub = find_subdevice(device, sort)
        if sub is None:
            raise CommaxApiError(f"'{sort}' 제어 항목을 기기에서 찾지 못했습니다.")

        command = dict(sub)
        command["value"] = "on" if value is True else "off" if value is False else str(value)

        await self.api.send_command(device, [command])

        # Optimistic update so the UI reflects the action immediately; the real
        # state is confirmed by the follow-up refresh (and the regular poll).
        sub["value"] = command["value"]
        self.async_update_listeners()
        async_call_later(self.hass, 2, self._async_delayed_refresh)

    async def _async_delayed_refresh(self, _now: Any) -> None:
        try:
            await self.async_request_refresh()
        except Exception:  # pragma: no cover - defensive log only
            _LOGGER.debug("지연 상태 새로고침 중 오류", exc_info=True)


def _get_update_interval(entry: ConfigEntry) -> int:
    raw = entry.options.get(
        CONF_UPDATE_INTERVAL,
        entry.data.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
    )
    try:
        seconds = int(raw)
    except (TypeError, ValueError):
        seconds = DEFAULT_UPDATE_INTERVAL
    return max(MIN_UPDATE_INTERVAL, min(MAX_UPDATE_INTERVAL, seconds))


def _log_device_structure(coordinator: CommaxCoordinator) -> None:
    """Log a compact structure summary; unknown devices/sorts are skipped safely."""
    counts: dict[str, int] = {}
    for device in coordinator.devices.values():
        kind = classify_device(device)
        counts[kind] = counts.get(kind, 0) + 1

        sorts = [
            str(sub.get("sort"))
            for sub in (device.get("subDevice") or [])
            if isinstance(sub, dict)
        ]
        unknown_sorts = [sort for sort in sorts if sort not in KNOWN_SUBDEVICE_SORTS]

        if kind == "unknown":
            _LOGGER.warning(
                "알 수 없는 기기 구조라 건너뜁니다: rootDevice=%s nickname=%s subDevice sorts=%s",
                device.get("rootDevice"),
                device.get("nickname"),
                sorts,
            )
        elif unknown_sorts:
            _LOGGER.info(
                "알 수 없는 subDevice 항목이 있습니다: nickname=%s rootDevice=%s unknown=%s 전체=%s",
                device.get("nickname"),
                device.get("rootDevice"),
                unknown_sorts,
                sorts,
            )

    hidden = [
        f"{dev.get('nickname')}({dev.get('rootDevice')})"
        for dev in coordinator.devices.values()
        if dev.get("hidden")
    ]
    if hidden:
        _LOGGER.warning("COMMAX 서버가 숨김으로 표시한 기기도 불러왔습니다: %s", hidden)

    _LOGGER.info(
        "COMMAX IP Home IoT 기기 %d개를 불러왔습니다. 분류: %s",
        sum(counts.values()),
        counts,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up COMMAX IP Home IoT from a config entry."""
    username = entry.data.get(CONF_USERNAME)
    password = entry.data.get(CONF_PASSWORD)
    if not username or not password:
        _LOGGER.error("COMMAX IP Home IoT 설정에 아이디 또는 비밀번호가 없습니다.")
        return False

    api_base = entry.options.get(
        CONF_API_BASE, entry.data.get(CONF_API_BASE, DEFAULT_API_BASE)
    )
    device_uuid = entry.data.get(CONF_DEVICE_UUID) or f"commax-ha-{uuid.uuid4().hex}"

    api = CommaxRuvieApi(
        username,
        password,
        api_base=api_base,
        device_uuid=device_uuid,
        session=async_get_clientsession(hass),
    )
    coordinator = CommaxCoordinator(hass, api, _get_update_interval(entry))

    await coordinator.async_config_entry_first_refresh()
    _log_device_structure(coordinator)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "coordinator": coordinator,
        "api": api,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when options (poll interval / api_base) change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        domain_data = hass.data.get(DOMAIN, {})
        domain_data.pop(entry.entry_id, None)
    return unload_ok
