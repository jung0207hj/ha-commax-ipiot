"""Diagnostics support for COMMAX IP Home IoT.

Download from: Settings -> Devices & services -> COMMAX IPHomeIoT -> ⋮ ->
"Download diagnostics". Passwords and tokens are redacted; the raw device JSON
(`devices_raw`) is included so unknown rootDevice/subDevice structures can be
inspected and reported safely.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, classify_device

TO_REDACT = {
    "username",
    "device_uuid",
    "password",
    "token",
    "access_token",
    "refresh_token",
    "client_secret",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return redacted config entry data plus the raw device snapshot."""
    stored = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    coordinator = stored.get("coordinator")
    api = stored.get("api")

    data = coordinator.data if coordinator and isinstance(coordinator.data, dict) else {}
    raw_devices = data.get("raw") or []
    devices = data.get("devices") or {}

    state = getattr(entry, "state", None)
    state_name = getattr(state, "name", None) or (str(state) if state is not None else None)

    return {
        "entry": {
            "title": "COMMAX IPHomeIoT",
            "state": state_name,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "api": {
            "api_base": getattr(api, "api_base", None),
            "gateway_no": data.get("gateway_no") or getattr(api, "gateway_no", None),
            "server_iot": data.get("server_iot") or getattr(api, "server_iot", None),
            "resource_no": getattr(api, "resource_no", None),
            "authenticated": bool(getattr(api, "token", None)),
        },
        "coordinator": {
            "last_update_success": bool(getattr(coordinator, "last_update_success", False)),
            "device_count": len(devices),
            "classified": {
                str(root_uuid): classify_device(device)
                for root_uuid, device in devices.items()
            },
        },
        "devices_raw": raw_devices,
        "devices": devices,
    }
