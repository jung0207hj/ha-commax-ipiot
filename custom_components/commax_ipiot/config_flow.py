"""Config flow for the COMMAX IP Home IoT (Ruvie) integration."""

from __future__ import annotations

import logging
import uuid
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    CommaxApiError,
    CommaxAuthError,
    CommaxConnectionError,
    CommaxNoGatewayError,
    CommaxRuvieApi,
)
from .const import (
    CONF_API_BASE,
    CONF_DEVICE_UUID,
    CONF_PASSWORD,
    CONF_UPDATE_INTERVAL,
    CONF_USERNAME,
    DEFAULT_API_BASE,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    MAX_UPDATE_INTERVAL,
    MIN_UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def _clean_api_base(value: Any) -> str:
    """Normalize and validate the API base URL."""
    text = str(value or "").strip().rstrip("/")
    if not text:
        return DEFAULT_API_BASE
    if not (text.startswith("http://") or text.startswith("https://")):
        raise ValueError("api_base must start with http:// or https://")
    return text


STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(
            CONF_UPDATE_INTERVAL, default=DEFAULT_UPDATE_INTERVAL
        ): vol.All(
            vol.Coerce(int),
            vol.Range(min=MIN_UPDATE_INTERVAL, max=MAX_UPDATE_INTERVAL),
        ),
        vol.Optional(CONF_API_BASE, default=DEFAULT_API_BASE): str,
    }
)


class CommaxIpHomeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the UI setup flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            username = str(user_input.get(CONF_USERNAME, "")).strip()
            password = str(user_input.get(CONF_PASSWORD, ""))

            if not username or not password:
                errors["base"] = "invalid_auth"
            else:
                await self.async_set_unique_id(f"{DOMAIN}_{username.lower()}")
                self._abort_if_unique_id_configured()

                api_base = DEFAULT_API_BASE
                try:
                    api_base = _clean_api_base(user_input.get(CONF_API_BASE))
                except ValueError:
                    errors[CONF_API_BASE] = "invalid_api_base"

                if not errors:
                    device_uuid = f"commax-ha-{uuid.uuid4().hex}"
                    try:
                        await self._async_test_login(
                            username, password, api_base, device_uuid
                        )
                    except CommaxNoGatewayError as err:
                        _LOGGER.warning("COMMAX 로그인 확인 실패(게이트웨이 없음): %s", err)
                        errors["base"] = "no_gateway"
                    except CommaxAuthError as err:
                        _LOGGER.warning("COMMAX 로그인 확인 실패: %s", err)
                        if err.status in (400, 401, 403):
                            errors["base"] = "invalid_auth"
                        else:
                            errors["base"] = "server_error"
                    except CommaxConnectionError as err:
                        _LOGGER.warning("COMMAX 서버 연결 실패: %s", err)
                        errors["base"] = "cannot_connect"
                    except CommaxApiError as err:
                        _LOGGER.warning("COMMAX 로그인 확인 오류: %s", err)
                        errors["base"] = "server_error"
                    except Exception:  # noqa: BLE001 - shown as generic error in UI
                        _LOGGER.exception("COMMAX 설정 중 예상하지 못한 오류")
                        errors["base"] = "unknown"

                if not errors:
                    return self.async_create_entry(
                        title=f"COMMAX IPHomeIoT ({username})",
                        data={
                            CONF_USERNAME: username,
                            CONF_PASSWORD: password,
                            CONF_UPDATE_INTERVAL: int(
                                user_input.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
                            ),
                            CONF_API_BASE: api_base,
                            CONF_DEVICE_UUID: device_uuid,
                        },
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_SCHEMA,
            errors=errors,
            description_placeholders={"api_base": DEFAULT_API_BASE},
        )

    async def _async_test_login(
        self, username: str, password: str, api_base: str, device_uuid: str
    ) -> None:
        """Verify credentials, gateway and device list before saving the entry."""
        session = async_get_clientsession(self.hass)
        api = CommaxRuvieApi(
            username,
            password,
            api_base=api_base,
            device_uuid=device_uuid,
            session=session,
            timeout=15.0,
        )
        await api.authenticate()
        await api.get_gateways()
        devices = await api.list_devices()
        _LOGGER.info("COMMAX 로그인 확인 완료: 기기 %d개", len(devices))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return CommaxOptionsFlow()


class CommaxOptionsFlow(OptionsFlow):
    """Options: poll interval and (advanced) API base URL."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self.config_entry

        current_interval = entry.options.get(
            CONF_UPDATE_INTERVAL,
            entry.data.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
        )
        current_base = entry.options.get(
            CONF_API_BASE, entry.data.get(CONF_API_BASE, DEFAULT_API_BASE)
        )

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_UPDATE_INTERVAL, default=int(current_interval)
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_UPDATE_INTERVAL, max=MAX_UPDATE_INTERVAL),
                ),
                vol.Optional(CONF_API_BASE, default=str(current_base)): str,
            }
        )

        if user_input is not None:
            try:
                api_base = _clean_api_base(user_input.get(CONF_API_BASE, current_base))
            except ValueError:
                errors[CONF_API_BASE] = "invalid_api_base"
            if not errors:
                return self.async_create_entry(
                    title="",
                    data={
                        CONF_UPDATE_INTERVAL: int(
                            user_input.get(CONF_UPDATE_INTERVAL, current_interval)
                        ),
                        CONF_API_BASE: api_base,
                    },
                )

        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
